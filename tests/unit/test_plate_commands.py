"""Changing a plate and its table together, as one undo step (step 11.4)."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curvis.core import (
    AddColumn,
    AddTable,
    BulkRename,
    CommandError,
    Document,
    GroupColumns,
    ImportColumns,
    MoveColumn,
    RemoveColumn,
    RenameColumn,
    ReorderColumns,
    SetCategory,
    SetCellBlock,
    SetCellValue,
    SetColumnRole,
    SetExcluded,
    SetPlate,
    UngroupColumns,
    add_calculation,
    plate_table,
    remove_plate_layout,
    rename_plate_layout,
    save_plate_layout,
)
from curvis.core.calculations import Calculation
from curvis.core.commands import BEFORE_PLATE, FROM_PLATE, ROWS_FROM_PLATE, Command
from curvis.data import Column, ColumnRole, Pairing, Table
from curvis.data.plate import Plate, PlateLayout, Well, WellRole, filled


def std(c: float) -> Well:
    return Well(WellRole.STANDARD, concentration=c)


def smp(name: str, c: float | None = None, d: float | None = 1.0) -> Well:
    return Well(WellRole.SAMPLE, name, c, d)


def elisa() -> Plate:
    """Two standards and two samples, in pairs: A1, B1 | C1, D1 | A2, B2 | C2, D2."""
    plate = Plate.of_size(24)
    wells = [std(10.0), std(10.0), std(1.0), std(1.0), smp("a"), smp("a"), smp("b"), smp("b")]
    plate = plate.with_wells(dict(enumerate(wells)))
    return plate.with_readings({i: float(i) for i in range(8)})


def document(plate: Plate | None = None) -> Document:
    """The plate's table with a column of the user's: Note, "row 1" and so on."""
    doc = Document()
    doc.execute(AddTable(plate_table("Plate 1", plate or elisa())))
    table = doc.tables[0]
    notes = [f"row {r + 1}" for r in range(table.n_rows)]
    doc.execute(AddColumn(table.id, Column.new("Note", ColumnRole.TEXT, notes)))
    return doc


def change(doc: Document, plate: Plate) -> SetPlate:
    command = SetPlate(doc.tables[0].id, plate, "Change the plate")
    doc.execute(command)
    return command


def current(doc: Document) -> Plate:
    plate = doc.tables[0].plate
    assert plate is not None
    return plate


def column(doc: Document, name: str) -> list[object]:
    found = doc.tables[0].column_by_name(name)
    assert found is not None
    return list(found.values)


def test_a_new_plate_table() -> None:
    table = plate_table("P", elisa())
    table.check()
    assert [c.name for c in table.columns] == [
        "Sample", "Concentration", "Dilution factor", "Replicate 1", "Replicate 2",
    ]  # fmt: skip
    assert table.columns[1].unit == "pg/mL"
    assert table.plate_columns == table.columns
    empty = plate_table("P", Plate())
    empty.check()
    assert empty.n_rows == 0 and len(empty.columns) == 4


def test_a_change_fills_the_table_and_the_notes_follow() -> None:
    doc = document()
    ids = [c.id for c in doc.tables[0].columns]
    command = change(doc, current(doc).with_wells({8: std(5.0)}).with_readings({8: 8.0}))
    assert column(doc, "Sample") == ["Standard", "Standard", "Standard", "a", "b"]
    assert column(doc, "Note") == ["row 1", "row 2", None, "row 3", "row 4"]
    assert [c.id for c in doc.tables[0].columns] == ids
    assert command.dropped == 0
    doc.undo_stack.undo()
    assert column(doc, "Note") == ["row 1", "row 2", "row 3", "row 4"]
    doc.undo_stack.redo()
    assert column(doc, "Note")[3] == "row 3"


def test_only_what_changed_is_touched() -> None:
    doc = document()
    table = doc.tables[0]
    renamed = change(doc, current(doc).with_wells({4: smp("z"), 5: smp("z")}))
    assert set(renamed.touched_nodes) == {table.id, table.columns[0].id}
    reading = change(doc, current(doc).with_readings({0: 50.0}))
    assert set(reading.touched_nodes) == {table.id, table.columns[3].id}
    left_out = change(doc, replace(current(doc), left_out=frozenset({1})))
    assert set(left_out.touched_nodes) == {table.id, table.columns[4].id}


def test_values_that_lose_their_row_are_counted_and_come_back() -> None:
    doc = document()
    command = change(doc, current(doc).with_wells({6: Well(), 7: Well()}))
    assert command.dropped == 1 and column(doc, "Note") == ["row 1", "row 2", "row 3"]
    doc.undo_stack.undo()
    assert column(doc, "Note")[3] == "row 4"


def test_names_beside_other_columns() -> None:
    doc = document()
    table = doc.tables[0]
    doc.execute(AddColumn(table.id, Column.new("Replicate 3", ColumnRole.X)))
    change(doc, current(doc).with_wells({8: smp("a")}))
    names = [c.name for c in table.columns]
    assert names[3:] == ["Replicate 1", "Replicate 2", "Replicate 3 (2)", "Note", "Replicate 3"]


def test_formulas_follow_the_plate() -> None:
    doc = document()
    table = doc.tables[0]
    note = Column.new("k", ColumnRole.X, [1.0] * 4)
    doc.execute(AddColumn(table.id, note))
    calculation = Calculation(table.id, "{A} * [Replicate 2]", Pairing((note.id,)))
    doc.execute(add_calculation(doc, calculation))
    assert table.plate_columns == table.columns[:5]  # the new column is not among them
    single = {i: Well() for i in (1, 3, 5, 7)}
    change(doc, current(doc).with_wells(single))
    assert "#DELETED" in doc.calculations[0].formula
    doc.undo_stack.undo()
    assert "#DELETED" not in doc.calculations[0].formula


@pytest.mark.parametrize("at_end", [True, False])
def test_calculated_columns_go_after_the_plate(at_end: bool) -> None:
    doc = document()
    table = doc.tables[0]
    source = table.columns[1]
    pairing = Pairing((source.id,))
    doc.execute(
        add_calculation(doc, Calculation(table.id, "{A} * 2", pairing, append_at_end=at_end))
    )
    names = [c.name for c in table.columns]
    assert names[:5] == [c.name for c in table.plate_columns]


def test_other_commands_leave_the_plate_alone() -> None:
    doc = document()
    table = doc.tables[0]
    sample, x, df, r1, r2, note = (c.id for c in table.columns)
    group = table.replicate_groups[0].id
    long = Column.new("New", ColumnRole.Y, [1.0] * 9)
    before = deepcopy(table)
    refused: list[tuple[Command, str]] = [
        (RemoveColumn(table.id, x), FROM_PLATE),
        (RenameColumn(table.id, x, "Dose"), FROM_PLATE),
        (SetColumnRole(table.id, df, ColumnRole.Y), FROM_PLATE),
        (SetCellValue(table.id, r1, 0, 1.0), FROM_PLATE),
        (SetExcluded(table.id, {r1: [0]}), FROM_PLATE),
        (SetCellValue(table.id, note, 4, "x"), ROWS_FROM_PLATE),
        (SetCellBlock(table.id, 0, 4, [[1.0, "x"]]), FROM_PLATE),
        (AddColumn(table.id, Column.new("New", ColumnRole.Y), 2), BEFORE_PLATE),
        (AddColumn(table.id, Column.new("New", ColumnRole.Y, group_id=group), 5), FROM_PLATE),
        (AddColumn(table.id, long), ROWS_FROM_PLATE),
        (MoveColumn(table.id, x, 5), FROM_PLATE),
        (MoveColumn(table.id, note, 0), BEFORE_PLATE),
        (ReorderColumns(table.id, [note, sample, x, df, r1, r2]), FROM_PLATE),
        (UngroupColumns(table.id, [r1]), FROM_PLATE),
        (SetCategory(table.id, [group], "Male"), FROM_PLATE),
        (GroupColumns(table.id, [r1, r2], "New"), FROM_PLATE),
        (BulkRename(table.id, groups={group: "OD"}), FROM_PLATE),
        (ImportColumns(table.id, [long], "a.csv"), ROWS_FROM_PLATE),
    ]
    for command, reason in refused:
        with pytest.raises(CommandError) as caught:
            doc.execute(command)
        assert str(caught.value) == reason, type(command).__name__
        assert table == before, type(command).__name__


def test_other_columns_can_still_change() -> None:
    doc = document()
    table = doc.tables[0]
    note = table.columns[-1].id
    doc.execute(SetCellValue(table.id, note, 3, "x"))
    doc.execute(RenameColumn(table.id, note, "Remark"))
    doc.execute(AddColumn(table.id, Column.new("Y1", ColumnRole.Y, [1.0] * 4), 5))
    doc.execute(MoveColumn(table.id, note, 5))
    doc.execute(ImportColumns(table.id, [Column.new("In", ColumnRole.Y, [2.0])], "a.csv"))
    doc.execute(RemoveColumn(table.id, note))
    assert [c.name for c in table.columns[5:]] == ["Y1", "In"]


def test_a_table_without_a_plate_is_refused() -> None:
    doc = Document(tables=[Table.blank()])
    with pytest.raises(CommandError, match="no plate"):
        doc.execute(SetPlate(doc.tables[0].id, Plate(), "x"))


# --- saved layouts ---------------------------------------------------------------------------


def test_saved_layouts() -> None:
    doc = document()
    layout = current(doc).layout("ELISA")
    doc.execute(save_plate_layout(doc, layout))
    doc.execute(save_plate_layout(doc, replace(layout, name="elisa", unit="nM", id="other")))
    assert [(x.name, x.unit, x.id) for x in doc.plate_layouts] == [("elisa", "nM", layout.id)]
    doc.execute(save_plate_layout(doc, replace(layout, name="B", id="b")))
    with pytest.raises(CommandError, match="already"):
        rename_plate_layout(doc, "b", "ELISA")
    doc.execute(rename_plate_layout(doc, "b", " C "))
    doc.execute(remove_plate_layout(doc, layout.id))
    assert [x.name for x in doc.plate_layouts] == ["C"]
    doc.undo_stack.undo()
    assert [x.name for x in doc.plate_layouts] == ["elisa", "C"]
    for name, problem in (("", "Enter a name"), ("x" * 61, "at most")):
        with pytest.raises(CommandError, match=problem):
            save_plate_layout(doc, replace(layout, name=name))


def test_a_layout_puts_its_wells_on_a_plate_and_keeps_the_readings() -> None:
    plate = elisa()
    layout: PlateLayout = plate.layout("ELISA")
    other = Plate.of_size(24).with_readings({3: 1.0}).with_layout(layout)
    assert other.wells == plate.wells and other.readings[3] == 1.0
    with pytest.raises(ValueError, match="another plate size"):
        Plate.of_size(96).with_layout(layout)


# --- random edits ----------------------------------------------------------------------------

NAMES = st.sampled_from(["a", "A", "b", "Replicate 1", "Sample", "Note", "b (DF 2)"])
NUMBERS = st.sampled_from([None, 0.0, 1.0, 2.0])
WELLS = st.builds(Well, st.sampled_from(list(WellRole)), NAMES, NUMBERS, NUMBERS)
EDIT = st.one_of(
    st.tuples(st.just("well"), st.lists(st.tuples(st.integers(0, 5), WELLS), min_size=1)),
    st.tuples(st.just("reading"), st.lists(st.tuples(st.integers(0, 5), NUMBERS), min_size=1)),
    st.tuples(st.just("left_out"), st.frozensets(st.integers(0, 5))),
    st.tuples(st.just("blank"), st.booleans()),
)


def edited(plate: Plate, edit: tuple[str, object]) -> Plate:
    match edit:
        case ("well", changes):
            return plate.with_wells(dict(changes))  # type: ignore[call-overload]
        case ("reading", changes):
            return plate.with_readings(dict(changes))  # type: ignore[call-overload]
        case ("left_out", wells):
            return replace(plate, left_out=wells)  # type: ignore[arg-type]
        case (_, on):
            return replace(plate, subtract_blank=on)  # type: ignore[arg-type]


@settings(max_examples=150, deadline=None)
@given(st.lists(EDIT, min_size=1, max_size=8))
def test_random_edits_and_undos(edits: Sequence[tuple[str, object]]) -> None:
    doc = document(Plate.of_size(6).with_wells({0: smp("a"), 1: std(1.0)}))
    table = doc.tables[0]
    states = [deepcopy(table)]
    for edit in edits:
        plate = edited(current(doc), edit)
        change(doc, plate)
        table.check()
        states.append(deepcopy(table))
        now = filled(current(doc))
        assert table.n_rows == now.n_rows
        assert [c.id for c in table.plate_columns] == [
            c.id for c in table.columns[: len(now.columns)]
        ]
        for held, shown in zip(now.columns, table.columns, strict=False):
            if held.role.is_numeric:
                want = [np.nan if v is None else v for v in held.values]
                np.testing.assert_array_equal(np.array(want, dtype=float), shown.values)
        assert [c.name for c in table.columns[len(now.columns) :]] == ["Note"]
    for state in reversed(states[:-1]):
        doc.undo_stack.undo()
        assert table == state
    for state in states[1:]:
        doc.undo_stack.redo()
        assert table == state
