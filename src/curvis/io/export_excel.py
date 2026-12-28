"""The Excel workbook of an export (SPEC.md, Export): a sheet per table, a sheet per analysis
and a sheet with the graphs, written with XlsxWriter.

- Numbers are written so that reading them gives the same number again (:class:`_Exact`).
- Text is always text: "=A1" is not a formula and a web address not a link.
- Missing values are empty cells. Excel has no infinity, so that is the text "Infinity" or
  "-Infinity", which the import reads as a number.
- An excluded value stays, struck through in grey, with a comment.

What a sheet cannot hold raises :class:`~curvis.io.export_data.ExportError` before anything
is written.
"""

from __future__ import annotations

import math
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from curvis.analysis.result import (
    DEFAULT_P_DISPLAY,
    STARS_FOOTNOTE,
    Cell,
    Kind,
    PDisplay,
    Result,
    ResultTable,
    Value,
    full_text,
    render_p,
    stars,
)
from curvis.data.names import name_key
from curvis.io.export_data import (
    AnalysisSheet,
    Columns,
    ExportData,
    ExportError,
    GraphPicture,
    TableHead,
)

if TYPE_CHECKING:
    from xlsxwriter import Workbook
    from xlsxwriter.format import Format
    from xlsxwriter.worksheet import Worksheet

MAX_ROWS, MAX_COLUMNS = 1_048_576, 16_384
MAX_TEXT = 32_767
"""What an Excel sheet and one of its cells can hold."""
MAX_SHEET_NAME = 31
GRAPHS_SHEET = "Graphs"
EXCLUDED_NOTE = "Excluded in Curvis"
PICTURE_DPI = 300

_NOT_IN_SHEET_NAMES = "[]:*?/\\"
_RESERVED = "history"
"""A sheet name Excel keeps for itself."""
_ROW_PX = 20
"""Height of a row, at the 96 pixels per inch of a sheet."""
_WIDTHS = (8.0, 40.0)
"""Smallest and largest width of a column, in characters."""
_NUMBER_WIDTH = 16.0
"""Width of a column of results."""


class _Exact(float):
    """A number that XlsxWriter writes with every digit it needs (it formats numbers with 16
    digits, and some need 17)."""

    def __format__(self, _spec: str) -> str:
        return repr(float(self))


# --- sheet names -----------------------------------------------------------------------


def _length(text: str) -> int:
    """The length Excel counts: characters beyond U+FFFF count twice."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _cut(text: str, length: int) -> str:
    while _length(text) > length:
        text = text[:-1]
    return text


def sheet_names(names: Iterable[str]) -> list[str]:
    """A sheet name for each of ``names``: at most 31 characters, without those Excel
    refuses, and numbered " (2)", " (3)" … where they would be the same."""
    found: list[str] = []
    used = {_RESERVED}
    for name in names:
        clean = "".join("_" if c in _NOT_IN_SHEET_NAMES or ord(c) < 32 else c for c in name)
        clean = clean.strip(" '") or "Sheet"
        candidate = _cut(clean, MAX_SHEET_NAME).rstrip(" '")
        n = 1
        while name_key(candidate) in used:
            n += 1
            suffix = f" ({n})"
            candidate = _cut(clean, MAX_SHEET_NAME - len(suffix)).rstrip() + suffix
        used.add(name_key(candidate))
        found.append(candidate)
    return found


def _wanted_names(data: ExportData) -> list[str]:
    several = len({a.table for a in data.analyses}) > 1
    names = [t.name for t in data.tables]
    names += [f"{a.name} · {a.table}" if several else a.name for a in data.analyses]
    return names + ([GRAPHS_SHEET] if data.graphs else [])


# --- the workbook ----------------------------------------------------------------------


def write_workbook(
    data: ExportData,
    values: Sequence[Columns],
    path: str,
    p_display: PDisplay | str = DEFAULT_P_DISPLAY,
) -> str:
    """Write ``data``, with the ``values`` of its tables, to ``path``; returns the path."""
    from xlsxwriter import Workbook
    from xlsxwriter.exceptions import XlsxWriterException

    from curvis.charts.render_mpl.export import replacing

    for head, columns in zip(data.tables, values, strict=True):
        check_fits(head, columns)
    with replacing(path) as temporary, tempfile.TemporaryDirectory() as pictures:
        book = Workbook(temporary)
        book.set_properties({"comments": "Exported from Curvis"})
        writer = _Writer(book, PDisplay(p_display))
        sheets = [book.add_worksheet(n) for n in sheet_names(_wanted_names(data))]
        rest = iter(sheets)
        for head, columns in zip(data.tables, values, strict=True):
            writer.table(next(rest), head, columns)
        for analysis in data.analyses:
            writer.analysis(next(rest), analysis)
        if data.graphs:
            writer.graphs(next(rest), data.graphs, Path(pictures))
        try:
            book.close()
        except XlsxWriterException as exc:
            raise OSError(str(exc)) from exc
    return path


def size_problem(head: TableHead) -> str:
    """Why the table has too many rows or columns for an Excel sheet, or ""."""
    if head.n_rows + 1 > MAX_ROWS:
        return (
            f"{head.name} has {head.n_rows:,} rows, and an Excel sheet holds "
            f"{MAX_ROWS - 1:,}. Export it as CSV."
        )
    if len(head.headers) > MAX_COLUMNS:
        return (
            f"{head.name} has {len(head.headers):,} columns, and an Excel sheet holds "
            f"{MAX_COLUMNS:,}. Export it as CSV."
        )
    return ""


def check_fits(head: TableHead, columns: Columns) -> None:
    """Raise :class:`ExportError` when an Excel sheet cannot hold the table."""
    problem = size_problem(head)
    if problem:
        raise ExportError(problem)
    for header, values in zip(head.headers, columns, strict=True):
        if values.dtype != object:
            continue
        for row, text in enumerate(values.tolist(), 1):
            if text is not None and _length(text) > MAX_TEXT:
                raise ExportError(
                    f"The text in row {row} of {header} ({head.name}) is longer than the "
                    f"{MAX_TEXT:,} characters of an Excel cell. Export it as CSV."
                )


class _Writer:
    def __init__(self, book: Workbook, p_display: PDisplay) -> None:
        self.p_display = p_display
        self.title: Format = book.add_format({"bold": True, "font_size": 14})
        self.bold: Format = book.add_format({"bold": True})
        self.header: Format = book.add_format({"bold": True, "bottom": 1})
        self.number_header: Format = book.add_format({"bold": True, "bottom": 1, "align": "right"})
        """Above numbers, which Excel puts at the right."""
        self.excluded: Format = book.add_format({"font_color": "#808080", "font_strikeout": True})

    # --- tables ------------------------------------------------------------------------

    def table(self, sheet: Worksheet, head: TableHead, columns: Columns) -> None:
        excluded = head.excluded or ((),) * len(columns)
        for c, (header, values, rows) in enumerate(
            zip(head.headers, columns, excluded, strict=True)
        ):
            style = self.header if values.dtype == object else self.number_header
            sheet.write_string(0, c, header, style)
            sheet.set_column(c, c, _width([header]))
            if values.dtype == object:
                for r, text in enumerate(values.tolist(), 1):
                    if text:
                        sheet.write_string(r, c, text)
                continue
            left_out = set(rows)
            filled = np.flatnonzero(~np.isnan(values))
            for i, number in zip(filled.tolist(), values[filled].tolist(), strict=True):
                if i in left_out:
                    self.number(sheet, i + 1, c, number, self.excluded)
                    sheet.write_comment(i + 1, c, EXCLUDED_NOTE)
                else:
                    self.number(sheet, i + 1, c, number)
        sheet.freeze_panes(1, 0)

    @staticmethod
    def number(
        sheet: Worksheet, row: int, column: int, value: float, style: Format | None = None
    ) -> None:
        if math.isinf(value):
            sheet.write_string(row, column, full_text(value, Kind.NUMBER), style)
        else:
            sheet.write_number(row, column, _Exact(value), style)

    # --- analyses ----------------------------------------------------------------------

    def analysis(self, sheet: Worksheet, analysis: AnalysisSheet) -> None:
        sheet.write_string(0, 0, analysis.name, self.title)
        facts = [("Table", analysis.table)]
        if analysis.data:
            facts.append(("Data", ", ".join(analysis.data)))
        facts += analysis.settings
        labels = [label for label, _ in facts]
        row = 1
        for label, text in facts:
            sheet.write_string(row, 0, label)
            sheet.write_string(row, 1, _cut(text, MAX_TEXT))
            row += 1
        row += 1
        result = analysis.result
        if result is None:
            sheet.write_string(row, 0, "Error", self.bold)
            sheet.write_string(row, 1, analysis.error)
            sheet.set_column(0, 0, _width(labels))
            return
        row = self._reading(sheet, row, result)
        if result.values:
            labels += [_value_label(v) for v in result.values]
            row = self._values(sheet, row, result)
        for table in result.tables:
            labels += [str(cells[0]) for cells in table.rows if isinstance(cells[0], str)]
            row = self._result_table(sheet, row, table)
        for note in (*result.notes, STARS_FOOTNOTE):
            sheet.write_string(row, 0, render_p(note, self.p_display))
            row += 1
        sheet.set_column(0, 0, _width(labels))
        for c, width in enumerate(_result_widths(result.tables)):
            sheet.set_column(c + 1, c + 1, width)

    def _reading(self, sheet: Worksheet, row: int, result: Result) -> int:
        lines = [("Method", result.method), ("Result", result.summary)]
        lines += [("Warning", text) for text in result.warnings]
        for label, text in lines:
            sheet.write_string(row, 0, label, self.bold)
            sheet.write_string(row, 1, render_p(text, self.p_display))
            row += 1
        return row + 1

    def _values(self, sheet: Worksheet, row: int, result: Result) -> int:
        """The named values of ``result``, laid out as in the Results panel."""
        sheet.write_string(row, 0, result.method, self.bold)
        sheet.write_string(row + 1, 0, "", self.header)
        sheet.write_string(row + 1, 1, "Value", self.number_header)
        row += 2
        for v in result.values:
            sheet.write_string(row, 0, _value_label(v))
            self._cell(sheet, row, 1, v.value, v.kind)
            row += 1
        return row + 1

    def _result_table(self, sheet: Worksheet, row: int, table: ResultTable) -> int:
        """``table`` with a column of stars after each P value, as in the Results panel."""
        sheet.write_string(row, 0, table.title, self.bold)
        row += 1
        places: list[int] = []
        c = 0
        for column in table.columns:
            places.append(c)
            style = self.header if column.kind is Kind.TEXT else self.number_header
            sheet.write_string(row, c, column.heading, style)
            c += 1
            if column.kind is Kind.P_VALUE:
                sheet.write_blank(row, c, None, self.header)
                c += 1
        row += 1
        for cells in table.rows:
            for c, column, cell in zip(places, table.columns, cells, strict=True):
                self._cell(sheet, row, c, cell, column.kind)
            row += 1
        return row + 1

    def _cell(self, sheet: Worksheet, row: int, column: int, value: Cell, kind: Kind) -> None:
        """A value of a result, and the stars of a P value to its right."""
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return
        if isinstance(value, str):
            sheet.write_string(row, column, value)
            return
        self.number(sheet, row, column, float(value))
        mark = stars(float(value)) if kind is Kind.P_VALUE else ""
        if mark:
            sheet.write_string(row, column + 1, mark)

    # --- graphs ------------------------------------------------------------------------

    def graphs(self, sheet: Worksheet, graphs: Sequence[GraphPicture], folder: Path) -> None:
        from curvis.charts.render_mpl.export import ExportFormat, export_graph

        sheet.hide_gridlines(2)
        row = 0
        for i, graph in enumerate(graphs):
            sheet.write_string(row, 0, f"{graph.name} · {graph.table}", self.bold)
            row += 1
            if graph.error:
                sheet.write_string(row, 0, f"This graph cannot be drawn: {graph.error}")
                row += 2
                continue
            path = str(folder / f"{i}.png")
            export_graph(graph.spec, graph.data, path, ExportFormat.PNG, PICTURE_DPI)
            options: dict[str, Any] = {
                "object_position": 3,  # keeps its size when rows and columns change
                "description": graph.name,
            }
            sheet.insert_image(row, 0, path, options)
            height_cm = graph.spec.page_size_cm[1]
            row += math.ceil(height_cm / 2.54 * 96 / _ROW_PX) + 1


def _value_label(value: Value) -> str:
    return f"{value.label} ({value.unit})" if value.unit else value.label


def _result_widths(tables: Sequence[ResultTable]) -> list[float]:
    """The width of each column of an analysis sheet after the first: room for the headings
    of all its result tables, which are under each other."""
    widths = [_NUMBER_WIDTH, _NUMBER_WIDTH]
    for table in tables:
        c = 0
        for column in table.columns:
            if c > 0:
                widths += [_NUMBER_WIDTH] * (c - len(widths))
                widths[c - 1] = max(widths[c - 1], _width([column.heading]))
            c += 2 if column.kind is Kind.P_VALUE else 1
    return widths


def _width(texts: Iterable[str]) -> float:
    low, high = _WIDTHS
    return min(max([low, *(len(t) + 2.0 for t in texts)]), high)


__all__ = ("check_fits", "sheet_names", "size_problem", "write_workbook")
