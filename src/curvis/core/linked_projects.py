"""Graphs from other projects (SPEC.md, Layouts): copies of their graphs, with the tables and
analyses they need, that can be updated from the original file.

A :class:`LinkedProject` holds the copied tables. They are kept apart from the project's own
(:attr:`Document.tables <curvis.core.document.Document.tables>`), so they have no tab, their
names clash with nothing, and no command can change them. The copied analyses and graphs are
in the lists of the document, with those of the project itself.

- **Ids.** Everything copied gets a new id, as a project and a copy of it have the same ones.
  :attr:`LinkedProject.ids` remembers which id each had in the original, so that an update
  puts new data in the same place: the panels on layouts and the values in texts stay.
- **Calculated columns** are copied as numbers, and the constants an analysis reads are stored
  with it (:attr:`LinkedProject.constants`). A constant of this project that happens to have
  the same name never changes a result that was copied.
- **An update** (:func:`plan_copy`) brings the data, the analyses, and series, fits and
  comparisons that are new in the original. How a graph looks stays as it is here. A graph
  that is no longer in the original stays as it was.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from curvis.analysis.base import Analysis, params_from_json, params_to_json
from curvis.charts.spec import ChartSpec, spec_from_json, spec_problem, spec_to_json
from curvis.core.commands import Command, CommandError, CommandGroup
from curvis.core.graph_commands import graph_names
from curvis.data import CategoryGroup, Column, ReplicateGroup, Table, new_id

if TYPE_CHECKING:
    from curvis.charts.layout import LayoutSpec, Panel
    from curvis.core.document import Document

type Stamp = tuple[int, int]
"""The modification time (ns) and the size of a file: it is read again when they differ."""

type Constants = Mapping[str, float]


@dataclass(frozen=True)
class LinkedProject:
    """Another project that graphs were copied from. It is replaced as a whole, and its
    tables are never changed in place."""

    name: str
    path: str
    """Where the original was when it was last read."""
    stamp: Stamp
    tables: tuple[Table, ...] = ()
    constants: Mapping[str, Constants] = field(default_factory=dict)
    """By analysis (its id here): the values, by name, of the constants it reads."""
    ids: Mapping[str, str] = field(default_factory=dict)
    """The id here of everything copied so far, by its id in the original."""
    id: str = field(default_factory=new_id)

    @property
    def table_ids(self) -> frozenset[str]:
        return frozenset(t.id for t in self.tables)

    def original_id(self, copied_id: str) -> str | None:
        """What something copied is called in the original."""
        return next((old for old, new in self.ids.items() if new == copied_id), None)


# --- copying -----------------------------------------------------------------------------

_HEX_ID = re.compile(r"[0-9a-f]{32}")
_LABEL_ID = re.compile("\ue000(.+?)\ue001")
"""An id in the stored label of an anchored value (:mod:`curvis.analysis.anchored`)."""
_ID_KEYS = frozenset(
    [
        "id",
        "table_id",
        "source",
        "sources",
        "error_column",
        "analysis_id",
        "inputs",
        "control",
        "a_columns",
        "b_columns",
    ]
)


def _renamed(value: Any, ids: Mapping[str, str], key: str = "") -> Any:
    """``value`` (JSON) with every id in ``ids`` replaced. Ids Curvis made are found wherever
    they are; a readable one only where an id belongs, as it can look like an option."""
    if isinstance(value, dict):
        return {k: _renamed(v, ids, k) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_renamed(v, ids, key) for v in value]
    if not isinstance(value, str):
        return value
    if key in _ID_KEYS and value in ids:
        return ids[value]
    value = _LABEL_ID.sub(lambda m: f"\ue000{ids.get(m[1], m[1])}\ue001", value)
    return _HEX_ID.sub(lambda m: ids.get(m[0], m[0]), value)


def _copied_table(table: Table, ids: dict[str, str]) -> Table:
    def of(old: str) -> str:
        return ids.setdefault(old, new_id())

    def maybe(old: str | None) -> str | None:
        return of(old) if old is not None else None

    columns = []
    for column in table.columns:
        copy = Column(
            name=column.name,
            role=column.role,
            values=column.values.copy(),
            unit=column.unit,
            group_id=maybe(column.group_id),
            category_id=maybe(column.category_id),
            id=of(column.id),
        )
        copy.values.flags.writeable = False
        copy.excluded = column.excluded
        columns.append(copy)
    return Table(
        name=table.name,
        columns=columns,
        replicate_groups=[
            ReplicateGroup(g.name, maybe(g.category_id), of(g.id)) for g in table.replicate_groups
        ],
        category_groups=[CategoryGroup(g.name, of(g.id)) for g in table.category_groups],
        id=of(table.id),
        category_factor=table.category_factor,
    )


def _copied_analysis(analysis: Analysis, ids: Mapping[str, str]) -> Analysis:
    params = _renamed(params_to_json(analysis.params), ids)
    pairing = analysis.pairing
    if pairing is not None:
        pairing = replace(
            pairing,
            a_columns=tuple(ids.get(c, c) for c in pairing.a_columns),
            b_columns=tuple(ids.get(c, c) for c in pairing.b_columns),
        )
    return Analysis(
        type=analysis.type,
        table_id=ids[analysis.table_id],
        inputs=tuple(ids.get(i, i) for i in analysis.inputs),
        params=params_from_json(type(analysis.params), params),
        pairing=pairing,
        id=ids[analysis.id],
    )


def analyses_shown(graph: ChartSpec) -> frozenset[str]:
    """The analyses whose results ``graph`` shows: its fits, comparisons, values in texts, and
    the one it draws."""
    found = {o.analysis_id for o in graph.overlays}
    found |= {r.analysis_id for r in graph.value_refs}
    if graph.comparisons is not None:
        found.add(graph.comparisons.analysis_id)
    if graph.analysis_id is not None:
        found.add(graph.analysis_id)
    return frozenset(found)


def _updated(
    here: ChartSpec, there: ChartSpec, known: Collection[str], lost: Collection[str]
) -> ChartSpec:
    """``here`` with what is new in the original ``there`` (its ids already those of the
    copy). ``known`` was in the original when it was last read; ``lost`` are analyses that
    are not in it any more."""
    sources = {s.source for s in here.series}
    overlaid = {o.analysis_id for o in here.overlays}
    comparisons = here.comparisons
    if comparisons is not None and comparisons.analysis_id in lost:
        comparisons = None
    if comparisons is None and there.comparisons is not None:
        comparisons = there.comparisons if there.comparisons.analysis_id not in known else None
    new = replace(
        here,
        series=(
            *here.series,
            *(s for s in there.series if s.source not in known and s.source not in sources),
        ),
        overlays=(
            *(o for o in here.overlays if o.analysis_id not in lost),
            *(
                o
                for o in there.overlays
                if o.analysis_id not in known and o.analysis_id not in overlaid
            ),
        ),
        comparisons=comparisons,
    )
    return new if spec_problem(new) is None else replace(there, name=here.name)


@dataclass(frozen=True)
class PlannedCopy:
    """What copying or updating graphs puts in the document."""

    project: LinkedProject
    analyses: tuple[Analysis, ...]
    graphs: tuple[ChartSpec, ...]
    """All graphs from this project: those copied before, then the new ones."""
    changed: bool
    """Whether what was copied before gets other data, results or series."""
    missing: tuple[str, ...] = ()
    """The names of graphs that are no longer in the original; they stay as they were."""


def plan_copy(
    doc: Document,
    source: Document,
    constants: Callable[[Analysis], Constants],
    *,
    name: str,
    path: str,
    stamp: Stamp,
    add: Sequence[str] = (),
    project: LinkedProject | None = None,
) -> PlannedCopy:
    """Copy the graphs ``add`` (their ids in ``source``), and bring those copied before from
    the same ``project`` up to date.

    ``source`` is the other project with its calculated columns up to date; it is only read.
    ``constants`` gives the values of the constants an analysis of it reads.
    """
    old = project or LinkedProject(name, path, stamp)
    ids = dict(old.ids)
    known = frozenset(ids.values())
    original = {new: o for o, new in ids.items()}
    there_graphs = {g.id: g for g in source.graphs}
    there_analyses = {a.id: a for a in source.analyses}
    here = [g for g in doc.graphs if g.table_id in old.table_ids]
    old_analyses = {a.id: a for a in doc.analyses if a.table_id in old.table_ids}
    follow = {g.id: original[g.id] for g in here if original.get(g.id) in there_graphs}
    old_tables = {t.id: t for t in old.tables}
    shown_before = {a for g in here for a in analyses_shown(g)}
    lost = {a for a in old_analyses if original.get(a) not in there_analyses}
    fresh = [g for g in dict.fromkeys(add) if g in there_graphs and g not in follow.values()]

    # What the graphs need: in the original as it is now, and as they are here.
    needed = {a for g in (*follow.values(), *fresh) for a in analyses_shown(there_graphs[g])}
    needed |= {original[a] for g in here for a in analyses_shown(g) if a in original}
    analyses = [a for a in source.analyses if a.id in needed]
    table_ids = {there_graphs[g].table_id for g in (*follow.values(), *fresh)}
    table_ids |= {a.table_id for a in analyses}
    tables = [_copied_table(source.table(t), ids) for t in _in_order(source, table_ids)]
    for item_id in (*(a.id for a in analyses), *fresh):
        ids.setdefault(item_id, new_id())
    copied = [_copied_analysis(a, ids) for a in analyses]
    values = {ids[a.id]: dict(constants(a)) for a in analyses}

    def spec(graph_id: str) -> ChartSpec:
        return spec_from_json(_renamed(spec_to_json(there_graphs[graph_id]), ids))

    graphs = [_updated(g, spec(follow[g.id]), known, lost) if g.id in follow else g for g in here]
    for graph_id in fresh:
        graph = there_graphs[graph_id]
        names = graph_names(source, graph.table_id)
        graphs.append(replace(spec(graph_id), name=names[graph_id]))

    # A graph that is gone from the original keeps what it draws.
    left = [g for g in here if g.id not in follow]
    have = {a.id for a in copied}
    for graph in left:
        for a in analyses_shown(graph):
            if a in old_analyses and a not in have:
                have.add(a)
                copied.append(old_analyses[a])
                values[a] = dict(old.constants.get(a, {}))
    drawn = {t.id for t in tables}
    needs = {g.table_id for g in left} | {a.table_id for a in copied}
    tables += [t for t in old.tables if t.id in needs - drawn]

    new = LinkedProject(name, path, stamp, tuple(tables), values, ids, old.id)
    kept = [g for g in graphs if g.id in {h.id for h in here}]
    now_analyses = {a.id: a for a in copied}
    # With graphs added there can be more tables and analyses; those of before are compared.
    changed = bool(here) and (
        any(old_tables.get(t.id) != t for t in tables if not fresh or t.id in old_tables)
        or any(now_analyses.get(i) != a for i, a in old_analyses.items() if i in shown_before)
        or any(values.get(i) != c for i, c in old.constants.items() if i in shown_before)
        or kept != here
    )
    missing = tuple(graph_names(doc, g.table_id)[g.id] for g in left)
    return PlannedCopy(new, tuple(copied), tuple(graphs), changed, missing)


def _in_order(source: Document, table_ids: Collection[str]) -> list[str]:
    return [t.id for t in source.all_tables if t.id in table_ids]


# --- commands ----------------------------------------------------------------------------


class SetLinkedProject(Command):
    """Put ``project`` in the document with its ``analyses`` and ``graphs``, in place of what
    was copied from it before. Without graphs, the project goes, too."""

    def __init__(
        self,
        project: LinkedProject,
        analyses: Sequence[Analysis],
        graphs: Sequence[ChartSpec],
        summary: str,
    ) -> None:
        self.project = project
        self.analyses = tuple(analyses)
        self.graphs = tuple(graphs)
        self._summary = summary
        self._old: tuple[list[LinkedProject], list[Analysis], list[ChartSpec], list[LayoutSpec]] = (
            [],
            [],
            [],
            [],
        )
        self._touched: tuple[str, ...] = ()

    def do(self, doc: Document) -> None:
        self._old = (doc.linked, doc.analyses, doc.graphs, doc.layouts)
        at = next((i for i, p in enumerate(doc.linked) if p.id == self.project.id), None)
        old_tables = doc.linked[at].tables if at is not None else ()
        tables = {t.id for t in old_tables}
        linked = list(doc.linked)
        if at is not None:
            linked[at : at + 1] = [self.project] if self.graphs else []
        elif self.graphs:
            linked.append(self.project)
        new = {g.id: g for g in self.graphs}
        kept = [g for g in doc.graphs if g.table_id not in tables or g.id in new]
        gone = {g.id for g in doc.graphs} - {g.id for g in kept}
        here = {g.id for g in kept}
        doc.linked = linked
        doc.analyses = [a for a in doc.analyses if a.table_id not in tables] + list(self.analyses)
        doc.graphs = [new.get(g.id, g) for g in kept] + [g for g in self.graphs if g.id not in here]
        if gone:
            doc.layouts = [x.without_graphs(gone) for x in doc.layouts]
        nodes: list[str] = []
        for table in (*old_tables, *self.project.tables):
            nodes += [table.id, *(c.id for c in table.columns)]
        nodes += [a.id for a in self.analyses]
        nodes += [*new, *gone]
        self._touched = tuple(dict.fromkeys(nodes))

    def undo(self, doc: Document) -> None:
        doc.linked, doc.analyses, doc.graphs, doc.layouts = self._old

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return self._touched or (self.project.id,)


def copy_graphs(
    doc: Document, plan: PlannedCopy, layout_id: str = "", panels: Sequence[Panel] = ()
) -> Command:
    """A command that puts the graphs of ``plan`` in the document and, with ``panels``, on a
    layout, as one undo step."""
    from curvis.core.layout_commands import SetLayout

    here = {g.id for g in doc.graphs}
    n = sum(1 for g in plan.graphs if g.id not in here)
    if not n:
        raise CommandError("These graphs are in the project already.")
    summary = f"Add {'1 graph' if n == 1 else f'{n} graphs'} from '{plan.project.name}'"
    command: Command = SetLinkedProject(plan.project, plan.analyses, plan.graphs, summary)
    if not panels:
        return command
    try:
        layout = doc.layout(layout_id)
    except KeyError:
        raise CommandError("There is no such layout.") from None
    return CommandGroup(summary, [command, SetLayout(layout.with_panels(panels), summary)])


def update_graphs(doc: Document, plan: PlannedCopy) -> Command:
    """A command that brings the graphs copied from a project up to date."""
    if all(p.id != plan.project.id for p in doc.linked):
        raise CommandError("There are no graphs from this project any more.")
    summary = f"Update the graphs from '{plan.project.name}'"
    return SetLinkedProject(plan.project, plan.analyses, plan.graphs, summary)


def left_without(
    doc: Document, graph_id: str
) -> tuple[LinkedProject, list[Analysis], list[ChartSpec]]:
    """What is still needed of a linked project without the graph ``graph_id``."""
    project = doc.linked_of(doc.graph(graph_id).table_id)
    if project is None:
        raise CommandError("This graph belongs to the project itself.")
    graphs = [g for g in doc.graphs if g.table_id in project.table_ids and g.id != graph_id]
    shown = {a for g in graphs for a in analyses_shown(g)}
    analyses = [a for a in doc.analyses if a.table_id in project.table_ids and a.id in shown]
    needed = {g.table_id for g in graphs} | {a.table_id for a in analyses}
    left = replace(
        project,
        tables=tuple(t for t in project.tables if t.id in needed),
        constants={i: c for i, c in project.constants.items() if i in shown},
    )
    return left, analyses, graphs


def remove_copied_graph(doc: Document, graph_id: str) -> Command:
    """A command that deletes a graph copied from another project, with the tables and
    analyses that only it needs, also from the layouts. The original is not touched."""
    try:
        graph = doc.graph(graph_id)
        name = graph_names(doc, graph.table_id)[graph_id]
    except KeyError:
        raise CommandError("There is no such graph.") from None
    left, analyses, graphs = left_without(doc, graph_id)
    return SetLinkedProject(left, analyses, graphs, f"Delete graph '{name}' from '{left.name}'")
