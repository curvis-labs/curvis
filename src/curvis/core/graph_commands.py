"""Commands for graphs: add, change and remove a chart spec.

Like analyses, the commands store only the definition (the spec). What a graph draws
is derived: the graph engine (:mod:`curvis.compute.graph_engine`) computes it after the
command and whenever the data or the fits it shows change.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from curvis.charts.richtext import TextSpan, plain_text
from curvis.charts.spec import (
    Anchor,
    Annotation,
    AnnotationKind,
    ChartFamily,
    ChartSpec,
    annotation_problem,
)
from curvis.core.commands import Command, CommandError
from curvis.data.names import name_key

if TYPE_CHECKING:
    from curvis.charts.layout import LayoutSpec
    from curvis.core.document import Document


class SetGraph(Command):
    """Store ``graph`` (adding it, or replacing the one with the same id).

    With ``remove=True`` the graph with that id is removed instead, also from the layouts
    that show it.
    """

    def __init__(self, graph: ChartSpec, summary: str, remove: bool = False) -> None:
        self.graph = graph
        self.remove = remove
        self._summary = summary
        self._old: ChartSpec | None = None
        self._at = 0
        self._layouts: list[LayoutSpec] = []

    def do(self, doc: Document) -> None:
        new = self.graph
        index = next((i for i, g in enumerate(doc.graphs) if g.id == new.id), None)
        if self.remove:
            if index is None:
                raise CommandError("There is no such graph.")
        else:
            try:
                doc.table(new.table_id)
            except KeyError:
                raise CommandError("The table of this graph is gone.") from None
        self._old = doc.graphs[index] if index is not None else None
        graphs = list(doc.graphs)
        if self.remove:
            assert index is not None
            del graphs[index]
            self._layouts = doc.layouts
            doc.layouts = [x.without_graphs({new.id}) for x in doc.layouts]
        elif index is None:
            graphs.append(new)
        else:
            graphs[index] = new
        self._at = index if index is not None else len(graphs) - 1
        doc.graphs = graphs

    def undo(self, doc: Document) -> None:
        graphs = list(doc.graphs)
        if self._old is None:
            del graphs[self._at]
        elif self.remove:
            graphs.insert(self._at, self._old)
            doc.layouts = self._layouts
        else:
            graphs[self._at] = self._old
        doc.graphs = graphs

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.graph.id,)


def _family(graph: ChartSpec) -> str:
    """What the change log calls ``graph``: "bar graph", "heat map"."""
    if graph.family is ChartFamily.HEAT_MAP:
        return graph.variant.label.lower()
    name = "XY" if graph.family is ChartFamily.XY else graph.family.label.lower()
    return f"{name} graph"


def add_graph(doc: Document, graph: ChartSpec) -> Command:
    """A command that adds ``graph`` to the document."""
    try:
        table = doc.table(graph.table_id).name
    except KeyError:
        table = "?"
    return SetGraph(graph, f"Plot '{table}': {_family(graph)}")


def edit_graph(doc: Document, graph: ChartSpec, summary: str = "Format graph") -> Command:
    """A command that replaces the graph with ``graph.id`` by ``graph``."""
    try:
        doc.graph(graph.id)
    except KeyError:
        raise CommandError("There is no such graph.") from None
    return SetGraph(graph, summary)


def remove_graph(doc: Document, graph_id: str) -> Command:
    """A command that removes the graph ``graph_id``."""
    try:
        graph = doc.graph(graph_id)
    except KeyError:
        raise CommandError("There is no such graph.") from None
    return SetGraph(graph, f"Delete {_family(graph)}", remove=True)


MAX_GRAPH_NAME = 80
"""Longest graph name, in characters."""


def default_graph_names(graphs: list[ChartSpec]) -> dict[str, str]:
    """The name each of ``graphs`` (the graphs of one table, in order) has until it is
    renamed: its family and number, e.g. "Bar graph", "Bar graph 2". A renamed graph
    still counts, so renaming one never changes the others' names."""
    counts: dict[str, int] = {}
    names: dict[str, str] = {}
    for graph in graphs:
        heat = graph.family is ChartFamily.HEAT_MAP
        family = graph.variant.label if heat else f"{graph.family.label} graph"
        counts[family] = counts.get(family, 0) + 1
        number = f" {counts[family]}" if counts[family] > 1 else ""
        names[graph.id] = f"{family}{number}"
    return names


def graph_names(doc: Document, table_id: str) -> dict[str, str]:
    """The name of each graph of the table ``table_id``: its own, or its default."""
    graphs = doc.graphs_of(table_id)
    defaults = default_graph_names(graphs)
    return {g.id: g.name or defaults[g.id] for g in graphs}


def graph_name(doc: Document, graph_id: str) -> str:
    """The name of the graph ``graph_id`` (see :func:`graph_names`)."""
    graph = doc.graph(graph_id)
    return graph_names(doc, graph.table_id)[graph_id]


def rename_graph(doc: Document, graph_id: str, name: str) -> Command:
    """A command that renames the graph ``graph_id``. A blank name gives the graph its
    default name back; a name another graph of the same table has (ignoring case) is
    refused."""
    try:
        graph = doc.graph(graph_id)
    except KeyError:
        raise CommandError("There is no such graph.") from None
    name = " ".join(name.split())
    if len(name) > MAX_GRAPH_NAME:
        raise CommandError(f"A graph name can have at most {MAX_GRAPH_NAME} characters.")
    defaults = default_graph_names(doc.graphs_of(graph.table_id))
    if name == defaults[graph_id]:
        name = ""
    if name:
        names = graph_names(doc, graph.table_id)
        key = name_key(name)
        for other_id, other in names.items():
            if other_id != graph_id and name_key(other) == key:
                raise CommandError(f"There is already a graph called '{other}'.")
    if name == graph.name:
        raise CommandError("The graph already has this name.")
    old = graph_names(doc, graph.table_id)[graph_id]
    new = name or defaults[graph_id]
    return SetGraph(replace(graph, name=name), f"Rename graph '{old}' to '{new}'")


def set_series_visible(doc: Document, graph_id: str, source: str, visible: bool) -> Command:
    """A command that shows or hides one series of a graph (a legend click)."""
    try:
        graph = doc.graph(graph_id)
        changed = graph.with_series_visible(source, visible)
    except KeyError:
        raise CommandError("There is no such series.") from None
    name = _series_name(doc, graph, source)
    verb = "Show" if visible else "Hide"
    return SetGraph(changed, f"{verb} series '{name}'")


def set_legend_label(
    doc: Document, graph_id: str, source: str, text: str, spans: tuple[TextSpan, ...] = ()
) -> Command:
    """A command that labels the legend entry of the series ``source`` (on a grouped graph,
    of every series of its colour) ``text``, with formatted parts ``spans``. A blank text
    gives the entry the name in the table back."""
    from curvis.charts.builder import legend_items
    from curvis.charts.legend_labels import label_runs, with_legend_label

    try:
        graph = doc.graph(graph_id)
        items = legend_items(graph, doc.table(graph.table_id))
    except KeyError:
        raise CommandError("There is no such graph.") from None
    index = next((i for i, (sources, _name) in enumerate(items) if source in sources), None)
    if index is None:
        raise CommandError("There is no such series.")
    changed = with_legend_label(graph, items, index, text, spans)
    old = label_runs(graph, items)[index]
    new = label_runs(changed, items)[index]
    if new == old:
        raise CommandError("The legend already has this label.")
    before, after = plain_text(old), plain_text(new)
    if before == after:
        return SetGraph(changed, f"Format legend label '{after}'")
    return SetGraph(changed, f"Change legend label '{before}' to '{after}'")


SHOWN_TEXT = 40
"""Longest annotation text a summary quotes, in characters."""


def annotation_name(annotation: Annotation) -> str:
    """What a summary or a list calls ``annotation``: "arrow", "line at Y",
    "text 'Peak'"."""
    if annotation.kind is not AnnotationKind.TEXT:
        return annotation.kind.noun
    text = " ".join(annotation.shown_text.split())
    return f"text '{text if len(text) <= SHOWN_TEXT else text[: SHOWN_TEXT - 1] + '…'}'"


def set_annotation(
    doc: Document, graph_id: str, annotation: Annotation, verb: str = "Change"
) -> Command:
    """:func:`set_annotations` for one annotation."""
    return set_annotations(doc, graph_id, (annotation,), verb)


def set_annotations(
    doc: Document, graph_id: str, annotations: Sequence[Annotation], verb: str = "Change"
) -> Command:
    """A command that adds ``annotations`` to the graph, or puts each in place of the one
    with its id. ``verb`` says how they are changed ("Move", "Resize", …)."""
    try:
        graph = doc.graph(graph_id)
    except KeyError:
        raise CommandError("There is no such graph.") from None
    return SetGraph(*annotated(graph, annotations, verb))


def annotated(
    graph: ChartSpec, annotations: Sequence[Annotation], verb: str
) -> tuple[ChartSpec, str]:
    """``graph`` (or what stands in for the page of a layout) with ``annotations`` added or
    changed, and what a summary says about it."""
    changed = graph
    new = [a for a in annotations if graph.annotation(a.id) != a]
    for annotation in new:
        problem = annotation_problem(annotation)
        if problem is not None:
            raise CommandError(f"{problem[0].upper()}{problem[1:]}.")
        changed = changed.with_annotation(annotation)
    if not new:
        raise CommandError(
            "The annotation has not changed."
            if len(annotations) == 1
            else "The annotations have not changed."
        )
    if len(new) > 1:
        return changed, f"{verb} {len(new)} annotations"
    [annotation] = new
    name, old = annotation_name(annotation), graph.annotation(annotation.id)
    if old is None:
        return changed, f"Add {name}"
    if old.anchor is not annotation.anchor and verb == "Change":
        to = "data" if annotation.anchor is Anchor.DATA else "page"
        return changed, f"Anchor {name} to the {to}"
    return changed, f"{verb} {name}"


def delete_annotation(doc: Document, graph_id: str, annotation_id: str) -> Command:
    """:func:`delete_annotations` for one annotation."""
    return delete_annotations(doc, graph_id, (annotation_id,))


def delete_annotations(doc: Document, graph_id: str, annotation_ids: Sequence[str]) -> Command:
    """A command that deletes annotations of a graph."""
    try:
        graph = doc.graph(graph_id)
    except KeyError:
        raise CommandError("There is no such graph.") from None
    return SetGraph(*without_annotations(graph, annotation_ids))


def without_annotations(graph: ChartSpec, annotation_ids: Sequence[str]) -> tuple[ChartSpec, str]:
    """As :func:`annotated`, with annotations taken out."""
    changed = graph
    old = [graph.annotation(annotation_id) for annotation_id in annotation_ids]
    found = [annotation for annotation in old if annotation is not None]
    if not found or len(found) < len(old):
        raise CommandError("There is no such annotation.")
    for annotation in found:
        changed = changed.without_annotation(annotation.id)
    one = len(found) == 1
    name = annotation_name(found[0]) if one else f"{len(found)} annotations"
    return changed, f"Delete {name}"


def _series_name(doc: Document, graph: ChartSpec, source: str) -> str:
    try:
        table = doc.table(graph.table_id)
    except KeyError:
        return source
    for group in table.replicate_groups:
        if group.id == source:
            return group.name
    for column in table.columns:
        if column.id == source:
            return column.name
    return source
