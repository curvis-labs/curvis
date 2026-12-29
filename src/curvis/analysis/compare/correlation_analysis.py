"""The correlation analysis: Pearson r (with its 95% CI, R² and P value) or Spearman's
rank correlation rs (with its P value and, from 11 pairs, its 95% CI).

The variables are the ticked series (a replicate group by its row means) and the X
column, if the table has one with values. Two variables give one result; three or more
a matrix of every pair. A pair of values is used when both are present (pairwise); an
option leaves out every row with a missing value in any ticked variable (listwise).
P values are two-tailed and, in a matrix, not adjusted for multiple comparisons.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from curvis.analysis.base import (
    About,
    AnalysisError,
    AnalysisInputs,
    AnalysisType,
    Family,
    Hypothesis,
    InputChoice,
    Params,
    SeriesData,
    param,
    register,
    series_choices,
    x_column_id,
)
from curvis.analysis.compare.common import STAT_IMPORTS, name_list, number, p_text, significant
from curvis.analysis.compare.correlation import (
    EXACT_MAX_N,
    MIN_PAIRS,
    PEARSON,
    SPEARMAN,
    SPEARMAN_CI_MIN_N,
    CorrelationStats,
    MatrixEntry,
    PMethod,
    Status,
    correlation_matrix,
)
from curvis.analysis.compare.samples import FloatArray
from curvis.analysis.result import (
    Cell,
    CorrelationMatrix,
    Kind,
    Result,
    ResultColumn,
    ResultTable,
    Value,
)
from curvis.data import Table, row_stats

METHODS = (("pearson", "Pearson"), ("spearman", "Spearman (nonparametric)"))


@dataclass(frozen=True)
class CorrelationParams(Params):
    method: str = param("pearson", "&Correlation", choices=METHODS)
    listwise: bool = param(
        False, "&Leave out any row with a missing value in a ticked column", advanced=True
    )


def _method_name(params: CorrelationParams) -> str:
    return SPEARMAN if params.method == "spearman" else PEARSON


class Correlation(AnalysisType):
    id = "correlation"
    label = "C&orrelation"
    method = PEARSON
    family = Family.COMPARE
    section = "Describe"
    about = About(
        "Pearson r, Spearman rs, matrix",
        "Use when you want to know whether two variables measured on the same rows rise or "
        "fall together, and how closely. Pearson r measures a straight-line relation; "
        "Spearman rs, from ranks, any relation that only goes up or only goes down. "
        "Tick three or more for a matrix of every pair.",
        Hypothesis(
            "The two variables are not correlated (the population r is 0).",
            "The rows are independent. Pearson: the pairs come from a bivariate normal "
            "distribution. Spearman: no distribution needed.",
        ),
    )
    params_type = CorrelationParams
    imports = STAT_IMPORTS

    def candidates(self, table: Table) -> list[InputChoice]:
        """The X column (when it has values), then the series."""
        choices: list[InputChoice] = []
        x_id = x_column_id(table)
        if x_id is not None:
            column = table.column(x_id)
            n = int(np.count_nonzero(~np.isnan(column.values)))
            if n > 0:
                choices.append(InputChoice(x_id, column.name, n, (x_id,)))
        return choices + series_choices(table)

    def problem(self, table: Table) -> str | None:
        if len(self.candidates(table)) < 2:
            return "Needs at least two columns of numbers (X or Y)."
        return None

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        if len(self.selected(table, inputs)) < 2:
            return "Tick at least 2 columns to correlate."
        return None

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        assert isinstance(params, CorrelationParams)
        names = [c.name for c in self.selected(table, inputs)]
        method = _method_name(params)
        if len(names) == 2:
            return f"The {method} of {names[0]} and {names[1]}, paired by row."
        return f"A matrix of the {method} of every pair of {name_list(names)}, paired by row."

    @staticmethod
    def run(inputs: AnalysisInputs, params: CorrelationParams) -> Result:
        if len(inputs.series) < 2:
            raise AnalysisError("Tick at least 2 columns, then run the analysis again.")
        names = [s.name for s in inputs.series]
        columns = [_row_values(s) for s in inputs.series]
        entries = correlation_matrix(columns, listwise=params.listwise)
        spearman = params.method == "spearman"
        method = SPEARMAN if spearman else PEARSON
        if not any(_ran(e.stats, spearman) for e in entries):
            raise AnalysisError(_none_ran(entries, names, spearman))
        warnings = tuple(_warnings(entries, names, spearman))
        notes = tuple(_notes(entries, spearman, params.listwise, len(names)))
        if len(names) == 2:
            stats = entries[0].stats
            return Result(
                method,
                _pair_summary(stats, names[0], names[1], spearman),
                warnings,
                tuple(_values(stats, spearman)),
                notes=notes,
            )
        return Result(
            method,
            _matrix_summary(entries, names, spearman),
            warnings,
            (),
            (_matrix_table(entries, names, spearman), _pairs_table(entries, names, spearman)),
            notes=notes,
            matrix=_matrix(entries, [s.id for s in inputs.series], names, columns, params),
        )


def _row_values(series: SeriesData) -> FloatArray:
    """One value per row: the column itself, or a replicate group's row means."""
    if len(series.columns) == 1:
        return np.asarray(series.columns[0], dtype=np.float64)
    return row_stats(series.columns).mean


def _ran(stats: CorrelationStats, spearman: bool) -> bool:
    return (stats.spearman if spearman else stats.pearson).ran


def _r(stats: CorrelationStats, spearman: bool) -> float:
    return (stats.spearman if spearman else stats.pearson).r


def _p(stats: CorrelationStats, spearman: bool) -> float:
    return (stats.spearman if spearman else stats.pearson).p_value


def _symbol(spearman: bool) -> str:
    return "rs" if spearman else "r"


def _direction(r: float) -> str:
    return "positively" if r > 0 else "negatively"


def _pair_summary(stats: CorrelationStats, a: str, b: str, spearman: bool) -> str:
    r, p = _r(stats, spearman), _p(stats, spearman)
    reading = f"{_symbol(spearman)} = {number(r)}, {p_text(p)}"
    if significant(p):
        return f"{a} and {b} are {_direction(r)} correlated ({reading})."
    return f"{a} and {b} are not significantly correlated ({reading})."


def _matrix_summary(entries: Sequence[MatrixEntry], names: Sequence[str], spearman: bool) -> str:
    ran = [e for e in entries if _ran(e.stats, spearman)]
    found = [e for e in ran if significant(_p(e.stats, spearman))]
    if not found:
        return f"No pair is significantly correlated (every P ≥ 0.05, {len(ran)} pairs)."
    listed = "; ".join(f"{names[e.i]} and {names[e.j]}" for e in found[:4])
    more = "" if len(found) <= 4 else f"; and {len(found) - 4} more"
    verb = "is" if len(found) == 1 else "are"
    return (
        f"{len(found)} of {len(ran)} pairs {verb} significantly correlated (P < 0.05): "
        f"{listed}{more}."
    )


def _p_method_text(stats: CorrelationStats) -> str:
    return "Exact" if stats.spearman.p_method is PMethod.EXACT else "Approximate"


def _values(stats: CorrelationStats, spearman: bool) -> list[Value]:
    if spearman:
        s = stats.spearman
        return [
            Value("Spearman rs", s.r),
            Value("Lower 95% CI", s.ci_lower),
            Value("Upper 95% CI", s.ci_upper),
            Value("P value", s.p_value, Kind.P_VALUE),
            Value("P value method", _p_method_text(stats), Kind.TEXT),
            Value("Number of pairs", stats.n, Kind.INTEGER),
        ]
    pe = stats.pearson
    return [
        Value("Pearson r", pe.r),
        Value("Lower 95% CI", pe.ci_lower),
        Value("Upper 95% CI", pe.ci_upper),
        Value("R²", pe.r2),
        Value("P value", pe.p_value, Kind.P_VALUE),
        Value("Number of pairs", stats.n, Kind.INTEGER),
    ]


def _matrix_table(
    entries: Sequence[MatrixEntry], names: Sequence[str], spearman: bool
) -> ResultTable:
    """The square matrix of r (1 on the diagonal)."""
    k = len(names)
    grid: list[list[Cell]] = [[1.0 if i == j else None for j in range(k)] for i in range(k)]
    for e in entries:
        r = _r(e.stats, spearman) if _ran(e.stats, spearman) else None
        grid[e.i][e.j] = grid[e.j][e.i] = r
    title = "Spearman rs" if spearman else "Pearson r"
    columns = (ResultColumn("", Kind.TEXT), *(ResultColumn(n) for n in names))
    rows = tuple((names[i], *grid[i]) for i in range(k))
    return ResultTable(title, columns, rows)


def _matrix(
    entries: Sequence[MatrixEntry],
    ids: Sequence[str],
    names: Sequence[str],
    columns: Sequence[FloatArray],
    params: CorrelationParams,
) -> CorrelationMatrix:
    """The matrix of :func:`_matrix_table` for its heat map."""
    k, spearman = len(ids), params.method == "spearman"
    r = np.eye(k)
    counts = [int(np.count_nonzero(~np.isnan(c))) for c in columns]
    n = np.diag([entries[0].stats.n] * k if params.listwise else counts)
    for e in entries:
        found = _r(e.stats, spearman) if _ran(e.stats, spearman) else math.nan
        r[e.i, e.j] = r[e.j, e.i] = found
        n[e.i, e.j] = n[e.j, e.i] = e.stats.n
    return CorrelationMatrix(
        tuple(ids),
        tuple(names),
        tuple(r.ravel().tolist()),
        tuple(n.ravel().tolist()),
        _symbol(spearman),
    )


def _pairs_table(
    entries: Sequence[MatrixEntry], names: Sequence[str], spearman: bool
) -> ResultTable:
    """Every pair with its n, r, CI and P value."""
    symbol = _symbol(spearman)
    columns = [
        ResultColumn("Variable", Kind.TEXT),
        ResultColumn("Variable", Kind.TEXT),
        ResultColumn("n", Kind.INTEGER),
        ResultColumn(symbol),
        ResultColumn("Lower 95% CI"),
        ResultColumn("Upper 95% CI"),
    ]
    if not spearman:
        columns.append(ResultColumn("R²"))
    columns.append(ResultColumn("P value", Kind.P_VALUE))
    if spearman:
        columns.append(ResultColumn("P value method", Kind.TEXT))
    rows: list[tuple[Cell, ...]] = []
    for e in entries:
        s = e.stats
        m = s.spearman if spearman else s.pearson
        row: list[Cell] = [names[e.i], names[e.j], s.n, m.r, m.ci_lower, m.ci_upper]
        if not spearman:
            row.append(s.pearson.r2)
        row.append(m.p_value)
        if spearman:
            row.append(_p_method_text(s) if m.ran else None)
        rows.append(tuple(row))
    return ResultTable("Every pair", tuple(columns), tuple(rows))


def _pair_name(e: MatrixEntry, names: Sequence[str]) -> str:
    return f"{names[e.i]} and {names[e.j]}"


def _reason(e: MatrixEntry, names: Sequence[str], spearman: bool) -> str | None:
    m = e.stats.spearman if spearman else e.stats.pearson
    if m.status is Status.TOO_FEW:
        pairs = "pair" if e.stats.n == 1 else "pairs"
        return (
            f"{_pair_name(e, names)}: correlation needs at least {MIN_PAIRS} pairs (rows with "
            f"a value in both); there {'is' if e.stats.n == 1 else 'are'} {e.stats.n} {pairs}."
        )
    if m.status is Status.CONSTANT:
        return (
            f"{_pair_name(e, names)}: the values of one of them are all the same on the rows "
            "they share, so there is no correlation coefficient."
        )
    if m.status is Status.INFINITE:
        return (
            f"{_pair_name(e, names)}: one of them has an infinite value, so Pearson r cannot "
            "be computed. Exclude that value, or choose Spearman, which uses ranks."
        )
    return None


def _warnings(entries: Sequence[MatrixEntry], names: Sequence[str], spearman: bool) -> list[str]:
    return [w for e in entries if (w := _reason(e, names, spearman)) is not None]


def _none_ran(entries: Sequence[MatrixEntry], names: Sequence[str], spearman: bool) -> str:
    reasons = _warnings(entries, names, spearman)
    return " ".join(["No correlation could be computed.", *reasons])


def _notes(entries: Sequence[MatrixEntry], spearman: bool, listwise: bool, k: int) -> list[str]:
    notes: list[str] = []
    ran = [e.stats for e in entries if _ran(e.stats, spearman)]
    if spearman:
        methods = {s.spearman.p_method for s in ran}
        if methods == {PMethod.EXACT}:
            notes.append(f"The P value is exact ({EXACT_MAX_N} pairs or fewer, no ties).")
        elif PMethod.EXACT not in methods:
            notes.append(
                "The P value is approximate: from an Edgeworth series without ties (AS 89), "
                "otherwise from the t distribution."
            )
        else:
            notes.append(
                f"P values are exact for {EXACT_MAX_N} pairs or fewer without ties, otherwise "
                "approximate."
            )
        if any(s.n < SPEARMAN_CI_MIN_N for s in ran):
            notes.append(
                f"The 95% confidence interval of rs is given from {SPEARMAN_CI_MIN_N} pairs; "
                "with fewer the approximation it uses is not reliable."
            )
    if k > 2:
        notes.append("P values are not adjusted for multiple comparisons.")
        if listwise:
            notes.append("Rows with a missing value in any ticked column were left out.")
    return notes


register(Correlation())
