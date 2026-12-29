"""A layout whose graphs need different room round their plots, for the tests that they line
up: long and short tick labels, slanted ones, a right Y axis, titles, and legends beside and
under the plot. The axis titles are the same text, so that their ink can be compared."""

from __future__ import annotations

from dataclasses import replace

from curvis.charts.builder import default_spec, with_variant
from curvis.charts.data import ChartData, compute, gather
from curvis.charts.layout import LayoutSpec, LetterStyle, Panel
from curvis.charts.render_mpl.layout_export import LayoutContent
from curvis.charts.spec import ChartFamily, ChartSpec, ChartVariant, LegendPosition
from curvis.data import Column, ColumnRole, Table
from tests.unit import graph_type_cases

TITLE = "HEH"
"""Every axis title: capitals, which all reach from the baseline to the same height."""
PLACES = ((0.0, 0.0), (92.0, 0.0), (0.0, 62.0), (92.0, 62.0))
SIZE = (88.0, 58.0)


def curve_table(scale: float = 1.0, name: str = "Cells") -> Table:
    return Table(
        name,
        [
            Column.new("Time", ColumnRole.X, [0, 12, 24, 36, 48]),
            Column.new("Cells", ColumnRole.Y, [scale * v for v in (1, 2, 4, 8, 15)]),
        ],
    )


def drawn(table: Table, variant: ChartVariant, **changes: object) -> tuple[ChartSpec, ChartData]:
    family = ChartFamily.XY if variant is ChartVariant.LINE else ChartFamily.BAR
    spec = with_variant(default_spec(table, family), variant, table)
    spec = titled(replace(spec, **changes))  # type: ignore[arg-type]
    return spec, compute(gather(table, spec, {}))


def titled(spec: ChartSpec) -> ChartSpec:
    return replace(
        spec,
        x_axis=replace(spec.x_axis, title=TITLE),
        y_axis=replace(spec.y_axis, title=TITLE),
        y2_axis=replace(spec.y2_axis, title=TITLE),
    )


def graphs() -> dict[str, tuple[ChartSpec, ChartData]]:
    """g0: wide Y tick labels. g1: slanted labels under the plot. g2: a Y axis on each side.
    g3: a title, and a legend under the plot."""
    names = ("Vehicle", "Low dose", "High dose", "Low dose + inhibitor", "High dose + inhibitor")
    bars = Table(
        "Viability",
        [Column.new(n, ColumnRole.Y, [80.0 + i, 90.0, 95.0]) for i, n in enumerate(names)],
    )
    long = Table(
        "pH",
        [
            Column.new("Time", ColumnRole.X, [0, 1, 2]),
            Column.new("A sample with quite a long name", ColumnRole.Y, [7.1, 7.4, 6.5]),
            Column.new("Another one that is as long", ColumnRole.Y, [7.4, 7.0, 6.9]),
        ],
    )
    spec, data = graph_type_cases.drawn("line-replicates-right-axis")
    none = LegendPosition.OUTSIDE
    return {
        "g0": _named("g0", drawn(curve_table(10_000.0), ChartVariant.LINE, show_legend=False)),
        "g1": _named("g1", drawn(bars, ChartVariant.BAR)),
        "g2": _named("g2", (titled(spec), data)),
        "g3": _named(
            "g3",
            drawn(long, ChartVariant.LINE, title="Medium", show_legend=True, legend_position=none),
        ),
    }


def _named(graph_id: str, graph: tuple[ChartSpec, ChartData]) -> tuple[ChartSpec, ChartData]:
    return replace(graph[0], id=graph_id), graph[1]


def lined_up_content() -> LayoutContent:
    """The four graphs, two by two, without letters."""
    panels = tuple(
        Panel(f"g{i}", *place, *SIZE, line_up="all", id=f"p{i}") for i, place in enumerate(PLACES)
    )
    layout = LayoutSpec("Figure 1", 180, 120, panels, letter_style=LetterStyle.NONE)
    return LayoutContent(layout, graphs())


def lined_up(layout: LayoutSpec, group: str) -> LayoutSpec:
    """``layout`` with all its graphs lined up ("" for none)."""
    return replace(layout, panels=tuple(replace(p, line_up=group) for p in layout.panels))
