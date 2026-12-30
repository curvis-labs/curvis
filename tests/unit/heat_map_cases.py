"""Heat maps shared by the tests: tables, specs and their drawn data."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import numpy as np

from curvis.analysis.base import Analysis, get
from curvis.analysis.result import Result
from curvis.charts.builder import correlation_spec, default_spec, with_scaling
from curvis.charts.data import ChartData, compute, gather
from curvis.charts.spec import ChartFamily, ChartSpec, HeatMapSpec, NumberFormat, Scaling
from curvis.data import Column, ColumnRole, ReplicateGroup, Table

NAN = float("nan")


def expression_table(rows: int = 8, columns: int = 6) -> Table:
    """Genes (a Text column) × samples, with two empty cells and an excluded one."""
    rng = np.random.default_rng(11)
    values = rng.normal(5.0, 2.0, (rows, columns)).round(2)
    values[3, 2] = values[rows - 1, 0] = NAN
    cells = [
        Column.new(f"Sample {j + 1}", ColumnRole.Y, values[:, j], id=f"s{j + 1}", unit="log2")
        for j in range(columns)
    ]
    cells[4].excluded = frozenset({1})
    names = Column.new("Gene", ColumnRole.TEXT, [f"Gene {i + 1}" for i in range(rows)], id="gene")
    return Table("Expression", [names, *cells], id="t")


def replicate_heat_table() -> Table:
    """X and two groups of three replicates; one replicate is missing, one excluded."""
    groups = [ReplicateGroup("Control", id="control"), ReplicateGroup("Drug", id="drug")]
    columns = [Column.new("Dose", ColumnRole.X, [0.5, 1, 10], id="x", unit="µM")]
    cells = {
        "control": ([1.0, 2.0, 3.0], [2.0, NAN, 4.0], [3.0, 4.0, 8.0]),
        "drug": ([5.0, 6.0, 7.0], [5.0, 8.0, 9.0], [5.0, 10.0, NAN]),
    }
    for group, replicates in cells.items():
        for i, values in enumerate(replicates):
            name = f"{group.capitalize()} {i + 1}"
            columns.append(
                Column.new(name, ColumnRole.Y, values, id=f"{group}{i + 1}", group_id=group)
            )
    return Table("Doses", columns, groups, id="t")


def correlation_of(table: Table, method: str = "pearson") -> Analysis:
    """A correlation of every variable of ``table``."""
    kind = get("correlation")
    inputs = tuple(c.id for c in kind.candidates(table))
    params = replace(kind.default_params(), method=method)
    return Analysis("correlation", table.id, inputs, params, id="r")


def results_of(table: Table, analysis: Analysis) -> dict[str, Result]:
    kind = analysis.analysis_type
    return {analysis.id: kind.run(kind.gather(table.included(), analysis), analysis.params)}


def drawn(
    table: Table, spec: ChartSpec, results: dict[str, Result] | None = None
) -> tuple[ChartSpec, ChartData]:
    return spec, compute(gather(table.included(), spec, results or {}))


def look(spec: ChartSpec, **changes: object) -> ChartSpec:
    return replace(spec, heat_map=replace(spec.heat_map, **changes))  # type: ignore[arg-type]


def of_table(**changes: object) -> tuple[ChartSpec, ChartData]:
    table = expression_table()
    return drawn(table, look(default_spec(table, ChartFamily.HEAT_MAP), **changes))


def _typed_range() -> tuple[ChartSpec, ChartData]:
    spec, data = of_table()
    axis = replace(spec.y2_axis, minimum=3.0, maximum=7.0, major_step=1.0)
    return replace(spec, y2_axis=axis), data


def _matrix(**changes: object) -> tuple[ChartSpec, ChartData]:
    table = expression_table()
    analysis = correlation_of(table)
    spec = look(correlation_spec(table, analysis), **changes)
    return drawn(table, spec, results_of(table, analysis))


def _many(rows: int, columns: int) -> tuple[ChartSpec, ChartData]:
    table = expression_table(rows, columns)
    return drawn(table, default_spec(table, ChartFamily.HEAT_MAP))


def _titles() -> tuple[ChartSpec, ChartData]:
    spec, data = of_table(color_scale="magma", reverse_colors=True)
    axis = replace(spec.y2_axis, title="Expression (log2)", number_format=NumberFormat.DECIMALS)
    return replace(
        spec,
        x_axis=replace(spec.x_axis, title="Sample"),
        y_axis=replace(spec.y_axis, title="Gene"),
        y2_axis=axis,
    ), data


GRAPHS: dict[str, Callable[[], tuple[ChartSpec, ChartData]]] = {
    "table": of_table,
    "values": lambda: of_table(show_values=True),
    "no-color-bar": lambda: _hidden(of_table(color_scale="blues")),
    "typed-range": _typed_range,
    "middle": lambda: of_table(color_scale="purple_green", middle=5.0),
    "titles": _titles,
    "matrix": _matrix,
    "matrix-values": lambda: _matrix(show_values=True),
    "z-scores-row": lambda: _z_scores(Scaling.ROW),
    "z-scores-column": lambda: _z_scores(Scaling.COLUMN),
    "small-cells": lambda: _many(60, 40),
}


def _z_scores(scaling: Scaling) -> tuple[ChartSpec, ChartData]:
    table = expression_table()
    columns = [c for c in table.columns if c.id != "s6"]
    columns.append(Column.new("One value", ColumnRole.Y, [2.0] + [NAN] * 7, id="s6"))
    table = Table("Expression", columns, id="t")
    spec = with_scaling(default_spec(table, ChartFamily.HEAT_MAP), scaling, table)
    return drawn(table, look(spec, show_values=True))


def _hidden(found: tuple[ChartSpec, ChartData]) -> tuple[ChartSpec, ChartData]:
    return replace(found[0], show_legend=False), found[1]


__all__ = (
    "GRAPHS",
    "HeatMapSpec",
    "correlation_of",
    "drawn",
    "expression_table",
    "look",
    "of_table",
    "replicate_heat_table",
    "results_of",
)
