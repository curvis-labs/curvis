"""Columns, column roles, replicate and category groups, and tables."""

from curvis.data.column import CellValue, Column
from curvis.data.groups import CategoryGroup, ReplicateGroup
from curvis.data.ids import new_id
from curvis.data.layout import (
    AmbiguousColumnError,
    Node,
    NodeKind,
    full_name,
    full_names,
    layout_error,
    name_clashes,
    name_error,
    normalized_order,
    resolve_reference,
)
from curvis.data.names import name_key
from curvis.data.pairing import Pairing, role_name_problem, role_values
from curvis.data.replicates import (
    ReplicateStats,
    RowSpread,
    Series,
    coefficient_of_variation,
    mean_ci,
    replicate_stats,
    row_spread,
    row_stats,
    series,
)
from curvis.data.roles import ColumnRole
from curvis.data.survival import SurvivalPair, has_survival_pair, survival_pairs
from curvis.data.table import DEFAULT_CATEGORY_FACTOR, Table

__all__ = [
    "DEFAULT_CATEGORY_FACTOR",
    "AmbiguousColumnError",
    "CategoryGroup",
    "CellValue",
    "Column",
    "ColumnRole",
    "Node",
    "NodeKind",
    "Pairing",
    "ReplicateGroup",
    "ReplicateStats",
    "RowSpread",
    "Series",
    "SurvivalPair",
    "Table",
    "coefficient_of_variation",
    "full_name",
    "full_names",
    "has_survival_pair",
    "layout_error",
    "mean_ci",
    "name_clashes",
    "name_error",
    "name_key",
    "new_id",
    "normalized_order",
    "replicate_stats",
    "resolve_reference",
    "role_name_problem",
    "role_values",
    "row_spread",
    "row_stats",
    "series",
    "survival_pairs",
]
