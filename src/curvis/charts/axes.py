"""The page and axes of a graph, the same for the screen and for export.

Both renderers (:mod:`curvis.charts.render_qt` and :mod:`curvis.charts.render_mpl`) take
the view ranges, the tick positions and the tick labels from :func:`axes_layout`, the
page size from :func:`page_px` and the font from :mod:`curvis.charts.fonts`. So an exported
graph shows the same ranges and ticks as the Graph panel, and the image-diff tests can
compare the two renderers.

- **Ranges.** XY: the points of the shown series with their error bars and the fitted
  curves (and bands), padded by 5 % on each side. Bar: the categories from −0.6 to
  n − 0.4, and Y from 0 (or the lowest bar) to 5 % above the highest bar or error bar.
  Box: the whiskers, padded by 5 %. A range the user typed (From / To) replaces the
  automatic end it gives; on a log axis it is converted to log10, like the plot data.
- **Ticks.** Linear axes: steps of 1, 2 or 5 × 10^k, about five of them. Log axes: one
  major tick per decade, minor ticks at 2–9; a range shorter than a decade gets linear
  steps of the values instead. On a small page there are fewer ticks (every second or
  third decade), so the labels do not run into each other: both renderers then show
  every label, where pyqtgraph would hide some and Matplotlib would overlap them. Labels
  read like the table (0.01, 1, 100); very large or small values use exponents (1e+08).
- **Survival.** Like XY: the steps of the shown curves (from time 0 and survival 1)
  and, when drawn, their bands, padded by 5 %.
- **Categories.** The shown bars, boxes, violins or columns of values are numbered
  0, 1, 2 … from the left, so a hidden series leaves no gap. Grouped graphs put the
  clusters at 0, 1, 2 … and share each one's width between its places
  (:mod:`curvis.charts.grouping`). A horizontal graph puts the categories on the Y
  axis, the first at the top, and its values along the X axis. The value axis covers
  everything drawn: bars from 0, boxes and violins whole, and individual values.
  Interaction graphs put the levels of the first factor at 0, 1, 2 … (from −0.5 to
  n − 0.5); their Y range is that of XY graphs.
- **Heat maps.** Columns are centred on X = 0, 1, 2 … and rows on Y = 0, 1, 2 …, the first
  at the top. The colour bar stands in the plot too, right of the cells, as high as they
  are, and its axis is the right-hand Y axis. Names that do not fit are left out evenly.
- **Histograms.** X spans the bins exactly; Y the counts from 0.

Pure functions, no Qt and no Matplotlib: the renderers and the tests import it freely.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from curvis.charts.brackets import Bracket, category_top, place_brackets, settle
from curvis.charts.data import CategoryData, ChartData, comparisons_drawn, value_axis_scale
from curvis.charts.fonts import FONTS, chart_font_info
from curvis.charts.grouping import Entry, grouped_layout
from curvis.charts.heat_map import color_range
from curvis.charts.richtext import Run, Script, merge, plain_text
from curvis.charts.spec import (
    DEFAULT_AXIS_WIDTH_PT,
    DEFAULT_TICK_LENGTH_PT,
    GROUPABLE_VARIANTS,
    HORIZONTAL_VARIANTS,
    MAX_TICKS,
    VALUES_VARIANTS,
    ZERO_VARIANTS,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorDisplay,
    Gridlines,
    Grouping,
    LabelAngle,
    NumberFormat,
    Scale,
    SeriesSpec,
    TextElement,
)
from curvis.charts.warp import FloatArray, Warp

SCREEN_DPI = 96.0
"""Pixels per inch of a page drawn at scale 1 (Qt's logical dpi, and the image diffs)."""
CM_PER_INCH = 2.54
PADDING = 0.05
"""Share of the data span added at each end of an automatic range."""
BAR_WIDTH = 0.6
BOX_WIDTH = 0.5
VIOLIN_WIDTH = 0.8
SCATTER_WIDTH = 0.6
"""Width a column of values may spread over (column scatter, individual values)."""
CLUSTER_WIDTH = 0.8
"""Width of a cluster of a grouped graph; its places share it."""
CAP_SHARE = 0.012
"""Width of an XY error bar's cap, as a share of the X range."""
TARGET_TICKS = 5
MAX_DECADES = 8
CHAR_WIDTH_EM = FONTS["dejavu_sans"].char_width_em
"""Average width of a character of DejaVu Sans, in ems: to tell how many tick labels
fit. Each font has its own (:attr:`ChartFont.char_width_em`)."""
AXIS_SHARE = 0.72
"""Share of the page that an axis spans, roughly (the rest holds labels and titles)."""
LEGEND_SHARE = 0.25
"""Share of the page width a legend takes, roughly."""

FONT_FAMILY = FONTS["dejavu_sans"].family
"""The default chart font; a graph names its own (``ChartSpec.font``)."""

# Line widths and lengths in points, shared by both renderers.
AXIS_WIDTH_PT = DEFAULT_AXIS_WIDTH_PT
"""Outlines of bars, boxes and legend keys (the axis lines use ``ChartSpec.axis_width_pt``)."""
TICK_LENGTH_PT = DEFAULT_TICK_LENGTH_PT
"""Auto tick length: also the pad between ticks and their labels."""
GRID_WIDTH_PT = 0.5
GRID_INK_SHARE = 0.2
"""Gridlines are this share of the ink on the page colour: light, behind the data."""


def grid_color(ink: str, page: str, share: float = GRID_INK_SHARE) -> str:
    """The colour of gridlines: ``share`` of ``ink`` over ``page`` (#rrggbb)."""
    a = [int(ink[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(page[i : i + 2], 16) for i in (1, 3, 5)]
    mixed = (round(share * x + (1 - share) * y) for x, y in zip(a, b, strict=True))
    return "#" + "".join(f"{v:02x}" for v in mixed)


ERROR_BAR_WIDTH_PT = 0.75
BOX_LINE_PT = 1.125
TITLE_PAD_PT = 6.0
"""Space between the title's baseline and the top of the plot (Matplotlib's
``axes.titlepad``)."""
FONT_ASCENT_EM = FONTS["dejavu_sans"].ascent_em
"""DejaVu Sans's typographic ascender (OS/2 ``sTypoAscender`` over ``unitsPerEm``).
Matplotlib makes a line of text at least this tall above its baseline: the title's
baseline sits this far (or the height of its tallest letter, if more) below the top of
the page's padding, and an axis title's or tick label's below the top of its line.
Each chart font has its own (:attr:`ChartFont.ascent_em`)."""
FONT_DESCENT_EM = FONTS["dejavu_sans"].descent_em
"""DejaVu Sans's typographic descender: a line of text reaches at least this far below
its baseline. Matplotlib's line of text is ascent + descent (1 em for DejaVu Sans)
high, where Qt's is the font's line height (1.16 em); the Graph panel lays out axis
titles and turned tick labels with Matplotlib's."""
FONT_LINE_GAP_EM = FONTS["dejavu_sans"].line_gap_em
"""DejaVu Sans's typographic line gap. Matplotlib adds half of it above and below each
line of a text of several lines: the lines of a wrapped title are 1.2 em apart."""
ELLIPSIS = "…"
LEGEND_SAMPLE_EM = 1.6
"""Width of a legend entry's sample (symbol, line or patch), in ems of the text size."""
LEGEND_ROW_EM = 1.5
"""Height of a legend row, in ems."""
LEGEND_GAP_EM = 0.4
"""Space between a legend sample and its name, in ems."""
LEGEND_BORDER_EM = (LEGEND_ROW_EM - 1.0) / 2
"""Space inside the legend's edge, all round, in ems: half a row's extra height."""
PAGE_PAD_PT = 2.0
"""Space around everything drawn on the page: between the page edge and the plot or
legend, and on each side of the gap between the plot and the legend."""
BAND_ALPHA = 0.18
BOX_FILL_ALPHA = 0.25


@dataclass(frozen=True)
class Tick:
    value: float
    """Position in plot coordinates (log10 on a log axis)."""
    label: str
    runs: tuple[Run, ...] = ()
    """The label's runs when it has an exponent (1.5 × 10³, 10⁻³): both renderers draw
    them as formatted text. ``label`` is their plain text."""


@dataclass(frozen=True)
class AxisLayout:
    low: float
    high: float
    major: tuple[Tick, ...]
    minor: tuple[float, ...] = ()
    label_angle: float = 0.0
    """Degrees the tick labels are turned (counter-clockwise; X axis only)."""
    reversed: bool = False
    """Values run from high to low (a number axis the user reversed)."""
    gridlines: Gridlines = Gridlines.NONE
    """Lines across the plot at the ticks (number axes only)."""
    warp: Warp | None = None
    """The axis' break, if it has one: ``low``, ``high``, the ticks and everything drawn
    on it are then in display coordinates (curvis.charts.warp)."""
    log: bool = False
    """Plot coordinates are log10 of the values."""


@dataclass(frozen=True)
class Room:
    """How much room an axis has for tick labels, roughly, in points."""

    length: float
    text_size: float
    horizontal: bool
    char_em: float = CHAR_WIDTH_EM
    """Average width of a character of the chart font, in ems."""


@dataclass(frozen=True)
class AxesLayout:
    """The axes of a graph.

    A second, right-hand Y axis (``y2``) shares the plot with the left one, so both
    renderers draw everything in the plot coordinates of ``x`` and ``y``: a value on the
    right axis goes to the left axis' value at the same height (:meth:`to_left`), and
    :attr:`right_axis` is the right axis with its ticks there. :meth:`of` gives the axes as
    one series sees them."""

    x: AxisLayout
    y: AxisLayout
    positions: dict[str, float] = field(default_factory=dict)
    """Bar-family graphs: where each shown series is drawn on the category axis, by
    source."""
    slot: float = 1.0
    """Bar-family graphs: the width each series' place has (1 unless grouped)."""
    horizontal: bool = False
    """The categories are on the Y axis (horizontal bars)."""
    brackets: tuple[Bracket, ...] = ()
    """Bar, box, violin and column scatter graphs: the comparison brackets
    (:mod:`curvis.charts.brackets`), in plot coordinates; the Y range reaches over them."""
    legend_room: tuple[float, float] = (0.0, 0.0)
    """Shares of the page width and height the legend takes from the plot, roughly, with
    :attr:`taken` (the ticks are thinned to the rest)."""
    taken: tuple[float, float] = (0.0, 0.0)
    """Shares of the page width and height that the plot gives up on a layout to line up with
    others (:mod:`curvis.charts.line_up`), roughly."""
    y2: AxisLayout | None = None
    """The right-hand Y axis in its own coordinates (None: the graph has none)."""
    right: frozenset[str] = frozenset()
    """The sources of the series on it."""
    right_room: float = 0.0
    """The share of the page width the right-hand axis takes from the plot, roughly."""
    color_bar: tuple[float, float] | None = None
    """Heat maps: the left and right edge of the colour bar on the X axis (None: hidden)."""
    flipped: bool = False
    """:meth:`of` a series whose values run the other way than those of the left axis:
    larger values have smaller plot coordinates."""

    @property
    def _flips(self) -> bool:
        return self.y2 is not None and self.y2.reversed != self.y.reversed

    def to_left(self, v: FloatArray) -> FloatArray:
        """Plot coordinates of the right axis as those of the left at the same height."""
        if self.y2 is None:
            return v
        share = (np.asarray(v, dtype=np.float64) - self.y2.low) / (self.y2.high - self.y2.low)
        if self._flips:
            share = 1.0 - share
        return np.asarray(self.y.low + share * (self.y.high - self.y.low), dtype=np.float64)

    @property
    def right_axis(self) -> AxisLayout | None:
        """The right-hand axis with its range, ticks and break in the plot coordinates of
        the left one."""
        y2 = self.y2
        if y2 is None:
            return None

        def at(v: float) -> float:
            return float(self.to_left(np.array([v]))[0])

        warp = y2.warp
        if warp is not None:
            low, high, share = warp.start, warp.end, warp.share
            if self._flips:
                low, high, share = high, low, 1.0 - share
            warp = Warp(self.y.low, self.y.high, at(low), at(high), share)
        return replace(
            y2,
            low=self.y.low,
            high=self.y.high,
            major=tuple(replace(t, value=at(t.value)) for t in y2.major),
            minor=tuple(at(v) for v in y2.minor),
            reversed=self.y.reversed,
            warp=warp,
        )

    def of(self, source: str) -> AxesLayout:
        """The axes the series ``source`` is drawn on, with its Y axis as ``y``."""
        right = self.right_axis if source in self.right else None
        if right is None:
            return self
        return replace(self, y=right, y2=None, right=frozenset(), flipped=self._flips)


def xy_error_bar_look(
    spec: ChartSpec, style: SeriesSpec, layout: AxesLayout
) -> tuple[str, float, float]:
    """The colour, line width (points) and cap width (X units of the plot) of an XY
    series' error bars: the series' own settings, or Auto (the series colour,
    :data:`ERROR_BAR_WIDTH_PT` and :data:`CAP_SHARE` of the X range). A width in points
    is turned into X units from the page size, the same way on screen and on export."""
    e = style.error_style
    color = e.color if e.color is not None else style.color
    width = e.line_width if e.line_width is not None else ERROR_BAR_WIDTH_PT
    span = layout.x.high - layout.x.low
    if e.cap_width is None:
        return color, width, CAP_SHARE * span
    page_pt = spec.page_size_cm[0] / CM_PER_INCH * 72.0
    across = page_pt * max(AXIS_SHARE - layout.legend_room[0] - layout.right_room, 0.1)
    return color, width, e.cap_width * span / max(across, 1.0)


def xy_band_look(style: SeriesSpec) -> tuple[str, float]:
    """The colour and opacity of an XY series' error band: the error bar colour (Auto:
    the series colour) and its opacity (Auto: :data:`BAND_ALPHA`)."""
    e = style.error_style
    color = e.color if e.color is not None else style.color
    return color, BAND_ALPHA if e.opacity is None else e.opacity


def xy_fill_look(style: SeriesSpec) -> tuple[tuple[str, float], tuple[str, float]]:
    """The colour and opacity of an XY series' fill above and below its baseline: the
    fill colour (Auto: the series colour) at its opacity (Auto: :data:`BAND_ALPHA`);
    below, the same unless a below colour is set."""
    f = style.fill
    above = (
        f.color if f.color is not None else style.color,
        BAND_ALPHA if f.opacity is None else f.opacity,
    )
    if f.below_color is None:
        return above, above
    below = (f.below_color, BAND_ALPHA if f.below_opacity is None else f.below_opacity)
    return above, below


def shows_fill(spec: ChartSpec, style: SeriesSpec) -> bool:
    """True when ``style`` fills the area to its baseline (XY graphs only)."""
    return spec.family is ChartFamily.XY and style.fill.on


def shows_band(spec: ChartSpec, style: SeriesSpec) -> bool:
    """True when ``style``'s error bars are drawn as a band (XY graphs only)."""
    return spec.family is ChartFamily.XY and style.error_style.show_as is ErrorDisplay.BAND


# --- page --------------------------------------------------------------------------------


def points_to_px(points: float, dpi: float = SCREEN_DPI) -> float:
    return points * dpi / 72.0


MIN_PLOT_SHARE = 0.25
"""The plot keeps at least this share of its height when it shrinks for a long Y axis
title (:func:`fit_centred_title`)."""


def fit_centred_title(
    span: tuple[float, float], title: tuple[float, float], room: tuple[float, float]
) -> tuple[float, float]:
    """How much to shrink the plot at its low and high ends so that an axis title
    centred on it fits ``room``.

    ``span`` is the plot along the axis, ``title`` the title's extent and ``room`` where
    it may go (the page less its padding), all as (low, high) in one coordinate. The
    title moves with the plot's centre, so the plot shrinks at one end only, by twice
    what the title reaches past the page; it keeps at least :data:`MIN_PLOT_SHARE` of
    its length. A title longer than ``room`` cannot fit: the plot keeps its size."""
    start, end = span
    low, high = room
    length = title[1] - title[0]
    centre = (start + end) / 2
    offset = (title[0] + title[1]) / 2 - centre  # the title's centre off the plot's
    if length > high - low + 1e-6:  # more than rounding
        return (0.0, 0.0)  # it cannot fit, however small the plot
    target = min(max(centre, low + length / 2 - offset), high - length / 2 - offset)
    most = (1.0 - MIN_PLOT_SHARE) * (end - start)
    shift = target - centre
    if shift > 0:
        return (min(2 * shift, most), 0.0)
    if shift < 0:
        return (0.0, min(-2 * shift, most))
    return (0.0, 0.0)


@dataclass(frozen=True)
class LetterCorner:
    """The upper left corner of a page that something else is drawn on: the letter of a panel
    on a layout. In points, or in the pixels of a renderer."""

    width: float
    height: float

    def scaled(self, scale: float) -> LetterCorner:
        return LetterCorner(self.width * scale, self.height * scale)


def clear_corner(corner: LetterCorner, left: float, top: float, plot: float) -> float:
    """How much to shrink the plot at its top so that its Y tick labels stay out of ``corner``.

    ``left`` and ``top`` are where the labels (or the axis line, without labels) begin on the
    page, from its upper left corner, and ``plot`` is the height of the plot, which keeps at
    least :data:`MIN_PLOT_SHARE` of it. A long Y axis title is kept out by
    :func:`fit_centred_title`, whose room then starts under the corner."""
    if left >= corner.width:
        return 0.0
    return min(max(0.0, corner.height - top), (1.0 - MIN_PLOT_SHARE) * plot)


def page_px(spec: ChartSpec, dpi: float = SCREEN_DPI) -> tuple[int, int]:
    """The graph's page in whole pixels at ``dpi``, cut off as Matplotlib does."""
    width, height = spec.page_size_cm
    return (
        max(1, int(width / CM_PER_INCH * dpi)),
        max(1, int(height / CM_PER_INCH * dpi)),
    )


def chart_font_path(font_id: str = "dejavu_sans") -> Path | None:
    """The file of the chart font ``font_id`` (bundled, or Matplotlib's DejaVu Sans)."""
    return chart_font_info(font_id).path()


# --- layout ------------------------------------------------------------------------------


def shown_categories(spec: ChartSpec, data: ChartData | None) -> list[str]:
    """Sources of the bars or boxes drawn, left to right."""
    if data is None:
        return []
    visible = {s.source for s in spec.series if s.visible}
    return [c.source for c in data.categories if c.source in visible]


def is_grouped(spec: ChartSpec) -> bool:
    return spec.grouping is not Grouping.NONE and spec.variant in GROUPABLE_VARIANTS


def grouped_entries(spec: ChartSpec, data: ChartData | None) -> list[Entry]:
    """The shown series of a bar-family graph as :mod:`curvis.charts.grouping` sees them."""
    shown = set(shown_categories(spec, data))
    cats = data.categories if data is not None else ()
    return [Entry(c.source, c.name, c.category) for c in cats if c.source in shown]


def axes_layout(
    spec: ChartSpec,
    data: ChartData | None,
    legend_room: tuple[float, float] | None = None,
    taken: tuple[float, float] = (0.0, 0.0),
) -> AxesLayout:
    """The ranges and ticks of ``spec`` drawing ``data`` (None: the frame only).

    ``legend_room`` is the shares of the page width and height the legend takes from the
    plot (:func:`curvis.charts.legend.graph_layout` works it out); None takes
    :data:`LEGEND_SHARE` of the width when the graph shows a legend. ``taken`` is what the
    plot gives up as well to line up with others on a layout."""
    if legend_room is None:
        legend_room = (LEGEND_SHARE if spec.show_legend else 0.0, 0.0)
    room = (legend_room[0] + taken[0], legend_room[1] + taken[1])
    return replace(_axes_layout(spec, data, room), legend_room=room, taken=taken)


def _axes_layout(
    spec: ChartSpec, data: ChartData | None, legend: tuple[float, float]
) -> AxesLayout:
    if spec.family is ChartFamily.HEAT_MAP:
        return _heat_map_layout(spec, data, legend)
    if spec.family is ChartFamily.BAR:
        if spec.variant is ChartVariant.HISTOGRAM:
            return _histogram_layout(spec, data, legend)
        if spec.variant is ChartVariant.QQ_PLOT:
            return _qq_layout(spec, data, legend)
        if spec.variant in HORIZONTAL_VARIANTS:
            return _horizontal_layout(spec, data, legend)
        x, positions, slot = _category_axis(spec, data)
    elif spec.has_right_axis:
        return _two_axes_layout(spec, data, legend)
    elif spec.family is ChartFamily.INTERACTION:
        bounds = _xy_bounds(spec, data)
        x = _level_axis(data)
    else:
        bounds = _xy_bounds(spec, data)
        x = _axis(
            spec.x_axis, _pad(bounds[0], bounds[1]), room=_room(spec, legend, horizontal=True)
        )
    x_room = _room(spec, legend, horizontal=True)
    angle = label_angle(spec.x_axis, x, x_room)
    x = _shorten(replace(x, label_angle=angle), x_room, spec.page_size_cm[1] / CM_PER_INCH * 72)
    y_room = _room(spec, legend, horizontal=False)
    y_room = replace(y_room, length=max(0.0, y_room.length - _label_depth(x, x_room)))
    y_room = replace(y_room, length=y_room.length * _y_title_share(spec, x, x_room))
    if spec.family is ChartFamily.BAR:
        brackets: list[Bracket] = []
        y = _value_axis(spec, spec.y_axis, data, positions, y_room, brackets)
        return AxesLayout(x, y, positions, slot, brackets=tuple(brackets))
    y = _axis(spec.y_axis, _pad(bounds[2], bounds[3]), room=y_room)
    return AxesLayout(x, y, {})


def _two_axes_layout(
    spec: ChartSpec, data: ChartData | None, legend: tuple[float, float]
) -> AxesLayout:
    """An XY graph with a Y axis on each side: each covers the series on it. A left axis
    with no series is a plain line."""
    right = frozenset(s.source for s in spec.series if spec.on_right(s))
    left = frozenset(s.source for s in spec.series) - right
    x_low, x_high, _low, _high = _xy_bounds(spec, data)
    ranges = [_pad(*_xy_bounds(spec, data, side)[2:]) for side in (left, right)]
    y_room = _room(spec, legend, horizontal=False)
    rough = _axis(spec.y2_axis, ranges[1], room=y_room)
    page_width = spec.page_size_cm[0] / CM_PER_INCH * 72.0
    right_room = right_axis_width(spec, rough) / page_width
    x_room = _room(spec, (legend[0] + right_room, legend[1]), horizontal=True)
    x = _axis(spec.x_axis, _pad(x_low, x_high), room=x_room)
    angle = label_angle(spec.x_axis, x, x_room)
    x = _shorten(replace(x, label_angle=angle), x_room, spec.page_size_cm[1] / CM_PER_INCH * 72)
    y_room = replace(y_room, length=max(0.0, y_room.length - _label_depth(x, x_room)))
    y_room = replace(y_room, length=y_room.length * _y_title_share(spec, x, x_room))
    y = _axis(spec.y_axis, ranges[0], room=y_room)
    if not left:
        y = replace(y, major=(), minor=())
    y2 = _axis(spec.y2_axis, ranges[1], room=y_room)
    return AxesLayout(x, y, {}, y2=y2, right=right, right_room=right_room)


COLOR_BAR_PT = 10.0
"""Width of a heat map's colour bar."""
COLOR_BAR_GAP_PT = 8.0
"""Space between the cells and the colour bar."""
NAME_PITCH_EM = 1.0
"""Space that a line of text takes among the names of rows or columns, in ems."""
THINNING = (1, 2, 5)
"""Names that do not all fit are shown every 1, 2, 5, 10, 20, 50 …"""


def _every(names: Sequence[str], pitch: float, need: float) -> int:
    """Which names of a heat map's rows or columns to show, ``pitch`` points apart, when
    each needs ``need`` points: every how many."""
    for decade in range(10):
        for step in THINNING:
            every: int = step * 10**decade
            if every * pitch >= need or every >= len(names):
                return every
    return max(len(names), 1)  # pragma: no cover


def _heat_map_layout(
    spec: ChartSpec, data: ChartData | None, legend: tuple[float, float]
) -> AxesLayout:
    """The rows and columns of a heat map, and its colour bar on the right."""
    heat = data.heat if data is not None else None
    columns: Sequence[str] = heat.columns if heat is not None else ()
    rows: Sequence[str] = heat.rows if heat is not None else ()
    n_columns, n_rows = max(len(columns), 1), max(len(rows), 1)
    page_w, page_h = (size / CM_PER_INCH * 72.0 for size in spec.page_size_cm)
    text = spec.tick_pt
    y_room = _room(spec, legend, horizontal=False)
    bar_axis = replace(spec.y2_axis, gridlines=Gridlines.NONE)
    span = color_range(spec, heat)
    # Across: what the row names, the colour bar and its axis leave for the cells.
    row_ticks = tuple(Tick(float(i), name) for i, name in enumerate(rows))
    y = _shorten_side(
        AxisLayout(-0.5, n_rows - 0.5, row_ticks, reversed=True), spec, LABEL_WIDTH_SHARE * page_w
    )
    char = char_em(spec, TextElement.TICK_LABELS) * text
    ticks = TICK_LENGTH_PT * 0.8 + spec.tick_length_pt
    names = max((len(t.label) for t in y.major), default=0) if spec.y_axis.show_labels else 0
    left = ticks + names * char + (1.2 * spec.axis_title_pt + 4.0 if spec.y_axis.title else 0.0)
    right = right_axis_width(spec, _axis(bar_axis, span, room=y_room)) if spec.show_legend else 0.0
    plot_w = page_w * (1.0 - legend[0]) - left - right - 4 * PAGE_PAD_PT
    beside = COLOR_BAR_GAP_PT + COLOR_BAR_PT if spec.show_legend else 0.0
    cells_w = max(plot_w - beside, 0.1 * page_w)
    shown = spec.show_legend and heat is not None  # its room is kept for the results
    unit = n_columns / cells_w  # X units per point
    end = n_columns - 0.5
    bar = (end + COLOR_BAR_GAP_PT * unit, end + beside * unit) if shown else None
    high = bar[1] if bar is not None else end
    x = AxisLayout(-0.5, high, tuple(Tick(float(i), name) for i, name in enumerate(columns)))
    x_room = Room((high + 0.5) / unit, text, True, char_em(spec, TextElement.TICK_LABELS))
    angle = label_angle(spec.x_axis, x, x_room)
    x = _shorten(replace(x, label_angle=angle), x_room, page_h)
    widest = max((len(t.label) for t in x.major), default=0) * char
    need = {0.0: widest + 0.5 * text, 45.0: ANGLED_PITCH_EM * text}.get(angle, NAME_PITCH_EM * text)
    x = replace(x, major=x.major[:: _every(columns, 1 / unit, need)])
    # Down: what the column names leave.
    from curvis.charts.legend import plot_size  # reads this module

    y_room = replace(y_room, length=plot_size(spec, AxesLayout(x, y, {}))[1])
    y = replace(y, major=y.major[:: _every(rows, y_room.length / n_rows, NAME_PITCH_EM * text)])
    y2 = _axis(bar_axis, span, room=y_room) if shown else None
    return AxesLayout(x, y, {}, y2=y2, right_room=right / page_w, color_bar=bar)


def right_axis_width(spec: ChartSpec, y2: AxisLayout) -> float:
    """The width of the right-hand Y axis with its ticks, labels and title, estimated in
    points."""
    width = TICK_LENGTH_PT * 0.8 + spec.tick_length_pt
    if spec.y2_axis.show_labels:
        longest = max((len(t.label) for t in y2.major), default=0)
        width += longest * char_em(spec, TextElement.TICK_LABELS) * spec.tick_pt
    if spec.y2_axis.title:
        width += 1.2 * spec.axis_title_pt + 4.0
    return width


def _horizontal_layout(
    spec: ChartSpec, data: ChartData | None, legend: tuple[float, float]
) -> AxesLayout:
    """Categories on the Y axis (the first at the top), values along X."""
    category, positions, slot = _category_axis(spec, data)
    top = category.high + category.low  # flip: the first category at the top
    positions = {s: top - p for s, p in positions.items()}
    ticks = tuple(Tick(top - t.value, t.label) for t in category.major)
    width = spec.page_size_cm[0] / CM_PER_INCH * 72.0
    y = _shorten_side(replace(category, major=ticks), spec, LABEL_WIDTH_SHARE * width)
    x_room = _room(spec, legend, horizontal=True)
    x = _value_axis(spec, spec.x_axis, data, positions, x_room)
    angle = label_angle(spec.x_axis, x, x_room)
    x = replace(x, label_angle=angle)
    return AxesLayout(x, y, positions, slot, horizontal=True)


WHOLE = 100.0 - 1e-9
"""Percentages that add up to 100, with rounding."""


def _histogram_layout(
    spec: ChartSpec, data: ChartData | None, legend: tuple[float, float]
) -> AxesLayout:
    """X spans the bins exactly, Y the counts from 0 (both linear)."""
    hist = data.histogram if data is not None else None
    visible = {s.source for s in spec.series if s.visible}
    if hist is not None and len(hist.breaks):
        low, high = float(hist.breaks[0]), float(hist.breaks[-1])
        tallest = max(
            (
                float(h.max())
                for (source, _c), h in zip(hist.counts, hist.heights, strict=True)
                if source in visible and len(h)
            ),
            default=0.0,
        )
    else:
        low, high, tallest = 0.0, 1.0, 0.0
    if not high > low:
        low, high = _pad(low, high)
    x_room = _room(spec, legend, horizontal=True)
    x = _axis(spec.x_axis, (low, high), log=False, room=x_room)
    x = replace(x, label_angle=label_angle(spec.x_axis, x, x_room))
    y_room = _room(spec, legend, horizontal=False)
    y_room = replace(y_room, length=max(0.0, y_room.length - _label_depth(x, x_room)))
    y_room = replace(y_room, length=y_room.length * _y_title_share(spec, x, x_room))
    top = max(tallest, 1) * (1 + PADDING)
    if spec.histogram_percent and tallest > WHOLE:
        top = 100.0  # a cumulative histogram ends there
    y = _axis(spec.y_axis, (0.0, top), log=False, room=y_room)
    return AxesLayout(x, y, {})


def _qq_layout(spec: ChartSpec, data: ChartData | None, legend: tuple[float, float]) -> AxesLayout:
    """Both axes span the actual and the predicted values of the shown series (both
    linear), so the line of identity is the diagonal when the ranges are automatic."""
    visible = {s.source for s in spec.series if s.visible}
    found = [
        np.concatenate([q.actual, q.predicted])
        for q in (data.qq if data is not None else ())
        if q.source in visible
    ]
    values = np.concatenate(found) if found else np.empty(0)
    values = values[np.isfinite(values)]
    if len(values):
        low, high = _pad(float(values.min()), float(values.max()))
    else:
        low, high = 0.0, 1.0
    x_room = _room(spec, legend, horizontal=True)
    x = _axis(spec.x_axis, (low, high), log=False, room=x_room)
    x = replace(x, label_angle=label_angle(spec.x_axis, x, x_room))
    y_room = _room(spec, legend, horizontal=False)
    y_room = replace(y_room, length=max(0.0, y_room.length - _label_depth(x, x_room)))
    y_room = replace(y_room, length=y_room.length * _y_title_share(spec, x, x_room))
    y = _axis(spec.y_axis, (low, high), log=False, room=y_room)
    return AxesLayout(x, y, {})


LABEL_WIDTH_SHARE = 0.4
"""Category names on the Y axis may take at most this share of the page width; longer
ones are shortened with an ellipsis."""


BOLD_WIDTH = 1.08
"""Bold letters are about this many times as wide as regular ones (to tell what fits)."""


def char_em(spec: ChartSpec, element: TextElement) -> float:
    """Average width of a character of ``element``'s text, roughly, in ems."""
    width = chart_font_info(spec.font).char_width_em
    return width * BOLD_WIDTH if spec.text_styles.of(element).bold else width


def _shorten_side(axis: AxisLayout, spec: ChartSpec, width: float) -> AxisLayout:
    """Labels of a vertical axis wider than ``width`` points, shortened with "…"."""
    char = char_em(spec, TextElement.TICK_LABELS) * spec.tick_pt
    longest = max(3, int(width / char))
    if all(len(t.label) <= longest for t in axis.major):
        return axis
    ticks = tuple(
        Tick(t.value, t.label if len(t.label) <= longest else t.label[: longest - 1] + ELLIPSIS)
        for t in axis.major
    )
    return replace(axis, major=ticks)


def _y_title_share(spec: ChartSpec, x: AxisLayout, x_room: Room) -> float:
    """The share of its height the plot keeps when it shrinks for a long Y axis title
    (:func:`fit_centred_title`), estimated from the page, the title, the X tick labels
    and the X axis title, so that the Y tick labels are thinned to the plot as drawn.
    With a Y axis on each side, the longer title counts."""
    titles = [spec.y_axis.title, spec.y2_axis.title if spec.has_right_axis else ""]
    title = max(titles, key=len)
    if not title:
        return 1.0
    height = spec.page_size_cm[1] / CM_PER_INCH * 72.0
    text = spec.tick_pt
    axis_title = spec.axis_title_pt
    ticks = TICK_LENGTH_PT * 0.8 + spec.tick_length_pt
    bottom = PAGE_PAD_PT + ticks
    if spec.x_axis.show_labels:
        bottom += 1.2 * text + _label_depth(x, x_room)
    if spec.x_axis.title:
        bottom += 1.2 * axis_title + 4.0
    top = PAGE_PAD_PT + text / 2
    if spec.title:
        title_char = char_em(spec, TextElement.TITLE) * spec.title_pt
        lines = math.ceil(len(spec.title) * title_char / max(x_room.length, 1.0))
        top = PAGE_PAD_PT + TITLE_PAD_PT + 1.2 * spec.title_pt * max(lines, 1)
    start, end = bottom, height - top
    if end - start <= 0:
        return 1.0
    length = len(title) * char_em(spec, TextElement.AXIS_TITLES) * axis_title
    centre = (start + end) / 2
    low, high = fit_centred_title(
        (start, end),
        (centre - length / 2, centre + length / 2),
        (PAGE_PAD_PT, height - PAGE_PAD_PT),
    )
    return 1.0 - (low + high) / (end - start)


def _label_depth(axis: AxisLayout, room: Room) -> float:
    """How much further down turned tick labels reach than level ones, in points."""
    if not axis.label_angle:
        return 0.0
    widest = max((len(t.label) for t in axis.major), default=0) * room.char_em * room.text_size
    return max(0.0, widest * math.sin(math.radians(axis.label_angle)) - room.text_size)


LEGEND_RIGHT_SHARE = 0.45
"""A legend wider than this share of the page goes under the plot instead."""
LEGEND_COLUMN_GAP_EM = 1.0
"""Space between the columns of a legend under the plot, in ems."""
LABEL_DEPTH_SHARE = 0.45
"""Turned tick labels may take at most this share of the page height; longer ones are
shortened with an ellipsis."""


def legend_entry_width(name: str, text_size: float, char_em: float = CHAR_WIDTH_EM) -> float:
    """Rough width of one legend entry (sample, gap and name), in points."""
    return (LEGEND_SAMPLE_EM + LEGEND_GAP_EM + len(name) * char_em) * text_size


def legend_columns(spec: ChartSpec, names: Sequence[str]) -> int:
    """Where the legend goes: 0 to the right of the plot (one column), otherwise under
    the plot in this many columns. It goes under the plot when, at the right, it would
    take more than :data:`LEGEND_RIGHT_SHARE` of the page width."""
    if not names:
        return 0
    width = spec.page_size_cm[0] / CM_PER_INCH * 72.0
    text = spec.legend_pt
    char = char_em(spec, TextElement.LEGEND)
    entry = max(legend_entry_width(n, text, char) for n in names)
    if entry + 2 * LEGEND_BORDER_EM * text <= LEGEND_RIGHT_SHARE * width:
        return 0
    gap = LEGEND_COLUMN_GAP_EM * text
    fit = max(1, int((width - 2 * LEGEND_BORDER_EM * text + gap) // (entry + gap)))
    columns = min(len(names), fit)
    rows = math.ceil(len(names) / columns)
    return math.ceil(len(names) / rows)  # balanced: no column shorter by more than one


def column_major(count: int, columns: int) -> list[int]:
    """The entries ``0 … count − 1`` laid out row by row in ``columns`` columns, in the
    order of a column-by-column layout (Matplotlib's legend) that puts them in the same
    places."""
    rows = math.ceil(count / columns) if columns else 0
    order = []
    for column in range(columns):
        for row in range(rows):
            index = row * columns + column
            if index < count:
                order.append(index)
    return order


def _shorten(axis: AxisLayout, room: Room, height: float) -> AxisLayout:
    """Turned labels that would reach deeper than :data:`LABEL_DEPTH_SHARE` of the page
    ``height`` (points), shortened with an ellipsis."""
    if not axis.label_angle:
        return axis
    reach = math.sin(math.radians(axis.label_angle)) * room.char_em * room.text_size
    longest = max(3, int(LABEL_DEPTH_SHARE * height / reach))
    if all(len(t.label) <= longest for t in axis.major):
        return axis
    ticks = tuple(
        Tick(t.value, t.label if len(t.label) <= longest else t.label[: longest - 1] + "…")
        for t in axis.major
    )
    return replace(axis, major=ticks)


def shorten_to_fit(text: str, width: float, measure: Callable[[str], float]) -> str:
    """``text`` whole if it fits in ``width``, otherwise its longest beginning that fits
    with an ellipsis after it (just the ellipsis if nothing does). ``measure`` gives the
    width of a text in the units of ``width``; each renderer measures with its own font
    engine, both on DejaVu Sans, so they shorten a title alike (DESIGN.md: the page
    leaves room for everything it shows)."""
    if not text or measure(text) <= width:
        return text
    low, high = 0, len(text) - 1  # the longest beginning that fits is text[:low]
    while low < high:
        middle = (low + high + 1) // 2
        if measure(text[:middle].rstrip() + ELLIPSIS) <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + ELLIPSIS


def wrap_to_fit(text: str, width: float, measure: Callable[[str], float]) -> tuple[str, ...]:
    """``text`` broken into lines no wider than ``width``, between words, filling each
    line before starting the next. A single word wider than ``width`` gets a line of its
    own, shortened with an ellipsis (:func:`shorten_to_fit`). ``measure`` gives the width
    of a text in the units of ``width``; each renderer measures with its own font engine,
    both on DejaVu Sans, so they break a title alike (DESIGN.md: the page leaves room for
    everything it shows)."""
    words = text.split()
    if not words:
        return ()
    if measure(" ".join(words)) <= width:
        return (" ".join(words),)
    lines: list[str] = []
    line = ""
    for word in words:
        joined = f"{line} {word}" if line else word
        if not line or measure(joined) <= width:
            line = joined
            continue
        lines.append(line)
        line = word
    lines.append(line)
    return tuple(shorten_to_fit(line, width, measure) for line in lines)


ANGLED_PITCH_EM = 1.6
"""Space along the axis that a label turned by 45° needs, in ems of the text size."""


def label_angle(axis: AxisSpec, layout: AxisLayout, room: Room) -> float:
    """Degrees to turn the X tick labels: the axis' choice, or for Auto 0° when the
    labels fit side by side, 45° when they do not and 90° when even that is too tight."""
    if axis.label_angle is not LabelAngle.AUTO:
        return float(axis.label_angle.value)
    labels = [t.label for t in layout.major if t.label]
    if not axis.show_labels or len(labels) < 2:
        return 0.0
    span = layout.high - layout.low
    values = sorted(t.value for t in layout.major)
    gap = min(b - a for a, b in itertools.pairwise(values))
    pitch = room.length * gap / span if span > 0 else room.length
    text = room.text_size
    widest = max(len(label) for label in labels) * room.char_em * text
    if widest + 0.5 * text <= pitch:
        return 0.0
    return 45.0 if ANGLED_PITCH_EM * text <= pitch else 90.0


def _room(spec: ChartSpec, legend: tuple[float, float], *, horizontal: bool) -> Room:
    """Room for the tick labels of the X (``horizontal``) or Y axis of ``spec``, beside a
    legend that takes ``legend`` (shares of the page width and height)."""
    width, height = (size / CM_PER_INCH * 72.0 for size in spec.page_size_cm)
    if horizontal:
        length = width * max(AXIS_SHARE - legend[0], 0.1)
    else:
        length = height * max(AXIS_SHARE - legend[1], 0.1)
    return Room(length, spec.tick_pt, horizontal, char_em(spec, TextElement.TICK_LABELS))


def _fits(ticks: Sequence[Tick], room: Room | None) -> bool:
    """True when ``ticks``' labels fit along the axis without running into each other."""
    if room is None or len(ticks) < 2:
        return True
    text = room.text_size
    if room.horizontal:
        need = max(len(t.label) for t in ticks) * room.char_em * text + text
    else:
        need = 1.6 * text
    return (len(ticks) - 1) * need <= room.length


def _category_axis(
    spec: ChartSpec, data: ChartData | None
) -> tuple[AxisLayout, dict[str, float], float]:
    """The category axis (upright: the first category at 0), where each shown series is
    drawn on it and the width of its place."""
    if is_grouped(spec):
        found = grouped_layout(grouped_entries(spec, data), spec.grouping)
        if spec.variant is ChartVariant.STACKED_BAR:
            # Each cluster is one bar.
            positions = {p.source: float(p.cluster) for p in found.places}
            ticks = tuple(Tick(float(i), name) for i, name in enumerate(found.clusters))
            return AxisLayout(-0.6, max(len(found.clusters), 1) - 0.4, ticks), positions, 1.0
        slot = CLUSTER_WIDTH / max(found.slots, 1)
        positions = {
            p.source: p.cluster - CLUSTER_WIDTH / 2 + (p.slot + 0.5) * slot for p in found.places
        }
        n = max(len(found.clusters), 1)
        ticks = tuple(Tick(float(i), name) for i, name in enumerate(found.clusters))
        return AxisLayout(-0.6, n - 0.4, ticks), positions, slot
    sources = shown_categories(spec, data)
    names = {c.source: c.name for c in data.categories} if data is not None else {}
    n = max(len(sources), 1)
    ticks = tuple(Tick(float(i), names.get(s, "")) for i, s in enumerate(sources))
    return AxisLayout(-0.6, n - 0.4, ticks), {s: float(i) for i, s in enumerate(sources)}, 1.0


def _level_axis(data: ChartData | None) -> AxisLayout:
    """Interaction graphs: the levels of the first factor at 0, 1, 2 …, with half a step
    of room at each end."""
    levels = data.levels if data is not None else ()
    n = max(len(levels), 1)
    return AxisLayout(-0.5, n - 0.5, tuple(Tick(float(i), name) for i, name in enumerate(levels)))


def _value_axis(
    spec: ChartSpec,
    axis: AxisSpec,
    data: ChartData | None,
    positions: dict[str, float],
    room: Room,
    brackets: list[Bracket] | None = None,
) -> AxisLayout:
    """The value axis of a bar-family graph: it covers everything drawn, and the
    comparison brackets (put in ``brackets``) when there are any."""
    shown: list[CategoryData] = (
        [c for c in data.categories if c.source in positions] if data is not None else []
    )
    log = value_axis_scale(spec) is Scale.LOG
    points = [c.values for c in shown if len(c.values)]
    variant = spec.variant
    if variant in ZERO_VARIANTS:
        values: list[float] = []
        for c in shown:
            if c.part is not None:
                values += [v for v in (c.part.end, c.part.error_end) if math.isfinite(v)]
            elif variant is not ChartVariant.STACKED_BAR and math.isfinite(c.center):
                values += [c.center, c.center - c.err_low, c.center + c.err_high]
        low, high = _bounds(points)
        values += [v for v in (low, high) if math.isfinite(v)]
        top = max([0.0, *values])
        bottom = min([0.0, *values])
        auto = (bottom, top + PADDING * ((top - bottom) or 1.0))
        if variant is ChartVariant.STACKED_BAR:
            if bottom < 0:  # negative parts can have error bars, as positive ones
                auto = (bottom - PADDING * (top - bottom), auto[1])
            elif spec.stacked_percent and top < 200.0 - WHOLE:
                auto = (0.0, 100.0)
        auto = _with_brackets(
            spec, axis, data, shown, positions, room, auto, (bottom, top), brackets, log=False
        )
        # A log axis cannot show 0: the Format dialog keeps bars linear.
        return _axis(axis, auto, log=False, room=room)
    found: list[np.ndarray] | list[float] = list(points)
    extra: list[float] = []
    for c in shown:
        if c.plot_box.n:
            extra += [c.plot_box.min, c.plot_box.max]
        if c.violin is not None and len(c.violin.grid):
            extra += [float(c.violin.grid[0]), float(c.violin.grid[-1])]
        if variant in VALUES_VARIANTS:
            extra += [v for v in (c.plot_mean, c.plot_low, c.plot_high) if math.isfinite(v)]
    low, high = _bounds([*found, np.asarray(extra, dtype=np.float64)])
    auto = _pad(low, high)
    if math.isfinite(low) and math.isfinite(high):
        auto = _with_brackets(
            spec, axis, data, shown, positions, room, auto, (low, high), brackets, log=log
        )
    return _axis(axis, auto, log=log, room=room)


def _wants_brackets(spec: ChartSpec, data: ChartData | None) -> bool:
    return data is not None and bool(data.pairs) and comparisons_drawn(spec)


def _with_brackets(
    spec: ChartSpec,
    axis: AxisSpec,
    data: ChartData | None,
    shown: Sequence[CategoryData],
    positions: dict[str, float],
    room: Room,
    auto: tuple[float, float],
    drawn: tuple[float, float],
    out: list[Bracket] | None,
    *,
    log: bool,
) -> tuple[float, float]:
    """``auto`` with its top raised over the comparison brackets, which go in ``out``.
    A top the user typed stays: the brackets are then sized for that range."""
    if not _wants_brackets(spec, data) or room.length <= 0:
        return auto
    assert data is not None
    tops = {c.source: category_top(c, spec.variant) for c in shown}
    if axis.maximum is None:
        low, high = drawn
        if axis.minimum is not None:
            low = math.log10(axis.minimum) if log else axis.minimum
        brackets, top = settle(
            data.pairs, positions, tops, low, high, room.length, spec.text_size, PADDING
        )
        if out is not None:
            out += brackets
        return auto[0], max(auto[1], top)
    final = _axis(axis, auto, log=log, room=room)
    em = spec.text_size * (final.high - final.low) / room.length
    if out is not None:
        out += place_brackets(data.pairs, positions, tops, em)
    return auto


def _xy_bounds(
    spec: ChartSpec, data: ChartData | None, only: Collection[str] | None = None
) -> tuple[float, float, float, float]:
    """The smallest and largest X and Y drawn of the shown series (of those in ``only``,
    when given)."""
    xs: list[np.ndarray] = []
    ys: list[np.ndarray] = []
    if data is not None:
        visible = {s.source for s in spec.series if s.visible}
        if only is not None:
            visible &= set(only)
        for series in data.xy:
            dots = series.dots_x is not None and len(series.dots_x) > 0
            if series.source not in visible or (len(series.px) == 0 and not dots):
                continue
            xs.append(series.px)
            ys.append(series.py)
            if series.dots_x is not None and series.dots_y is not None:
                xs.append(series.dots_x)
                ys.append(series.dots_y)
            with np.errstate(invalid="ignore"):
                ys.append(series.py + np.where(np.isfinite(series.err_high), series.err_high, 0))
                ys.append(series.py - np.where(np.isfinite(series.err_low), series.err_low, 0))
        for curve in data.curves:
            if curve.series_source not in visible or len(curve.px) == 0:
                continue
            xs.append(curve.px)
            ys.append(curve.py)
            if curve.show_band:
                ys += [curve.low, curve.high]
        for km in data.survival:
            if km.source not in visible or len(km.px) == 0:
                continue
            xs.append(km.px)
            ys.append(km.py)
            if spec.show_bands:
                ys += [km.low, km.high]
        if data.zero_line and xs:
            ys.append(np.zeros(1))  # a residual plot shows its line at 0
    x_low, x_high = _bounds(xs)
    y_low, y_high = _bounds(ys)
    return x_low, x_high, y_low, y_high


def _bounds(values: list[np.ndarray] | list[float]) -> tuple[float, float]:
    if not values:
        return math.nan, math.nan
    flat = np.concatenate([np.atleast_1d(np.asarray(v, dtype=np.float64)) for v in values])
    flat = flat[np.isfinite(flat)]
    if len(flat) == 0:
        return math.nan, math.nan
    return float(np.min(flat)), float(np.max(flat))


def _pad(low: float, high: float) -> tuple[float, float]:
    if not (math.isfinite(low) and math.isfinite(high)):
        return 0.0, 1.0
    span = high - low
    if span <= 0:
        half = abs(low) * 0.1 or 1.0
        return low - half, high + half
    return low - PADDING * span, high + PADDING * span


def _axis(
    axis: AxisSpec,
    auto: tuple[float, float],
    *,
    log: bool | None = None,
    room: Room | None = None,
) -> AxisLayout:
    """The layout of ``axis`` with the automatic range ``auto`` (plot coordinates);
    ``room`` thins the ticks to what fits."""
    is_log = axis.scale is Scale.LOG if log is None else log
    low, high = auto
    if axis.minimum is not None:
        low = math.log10(axis.minimum) if is_log else axis.minimum
    if axis.maximum is not None:
        high = math.log10(axis.maximum) if is_log else axis.maximum
    if not high > low:
        # A typed end on the wrong side of the automatic other end.
        if axis.minimum is not None and axis.maximum is None:
            high = low + max(abs(low) * 0.1, 1.0)
        else:
            low = high - max(abs(high) * 0.1, 1.0)
    if is_log:
        if axis.major_step is not None:
            major, minor = log_ticks(low, high, int(axis.major_step), fixed=True)
        else:
            for every in range(1, 13):
                major, minor = log_ticks(low, high, every)
                if len(major) <= 2 or _fits(major, room):
                    break
        if axis.minor_ticks == 0:
            minor = ()
        return AxisLayout(
            low,
            high,
            label_ticks(major, axis, log=True),
            minor,
            0.0,
            axis.reversed,
            axis.gridlines,
            log=True,
        )
    warp = axis_warp(axis, low, high)
    if warp is not None:
        return _broken_axis(axis, warp, room)
    ticks, minor = _linear_part(axis, low, high, room)
    labelled = label_ticks(ticks, axis, log=False)
    return AxisLayout(low, high, labelled, minor, 0.0, axis.reversed, axis.gridlines)


def _linear_part(
    axis: AxisSpec, low: float, high: float, room: Room | None
) -> tuple[tuple[Tick, ...], tuple[float, ...]]:
    """The major and minor ticks of ``low``–``high`` on a linear axis."""
    step = axis.major_step
    if step is not None and tick_count(low, high, step) <= MAX_TICKS:
        ticks = stepped_ticks(low, high, step)
    else:
        for target in range(TARGET_TICKS, 1, -1):
            ticks = linear_ticks(low, high, target)
            if len(ticks) <= 2 or _fits(ticks, room):
                break
    return ticks, minor_ticks(ticks, low, high, axis.minor_ticks or 0)


def _scaled(room: Room | None, above: list[Tick], below: list[Tick], span: float) -> Room | None:
    """``room`` for the two ticks either side of a gap: as long as the stretch between
    them (in proportion to the axis)."""
    if room is None:
        return None
    return replace(room, length=room.length * (above[0].value - below[-1].value) / span)


def axis_warp(axis: AxisSpec, low: float, high: float) -> Warp | None:
    """The warp of ``axis``' break on ``low``–``high``; None without a break, on a log
    axis, or when the break is not inside the range (a typed break the data moved)."""
    start, end = axis.break_from, axis.break_to
    if start is None or end is None or axis.scale is Scale.LOG:
        return None
    if not low < start < end < high:
        return None
    return Warp.of(low, high, start, end, axis.break_share)


def _broken_axis(axis: AxisSpec, warp: Warp, room: Room | None) -> AxisLayout:
    """A linear axis with a break: each part has its own ticks (a typed step is the
    same in both), with room for them in proportion to its length."""
    gap_start, gap_end = warp.gap
    span = warp.high - warp.low
    parts = (
        (warp.low, warp.start, (gap_start - warp.low) / span),
        (warp.end, warp.high, (warp.high - gap_end) / span),
    )
    labelled: list[list[Tick]] = []
    minor: list[float] = []
    for low, high, share in parts:
        part_room = replace(room, length=room.length * share) if room is not None else None
        ticks, part_minor = _linear_part(axis, low, high, part_room)
        moved = [replace(t, value=warp.value(t.value)) for t in label_ticks(ticks, axis, log=False)]
        labelled.append([t for t in moved if math.isfinite(t.value)])
        minor += [warp.value(v) for v in part_minor]
    below, above = labelled
    if below and above and not _fits((below[-1], above[0]), _scaled(room, above, below, span)):
        # The labels on either side of the gap would run into each other: the upper
        # part's first tick keeps its mark but not its label.
        above[0] = Tick(above[0].value, "")
    shown = below + above
    return AxisLayout(
        warp.low,
        warp.high,
        tuple(shown),
        tuple(v for v in minor if math.isfinite(v)),
        0.0,
        axis.reversed,
        axis.gridlines,
        warp,
    )


# --- ticks -------------------------------------------------------------------------------


def nice_step(span: float, target: int = TARGET_TICKS) -> float:
    """The 1, 2 or 5 × 10^k nearest to ``span / target``."""
    raw = span / max(target, 1)
    if raw <= 0 or not math.isfinite(raw):
        return 1.0
    power = 10.0 ** math.floor(math.log10(raw))
    ratio = raw / power
    factor = 1.0 if ratio < 1.5 else 2.0 if ratio < 3.0 else 5.0 if ratio < 7.0 else 10.0
    return factor * power


def linear_ticks(low: float, high: float, target: int = TARGET_TICKS) -> tuple[Tick, ...]:
    return stepped_ticks(low, high, nice_step(high - low, target))


def tick_count(low: float, high: float, step: float) -> int:
    """How many ticks ``step`` puts on ``low`` to ``high`` (at multiples of the step)."""
    if not (step > 0 and math.isfinite(low) and math.isfinite(high)):
        return 0
    span = (high - low) / step
    if span > 10 * MAX_TICKS:
        return 10 * MAX_TICKS + 1
    return math.floor(high / step + 1e-9) - math.ceil(low / step - 1e-9) + 1


def stepped_ticks(low: float, high: float, step: float) -> tuple[Tick, ...]:
    """Ticks at the multiples of ``step`` from ``low`` to ``high``, labelled with the
    decimals of the step."""
    first = math.ceil(low / step - 1e-9)
    last = math.floor(high / step + 1e-9)
    decimals = step_decimals(step)
    return tuple(Tick(i * step, format_tick(i * step, decimals)) for i in range(first, last + 1))


def step_decimals(step: float) -> int:
    """The decimals a label needs to show the multiples of ``step`` (0.25: 2)."""
    for decimals in range(0, 10):
        if abs(round(step, decimals) - step) <= 1e-9 * max(abs(step), 1e-300):
            return decimals
    return 10


def minor_ticks(major: Sequence[Tick], low: float, high: float, between: int) -> tuple[float, ...]:
    """``between`` minor ticks evenly between each two major ticks (and past the first
    and last major tick, up to the ends of the axis), of a linear axis."""
    if between <= 0 or len(major) < 2:
        return ()
    step = (major[1].value - major[0].value) / (between + 1)
    first = math.ceil(low / step - 1e-9)
    last = math.floor(high / step + 1e-9)
    every = between + 1
    origin = round(major[0].value / step)
    return tuple(i * step for i in range(first, last + 1) if (i - origin) % every)


def format_tick(value: float, decimals: int) -> str:
    """``value`` with the decimals of its axis' step, so labels line up (0.0, 0.5, 1.0)."""
    if value != 0 and (abs(value) >= 1e7 or abs(value) < 1e-6):
        return f"{value:.0e}"
    text = f"{value:.{decimals}f}"
    return text.lstrip("-") if float(text) == 0 else text


def log_label(value: float) -> str:
    """A log-axis label for ``value`` (not log10): 0.01, 1, 100, 1e+08."""
    return f"{value:.6g}" if 1e-6 <= abs(value) < 1e7 else f"{value:.0e}"


def log_ticks(
    low: float, high: float, every: int = 1, fixed: bool = False
) -> tuple[tuple[Tick, ...], tuple[float, ...]]:
    """Major and minor ticks of a log axis whose range is ``low``–``high`` in log10, with
    a major tick every ``every`` decades (at least every ``MAX_DECADES``-th, unless the
    user ``fixed`` the step)."""
    first, last = math.ceil(low - 1e-9), math.floor(high + 1e-9)
    fixed = fixed and last - first >= 1  # under a decade, a step of decades shows nothing
    if last - first < 1:
        # Less than a decade: linear steps of the values, placed at their log10.
        values = linear_ticks(10.0**low, 10.0**high, max(2, TARGET_TICKS + 1 - every))
        major = tuple(Tick(math.log10(t.value), log_label(t.value)) for t in values if t.value > 0)
        return major, ()
    if not fixed:
        every = max(every, math.ceil((last - first) / MAX_DECADES))
    major = tuple(Tick(float(d), log_label(10.0**d)) for d in range(first, last + 1, every))
    minor: list[float] = []
    for d in range(first - 1, last + 1):
        for k in range(2, 10) if every == 1 else range(1, 2):
            v = d + math.log10(k)
            if low <= v <= high and (every == 1 or (d - first) % every):
                minor.append(v)
    return major, tuple(minor)


# --- labels ------------------------------------------------------------------------------

SUPERSCRIPT_MINUS = "\u2212"
"""The minus sign of an exponent (drawn as a superscript)."""
TIMES = "\u00d7"


def label_ticks(ticks: Sequence[Tick], axis: AxisSpec, *, log: bool) -> tuple[Tick, ...]:
    """``ticks`` labelled as ``axis`` says (SPEC.md, Graphs: number format). Auto keeps
    the labels as made; the separator, prefix and suffix apply to every format."""
    fmt = axis.number_format
    if fmt is NumberFormat.POWERS and not log:
        fmt = NumberFormat.AUTO
    labelled: list[Tick] = []
    for tick in ticks:
        value = 10.0**tick.value if log else tick.value
        if fmt is NumberFormat.AUTO:
            runs: tuple[Run, ...] = (Run(_separated(tick.label, axis.separator.text)),)
        elif fmt is NumberFormat.DECIMALS:
            text = f"{value:.{axis.decimals}f}"
            if float(text) == 0:
                text = text.lstrip("-")
            runs = (Run(_separated(text, axis.separator.text)),)
        elif fmt is NumberFormat.POWERS:
            runs = _power(round(tick.value)) if _whole(tick.value) else _scientific(value)
        else:
            runs = _scientific(value)
        if axis.prefix or axis.suffix:
            runs = merge([Run(axis.prefix), *runs, Run(axis.suffix)])
        label = plain_text(runs)
        formatted = any(r.script is not Script.NORMAL for r in runs)
        labelled.append(Tick(tick.value, label, runs if formatted else ()))
    return tuple(labelled)


def _whole(value: float) -> bool:
    return abs(value - round(value)) < 1e-9


def _exponent(power: int) -> Run:
    text = str(abs(power))
    return Run(SUPERSCRIPT_MINUS + text if power < 0 else text, script=Script.SUPER)


def _power(power: int) -> tuple[Run, ...]:
    return (Run("10"), _exponent(power))


def _scientific(value: float) -> tuple[Run, ...]:
    """``value`` as a mantissa × 10 to a power, with the fewest digits that show it
    (0 is "0"; 1000 is 1 × 10³, as the labels next to it: 1.5 × 10³)."""
    if value == 0 or not math.isfinite(value):
        return (Run("0" if value == 0 else str(value)),)
    power = math.floor(math.log10(abs(value)) + 1e-12)
    mantissa = value / 10.0**power
    text = f"{mantissa:.6g}"
    if float(text) in (10.0, -10.0):  # rounded up to the next power
        power += 1
        text = f"{mantissa / 10:.6g}"
    return (Run(f"{text} {TIMES} 10"), _exponent(power))


def _separated(text: str, separator: str) -> str:
    """``text`` (a number as the labels write it) with ``separator`` between each three
    digits of its whole part; text with an exponent (1e+08) is left as it is."""
    if not separator or "e" in text:
        return text
    sign = "-" if text.startswith("-") else ""
    whole, dot, fraction = text.lstrip("-").partition(".")
    if not whole.isdigit() or len(whole) <= 4:  # 1000 stays: a separator from 10 000 on
        return text
    groups: list[str] = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return sign + separator.join(groups) + dot + fraction


__all__ = (
    "AxesLayout",
    "AxisLayout",
    "Tick",
    "axes_layout",
    "chart_font_path",
    "is_grouped",
    "linear_ticks",
    "log_ticks",
    "page_px",
    "points_to_px",
    "shorten_to_fit",
    "wrap_to_fit",
)
