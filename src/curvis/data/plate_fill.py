"""Filling many wells of a plate at once: roles and fields, numbered samples, dilution
series and pasted readings. Pure functions: they return what changes, by well."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from curvis.data.plate import EMPTY_WELL, Plate, Well, WellRole


@dataclass(frozen=True)
class Block:
    """A rectangle of wells, its rows and columns from 0 (the last ones included)."""

    top: int
    left: int
    bottom: int
    right: int

    @property
    def height(self) -> int:
        return self.bottom - self.top + 1

    @property
    def width(self) -> int:
        return self.right - self.left + 1

    @property
    def n(self) -> int:
        return self.height * self.width

    def wells(self, plate: Plate) -> list[int]:
        return [
            plate.index(r, c)
            for c in range(self.left, self.right + 1)
            for r in range(self.top, self.bottom + 1)
        ]

    def label(self, plate: Plate) -> str:
        """ "A3 to B4", or "A3" for one well."""
        first = plate.well_name(plate.index(self.top, self.left))
        last = plate.well_name(plate.index(self.bottom, self.right))
        return first if first == last else f"{first} to {last}"


def with_role(well: Well, role: WellRole) -> Well:
    """The well with another role: what the new role does not have is cleared."""
    if role is WellRole.STANDARD:
        return Well(role, concentration=well.concentration)
    if role.is_named:
        dilution = well.dilution if well.dilution is not None else 1.0
        return Well(role, well.name, well.concentration, dilution)
    return Well(role)


def set_field(
    plate: Plate, wells: Collection[int], field: str, value: str | float | None
) -> dict[int, Well]:
    """The wells with one field changed: "role", "name", "concentration" or "dilution".
    Wells whose role does not have the field stay as they are."""
    out = {}
    for i in wells:
        well = plate.wells[i]
        if field == "role":
            new = with_role(well, WellRole(str(value)))
        elif field == "name":
            new = replace(well, name=str(value or "").strip()) if well.role.is_named else well
        elif field == "concentration":
            has = well.role.is_named or well.role is WellRole.STANDARD
            new = replace(well, concentration=_number(value)) if has else well
        elif field == "dilution":
            new = replace(well, dilution=_number(value)) if well.role.is_named else well
        else:
            raise ValueError(f"a well has no {field}")
        if new != well:
            out[i] = new
    return out


def _number(value: str | float | None) -> float | None:
    return None if value is None else float(value)


def number_samples(
    plate: Plate,
    block: Block,
    name: str,
    first: int = 1,
    replicates: int = 2,
    *,
    replicates_across: bool = True,
    samples_down: bool = True,
    dilution: float = 1.0,
) -> dict[int, Well]:
    """ "Sample 1", "Sample 2", … in the block, each in ``replicates`` neighboring wells.
    Wells left over at the end of a row or column are not in the result."""
    if replicates < 1:
        raise ValueError("a sample needs at least one well")
    high, wide = (1, replicates) if replicates_across else (replicates, 1)
    n_rows, n_columns = block.height // high, block.width // wide
    places = (
        [(i, j) for j in range(n_columns) for i in range(n_rows)]
        if samples_down
        else [(i, j) for i in range(n_rows) for j in range(n_columns)]
    )
    out = {}
    for number, (i, j) in enumerate(places, start=first):
        well = Well(WellRole.SAMPLE, f"{name.strip()} {number}", None, dilution)
        for r in range(high):
            for c in range(wide):
                at = plate.index(block.top + i * high + r, block.left + j * wide + c)
                out[at] = well
    return out


class SeriesOf(StrEnum):
    STANDARD = "standard"
    SAMPLE = "sample"
    """One sample at falling concentrations (dose-response)."""
    DILUTED = "diluted"
    """One sample at rising dilution factors."""


def dilution_series(
    plate: Plate,
    block: Block,
    of: SeriesOf,
    start: float,
    fold: float,
    *,
    name: str = "",
    down: bool = True,
    last_zero: bool = False,
) -> dict[int, Well]:
    """A step per row (``down``) or column of the block, the wells beside it replicates."""
    if not (start > 0 and math.isfinite(start) and fold > 1 and math.isfinite(fold)):
        raise ValueError("a series needs a start above 0 and a step of more than 1-fold")
    steps = block.height if down else block.width
    out = {}
    for i in block.wells(plate):
        row, column = plate.position(i)
        step = row - block.top if down else column - block.left
        if of is SeriesOf.DILUTED:
            out[i] = Well(WellRole.SAMPLE, name.strip(), None, _short(start * fold**step))
            continue
        zero = last_zero and steps > 1 and step == steps - 1
        value = 0.0 if zero else _short(start / fold**step)
        if of is SeriesOf.STANDARD:
            out[i] = Well(WellRole.STANDARD, concentration=value)
        else:
            out[i] = Well(WellRole.SAMPLE, name.strip(), value, 1.0)
    return out


def _short(value: float) -> float:
    """8 digits are plenty for a dilution, and keep 1000 / 3 readable."""
    return float(f"{value:.8g}")


# --- readings -----------------------------------------------------------------------------


class GridError(ValueError):
    """A pasted grid does not fit on the plate. The message says why."""


@dataclass(frozen=True)
class PastedReadings:
    readings: dict[int, float | None]
    not_numbers: dict[int, str]
    """Text that is not a number, by well: its reading is empty."""


def parse_reading(text: str) -> float | None:
    """The number in ``text``, with a decimal point or comma; None if it is none."""
    text = text.strip()
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _without_headings(rows: list[list[str]], plate: Plate) -> list[list[str]]:
    """The grid without its column numbers and row letters, where it has them."""
    letters = [chr(ord("A") + r) for r in range(plate.rows)]
    head = [c.strip() for c in rows[0]]
    # "1 2 3 …" above the readings, with or without an empty (or "<>") corner.
    for skip in (1, 0):
        numbers = head[skip:]
        while numbers and not numbers[-1]:
            numbers.pop()
        corner_ok = skip == 0 or parse_reading(head[0]) is None
        in_order = numbers == [str(i) for i in range(1, len(numbers) + 1)]
        # "1 2" alone, without a corner, can also be two readings.
        if len(rows) > 1 and corner_ok and len(numbers) > (1 if skip else 2) and in_order:
            rows = rows[1:]
            break
    firsts = [r[0].strip().upper() for r in rows]
    if firsts and firsts == letters[: len(firsts)]:
        rows = [r[1:] for r in rows]
    return rows


def pasted_readings(plate: Plate, text: str, top: int, left: int) -> PastedReadings:
    """The readings in a copied grid, its first one in the well at (``top``, ``left``).
    Raises :class:`GridError` when it does not fit."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        raise GridError("There is nothing to paste.")
    rows = _without_headings([line.split("\t") for line in lines], plate)
    width = max((len(_trimmed(r)) for r in rows), default=0)
    if width == 0:
        raise GridError("There are no readings to paste.")
    height = len(rows)
    if top + height > plate.rows or left + width > plate.columns:
        fits = height <= plate.rows and width <= plate.columns
        do = "Select A1 first." if fits else "The plate is too small for them."
        at = plate.well_name(plate.index(top, left))
        raise GridError(f"{height} × {width} readings do not fit from {at}. {do}")
    readings: dict[int, float | None] = {}
    bad = {}
    for r, row in enumerate(rows):
        for c in range(width):
            cell = row[c].strip() if c < len(row) else ""
            i = plate.index(top + r, left + c)
            readings[i] = parse_reading(cell) if cell else None
            if cell and readings[i] is None:
                bad[i] = cell
    return PastedReadings(readings, dict(sorted(bad.items())))


def _trimmed(row: Sequence[str]) -> Sequence[str]:
    n = len(row)
    while n and not row[n - 1].strip():
        n -= 1
    return row[:n]


def cleared(plate: Plate, wells: Collection[int]) -> Mapping[int, Well]:
    return {i: EMPTY_WELL for i in wells if plate.wells[i] != EMPTY_WELL}
