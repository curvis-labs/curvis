"""Graphs as dependency-graph nodes: they get plot data, redraw when their data or fits
change, and still draw when a fit they show fails."""

import dataclasses
import math
import threading
import time
from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import LinearParams
from curvis.charts.builder import default_spec
from curvis.charts.data import ChartData
from curvis.charts.spec import ChartFamily
from curvis.compute import Scheduler
from curvis.compute.analysis_engine import AnalysisEngine
from curvis.compute.calc_engine import CalcEngine
from curvis.compute.graph_engine import GraphEngine, graph_reads
from curvis.core import (
    AddTable,
    Document,
    GroupColumns,
    RemoveColumn,
    SetCellValue,
    SetExcluded,
    add_analysis,
    add_graph,
    remove_graph,
)
from curvis.data import Column, Table

NAN = math.nan


class Lab:
    def __init__(self, scheduler: Scheduler) -> None:
        self.doc = Document()
        self.doc.execute(
            AddTable(
                Table(
                    "T",
                    [
                        Column.new("x", "X", [1, 2, 3, 4], id="x"),
                        Column.new("a1", "Y", [1, 2, 3, 4], id="a1"),
                        Column.new("a2", "Y", [3, 4, NAN, 6], id="a2"),
                        Column.new("b", "Y", [10, 20, 30, 41], id="b"),
                    ],
                    id="T",
                )
            )
        )
        self.doc.execute(GroupColumns("T", ["a1", "a2"], "A", group_id="gA"))
        self.scheduler = scheduler
        self.calc = CalcEngine(self.doc, scheduler)
        self.analyses = AnalysisEngine(self.doc, self.calc)
        self.engine = GraphEngine(self.doc, self.calc, self.analyses)
        self.states: list[str] = []
        self.engine.state_changed.connect(self.states.append)
        self.changes = 0
        self.engine.graphs_changed.connect(self._count)

    def _count(self) -> None:
        self.changes += 1

    @property
    def table(self) -> Table:
        return self.doc.tables[0]

    def plot(self, family: ChartFamily = ChartFamily.XY) -> str:
        spec = default_spec(self.table, family, self.doc.analyses)
        self.doc.execute(add_graph(self.doc, spec))
        self.settle()
        return spec.id

    def data(self, graph_id: str) -> ChartData:
        assert graph_id not in self.engine.errors, self.engine.errors[graph_id]
        return self.engine.data[graph_id]

    def settle(self, timeout: float = 10) -> None:
        deadline = time.monotonic() + timeout
        while True:
            self.scheduler.wait_idle(50)
            if not (self.calc.busy or self.scheduler.busy):
                # A graph whose fit failed is redrawn from a zero-delay timer.
                from PySide6.QtCore import QCoreApplication

                QCoreApplication.processEvents()
                if not (self.calc.busy or self.scheduler.busy):
                    break
            assert time.monotonic() < deadline, "recompute did not settle"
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
    harness.analyses.close()
    harness.calc.close()


def test_a_new_graph_gets_plot_data(lab: Lab) -> None:
    graph = lab.plot()
    data = lab.data(graph)
    assert [s.name for s in data.xy] == ["A", "b"]
    np.testing.assert_array_equal(data.xy[0].y, [2, 3, 3, 5])
    assert lab.changes == 1


def test_it_redraws_when_its_data_changes(lab: Lab) -> None:
    graph = lab.plot()
    lab.states.clear()
    lab.doc.execute(SetCellValue("T", "a2", 2, 5))
    assert lab.engine.is_stale(graph) and graph in lab.states
    lab.settle()
    np.testing.assert_array_equal(lab.data(graph).xy[0].y, [2, 3, 4, 5])


def test_reads(lab: Lab) -> None:
    spec = default_spec(lab.table, ChartFamily.XY)
    assert graph_reads(lab.table, spec) == ["T", "a1", "a2", "b", "x"]
    bar = default_spec(lab.table, ChartFamily.BAR)
    assert "x" not in graph_reads(lab.table, bar)


def test_it_redraws_after_its_fit(lab: Lab) -> None:
    fit = Analysis("linear_regression", "T", ("b",), LinearParams())
    lab.doc.execute(add_analysis(lab.doc, fit))
    lab.settle()
    graph = lab.plot()
    (curve,) = lab.data(graph).curves
    assert curve.py[-1] == pytest.approx(lab.analyses.results[fit.id].curves[0].y[-1])
    lab.doc.execute(SetCellValue("T", "b", 3, 100))
    lab.settle()
    (moved,) = lab.data(graph).curves
    assert moved.py[-1] > curve.py[-1] + 10


def test_it_still_draws_when_its_fit_fails(lab: Lab) -> None:
    fit = Analysis("linear_regression", "T", ("b",), LinearParams())
    lab.doc.execute(add_analysis(lab.doc, fit))
    lab.settle()
    graph = lab.plot()
    lab.doc.execute(RemoveColumn("T", "b"))
    lab.settle()
    assert fit.id in lab.analyses.errors
    data = lab.data(graph)
    assert [s.name for s in data.xy] == ["A"] and data.curves == ()
    assert "1 series is no longer in the table." in data.notes


def test_removed_graphs_are_forgotten(lab: Lab) -> None:
    graph = lab.plot(ChartFamily.BAR)
    assert lab.data(graph).categories
    lab.doc.execute(remove_graph(lab.doc, graph))
    lab.settle()
    assert graph not in lab.engine.data and not lab.engine.owns(graph)
    lab.doc.undo()
    lab.settle()
    assert lab.data(graph).categories


def test_excluded_values_are_not_drawn(lab: Lab) -> None:
    graph = lab.plot()
    lab.doc.execute(SetExcluded("T", {"a1": [0], "b": [3]}))
    lab.settle()
    data = lab.data(graph)
    np.testing.assert_array_equal(data.xy[0].y, [3, 3, 3, 5])
    np.testing.assert_array_equal(data.xy[1].y, [10, 20, 30])  # the point is left out
    lab.doc.undo()
    lab.settle()
    np.testing.assert_array_equal(lab.data(graph).xy[0].y, [2, 3, 3, 5])


def test_an_annotation_gets_a_confidence_limit_that_comes_later(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The limits of a fit can come after its curve; a text that shows one is drawn again."""
    from curvis.analysis import base
    from curvis.analysis.anchored import AnchoredValue, find, ref_at, sections
    from curvis.charts.spec import VALUE_MARK, Annotation, AnnotationKind
    from curvis.compute import analysis_engine

    columns = [
        Column.new("x", "X", range(8), id="fx"),
        Column.new("p", "Y", [100.0, 71, 52, 35, 24, 18, 12, 11], id="p"),
    ]
    lab.doc.execute(AddTable(Table("F", columns, id="F")))
    analysis = Analysis("exp_decay", "F", ("p",), base.get("exp_decay").default_params())
    lab.doc.execute(add_analysis(lab.doc, analysis))
    lab.settle()
    result, names = lab.analyses.results[analysis.id], lab.doc.names_in(analysis.id)
    assert names is not None
    limits = next(sections(result))
    row = next(i for i, labels in enumerate(limits.rows) if "95% CI" in labels[0])
    ref = ref_at(analysis.id, result, names, 0, row, limits.first)
    assert ref is not None
    text = Annotation(AnnotationKind.TEXT, 0, 0, text=VALUE_MARK, inserted=(AnchoredValue(ref),))
    spec = default_spec(lab.table, ChartFamily.XY)  # a graph of another table
    spec = dataclasses.replace(spec, annotations=(text,))
    lab.doc.execute(add_graph(lab.doc, spec))
    lab.settle()
    before = lab.data(spec.id).anchored
    assert before is not None and before.values[ref] == find(ref, result, names)
    monkeypatch.setattr(analysis_engine, "FIRST_RESULT_S", 0.0)
    lab.doc.execute(SetCellValue("F", "p", 1, 75.0))
    lab.settle()
    now = lab.data(spec.id).anchored
    assert now is not None
    assert now.values[ref] == find(ref, lab.analyses.results[analysis.id], names)
    assert now.values[ref] not in (None, before.values[ref])


def test_a_graph_has_the_new_curve_while_the_intervals_are_calculated(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curvis.analysis import base
    from curvis.compute import analysis_engine

    monkeypatch.setattr(analysis_engine, "FIRST_RESULT_S", 0.0)
    columns = [
        Column.new("x", "X", range(8), id="fx"),
        Column.new("p", "Y", [100.0, 71, 52, 35, 24, 18, 12, 11], id="p"),
    ]
    lab.doc.execute(AddTable(Table("F", columns, id="F")))
    analysis = Analysis("exp_decay", "F", ("p",), base.get("exp_decay").default_params())
    lab.doc.execute(add_analysis(lab.doc, analysis))
    lab.settle()
    spec = default_spec(lab.doc.table("F"), ChartFamily.XY, lab.doc.analyses)
    lab.doc.execute(add_graph(lab.doc, spec))
    lab.settle()
    before = repr(lab.data(spec.id))
    fits: list[bool] = []

    def drawn(node: str) -> None:
        if node == spec.id and not lab.engine.is_stale(node):
            fits.append(lab.analyses.is_stale(analysis.id))

    lab.engine.state_changed.connect(drawn)
    # The job that completes the result waits, so that the order does not depend on speed.
    in_two_steps = lab.analyses._in_two_steps
    gate = threading.Event()

    def held(*args: Any) -> Any:
        node_job = in_two_steps(*args)

        def then(first: Any) -> Any:
            more = node_job.then(first)
            return more and dataclasses.replace(more, job=lambda: (gate.wait(10), more.job())[1])

        return dataclasses.replace(node_job, then=then)

    monkeypatch.setattr(lab.analyses, "_in_two_steps", held)
    lab.doc.execute(SetCellValue("F", "p", 2, 40.0))
    deadline = time.monotonic() + 10
    while not fits and time.monotonic() < deadline:
        lab.scheduler.wait_idle(20)
    gate.set()
    assert fits == [True]
    assert repr(lab.data(spec.id)) != before
    lab.settle()
    assert fits == [True]  # drawn once
