"""The small project behind one graph or layout, to put in a Word or PowerPoint document.

It holds the graph (or the layout with its graphs and images), the tables, the analyses whose
results are shown, and what those need in turn (constants, calculated columns, the tables of
values in texts). Nothing else of the project goes along, nor its change log: whoever gets the
document can read what is in it.
Everything keeps its id, and calculated columns stay calculated, so the figure can be edited as
in the project it came from.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace

from curvis.core.calculations import constant_node
from curvis.core.constants import ProjectConstant
from curvis.core.document import Document
from curvis.core.graph_commands import graph_names
from curvis.core.linked_projects import LinkedProject, analyses_shown

type Reads = Callable[[str], Iterable[str]]


def figure_document(
    document: Document,
    figure_id: str,
    reads: Reads,
    global_constants: Sequence[ProjectConstant] = (),
) -> Document:
    """A new document with the graph or layout ``figure_id`` and only what it needs.

    ``reads`` gives the nodes a node of the dependency graph reads
    (:meth:`curvis.core.dependency_graph.DependencyGraph.reads`). It shares the tables of
    ``document``: write it or take a snapshot of it, do not change it.
    """
    layout = next((x for x in document.layouts if x.id == figure_id), None)
    if layout is None:
        graphs = [document.graph(figure_id)]
    else:  # in the order of the project, which numbers their names
        graphs = [g for g in document.graphs if g.id in layout.graph_ids]
    analyses = {a.id: a for a in document.analyses}
    start = constant_node("")
    constants = {start + c.name: c for c in (*global_constants, *document.constants)}

    table_ids = {g.table_id for g in graphs}
    needed: set[str] = set()
    todo = [a for g in graphs for a in analyses_shown(g)]
    todo += [c for table_id in table_ids for c in _columns(document, table_id)]
    if layout is not None:
        todo += [ref.analysis_id for ref in layout.value_refs]
    while todo:
        node = todo.pop()
        if node in needed:
            continue
        needed.add(node)
        todo += reads(node)
        if node in analyses and analyses[node].table_id not in table_ids:
            table_ids.add(analyses[node].table_id)
            todo += _columns(document, analyses[node].table_id)
        constant = constants.get(node)
        if constant is not None and constant.link is not None:
            todo.append(constant.link.analysis_id)

    names = {k: v for t in table_ids for k, v in graph_names(document, t).items()}
    return Document(
        name=layout.name if layout is not None else names[figure_id],
        tables=[t for t in document.tables if t.id in table_ids],
        constants=[replace(c) for node, c in constants.items() if node in needed],
        calculations=[c for c in document.calculations if c.table_id in table_ids],
        analyses=[a for a in document.analyses if a.id in needed],
        graphs=[replace(g, name=names[g.id]) for g in graphs],
        layouts=[layout] if layout is not None else [],
        images=[i for i in document.images if layout is not None and i.id in layout.image_ids],
        linked=[_only(p, table_ids, needed) for p in document.linked if p.table_ids & table_ids],
    )


def _columns(document: Document, table_id: str) -> list[str]:
    return [c.id for c in document.table(table_id).columns]


def _only(project: LinkedProject, table_ids: set[str], needed: set[str]) -> LinkedProject:
    """``project`` with the tables in ``table_ids``, and without the folder it is in."""
    tables = tuple(t for t in project.tables if t.id in table_ids)
    kept = needed | {t.id for t in tables} | {c.id for t in tables for c in t.columns}
    return replace(
        project,
        path="",
        tables=tables,
        constants={a: c for a, c in project.constants.items() if a in needed},
        ids={old: new for old, new in project.ids.items() if new in kept},
    )


__all__ = ("figure_document",)
