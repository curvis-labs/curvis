"""Plates: the wells of a microplate, their readings, and the table they fill (SPEC.md,
Plate layouts).

A :class:`Plate` belongs to one table (:attr:`curvis.data.table.Table.plate`) and is never
changed in place: an edit makes a new plate, and :func:`filled` says what its table holds.
Wells are numbered down the columns, from 0: A1, B1, …, H1, A2, …

**The table** (validated against ``validation/r/scripts/plate.R``). Wells with the same role,
name, concentration and dilution factor are replicates. Three shapes (:class:`Shape`):

- *Curve* (the plate has a standard with a concentration): a row per kind of well, with
  Sample, Concentration, Dilution factor and the replicate group Reading. Standards come
  first, then samples and controls in the order of their first well. Only standards have a
  concentration there, so the others are unknowns.
- *Doses* (samples with concentrations, no standards): a row per concentration and a
  replicate group per sample.
- *Groups* (no concentrations): a column per sample.

The columns of the table keep their ids as long as the sample they hold is on the plate, also
when it is renamed (:attr:`Plate.links`), so analyses and graphs stay on their data.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import cached_property
from typing import Any

from curvis.data.ids import new_id
from curvis.data.names import name_key
from curvis.data.roles import ColumnRole

PLATE_SIZES: dict[int, tuple[int, int]] = {
    6: (2, 3),
    12: (3, 4),
    24: (4, 6),
    48: (6, 8),
    96: (8, 12),
    384: (16, 24),
}
"""(rows, columns) by number of wells."""

DEFAULT_UNIT = "pg/mL"
STANDARD_NAME = "Standard"
"""What the Sample column says for a standard."""
SAMPLE_COLUMN = "Sample"
CONCENTRATION_COLUMN = "Concentration"
DILUTION_COLUMN = "Dilution factor"
READING_GROUP = "Reading"
MAX_WELL_NAME = 100

UNIT_GROUPS: tuple[tuple[str, tuple[tuple[str, float], ...]], ...] = (
    ("Mass", (("pg/mL", 1.0), ("ng/mL", 1e3), ("µg/mL", 1e6), ("mg/mL", 1e9))),
    ("Molar", (("pM", 1.0), ("nM", 1e3), ("µM", 1e6), ("mM", 1e9))),
    ("Activity", (("mU/mL", 1.0), ("U/mL", 1e3))),
    ("International units", (("mIU/mL", 1.0), ("IU/mL", 1e3))),
)
"""The concentration units offered, by kind, with their size."""


class WellRole(StrEnum):
    EMPTY = "empty"
    STANDARD = "standard"
    SAMPLE = "sample"
    CONTROL = "control"
    BLANK = "blank"

    @property
    def label(self) -> str:
        return self.value.capitalize()

    @property
    def is_named(self) -> bool:
        """Samples and controls have a name and a dilution factor."""
        return self in (WellRole.SAMPLE, WellRole.CONTROL)


class Shape(StrEnum):
    CURVE = "curve"
    DOSES = "doses"
    GROUPS = "groups"


@dataclass(frozen=True, slots=True)
class Well:
    """What is in a well (not its reading)."""

    role: WellRole = WellRole.EMPTY
    name: str = ""
    concentration: float | None = None
    dilution: float | None = None
    """The dilution factor of a sample or control: 10 is 1 part in 10 parts in total."""


EMPTY_WELL = Well()


@dataclass(frozen=True)
class PlateLayout:
    """A saved plate layout: a plate without its readings."""

    name: str
    rows: int
    columns: int
    wells: tuple[Well, ...]
    unit: str = DEFAULT_UNIT
    subtract_blank: bool = False
    id: str = field(default_factory=new_id)

    def __post_init__(self) -> None:
        _check_size(self.rows, self.columns, self.wells)


def _check_size(rows: int, columns: int, wells: Sequence[object]) -> None:
    if (rows, columns) not in PLATE_SIZES.values():
        raise ValueError(f"there is no plate of {rows} by {columns} wells")
    if len(wells) != rows * columns:
        raise ValueError(f"a plate of {rows} by {columns} wells cannot have {len(wells)}")


@dataclass(frozen=True)
class Plate:
    """The wells of a plate, their readings, and the ids of the columns they fill."""

    rows: int = 8
    columns: int = 12
    wells: tuple[Well, ...] = ()
    readings: tuple[float | None, ...] = ()
    left_out: frozenset[int] = frozenset()
    """The wells whose reading is left out: kept, but an excluded value in the table."""
    unit: str = DEFAULT_UNIT
    subtract_blank: bool = False
    links: Mapping[str, str] = field(default_factory=dict)
    """The ids of the table's columns and groups by what they hold (:class:`Filled`). Those
    of samples that are not on the plate now are kept, for when they come back."""

    def __post_init__(self) -> None:
        n = self.rows * self.columns
        if not self.wells:
            object.__setattr__(self, "wells", (EMPTY_WELL,) * n)
        if not self.readings:
            object.__setattr__(self, "readings", (None,) * n)
        _check_size(self.rows, self.columns, self.wells)
        _check_size(self.rows, self.columns, self.readings)
        if any(i not in range(n) for i in self.left_out):
            raise ValueError("a well that is left out is not on the plate")

    @classmethod
    def of_size(cls, wells: int, unit: str = DEFAULT_UNIT) -> Plate:
        rows, columns = PLATE_SIZES[wells]
        return cls(rows, columns, unit=unit)

    @property
    def is_empty(self) -> bool:
        """Nothing is in the wells, and there are no readings."""
        return all(w == EMPTY_WELL for w in self.wells) and all(y is None for y in self.readings)

    @property
    def size(self) -> int:
        return self.rows * self.columns

    def index(self, row: int, column: int) -> int:
        return column * self.rows + row

    def position(self, well: int) -> tuple[int, int]:
        """(row, column) of a well, from 0."""
        return well % self.rows, well // self.rows

    def well_name(self, well: int) -> str:
        """The name of a well on the plate: "A1"."""
        row, column = self.position(well)
        return f"{chr(ord('A') + row)}{column + 1}"

    def with_wells(self, changes: Mapping[int, Well]) -> Plate:
        wells = list(self.wells)
        for i, well in changes.items():
            wells[i] = well
        return replace(self, wells=tuple(wells))

    def with_readings(self, changes: Mapping[int, float | None]) -> Plate:
        """New readings; a well with a new reading is not left out any more."""
        readings = list(self.readings)
        for i, value in changes.items():
            readings[i] = value
        return replace(self, readings=tuple(readings), left_out=self.left_out - changes.keys())

    def without_readings(self) -> Plate:
        return replace(self, readings=(None,) * self.size, left_out=frozenset())

    def layout(self, name: str) -> PlateLayout:
        return PlateLayout(
            name, self.rows, self.columns, self.wells, self.unit, self.subtract_blank
        )

    def with_layout(self, layout: PlateLayout) -> Plate:
        """The plate with a saved layout; the readings stay. For a layout of its size."""
        if (layout.rows, layout.columns) != (self.rows, self.columns):
            raise ValueError("this plate layout is for another plate size")
        return replace(
            self, wells=layout.wells, unit=layout.unit, subtract_blank=layout.subtract_blank
        )

    @cached_property
    def blank(self) -> Blank:
        values = [
            y
            for i, (w, y) in enumerate(zip(self.wells, self.readings, strict=True))
            if w.role is WellRole.BLANK and y is not None and i not in self.left_out
        ]
        return Blank(math.fsum(values) / len(values) if values else math.nan, len(values))

    @property
    def lacks_blank(self) -> bool:
        """The blank should be subtracted and there is none, so the table has no values."""
        return self.subtract_blank and self.blank.n == 0

    @cached_property
    def kinds(self) -> tuple[Kind, ...]:
        """The kinds of well in the table, standards first, then in the order of the first
        well of each."""
        found: dict[tuple[object, ...], list[int]] = {}
        for i, well in enumerate(self.wells):
            if well.role in (WellRole.EMPTY, WellRole.BLANK) or well_problem(well):
                continue
            found.setdefault(_kind_key(well), []).append(i)
        kinds = [Kind(self.wells[w[0]], tuple(w)) for w in found.values()]
        kinds.sort(key=lambda k: k.well.role is not WellRole.STANDARD)
        return tuple(kinds)

    @cached_property
    def shape(self) -> Shape:
        if not self.kinds or any(k.well.role is WellRole.STANDARD for k in self.kinds):
            return Shape.CURVE
        if any(k.well.concentration is not None for k in self.kinds):
            return Shape.DOSES
        return Shape.GROUPS

    def replicates(self, well: int) -> tuple[int, ...]:
        """The wells that are replicates of ``well``, itself included; () if it is not in
        the table."""
        return next((k.wells for k in self.kinds if well in k.wells), ())

    @cached_property
    def problems(self) -> dict[int, str]:
        """The wells that stay out of the table although they hold something, and why."""
        out = {}
        for i, (well, y) in enumerate(zip(self.wells, self.readings, strict=True)):
            problem = well_problem(well)
            if well.role is WellRole.EMPTY and y is not None:
                problem = "No role"
            if problem:
                out[i] = problem
        return out


@dataclass(frozen=True)
class Blank:
    """The mean of the blanks with a reading that are not left out, and how many they are."""

    mean: float
    n: int


@dataclass(frozen=True)
class Kind:
    """Wells that are replicates of each other, in the order of the wells."""

    well: Well
    wells: tuple[int, ...]


def well_problem(well: Well) -> str:
    """What a well needs before it can be in the table, or ""."""
    if well.role is WellRole.STANDARD and well.concentration is None:
        return "No concentration"
    if well.role.is_named and not well.name.strip():
        return "No name"
    return ""


def _kind_key(well: Well) -> tuple[object, ...]:
    if well.role is WellRole.STANDARD:  # a name or a dilution factor means nothing there
        return (well.role, well.concentration)
    return (well.role, name_key(well.name), well.concentration, well.dilution)


# --- the table of a plate ---------------------------------------------------------------


@dataclass(frozen=True)
class FilledGroup:
    key: str
    name: str


@dataclass(frozen=True)
class FilledColumn:
    """A column of the table, with the wells its values come from."""

    key: str
    """What it holds: stays the same while that is on the plate."""
    name: str
    role: ColumnRole
    values: tuple[Any, ...]
    unit: str = ""
    group: str | None = None
    """The key of its replicate group."""
    excluded: frozenset[int] = frozenset()
    wells: tuple[int | None, ...] = ()


@dataclass(frozen=True)
class Filled:
    """What a plate puts in its table."""

    shape: Shape
    columns: tuple[FilledColumn, ...]
    groups: tuple[FilledGroup, ...]
    row_keys: tuple[tuple[object, ...], ...]
    """What each row holds, to find it again after a change."""
    row_wells: tuple[frozenset[int], ...]

    @property
    def n_rows(self) -> int:
        return len(self.row_keys)


_SEP = "\x1f"


def filled(plate: Plate) -> Filled:
    """The columns, groups and rows of the table of ``plate``."""
    blank = plate.blank
    taken = plate.readings
    if plate.subtract_blank:
        taken = tuple(None if y is None or not blank.n else y - blank.mean for y in taken)

    def reading_column(
        key: str, name: str, wells: Sequence[int | None], group: str | None
    ) -> FilledColumn:
        values = tuple(None if w is None else taken[w] for w in wells)
        excluded = frozenset(r for r, w in enumerate(wells) if w is not None and w in left_out)
        return FilledColumn(key, name, ColumnRole.Y, values, "", group, excluded, tuple(wells))

    left_out = plate.left_out
    build = {Shape.CURVE: _curve, Shape.DOSES: _doses, Shape.GROUPS: _groups}[plate.shape]
    return build(plate, reading_column)


type _ReadingColumn = Callable[[str, str, Sequence[int | None], str | None], FilledColumn]


def _at(wells: Sequence[int], i: int) -> int | None:
    return wells[i] if i < len(wells) else None


def _curve(plate: Plate, reading_column: _ReadingColumn) -> Filled:
    kinds = plate.kinds
    standard = [k.well.role is WellRole.STANDARD for k in kinds]
    columns = [
        FilledColumn(
            "sample",
            SAMPLE_COLUMN,
            ColumnRole.TEXT,
            tuple(
                STANDARD_NAME if s else k.well.name for s, k in zip(standard, kinds, strict=True)
            ),
        ),
        FilledColumn(
            "concentration",
            CONCENTRATION_COLUMN,
            ColumnRole.X,
            tuple(
                k.well.concentration if s else None for s, k in zip(standard, kinds, strict=True)
            ),
            plate.unit,
        ),
        FilledColumn(
            "dilution",
            DILUTION_COLUMN,
            ColumnRole.X,
            tuple(None if s else k.well.dilution for s, k in zip(standard, kinds, strict=True)),
        ),
    ]
    width = max((len(k.wells) for k in kinds), default=1)
    columns += [
        reading_column(
            f"reading{_SEP}{i}", f"Replicate {i + 1}", [_at(k.wells, i) for k in kinds], "reading"
        )
        for i in range(width)
    ]
    return Filled(
        Shape.CURVE,
        tuple(columns),
        (FilledGroup("reading", READING_GROUP),),
        tuple(_kind_key(k.well) for k in kinds),
        tuple(frozenset(k.wells) for k in kinds),
    )


def _series_names(kinds: Iterable[Kind]) -> dict[tuple[object, ...], str]:
    """A name for each sample of a plate without standards, by role, name and dilution
    factor: its own, with the factor or "control" where that is needed to tell two apart."""
    wells = {_series_key(k.well): k.well for k in reversed(list(kinds))}
    factors: dict[tuple[object, ...], set[float | None]] = {}
    roles: dict[str, set[WellRole]] = {}
    for w in wells.values():
        factors.setdefault((w.role, name_key(w.name)), set()).add(w.dilution)
        roles.setdefault(name_key(w.name), set()).add(w.role)
    names = {}
    for key, w in wells.items():
        name = w.name
        if w.role is WellRole.CONTROL and len(roles[name_key(w.name)]) > 1:
            name += " (control)"
        if len(factors[w.role, name_key(w.name)]) > 1:
            factor = "no factor" if w.dilution is None else f"DF {w.dilution:.6g}"
            name += f" ({factor})"
        names[key] = name
    return names


def _series_key(well: Well) -> tuple[object, ...]:
    return (well.role, name_key(well.name), well.dilution)


def _series_link(key: tuple[object, ...]) -> str:
    return _SEP.join(["series", *("" if k is None else str(k) for k in key)])


def _by_series(plate: Plate) -> dict[tuple[object, ...], list[Kind]]:
    series: dict[tuple[object, ...], list[Kind]] = {}
    for kind in plate.kinds:
        series.setdefault(_series_key(kind.well), []).append(kind)
    return series


def _doses(plate: Plate, reading_column: _ReadingColumn) -> Filled:
    doses = dict.fromkeys(k.well.concentration for k in plate.kinds)
    rows = [d for d in doses if d is not None] + ([None] if None in doses else [])
    names = _series_names(plate.kinds)
    columns = [
        FilledColumn("concentration", CONCENTRATION_COLUMN, ColumnRole.X, tuple(rows), plate.unit)
    ]
    groups = []
    for key, kinds in _by_series(plate).items():
        link = _series_link(key)
        groups.append(FilledGroup(link, names[key]))
        wells = {k.well.concentration: k.wells for k in kinds}
        for i in range(max(len(w) for w in wells.values())):
            at = [_at(wells.get(d, ()), i) for d in rows]
            columns.append(reading_column(f"{link}{_SEP}{i}", f"{names[key]} {i + 1}", at, link))
    held: dict[float | None, set[int]] = {d: set() for d in rows}
    for kind in plate.kinds:
        held[kind.well.concentration].update(kind.wells)
    return Filled(
        Shape.DOSES,
        tuple(columns),
        tuple(groups),
        tuple(("dose", d) for d in rows),
        tuple(frozenset(held[d]) for d in rows),
    )


def _groups(plate: Plate, reading_column: _ReadingColumn) -> Filled:
    names = _series_names(plate.kinds)
    n_rows = max(len(k.wells) for k in plate.kinds)
    columns = [
        reading_column(
            f"{_series_link(key)}{_SEP}0",
            names[key],
            [_at(kinds[0].wells, r) for r in range(n_rows)],
            None,
        )
        for key, kinds in _by_series(plate).items()
    ]
    rows = tuple(("replicate", r) for r in range(n_rows))
    return Filled(Shape.GROUPS, tuple(columns), (), rows, (frozenset(),) * n_rows)


# --- following a change -------------------------------------------------------------------


def linked(plate: Plate, before: Plate | None = None) -> Plate:
    """``plate`` with an id for everything in its table. After a change from ``before``, a
    sample that holds exactly the wells an old one held is that sample renamed: its columns
    keep their ids."""
    links = dict(plate.links)
    after = filled(plate)
    if before is not None and plate.shape is before.shape and plate.shape is not Shape.CURVE:
        old = {_series_link(k): _wells_of(v) for k, v in _by_series(before).items()}
        new = {_series_link(k): _wells_of(v) for k, v in _by_series(plate).items()}
        gone = {wells: key for key, wells in old.items() if key not in new}
        for key, wells in new.items():
            was = gone.get(wells) if key not in old else None
            if was is not None:
                _move_links(links, was, key)
    for key in [*(c.key for c in after.columns), *(f"group:{g.key}" for g in after.groups)]:
        if key not in links:
            links[key] = new_id()
    return replace(plate, links=links)


def _wells_of(kinds: Sequence[Kind]) -> frozenset[int]:
    return frozenset(w for k in kinds for w in k.wells)


def _move_links(links: dict[str, str], was: str, now: str) -> None:
    for key in list(links):
        bare = key.removeprefix("group:")
        if bare == was or bare.startswith(was + _SEP):
            links[key[: len(key) - len(bare)] + now + bare[len(was) :]] = links.pop(key)


def moved_rows(before: Filled, after: Filled) -> list[int | None]:
    """For each row of ``after``, the row of ``before`` that held the same sample (or
    concentration, or replicate): the one with the same contents, else one whose contents
    are gone and that shares the most wells with it."""
    old = {key: r for r, key in enumerate(before.row_keys)}
    out: list[int | None] = [old.get(key) for key in after.row_keys]
    if before.shape is not after.shape:
        out = [None] * after.n_rows
    free = set(range(before.n_rows)) - {r for r in out if r is not None}
    for i, wells in enumerate(after.row_wells):
        if out[i] is not None or not free:
            continue
        best = max(free, key=lambda r: (len(before.row_wells[r] & wells), -r))
        if before.row_wells[best] & wells:
            out[i] = best
            free.remove(best)
    return out


# --- units --------------------------------------------------------------------------------


def unit_ratio(old: str, new: str) -> float | None:
    """What a number in ``old`` is multiplied by to be in ``new``; None if they are not of
    one kind."""
    for _kind, units in UNIT_GROUPS:
        sizes = dict(units)
        if old in sizes and new in sizes:
            return sizes[old] / sizes[new]
    return None


def converted(value: float, ratio: float) -> float:
    """``value`` times ``ratio`` without the digits that rounding adds (0.1 · 1000 = 100)."""
    return float(f"{value * ratio:.15g}")


def with_unit(plate: Plate, unit: str, *, convert: bool) -> Plate:
    """The plate with another concentration unit, its numbers converted or as they are."""
    if not convert:
        return replace(plate, unit=unit)
    ratio = unit_ratio(plate.unit, unit)
    if ratio is None:
        raise ValueError(f"{plate.unit} cannot be converted to {unit}")
    wells = tuple(
        w
        if w.concentration is None
        else replace(w, concentration=converted(w.concentration, ratio))
        for w in plate.wells
    )
    return replace(plate, unit=unit, wells=wells)


# --- JSON ---------------------------------------------------------------------------------


def _wells_to_json(wells: Sequence[Well]) -> list[Any]:
    return [
        None if w == EMPTY_WELL else [w.role.value, w.name, w.concentration, w.dilution]
        for w in wells
    ]


def _number(value: Any, what: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{what} is not a number")
    return float(value)


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{what} is not text")
    return value


def _list(value: Any, what: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{what} is not a list")
    return value


def _dict(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{what} is not valid")
    return value


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{what} must be true or false")
    return value


def _size(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{what} is not a whole number")
    return value


def _wells_from_json(data: Any) -> tuple[Well, ...]:
    wells = []
    for item in _list(data, "plate wells"):
        if item is None:
            wells.append(EMPTY_WELL)
            continue
        if len(_list(item, "a well")) != 4:
            raise ValueError("a well is not valid")
        role, name, concentration, dilution = item
        wells.append(
            Well(
                WellRole(_text(role, "a well's role")),
                _text(name, "a well's name"),
                _number(concentration, "a concentration"),
                _number(dilution, "a dilution factor"),
            )
        )
    return tuple(wells)


def _layout_part(plate: Plate | PlateLayout) -> dict[str, Any]:
    return {
        "rows": plate.rows,
        "columns": plate.columns,
        "wells": _wells_to_json(plate.wells),
        "unit": plate.unit,
        "subtract_blank": plate.subtract_blank,
    }


def plate_to_json(plate: Plate) -> dict[str, Any]:
    return {
        **_layout_part(plate),
        "readings": list(plate.readings),
        "left_out": sorted(plate.left_out),
        "links": dict(plate.links),
    }


def plate_from_json(data: Any) -> Plate:
    """The plate in ``data``; raises ``ValueError`` if it is not valid."""
    obj = _dict(data, "the plate")
    links = _dict(obj.get("links"), "the links of the plate")
    return Plate(
        _size(obj.get("rows"), "the plate's rows"),
        _size(obj.get("columns"), "the plate's columns"),
        _wells_from_json(obj.get("wells")),
        tuple(_number(v, "a reading") for v in _list(obj.get("readings"), "plate readings")),
        frozenset(_size(i, "a well") for i in _list(obj.get("left_out"), "wells left out")),
        _text(obj.get("unit"), "the plate's unit"),
        _bool(obj.get("subtract_blank"), "subtract_blank"),
        {k: _text(v, "a link of the plate") for k, v in links.items()},
    )


def plate_layout_to_json(layout: PlateLayout) -> dict[str, Any]:
    return {"id": layout.id, "name": layout.name, **_layout_part(layout)}


def plate_layout_from_json(data: Any) -> PlateLayout:
    """The saved layout in ``data``; raises ``ValueError`` if it is not valid."""
    obj = _dict(data, "a plate layout")
    name = _text(obj.get("name"), "a plate layout's name").strip()
    if not name:
        raise ValueError("a plate layout needs a name")
    return PlateLayout(
        name,
        _size(obj.get("rows"), "the plate's rows"),
        _size(obj.get("columns"), "the plate's columns"),
        _wells_from_json(obj.get("wells")),
        _text(obj.get("unit"), "the plate's unit"),
        _bool(obj.get("subtract_blank"), "subtract_blank"),
        _text(obj.get("id"), "a plate layout's id"),
    )


def filled_ids(plate: Plate) -> list[str | None]:
    """The ids of the columns that ``plate`` fills, in order (None: it has no id for one)."""
    return [plate.links.get(c.key) for c in filled(plate).columns]
