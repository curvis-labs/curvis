"""Two open projects can have the same ids: a file, and a copy made with Save as. Each gets
only its own results, whatever the other computes at the same moment."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pytest
from pytestqt.qtbot import QtBot

from curvis.compute import Scheduler
from curvis.compute.calc_engine import CalcEngine
from curvis.core import CalculatedColumn, Calculation, Document
from curvis.data import Column, ColumnRole, Table
from curvis.data.pairing import Pairing


@pytest.fixture
def scheduler(qtbot: QtBot) -> Iterator[Scheduler]:
    s = Scheduler(debounce_ms=20, max_processes=1)
    yield s
    s.shutdown()


def project(value: float) -> Document:
    source = Column("A", ColumnRole.Y, np.full(3, value), id="source")
    doubled = Column("B", ColumnRole.Y, np.full(3, np.nan), id="doubled")
    doc = Document(tables=[Table("Data 1", [source, doubled], id="table")])
    doc.calculations.append(
        Calculation(
            "table", "[A]*2", Pairing(("source",)), columns=(CalculatedColumn("doubled", "source"),)
        )
    )
    return doc


def test_each_project_gets_its_own_results(scheduler: Scheduler, qtbot: QtBot) -> None:
    docs = [project(1.0), project(10.0)]
    engines = [CalcEngine(doc, scheduler) for doc in docs]
    qtbot.waitUntil(lambda: not any(e.busy for e in engines) and not scheduler.busy)
    assert [d.tables[0].column("doubled").values.tolist() for d in docs] == [[2.0] * 3, [20.0] * 3]
    for engine in engines:
        engine.close()
