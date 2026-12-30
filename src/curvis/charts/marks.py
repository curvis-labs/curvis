"""The marks of bar-family graphs: what both renderers draw, as plain shapes.

Bars, horizontal bars, boxes, violins, columns of values and histograms are turned into
rectangles, polygons, line segments and symbols in plot coordinates (log10 on a log
axis), with their colours and line widths in points. The Graph panel
(:mod:`curvis.charts.render_qt`) and the export (:mod:`curvis.charts.render_mpl`) only
draw these, so the two cannot place a mark differently.

- **Bars**: the mean, outlined in ink, with an ink error bar away from zero. Grouped,
  the bars of a cluster touch.
- **Boxes**: Q1 to Q3 lightly filled, the median, whiskers to the minimum and maximum.
- **Violins**: the density outline, as wide as the place allows where it is highest,
  lightly filled; the median as a solid line and the quartiles as dashed ones across.
  A group of one value has only its median line.
- **Column scatter**: each value as a symbol, with the mean as a line and its error bar
  (both ways) in ink.
- **Stacked bars**: the parts of a bar on top of each other, away from 0, with their error
  bars pointing away from it. Individual values are symbols in the colour of their part,
  outlined in ink, as they can reach into the next one.
- **Before-after**: each value as a symbol, the values of a row joined by lines in ink (in
  the line style and width of the series they start from), and optionally the mean as on a
  column scatter.
- **Individual values** (bar, box and violin): the values as symbols over the mark,
  spread sideways so they do not hide each other.
- **Histograms**: a bar per bin, outlined in ink; several series are see-through.
- **QQ plots**: each value (X) against the value a normal distribution predicts for it
  (Y), as symbols in the series' colour, with the line of identity over them in ink.

- **Heat maps**: a grid of coloured cells and the colour bar, a pale diagonal line through
  each empty cell, and optionally the values as text.

A horizontal graph is laid out upright and its coordinates swapped at the end.

Symbols of one column are spread like a dot plot: values closer than a symbol's height
share a row, and the symbols of a row sit side by side, centred, squeezed together when
the place is too narrow. The spread is worked out from the page size, so it is the same
on screen and on export.

Pure: no Qt and no Matplotlib.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

import numpy as np
import numpy.typing as npt

from curvis.analysis.result import format_number
from curvis.charts.axes import (
    AXIS_SHARE,
    AXIS_WIDTH_PT,
    BAR_WIDTH,
    BOX_FILL_ALPHA,
    BOX_LINE_PT,
    BOX_WIDTH,
    CM_PER_INCH,
    SCATTER_WIDTH,
    VIOLIN_WIDTH,
    AxesLayout,
    Tick,
    axes_layout,
    char_em,
    grid_color,
    grouped_entries,
    is_grouped,
    label_ticks,
)
from curvis.charts.color_scales import STEPS, colors_at, luminance, rgb_of, shares
from curvis.charts.data import CategoryData, ChartData
from curvis.charts.grouping import grouped_layout
from curvis.charts.heat_map import Cell, HeatData, color_range
from curvis.charts.spec import (
    HORIZONTAL_VARIANTS,
    VALUES_VARIANTS,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Frame,
    LineStyle,
    NumberFormat,
    Scaling,
    SeriesSpec,
    Symbol,
    TextElement,
)

type FloatArray = npt.NDArray[np.float64]
type Point = tuple[float, float]

GROUPED_BOX_SHARE = 0.8
"""Grouped boxes and columns of values take this share of their place."""
GROUPED_VIOLIN_SHARE = 0.9
MEAN_LINE_WIDTH = 0.4
"""Width of a column scatter's mean line, in category units."""
POINTS_SHARE = 0.8
"""Individual values spread over this share of the bar, box or violin."""
HISTOGRAM_ALPHA = 0.55
"""Fill of a histogram's bars when it shows several series."""


@dataclass(frozen=True)
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float
    fill: str
    fill_alpha: float
    edge: str
    edge_pt: float


@dataclass(frozen=True)
class Polygon:
    xs: FloatArray
    ys: FloatArray
    fill: str
    fill_alpha: float
    edge: str
    edge_pt: float


@dataclass(frozen=True)
class Lines:
    segments: tuple[tuple[Point, Point], ...]
    color: str
    width_pt: float
    style: LineStyle = LineStyle.SOLID


@dataclass(frozen=True)
class Points:
    xs: FloatArray
    ys: FloatArray
    symbol: Symbol
    size_pt: float
    color: str
    edge: str | None = None
    """The colour of the outline (None: that of the symbol)."""


@dataclass(frozen=True)
class Label:
    """A line of text centred on ``x`` with its bottom at ``y`` (plot coordinates): the
    text of a comparison bracket. On a reversed value axis it ``hangs``: its top is at
    ``y``, so it still reads away from the bracket."""

    x: float
    y: float
    text: str
    color: str
    size_pt: float
    hangs: bool = False


@dataclass(frozen=True)
class Cells:
    """A grid of coloured cells between ``x0`` and ``x1``, and ``y0`` and ``y1``, each as
    wide and as high as the others."""

    x0: float
    y0: float
    x1: float
    y1: float
    colors: npt.NDArray[np.uint8]
    """Rows × columns × (red, green, blue): the first row at ``y0``, the first column at
    ``x0``."""


@dataclass(frozen=True)
class CellText:
    """The values written in the cells of a heat map, each centred on its point."""

    xs: FloatArray
    ys: FloatArray
    texts: tuple[str, ...]
    colors: tuple[str, ...]
    size_pt: float


@dataclass(frozen=True)
class LegendEntry:
    name: str
    """The entry's own name (a label typed for it: curvis.charts.legend_labels)."""
    color: str
    fill_alpha: float = 1.0
    edge: str | None = None
    """Outline of a patch (None: the fill colour)."""
    symbol: Symbol | None = None
    """A symbol instead of a patch."""
    size_pt: float = 7.0
    sources: tuple[str, ...] = ()
    """The series the entry stands for."""


@dataclass(frozen=True)
class Hit:
    """Where a mark answers a hover: a box in plot coordinates."""

    x0: float
    y0: float
    x1: float
    y1: float
    source: str
    bin: int = -1
    """Histograms: the bin under the pointer; QQ plots: the point's index."""

    def contains(self, x: float, y: float) -> bool:
        return min(self.x0, self.x1) <= x <= max(self.x0, self.x1) and min(
            self.y0, self.y1
        ) <= y <= max(self.y0, self.y1)


@dataclass
class Marks:
    """Drawn in this order: cells, polygons and rectangles, lines, points, then the lines
    that go over the points (a column scatter's mean and error bars, comparison
    brackets) and the labels (the brackets' text) or the text of the cells."""

    cells: list[Cells] = field(default_factory=list)
    shapes: list[Rect | Polygon] = field(default_factory=list)
    lines: list[Lines] = field(default_factory=list)
    points: list[Points] = field(default_factory=list)
    over: list[Lines] = field(default_factory=list)
    labels: list[Label] = field(default_factory=list)
    legend: list[LegendEntry] = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    cell_text: CellText | None = None


def bar_marks(spec: ChartSpec, data: ChartData, layout: AxesLayout) -> Marks:
    """The marks of a bar-family graph or a heat map (in plot coordinates of ``layout``)."""
    if spec.family is ChartFamily.HEAT_MAP:
        return _heat_map(spec, data, layout)
    if spec.variant is ChartVariant.HISTOGRAM:
        return _histogram(spec, data)
    if spec.variant is ChartVariant.QQ_PLOT:
        return _qq(spec, data, layout)
    marks = Marks()
    styles = {s.source: s for s in spec.series}
    shown = [c for c in data.categories if c.source in layout.positions]
    grouped = is_grouped(spec)
    ink = spec.palette.ink
    spread = _Spread(spec, layout)
    for c in shown:
        style, at = styles[c.source], layout.positions[c.source]
        if spec.variant in (ChartVariant.BAR, ChartVariant.HORIZONTAL_BAR):
            width = layout.slot if grouped else BAR_WIDTH
            _bar(marks, c, style, at, width, ink, spread.category_per_pt)
            dots = ink
        elif spec.variant is ChartVariant.BOX:
            width = layout.slot * GROUPED_BOX_SHARE if grouped else BOX_WIDTH
            _box(marks, c, style, at, width)
            dots = style.color
        elif spec.variant is ChartVariant.VIOLIN:
            width = layout.slot * GROUPED_VIOLIN_SHARE if grouped else VIOLIN_WIDTH
            _violin(marks, c, style, at, width)
            dots = style.color
        elif spec.variant is ChartVariant.STACKED_BAR:
            width = BAR_WIDTH
            _part(marks, c, style, at, width, ink, spread.category_per_pt)
            dots = style.color
        else:  # column scatter, before-after
            width = layout.slot * GROUPED_BOX_SHARE if grouped else SCATTER_WIDTH
            _mean_and_error(marks, c, style, at, width, ink, spread.category_per_pt)
            dots = style.color
        if len(c.values):
            symbol = style.symbol if style.symbol is not Symbol.NONE else Symbol.CIRCLE
            if spec.variant is ChartVariant.BEFORE_AFTER:
                offsets = np.zeros(len(c.values))  # where the lines end
            else:
                share = 1.0 if spec.variant is ChartVariant.COLUMN_SCATTER else POINTS_SHARE
                offsets = spread.offsets(c.values, style.size, width * share)
            edge = ink if spec.variant is ChartVariant.STACKED_BAR else None
            marks.points.append(Points(at + offsets, c.values, symbol, style.size, dots, edge))
    if spec.variant is ChartVariant.BEFORE_AFTER:
        _row_lines(marks, shown, styles, layout, ink)
    _category_legend(marks, spec, data, layout)
    _brackets(marks, spec, layout)
    if spec.variant in HORIZONTAL_VARIANTS:
        return _swapped(marks)
    return marks


# --- marks -----------------------------------------------------------------------------


def _brackets(marks: Marks, spec: ChartSpec, layout: AxesLayout) -> None:
    """The comparison brackets the layout placed, in ink, with their text."""
    if not layout.brackets:
        return
    ink = spec.palette.ink
    segments: list[tuple[Point, Point]] = []
    for b in layout.brackets:
        segments += [
            ((b.x0, b.y_leg), (b.x0, b.y)),
            ((b.x0, b.y), (b.x1, b.y)),
            ((b.x1, b.y), (b.x1, b.y_leg)),
        ]
        hangs = layout.y.reversed
        marks.labels.append(Label(b.x_text, b.y_text, b.text, ink, spec.text_size, hangs))
    marks.over.append(Lines(tuple(segments), ink, AXIS_WIDTH_PT))


def error_bar_look(style: SeriesSpec, ink: str) -> tuple[str, float]:
    """The colour and line width (points) of the error bars of a bar or column scatter:
    the series' own, or ink and the box line width (Auto)."""
    e = style.error_style
    color = e.color if e.color is not None else ink
    return color, e.line_width if e.line_width is not None else BOX_LINE_PT


def _cap(style: SeriesSpec, auto: float, per_pt: float) -> float:
    """Half the width of an error bar's caps, in category units."""
    width = style.error_style.cap_width
    return auto if width is None else width / 2 * per_pt


def _bar(
    marks: Marks,
    c: CategoryData,
    style: SeriesSpec,
    at: float,
    width: float,
    ink: str,
    per_pt: float,
) -> None:
    half = width / 2
    height = c.center if math.isfinite(c.center) else 0.0
    marks.shapes.append(
        Rect(at - half, 0.0, at + half, height, style.color, 1.0, ink, AXIS_WIDTH_PT)
    )
    low, high = c.center - c.err_low, c.center + c.err_high
    marks.hits.append(Hit(at - half, min(0.0, low), at + half, max(0.0, high), c.source))
    if not math.isfinite(c.center) or (c.err_high <= 0 and c.err_low <= 0):
        return
    cap = _cap(style, width / 6, per_pt)
    segments: list[tuple[Point, Point]] = [((at, low), (at, high))]
    for end, reach in ((high, c.err_high), (low, c.err_low)):
        if reach > 0 and cap > 0:
            segments.append(((at - cap, end), (at + cap, end)))
    color, line_width = error_bar_look(style, ink)
    marks.lines.append(Lines(tuple(segments), color, line_width))


def _part(
    marks: Marks,
    c: CategoryData,
    style: SeriesSpec,
    at: float,
    width: float,
    ink: str,
    per_pt: float,
) -> None:
    """A part of a stacked bar, with its error bar away from 0."""
    part = c.part
    if part is None:
        return
    half = width / 2
    marks.shapes.append(
        Rect(at - half, part.start, at + half, part.end, style.color, 1.0, ink, AXIS_WIDTH_PT)
    )
    marks.hits.append(Hit(at - half, part.start, at + half, part.end, c.source))
    if not math.isfinite(part.error_end) or part.error_end == part.end:
        return
    cap = _cap(style, width / 6, per_pt)
    segments: list[tuple[Point, Point]] = [((at, part.end), (at, part.error_end))]
    if cap > 0:
        segments.append(((at - cap, part.error_end), (at + cap, part.error_end)))
    marks.lines.append(Lines(tuple(segments), *error_bar_look(style, ink)))


def row_line_style(style: SeriesSpec) -> LineStyle:
    """Before-after graphs always join their values, so "no line" means a solid one."""
    return LineStyle.SOLID if style.line_style is LineStyle.NONE else style.line_style


def _row_lines(
    marks: Marks,
    shown: list[CategoryData],
    styles: dict[str, SeriesSpec],
    layout: AxesLayout,
    ink: str,
) -> None:
    """Before-after: a line between the values of each row in neighbouring series."""
    by_source = {c.source: c for c in shown}
    for c in shown:
        before = by_source.get(c.joined_to or "")
        if before is None:
            continue
        style = styles[before.source]
        both = np.isfinite(before.row_values) & np.isfinite(c.row_values)
        if not np.any(both):
            continue
        x0, x1 = layout.positions[before.source], layout.positions[c.source]
        ends = zip(before.row_values[both].tolist(), c.row_values[both].tolist(), strict=True)
        segments = tuple(((x0, y0), (x1, y1)) for y0, y1 in ends)
        marks.lines.append(Lines(segments, ink, style.line_width, row_line_style(style)))


def _box(marks: Marks, c: CategoryData, style: SeriesSpec, at: float, width: float) -> None:
    b = c.plot_box
    if b.n == 0:
        return
    half, cap = width / 2, width / 4
    color = style.color
    marks.shapes.append(
        Rect(at - half, b.q1, at + half, b.q3, color, BOX_FILL_ALPHA, color, BOX_LINE_PT)
    )
    marks.lines.append(
        Lines(
            (
                ((at - half, b.median), (at + half, b.median)),
                ((at, b.q3), (at, b.max)),
                ((at, b.q1), (at, b.min)),
                ((at - cap, b.max), (at + cap, b.max)),
                ((at - cap, b.min), (at + cap, b.min)),
            ),
            color,
            BOX_LINE_PT,
        )
    )
    marks.hits.append(Hit(at - half, b.min, at + half, b.max, c.source))


def _violin(marks: Marks, c: CategoryData, style: SeriesSpec, at: float, width: float) -> None:
    b, violin, color = c.plot_box, c.violin, style.color
    if b.n == 0:
        return
    half = width / 2
    if violin is None or len(violin.grid) == 0:
        # One value: its median line, half as wide as a violin.
        marks.lines.append(
            Lines((((at - half / 2, b.median), (at + half / 2, b.median)),), color, BOX_LINE_PT)
        )
        marks.hits.append(Hit(at - half, b.median, at + half, b.median, c.source))
        return
    grid, density = violin.grid, violin.density
    peak = float(density.max())
    reach = density / peak * half if peak > 0 else np.zeros_like(density)
    xs = np.concatenate([at + reach, (at - reach)[::-1]])
    ys = np.concatenate([grid, grid[::-1]])
    marks.shapes.append(Polygon(xs, ys, color, BOX_FILL_ALPHA, color, BOX_LINE_PT))

    def across(value: float) -> tuple[Point, Point]:
        r = float(np.interp(value, grid, reach)) if grid[-1] > grid[0] else half
        return ((at - r, value), (at + r, value))

    marks.lines.append(Lines((across(b.median),), color, BOX_LINE_PT))
    marks.lines.append(Lines((across(b.q1), across(b.q3)), color, AXIS_WIDTH_PT, LineStyle.DASH))
    marks.hits.append(Hit(at - half, float(grid[0]), at + half, float(grid[-1]), c.source))


def _mean_and_error(
    marks: Marks,
    c: CategoryData,
    style: SeriesSpec,
    at: float,
    width: float,
    ink: str,
    per_pt: float,
) -> None:
    half = MEAN_LINE_WIDTH / SCATTER_WIDTH * width / 2
    mean: list[tuple[Point, Point]] = []
    error: list[tuple[Point, Point]] = []
    if math.isfinite(c.plot_mean):
        mean.append(((at - half, c.plot_mean), (at + half, c.plot_mean)))
        cap = _cap(style, half / 2, per_pt)
        for end in (c.plot_low, c.plot_high):
            if math.isfinite(end) and end != c.plot_mean:
                error.append(((at, c.plot_mean), (at, end)))
                if cap > 0:
                    error.append(((at - cap, end), (at + cap, end)))
    color, line_width = error_bar_look(style, ink)
    if (color, line_width) == (ink, BOX_LINE_PT):
        mean, error = mean + error, []  # drawn as one, in ink
    if mean:
        marks.over.append(Lines(tuple(mean), ink, BOX_LINE_PT))
    if error:
        marks.over.append(Lines(tuple(error), color, line_width))
    if len(c.values):
        low, high = float(c.values.min()), float(c.values.max())
        marks.hits.append(Hit(at - width / 2, low, at + width / 2, high, c.source))


def _histogram(spec: ChartSpec, data: ChartData) -> Marks:
    marks = Marks()
    hist = data.histogram
    if hist is None or len(hist.breaks) < 2:
        return marks
    styles = {s.source: s for s in spec.series}
    shown = [
        (source, heights)
        for (source, _c), heights in zip(hist.counts, hist.heights, strict=True)
        if styles[source].visible
    ]
    alpha = 1.0 if len(shown) <= 1 else HISTOGRAM_ALPHA
    ink = spec.palette.ink
    edges = hist.breaks
    names = dict(zip((source for source, _c in hist.counts), hist.names, strict=False))
    for source, heights in shown:
        color = styles[source].color
        for k, count in enumerate(heights.tolist()):
            if count <= 0:
                continue
            x0, x1 = float(edges[k]), float(edges[k + 1])
            marks.shapes.append(Rect(x0, 0.0, x1, float(count), color, alpha, ink, AXIS_WIDTH_PT))
            marks.hits.append(Hit(x0, 0.0, x1, float(count), source, k))
        if spec.show_legend and styles[source].in_legend:
            name = names.get(source, "")
            marks.legend.append(LegendEntry(name, color, alpha, ink, sources=(source,)))
    return marks


QQ_HIT_SHARE = 0.01
"""A QQ point answers a hover within this share of each axis' span."""


def _qq(spec: ChartSpec, data: ChartData, layout: AxesLayout) -> Marks:
    marks = Marks()
    ink = spec.palette.ink
    low = max(min(layout.x.low, layout.x.high), min(layout.y.low, layout.y.high))
    high = min(max(layout.x.low, layout.x.high), max(layout.y.low, layout.y.high))
    if high > low:
        marks.over.append(Lines((((low, low), (high, high)),), ink, AXIS_WIDTH_PT))
    styles = {s.source: s for s in spec.series}
    dx = abs(layout.x.high - layout.x.low) * QQ_HIT_SHARE
    dy = abs(layout.y.high - layout.y.low) * QQ_HIT_SHARE
    for q in data.qq:
        style = styles.get(q.source)
        if style is None or not style.visible:
            continue
        symbol = style.symbol if style.symbol is not Symbol.NONE else Symbol.CIRCLE
        marks.points.append(Points(q.actual, q.predicted, symbol, style.size, style.color))
        for k, (x, y) in enumerate(zip(q.actual.tolist(), q.predicted.tolist(), strict=True)):
            marks.hits.append(Hit(x - dx, y - dy, x + dx, y + dy, q.source, k))
        if spec.show_legend and style.in_legend:
            marks.legend.append(
                LegendEntry(
                    q.name, style.color, symbol=symbol, size_pt=style.size, sources=(q.source,)
                )
            )
    return marks


# --- legend ------------------------------------------------------------------------------


LINED_CELL_PT = 4.0
"""Empty cells at least this wide and high get a diagonal line; smaller ones are grey."""
EMPTY_LINE_PT = 0.5
MIN_CELL_TEXT_PT = 5.0
"""Values in the cells are not smaller than this: then they are not drawn."""
CELL_TEXT_WIDTH = 0.9
"""They take at most this share of the width of a cell."""
CELL_BASELINE_EM = 0.36
"""How far under the middle of a cell the baseline of its value is: half a digit's height."""
TIP_SHARE = 0.03
"""The pointed end of a colour bar with values beyond it, as a share of its height."""


def cell_size(spec: ChartSpec, data: ChartData, layout: AxesLayout) -> tuple[float, float]:
    """The width and height of a heat map's cells in points, estimated from the page."""
    from curvis.charts.legend import plot_size  # reads this module

    width, height = plot_size(spec, layout)
    return width / (layout.x.high - layout.x.low), height / (layout.y.high - layout.y.low)


def cell_texts(spec: ChartSpec, heat: HeatData) -> tuple[FloatArray, FloatArray, list[str]]:
    """The values to write in the cells of ``heat``: their columns, rows and texts, in the
    number format of the colour bar (Auto: :func:`_format_all`)."""
    rows, columns = np.nonzero(heat.state == Cell.VALUE)
    values = heat.values[rows, columns].tolist()
    if spec.y2_axis.number_format is NumberFormat.AUTO:
        scored = bool(heat.symbol) or heat.scaling is not Scaling.NONE
        texts = _format_all(values, scored)
    else:
        ticks = label_ticks([Tick(v, "") for v in values], spec.y2_axis, log=False)
        # An exponent cannot be raised in a cell's plain text: "1.50e-03".
        texts = [f"{v:.2e}" if t.runs else t.label for v, t in zip(values, ticks, strict=True)]
    return columns.astype(np.float64), rows.astype(np.float64), texts


def _format_all(values: Sequence[float], scored: bool) -> list[str]:
    """``values`` with the same decimals: 2 for scores, else as many as give the largest 3
    digits. Very large or small ones as 1.50e+06."""
    if scored:
        spec = ".2f"
    else:
        largest = max((abs(v) for v in values if math.isfinite(v)), default=0.0)
        if largest == 0:
            spec = ".0f"
        elif 1e-3 <= largest < 1e5:
            spec = f".{max(0, 2 - math.floor(math.log10(largest)))}f"
        else:
            spec = ".2e"
    texts = [format(v, spec) if math.isfinite(v) else format_number(v) for v in values]
    return [t if t.strip("-0.") else t.lstrip("-") for t in texts]  # no -0.00


def cell_text_size(spec: ChartSpec, texts: Sequence[str], size: tuple[float, float]) -> float:
    """The size in points of the values in cells of ``size``: that of the tick labels, or
    smaller to fit. 0: they do not fit."""
    longest = max((len(t) for t in texts), default=0)
    if longest == 0:
        return 0.0
    char = char_em(spec, TextElement.TICK_LABELS)
    fits = min(size[0] * CELL_TEXT_WIDTH / (longest * char), size[1] / 1.2, spec.tick_pt)
    return fits if fits >= MIN_CELL_TEXT_PT else 0.0


VALUES_DO_NOT_FIT = "The cells are too small to show their values."


def heat_map_notes(spec: ChartSpec, data: ChartData | None) -> list[str]:
    """What to say about a heat map as it is drawn at its size."""
    if data is None or data.heat is None or not spec.heat_map.show_values:
        return []
    if spec.family is not ChartFamily.HEAT_MAP or not data.heat.values.size:
        return []
    layout = axes_layout(spec, data, (0.0, 0.0))
    size = cell_size(spec, data, layout)
    if _too_small(spec, size):
        return [VALUES_DO_NOT_FIT]
    texts = cell_texts(spec, data.heat)[2]
    return [] if not texts or cell_text_size(spec, texts, size) else [VALUES_DO_NOT_FIT]


def _too_small(spec: ChartSpec, size: tuple[float, float]) -> bool:
    """Whether not even one character fits in a cell (so that no text needs to be made)."""
    return not cell_text_size(spec, "0", size)


def _heat_map(spec: ChartSpec, data: ChartData, layout: AxesLayout) -> Marks:
    """The cells, the lines through empty ones, the values and the colour bar."""
    marks = Marks()
    heat = data.heat
    if heat is None or heat.values.size == 0:
        return marks
    look = spec.heat_map
    ink, page = spec.palette.ink, spec.palette.page
    low, high = color_range(spec, heat)
    middle = look.middle if look.diverging else None
    colors = colors_at(
        shares(heat.values, low, high, middle), look.color_scale, look.reverse_colors
    )
    n_rows, n_columns = heat.values.shape
    size = cell_size(spec, data, layout)
    blank = heat.state != Cell.VALUE
    if blank.any():
        lined = min(size) >= LINED_CELL_PT
        colors[blank] = rgb_of(page if lined else grid_color(ink, page, EMPTY_INK_SHARE))
        if lined:
            at = np.argwhere(blank)
            segments = tuple(
                ((j - 0.5, i + 0.5), (j + 0.5, i - 0.5)) for i, j in at.astype(float).tolist()
            )
            marks.lines.append(
                Lines(segments, grid_color(ink, page, EMPTY_INK_SHARE), EMPTY_LINE_PT)
            )
    edges = (-0.5, -0.5, n_columns - 0.5, n_rows - 0.5)
    marks.cells.append(Cells(*edges, colors))
    outlines = [_outline(*edges)]
    if layout.color_bar is not None:
        x0, x1 = layout.color_bar
        steps = np.linspace(high, low, 2 * STEPS + 1)
        centres = (steps[:-1] + steps[1:]) / 2
        bar = colors_at(shares(centres, low, high, middle), look.color_scale, look.reverse_colors)
        marks.cells.append(Cells(x0, edges[1], x1, edges[3], bar[:, None, :]))
        # The value at each end is on the bar's side of it: reversed, the highest is below.
        shown = heat.values[~blank]
        beyond = [bool(np.any(shown > high)), bool(np.any(shown < low))]
        if spec.y2_axis.reversed:
            marks.cells[-1] = replace(marks.cells[-1], colors=bar[::-1, None, :])
            beyond.reverse()
        outlines.append(_bar_outline(marks, x0, x1, edges[1], edges[3], beyond, page))
    if spec.frame is Frame.BOX:
        for outline in outlines:
            marks.over.append(Lines(outline, ink, spec.axis_width_pt))
    if look.show_values and not _too_small(spec, size):
        xs, ys, texts = cell_texts(spec, heat)
        text_size = cell_text_size(spec, texts, size)
        if text_size:
            on = luminance(colors[ys.astype(np.intp), xs.astype(np.intp)])
            pair = luminance([rgb_of(ink), rgb_of(page)])
            # The WCAG contrast of the ink and of the page's colour with each cell.
            contrast = [(np.maximum(on, own) + 0.05) / (np.minimum(on, own) + 0.05) for own in pair]
            inked = (contrast[0] >= contrast[1]).tolist()
            marks.cell_text = CellText(
                xs, ys, tuple(texts), tuple(ink if i else page for i in inked), text_size
            )
    return marks


EMPTY_INK_SHARE = 0.5
"""How much of the ink the line through an empty cell has."""


def _outline(x0: float, y0: float, x1: float, y1: float) -> tuple[tuple[Point, Point], ...]:
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    return tuple(itertools.pairwise(corners))


def _bar_outline(
    marks: Marks, x0: float, x1: float, top: float, bottom: float, beyond: list[bool], page: str
) -> tuple[tuple[Point, Point], ...]:
    """The outline of a colour bar. An end with values ``beyond`` it (at the top, at the
    bottom) is pointed: its corners get the colour of the ``page``."""
    centre = (x0 + x1) / 2
    corners: list[Point] = []
    for tip, end, inside in zip(beyond, (top, bottom), (1, -1), strict=True):
        ends = (x0, x1) if inside == 1 else (x1, x0)
        if not tip:
            corners += [(ends[0], end), (ends[1], end)]
            continue
        base = end + inside * TIP_SHARE * (bottom - top)
        corners += [(ends[0], base), (centre, end), (ends[1], base)]
        for x in ends:
            marks.shapes.append(
                Polygon(np.array([x, centre, x]), np.array([end, end, base]), page, 1.0, page, 0.6)
            )
    return tuple(itertools.pairwise([*corners, corners[0]]))


def _category_legend(marks: Marks, spec: ChartSpec, data: ChartData, layout: AxesLayout) -> None:
    if not spec.show_legend:
        return
    styles = {s.source: s for s in spec.series}
    ink = spec.palette.ink
    scatter = spec.variant in VALUES_VARIANTS

    def entry(name: str, style: SeriesSpec, sources: tuple[str, ...]) -> LegendEntry:
        if scatter:
            symbol = style.symbol if style.symbol is not Symbol.NONE else Symbol.CIRCLE
            return LegendEntry(
                name, style.color, symbol=symbol, size_pt=style.size, sources=sources
            )
        return LegendEntry(name, style.color, edge=ink, sources=sources)

    if is_grouped(spec):
        found = grouped_layout(grouped_entries(spec, data), spec.grouping)
        listed: dict[str, bool] = {}
        first: dict[str, SeriesSpec] = {}
        for p in found.places:
            style = styles[p.source]
            first.setdefault(p.color_key, style)
            listed[p.color_key] = listed.get(p.color_key, False) or style.in_legend
        for key, name in found.legend():
            if listed.get(key):
                marks.legend.append(entry(name, first[key], found.sources(key)))
        return
    for c in data.categories:
        if c.source in layout.positions and styles[c.source].in_legend:
            marks.legend.append(entry(c.name, styles[c.source], (c.source,)))


# --- spreading values ----------------------------------------------------------------


class _Spread:
    """Sideways offsets of a column of symbols (category units), from the page size."""

    def __init__(self, spec: ChartSpec, layout: AxesLayout) -> None:
        width, height = (size / CM_PER_INCH * 72.0 for size in spec.page_size_cm)
        horizontal = layout.horizontal
        category = layout.y if horizontal else layout.x
        value = layout.x if horizontal else layout.y
        wide = width * max(AXIS_SHARE - layout.legend_room[0], 0.1)
        high = height * max(AXIS_SHARE - layout.legend_room[1], 0.1)
        across, along = (high, wide) if horizontal else (wide, high)
        self.category_per_pt = (category.high - category.low) / max(across, 1.0)
        self.value_per_pt = (value.high - value.low) / max(along, 1.0)

    def offsets(self, values: FloatArray, size_pt: float, width: float) -> FloatArray:
        out = np.zeros(len(values), dtype=np.float64)
        if len(values) == 0:
            return out
        row = size_pt * self.value_per_pt
        step = size_pt * self.category_per_pt
        order = np.argsort(values, kind="stable")
        if row > 0:
            rows = np.floor((values[order] - values[order[0]]) / row).astype(np.int64)
        else:
            rows = np.zeros(len(values), dtype=np.int64)
        for members in _runs(rows):
            k = len(members)
            pitch = min(step, width / k) if k > 1 else 0.0
            for j, index in enumerate(members):
                out[order[index]] = (j - (k - 1) / 2) * pitch
        return out


def _runs(rows: npt.NDArray[np.int64]) -> Iterable[list[int]]:
    """Positions (in sorted order) of the values in each row."""
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i] != rows[start]:
            yield list(range(start, i))
            start = i


# --- horizontal ------------------------------------------------------------------------


def _swapped(marks: Marks) -> Marks:
    """``marks`` with X and Y swapped (horizontal graphs)."""
    shapes: list[Rect | Polygon] = []
    for s in marks.shapes:
        if isinstance(s, Rect):
            shapes.append(Rect(s.y0, s.x0, s.y1, s.x1, s.fill, s.fill_alpha, s.edge, s.edge_pt))
        else:
            shapes.append(Polygon(s.ys, s.xs, s.fill, s.fill_alpha, s.edge, s.edge_pt))

    def swap(found: list[Lines]) -> list[Lines]:
        return [
            Lines(
                tuple(((a[1], a[0]), (b[1], b[0])) for a, b in ln.segments),
                ln.color,
                ln.width_pt,
                ln.style,
            )
            for ln in found
        ]

    points = [Points(p.ys, p.xs, p.symbol, p.size_pt, p.color) for p in marks.points]
    hits = [Hit(h.y0, h.x0, h.y1, h.x1, h.source, h.bin) for h in marks.hits]
    return Marks(
        shapes=shapes,
        lines=swap(marks.lines),
        points=points,
        over=swap(marks.over),
        legend=marks.legend,
        hits=hits,
    )


__all__ = (
    "Hit",
    "Label",
    "LegendEntry",
    "Lines",
    "Marks",
    "Points",
    "Polygon",
    "Rect",
    "bar_marks",
)
