"""Commands: the only way to change a document.

Every command validates its inputs in ``do()`` before it changes anything, so a
rejected command (:class:`CommandError`) leaves the document untouched. Commands keep
whatever ``undo()`` needs, and ``do()`` after ``undo()`` replays the same change with
the same ids.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from curvis.data import (
    CategoryGroup,
    CellValue,
    Column,
    ColumnRole,
    ReplicateGroup,
    Table,
    layout_error,
    name_error,
    new_id,
    normalized_order,
)
from curvis.data.column import coerce_cell, convert_values, role_problem, with_cells
from curvis.data.layout import (
    FULL_NAME_SEPARATOR,
    column_by_full_name,
    column_category,
    full_name,
    resolve_reference,
)
from curvis.data.names import name_key, unique_name

if TYPE_CHECKING:
    from curvis.analysis.base import Analysis
    from curvis.charts.layout import LayoutSpec
    from curvis.charts.spec import ChartSpec
    from curvis.core.calculations import Calculation
    from curvis.core.document import Document


class CommandError(ValueError):
    """A command cannot run with the given inputs. The document was not changed."""


class Command(ABC):
    """Base class for all document changes."""

    @abstractmethod
    def do(self, doc: Document) -> None:
        """Apply the change. Raise :class:`CommandError` before changing anything if invalid."""

    @abstractmethod
    def undo(self, doc: Document) -> None:
        """Revert the change made by the last ``do()``."""

    @property
    @abstractmethod
    def summary(self) -> str:
        """Short, plain-English description, e.g. "Rename column 'A' to 'Dose'"."""

    @property
    @abstractmethod
    def touched_nodes(self) -> tuple[str, ...]:
        """Ids of the tables and columns whose content the command changes.

        The same for do, undo and redo; valid after the first ``do()``. Used to find
        stale nodes in the dependency graph. The table id is always included, so a node
        that reads a whole table goes stale on any change to it.
        """

    @property
    def command_type(self) -> str:
        """Name of the command type, used in the change log."""
        return type(self).__name__


# --- helpers -----------------------------------------------------------------------


FROM_ANOTHER_PROJECT = "This table is from another project. Change it there."


def _get_table(doc: Document, table_id: str) -> Table:
    if doc.linked_of(table_id) is not None:
        raise CommandError(FROM_ANOTHER_PROJECT)
    try:
        return doc.table(table_id)
    except KeyError:
        raise CommandError(f"There is no table with id {table_id!r}.") from None


FROM_PLATE = "This column comes from the plate. Change it on the plate."
"""The columns that a plate fills, and the rows of its table, change only with the plate
(:mod:`curvis.core.plate_commands`)."""
ROWS_FROM_PLATE = "The rows of this table come from the plate, so it cannot get more of them."
BEFORE_PLATE = "The columns of the plate come first. Put other columns to the right of them."


def _check_not_from_plate(table: Table, *columns: Column) -> None:
    if any(table.from_plate(c.id) for c in columns):
        raise CommandError(FROM_PLATE)


type _PlatePart = list[tuple[Any, ...]]


def _plate_part(table: Table) -> _PlatePart:
    """How the plate's columns stand in ``table``, which layout commands must not change."""
    if table.plate is None:
        return []
    ids = set(table.plate.links.values())
    groups = {g.id: (g.name, g.category_id) for g in table.replicate_groups}
    return [
        (i, c.id, c.name, c.group_id, c.category_id, groups.get(c.group_id or ""))
        for i, c in enumerate(table.columns)
        if c.id in ids or c.group_id in ids
    ]


def _get_column(table: Table, column_id: str) -> Column:
    try:
        return table.column(column_id)
    except KeyError:
        raise CommandError(f"Table '{table.name}' has no column with id {column_id!r}.") from None


def _check_name(name: str, taken: Sequence[str], kind: str) -> None:
    """Names must not be blank and must be unique, ignoring case."""
    if not name.strip():
        raise CommandError(f"A {kind} name cannot be blank.")
    key = name_key(name)
    existing = next((t for t in taken if name_key(t) == key), None)
    if existing is not None:
        raise CommandError(f"There is already a {kind} called '{existing}'.")


def _table_nodes(table: Table) -> tuple[str, ...]:
    """The table id followed by the ids of all its columns."""
    return (table.id, *(c.id for c in table.columns))


def _check_insert_index(index: int | None, length: int) -> int:
    if index is None:
        return length
    if not 0 <= index <= length:
        raise CommandError(f"Position {index} is out of range (0 to {length}).")
    return index


@dataclass
class _Layout:
    """Column order, names and group membership of a table, to restore on undo.

    Groups are restored as the same objects, so other references to them stay valid.
    """

    columns: list[Column]
    column_state: list[tuple[str, str | None, str | None]]
    groups: list[ReplicateGroup]
    group_state: list[tuple[str, str | None]]
    categories: list[CategoryGroup]
    category_names: list[str]
    category_factor: str

    @classmethod
    def capture(cls, table: Table) -> _Layout:
        return cls(
            list(table.columns),
            [(c.name, c.group_id, c.category_id) for c in table.columns],
            list(table.replicate_groups),
            [(g.name, g.category_id) for g in table.replicate_groups],
            list(table.category_groups),
            [c.name for c in table.category_groups],
            table.category_factor,
        )

    def restore(self, table: Table) -> None:
        table.columns = list(self.columns)
        for column, state in zip(self.columns, self.column_state, strict=True):
            column.name, column.group_id, column.category_id = state
        table.replicate_groups = list(self.groups)
        for group, (name, category_id) in zip(self.groups, self.group_state, strict=True):
            group.name, group.category_id = name, category_id
        table.category_groups = list(self.categories)
        for category, name in zip(self.categories, self.category_names, strict=True):
            category.name = name
        table.category_factor = self.category_factor


def _drop_empty_groups(table: Table) -> None:
    """Remove replicate groups without columns, then category groups without series."""
    used = {c.group_id for c in table.columns}
    table.replicate_groups = [g for g in table.replicate_groups if g.id in used]
    used_categories = {g.category_id for g in table.replicate_groups}
    used_categories |= {c.category_id for c in table.columns if c.group_id is None}
    table.category_groups = [c for c in table.category_groups if c.id in used_categories]


def _check_layout(table: Table, before: _Layout) -> None:
    """Raise :class:`CommandError` (after restoring ``before``) if the layout is not valid."""
    error = layout_error(table)
    if error is not None:
        before.restore(table)
        raise CommandError(error[0].upper() + error[1:] + ("" if error.endswith(".") else "."))


def _drop_calculated(doc: Document, column_ids: set[str], table_id: str | None = None) -> None:
    """Take removed columns out of their calculations; drop calculations left without
    columns, and every calculation of the table ``table_id`` if it is given."""
    kept: list[Calculation] = []
    for calculation in doc.calculations:
        if calculation.table_id == table_id:
            continue
        columns = tuple(c for c in calculation.columns if c.column_id not in column_ids)
        if len(columns) == len(calculation.columns):
            kept.append(calculation)
        elif columns:
            kept.append(replace(calculation, columns=columns))
    doc.calculations = kept


type _References = dict[str, tuple[str, bool]]
"""For each column reference of a table's formulas (as written): the id of the column it
resolves to, and whether it named the column by its full name."""


def _references(doc: Document, table_id: str) -> _References:
    """Where the column references in the formulas of the table's calculations point."""
    from curvis.formula import FormulaError, parse

    try:
        table = doc.table(table_id)
    except KeyError:
        return {}
    found: _References = {}
    for calculation in doc.calculations:
        if calculation.table_id != table_id:
            continue
        try:
            names = parse(calculation.formula).columns
        except FormulaError:
            continue
        for name in names:
            if name in found:
                continue
            try:
                column = resolve_reference(table, name)
            except LookupError:
                continue
            found[name] = (column.id, column_by_full_name(table, name) is column)
    return found


def _follow_references(doc: Document, table_id: str, before: _References) -> None:
    """Rewrite formula references that no longer point at the column they pointed at
    before a change (``before``, from :func:`_references`) to that column's new name.

    A reference that named a column by its short name keeps a short name where that
    still names only this column; otherwise it gets the full name ("Male: Control").
    References that still resolve as before are left as written.
    """
    if not before:
        return
    table = doc.table(table_id)
    by_id = {c.id: c for c in table.columns}
    renames: dict[str, str] = {}
    for name, (column_id, was_full) in before.items():
        column = by_id.get(column_id)
        if column is None:
            continue  # the column is gone; the formula reports it
        try:
            if resolve_reference(table, name) is column:
                continue
        except LookupError:
            pass
        new = full_name(table, column)
        if not was_full:
            try:
                if resolve_reference(table, column.name) is column:
                    new = column.name
            except LookupError:
                pass
        renames[name] = new
    if not renames:
        return
    from curvis.formula.rewrite import rename_columns

    doc.calculations = [
        replace(c, formula=rename_columns(c.formula, renames)) if c.table_id == table_id else c
        for c in doc.calculations
    ]


def _mark_deleted_references(
    doc: Document, table_id: str, before: _References, deleted: set[str]
) -> None:
    """Write the formula references that pointed at a ``deleted`` column (by id, from
    ``before``, taken with :func:`_references`) as ``#DELETED[name]``.

    Left as written, ``[Control]`` would read "Male: Control" once the column called
    "Control" is gone, or any column that later takes the name; marked, the formula
    reports the deleted column until it is edited.
    """
    names = [name for name, (column_id, _full) in before.items() if column_id in deleted]
    if not names:
        return
    from curvis.formula.rewrite import mark_deleted

    doc.calculations = [
        replace(c, formula=mark_deleted(c.formula, names)) if c.table_id == table_id else c
        for c in doc.calculations
    ]


def _check_column_names(table: Table, renames: Mapping[str, str]) -> None:
    """Refuse column names (by id) that are blank or whose full names are taken."""
    error = name_error(table, column_names=renames)
    if error is not None:
        raise CommandError(error)


def _check_not_calculated(doc: Document, column: Column) -> None:
    if doc.is_calculated(column.id):
        raise CommandError(
            f"Column '{column.name}' is calculated. Edit its calculation to change it."
        )


def _group_label(table: Table, group_id: str | None) -> str:
    if group_id is None:
        return ""
    return table.replicate_group(group_id).name


# --- tables ------------------------------------------------------------------------


class AddTable(Command):
    """Add a table at ``index`` (default: at the end)."""

    def __init__(self, table: Table, index: int | None = None) -> None:
        self.table = table
        self.index = index
        self._at = 0

    def do(self, doc: Document) -> None:
        _check_name(self.table.name, [t.name for t in doc.tables], "table")
        if any(t.id == self.table.id for t in doc.tables):
            raise CommandError("This table is already in the document.")
        try:
            self.table.check()
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        self._at = _check_insert_index(self.index, len(doc.tables))
        doc.tables.insert(self._at, self.table)

    def undo(self, doc: Document) -> None:
        del doc.tables[self._at]

    @property
    def summary(self) -> str:
        return f"Add table '{self.table.name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return _table_nodes(self.table)


def fix_name_clashes(doc: Document) -> list[str]:
    """Rename columns whose full names clash, one undo step per table; return notes.

    Projects saved before full names existed can hold, e.g., "Male: Control" outside
    every category next to "Control" in category Male (see
    :func:`curvis.data.layout.name_clashes`). Formulas follow the new names.
    """
    from curvis.data import name_clashes

    notes: list[str] = []
    for table in doc.tables:
        renames = name_clashes(table)
        if not renames:
            continue
        old = {i: full_name(table, table.column(i)) for i in renames}
        doc.execute(BulkRename(table.id, columns=renames))
        listed = ", ".join(f"'{old[i]}' to '{full_name(table, table.column(i))}'" for i in renames)
        notes.append(f"Renamed {listed} in table '{table.name}', so every column name is unique.")
    return notes


LAST_TABLE = "A project needs at least one table."
"""Why the last table of a project cannot be removed."""


def new_table_name(doc: Document) -> str:
    """The name for a new table: "Table 2", "Table 3", … (the first free number)."""
    taken = {name_key(t.name) for t in doc.tables}
    n = 2
    while name_key(f"Table {n}") in taken:
        n += 1
    return f"Table {n}"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class RemoveTable(Command):
    """Remove a table with everything that belongs to it: its calculated columns, its
    analyses and its graphs, which also go from the layouts. Undo brings all of them back.
    The last table of a document cannot be removed."""

    def __init__(self, table_id: str) -> None:
        self.table_id = table_id
        self._table: Table | None = None
        self._at = 0
        self._calculations: list[Calculation] = []
        self._analyses: list[Analysis] = []
        self._graphs: list[ChartSpec] = []
        self._layouts: list[LayoutSpec] = []
        self._n_analyses = 0
        self._n_graphs = 0

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        if len(doc.tables) <= 1:
            raise CommandError(LAST_TABLE)
        self._table = table
        self._at = doc.table_index(self.table_id)
        self._calculations = doc.calculations
        self._analyses = doc.analyses
        self._graphs = doc.graphs
        self._layouts = doc.layouts
        self._n_analyses = sum(a.table_id == self.table_id for a in doc.analyses)
        self._n_graphs = sum(g.table_id == self.table_id for g in doc.graphs)
        del doc.tables[self._at]
        _drop_calculated(doc, set(), self.table_id)
        doc.analyses = [a for a in doc.analyses if a.table_id != self.table_id]
        gone = {g.id for g in doc.graphs if g.table_id == self.table_id}
        doc.graphs = [g for g in doc.graphs if g.id not in gone]
        doc.layouts = [x.without_graphs(gone) for x in doc.layouts]

    def undo(self, doc: Document) -> None:
        assert self._table is not None
        doc.tables.insert(self._at, self._table)
        doc.calculations = self._calculations
        doc.analyses = self._analyses
        doc.graphs = self._graphs
        doc.layouts = self._layouts

    @property
    def summary(self) -> str:
        if self._table is None:
            return "Delete table"
        text = f"Delete table '{self._table.name}'"
        parts = []
        if self._n_analyses:
            parts.append(_count(self._n_analyses, "analysis", "analyses"))
        if self._n_graphs:
            parts.append(_count(self._n_graphs, "graph", "graphs"))
        return f"{text} with {' and '.join(parts)}" if parts else text

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return _table_nodes(self._table) if self._table else (self.table_id,)


class MoveTable(Command):
    """Move a table to position ``index`` in the list of tables."""

    def __init__(self, table_id: str, index: int) -> None:
        self.table_id = table_id
        self.index = index
        self._from = 0
        self._name = ""

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        if not 0 <= self.index < len(doc.tables):
            raise CommandError(
                f"Position {self.index} is out of range (0 to {len(doc.tables) - 1})."
            )
        self._from = doc.table_index(self.table_id)
        self._name = table.name
        del doc.tables[self._from]
        doc.tables.insert(self.index, table)

    def undo(self, doc: Document) -> None:
        table = doc.tables.pop(self.index)
        doc.tables.insert(self._from, table)

    @property
    def summary(self) -> str:
        return f"Move table '{self._name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.table_id,)


class RenameTable(Command):
    """Rename a table."""

    def __init__(self, table_id: str, name: str) -> None:
        self.table_id = table_id
        self.name = name
        self._old_name = ""

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        taken = [t.name for t in doc.tables if t.id != self.table_id]
        _check_name(self.name, taken, "table")
        self._old_name = table.name
        table.name = self.name

    def undo(self, doc: Document) -> None:
        doc.table(self.table_id).name = self._old_name

    @property
    def summary(self) -> str:
        return f"Rename table '{self._old_name}' to '{self.name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.table_id,)


# --- columns -----------------------------------------------------------------------


class AddColumn(Command):
    """Add a column at ``index`` (default: at the end).

    A column shorter than the table is padded with missing values; a longer column
    pads the other columns instead. Undo removes the padding again.
    """

    def __init__(self, table_id: str, column: Column, index: int | None = None) -> None:
        self.table_id = table_id
        self.column = column
        self.index = index
        self._at = 0
        self._old_rows = 0
        self._touched: tuple[str, ...] = (table_id, column.id)
        self._calculations: list[Calculation] = []

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        if not self.column.name.strip():
            raise CommandError("A column name cannot be blank.")
        if any(c.id == self.column.id for c in table.columns):
            raise CommandError("This column is already in the table.")
        try:
            self.column.check()
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        self._at = _check_insert_index(self.index, len(table.columns))
        self._old_rows = table.n_rows
        if table.plate is not None:
            if self._at < len(table.plate_columns):
                raise CommandError(BEFORE_PLATE)
            if table.from_plate(self.column.group_id or ""):
                raise CommandError(FROM_PLATE)
            if len(self.column) > self._old_rows:
                raise CommandError(ROWS_FROM_PLATE)
        references = _references(doc, self.table_id)
        before = _Layout.capture(table)
        table.columns.insert(self._at, self.column)
        _check_layout(table, before)
        table.resize(max(self._old_rows, len(self.column)))
        # A new "Control" can make a formula's [Control] name two columns: keep it on its own.
        self._calculations = doc.calculations
        _follow_references(doc, self.table_id, references)
        # A longer column pads the others, which changes them too.
        padded = len(self.column) > self._old_rows and len(table.columns) > 1
        self._touched = _table_nodes(table) if padded else (self.table_id, self.column.id)

    def undo(self, doc: Document) -> None:
        table = doc.table(self.table_id)
        del table.columns[self._at]
        table.resize(self._old_rows)
        doc.calculations = self._calculations

    @property
    def summary(self) -> str:
        return f"Add column '{self.column.name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return self._touched


class RemoveColumn(Command):
    """Remove a column. A replicate group (or category) left empty is removed too.

    A calculated column leaves its calculation; a calculation left without columns is
    removed. Formula references to the column are written ``#DELETED[name]``, so they
    report the deletion instead of reading another column of that name. Undo puts all
    of it back.
    """

    def __init__(self, table_id: str, column_id: str) -> None:
        self.table_id = table_id
        self.column_id = column_id
        self._column: Column | None = None
        self._before: _Layout | None = None
        self._calculations: list[Calculation] = []

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        self._column = _get_column(table, self.column_id)
        _check_not_from_plate(table, self._column)
        self._before = _Layout.capture(table)
        self._calculations = doc.calculations
        references = _references(doc, self.table_id)
        del table.columns[table.column_index(self.column_id)]
        _drop_empty_groups(table)
        _drop_calculated(doc, {self.column_id})
        _mark_deleted_references(doc, self.table_id, references, {self.column_id})

    def undo(self, doc: Document) -> None:
        assert self._before is not None
        self._before.restore(doc.table(self.table_id))
        doc.calculations = self._calculations

    @property
    def summary(self) -> str:
        return f"Remove column '{self._column.name}'" if self._column else "Remove column"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.table_id, self.column_id)


class MoveColumn(Command):
    """Move a column to ``new_index`` (its position after the move)."""

    def __init__(self, table_id: str, column_id: str, new_index: int) -> None:
        self.table_id = table_id
        self.column_id = column_id
        self.new_index = new_index
        self._old_index = 0
        self._name = ""

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        column = _get_column(table, self.column_id)
        if not 0 <= self.new_index < len(table.columns):
            raise CommandError(
                f"Position {self.new_index} is out of range (0 to {len(table.columns) - 1})."
            )
        _check_not_from_plate(table, column)
        if self.new_index < len(table.plate_columns):
            raise CommandError(BEFORE_PLATE)
        self._name = column.name
        self._old_index = table.column_index(self.column_id)
        before = _Layout.capture(table)
        table.columns.insert(self.new_index, table.columns.pop(self._old_index))
        _check_layout(table, before)

    def undo(self, doc: Document) -> None:
        columns = doc.table(self.table_id).columns
        columns.insert(self._old_index, columns.pop(self.new_index))

    @property
    def summary(self) -> str:
        return f"Move column '{self._name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.table_id, self.column_id)


class RenameColumn(Command):
    """Rename a column. Formulas of the table's calculations follow the new name."""

    def __init__(self, table_id: str, column_id: str, name: str) -> None:
        self.table_id = table_id
        self.column_id = column_id
        self.name = name
        self._old_name = ""
        self._calculations: list[Calculation] = []

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        column = _get_column(table, self.column_id)
        _check_not_from_plate(table, column)
        _check_column_names(table, {self.column_id: self.name})
        references = _references(doc, self.table_id)
        self._old_name = column.name
        column.name = self.name
        self._calculations = doc.calculations
        _follow_references(doc, self.table_id, references)

    def undo(self, doc: Document) -> None:
        doc.table(self.table_id).column(self.column_id).name = self._old_name
        doc.calculations = self._calculations

    @property
    def summary(self) -> str:
        return f"Rename column '{self._old_name}' to '{self.name}'"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.table_id, self.column_id)


class SetColumnRole(Command):
    """Change a column's role.

    Switching between a numeric role and TEXT converts the values: numbers become
    text, and text that is not a number becomes missing (NaN). Undo restores the
    original values exactly.
    """

    def __init__(self, table_id: str, column_id: str, role: ColumnRole) -> None:
        self.table_id = table_id
        self.column_id = column_id
        self.role = ColumnRole(role)
        self._old_role = ColumnRole.Y
        self._old_values: npt.NDArray[Any] | None = None
        self._old_excluded: frozenset[int] = frozenset()
        self._name = ""

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        column = _get_column(table, self.column_id)
        _check_not_from_plate(table, column)
        if column.group_id is not None and self.role is not ColumnRole.Y:
            raise CommandError(
                f"Column '{column.name}' is in replicate group "
                f"'{_group_label(table, column.group_id)}', which holds only Y columns. "
                "Ungroup it first."
            )
        if column.category_id is not None and self.role is not ColumnRole.Y:
            category = table.category_group(column.category_id).name
            raise CommandError(
                f"Column '{column.name}' is in category '{category}', which holds only "
                "Y columns. Remove it from the category first."
            )
        if not self.role.is_numeric and doc.is_calculated(column.id):
            raise CommandError(
                f"Column '{column.name}' is calculated, so it holds numbers. "
                "It cannot become a Text column."
            )
        if self.role.is_numeric:
            values = column.values
            if not column.role.is_numeric:
                values = convert_values(values, self.role)
            bad = role_problem(values, self.role)
            if bad is not None:
                raise CommandError(
                    f"Column '{column.name}' cannot have the role {self.role.value}. "
                    f"Row {bad[0] + 1}: {bad[1]}."
                )
        self._name = column.name
        self._old_role = column.role
        # Keep the old array only when it is replaced: an array still in the table can
        # be edited in place by later commands, so a reference to it is not a snapshot.
        self._old_values = None
        if self.role.is_numeric != column.role.is_numeric:
            self._old_values = column.values
            column.values = convert_values(column.values, self.role)
        # Text columns exclude nothing: their exclusions go (undo brings them back).
        self._old_excluded = column.excluded
        if not self.role.is_numeric:
            column.excluded = frozenset()
        column.role = self.role

    def undo(self, doc: Document) -> None:
        column = doc.table(self.table_id).column(self.column_id)
        column.role = self._old_role
        if self._old_values is not None:
            column.values = self._old_values
        column.excluded = self._old_excluded

    @property
    def summary(self) -> str:
        return f"Set role of column '{self._name}' to {self.role.value}"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.table_id, self.column_id)


# --- groups and order --------------------------------------------------------------


class _LayoutCommand(Command):
    """Base for commands that change column order, names or groups of one table.

    ``do()`` captures the layout, calls :meth:`apply` and checks the result; if the
    result breaks the layout rules, the table is restored and the command refused.
    """

    def __init__(self, table_id: str) -> None:
        self.table_id = table_id
        self._before: _Layout | None = None
        self._touched: tuple[str, ...] = (table_id,)
        self._calculations: list[Calculation] = []

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        references = _references(doc, self.table_id)
        before = _Layout.capture(table)
        plate_part = _plate_part(table)
        try:
            changed = self.apply(table)
        except CommandError:
            before.restore(table)
            raise
        _check_layout(table, before)
        if _plate_part(table) != plate_part:
            before.restore(table)
            raise CommandError(FROM_PLATE)
        self._before = before
        self._touched = (self.table_id, *changed)
        # Formulas follow renamed columns and categories, and columns that moved in or
        # out of a category.
        self._calculations = doc.calculations
        _follow_references(doc, self.table_id, references)

    def undo(self, doc: Document) -> None:
        assert self._before is not None
        self._before.restore(doc.table(self.table_id))
        doc.calculations = self._calculations

    @abstractmethod
    def apply(self, table: Table) -> Sequence[str]:
        """Make the change; return the ids of the columns it affects."""

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return self._touched


def _get_columns(table: Table, column_ids: Sequence[str]) -> list[Column]:
    if not column_ids:
        raise CommandError("No columns were given.")
    return [_get_column(table, c) for c in dict.fromkeys(column_ids)]


def _normalize(table: Table) -> None:
    _drop_empty_groups(table)
    table.columns = normalized_order(table)


class GroupColumns(_LayoutCommand):
    """Combine Y columns into a new replicate group (one series).

    Columns already in a group leave it (a group left empty is removed). The columns
    are moved next to each other, where the first of them is. If all the columns were
    in the same category (directly or through their groups), the new group gets that
    category too.
    """

    def __init__(
        self, table_id: str, column_ids: Sequence[str], name: str, group_id: str | None = None
    ) -> None:
        super().__init__(table_id)
        self.column_ids = list(column_ids)
        self.group = ReplicateGroup(name) if group_id is None else ReplicateGroup(name, id=group_id)

    def apply(self, table: Table) -> Sequence[str]:
        columns = _get_columns(table, self.column_ids)
        for column in columns:
            if column.role is not ColumnRole.Y:
                raise CommandError(
                    f"Column '{column.name}' has the role {column.role.value}. "
                    "Only Y columns can be grouped as replicates."
                )
        if any(g.id == self.group.id for g in table.replicate_groups):
            raise CommandError("This replicate group is already in the table.")
        categories = {column_category(table, c) for c in columns}
        self.group.category_id = categories.pop() if len(categories) == 1 else None
        table.replicate_groups.append(self.group)
        for column in columns:
            column.group_id, column.category_id = self.group.id, None
        _normalize(table)
        return [c.id for c in columns]

    @property
    def summary(self) -> str:
        return f"Group {_columns_label(len(self.column_ids))} as '{self.group.name}'"


class UngroupColumns(_LayoutCommand):
    """Take columns out of their replicate groups.

    Columns taken from the middle of a group (or category) move to just after it, so
    groups stay contiguous. Groups and categories left empty are removed.
    """

    def __init__(self, table_id: str, column_ids: Sequence[str]) -> None:
        super().__init__(table_id)
        self.column_ids = list(column_ids)

    def apply(self, table: Table) -> Sequence[str]:
        columns = [c for c in _get_columns(table, self.column_ids) if c.group_id is not None]
        if not columns:
            raise CommandError("None of these columns is in a replicate group.")
        for column in columns:
            column.group_id = None
        # Each group gathers at its first column, so a column taken from the middle of a
        # group (or category) ends up right after it.
        _normalize(table)
        return [c.id for c in columns]

    @property
    def summary(self) -> str:
        return f"Ungroup {_columns_label(len(self.column_ids))}"


class SetCategory(_LayoutCommand):
    """Put series in a category group (a level of the second factor).

    The series are replicate groups (``group_ids``) and Y columns without a group
    (``column_ids``), which are series of one column. ``category`` is the name of the
    level: an existing category with that name (ignoring case) is used, otherwise a new
    one is made. ``None`` takes the series out of their categories. The series of a
    category are moved next to each other.
    """

    def __init__(
        self,
        table_id: str,
        group_ids: Sequence[str],
        category: str | None,
        category_id: str | None = None,
        column_ids: Sequence[str] = (),
    ) -> None:
        super().__init__(table_id)
        self.group_ids = list(group_ids)
        self.column_ids = list(column_ids)
        # Names are compared and stored without surrounding whitespace.
        self.category = None if category is None else category.strip()
        self._new_id = category_id
        # Decided on the first apply and reused on redo: the id of the category the
        # series go into, and whether this command made it.
        self._category_id: str | None = None
        self._creates = False

    def apply(self, table: Table) -> Sequence[str]:
        if not self.group_ids and not self.column_ids:
            raise CommandError("No series were given.")
        try:
            groups = [table.replicate_group(g) for g in dict.fromkeys(self.group_ids)]
        except KeyError as exc:
            raise CommandError(f"Table '{table.name}' has no replicate group {exc}.") from None
        columns = _get_columns(table, self.column_ids) if self.column_ids else []
        for column in columns:
            if column.group_id is not None:
                raise CommandError(
                    f"Column '{column.name}' is in a replicate group; "
                    "put the group in the category instead."
                )
            if column.role is not ColumnRole.Y:
                raise CommandError(
                    f"Column '{column.name}' has the role {column.role.value}. "
                    "Only Y columns can be put in a category."
                )
        category_id = None if self.category is None else self._resolve_category(table)
        names = self._new_names(table, columns, category_id)
        for group in groups:
            group.category_id = category_id
        for column in columns:
            column.category_id = category_id
            column.name = names[column.id]
        _normalize(table)
        return [c.id for g in groups for c in table.group_columns(g.id)] + [c.id for c in columns]

    def _new_names(
        self, table: Table, columns: Sequence[Column], category_id: str | None
    ) -> dict[str, str]:
        """The name of each column after the move (see SPEC.md, Columns in a category).

        A column leaving its category takes its full name ("Male: Control"); one entering a
        category from outside drops a leading "category: " that matches it; one moving
        between categories keeps its name. Refuses a name that a series of the target
        category already has.
        """
        names: dict[str, str] = {}
        for column in columns:
            name = column.name
            if category_id is None and column.category_id is not None:
                name = full_name(table, column)
            elif category_id is not None and column.category_id is None:
                name = _without_prefix(name, table.category_group(category_id).name)
            names[column.id] = name
        if category_id is None:
            return names
        moving = {c.id for c in columns}
        category = table.category_group(category_id).name
        taken: dict[str, str] = {}
        for group in table.replicate_groups:  # groups are checked by name_error
            if group.category_id == category_id or group.id in self.group_ids:
                taken[name_key(group.name)] = group.name
        for other in table.columns:
            if (
                other.category_id == category_id
                and other.group_id is None
                and other.id not in moving
            ):
                taken[name_key(other.name)] = other.name
        for column in columns:
            _check_series_name(taken, names[column.id], category)
        return names

    def _resolve_category(self, table: Table) -> str:
        """Id of the category named ``self.category``, made if needed.

        The choice between an existing category and a new one is made on the first
        run only; a redo uses the same category (same id) as that run did.
        """
        assert self.category is not None
        if self._category_id is None:
            key = name_key(self.category)
            existing = next((c for c in table.category_groups if name_key(c.name) == key), None)
            self._creates = existing is None
            self._category_id = existing.id if existing is not None else self._new_id or new_id()
        if self._creates:
            table.category_groups.append(CategoryGroup(self.category, id=self._category_id))
        elif not any(c.id == self._category_id for c in table.category_groups):
            raise CommandError(f"Table '{table.name}' no longer has category '{self.category}'.")
        return self._category_id

    @property
    def summary(self) -> str:
        n = len(self.group_ids) + len(self.column_ids)
        series = "1 series" if n == 1 else f"{n} series"
        if self.category is None:
            return f"Remove {series} from their category"
        return f"Put {series} in category '{self.category}'"


def _without_prefix(name: str, category: str) -> str:
    """``name`` without a leading "category:" (ignoring case and spaces), if that leaves
    a name: "Male: Control" in category Male is "Control"."""
    category, start = category.strip(), name.lstrip()
    if name_key(start[: len(category)]) != name_key(category):
        return name
    rest = start[len(category) :].lstrip()
    mark = FULL_NAME_SEPARATOR.strip()
    if rest.startswith(mark) and rest[len(mark) :].strip():
        return rest[len(mark) :].strip()
    return name


def _check_series_name(taken: dict[str, str], name: str, category: str) -> None:
    """Refuse a series name already used in a category; else take it."""
    key = name_key(name)
    if key in taken:
        raise CommandError(
            f"There is already a series called '{taken[key]}' in category '{category}'."
        )
    taken[key] = name


class ReorderColumns(_LayoutCommand):
    """Put the table's columns in a new order (``column_ids``, every column once)."""

    def __init__(self, table_id: str, column_ids: Sequence[str], summary: str = "") -> None:
        super().__init__(table_id)
        self.column_ids = list(column_ids)
        self._summary = summary or "Reorder columns"

    def apply(self, table: Table) -> Sequence[str]:
        if sorted(self.column_ids) != sorted(c.id for c in table.columns):
            raise CommandError("The new order must list every column of the table once.")
        old = [c.id for c in table.columns]
        table.columns = [table.column(c) for c in self.column_ids]
        return [new for new, was in zip(self.column_ids, old, strict=True) if new != was]

    @property
    def summary(self) -> str:
        return self._summary


class RenameCategoryFactor(_LayoutCommand):
    """Rename the second factor of a table, whose levels are its category groups."""

    def __init__(self, table_id: str, name: str) -> None:
        super().__init__(table_id)
        self.name = name
        self._old_name = ""

    def apply(self, table: Table) -> Sequence[str]:
        self._old_name = table.category_factor
        table.category_factor = self.name
        return ()

    @property
    def summary(self) -> str:
        return f"Rename category factor '{self._old_name}' to '{self.name}'"


class BulkRename(_LayoutCommand):
    """Rename columns, replicate groups and category groups in one step.

    Each mapping goes from id to new name. Names are checked on the result, so names
    can be swapped (A to B and B to A) in one command.
    """

    def __init__(
        self,
        table_id: str,
        columns: Mapping[str, str] | None = None,
        groups: Mapping[str, str] | None = None,
        categories: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(table_id)
        self.columns = dict(columns or {})
        self.groups = dict(groups or {})
        self.categories = dict(categories or {})
        self._single_old = ""

    def apply(self, table: Table) -> Sequence[str]:
        if not (self.columns or self.groups or self.categories):
            raise CommandError("There are no names to change.")
        try:
            items: list[Column | ReplicateGroup | CategoryGroup] = [
                *(table.column(i) for i in self.columns),
                *(table.replicate_group(i) for i in self.groups),
                *(table.category_group(i) for i in self.categories),
            ]
        except KeyError as exc:
            raise CommandError(f"Table '{table.name}' has nothing with id {exc}.") from None
        error = name_error(table, self.columns, self.groups, self.categories)
        if error is not None:
            raise CommandError(error)
        names = [*self.columns.values(), *self.groups.values(), *self.categories.values()]
        if len(items) == 1:
            self._single_old = items[0].name
        for item, name in zip(items, names, strict=True):
            item.name = name
        return list(self.columns)

    @property
    def summary(self) -> str:
        parts = [
            (len(self.columns), "column", "columns"),
            (len(self.groups), "group", "groups"),
            (len(self.categories), "category", "categories"),
        ]
        if sum(n for n, _, _ in parts) == 1:
            _, kind, _ = next(p for p in parts if p[0])
            (name,) = [*self.columns.values(), *self.groups.values(), *self.categories.values()]
            return f"Rename {kind} '{self._single_old}' to '{name}'"
        listed = [f"{n} {one if n == 1 else many}" for n, one, many in parts if n]
        return "Rename " + " and ".join(listed)


def _columns_label(n: int) -> str:
    return "1 column" if n == 1 else f"{n} columns"


# --- cells -------------------------------------------------------------------------


class SetCellBlock(Command):
    """Write a rectangular block of values (e.g. a paste) starting at a cell.

    ``values`` is a list of rows. The block covers the columns at positions
    ``left_col`` onwards; it must not run past the last column. Writing past the
    last row adds rows to the table (filled with missing values elsewhere).
    """

    def __init__(
        self,
        table_id: str,
        top_row: int,
        left_col: int,
        values: Sequence[Sequence[CellValue]],
    ) -> None:
        self.table_id = table_id
        self.top_row = top_row
        self.left_col = left_col
        self.values = [list(row) for row in values]
        self._old_rows = 0
        self._column_ids: list[str] = []
        self._old_values: list[npt.NDArray[Any]] = []
        self._old_excluded: list[frozenset[int]] = []
        self._touched: tuple[str, ...] = (table_id,)

    @property
    def _height(self) -> int:
        return len(self.values)

    @property
    def _width(self) -> int:
        return len(self.values[0]) if self.values else 0

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        height, width = self._height, self._width
        if height == 0 or width == 0:
            raise CommandError("There are no values to write.")
        if any(len(row) != width for row in self.values):
            raise CommandError("All rows of the block must have the same length.")
        if self.top_row < 0 or self.left_col < 0:
            raise CommandError("Row and column positions cannot be negative.")
        if self.left_col + width > len(table.columns):
            raise CommandError("The block runs past the last column.")
        columns = table.columns[self.left_col : self.left_col + width]
        _check_not_from_plate(table, *columns)
        if table.plate is not None and self.top_row + height > table.n_rows:
            raise CommandError(ROWS_FROM_PLATE)
        for column in columns:
            _check_not_calculated(doc, column)
        try:
            cells = [
                [coerce_cell(row[j], col.role) for row in self.values]
                for j, col in enumerate(columns)
            ]
        except ValueError as exc:
            raise CommandError(f"{exc}.") from None

        self._old_rows = table.n_rows
        end = self.top_row + height
        table.resize(max(self._old_rows, end))
        self._column_ids = [c.id for c in columns]
        # Adding rows pads every column, so then every column changes.
        grown = end > self._old_rows
        self._touched = _table_nodes(table) if grown else (self.table_id, *self._column_ids)
        self._old_values = []
        self._old_excluded = []
        written = range(self.top_row, end)
        for column, new in zip(columns, cells, strict=True):
            self._old_values.append(column.values[self.top_row : end].copy())
            self._old_excluded.append(column.excluded)
            column.values = with_cells(column.values, self.top_row, new)
            # A value written into a cell is a new value: it is not excluded.
            if column.excluded:
                column.excluded = frozenset(r for r in column.excluded if r not in written)

    def undo(self, doc: Document) -> None:
        table = doc.table(self.table_id)
        for column_id, old, excluded in zip(
            self._column_ids, self._old_values, self._old_excluded, strict=True
        ):
            column = table.column(column_id)
            column.values = with_cells(column.values, self.top_row, old)
            column.excluded = excluded
        table.resize(self._old_rows)

    @property
    def summary(self) -> str:
        cells = self._height * self._width
        return f"Set {cells} cells from row {self.top_row + 1}"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return self._touched


class SetCellValue(Command):
    """Write one cell. Writing past the last row adds rows to the table."""

    def __init__(self, table_id: str, column_id: str, row: int, value: CellValue) -> None:
        self.table_id = table_id
        self.column_id = column_id
        self.row = row
        self.value = value
        self._block: SetCellBlock | None = None
        self._name = ""

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        column = _get_column(table, self.column_id)
        self._name = column.name
        block = SetCellBlock(
            self.table_id, self.row, table.column_index(self.column_id), [[self.value]]
        )
        block.do(doc)
        self._block = block

    def undo(self, doc: Document) -> None:
        assert self._block is not None
        self._block.undo(doc)

    @property
    def summary(self) -> str:
        return f"Set cell in column '{self._name}', row {self.row + 1}"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        if self._block is None:
            return (self.table_id, self.column_id)
        return self._block.touched_nodes


class SetExcluded(Command):
    """Exclude values, or include them again: one command for a whole selection.

    ``cells`` maps column ids to rows (from 0). Empty cells, and cells already in the
    wanted state, are left as they are; a selection with nothing to change is refused.
    Only numeric columns that are not calculated exclude values.
    """

    def __init__(
        self, table_id: str, cells: Mapping[str, Sequence[int]], excluded: bool = True
    ) -> None:
        self.table_id = table_id
        self.cells = {column_id: tuple(rows) for column_id, rows in cells.items()}
        self.excluded = excluded
        self._old: dict[str, frozenset[int]] = {}
        self._count = 0

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        changes: dict[str, frozenset[int]] = {}
        count = 0
        for column_id, rows in self.cells.items():
            column = _get_column(table, column_id)
            _check_not_from_plate(table, column)
            if not column.role.is_numeric or doc.is_calculated(column.id):
                continue
            if any(r < 0 or r >= table.n_rows for r in rows):
                raise CommandError("A row of the selection is not in the table.")
            if self.excluded:
                chosen = {
                    r for r in rows if r not in column.excluded and not np.isnan(column.values[r])
                }
                new = column.excluded | chosen
            else:
                chosen = set(rows) & column.excluded
                new = column.excluded - chosen
            if chosen:
                changes[column_id] = frozenset(new)
                count += len(chosen)
        if not changes:
            verb = "exclude" if self.excluded else "include"
            raise CommandError(f"The selection has no values to {verb}.")
        self._old = {}
        for column_id, new in changes.items():
            column = table.column(column_id)
            self._old[column_id] = column.excluded
            column.excluded = new
        self._count = count

    def undo(self, doc: Document) -> None:
        table = doc.table(self.table_id)
        for column_id, old in self._old.items():
            table.column(column_id).excluded = old

    @property
    def summary(self) -> str:
        verb = "Exclude" if self.excluded else "Include"
        return f"{verb} {_count(self._count, 'value', 'values')}"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.table_id, *(self._old or self.cells))


# --- import ------------------------------------------------------------------------


def _is_empty_column(column: Column) -> bool:
    """True for a column with no values that is in no replicate group or category."""
    if column.group_id is not None or column.category_id is not None:
        return False
    if column.role.is_numeric:
        return bool(np.isnan(column.values).all())
    return all(v is None or v == "" for v in column.values)


class ImportColumns(Command):
    """Put imported columns into a table: into its empty columns first, then at the end.

    Imported columns fill the empty columns (see :func:`_is_empty_column`) left to
    right. A filled column keeps its place and id but takes the imported name, role
    and values; the remaining columns are added on the right. A name already used by
    another column gets " (2)", " (3)", …. The table grows to the longer of its own and
    the imported row count; a table whose columns were all empty takes the imported
    row count. Empty columns left unfilled stay. ``source`` names the file in the undo
    text.
    """

    def __init__(self, table_id: str, columns: Sequence[Column], source: str) -> None:
        self.table_id = table_id
        self.columns = list(columns)
        self.source = source
        self._before: list[tuple[Column, npt.NDArray[Any], frozenset[int]]] = []
        self._touched: tuple[str, ...] = (table_id,)
        self._calculations: list[Calculation] = []

    def do(self, doc: Document) -> None:
        table = _get_table(doc, self.table_id)
        if not self.columns:
            raise CommandError("There are no columns to import.")
        n_rows = len(self.columns[0])
        if any(len(c) != n_rows for c in self.columns):
            raise CommandError("The imported columns have different lengths.")
        try:
            for column in self.columns:
                column.check()
        except ValueError as exc:
            raise CommandError(str(exc)) from None

        empty = [
            i
            for i, c in enumerate(table.columns)
            if _is_empty_column(c) and not doc.is_calculated(c.id) and not table.from_plate(c.id)
        ]
        if table.plate is not None and n_rows > table.n_rows:
            raise CommandError(ROWS_FROM_PLATE)
        if len(empty) < len(table.columns):
            n_rows = max(n_rows, table.n_rows)
        slots = empty[: len(self.columns)]
        taken = [full_name(table, c) for i, c in enumerate(table.columns) if i not in slots]
        placed: list[Column] = []
        for i, column in enumerate(self.columns):
            column_id = table.columns[slots[i]].id if i < len(slots) else column.id
            name = unique_name(column.name, taken)
            taken.append(name)
            placed.append(
                Column(
                    name,
                    column.role,
                    column.values,
                    column.unit,
                    id=column_id,
                    excluded=column.excluded,
                )
            )
        ids = [c.id for c in table.columns]
        if any(c.id in ids for c in placed[len(slots) :]):
            raise CommandError("These columns are already in the table.")

        references = _references(doc, self.table_id)
        self._calculations = doc.calculations
        self._before = [(c, c.values, c.excluded) for c in table.columns]
        columns = list(table.columns)
        for slot, column in zip(slots, placed, strict=False):
            columns[slot] = column
        columns.extend(placed[len(slots) :])
        table.columns = columns
        table.resize(n_rows)
        self._touched = _table_nodes(table)
        # An imported "Control" would take over a formula's [Control]; keep it on its column.
        _follow_references(doc, self.table_id, references)

    def undo(self, doc: Document) -> None:
        table = doc.table(self.table_id)
        table.columns = [column for column, _, _ in self._before]
        for column, values, excluded in self._before:
            column.values = values
            column.excluded = excluded
        doc.calculations = self._calculations

    @property
    def summary(self) -> str:
        return f"Import {self.source}"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return self._touched


# --- groups ------------------------------------------------------------------------


class CommandGroup(Command):
    """Several commands run as one undo step (e.g. a paste that also adds columns).

    The commands run in order and are undone in reverse order. If one is rejected, the
    ones already done are undone again, so the document is left unchanged.
    """

    def __init__(self, summary: str, commands: Sequence[Command]) -> None:
        if not commands:
            raise ValueError("a command group needs at least one command")
        self.commands = list(commands)
        self._summary = summary

    def do(self, doc: Document) -> None:
        done: list[Command] = []
        try:
            for command in self.commands:
                command.do(doc)
                done.append(command)
        except CommandError:
            for command in reversed(done):
                command.undo(doc)
            raise

    def undo(self, doc: Document) -> None:
        for command in reversed(self.commands):
            command.undo(doc)

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        nodes = (node for command in self.commands for node in command.touched_nodes)
        return tuple(dict.fromkeys(nodes))
