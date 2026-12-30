"""Plates in the window: every action with the keyboard, the table that follows, undo, the
dialogs and saved plate layouts (step 11.4)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import Hill4Params
from curvis.charts.builder import default_spec
from curvis.charts.spec import ChartFamily
from curvis.core import AddTable, SetPlate, add_analysis, add_graph, plate_table
from curvis.data import Column, ColumnRole, ReplicateGroup, Table
from curvis.data.plate import DEFAULT_UNIT, Plate, Well, WellRole
from curvis.data.plate_fill import Block, SeriesOf, dilution_series, number_samples
from curvis.ui.command_palette import CommandPalette
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import NO_TABLE, TABLE_BESIDE_PLATE, MainWindow
from curvis.ui.plate.actions import NO_PLATE
from curvis.ui.plate.colors import plate_colors
from curvis.ui.plate.dialogs import (
    ChangeUnitDialog,
    DilutionSeriesDialog,
    ManagePlateLayoutsDialog,
    NewPlateDialog,
    NumberSamplesDialog,
    OtherUnitDialog,
    SavePlateLayoutDialog,
    next_number,
)
from curvis.ui.plate.pane import BAD_FACTOR, NO_BLANK, PlatePane
from curvis.ui.plate.view import reading_decimals, short_text, well_text
from curvis.ui.theme import CONTRAST_MIN, contrast, dark_palette, light_palette

K = Qt.Key
SHIFT = Qt.KeyboardModifier.ShiftModifier
CONTROL = Qt.KeyboardModifier.ControlModifier


def elisa() -> Plate:
    """Standards in columns 1 and 2, samples 1 to 8 (diluted 10-fold) in 3 and 4, and blanks."""
    plate = Plate.of_size(96)
    wells = dilution_series(plate, Block(0, 0, 6, 1), SeriesOf.STANDARD, 1000, 2)
    wells |= {7: Well(WellRole.BLANK), 15: Well(WellRole.BLANK)}
    wells |= number_samples(plate, Block(0, 2, 7, 3), "Sample", dilution=10)
    plate = plate.with_wells(wells)
    readings: dict[int, float | None] = {}
    for i, well in enumerate(plate.wells[:32]):
        x = well.concentration if i < 16 else 40.0 * (i % 8 + 1)
        readings[i] = 0.05 + (2 * x / (250 + x) if x else 0.0) + 0.001 * (i % 3)
    return plate.with_readings(readings)


def add_plate(window: MainWindow, plate: Plate | None = None) -> DocumentTab:
    window.new_document()
    tab = window.current_tab
    assert tab is not None
    tab.document.execute(AddTable(plate_table("Plate 1", plate or elisa())))
    window.show()
    pane_of(tab).view.setFocus()
    return tab


def pane_of(tab: DocumentTab) -> PlatePane:
    assert tab.plate_pane is not None
    return tab.plate_pane


def answer(tab: DocumentTab, fill: Callable[[Any], object], *, ok: bool = True) -> list[QDialog]:
    """Fill the next dialogs with ``fill`` and press OK, if it can be pressed."""
    seen: list[QDialog] = []

    def run(dialog: Any) -> int:
        seen.append(dialog)
        fill(dialog)
        if ok:
            assert dialog.skeleton.ok_button.isEnabled(), dialog.skeleton.feedback.text()
        return int(QDialog.DialogCode.Accepted if ok else QDialog.DialogCode.Rejected)

    tab._exec_dialog = run  # type: ignore[method-assign]
    return seen


def press(widget: QWidget | None, *keys: Qt.Key, modifier: Any = None) -> None:
    for key in keys:
        QTest.keyClick(widget, key, modifier or Qt.KeyboardModifier.NoModifier)  # type: ignore[call-overload]


def trigger(window: MainWindow, action_id: str) -> None:
    action = window.registry.action(action_id)
    assert action.isEnabled(), action.toolTip()
    action.trigger()


# --- a new plate -----------------------------------------------------------------------


def test_new_plate_from_the_menu(window: MainWindow) -> None:
    window.new_document()
    tab = window.current_tab
    assert tab is not None
    seen = answer(tab, lambda d: d.sizes[24].click())
    trigger(window, "plate.new")
    assert isinstance(seen[0], NewPlateDialog)
    table = tab.current_table
    assert table is not None and table.plate is not None
    assert (table.name, table.plate.size, table.plate.unit) == ("Plate 1", 24, DEFAULT_UNIT)
    assert tab.shown_plate is not None and tab.shown_table_view is None
    tab.document.undo()
    assert tab.plate_pane is None and len(tab.document.tables) == 1


def test_new_plate_needs_a_free_name(qtbot: QtBot) -> None:
    dialog = NewPlateDialog("Plate 1", ["plate 1"], [], lambda: "ng/well")
    qtbot.addWidget(dialog)
    ok = dialog.skeleton.ok_button
    assert ok is not None and not ok.isEnabled()
    dialog.name_edit.setText("ELISA")
    assert ok.isEnabled()
    dialog.unit.other_requested.emit()
    assert dialog.plate.unit == "ng/well"


def test_the_tab_of_a_plate_has_an_icon_and_the_plus_makes_one(window: MainWindow) -> None:
    tab = add_plate(window)
    bar = tab.table_tabs.bar
    assert bar.tabIcon(0).isNull() and not bar.tabIcon(1).isNull()
    answer(tab, lambda _d: None)
    tab.table_tabs.plus_plate.click()
    assert [t.name for t in tab.document.tables] == ["Data 1", "Plate 1", "Plate 2"]


# --- keyboard --------------------------------------------------------------------------


def test_a_plate_from_start_to_table_with_the_keyboard(window: MainWindow, qtbot: QtBot) -> None:
    """Every step of filling a plate, without the mouse."""
    empty = Plate.of_size(6)
    tab = add_plate(window, empty)
    pane = pane_of(tab)
    view = pane.view
    # A reading in A1, then down to B1 and one to the right.
    QTest.keyClicks(view, "1")
    assert view.editor is not None
    QTest.keyClicks(view.editor, ".5")
    press(view.editor, K.Key_Return)
    assert pane.plate.readings[0] == 1.5 and view.block == Block(1, 0, 1, 0)
    press(view, K.Key_F2)
    QTest.keyClicks(view.editor, "0,7")
    press(view.editor, K.Key_Tab)
    assert pane.plate.readings[1] == 0.7 and view.block == Block(1, 1, 1, 1)
    # Tab leaves the plate for the roles, whose keys work too.
    press(view, K.Key_Home, modifier=CONTROL)
    press(view, K.Key_Down, modifier=SHIFT)
    assert view.block == Block(0, 0, 1, 0)
    trigger(window, "plate.role.sample")
    assert [w.role for w in pane.plate.wells[:2]] == [WellRole.SAMPLE] * 2
    # The fields: the name, the concentration and the dilution factor.
    for field, text in ((pane.name, "Serum"), (pane.concentration, "5"), (pane.dilution, "20")):
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, text)
        press(field, K.Key_Return)
    assert pane.plate.wells[0] == Well(WellRole.SAMPLE, "Serum", 5.0, 20.0) == pane.plate.wells[1]
    # Leave out with Ctrl+E, and use again.
    trigger(window, "plate.leave_out")
    assert pane.plate.left_out == {0, 1}
    trigger(window, "plate.use_again")
    assert not pane.plate.left_out
    # Clear, and select all.
    press(view, K.Key_Delete)
    assert set(pane.plate.readings) == {None}
    press(view, K.Key_A, modifier=CONTROL)
    assert view.block == Block(0, 0, 1, 2)
    while pane.plate.wells != empty.wells or pane.plate.readings != empty.readings:
        tab.document.undo()
    assert tab.plate_pane is pane


def test_tab_goes_from_the_wells_to_the_fields(window: MainWindow, qtbot: QtBot) -> None:
    tab = add_plate(window)
    pane = pane_of(tab)
    seen = []
    widget: QWidget | None = pane.view
    for _ in range(40):
        widget = widget.nextInFocusChain() if widget is not None else None
        if widget is not None and widget.focusPolicy() & Qt.FocusPolicy.TabFocus:
            seen.append(widget)
    wanted = [*pane.roles.buttons.values(), pane.name, pane.concentration, pane.unit, pane.dilution]
    assert [w for w in seen if w in wanted] == wanted


def test_f6_goes_through_the_panes(window: MainWindow) -> None:
    tab = add_plate(window)
    window.activateWindow()
    pane = pane_of(tab)
    pane.name.setFocus()  # a field under the plate is in the same pane
    tab.focus_next_pane(1)
    focus = QApplication.focusWidget()
    assert focus is not None and not pane.isAncestorOf(focus)
    tab.focus_next_pane(-1)
    assert QApplication.focusWidget() is pane.view


def test_every_plate_action_is_in_the_palette(window: MainWindow) -> None:
    add_plate(window)
    palette = CommandPalette(window.registry, window)
    listed = {e.id for e in palette.visible_entries()}
    plate = {e.id for e in window.registry.entries() if e.id.startswith("plate.")}
    assert len(plate) >= 15 and plate <= listed
    palette.deleteLater()


def test_ctrl_e_leaves_out_what_is_shown(window: MainWindow) -> None:
    tab = add_plate(window)
    a = window.registry.action
    leave, exclude = a("plate.leave_out"), a("edit.exclude")
    assert leave.shortcut() == exclude.shortcut() == QKeySequence("Ctrl+E")
    assert leave.isEnabled() and not exclude.isEnabled()
    trigger(window, "plate.switch")
    assert exclude.isEnabled() and not leave.isEnabled()
    assert leave.toolTip() == NO_PLATE
    tab.select_table(tab.document.tables[0].id)
    assert exclude.isEnabled() and not leave.isEnabled() and not a("plate.switch").isEnabled()


# --- the selected wells ----------------------------------------------------------------


def test_the_fields_show_the_selection(window: MainWindow) -> None:
    pane = pane_of(add_plate(window))
    pane.view.select((0, 2), (0, 3))
    assert (pane.name.text(), pane.dilution.text()) == ("Sample 1", "10")
    assert (pane.selected.text(), pane.count.text()) == ("A3 to A4", "2 wells")
    assert pane.concentration.placeholderText() == "Unknown"
    pane.view.select((0, 2), (1, 3))
    assert (pane.name.text(), pane.name.placeholderText()) == ("", "Several")
    pane.view.select((0, 0))
    assert pane.concentration.text() == "1000" and not pane.name.isEnabled()
    pane.view.select((0, 0), (7, 11))
    assert pane.roles.value == ""


def test_leaving_a_field_without_typing_changes_nothing(window: MainWindow) -> None:
    tab = add_plate(window)
    pane = pane_of(tab)
    pane.view.select((0, 2), (1, 3))
    before = pane.plate
    for field in (pane.name, pane.concentration, pane.dilution):
        field.editingFinished.emit()
    assert pane.plate is before


@pytest.mark.parametrize("text", ["1:10", "0", "-2", "x"])
def test_a_wrong_dilution_factor_is_refused(window: MainWindow, qtbot: QtBot, text: str) -> None:
    tab = add_plate(window)
    pane = pane_of(tab)
    pane.view.select((0, 2))
    pane.dilution.selectAll()
    with qtbot.waitSignal(tab.message) as said:
        QTest.keyClicks(pane.dilution, text)
        press(pane.dilution, K.Key_Return)
    assert said.args == [BAD_FACTOR]
    assert pane.dilution.text() == "10" and pane.plate.wells[16].dilution == 10


def test_text_is_not_a_reading(window: MainWindow, qtbot: QtBot) -> None:
    tab = add_plate(window)
    view = pane_of(tab).view
    before = pane_of(tab).plate
    editor = view.edit_reading()
    editor.setText("high")
    with qtbot.waitSignal(tab.message):
        press(editor, K.Key_Return)
    assert view.editor is editor  # it stays open, to correct it
    press(editor, K.Key_Escape)
    assert view.editor is None and pane_of(tab).plate is before


def test_mouse_selects_blocks_rows_and_columns(window: MainWindow) -> None:
    view = pane_of(add_plate(window)).view
    left = Qt.MouseButton.LeftButton
    none = Qt.KeyboardModifier.NoModifier

    def click(at: QPoint, modifier: Any = none) -> None:
        QTest.mouseClick(view.viewport(), left, modifier, at)

    click(view.well_rect(1, 1).center())
    click(view.well_rect(3, 2).center(), SHIFT)
    assert view.block == Block(1, 1, 3, 2) and view.current_well == view.plate.index(1, 1)
    click(QPoint(view.well_rect(0, 4).center().x(), 4))
    assert view.block == Block(0, 4, 7, 4)
    click(QPoint(4, view.well_rect(2, 0).center().y()))
    assert view.block == Block(2, 0, 2, 11)
    click(QPoint(3, 3))
    assert view.block == Block(0, 0, 7, 11)


# --- readings --------------------------------------------------------------------------


def test_paste_and_copy_a_grid(window: MainWindow) -> None:
    tab = add_plate(window, Plate.of_size(6))
    pane = pane_of(tab)
    QGuiApplication.clipboard().setText("\t1\t2\t3\nA\t0.1\t0.2\tOVRFLW\nB\t0.4\t0.5\t0.6\n")
    trigger(window, "edit.paste")
    assert pane.plate.readings == (0.1, 0.4, 0.2, 0.5, None, 0.6)
    assert pane.pasted.text() == "Not a number, left empty: A3 “OVRFLW”."
    assert pane.view.block == Block(0, 0, 1, 2)
    trigger(window, "edit.copy")
    assert QGuiApplication.clipboard().text() == "0.1\t0.2\t\n0.4\t0.5\t0.6"
    trigger(window, "edit.clear")
    assert not pane.pasted.text()


def test_a_grid_that_does_not_fit_is_refused(window: MainWindow, qtbot: QtBot) -> None:
    tab = add_plate(window, Plate.of_size(6))
    pane_of(tab).view.select((1, 1))
    with qtbot.waitSignal(tab.message) as said:
        tab.paste_readings("1\t2\n3\t4")
    assert said.args is not None and "Select A1 first." in said.args[0]
    assert set(pane_of(tab).plate.readings) == {None}


# --- the table -------------------------------------------------------------------------


def test_the_table_follows_the_plate(window: MainWindow) -> None:
    tab = add_plate(window)
    pane = pane_of(tab)
    trigger(window, "plate.switch")
    assert tab.shown_table_view is tab.table_view and pane.from_plate.isVisible()
    assert tab.table_view is not None
    model = tab.table_view.model()
    assert model.value(7, 0) == "Sample 1" and model.rowCount() == 15
    trigger(window, "plate.switch")
    pane.view.select((0, 2), (0, 3))
    QTest.keyClicks(pane.name, "x")
    press(pane.name, K.Key_Return)
    assert model.value(7, 0) == "Sample 1x"
    tab.document.undo()
    assert model.value(7, 0) == "Sample 1" and pane.name.text() == "Sample 1"


def test_plate_cells_are_read_only_in_the_table(window: MainWindow, qtbot: QtBot) -> None:
    tab = add_plate(window)
    trigger(window, "plate.switch")
    view = tab.table_view
    assert view is not None
    model = view.model()
    assert not model.flags(model.index(0, 1)) & Qt.ItemFlag.ItemIsEditable
    with qtbot.waitSignal(tab.message) as said:
        QTest.keyClicks(view, "5")
    assert said.args is not None and "comes from the plate" in said.args[0]
    before = tab.current_table
    assert before is not None
    held = [c.values.tolist() for c in before.columns[1:]]
    view.selectAll()
    view.clear_selected_cells()
    with qtbot.waitSignal(tab.message):
        view.exclude_selected()
    assert repr([c.values.tolist() for c in before.columns[1:]]) == repr(held)


def test_a_column_of_your_own_goes_after_the_plate(window: MainWindow, qtbot: QtBot) -> None:
    tab = add_plate(window)
    trigger(window, "plate.switch")
    view = tab.table_view
    assert view is not None
    view.setCurrentIndex(view.model().index(0, 0))
    trigger(window, "table.insert_column_left")
    table = tab.current_table
    assert table is not None
    assert len(table.columns) == len(table.plate_columns) + 1
    assert table.columns[-1].group_id is None
    assert view.currentIndex().column() == len(table.plate_columns)
    assert view.model().write_block(7, len(table.plate_columns), [["9"]])
    # The value goes with its sample; undo brings it back.
    trigger(window, "plate.switch")
    pane_of(tab).view.select((0, 2), (0, 3))
    with qtbot.waitSignal(tab.message) as said:
        trigger(window, "plate.role.empty")
    assert said.args is not None and "1 value that you typed" in said.args[0]
    tab.document.undo()
    assert table.columns[-1].values[7] == 9


def test_what_needs_the_table_says_so(window: MainWindow) -> None:
    tab = add_plate(window)
    a = window.registry.action
    for action_id in ("analyze.analyze", "graph.plot", "edit.paste", "view.next_pane"):
        assert a(action_id).isEnabled(), action_id
    add = a("table.add_column")
    assert not add.isEnabled() and add.toolTip() == TABLE_BESIDE_PLATE
    assert window.plate_toolbar is not None and window.table_toolbar is not None
    assert window.plate_toolbar.isVisible() and not window.table_toolbar.isVisible()
    trigger(window, "plate.switch")
    assert add.isEnabled() and window.table_toolbar.isVisible()
    assert not window.plate_toolbar.isVisible()
    trigger(window, "layout.new")
    assert not window.plate_toolbar.isVisible() and add.toolTip() == NO_TABLE
    assert tab.shown_plate is None


def test_a_plate_with_something_on_it_does_not_close_without_asking(window: MainWindow) -> None:
    tab = add_plate(window, Plate.of_size(6).with_wells({0: Well(WellRole.BLANK)}))
    seen = answer(tab, lambda _d: None, ok=False)
    assert not tab.close_table() and len(seen) == 1
    tab.document.undo()
    tab.document.execute(AddTable(plate_table("Empty", Plate.of_size(6))))
    assert tab.close_table() and len(seen) == 1


def test_the_selection_comes_back_with_the_table(window: MainWindow) -> None:
    tab = add_plate(window)
    plate_id = tab.current_table_id
    assert plate_id is not None
    pane_of(tab).view.select((2, 3), (4, 5))
    trigger(window, "plate.readings")
    tab.select_table(tab.document.tables[0].id)
    assert tab.plate_pane is None
    tab.select_table(plate_id)
    pane = pane_of(tab)
    assert pane.view.block == Block(2, 3, 4, 5) and pane.view.by_reading
    trigger(window, "plate.switch")
    tab.select_table(tab.document.tables[0].id)
    tab.select_table(plate_id)
    assert not pane_of(tab).plate_shown


# --- blank, warnings, colours ----------------------------------------------------------


def test_subtracting_the_blank(window: MainWindow) -> None:
    tab = add_plate(window)
    pane = pane_of(tab)
    assert pane.subtract.text() == "Subtract the mean &blank (0.0505)"
    trigger(window, "plate.subtract_blank")
    assert pane.plate.subtract_blank and pane.subtract.isChecked()
    assert window.registry.action("plate.subtract_blank").isChecked()
    pane.view.select((7, 0), (7, 1))
    trigger(window, "plate.role.empty")
    assert pane.warning.text() == NO_BLANK
    tab.document.undo()
    tab.document.undo()
    assert not pane.subtract.isChecked() and not pane.warning.text()


def test_wells_with_something_missing_are_listed(window: MainWindow) -> None:
    plate = elisa().with_wells({0: Well(WellRole.STANDARD)}).with_readings({40: 1.0})
    pane = pane_of(add_plate(window, plate))
    want = "2 wells are not in the table: A1, A6. Give them what is missing."
    assert pane.warning.text() == want
    assert "No concentration, so it is not in the table" in well_text(pane.plate, 0)


@pytest.mark.parametrize("theme", [light_palette, dark_palette])
def test_text_on_wells_is_readable(qapp: QApplication, theme: Any) -> None:
    colors = plate_colors(theme())
    for role, fill in colors.fills.items():
        assert contrast(colors.text, fill) >= CONTRAST_MIN, role
        assert contrast(colors.error, fill) >= CONTRAST_MIN, role
    for k in range(21):
        fill = colors.reading(k / 20)
        assert contrast(colors.on(fill), fill) >= CONTRAST_MIN


def test_short_texts() -> None:
    assert short_text(Well(WellRole.SAMPLE, "Sample 12")) == "12"
    assert short_text(Well(WellRole.CONTROL, "QC high")) == "C high"
    assert short_text(Well(WellRole.STANDARD, concentration=62.5)) == "S62.5"
    assert short_text(Well(WellRole.BLANK)) == "B" and short_text(Well()) == ""
    plate = Plate.of_size(6)
    assert reading_decimals(plate) == 0
    assert reading_decimals(plate.with_readings({0: 0.5, 1: 1.25})) == 2
    assert reading_decimals(plate.with_readings({0: 0.51234})) == 3
    assert reading_decimals(plate.with_readings({0: 0.0012345})) == 6
    assert reading_decimals(plate.with_readings({0: 25000.0})) == 0


@pytest.mark.parametrize("wells", [6, 12, 24, 48, 96, 384])
def test_every_size_is_drawn(window: MainWindow, wells: int) -> None:
    plate = Plate.of_size(wells)
    plate = plate.with_wells({0: Well(WellRole.STANDARD), 1: Well(WellRole.SAMPLE, "S 1", 2.0)})
    pane = pane_of(add_plate(window, plate.with_readings({0: 1.0, 2: 3.0})))
    for on in (False, True):
        pane.show_readings(on)
        assert not pane.view.grab().isNull()
    pane.view.select_all()
    assert pane.view.block.n == wells


# --- dialogs ---------------------------------------------------------------------------


def test_number_samples(window: MainWindow) -> None:
    tab = add_plate(window)
    pane = pane_of(tab)
    pane.view.select((0, 4), (7, 6))

    def fill(dialog: NumberSamplesDialog) -> None:
        assert dialog.first.value() == 9  # after those on the plate
        dialog.dilution.setText("5")
        status = "Sample 9 to Sample 16, 2 replicates each. 8 wells stay as they are."
        assert dialog.skeleton.feedback.text() == status

    answer(tab, fill)
    trigger(window, "plate.number_samples")
    assert pane.plate.wells[32] == Well(WellRole.SAMPLE, "Sample 9", None, 5.0)
    assert pane.plate.wells[48] == Well()
    assert next_number(pane.plate, Block(0, 0, 0, 0), "Sample") == 17


def test_dilution_series(window: MainWindow) -> None:
    tab = add_plate(window, Plate.of_size(12))
    pane = pane_of(tab)
    pane.view.select_all()

    def fill(dialog: DilutionSeriesDialog) -> None:
        dialog.set_series(SeriesOf.DILUTED)
        dialog.name_edit.setText("Serum")
        dialog.go.buttons["across"].click()

    answer(tab, fill)
    trigger(window, "plate.dilution_series")
    assert [pane.plate.wells[i].dilution for i in (0, 3, 6, 9)] == [10, 20, 40, 80]
    assert {w.name for w in pane.plate.wells} == {"Serum"}


def test_one_well_is_not_enough_to_fill(qtbot: QtBot) -> None:
    for kind in (NumberSamplesDialog, DilutionSeriesDialog):
        dialog = kind(Plate.of_size(96), Block(0, 0, 0, 0))
        qtbot.addWidget(dialog)
        ok = dialog.skeleton.ok_button
        assert ok is not None and not ok.isEnabled()


def test_change_unit(window: MainWindow) -> None:
    tab = add_plate(window)
    pane = pane_of(tab)
    seen = answer(tab, lambda _d: None)
    pane.unit.picked.emit("ng/mL")
    assert isinstance(seen[0], ChangeUnitDialog)
    assert pane.plate.unit == "ng/mL" == pane.unit.unit and pane.plate.wells[0].concentration == 1

    def keep(dialog: Any) -> None:
        if isinstance(dialog, OtherUnitDialog):
            dialog.unit_edit.setText("ng/well")
        else:
            assert not dialog.convert.isEnabled() and dialog.keep.isChecked()

    answer(tab, keep)
    pane.unit.other_requested.emit()
    assert pane.plate.unit == "ng/well" and pane.plate.wells[0].concentration == 1
    answer(tab, lambda _d: None, ok=False)
    pane.unit.picked.emit("nM")
    assert pane.unit.currentText() == "ng/well"


# --- saved plate layouts ---------------------------------------------------------------


@pytest.mark.parametrize("everywhere", [False, True])
def test_save_apply_rename_and_delete_a_plate_layout(window: MainWindow, everywhere: bool) -> None:
    tab = add_plate(window)
    kept = lambda: [k.layout.name for k in tab.kept_layouts()]  # noqa: E731

    def save(dialog: SavePlateLayoutDialog) -> None:
        dialog.name_edit.setText("ELISA")
        dialog.settings.setChecked(everywhere)

    answer(tab, save)
    trigger(window, "plate.save_layout")
    trigger(window, "plate.save_layout")  # it replaces the first
    assert kept() == ["ELISA"]
    assert len(window.settings.plate_layouts) == everywhere

    tab.document.execute(AddTable(plate_table("Plate 2", Plate.of_size(96))))
    window.plate_layouts_menu.aboutToShow.emit()
    texts = {a.text(): a for a in window.plate_layouts_menu.actions()}
    place = "All projects" if everywhere else "This project"
    texts[f"ELISA\t96 wells · {place}"].trigger()
    assert pane_of(tab).plate.wells == elisa().wells

    answer(tab, lambda d: d.name_edit.setText("ELISA 2"))
    tab.rename_plate_layout(tab.kept_layouts()[0])
    assert kept() == ["ELISA 2"]
    answer(tab, lambda _d: None)
    tab.delete_plate_layout(tab.kept_layouts()[0])
    assert kept() == []


def test_a_layout_for_another_size_cannot_be_applied(window: MainWindow) -> None:
    tab = add_plate(window)
    window.settings.plate_layouts = [Plate.of_size(6).layout("Six")]
    window.plate_layouts_menu.aboutToShow.emit()
    six = next(a for a in window.plate_layouts_menu.actions() if a.text().startswith("Six"))
    assert not six.isEnabled() and six.toolTip() == "This plate has 96 wells"
    assert not tab.apply_plate_layout(window.settings.plate_layouts[0])


def test_manage_plate_layouts(window: MainWindow, qtbot: QtBot) -> None:
    tab = add_plate(window)
    window.settings.plate_layouts = [Plate.of_size(6).layout("Six")]
    gone: list[str] = []

    def delete(kept: Any) -> None:
        gone.append(kept.layout.name)
        window.settings.plate_layouts = []

    dialog = ManagePlateLayoutsDialog(tab.kept_layouts, lambda _k: None, delete)
    qtbot.addWidget(dialog)
    dialog.delete_button.click()
    assert gone == ["Six"] and dialog.list.count() == 0
    assert not dialog.delete_button.isEnabled()


# --- fits and graphs ------------------------------------------------------------------------


def typed_table(plate: Plate) -> Table:
    """The same data as a user would type them: blanks taken off by hand, one row per
    standard and sample, the readings side by side."""
    blanks = [
        r
        for i, (w, r) in enumerate(zip(plate.wells, plate.readings, strict=True))
        if w.role is WellRole.BLANK and r is not None and i not in plate.left_out
    ]
    blank = sum(blanks) / len(blanks) if plate.subtract_blank else 0.0
    rows: dict[tuple[Any, ...], list[float]] = {}
    for role in (WellRole.STANDARD, WellRole.SAMPLE):
        for i, well in enumerate(plate.wells):
            if well.role is role:
                reading = plate.readings[i]
                assert reading is not None
                key = (role, well.name, well.concentration, well.dilution)
                rows.setdefault(key, []).append(
                    math.nan if i in plate.left_out else reading - blank
                )
    a, b = (Column.new(f"R{k + 1}", ColumnRole.Y, [r[k] for r in rows.values()]) for k in (0, 1))
    standard = [k[0] is WellRole.STANDARD for k in rows]
    table = Table(
        "Typed",
        [
            Column.new("Name", ColumnRole.TEXT, [k[1] for k in rows]),
            Column.new(
                "Conc",
                ColumnRole.X,
                [k[2] if s else math.nan for k, s in zip(rows, standard, strict=True)],
            ),
            Column.new(
                "Factor",
                ColumnRole.X,
                [math.nan if s else k[3] for k, s in zip(rows, standard, strict=True)],
                id="factor",
            ),
            a,
            b,
        ],
        id="typed",
    )
    table.replicate_groups.append(ReplicateGroup("Reading", id="typed_reading"))
    a.group_id = b.group_id = "typed_reading"
    return table


def fit_of(tab: DocumentTab, table: Table, series: str, dilution: str) -> str:
    params = Hill4Params(interpolate=True, dilution=dilution)
    analysis = Analysis("hill_4pl", table.id, (series,), params, id=f"fit of {table.name}")
    tab.document.execute(add_analysis(tab.document, analysis))
    return analysis.id


def unknowns(tab: DocumentTab, analysis_id: str) -> list[list[Any]]:
    """The rows of *Interpolated unknowns*, without the names of the series and the sample."""
    engine = tab.analysis_engine
    assert engine is not None
    result = engine.results[analysis_id]
    table = next(t for t in result.tables if t.title == "Interpolated unknowns")
    return [[getattr(v, "value", v) for v in row] for row in table.rows]


def numbers(rows: list[list[Any]]) -> list[list[float]]:
    return [[v for v in row if isinstance(v, int | float)] for row in rows]


@pytest.fixture
def fitted(window: MainWindow, qtbot: QtBot) -> tuple[DocumentTab, Callable[[], None]]:
    tab = add_plate(window, replace(elisa(), subtract_blank=True))

    def settle() -> None:
        qtbot.waitUntil(lambda: not tab.is_computing, timeout=20_000)
        window.scheduler.wait_idle()
        qtbot.waitUntil(lambda: not tab.is_computing, timeout=20_000)

    return tab, settle


def test_a_plate_gives_the_same_as_the_data_typed(
    fitted: tuple[DocumentTab, Callable[[], None]],
) -> None:
    """From readings pasted on a plate layout to concentrations in the samples."""
    tab, settle = fitted
    pane = pane_of(tab)
    # Paste the readings, as they come from the reader.
    plate = pane.plate
    grid = "\n".join(
        "\t".join(
            "" if (v := plate.readings[plate.index(r, c)]) is None else repr(v) for c in range(4)
        )
        for r in range(8)
    )
    tab.document.execute(SetPlate(tab.current_table_id or "", plate.without_readings(), "Clear"))
    pane.view.select((0, 0))
    assert tab.paste_readings(grid) is not False
    assert pane.plate.readings == plate.readings

    table = tab.current_table
    assert table is not None and table.plate is not None
    links = table.plate.links
    typed = typed_table(plate)
    tab.document.execute(AddTable(typed))
    first = fit_of(tab, table, links["group:reading"], links["dilution"])
    second = fit_of(tab, typed, "typed_reading", "factor")
    settle()
    one, two = numbers(unknowns(tab, first)), numbers(unknowns(tab, second))
    assert len(one) == 8 and all(len(r) >= 6 for r in one)
    for r, s in zip(one, two, strict=True):
        assert r == pytest.approx(s, rel=1e-9, nan_ok=True)


def test_changes_on_the_plate_reach_the_fit_and_the_graph(
    window: MainWindow, fitted: tuple[DocumentTab, Callable[[], None]]
) -> None:
    tab, settle = fitted
    pane = pane_of(tab)
    table = tab.current_table
    assert table is not None and table.plate is not None and tab.graph_engine is not None
    links = table.plate.links
    fit = fit_of(tab, table, links["group:reading"], links["dilution"])
    spec = default_spec(table, ChartFamily.XY, tab.document.analyses)
    tab.document.execute(add_graph(tab.document, spec))
    settle()
    graphs = tab.graph_engine
    start, drawn = unknowns(tab, fit), graphs.data[spec.id]

    # A dilution factor: only that sample changes, in the original sample.
    pane.view.select((0, 2), (0, 3))
    tab.document.execute(
        SetPlate(
            table.id,
            pane.plate.with_wells(
                {
                    16: Well(WellRole.SAMPLE, "Sample 1", None, 20.0),
                    24: Well(WellRole.SAMPLE, "Sample 1", None, 20.0),
                }
            ),
            "Dilution",
        )
    )
    settle()
    now = unknowns(tab, fit)
    assert now[0] != start[0] and repr(now[1:]) == repr(start[1:])

    # A name: the row keeps its numbers and has the new name.
    trigger(window, "edit.undo")
    pane.name.setFocus()
    pane.name.selectAll()
    QTest.keyClicks(pane.name, "Serum")
    press(pane.name, K.Key_Return)
    settle()
    now = unknowns(tab, fit)
    assert "Serum" in now[0] and repr(numbers(now)) == repr(numbers(start))

    # Leaving a standard out changes the curve, the concentrations and the points drawn.
    trigger(window, "edit.undo")
    pane.view.select((2, 0))
    trigger(window, "plate.leave_out")
    settle()
    assert repr(unknowns(tab, fit)[3]) != repr(start[3])
    assert repr(graphs.data[spec.id]) != repr(drawn)

    # A sample that becomes empty is no unknown any more.
    pane.view.select((7, 2), (7, 3))
    trigger(window, "plate.role.empty")
    settle()
    assert len(unknowns(tab, fit)) == len(start) - 1

    # Undo gives back exactly what was there.
    trigger(window, "edit.undo")
    trigger(window, "edit.undo")
    settle()
    assert repr(unknowns(tab, fit)) == repr(start)
