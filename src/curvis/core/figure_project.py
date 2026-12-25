"""The small project behind one graph, to put in a Word or PowerPoint document.

It holds the graph, its table, the analyses whose results the graph shows, and what those need
in turn (constants, calculated columns, the tables of values in texts). Nothing else of the
project goes along, nor its change log: whoever gets the document can read what is in it.
Everything keeps its id, and calculated columns stay calculated, so the graph can be edited as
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
    graph_id: str,
    reads: Reads,
    global_constants: Sequence[ProjectConstant] = (),
) -> Document:
    """A new document with the graph ``graph_id`` and only what it needs.

    ``reads`` gives the nodes a node of the dependency graph reads
    (:meth:`curvis.core.dependency_graph.DependencyGraph.reads`). It shares the tables of
    ``document``: write it or take a snapshot of it, do not change it.
    """
    graph = document.graph(graph_id)
    analyses = {a.id: a for a in document.analyses}
    start = constant_node("")
    constants = {start + c.name: c for c in (*global_constants, *document.constants)}

    table_ids = {graph.table_id}
    needed: set[str] = set()
    todo = [*analyses_shown(graph), *_columns(document, graph.table_id)]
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

    name = graph_names(document, graph.table_id)[graph_id]
    return Document(
        name=name,
        tables=[t for t in document.tables if t.id in table_ids],
        constants=[replace(c) for node, c in constants.items() if node in needed],
        calculations=[c for c in document.calculations if c.table_id in table_ids],
        analyses=[a for a in document.analyses if a.id in needed],
        graphs=[replace(graph, name=name)],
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
