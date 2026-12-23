"""Analyses as dependency-graph nodes: they run, rerun when their data changes, wait for
the calculated columns they read, and report why they cannot run."""

import math
import time
from collections.abc import Iterator

import pytest
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.descriptive import DescriptiveParams
from curvis.analysis.result import Result
from curvis.compute import Scheduler
from curvis.compute.analysis_engine import AnalysisEngine
from curvis.compute.calc_engine import CalcEngine
from curvis.core import (
    AddTable,
    BulkRename,
    Calculation,
    Document,
    GroupColumns,
    RemoveColumn,
    RenameColumn,
    SetCellValue,
    SetExcluded,
    add_analysis,
    add_calculation,
    edit_analysis,
    remove_analysis,
)
from curvis.data import Column, Pairing, Table

NAN = math.nan


class Lab:
    def __init__(self, scheduler: Scheduler) -> None:
        self.doc = Document()
        self.doc.execute(
            AddTable(
                Table(
                    "T",
                    [
                        Column.new("x", "X", [1, 2, 3], id="x"),
                        Column.new("a1", "Y", [1, 2, 3], id="a1"),
                        Column.new("a2", "Y", [3, 4, NAN], id="a2"),
                        Column.new("b", "Y", [10, 20, 30], id="b"),
                    ],
                    id="T",
                )
            )
        )
        self.doc.execute(GroupColumns("T", ["a1", "a2"], "A", group_id="gA"))
        self.scheduler = scheduler
        self.calc = CalcEngine(self.doc, scheduler)
        self.engine = AnalysisEngine(self.doc, self.calc)
        self.states: list[str] = []
        self.engine.state_changed.connect(self.states.append)
        self.changes = 0
        self.engine.analyses_changed.connect(self._count)

    def _count(self) -> None:
        self.changes += 1

    def add(self, inputs: tuple[str, ...] = ("gA",), **params: bool) -> Analysis:
        analysis = Analysis("descriptive_statistics", "T", inputs, DescriptiveParams(**params))
        self.doc.execute(add_analysis(self.doc, analysis))
        self.settle()
        return analysis

    def result(self, analysis: Analysis) -> Result:
        assert analysis.id not in self.engine.errors, self.engine.errors[analysis.id]
        return self.engine.results[analysis.id]

    def means(self, analysis: Analysis, table: int = 0) -> list[float]:
        return [row[2] for row in self.result(analysis).tables[table].rows]  # type: ignore[misc]

    def settle(self, timeout: float = 10) -> None:
        deadline = time.monotonic() + timeout
        while self.calc.busy or self.scheduler.busy:
            assert time.monotonic() < deadline, "recompute did not settle"
            self.scheduler.wait_idle(50)
        self.scheduler.wait_idle()


@pytest.fixture
def scheduler(qtbot: QtBot) -> Iterator[Scheduler]:
    s = Scheduler(debounce_ms=20, max_processes=1)
    yield s
    s.shutdown()


@pytest.fixture
def lab(scheduler: Scheduler) -> Iterator[Lab]:
    harness = Lab(scheduler)
    yield harness
    harness.engine.close()
    harness.calc.close()


def test_a_new_analysis_runs(lab: Lab) -> None:
    analysis = lab.add()
    assert lab.means(analysis) == [2, 3, 3]
    assert lab.result(analysis).method == "Descriptive statistics"
    assert lab.changes == 1


def test_it_reruns_when_its_data_changes_and_shows_stale_meanwhile(lab: Lab) -> None:
    analysis = lab.add()
    lab.states.clear()
    lab.doc.execute(SetCellValue("T", "a1", 0, 5))
    assert lab.engine.is_stale(analysis.id)
    assert analysis.id in lab.engine.results  # the old result stays visible
    lab.settle()
    assert not lab.engine.is_stale(analysis.id)
    assert lab.means(analysis) == [4, 3, 3]
    assert lab.states.count(analysis.id) >= 2  # stale, then the new result
    lab.doc.undo()
    lab.settle()
    assert lab.means(analysis) == [2, 3, 3]


def test_it_does_not_rerun_for_columns_it_does_not_read(lab: Lab) -> None:
    analysis = lab.add()
    lab.states.clear()
    lab.doc.execute(SetCellValue("T", "b", 0, 99))
    assert not lab.engine.is_stale(analysis.id)
    lab.settle()
    assert analysis.id not in lab.states


def test_a_renamed_series_column_reruns_it(lab: Lab) -> None:
    analysis = lab.add(("b",))
    assert lab.result(analysis).tables[0].title == "b"
    lab.doc.execute(RenameColumn("T", "b", "Drug"))
    lab.settle()
    assert lab.result(analysis).tables[0].title == "Drug"


def test_a_renamed_group_reruns_it(lab: Lab) -> None:
    analysis = lab.add()
    before = str(lab.result(analysis))
    assert "New name" not in before
    lab.doc.execute(BulkRename("T", groups={"gA": "New name"}))
    lab.settle()
    assert "New name" in str(lab.result(analysis))


def test_a_series_that_was_regrouped_says_what_to_do(lab: Lab) -> None:
    analysis = lab.add()
    lab.doc.execute(GroupColumns("T", ["a1", "a2", "b"], "A", group_id="gA2"))
    lab.settle()
    # The group gA is gone (its columns moved to gA2): the analysis says what to do.
    assert "Click Edit…" in lab.engine.errors[analysis.id]
    assert analysis.id not in lab.engine.results


def test_it_waits_for_a_calculated_column_it_reads(lab: Lab) -> None:
    lab.doc.execute(add_calculation(lab.doc, Calculation("T", "{A} * 10", Pairing(("b",)))))
    lab.settle()
    calc_column = lab.doc.calculations[0].columns[0].column_id
    analysis = lab.add((calc_column,))
    # A single column is summarised down the column: one mean of 100, 200 and 300.
    assert lab.means(analysis) == [200]
    lab.doc.execute(SetCellValue("T", "b", 0, 1))
    lab.settle()
    assert lab.means(analysis) == [170]


def test_editing_parameters_reruns_it(lab: Lab) -> None:
    analysis = lab.add()
    assert len(lab.result(analysis).tables[0].columns) == 14
    edited = Analysis(
        analysis.type,
        "T",
        ("gA", "b"),
        DescriptiveParams(confidence_interval=False),
        id=analysis.id,
    )
    lab.doc.execute(edit_analysis(lab.doc, edited))
    lab.settle()
    result = lab.result(analysis)
    assert len(result.tables) == 2
    assert len(result.tables[0].columns) == 12
    lab.doc.undo()
    lab.settle()
    assert len(lab.result(analysis).tables) == 1


def test_a_deleted_column_gives_an_error_that_says_what_to_do(lab: Lab) -> None:
    analysis = lab.add(("b",))
    lab.doc.execute(RemoveColumn("T", "b"))
    lab.settle()
    assert "Click Edit…" in lab.engine.errors[analysis.id]
    lab.doc.undo()
    lab.settle()
    assert lab.means(analysis) == [20]  # the mean of 10, 20 and 30


def test_removing_an_analysis_forgets_it(lab: Lab) -> None:
    analysis = lab.add()
    lab.doc.execute(remove_analysis(lab.doc, analysis.id))
    lab.settle()
    assert analysis.id not in lab.engine.results
    assert analysis.id not in lab.calc.graph
    lab.doc.undo()
    lab.settle()
    assert lab.means(analysis) == [2, 3, 3]


def test_analyses_of_an_opened_document_run_at_once(scheduler: Scheduler) -> None:
    first = Lab(scheduler)
    analysis = first.add()
    first.engine.close()
    first.calc.close()
    calc = CalcEngine(first.doc, scheduler)
    engine = AnalysisEngine(first.doc, calc)
    first.calc, first.engine = calc, engine
    first.settle()
    assert first.means(analysis) == [2, 3, 3]
    engine.close()
    calc.close()


def test_excluded_values_are_left_out_and_counted(lab: Lab) -> None:
    analysis = lab.add()
    lab.doc.execute(SetExcluded("T", {"a1": [0], "b": [0]}))
    lab.settle()
    assert lab.means(analysis) == [3, 3, 3]
    assert lab.result(analysis).notes[0] == "1 excluded value was left out."
    lab.doc.undo()
    lab.settle()
    assert lab.means(analysis) == [2, 3, 3]
    assert "excluded" not in " ".join(lab.result(analysis).notes)


def test_a_user_fit_uses_project_constants_and_reruns_when_one_changes(lab: Lab) -> None:
    from curvis.analysis.fit.user import ParameterSetting, UserEquation, equation_to_text
    from curvis.analysis.fit.user_analysis import UserFitParams
    from curvis.core import AddConstant, EditConstant
    from curvis.core.constants import ProjectConstant

    def a_value() -> float:
        table = lab.result(analysis).tables[0]
        row = next(r for r in table.rows if r[0] == "a")
        value = row[1]
        assert isinstance(value, float)
        return value

    constant = ProjectConstant("Offset", 5.0)
    lab.doc.execute(AddConstant(constant))
    equation = UserEquation("Line", "Y = a*X + Offset", (ParameterSetting("a", value=1.0),))
    params = UserFitParams(equation=equation_to_text(equation))
    analysis = Analysis("user_fit", "T", ("b",), params)
    lab.doc.execute(add_analysis(lab.doc, analysis))
    lab.settle()
    # b = 10, 20, 30 at x = 1, 2, 3: a*x + 5 is fitted by least squares: a = 165/14.
    assert a_value() == pytest.approx((10 * 1 + 20 * 2 + 30 * 3 - 5 * 6) / 14)
    lab.doc.execute(EditConstant(constant.id, "Offset", 0.0))
    assert lab.engine.is_stale(analysis.id)
    lab.settle()
    assert a_value() == pytest.approx(10.0)


@pytest.mark.parametrize("type_id", ["exp_decay", "two_phase_decay"])  # a thread, a process
def test_an_edit_uses_the_intervals_of_the_other_series_again(lab: Lab, type_id: str) -> None:
    from curvis.analysis import base

    x = [0.0, 1, 2, 3, 5, 8, 12, 17, 23, 30]
    noise = [1.0, -2, 1.5, -1, 0.5, 1, -1.5, 0.5, -0.5, 1]

    def values(slow: float) -> list[float]:
        return [60 * 2.0**-t + 40 * 2.0 ** (-slow * t) + n for t, n in zip(x, noise, strict=True)]

    columns = [Column.new("x", "X", x, id="fx")]
    columns += [Column.new(n, "Y", values(k), id=n) for n, k in (("p", 0.1), ("q", 0.15))]
    lab.doc.execute(AddTable(Table("F", columns, id="F")))
    analysis = Analysis(type_id, "F", ("p", "q"), base.get(type_id).default_params())
    lab.doc.execute(add_analysis(lab.doc, analysis))
    lab.settle(60)
    before, first = lab.result(analysis), set(lab.engine._memories[analysis.id].known)
    assert len(first) == 2
    lab.doc.execute(SetCellValue("F", "q", 3, 50.0))
    lab.settle(60)
    second = set(lab.engine._memories[analysis.id].known)
    assert first < second and len(second) == 3  # only q's are new
    for old, new in zip(before.tables[0].rows, lab.result(analysis).tables[0].rows, strict=True):
        assert old[1] == new[1]
    lab.doc.undo()
    lab.settle(60)
    assert lab.result(analysis).tables == before.tables
    assert set(lab.engine._memories[analysis.id].known) == second
    lab.doc.undo()  # removes the analysis
    assert analysis.id not in lab.engine._memories


def test_values_and_curves_come_before_slow_intervals(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curvis.analysis import base
    from curvis.analysis.fit.options import PENDING_CELL
    from curvis.compute import analysis_engine

    monkeypatch.setattr(analysis_engine, "FIRST_RESULT_S", 0.0)
    shown: list[tuple[bool, bool]] = []

    def look(node: str) -> None:
        result = lab.engine.results.get(node)
        if result is not None:
            pending = any(PENDING_CELL in row for row in result.tables[0].rows)
            shown.append((pending, lab.engine.is_stale(node)))

    lab.engine.state_changed.connect(look)
    y = [100.0, 71, 52, 35, 24, 18, 12, 11]
    columns = [Column.new("x", "X", range(8), id="fx"), Column.new("p", "Y", y, id="p")]
    lab.doc.execute(AddTable(Table("F", columns, id="F")))
    analysis = Analysis("exp_decay", "F", ("p",), base.get("exp_decay").default_params())
    lab.doc.execute(add_analysis(lab.doc, analysis))
    lab.settle(60)
    assert shown == [(True, True), (False, False)]
    assert len(lab.engine._memories[analysis.id].known) == 1
