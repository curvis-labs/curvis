"""Columns: a named NumPy array with a role, a unit and an optional replicate group.

Numeric columns hold ``float64`` arrays with NaN for missing values. Text columns
hold ``object`` arrays of ``str`` with ``None`` for missing values.

A numeric column can mark single values as excluded (:attr:`Column.excluded`, rows
counted from 0): they stay in the table, but analyses, graphs and formulas see them as
missing (:func:`included_values`).

Column arrays are read-only and never change once made: a command that changes cells
puts a new array in the column (:func:`with_cells`). So anything that holds an array,
such as a recovery copy being written on a worker thread, can keep it without copying.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt

from curvis.data.ids import new_id
from curvis.data.roles import ColumnRole

type CellValue = float | int | str | None
"""A value written into a single cell."""


def _freeze(arr: npt.NDArray[Any]) -> npt.NDArray[Any]:
    arr.flags.writeable = False
    return arr


def with_cells(values: npt.NDArray[Any], start: int, cells: Any) -> npt.NDArray[Any]:
    """A new read-only array: ``values`` with ``cells`` written from row ``start`` on.
    ``values`` itself is left as it is (commands only)."""
    arr = values.copy()
    arr[start : start + len(cells)] = cells
    return _freeze(arr)


def format_number(value: float) -> str | None:
    """Text form of a number, used when a numeric column becomes a text column."""
    if math.isnan(value):
        return None
    if value.is_integer():
        return str(int(value))
    return repr(value)


def parse_number(text: str | None) -> float:
    """Number from text, used when a text column becomes numeric; NaN if not a number."""
    if text is None:
        return math.nan
    try:
        return float(text.strip())
    except ValueError:
        return math.nan


def value_problem(value: float, role: ColumnRole) -> str | None:
    """Why the number ``value`` cannot be in a column with ``role`` (no full stop), or
    None. Time values are 0 or more; Event values are 1 (event) or 0 (censored).
    Missing values (NaN) are always allowed."""
    if math.isnan(value):
        return None
    if role is ColumnRole.TIME and not value >= 0:
        return f"A time cannot be negative ({format_number(value)})"
    if role is ColumnRole.EVENT and value not in (0.0, 1.0):
        return f"An event is 1 (event) or 0 (censored), not {format_number(value)}"
    return None


def role_problem(values: npt.NDArray[Any], role: ColumnRole) -> tuple[int, str] | None:
    """The first row (0-based) of a numeric column whose value ``role`` does not allow,
    with the reason, or None."""
    if role not in (ColumnRole.TIME, ColumnRole.EVENT) or values.dtype != np.float64:
        return None
    if role is ColumnRole.TIME:
        bad = ~np.isnan(values) & ~(values >= 0)
    else:
        bad = ~np.isnan(values) & (values != 0) & (values != 1)
    if not bad.any():
        return None
    row = int(np.argmax(bad))
    problem = value_problem(float(values[row]), role)
    assert problem is not None
    return row, problem


def coerce_cell(value: CellValue, role: ColumnRole) -> CellValue:
    """Validate one cell value for a column with ``role``.

    Numeric columns accept numbers, numeric strings and ``None`` or ``""`` (missing,
    stored as NaN); Time and Event columns only the values :func:`value_problem`
    allows. Text columns accept strings, numbers (stored as text) and ``None``.
    Raises ``ValueError`` for anything else.
    """
    if role.is_numeric:
        number = _coerce_number(value)
        problem = value_problem(number, role)
        if problem is not None:
            raise ValueError(problem)
        return number
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, int | float):
        return format_number(float(value))
    raise ValueError(f"{value!r} is not text")


def _coerce_number(value: CellValue) -> float:
    """``value`` as a number (NaN for missing); raises ``ValueError`` if it is none."""
    if value is None:
        return math.nan
    if isinstance(value, str):
        if not value.strip():
            return math.nan
        try:
            return float(value.strip())
        except ValueError:
            raise ValueError(f"'{value}' is not a number") from None
    if isinstance(value, int | float):
        return float(value)
    raise ValueError(f"{value!r} is not a number")


def missing_value(role: ColumnRole) -> float | None:
    """The missing-value marker for a column role: NaN, or None for text."""
    return math.nan if role.is_numeric else None


def empty_values(role: ColumnRole, n: int) -> npt.NDArray[Any]:
    """A read-only array of ``n`` missing values for ``role``."""
    if role.is_numeric:
        return _freeze(np.full(n, np.nan, dtype=np.float64))
    return _freeze(np.full(n, None, dtype=object))


def coerce_values(
    values: Iterable[CellValue] | npt.NDArray[Any], role: ColumnRole
) -> npt.NDArray[Any]:
    """A new read-only array holding ``values`` in the storage format for ``role``."""
    if role.is_numeric:
        if isinstance(values, np.ndarray) and values.dtype.kind in "fiub":
            arr = np.array(values, dtype=np.float64, copy=True)
        else:
            arr = np.array([coerce_cell(v, role) for v in values], dtype=np.float64)
    else:
        cells = [coerce_cell(v, role) for v in values]
        arr = np.empty(len(cells), dtype=object)
        arr[:] = cells
    if arr.ndim != 1:
        raise ValueError("column values must be one-dimensional")
    return _freeze(arr)


def convert_values(values: npt.NDArray[Any], role: ColumnRole) -> npt.NDArray[Any]:
    """Convert a column array to the storage format for ``role`` (for role changes).

    Numbers become text; text that is not a number becomes NaN.
    """
    is_text = values.dtype == object
    if role.is_numeric and is_text:
        return _freeze(np.array([parse_number(v) for v in values], dtype=np.float64))
    if not role.is_numeric and not is_text:
        arr = np.empty(len(values), dtype=object)
        arr[:] = [format_number(float(v)) for v in values]
        return _freeze(arr)
    return values


def resized(values: npt.NDArray[Any], n: int) -> npt.NDArray[Any]:
    """A new read-only array with ``values`` truncated or padded with missing values."""
    if n <= len(values):
        return _freeze(values[:n].copy())
    pad_role = ColumnRole.TEXT if values.dtype == object else ColumnRole.Y
    return _freeze(np.concatenate([values, empty_values(pad_role, n - len(values))]))


def _values_equal(a: npt.NDArray[Any], b: npt.NDArray[Any]) -> bool:
    if a.dtype != b.dtype or a.shape != b.shape:
        return False
    if a.dtype == object:
        return bool(a.tolist() == b.tolist())
    return bool(np.array_equal(a, b, equal_nan=True))


@dataclass(eq=False)
class Column:
    """A named column of values with a role, an optional unit and replicate group.

    A Y column that is not in a replicate group is a series of its own; it can sit in
    a category directly (``category_id``). A grouped column leaves ``category_id``
    unset: its group carries the category.
    """

    name: str
    role: ColumnRole
    values: npt.NDArray[Any] = field(default_factory=lambda: np.empty(0, dtype=np.float64))
    unit: str = ""
    group_id: str | None = None
    id: str = field(default_factory=new_id)
    category_id: str | None = None
    excluded: frozenset[int] = frozenset()
    """Rows (from 0) whose values are excluded: kept, but left out of analyses, graphs
    and formulas. Only numeric columns exclude values."""

    def __post_init__(self) -> None:
        self.role = ColumnRole(self.role)
        self.values = coerce_values(self.values, self.role)
        self.excluded = frozenset(self.excluded)

    @classmethod
    def new(
        cls,
        name: str,
        role: ColumnRole | str,
        values: Iterable[CellValue] | npt.NDArray[Any] = (),
        *,
        unit: str = "",
        group_id: str | None = None,
        id: str | None = None,
        category_id: str | None = None,
        excluded: Iterable[int] = (),
    ) -> "Column":
        """A column from any values (lists, ranges, arrays), coerced for ``role``."""
        role = ColumnRole(role)
        values = coerce_values(values, role)
        return cls(
            name,
            role,
            values,
            unit,
            group_id,
            id if id else new_id(),
            category_id,
            frozenset(excluded),
        )

    def __len__(self) -> int:
        return len(self.values)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Column):
            return NotImplemented
        return (
            self.id == other.id
            and self.name == other.name
            and self.role == other.role
            and self.unit == other.unit
            and self.group_id == other.group_id
            and self.category_id == other.category_id
            and self.excluded == other.excluded
            and _values_equal(self.values, other.values)
        )

    __hash__ = None  # type: ignore[assignment]

    def check(self) -> None:
        """Raise ``ValueError`` if the array does not match the role."""
        if self.values.ndim != 1:
            raise ValueError(f"column '{self.name}' must be one-dimensional")
        expected = np.dtype(np.float64) if self.role.is_numeric else np.dtype(object)
        if self.values.dtype != expected:
            raise ValueError(f"column '{self.name}' holds {self.values.dtype}, expected {expected}")
        if self.excluded:
            if not self.role.is_numeric:
                raise ValueError(f"text column '{self.name}' cannot exclude values")
            if min(self.excluded) < 0 or max(self.excluded) >= len(self.values):
                raise ValueError(f"column '{self.name}' excludes a row it does not have")

    @property
    def n_excluded(self) -> int:
        """Number of excluded values that are not empty."""
        if not self.excluded:
            return 0
        return int(np.count_nonzero(~np.isnan(self.values[excluded_rows(self)])))


def excluded_rows(column: Column) -> npt.NDArray[np.intp]:
    """The excluded rows of ``column``, sorted, as an index array."""
    return np.array(sorted(column.excluded), dtype=np.intp)


def included_values(column: Column) -> npt.NDArray[Any]:
    """The values of ``column`` with excluded values missing (NaN): what analyses, graphs
    and formulas read. The column's own array when nothing is excluded (no copy)."""
    if not column.excluded:
        return column.values
    arr = column.values.copy()
    arr[excluded_rows(column)] = np.nan
    return _freeze(arr)


def trimmed_exclusions(excluded: frozenset[int], n_rows: int) -> frozenset[int]:
    """``excluded`` without the rows from ``n_rows`` on (when a table gets shorter)."""
    if not excluded or max(excluded) < n_rows:
        return excluded
    return frozenset(r for r in excluded if r < n_rows)
