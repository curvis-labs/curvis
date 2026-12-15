"""Descriptive statistics: n, mean, SD, SEM and the 95% CI of the mean.

A replicate group is summarised row by row: for each row, the statistics of the
group's replicates in that row. A Y column on its own holds its replicates down the
rows (as in a column table), so it is summarised over all its values, one result row
per column. Missing values are left out. The numbers come from
:func:`curvis.data.row_stats` and :func:`curvis.data.mean_ci`, which are validated
against R (``tests/validation/fixtures/descriptive_stats`` and ``column_stats``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from curvis.analysis.base import (
    About,
    Analysis,
    AnalysisError,
    AnalysisInputs,
    AnalysisType,
    Family,
    Params,
    SeriesData,
    param,
    register,
)
from curvis.analysis.result import Cell, Kind, Result, ResultColumn, ResultTable
from curvis.data import ReplicateStats, Table, mean_ci, row_stats
from curvis.data.layout import FULL_NAME_SEPARATOR
from curvis.data.replicates import series

METHOD = "Descriptive statistics"


@dataclass(frozen=True)
class DescriptiveParams(Params):
    confidence_interval: bool = param(True, "Show the 95% confidence &interval")
    skip_empty_rows: bool = param(True, "Leave out &rows without values", advanced=True)


def name_list(names: Sequence[str]) -> str:
    """ "A", "A and B", "A, B and C"."""
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


class DescriptiveStatistics(AnalysisType):
    id = "descriptive_statistics"
    label = "D&escriptive statistics"
    method = METHOD
    family = Family.COMPARE
    section = "Describe"
    about = About(
        "mean, SD, SEM, CI",
        "Use when you want to summarise each column, or each row of replicates, before testing.",
    )
    params_type = DescriptiveParams
    uses_x = True
    imports = ("scipy.special",)

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        assert isinstance(params, DescriptiveParams)
        selected = self.selected(table, inputs)
        stats = (
            "n, mean, SD, SEM and 95% CI" if params.confidence_interval else ("n, mean, SD and SEM")
        )
        groups = [c.name for c in selected if c.n_replicates > 1]
        columns = [c.name for c in selected if c.n_replicates <= 1]
        parts = []
        if groups:
            parts.append(f"for each row of {name_list(groups)}")
        if columns:
            parts.append(f"over all the values of {name_list(columns)}")
        return f"{METHOD} ({stats}) " + " and ".join(parts) + "."

    def gather(self, table: Table, analysis: Analysis) -> AnalysisInputs:
        """The inputs, each series tagged with the name of its category group (if any),
        so the results can tell "Male: Control" from "Female: Control"."""
        data = super().gather(table, analysis)
        names = {c.id: c.name for c in table.category_groups}
        category = {
            s.group_id or s.column_ids[0]: names.get(s.category_id or "", "") for s in series(table)
        }
        tagged = tuple(
            SeriesData(s.id, s.name, s.columns, category.get(s.id, "")) for s in data.series
        )
        return AnalysisInputs(data.table_name, data.n_rows, tagged, data.x, data.x_name)

    @staticmethod
    def run(inputs: AnalysisInputs, params: DescriptiveParams) -> Result:
        if not inputs.series:
            raise AnalysisError("Tick at least one series, then run the analysis again.")
        labels = _row_labels(inputs)
        tables: list[ResultTable] = []
        warnings: list[str] = []
        filled = np.zeros(inputs.n_rows, dtype=bool)
        singles = [s for s in inputs.series if len(s.columns) == 1]
        groups = [s for s in inputs.series if len(s.columns) > 1]
        columns_n = np.zeros(0, dtype=np.int64)
        for s in inputs.series:
            if len(s.columns) == 1:
                if s is singles[0]:
                    table, columns_n = _column_table(singles, params)
                    tables.append(table)
                    warnings += _column_warnings(singles, columns_n)
                continue
            stats = row_stats(s.columns)
            rows = np.arange(inputs.n_rows)
            if params.skip_empty_rows:
                rows = rows[stats.n > 0]
            filled |= stats.n > 0
            arrays, columns = _stat_columns(stats, params)
            columns = [labels[0], *columns]
            body: list[tuple[Cell, ...]] = []
            for i in rows:
                row: list[Cell] = [labels[1][i], int(stats.n[i])]
                row += [float(a[i]) for a in arrays]
                body.append(tuple(row))
            tables.append(ResultTable(_shown(s), tuple(columns), tuple(body)))
            warnings += _warnings(_shown(s), stats.n)
        if not filled.any() and not columns_n.any():
            raise AnalysisError("The ticked series have no values. Enter data or tick others.")
        what = (
            "mean, SD, SEM and 95% confidence interval"
            if params.confidence_interval
            else ("mean, SD and SEM")
        )
        parts = []
        if groups:
            parts.append(
                f"of {name_list([_shown(s) for s in groups])}, row by row "
                f"({plural(int(filled.sum()), 'row')} with values)"
            )
        if singles:
            each = "its column" if len(singles) == 1 else "each column"
            parts.append(
                f"of {name_list([_shown(s) for s in singles])}, over all the values in {each}"
            )
        summary = f"The {what} " + ", and ".join(parts) + "."
        return Result(METHOD, summary, tuple(warnings), (), tuple(tables))


def _stat_columns(
    stats: ReplicateStats, params: DescriptiveParams
) -> tuple[list[np.ndarray], list[ResultColumn]]:
    """The statistics after n, as arrays, and their result columns (n first)."""
    columns = [ResultColumn("n", Kind.INTEGER)]
    columns += [ResultColumn("Mean"), ResultColumn("SD"), ResultColumn("SEM")]
    arrays: list[np.ndarray] = [stats.mean, stats.sd, stats.sem]
    if params.confidence_interval:
        low, high = mean_ci(stats)
        columns += [ResultColumn("Lower 95% CI"), ResultColumn("Upper 95% CI")]
        arrays += [low, high]
    return arrays, columns


def column_stats(columns: Sequence[np.ndarray]) -> ReplicateStats:
    """The statistics of all values of each column (one entry per column)."""
    return row_stats(list(np.vstack(columns).T))


def _column_table(
    singles: Sequence[SeriesData], params: DescriptiveParams
) -> tuple[ResultTable, np.ndarray]:
    """One row per single-column series: its values are its replicates. When any of
    them sits in a category group, a Category column comes first."""
    stats = column_stats([s.columns[0] for s in singles])
    arrays, columns = _stat_columns(stats, params)
    categories = any(s.category for s in singles)
    body: list[tuple[Cell, ...]] = []
    for i, s in enumerate(singles):
        row: list[Cell] = [s.category, s.name] if categories else [s.name]
        row += [int(stats.n[i])]
        row += [float(a[i]) for a in arrays]
        body.append(tuple(row))
    title = _shown(singles[0]) if len(singles) == 1 else "Columns"
    labels = [ResultColumn("Column", Kind.LABEL)]
    if categories:
        labels.insert(0, ResultColumn("Category", Kind.LABEL))
    return ResultTable(title, (*labels, *columns), tuple(body)), stats.n


def _shown(s: SeriesData) -> str:
    """The series' name, after its category's ("Male: Control") when it has one."""
    return f"{s.category}{FULL_NAME_SEPARATOR}{s.name}" if s.category else s.name


def _row_labels(inputs: AnalysisInputs) -> tuple[ResultColumn, list[Cell]]:
    """The first column: the X values when the table has an X column, else row numbers."""
    if inputs.x is not None:
        return ResultColumn(inputs.x_name or "X", Kind.LABEL), [float(v) for v in inputs.x]
    return ResultColumn("Row", Kind.INTEGER), list(range(1, inputs.n_rows + 1))


def _warnings(name: str, n: np.ndarray) -> list[str]:
    single = int(np.count_nonzero(n == 1))
    if single:
        return [
            f"{name} has only one value in {plural(single, 'row')}; the SD, SEM and "
            "confidence interval of those rows are missing."
        ]
    return []


def _column_warnings(singles: Sequence[SeriesData], n: np.ndarray) -> list[str]:
    few = [_shown(s) for s, k in zip(singles, n, strict=True) if k == 1]
    if not few:
        return []
    verb = "has" if len(few) == 1 else "each have"
    return [
        f"{name_list(few)} {verb} only one value, so the SD, SEM and confidence "
        "interval are missing."
    ]


register(DescriptiveStatistics())
