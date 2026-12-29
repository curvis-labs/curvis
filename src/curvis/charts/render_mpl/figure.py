"""The export renderer: draws a :class:`~curvis.charts.spec.ChartSpec` with its
:class:`~curvis.charts.data.ChartData` as a Matplotlib figure.

It mirrors :mod:`curvis.charts.render_qt.chart_view`: the same page size, view ranges
and ticks (:mod:`curvis.charts.axes`), the same font (the graph's, from the bundled
files of :mod:`curvis.charts.fonts`), colours, symbol shapes, line widths, error-bar
caps, bands, and the legend to the right of the plot. Bar-family graphs are drawn from
the shapes of :mod:`curvis.charts.marks`, as on screen. The image-diff tests compare the
two.

Draw and save a figure inside ``matplotlib.rc_context(chart_rc(spec))``, which sets
the graph's font.

One difference is on purpose: a series hidden with a legend click is left out of an
exported legend (the screen lists it dimmed, so it can be clicked back on).

Matplotlib is slow to import, so it is imported inside the functions (CLAUDE.md rule 9).
No pyplot: figures are made directly, so this runs in worker processes and threads.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, cast

import numpy as np

from curvis.charts.axes import (
    AXIS_WIDTH_PT,
    BAND_ALPHA,
    CM_PER_INCH,
    FONT_FAMILY,
    GRID_WIDTH_PT,
    LEGEND_BORDER_EM,
    LEGEND_COLUMN_GAP_EM,
    LEGEND_GAP_EM,
    LEGEND_ROW_EM,
    LEGEND_SAMPLE_EM,
    PAGE_PAD_PT,
    TICK_LENGTH_PT,
    TITLE_PAD_PT,
    AxesLayout,
    AxisLayout,
    LetterCorner,
    clear_corner,
    column_major,
    fit_centred_title,
    grid_color,
    shows_band,
    shows_fill,
    wrap_to_fit,
    xy_band_look,
    xy_error_bar_look,
    xy_fill_look,
)
from curvis.charts.bands import error_band
from curvis.charts.breaks import cut, error_lines, has_break, warp_data, warp_marks
from curvis.charts.colors import ColorScheme
from curvis.charts.data import ChartData
from curvis.charts.fill import fill_baseline, fill_polygons
from curvis.charts.fonts import FONTS, ChartFont, chart_font_info
from curvis.charts.legend import (
    LEGEND_INSET_EM,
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
    LegendEntry,
    Marks,
    Polygon,
    Rect,
    bar_marks,
)
from curvis.charts.render_mpl.annotations import add_annotations
from curvis.charts.richtext import (
    Run,
    is_formatted,
    one_line,
    place_line,
    plain_text,
    with_style,
    wrap_runs,
)
from curvis.charts.spec import (
    XY_VARIANTS,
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
from curvis.charts.warp import BREAK_MARK_PT

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

type Rooms = tuple[float, float, float, float]
"""Left of, over, right of and under a plot."""

UNSUPPORTED = "This chart type cannot be exported yet."

RC_PARAMS: dict[str, Any] = {
    "font.family": "sans-serif",
    "font.sans-serif": [FONT_FAMILY],
    "pdf.fonttype": 42,  # embed TrueType fonts in PDFs
    "ps.fonttype": 42,
    "svg.fonttype": "none",  # keep text as text in SVGs
    "svg.hashsalt": "curvis",  # the same graph gives the same SVG
    "axes.unicode_minus": True,
    "path.simplify": False,
    # Text is drawn as typed, as the Graph panel draws it: "$5 to $10" is not math.
    "text.parse_math": False,
    # Unhinted letters and advances, as the Graph panel lays text out (chart_font), and
    # whatever a matplotlibrc on this computer says: hinting rounds each piece of a
    # formatted title on its own, so its lines were wider on export than on screen.
    "text.hinting": "no_hinting",
}
"""Matplotlib settings for every graph in DejaVu Sans; :func:`chart_rc` gives a graph's
own font."""


@functools.cache
def _register_fonts() -> None:
    """Make the bundled chart fonts known to Matplotlib (once per process). They go
    first in its list, so where another version of a font with the same name is
    installed, the bundled file still wins (Matplotlib takes the first of equal
    matches)."""
    from matplotlib import font_manager

    manager = font_manager.fontManager
    for font in FONTS.values():
        if not font.file:
            continue  # Matplotlib's own DejaVu Sans, in its four styles
        for path in font.paths():
            manager.addfont(str(path))
            manager.ttflist.insert(0, manager.ttflist.pop())


def chart_rc(spec: ChartSpec) -> dict[str, Any]:
    """The Matplotlib settings to draw and save ``spec`` with (``matplotlib.rc_context``):
    :data:`RC_PARAMS` with the graph's font."""
    _register_fonts()
    font = chart_font_info(spec.font)
    # An SVG names the fallbacks after the font, for computers without it.
    return {
        **RC_PARAMS,
        "font.family": font.generic,
        f"font.{font.generic}": [font.family, *font.fallbacks],
    }


# Symbols as pyqtgraph draws them (y up here, down there); a custom marker of Matplotlib
# is scaled so its largest coordinate is 0.5, like pyqtgraph's, so sizes match.
_MARKERS: dict[Symbol, Any] = {
    Symbol.CIRCLE: "o",
    Symbol.SQUARE: "s",
    Symbol.TRIANGLE: [(-0.5, -0.5), (0.0, 0.5), (0.5, -0.5), (-0.5, -0.5)],
    Symbol.DIAMOND: [(0.0, -0.5), (-0.4, 0.0), (0.0, 0.5), (0.4, 0.0), (0.0, -0.5)],
    Symbol.NONE: "None",
}


def _linestyle(style: LineStyle) -> Literal["-", "None"]:
    """Matplotlib's line style; dashes and dots get their pattern from :func:`_dashes`."""
    return "None" if style is LineStyle.NONE else "-"


def make_figure(
    spec: ChartSpec,
    data: ChartData | None,
    corner: LetterCorner | None = None,
    taken: tuple[float, float] = (0.0, 0.0),
) -> Figure:
    """A Matplotlib figure of ``spec`` drawing ``data``, sized to the graph's page. Its Y axis
    stays out of ``corner`` (points). Its tick labels fit a plot that gives up the shares
    ``taken`` of the page to line up with others (:func:`make_room`).

    Call it inside ``matplotlib.rc_context(RC_PARAMS)`` and keep the figure in that
    context while drawing or saving it, so the fonts are the chart's.
    """
    from matplotlib.figure import Figure

    if data is not None:
        spec = spec.looked_up(data.anchored)
    _register_fonts()
    width, height = spec.page_size_cm
    colors = spec.palette
    fig = Figure(figsize=(width / CM_PER_INCH, height / CM_PER_INCH), facecolor=colors.page)
    pad = PAGE_PAD_PT / 72
    fig.set_layout_engine(_title_layout()(w_pad=pad, h_pad=pad, wspace=0, hspace=0))
    ax: Any = fig.add_subplot(axes_class=_chart_axes())
    ax.corner = corner
    layout, legend = graph_layout(spec, data, legend_names(spec, data, hidden=False), taken)
    _style(ax, spec, colors, layout)
    marks: Marks | None = None
    if data is not None:
        shown = warp_data(data, layout)  # display coordinates on a broken axis
        if spec.variant in XY_VARIANTS:
            _draw_xy(ax, spec, shown, layout)
        elif spec.family is ChartFamily.BAR:
            marks = warp_marks(bar_marks(spec, data, layout), layout)
            _draw_marks(ax, marks)
        elif spec.family is ChartFamily.HEAT_MAP:
            _draw_marks(ax, bar_marks(spec, data, layout))
        elif spec.variant is ChartVariant.KAPLAN_MEIER:
            _draw_survival(ax, spec, shown, layout)
        else:
            raise ValueError(UNSUPPORTED)
    if legend is not None:
        _legend(ax, spec, data, colors, legend, marks)
    if data is not None and data.p_text and spec.variant is ChartVariant.KAPLAN_MEIER:
        _p_text(ax, spec, data, layout, legend)
    add_annotations(ax, spec, layout)
    return fig


def _p_text(
    ax: Axes, spec: ChartSpec, data: ChartData, layout: AxesLayout, legend: LegendLayout | None
) -> None:
    """A survival graph's P value in a corner of the plot
    (:func:`~curvis.charts.legend.p_text_corner`), in the legend's text style."""
    corner = p_text_corner(spec, data, layout, legend)
    size = spec.legend_pt
    inset = LEGEND_INSET_EM * size
    style = spec.text_styles.legend
    text = ax.annotate(
        data.p_text,
        xy=(1.0 if corner.is_right else 0.0, 1.0 if corner.is_upper else 0.0),
        xycoords="axes fraction",
        xytext=(-inset if corner.is_right else inset, -inset if corner.is_upper else inset),
        textcoords="offset points",
        ha="right" if corner.is_right else "left",
        multialignment="right" if corner.is_right else "left",
        va="top" if corner.is_upper else "bottom",
        fontsize=size,
        fontweight="bold" if style.bold else "normal",
        fontstyle="italic" if style.italic else "normal",
        color=spec.palette.ink,
        zorder=20,
        annotation_clip=False,
    )
    text.set_in_layout(False)  # in the plot, like an inside legend: no room of its own


@functools.cache
def _chart_axes() -> type[Axes]:
    """Matplotlib's Axes, with the title broken into lines no wider than the plot.

    The Graph panel wraps a title wider than the plot the same way (``ChartTitle``,
    :func:`~curvis.charts.axes.wrap_to_fit`). The constrained layout leaves a title's
    width out (only its height counts), so a long title would otherwise run past the
    page and over the legend.

    The wrapped title's height must be known to the layout, and the plot's width only
    after it: the layout asks for the axes' extent (``get_tightbbox``) in each of its
    passes, so the title is wrapped there to the plot's width of the pass before. The
    plot's width does not depend on the title's height, so the last pass wraps it as
    drawn; ``draw`` wraps it once more to the final width all the same."""
    from matplotlib.axes import Axes

    class ChartAxes(Axes):
        full_title = ""
        title_runs: tuple[Run, ...] = ()
        """The title's runs, when it is formatted (drawn by render_mpl.rich)."""
        chart_font: Any = None
        renderer: Any = None
        y_title_runs: tuple[Run, ...] = ()
        """The Y axis title's runs, styled (:meth:`_wrap_y_title`)."""
        y_title_lines: tuple[tuple[Run, ...], ...] = ()
        corner: LetterCorner | None = None
        """What the letter of a layout covers of the page, in points."""
        reach: Rooms = (0.0, 0.0, 0.0, 0.0)
        """How far the ticks, their labels and the titles reached out of the plot when they
        were measured last, in pixels."""
        title_places: Mapping[str, float] = MappingProxyType({})
        """How far from the plot the axis title started then, if it is on that side."""

        def top_room(self) -> float:
            """What stays free over the Y axis title, in pixels."""
            fig: Any = self.figure
            covered = self.corner.height if self.corner is not None else 0.0
            return max(PAGE_PAD_PT, covered) / 72 * float(fig.dpi)

        def _wrap_title(self, renderer: Any) -> bool:
            """Wrap the title to the plot's width and the Y axis title to its height
            now; True if their lines changed."""
            if renderer is not None:
                self.renderer = renderer
            renderer = self.renderer
            if renderer is None:
                return False
            changed = self._wrap_y_title(renderer)
            return self._wrap_top_title(renderer) or changed

        def _wrap_y_title(self, renderer: Any) -> bool:
            """Break a Y axis title longer than the page is high (less its padding)
            into lines no longer than the plot is high (SPEC: the page leaves room for
            everything it shows); True if its lines changed."""
            if not self.y_title_runs:
                return False
            from curvis.charts.render_mpl.rich import em_px, measure_with, set_rich

            label = self.yaxis.label
            em = em_px(label)
            measure = measure_with(renderer, label.get_fontproperties(), em)
            whole = one_line(self.y_title_runs)
            fig: Any = self.figure
            room = fig.bbox.height - self.top_room() - PAGE_PAD_PT / 72 * fig.dpi
            lines: tuple[tuple[Run, ...], ...] = (whole,)
            if em and place_line(whole, measure)[1] * em > room:
                # As high as the plot is when _over_corner has made room for the corner.
                plot = min(self.bbox.y1, fig.bbox.height - self.top_room()) - self.bbox.y0
                lines = wrap_runs(self.y_title_runs, plot / em, measure)
            if lines == self.y_title_lines:
                return False
            self.y_title_lines = lines
            if len(lines) > 1 or bool(getattr(label, "rich_lines", None)):
                set_rich(label, lines, self.chart_font)  # also back to one line
            else:
                label.set_text(plain_text(whole))
            return True

        def _wrap_top_title(self, renderer: Any) -> bool:
            if not self.full_title:
                return False
            if self.title_runs:
                return self._wrap_rich_title(renderer)
            font = self.title.get_fontproperties()

            def measure(text: str) -> float:
                width, _h, _d = renderer.get_text_width_height_descent(text, font, ismath=False)
                return float(width)

            text = "\n".join(wrap_to_fit(self.full_title, self.bbox.width, measure))
            if text == self.title.get_text():
                return False
            self.title.set_text(text)
            return True

        def _wrap_rich_title(self, renderer: Any) -> bool:
            from curvis.charts.render_mpl.rich import em_px, measure_with, set_rich

            title = self.title
            em = em_px(title)
            measure = measure_with(renderer, title.get_fontproperties(), em)
            lines = wrap_runs(self.title_runs, self.bbox.width / em, measure)
            if lines == getattr(title, "rich_lines", None):
                return False
            set_rich(title, lines, self.chart_font)
            return True

        def get_tightbbox(self, renderer: Any = None, *args: Any, **kwargs: Any) -> Any:
            self._wrap_title(renderer)
            around = super().get_tightbbox(renderer, *args, **kwargs)
            if around is not None:
                plot = self.bbox
                self.reach = (
                    float(plot.x0 - around.x0),
                    float(around.y1 - plot.y1),
                    float(around.x1 - plot.x1),
                    float(plot.y0 - around.y0),
                )
                (x, _), (_, y) = (a.label.get_position() for a in (self.yaxis, self.xaxis))
                self.title_places = {
                    "left": float(plot.x0 - x),
                    "right": float(x - plot.x1),
                    "bottom": float(plot.y0 - y),
                }
            return around

        def draw(self, renderer: Any) -> None:
            self._wrap_title(renderer)
            super().draw(renderer)

    return ChartAxes


@functools.cache
def _title_layout() -> type[Any]:
    """Matplotlib's constrained layout, run again (at most twice) while a wrapped title's
    lines do not fit the plot's final width: the layout stops after two passes, and the
    plot's width can still move by a few pixels in the second, enough to change where
    a long title breaks and so its height.

    On a layout it leaves the room round the plot that lines it up with others
    (:func:`make_room`)."""
    from matplotlib.layout_engine import ConstrainedLayoutEngine

    chart_axes: Any = _chart_axes()  # ChartAxes, with _wrap_title

    class TitleLayout(ConstrainedLayoutEngine):
        least: PlotRoom | None = None
        """The room to leave at least (None: the graph is on its own)."""
        needed: PlotRoom = NO_ROOM
        """What the graph needs without the others, measured when :attr:`least` is given."""
        _measured: tuple[Any, ...] = ()
        """What the figure was measured on: the texts are as large as long as it is the same."""
        _beside: Rooms = (0.0, 0.0, 0.0, 0.0)
        """The room round the plot with its axes and titles, for the padding and the legend."""
        _left: PlotRoom | None = None
        """The :attr:`least` it was laid out for last."""

        def execute(self, fig: Any) -> Any:
            axes: list[Any] = [ax for ax in fig.axes if isinstance(ax, chart_axes)]
            on = (fig.dpi, id(fig.canvas), *fig.get_size_inches())
            if self.least is not None and on == self._measured:
                # It was laid out before: it is drawn now, or only its room is another one.
                if self.least != self._left:
                    self._leave_room(fig, axes)
                return None
            result = super().execute(fig)
            for _ in range(2):
                changed = [ax._wrap_title(None) for ax in axes]
                if not any(changed):
                    break
                result = super().execute(fig)
            if self.least is None:
                _fit_y_titles(fig, axes)
                return result
            self._measured = on
            taken = zip(_rooms(fig, axes), _reach(axes), strict=True)
            left, top, right, bottom = (a - b for a, b in taken)
            self._beside = left, top, right, bottom
            self._leave_room(fig, axes, measured=True)
            return None

        def _leave_room(self, fig: Any, axes: Sequence[Any], measured: bool = False) -> None:
            assert self.least is not None
            self.needed = _leave_room(fig, axes, self.least, self._beside, measured)
            self._left = self.least

    return TitleLayout


def make_room(fig: Figure, least: PlotRoom) -> PlotRoom:
    """Lay ``fig`` out on its canvas so that it leaves at least the room ``least`` round its
    plot, and start its axis titles at least as far from the plot. Returns what it needs by
    itself (:mod:`curvis.charts.line_up`)."""
    engine: Any = fig.get_layout_engine()
    engine.least = least
    engine.execute(fig)
    needed: PlotRoom = engine.needed
    return needed


def _titled(axes: Sequence[Any]) -> list[tuple[str, Any, Any]]:
    """The axis titles drawn: the side of the plot they are on, their axes and their axis.
    ``axes`` are the graph's, and those of a right-hand Y axis."""
    first, *twins = axes
    found = [("left", first, first.yaxis), ("bottom", first, first.xaxis)]
    found += [("right", twin, twin.yaxis) for twin in twins]
    return [x for x in found if x[2].label.get_visible() and x[2].label.get_text()]


def _title_starts(axes: Sequence[Any], least: PlotRoom, px: float) -> dict[str, float]:
    """How far from the plot each axis title starts by itself, in pixels, where it was drawn or
    measured last. Those that have to start further out are moved."""
    found: dict[str, float] = {}
    for side, ax, axis in _titled(axes):
        if not hasattr(axis, "own_pad"):
            axis.own_pad = axis.labelpad
        start = ax.title_places[side] - (axis.labelpad - axis.own_pad) * px
        asked = (getattr(least, f"{side}_title") or 0.0) * px
        axis.labelpad = axis.own_pad + max(0.0, asked - start) / px
        found[side] = start
    return found


def _rooms(fig: Any, axes: Sequence[Any]) -> Rooms:
    """The room round the plot, in pixels."""
    width, height, box = fig.bbox.width, fig.bbox.height, axes[0].get_position()
    left, top = float(box.x0 * width), float((1 - box.y1) * height)
    return left, top, float((1 - box.x1) * width), float(box.y0 * height)


def _reach(axes: Sequence[Any]) -> Rooms:
    """How far the ticks, their labels and the titles reached out of the plot when they were
    measured last, in pixels."""
    left, top, right, bottom = (
        max(sides) for sides in zip(*(ax.reach for ax in axes), strict=True)
    )
    return left, top, right, bottom


def _leave_room(
    fig: Any, axes: Sequence[Any], least: PlotRoom, beside: Rooms, measured: bool
) -> PlotRoom:
    """Give the plot exactly the room ``least``, or what it needs if that is more: ``beside``
    and what its axes and titles reach out of it. Returns what it needs, with its axis titles
    where they start by themselves. ``measured``: the axes were measured where they are."""
    from matplotlib import artist

    measure = cast(Any, artist)._get_tightbbox_for_layout_only  # as the constrained layout does
    px = fig.dpi / 72
    asked = [v * px for v in (least.left, least.top, least.right, least.bottom)]
    now = _rooms(fig, axes)
    if not measured:  # about where it will be
        left, top, right, bottom = (max(a, r) for a, r in zip(asked, now, strict=True))
        now = left, top, right, bottom
    needed = NO_ROOM
    for _ in range(5):  # a plot of another size can have a title in more lines
        if not measured:
            _place_axes(fig, axes, *now)
            for ax in axes:
                measure(ax, fig._get_renderer())
        reach = _reach(axes)
        pads = {side: axis.labelpad for side, _ax, axis in _titled(axes)}
        starts = _title_starts(axes, least, px)
        # What the graph needs with its titles where they are now to go
        more = {s: (axis.labelpad - pads[s]) * px for s, _ax, axis in _titled(axes)}
        moved = {s: (axis.labelpad - axis.own_pad) * px for s, _ax, axis in _titled(axes)}
        own = [
            b + r + more.get(s, 0.0)
            for s, b, r in zip(("left", "top", "right", "bottom"), beside, reach, strict=True)
        ]
        ends, (over, under) = fitted_ends(
            (own[1], own[3]), (asked[1], asked[3]), _title_shrink(fig, axes)
        )
        room = max(own[0], asked[0]), over, max(own[2], asked[2]), under
        needed = PlotRoom(
            (own[0] - moved.get("left", 0.0)) / px,
            float(ends[0]) / px,
            (own[2] - moved.get("right", 0.0)) / px,
            float(ends[1] - moved.get("bottom", 0.0)) / px,
            **{f"{s}_title": float(v) / px for s, v in starts.items()},
        )
        if all(abs(a - b) < 0.01 for a, b in zip(room, now, strict=True)):
            # Exactly where it was measured: a hair's breadth can break a title once more.
            return needed
        now, measured = room, False
    _place_axes(fig, axes, *now)
    return needed


def _place_axes(
    fig: Any, axes: Sequence[Any], left: float, top: float, right: float, bottom: float
) -> None:
    """Put the plot at these distances from the edges of the page, in pixels."""
    width, height = fig.bbox.width, fig.bbox.height
    for ax in axes:
        ax._set_position(  # as the constrained layout places it (both positions)
            [left / width, bottom / height, 1 - (left + right) / width, 1 - (top + bottom) / height]
        )


def _fit_y_titles(fig: Any, axes: Sequence[Any]) -> None:
    """Shrink the plot so that its Y axis titles, centred on it, fit the page
    (:func:`~curvis.charts.axes.fit_centred_title`), as the Graph panel does. The
    constrained layout leaves the title's length out (only its width counts), so a title
    longer than the plot would otherwise run off the page. ``axes`` share one plot: the
    graph's, and those of a right-hand Y axis."""
    height = fig.bbox.height
    box = axes[0].get_position()
    high, low = _title_shrink(fig, axes)((1 - box.y1) * height, box.y0 * height)
    if low or high:
        for ax in axes:
            box = ax.get_position()
            ax._set_position(  # as the constrained layout places it (both positions)
                [box.x0, box.y0 + low / height, box.width, box.height - (low + high) / height]
            )


def _title_shrink(fig: Any, axes: Sequence[Any]) -> Callable[[float, float], tuple[float, float]]:
    """How much the plot has to shrink over and under it for its Y axis titles and for the
    letter of a layout, given the room there, all in pixels. Measured on the plot as it is
    now."""
    height = fig.bbox.height
    pad = PAGE_PAD_PT / 72 * fig.dpi
    box = axes[0].get_position()
    centre = (box.y0 + box.y1) / 2 * height
    titles: list[tuple[float, float, float]] = []
    corners = [_over_corner(fig, ax) for ax in axes]
    for ax in axes:
        label = ax.yaxis.label
        if not label.get_visible() or not label.get_text():
            continue
        extent = label.get_window_extent(fig._get_renderer())  # as the layout measures
        titles.append((extent.y0 - centre, extent.y1 - centre, height - ax.top_room()))

    def shrink(top: float, bottom: float) -> tuple[float, float]:
        start, end = bottom, height - top
        middle = (start + end) / 2
        high = max(corner(top, end - start) for corner in corners)
        low = 0.0
        for below, above, most in titles:
            found = fit_centred_title((start, end), (middle + below, middle + above), (pad, most))
            low, high = max(low, found[0]), max(high, found[1])
        return high, low

    return shrink


def _over_corner(fig: Any, ax: Any) -> Callable[[float, float], float]:
    """How much lower the plot of ``ax`` has to start so that its Y tick labels, and an axis
    title in several lines, stay out of its corner
    (:func:`~curvis.charts.axes.clear_corner`), in pixels, given the room over it and its
    height."""
    if ax.corner is None:
        return lambda _top, _plot: 0.0
    renderer = fig._get_renderer()
    plot = ax.get_position()
    left, reach = plot.x0 * fig.bbox.width, 0.0
    shown = [t for t in ax.yaxis.get_majorticklabels() if t.get_visible() and t.get_text()]
    if shown:
        extents = [t.get_window_extent(renderer) for t in shown]
        left = min(e.x0 for e in extents)
        reach = max(0.0, max(e.y1 for e in extents) - plot.y1 * fig.bbox.height)
    if len(ax.y_title_lines) > 1:
        left = 0.0  # they are as long as the plot is high
    corner = ax.corner.scaled(fig.dpi / 72)
    return lambda top, height: clear_corner(corner, left, top - reach, height)


# --- frame -------------------------------------------------------------------------------


def _font_options(style: TextStyle) -> dict[str, Any]:
    return {
        "fontweight": "bold" if style.bold else "normal",
        "fontstyle": "italic" if style.italic else "normal",
    }


def _style(ax: Axes, spec: ChartSpec, colors: ColorScheme, layout: AxesLayout) -> None:
    ink = colors.ink
    styles = spec.text_styles
    font = chart_font_info(spec.font)
    ax.set_facecolor(colors.page)
    # A heat map has no axis lines: its frame is drawn round the cells and the colour bar.
    lines = spec.family is not ChartFamily.HEAT_MAP
    box = spec.frame is Frame.BOX and lines
    for side in ("top", "right"):
        ax.spines[side].set_visible(box)
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(lines)
    for side in ("left", "bottom", "top", "right"):
        ax.spines[side].set_color(ink)
        ax.spines[side].set_linewidth(spec.axis_width_pt)
        ax.spines[side].set_capstyle("projecting")
    if spec.title:
        runs = with_style(spec.title_runs, styles.title.bold, styles.title.italic)
        formatted = is_formatted(spec.title_runs)
        ax.set_title(
            spec.title,
            fontsize=spec.title_pt,
            color=ink,
            pad=TITLE_PAD_PT,
            multialignment="center",
            **({} if formatted else _font_options(styles.title)),
        )
        ax.full_title = spec.title  # type: ignore[attr-defined]  # ChartAxes
        ax.title_runs = runs if formatted else ()  # type: ignore[attr-defined]
    ax.chart_font = font  # type: ignore[attr-defined]  # ChartAxes
    _style_axis(ax, "x", spec, spec.x_axis, layout.x)
    _style_axis(ax, "y", spec, spec.y_axis, layout.y)
    x_ends, y_ends = (layout.x.low, layout.x.high), (layout.y.low, layout.y.high)
    ax.set_xlim(*(x_ends[::-1] if layout.x.reversed else x_ends))
    ax.set_ylim(*(y_ends[::-1] if layout.y.reversed else y_ends))
    if layout.right_axis is not None:
        _right_axis(ax, spec, layout.right_axis)
    _gridlines(ax, colors, layout)
    _breaks(ax, spec, colors, layout)
    # Ticks over the marks, as the Graph panel draws its axes over the plot: ticks that
    # point in show on a bar or a symbol (Matplotlib draws them under the marks by default).
    ax.set_axisbelow(False)
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_zorder(TICKS_ZORDER)


TICKS_ZORDER = 15
"""Over every mark and under a survival graph's P value and the annotations."""


def _style_axis(
    ax: Axes, which: Literal["x", "y"], spec: ChartSpec, axis_spec: AxisSpec, axis: AxisLayout
) -> None:
    """The title, ticks and tick labels of the X or Y axis of ``ax``."""
    styles = spec.text_styles
    font = chart_font_info(spec.font)
    mpl_axis: Any = ax.xaxis if which == "x" else ax.yaxis
    label = mpl_axis.label
    label.set_text(axis_spec.title)
    label.set_fontsize(spec.axis_title_pt)
    label.set_color(spec.palette.ink)
    title_style = styles.axis_titles
    runs = with_style(axis_spec.title_runs, title_style.bold, title_style.italic)
    if which == "y" and axis_spec.title:
        ax.y_title_runs = runs  # type: ignore[attr-defined]  # wrapped by ChartAxes
        ax.y_title_lines = (one_line(runs),)  # type: ignore[attr-defined]
    if is_formatted(axis_spec.title_runs):
        from curvis.charts.render_mpl.rich import set_rich

        set_rich(label, [one_line(runs)], font)
    else:
        label.update(_font_options(title_style))
    _axis_ticks(ax, which, axis, axis_spec.show_labels)
    ax.tick_params(
        axis=which,
        which="both",
        direction=_TICK_DIRECTIONS[spec.tick_direction],
        width=spec.axis_width_pt,
        colors=spec.palette.ink,
        labelsize=spec.tick_pt,
        pad=TICK_LENGTH_PT * 0.8,
    )
    for text in mpl_axis.get_ticklabels():
        text.update(_font_options(styles.tick_labels))
    if axis_spec.show_labels:
        _rich_tick_labels(mpl_axis, axis, styles.tick_labels, font)
    ax.tick_params(axis=which, which="major", length=spec.tick_length_pt)
    ax.tick_params(axis=which, which="minor", length=spec.minor_tick_length_pt)


def _right_axis(ax: Axes, spec: ChartSpec, axis: AxisLayout) -> None:
    """The second Y axis on the right, as axes over ``ax`` that hold only it. ``axis`` is in
    the coordinates of the left one, so everything is drawn on ``ax``."""
    chart_axes: Any = _chart_axes()
    twin = ax.twinx(axes_class=chart_axes)
    twin.chart_font = chart_font_info(spec.font)  # type: ignore[attr-defined]  # ChartAxes
    twin.patch.set_visible(False)
    twin.xaxis.set_visible(False)
    for side in ("left", "bottom", "top"):
        twin.spines[side].set_visible(False)
    ax.spines["right"].set_visible(False)  # with a Box frame too, the line is drawn once
    line = twin.spines["right"]
    # _breaks draws a broken one, and a heat map has none
    line.set_visible(axis.warp is None and spec.family is not ChartFamily.HEAT_MAP)
    line.set_color(spec.palette.ink)
    line.set_linewidth(spec.axis_width_pt)
    line.set_capstyle("projecting")
    twin.set_ylim(ax.get_ylim())
    _style_axis(twin, "y", spec, spec.y2_axis, axis)


def _breaks(ax: Axes, spec: ChartSpec, colors: ColorScheme, layout: AxesLayout) -> None:
    """The axis lines of a broken axis in two pieces, with two slanted lines across
    them at the gap (and so the Box frame's line on the other side)."""
    from matplotlib.path import Path
    from matplotlib.transforms import blended_transform_factory

    right = layout.right_axis
    for which, axis in (("x", layout.x), ("y", layout.y), ("y2", right)):
        if axis is None or axis.warp is None:
            continue
        gap_start, gap_end = axis.warp.gap
        sides: tuple[float, ...] = (0.0, 1.0) if spec.frame is Frame.BOX else (0.0,)
        if which == "y2":
            sides = (1.0,)
        elif which == "y" and right is not None:
            sides = (0.0,)  # the line on the right is the second axis'
        if which == "x":
            transform = blended_transform_factory(ax.transData, ax.transAxes)
            mark = Path([(-0.25, -0.5), (0.25, 0.5)])
            spines: tuple[str, ...] = ("bottom", "top")
        else:
            transform = blended_transform_factory(ax.transAxes, ax.transData)
            mark = Path([(-0.5, -0.25), (0.5, 0.25)])
            spines = ("right",) if which == "y2" else ("left", "right")
        for side, name in zip(sides, spines, strict=False):
            ax.spines[name].set_visible(False)
            for a, b in ((axis.low, gap_start), (gap_end, axis.high)):
                along, across = [a, b], [side, side]
                xs, ys = (along, across) if which == "x" else (across, along)
                ax.plot(
                    xs,
                    ys,
                    transform=transform,
                    color=colors.ink,
                    linewidth=spec.axis_width_pt,
                    solid_capstyle="projecting",
                    clip_on=False,
                    zorder=2.5,
                    scalex=False,
                    scaley=False,
                )
            at = [gap_start, gap_end]
            xs, ys = (at, [side, side]) if which == "x" else ([side, side], at)
            ax.plot(
                xs,
                ys,
                transform=transform,
                linestyle="None",
                marker=mark,
                markersize=BREAK_MARK_PT,
                markeredgewidth=spec.axis_width_pt,
                markeredgecolor=colors.ink,
                clip_on=False,
                zorder=2.6,
                scalex=False,
                scaley=False,
            )


_TICK_DIRECTIONS = {TickDirection.OUT: "out", TickDirection.IN: "in", TickDirection.ACROSS: "inout"}


def _gridlines(ax: Axes, colors: ColorScheme, layout: AxesLayout) -> None:
    """Lines across the plot at the ticks of each axis that has them, behind the data
    (zorder 0.5: under every mark), minor ones dotted."""
    color = grid_color(colors.ink, colors.page)
    for which, axis in (("x", layout.x), ("y", layout.y), ("y2", layout.right_axis)):
        if axis is None or axis.gridlines is Gridlines.NONE:
            continue
        across = layout.y if which == "x" else layout.x
        lines: list[tuple[list[float], str]] = [([t.value for t in axis.major], "-")]
        if axis.gridlines is Gridlines.MAJOR_MINOR:
            lines.append((list(axis.minor), ":"))
        for values, style in lines:
            if not values:
                continue
            ends = [across.low, across.high]
            for v in values:
                xs, ys = ([v, v], ends) if which == "x" else (ends, [v, v])
                ax.plot(
                    xs,
                    ys,
                    color=color,
                    linewidth=GRID_WIDTH_PT,
                    linestyle=style,
                    solid_capstyle="butt",
                    dash_capstyle="butt",
                    zorder=0.5,
                    scalex=False,
                    scaley=False,
                )


def _rich_tick_labels(mpl_axis: Any, axis: AxisLayout, style: TextStyle, font: ChartFont) -> None:
    """Draw the tick labels with an exponent (1.5 × 10³) as formatted text. Matplotlib
    gives its i-th major tick the i-th of the values set (``_axis_ticks``)."""
    if not any(t.runs for t in axis.major):
        return
    from curvis.charts.render_mpl.rich import set_rich

    ticks = mpl_axis.get_major_ticks(len(axis.major))
    for tick, layout_tick in zip(ticks, axis.major, strict=True):
        if layout_tick.runs:
            runs = with_style(layout_tick.runs, style.bold, style.italic)
            set_rich(tick.label1, [runs], font)


def _axis_ticks(ax: Axes, which: str, axis: AxisLayout, show_labels: bool) -> None:
    values = [t.value for t in axis.major]
    labels = [t.label for t in axis.major] if show_labels else [""] * len(values)
    if which == "x":
        ax.set_xticks(values, labels)
        ax.set_xticks(list(axis.minor), minor=True)
        if axis.label_angle:
            # Turned about the end of the label, which sits under its tick.
            for text in ax.get_xticklabels():
                text.set_rotation(axis.label_angle)
                text.set_rotation_mode("anchor")
                text.set_horizontalalignment("right")
                text.set_verticalalignment("center")
    else:
        ax.set_yticks(values, labels)
        ax.set_yticks(list(axis.minor), minor=True)


# --- XY ----------------------------------------------------------------------------------


def _draw_xy(ax: Axes, spec: ChartSpec, data: ChartData, layout: AxesLayout) -> None:

    styles = {s.source: s for s in spec.series}
    broken = has_break(layout)
    if data.zero_line:
        ax.axhline(0.0, color=spec.palette.ink, linewidth=AXIS_WIDTH_PT, zorder=1.5)
    for curve in data.curves:
        style = styles.get(curve.series_source)
        if style is None or not style.visible or len(curve.px) == 0:
            continue
        if curve.show_band:
            _band(ax, curve.px, curve.py, curve.low, curve.high, style.color)
        on = layout.of(curve.series_source)
        cx, cy = cut(curve.px, curve.py, on) if broken else (curve.px, curve.py)
        ax.plot(cx, cy, color=style.color, linewidth=style.line_width, zorder=2)
    for z, series in enumerate(data.xy):
        style = styles[series.source]
        if not style.visible:
            continue
        on = layout.of(series.source)
        line = style.line_style
        marker = _marker(style)
        dotted = series.dots_x is not None
        if series.dots_x is not None and series.dots_y is not None:
            # Every replicate is a symbol; the line goes through the means.
            marker = {}
            ax.plot(
                series.dots_x,
                series.dots_y,
                linestyle="None",
                zorder=3 + 2 * z + 0.1,
                **_marker(style),
            )
        if broken:
            # The line is cut at the gap, which adds points: the symbols go on their own.
            lx, ly = cut(series.px, series.py, on)
            ax.plot(
                lx,
                ly,
                linestyle=_linestyle(line),
                linewidth=style.line_width,
                color=style.color,
                zorder=3 + 2 * z,
            )
            _dashes(ax.lines[-1], line, style.line_width)
            if not dotted:
                ax.plot(series.px, series.py, linestyle="None", zorder=3 + 2 * z, **marker)
        else:
            ax.plot(
                series.px,
                series.py,
                linestyle=_linestyle(line),
                linewidth=style.line_width,
                color=style.color,
                zorder=3 + 2 * z,
                **marker,
            )
            _dashes(ax.lines[-1], line, style.line_width)
        if shows_fill(spec, style):
            # Behind every line, symbol and band of every series.
            sides = fill_polygons(series, fill_baseline(spec, style, layout), on)
            for polygons, (fill, opacity) in zip(sides, xy_fill_look(style), strict=True):
                for fx, fy in polygons:
                    ax.fill(fx, fy, color=fill, alpha=opacity, linewidth=0, zorder=0.9)
        if shows_band(spec, style):
            fill, opacity = xy_band_look(style)
            for bx, by in error_band(series, on):
                ax.fill(bx, by, color=fill, alpha=opacity, linewidth=0, zorder=1)
            continue
        color, width, cap = xy_error_bar_look(spec, style, layout)
        xs, ys = error_lines(series, cap)
        if broken:
            xs, ys = cut(xs, ys, on)
        if len(xs):
            # One line with gaps, not a collection of segments: a PDF writes it in one
            # go, where 12,000 separate segments take seconds.
            ax.plot(
                xs,
                ys,
                color=color,
                linewidth=width,
                solid_capstyle="butt",
                zorder=4 + 2 * z,
                scalex=False,
                scaley=False,
            )


# --- survival ----------------------------------------------------------------------------


def _survival_line(style: SeriesSpec) -> LineStyle:
    """A survival curve is always drawn, so "no line" means a solid one."""
    return LineStyle.SOLID if style.line_style is LineStyle.NONE else style.line_style


def _band(
    ax: Axes, px: np.ndarray, py: np.ndarray, low: np.ndarray, high: np.ndarray, color: str
) -> None:
    """A confidence band behind its curve (only where its X shows, on a broken axis)."""
    keep = np.isfinite(px)
    ax.fill_between(
        px[keep],
        np.where(np.isfinite(low), low, py)[keep],
        np.where(np.isfinite(high), high, py)[keep],
        color=color,
        alpha=BAND_ALPHA,
        linewidth=0,
        zorder=1,
    )


def _draw_survival(ax: Axes, spec: ChartSpec, data: ChartData, layout: AxesLayout) -> None:
    styles = {s.source: s for s in spec.series}
    for z, curve in enumerate(data.survival):
        style = styles.get(curve.source)
        if style is None or not style.visible or len(curve.px) == 0:
            continue
        if spec.show_bands:
            _band(ax, curve.px, curve.py, curve.low, curve.high, style.color)
        line = _survival_line(style)
        px, py = cut(curve.px, curve.py, layout) if has_break(layout) else (curve.px, curve.py)
        ax.plot(
            px,
            py,
            color=style.color,
            linewidth=style.line_width,
            linestyle=_linestyle(line),
            zorder=3 + 2 * z,
        )
        _dashes(ax.lines[-1], line, style.line_width)
        if len(curve.censor_px):
            ax.plot(
                curve.censor_px,
                curve.censor_py,
                linestyle="None",
                marker="|",
                markersize=style.size,
                markeredgewidth=style.line_width,
                color=style.color,
                zorder=4 + 2 * z,
            )


def _marker(style: SeriesSpec) -> dict[str, Any]:
    return {
        "marker": _MARKERS[style.symbol],
        "markersize": style.size,
        "markerfacecolor": style.color,
        "markeredgecolor": style.color,
        "markeredgewidth": AXIS_WIDTH_PT,
    }


def _dashes(line: Any, style: LineStyle, width: float) -> None:
    if style in (LineStyle.DASH, LineStyle.DOT):
        pattern = (4.0, 2.0) if style is LineStyle.DASH else (1.0, 2.0)
        line.set_dashes([p * max(width, 0.1) for p in pattern])
        line.set_dash_capstyle("butt")


# --- bar-family marks -----------------------------------------------------------------


_DASHES = {LineStyle.DASH: (4.0, 2.0), LineStyle.DOT: (1.0, 2.0)}
"""Dash patterns in line widths, as Qt's dash and dot lines."""


def _draw_marks(ax: Axes, marks: Marks) -> None:
    """The shapes, lines and symbols of a bar-family graph (curvis.charts.marks)."""
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Polygon as PolygonPatch
    from matplotlib.patches import Rectangle

    for cells in marks.cells:
        _draw_cells(ax, cells)
    if marks.cell_text is not None:
        _draw_cell_text(ax, marks.cell_text)
    for shape in marks.shapes:
        common: dict[str, Any] = {
            "facecolor": _with_alpha(shape.fill, shape.fill_alpha),
            "edgecolor": shape.edge,
            "linewidth": shape.edge_pt,
            "zorder": 2,
        }
        if isinstance(shape, Rect):
            ax.add_patch(
                Rectangle((shape.x0, shape.y0), shape.x1 - shape.x0, shape.y1 - shape.y0, **common)
            )
        elif isinstance(shape, Polygon):
            xy = np.column_stack([shape.xs, shape.ys])
            ax.add_patch(PolygonPatch(xy, closed=True, joinstyle="miter", **common))
    for z, lines in [(3, ln) for ln in marks.lines] + [(5, ln) for ln in marks.over]:
        style: Any = "solid"
        if lines.style in _DASHES:
            style = (0, _DASHES[lines.style])  # a collection scales them by the width
        ax.add_collection(
            LineCollection(
                [list(seg) for seg in lines.segments],
                colors=lines.color,
                linewidths=lines.width_pt,
                linestyles=style,
                capstyle="butt",
                zorder=z,
            ),
            autolim=False,
        )
    for label in marks.labels:
        ax.text(
            label.x,
            label.y,
            label.text,
            color=label.color,
            fontsize=label.size_pt,
            ha="center",
            va="top" if label.hangs else "bottom",
            zorder=6,
            clip_on=False,
        )
    for points in marks.points:
        ax.plot(
            points.xs,
            points.ys,
            linestyle="None",
            marker=_MARKERS[points.symbol],
            markersize=points.size_pt,
            markerfacecolor=points.color,
            markeredgecolor=points.edge or points.color,
            markeredgewidth=AXIS_WIDTH_PT,
            zorder=4,
            scalex=False,
            scaley=False,
        )


MAX_VECTOR_CELLS = 10_000
"""A heat map with more cells is exported as an image, also in SVG and PDF files."""


def _draw_cells(ax: Axes, cells: Cells) -> None:
    """Coloured cells: as rectangles, which stay sharp at any size, or as an image when there
    are very many. Each rectangle reaches under its neighbours to the right and below, which
    are drawn after it, so no line of the page shows between them (by more than one, as the
    steps of the colour bar can be thinner than a pixel)."""
    from matplotlib.collections import PolyCollection
    from matplotlib.image import AxesImage

    rows, columns = cells.colors.shape[:2]
    if rows * columns > MAX_VECTOR_CELLS:
        image = AxesImage(
            ax,
            interpolation="nearest",
            origin="upper",
            extent=(cells.x0, cells.x1, cells.y1, cells.y0),
            zorder=1.5,
        )
        image.set_data(cells.colors)
        ax.add_artist(image)
        return
    xs = np.linspace(cells.x0, cells.x1, columns + 1)
    ys = np.linspace(cells.y0, cells.y1, rows + 1)
    left, top = np.meshgrid(xs[:-1], ys[:-1])
    under_x, under_y = 3 * (xs[1] - xs[0]), 3 * (ys[1] - ys[0])
    right, bottom = np.meshgrid(
        np.minimum(xs[1:] + under_x, cells.x1), np.minimum(ys[1:] + under_y, cells.y1)
    )
    corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
    vertices = np.stack([np.stack(c, axis=-1) for c in corners], axis=-2).reshape(-1, 4, 2)
    ax.add_collection(
        PolyCollection(
            list(vertices),
            facecolors=cells.colors.reshape(-1, 3) / 255.0,
            edgecolors="none",
            linewidths=0,
            zorder=1.5,
        ),
        autolim=False,
    )


def _draw_cell_text(ax: Axes, text: CellText) -> None:
    down = (0.0, -CELL_BASELINE_EM * text.size_pt)
    for x, y, t, color in zip(
        text.xs.tolist(), text.ys.tolist(), text.texts, text.colors, strict=True
    ):
        ax.annotate(
            t,
            xy=(x, y),
            xytext=down,
            textcoords="offset points",
            ha="center",
            va="baseline",
            color=color,
            fontsize=text.size_pt,
            zorder=6,
            annotation_clip=False,
        )


def _with_alpha(color: str, alpha: float) -> tuple[float, float, float, float]:
    from matplotlib.colors import to_rgba

    return to_rgba(color, alpha)


def _legend_handle(entry: LegendEntry) -> Any:
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    if entry.symbol is not None:
        return Line2D(
            [],
            [],
            linestyle="None",
            marker=_MARKERS[entry.symbol],
            markersize=entry.size_pt,
            markerfacecolor=entry.color,
            markeredgecolor=entry.color,
            markeredgewidth=AXIS_WIDTH_PT,
        )
    return Patch(
        facecolor=_with_alpha(entry.color, entry.fill_alpha),
        edgecolor=entry.edge or entry.color,
        linewidth=AXIS_WIDTH_PT,
    )


# --- legend ------------------------------------------------------------------------------


def _legend(
    ax: Axes,
    spec: ChartSpec,
    data: ChartData | None,
    colors: ColorScheme,
    legend: LegendLayout,
    marks: Marks | None = None,
) -> None:
    """The legend where :func:`~curvis.charts.legend.graph_layout` puts it: right of the
    plot at the top of the page, under it in columns, or in a corner of the plot."""
    if data is None:
        return
    from matplotlib.lines import Line2D

    styles = {s.source: s for s in spec.series}
    handles: list[Any] = []
    if spec.variant in XY_VARIANTS:
        for series in data.xy:
            style = styles[series.source]
            if not (style.visible and style.in_legend):
                continue
            line = style.line_style
            handle = Line2D(
                [],
                [],
                color=style.color,
                linewidth=style.line_width,
                linestyle=_linestyle(line),
                **_marker(style),
            )
            _dashes(handle, line, style.line_width)
            handles.append(handle)
    elif spec.variant is ChartVariant.KAPLAN_MEIER:
        for curve in data.survival:
            style = styles[curve.source]
            if not (style.visible and style.in_legend):
                continue
            line = _survival_line(style)
            handle = Line2D(
                [], [], color=style.color, linewidth=style.line_width, linestyle=_linestyle(line)
            )
            _dashes(handle, line, style.line_width)
            handles.append(handle)
    elif marks is not None:
        handles = [_legend_handle(entry) for entry in marks.legend]
    if not handles:
        return
    handles = handles[: legend.shown]
    if legend.more:
        handles.append(Line2D([], [], linestyle="None"))  # "+12 more": no sample
    lines = list(legend.lines)
    if legend.columns > 1:
        # Matplotlib fills columns first; the Graph panel rows, as read.
        order = column_major(len(lines), legend.columns)
        handles, lines = [handles[i] for i in order], [lines[i] for i in order]
    names = [plain_text(line) for line in lines]
    options: dict[str, Any] = {
        "ncols": legend.columns,
        "columnspacing": LEGEND_COLUMN_GAP_EM,
        "frameon": False,
        "prop": {
            "size": legend.text_size,
            "weight": "bold" if spec.text_styles.legend.bold else "normal",
            "style": "italic" if spec.text_styles.legend.italic else "normal",
        },
        "labelcolor": colors.ink,
        # The sizes of the Graph panel's legend (curvis.charts.axes), in ems.
        "borderpad": LEGEND_BORDER_EM,  # the half row above the first name
        "handlelength": LEGEND_SAMPLE_EM,
        "handleheight": 0.7,
        "handletextpad": LEGEND_GAP_EM,
        "labelspacing": LEGEND_ROW_EM - 1.0,
    }
    if legend.place is LegendPlace.INSIDE:
        assert legend.corner is not None
        drawn = ax.legend(
            handles, names, loc=legend.corner.value, borderaxespad=LEGEND_INSET_EM, **options
        )
        _format_legend(drawn, lines, spec)
        return
    figure = ax.get_figure()
    assert figure is not None
    below = legend.place is LegendPlace.BELOW
    drawn = figure.legend(
        handles,
        names,
        loc="outside lower center" if below else "outside right upper",
        borderaxespad=0.0,
        **options,
    )
    _format_legend(drawn, lines, spec)


def _format_legend(drawn: Any, lines: Sequence[tuple[Run, ...]], spec: ChartSpec) -> None:
    """Draw the labels of ``drawn`` (a Matplotlib legend with ``lines``) that have
    formatted parts as such."""
    style = spec.text_styles.legend
    for text, runs in zip(drawn.get_texts(), lines, strict=True):
        if is_formatted(runs):
            from curvis.charts.render_mpl.rich import set_rich

            whole = with_style(runs, style.bold, style.italic)
            set_rich(text, [whole], chart_font_info(spec.font), plain_height=True)


__all__ = ("RC_PARAMS", "chart_rc", "make_figure", "make_room")
