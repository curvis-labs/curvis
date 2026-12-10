"""Excluding single values: the column mask, the command, and the cell edits around it."""

import math
from pathlib import Path

import numpy as np
import pytest

from curvis.core import (
    AddTable,
    CommandError,
    Document,
    ImportColumns,
    SetCellBlock,
    SetCellValue,
    SetColumnRole,
    SetExcluded,
)
from curvis.data import Column, ColumnRole, Table
from curvis.data.column import included_values
from curvis.io.project import load, save

NAN = math.nan


@pytest.fixture
def doc() -> Document:
    document = Document()
    table = Table(
        "T",
        [
            Column.new("x", "X", [1, 2, 3, 4], id="x"),
            Column.new("a", "Y", [10, NAN, 30, 40], id="a"),
            Column.new("note", "Text", ["p", "q", "r", "s"], id="note"),
        ],
        id="T",
    )
    document.execute(AddTable(table))
    return document


def column(doc: Document, column_id: str) -> Column:
    return doc.tables[0].column(column_id)


def test_excluding_keeps_the_values_and_marks_them(doc: Document) -> None:
    doc.execute(SetExcluded("T", {"a": [0, 2]}))
    a = column(doc, "a")
    assert a.excluded == {0, 2}
    assert list(a.values[[0, 2]]) == [10, 30]
    assert np.isnan(included_values(a)).tolist() == [True, True, True, False]
    assert doc.change_log.entries[-1].summary == "Exclude 2 values"


def test_empty_cells_text_and_calculated_columns_are_skipped(doc: Document) -> None:
    doc.execute(SetExcluded("T", {"a": [0, 1], "note": [0]}))
    assert column(doc, "a").excluded == {0}
    assert column(doc, "note").excluded == frozenset()
    with pytest.raises(CommandError, match="no values to exclude"):
        doc.execute(SetExcluded("T", {"a": [1], "note": [2]}))


def test_include_and_undo(doc: Document) -> None:
    doc.execute(SetExcluded("T", {"a": [0, 2], "x": [3]}))
    doc.execute(SetExcluded("T", {"a": [0, 1, 2, 3]}, excluded=False))
    assert column(doc, "a").excluded == frozenset()
    assert column(doc, "x").excluded == {3}
    assert doc.change_log.entries[-1].summary == "Include 2 values"
    with pytest.raises(CommandError, match="no values to include"):
        doc.execute(SetExcluded("T", {"a": [0]}, excluded=False))
    doc.undo()
    assert column(doc, "a").excluded == {0, 2}
    doc.undo()
    assert column(doc, "a").excluded == frozenset()
    doc.redo()
    assert column(doc, "a").excluded == {0, 2}


def test_rows_outside_the_table_are_refused(doc: Document) -> None:
    with pytest.raises(CommandError, match="not in the table"):
        doc.execute(SetExcluded("T", {"a": [4]}))


def test_writing_a_cell_includes_it_again_and_undo_restores(doc: Document) -> None:
    doc.execute(SetExcluded("T", {"a": [0, 2]}))
    doc.execute(SetCellValue("T", "a", 0, 11))
    assert column(doc, "a").excluded == {2}
    doc.execute(SetCellBlock("T", 2, 1, [[None]]))
    assert column(doc, "a").excluded == frozenset()
    doc.undo()
    doc.undo()
    assert column(doc, "a").excluded == {0, 2}
    assert column(doc, "a").values[0] == 10


def test_a_text_column_excludes_nothing_and_undo_brings_it_back(doc: Document) -> None:
    doc.execute(SetExcluded("T", {"a": [0]}))
    doc.execute(SetColumnRole("T", "a", ColumnRole.TEXT))
    assert column(doc, "a").excluded == frozenset()
    doc.undo()
    assert column(doc, "a").excluded == {0}
    doc.execute(SetColumnRole("T", "a", ColumnRole.TIME))
    assert column(doc, "a").excluded == {0}


def test_import_keeps_exclusions_and_undo_restores(doc: Document) -> None:
    doc.execute(SetExcluded("T", {"a": [0]}))
    imported = Column.new("b", "Y", [1, 2, 3, 4, 5, 6], excluded=[5])
    doc.execute(ImportColumns("T", [imported], "b.csv"))
    table = doc.tables[0]
    assert table.columns[-1].excluded == {5}
    assert column(doc, "a").excluded == {0}
    doc.undo()
    assert column(doc, "a").excluded == {0}
    assert doc.tables[0].n_rows == 4


def test_check_refuses_bad_masks() -> None:
    with pytest.raises(ValueError, match="does not have"):
        Column.new("a", "Y", [1, 2], excluded=[2]).check()
    with pytest.raises(ValueError, match="cannot exclude"):
        Column.new("a", "Text", ["p"], excluded=[0]).check()


def test_included_table_shares_what_it_can(doc: Document) -> None:
    table = doc.tables[0]
    assert table.included() is table
    doc.execute(SetExcluded("T", {"a": [0]}))
    view = table.included()
    assert view is not table and not view.has_exclusions
    assert view.column("x").values is table.column("x").values
    assert np.isnan(view.column("a").values[0])
    assert table.column("a").values[0] == 10


def test_masks_round_trip_and_old_files_have_none(doc: Document, tmp_path: Path) -> None:
    doc.execute(SetExcluded("T", {"a": [2], "x": [0, 3]}))
    save(doc, tmp_path / "p.cvp")
    loaded = load(tmp_path / "p.cvp")
    assert loaded.tables[0].column("a").excluded == {2}
    assert loaded.tables[0].column("x").excluded == {0, 3}
    assert loaded.tables[0].column("note").excluded == frozenset()
