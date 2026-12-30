"""Tables: an ordered list of equal-length columns plus their groups.

Groups follow the rules in :mod:`curvis.data.layout`: a replicate group's columns sit
next to each other, and so do the groups of a category.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from curvis.data.column import Column, included_values, resized, trimmed_exclusions
from curvis.data.groups import CategoryGroup, ReplicateGroup
from curvis.data.ids import new_id
from curvis.data.layout import column_by_full_name, full_name, layout_error
from curvis.data.plate import Plate
from curvis.data.roles import ColumnRole

DEFAULT_CATEGORY_FACTOR = "Category"

BLANK_Y_COLUMNS = ("A", "B", "C")
"""The empty Y columns of a new table: real columns, ready to type or paste into."""


@dataclass
class Table:
    """A data table. All columns have the same number of rows."""

    name: str
    columns: list[Column] = field(default_factory=list)
    replicate_groups: list[ReplicateGroup] = field(default_factory=list)
    category_groups: list[CategoryGroup] = field(default_factory=list)
    id: str = field(default_factory=new_id)
    category_factor: str = DEFAULT_CATEGORY_FACTOR
    """Name of the second factor, whose levels are the category groups (e.g. "Sex")."""
    left_out: Mapping[str, frozenset[int]] = field(default_factory=dict, compare=False, repr=False)
    """In a copy made by :meth:`included`: the rows of each column (by id) whose value is
    missing because it is excluded."""
    plate: Plate | None = None
    """The plate that fills the first columns of the table, if it has one."""

    @classmethod
    def blank(cls, name: str = "Data 1") -> "Table":
        """An empty table: an X column and the Y columns A, B and C, all without values."""
        columns = [Column.new("X", ColumnRole.X)]
        columns += [Column.new(n, ColumnRole.Y) for n in BLANK_Y_COLUMNS]
        return cls(name, columns)

    @property
    def plate_columns(self) -> list[Column]:
        """The columns that the plate fills: always the first ones of the table."""
        if self.plate is None:
            return []
        ids = set(self.plate.links.values())
        return [c for c in self.columns if c.id in ids]

    def from_plate(self, column_id: str) -> bool:
        """True if the plate fills the column ``column_id``."""
        return self.plate is not None and column_id in self.plate.links.values()

    @property
    def n_rows(self) -> int:
        """Number of rows (0 for a table without columns)."""
        return len(self.columns[0]) if self.columns else 0

    def column(self, column_id: str) -> Column:
        """The column with ``column_id``; raises ``KeyError`` if there is none."""
        return self.columns[self.column_index(column_id)]

    def column_index(self, column_id: str) -> int:
        """Position of the column with ``column_id``; raises ``KeyError`` if there is none."""
        for i, column in enumerate(self.columns):
            if column.id == column_id:
                return i
        raise KeyError(column_id)

    def replicate_group(self, group_id: str) -> ReplicateGroup:
        """The replicate group with ``group_id``; raises ``KeyError`` if there is none."""
        for group in self.replicate_groups:
            if group.id == group_id:
                return group
        raise KeyError(group_id)

    def category_group(self, category_id: str) -> CategoryGroup:
        """The category group with ``category_id``; raises ``KeyError`` if there is none."""
        for category in self.category_groups:
            if category.id == category_id:
                return category
        raise KeyError(category_id)

    def group_columns(self, group_id: str) -> list[Column]:
        """The columns of a replicate group, left to right."""
        return [c for c in self.columns if c.group_id == group_id]

    def column_by_name(self, name: str) -> Column | None:
        """The column whose full name is ``name`` (ignoring case), or ``None``.

        The full name of a column in a category is "category: name" ("Male: Control");
        see :func:`curvis.data.layout.full_name`.
        """
        return column_by_full_name(self, name)

    def full_name(self, column: Column) -> str:
        """The full name of ``column`` ("Male: Control", or its name outside categories)."""
        return full_name(self, column)

    def resize(self, n_rows: int) -> None:
        """Truncate or pad every column to ``n_rows`` (for use inside commands)."""
        for column in self.columns:
            if len(column) != n_rows:
                column.values = resized(column.values, n_rows)
                column.excluded = trimmed_exclusions(column.excluded, n_rows)

    @property
    def has_exclusions(self) -> bool:
        """True when a column of the table excludes values."""
        return any(c.excluded for c in self.columns)

    def included(self) -> "Table":
        """The table as analyses, graphs and formulas see it: excluded values are missing.

        The table itself when nothing is excluded. Otherwise a copy for reading only: it
        shares the groups and the arrays of columns without exclusions, and its other
        columns hold new arrays with NaN in place of excluded values.
        """
        if not self.has_exclusions:
            return self
        columns = []
        left_out = {}
        for column in self.columns:
            if column.excluded:
                values = column.values
                left_out[column.id] = frozenset(
                    r for r in column.excluded if values[r] == values[r]
                )
                copy = Column.__new__(Column)  # skip coerce_values: the array is right
                copy.__dict__.update(column.__dict__)
                copy.values = included_values(column)
                copy.excluded = frozenset()
                column = copy
            columns.append(column)
        return Table(
            self.name,
            columns,
            self.replicate_groups,
            self.category_groups,
            self.id,
            self.category_factor,
            left_out,
            self.plate,
        )

    def check(self, *, check_names: bool = True) -> None:
        """Raise ``ValueError`` if the table is inconsistent.

        With ``check_names`` False, names (blank or not unique) are not checked: for
        projects saved before full names existed, whose clashes are fixed after loading.
        """
        ids = [c.id for c in self.columns]
        if len(set(ids)) != len(ids):
            raise ValueError(f"table '{self.name}' has duplicate column ids")
        for column in self.columns:
            column.check()
            if len(column) != self.n_rows:
                raise ValueError(f"columns in table '{self.name}' have different lengths")
        error = layout_error(self, check_names=check_names)
        if error is not None:
            raise ValueError(f"table '{self.name}': {error}")
