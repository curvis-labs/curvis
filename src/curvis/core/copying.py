"""Copies of tables, analyses and graphs with new ids, whose links point to the copies.

Used for graphs from other projects (:mod:`curvis.core.linked_projects`) and for reusing the
analysis chain of a table (:mod:`curvis.core.chains`). ``ids`` gives the id of a copy by the
id of the original; an id that is not in it stays as it is.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from curvis.analysis.base import Analysis, params_from_json, params_to_json
from curvis.data import CategoryGroup, Column, Pairing, ReplicateGroup, Table, new_id
from curvis.data.column import coerce_values, empty_values
from curvis.data.plate import filled

if TYPE_CHECKING:
    from curvis.analysis.anchored import ValueRef

_HEX_ID = re.compile(r"[0-9a-f]{32}")
_LABEL_ID = re.compile("\ue000(.+?)\ue001")
"""An id in the stored label of an anchored value (:mod:`curvis.analysis.anchored`)."""
_ID_KEYS = frozenset(
    [
        "id",
        "table_id",
        "source",
        "sources",
        "error_column",
        "analysis_id",
        "inputs",
        "control",
        "dilution",
        "a_columns",
        "b_columns",
        "row_names",
    ]
)


def _renamed_label(text: str, ids: Mapping[str, str]) -> str:
    return _LABEL_ID.sub(lambda m: f"\ue000{ids.get(m[1], m[1])}\ue001", text)


def renamed(value: Any, ids: Mapping[str, str], key: str = "") -> Any:
    """``value`` (JSON) with every id in ``ids`` replaced. Ids Curvis made are found wherever
    they are; a readable one only where an id belongs, as it can look like an option."""
    if isinstance(value, dict):
        return {k: renamed(v, ids, k) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [renamed(v, ids, key) for v in value]
    if not isinstance(value, str):
        return value
    if key in _ID_KEYS and value in ids:
        return ids[value]
    return _HEX_ID.sub(lambda m: ids.get(m[0], m[0]), _renamed_label(value, ids))


def renamed_ref(ref: ValueRef, ids: Mapping[str, str]) -> ValueRef:
    """The link ``ref`` to a calculated value, to the same value of the copy."""
    return replace(
        ref,
        analysis_id=ids.get(ref.analysis_id, ref.analysis_id),
        table=None if ref.table is None else _renamed_label(ref.table, ids),
        row=tuple(_renamed_label(label, ids) for label in ref.row),
        column=_renamed_label(ref.column, ids),
    )


def renamed_pairing(pairing: Pairing, ids: Mapping[str, str]) -> Pairing:
    return replace(
        pairing,
        a_columns=tuple(ids.get(c, c) for c in pairing.a_columns),
        b_columns=tuple(ids.get(c, c) for c in pairing.b_columns),
    )


def copied_table(
    table: Table, ids: dict[str, str], *, with_values: bool = True, with_plate: bool = False
) -> Table:
    """A copy of ``table``; the new ids are added to ``ids``. Without its values, it has the
    same columns and groups and no rows. ``with_plate``: it has a plate of its own, with the
    same layout, instead of being an ordinary table with what the plate put in it; without
    the values, the plate has no readings and the table has the rows of its wells."""

    def of(old: str) -> str:
        return ids.setdefault(old, new_id())

    def maybe(old: str | None) -> str | None:
        return of(old) if old is not None else None

    columns = []
    for column in table.columns:
        copy = Column(
            name=column.name,
            role=column.role,
            values=column.values.copy() if with_values else empty_values(column.role, 0),
            unit=column.unit,
            group_id=maybe(column.group_id),
            category_id=maybe(column.category_id),
            id=of(column.id),
        )
        copy.values.flags.writeable = False
        copy.excluded = column.excluded if with_values else frozenset()
        columns.append(copy)
    copied = Table(
        name=table.name,
        columns=columns,
        replicate_groups=[
            ReplicateGroup(g.name, maybe(g.category_id), of(g.id)) for g in table.replicate_groups
        ],
        category_groups=[CategoryGroup(g.name, of(g.id)) for g in table.category_groups],
        id=of(table.id),
        category_factor=table.category_factor,
    )
    if with_plate and table.plate is not None:
        plate = replace(table.plate, links={k: of(i) for k, i in table.plate.links.items()})
        if not with_values:
            plate = plate.without_readings()
            held = filled(plate)
            for c in held.columns:
                values = coerce_values(c.values, c.role)
                copied.column(plate.links[c.key]).values = values
            copied.resize(held.n_rows)
        copied.plate = plate
    return copied


def copied_analysis(analysis: Analysis, ids: Mapping[str, str]) -> Analysis:
    params = renamed(params_to_json(analysis.params), ids)
    pairing = analysis.pairing
    return Analysis(
        type=analysis.type,
        table_id=ids[analysis.table_id],
        inputs=tuple(ids.get(i, i) for i in analysis.inputs),
        params=params_from_json(type(analysis.params), params),
        pairing=renamed_pairing(pairing, ids) if pairing is not None else None,
        id=ids[analysis.id],
    )
