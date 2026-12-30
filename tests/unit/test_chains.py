"""Reusing a table's analysis chain (SPEC.md, Reusing a table): a copy gives exactly the
results of the original on the same data, everything inside it points to the copy, and what
has no match is left out and named."""

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pytestqt.qtbot import QtBot

from curvis.analysis.anchored import AnchoredValue, Names, ValueRef, find, keyed
from curvis.analysis.base import Analysis, get, load_builtin, types
from curvis.analysis.fit.user import ParameterSetting, UserEquation, equation_to_text
from curvis.analysis.fit.user_analysis import UserFitParams, user_equation
from curvis.charts.builder import (
    correlation_spec,
    default_spec,
    new_comparisons,
    residual_spec,
    with_variant,
)
from curvis.charts.spec import (
    VALUE_MARK,
    Annotation,
    AnnotationKind,
    AxisSpec,
    ChartFamily,
    ChartVariant,
    FitOverlay,
    LegendLabel,
    Scaling,
)
from curvis.compute import Scheduler
from curvis.compute.analysis_engine import AnalysisEngine
from curvis.compute.calc_engine import CalcEngine
from curvis.compute.graph_engine import GraphEngine
from curvis.core import (
    AddTable,
    BulkRename,
    Calculation,
    CalculationKind,
    Command,
    CommandError,
    Document,
    GroupColumns,
    How,
    Match,
    PlannedChain,
    ProjectConstant,
    RemoveColumn,
    SetCategory,
    SetCellBlock,
    SetColumnRole,
    UngroupColumns,
    add_calculation,
    duplicate_table,
    has_chain,
    match_tables,
    plan_chain,
    table_items,
)
from curvis.core.copying import copied_table
from curvis.data import (
    CategoryGroup,
    Column,
    ColumnRole,
    Pairing,
    ReplicateGroup,
    Table,
    full_name,
    new_id,
    series,
)
from curvis.io.project import load, save
from curvis.samples import SAMPLES, sample
from tests.unit.charts_tables import two_way_table
from tests.unit.heat_map_cases import expression_table
from tests.unit.test_linked_projects import plain

LEGACY = Path(__file__).parents[1] / "data" / "projects" / "legacy" / "format-37.cvp"


@pytest.fixture
def scheduler(qtbot: QtBot) -> Iterator[Scheduler]:
    s = Scheduler(debounce_ms=5, max_processes=2)
    yield s
    s.shutdown()


class Project:
    """A document, computed as in a tab."""

    def __init__(self, doc: Document, scheduler: Scheduler, qtbot: QtBot) -> None:
        self.doc, self.qtbot = doc, qtbot
        self.calc = CalcEngine(doc, scheduler)
        self.analyses = AnalysisEngine(doc, self.calc)
        self.graphs = GraphEngine(doc, self.calc, self.analyses)
        self.settle()

    def settle(self) -> None:
        self.qtbot.waitUntil(lambda: not self.calc.busy, timeout=60_000)
        self.qtbot.wait(20)
        self.qtbot.waitUntil(lambda: not self.calc.busy, timeout=60_000)

    def run(self, command: Command | None) -> None:
        assert command is not None
        self.doc.execute(command)
        self.settle()

    def close(self) -> None:
        self.graphs.close()
        self.analyses.close()
        self.calc.close()


@pytest.fixture
def opened(scheduler: Scheduler, qtbot: QtBot) -> Iterator[Any]:
    projects: list[Project] = []

    def start(doc: Document) -> Project:
        projects.append(Project(doc, scheduler, qtbot))
        return projects[-1]

    yield start
    for project in projects:
        project.close()


def ids_between(doc: Document, new: Table, old: Table) -> dict[str, str]:
    """The id in ``old`` of everything in its copy ``new``, whose chain is in the same order."""
    ids = {new.id: old.id}
    for a, b in zip(new.columns, old.columns, strict=True):
        ids[a.id] = b.id
        if a.group_id and b.group_id:
            ids[a.group_id] = b.group_id
        if a.category_id and b.category_id:
            ids[a.category_id] = b.category_id
    ids |= {
        a.category_id: b.category_id
        for a, b in zip(new.replicate_groups, old.replicate_groups, strict=True)
        if a.category_id and b.category_id
    }
    pairs = zip(doc.analyses_of(new.id), doc.analyses_of(old.id), strict=True)
    ids |= {a.id: b.id for a, b in pairs}
    ids |= {a.id: b.id for a, b in zip(doc.graphs_of(new.id), doc.graphs_of(old.id), strict=True)}
    return ids


def check_same(
    project: Project, new: Table, old: Table, constants: tuple[str, str] = ("", "")
) -> None:
    """The values, results and plot data of ``new`` are exactly those of ``old``, but for the
    name of its own constant, given with that of the original."""

    def shown(value: Any) -> Any:
        ours, theirs = constants
        if isinstance(value, dict):
            return {k: shown(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(shown(v) for v in value)
        return value.replace(ours, theirs) if ours and isinstance(value, str) else value

    doc = project.doc
    back = ids_between(doc, new, old)
    for a, b in zip(new.columns, old.columns, strict=True):
        assert (a.name, a.role, a.unit, a.excluded) == (b.name, b.role, b.unit, b.excluded)
        np.testing.assert_array_equal(a.values, b.values)
    for analysis in doc.analyses_of(new.id):
        was = back[analysis.id]
        assert project.analyses.errors.get(analysis.id) == project.analyses.errors.get(was)
        ours = shown(plain(project.analyses.results.get(analysis.id), back))
        assert ours == plain(project.analyses.results.get(was), {}), analysis.type
    for graph in doc.graphs_of(new.id):
        ours = plain(project.graphs.data[graph.id], back)
        theirs = plain(project.graphs.data[back[graph.id]], {})
        for data in (ours, theirs):  # the title is the name of the table
            for part in (data, data.get("spec", {})):
                part.pop("title", None)
        assert ours == theirs, graph.variant


def bare_copy(doc: Document, table: Table, name: str) -> Table:
    """A table with the typed columns of ``table`` and nothing else, added to ``doc``."""
    ids: dict[str, str] = {}
    new = copied_table(table, ids)
    new.name = name
    doc.execute(AddTable(new))
    for column in table.columns:
        if doc.is_calculated(column.id):
            doc.execute(RemoveColumn(new.id, ids[column.id]))
    return new


def calculated(doc: Document) -> set[str]:
    return {o.column_id for c in doc.calculations for o in c.columns}


def planned(doc: Document, old: Table, new: Table, **changes: str | None) -> PlannedChain:
    """The plan for the default match, with ``changes`` by name."""
    theirs = {i.name: i for i in table_items(new, calculated(doc))}
    matches = match_tables(old, new, calculated(doc))
    for i, m in enumerate(matches):
        if m.item.name in changes:
            target = changes[m.item.name]
            matches[i] = Match(m.item, theirs[target] if target else None, How.CHOSEN)
    return plan_chain(doc, old.id, new.id, matches)


# --- every analysis and graph ------------------------------------------------------------


def every_graph() -> Document:
    """A graph of every type."""
    x = Column.new("Dose", ColumnRole.X, [0.1, 0.3, 1, 3, 10, 30, 100], unit="µM")
    groups = [ReplicateGroup("Drug"), ReplicateGroup("Vehicle")]
    rng = np.random.default_rng(3)
    columns = [x]
    for i, group in enumerate(groups):
        for r in range(3):
            y = 100 / (1 + (3 * (i + 1) / x.values)) + rng.normal(0, 3, 7)
            columns.append(
                Column.new(f"{group.name} {r}", ColumnRole.Y, y, unit="%", group_id=group.id)
            )
    table = Table("Doses", columns, groups)
    load_builtin()
    doc = Document(tables=[table])

    def add(type_id: str) -> Analysis:
        kind = get(type_id)
        a = Analysis(type_id, table.id, kind.default_inputs(table), kind.default_params())
        doc.analyses.append(a)
        return a

    fit, test = add("hill_4pl"), add("t_test")
    xy = default_spec(table, ChartFamily.XY, [fit])
    bar = default_spec(table, ChartFamily.BAR)
    doc.graphs = [
        xy,
        with_variant(xy, ChartVariant.LINE, table),
        residual_spec(table, fit),
        replace(bar, comparisons=new_comparisons(bar, test.id)),
    ]
    for variant in ChartVariant:
        if variant.family is not ChartFamily.BAR or variant is ChartVariant.BAR:
            continue
        if variant is not ChartVariant.STACKED_BAR:
            doc.graphs.append(with_variant(bar, variant, table))
    grouped = two_way_table()
    grouped.name = "Assay in categories"
    doc.tables.append(grouped)
    stacked = with_variant(
        default_spec(grouped, ChartFamily.BAR), ChartVariant.STACKED_BAR, grouped
    )
    doc.graphs.append(replace(stacked, show_points=True))
    doc.graphs.append(replace(stacked, stacked_percent=True))
    doc.tables.append(Table("Genes", expression_table().columns))
    genes = doc.tables[-1]
    kind = get("correlation")
    correlated = Analysis(
        "correlation", genes.id, kind.default_inputs(genes), kind.default_params()
    )
    doc.analyses.append(correlated)
    heat_map = default_spec(genes, ChartFamily.HEAT_MAP)
    by_gene = replace(heat_map.heat_map, row_names="gene", scaling=Scaling.ROW)
    doc.graphs += [replace(heat_map, heat_map=by_gene), correlation_spec(genes, correlated)]
    doc.graphs = [replace(g, id=new_id()) for g in doc.graphs]
    return doc


def every_analysis() -> Document:
    """The analyses of an old project, which has nearly every type, and the others."""
    doc = load(LEGACY)
    load_builtin()
    have = {a.type for a in doc.analyses}
    for kind in types():
        if kind.id in have:
            continue
        table = next(t for t in doc.tables if kind.can_run(t))
        params = kind.default_params()
        inputs = kind.default_inputs(table)
        if isinstance(params, UserFitParams):
            line = UserEquation("Line", "Y = a + b*X", (ParameterSetting("a"),))
            params = replace(params, equation=equation_to_text(line))
        assert kind.check(table, inputs, params) is None, kind.id
        doc.analyses.append(Analysis(kind.id, table.id, inputs, params))
    assert {a.type for a in doc.analyses} == {k.id for k in types()}
    return doc


BUILDERS = {
    "every analysis": every_analysis,
    "every graph": every_graph,
    **{s.key: sample(s.key).build for s in SAMPLES},
}


def test_every_graph_type_is_tested() -> None:
    drawn = {g.variant for build in BUILDERS.values() for g in build().graphs}
    assert drawn == set(ChartVariant)


@pytest.mark.parametrize("key", BUILDERS)
def test_a_duplicate_gives_the_same_results(opened: Any, key: str) -> None:
    project = opened(BUILDERS[key]())
    doc = project.doc
    tables = list(doc.tables)
    for table in tables:
        doc.execute(duplicate_table(doc, table.id))
    project.settle()
    for table in tables:
        new = doc.tables[doc.table_index(table.id) + 1]
        assert new.name == f"{table.name} (2)"
        check_same(project, new, table)


@pytest.mark.parametrize("key", BUILDERS)
def test_an_applied_chain_gives_the_same_results(opened: Any, key: str) -> None:
    project = opened(BUILDERS[key]())
    doc = project.doc
    copies = []
    for table in [t for t in doc.tables if has_chain(doc, t.id)]:
        new = bare_copy(doc, table, f"{table.name} again")
        plan = planned(doc, table, new)
        assert not plan.left_out and not plan.unused
        assert plan.command is not None
        doc.execute(plan.command)
        copies.append((new, table))
    project.settle()
    for new, table in copies:
        check_same(project, new, table)


@pytest.mark.parametrize("key", BUILDERS)
def test_an_empty_duplicate_filled_again_gives_the_same_results(opened: Any, key: str) -> None:
    project = opened(BUILDERS[key]())
    doc = project.doc
    [table, *_] = doc.tables
    project.run(duplicate_table(doc, table.id, with_data=False))
    new = doc.tables[1]
    assert new.n_rows == 0 and [c.name for c in new.columns] == [c.name for c in table.columns]
    assert not any(c.excluded for c in new.columns)
    for ours, theirs in zip(new.columns, table.columns, strict=True):
        if not doc.is_calculated(ours.id):
            values = [[v] for v in theirs.values.tolist()]
            doc.execute(SetCellBlock(new.id, 0, new.columns.index(ours), values))
            ours.excluded = theirs.excluded
    project.settle()
    check_same(project, new, table)


# --- calculated columns, constants and links ---------------------------------------------

X = [0.0, 1.0, 2.0, 4.0, 8.0, 16.0]


def kinetics(names: tuple[str, str] = ("Wild type", "Mutant"), scale: float = 1.0) -> Table:
    groups = [ReplicateGroup(n) for n in names]
    x = np.array(X)
    columns = [Column.new("Substrate", ColumnRole.X, x, unit="mM")]
    for i, group in enumerate(groups):
        for r in range(3):
            y = scale * (10 + 5 * i) * x / (2 + i + x) + 0.1 * r * np.cos(x)
            columns.append(Column.new(f"{group.name} {r + 1}", ColumnRole.Y, y, group_id=group.id))
    return Table("Kinetics", columns, groups)


def add_fit(doc: Document, table: Table, sources: list[str], type_id: str) -> Analysis:
    load_builtin()
    kind = get(type_id)
    fit = Analysis(type_id, table.id, tuple(sources), kind.default_params())
    doc.analyses = [*doc.analyses, fit]
    return fit


def ref_to(project: Project, fit: Analysis, row: str, column: int = 1) -> ValueRef:
    """The link to a best-fit value of the series in ``column``."""
    from curvis.analysis.anchored import ref_at, sections

    result = project.analyses.results[fit.id]
    names = project.doc.names_in(fit.id)
    assert names is not None
    for s, section in enumerate(sections(result)):
        for r, labels in enumerate(section.rows):
            if labels and labels[0] == row and section.title is not None:
                ref = ref_at(fit.id, result, names, s, r, column)
                assert ref is not None
                return ref
    raise AssertionError(row)


def linked_project(opened: Any) -> Project:
    """Km of a fit is a constant that a calculated column and a user-defined fit use, and a
    text on the graph shows it."""
    table = kinetics()
    project = opened(Document(tables=[table]))
    doc = project.doc
    sources = [g.id for g in table.replicate_groups]
    fit = add_fit(doc, table, sources, "michaelis_menten")
    project.analyses.document.execute(
        BulkRename(table.id, groups={sources[0]: "WT"})
    )  # lets the engine see the fit
    project.settle()
    ref = ref_to(project, fit, "Km")
    from curvis.core import AddConstant

    project.run(AddConstant(ProjectConstant("Km", 0.0, "mM", link=ref)))
    first = [c.id for c in table.group_columns(sources[0])]
    calc = Calculation(table.id, "{A} / Km", Pairing(tuple(first)), suffix=" rel")
    project.run(add_calculation(doc, calc))
    scaled = table.column(doc.calculations[0].columns[0].column_id).group_id
    equation = UserEquation("Fixed Km", "Y = Top*X/(Km + X)", (ParameterSetting("Top"),))
    own = Analysis(
        "user_fit", table.id, (str(scaled),), UserFitParams(equation=equation_to_text(equation))
    )
    from curvis.core import add_analysis, add_graph

    project.run(add_analysis(doc, own))
    text = Annotation(
        AnnotationKind.TEXT,
        1.0,
        1.0,
        text=f"Km = {VALUE_MARK}",
        inserted=(AnchoredValue(ref),),
    )
    graph = replace(
        default_spec(table, ChartFamily.XY), overlays=(FitOverlay(own.id),), annotations=(text,)
    )
    project.run(add_graph(doc, graph))
    return project


def test_everything_inside_the_chain_points_to_the_copy(opened: Any) -> None:
    project = linked_project(opened)
    doc = project.doc
    [table] = doc.tables
    project.run(duplicate_table(doc, table.id))
    new = doc.tables[1]
    check_same(project, new, table, ("Km_2", "Km"))
    assert [c.name for c in doc.constants] == ["Km", "Km_2"]
    assert doc.calculations[1].formula == "{A} / Km_2"
    fits = [user_equation(a.params) for a in doc.analyses if a.type == "user_fit"]
    assert [f.equation for f in fits if f] == ["Y = Top*X/(Km + X)", "Y = Top*X/(Km_2 + X)"]
    # New data in the copy changes the copy alone, all the way down.
    old = [plain(project.analyses.results[a.id], {}) for a in doc.analyses_of(table.id)]
    column = new.group_columns(new.replicate_groups[0].id)[0]
    before = column.values.copy()
    values = [[float(v) * 3] for v in column.values]
    project.run(SetCellBlock(new.id, 0, new.columns.index(column), values))
    assert old == [plain(project.analyses.results[a.id], {}) for a in doc.analyses_of(table.id)]
    ours, theirs = doc.analyses_of(new.id), doc.analyses_of(table.id)
    for a, b in zip(ours, theirs, strict=True):
        assert plain(project.analyses.results[a.id], {}) != plain(
            project.analyses.results[b.id], {}
        )
    assert not np.array_equal(before, column.values)
    [copy_ref] = doc.graphs_of(new.id)[0].value_refs
    names = doc.names_in(copy_ref.analysis_id)
    assert names is not None
    found = find(copy_ref, project.analyses.results[copy_ref.analysis_id], names)
    assert found is not None
    linked = project.calc.constant_values()
    assert found.value == linked["Km_2"] != linked["Km"]
    # And a third copy, of the copy.
    project.run(duplicate_table(doc, new.id))
    assert doc.constants[-1].name == "Km_3" and doc.tables[2].name == "Kinetics (3)"
    check_same(project, doc.tables[2], new, ("Km_3", "Km_2"))


def test_applying_follows_links_to_other_names(opened: Any) -> None:
    project = linked_project(opened)
    doc = project.doc
    [table] = doc.tables
    other = kinetics(("Line 7", "Line 9"), scale=2.0)
    other.name = "Second"
    project.run(AddTable(other))
    plan = planned(doc, table, other)
    assert [m.how for m in match_tables(table, other, calculated(doc))] == [
        How.NAME,
        How.PLACE,
        How.PLACE,
    ]
    assert not plan.left_out
    assert plan.calculated == tuple(f"Line 7 {i} rel" for i in (1, 2, 3))
    assert plan.constants == ("Km_2",)
    project.run(plan.command)
    assert [g.name for g in other.replicate_groups] == ["Line 7", "Line 9", "Line 7 rel"]
    fit, own = doc.analyses_of(other.id)
    assert not project.analyses.errors
    # By hand: Km of Line 7 divides Line 7.
    km = find(
        replace(ref_to(project, fit, "Km")),
        project.analyses.results[fit.id],
        doc.names_in(fit.id) or Names(),
    )
    assert km is not None
    made = other.group_columns(own.inputs[0])[0]
    np.testing.assert_allclose(made.values, other.columns[1].values / km.value, rtol=1e-15)
    [graph] = doc.graphs_of(other.id)
    [ref] = graph.value_refs
    assert ref.analysis_id == fit.id
    found = find(ref, project.analyses.results[fit.id], doc.names_in(fit.id) or Names())
    assert found == km
    assert graph.title == "Second"


def test_a_new_constant_never_takes_the_name_of_a_parameter(opened: Any) -> None:
    project = linked_project(opened)
    doc = project.doc
    equation = UserEquation("Other", "Km_2*X + km_3", (ParameterSetting("Km_2"),))
    doc.equations.append(equation)
    command = duplicate_table(doc, doc.tables[0].id, reserved={"Km_4"})
    project.run(command)
    assert doc.constants[-1].name == "Km_5"


def test_a_value_of_another_table_stays(opened: Any) -> None:
    project = linked_project(opened)
    doc = project.doc
    [table] = doc.tables
    other = kinetics(("A", "B"))
    other.name = "Other"
    project.run(AddTable(other))
    graph = default_spec(other, ChartFamily.XY)
    doc.graphs = [*doc.graphs, replace(graph, annotations=doc.graphs[0].annotations)]
    calc = Calculation(other.id, "{A} * Km", Pairing((other.columns[1].id,)))
    project.run(add_calculation(doc, calc))
    project.run(duplicate_table(doc, other.id))
    copy = doc.graphs[-1]
    assert copy.table_id != other.id and copy.value_refs == doc.graphs[0].value_refs
    assert doc.calculations[-1].formula == "{A} * Km"
    assert [c.name for c in doc.constants] == ["Km"]
    assert table.name == "Kinetics"


def test_one_undo_step_that_is_saved(opened: Any, tmp_path: Path) -> None:
    project = linked_project(opened)
    doc = project.doc
    [table] = doc.tables
    other = kinetics(("Line 7", "Line 9"))
    other.name = "Second"
    project.run(AddTable(other))

    def state() -> Any:
        parts = (doc.tables, doc.calculations, doc.analyses, doc.constants, doc.graphs)
        return deepcopy(parts)

    before = state()
    plan = planned(doc, table, other)
    assert state() == before  # planning changes nothing
    for command in (plan.command, duplicate_table(doc, table.id)):
        n = len(doc.change_log.entries)
        project.run(command)
        assert len(doc.change_log.entries) == n + 1
        after = state()
        doc.undo()
        assert state() == before
        doc.redo()
        project.settle()
        assert state() == after
        path = tmp_path / "Saved.cvp"
        save(doc, path)
        again = load(path)
        for name in ("tables", "calculations", "analyses", "constants", "graphs"):
            assert getattr(again, name) == getattr(doc, name), name
        doc.undo()
        project.settle()


# --- calculated columns by hand ----------------------------------------------------------


def grouped(name: str, sizes: dict[str, int], seed: int = 1) -> Table:
    rng = np.random.default_rng(seed)
    groups = [ReplicateGroup(n) for n in sizes]
    columns = [Column.new("Time", ColumnRole.X, np.arange(5.0))]
    for g in groups:
        for i in range(sizes[g.name]):
            columns.append(
                Column.new(f"{g.name} {i + 1}", ColumnRole.Y, rng.random(5) + 1, group_id=g.id)
            )
    return Table(name, columns, groups)


def members(table: Table, group: str) -> tuple[str, ...]:
    return tuple(c for s in series(table) if s.name == group for c in s.column_ids)


def values_of(table: Table) -> dict[str, list[float]]:
    return {full_name(table, c): c.values.tolist() for c in table.columns}


@pytest.mark.parametrize("n", [1, 2, 3, 5])
@pytest.mark.parametrize("paired", [False, True])
def test_other_numbers_of_replicates(opened: Any, n: int, paired: bool) -> None:
    """The calculation covers the whole matched group, as one made there by hand."""

    def calculation(table: Table) -> Calculation:
        a, b = members(table, "Control"), members(table, "Drug")
        if paired:
            return Calculation(
                table.id,
                "{B} / {A:mean}",
                Pairing(a, b, paired=True),
                CalculationKind.FOLD_CHANGE,
                {"reference": "role_mean", "value": 1.0},
                "_fc",
            )
        return Calculation(
            table.id, "{A} - FIRST({A})", Pairing((*a, *b)), CalculationKind.BASELINE, {}, "_bl"
        )

    old = grouped("Old", {"Control": 3, "Drug": 3})
    new = grouped("New", {"Control": n, "Drug": n}, 2)
    by_hand = copied_table(new, {})
    by_hand.name = "By hand"
    project = opened(Document(tables=[old, new, by_hand]))
    doc = project.doc
    project.run(add_calculation(doc, calculation(old)))
    project.run(add_calculation(doc, calculation(by_hand)))
    plan = planned(doc, old, new)
    assert not plan.left_out
    project.run(plan.command)
    assert values_of(new) == values_of(by_hand)
    assert [g.name for g in new.replicate_groups] == [g.name for g in by_hand.replicate_groups]


def test_pairs_that_no_longer_fit_are_left_out(opened: Any) -> None:
    old = grouped("Old", {"Control": 3, "Drug": 3})
    new = grouped("New", {"Control": 2, "Drug": 4})
    doc = Document(tables=[old, new])
    pairing = Pairing(members(old, "Control"), members(old, "Drug"), paired=True)
    doc.execute(add_calculation(doc, Calculation(old.id, "{B} / {A}", pairing)))
    [left] = planned(doc, old, new).left_out
    assert "not the same number" in left.reason


def test_columns_in_a_formula_follow_the_match(opened: Any) -> None:
    def table(name: str, names: tuple[str, str, str], order: tuple[int, ...]) -> Table:
        columns = [
            Column.new(n, ColumnRole.Y, [float(i + 2), float(3 * i + 1)])
            for i, n in enumerate(names)
        ]
        return Table(name, [columns[i] for i in order])

    old = table("Old", ("Blank", "Signal", "Offset]"), (0, 1, 2))
    new = table("New", ("Signal", "Blank", "Empty"), (0, 1, 2))  # two names are swapped
    project = opened(Document(tables=[old, new]))
    doc = project.doc
    blank, signal, _offset = (c.id for c in old.columns)
    project.run(
        add_calculation(
            doc,
            Calculation(
                old.id,
                "{A} - [blank]",
                Pairing((signal,)),
                CalculationKind.BASELINE,
                {"reference": "column", "column": blank},
                "_bl",
            ),
        )
    )
    first = doc.calculations[0].columns[0].column_id
    project.run(
        add_calculation(doc, Calculation(old.id, "{A} + [Offset]]]", Pairing((first,)), suffix="+"))
    )
    plan = planned(doc, old, new)
    assert plan.calculated == ("Signal_bl", "Signal_bl+")
    project.run(plan.command)
    by_name = {c.name: c for c in new.columns}
    assert by_name["Signal_bl"].values.tolist() == [2 - 3, 1 - 4]
    assert by_name["Signal_bl+"].values.tolist() == [2 - 3 + 4, 1 - 4 + 7]
    assert doc.calculations[2].params["column"] == by_name["Blank"].id
    assert doc.calculations[3].formula == "{A} + [Empty]"


def two_way(name: str, categories: tuple[str, str], shown: tuple[str, str]) -> Table:
    rng = np.random.default_rng(len(name))
    cats = [CategoryGroup(c) for c in categories]
    columns = [
        Column.new(s, ColumnRole.Y, rng.random(6) + i + j, category_id=c.id)
        for i, c in enumerate(cats)
        for j, s in enumerate(shown)
    ]
    return Table(name, columns, [], cats)


def test_a_two_way_anova_of_calculated_columns(opened: Any) -> None:
    """Normalized columns put in categories of their own, with a renamed one."""

    def chain(doc: Document, table: Table, names: tuple[str, str]) -> None:
        calc = Calculation(
            table.id, "{A} / MAX({A})", Pairing(tuple(c.id for c in table.columns)), suffix=" n"
        )
        project.run(add_calculation(doc, calc))
        made = [o.column_id for o in doc.calculations[-1].columns]
        for i, category in enumerate(names):
            project.run(SetCategory(table.id, [], category, column_ids=made[2 * i : 2 * i + 2]))
            project.run(
                BulkRename(
                    table.id,
                    columns={made[2 * i]: "First", made[2 * i + 1]: "Second"},
                )
            )

    def plain_columns(name: str, names: str) -> Table:
        rng = np.random.default_rng(len(name))
        return Table(name, [Column.new(n, ColumnRole.Y, rng.random(6) + 1) for n in names])

    old, new = plain_columns("Old", "ABCD"), plain_columns("Newer", "PQRS")
    by_hand = copied_table(new, {})
    by_hand.name = "By hand"
    project = opened(Document(tables=[old, new, by_hand]))
    doc = project.doc
    chain(doc, old, ("M rel", "F rel"))
    chain(doc, by_hand, ("M rel", "F rel"))
    for table in (old, by_hand):
        made = [c.id for c in table.columns if doc.is_calculated(c.id)]
        add_fit(doc, table, made, "two_way_anova")
        graph = default_spec(table, ChartFamily.INTERACTION, doc.analyses)
        doc.graphs = [*doc.graphs, graph]
    plan = planned(doc, old, new)
    assert not plan.left_out, plan.left_out
    project.run(plan.command)
    assert values_of(new) == values_of(by_hand)
    results = [project.analyses.results.get(a.id) for a in doc.analyses]
    names = [a.table_id for a in doc.analyses]
    ours = results[names.index(new.id)]
    assert ours is not None, project.analyses.errors
    from curvis.analysis.compare.two_way_analysis import TwoWayAnova

    kind = get("two_way_anova")
    assert isinstance(kind, TwoWayAnova)
    hand = doc.analyses_of(by_hand.id)[0]
    expected = kind.run(kind.gather(by_hand, hand), hand.params)
    assert plain(ours.tables, {}) == plain(expected.tables, {})


def test_roles_and_groups_of_calculated_columns(opened: Any) -> None:
    old = grouped("Old", {"Control": 3})
    old.columns[0].values = np.array([1.0, 2, 3, 4, 5])
    project = opened(Document(tables=[old]))
    doc = project.doc
    log = Calculation(old.id, "LOG10({A})", Pairing((old.columns[0].id,)), suffix=" log")
    project.run(add_calculation(doc, log))
    project.run(SetColumnRole(old.id, doc.calculations[0].columns[0].column_id, ColumnRole.X))
    double = Calculation(old.id, "2*{A}", Pairing(members(old, "Control")), suffix=" x2")
    project.run(add_calculation(doc, double))
    made = [o.column_id for o in doc.calculations[1].columns]
    project.run(UngroupColumns(old.id, [made[2]]))
    project.run(GroupColumns(old.id, made[:2], "Pair"))
    new = bare_copy(doc, old, "New")
    plan = planned(doc, old, new)
    assert not plan.left_out
    project.run(plan.command)
    shape = [(s.name, len(s.column_ids)) for s in series(old)]
    assert [(s.name, len(s.column_ids)) for s in series(new)] == shape
    assert {n: c for n, c in values_of(new).items()} == values_of(old)
    roles = {c.name: c.role for c in old.columns}
    assert {c.name: c.role for c in new.columns} == roles


def test_a_split_group_of_another_size_is_left_out(opened: Any) -> None:
    old, new = grouped("Old", {"Control": 3}), grouped("New", {"Control": 4})
    project = opened(Document(tables=[old, new]))
    doc = project.doc
    double = Calculation(old.id, "2*{A}", Pairing(members(old, "Control")), suffix=" x2")
    project.run(add_calculation(doc, double))
    assert not planned(doc, old, new).left_out
    project.run(UngroupColumns(old.id, [doc.calculations[0].columns[2].column_id]))
    [left] = planned(doc, old, new).left_out
    assert "are not one group" in left.reason


def test_applying_twice_adds_a_second_chain(opened: Any) -> None:
    project = linked_project(opened)
    doc = project.doc
    [table] = doc.tables
    new = bare_copy(doc, table, "New")
    for i in range(2):
        plan = planned(doc, table, new)
        assert not plan.left_out
        project.run(plan.command)
        assert len(doc.analyses_of(new.id)) == 2 * (i + 1)
    assert not project.analyses.errors and not project.calc.errors
    assert len({c.name for c in new.columns}) == len(new.columns)


# --- what is left out --------------------------------------------------------------------


def test_what_needs_a_column_without_a_match_is_left_out(opened: Any) -> None:
    project = linked_project(opened)
    doc = project.doc
    [table] = doc.tables
    new = bare_copy(doc, table, "New")
    plan = planned(doc, table, new, WT=None)
    reasons = {x.name: x.reason for x in plan.left_out}
    assert plan.command is None and not plan.constants
    assert reasons == {
        "Wild type 1 rel, Wild type 2 rel, Wild type 3 rel": "'WT' has no match.",
        "Michaelis-Menten": "'WT' has no match.",
        "Fixed Km": "'WT rel' is left out.",
        "XY graph": "It shows 'Michaelis-Menten', which is left out.",
    }
    assert plan.unused == ("WT",)


def test_a_constant_of_an_analysis_left_out_takes_its_users_along(opened: Any) -> None:
    """Without Mutant there is no fit, so no Km: nothing may use the Km of the original."""
    project = linked_project(opened)
    doc = project.doc
    [table] = doc.tables
    new = bare_copy(doc, table, "New")
    plan = planned(doc, table, new, Mutant=None)
    assert plan.command is None
    assert any("constant 'Km'" in x.reason for x in plan.left_out)


def test_a_test_is_not_run_on_fewer_groups() -> None:
    doc = sample("group_comparison").build()
    [table] = doc.tables
    columns = [Column.new(c.name, c.role, c.values) for c in table.columns[:3]]
    new = Table("New", columns)
    doc.tables.append(new)
    plan = planned(doc, table, new)
    assert plan.command is None
    assert {x.reason for x in plan.left_out} == {"'Drug C' has no match."}


def test_two_columns_cannot_have_the_same_match() -> None:
    doc = sample("group_comparison").build()
    [table] = doc.tables
    new = bare_copy(doc, table, "New")
    with pytest.raises(CommandError, match="same one"):
        planned(doc, table, new, **{"Drug A": "Control"})
    with pytest.raises(CommandError, match="another table"):
        plan_chain(doc, table.id, table.id, [])


def test_a_fit_reads_the_x_column_that_was_matched() -> None:
    doc = sample("dose_response").build()
    [table] = doc.tables
    new = bare_copy(doc, table, "New")
    new.columns.insert(0, Column.new("Row", ColumnRole.X, np.arange(9.0)))
    plan = planned(doc, table, new)
    assert plan.command is None
    assert "It would read 'Row'" in plan.left_out[0].reason


def test_a_weighted_fit_needs_the_error_column_beside_its_series() -> None:
    x = Column.new("X", ColumnRole.X, X)
    y = Column.new("Y", ColumnRole.Y, X)
    sd = Column.new("SD", ColumnRole.ERROR, [1.0] * 6)
    table = Table("Old", [x, y, sd])
    doc = Document(tables=[table])
    fit = add_fit(doc, table, [y.id], "linear_regression")
    doc.analyses = [replace(fit, params=replace(fit.params, weighting="1/sd2"))]
    new = bare_copy(doc, table, "New")
    assert not planned(doc, table, new).left_out
    assert planned(doc, table, new, SD=None).left_out[0].reason == "'SD' has no match."
    new.columns.insert(2, Column.new("Z", ColumnRole.Y, X))
    assert "is not the Error column" in planned(doc, table, new).left_out[0].reason


def test_labels_that_would_name_another_series_go(opened: Any) -> None:
    doc = sample("group_comparison").build()
    [table] = doc.tables
    a, b = table.columns[1], table.columns[2]
    labels = (LegendLabel((a.id,), "Aspirin"), LegendLabel((b.id,), "Placebo"))
    typed = AxisSpec(title="My title")
    doc.graphs = [replace(doc.graphs[0], legend_labels=labels, x_axis=typed)]
    new = bare_copy(doc, table, "New")
    new.columns[1].name = "Compound 9"
    new.columns[0].unit = "a.u."
    plan = planned(doc, table, new)
    doc.execute(plan.command)  # type: ignore[arg-type]
    graph = doc.graphs[-1]
    assert [x.text for x in graph.legend_labels] == ["Placebo"]
    assert graph.x_axis.title == "My title"
    assert graph.y_axis.title == ""  # the units are not the same in the new table
    assert doc.graphs[0].y_axis.title == "%"


def test_a_broken_analysis_is_duplicated_as_it_is() -> None:
    doc = sample("paired").build()
    [table] = doc.tables
    doc.execute(RemoveColumn(table.id, table.columns[0].id))
    doc.execute(duplicate_table(doc, table.id))
    assert len(doc.analyses) == 2 and len(doc.graphs) == 2


# --- matching ----------------------------------------------------------------------------

NAMES = st.lists(st.sampled_from("ABCDEFG"), unique=True, min_size=1, max_size=6)


def simple(name: str, xs: list[str], ys: list[str], texts: list[str]) -> Table:
    columns = [Column.new(f"x{n}", ColumnRole.X, [1.0]) for n in xs]
    columns += [Column.new(n, ColumnRole.Y, [1.0]) for n in ys]
    columns += [Column.new(f"t{n}", ColumnRole.TEXT, ["a"]) for n in texts]
    return Table(name, columns)


@given(NAMES, NAMES, NAMES, NAMES, NAMES, NAMES)
def test_every_column_is_listed_with_how_it_was_matched(
    x1: list[str], y1: list[str], t1: list[str], x2: list[str], y2: list[str], t2: list[str]
) -> None:
    old, new = simple("Old", x1, y1, t1), simple("New", x2, y2, t2)
    matches = match_tables(old, new)
    assert [m.item.id for m in matches] == [c.id for c in old.columns]
    used = [m.target.id for m in matches if m.target]
    assert len(set(used)) == len(used)
    theirs = {c.name for c in new.columns}
    for m in matches:
        assert (m.target is None) == (m.how is How.NONE)
        if m.item.name in theirs:
            assert m.target and m.target.name == m.item.name and m.how is How.NAME
        elif m.target:
            assert m.how is How.PLACE and m.target.kind is m.item.kind
            assert m.target.name not in {c.name for c in old.columns}
        else:  # nothing of its kind is left
            free = [i for i in table_items(new) if i.kind is m.item.kind and i.id not in used]
            assert not free


def test_series_match_by_their_full_name() -> None:
    old = two_way("Old", ("Male", "Female"), ("WT", "KO"))
    new = two_way("New", ("Female", "Male"), ("KO", "WT"))
    for m in match_tables(old, new):
        assert m.target and m.target.name == m.item.name and m.how is How.NAME


def test_an_error_column_goes_with_its_series() -> None:
    def table(name: str, pairs: list[tuple[str, str]]) -> Table:
        columns = []
        for y, error in pairs:
            columns.append(Column.new(y, ColumnRole.Y, [1.0]))
            columns.append(Column.new(error, ColumnRole.ERROR, [1.0]))
        return Table(name, columns)

    old = table("Old", [("A", "sd a"), ("B", "sd b")])
    new = table("New", [("B", "s1"), ("A", "s2")])
    found = {m.item.name: m.target.name for m in match_tables(old, new) if m.target}
    assert found == {"A": "A", "B": "B", "sd a": "s2", "sd b": "s1"}


def test_labels_keep_the_ids_of_the_copy() -> None:
    """The label of a calculated value names a column by its id."""
    doc = sample("figure").build()
    table = doc.tables[0]
    doc.execute(duplicate_table(doc, table.id))
    new = doc.tables[1]
    [copy] = doc.graphs_of(new.id)
    key = keyed(Names.of(new, doc.analyses_of(new.id)[0]))
    assert {r.column for r in copy.value_refs} == {key(new.replicate_groups[0].name)}
