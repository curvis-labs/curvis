"""The export (Matplotlib) matches the Graph panel (pyqtgraph) for every graph type, with
and without a legend, in the light and the dark app theme. See tests/ui/IMAGE_DIFF.md."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from curvis.analysis.anchored import AnchoredValue, Found, LookedUp, ValueRef
from curvis.analysis.result import FittedCurve, Result
from curvis.charts.annotations import Box, PageFrame, Point, at_points
from curvis.charts.axes import CM_PER_INCH, page_px
from curvis.charts.builder import (
    default_spec,
    with_grouping,
    with_palette,
    with_variant,
    with_y_axis,
)
from curvis.charts.colors import ColorScheme
from curvis.charts.data import ChartData, compute, gather
from curvis.charts.fonts import FONTS
from curvis.charts.legend import drawn_items, graph_layout
from curvis.charts.legend_labels import with_legend_label
from curvis.charts.render_mpl.export import copy_graph, export_graph
from curvis.charts.richtext import Script, TextSpan
from curvis.charts.spec import (
    VALUE_MARK,
    Anchor,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    AreaFill,
    BinMode,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorDirection,
    ErrorDisplay,
    FitOverlay,
    Frame,
    Gridlines,
    Grouping,
    HistogramBins,
    LabelAngle,
    LegendPosition,
    LineStyle,
    NumberFormat,
    Scale,
    Separator,
    Symbol,
    TextAlign,
    TextStyle,
    TextStyles,
    TickDirection,
    YAxis,
)
from curvis.charts.style import ALL_PARTS, apply_style, extract_style
from curvis.data import Column, ColumnRole, Table
from curvis.ui.theme import dark_palette, light_palette
from tests.ui.image_diff import (
    PAGE_RADIUS,
    PLOT_RADIUS,
    SCALE,
    _rgb,
    as_array,
    compare,
    draw_both,
    miss,
    qimage_to_pil,
    save_pair,
)
from tests.unit import graph_type_cases
from tests.unit.charts_tables import (
    DOSES,
    SPECTRA_NAMES,
    column_table,
    replicate_table,
    sigmoid_table,
    spectra_table,
    spread_table,
    survival_table,
    two_way_analysis,
    two_way_result,
    two_way_table,
)

PLOT_THRESHOLD = 0.01
"""Largest miss allowed in the plot area (measured: 0.0000 for every graph)."""
PAGE_THRESHOLD = 0.12
"""Largest miss allowed on the page (measured: at most 0.037). See IMAGE_DIFF.md."""
FAILED = Path(__file__).parents[2] / "build" / "image-diff"


def _scatter() -> tuple[ChartSpec, ChartData]:
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    spec = replace(spec, y_axis=replace(spec.y_axis, title="Response (%)"))
    return spec, compute(gather(table, spec, {}))


def _line_with_fit() -> tuple[ChartSpec, ChartData]:
    table = sigmoid_table()
    spec = default_spec(table, ChartFamily.XY)
    group = table.replicate_groups[1]
    grid = np.logspace(-3, 2, 120)
    fit = 30 + 80 / (1 + 0.5 / grid)
    curve = FittedCurve(
        group.id, group.name, tuple(grid), tuple(fit), tuple(fit - 4), tuple(fit + 4), log_x=True
    )
    styled = tuple(
        replace(s, line_style=LineStyle.DASH, symbol=Symbol.TRIANGLE, size=8.0, line_width=1.0)
        if i == 0
        else replace(s, line_style=LineStyle.SOLID, symbol=Symbol.DIAMOND, error_bars=ErrorBars.SEM)
        for i, s in enumerate(spec.series)
    )
    spec = replace(
        spec,
        variant=ChartVariant.LINE,
        series=styled,
        x_axis=replace(spec.x_axis, scale=Scale.LOG),
        overlays=(FitOverlay("fit", show_band=True),),
        aspect_ratio="square",
        text_size=9.0,
    )
    result = Result("fit", "fit", curves=(curve,))
    return spec, compute(gather(table, spec, {"fit": result}))


def _bars(variant: ChartVariant) -> tuple[ChartSpec, ChartData]:
    table: Table = column_table()
    spec = replace(default_spec(table, ChartFamily.BAR), variant=variant, aspect_ratio="square")
    spec = replace(spec, y_axis=replace(spec.y_axis, title="Signal"))
    return spec, compute(gather(table, spec, {}))


def _spread(variant: ChartVariant, **changes: object) -> tuple[ChartSpec, ChartData]:
    """Three columns of 18 to 30 values: horizontal bars, violins, columns of values,
    histograms and individual values."""
    table = spread_table()
    spec = with_variant(default_spec(table, ChartFamily.BAR), variant, table)
    spec = replace(spec, aspect_ratio="square", **changes)  # type: ignore[arg-type]
    return spec, compute(gather(table, spec, {}))


def _grouped(
    variant: ChartVariant, grouping: Grouping = Grouping.BY_SERIES
) -> tuple[ChartSpec, ChartData]:
    """The two-way table (Control, Low, High in Male and Female) grouped."""
    table = two_way_table()
    spec = with_grouping(default_spec(table, ChartFamily.BAR), grouping, table)
    spec = replace(with_variant(spec, variant, table), aspect_ratio="square")
    return spec, compute(gather(table, spec, {}))


def _interaction() -> tuple[ChartSpec, ChartData]:
    table = two_way_table()
    analysis = two_way_analysis(table)
    result = two_way_result(table, analysis)
    spec = replace(default_spec(table, ChartFamily.INTERACTION, [analysis]), aspect_ratio="square")
    return spec, compute(gather(table, spec, {analysis.id: result}))


def _wide_interaction() -> tuple[ChartSpec, ChartData]:
    """The interaction graph (turned labels) on a wide page with a legend; GRAPHS has
    it on a square page."""
    spec, data = _interaction()
    return replace(spec, aspect_ratio="wide", show_legend=True), data


def _long_title(title: str) -> tuple[ChartSpec, ChartData]:
    """A title wider than the plot of a square page with a legend: broken into lines
    as wide as the plot at most, in both renderers."""
    spec, data = _scatter()
    return replace(spec, title=title, aspect_ratio="square", show_legend=True), data


def _long_y_title(turned: bool) -> tuple[ChartSpec, ChartData]:
    """A Y axis title longer than the plot is high: the plot shrinks at its top (under
    turned category labels, the bug report) or its bottom (under a title of several
    lines) so that the title fits the page."""
    if turned:
        spec, data = _turned_bars("wide", False)
        spec = replace(spec, title="Membrane thickness", text_size=12.0)
        return replace(spec, y_axis=replace(spec.y_axis, title="Membrane thickness [nm]")), data
    spec, data = _scatter()
    title = "Response of HeLa cells to increasing doses of cisplatin"
    y_axis = replace(spec.y_axis, title="Response of the cells [%]")
    return replace(spec, title=title, aspect_ratio="square", show_legend=True, y_axis=y_axis), data


def _wrapped_y_title(formatted: bool) -> tuple[ChartSpec, ChartData]:
    """A Y axis title longer than the page: broken into lines no longer than the plot,
    plain, or bold with italic and superscript parts."""
    spec, data = _long_y_title(True)
    if not formatted:
        title = "Membrane thickness of the cells after treatment [nm]"
        return replace(spec, y_axis=replace(spec.y_axis, title=title)), data
    title = "Growth of E. coli per cm2 after a long treatment"
    at, sup = title.index("E. coli"), title.index("2")
    spans = (TextSpan(at, at + 7, italic=True), TextSpan(sup, sup + 1, script=Script.SUPER))
    y_axis = replace(spec.y_axis, title=title, title_spans=spans)
    styles = TextStyles(axis_titles=TextStyle(bold=True))
    return replace(spec, y_axis=y_axis, text_styles=styles), data


def _turned_bars(aspect_ratio: str, legend: bool) -> tuple[ChartSpec, ChartData]:
    """Category labels turned by 45°."""
    table = Table(
        "Dose groups",
        [
            Column.new(name, ColumnRole.Y, values)
            for name, values in (
                ("Control", [1.0, 2.0, 4.0]),
                ("Low", [3.0, 5.0, 6.0]),
                ("High", [7.0, 8.0, 9.5]),
            )
        ],
    )
    spec = default_spec(table, ChartFamily.BAR)
    spec = replace(
        spec,
        aspect_ratio=aspect_ratio,
        show_legend=legend,
        x_axis=replace(spec.x_axis, label_angle=LabelAngle.ANGLED),
        y_axis=replace(spec.y_axis, title="Signal"),
    )
    return spec, compute(gather(table, spec, {}))


LAYOUTS = {
    "title-dose-by-sex-and-time": lambda: _long_title("Dose by sex and time"),
    "title-six-lines": lambda: _long_title(
        "Response of HeLa cells to increasing doses of cisplatin"
    ),
    "turned-labels-square-legend": lambda: _turned_bars("square", True),
    "turned-labels-square-no-legend": lambda: _turned_bars("square", False),
    "turned-labels-wide-legend": lambda: _turned_bars("wide", True),
    "turned-labels-wide-no-legend": lambda: _turned_bars("wide", False),
    "interaction-wide-legend": lambda: _wide_interaction(),
    "long-y-title-turned-labels": lambda: _long_y_title(True),
    "long-y-title-under-long-title": lambda: _long_y_title(False),
    "y-title-in-lines": lambda: _wrapped_y_title(False),
    "y-title-in-lines-formatted": lambda: _wrapped_y_title(True),
}
"""Layouts that once differed between the renderers: a title wider than the plot, and
turned category labels (both renderers now lay out a title and turned labels as
Matplotlib does)."""


def _spectra(names: tuple[str, ...], **changes: object) -> tuple[ChartSpec, ChartData]:
    """Absorbance spectra drawn as lines, one series per sample (the bug report of a
    legend that squashed the plot)."""
    table = spectra_table(names)
    spec = with_variant(default_spec(table, ChartFamily.XY), ChartVariant.LINE, table)
    spec = replace(spec, title="Data 1")
    spec = replace(spec, series=tuple(replace(s, symbol=Symbol.NONE) for s in spec.series))
    spec = replace(spec, **changes)  # type: ignore[arg-type]
    return spec, compute(gather(table, spec, {}))


def _inside(make: Callable[[], tuple[ChartSpec, ChartData]]) -> tuple[ChartSpec, ChartData]:
    spec, data = make()
    return replace(spec, show_legend=True, legend_position=LegendPosition.INSIDE), data


SHORT_SPECTRA = ("BL21 80", "BL21 250", "BL21 800", "C41 80", "C41 800", "C43 80", "C43 800")

LEGEND_PLACES = {
    "legend-long-names-below": lambda: _spectra(SPECTRA_NAMES),
    "legend-sixty-series-below": lambda: _spectra(tuple(f"Sample {i}" for i in range(1, 61))),
    "legend-inside-spectra": lambda: _spectra(SHORT_SPECTRA, legend_position=LegendPosition.INSIDE),
    "legend-inside-scatter": lambda: _inside(_scatter),
    "legend-inside-line-with-fit": lambda: _inside(_line_with_fit),
    "legend-inside-survival": lambda: _inside(_survival),
    "legend-inside-histogram": lambda: _inside(lambda: _spread(ChartVariant.HISTOGRAM)),
    "legend-inside-qq-plot": lambda: _inside(lambda: _spread(ChartVariant.QQ_PLOT)),
}
"""Legends since the bug report: under the plot in columns, with smaller text, shortened
names and a count of the rest; and in an empty corner of the plot (or outside when every
corner has data: the line graph with a fit)."""


def _survival() -> tuple[ChartSpec, ChartData]:
    table = survival_table()
    spec = replace(default_spec(table, ChartFamily.SURVIVAL), aspect_ratio="square")
    return spec, compute(gather(table, spec, {}))


def _two_y_axes(
    right: dict[str, Any], *, both: bool = False, **changes: Any
) -> tuple[ChartSpec, ChartData]:
    """An XY graph with its second series (``both``: each one) on a right-hand Y axis with
    the options ``right`` (step 10.4)."""
    table = Table(
        "Growth",
        [
            Column.new("Time", ColumnRole.X, [0, 2, 4, 6, 8, 10], unit="h"),
            Column.new("OD600", ColumnRole.Y, [0.05, 0.1, 0.4, 1.1, 1.8, 2.0]),
            Column.new("Glucose", ColumnRole.Y, [2000, 1950, 1700, 1000, 200, 20], unit="mg/L"),
        ],
    )
    spec = with_variant(default_spec(table, ChartFamily.XY), ChartVariant.LINE, table)
    spec = replace(spec, series=tuple(replace(s, line_style=LineStyle.SOLID) for s in spec.series))
    sources = [s.source for s in spec.series]
    spec = with_y_axis(spec, sources if both else sources[1:], YAxis.RIGHT, table)
    if fill := changes.pop("fill", None):
        spec = replace(spec, series=(spec.series[0], replace(spec.series[1], fill=fill)))
    spec = replace(spec, y2_axis=replace(spec.y2_axis, **right), **changes)
    return spec, compute(gather(table, spec, {}))


SECOND_AXIS_CASES: dict[str, Callable[[], tuple[ChartSpec, ChartData]]] = {
    "log": lambda: _two_y_axes({"scale": Scale.LOG, "minor_ticks": None}),
    "formats": lambda: _two_y_axes(
        {"number_format": NumberFormat.DECIMALS, "decimals": 1, "suffix": " mg"},
        tick_direction=TickDirection.IN,
    ),
    "reversed-fill": lambda: _two_y_axes(
        {"reversed": True}, fill=AreaFill(on=True, baseline=1000, below_color="#d55e00")
    ),
    "break": lambda: _two_y_axes({"break_from": 300, "break_to": 900}),
    "box-gridlines": lambda: _two_y_axes({"gridlines": Gridlines.MAJOR}, frame=Frame.BOX),
    "both-right": lambda: _two_y_axes({}, both=True),
    "long-title": lambda: _two_y_axes(
        {"title": "A rather long title of the right-hand axis (mg/L)"}, aspect_ratio="square"
    ),
    "lines-and-bands": lambda: _two_y_axes(
        {},
        annotations=(
            Annotation(
                AnnotationKind.Y_LINE,
                0,
                1250,
                style=AnnotationStyle(color="#d00000", line_width=2.0),
                axis=YAxis.RIGHT,
            ),
            Annotation(AnnotationKind.Y_LINE, 0, 0.7, style=AnnotationStyle(color="#7a00cc")),
            Annotation(AnnotationKind.Y_BAND, 0, 300, 0, 700, axis=YAxis.RIGHT),
        ),
    ),
    "legend-inside": lambda: _two_y_axes({}, legend_position=LegendPosition.INSIDE),
}


@pytest.mark.parametrize("case", SECOND_AXIS_CASES)
def test_the_second_y_axis_matches(case: str, theme: str) -> None:
    """A right-hand Y axis with its own scale, numbers, direction and break is drawn alike
    by both renderers (step 10.4)."""
    spec, data = SECOND_AXIS_CASES[case]()
    _check(spec, data, f"second-axis-{case}-{theme}")


GRAPHS = {
    "scatter": _scatter,
    "second-y-axis": lambda: _two_y_axes({}),
    "line": _line_with_fit,
    "bar": lambda: _bars(ChartVariant.BAR),
    "box": lambda: _bars(ChartVariant.BOX),
    "interaction": _interaction,
    "survival": _survival,
    # Step 3.5: the other bar-family variants, grouped and not.
    "horizontal-bar": lambda: _spread(ChartVariant.HORIZONTAL_BAR),
    "bar-values": lambda: _spread(ChartVariant.BAR, show_points=True),
    "box-values": lambda: _spread(ChartVariant.BOX, show_points=True),
    "violin": lambda: _spread(ChartVariant.VIOLIN),
    "violin-untrimmed-values": lambda: _spread(
        ChartVariant.VIOLIN, violin_trim=False, show_points=True
    ),
    "column-scatter": lambda: _spread(ChartVariant.COLUMN_SCATTER),
    "histogram": lambda: _spread(ChartVariant.HISTOGRAM),
    "histogram-width-bins": lambda: _spread(
        ChartVariant.HISTOGRAM, bins=HistogramBins(BinMode.WIDTH, width=2.5, start=0.0)
    ),
    # Step 8.3: the normal QQ plot (each value against its predicted value, the line of
    # identity), and one series in its own symbol.
    "qq-plot": lambda: _spread(ChartVariant.QQ_PLOT),
    "qq-plot-one-series": lambda: _qq_one_series(),
    "grouped-bar": lambda: _grouped(ChartVariant.BAR),
    "grouped-bar-by-category": lambda: _grouped(ChartVariant.BAR, Grouping.BY_CATEGORY),
    "grouped-horizontal-bar": lambda: _grouped(ChartVariant.HORIZONTAL_BAR),
    "grouped-box": lambda: _grouped(ChartVariant.BOX, Grouping.BY_CATEGORY),
    "grouped-violin": lambda: _grouped(ChartVariant.VIOLIN),
    "palette": lambda: _palette(),
}


def _qq_one_series() -> tuple[ChartSpec, ChartData]:
    spec, data = _spread(ChartVariant.QQ_PLOT)
    first, *rest = spec.series
    series = (
        replace(first, symbol=Symbol.TRIANGLE, size=9.0),
        *(replace(s, visible=False) for s in rest),
    )
    return replace(spec, series=series, show_legend=False), data


def _palette() -> tuple[ChartSpec, ChartData]:
    """A palette made in the palette editor, with its own page and ink."""
    mine = ColorScheme("custom", "Mine", "#fcfbf7", "#202a44", ("#8e3b46", "#4c8577", "#d1a03f"))
    spec, data = _grouped(ChartVariant.BAR, Grouping.BY_CATEGORY)
    spec = with_palette(spec, mine)
    return spec, data


def _font(font: str, graph: str) -> tuple[ChartSpec, ChartData]:
    """A graph in ``font``, with a title long enough to wrap: where it breaks depends on
    the font's letter widths in both renderers."""
    spec, data = {
        "line": _line_with_fit,
        "grouped-bar": lambda: _grouped(ChartVariant.BAR),
        "histogram": lambda: _spread(ChartVariant.HISTOGRAM),
    }[graph]()
    title = "Response of cells to dose after 24 hours"
    return replace(spec, font=font, title=title), data


FONT_CASES = [(f, g) for f in FONTS for g in ("line", "grouped-bar", "histogram")]


def _formatted(font: str, graph: str) -> tuple[ChartSpec, ChartData]:
    """Formatted titles (step 5.1): a subscript, italics and a superscript in a title long
    enough to wrap, and in both axis titles, in ``font``."""
    spec, data = {
        "line": _line_with_fit,
        "grouped-bar": lambda: _grouped(ChartVariant.BAR),
    }[graph]()
    title = "IC50 of E. coli after 10-3 M cisplatin for 24 hours"
    x_title, y_title = "Dose (10-6 M)", "Growth k1/2 (h-1)"
    return (
        replace(
            spec,
            font=font,
            title=title,
            title_spans=(
                TextSpan(2, 4, script=Script.SUB),
                TextSpan(8, 15, italic=True),
                TextSpan(24, 26, script=Script.SUPER),
            ),
            x_axis=replace(
                spec.x_axis, title=x_title, title_spans=(TextSpan(8, 10, script=Script.SUPER),)
            ),
            y_axis=replace(
                spec.y_axis,
                title=y_title,
                title_spans=(
                    TextSpan(7, 8, italic=True),
                    TextSpan(8, 11, script=Script.SUB),
                    TextSpan(14, 16, bold=True, script=Script.SUPER),
                ),
            ),
        ),
        data,
    )


FORMAT_CASES = [(f, g) for f in FONTS for g in ("line", "grouped-bar")]


def _styled(graph: str) -> tuple[ChartSpec, ChartData]:
    """Text styles (step 5.1): each kind of text with its own size, bold or italic."""
    spec, data = {"scatter": _scatter, "bar": lambda: _bars(ChartVariant.BAR)}[graph]()
    styles = TextStyles(
        title=TextStyle(14.0, bold=True),
        axis_titles=TextStyle(11.0, italic=True),
        tick_labels=TextStyle(8.0, bold=True),
        legend=TextStyle(9.0, bold=True, italic=True),
    )
    return replace(spec, title="Styled text", text_styles=styles, show_legend=True), data


def _ticked(font: str, case: str) -> tuple[ChartSpec, ChartData]:
    """Tick spacing and number format (step 5.2), in ``font``."""
    if case == "step":  # a typed step with minor ticks on both axes
        spec, data = _scatter()
        x, y = spec.x_axis, spec.y_axis
        x = replace(x, major_step=25.0, minor_ticks=4)
        y = replace(y, major_step=20.0, minor_ticks=1, number_format=NumberFormat.DECIMALS)
        y = replace(y, decimals=1, suffix=" %")
    elif case == "separator":  # large numbers, grouped, with a prefix
        spec, data = _bars(ChartVariant.BAR)
        x = spec.x_axis
        y = replace(spec.y_axis, minimum=0.0, maximum=60_000.0, major_step=15_000.0)
        y = replace(y, separator=Separator.THIN_SPACE, prefix="$")
    elif case == "scientific":  # 1.5 × 10³ on both axes
        spec, data = _scatter()
        x = replace(spec.x_axis, number_format=NumberFormat.SCIENTIFIC)
        y = replace(
            spec.y_axis, minimum=0.0, maximum=1_500.0, number_format=NumberFormat.SCIENTIFIC
        )
    else:  # powers of ten on a log axis, a major tick every 2 decades, no minor ticks
        spec, data = _line_with_fit()
        x = replace(spec.x_axis, number_format=NumberFormat.POWERS, major_step=2.0, minor_ticks=0)
        y = spec.y_axis
    return replace(spec, font=font, x_axis=x, y_axis=y), data


TICK_CASES = [(f, c) for f in FONTS for c in ("step", "separator", "scientific", "powers")]


def _extras(case: str) -> tuple[ChartSpec, ChartData]:
    """Axis extras (step 5.3): gridlines, reversed axes, the frame and tick direction."""
    if case == "grid":  # major gridlines on X, major and minor on Y
        spec, data = _scatter()
        x = replace(spec.x_axis, gridlines=Gridlines.MAJOR)
        y = replace(spec.y_axis, gridlines=Gridlines.MAJOR_MINOR, minor_ticks=1)
        return replace(spec, x_axis=x, y_axis=y), data
    if case == "reversed":  # a reversed log X axis and a reversed Y axis, with a legend
        spec, data = _line_with_fit()
        x = replace(spec.x_axis, reversed=True, gridlines=Gridlines.MAJOR_MINOR)
        y = replace(spec.y_axis, reversed=True)
        return replace(spec, x_axis=x, y_axis=y, show_legend=True), data
    if case == "brackets":  # comparison brackets under the bars of a reversed value axis
        from tests.unit.test_brackets import anova, bar_graph, data_of, groups_table, run

        table = groups_table()
        result = run(table, anova(table))
        spec = bar_graph(table)
        spec = replace(spec, y_axis=replace(spec.y_axis, reversed=True))
        return spec, data_of(table, spec, result)
    if case == "box-in":  # a boxed bar graph with ticks in and Y gridlines
        spec, data = _bars(ChartVariant.BAR)
        y = replace(spec.y_axis, gridlines=Gridlines.MAJOR, minor_ticks=1)
        return replace(spec, y_axis=y, frame=Frame.BOX, tick_direction=TickDirection.IN), data
    # ticks across, a box and minor ticks, on a horizontal bar graph with a reversed axis
    spec, data = _spread(ChartVariant.HORIZONTAL_BAR)
    x = replace(spec.x_axis, minor_ticks=1, reversed=True, gridlines=Gridlines.MAJOR)
    return replace(spec, x_axis=x, frame=Frame.BOX, tick_direction=TickDirection.ACROSS), data


EXTRA_CASES = ["grid", "reversed", "brackets", "box-in", "across"]


def _broken(case: str) -> tuple[ChartSpec, ChartData]:
    """Axis breaks (step 5.4): cut lines, curves, error bars and bars, the gap in the
    axis line with its slanted marks, on both sides with the Box frame."""
    if case == "line":  # a fitted curve and error bars across a Y break, Auto share
        spec, data = _line_with_fit()
        y = replace(spec.y_axis, break_from=50.0, break_to=80.0)
        return replace(spec, y_axis=y, show_legend=True), data
    if case == "bars":  # bars cut at a Y break, with a typed share
        spec, data = _bars(ChartVariant.BAR)
        y = replace(spec.y_axis, break_from=3.0, break_to=5.0, break_share=0.3)
        return replace(spec, y_axis=y), data
    if case == "box":  # the Box frame's top line keeps its whole length; right one gaps
        spec, data = _scatter()
        y = replace(spec.y_axis, break_from=30.0, break_to=40.0, gridlines=Gridlines.MAJOR)
        return replace(spec, y_axis=y, frame=Frame.BOX, tick_direction=TickDirection.IN), data
    spec, data = _scatter()  # an X break on a reversed axis
    x = replace(spec.x_axis, break_from=40.0, break_to=60.0, reversed=True, minor_ticks=1)
    return replace(spec, x_axis=x), data


BREAK_CASES = ["line", "bars", "box", "x"]


def _lines(case: str) -> tuple[ChartSpec, ChartData]:
    """Axis line width and tick length (step 5.5): thick and thin lines, long, short and
    no ticks, with each tick direction, the Box frame and a break."""
    if case == "thick":  # thick lines and long ticks out, with minor ticks and a legend
        spec, data = _line_with_fit()
        y = replace(spec.y_axis, minor_ticks=1)
        return replace(spec, y_axis=y, axis_width=2.5, tick_length=8.0, show_legend=True), data
    if case == "box-in":  # a boxed bar graph with thick ticks in
        spec, data = _bars(ChartVariant.BAR)
        y = replace(spec.y_axis, minor_ticks=1)
        spec = replace(spec, y_axis=y, frame=Frame.BOX, tick_direction=TickDirection.IN)
        return replace(spec, axis_width=1.5, tick_length=6.0), data
    if case == "none":  # the thinnest lines and no ticks
        spec, data = _scatter()
        return replace(spec, axis_width=0.25, tick_length=0.0), data
    # long ticks across and thick lines on an axis with a break, in a box; X starts at
    # -10 so the points at 0 keep clear of the ticks (where a thick tick crosses a point,
    # the renderers' 1 px rounding of the plot's place shows as a miss)
    spec, data = _scatter()
    x = replace(spec.x_axis, minimum=-10.0)
    y = replace(spec.y_axis, break_from=30.0, break_to=40.0, minor_ticks=1)
    spec = replace(spec, x_axis=x, y_axis=y, frame=Frame.BOX, tick_direction=TickDirection.ACROSS)
    return replace(spec, axis_width=2.0, tick_length=10.0), data


LINE_CASES = ["thick", "box-in", "none", "break"]


def _band(case: str) -> tuple[ChartSpec, ChartData]:
    """Error bands (step 6.1): SD bands on a line graph, a 95% CI band above only in a
    colour and opacity of its own, IQR bands on a log axis, and bands cut at an X break."""
    if case == "sd":
        spec, data = _line_with_fit()
        spec = _with_band(spec)
        return replace(spec, show_legend=True), data
    table = replicate_table()
    spec = _with_band(default_spec(table, ChartFamily.XY))
    if case == "above":
        style = spec.series[0]
        look = replace(
            style.error_style,
            direction=ErrorDirection.ABOVE,
            color="#d62728",
            opacity=0.45,
        )
        series = (replace(style, error_bars=ErrorBars.CI95, error_style=look), *spec.series[1:])
        spec = replace(spec, series=series)
    elif case == "log":
        series = tuple(replace(s, error_bars=ErrorBars.IQR) for s in spec.series)
        spec = replace(spec, series=series, y_axis=replace(spec.y_axis, scale=Scale.LOG))
    else:
        x = replace(spec.x_axis, break_from=40.0, break_to=60.0)
        spec = replace(spec, x_axis=x)
    return spec, compute(gather(table, spec, {}))


def _with_band(spec: ChartSpec) -> ChartSpec:
    series = tuple(
        replace(s, error_style=replace(s.error_style, show_as=ErrorDisplay.BAND))
        for s in spec.series
    )
    return replace(spec, series=series)


BAND_CASES = ["sd", "above", "log", "x-break"]


def _fill(case: str) -> tuple[ChartSpec, ChartData]:
    """Fills to a baseline (step 6.3): one colour on a line graph with a fit and a legend,
    two colours of their own opacity across a baseline the line crosses, a fill on a log
    Y axis, and fills cut at an X break."""
    if case == "one":
        spec, data = _line_with_fit()
        spec = _with_fill(spec, AreaFill(on=True))
        return replace(spec, show_legend=True), data
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    if case == "two":
        fill = AreaFill(on=True, baseline=56.0, color="#2ca02c", below_color="#d62728")
        fill = replace(fill, opacity=0.35, below_opacity=0.6)
        spec = _with_fill(spec, fill)
    elif case == "log":
        spec = _with_fill(spec, AreaFill(on=True, baseline=20.0))
        spec = replace(spec, y_axis=replace(spec.y_axis, scale=Scale.LOG))
    else:
        spec = _with_fill(spec, AreaFill(on=True, baseline=30.0, below_color="#9467bd"))
        spec = replace(spec, x_axis=replace(spec.x_axis, break_from=40.0, break_to=60.0))
    return spec, compute(gather(table, spec, {}))


def _with_fill(spec: ChartSpec, fill: AreaFill) -> ChartSpec:
    return replace(spec, series=tuple(replace(s, fill=fill) for s in spec.series))


FILL_CASES = ["one", "two", "log", "x-break"]


def _survival_p(case: str) -> tuple[ChartSpec, ChartData]:
    """The P value of Compare survival curves on a survival graph (step 8.5): in the lower
    left corner with the legend outside; with the legend inside; in bold Gehan text."""
    from curvis.analysis.base import Analysis, get, load_builtin
    from curvis.analysis.survival.compare_analysis import CompareSurvivalParams
    from curvis.charts.spec import Comparisons, PLabel, TextStyle, TextStyles
    from curvis.compute.analysis_engine import analysis_job

    load_builtin()
    table = survival_table()
    params = CompareSurvivalParams(test="gehan" if case == "gehan-bold" else "logrank")
    inputs = (table.columns[1].id, table.columns[2].id)
    analysis = Analysis("compare_survival", table.id, inputs, params)
    assert get("compare_survival")
    result = analysis_job(table, analysis)()
    assert isinstance(result, Result)
    spec = replace(
        default_spec(table, ChartFamily.SURVIVAL),
        aspect_ratio="square" if case == "legend-outside" else "wide",
        show_legend=True,
        comparisons=Comparisons(analysis.id, PLabel.P_VALUE),
    )
    if case == "legend-inside":
        spec = replace(spec, legend_position=LegendPosition.INSIDE)
    if case == "gehan-bold":
        spec = replace(spec, text_styles=TextStyles(legend=TextStyle(bold=True)))
    data = compute(gather(table, spec, {analysis.id: result}))
    assert data.p_text
    return spec, data


SURVIVAL_P_CASES = ["legend-outside", "legend-inside", "gehan-bold"]


@pytest.fixture(params=["light", "dark"])
def theme(request: pytest.FixtureRequest, qapp: QApplication) -> Iterator[str]:
    original = qapp.palette()
    qapp.setPalette(light_palette() if request.param == "light" else dark_palette())
    yield request.param
    qapp.setPalette(original)


@pytest.mark.parametrize("legend", [True, False], ids=["legend", "no-legend"])
@pytest.mark.parametrize("graph", GRAPHS)
def test_export_matches_the_screen(graph: str, legend: bool, theme: str) -> None:
    spec, data = GRAPHS[graph]()
    spec = replace(spec, show_legend=legend)
    _check(spec, data, f"{graph}-{'legend' if legend else 'no-legend'}-{theme}")


@pytest.mark.parametrize(("font", "graph"), FONT_CASES, ids=[f"{f}-{g}" for f, g in FONT_CASES])
def test_every_chart_font_matches(font: str, graph: str, qapp: QApplication) -> None:
    """Each bundled font is drawn alike by both renderers (step 3.5)."""
    spec, data = _font(font, graph)
    _check(spec, data, f"font-{font}-{graph}")


@pytest.mark.parametrize(("font", "graph"), FORMAT_CASES, ids=[f"{f}-{g}" for f, g in FORMAT_CASES])
def test_formatted_titles_match(font: str, graph: str, qapp: QApplication) -> None:
    spec, data = _formatted(font, graph)
    _check(spec, data, f"formatted-{font}-{graph}")


def _labelled(graph: str) -> tuple[ChartSpec, ChartData]:
    """Legend labels (step 10.2): formatted, typed as if they were codes, and long enough to
    go under the plot."""
    make = {
        "line": _line_with_fit,
        "grouped-bar": lambda: _grouped(ChartVariant.BAR),
        "below": lambda: _spectra(SHORT_SPECTRA),
        "inside": lambda: _spectra(SHORT_SPECTRA, legend_position=LegendPosition.INSIDE),
        "bold": _scatter,
    }
    spec, data = make[graph]()
    labels = [
        ("E. coli 10-3 M", (TextSpan(0, 7, italic=True), TextSpan(10, 12, script=Script.SUPER))),
        ("a < b & $c_d$", ()),
        ("IC50", (TextSpan(2, 4, script=Script.SUB),)),
    ]
    if graph == "below":
        text = "E. coli BL21 grown at 37 degrees with 10-3 M"
        labels = [(text, (TextSpan(0, 7, italic=True), TextSpan(40, 42, script=Script.SUPER)))]
    for index, (text, spans) in enumerate(labels[: len(drawn_items(spec, data))]):
        spec = with_legend_label(spec, drawn_items(spec, data), index, text, spans)
    if graph == "bold":
        spec = replace(spec, text_styles=TextStyles(legend=TextStyle(12.0, bold=True)))
    return replace(spec, show_legend=True), data


@pytest.mark.parametrize("graph", ["line", "grouped-bar", "below", "inside", "bold"])
def test_legend_labels_match(graph: str, qapp: QApplication) -> None:
    spec, data = _labelled(graph)
    assert spec.legend_labels
    _check(spec, data, f"labels-{graph}", mask_legend=graph == "inside")


@pytest.mark.parametrize("graph", ["scatter", "bar"])
def test_text_styles_match(graph: str, qapp: QApplication) -> None:
    spec, data = _styled(graph)
    _check(spec, data, f"styled-{graph}")


@pytest.mark.parametrize(("font", "case"), TICK_CASES, ids=[f"{f}-{c}" for f, c in TICK_CASES])
def test_tick_options_match(font: str, case: str, qapp: QApplication) -> None:
    spec, data = _ticked(font, case)
    _check(spec, data, f"ticks-{font}-{case}")


@pytest.mark.parametrize("case", EXTRA_CASES)
def test_axis_extras_match(case: str, qapp: QApplication) -> None:
    spec, data = _extras(case)
    _check(spec, data, f"extras-{case}")


@pytest.mark.parametrize("case", BREAK_CASES)
def test_axis_breaks_match(case: str, qapp: QApplication) -> None:
    spec, data = _broken(case)
    _check(spec, data, f"break-{case}")


@pytest.mark.parametrize("case", LINE_CASES)
def test_axis_lines_match(case: str, qapp: QApplication) -> None:
    spec, data = _lines(case)
    _check(spec, data, f"lines-{case}")


@pytest.mark.parametrize("case", BAND_CASES)
def test_error_bands_match(case: str, qapp: QApplication) -> None:
    spec, data = _band(case)
    _check(spec, data, f"band-{case}")


@pytest.mark.parametrize("case", FILL_CASES)
def test_fills_match(case: str, qapp: QApplication) -> None:
    spec, data = _fill(case)
    _check(spec, data, f"fill-{case}")


@pytest.mark.parametrize("case", SURVIVAL_P_CASES)
def test_survival_p_values_match(case: str, qapp: QApplication) -> None:
    spec, data = _survival_p(case)
    _check(spec, data, f"survival-p-{case}", mask_legend=case == "legend-inside")


def _on(
    kind: AnnotationKind, start: Point, end: Point, frame: PageFrame, **options: object
) -> Annotation:
    """An annotation between two places given as shares of the plot (from its top left)."""
    plot = frame.plot
    points = [(plot.left + x * plot.width, plot.top + y * plot.height) for x, y in (start, end)]
    anchor = options.pop("anchor", Anchor.DATA)
    style = AnnotationStyle(**options)  # type: ignore[arg-type]
    text = "Peak at\n5 µM" if kind is AnnotationKind.TEXT else ""
    blank = Annotation(kind, 0.0, 0.0, anchor=anchor, text=text, style=style)  # type: ignore[arg-type]
    return at_points(blank, frame, points[: len(blank.points)])


def _annotated(case: str) -> tuple[ChartSpec, ChartData]:
    """A graph with a text, an arrow, a line and a rectangle on its data, some past the
    edges of the plot, and one of each on the page."""
    spec, data = {
        "scatter": _scatter,
        "log": _line_with_fit,
        "bar": lambda: _bars(ChartVariant.BAR),
        "horizontal-bar": lambda: _spread(ChartVariant.HORIZONTAL_BAR),
        "survival": _survival,
        "break": lambda: _broken("line"),
        "reversed": lambda: _extras("reversed"),
    }[case]()
    layout, _legend = graph_layout(spec, data, [])
    page = tuple(v / CM_PER_INCH * 72 for v in spec.page_size_cm)
    # Roughly where the plot is: the coordinates are read back from it, on any axis.
    frame = PageFrame((page[0], page[1]), Box(40, 30, page[0] - 40, page[1] - 40), layout)
    on_page = Anchor.PAGE
    red, green, blue, brown = "#d00000", "#008040", "#7a00cc", "#885500"
    k = AnnotationKind
    text = _on(k.TEXT, (0.3, 0.55), (0, 0), frame, color=red, text_size=11.0)
    # Aligned at the middle and at the right end of their lines.
    centered = replace(_on(k.TEXT, (0.6, 0.02), (0, 0), frame, color=red), align=TextAlign.CENTER)
    rich = replace(
        _on(k.TEXT, (0.02, 0.92), (0, 0), frame, color=red, anchor=on_page),
        text="R2 = 0.98",
        spans=(
            TextSpan(0, 1, bold=True, italic=True),
            TextSpan(1, 2, bold=True, script=Script.SUPER),
            TextSpan(2, 9, bold=True),
        ),
    )
    x, y = frame.from_page((page[0] - 45, page[1] - 38), on_page)
    right = replace(rich, id="right", x=x, y=y, align=TextAlign.RIGHT)
    shapes = (
        _on(
            k.RECTANGLE, (0.7, -0.2), (0.9, 0.3), frame,
            color=brown, fill="#ffcc00", line_width=1.5,
        ),
        _on(k.RECTANGLE, (-0.1, -0.05), (1.1, 1.2), frame, color=green, anchor=on_page),
        _on(k.LINE, (0.5, 1.2), (1.2, 0.6), frame, color=blue),
        # Dashes are counted from the start: far off, a plot a pixel wider moves them.
        _on(k.LINE, (0.5, 0.93), (0.95, 0.93), frame, color=blue, line_style=LineStyle.DASH),
        _on(k.LINE, (0.1, 1.1), (0.5, 1.1), frame, color=blue, anchor=on_page, line_width=3.0),
        _on(k.ARROW, (0.4, 0.4), (0.25, 0.7), frame, color=green, line_width=2.0),
        _on(k.ARROW, (0.95, 1.1), (0.7, 0.8), frame, color=red, anchor=on_page),
        _on(k.ARROW, (0.5, 0.9), (0.5, 1.4), frame, color=red, line_style=LineStyle.DOT),
    )  # fmt: skip
    return replace(spec, annotations=(*shapes, text, centered, rich, right)), data


ANNOTATION_CASES = ["scatter", "log", "bar", "horizontal-bar", "survival", "break", "reversed"]


@pytest.mark.parametrize("case", ANNOTATION_CASES)
def test_annotations_match(case: str, qapp: QApplication) -> None:
    """The shapes on the data by the usual measures; then all of them, with the texts and
    those on the page, by their own colours over the whole page (the plot measure lays
    plot on plot, and these do not move with the plot)."""
    spec, data = _annotated(case)
    on_data = tuple(
        a for a in spec.annotations if a.anchor is Anchor.DATA and a.kind is not AnnotationKind.TEXT
    )
    _check(replace(spec, annotations=on_data), data, f"annotations-{case}")
    screen, _box, export, _export_box = draw_both(spec, data)
    colors = [_rgb(c) for c in sorted({a.style.color or "" for a in spec.annotations})]
    missed = miss(screen, export, colors, PLOT_RADIUS)
    print(f"annotations-{case}: all {missed:.4f}")
    assert missed <= PLOT_THRESHOLD


def _exported(spec: ChartSpec, data: ChartData | None, fmt: str, folder: Path) -> Image.Image:
    """The file an export in ``fmt`` writes, as a picture of the size of the others. Qt
    reads the drawings, so nothing of Matplotlib is used on both sides."""
    size = QSize(*page_px(spec, 96 * SCALE))
    page = QImage(size, QImage.Format.Format_RGB32)
    page.fill(Qt.GlobalColor.white)
    if fmt == "svg":
        # As it is copied: with its text as shapes, so no font has to be installed.
        painter = QPainter(page)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        QSvgRenderer(copy_graph(spec, data, "svg").vector).render(painter)
        painter.end()
        return qimage_to_pil(page)
    path = export_graph(spec, data, str(folder / f"graph.{fmt}"), fmt, 96 * SCALE)
    if fmt == "pdf":
        document = QPdfDocument()
        document.load(path)
        painter = QPainter(page)
        painter.drawImage(0, 0, document.render(0, size))
        painter.end()
        document.close()
        return qimage_to_pil(page)
    with Image.open(path) as image:
        return image.convert("RGB")


def _lines_and_bands(case: str) -> tuple[ChartSpec, ChartData]:
    """The graphs of :func:`_annotated` with lines and bands across the plot: inside it, on
    its edge and past it."""
    spec, data = _annotated(case)
    layout, _legend = graph_layout(spec, data, [])
    frame = PageFrame((1, 1), Box(0, 0, 1, 1), layout)
    red, green, blue, brown = "#d00000", "#008040", "#7a00cc", "#885500"
    k, none = AnnotationKind, LineStyle.NONE
    return replace(
        spec,
        x_axis=replace(spec.x_axis, gridlines=Gridlines.MAJOR),
        annotations=(
            _on(k.X_BAND, (0.2, 0), (0.45, 0), frame, fill="#ffcc00", line_style=none),
            _on(k.Y_BAND, (0, -0.5), (0, 0.3), frame, color=brown, line_width=1.5),
            # Not beside a step of the survival curve, which it would half cover.
            _on(k.X_LINE, (0.66, 0), (0, 0), frame, color=red, line_width=2.0),
            _on(k.Y_LINE, (0, 0.7), (0, 0), frame, color=blue, line_style=LineStyle.DASH),
            _on(k.Y_LINE, (0, 0), (0, 0), frame, color=green, line_width=3.0),
        ),
    ), data


@pytest.mark.parametrize("case", ANNOTATION_CASES)
def test_lines_and_bands_match(case: str, qapp: QApplication) -> None:
    """By the usual measures without the line on the plot's edge, which they cut in two at
    another pixel in each picture; then with it, by their own colours over the page."""
    spec, data = _lines_and_bands(case)
    inside = replace(spec, annotations=spec.annotations[:-1])
    _check(inside, data, f"lines-and-bands-{case}")
    screen, _box, export, _export_box = draw_both(spec, data)
    colors = [_rgb(a.style.color) for a in spec.annotations if a.style.color]
    missed = miss(screen, export, colors, PLOT_RADIUS)
    print(f"lines-and-bands-{case}: all {missed:.4f}")
    assert missed <= PLOT_THRESHOLD


def _with_values() -> tuple[ChartSpec, ChartData]:
    """The first graph of :func:`_lines_and_bands`, whose lines and band follow calculated
    values that are not where the annotations were stored, and a text with one."""
    spec, data = _lines_and_bands("scatter")
    _x_band, y_band, x_line, y_line, _edge = spec.annotations
    shown = {"low": y_band.values[0], "high": y_band.values[1]}
    shown |= {"x": x_line.values[0], "y": y_line.values[0]}
    refs = {name: ValueRef("fit", None, (name,)) for name in shown}
    links = {name: AnchoredValue(ref) for name, ref in refs.items()}
    text = Annotation(
        AnnotationKind.TEXT,
        *x_line.points[0],
        text=f"Km = {VALUE_MARK} µM",
        inserted=(links["x"],),
        style=AnnotationStyle(color="#0090b0", text_size=14),
    )
    found = LookedUp({refs[name]: Found(value) for name, value in shown.items()})
    return replace(
        spec,
        annotations=(
            y_band.with_values((0.0, 1.0)).with_link(0, links["low"]).with_link(1, links["high"]),
            x_line.with_values((1.0,)).with_link(0, links["x"]),
            y_line.with_values((1.0,)).with_link(0, links["y"]),
            text,
        ),
    ), replace(data, anchored=found)


def test_calculated_values_match(qapp: QApplication) -> None:
    spec, data = _with_values()
    _check(spec, data, "calculated-values")
    screen, _box, export, _export_box = draw_both(spec, data)
    colors = [_rgb(a.style.color) for a in spec.annotations if a.style.color]
    missed = miss(screen, export, colors, PAGE_RADIUS)
    print(f"calculated-values: all {missed:.4f}")
    assert missed <= PAGE_THRESHOLD
    # They are drawn where the values are now, not where they were stored.
    old, *_rest = draw_both(spec, replace(data, anchored=None))
    assert miss(screen, old, colors, PAGE_RADIUS) > PAGE_THRESHOLD


@pytest.mark.parametrize("fmt", ["png", "tiff", "svg", "pdf"])
def test_lines_and_bands_match_in_every_export(
    fmt: str, qapp: QApplication, tmp_path: Path
) -> None:
    spec, data = _lines_and_bands("scatter")
    screen, *_rest = draw_both(spec, data)
    exported = _exported(spec, data, fmt, tmp_path)
    colors = [_rgb(a.style.color) for a in spec.annotations if a.style.color]
    missed = miss(screen, exported, colors, PLOT_RADIUS)
    print(f"lines and bands in {fmt}: {missed:.4f}")
    assert missed <= PLOT_THRESHOLD


@pytest.mark.parametrize("fmt", ["png", "tiff", "svg", "pdf"])
def test_annotations_match_in_every_export(fmt: str, qapp: QApplication, tmp_path: Path) -> None:
    spec, data = _annotated("scatter")
    if fmt == "svg":
        # Qt reads no clip paths: only what the plot does not cut off, and the others by
        # their clip path in the file.
        path = export_graph(spec, data, str(tmp_path / "all.svg"), fmt)
        cut = [line for line in Path(path).read_text().splitlines() if "clip-path=" in line]
        assert any("#885500" in line for line in cut)  # the rectangle past the plot's top
        plot = PageFrame((1, 1), Box(0, 0, 1, 1), graph_layout(spec, data, [])[0])
        spec = replace(
            spec,
            annotations=tuple(
                a
                for a in spec.annotations
                if a.anchor is Anchor.PAGE or all(plot.shows(p) for p in a.points)
            ),
        )
        assert len(spec.annotations) >= 7
    screen, *_rest = draw_both(spec, data)
    exported = _exported(spec, data, fmt, tmp_path)
    colors = [_rgb(c) for c in sorted({a.style.color or "" for a in spec.annotations})]
    missed = miss(screen, exported, colors, PLOT_RADIUS)
    print(f"annotations in {fmt}: {missed:.4f}")
    assert missed <= PLOT_THRESHOLD


@pytest.mark.parametrize("layout", LAYOUTS)
def test_title_and_turned_labels_match(layout: str, qapp: QApplication) -> None:
    spec, data = LAYOUTS[layout]()
    _check(spec, data, layout)


@pytest.mark.parametrize("layout", LEGEND_PLACES)
def test_legend_places_match(layout: str, qapp: QApplication) -> None:
    spec, data = LEGEND_PLACES[layout]()
    # An inside legend is left out of the plot measure (the page measure compares it):
    # its text would be the only ink in the plot. That no data is under it is checked
    # in tests/unit/test_chart_legend.py.
    _check(spec, data, layout, mask_legend=spec.legend_position is LegendPosition.INSIDE)


def _check(spec: ChartSpec, data: ChartData, name: str, *, mask_legend: bool = False) -> None:
    diff = compare(spec, data, mask_legend=mask_legend)
    report = f"{name}: plot {diff.plot:.4f}, page {diff.page:.4f}"
    print(report)
    if diff.plot > PLOT_THRESHOLD or diff.page > PAGE_THRESHOLD:
        path = save_pair(diff, FAILED, name)
        pytest.fail(
            f"{report} (thresholds {PLOT_THRESHOLD}, {PAGE_THRESHOLD}); see {path}\n" + diff.details
        )


@pytest.mark.parametrize("graph", graph_type_cases.GRAPHS)
def test_more_graph_types_match(graph: str, theme: str) -> None:
    """Stacked bars, before-after and the options for what values show (step 11.2c)."""
    spec, data = graph_type_cases.drawn(graph)
    _check(spec, data, f"{graph}-{theme}")


@pytest.mark.parametrize("graph", ["stacked-100-values", "before-after-mean", "line-replicates"])
def test_more_graph_types_match_after_match_style(graph: str, qapp: QApplication) -> None:
    """In the text sizes, colors and axes of another graph."""
    table, spec = graph_type_cases.GRAPHS[graph]()
    source, _data = _styled("bar" if spec.variant.family is ChartFamily.BAR else "scatter")
    source = with_palette(source, _palette()[0].palette)
    style = extract_style(source, {s.source: s.source for s in source.series})
    names = {s.source: s.source for s in spec.series}
    matched = apply_style(spec, style, ALL_PARTS, names).spec
    assert matched != spec
    _check(matched, graph_type_cases.data_of(table, matched), f"{graph}-matched")


@pytest.mark.parametrize("graph", GRAPHS)
def test_the_app_theme_does_not_change_a_graph(graph: str, qapp: QApplication) -> None:
    """Chart colours come from the chart's scheme, never from the theme (DESIGN.md §3)."""
    spec, data = GRAPHS[graph]()
    original = qapp.palette()
    try:
        qapp.setPalette(light_palette())
        light = compare(spec, data)
        qapp.setPalette(dark_palette())
        dark = compare(spec, data)
    finally:
        qapp.setPalette(original)
    assert np.array_equal(as_array(light.screen), as_array(dark.screen))
    assert np.array_equal(as_array(light.export), as_array(dark.export))


def test_the_measure_sees_a_wrong_colour_and_a_wrong_range(qapp: QApplication) -> None:
    """The thresholds are tight enough to catch real differences."""
    spec, data = _scatter()
    recoloured = replace(spec, series=tuple(replace(s, color="#d55e00") for s in spec.series))
    from tests.ui.image_diff import PLOT_RADIUS, crop, draw_both, key_colors, miss

    screen, screen_box, _export, _box = draw_both(spec, data)
    plot = crop(screen, screen_box)
    for changed in (
        recoloured,
        replace(spec, y_axis=replace(spec.y_axis, minimum=0.0, maximum=150.0)),
        spec.with_series_visible(spec.series[0].source, False),
    ):
        other, other_box, _e, _b = draw_both(changed, data)
        resized = crop(other, other_box)
        colors = key_colors(spec) + key_colors(changed)
        assert miss(plot, resized, colors, PLOT_RADIUS) > 5 * PLOT_THRESHOLD
    assert len(DOSES) == len(data.xy[0].px)


@pytest.mark.parametrize("font", ["liberation_serif", "liberation_sans"])
def test_the_measure_sees_a_wrong_font(font: str, qapp: QApplication) -> None:
    """Text drawn in another font on screen than on export fails the page measure."""
    from PIL import Image

    from curvis.charts.render_mpl.export import render_image
    from curvis.charts.render_qt.chart_view import render_page
    from tests.ui.image_diff import PAGE_RADIUS, SCALE, miss, qimage_to_pil

    spec, data = _font("dejavu_sans", "grouped-bar")
    screen = qimage_to_pil(render_page(spec, data, SCALE)[0])
    array, _box = render_image(replace(spec, font=font), data, 96 * SCALE)
    export = Image.fromarray(array, "RGBA").convert("RGB")
    ink = spec.palette.ink
    rgb = (int(ink[1:3], 16), int(ink[3:5], 16), int(ink[5:7], 16))
    assert miss(screen, export, [rgb], PAGE_RADIUS) > PAGE_THRESHOLD


@pytest.mark.parametrize("font", sorted(FONTS))
def test_both_renderers_use_the_graphs_font(font: str, qapp: QApplication) -> None:
    """Inter is close enough to DejaVu Sans that the page measure alone would not see a
    swap: check what each renderer resolves the font to."""
    import matplotlib
    from matplotlib import font_manager
    from PySide6.QtGui import QFontInfo

    from curvis.charts.render_mpl.figure import chart_rc
    from curvis.charts.render_qt.chart_view import chart_font, chart_font_family

    info = FONTS[font]
    family = chart_font_family(font)
    assert family == info.family
    assert QFontInfo(chart_font(family)).family() == info.family
    spec, _data = _font(font, "line")
    with matplotlib.rc_context(chart_rc(spec)):
        found = font_manager.findfont(font_manager.FontProperties(), fallback_to_default=False)
    assert found == str(info.path())
