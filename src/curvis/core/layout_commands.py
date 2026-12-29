"""Commands for layouts: add, change and remove a page of graphs.

Like a graph, a layout is stored as its definition only
(:class:`~curvis.charts.layout.LayoutSpec`). What its panels draw is the plot data the
graph engine keeps for each graph. A change of several panels at once is one command, so
one undo step.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from curvis.charts.arrange import lined_up_with_others
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import Anchor, Annotation
from curvis.core.commands import Command, CommandError
from curvis.core.graph_commands import annotated, graph_name, without_annotations
from curvis.data.ids import new_id
from curvis.data.names import name_key

if TYPE_CHECKING:
    from curvis.core.document import Document

MAX_LAYOUT_NAME = 80
"""Longest layout name, in characters."""


class SetLayout(Command):
    """Store ``layout`` (adding it, or replacing the one with the same id).

    With ``remove=True`` the layout with that id is removed instead; its graphs stay.
    """

    def __init__(self, layout: LayoutSpec, summary: str, remove: bool = False) -> None:
        self.layout = layout
        self.remove = remove
        self._summary = summary
        self._old: LayoutSpec | None = None
        self._at = 0

    def do(self, doc: Document) -> None:
        new = self.layout
        index = next((i for i, x in enumerate(doc.layouts) if x.id == new.id), None)
        if self.remove and index is None:
            raise CommandError("There is no such layout.")
        if not self.remove:
            known = {g.id for g in doc.graphs}
            if any(graph_id not in known for graph_id in new.graph_ids):
                raise CommandError("A graph of this layout is gone.")
            images = {i.id for i in doc.images}
            if any(image_id not in images for image_id in new.image_ids):
                raise CommandError("An image of this layout is gone.")
        self._old = doc.layouts[index] if index is not None else None
        layouts = list(doc.layouts)
        if self.remove:
            assert index is not None
            del layouts[index]
        elif index is None:
            layouts.append(new)
        else:
            layouts[index] = new
        self._at = index if index is not None else len(layouts) - 1
        doc.layouts = layouts

    def undo(self, doc: Document) -> None:
        layouts = list(doc.layouts)
        if self._old is None:
            del layouts[self._at]
        elif self.remove:
            layouts.insert(self._at, self._old)
        else:
            layouts[self._at] = self._old
        doc.layouts = layouts

    @property
    def adds(self) -> bool:
        """Whether the layout was not in the document before (known once it is done)."""
        return not self.remove and self._old is None

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.layout.id,)


def _layout(doc: Document, layout_id: str) -> LayoutSpec:
    try:
        return doc.layout(layout_id)
    except KeyError:
        raise CommandError("There is no such layout.") from None


def _checked_name(doc: Document, name: str, layout_id: str | None = None) -> str:
    """``name`` without extra spaces, or :class:`CommandError` if a layout cannot have it."""
    name = " ".join(name.split())
    if not name:
        raise CommandError("A layout needs a name.")
    if len(name) > MAX_LAYOUT_NAME:
        raise CommandError(f"A layout name can have at most {MAX_LAYOUT_NAME} characters.")
    for other in doc.layouts:
        if other.id != layout_id and name_key(other.name) == name_key(name):
            raise CommandError(f"There is already a layout called '{other.name}'.")
    return name


def new_layout_name(doc: Document) -> str:
    """The name a new layout gets: "Figure 1", "Figure 2", …, the first one free."""
    taken = {name_key(x.name) for x in doc.layouts}
    n = 1
    while name_key(f"Figure {n}") in taken:
        n += 1
    return f"Figure {n}"


def add_layout(doc: Document, layout: LayoutSpec) -> Command:
    """A command that adds ``layout`` to the document."""
    name = _checked_name(doc, layout.name)
    return SetLayout(replace(layout, name=name), f"Add layout '{name}'")


def rename_layout(doc: Document, layout_id: str, name: str) -> Command:
    """A command that renames a layout. A name another layout has (ignoring case) is
    refused."""
    layout = _layout(doc, layout_id)
    name = _checked_name(doc, name, layout_id)
    if name == layout.name:
        raise CommandError("The layout already has this name.")
    return SetLayout(replace(layout, name=name), f"Rename layout '{layout.name}' to '{name}'")


def remove_layout(doc: Document, layout_id: str) -> Command:
    """A command that deletes a layout. The graphs on it stay in the project."""
    layout = _layout(doc, layout_id)
    return SetLayout(layout, f"Delete layout '{layout.name}'", remove=True)


def change_layout(doc: Document, layout: LayoutSpec, summary: str) -> Command:
    """A command that puts ``layout`` in place of the one with its id: another page size,
    letter style, …"""
    if layout == _layout(doc, layout.id):
        raise CommandError("The layout has not changed.")
    return SetLayout(layout, summary)


def _with_panels(layout: LayoutSpec, panels: Sequence[Panel]) -> LayoutSpec:
    try:
        return layout.with_panels(panels)
    except ValueError as e:
        text = str(e)
        raise CommandError(f"{text[0].upper()}{text[1:]}.") from None


def panel_name(doc: Document, panel: Panel) -> str:
    """The name of the graph or the image of ``panel``; raises ``KeyError`` if it is gone."""
    if panel.image_id:
        return doc.image(panel.image_id).name
    return graph_name(doc, panel.graph_id)


def _panels_name(doc: Document, panels: Sequence[Panel]) -> str:
    if len(panels) != 1:
        return f"{len(panels)} panels"
    try:
        return f"'{panel_name(doc, panels[0])}'"
    except KeyError:
        return "panel"


def add_panels(doc: Document, layout_id: str, panels: Sequence[Panel]) -> Command:
    """A command that puts graphs on a layout."""
    layout = _layout(doc, layout_id)
    if not panels:
        raise CommandError("There is no graph to add.")
    if any(layout.panel(p.id) is not None for p in panels):
        raise CommandError("The panel is already on the layout.")
    new = _with_panels(layout, panels)
    return SetLayout(new, f"Add {_panels_name(doc, panels)} to '{layout.name}'")


def set_panels(
    doc: Document, layout_id: str, panels: Sequence[Panel], verb: str = "Change"
) -> Command:
    """A command that puts each of ``panels`` in place of the one with its id. ``verb`` says
    how they are changed ("Move", "Resize", "Align", …)."""
    layout = _layout(doc, layout_id)
    if any(layout.panel(p.id) is None for p in panels):
        raise CommandError("There is no such panel.")
    changed = [p for p in panels if layout.panel(p.id) != p]
    if not changed:
        raise CommandError("Nothing has changed.")
    # What is named is what was picked: aligning three panels can leave one where it was.
    name = _panels_name(doc, panels)
    return SetLayout(_with_panels(layout, changed), f"{verb} {name} on '{layout.name}'")


def remove_panels(doc: Document, layout_id: str, panel_ids: Collection[str]) -> Command:
    """A command that takes panels off a layout. Their graphs stay in the project."""
    layout = _layout(doc, layout_id)
    gone = [p for p in layout.panels if p.id in panel_ids]
    if not gone or len(gone) < len(set(panel_ids)):
        raise CommandError("There is no such panel.")
    summary = f"Remove {_panels_name(doc, gone)} from '{layout.name}'"
    return SetLayout(layout.without_panels(panel_ids), summary)


def letter_panels(
    doc: Document, layout_id: str, panel_ids: Collection[str], lettered: bool
) -> Command:
    """A command that gives panels a letter, or leaves them out of the letters."""
    layout = _layout(doc, layout_id)
    changed = [
        replace(p, lettered=lettered)
        for p in layout.panels
        if p.id in panel_ids and p.lettered is not lettered
    ]
    if not changed:
        raise CommandError("Nothing has changed.")
    verb = "Letter" if lettered else "Leave out the letter of"
    return SetLayout(
        _with_panels(layout, changed), f"{verb} {_panels_name(doc, changed)} on '{layout.name}'"
    )


def line_up_panels(doc: Document, layout_id: str, panel_ids: Collection[str], on: bool) -> Command:
    """A command that lines up the plots of panels with each other, or leaves them out of
    those they were lined up with. A graph is lined up with one set of others at a time."""
    layout = _layout(doc, layout_id)
    chosen = [p for p in layout.panels if p.id in panel_ids and p.graph_id]
    if on:
        if len(chosen) < 2:
            raise CommandError("Two or more graphs are needed to line up their plots.")
        if lined_up_with_others(layout, [p.id for p in chosen]):
            raise CommandError("Nothing has changed.")
    group = new_id() if on else ""
    new = {p.id: replace(p, line_up=group) for p in chosen if p.line_up != group}
    # Who is left alone is lined up with nobody.
    after = [new.get(p.id, p) for p in layout.panels]
    groups = [p.line_up for p in after]
    new |= {
        p.id: replace(p, line_up="") for p in after if p.line_up and groups.count(p.line_up) < 2
    }
    if not new:
        raise CommandError("Nothing has changed.")
    verb = "Line up the plots of" if on else "Stop lining up"
    return SetLayout(
        _with_panels(layout, list(new.values())),
        f"{verb} {_panels_name(doc, chosen)} on '{layout.name}'",
    )


def reset_letters(doc: Document, layout_id: str, panel_ids: Collection[str]) -> Command:
    """A command that puts letters that were moved back in the corners of their panels."""
    layout = _layout(doc, layout_id)
    changed = [
        replace(p, letter_x=0.0, letter_y=0.0)
        for p in layout.panels
        if p.id in panel_ids and p.letter_moved
    ]
    if not changed:
        raise CommandError("Nothing has changed.")
    what = "letter" if len(changed) == 1 else "letters"
    return SetLayout(
        _with_panels(layout, changed),
        f"Put back the {what} of {_panels_name(doc, changed)} on '{layout.name}'",
    )


# --- annotations -------------------------------------------------------------------------


def set_layout_annotations(
    doc: Document, layout_id: str, annotations: Sequence[Annotation], verb: str = "Change"
) -> Command:
    """A command that adds ``annotations`` to a layout, or puts each in place of the one with
    its id (as :func:`~curvis.core.graph_commands.set_annotations` for a graph)."""
    from curvis.charts.page import page_spec, with_page_spec

    layout = _layout(doc, layout_id)
    if any(a.anchor is not Anchor.PAGE or a.kind.across is not None for a in annotations):
        raise CommandError("An annotation on a layout is anchored to the page.")
    spec, summary = annotated(page_spec(layout), annotations, verb)
    return SetLayout(with_page_spec(layout, spec), f"{summary} on '{layout.name}'")


def delete_layout_annotations(
    doc: Document, layout_id: str, annotation_ids: Sequence[str]
) -> Command:
    """A command that deletes annotations of a layout."""
    from curvis.charts.page import page_spec, with_page_spec

    layout = _layout(doc, layout_id)
    spec, summary = without_annotations(page_spec(layout), annotation_ids)
    return SetLayout(with_page_spec(layout, spec), f"{summary} from '{layout.name}'")


def layouts_anchored_on(doc: Document, analysis_ids: Collection[str]) -> list[LayoutSpec]:
    """The layouts whose annotations take values from the analyses ``analysis_ids``."""
    return [x for x in doc.layouts if any(r.analysis_id in analysis_ids for r in x.value_refs)]
