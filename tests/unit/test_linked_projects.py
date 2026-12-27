"""Graphs copied from other projects (SPEC.md, Layouts): a copy shows exactly what the
original shows, nothing here changes it, and an update brings what is new."""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pytestqt.qtbot import QtBot

from curvis.analysis.anchored import ValueRef
from curvis.analysis.base import Analysis, get
from curvis.analysis.fit.user import ParameterSetting, UserEquation, equation_to_text
from curvis.analysis.fit.user_analysis import UserFitParams
from curvis.charts.builder import default_spec
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import ChartFamily, ChartSpec, FitOverlay
from curvis.compute import Scheduler
from curvis.compute.analysis_engine import AnalysisEngine
from curvis.compute.calc_engine import CalcEngine
from curvis.compute.graph_engine import GraphEngine
from curvis.compute.source_project import SourceProject
from curvis.core import (
    CalculatedColumn,
    Calculation,
    CommandError,
    Document,
    ProjectConstant,
    RenameTable,
    SetCellValue,
    add_analysis,
    add_graph,
    add_layout,
    copy_graphs,
    edit_graph,
    remove_analysis,
    remove_copied_graph,
    remove_graph,
    update_graphs,
)
from curvis.data import Column, ColumnRole, Table
from curvis.data.pairing import Pairing
from curvis.io.project import load, save
from curvis.samples import SAMPLES, sample

LEGACY = Path(__file__).parents[1] / "data" / "projects" / "legacy" / "format-35.cvp"


@pytest.fixture
def scheduler(qtbot: QtBot) -> Iterator[Scheduler]:
    s = Scheduler(debounce_ms=5, max_processes=2)
    yield s
    s.shutdown()


class Here:
    """This project, computed as in a tab."""

    def __init__(self, scheduler: Scheduler, qtbot: QtBot, tmp_path: Path) -> None:
        self.scheduler, self.qtbot, self.folder = scheduler, qtbot, tmp_path
        self.doc = Document(tables=[Table.blank()])
        self.calc = CalcEngine(self.doc, scheduler)
        self.analyses = AnalysisEngine(self.doc, self.calc)
        self.graphs = GraphEngine(self.doc, self.calc, self.analyses)
        self.sources: list[SourceProject] = []

    def settle(self) -> None:
        self.qtbot.waitUntil(lambda: not self.calc.busy, timeout=60_000)
        self.qtbot.wait(20)
        self.qtbot.waitUntil(lambda: not self.calc.busy, timeout=60_000)

    def open(self, path: Path) -> SourceProject:
        source = SourceProject(path, self.scheduler)
        self.sources.append(source)
        self.qtbot.waitUntil(lambda: source.is_ready, timeout=60_000)
        return source

    def write(self, doc: Document, name: str = "Kinetics") -> Path:
        path = self.folder / f"{name}.cvp"
        save(doc, path)
        return path

    def copy(self, path: Path, *graph_ids: str) -> list[ChartSpec]:
        """Copy graphs (default: all) and return the copies."""
        source = self.open(path)
        assert source.document is not None
        before = {g.id for g in self.doc.graphs}
        plan = source.plan(self.doc, graph_ids or [g.id for g in source.document.graphs])
        self.doc.execute(copy_graphs(self.doc, plan))
        self.settle()
        return [g for g in self.doc.graphs if g.id not in before]

    def copy_more(self, path: Path, *graph_ids: str) -> list[ChartSpec]:
        """Copy graphs of a project that some were copied from before."""
        before = {g.id for g in self.doc.graphs}
        plan = self.open(path).plan(self.doc, graph_ids, self.doc.linked[0])
        self.doc.execute(copy_graphs(self.doc, plan))
        self.settle()
        return [g for g in self.doc.graphs if g.id not in before]

    def update(self, path: Path) -> Any:
        plan = self.open(path).plan(self.doc, project=self.doc.linked[0])
        if plan.changed:
            self.doc.execute(update_graphs(self.doc, plan))
            self.settle()
        return plan

    def close(self) -> None:
        for source in self.sources:
            source.close()
        self.graphs.close()
        self.analyses.close()
        self.calc.close()


@pytest.fixture
def here(scheduler: Scheduler, qtbot: QtBot, tmp_path: Path) -> Iterator[Here]:
    h = Here(scheduler, qtbot, tmp_path)
    yield h
    h.close()


def plain(value: Any, ids: dict[str, str]) -> Any:
    """``value`` as plain data that compares equal, with the ids of the original."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name), ids) for f in dataclasses.fields(value)}
    if isinstance(value, np.ndarray):
        return [plain(v, ids) for v in value.tolist()]
    if isinstance(value, dict):
        # Pairs: a key can be a link to a calculated value, which becomes a dict.
        return sorted(([plain(k, ids), plain(v, ids)] for k, v in value.items()), key=str)
    if isinstance(value, list | tuple):
        return [plain(v, ids) for v in value]
    if isinstance(value, frozenset | set):
        return sorted((plain(v, ids) for v in value), key=str)
    if isinstance(value, float) and math.isnan(value):
        return "nan"
    if isinstance(value, str):
        # The label of a calculated value has the ids of the names in it.
        return re.sub(
            "(?<=\ue000).*?(?=\ue001)", lambda m: ids.get(m[0], m[0]), ids.get(value, value)
        )
    return value


def check_same(here: Here, source: SourceProject) -> None:
    """Every copied analysis and graph has the results and plot data of the original."""
    [project] = here.doc.linked
    back = {new: old for old, new in project.ids.items()}
    assert source.document and source.analysis_engine and source.graph_engine
    for analysis in here.doc.analyses:
        old = back[analysis.id]
        assert here.analyses.errors.get(analysis.id) == source.analysis_engine.errors.get(old)
        ours, theirs = (
            here.analyses.results.get(analysis.id),
            source.analysis_engine.results.get(old),
        )
        assert plain(ours, back) == plain(theirs, {}), analysis.type
    for graph in here.doc.graphs:
        ours_, theirs_ = here.graphs.data[graph.id], source.graph_engine.data[back[graph.id]]
        assert plain(ours_, back) == plain(theirs_, {}), graph.id


@pytest.mark.parametrize("key", [s.key for s in SAMPLES])
def test_copies_of_the_samples_show_the_same(here: Here, key: str) -> None:
    path = here.write(sample(key).build())
    assert here.copy(path)
    check_same(here, here.sources[0])


def test_copies_of_every_kind_of_analysis_show_the_same(here: Here) -> None:
    """The project of the last format has every analysis and graph type, and readable ids."""
    here.copy(LEGACY)
    assert len(here.doc.analyses) > 20
    check_same(here, here.sources[0])


# --- constants and calculated columns ------------------------------------------------------


def kinetics(k: float = 2.0) -> tuple[Document, ChartSpec]:
    """A calculated column that uses the constant k, and a fit of Y = A*X + k to it, with
    the constant and a graph that shows the fit."""
    x = Column("X", ColumnRole.X, np.arange(6.0))
    y = Column("Signal", ColumnRole.Y, np.arange(6.0) * 3)
    y2 = Column("Shifted", ColumnRole.Y, np.full(6, np.nan))
    table = Table("Data 1", [x, y, y2])
    doc = Document(name="Kinetics", tables=[table], constants=[ProjectConstant("k", k)])
    doc.calculations.append(
        Calculation(
            table.id, "[Signal]+k", Pairing((y.id,)), columns=(CalculatedColumn(y2.id, y.id),)
        )
    )
    equation = UserEquation("Line", "A*X + k", (ParameterSetting("A"),))
    fit = Analysis(
        "user_fit", table.id, (y2.id,), UserFitParams(equation=equation_to_text(equation))
    )
    doc.execute(add_analysis(doc, fit))
    spec = default_spec(table, ChartFamily.XY)
    spec = replace(spec, overlays=(FitOverlay(fit.id),), title="Rate")
    doc.execute(add_graph(doc, spec))
    return doc, spec


def slope(here: Here) -> float:
    [analysis] = [a for a in here.doc.analyses if here.doc.linked_of(a.table_id)]
    assert analysis.id not in here.analyses.errors, here.analyses.errors
    rows = {r[0]: r[1] for r in here.analyses.results[analysis.id].tables[0].rows}
    return float(rows["A"])


def test_a_constant_here_does_not_change_a_copy(here: Here) -> None:
    here.doc.constants.append(ProjectConstant("k", 1000.0))
    doc, _spec = kinetics()
    here.copy(here.write(doc))
    assert slope(here) == pytest.approx(3.0)
    [project] = here.doc.linked
    shifted = project.tables[0].columns[2]
    assert shifted.values.tolist() == [2, 5, 8, 11, 14, 17]  # numbers, no formula
    assert not here.doc.calculations
    here.calc.constants_changed(["k"])
    here.settle()
    assert slope(here) == pytest.approx(3.0)


def test_a_copy_is_calculated_even_if_the_file_was_saved_too_early(here: Here) -> None:
    doc, _spec = kinetics()
    assert np.isnan(doc.tables[0].columns[2].values).all()  # no engine ever ran on it
    here.copy(here.write(doc))
    assert slope(here) == pytest.approx(3.0)


# --- what copying does to the project ------------------------------------------------------


def test_a_copy_of_the_same_file_does_not_clash(here: Here) -> None:
    """A project, and its copy made with Save as, have the same ids."""
    doc, spec = kinetics()
    path = here.write(doc)
    here.doc.tables[:] = load(path).tables  # as if this project were that copy
    [copied] = here.copy(path)
    ids = [t.id for t in here.doc.all_tables]
    assert copied.id != spec.id and len(set(ids)) == len(ids) == 2
    assert here.doc.table_label(copied.table_id) == "Kinetics: Data 1"
    assert here.doc.tables[0].name == "Data 1"  # the names may be the same


def test_only_what_the_graphs_need_is_copied(here: Here) -> None:
    doc, spec = kinetics()
    other = Table.blank("Other")
    doc.tables.append(other)
    doc.execute(add_graph(doc, default_spec(doc.tables[0], ChartFamily.XY)))
    path = here.write(doc)
    second = doc.graphs[1]
    [copied] = here.copy(path, second.id)
    assert copied.name == "XY graph 2"  # as it is called there
    assert [t.name for t in here.doc.linked[0].tables] == ["Data 1"]
    assert not here.doc.analyses
    [first] = here.copy_more(path, spec.id)
    assert first.table_id == copied.table_id and len(here.doc.analyses) == 1
    assert len(here.doc.linked) == 1


def test_a_copy_can_be_formatted_but_not_its_data(here: Here) -> None:
    doc, _spec = kinetics()
    [copied] = here.copy(here.write(doc))
    here.doc.execute(edit_graph(here.doc, replace(copied, text_size=7.0)))
    table = here.doc.table(copied.table_id)
    for command in (
        SetCellValue(table.id, table.columns[0].id, 0, 5.0),
        RenameTable(table.id, "Mine"),
    ):
        with pytest.raises(CommandError, match="another project"):
            here.doc.execute(command)
    with pytest.raises(CommandError, match="another project"):
        here.doc.execute(add_analysis(here.doc, replace(here.doc.analyses[0], id="new")))


def test_undo_and_delete(here: Here) -> None:
    doc, _spec = kinetics()
    [copied] = here.copy(here.write(doc))
    panel = Panel(copied.id, 0, 0, 80, 60)
    here.doc.execute(add_layout(here.doc, LayoutSpec("Figure 1", panels=(panel,))))
    here.doc.execute(remove_copied_graph(here.doc, copied.id))
    assert not here.doc.linked and not here.doc.graphs and not here.doc.analyses
    assert not here.doc.layouts[0].panels
    here.doc.undo()
    assert here.doc.graphs == [copied] and here.doc.layouts[0].panels == (panel,)
    here.settle()
    assert slope(here) == pytest.approx(3.0)
    here.doc.undo()
    here.doc.undo()
    assert not here.doc.linked and not here.doc.graphs and not here.doc.analyses


def test_copies_are_saved(here: Here, tmp_path: Path) -> None:
    doc, _spec = kinetics()
    here.copy(here.write(doc))
    path = tmp_path / "Figure.cvp"
    save(here.doc, path)
    again = load(path)
    for name in ("tables", "linked", "analyses", "graphs"):
        assert getattr(again, name) == getattr(here.doc, name), name


def test_a_copy_of_a_copy(here: Here, tmp_path: Path) -> None:
    doc, _spec = kinetics()
    here.copy(here.write(doc))
    path = tmp_path / "Middle.cvp"
    save(here.doc, path)
    here.doc.undo()
    here.copy(path)
    assert here.doc.linked[0].name == "Middle"
    assert slope(here) == pytest.approx(3.0)


# --- updating ----------------------------------------------------------------------------


def test_nothing_new_is_no_update(here: Here) -> None:
    doc, _spec = kinetics()
    path = here.write(doc)
    [copied] = here.copy(path)
    here.doc.execute(edit_graph(here.doc, replace(copied, text_size=7.0)))
    save(doc, path)  # saved again, the same
    assert not here.update(path).changed


def test_an_update_brings_the_data_and_keeps_the_format(here: Here) -> None:
    doc, _spec = kinetics()
    path = here.write(doc)
    [copied] = here.copy(path)
    here.doc.execute(edit_graph(here.doc, replace(copied, text_size=7.0, title="My title")))
    table = doc.tables[0]
    doc.execute(SetCellValue(table.id, table.columns[1].id, 5, 40.0))
    save(doc, path)
    before = slope(here)
    assert here.update(path).changed
    [graph] = here.doc.graphs
    assert graph.id == copied.id and (graph.text_size, graph.title) == (7.0, "My title")
    assert here.doc.linked[0].tables[0].columns[1].values[5] == 40.0
    assert slope(here) != pytest.approx(before)
    check_numbers(here)
    here.doc.undo()
    here.settle()
    assert slope(here) == pytest.approx(before)


def test_an_update_follows_a_constant(here: Here) -> None:
    doc, _spec = kinetics()
    # only the fit reads k: the column is typed
    doc.calculations.clear()
    doc.tables[0].columns[2].values = np.arange(6.0) * 3 + 2
    path = here.write(doc)
    here.copy(path)
    assert slope(here) == pytest.approx(3.0)
    doc.constants[0].value = 13.0
    save(doc, path)
    assert here.update(path).changed
    assert slope(here) != pytest.approx(3.0)
    check_numbers(here)


def check_numbers(here: Here) -> None:
    check_same(here, here.sources[-1])


def test_an_update_adds_new_series_and_fits(here: Here) -> None:
    doc, spec = kinetics()
    path = here.write(doc)
    [copied] = here.copy(path)
    table = doc.tables[0]
    table.columns.append(Column("New", ColumnRole.Y, np.arange(6.0)))
    new = default_spec(table, ChartFamily.XY)
    line = get("linear_regression")
    fit = Analysis("linear_regression", table.id, (table.columns[1].id,), line.params_type())
    doc.analyses = [*doc.analyses, fit]
    doc.graphs = [
        replace(
            spec,
            series=(*spec.series, new.series[-1]),
            overlays=(*spec.overlays, FitOverlay(fit.id)),
        )
    ]
    save(doc, path)
    assert here.update(path).changed
    [graph] = here.doc.graphs
    assert graph.series[: len(copied.series)] == copied.series
    assert len(graph.series) == len(copied.series) + 1 and len(graph.overlays) == 2
    # what is taken away here does not come back
    here.doc.execute(edit_graph(here.doc, replace(graph, overlays=graph.overlays[:1])))
    doc.execute(SetCellValue(table.id, table.columns[1].id, 0, 1.0))
    save(doc, path)
    here.update(path)
    assert len(here.doc.graphs[0].overlays) == 1


def test_an_analysis_deleted_in_the_original_goes(here: Here) -> None:
    doc, _spec = kinetics()
    path = here.write(doc)
    here.copy(path)
    doc.execute(remove_analysis(doc, doc.analyses[0].id))
    save(doc, path)
    assert here.update(path).changed
    assert not here.doc.analyses and not here.doc.graphs[0].overlays


def test_a_graph_deleted_in_the_original_stays(here: Here) -> None:
    doc, spec = kinetics()
    path = here.write(doc)
    [copied] = here.copy(path)
    doc.execute(remove_graph(doc, spec.id))
    save(doc, path)
    plan = here.update(path)
    assert plan.missing == ("XY graph",)
    assert here.doc.graphs == [copied] and slope(here) == pytest.approx(3.0)


def test_a_value_in_a_text_follows_the_update(here: Here) -> None:
    from curvis.analysis.anchored import find

    doc, _spec = kinetics()
    path = here.write(doc)
    here.copy(path)
    [analysis] = here.doc.analyses
    ref = ValueRef(analysis.id, "Parameters", ("A",), "Shifted")
    result = here.analyses.results[analysis.id]
    ref = replace(ref, table=result.tables[0].title, column=result.tables[0].columns[1].heading)
    names = here.doc.names_in(analysis.id)
    assert names is not None
    from curvis.analysis.anchored import keyed

    ref = replace(ref, column=keyed(names)(ref.column))
    found = find(ref, result, names)
    assert found is not None and found.value == pytest.approx(3.0)
    doc.execute(SetCellValue(doc.tables[0].id, doc.tables[0].columns[1].id, 5, 40.0))
    save(doc, path)
    here.update(path)
    later = find(ref, here.analyses.results[analysis.id], here.doc.names_in(analysis.id) or names)
    assert later is not None and later.value == pytest.approx(slope(here))
