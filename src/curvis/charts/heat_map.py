"""What heat maps draw: the cells of a table, or of a correlation matrix.

:func:`table_inputs` copies the cells out of a table and :func:`compute_heat` turns them
into :class:`HeatData`, in the scheduler. The colours are looked up when the graph is drawn
(curvis.charts.marks), so another colour scale or range needs no new data.

Coordinates: column ``j`` of the map is centred on x = j and row ``i`` on y = i, with the
first row at the top (a reversed Y axis).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum

import numpy as np
import numpy.typing as npt

from curvis.analysis.base import x_column_id
from curvis.analysis.result import CorrelationMatrix, format_number
from curvis.charts.spec import ROW_NUMBERS, ChartSpec, Scaling
from curvis.data import Column, ColumnRole, Table, row_stats, series

type FloatArray = npt.NDArray[np.float64]


class Cell(IntEnum):
    """Why a cell has a colour, or none."""

    VALUE = 0
    EMPTY = 1
    EXCLUDED = 2
    """Its value (or every value of its replicates) is excluded."""
    NO_SCORE = 3
    """It has a value, but its row or column has no z-scores."""
    NO_RESULT = 4
    """The correlation of the pair could not be computed."""


@dataclass(frozen=True)
class HeatInputs:
    """The cells of a map, copied out of the table or the result of a correlation."""

    names: tuple[str, ...]
    """The names of the columns."""
    columns: tuple[tuple[FloatArray, ...], ...]
    """The replicates of each column (one array: the column itself)."""
    excluded: tuple[npt.NDArray[np.bool_] | None, ...]
    """Per column, the rows with an excluded value (None: none)."""
    row_names: tuple[str, ...]
    """One per row ("" for none)."""
    numbered: bool = False
    """The row names are the row numbers."""


@dataclass(frozen=True)
class HeatData:
    columns: tuple[str, ...]
    rows: tuple[str, ...]
    values: FloatArray
    """What the colours show (rows × columns): the cells, z-scores or correlations."""
    cells: FloatArray
    """The cells before scaling (the same array without)."""
    state: npt.NDArray[np.uint8]
    """A :class:`Cell` for each cell."""
    low: float
    high: float
    """The smallest and largest finite value (NaN: there is none)."""
    n: npt.NDArray[np.int64] | None = None
    """The number of replicates of each cell, or of pairs of each correlation (None: the
    cells are values of the table)."""
    scaling: Scaling = Scaling.NONE
    symbol: str = ""
    """Correlation matrices: "r" or "rs"."""


# --- inputs ------------------------------------------------------------------------------


def row_name_columns(table: Table) -> list[Column]:
    """The columns that can name the rows of a heat map: those with the role Text, and X."""
    x_id = x_column_id(table)
    return [c for c in table.columns if c.role is ColumnRole.TEXT or c.id == x_id]


def row_name_column(table: Table, spec: ChartSpec) -> Column | None:
    """The column that names the rows of ``spec`` (None: they are numbered). One that is
    gone, or cannot name rows any more, is replaced as Auto would."""
    chosen = spec.heat_map.row_names
    if chosen == ROW_NUMBERS:
        return None
    found = row_name_columns(table)
    for column in found:
        if column.id == chosen:
            return column
    filled = [c for c in found if any(_row_names(c))]
    texts = [c for c in filled if c.role is ColumnRole.TEXT]
    best = texts or filled
    return best[0] if best else None


def _row_names(column: Column) -> tuple[str, ...]:
    if column.role is ColumnRole.TEXT:
        return tuple("" if v is None else str(v).strip() for v in column.values.tolist())
    return tuple(_number_name(v) for v in column.values.tolist())


def _number_name(value: float) -> str:
    """A number as the table shows it."""
    if math.isnan(value):
        return ""
    if math.isfinite(value) and value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value) if math.isfinite(value) else format_number(value)


def table_inputs(table: Table, spec: ChartSpec) -> tuple[HeatInputs, int]:
    """The cells that the heat map ``spec`` draws of ``table`` (with its excluded values
    left out: :meth:`Table.included`), and how many of its series are gone."""
    by_source = {s.group_id or s.column_ids[0]: s for s in series(table)}
    categories = {c.id: c.name for c in table.category_groups}
    names: list[str] = []
    columns: list[tuple[FloatArray, ...]] = []
    excluded: list[npt.NDArray[np.bool_] | None] = []
    missing = 0

    def add(name: str, ids: Sequence[str]) -> None:
        names.append(name)
        columns.append(tuple(np.array(table.column(c).values, dtype=np.float64) for c in ids))
        rows = [r for c in ids for r in table.left_out.get(c, ())]
        mask = None
        if rows:
            mask = np.zeros(len(columns[-1][0]), dtype=np.bool_)
            mask[rows] = True
        excluded.append(mask)

    for style in spec.series:
        found = by_source.get(style.source)
        if found is None:
            missing += 1
            continue
        if not style.visible:
            continue
        category = categories.get(found.category_id or "")
        end = f" ({category})" if category else ""
        if spec.heat_map.every_replicate and len(found.column_ids) > 1:
            for i, column_id in enumerate(found.column_ids):
                own = table.column(column_id).name or f"{found.name} {i + 1}"
                add(own + end, (column_id,))
        else:
            add(found.name + end, found.column_ids)
    n_rows = len(columns[0][0]) if columns else 0
    namer = row_name_column(table, spec)
    row_names = _row_names(namer) if namer is not None else ("",) * n_rows
    # Empty rows at the end of the table are no rows of the map.
    used = 0
    for replicates, mask in zip(columns, excluded, strict=True):
        filled = np.any([~np.isnan(v) for v in replicates], axis=0)
        if mask is not None:
            filled |= mask
        if filled.any():
            used = max(used, n_rows - int(np.argmax(filled[::-1])))
    used = max(used, max((i + 1 for i, name in enumerate(row_names) if name), default=0))
    used = min(used, n_rows)
    if namer is None:
        row_names = tuple(str(i + 1) for i in range(used))
    return (
        HeatInputs(
            tuple(names),
            tuple(tuple(v[:used] for v in replicates) for replicates in columns),
            tuple(None if m is None else m[:used] for m in excluded),
            row_names[:used],
            numbered=namer is None,
        ),
        missing,
    )


# --- compute -----------------------------------------------------------------------------


def _finite_range(values: FloatArray) -> tuple[float, float]:
    finite = values[np.isfinite(values)]
    if len(finite) == 0:
        return math.nan, math.nan
    return float(np.min(finite)), float(np.max(finite))


def cell_values(columns: Sequence[Sequence[FloatArray]]) -> FloatArray:
    """The cells (rows × columns): the mean of the replicates of each column in each row, or
    the value itself where there is one array."""
    if not columns:
        return np.empty((0, 0))
    return np.column_stack([c[0] if len(c) == 1 else row_stats(c).mean for c in columns])


def replicate_sizes(columns: Sequence[Sequence[FloatArray]]) -> FloatArray:
    """The largest replicate behind each cell, as an absolute value (NaN: there is none)."""
    if not columns:
        return np.empty((0, 0))
    return np.column_stack([np.fmax.reduce([np.abs(v) for v in c]) for c in columns])


def z_scores(cells: FloatArray, sizes: FloatArray, *, by_row: bool) -> FloatArray:
    """Each cell minus the mean of its row (or column), divided by its SD with n - 1.

    A row or column has none (NaN) with fewer than 2 values, with an infinite value, or when
    its values are equal but for rounding: the SD is then at most 10 epsilon times the largest
    replicate behind them (``sizes``). Means are rounded in proportion to their replicates,
    which are much larger than the means when positive and negative ones cancel out.
    """
    axis = 1 if by_row else 0
    known = ~np.isnan(cells)
    infinite = np.any(np.isinf(cells), axis=axis, keepdims=True)
    values = np.where(known & ~infinite, cells, 0.0)
    n = np.count_nonzero(known, axis=axis, keepdims=True)
    largest = np.max(np.where(known, sizes, 0.0), axis=axis, keepdims=True, initial=0.0)
    mean = np.sum(values, axis=axis, keepdims=True) / np.maximum(n, 1)
    away = np.where(known, values - mean, 0.0)
    # The mean is rounded too; what that leaves is taken off again.
    away -= np.where(known, np.sum(away, axis=axis, keepdims=True) / np.maximum(n, 1), 0.0)
    sd = np.sqrt(np.sum(away * away, axis=axis, keepdims=True) / np.maximum(n - 1, 1))
    none = (n < 2) | infinite | (sd <= 10 * np.finfo(np.float64).eps * largest)
    scores: FloatArray = np.full(cells.shape, np.nan)
    np.divide(away, sd, out=scores, where=known & ~none)
    return scores


def compute_heat(inputs: HeatInputs, scaling: Scaling) -> tuple[HeatData, list[str]]:
    """The cells of a table to colour, and what to say about them."""
    cells = cell_values(inputs.columns)
    state = np.full(cells.shape, Cell.VALUE, dtype=np.uint8)
    state[np.isnan(cells)] = Cell.EMPTY
    for j, mask in enumerate(inputs.excluded):
        if mask is not None:
            state[mask & np.isnan(cells[:, j]), j] = Cell.EXCLUDED
    notes: list[str] = []
    values = cells
    if scaling is not Scaling.NONE and cells.size:
        values = z_scores(cells, replicate_sizes(inputs.columns), by_row=scaling is Scaling.ROW)
        lost = (state == Cell.VALUE) & np.isnan(values)
        state[lost] = Cell.NO_SCORE
        n = int(np.count_nonzero(lost.any(axis=1 if scaling is Scaling.ROW else 0)))
        if n:
            what = scaling.value if n == 1 else f"{scaling.value}s"
            notes.append(
                f"{n} {what} {'has' if n == 1 else 'have'} no z-scores: fewer than 2 values, "
                "equal values or an infinite value."
            )
    replicated = any(len(c) > 1 for c in inputs.columns)
    counts = None
    if replicated:
        counts = np.column_stack(
            [np.sum([~np.isnan(v) for v in c], axis=0, dtype=np.int64) for c in inputs.columns]
        )
    low, high = _finite_range(values)
    data = HeatData(
        inputs.names, inputs.row_names, values, cells, state, low, high, counts, scaling
    )
    return data, notes


def matrix_heat(matrix: CorrelationMatrix, sources: Sequence[str]) -> HeatData:
    """The correlations of the variables ``sources``, in that order."""
    at = [matrix.ids.index(s) for s in sources if s in matrix.ids]
    grid = np.array(matrix.r, dtype=np.float64).reshape(len(matrix.ids), len(matrix.ids))
    values = grid[np.ix_(at, at)]
    pairs = np.array(matrix.n, dtype=np.int64).reshape(grid.shape)[np.ix_(at, at)]
    state = np.where(np.isnan(values), Cell.NO_RESULT, Cell.VALUE).astype(np.uint8)
    names = tuple(matrix.names[i] for i in at)
    low, high = _finite_range(values)
    return HeatData(names, names, values, values, state, low, high, pairs, symbol=matrix.symbol)


# --- the colour range --------------------------------------------------------------------


def color_range(spec: ChartSpec, data: HeatData | None) -> tuple[float, float]:
    """The values at the two ends of the colour bar. Auto: from the smallest to the largest
    value, equally far to both sides of the middle of a diverging scale, and from -1 to 1
    for correlations."""
    low, high = (data.low, data.high) if data is not None else (math.nan, math.nan)
    if not (math.isfinite(low) and math.isfinite(high)):
        low, high = 0.0, 1.0
    axis, middle = spec.y2_axis, spec.heat_map.middle
    if data is not None and data.symbol:
        low, high = -1.0, 1.0
    elif spec.heat_map.diverging:
        known = [abs(v - middle) for v in (axis.minimum, axis.maximum) if v is not None]
        reach = known[0] if known else max(high - middle, middle - low)
        reach = reach or abs(middle) * 0.1 or 1.0
        low, high = middle - reach, middle + reach
    elif low == high:
        half = abs(low) * 0.1 or 1.0
        low, high = low - half, high + half
    low = axis.minimum if axis.minimum is not None else low
    high = axis.maximum if axis.maximum is not None else high
    if not low < high:
        # A typed end on the wrong side of the automatic other end.
        if axis.maximum is None:
            high = low + (abs(low) * 0.1 or 1.0)
        else:
            low = high - (abs(high) * 0.1 or 1.0)
    return low, high
