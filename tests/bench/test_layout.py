"""Benchmarks for layouts. Target: a layout is up to date < 50 ms after a data edit, as a
graph is (CLAUDE.md, test_graph.py).

Each round edits one cell, then waits until every graph that shows it has been computed
again, drawn at the size of its panel and painted on the page. The debounce is 0.

- **Four tables** with a graph each: an edit draws one panel again.
- **One table** with four graphs: an edit draws all four, one after another. The first is on
  screen as soon as a single graph would be.
- **Zoom**: one step of the zoom near 400% on a high-resolution screen. Target < 16 ms, so
  that the page follows the slider at 60 fps.
"""

import subprocess
import sys
from collections.abc import Iterator
from itertools import count
from time import perf_counter
from typing import Any

import pytest
from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication

from curvis.charts.builder import default_spec, with_variant
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import ChartFamily, ChartVariant
from curvis.compute import Scheduler
from curvis.compute.calc_engine import CalcEngine
from curvis.compute.graph_engine import GraphEngine
from curvis.core import AddTable, Document, SetCellValue, add_graph, add_layout
from curvis.ui.layout_page import LayoutPage
from tests.bench.test_graph import REDRAW_TARGET_S, ROWS, big_table

GIVE_UP_S = 10.0
ZOOM_TARGET_S = 0.016
PLACES = ((0, 0), (92, 0), (0, 61), (92, 61))
KINDS = (
    (ChartFamily.XY, ChartVariant.SCATTER),
    (ChartFamily.BAR, ChartVariant.BAR),
    (ChartFamily.XY, ChartVariant.LINE),
    (ChartFamily.BAR, ChartVariant.BOX),
)


@pytest.fixture(scope="module")
def scheduler(qapp: QApplication) -> Iterator[Scheduler]:
    s = Scheduler(debounce_ms=0, max_threads=1, max_processes=1)
    yield s
    s.shutdown()


class LayoutBench:
    def __init__(self, scheduler: Scheduler, tables: int) -> None:
        self.doc = Document()
        self.tables = [named_table(i) for i in range(tables)]
        for table in self.tables:
            self.doc.execute(AddTable(table))
        self.calc = CalcEngine(self.doc, scheduler)
        self.engine = GraphEngine(self.doc, self.calc, None)
        panels = []
        for i, (family, variant) in enumerate(KINDS):
            table = self.tables[i % tables]
            spec = with_variant(default_spec(table, family), variant, table)
            self.doc.execute(add_graph(self.doc, spec))
            panels.append(Panel(spec.id, *PLACES[i], 88, 58))
        layout = LayoutSpec("Figure 1", panels=tuple(panels))
        self.doc.execute(add_layout(self.doc, layout))
        self.page = LayoutPage(self.doc, self.engine, lambda command: False)
        self.page.resize(1100, 640)
        self.page.show()
        self.page.show_layout(layout.id)
        self.view = self.page.view
        self._values = count()
        self.wait(self.view.redrawn + 4)
        self.page.panel.hide()  # its pictures are drawn later, when nothing changes

    def wait(self, redrawn: int) -> None:
        """Until ``redrawn`` graphs were drawn in all, and are painted on the page."""
        events = QEventLoop.ProcessEventsFlag.AllEvents
        end = perf_counter() + GIVE_UP_S
        while self.view.redrawn < redrawn:
            QApplication.processEvents(events, 5)
            assert perf_counter() < end, "the page was not drawn"
        # The repaint that the last graph asked for; not the check of its layout after it.
        QApplication.sendPostedEvents()

    def settle(self) -> None:
        """Let the graphs that are left be drawn (not timed)."""
        end = perf_counter() + 0.15
        while perf_counter() < end or not self.view.is_drawn:
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 5)

    def edit_and_redraw(self, graphs: int) -> None:
        table = self.tables[0]
        value = 50.0 + next(self._values) % 7
        before = self.view.redrawn
        self.doc.execute(SetCellValue(table.id, table.columns[1].id, ROWS // 2, value))
        self.wait(before + graphs)

    def close(self) -> None:
        self.page.close_page()
        self.page.close()
        self.engine.close()
        self.calc.close()


def named_table(i: int) -> Any:
    table = big_table()
    table.name = f"Big {i}"
    return table


def run_redraw(
    benchmark: Any, scheduler: Scheduler, tables: int, graphs: int, target: float | None
) -> None:
    bench = LayoutBench(scheduler, tables)
    try:
        benchmark.pedantic(
            bench.edit_and_redraw,
            setup=lambda: (bench.settle(), ((graphs,), {}))[1],
            rounds=20,
            warmup_rounds=2,
        )
        bench.settle()
        before = bench.view.redrawn
        bench.edit_and_redraw(1)
        bench.settle()
        assert bench.view.redrawn - before == 4 // tables  # each graph once
        assert target is None or benchmark.stats.stats.min < target
    finally:
        bench.close()


def test_layout_four_tables_redraw_after_data_edit(benchmark: Any, scheduler: Scheduler) -> None:
    """Four graphs of four tables: the edited one is on the page again."""
    run_redraw(benchmark, scheduler, 4, 1, REDRAW_TARGET_S)


def test_layout_one_table_first_graph_after_data_edit(benchmark: Any, scheduler: Scheduler) -> None:
    """Four graphs of one table: the first of them is on the page again."""
    run_redraw(benchmark, scheduler, 1, 1, REDRAW_TARGET_S)


def test_layout_one_table_all_graphs_after_data_edit(benchmark: Any, scheduler: Scheduler) -> None:
    """Four graphs of one table: all are on the page again. Recorded without the target,
    which is for one graph: they are drawn one after another."""
    run_redraw(benchmark, scheduler, 1, 4, None)


def test_layout_zoom_step(benchmark: Any) -> None:
    """The page is stretched to the next zoom."""
    with subprocess.Popen(
        [sys.executable, "-m", "tests.bench.zoom_steps"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        assert process.stdin is not None and process.stdout is not None
        steps, answers = process.stdin, process.stdout
        assert answers.readline() == "ready\n"

        def step() -> None:
            steps.write("\n")
            steps.flush()
            assert answers.readline() == "done\n"

        benchmark.pedantic(step, rounds=60, warmup_rounds=4)
        steps.close()
    assert benchmark.stats.stats.median < ZOOM_TARGET_S
