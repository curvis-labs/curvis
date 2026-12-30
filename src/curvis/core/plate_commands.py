"""Commands for plates and saved plate layouts (SPEC.md, Plate layouts).

A plate and its table change together: :class:`SetPlate` puts a changed plate in the document
and fills the table from it, as one undo step. The columns that the plate fills are always the
first ones of the table, and no other command changes them (see
:data:`curvis.core.commands.FROM_PLATE`). Columns that were added to the table stay, and
their values follow the sample of their row.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from curvis.core.commands import (
    Command,
    CommandError,
    _check_layout,
    _follow_references,
    _get_table,
    _Layout,
    _mark_deleted_references,
    _references,
)
from curvis.data import Column, ReplicateGroup, Table, full_name
from curvis.data.names import name_key, unique_name
from curvis.data.plate import Filled, Plate, PlateLayout, filled, linked, moved_rows

if TYPE_CHECKING:
    from curvis.core.calculations import Calculation
    from curvis.core.document import Document

MAX_LAYOUTS = 100
MAX_LAYOUT_NAME = 60


def _plate_part(
    plate: Plate, held: Filled, taken_columns: Sequence[str], taken_groups: Sequence[str]
) -> tuple[list[Column], list[ReplicateGroup]]:
    """The columns and groups that ``plate`` (with its links) puts in its table, beside
    others with the names ``taken_columns`` (full names) and ``taken_groups``."""
    names = list(taken_columns)
    group_names = list(taken_groups)
    groups = {}
    for g in held.groups:
        name = unique_name(g.name, group_names)
        group_names.append(name)
        groups[g.key] = ReplicateGroup(name, id=plate.links[f"group:{g.key}"])
    columns = []
    for c in held.columns:
        name = unique_name(c.name, names)
        names.append(name)
        columns.append(
            Column(
                name,
                c.role,
                Column.new(c.name, c.role, c.values).values,
                c.unit,
                group_id=None if c.group is None else groups[c.group].id,
                id=plate.links[c.key],
                excluded=c.excluded,
            )
        )
    return columns, list(groups.values())


def plate_table(name: str, plate: Plate) -> Table:
    """A new table filled by ``plate``."""
    plate = linked(plate)
    columns, groups = _plate_part(plate, filled(plate), (), ())
    return Table(name, columns, groups, plate=plate)


def _moved_values(values: npt.NDArray[Any], rows: Sequence[int | None]) -> npt.NDArray[Any]:
    """``values`` with row ``rows[i]`` in row ``i`` (None: missing)."""
    text = values.dtype == object
    out = np.empty(len(rows), dtype=object) if text else np.full(len(rows), np.nan)
    at = [(i, r) for i, r in enumerate(rows) if r is not None]
    if at:
        to, source = np.array(at).T
        out[to] = values[source]
    out.flags.writeable = False
    return out


def _filled_rows(column: Column) -> set[int]:
    if column.role.is_numeric:
        return set(np.flatnonzero(~np.isnan(column.values)).tolist())
    return {r for r, v in enumerate(column.values) if v}


class SetPlate(Command):
    """Give the table ``table_id``, which has a plate, the changed ``plate``."""

    def __init__(self, table_id: str, plate: Plate, summary: str) -> None:
        self.table_id = table_id
        self.plate = plate
        self.dropped = 0
        """How many values typed in other columns of the table went with their rows (after
        ``do``)."""
        self._summary = summary
        self._linked: Plate | None = None
        self._old_plate: Plate | None = None
        self._before: _Layout | None = None
        self._old_values: list[tuple[Column, npt.NDArray[Any], frozenset[int]]] = []
        self._calculations: list[Calculation] = []
        self._touched: tuple[str, ...] = (table_id,)

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        old = table.plate
        if old is None:
            raise CommandError("This table has no plate.")
        if self._linked is None:  # a redo gives the same ids
            self._linked = linked(self.plate, old)
        plate = self._linked
        was, now = filled(old), filled(plate)
        rows = moved_rows(was, now)
        own = table.plate_columns
        own_ids = {c.id for c in own}
        others = [c for c in table.columns if c.id not in own_ids]
        own_groups = {c.group_id for c in own}
        other_groups = [g for g in table.replicate_groups if g.id not in own_groups]
        columns, groups = _plate_part(
            plate, now, [full_name(table, c) for c in others], [g.name for g in other_groups]
        )
        references = _references(doc, self.table_id)
        before = _Layout.capture(table)
        old_values = [(c, c.values, c.excluded) for c in others]
        table.columns = [*columns, *others]
        table.replicate_groups = [*groups, *other_groups]
        _check_layout(table, before)

        self._before, self._old_plate, self._old_values = before, old, old_values
        table.plate = plate
        touched = self._changed(own, columns)
        self.dropped = 0
        if rows != list(range(was.n_rows)):
            kept = {r for r in rows if r is not None}
            for c in others:
                if not doc.is_calculated(c.id):
                    self.dropped += len(_filled_rows(c) - kept)
                excluded = c.excluded
                c.values = _moved_values(c.values, rows)
                c.excluded = frozenset(i for i, r in enumerate(rows) if r in excluded)
                touched.append(c.id)
        self._touched = (self.table_id, *touched)
        self._calculations = doc.calculations
        gone = own_ids - {c.id for c in columns}
        _mark_deleted_references(doc, self.table_id, references, gone)
        _follow_references(doc, self.table_id, references)

    @staticmethod
    def _changed(old: Sequence[Column], new: Sequence[Column]) -> list[str]:
        """The ids of the plate's columns that are new, gone or not as they were."""
        before, after = {c.id: c for c in old}, {c.id: c for c in new}
        return [
            i
            for i in dict.fromkeys([*before, *after])
            if i not in before or i not in after or before[i] != after[i]
        ]

    def undo(self, doc: Document) -> None:
        assert self._before is not None
        table = doc.table(self.table_id)
        self._before.restore(table)
        table.plate = self._old_plate
        for column, values, excluded in self._old_values:
            column.values, column.excluded = values, excluded
        doc.calculations = self._calculations

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return self._touched


# --- saved plate layouts ------------------------------------------------------------------


class SetPlateLayout(Command):
    """Store ``layout`` in the project (adding it, or replacing the one with the same id).

    With ``remove=True`` the layout with that id is removed instead.
    """

    def __init__(self, layout: PlateLayout, summary: str, remove: bool = False) -> None:
        self.layout = layout
        self.remove = remove
        self._summary = summary
        self._old: list[PlateLayout] = []

    def do(self, doc: Document) -> None:
        layouts = list(doc.plate_layouts)
        at = next((i for i, x in enumerate(layouts) if x.id == self.layout.id), None)
        if self.remove:
            if at is None:
                raise CommandError("There is no such plate layout.")
            del layouts[at]
        elif at is not None:
            layouts[at] = self.layout
        elif len(layouts) >= MAX_LAYOUTS:
            raise CommandError(f"A project can keep at most {MAX_LAYOUTS} plate layouts.")
        else:
            layouts.append(self.layout)
        self._old = doc.plate_layouts
        doc.plate_layouts = layouts

    def undo(self, doc: Document) -> None:
        doc.plate_layouts = self._old

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return ()


def find_layout(layouts: Sequence[PlateLayout], name: str) -> PlateLayout | None:
    """The layout called ``name`` (ignoring case), or None."""
    key = name_key(name)
    return next((x for x in layouts if name_key(x.name) == key), None)


def layout_name_problem(name: str) -> str | None:
    """Why a layout cannot be called ``name``, or None."""
    if not name.strip():
        return "Enter a name."
    if len(name.strip()) > MAX_LAYOUT_NAME:
        return f"A plate layout name can have at most {MAX_LAYOUT_NAME} characters."
    return None


def save_layout(doc: Document, layout: PlateLayout) -> Command:
    """A command that saves ``layout`` in the project, replacing one of the same name: the
    caller asks first."""
    problem = layout_name_problem(layout.name)
    if problem is not None:
        raise CommandError(problem)
    old = find_layout(doc.plate_layouts, layout.name)
    if old is not None:
        return SetPlateLayout(replace(layout, id=old.id), f"Replace plate layout '{layout.name}'")
    return SetPlateLayout(layout, f"Save plate layout '{layout.name}'")


def rename_layout(doc: Document, layout_id: str, name: str) -> Command:
    """A command that renames a layout of the project."""
    old = next((x for x in doc.plate_layouts if x.id == layout_id), None)
    if old is None:
        raise CommandError("There is no such plate layout.")
    problem = layout_name_problem(name)
    if problem is not None:
        raise CommandError(problem)
    name = name.strip()
    other = find_layout([x for x in doc.plate_layouts if x.id != layout_id], name)
    if other is not None:
        raise CommandError(f"There is already a plate layout called '{other.name}'.")
    return SetPlateLayout(replace(old, name=name), f"Rename plate layout '{old.name}' to '{name}'")


def remove_layout(doc: Document, layout_id: str) -> Command:
    """A command that deletes a layout of the project. Plates keep what they have."""
    old = next((x for x in doc.plate_layouts if x.id == layout_id), None)
    if old is None:
        raise CommandError("There is no such plate layout.")
    return SetPlateLayout(old, f"Delete plate layout '{old.name}'", remove=True)
