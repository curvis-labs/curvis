"""The project of one graph for a document: all it needs, and nothing else."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
from pytestqt.qtbot import QtBot

from curvis.analysis.anchored import AnchoredValue, ValueRef
from curvis.charts.builder import default_spec, with_fit
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import VALUE_MARK, Anchor, Annotation, AnnotationKind, ChartFamily
from curvis.compute import Scheduler
from curvis.compute.calc_engine import CalcEngine
from curvis.core import (
    CalculatedColumn,
    Calculation,
    Document,
    ProjectConstant,
    add_analysis,
    add_graph,
)
from curvis.core.figure_project import figure_document
from curvis.data import Column, ColumnRole, Table
from curvis.data.pairing import Pairing
from curvis.io.project import CorruptProjectError, NewerVersionError
from curvis.ole.figure import cannot_open, project_bytes, read_project
from tests.unit.charts_tables import column_table, linear_fit, replicate_table
from tests.unit.test_layout_export import plain


@pytest.fixture
def reads(qtbot: QtBot) -> Iterator[Callable[[Document], Callable[[str], tuple[str, ...]]]]:
    scheduler = Scheduler(debounce_ms=5)
    engines: list[CalcEngine] = []

    def of(document: Document) -> Callable[[str], tuple[str, ...]]:
        engines.append(CalcEngine(document, scheduler, lambda: [GLOBAL]))
        return engines[-1].graph.reads

    yield of
    for engine in engines:
        engine.close()
    scheduler.shutdown()


GLOBAL = ProjectConstant("k_global", 3.0)


def _project() -> Document:
    """Two tables with a graph and a fit each; the first has a calculated column too."""
    first, other = replicate_table(), column_table()
    source = first.columns[1]
    values = np.full(len(source), np.nan)
    first.columns.append(Column("Scaled", ColumnRole.Y, values))
    document = Document(
        name="Secret study",
        tables=[first, other],
        constants=[ProjectConstant("k", 2.0), ProjectConstant("unused", 9.0)],
    )
    document.calculations = [
        Calculation(
            first.id,
            "{A} * k * k_global",
            Pairing(a_columns=(source.id,)),
            columns=(CalculatedColumn(first.columns[-1].id, source.id),),
        )
    ]
    fit, unused = linear_fit(first), linear_fit(first)
    document.execute(add_analysis(document, fit))
    document.execute(add_analysis(document, unused))
    document.execute(add_graph(document, with_fit(default_spec(first, ChartFamily.XY), fit)))
    document.execute(add_graph(document, default_spec(first, ChartFamily.XY)))
    document.execute(add_graph(document, default_spec(other, ChartFamily.BAR)))
    return document


def _names(tables: list[Table]) -> list[str]:
    return [t.name for t in tables]


def test_it_holds_what_the_graph_needs_and_nothing_else(reads: Callable) -> None:  # type: ignore[type-arg]
    document = _project()
    graph = document.graphs[0]
    figure = figure_document(document, graph.id, reads(document), [GLOBAL])
    assert _names(figure.tables) == _names(document.tables[:1])
    assert [g.id for g in figure.graphs] == [graph.id]
    assert [a.id for a in figure.analyses] == [document.analyses[0].id]
    assert figure.calculations == document.calculations
    assert {c.name: c.value for c in figure.constants} == {"k": 2.0, "k_global": 3.0}
    assert len(figure.change_log) == 0
    data = project_bytes(figure)
    stored = read_project(data)
    assert stored.graphs == figure.graphs and stored.analyses == figure.analyses
    np.testing.assert_array_equal(
        stored.tables[0].columns[1].values, document.tables[0].columns[1].values
    )
    assert document.name not in stored.name


def test_a_graph_without_analyses(reads: Callable) -> None:  # type: ignore[type-arg]
    document = _project()
    figure = figure_document(document, document.graphs[2].id, reads(document))
    assert _names(figure.tables) == _names(document.tables[1:])
    assert not figure.analyses and not figure.calculations and not figure.constants


def test_the_graph_keeps_the_name_it_had(reads: Callable) -> None:  # type: ignore[type-arg]
    from curvis.core.graph_commands import graph_names

    document = _project()
    second = document.graphs[1]
    figure = figure_document(document, second.id, reads(document))
    assert figure.graphs[0].name == graph_names(document, second.table_id)[second.id]
    assert figure.name == figure.graphs[0].name


def test_a_layout_has_its_graphs_and_images_and_nothing_else(reads: Callable) -> None:  # type: ignore[type-arg]
    document = _project()
    first, second, third = document.graphs
    shown, other = plain("Gel", (9, 9, 9)), plain("Unused", (1, 1, 1))
    document.images = [shown, other]
    slope = AnchoredValue(ValueRef(document.analyses[1].id, None, ("Slope",)))
    note = Annotation(
        AnnotationKind.TEXT, anchor=Anchor.PAGE, x=0.1, y=0.9, text=VALUE_MARK, inserted=(slope,)
    )
    layout = LayoutSpec(
        "Figure 1",
        panels=(
            Panel(third.id, 0, 0, 60, 40),
            Panel(first.id, 60, 0, 60, 40),
            Panel("", 0, 40, 60, 40, image_id=shown.id),
        ),
        annotations=(note,),
    )
    document.layouts = [layout, LayoutSpec("Figure 2")]
    figure = figure_document(document, layout.id, reads(document), [GLOBAL])
    assert figure.name == "Figure 1" and figure.layouts == [layout]
    assert [g.id for g in figure.graphs] == [first.id, third.id]
    assert second.id not in {g.id for g in figure.graphs}
    assert _names(figure.tables) == _names(document.tables)
    assert figure.images == [shown]
    # The fit of the first graph, and the one whose value the text shows.
    assert [a.id for a in figure.analyses] == [a.id for a in document.analyses]
    stored = read_project(project_bytes(figure))
    assert stored.layouts == [layout] and [i.id for i in stored.images] == [shown.id]


def test_why_a_figure_cannot_be_opened() -> None:
    assert "newer version" in cannot_open(NewerVersionError(Path("figure.cvp"), 999))
    assert "damaged" in cannot_open(CorruptProjectError("figure.cvp"))
