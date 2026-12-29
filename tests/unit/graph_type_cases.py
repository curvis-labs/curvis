"""A graph of every type and option of roadmap step 11.2c, shared by the tests."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace

from curvis.charts.builder import default_spec, with_grouping, with_value_options, with_variant
from curvis.charts.data import ChartData, compute, gather
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    Grouping,
    LineStyle,
)
from curvis.data import Column, ColumnRole, Table
from tests.unit.charts_tables import replicate_table, spread_table, survival_table, two_way_table

Graph = tuple[Table, ChartSpec]
V = ChartVariant


def negative_table() -> Table:
    """The two-way table with a negative mean: Low in Male."""
    table = two_way_table()
    for column in table.group_columns("Low_Male"):
        column.values = -column.values
    return table


def pairs_table() -> Table:
    """Three columns of the same subjects, with gaps."""
    nan = math.nan
    return Table(
        "Subjects",
        [
            Column.new("Before", ColumnRole.Y, [4.0, 5.5, 6.1, nan, 7.2, 5.0]),
            Column.new("After", ColumnRole.Y, [5.2, 6.4, 5.9, 6.6, nan, 7.7]),
            Column.new("Later", ColumnRole.Y, [6.0, 8.1, 6.2, 7.0, 8.8, nan]),
        ],
    )


def bars(
    table: Table, variant: ChartVariant, grouping: Grouping | None = None, **options: bool
) -> Graph:
    spec = with_variant(default_spec(table, ChartFamily.BAR), variant, table)
    if grouping is not None:
        spec = with_grouping(spec, grouping, table)
    points = options.pop("show_points", False)
    spec = with_value_options(spec, table, **options)
    return table, replace(spec, show_points=points, aspect_ratio="square")


def replicates(variant: ChartVariant) -> Graph:
    table = replicate_table()
    spec = with_variant(default_spec(table, ChartFamily.XY), variant, table)
    spec = replace(spec, x_axis=replace(spec.x_axis, title="Dose"))
    return table, with_value_options(spec, table, replicate_points=True)


def survival_percent() -> Graph:
    table = survival_table()
    spec = default_spec(table, ChartFamily.SURVIVAL)
    return table, with_value_options(spec, table, survival_percent=True)


def styled_pairs() -> Graph:
    table, spec = bars(pairs_table(), V.BEFORE_AFTER, show_mean=True)
    series = tuple(
        replace(s, line_style=LineStyle.DASH, line_width=1.5, error_bars=ErrorBars.CI95)
        for s in spec.series
    )
    return table, replace(spec, series=series)


def right_axis_replicates() -> Graph:
    """The second series on the right axis."""
    from curvis.charts.builder import with_y_axis
    from curvis.charts.spec import YAxis

    table, spec = replicates(V.LINE)
    return table, with_y_axis(spec, [spec.series[1].source], YAxis.RIGHT, table)


BY_SERIES, BY_CATEGORY = Grouping.BY_SERIES, Grouping.BY_CATEGORY

GRAPHS: dict[str, Callable[[], Graph]] = {
    "stacked": lambda: bars(two_way_table(), V.STACKED_BAR),
    "stacked-by-category": lambda: bars(two_way_table(), V.STACKED_BAR, BY_CATEGORY),
    "stacked-values": lambda: bars(two_way_table(), V.STACKED_BAR, show_points=True),
    "stacked-100": lambda: bars(two_way_table(), V.STACKED_BAR, stacked_percent=True),
    "stacked-100-values": lambda: bars(
        two_way_table(), V.STACKED_BAR, BY_CATEGORY, stacked_percent=True, show_points=True
    ),
    "stacked-negative-values": lambda: bars(negative_table(), V.STACKED_BAR, show_points=True),
    "stacked-negative-100": lambda: bars(negative_table(), V.STACKED_BAR, stacked_percent=True),
    "before-after": lambda: bars(pairs_table(), V.BEFORE_AFTER),
    "before-after-mean": styled_pairs,
    "before-after-clusters": lambda: bars(
        two_way_table(), V.BEFORE_AFTER, BY_CATEGORY, show_mean=True
    ),
    "column-scatter-clusters": lambda: bars(two_way_table(), V.COLUMN_SCATTER, BY_SERIES),
    "histogram-percent": lambda: bars(spread_table(), V.HISTOGRAM, histogram_percent=True),
    "histogram-cumulative": lambda: bars(spread_table(), V.HISTOGRAM, cumulative=True),
    "histogram-cumulative-percent": lambda: bars(
        spread_table(), V.HISTOGRAM, histogram_percent=True, cumulative=True
    ),
    "scatter-replicates": lambda: replicates(V.SCATTER),
    "line-replicates": lambda: replicates(V.LINE),
    "line-replicates-right-axis": right_axis_replicates,
    "survival-percent": survival_percent,
}


def drawn(name: str) -> tuple[ChartSpec, ChartData]:
    table, spec = GRAPHS[name]()
    return spec, compute(gather(table, spec, {}))


def data_of(table: Table, spec: ChartSpec) -> ChartData:
    return compute(gather(table, spec, {}))
