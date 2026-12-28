"""Export of a project's tables, results and graphs (SPEC.md, Export): what to write, and CSV.

:func:`gather_export` copies what is exported out of the document on the main thread, as plain
picklable data. The writers then run in a worker process: :func:`write_csv_files` here, and
:func:`curvis.io.export_excel.write_workbook`. The values of the tables travel beside the rest
(:attr:`ExportData.values`), as arrays the scheduler passes through shared memory.

These are exports: they cannot be opened as a project. Imported again, a table has the same
names and values (:mod:`curvis.io.importers`); its roles, units and groups are not in the file.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from curvis.analysis.base import Analysis, analysis_labels
from curvis.data import Table, full_names
from curvis.data.names import file_name, unique_name

if TYPE_CHECKING:
    from curvis.analysis.result import Result
    from curvis.charts.data import ChartData
    from curvis.charts.spec import ChartSpec
    from curvis.core import Document

type Columns = tuple[npt.NDArray[Any], ...]
"""The values of one table: float64 arrays (NaN: missing) and text (None: missing)."""

NOT_RUN = "This analysis has no results yet."


class ExportError(ValueError):
    """Something that cannot be exported. The message is meant for the user."""


@dataclass(frozen=True)
class TableHead:
    """A table without its values."""

    name: str
    headers: tuple[str, ...]
    """The full names of its columns."""
    n_rows: int
    excluded: tuple[tuple[int, ...], ...] = ()
    """Per column, the rows (from 0) whose value is excluded."""


@dataclass(frozen=True)
class AnalysisSheet:
    """An analysis with its settings and its result, or the reason it has none."""

    name: str
    table: str
    data: tuple[str, ...] = ()
    """The names of the series it reads."""
    settings: tuple[tuple[str, str], ...] = ()
    result: Result | None = None
    error: str = ""


@dataclass(frozen=True)
class GraphPicture:
    """A graph to draw, or the reason it cannot be drawn."""

    name: str
    table: str
    spec: ChartSpec
    data: ChartData | None = None
    error: str = ""


@dataclass(frozen=True)
class ExportData:
    """What goes in the exported files, in the order of the project's tables."""

    tables: tuple[TableHead, ...] = ()
    analyses: tuple[AnalysisSheet, ...] = ()
    graphs: tuple[GraphPicture, ...] = ()
    values: tuple[Columns, ...] = field(default=(), compare=False)
    """The values of each of :attr:`tables`, excluded ones included."""


# --- out of the document ---------------------------------------------------------------


def table_head(table: Table) -> TableHead:
    excluded = tuple(tuple(sorted(c.excluded)) for c in table.columns)
    return TableHead(table.name, tuple(full_names(table)), table.n_rows, excluded)


def analysis_sheet(
    analysis: Analysis, label: str, table: Table, result: Result | None, error: str = ""
) -> AnalysisSheet:
    from curvis.analysis.settings_text import setting_rows

    try:
        kind = analysis.analysis_type
    except KeyError:  # of a later version
        return AnalysisSheet(label, table.name, result=result, error=error or NOT_RUN)
    return AnalysisSheet(
        label,
        table.name,
        tuple(c.name for c in kind.selected(table, analysis.inputs)),
        tuple(setting_rows(kind, analysis.params, table, analysis.inputs)),
        result,
        "" if result is not None else error or NOT_RUN,
    )


def gather_export(
    document: Document,
    *,
    tables: bool = True,
    results: Mapping[str, Result] | None = None,
    errors: Mapping[str, str] | None = None,
    draw: Callable[[ChartSpec], ChartData] | None = None,
    graph_errors: Mapping[str, str] | None = None,
) -> ExportData:
    """What to export of the project's own tables (those copied from other projects for a
    layout are left out).

    ``results`` (by analysis) adds the analyses, with ``errors`` for those that failed;
    ``draw``, which gives what a graph draws now, adds the graphs, with ``graph_errors`` for
    those that cannot be drawn. None leaves them out.
    """
    from curvis.core import graph_names

    sheets: list[AnalysisSheet] = []
    pictures: list[GraphPicture] = []
    errors, graph_errors = errors or {}, graph_errors or {}
    for table in document.tables:
        if results is not None:
            analyses = document.analyses_of(table.id)
            labels = analysis_labels(analyses)
            sheets += [
                analysis_sheet(a, labels[a.id], table, results.get(a.id), errors.get(a.id, ""))
                for a in analyses
            ]
        if draw is not None:
            names = graph_names(document, table.id)
            for spec in document.graphs_of(table.id):
                error = graph_errors.get(spec.id, "")
                data = None if error else draw(spec)
                pictures.append(GraphPicture(names[spec.id], table.name, spec, data, error))
    chosen = document.tables if tables else []
    return ExportData(
        tuple(table_head(t) for t in chosen),
        tuple(sheets),
        tuple(pictures),
        tuple(tuple(c.values for c in t.columns) for t in chosen),
    )


# --- CSV -------------------------------------------------------------------------------


def csv_names(names: Iterable[str]) -> list[str]:
    """A file name for each table, safe on every system and different also where upper and
    lower case are the same."""
    found: list[str] = []
    for name in names:
        # The first dot of "Data 1.5" is not an extension: always add it.
        found.append(unique_name(file_name(name, "Table"), found))
    return [f"{name}.csv" for name in found]


def write_csv_files(
    heads: Sequence[TableHead],
    values: Sequence[Columns],
    paths: Sequence[str],
    decimal_comma: bool = False,
) -> list[str]:
    """Write each table to its own file: all of them, or none when one cannot be written.

    UTF-8 with a byte-order mark, so Excel reads µ and é. Columns are separated by commas, or
    with ``decimal_comma`` by semicolons. Excluded and missing values are empty cells."""
    from curvis.charts.render_mpl.export import replacing

    with contextlib.ExitStack() as files:
        for head, columns, path in zip(heads, values, paths, strict=True):
            temporary = files.enter_context(replacing(path))
            _write_csv(head, columns, temporary, decimal_comma)
    return list(paths)


def _write_csv(head: TableHead, columns: Columns, path: str, decimal_comma: bool) -> None:
    import polars as pl

    series = []
    excluded = head.excluded or ((),) * len(columns)
    for i, (values, rows) in enumerate(zip(columns, excluded, strict=True)):
        if values.dtype == object:
            series.append(pl.Series(str(i), values.tolist(), dtype=pl.String))
            continue
        if rows:
            values = values.copy()
            values[list(rows)] = np.nan
        series.append(pl.Series(str(i), values, dtype=pl.Float64).fill_nan(None))
    names = pl.DataFrame({str(i): [h] for i, h in enumerate(head.headers)})
    separator = ";" if decimal_comma else ","
    # A blank line would be no row at all in some readers, so a lone column is quoted.
    quoted: Any = "always" if len(columns) == 1 else "necessary"
    with open(path, "wb") as file:
        # The header as a row of its own: Polars does not quote names as it does cells.
        names.write_csv(file, include_header=False, include_bom=True, separator=separator)
        pl.DataFrame(series).write_csv(
            file,
            include_header=False,
            separator=separator,
            decimal_comma=decimal_comma,
            quote_style=quoted,
        )


__all__ = (
    "AnalysisSheet",
    "ExportData",
    "ExportError",
    "GraphPicture",
    "TableHead",
    "csv_names",
    "gather_export",
    "write_csv_files",
)
