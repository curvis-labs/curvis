"""Excluding a value gives the same result as deleting it, for every analysis.

Each case runs an analysis as the app does (:func:`analysis_job`, the code the
scheduler runs) three times: on the table as it is, with one value excluded, and with
that value deleted. Excluded and deleted must give the same result, number for number,
except that the result with the excluded value says it left one out. The table as it is
must give a different result, so the excluded value was really left out. The R fixtures
already check each analysis with missing values, so this also ties excluded values to R.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import pytest

from curvis.analysis.base import Analysis, AnalysisError, excluded_note, get, load_builtin, types
from curvis.analysis.result import Result
from curvis.compute.analysis_engine import analysis_job
from curvis.data import Table
from curvis.samples import group_comparison
from tests.unit.charts_tables import sigmoid_table, survival_table, two_way_table

load_builtin()


@dataclass(frozen=True)
class Case:
    type_id: str
    table: Callable[[], Table]
    inputs: Callable[[Table], tuple[str, ...]]
    column: Callable[[Table], str]
    """The column (by id) whose value at :data:`ROW` is excluded."""
    note: str = ""


ROW = 1


def _groups(table: Table) -> tuple[str, ...]:
    return tuple(g.id for g in table.replicate_groups)


def _columns(n: int) -> Callable[[Table], tuple[str, ...]]:
    return lambda table: tuple(c.id for c in table.columns[:n])


def _first(table: Table) -> str:
    return table.columns[0].id


def _first_y(table: Table) -> str:
    return next(c.id for c in table.columns if c.group_id is not None)


def _x(table: Table) -> str:
    return table.columns[0].id


def _event(table: Table) -> str:
    return table.columns[1].id


def _groups_table() -> Table:
    return group_comparison().tables[0]


FITS = [t.id for t in types() if t.family.value == "fit" and t.id != "area_under_curve"]

CASES = [
    Case("descriptive_statistics", _groups_table, _columns(4), _first),
    Case("normality_tests", _groups_table, _columns(2), _first),
    Case("correlation", _groups_table, _columns(3), _first),
    Case("t_test", _groups_table, _columns(2), _first),
    Case("mann_whitney", _groups_table, _columns(2), _first),
    Case("wilcoxon_signed_rank", _groups_table, _columns(2), _first),
    Case("one_way_anova", _groups_table, _columns(4), _first),
    Case("kruskal_wallis", _groups_table, _columns(4), _first),
    Case("friedman", _groups_table, _columns(4), _first),
    Case("two_way_anova", two_way_table, _groups, _first),
    Case("area_under_curve", sigmoid_table, _groups, _first_y),
    Case("area_under_curve", sigmoid_table, _groups, _x, "an X value"),
    Case("kaplan_meier", survival_table, lambda t: (t.columns[1].id, t.columns[2].id), _event),
    Case("compare_survival", survival_table, lambda t: (t.columns[1].id, t.columns[2].id), _event),
    *(Case(type_id, sigmoid_table, _groups, _first_y) for type_id in FITS),
    Case("hill_4pl", sigmoid_table, _groups, _x, "an X value"),
]


def test_every_analysis_has_a_case() -> None:
    assert {c.type_id for c in CASES} == {t.id for t in types()}


def _run(table: Table, analysis: Analysis) -> Result | str:
    """The result, or the message of the error that stops the analysis."""
    try:
        result = analysis_job(table, analysis)()
    except AnalysisError as exc:
        return f"error: {exc}"
    assert isinstance(result, Result)
    return result


def _with_value(table: Table, column_id: str, *, excluded: bool, deleted: bool) -> Table:
    copy = Table(
        table.name,
        [replace(c) for c in table.columns],
        table.replicate_groups,
        table.category_groups,
        table.id,
        table.category_factor,
    )
    column = copy.column(column_id)
    if deleted:
        values = column.values.copy()
        values[ROW] = np.nan
        values.flags.writeable = False
        column.values = values
    if excluded:
        column.excluded = frozenset({ROW})
    return copy


@pytest.mark.parametrize(
    "case", CASES, ids=[f"{c.type_id}{'-' + c.note if c.note else ''}" for c in CASES]
)
def test_excluding_a_value_is_deleting_it(case: Case) -> None:
    table = case.table()
    kind = get(case.type_id)
    analysis = Analysis(case.type_id, table.id, case.inputs(table), kind.default_params())
    column_id = case.column(table)
    assert not np.isnan(table.column(column_id).values[ROW])

    as_is = _run(table, analysis)
    excluded = _run(_with_value(table, column_id, excluded=True, deleted=False), analysis)
    deleted = _run(_with_value(table, column_id, excluded=False, deleted=True), analysis)

    if isinstance(deleted, str):
        assert excluded == deleted
        return
    assert isinstance(excluded, Result), excluded
    assert excluded.notes[0] == excluded_note(1)
    assert repr(replace(excluded, notes=excluded.notes[1:])) == repr(deleted)
    assert repr(as_is) != repr(deleted), "the excluded value made no difference"


def test_excluded_empty_cells_are_not_counted() -> None:
    table = _groups_table()
    column = table.columns[0]
    values = column.values.copy()
    values[ROW] = np.nan
    values.flags.writeable = False
    column.values = values
    column.excluded = frozenset({0, ROW})
    analysis = Analysis("t_test", table.id, _columns(2)(table), get("t_test").default_params())
    result = _run(table, analysis)
    assert isinstance(result, Result)
    assert result.notes[0] == excluded_note(1)
