"""Anchored values: links to numbers in the results of analyses (SPEC.md, Graphs: anchored
values).

A :class:`ValueRef` says which number of which analysis is meant. It names the result table,
the row and the column by their labels, as the Results panel shows them, so it stays with
"Km of Control" when rows are added above it. The names of columns and groups inside a label
are stored as their ids (:func:`keyed`), so renaming them, or swapping two names, keeps the
link on the same data.

:func:`find` looks a link up in a result. When it cannot tell for certain which number is
meant, it finds none: a wrong number is worse than none.

An :class:`AnchoredValue` is a link with the way it is written in a text
(:class:`ValueFormat`). Pure functions, no Qt.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from curvis.analysis.result import (
    DEFAULT_P_DISPLAY,
    SIGNIFICANT_DIGITS,
    Cell,
    Kind,
    PDisplay,
    Result,
    ResultColumn,
    p_phrase,
    power_of_ten,
    rounded,
    shown,
)

if TYPE_CHECKING:
    from curvis.analysis.base import Analysis
    from curvis.data import Table

UNAVAILABLE = "?"
"""What a text shows for a value that is not in the results any more."""
VALUE_HEADING = "Value"
"""The column of the named values of a result."""
ROW_NUMBERS = frozenset({"Row", "Peak", "Replicate"})
"""Headings of whole numbers that name a row (others are results)."""

_OPEN, _CLOSE = "\ue000", "\ue001"
"""Around an id in a stored label (private-use characters, which no name can be typed with)."""


# --- which value -------------------------------------------------------------------------


@dataclass(frozen=True)
class ValueRef:
    """One number in the results of an analysis, by the labels around it."""

    analysis_id: str
    table: str | None
    """The title of its result table (None: the named values above the tables)."""
    row: tuple[str, ...]
    """The labels that name its row."""
    column: str = VALUE_HEADING
    nth: int = 0
    """Which one it is of the :attr:`of` numbers with the same labels."""
    of: int = 1


@dataclass(frozen=True)
class Found:
    """A number that was looked up, and how the results show it."""

    value: float
    kind: Kind = Kind.NUMBER


@dataclass(frozen=True)
class Names:
    """The names in the labels of an analysis' results, with the ids they stand for."""

    ids: Mapping[str, str] = field(default_factory=dict)

    @staticmethod
    def of(table: Table, analysis: Analysis) -> Names:
        """The names of what ``analysis`` reads, and of the columns and groups of its table.
        A name that several of those share stands for none of them, except the name a group
        has in every category: it stands for the first of them."""
        ids: dict[str, str] = {}
        try:
            for choice in analysis.analysis_type.selected(table, analysis.inputs):
                ids.setdefault(choice.name, choice.id)
        except KeyError:
            pass
        others: dict[str, set[str]] = {}
        named = [(c.name, c.id) for c in table.columns]
        first: dict[str, str] = {}
        for group in table.replicate_groups:
            named.append((group.name, first.setdefault(group.name, group.id)))
        named += [(g.name, g.id) for g in table.category_groups]
        for name, item_id in named:
            others.setdefault(name, set()).add(item_id)
        for name, found in others.items():
            if len(found) == 1:
                ids.setdefault(name, next(iter(found)))
        return Names({name: i for name, i in ids.items() if name.strip()})

    def pattern(self) -> re.Pattern[str] | None:
        """Finds the names as whole words, the longest first."""
        if not self.ids:
            return None
        names = sorted(self.ids, key=len, reverse=True)
        return re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, names))})(?!\w)")


def keyed(names: Names) -> Callable[[str], str]:
    """Turns a label into the one that is stored: each name replaced by its id."""
    pattern = names.pattern()
    known: dict[str, str] = {}

    def key(label: str) -> str:
        if pattern is None:
            return label
        if label not in known:
            known[label] = pattern.sub(lambda m: f"{_OPEN}{names.ids[m.group()]}{_CLOSE}", label)
        return known[label]

    return key


@dataclass(frozen=True)
class Section:
    """A part of a result with a table of its own in the Results panel."""

    title: str | None
    columns: tuple[ResultColumn, ...]
    """Without those that only name the rows."""
    first: int
    """The index of the first of :attr:`columns` in the table."""
    rows: tuple[tuple[str, ...], ...]
    """The labels of each row."""
    cells: tuple[tuple[Cell, ...], ...]
    kinds: tuple[Kind, ...] | None = None
    """The kind of each row's value, for the named values."""

    def found(self, row: int, column: int) -> Found | None:
        """The number in a cell (None: it is empty, or a text)."""
        cell = self.cells[row][column]
        kind = self.kinds[row] if self.kinds is not None else self.columns[column].kind
        if cell is None:
            return None
        if isinstance(cell, str):
            # Whole numbers in a table of best-fit values are stored as they are shown.
            if not re.fullmatch(r"-?\d+", cell):
                return None
            return Found(float(cell), Kind.INTEGER)
        return None if math.isnan(cell) else Found(float(cell), kind)


def _names_row(column: ResultColumn) -> bool:
    if column.kind is Kind.INTEGER:
        return column.label in ROW_NUMBERS
    return column.kind in (Kind.TEXT, Kind.LABEL)


def sections(result: Result) -> Iterator[Section]:
    """The parts of ``result``, in the order the Results panel shows them."""
    if result.values:
        yield Section(
            None,
            (ResultColumn(VALUE_HEADING),),
            1,
            tuple((v.label,) for v in result.values),
            tuple((v.value,) for v in result.values),
            tuple(v.kind for v in result.values),
        )
    for table in result.tables:
        first = 0
        while first < len(table.columns) and _names_row(table.columns[first]):
            first += 1
        columns = table.columns
        yield Section(
            table.title,
            columns[first:],
            first,
            tuple(
                tuple(shown(c, columns[i].kind) for i, c in enumerate(row[:first]))
                for row in table.rows
            ),
            tuple(row[first:] for row in table.rows),
        )


def _is(stored: str, label: str, key: Callable[[str], str]) -> bool:
    """True if ``label`` is the one that was ``stored``. A label without names in it also
    counts when a column has since been given a name that is in it."""
    return key(label) == stored or (_OPEN not in stored and label == stored)


type _Place = tuple[int, int, int]
"""Section, row and column (of its :attr:`Section.columns`)."""


def _places(ref: ValueRef, result: Result, key: Callable[[str], str]) -> list[_Place]:
    """Every cell with the labels of ``ref``, in order."""
    places: list[_Place] = []
    for s, section in enumerate(sections(result)):
        if (section.title is None) != (ref.table is None):
            continue
        if section.title is not None and not _is(ref.table or "", section.title, key):
            continue
        columns = [i for i, c in enumerate(section.columns) if _is(ref.column, c.label, key)]
        if not columns:
            continue
        for r, labels in enumerate(section.rows):
            # A link made before the rows got one more label (the sample's name) has fewer.
            if len(labels) >= len(ref.row) and all(
                _is(stored, label, key) for stored, label in zip(ref.row, labels, strict=False)
            ):
                places.extend((s, r, c) for c in columns)
    return places


def place_of(ref: ValueRef, result: Result, names: Names) -> tuple[int, int, int] | None:
    """Where the number ``ref`` means is in ``result``: its section, row and column of the
    result table (None: it is not there, or not for certain)."""
    places = _places(ref, result, keyed(names))
    if len(places) != ref.of:
        return None
    section, row, column = places[ref.nth]
    return section, row, column + list(sections(result))[section].first


def find(ref: ValueRef, result: Result, names: Names) -> Found | None:
    """The number ``ref`` means in ``result`` (None: it is not there, or not for certain)."""
    place = place_of(ref, result, names)
    if place is None:
        return None
    section = list(sections(result))[place[0]]
    return section.found(place[1], place[2] - section.first)


def ref_at(
    analysis_id: str, result: Result, names: Names, section: int, row: int, column: int
) -> ValueRef | None:
    """The link to a cell: ``column`` counts all columns of the result table, as its grid
    does without the stars. None if the cell holds no number."""
    chosen = list(sections(result))[section]
    at = column - chosen.first
    if not (0 <= row < len(chosen.cells) and 0 <= at < len(chosen.columns)):
        return None
    if chosen.found(row, at) is None:
        return None
    key = keyed(names)
    ref = ValueRef(
        analysis_id,
        None if chosen.title is None else key(chosen.title),
        tuple(key(label) for label in chosen.rows[row]),
        key(chosen.columns[at].label),
    )
    places = _places(ref, result, key)
    return replace(ref, nth=places.index((section, row, at)), of=len(places))


def label_of(ref: ValueRef, names: Names) -> str:
    """What a value is called: "Km (Control)"."""
    by_id = {i: name for name, i in names.ids.items()}
    row = ", ".join(part for part in ref.row if part)
    column = "" if ref.column == VALUE_HEADING else ref.column
    text = f"{row} ({column})" if row and column else row or column
    return re.sub(f"{_OPEN}(.*?){_CLOSE}", lambda m: by_id.get(m.group(1), UNAVAILABLE), text)


# --- how it is written -------------------------------------------------------------------


class NumberStyle(StrEnum):
    """How an anchored value is written in a text."""

    RESULTS = "results"
    """As in the results: 4 significant digits, and a P value as "P = 0.0312"."""
    SIGNIFICANT = "significant"
    DECIMALS = "decimals"
    SCIENTIFIC = "scientific"

    @property
    def label(self) -> str:
        return {
            "results": "As in the results",
            "significant": "Significant digits",
            "decimals": "Decimals",
            "scientific": "Scientific",
        }[self.value]


MAX_DIGITS = 10


@dataclass(frozen=True)
class ValueFormat:
    style: NumberStyle = NumberStyle.RESULTS
    digits: int = 3
    """Significant digits, or the number of decimals (not with :attr:`NumberStyle.RESULTS`)."""


AS_IN_RESULTS = ValueFormat()


def format_problem(form: ValueFormat) -> str | None:
    lowest = 0 if form.style is NumberStyle.DECIMALS else 1
    if not lowest <= form.digits <= MAX_DIGITS:
        return f"a value has {lowest} to {MAX_DIGITS} digits"
    return None


def written(
    found: Found, form: ValueFormat = AS_IN_RESULTS, display: PDisplay = DEFAULT_P_DISPLAY
) -> str:
    """``found`` as a text shows it."""
    value = found.value
    if form.style is NumberStyle.RESULTS and found.kind is Kind.P_VALUE:
        return p_phrase(value, display)
    if form.style is NumberStyle.RESULTS and found.kind in (Kind.INTEGER, Kind.LABEL):
        return shown(value, found.kind)
    if math.isinf(value):
        return "∞" if value > 0 else "−∞"
    if form.style is NumberStyle.DECIMALS:
        text = f"{value:.{form.digits}f}"
        return text.lstrip("-") if float(text) == 0 else text
    if value == 0:
        return "0"
    digits = SIGNIFICANT_DIGITS if form.style is NumberStyle.RESULTS else form.digits
    if form.style is NumberStyle.SCIENTIFIC or not 1e-4 <= abs(value) < 1e6:
        return power_of_ten(value, digits)
    return rounded(value, digits)


@dataclass(frozen=True)
class AnchoredValue:
    """A link to a calculated number, in a text or in place of a typed number."""

    ref: ValueRef
    format: ValueFormat = AS_IN_RESULTS
    shown: str = field(default="", compare=False)
    """What a text shows for it: as it was last looked up ("": it was not found). Not part
    of the link, so it does not count when two are compared."""

    @property
    def text(self) -> str:
        return self.shown or UNAVAILABLE


@dataclass(frozen=True)
class LookedUp:
    """The numbers some links were found to mean (None: not found)."""

    values: Mapping[ValueRef, Found | None] = field(default_factory=dict)
    display: PDisplay = DEFAULT_P_DISPLAY

    def update(self, value: AnchoredValue) -> AnchoredValue:
        """``value`` with what it shows now (as it was, if it was not looked up)."""
        if value.ref not in self.values:
            return value
        found = self.values[value.ref]
        now = "" if found is None else written(found, value.format, self.display)
        return value if now == value.shown else replace(value, shown=now)


def look_up(
    refs: Sequence[ValueRef],
    results: Mapping[str, Result],
    names: Callable[[str], Names | None],
    display: PDisplay = DEFAULT_P_DISPLAY,
) -> LookedUp:
    """Look ``refs`` up in ``results``, by analysis id. ``names`` gives the names of an
    analysis (None: it was deleted)."""
    known: dict[str, Names | None] = {}
    values: dict[ValueRef, Found | None] = {}
    for ref in refs:
        analysis = ref.analysis_id
        if analysis not in known:
            known[analysis] = names(analysis)
        result, own = results.get(analysis), known[analysis]
        values[ref] = None if result is None or own is None else find(ref, result, own)
    return LookedUp(values, display)


# --- project files -----------------------------------------------------------------------


def ref_to_json(ref: ValueRef) -> dict[str, Any]:
    return {
        "analysis_id": ref.analysis_id,
        "table": ref.table,
        "row": list(ref.row),
        "column": ref.column,
        "nth": ref.nth,
        "of": ref.of,
    }


def ref_from_json(data: Any) -> ValueRef:
    """The inverse of :func:`ref_to_json`; ValueError if ``data`` is not one."""
    match data:
        case {
            "analysis_id": str(analysis_id),
            "table": (str() | None) as table,
            "row": [*row],
            "column": str(column),
            "nth": int(nth),
            "of": int(of),
        } if all(isinstance(label, str) for label in row) and 0 <= nth < of:
            return ValueRef(analysis_id, table, tuple(row), column, nth, of)
    raise ValueError("an anchored value is not valid")


def value_to_json(value: AnchoredValue) -> dict[str, Any]:
    return {
        "ref": ref_to_json(value.ref),
        "style": value.format.style.value,
        "digits": value.format.digits,
        "shown": value.shown,
    }


def value_from_json(data: Any) -> AnchoredValue:
    """The inverse of :func:`value_to_json`; ValueError if ``data`` is not one."""
    match data:
        case {"ref": ref, "style": str(style), "digits": int(digits), "shown": str(text)}:
            form = ValueFormat(NumberStyle(style), digits)
            problem = format_problem(form)
            if problem is not None:
                raise ValueError(problem)
            return AnchoredValue(ref_from_json(ref), form, text)
    raise ValueError("an anchored value is not valid")


__all__ = (
    "AS_IN_RESULTS",
    "MAX_DIGITS",
    "UNAVAILABLE",
    "AnchoredValue",
    "Found",
    "LookedUp",
    "Names",
    "NumberStyle",
    "Section",
    "ValueFormat",
    "ValueRef",
    "find",
    "format_problem",
    "keyed",
    "label_of",
    "look_up",
    "place_of",
    "ref_at",
    "ref_from_json",
    "ref_to_json",
    "sections",
    "value_from_json",
    "value_to_json",
    "written",
)
