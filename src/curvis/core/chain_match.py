"""Matching the columns of two tables, to put the analysis chain of one on the other
(SPEC.md, Reusing a table).

A table is a list of :class:`Item`: its X columns, its series (replicate groups and Y columns
without one), its Time + Event pairs, and the other columns. An item is matched by its full
name to one of the same kind, and what is left by its place among what is left of that kind.
The Error column of a matched series goes with it.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from enum import StrEnum

from curvis.charts.builder import error_column_of
from curvis.data import ColumnRole, Series, Table, full_name, name_key, series, survival_pairs
from curvis.data.layout import FULL_NAME_SEPARATOR


class ItemKind(StrEnum):
    X = "X"
    SERIES = "Y"
    PAIR = "Time + Event"
    ERROR = "Error"
    TIME = "Time"
    EVENT = "Event"
    TEXT = "Text"


@dataclass(frozen=True)
class Item:
    """Something in a table that can be matched."""

    kind: ItemKind
    id: str
    """As analyses and graphs call it: a replicate group, or a column (of a pair, Event)."""
    name: str
    """Its full name ("Male: Control")."""
    column_ids: tuple[str, ...]
    calculated: bool = False


class How(StrEnum):
    """How an item was matched."""

    NAME = "Same name"
    PLACE = "Same role and place"
    CHOSEN = "Chosen"
    NONE = "No match"


@dataclass(frozen=True)
class Match:
    item: Item
    target: Item | None = None
    how: How = How.NONE


def series_id(s: Series) -> str:
    return s.group_id or s.column_ids[0]


def series_name(table: Table, s: Series) -> str:
    """The name of a series, after its category's ("Male: Control")."""
    if s.category_id is None:
        return s.name
    return f"{table.category_group(s.category_id).name}{FULL_NAME_SEPARATOR}{s.name}"


_KINDS = {
    ColumnRole.X: ItemKind.X,
    ColumnRole.ERROR: ItemKind.ERROR,
    ColumnRole.TIME: ItemKind.TIME,
    ColumnRole.EVENT: ItemKind.EVENT,
    ColumnRole.TEXT: ItemKind.TEXT,
}


def table_items(table: Table, calculated: Collection[str] = ()) -> list[Item]:
    """The items of ``table``, left to right. ``calculated`` are its calculated columns; an
    item with one of them is marked."""
    pairs = {p.event_id: p for p in survival_pairs(table)}
    times = {p.time_id for p in pairs.values()}
    by_first = {s.column_ids[0]: s for s in series(table)}
    items: list[Item] = []

    def add(kind: ItemKind, item_id: str, name: str, columns: tuple[str, ...]) -> None:
        marked = any(c in calculated for c in columns)
        items.append(Item(kind, item_id, name, columns, marked))

    for column in table.columns:
        found = by_first.get(column.id)
        if found is not None:
            add(ItemKind.SERIES, series_id(found), series_name(table, found), found.column_ids)
        elif column.id in pairs:
            pair = pairs[column.id]
            add(ItemKind.PAIR, column.id, column.name, (pair.time_id, pair.event_id))
        elif column.role is not ColumnRole.Y and column.id not in times:
            add(_KINDS[column.role], column.id, full_name(table, column), (column.id,))
    return items


def match_tables(
    source: Table,
    target: Table,
    calculated: Collection[str] = (),
) -> list[Match]:
    """A match for each item of ``source`` that is not calculated. ``calculated`` are the
    calculated columns of both tables; one of ``target`` is matched only by its name."""
    items = [i for i in table_items(source, calculated) if not i.calculated]
    theirs = table_items(target, calculated)
    found: dict[str, tuple[Item, How]] = {}
    used: set[str] = set()

    def match(item: Item, other: Item, how: How) -> None:
        found[item.id] = (other, how)
        used.add(other.id)

    by_name = {(t.kind, name_key(t.name)): t for t in reversed(theirs)}
    for item in items:
        other = by_name.get((item.kind, name_key(item.name)))
        if other is not None and other.id not in used:
            match(item, other, How.NAME)

    def by_place(kind: ItemKind) -> None:
        left = [i for i in items if i.kind is kind and i.id not in found]
        free = [t for t in theirs if t.kind is kind and t.id not in used and not t.calculated]
        for item, other in zip(left, free, strict=False):
            match(item, other, How.PLACE)

    by_place(ItemKind.SERIES)
    # The Error column of a series is the one to its right: it goes where the series goes.
    errors = {t.id: t for t in theirs if t.kind is ItemKind.ERROR and not t.calculated}
    ours = {i.id: i for i in items if i.kind is ItemKind.ERROR}
    for item in items:
        if item.kind is not ItemKind.SERIES or item.id not in found:
            continue
        error = error_column_of(source, item.column_ids[0])
        other_error = error_column_of(target, found[item.id][0].column_ids[0])
        if error is None or other_error is None or error.id in found or other_error.id in used:
            continue
        if error.id in ours and other_error.id in errors:
            match(ours[error.id], errors[other_error.id], How.PLACE)
    for kind in ItemKind:
        by_place(kind)
    return [Match(i, *found[i.id]) if i.id in found else Match(i) for i in items]


def member_columns(source: Table, target: Table, match: Match) -> dict[str, str]:
    """Which column of the matched item goes with each column of the item. Replicates go by
    name, and those left by their place in the group; a column that has several replicates on
    the other side goes with none of them."""
    if match.target is None:
        return {}
    ours: Sequence[str] = match.item.column_ids
    theirs: Sequence[str] = match.target.column_ids
    if match.item.kind is ItemKind.PAIR:
        return dict(zip(ours, theirs, strict=True))
    if len(ours) == 1 and len(theirs) > 1:
        return {}

    def key(table: Table, column_id: str) -> str:
        return name_key(full_name(table, table.column(column_id)))

    by_name = {key(target, t): t for t in theirs}
    columns = {o: by_name[key(source, o)] for o in ours if key(source, o) in by_name}
    left = [o for o in ours if o not in columns]
    free = [t for t in theirs if t not in columns.values()]
    columns.update(zip(left, free, strict=False))
    return columns
