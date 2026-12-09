"""Commands for Match style and the styles saved in a project.

*Match* changes all the ticked graphs in one undo step (:func:`match_graphs`). Saving,
renaming, editing and deleting a project's style are undoable too (:class:`SetStyle`).
Styles kept in the Settings are not part of the document and save like other settings.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from curvis.charts.spec import ChartSpec
from curvis.charts.style import (
    MAX_STYLE_NAME,
    MAX_STYLES,
    GraphStyle,
    SavedStyle,
    find_style,
    style_name_problem,
)
from curvis.core.commands import Command, CommandError, CommandGroup
from curvis.core.graph_commands import SetGraph

if TYPE_CHECKING:
    from curvis.core.document import Document


class SetStyle(Command):
    """Store ``style`` in the project (adding it, or replacing the one with the same id).

    With ``remove=True`` the style with that id is removed instead.
    """

    def __init__(self, style: SavedStyle, summary: str, remove: bool = False) -> None:
        self.style = style
        self.remove = remove
        self._summary = summary
        self._old: SavedStyle | None = None
        self._at = 0

    def do(self, doc: Document) -> None:
        index = next((i for i, s in enumerate(doc.styles) if s.id == self.style.id), None)
        if self.remove and index is None:
            raise CommandError("There is no such style.")
        if not self.remove and index is None and len(doc.styles) >= MAX_STYLES:
            raise CommandError(f"A project can keep at most {MAX_STYLES} styles.")
        self._old = doc.styles[index] if index is not None else None
        styles = list(doc.styles)
        if self.remove:
            assert index is not None
            del styles[index]
        elif index is None:
            styles.append(self.style)
        else:
            styles[index] = self.style
        self._at = index if index is not None else len(styles) - 1
        doc.styles = styles

    def undo(self, doc: Document) -> None:
        styles = list(doc.styles)
        if self._old is None:
            del styles[self._at]
        elif self.remove:
            styles.insert(self._at, self._old)
        else:
            styles[self._at] = self._old
        doc.styles = styles

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return ()


def _clean(name: str) -> str:
    return " ".join(name.split())


def save_style(doc: Document, name: str, style: GraphStyle) -> Command:
    """A command that saves ``style`` in the project as ``name``, replacing a style of
    that name (ignoring case): the caller asks first."""
    name = _clean(name)
    problem = style_name_problem(name, [s.name for s in doc.styles])
    if problem is not None:
        raise CommandError(problem)
    old = find_style(doc.styles, name)
    if old is not None:
        return SetStyle(replace(old, name=name, style=style), f"Replace style '{name}'")
    return SetStyle(SavedStyle(name, style), f"Save style '{name}'")


def add_style(doc: Document, saved: SavedStyle) -> Command:
    """A command that adds ``saved`` (e.g. imported) to the project, replacing a style of
    the same name."""
    old = find_style(doc.styles, saved.name)
    if old is not None:
        return SetStyle(replace(saved, id=old.id), f"Replace style '{saved.name}'")
    return SetStyle(saved, f"Import style '{saved.name}'")


def edit_style(doc: Document, style_id: str, style: GraphStyle) -> Command:
    """A command that changes the look the project's style ``style_id`` holds. Graphs
    that matched it earlier do not change."""
    try:
        old = doc.style(style_id)
    except KeyError:
        raise CommandError("There is no such style.") from None
    return SetStyle(replace(old, style=style), f"Edit style '{old.name}'")


def rename_style(doc: Document, style_id: str, name: str) -> Command:
    """A command that renames the project's style ``style_id``; a name another style of
    the project has (ignoring case) is refused."""
    try:
        old = doc.style(style_id)
    except KeyError:
        raise CommandError("There is no such style.") from None
    name = _clean(name)
    if not name:
        raise CommandError("A style needs a name.")
    if len(name) > MAX_STYLE_NAME:
        raise CommandError(f"A style name can have at most {MAX_STYLE_NAME} characters.")
    other = find_style([s for s in doc.styles if s.id != style_id], name)
    if other is not None:
        raise CommandError(f"There is already a style called '{other.name}'.")
    return SetStyle(replace(old, name=name), f"Rename style '{old.name}' to '{name}'")


def remove_style(doc: Document, style_id: str) -> Command:
    """A command that deletes the project's style ``style_id``. Graphs that matched it
    earlier do not change."""
    try:
        old = doc.style(style_id)
    except KeyError:
        raise CommandError("There is no such style.") from None
    return SetStyle(old, f"Delete style '{old.name}'", remove=True)


def match_graphs(doc: Document, graphs: Sequence[ChartSpec], source_name: str) -> Command:
    """One undo step that stores the matched ``graphs`` (each replacing the graph with
    its id): "Match style of 3 graphs to XY graph 1"."""
    known = {g.id for g in doc.graphs}
    changed = [g for g in graphs if g.id in known and g != doc.graph(g.id)]
    if not changed:
        raise CommandError("The graphs already look like this.")
    n = len(changed)
    summary = f"Match style of {n} graph{'' if n == 1 else 's'} to {source_name}"
    return CommandGroup(summary, [SetGraph(g, summary) for g in changed])
