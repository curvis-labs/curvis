"""The on-screen renderer: draws a :class:`~curvis.charts.spec.ChartSpec` with its
:class:`~curvis.charts.data.ChartData` using pyqtgraph.

It draws XY graphs (scatter or line, SD / SEM / Error-column error bars, fitted curves
and their confidence bands), bar-family graphs (bars, horizontal bars, boxes, violins,
columns of values and histograms, from the shapes of :mod:`curvis.charts.marks`) and
survival curves. It computes nothing: every number comes from :mod:`curvis.charts.data`,
and the ranges and ticks come from :mod:`curvis.charts.axes`, as in the export renderer.

- **The page.** The widget shows the graph's page (its size in cm) zoomed to fit,
  letterboxed: text, symbols, lines and ticks are drawn at their size in points times
  the zoom, so the graph keeps the proportions of its export.
- **Font.** The graph's chart font, loaded from the same file Matplotlib exports with
  (:mod:`curvis.charts.fonts`), with the same line metrics.
- Colours come from the spec's colour scheme, not the app theme (docs/DESIGN.md §3).
- **Legend** where :func:`curvis.charts.legend.graph_layout` puts it, as on export:
  right of the plot, under it in columns, or in an empty corner of the plot, listing
  the series that are in the legend. Clicking an XY entry sends
  :attr:`ChartView.series_toggled`; the owner turns it into an undoable command, and
  the next render shows the result.
- Hovering a point, bar or box shows its values as typed in the table; hovering a
  survival curve shows the step under the pointer, and a censor tick its subjects
  (:mod:`curvis.charts.tooltips`).

pyqtgraph is slow to import, so this module is only imported when a graph is shown.
"""

from __future__ import annotations

import functools
import html
import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QHelpEvent,
    QImage,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QPen,
    QPicture,
    QPixmap,
    QResizeEvent,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsTextItem,
    QGraphicsWidget,
    QSizePolicy,
    QStyleOptionGraphicsItem,
    QToolTip,
    QWidget,
)

from curvis.charts.annotations import Box, PageFrame, TextLine, text_lines, text_size
from curvis.charts.axes import (
    AXIS_WIDTH_PT,
    BAND_ALPHA,
    CM_PER_INCH,
    FONT_ASCENT_EM,
    FONT_DESCENT_EM,
    GRID_WIDTH_PT,
    LEGEND_BORDER_EM,
    LEGEND_COLUMN_GAP_EM,
    LEGEND_GAP_EM,
    LEGEND_ROW_EM,
    LEGEND_SAMPLE_EM,
    PAGE_PAD_PT,
    SCREEN_DPI,
    TICK_LENGTH_PT,
    TITLE_PAD_PT,
    AxesLayout,
    AxisLayout,
    LetterCorner,
    clear_corner,
    fit_centred_title,
    grid_color,
    page_px,
    points_to_px,
    shows_band,
    shows_fill,
    wrap_to_fit,
    xy_band_look,
    xy_error_bar_look,
    xy_fill_look,
)
from curvis.charts.bands import band_outline, error_band
from curvis.charts.breaks import cut, error_lines, has_break, warp_data, warp_marks
from curvis.charts.colors import ColorScheme
from curvis.charts.data import CategoryData, ChartData, SurvivalCurveData, XYSeriesData
from curvis.charts.fill import fill_baseline, fill_polygons
from curvis.charts.fonts import ChartFont, chart_font_info
from curvis.charts.legend import (
    LEGEND_INSET_EM,
    Corner,
    LegendLayout,
    LegendPlace,
    graph_layout,
    legend_names,
    p_text_corner,
)
from curvis.charts.line_up import NO_ROOM, PlotRoom, fitted_ends
from curvis.charts.marks import (
    CELL_BASELINE_EM,
    Cells,
    CellText,
    Hit,
    Label,
    LegendEntry,
    Marks,
    Polygon,
    Rect,
    bar_marks,
)
from curvis.charts.parts import ChartPart
from curvis.charts.render_qt.annotations import AnnotationsItem
from curvis.charts.richtext import (
    Run,
    is_formatted,
    line_extent,
    one_line,
    place_line,
    plain_text,
    with_style,
    wrap_runs,
)
from curvis.charts.spec import (
    XY_VARIANTS,
    Annotation,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Frame,
    Gridlines,
    LineStyle,
    SeriesSpec,
    Symbol,
    TextStyle,
    TickDirection,
)
from curvis.charts.tooltips import (
    describe_bin,
    describe_category,
    describe_cell,
    describe_censored,
    describe_heat_cell,
    describe_point,
    describe_qq,
    describe_step,
    step_at,
)
from curvis.charts.warp import BREAK_MARK_PT

pg.setConfigOptions(antialias=True)

HOVER_RADIUS_PX = 8.0
"""A point shows its tooltip when the pointer is this close (in pixels)."""
UNSUPPORTED = "This chart type cannot be drawn yet."

EDIT_LABEL_TIP = "Double-click to edit this label"

_SYMBOLS = {
    Symbol.CIRCLE: "o",
    Symbol.SQUARE: "s",
    Symbol.TRIANGLE: "t1",
    Symbol.DIAMOND: "d",
    Symbol.NONE: None,
}
_PEN_STYLES = {
    LineStyle.SOLID: Qt.PenStyle.SolidLine,
    LineStyle.DASH: Qt.PenStyle.DashLine,
    LineStyle.DOT: Qt.PenStyle.DotLine,
}


@functools.cache
def chart_font_family(font_id: str = "dejavu_sans") -> str:
    """The family of the chart font ``font_id``, loaded once from its file (the one
    Matplotlib exports with)."""
    info = chart_font_info(font_id)
    family = info.family
    regular = info.path()
    for path in info.paths():  # the bold, italic and bold italic styles too
        loaded = QFontDatabase.addApplicationFont(str(path))
        families = QFontDatabase.applicationFontFamilies(loaded) if loaded >= 0 else []
        if families and path == regular:
            family = str(families[0])
    return family


def chart_font(family: str, bold: bool = False, italic: bool = False) -> QFont:
    """The chart font, drawn as Matplotlib draws it: antialiased in grey and unhinted.
    Subpixel (LCD) antialiasing, which some systems use for screen text, gives text
    coloured fringes that no export has."""
    font = QFont(family)
    font.setBold(bold)
    font.setItalic(italic)
    font.setStyleStrategy(
        QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias
    )
    # Unhinted outlines and advances, as Matplotlib lays text out: Windows hints them by
    # default, which moves the letters of a label by several pixels.
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


class CrispErrorBars(pg.ErrorBarItem):  # type: ignore[misc]
    """Error bars drawn without antialiasing, with a 1 px cosmetic pen: they are only
    horizontal and vertical lines, and Qt draws thin lines on its fast path. A bar
    ``width`` pixels wide is drawn in passes moved by a device pixel sideways and up and
    down; a wide pen would take Qt's slow path (about 25 times slower for thousands of
    bars)."""

    width = 1

    def paint(self, painter: QPainter, *args: Any) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.width <= 1:
            super().paint(painter, *args)
            return
        base = painter.worldTransform()
        offsets = [i - (self.width - 1) / 2 for i in range(self.width)]
        # Moving sideways thickens the vertical lines, moving up and down the caps.
        moves = {(dx, 0.0) for dx in offsets} | {(0.0, dy) for dy in offsets}
        for dx, dy in sorted(moves):
            painter.setWorldTransform(base * QTransform.fromTranslate(dx, dy))
            super().paint(painter, *args)
        painter.setWorldTransform(base)


class LegendSample(pg.ItemSample):  # type: ignore[misc]
    """A legend sample sized in ems of the chart text, like the exported legend's: the
    series' line across it and its symbol in the middle, or a patch for a bar or box.
    A hidden series shows its sample dimmed."""

    def __init__(self, item: Any, width: float, height: float, patch: bool = False) -> None:
        super().__init__(item)
        self._width, self._height, self._patch = width, height, patch
        self.setFixedWidth(width)
        self.setFixedHeight(height)

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        return QRectF(0, 0, self._width, self._height)

    def paint(self, painter: QPainter, *_args: Any) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.item.isVisible():
            painter.setOpacity(0.3)
        middle = self._height / 2
        opts = self.item.opts
        if self._patch:
            side = 0.7 * self._height / LEGEND_ROW_EM  # 0.7 em, as on export
            painter.setPen(pg.mkPen(opts["pen"]))
            painter.setBrush(pg.mkBrush(opts["brush"]))
            painter.drawRect(QRectF(0, middle - side / 2, self._width, side))
            return
        pen = opts.get("pen")
        if pen is not None:
            painter.setPen(pg.mkPen(pen))
            painter.drawLine(QPointF(0, middle), QPointF(self._width, middle))
        symbol = opts.get("symbol")
        if symbol is not None:
            # The item's own options: a series without values has no scatter style yet.
            size = opts["symbolSize"]
            painter.translate(self._width / 2, middle)
            painter.scale(size, size)
            painter.setPen(pg.mkPen(opts["symbolPen"]))
            painter.setBrush(pg.mkBrush(opts["symbolBrush"]))
            from pyqtgraph.graphicsItems.ScatterPlotItem import Symbols

            path = Symbols[symbol]
            painter.drawPath(path)


AXIS_REACH_PX = 4.0
"""The line of an axis is hit this far inside the plot, in pixels."""
LABEL_REACH_PX = 20.0
"""How far the last tick label of an axis can reach past the plot, in pixels."""


class ChartLegend(pg.LegendItem):  # type: ignore[misc]
    """pyqtgraph's legend, letting double-clicks through to the chart (it would keep them
    to itself): on a name they edit the label, elsewhere they format the graph."""

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 (Qt API)
        event.ignore()


class LegendText(QGraphicsItem):
    """The formatted text of a legend entry, in place of the text item of its label: on the
    baseline and as high as the plain text would be (as the export, ``rich.set_rich`` with
    ``plain_height``), so the rows of the legend stay evenly spaced."""

    def __init__(
        self,
        parent: QGraphicsItem,
        runs: tuple[Run, ...],
        fonts: RunFonts,
        color: QColor,
        height: float,
        baseline: float,
    ) -> None:
        super().__init__(parent)
        self.runs, self.fonts, self.color = runs, fonts, color
        self._baseline = baseline
        self._box = QRectF(0, 0, place_line(runs, fonts.measure)[1] * fonts.em, height)

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        return self._box

    def paint(
        self, painter: QPainter, _option: QStyleOptionGraphicsItem, _widget: Any = None
    ) -> None:
        painter.setPen(self.color)
        self.fonts.draw(painter, self.runs, 0.0, self._baseline)


LABEL_PAD_PT = 4.0
"""Space between the tick labels and the axis title, as Matplotlib's ``labelpad``."""


def styled_font(family: str, style: TextStyle, points: float) -> QFont:
    """The chart font in ``style`` (bold, italic), ``points`` Qt points high."""
    font = chart_font(family, style.bold, style.italic)
    font.setPointSizeF(points)
    return font


class RunFonts:
    """The fonts of formatted text: the chart font at a base size (``em`` pixels, set as
    ``points`` Qt points), bold or not, italic or not, at a scale of that size."""

    def __init__(self, family: str, points: float, em: float) -> None:
        self.family, self.points, self.em = family, points, em
        self._fonts: dict[tuple[bool, bool, float], QFont] = {}

    def font(self, bold: bool, italic: bool, scale: float) -> QFont:
        key = (bold, italic, scale)
        if key not in self._fonts:
            font = chart_font(self.family, bold, italic)
            font.setPointSizeF(self.points * scale)
            self._fonts[key] = font
        return self._fonts[key]

    def measure(self, text: str, bold: bool, italic: bool, scale: float) -> float:
        """The width of ``text`` in ems (curvis.charts.richtext.Measure)."""
        if not text or not self.em:
            return 0.0
        return QFontMetricsF(self.font(bold, italic, scale)).horizontalAdvance(text) / self.em

    def draw(self, painter: QPainter, runs: tuple[Run, ...], x: float, baseline: float) -> None:
        """Draw a line of ``runs`` from ``x``, on ``baseline`` (pixels)."""
        placed, _width = place_line(runs, self.measure)
        for part in placed:
            painter.setFont(self.font(part.bold, part.italic, part.scale))
            painter.drawText(
                QPointF(x + part.x * self.em, baseline - part.rise * self.em), part.text
            )


class RichLabel(QGraphicsTextItem):
    """An axis title that can be formatted or broken into lines. Then (:meth:`set_runs`,
    :meth:`set_lines`) it draws its runs as the export does (``render_mpl.rich``): each
    line centred, as high as :func:`~curvis.charts.richtext.line_extent` says and spaced
    as Matplotlib spaces lines (as ``ChartTitle``); its box is the widest line's width
    and the lines' height. Plain, it is pyqtgraph's label as before."""

    def __init__(self, parent: QGraphicsItem) -> None:
        super().__init__(parent)
        self.lines: tuple[tuple[Run, ...], ...] = ()
        self.fonts: RunFonts | None = None
        self.color = QColor()
        self.baselines: tuple[float, ...] = ()
        self.widths: tuple[float, ...] = ()
        self.width_px = self.height_px = 0.0

    @property
    def runs(self) -> tuple[Run, ...]:
        """The first line's runs (empty: drawn as pyqtgraph's label)."""
        return self.lines[0] if self.lines else ()

    def set_runs(
        self,
        runs: tuple[Run, ...],
        fonts: RunFonts | None = None,
        color: QColor | None = None,
        metrics: ChartFont | None = None,
    ) -> None:
        """Draw ``runs`` on one line (empty: the label's HTML, as pyqtgraph sets it)."""
        self.set_lines((runs,) if runs else (), fonts, color, metrics)

    def set_lines(
        self,
        lines: tuple[tuple[Run, ...], ...],
        fonts: RunFonts | None = None,
        color: QColor | None = None,
        metrics: ChartFont | None = None,
    ) -> None:
        """Draw ``lines`` of runs, each centred (none: the label's HTML)."""
        self.prepareGeometryChange()
        self.lines = lines
        if lines and fonts is not None and metrics is not None:
            self.fonts = fonts
            self.color = color if color is not None else QColor()
            em = fonts.em
            gap = metrics.line_gap_em * em / 2 if len(lines) > 1 else 0.0
            baselines: list[float] = []
            y = descent = 0.0
            for line in lines:
                up, down = line_extent(line, metrics.ascent_em, metrics.descent_em)
                y += descent + up * em + gap
                baselines.append(y)
                descent = down * em + gap
            self.baselines = tuple(baselines)
            self.height_px = y + descent - gap
            self.widths = tuple(place_line(line, fonts.measure)[1] * em for line in lines)
            self.width_px = max(self.widths)
        self.update()

    @property
    def formatted(self) -> bool:
        return bool(self.lines) and self.fonts is not None

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        if not self.formatted:
            return super().boundingRect()
        return QRectF(0, 0, self.width_px, self.height_px)

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: Any = None
    ) -> None:
        if not self.formatted:
            super().paint(painter, option, widget)
            return
        assert self.fonts is not None
        painter.setPen(self.color)
        for line, width, baseline in zip(self.lines, self.widths, self.baselines, strict=True):
            self.fonts.draw(painter, line, (self.width_px - width) / 2, baseline)


SIDES = ("left", "right")
"""The upright axes (of :class:`ChartAxis`)."""


class ChartAxis(pg.AxisItem):  # type: ignore[misc]
    """An axis laid out like the export's.

    - The axis title is centred on the axis (pyqtgraph appends a space to it, which
      moves it off centre) and sits inside the axis' own area, so the page edge does
      not cut it.
    - X tick labels can be turned by :attr:`label_angle` degrees, ending under their
      tick, as Matplotlib draws them with ``rotation_mode="anchor"``.
    - The axis title and turned tick labels take a line of Matplotlib's height
      (``FONT_ASCENT_EM + FONT_DESCENT_EM``), with the baseline where Matplotlib puts
      it, not Qt's taller line, so they sit where the export puts them.
    - :attr:`overflow` says how far the tick labels reach past the ends of the axis
      (pixels before and after); :attr:`on_overflow` is called when it changes, so the
      chart can give the page room for them.
    """

    # Class defaults: pyqtgraph lays the axis out while it is being made.
    label_angle = 0.0
    label_gap = 0.0
    """Pixels between the tick labels and the axis title."""
    title_start = 0.0
    """How far from the plot the axis title starts at least, in pixels: on a layout, in line
    with the titles of other graphs."""
    em = 0.0
    """Pixels per em of the tick labels."""
    title_em = 0.0
    """Pixels per em of the axis title."""
    ascent_em = FONT_ASCENT_EM
    descent_em = FONT_DESCENT_EM
    """The chart font's line metrics (Matplotlib's, from :mod:`curvis.charts.fonts`)."""
    overflow = (0.0, 0.0)
    on_overflow: Callable[[], None] | None = None
    label: RichLabel
    rich_ticks: dict[str, tuple[Run, ...]] = {}  # noqa: RUF012 (replaced, never changed)
    """The runs of the tick labels with an exponent, by their plain text: drawn as
    formatted text, as the export draws them."""
    tick_fonts: RunFonts | None = None
    ticks_across = False
    ticks_drawn = True
    """False for ticks of length 0: Qt would draw a dot for each."""
    blank = False
    """The axis has no ticks at all (a left axis without series): its title sits next to
    the line, as on export."""
    line_drawn = True
    """False when the plot's border draws the axis line (Frame.BOX), so it is drawn once."""
    """Ticks reach as far into the plot as out of it (TickDirection.ACROSS): the style's
    tickLength is their outer half."""

    def __init__(self, orientation: str) -> None:
        super().__init__(orientation)
        self._turned: list[tuple[QPointF, float, float, str]] = []
        self._rich: list[tuple[QRectF, tuple[Run, ...], QPointF]] = []
        self._text_size: float | None = None
        # pyqtgraph's label, as one that can draw a formatted title
        plain: Any = self.label
        self.label = RichLabel(self)
        self.label.setRotation(plain.rotation())
        plain.setParentItem(None)
        self._plain_label = plain  # kept until the axis goes, as Qt owns no parent for it
        self.label.document().setDocumentMargin(0)

    def labelString(self) -> str:  # noqa: N802 (pyqtgraph API)
        style = ";".join(f"{k}: {v}" for k, v in self.labelStyle.items())
        return f"<span style='{style}'>{html.escape(self.labelText)}</span>"

    def resizeEvent(self, ev: Any = None) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(ev)
        if self.label is None:
            return
        br = self.label.boundingRect()
        size = self.size()
        # The label's line starts at the outer edge of the axis' area.
        shift = self._title_shift()
        if self.orientation in SIDES:
            # Read upwards on both sides: on the right the line's top is towards the plot.
            x = size.width() - self._title_line() if self.orientation == "right" else 0.0
            self.label.setPos(QPointF(x - shift, size.height() / 2 + br.width() / 2))
        elif self.orientation == "bottom":
            self.label.setPos(
                QPointF(
                    size.width() / 2 - br.width() / 2,
                    size.height() - self._title_line() - shift,
                )
            )

    def _line(self) -> float:
        """Height of a line of Matplotlib's in the tick labels' font, in pixels (before
        the chart has set :attr:`em`: the label's own height)."""
        if not self.em:
            return float(self.label.boundingRect().height())
        return (self.ascent_em + self.descent_em) * self.em

    def _title_line(self) -> float:
        """Height of the axis title's line as Matplotlib lays it out, in pixels."""
        if getattr(self.label, "formatted", False):  # pyqtgraph's own label at first
            return float(self.label.boundingRect().height())
        if not self.title_em:
            return float(self.label.boundingRect().height())
        return (self.ascent_em + self.descent_em) * self.title_em

    def _baseline_shift(self, font: QFont, em: float | None = None) -> float:
        """How much lower Qt puts the baseline under the top of a line of ``font`` than
        Matplotlib does, in pixels (0 before the chart has set :attr:`em`)."""
        em = self.em if em is None else em
        if not em:
            return 0.0
        return QFontMetricsF(font).ascent() - self.ascent_em * em

    def _title_shift(self) -> float:
        """:meth:`_baseline_shift` of the axis title (0 when formatted: it draws its
        baseline where Matplotlib does)."""
        if getattr(self.label, "formatted", False):
            return 0.0
        return self._baseline_shift(self.label.font(), self.title_em)

    def _with_title(self, labels: float) -> float:
        """The depth of the axis with its title, whose ticks and labels take ``labels``."""
        if not self.label.isVisible():
            return labels
        return max(labels + self.label_gap, self.title_start) + self._title_line()

    @property
    def own_title_start(self) -> float | None:
        """How far from the plot the axis title starts without :attr:`title_start`, in pixels
        (None: the axis has no title)."""
        if not self.isVisible() or not self.label.isVisible():
            return None
        depth = self._labels_depth() if self.orientation == "bottom" else self._labels_reach()
        return depth + self.label_gap

    def _updateWidth(self) -> None:  # noqa: N802 (pyqtgraph API)
        if self.orientation not in SIDES:
            return  # as wide as the plot: pyqtgraph would fix it at the width of a label
        if self.fixedWidth is not None or not self.isVisible():
            super()._updateWidth()
            return
        w = self._with_title(self._labels_reach())
        self.setMaximumWidth(w)
        self.setMinimumWidth(w)

    def _labels_reach(self) -> float:
        """How far from the plot the ticks and labels of an upright axis reach."""
        shown = self.style["showValues"] and not self.blank
        w = (self.textWidth + self.style["tickTextOffset"][0]) if shown else 0
        return float(w + (0 if self.blank else max(0, self.style["tickLength"])))

    def _updateHeight(self) -> None:  # noqa: N802 (pyqtgraph API)
        if self.orientation != "bottom" or self.fixedHeight is not None or not self.isVisible():
            super()._updateHeight()
            return
        h = self._with_title(self._labels_depth())
        self.setMaximumHeight(h)
        self.setMinimumHeight(h)
        self.picture = None

    def _labels_depth(self) -> float:
        """How far under the plot the ticks and labels of the X axis reach."""
        # Level labels take a line of Matplotlib's; turned ones reach as deep as their
        # turned lines do (_turn).
        text = self.textHeight if self.label_angle or not self.em else self._line()
        h = (text + self.style["tickTextOffset"][1]) if self.style["showValues"] else 0
        return float(h + max(0, self.style["tickLength"]))

    def _updateMaxTextSize(self, x: int) -> None:  # noqa: N802 (pyqtgraph API)
        if self._text_size is not None:  # generateDrawSpecs sets it when it is known
            self._text_size = float(x)
            return
        super()._updateMaxTextSize(x)

    def generateDrawSpecs(self, p: QPainter) -> Any:  # noqa: N802 (pyqtgraph API)
        self._text_size = 0.0 if self.rich_ticks else None
        try:
            specs = super().generateDrawSpecs(p)
        finally:
            plain_size, self._text_size = self._text_size, None
        self._turned = []
        self._rich = []
        if specs is None:
            return specs
        axis_spec, tick_specs, text_specs = specs
        if not self.line_drawn:
            axis_spec = (QPen(Qt.PenStyle.NoPen), *axis_spec[1:])
        if not self.ticks_drawn:
            tick_specs = []
        elif self.ticks_across:
            tick_specs = [(pen, p1 - (p2 - p1), p2) for pen, p1, p2 in tick_specs]
        bounds = self.mapRectFromParent(self.geometry())
        if self.orientation == "bottom" and self.label_angle and text_specs:
            text_specs = self._turn(text_specs, bounds)
        else:
            if self.orientation == "bottom" and self.em and text_specs:
                # Level labels hang from the top of their line with Matplotlib's baseline.
                up = self._baseline_shift(self.style["tickFont"] or QFont())
                text_specs = [(r.translated(0, -up), f, t) for r, f, t in text_specs]
            if self.rich_ticks:
                text_specs = self._split_rich(p, text_specs)
        if plain_size is not None and not self._turned:
            if self.orientation in SIDES:  # as wide as the labels are drawn
                plain_size = self._labels_width(p)
            super()._updateMaxTextSize(plain_size)
        rects = [r for r, _f, _t in text_specs] + [r for r, _runs, _at in self._rich]
        if self.orientation in SIDES:
            before = max((bounds.top() - r.top() for r in rects), default=0.0)
            after = max((r.bottom() - bounds.bottom() for r in rects), default=0.0)
        elif self._turned:
            before, after = self._turned_reach(bounds)
        else:
            before = max((bounds.left() - r.left() for r in rects), default=0.0)
            after = max((r.right() - bounds.right() for r in rects), default=0.0)
        overflow = (max(0.0, before), max(0.0, after))
        if any(abs(a - b) > 0.5 for a, b in zip(overflow, self.overflow, strict=True)):
            self.overflow = overflow
            if self.on_overflow is not None:
                QTimer.singleShot(0, self.on_overflow)
        return axis_spec, tick_specs, text_specs

    def _rich_width(self, runs: tuple[Run, ...]) -> float:
        assert self.tick_fonts is not None
        _placed, width = place_line(runs, self.tick_fonts.measure)
        return width * self.tick_fonts.em

    def _labels_width(self, p: QPainter) -> float:
        """The width of the widest major tick label, as drawn (pyqtgraph measures the
        plain text, also of labels it then leaves out as they do not fit yet)."""
        p.setFont(self.style["tickFont"] or QFont())
        widest = 0.0
        for _value, text in (self._tickLevels or [[]])[0]:
            runs = self.rich_ticks.get(text)
            if runs is not None and self.tick_fonts is not None:
                width = float(math.ceil(self._rich_width(runs)))
            else:
                width = p.boundingRect(
                    QRectF(0, 0, 100, 100), Qt.AlignmentFlag.AlignCenter, text
                ).width()
            widest = max(widest, width)
        return widest

    def _split_rich(self, p: QPainter, text_specs: list[Any]) -> list[Any]:
        """The level labels without those drawn as formatted text, which go to
        :attr:`_rich`: each as wide as its runs, aligned as Qt aligns the plain label,
        on the baseline Qt would draw it on."""
        if self.tick_fonts is None:
            return text_specs
        font = self.style["tickFont"] or QFont()
        p.setFont(font)
        ascent = QFontMetricsF(font).ascent()
        plain = []
        for rect, flags, text in text_specs:
            runs = self.rich_ticks.get(text)
            if runs is None:
                plain.append((rect, flags, text))
                continue
            drawn = p.boundingRect(rect, flags, text)
            width = self._rich_width(runs)
            if self.orientation == "left":
                x = rect.right() - width
            elif self.orientation == "right":
                x = rect.left()
            else:
                x = rect.center().x() - width / 2
            box = QRectF(x, drawn.top(), width, drawn.height())
            self._rich.append((box, runs, QPointF(x, drawn.top() + ascent)))
        return plain

    def _turn(self, text_specs: list[Any], bounds: QRectF) -> list[Any]:
        """Turn the labels: each ends under its tick, centred on the line through it."""
        font = self.style["tickFont"] or QFont()
        metrics = QFontMetricsF(font)
        angle = math.radians(self.label_angle)
        top = bounds.top() + max(0, self.style["tickLength"]) + self.style["tickTextOffset"][1]
        deepest = 0.0
        h = self._line()  # Matplotlib's line, centred on the anchor (va="center")
        for rect, _flags, text in text_specs:
            runs = self.rich_ticks.get(text)
            w = metrics.horizontalAdvance(text) if runs is None else self._rich_width(runs)
            self._turned.append((QPointF(rect.center().x(), top), w, h, text))
            deepest = max(deepest, w * math.sin(angle) + h / 2 * math.cos(angle))
        self._updateMaxTextSize(math.ceil(deepest))
        return []

    def _turned_reach(self, bounds: QRectF) -> tuple[float, float]:
        angle = math.radians(self.label_angle)
        before = after = 0.0
        for anchor, w, h, _text in self._turned:
            left = anchor.x() - w * math.cos(angle) - h / 2 * math.sin(angle)
            right = anchor.x() + h / 2 * math.sin(angle)
            before = max(before, bounds.left() - left)
            after = max(after, right - bounds.right())
        return before, after

    def drawPicture(  # noqa: N802 (pyqtgraph API)
        self,
        p: QPainter,
        axis_spec: Any,
        tick_specs: Any,
        text_specs: Any,
    ) -> None:
        super().drawPicture(p, axis_spec, tick_specs, text_specs)
        if not self._turned and not self._rich:
            return
        p.setPen(self.textPen())
        for _box, line, at in self._rich:
            assert self.tick_fonts is not None
            self.tick_fonts.draw(p, line, at.x(), at.y())
        # The baseline as Matplotlib puts it in a line of height h centred on the anchor.
        baseline = self.ascent_em * self.em - self._line() / 2
        for anchor, w, _h, text in self._turned:
            p.save()
            p.translate(anchor)
            p.rotate(-self.label_angle)
            runs = self.rich_ticks.get(text)
            if runs is not None and self.tick_fonts is not None:
                self.tick_fonts.draw(p, runs, -w, baseline)
            else:
                if self.style["tickFont"] is not None:
                    p.setFont(self.style["tickFont"])
                p.drawText(QPointF(-w, baseline), text)
            p.restore()


class BreakLines(QGraphicsItem):
    """The axis lines of a graph with a broken axis, as the export draws them
    (render_mpl's ``_breaks``): a broken axis' line in two pieces, with two slanted lines
    across it at the gap, and the other lines whole. With the Box frame it draws all four
    sides (the view box draws no border then), so the top or right line has its gap too.

    It is a child of the plot item, over the view box and not clipped by it, and draws
    in pixels from the view box's mapping, so it follows resizing and zoom."""

    def __init__(self, plot: pg.PlotItem) -> None:
        super().__init__(plot)
        self._vb = plot.vb
        self.setZValue(1000)
        self.gaps: dict[str, tuple[float, float] | None] = {}
        """The gap of each axis ("x", "y", and "y2" on the right) in view coordinates;
        None: no break."""
        self.box = False
        self.right = False
        """The graph has a second Y axis, whose line is the one on the right."""
        self.pen = QPen()
        self.mark = 0.0
        """How far a slanted line reaches across the axis line, in pixels."""
        self._vb.sigResized.connect(self._moved)
        self._vb.sigRangeChanged.connect(self._moved)

    def _moved(self, *_args: Any) -> None:
        self.prepareGeometryChange()
        self.update()

    def set(
        self,
        gaps: dict[str, tuple[float, float] | None],
        box: bool,
        right: bool,
        pen: QPen,
        mark: float,
    ) -> None:
        self.gaps, self.box, self.right, self.pen, self.mark = gaps, box, right, pen, mark
        self.setVisible(any(g is not None for g in gaps.values()))
        self._moved()

    def _rect(self) -> QRectF:
        return self.mapRectFromItem(self._vb, self._vb.rect())

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        reach = self.mark + self.pen.widthF()
        return self._rect().adjusted(-reach, -reach, reach, reach)

    def _at(self, which: str, v: float) -> float:
        """The pixel position along the axis of view coordinate ``v``."""
        if which == "x":
            return float(self.mapFromItem(self._vb, self._vb.mapFromView(QPointF(v, 0))).x())
        return float(self.mapFromItem(self._vb, self._vb.mapFromView(QPointF(0, v))).y())

    def paint(
        self, p: QPainter, _option: QStyleOptionGraphicsItem, _widget: QWidget | None = None
    ) -> None:
        rect = self._rect()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # The slanted marks end flat, as Matplotlib's markers do; the lines end square.
        mark_pen = QPen(self.pen)
        mark_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        m = self.mark
        sides = {"x": [rect.bottom()], "y": [rect.left()]}
        if self.box:
            sides["x"].append(rect.top())
        if self.right:
            sides["y2"] = [rect.right()]
        elif self.box:
            sides["y"].append(rect.right())
        for which, across in sides.items():
            gap = self.gaps.get(which)
            lo, hi = (rect.left(), rect.right()) if which == "x" else (rect.top(), rect.bottom())
            pieces = [(lo, hi)]
            ends: list[float] = []
            if gap is not None:
                a, b = sorted((self._at(which, gap[0]), self._at(which, gap[1])))
                pieces = [(lo, a), (b, hi)]
                ends = [a, b]
            for at in across:
                p.setPen(self.pen)
                for start, stop in pieces:
                    if which == "x":
                        p.drawLine(QPointF(start, at), QPointF(stop, at))
                    else:
                        p.drawLine(QPointF(at, start), QPointF(at, stop))
                p.setPen(mark_pen)
                for e in ends:
                    if which == "x":
                        p.drawLine(
                            QPointF(e - 0.25 * m, at + 0.5 * m), QPointF(e + 0.25 * m, at - 0.5 * m)
                        )
                    else:
                        p.drawLine(
                            QPointF(at - 0.5 * m, e + 0.25 * m), QPointF(at + 0.5 * m, e - 0.25 * m)
                        )


class ChartTitle(QGraphicsWidget):
    """The graph's title, laid out as the export's (Matplotlib's ``Axes.set_title``).

    pyqtgraph's own title row is 30 px high whatever the zoom and the font, and its label
    is as wide as its text, so a long title made the plot wider than the page allows and
    squeezed the legend. This one is centred over the plot and never wider than it: a
    title that does not fit is broken into lines between words (``wrap_to_fit``), as the
    export does. Lines are spaced as Matplotlib spaces them: each at least
    ``FONT_ASCENT_EM`` above and ``FONT_DESCENT_EM`` below its baseline (or as far as its
    letters reach), plus half ``FONT_LINE_GAP_EM`` on each side when there are several.
    The plot starts ``TITLE_PAD_PT`` below the last line's baseline.

    The lines depend on the plot's width, and the title's height on the lines: when a
    resize changes them, ``on_height`` gives the layout the new height (the plot's width
    does not depend on it, so this settles at once).
    """

    def __init__(self, on_height: Callable[[float], None]) -> None:
        super().__init__()
        self.text = ""
        self.title_font = QFont()
        self.title_color = QColor()
        self.em = 0.0
        self.pad = 0.0
        self.metrics = chart_font_info("dejavu_sans")
        self.runs: tuple[Run, ...] = ()
        """The title's runs when it is formatted (drawn with :attr:`fonts`)."""
        self.fonts: RunFonts | None = None
        self.lines: tuple[str, ...] = ()
        self.rich_lines: tuple[tuple[Run, ...], ...] = ()
        self.baselines: tuple[float, ...] = ()
        self.on_height = on_height
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setPreferredWidth(0)
        self.setVisible(False)

    def set_title(
        self,
        text: str,
        font: QFont,
        color: QColor,
        em: float,
        pad: float,
        metrics: ChartFont | None = None,
        runs: tuple[Run, ...] = (),
        fonts: RunFonts | None = None,
    ) -> None:
        """Show ``text`` in ``font`` (``em`` pixels high, with the line ``metrics`` of its
        chart font) with ``pad`` pixels between its last baseline and the plot; an empty
        text hides the title and its row. A formatted title also gives its ``runs`` and
        the ``fonts`` to draw them with."""
        self.text, self.title_font, self.title_color = text, font, color
        self.em, self.pad = em, pad
        if metrics is not None:
            self.metrics = metrics
        self.runs, self.fonts = (runs, fonts) if fonts is not None else ((), None)
        self.lines = ()
        self.rich_lines = ()
        self.baselines = ()  # of the text before: laid out again, also when there is none
        self.setVisible(bool(text))
        self._lay_out()

    def shown_lines(self) -> tuple[str, ...]:
        """The title's lines as drawn."""
        return self.lines

    def _lay_out(self) -> None:
        if self.runs:
            self._lay_out_rich()
            return
        metrics = QFontMetricsF(self.title_font)
        width = self.size().width()
        if width > 0:
            lines = wrap_to_fit(self.text, width, metrics.horizontalAdvance)
        else:  # not laid out yet
            lines = (" ".join(self.text.split()),) if self.text.strip() else ()
        if lines == self.lines and self.baselines:
            return
        self.lines = lines
        m = self.metrics
        gap = m.line_gap_em * self.em / 2 if len(lines) > 1 else 0.0
        baselines: list[float] = []
        y = 0.0
        descent = 0.0
        for line in lines:
            ink = metrics.tightBoundingRect(line)
            ascent = max(m.ascent_em * self.em, -ink.top()) + gap
            y += descent + ascent
            baselines.append(y)
            descent = max(m.descent_em * self.em, ink.bottom()) + gap
        self.baselines = tuple(baselines)
        self._set_height(y + self.pad if lines else 0.0, bool(lines))

    def _set_height(self, height: float, shown: bool) -> None:
        if height != self.maximumHeight() or not shown:
            self.setMinimumHeight(height)
            self.setMaximumHeight(height)
            self.setPreferredHeight(height)
            self.on_height(height)
        self.update()

    def _lay_out_rich(self) -> None:
        """Lay a formatted title out as the export does (``render_mpl.rich``): its lines
        broken by :func:`~curvis.charts.richtext.wrap_runs`, each as high as
        :func:`~curvis.charts.richtext.line_extent` says, spaced as Matplotlib spaces
        lines."""
        assert self.fonts is not None
        width = self.size().width()
        if width > 0:
            lines = wrap_runs(self.runs, width / self.em, self.fonts.measure)
        else:  # not laid out yet
            lines = (one_line(self.runs),) if self.text.strip() else ()
        if lines == self.rich_lines and self.baselines:
            return
        self.rich_lines = lines
        self.lines = tuple("".join(r.text for r in line) for line in lines)
        m = self.metrics
        gap = m.line_gap_em * self.em / 2 if len(lines) > 1 else 0.0
        baselines: list[float] = []
        y = 0.0
        descent = 0.0
        for line in lines:
            up, down = line_extent(line, m.ascent_em, m.descent_em)
            y += descent + up * self.em + gap
            baselines.append(y)
            descent = down * self.em + gap
        self.baselines = tuple(baselines)
        self._set_height(y + self.pad if lines else 0.0, bool(lines))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._lay_out()

    def paint(self, painter: QPainter, *_args: Any) -> None:
        if not self.lines:
            return
        if self.rich_lines and self.fonts is not None:
            painter.setPen(self.title_color)
            for runs, baseline in zip(self.rich_lines, self.baselines, strict=True):
                _placed, width = place_line(runs, self.fonts.measure)
                x = (self.size().width() - width * self.em) / 2
                self.fonts.draw(painter, runs, x, baseline)
            return
        metrics = QFontMetricsF(self.title_font)
        painter.setFont(self.title_font)
        painter.setPen(self.title_color)
        for line, baseline in zip(self.lines, self.baselines, strict=True):
            width = metrics.horizontalAdvance(line)
            painter.drawText(QPointF((self.size().width() - width) / 2, baseline), line)


@dataclass
class _XYParts:
    """The items of an XY graph, kept between renders so a data change only updates
    their data (rebuilding the items costs more than the whole redraw budget)."""

    key: object
    series: list[tuple[Any, Any]]
    """(points item, error bars) per series."""
    curves: list[tuple[Any, Any, Any, Any]]
    """(line, upper limit, lower limit, fill) per curve; all but the line are None
    without a band."""
    broken: bool = False
    """An axis has a break: each series' line is cut at the gap (``lines``), and its
    error bars are one cut line (``error_lines``)."""
    lines: list[Any] = field(default_factory=list)
    error_lines: list[Any] = field(default_factory=list)
    bands: list[Any] = field(default_factory=list)
    """Per series: the item that fills its error band, or None when it draws bars."""
    fills: list[Any] = field(default_factory=list)
    """Per series: the items that fill above and below its baseline, or None."""
    dots: list[Any] = field(default_factory=list)
    """Per series: the symbols of its replicates, or None when its points are the symbols."""


_QT_DASHES = {LineStyle.DASH: [4.0, 2.0], LineStyle.DOT: [1.0, 2.0]}
"""Dash patterns in line widths (as the export's)."""


class MarksItem(pg.GraphicsObject):  # type: ignore[misc]
    """The shapes and lines of a bar-family graph (curvis.charts.marks), in plot
    coordinates, with cosmetic pens ``px`` pixels per point wide."""

    def __init__(self, marks: Marks, px: Callable[[float], float]) -> None:
        super().__init__()
        self._marks = marks
        self._px = px
        xs: list[float] = []
        ys: list[float] = []
        for shape in marks.shapes:
            if isinstance(shape, Rect):
                xs += [shape.x0, shape.x1]
                ys += [shape.y0, shape.y1]
            else:
                xs += [float(np.min(shape.xs)), float(np.max(shape.xs))]
                ys += [float(np.min(shape.ys)), float(np.max(shape.ys))]
        for lines in marks.lines:
            for a, b in lines.segments:
                xs += [a[0], b[0]]
                ys += [a[1], b[1]]
        finite_x = [v for v in xs if math.isfinite(v)] or [0.0, 1.0]
        finite_y = [v for v in ys if math.isfinite(v)] or [0.0, 1.0]
        left, right = min(finite_x), max(finite_x)
        low, high = min(finite_y), max(finite_y)
        self._bounds = QRectF(left, low, (right - left) or 1.0, (high - low) or 1.0)

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        return self._bounds

    def _pen(self, color: str, width_pt: float, style: LineStyle = LineStyle.SOLID) -> QPen:
        pen = QPen(QColor(color), self._px(width_pt))
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        if style in _QT_DASHES:
            pen.setDashPattern(_QT_DASHES[style])
        return pen

    def paint(self, painter: QPainter, *_args: Any) -> None:
        for shape in self._marks.shapes:
            fill = QColor(shape.fill)
            fill.setAlphaF(shape.fill_alpha)
            painter.setBrush(fill)
            painter.setPen(self._pen(shape.edge, shape.edge_pt))
            if isinstance(shape, Rect):
                painter.drawRect(
                    QRectF(shape.x0, shape.y0, shape.x1 - shape.x0, shape.y1 - shape.y0)
                )
            elif isinstance(shape, Polygon):
                path = QPainterPath()
                path.moveTo(float(shape.xs[0]), float(shape.ys[0]))
                for x, y in zip(shape.xs[1:].tolist(), shape.ys[1:].tolist(), strict=True):
                    path.lineTo(x, y)
                path.closeSubpath()
                painter.drawPath(path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for lines in self._marks.lines:
            painter.setPen(self._pen(lines.color, lines.width_pt, lines.style))
            for a, b in lines.segments:
                painter.drawLine(QPointF(*a), QPointF(*b))


class CellsItem(pg.GraphicsObject):  # type: ignore[misc]
    """The coloured cells of a heat map or its colour bar, as one image."""

    def __init__(self, cells: Cells) -> None:
        super().__init__()
        colors = np.ascontiguousarray(cells.colors)
        rows, columns = colors.shape[:2]
        # copy(): the image must not depend on the array's memory.
        self._image = QImage(
            colors.data, columns, rows, 3 * columns, QImage.Format.Format_RGB888
        ).copy()
        self._rect = QRectF(cells.x0, cells.y0, cells.x1 - cells.x0, cells.y1 - cells.y0)

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        return self._rect

    def paint(self, painter: QPainter, *_args: Any) -> None:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawImage(self._rect, self._image)


class CellTextItem(pg.GraphicsObject):  # type: ignore[misc]
    """The values in the cells of a heat map (all in one item: there can be hundreds)."""

    def __init__(self, text: CellText, font: QFont, em: float) -> None:
        super().__init__()
        self._text, self._font, self._em = text, font, em
        xs, ys = text.xs, text.ys
        self._rect = QRectF(
            float(np.min(xs)) - 0.5,
            float(np.min(ys)) - 0.5,
            float(np.ptp(xs)) + 1.0,
            float(np.ptp(ys)) + 1.0,
        )
        self.setZValue(5)

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        return self._rect

    def paint(self, painter: QPainter, *_args: Any) -> None:
        to_scene = self.sceneTransform()
        back, _ok = to_scene.inverted()
        painter.setTransform(back, True)  # the text is drawn upright, in pixels
        painter.setFont(self._font)
        metrics = QFontMetricsF(self._font)
        text = self._text
        widths = {t: metrics.horizontalAdvance(t) for t in set(text.texts)}
        down = CELL_BASELINE_EM * self._em
        color = None
        for x, y, t, c in zip(
            text.xs.tolist(), text.ys.tolist(), text.texts, text.colors, strict=True
        ):
            if c != color:
                color = c
                painter.setPen(QColor(c))
            at = to_scene.map(QPointF(x, y))
            painter.drawText(QPointF(at.x() - widths[t] / 2, at.y() + down), t)


@dataclass
class _Drawn:
    """What the last render put on the plot, for legend clicks and tooltips."""

    xy: list[tuple[XYSeriesData, Any]] = field(default_factory=list)
    """(series data, its main PlotDataItem)."""
    categories: list[CategoryData] = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    """Where each bar, box, violin, column or bin answers a hover."""
    legend_sources: dict[int, str] = field(default_factory=dict)
    """id(item) -> series source, for legend clicks."""
    survival: list[tuple[SurvivalCurveData, Any]] = field(default_factory=list)
    """(survival curve, its step PlotDataItem)."""
    entries: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """First source -> every series source, of a legend entry that stands for several."""
    curves: list[tuple[str, Any]] = field(default_factory=list)
    """(series source, the line item of its fitted curve)."""
    areas: list[tuple[str, Any]] = field(default_factory=list)
    """(series source, the item of a band or fill)."""


MAX_MEASURES = 6
"""How often the axes are laid out at most before their sizes are taken as final."""
MAX_PICTURE_PX = 8_000_000
"""While the zoom changes, a picture of the whole page is stretched up to this many pixels;
of a larger page only the part on screen is taken."""


class _Stretched(QWidget):
    """The page as it was drawn, stretched while the zoom changes: a picture of the whole of
    it, and one of the part on screen. It covers all of the view, as the graph behind it keeps
    its old size until the zoom has settled. The mouse goes to that graph."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.whole: QPixmap | None = None
        self.part: tuple[QPixmap, QRectF] | None = None
        """The picture of a part, and where it is as shares of the page."""
        self.page = QColor("white")
        self.place = QRect()
        """Where the page is in the view."""
        self.hide()

    def put(self, view: QRect, place: QRect) -> None:
        self.setGeometry(view)
        if place != self.place:
            self.place = place
            self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().color(QPalette.ColorRole.Window))
        place = self.place
        painter.fillRect(place, self.page)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.whole is not None:
            painter.drawPixmap(place, self.whole)
        if self.part is not None:
            picture, at = self.part
            w, h = place.width(), place.height()
            target = QRectF(
                place.x() + at.x() * w, place.y() + at.y() * h, at.width() * w, at.height() * h
            )
            painter.drawPixmap(target, picture, QRectF(picture.rect()))


class ChartView(QWidget):
    """A graph drawn from a spec and its plot data, as large as fits (or as
    :meth:`zoom_to` says)."""

    series_toggled = Signal(str, bool)
    """(series source, visible): a legend entry was clicked."""
    double_clicked = Signal(QPointF)
    """(position in this widget): a double-click, except on a name that can be edited."""
    label_activated = Signal(str)
    """(series source): the name of a legend entry was double-clicked (only when
    :attr:`labels_editable`); the entry may stand for more series than this one."""
    rendered = Signal()
    """The chart was drawn again (:meth:`render_chart`, or for a new size)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Graph")
        self.family = chart_font_family()
        self.font_info = chart_font_info("dejavu_sans")
        # The plot and, to its right, the legend (outside the data, like Prism).
        self.plot_widget = pg.GraphicsLayoutWidget(self)
        self.plot_widget.setAccessibleName("Graph")
        self.plot_item: pg.PlotItem = pg.PlotItem(
            axisItems={name: ChartAxis(name) for name in ("bottom", *SIDES)}
        )
        self.plot_item.hideAxis("right")
        self.plot_item.setMenuEnabled(False)
        self.plot_item.hideButtons()
        self.plot_item.vb.setMouseEnabled(False, False)
        self.plot_item.vb.disableAutoRange()
        self._grid_items: list[Any] = []
        self.break_lines = BreakLines(self.plot_item)
        self.break_lines.setVisible(False)
        # Our own title instead of pyqtgraph's (see ChartTitle), in the same place;
        # pyqtgraph's label is let go (setTitle must not be used).
        self.plot_item.layout.removeItem(self.plot_item.titleLabel)
        self.plot_item.titleLabel.setParentItem(None)
        self.title = ChartTitle(lambda h: self.plot_item.layout.setRowFixedHeight(0, h))
        self.title.setParentItem(self.plot_item)
        self.plot_item.titleLabel = self.title
        self.plot_item.layout.addItem(self.title, 0, 1)
        # No margin of pyqtgraph's own round the axes: the page padding is the export's.
        self.plot_item.layout.setContentsMargins(0, 0, 0, 0)
        self.plot_widget.ci.addItem(self.plot_item, 0, 0)
        self.legend = ChartLegend()
        self.legend.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.legend.sigSampleClicked.connect(self._on_legend_clicked)
        self._legend_shown = False
        self._legend_inside = False
        """The legend is a child of the plot's view box (not in the page layout)."""
        self._legend_plan: LegendLayout | None = None
        self._legend_records: list[tuple[Any, str, bool, bool]] = []
        """(item, series source, patch, clickable) of each legend entry, before the plan
        leaves some out."""
        self._legend_full: list[tuple[Run, ...]] = []
        """What each of these entries is called, before the plan shortens it."""
        self.labels_editable = False
        """The names in the legend can be edited: a double-click sends
        :attr:`label_activated`, and a tooltip says so."""
        self.plot_item.vb.sigResized.connect(self._position_inside_legend)
        self.p_text = QGraphicsTextItem()
        """A survival graph's P value, in a corner of the plot. A child of the plot item,
        not of the view box, so that text wider than the plot is not cut off (as on
        export)."""
        self.p_text.document().setDocumentMargin(0)
        self.p_text.setParentItem(self.plot_item)
        self.p_text.setZValue(1000)
        self.p_text.setVisible(False)
        self._p_corner: Corner | None = None
        self.plot_item.vb.sigResized.connect(self._position_p_text)
        self.annotations = AnnotationsItem(
            self.plot_widget.ci,
            self.page_frame,
            lambda: self._px(1.0),
            self._draw_annotation_text,
        )
        self.bands = AnnotationsItem(
            self.plot_widget.ci,
            self.page_frame,
            lambda: self._px(1.0),
            self._draw_annotation_text,
            behind=True,
        )
        for item in (self.annotations, self.bands):
            self.plot_item.vb.sigResized.connect(lambda *_args, item=item: item.update())
        self._xy_parts: _XYParts | None = None
        self.spec: ChartSpec | None = None
        self.data: ChartData | None = None
        self.layout_: AxesLayout | None = None
        self.fixed_zoom: float | None = None
        """The zoom asked for (1 = 96 pixels per inch); None: as large as fits."""
        self._held = False
        """The zoom is changing: :attr:`_stretched` is shown instead of the graph."""
        self._stretched = _Stretched(self)  # over the graph, under fields opened later
        self.scale = 1.0
        """Zoom of the page: widget pixels per page pixel at 96 dpi."""
        self.message = ""
        """Why nothing is drawn (an unsupported variant), or ""."""
        self._drawn = _Drawn()
        self._margins = (0.0, 0.0, 0.0)
        self._title_fit = (0.0, 0.0)
        """How much the plot is shrunk at its top and bottom so that a long Y axis title
        fits the page (:meth:`_fit_y_title`)."""
        self.corner: LetterCorner | None = None
        """What the letter of a layout covers of the page, in points."""
        self.least: PlotRoom | None = None
        """The room to leave round the plot at least, on a layout, to line it up with others
        (None: the graph is on its own)."""
        self.taken = (0.0, 0.0)
        """The shares of the page that the plot gives up for that, for its tick labels."""
        self._kept_free = (0.0, 0.0, 0.0, 0.0)
        """The room kept free round the plot and its axes for :attr:`least` and a long Y axis
        title: left, top, right, bottom, in pixels."""
        self._leaving_room = False
        self._y_lines: dict[str, tuple[tuple[Run, ...], ...]] = {}
        """The lines the title of each Y axis is drawn in (:meth:`_wrap_y_title`)."""
        for name in ("bottom", *SIDES):
            self._axis(name).on_overflow = self._update_margins
        self.plot_item.vb.sigResized.connect(self._fit_y_title)
        self.plot_widget.scene().sigMouseMoved.connect(self._on_mouse_moved)
        # When the pointer rests, Qt sends the view a tooltip event; the scene answers
        # it by hiding any tooltip that no graphics item set, i.e. ours. Answer it here.
        self.plot_widget.viewport().installEventFilter(self)
        self.plot_widget.scene().sigMouseClicked.connect(self._on_scene_clicked)

    # --- layout ----------------------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._resized()

    def _resized(self) -> None:
        if self._held:
            self._stretched.put(self.rect(), self._page_place())
            return
        old = self.scale
        self._fit()
        if self.spec is not None and not math.isclose(old, self.scale, rel_tol=1e-3):
            self._redraw()

    def _page_place(self) -> QRect:
        """Where the page goes in the widget: as large as fits, or as the zoom says."""
        spec = self.spec
        width, height = max(1, self.width()), max(1, self.height())
        if self.fixed_zoom is not None and spec is not None:
            full_w, full_h = page_px(spec)
            w, h = max(1, round(full_w * self.fixed_zoom)), max(1, round(full_h * self.fixed_zoom))
        else:
            aspect = spec.aspect if spec is not None else 3 / 2
            if width / height > aspect:
                w, h = round(height * aspect), height
            else:
                w, h = width, round(width / aspect)
        return QRect((width - w) // 2, (height - h) // 2, w, h)

    def _fit(self) -> None:
        """Put the page in the widget and work out the zoom."""
        if self.width() <= 0 or self.height() <= 0:
            return
        place = self._page_place()
        self.plot_widget.setGeometry(place)
        if self.spec is not None:
            self.scale = place.width() / page_px(self.spec)[0]

    # --- for the zoom of the page (ui/page_zoom.py, ZoomedPage) -----------------------

    @property
    def zoom_canvas(self) -> QWidget:
        return self.plot_widget  # type: ignore[no-any-return]

    @property
    def zoom_margin(self) -> int:
        return 0

    @property
    def zoom_share(self) -> float:
        """The zoom now: 1 at 96 pixels per inch."""
        spec = self.spec
        return self._page_place().width() / page_px(spec)[0] if spec is not None else 1.0

    def full_size(self) -> QSizeF | None:
        """The page in pixels at 100% (None: no graph)."""
        return QSizeF(*page_px(self.spec)) if self.spec is not None else None

    def page_rect(self) -> QRectF:
        """The page in this widget."""
        return QRectF(self._page_place())

    def zoom_to(self, share: float | None, size: QSize, *, hold: bool = False) -> None:
        """Show the page at ``share`` (None: as large as fits) in a widget of ``size``. With
        ``hold`` the last picture is stretched until :meth:`settle_zoom`."""
        if hold and not self._held and self.spec is not None:
            self._take_picture()
            self._held = True
        self.fixed_zoom = share
        self.resize(size)
        self._resized()
        self._stretched.setVisible(self._held)

    def settle_zoom(self) -> None:
        """Draw the graph at the zoom reached."""
        if not self._held:
            return
        self._held = False
        self._resized()
        self._stretched.hide()
        self._stretched.part = None
        if self._is_small():
            self._stretched.whole = None  # taken again when the zoom changes

    def scrolled(self) -> None:
        """Another part of the page is on screen (Qt draws only that)."""

    def _is_small(self) -> bool:
        """Whether a picture of the whole page is taken."""
        ratio = self.devicePixelRatioF()
        plot = self.plot_widget
        return bool(plot.width() * plot.height() * ratio * ratio <= MAX_PICTURE_PX)

    def _take_picture(self) -> None:
        stretched, plot = self._stretched, self.plot_widget
        assert self.spec is not None
        stretched.page = QColor(self.spec.palette.page)
        w, h = plot.width(), plot.height()
        if self._is_small():
            stretched.whole, stretched.part = plot.grab(), None
            return
        shown = plot.visibleRegion().boundingRect()
        if not shown.isEmpty():
            at = QRectF(shown.x() / w, shown.y() / h, shown.width() / w, shown.height() / h)
            stretched.part = (plot.grab(shown), at)

    def _px(self, points: float) -> float:
        """``points`` in widget pixels at the current zoom."""
        return points_to_px(points) * self.scale

    def _font_pt(self, points: float) -> float:
        """A Qt point size that draws ``points`` of the page at the current zoom: Qt
        turns points into pixels with the screen's logical dpi, the page with 96."""
        dpi = self.logicalDpiY() or SCREEN_DPI
        return points * self.scale * SCREEN_DPI / dpi

    # --- rendering -------------------------------------------------------------------

    def render_chart(
        self,
        spec: ChartSpec,
        data: ChartData | None,
        corner: LetterCorner | None = None,
        least: PlotRoom | None = None,
        taken: tuple[float, float] = (0.0, 0.0),
    ) -> None:
        """Draw ``spec`` with ``data`` (None: the frame and titles only), its Y axis out of
        ``corner`` (points). On a layout it leaves the room ``least``, and its tick labels fit
        a plot that gives up the shares ``taken`` of the page
        (:mod:`curvis.charts.line_up`)."""
        self.corner, self.taken = corner, taken
        if (least is None) != (self.least is None):
            self._free_room()
        self.least = least
        if data is not None:
            spec = spec.looked_up(data.anchored)
        page_changed = self.spec is None or self.spec.page_size_cm != spec.page_size_cm
        if not self._held:
            self._stretched.whole = None  # of what was shown before
        self.spec, self.data = spec, data
        if page_changed:
            self._fit()
        xy = spec.variant in XY_VARIANTS
        parts = self._xy_parts
        if xy and data is not None and parts is not None and parts.key == _xy_key(spec, data):
            layout, plan = self._layouts(spec, data)
            # A legend inside the plot may have to move to another corner.
            if plan == self._legend_plan and parts.broken == has_break(layout):
                self.layout_ = layout
                self._update_xy(spec, warp_data(data, layout))
                self._apply_layout(spec, self.layout_)
                self._start_titles()
                self._fit_y_title()
                self._show_annotations()
                return
        self._redraw()

    def make_room(self, least: PlotRoom | None) -> None:
        """Leave the room ``least`` round the plot of the graph shown."""
        if (least is None) != (self.least is None):
            self._free_room()
        self.least = least
        self._start_titles()
        self._fit_y_title()

    def forget(self) -> None:
        """Do not draw the graph shown again for a new size: another one comes next."""
        self.spec = None
        self._xy_parts = None

    def _layouts(
        self, spec: ChartSpec, data: ChartData | None
    ) -> tuple[AxesLayout, LegendLayout | None]:
        """The axes and the legend (None: no legend) of ``spec`` drawing ``data``."""
        self._legend_full = legend_names(spec, data) if self._legend_wanted(spec) else []
        return graph_layout(spec, data, self._legend_full, self.taken)

    def _redraw(self) -> None:
        spec, data = self.spec, self.data
        assert spec is not None
        self._xy_parts = None
        plot = self.plot_item
        plot.clear()
        self.legend.clear()
        self._legend_records = []
        self._show_legend(False)
        self._drawn = _Drawn()
        self.message = ""
        colors = spec.palette
        self.font_info = chart_font_info(spec.font)
        self.family = chart_font_family(spec.font)
        self.layout_, self._legend_plan = self._layouts(spec, data)
        self._style(spec, colors)
        if data is not None:
            shown = warp_data(data, self.layout_)  # display coordinates on a broken axis
            if spec.variant in XY_VARIANTS:
                self._draw_xy(spec, shown, colors)
            elif spec.family is ChartFamily.BAR:
                self._draw_categories(spec, data, colors)
            elif spec.family is ChartFamily.HEAT_MAP:
                self._draw_heat_map(spec, data)
            elif spec.variant is ChartVariant.KAPLAN_MEIER:
                self._draw_survival(spec, shown)
            else:
                self.message = UNSUPPORTED
        self._fill_legend()
        self._place_legend()
        self._show_p_text(spec, data)
        self._apply_layout(spec, self.layout_)
        self._fill_page()
        self._fit_y_title()
        self._show_annotations()

    def _show_annotations(self) -> None:
        if self.fixed_zoom is not None:
            self.measure_axes()
        self.draw_annotations(self.spec)
        self.rendered.emit()

    def draw_annotations(self, spec: ChartSpec | None) -> None:
        """Draw the annotations of ``spec`` over (and its bands behind) the graph shown."""
        page = self.plot_widget.ci.geometry()
        self.annotations.set_spec(spec, page)
        self.bands.set_spec(spec, page)

    def measure_axes(self) -> None:
        """Lay out the axes that are not on screen. An axis works out the room for its tick
        labels while it is painted, and Qt does not paint what is scrolled out of view."""
        plot = self.plot_item
        for _ in range(MAX_MEASURES):
            self.plot_widget.ci.layout.activate()
            plot.layout.activate()
            plot.vb.prepareForPaint()
            axes = [self._axis(name) for name in ("bottom", *SIDES)]
            axes = [axis for axis in axes if axis.isVisible() and axis.picture is None]
            if not axes:
                return
            for axis in axes:
                nowhere = QPicture()  # must outlive the painter
                painter = QPainter(nowhere)
                axis.paint(painter, None, None)
                painter.end()

    def page_frame(self) -> PageFrame | None:
        """Where the plot is on the page now, for the annotations (None: nothing drawn)."""
        px = self._px(1.0)
        page = self.plot_widget.ci.geometry()
        plot = self.plot_item.vb.sceneBoundingRect()
        if self.layout_ is None or not px or plot.width() <= 0 or plot.height() <= 0:
            return None
        return PageFrame(
            (page.width() / px, page.height() / px),
            Box(plot.left() / px, plot.top() / px, plot.right() / px, plot.bottom() / px),
            self.layout_,
        )

    def _draw_annotation_text(self, painter: QPainter, line: TextLine, scale: float) -> None:
        fonts = RunFonts(self.family, self._font_pt(line.size), self._px(line.size))
        x = line.x * scale
        if line.align.share:
            x -= line.align.share * place_line(line.runs, fonts.measure)[1] * fonts.em
        fonts.draw(painter, line.runs, x, line.y * scale)

    @property
    def annotation_canvas(self) -> QWidget:
        """For the annotation editor (:class:`~curvis.charts.render_qt.annotation_editor.
        AnnotationHost`): the widget with the mouse and the keyboard."""
        return self.plot_widget  # type: ignore[no-any-return]

    @property
    def annotation_layer(self) -> Any:
        return self.plot_widget.ci

    @property
    def annotation_px(self) -> float:
        return self._px(1.0)

    def annotation_width(self, annotation: Annotation) -> float:
        """The width of the widest line of the text of ``annotation``, in points on the page."""
        if self.spec is None:
            return 0.0
        size = text_size(self.spec, annotation.style)
        fonts = RunFonts(self.family, self._font_pt(size), self._px(size))
        widths = [place_line(line, fonts.measure)[1] for line in text_lines(annotation)]
        return max(widths, default=0.0) * size

    def page_point(self, position: QPointF) -> tuple[float, float]:
        """A place in this widget, in points on the page."""
        scene = self.plot_widget.mapToScene((position - self.plot_widget.pos()).toPoint())
        px = self._px(1.0)
        return scene.x() / px, scene.y() / px

    def part_at(self, position: QPointF) -> ChartPart:
        """What is at ``position`` in this widget: an axis with its line, labels and title,
        the graph title, or the graph."""
        if self.spec is None:
            return ChartPart.GRAPH
        scene = self.plot_widget.mapToScene((position - self.plot_widget.pos()).toPoint())
        if self._legend_shown and self.legend.sceneBoundingRect().contains(scene):
            return ChartPart.GRAPH
        if self.title.isVisible() and self.title.sceneBoundingRect().contains(scene):
            return ChartPart.TITLE
        plot = self.plot_item.vb.sceneBoundingRect()
        bar = self.layout_.color_bar if self.layout_ is not None else None
        if bar is not None and plot.top() <= scene.y() <= plot.bottom():
            across = self.plot_item.vb.mapSceneToView(scene).x()
            if bar[0] <= across and scene.x() <= plot.right():
                return ChartPart.COLOR_BAR
        left = plot.left() + AXIS_REACH_PX - scene.x()
        below = scene.y() - plot.bottom() + AXIS_REACH_PX
        reach = LABEL_REACH_PX
        on_x = below > 0 and scene.x() < plot.right() + reach
        on_x &= scene.y() <= self.plot_item.getAxis("bottom").sceneBoundingRect().bottom()
        on_y = left > 0 and plot.top() - reach < scene.y()
        on_y &= scene.x() >= self.plot_item.getAxis("left").sceneBoundingRect().left()
        y_part = ChartPart.Y_AXIS
        if self.spec.has_right_axis and scene.x() > plot.center().x():
            left = scene.x() - plot.right() + AXIS_REACH_PX  # the axis on the right
            on_y = left > 0 and plot.top() - reach < scene.y()
            on_y &= scene.x() <= self.plot_item.getAxis("right").sceneBoundingRect().right()
            heat = self.spec.family is ChartFamily.HEAT_MAP
            y_part = ChartPart.COLOR_BAR if heat else ChartPart.Y2_AXIS
        if on_x and (not on_y or below >= left):
            return ChartPart.X_AXIS
        return y_part if on_y and scene.y() < plot.bottom() + reach else ChartPart.GRAPH

    def series_at(self, position: QPointF) -> tuple[str, ...]:
        """The sources of the series at ``position`` in this widget: the one whose symbol,
        line, error bar, fitted curve, bar or box is nearest within reach, else whose band or
        fill is there, or those a legend entry stands for. Empty away from any."""
        if self.spec is None:
            return ()
        scene = self.plot_widget.mapToScene((position - self.plot_widget.pos()).toPoint())
        if self._legend_shown and self.legend.sceneBoundingRect().contains(scene):
            return self._legend_series_at(scene)
        vb = self.plot_item.vb
        if not vb.sceneBoundingRect().contains(scene):
            return ()
        origin, unit = vb.mapViewToScene(QPointF(0, 0)), vb.mapViewToScene(QPointF(1, 1))
        sx, sy = unit.x() - origin.x(), unit.y() - origin.y()

        def reach(x: Any, y: Any) -> tuple[Any, Any]:
            """Plot coordinates as pixels from the pointer."""
            return origin.x() + x * sx - scene.x(), origin.y() + y * sy - scene.y()

        styles = {s.source: s for s in self.spec.series}
        symbols: list[tuple[float, str]] = []
        lines: list[tuple[float, str]] = []
        for series, item in self._drawn.xy:
            if not item.isVisible():
                continue
            style = styles[series.source]
            x, y = reach(series.px, series.py)
            if item.opts["symbol"] is not None:
                # From the edge of a symbol larger than the reach
                edge = max(0.0, self._px(style.size) / 2 - HOVER_RADIUS_PX)
                at = (x, y) if series.dots_x is None else reach(series.dots_x, series.dots_y)
                symbols.append((_nearest(np.hypot(*at) - edge), series.source))
            if item.opts["pen"] is not None:
                lines.append((_nearest(_segment_distances(x, y)), series.source))
            if not shows_band(self.spec, style):
                _x, low = reach(series.px, series.py - np.nan_to_num(series.err_low))
                _x, high = reach(series.px, series.py + np.nan_to_num(series.err_high))
                past = np.maximum(np.minimum(low, high), -np.maximum(low, high))
                lines.append((_nearest(np.hypot(x, np.maximum(past, 0.0))), series.source))
        steps = [(curve.source, item) for curve, item in self._drawn.survival]
        for source, item in self._drawn.curves + steps:
            px, py = item.getData() if item.isVisible() else (None, None)
            if px is not None:
                lines.append((_nearest(_segment_distances(*reach(px, py))), source))
        for hit in self._drawn.hits:
            x0, y0 = reach(hit.x0, hit.y0)
            x1, y1 = reach(hit.x1, hit.y1)
            away = max(min(x0, x1), -max(x0, x1), 0.0), max(min(y0, y1), -max(y0, y1), 0.0)
            symbols.append((math.hypot(*away), hit.source))
        for found in (symbols, lines):  # a symbol is on top of the lines through it
            distance, source = min(found, key=lambda f: f[0], default=(math.inf, ""))
            if distance <= HOVER_RADIUS_PX:
                return (source,)
        for source, item in reversed(self._drawn.areas):
            if item.isVisible() and item.contains(item.mapFromScene(scene)):
                return (source,)
        return ()

    def _legend_series_at(self, scene: QPointF) -> tuple[str, ...]:
        for source, (sample, label) in zip(self.label_sources(), self.legend.items, strict=False):
            row = sample.sceneBoundingRect() | label.sceneBoundingRect()
            if row.contains(scene):
                return self._drawn.entries.get(source, (source,))
        return ()

    def from_page(self, point: tuple[float, float]) -> QPointF:
        """A place on the page (in points) in this widget's coordinates."""
        px = self._px(1.0)
        return self._from_scene(QPointF(point[0] * px, point[1] * px))

    def _fill_page(self) -> None:
        """Size the graph's layout to the page again. pyqtgraph sizes it only when the
        view is resized, and Qt keeps it at least as big as its items' minimum sizes at
        that moment. When the page shrinks on screen (a smaller page, a narrower
        panel), _fit resizes the view while the axes, title and legend still have the
        sizes of the old zoom, so the layout stayed too big and the page was cropped."""
        view = self.plot_widget
        view.ci.setGeometry(QRectF(view.range))

    def _style(self, spec: ChartSpec, colors: ColorScheme) -> None:
        widget, plot = self.plot_widget, self.plot_item
        ink = QColor(colors.ink)
        widget.setBackground(QColor(colors.page))
        self._set_margins()
        self._start_titles()
        self._y_lines = {}  # the Y axis titles on one line, as set below
        widget.ci.setSpacing(0)
        styles = spec.text_styles
        tick_font = styled_font(self.family, styles.tick_labels, self._font_pt(spec.tick_pt))
        title_style = styles.axis_titles
        label_font = styled_font(self.family, title_style, self._font_pt(spec.axis_title_pt))
        label_css = {
            "font-size": f"{self._font_pt(spec.axis_title_pt):.3f}pt",
            "font-family": self.family,
            "font-weight": "bold" if title_style.bold else "normal",
            "font-style": "italic" if title_style.italic else "normal",
        }
        title_font = styled_font(self.family, styles.title, self._font_pt(spec.title_pt))
        formatted = is_formatted(spec.title_runs)
        if formatted:
            # The runs carry the style: the base font is regular.
            title_font = chart_font(self.family)
            title_font.setPointSizeF(self._font_pt(spec.title_pt))
        self.title.set_title(
            spec.title,
            title_font,
            ink,
            self._px(spec.title_pt),
            self._px(TITLE_PAD_PT),
            self.font_info,
            runs=with_style(spec.title_runs, styles.title.bold, styles.title.italic),
            fonts=(
                RunFonts(self.family, self._font_pt(spec.title_pt), self._px(spec.title_pt))
                if formatted
                else None
            ),
        )
        tick_px = self._px(spec.tick_length_pt)
        tick = max(1, round(tick_px)) if tick_px > 0 else 0
        # pyqtgraph's tickLength is how far ticks reach out of the plot (negative: into
        # it); ChartAxis draws the inner half of ticks across.
        direction = spec.tick_direction
        if direction is TickDirection.IN:
            tick = -tick
        elif direction is TickDirection.ACROSS:
            tick = max(1, round(tick_px / 2)) if tick_px > 0 else 0
        shown_axes = {"bottom": spec.x_axis, "left": spec.y_axis}
        if spec.has_right_axis:
            shown_axes["right"] = spec.y2_axis
        plot.showAxis("right", spec.has_right_axis)
        broken = any(axis_spec.has_break for axis_spec in shown_axes.values())
        # As on export: lines with square ends and corners, ticks with flat ends (pyqtgraph
        # pens have round ones, which show on thick lines).
        line_pen = pg.mkPen(ink, width=self._px(spec.axis_width_pt))
        line_pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        line_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        tick_pen = QPen(line_pen)
        tick_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        # A heat map has no axis lines: its frame is drawn round the cells and the colour bar.
        lines = spec.family is not ChartFamily.HEAT_MAP
        box = spec.frame is Frame.BOX and lines and not broken
        plot.vb.setBorder(line_pen if box else None)
        for name, axis_spec in shown_axes.items():
            axis = plot.getAxis(name)
            axis.setPen(line_pen)
            axis.setTickPen(tick_pen)
            axis.setTextPen(pg.mkPen(ink))
            axis.setTickFont(tick_font)
            axis.label.setFont(label_font)
            axis.em = self._px(spec.tick_pt)
            axis.tick_fonts = RunFonts(self.family, self._font_pt(spec.tick_pt), axis.em)
            axis.title_em = self._px(spec.axis_title_pt)
            axis.ascent_em = self.font_info.ascent_em
            axis.descent_em = self.font_info.descent_em
            axis.setLabel(axis_spec.title or None, color=colors.ink, **label_css)
            if is_formatted(axis_spec.title_runs):
                runs = with_style(axis_spec.title_runs, title_style.bold, title_style.italic)
                fonts = RunFonts(
                    self.family, self._font_pt(spec.axis_title_pt), self._px(spec.axis_title_pt)
                )
                axis.label.set_runs(one_line(runs), fonts, ink, self.font_info)
            else:
                axis.label.set_runs(())
            axis.label_gap = self._px(LABEL_PAD_PT)
            axis.setLogMode(False)  # plot coordinates are log10 already; ticks come from us
            axis._curvis_ticks = None
            axis.ticks_across = direction is TickDirection.ACROSS
            axis.ticks_drawn = tick_px > 0
            # BreakLines draws the lines of a graph with a break (set in _apply_layout).
            axis.line_drawn = lines and spec.frame is not Frame.BOX and not broken
            axis.setStyle(
                showValues=axis_spec.show_labels,
                tickLength=tick,
                tickAlpha=255,  # minor ticks too are solid ink, as on export
                tickTextOffset=max(1, round(self._px(TICK_LENGTH_PT) * 0.8)),
                # Draw every label, as on export: the ticks are already thinned to what
                # fits (curvis.charts.axes), and a label may reach past the axis end.
                hideOverlappingLabels=10_000,
                textFillLimits=[(0, 1.0)],
            )
            axis.resizeEvent()
        plot.showGrid(False, False)
        self.legend.opts["labelTextSize"] = f"{self._font_pt(spec.legend_pt):.3f}pt"
        self.legend.setLabelTextColor(colors.ink)

    def _axis(self, name: str) -> ChartAxis:
        axis = self.plot_item.getAxis(name)
        assert isinstance(axis, ChartAxis)
        return axis

    def _set_margins(self) -> None:
        """The page padding, plus room for tick labels that reach past the plot where
        nothing else (the Y axis, the legend, the title) gives them room."""
        pad = self._px(PAGE_PAD_PT)
        left, top, right = self._margins
        right += pad
        plan = self._legend_plan
        if self._legend_shown and plan is not None and plan.place is LegendPlace.RIGHT:
            right = 0.0  # all the room goes between the plot and the legend (_place_legend)
        self.plot_widget.ci.setContentsMargins(pad + left, pad + top, right, pad)

    def _update_margins(self) -> None:
        if self.spec is None:
            return
        bottom, left_axis = self._axis("bottom"), self._axis("left")
        over, right_width = left_axis.overflow[0], 0.0
        if self.spec.has_right_axis:
            right_axis = self._axis("right")
            over, right_width = max(over, right_axis.overflow[0]), right_axis.width()
        before, after = bottom.overflow
        above = self.title.size().height() if self.title.isVisible() else 0.0
        wanted = (
            max(0.0, before - left_axis.width()),
            max(0.0, over - above),
            max(0.0, after - right_width),
        )
        # Grow at once, shrink only by more than a pixel: the room changes the plot's
        # width, which moves the labels a little.
        pairs = list(zip(wanted, self._margins, strict=True))
        if not any(a > b + 0.01 or a < b - 1.0 for a, b in pairs):
            return
        self._margins = wanted
        self._set_margins()
        self._place_legend()

    def _fit_y_title(self, *_args: Any) -> None:
        """Make the Y axis title fit the page, as on export: one longer than the page
        is high is broken into lines no longer than the plot is high
        (:meth:`_wrap_y_title`); a shorter one longer than the plot shrinks the plot so
        that the title, centred on it, fits (:func:`~curvis.charts.axes.fit_centred_title`).
        The room goes round the plot item, so the graph title moves down with the plot
        and a legend below it stays where it is. With a Y axis on each side, both titles
        get the room they need. The left axis stays out of :attr:`corner`, too."""
        if self.least is not None:
            self._leave_room()
            return
        top, bottom = self._title_fit
        wanted = (0.0, 0.0)
        for name in SIDES:
            axis = self._side_axis(name)
            label = self._axis(name).label
            if self.spec is None or axis is None or not axis.title or not label.isVisible():
                continue
            plot = self.plot_item.vb.sceneBoundingRect()
            page = self.plot_widget.ci.geometry()
            pad = self._px(PAGE_PAD_PT)
            start, end = plot.top() - top, plot.bottom() + bottom  # before any shrinking
            covered = self._px(self.corner.height) if self.corner and name == "left" else 0.0
            room = (page.top() + max(pad, covered), page.bottom() - pad)
            # As high as the plot is when _clear_corner has made room for the corner.
            self._wrap_y_title(name, axis, room[1] - room[0], end - max(start, room[0]))
            length = label.boundingRect().width()  # turned: its width is its height
            centre = (start + end) / 2
            found = fit_centred_title(
                (start, end), (centre - length / 2, centre + length / 2), room
            )
            wanted = (max(wanted[0], found[0]), max(wanted[1], found[1]))
        wanted = (max(wanted[0], self._clear_corner()), wanted[1])
        if all(abs(a - b) < 0.5 for a, b in zip(wanted, self._title_fit, strict=True)):
            return
        self._title_fit = wanted
        self.plot_item.layout.setContentsMargins(0, wanted[0], 0, wanted[1])

    # --- in line with the other graphs of a layout ---------------------------------------

    def _start_titles(self) -> None:
        """Start the axis titles as far from the plot as :attr:`least` says."""
        for name in ("bottom", *SIDES):
            start = getattr(self.least, f"{name}_title", None) or 0.0
            axis = self._axis(name)
            if axis.title_start != start * self._point:
                axis.title_start = start * self._point
                axis._adjustSize()
                axis.resizeEvent()

    @property
    def _point(self) -> float:
        """Pixels per point, of the page as wide as it is (:meth:`_px` goes by whole pixels)."""
        if self.spec is None:
            return 1.0
        return float(self.plot_widget.width() / (self.spec.page_size_cm[0] / CM_PER_INCH * 72))

    def _free_room(self) -> None:
        """Keep no room free round the plot."""
        self._kept_free = (0.0, 0.0, 0.0, 0.0)
        self._title_fit = (0.0, 0.0)
        self.plot_item.layout.setContentsMargins(0, 0, 0, 0)

    def _leave_room(self) -> PlotRoom:
        """Give the plot exactly the room :attr:`least`, or what the graph needs if that is
        more, as the export does (``render_mpl.figure``). Returns what it needs."""
        if self._leaving_room or self.spec is None or self.least is None:
            return NO_ROOM
        self._leaving_room = True
        try:
            for _ in range(4):  # a title in more lines takes more room
                # Qt makes it larger than the view when its parts need more room for a moment,
                # as after a zoom, and leaves it so.
                if self.plot_widget.ci.geometry() != self.plot_widget.viewRect():
                    self.plot_widget.ci.setGeometry(self.plot_widget.viewRect())
                self.plot_widget.ci.layout.activate()
                self.plot_item.layout.activate()
                own, room = self._rooms(self.least)
                kept = tuple(max(0.0, r - n) for r, n in zip(room, own[1], strict=True))
                if all(abs(a - b) < 0.01 for a, b in zip(kept, self._kept_free, strict=True)):
                    break
                self._kept_free = (kept[0], kept[1], kept[2], kept[3])
                self.plot_item.layout.setContentsMargins(*kept)
            return own[0]
        finally:
            self._leaving_room = False

    def _rooms(self, least: PlotRoom) -> tuple[tuple[PlotRoom, tuple[float, ...]], list[float]]:
        """What the graph needs round its plot in points, the same with the axis titles where
        they are now, in pixels, and the room to leave, in pixels."""
        point = self._point
        page, plot = self.plot_widget.ci.geometry(), self.plot_item.vb.sceneBoundingRect()
        now = (
            plot.left() - page.left(),
            plot.top() - page.top(),
            page.right() - plot.right(),
            page.bottom() - plot.bottom(),
        )
        left, top, right, bottom = (a - b for a, b in zip(now, self._kept_free, strict=True))
        asked = [v * point for v in (least.left, least.top, least.right, least.bottom)]
        ends = max(top, asked[1]), max(bottom, asked[3])
        shrink = self._title_shrink(page.height(), *ends)
        needed, given = fitted_ends((top, bottom), (asked[1], asked[3]), shrink)
        starts = {name: self._axis(name).own_title_start for name in ("bottom", *SIDES)}
        moved = {
            name: max(0.0, self._axis(name).title_start - start) if start is not None else 0.0
            for name, start in starts.items()
        }
        room = PlotRoom(
            (left - moved["left"]) / point,
            needed[0] / point,
            (right - moved["right"]) / point,
            (needed[1] - moved["bottom"]) / point,
            **{f"{n}_title": s / point if s is not None else None for n, s in starts.items()},
        )
        return (room, (left, top, right, bottom)), [
            max(left, asked[0]), given[0], max(right, asked[2]), given[1],
        ]  # fmt: skip

    def _title_shrink(
        self, height: float, top: float, bottom: float
    ) -> Callable[[float, float], tuple[float, float]]:
        """How much the plot has to shrink over and under it for its Y axis titles and for
        :attr:`corner`, given the room there, all in pixels. The titles are broken into lines
        for the room ``top`` and ``bottom``."""
        pad = self._px(PAGE_PAD_PT)
        titles: list[tuple[float, float]] = []
        for name in SIDES:
            axis = self._side_axis(name)
            label = self._axis(name).label
            if axis is None or not axis.title or not label.isVisible():
                continue
            covered = self._px(self.corner.height) if self.corner and name == "left" else 0.0
            free = max(pad, covered)
            self._wrap_y_title(name, axis, height - pad - free, height - bottom - max(top, free))
            titles.append((label.boundingRect().width(), free))  # turned: its width is its height
        corner = self._over_corner()

        def shrink(over: float, under: float) -> tuple[float, float]:
            start, end = over, height - under
            middle = (start + end) / 2
            high, low = corner(over, end - start), 0.0
            for length, free in titles:
                found = fit_centred_title(
                    (start, end), (middle - length / 2, middle + length / 2), (free, height - pad)
                )
                high, low = max(high, found[0]), max(low, found[1])
            return high, low

        return shrink

    @property
    def needed(self) -> PlotRoom:
        """The room the graph needs round its plot by itself, in points, while it is drawn to
        line up with others (:attr:`least`)."""
        return self._leave_room()

    def _clear_corner(self) -> float:
        """How much lower the plot has to start so that the labels of the left axis, and its
        title in several lines, stay out of :attr:`corner`
        (:func:`~curvis.charts.axes.clear_corner`)."""
        page, plot = self.plot_widget.ci.geometry(), self.plot_item.vb.sceneBoundingRect()
        top = plot.top() - self._title_fit[0]
        height = plot.bottom() + self._title_fit[1] - top
        return self._over_corner()(top - page.top(), height)

    def _over_corner(self) -> Callable[[float, float], float]:
        """:meth:`_clear_corner`, given the room over the plot and its height."""
        if self.corner is None or self.spec is None:
            return lambda _top, _height: 0.0
        page = self.plot_widget.ci.geometry()
        axis = self._axis("left")
        left = self.plot_item.vb.sceneBoundingRect().left()
        if self.spec.y_axis.show_labels and not axis.blank:
            left = axis.sceneBoundingRect().left()
            if self.spec.y_axis.title and axis.label.isVisible():
                left += axis.label.boundingRect().height()  # turned: its height is its width
        if self.spec.y_axis.title and len(self._y_lines.get("left", ())) > 1:
            left = page.left()  # they are as long as the plot is high
        corner, start = self.corner.scaled(self._px(1.0)), left - page.left()
        reach = axis.overflow[0]
        return lambda top, height: clear_corner(corner, start, top - reach, height)

    def _side_axis(self, name: str) -> AxisSpec | None:
        """The spec of the Y axis on side ``name`` (None: the graph draws none there)."""
        if self.spec is None:
            return None
        if name == "left":
            return self.spec.y_axis
        return self.spec.y2_axis if self.spec.has_right_axis else None

    def _wrap_y_title(self, name: str, axis_spec: AxisSpec, room: float, plot: float) -> None:
        """Break the title of the Y axis on side ``name`` into lines no longer than
        ``plot`` pixels when it is longer than ``room`` (the page's height less its
        padding), as the export does
        (``render_mpl.figure``); else draw it on one line, as :meth:`_style` set it."""
        spec = self.spec
        assert spec is not None
        style = spec.text_styles.axis_titles
        runs = with_style(axis_spec.title_runs, style.bold, style.italic)
        fonts = RunFonts(
            self.family, self._font_pt(spec.axis_title_pt), self._px(spec.axis_title_pt)
        )
        whole = one_line(runs)
        lines: tuple[tuple[Run, ...], ...] = (whole,)
        if fonts.em and place_line(whole, fonts.measure)[1] * fonts.em > room:
            lines = wrap_runs(runs, plot / fonts.em, fonts.measure)
        if lines == self._y_lines.get(name, ()):
            return
        self._y_lines[name] = lines
        axis = self._axis(name)
        if len(lines) > 1:
            axis.label.set_lines(lines, fonts, QColor(spec.palette.ink), self.font_info)
        elif is_formatted(axis_spec.title_runs):
            axis.label.set_runs(lines[0], fonts, QColor(spec.palette.ink), self.font_info)
        else:
            axis.label.set_runs(())
        axis._updateWidth()
        axis.resizeEvent()

    def _legend_wanted(self, spec: ChartSpec) -> bool:
        return spec.show_legend and any(s.in_legend for s in spec.series)

    def _add_legend_entry(
        self, item: Any, source: str, patch: bool = False, clickable: bool = True
    ) -> None:
        """List ``item`` in the legend (:meth:`_fill_legend` makes the entries)."""
        self._legend_records.append((item, source, patch, clickable))

    def _fill_legend(self) -> None:
        """The legend's entries as the plan has them: its text size, the names
        shortened, and the entries that do not fit counted in a last one."""
        self.legend.clear()
        plan = self._legend_plan
        if plan is None or not self._legend_shown:
            return
        em = self._px(plan.text_size)
        self.legend.opts["labelTextSize"] = f"{self._font_pt(plan.text_size):.3f}pt"
        entries = [
            (item, runs, patch, clickable)
            for (item, _source, patch, clickable), runs in zip(
                self._legend_records, plan.entries, strict=False
            )
        ]
        if plan.more:
            entries.append((pg.PlotDataItem(pen=None), (Run(plan.more_text),), False, False))
        for item, runs, patch, clickable in entries:
            text = plain_text(runs)
            sample = LegendSample(item, LEGEND_SAMPLE_EM * em, LEGEND_ROW_EM * em, patch)
            self.legend.addItem(sample, "")
            _sample, label = self.legend.items[-1]
            legend_style = self.spec.text_styles.legend if self.spec else TextStyle()
            label.item.setFont(chart_font(self.family, legend_style.bold, legend_style.italic))
            label.item.document().setDocumentMargin(0)
            label.setText(
                html.escape(text),  # drawn as typed: setText takes HTML
                size=self.legend.opts["labelTextSize"],
                bold=legend_style.bold,
                italic=legend_style.italic,
            )
            label.text = text
            if is_formatted(runs):
                self._format_label(
                    label, with_style(runs, legend_style.bold, legend_style.italic), plan.text_size
                )
            if not clickable:
                sample.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.legend.layout.setHorizontalSpacing(LEGEND_GAP_EM * em)
        self.legend.layout.setVerticalSpacing(0)

    def _format_label(self, label: Any, runs: tuple[Run, ...], size: float) -> None:
        """Draw the legend entry ``label`` (pyqtgraph's, which shows the plain text) as
        ``runs``, in text of ``size`` points."""
        plain = label.item
        height = plain.boundingRect().height()
        line = plain.document().firstBlock().layout().lineAt(0)
        label.item = LegendText(
            label,
            runs,
            RunFonts(self.family, self._font_pt(size), self._px(size)),
            QColor(self.legend.labelTextColor()),
            height,
            line.y() + line.ascent(),
        )
        plain.setParentItem(None)
        label.updateMin()
        label.resizeEvent(None)
        label.updateGeometry()

    def _detach_legend(self) -> None:
        """Take the legend out of the page layout, or off the plot."""
        if self._legend_inside:
            self.legend.setParentItem(None)
            scene = self.legend.scene()
            if scene is not None:
                scene.removeItem(self.legend)
            self._legend_inside = False
        else:
            self.plot_widget.ci.removeItem(self.legend)

    def _place_legend(self) -> None:
        """Put the legend where the plan has it (curvis.charts.legend.graph_layout), as
        on export: right of the plot, under it in columns, or in a corner of the plot."""
        plan = self._legend_plan
        if not self._legend_shown or self.spec is None or plan is None:
            return
        em = self._px(plan.text_size)
        border, pad = LEGEND_BORDER_EM * em, self._px(PAGE_PAD_PT)
        layout = self.plot_widget.ci
        self._detach_legend()
        self.legend.setColumnCount(plan.columns)
        # Matplotlib's column spacing sits between a name and the next sample.
        for column in range(1, 2 * plan.columns - 1, 2):
            self.legend.layout.setColumnSpacing(column, LEGEND_COLUMN_GAP_EM * em)
        if plan.place is LegendPlace.INSIDE:
            # Matplotlib's border pad is the half row above the first name and below the
            # last (in the rows' height); left and right it is the legend's margin.
            self.legend.layout.setContentsMargins(border, 0, border, 0)
            self.legend.setParentItem(self.plot_item.vb)
            self.legend.setZValue(1000)
            self._legend_inside = True
        elif plan.place is LegendPlace.BELOW:
            self.legend.layout.setContentsMargins(border, 2 * pad, border, 0)
            layout.addItem(self.legend, 1, 0)
            layout.layout.setAlignment(self.legend, Qt.AlignmentFlag.AlignHCenter)
        else:
            # As Matplotlib's constrained layout: the legend's frame against the page
            # edge, and before it the room for tick labels that reach past the end of
            # the X axis, the plot's padding and the legend's (on both its sides); the
            # legend's own border left and right.
            overflow = self._margins[2]
            self.legend.layout.setContentsMargins(3 * pad + border + overflow, 0, border, 0)
            layout.addItem(self.legend, 0, 1)
            layout.layout.setAlignment(self.legend, Qt.AlignmentFlag.AlignTop)
        self.legend.updateSize()
        self._position_inside_legend()
        self._set_margins()

    def _show_p_text(self, spec: ChartSpec, data: ChartData | None) -> None:
        """A survival graph's P value in its corner, as on export (the legend's style)."""
        text = data.p_text if data is not None else ""
        if not text or spec.variant is not ChartVariant.KAPLAN_MEIER or self.layout_ is None:
            self.p_text.setVisible(False)
            self._p_corner = None
            return
        assert data is not None
        self._p_corner = p_text_corner(spec, data, self.layout_, self._legend_plan)
        font = styled_font(self.family, spec.text_styles.legend, self._font_pt(spec.legend_pt))
        self.p_text.setFont(font)
        self.p_text.setDefaultTextColor(QColor(spec.palette.ink))
        self.p_text.setPlainText(text)
        option = self.p_text.document().defaultTextOption()
        option.setAlignment(
            Qt.AlignmentFlag.AlignRight if self._p_corner.is_right else Qt.AlignmentFlag.AlignLeft
        )
        self.p_text.document().setDefaultTextOption(option)
        self.p_text.setVisible(True)
        self._position_p_text()

    def _position_p_text(self) -> None:
        """Put the P value in its corner, :data:`LEGEND_INSET_EM` from the plot's edges."""
        corner, spec = self._p_corner, self.spec
        if corner is None or spec is None or not self.p_text.isVisible():
            return
        size = self.p_text.boundingRect()
        vb = self.plot_item.vb
        box = vb.mapRectToParent(vb.boundingRect())
        inset = self._px(LEGEND_INSET_EM * spec.legend_pt)
        x = box.right() - inset - size.width() if corner.is_right else box.left() + inset
        y = box.top() + inset if corner.is_upper else box.bottom() - inset - size.height()
        self.p_text.setPos(x, y)

    def _position_inside_legend(self) -> None:
        """Put an inside legend in its corner of the plot, :data:`LEGEND_INSET_EM` from
        the plot's edges (Matplotlib's ``borderaxespad``)."""
        plan = self._legend_plan
        if not self._legend_inside or plan is None or plan.corner is None:
            return
        size = self.legend.layout.effectiveSizeHint(Qt.SizeHint.PreferredSize)
        box = self.plot_item.vb.boundingRect()
        inset = self._px(LEGEND_INSET_EM * plan.text_size)
        corner = plan.corner
        x = box.right() - inset - size.width() if corner.is_right else box.left() + inset
        y = box.top() + inset if corner.is_upper else box.bottom() - inset - size.height()
        self.legend.setGeometry(QRectF(x, y, size.width(), size.height()))

    def _draw_xy(self, spec: ChartSpec, data: ChartData, colors: ColorScheme) -> None:
        plot = self.plot_item
        legend = self._legend_plan is not None
        self._show_legend(legend)
        styles = {s.source: s for s in spec.series}
        assert self.layout_ is not None
        parts = _XYParts(_xy_key(spec, data), [], [], broken=has_break(self.layout_))
        if data.zero_line:
            zero = pg.InfiniteLine(
                pos=0.0, angle=0, pen=pg.mkPen(QColor(colors.ink), width=self._px(AXIS_WIDTH_PT))
            )
            zero.setZValue(-0.5)
            plot.addItem(zero)
        for curve in data.curves:
            style = styles.get(curve.series_source)
            if style is None:
                continue
            color = QColor(style.color)
            upper = lower = band = None
            if curve.show_band:
                upper, lower = pg.PlotCurveItem(), pg.PlotCurveItem()
                fill = QColor(color)
                fill.setAlphaF(BAND_ALPHA)
                band = pg.FillBetweenItem(upper, lower, brush=fill)
                band.setZValue(-1)
                plot.addItem(band)
                self._drawn.areas.append((style.source, band))
            pen = pg.mkPen(color, width=self._px(style.line_width))
            line = pg.PlotCurveItem(pen=pen)
            plot.addItem(line)
            self._drawn.curves.append((style.source, line))
            parts.curves.append((line, upper, lower, band))
        for series in data.xy:
            style = styles[series.source]
            item = pg.PlotDataItem(name=series.name, **self._point_style(spec, style))
            assert self.layout_ is not None
            ink, width, _cap = xy_error_bar_look(spec, style, self.layout_)
            # One item for the upper halves and one for the lower ones, so a cap is drawn
            # only at an end the bar reaches.
            bars = (
                CrispErrorBars(pen=pg.mkPen(QColor(ink), width=1)),
                CrispErrorBars(pen=pg.mkPen(QColor(ink), width=1)),
            )
            plot.addItem(item)
            dots = None
            if series.dots_x is not None:
                # The points item keeps its symbol for the legend sample, unseen.
                item.scatter.setOpacity(0.0)
                color = QColor(style.color)
                dots = pg.ScatterPlotItem(
                    symbol=_SYMBOLS[style.symbol],
                    size=self._px(style.size),
                    brush=color,
                    pen=pg.mkPen(color),
                )
                plot.addItem(dots)
            parts.dots.append(dots)
            band = None
            if shows_band(spec, style):
                fill_color, opacity = xy_band_look(style)
                fill = QColor(fill_color)
                fill.setAlphaF(opacity)
                band = QGraphicsPathItem()
                band.setPen(QPen(Qt.PenStyle.NoPen))
                band.setBrush(fill)
                band.setZValue(-1)
                plot.addItem(band)
                self._drawn.areas.append((style.source, band))
            parts.bands.append(band)
            fills = None
            if shows_fill(spec, style):
                fills = []
                for fill_color, opacity in xy_fill_look(style):
                    brush = QColor(fill_color)
                    brush.setAlphaF(opacity)
                    side = QGraphicsPathItem()
                    side.setPen(QPen(Qt.PenStyle.NoPen))
                    side.setBrush(brush)
                    side.setZValue(-2)  # behind every line, symbol and band
                    plot.addItem(side)
                    self._drawn.areas.append((style.source, side))
                    fills.append(side)
            parts.fills.append(fills)
            for half in bars:
                # Whole device pixels, rounded down (1 px until the page is zoomed to 2x).
                half.width = max(1, math.floor(self._px(width) + 1e-6))
                plot.addItem(half)
            if parts.broken:
                # The line cut at the gap and the error bars as one cut line; the points
                # item shows only its symbols (it keeps its pen for the legend sample).
                line = pg.PlotCurveItem(pen=item.opts["pen"])
                plot.addItem(line)
                parts.lines.append(line)
                error_pen = pg.mkPen(QColor(ink), width=self._px(width))
                error_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                errors = pg.PlotCurveItem(pen=error_pen)
                plot.addItem(errors)
                parts.error_lines.append(errors)
            self._drawn.legend_sources[id(item)] = series.source
            if legend and style.in_legend:
                self._add_legend_entry(item, series.source)
            parts.series.append((item, bars))
        self._xy_parts = parts
        self._update_xy(spec, data)

    def _point_style(self, spec: ChartSpec, style: SeriesSpec) -> dict[str, Any]:
        color = QColor(style.color)
        line_style = style.line_style
        pen: Any = None
        if line_style is not LineStyle.NONE:
            pen = pg.mkPen(color, width=self._px(style.line_width), style=_PEN_STYLES[line_style])
        return {
            "pen": pen,
            "symbol": _SYMBOLS[style.symbol],
            "symbolSize": self._px(style.size),
            "symbolBrush": color,
            "symbolPen": pg.mkPen(color),
        }

    def _update_xy(self, spec: ChartSpec, data: ChartData) -> None:
        """Put ``data`` into the items made by :meth:`_draw_xy`, and show or hide them."""
        parts = self._xy_parts
        assert parts is not None and self.layout_ is not None
        styles = {s.source: s for s in spec.series}
        visible_curves = [c for c in data.curves if c.series_source in styles]
        layout = self.layout_
        for curve, (line, upper, lower, band) in zip(visible_curves, parts.curves, strict=True):
            shown = styles[curve.series_source].visible and len(curve.px) > 0
            if parts.broken:
                on = layout.of(curve.series_source)
                line.setData(*cut(curve.px, curve.py, on), connect="finite")
            else:
                line.setData(curve.px, curve.py)
            line.setVisible(shown)
            if band is not None:
                keep = np.isfinite(curve.px)  # where its X shows, on a broken axis
                upper.setData(curve.px[keep], _nan_to_edge(curve.high, curve.py)[keep])
                lower.setData(curve.px[keep], _nan_to_edge(curve.low, curve.py)[keep])
                band.setVisible(shown)
        self._drawn.xy = []
        for i, (series, (item, bars)) in enumerate(zip(data.xy, parts.series, strict=True)):
            style = styles[series.source]
            shown = style.visible
            item.setData(series.px, series.py)
            if parts.broken:
                # parts.lines draws the line, cut at the gap. Not hide(): pyqtgraph shows the
                # curve again when the view changes.
                item.curve.setOpacity(0.0)
            item.setVisible(shown)
            dots = parts.dots[i]
            if dots is not None:
                dots.setData(series.dots_x, series.dots_y)
                dots.setVisible(shown)
            _color, _width, cap = xy_error_bar_look(spec, style, self.layout_)
            on = layout.of(series.source)
            up, down = bars
            fills = parts.fills[i]
            if fills is not None:
                sides = fill_polygons(series, fill_baseline(spec, style, layout), on)
                for side, polygons in zip(fills, sides, strict=True):
                    side.setPath(_polygons_path(polygons))
                    side.setVisible(shown)
            band = parts.bands[i]
            if band is not None:
                band.setPath(_polygons_path(error_band(series, on)))
                band.setVisible(shown)
                up.setVisible(False)
                down.setVisible(False)
                if parts.broken:
                    line, errors = parts.lines[i], parts.error_lines[i]
                    line.setData(*cut(series.px, series.py, on), connect="finite")
                    line.setVisible(shown)
                    errors.setVisible(False)
            elif parts.broken:
                line, errors = parts.lines[i], parts.error_lines[i]
                line.setData(*cut(series.px, series.py, on), connect="finite")
                line.setVisible(shown)
                errors.setData(*cut(*error_lines(series, cap), on), connect="finite")
                errors.setVisible(shown)
                up.setVisible(False)
                down.setVisible(False)
            else:
                up.setVisible(shown and _set_error_bars(up, series, cap, upper=True))
                down.setVisible(shown and _set_error_bars(down, series, cap, upper=False))
            self._drawn.xy.append((series, item))

    def _draw_survival(self, spec: ChartSpec, data: ChartData) -> None:
        """Kaplan-Meier steps, their confidence bands and a tick at each censored time.
        Clicking a legend entry toggles the curve (with its band and ticks)."""
        plot = self.plot_item
        legend = self._legend_plan is not None
        self._show_legend(legend)
        styles = {s.source: s for s in spec.series}
        for curve in data.survival:
            style = styles.get(curve.source)
            if style is None:
                continue
            color = QColor(style.color)
            shown = style.visible and len(curve.px) > 0
            if spec.show_bands:
                keep = np.isfinite(curve.px)  # where its X shows, on a broken axis
                upper = pg.PlotCurveItem(curve.px[keep], _nan_to_edge(curve.high, curve.py)[keep])
                lower = pg.PlotCurveItem(curve.px[keep], _nan_to_edge(curve.low, curve.py)[keep])
                fill = QColor(color)
                fill.setAlphaF(BAND_ALPHA)
                band = pg.FillBetweenItem(upper, lower, brush=fill)
                band.setZValue(-1)
                band.setVisible(shown)
                plot.addItem(band)
                self._drawn.areas.append((style.source, band))
            line_style = style.line_style
            if line_style is LineStyle.NONE:
                line_style = LineStyle.SOLID  # a survival curve is always drawn
            pen = pg.mkPen(color, width=self._px(style.line_width), style=_PEN_STYLES[line_style])
            assert self.layout_ is not None
            if has_break(self.layout_):
                px, py = cut(curve.px, curve.py, self.layout_)
                item = pg.PlotDataItem(px, py, name=curve.name, pen=pen, connect="finite")
            else:
                item = pg.PlotDataItem(curve.px, curve.py, name=curve.name, pen=pen)
            item.setVisible(shown)
            plot.addItem(item)
            ticks = pg.ScatterPlotItem(
                curve.censor_px,
                curve.censor_py,
                symbol=_censor_tick(),
                size=self._px(style.size),
                pen=pg.mkPen(color, width=self._px(style.line_width)),
                brush=pg.mkBrush(None),
            )
            ticks.setVisible(shown)
            plot.addItem(ticks)
            self._drawn.legend_sources[id(item)] = curve.source
            self._drawn.survival.append((curve, item))
            if legend and style.in_legend:
                self._add_legend_entry(item, curve.source)

    def _show_legend(self, shown: bool) -> None:
        if shown == self._legend_shown:
            return
        layout = self.plot_widget.ci
        if shown:
            layout.addItem(self.legend, 0, 1)
            layout.layout.setAlignment(self.legend, Qt.AlignmentFlag.AlignTop)
        else:
            self._detach_legend()
        self._legend_shown = shown

    def _draw_categories(self, spec: ChartSpec, data: ChartData, colors: ColorScheme) -> None:
        """Bar-family graphs: the shapes, lines and symbols of curvis.charts.marks."""
        plot = self.plot_item
        assert self.layout_ is not None
        marks = warp_marks(bar_marks(spec, data, self.layout_), self.layout_)
        self._drawn.categories = [c for c in data.categories if c.source in self.layout_.positions]
        self._drawn.hits = list(marks.hits)
        legend = self._legend_plan is not None and bool(marks.legend)
        self._show_legend(legend)
        if legend:
            for entry in marks.legend:
                item = self._legend_item(entry)
                source = entry.sources[0] if entry.sources else ""
                self._drawn.entries[source] = entry.sources
                self._add_legend_entry(item, source, entry.symbol is None, clickable=False)
        if marks.shapes or marks.lines:
            plot.addItem(MarksItem(marks, self._px))
        for points in marks.points:
            color = QColor(points.color)
            pen = pg.mkPen(QColor(points.edge or points.color))
            if points.edge is not None:  # an outline of its own colour: as wide as exported
                pen = pg.mkPen(QColor(points.edge), width=self._px(AXIS_WIDTH_PT))
            plot.addItem(
                pg.ScatterPlotItem(
                    points.xs,
                    points.ys,
                    symbol=_SYMBOLS[points.symbol],
                    size=self._px(points.size_pt),
                    brush=color,
                    pen=pen,
                )
            )
        if marks.over:
            plot.addItem(MarksItem(Marks(lines=list(marks.over)), self._px))
        for label in marks.labels:
            plot.addItem(self._label_item(label))

    def _draw_heat_map(self, spec: ChartSpec, data: ChartData) -> None:
        plot = self.plot_item
        assert self.layout_ is not None
        marks = bar_marks(spec, data, self.layout_)
        for cells in marks.cells:
            plot.addItem(CellsItem(cells))
        if marks.shapes or marks.lines:
            plot.addItem(MarksItem(marks, self._px))
        if marks.over:
            plot.addItem(MarksItem(Marks(lines=list(marks.over)), self._px))
        if marks.cell_text is not None:
            font = chart_font(self.family)
            font.setPointSizeF(self._font_pt(marks.cell_text.size_pt))
            plot.addItem(CellTextItem(marks.cell_text, font, self._px(marks.cell_text.size_pt)))

    def _label_item(self, label: Label) -> Any:
        """A bracket's text, centred above its line (as the export's ``va="bottom"``), or
        hanging from it (``va="top"``: Matplotlib's line top, which is lower than Qt's)."""
        item = pg.TextItem(label.text, color=QColor(label.color), anchor=(0.5, 1.0))
        font = chart_font(self.family)
        font.setPointSizeF(self._font_pt(label.size_pt))
        item.setFont(font)
        item.textItem.document().setDocumentMargin(0)
        if label.hangs:
            height = item.textItem.boundingRect().height()
            above = QFontMetricsF(font).ascent() - self.font_info.ascent_em * self._px(
                label.size_pt
            )
            item.setAnchor((0.5, above / height if height else 0.0))
        item.setPos(label.x, label.y)
        item.setZValue(10)
        return item

    def _legend_item(self, entry: LegendEntry) -> Any:
        """An item whose look a legend sample copies: a patch or a symbol."""
        if entry.symbol is not None:
            color = QColor(entry.color)
            return pg.PlotDataItem(
                [],
                [],
                pen=None,
                symbol=_SYMBOLS[entry.symbol],
                symbolSize=self._px(entry.size_pt),
                symbolBrush=color,
                symbolPen=pg.mkPen(color),
            )
        fill = QColor(entry.color)
        fill.setAlphaF(entry.fill_alpha)
        return pg.BarGraphItem(
            x=[0],
            height=[1],
            width=1,
            brush=fill,
            pen=pg.mkPen(QColor(entry.edge or entry.color), width=self._px(AXIS_WIDTH_PT)),
        )

    def _apply_layout(self, spec: ChartSpec, layout: AxesLayout) -> None:
        """Set the ticks and ranges, only where they changed: new ticks make pyqtgraph
        lay out the axis text again, which costs more than the rest of a data redraw."""
        plot = self.plot_item
        right = layout.right_axis
        shown = [("bottom", layout.x), ("left", layout.y)]
        if right is not None:
            shown.append(("right", right))
        for name, axis_layout in shown:
            axis = self._axis(name)
            ticks = _ticks(axis_layout)
            if getattr(axis, "_curvis_ticks", None) != ticks:
                tick_style = spec.text_styles.tick_labels
                axis.rich_ticks = {
                    t.label: with_style(t.runs, tick_style.bold, tick_style.italic)
                    for t in axis_layout.major
                    if t.runs
                }
                axis.setTicks(ticks)
                axis._curvis_ticks = ticks
                blank = not any(ticks)
                if axis.blank != blank:
                    axis.blank = blank
                    axis._updateWidth()
            if axis.label_angle != axis_layout.label_angle:
                axis.label_angle = axis_layout.label_angle
                axis.picture = None
                axis.update()
        ranges = ((layout.x.low, layout.x.high), (layout.y.low, layout.y.high))
        if plot.vb.viewRange() != [list(r) for r in ranges]:
            plot.vb.setRange(xRange=ranges[0], yRange=ranges[1], padding=0)
        if plot.vb.xInverted() != layout.x.reversed:
            plot.vb.invertX(layout.x.reversed)
        if plot.vb.yInverted() != layout.y.reversed:
            plot.vb.invertY(layout.y.reversed)
        self._draw_gridlines(spec, layout)
        self._draw_break_lines(spec, layout)

    def _draw_break_lines(self, spec: ChartSpec, layout: AxesLayout) -> None:
        gaps = {
            "x": layout.x.warp.gap if layout.x.warp is not None else None,
            "y": layout.y.warp.gap if layout.y.warp is not None else None,
        }
        right = layout.right_axis
        if right is not None:
            gaps["y2"] = right.warp.gap if right.warp is not None else None
        pen = pg.mkPen(QColor(spec.palette.ink), width=self._px(spec.axis_width_pt))
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        self.break_lines.set(
            gaps, spec.frame is Frame.BOX, right is not None, pen, self._px(BREAK_MARK_PT)
        )
        broken = has_break(layout)
        for name in ("bottom", *SIDES):
            axis = self._axis(name)
            drawn = (
                spec.family is not ChartFamily.HEAT_MAP
                and spec.frame is not Frame.BOX
                and not broken
            )
            if axis.line_drawn != drawn:
                axis.line_drawn = drawn
                axis.picture = None
                axis.update()

    def _draw_gridlines(self, spec: ChartSpec, layout: AxesLayout) -> None:
        """Lines across the plot at the ticks, behind the data, minor ones dotted (as
        Matplotlib's ":", whose dashes are 1 and 1.65 line widths)."""
        plot = self.plot_item
        for item in self._grid_items:
            if item.scene() is not None:
                plot.removeItem(item)
        self._grid_items = []
        color = QColor(grid_color(spec.palette.ink, spec.palette.page))
        width = self._px(GRID_WIDTH_PT)
        for which, axis, across in (
            ("x", layout.x, layout.y),
            ("y", layout.y, layout.x),
            ("y2", layout.right_axis, layout.x),
        ):
            if axis is None or axis.gridlines is Gridlines.NONE:
                continue
            lines = [([t.value for t in axis.major], False)]
            if axis.gridlines is Gridlines.MAJOR_MINOR:
                lines.append((list(axis.minor), True))
            for values, dotted in lines:
                if not values:
                    continue
                at = np.repeat(np.asarray(values, dtype=np.float64), 2)
                ends = np.tile([across.low, across.high], len(values))
                xs, ys = (at, ends) if which == "x" else (ends, at)
                pen = pg.mkPen(color, width=width)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                if dotted:
                    pen.setDashPattern([1.0, 1.65])
                item = pg.PlotCurveItem(xs, ys, pen=pen, connect="pairs")
                item.setZValue(-100)
                plot.addItem(item)
                self._grid_items.append(item)

    # --- legend, clicks and tooltips ---------------------------------------------------

    def _on_legend_clicked(self, item: Any) -> None:
        source = self._drawn.legend_sources.get(id(item))
        if source is not None:
            # pyqtgraph has toggled the item already; the command makes it stick.
            self.series_toggled.emit(source, bool(item.isVisible()))

    def _on_scene_clicked(self, event: Any) -> None:
        if not event.double():
            return
        source = self.label_at(event.scenePos()) if self.labels_editable else None
        if source is not None:
            self.label_activated.emit(source)
        else:
            self.double_clicked.emit(self._from_scene(event.scenePos()))

    def label_at(self, scene_pos: QPointF) -> str | None:
        """The series source of the legend entry whose name is at ``scene_pos``."""
        for source in self.label_sources():
            rect = self._label_rect(source)
            if rect is not None and rect.contains(self._from_scene(scene_pos)):
                return source
        return None

    def label_sources(self) -> list[str]:
        """A series source of each entry the legend lists, in order (those counted in
        "+N more" are not listed)."""
        plan = self.legend_plan
        if plan is None:
            return []
        return [source for _item, source, _p, _c in self._legend_records[: plan.shown]]

    def label_rect(self, source: str) -> QRectF | None:
        """Where the legend shows the name of the entry of ``source``, in this widget's
        coordinates (None: it lists no such entry). Lays out a new drawing first."""
        for item in (self.plot_widget.ci, self.legend):
            item.layout.activate()
        self._position_inside_legend()
        return self._label_rect(source)

    def _label_rect(self, source: str) -> QRectF | None:
        """:meth:`label_rect` as the chart is laid out now: looking under the pointer must
        not move anything."""
        sources = self.label_sources()
        if source not in sources:
            return None
        _sample, label = self.legend.items[sources.index(source)]
        rect = label.item.sceneBoundingRect()
        return QRectF(self._from_scene(rect.topLeft()), self._from_scene(rect.bottomRight()))

    def _from_scene(self, point: QPointF) -> QPointF:
        """A point of the scene in this widget's coordinates."""
        return QPointF(self.plot_widget.mapFromScene(point) + self.plot_widget.pos())

    def legend_entries(self) -> list[tuple[str, Any]]:
        """(source, sample item) of each XY legend entry, for tests."""
        if not self._legend_shown:
            return []
        return [
            (self._drawn.legend_sources[id(sample.item)], sample)
            for sample, _label in self.legend.items
            if id(sample.item) in self._drawn.legend_sources
        ]

    def legend_names(self) -> list[str]:
        """The names the legend lists, in full (empty without one)."""
        if not self._legend_shown:
            return []
        return [plain_text(runs) for runs in self._legend_full]

    def legend_texts(self) -> list[str]:
        """The lines of the legend as shown: names shortened with "…", and "+N more"."""
        if not self._legend_shown:
            return []
        return [label.text for _sample, label in self.legend.items]

    @property
    def legend_plan(self) -> LegendLayout | None:
        """Where the legend is, its text size and columns (None: no legend)."""
        return self._legend_plan if self._legend_shown else None

    def plot_rect(self) -> QRectF:
        """The plot area (inside the axes) in this widget's coordinates."""
        rect = self.plot_item.vb.sceneBoundingRect()
        top_left = self.plot_widget.mapFromScene(rect.topLeft())
        bottom_right = self.plot_widget.mapFromScene(rect.bottomRight())
        offset = self.plot_widget.pos()
        return QRectF(top_left + offset, bottom_right + offset)

    def tooltip_at(self, scene_pos: QPointF) -> str | None:
        """The tooltip for the point, bar, box or survival curve under ``scene_pos``
        (scene coordinates)."""
        if self.spec is None:
            return None
        if self.labels_editable and self.label_at(scene_pos) is not None:
            return EDIT_LABEL_TIP
        vb = self.plot_item.vb
        if not vb.sceneBoundingRect().contains(scene_pos):
            return None
        if self._drawn.xy:
            return self._xy_tooltip(scene_pos)
        if self._drawn.survival:
            return self._survival_tooltip(scene_pos)
        if self.data is not None and self.data.heat is not None:
            point = vb.mapSceneToView(scene_pos)
            row, column = round(point.y()), round(point.x())
            n_rows, n_columns = self.data.heat.values.shape
            if 0 <= row < n_rows and 0 <= column < n_columns:
                return describe_heat_cell(self.data.heat, row, column)
            return None
        if self._drawn.hits:
            point = vb.mapSceneToView(scene_pos)
            return self._category_tooltip(point.x(), point.y())
        return None

    def _xy_tooltip(self, scene_pos: QPointF) -> str | None:
        assert self.spec is not None
        vb = self.plot_item.vb
        best: tuple[float, XYSeriesData, int] | None = None
        for series, item in self._drawn.xy:
            if not item.isVisible() or len(series.px) == 0:
                continue
            if series.dots_x is not None and series.dots_y is not None:
                found = self._nearest_dot(series, scene_pos)
                if found is not None and (best is None or found[0] < best[0]):
                    best = (found[0], series, found[1])
                continue
            for i in range(len(series.px)):
                at = vb.mapViewToScene(QPointF(float(series.px[i]), float(series.py[i])))
                distance = math.hypot(at.x() - scene_pos.x(), at.y() - scene_pos.y())
                if distance <= HOVER_RADIUS_PX and (best is None or distance < best[0]):
                    best = (distance, series, i)
        if best is None:
            return None
        series, index = best[1], best[2]
        if self.spec.family is ChartFamily.INTERACTION and self.data is not None:
            level = int(series.rows[index])
            name = self.data.levels[level] if level < len(self.data.levels) else ""
            return describe_cell(series, index, name, self.spec.x_axis.title)
        x_name = self.spec.x_axis.title or "X"
        return describe_point(series, index, x_name)

    def _nearest_dot(self, series: XYSeriesData, scene_pos: QPointF) -> tuple[float, int] | None:
        """How far the nearest replicate of ``series`` within reach is, and the point whose
        mean it is part of."""
        assert series.dots_x is not None and series.dots_y is not None
        assert series.dot_points is not None
        vb = self.plot_item.vb
        origin, unit = vb.mapViewToScene(QPointF(0, 0)), vb.mapViewToScene(QPointF(1, 1))
        away = np.hypot(
            origin.x() + series.dots_x * (unit.x() - origin.x()) - scene_pos.x(),
            origin.y() + series.dots_y * (unit.y() - origin.y()) - scene_pos.y(),
        )
        # Without a mean (not on a log axis) or in the skipped range of a broken axis: none.
        away = np.where((series.dot_points >= 0) & np.isfinite(away), away, np.inf)
        if len(away) == 0 or np.min(away) > HOVER_RADIUS_PX:
            return None
        nearest = int(np.argmin(away))
        return float(away[nearest]), int(series.dot_points[nearest])

    def _survival_tooltip(self, scene_pos: QPointF) -> str | None:
        """A censor tick within reach names its subjects; otherwise the step line
        nearest the pointer (within reach) shows its survival and numbers."""
        assert self.spec is not None
        vb = self.plot_item.vb
        origin = vb.mapViewToScene(QPointF(0.0, 0.0))
        unit = vb.mapViewToScene(QPointF(1.0, 1.0))
        sx, sy = unit.x() - origin.x(), unit.y() - origin.y()
        px, py = scene_pos.x(), scene_pos.y()
        time_name = self.spec.x_axis.title or "Time"
        best_tick: tuple[float, SurvivalCurveData, int] | None = None
        best_step: tuple[float, SurvivalCurveData, int] | None = None
        for curve, item in self._drawn.survival:
            if not item.isVisible() or len(curve.px) == 0:
                continue
            if len(curve.censor_px):
                tx = origin.x() + curve.censor_px * sx
                ty = origin.y() + curve.censor_py * sy
                distance = np.hypot(tx - px, ty - py)
                k = int(np.argmin(distance))
                if distance[k] <= HOVER_RADIUS_PX and (
                    best_tick is None or distance[k] < best_tick[0]
                ):
                    best_tick = (float(distance[k]), curve, k)
            x = origin.x() + curve.px * sx
            y = origin.y() + curve.py * sy
            if len(x) < 2:
                continue
            distance = _segment_distances(x - px, y - py)
            k = int(np.argmin(distance))
            if distance[k] <= HOVER_RADIUS_PX and (best_step is None or distance[k] < best_step[0]):
                best_step = (float(distance[k]), curve, k)
        if best_tick is not None:
            _d, curve, k = best_tick
            return describe_censored(curve, step_at(curve, float(curve.censor_px[k])), time_name)
        if best_step is not None:
            _d, curve, k = best_step
            return describe_step(curve, step_at(curve, float(curve.px[k])), time_name)
        return None

    def _category_tooltip(self, x: float, y: float) -> str | None:
        assert self.spec is not None
        for hit in self._drawn.hits:
            if not hit.contains(x, y):
                continue
            if hit.bin >= 0 and self.data is not None and self.data.histogram is not None:
                return describe_bin(self.data.histogram, hit.source, hit.bin)
            if hit.bin >= 0 and self.data is not None and self.data.qq:
                qq = next((q for q in self.data.qq if q.source == hit.source), None)
                if qq is not None and hit.bin < len(qq.actual):
                    return describe_qq(qq, hit.bin)
            found = next((c for c in self._drawn.categories if c.source == hit.source), None)
            if found is not None:
                return describe_category(found, self.spec.variant)
        return None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if (
            event.type() == QEvent.Type.ToolTip
            and watched is self.plot_widget.viewport()
            and isinstance(event, QHelpEvent)
        ):
            scene_pos = self.plot_widget.mapToScene(event.pos())
            text = self.tooltip_at(QPointF(scene_pos))
            if text:
                QToolTip.showText(event.globalPos(), text, self.plot_widget)
                return True
        return super().eventFilter(watched, event)

    def _on_mouse_moved(self, scene_pos: QPointF) -> None:
        text = self.tooltip_at(scene_pos)
        if text:
            view_pos = self.plot_widget.mapFromScene(scene_pos)
            QToolTip.showText(self.plot_widget.mapToGlobal(view_pos), text, self.plot_widget)
        else:
            QToolTip.hideText()


def _segment_distances(x: Any, y: Any) -> Any:
    """How far the origin is from each segment of the line through ``x`` and ``y``."""
    ax, ay, dx, dy = x[:-1], y[:-1], np.diff(x), np.diff(y)
    length = dx * dx + dy * dy
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.clip(-(ax * dx + ay * dy) / length, 0.0, 1.0)
    t = np.where(length > 0, t, 0.0)
    return np.hypot(ax + t * dx, ay + t * dy)


def _nearest(distances: Any) -> float:
    """The smallest of ``distances`` that is a number (infinite without one)."""
    known = distances[np.isfinite(distances)]
    return float(known.min()) if len(known) else math.inf


def render_page(
    spec: ChartSpec,
    data: ChartData | None,
    scale: float = 1.0,
    corner: LetterCorner | None = None,
) -> tuple[QImage, QRectF]:
    """Draw ``spec`` offscreen on its page at 96 dpi × ``scale``; returns the image and
    the plot area in it. For the image-diff tests and screenshots.

    The page is painted into a non-premultiplied ARGB32 image: Qt's raster engine draws
    text there with grey antialiasing on every system, where on Windows with ClearType
    it would use subpixel text (coloured fringes) for an opaque target whatever the font
    asks for. The export never has those fringes, and on screen they are only a display
    effect."""
    width, height = page_px(spec, SCREEN_DPI * scale)
    view = ChartView()
    view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    view.resize(width, height)
    view.show()
    view.render_chart(spec, data, corner)
    app = QApplication.instance()
    # Painting lays the axes out, which can give the tick labels more room; a few
    # rounds settle it.
    for _ in range(4):
        if app is not None:
            app.processEvents()
        scratch = QImage(view.plot_widget.size(), QImage.Format.Format_ARGB32)
        painter = QPainter(scratch)
        view.plot_widget.render(painter)
        painter.end()
    if app is not None:
        app.processEvents()
    image = QImage(view.plot_widget.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor(spec.palette.page))
    painter = QPainter(image)
    view.plot_widget.render(painter)
    painter.end()
    rect = view.plot_rect().translated(-view.plot_widget.pos().toPointF())
    view.close()
    view.deleteLater()
    return image, rect


def _ticks(axis: AxisLayout) -> list[list[tuple[float, str]]]:
    return [[(t.value, t.label) for t in axis.major], [(v, "") for v in axis.minor]]


def _xy_key(spec: ChartSpec, data: ChartData) -> object:
    """What decides which items an XY graph has. While it stays the same, a redraw only
    updates the items' data and visibility."""
    shown = replace(
        spec, series=tuple(replace(s, visible=True) for s in spec.series), annotations=()
    )
    return (
        shown,
        tuple((s.source, s.name, s.dots_x is not None) for s in data.xy),
        tuple((c.series_source, c.show_band) for c in data.curves),
    )


def _set_error_bars(bars: Any, series: XYSeriesData, cap: float, upper: bool) -> bool:
    """Give ``bars`` the upper (or lower) halves of the error bars of ``series``; False
    if it has none."""
    reach = series.err_high if upper else series.err_low
    keep = np.isfinite(reach)
    if not np.any(keep):
        return False
    bars.setData(
        x=series.px[keep],
        y=series.py[keep],
        top=reach[keep] if upper else None,
        bottom=None if upper else reach[keep],
        beam=cap,
    )
    return True


@functools.cache
def _censor_tick() -> QPainterPath:
    """A vertical stroke one symbol size long, as Matplotlib's "|" marker (pyqtgraph's
    own "|" is a filled bar)."""
    path = QPainterPath()
    path.moveTo(0.0, -0.5)
    path.lineTo(0.0, 0.5)
    return path


def _polygons_path(polygons: list[tuple[Any, Any]]) -> QPainterPath:
    """Closed polygons (plot coordinates) as one path, built in one vectorised call."""
    if not polygons:
        return QPainterPath()
    xs, ys = band_outline(polygons)
    path: QPainterPath = pg.arrayToQPath(xs, ys, connect="finite")
    return path


def _nan_to_edge(limit: Any, fit: Any) -> Any:
    """Band limits with gaps filled by the curve itself (no band there)."""
    return np.where(np.isfinite(limit), limit, fit)


__all__ = (
    "ChartAxis",
    "ChartLegend",
    "ChartView",
    "LegendSample",
    "LegendText",
    "MarksItem",
    "chart_font",
    "chart_font_family",
    "render_page",
)
