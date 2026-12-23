"""Constants from the results in the Constants dialog (step 10.4c)."""

# ruff: noqa: F811 (fixtures of another module)

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu
from pytestqt.qtbot import QtBot

from curvis.core import AddConstant, Calculation, ProjectConstant, SetCellValue, add_calculation
from curvis.data import Pairing
from curvis.ui.close_table_dialog import DeleteDialog
from curvis.ui.constants_dialog import (
    INFINITE,
    NO_VALUE,
    ConstantEditor,
    ConstantsDialog,
    Scope,
)
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import MainWindow
from curvis.ui.value_picker import ValuePicker
from tests.ui.test_anchored_values import answer, any_value, number, tab  # noqa: F401


def done(qtbot: QtBot, tab: DocumentTab) -> None:
    """Wait for everything: analyses, calculated columns and graphs."""
    engine = tab.engine
    assert engine is not None
    qtbot.waitUntil(lambda: not engine.busy, timeout=10_000)


@pytest.fixture
def dialog(qtbot: QtBot, window: MainWindow, tab: DocumentTab) -> ConstantsDialog:
    made = ConstantsDialog(tab.document, window.settings, None, tab.result_values())
    qtbot.addWidget(made)
    return made


def cells(dialog: ConstantsDialog, row: int = 0) -> list[str]:
    table = dialog.tables[Scope.PROJECT]
    return [table.item(row, c).text() for c in range(table.columnCount())]  # type: ignore[union-attr]


def editor(qtbot: QtBot, dialog: ConstantsDialog) -> ConstantEditor:
    made = ConstantEditor("Add constant", None, None, dialog.values)
    qtbot.addWidget(made)
    made.show()
    return made


def test_pick_a_value_in_the_editor(
    qtbot: QtBot,
    tab: DocumentTab,
    dialog: ConstantsDialog,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def enter(self: ConstantEditor) -> int:
        self.show()
        self.name.setText("m")
        assert self.problem == "Enter a number for the value."
        self.activateWindow()
        self.value.setFocus()
        QApplication.processEvents()
        QTest.keyClick(
            self.value,
            Qt.Key.Key_V,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
        QApplication.processEvents()
        assert self.problem == "" and self.note.isVisibleTo(self)
        assert "at full precision. Its uncertainty is not carried" in self.note.text()
        self.unit.setText("µM")
        return int(QDialog.DialogCode.Accepted)

    asked = answer(monkeypatch, lambda d: d.pick_cell(0, 1, 1))
    monkeypatch.setattr(ConstantEditor, "exec", enter)
    dialog._add(Scope.PROJECT)
    assert len(asked) == 1
    value = any_value(tab)
    constant = tab.document.constants[0]
    assert constant.link == value.ref and math.isnan(constant.value)
    exact = number(tab, value)
    assert cells(dialog)[:3] == ["m", f"{exact:.6g}", "µM"]
    assert "Data 1" in cells(dialog)[3] or tab.document.tables[0].name in cells(dialog)[3]
    item = dialog.tables[Scope.PROJECT].item(0, 1)
    assert item is not None and item.toolTip() == repr(exact)
    tab.document.undo()
    assert tab.document.constants == []


def test_typing_a_number_ends_the_link(
    qtbot: QtBot,
    tab: DocumentTab,
    dialog: ConstantsDialog,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer(monkeypatch)
    field = editor(qtbot, dialog)
    field.name.setText("m")
    field.pick_value()
    assert field.constant().link is not None
    field.value.selectAll()
    QTest.keyClicks(field.value, "4,5")
    assert not field.note.isVisibleTo(field)
    made = field.constant()
    assert made.link is None and made.value == 4.5
    # Cancelling the dialog changes nothing.
    monkeypatch.setattr(ValuePicker, "exec", lambda self: 0)
    field.pick_value()
    assert field.constant().value == 4.5


def test_only_project_constants_can(qtbot: QtBot, dialog: ConstantsDialog) -> None:
    seen: list[ConstantEditor] = []
    original = ConstantEditor.exec
    try:
        ConstantEditor.exec = lambda self: seen.append(self) or 0  # type: ignore[assignment,method-assign,func-returns-value]
        dialog._add(Scope.GLOBAL)
        dialog._add(Scope.PROJECT)
        assert seen[0].value_button is None
        assert seen[1].value_button is not None and seen[1].value_button.isEnabled()
    finally:
        ConstantEditor.exec = original  # type: ignore[method-assign]
    assert dialog.tables[Scope.GLOBAL].columnCount() == 3


def test_infinite_values_are_refused(
    tab: DocumentTab,
    dialog: ConstantsDialog,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from curvis.analysis.anchored import Found

    monkeypatch.setattr("curvis.ui.value_picker.find", lambda *_a: Found(math.inf))
    assert dialog.values is not None
    picker = ValuePicker(dialog.values.source, for_text=False, infinite=INFINITE)
    assert picker.skeleton.feedback.text() == INFINITE
    picker.deleteLater()


def test_a_circle_is_refused_with_the_reason(
    qtbot: QtBot,
    tab: DocumentTab,
    dialog: ConstantsDialog,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fit reads a column that is calculated with the constant."""
    answer(monkeypatch)
    source = tab.document.tables[0].columns[1].id
    table_id = tab.document.tables[0].id
    assert dialog.add(Scope.PROJECT, "m", 1.0)
    tab.document.execute(
        add_calculation(tab.document, Calculation(table_id, "{A} * m", Pairing((source,))))
    )
    column = tab.document.calculations[0].columns[0].column_id
    from dataclasses import replace

    from curvis.core import edit_analysis

    fit = replace(tab.document.analyses[0], inputs=(column,))
    tab.document.execute(edit_analysis(tab.document, fit))
    done(qtbot, tab)
    field = ConstantEditor("Edit constant", tab.document.constants[0], None, dialog.values)
    qtbot.addWidget(field)
    field.pick_value()
    assert field.problem.startswith("This value depends on the constant itself: m → ")
    assert not field.ok.isEnabled()
    field.name.setText("free")
    assert field.problem == "" and field.ok.isEnabled()


def test_it_follows_the_results_in_the_open_dialog(
    qtbot: QtBot,
    window: MainWindow,
    tab: DocumentTab,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    value = any_value(tab)
    tab.document.execute(AddConstant(ProjectConstant("m", 0.0, link=value.ref)))
    table = tab.document.tables[0]

    def act(self: MainWindow, dialog: ConstantsDialog) -> None:
        before = cells(dialog)[1]
        dialog.tables[Scope.PROJECT].setCurrentCell(0, 0)
        tab.document.execute(SetCellValue(table.id, table.columns[1].id, 0, 77.0))
        done(qtbot, tab)
        assert cells(dialog)[1] == f"{number(tab, value):.6g}" != before
        assert dialog._selected_id(Scope.PROJECT) == tab.document.constants[0].id

    monkeypatch.setattr(MainWindow, "_exec_constants_dialog", act)
    window.show_constants()


def test_deleting_the_analysis_warns_and_the_column_says_why(
    qtbot: QtBot,
    tab: DocumentTab,
    dialog: ConstantsDialog,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    value = any_value(tab)
    exact = number(tab, value)
    tab.document.execute(AddConstant(ProjectConstant("m", 0.0, link=value.ref)))
    table = tab.document.tables[0]
    source = table.columns[1]
    tab.document.execute(
        add_calculation(tab.document, Calculation(table.id, "{A} * m", Pairing((source.id,))))
    )
    done(qtbot, tab)
    column = tab.document.calculations[0].columns[0].column_id
    expected = np.asarray(source.values) * exact
    np.testing.assert_array_equal(table.column(column).values, expected)

    asked: list[list[str]] = []

    def confirm(warning: DeleteDialog) -> bool:
        asked.append(warning.items)
        return True

    monkeypatch.setattr(tab, "_confirm", confirm)
    assert tab.delete_analysis(tab.document.analyses[0].id)
    done(qtbot, tab)
    assert "The value of the constant m" in asked[0]
    assert np.isnan(table.column(column).values).all()
    assert tab.engine is not None and "The constant 'm' has no value" in tab.engine.errors[column]
    dialog.refresh()
    assert cells(dialog)[1] == NO_VALUE
    assert cells(dialog)[3] == "A deleted analysis"
    # The other dialogs still know the name, and say it has no value.
    from curvis.ui.calculate_dialog import CalculateDialog

    calculate = CalculateDialog(tab.document, table.id, linked_values=tab._linked_values)
    qtbot.addWidget(calculate)
    assert (
        calculate._constant_entries()[0].description == "no value now (project, from the results)"
    )
    calculate.set_formula("{A} * m")
    assert calculate.problem() is None
    tab.document.undo()
    done(qtbot, tab)
    np.testing.assert_array_equal(table.column(column).values, expected)
    dialog.refresh()
    assert cells(dialog)[1] == f"{exact:.6g}"


def test_right_click_a_result_to_make_a_constant(
    qtbot: QtBot, window: MainWindow, tab: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.show()
    tab.show_results()
    panel = tab.results_panel
    action = window.registry.action("analyze.make_constant")
    assert not action.isEnabled()
    grid = panel.grids[0]
    index = grid.model().index(1, 1)
    offered: list[tuple[str, bool]] = []

    def pick(menu: QMenu, _pos: QPoint) -> None:
        offered[:] = [(a.text(), a.isEnabled()) for a in menu.actions() if a.text()]
        if menu.actions()[-1].isEnabled():
            menu.actions()[-1].trigger()

    editors: list[ConstantEditor] = []

    def enter(editor: ConstantEditor) -> int:
        editors.append(editor)
        assert editor.problem == "" and editor.ok.text().replace("&", "") == "Add"
        assert "Follows" in editor.note.text() and editor.name.selectedText() == editor.name.text()
        editor.unit.setText("µM")
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(panel, "_exec_menu", pick)
    monkeypatch.setattr(tab, "_exec_dialog", enter)

    def right_click() -> None:
        pos = grid.visualRect(index).center()
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.RightButton, pos=pos)
        if not offered:  # no context menu event of its own on this platform
            grid.customContextMenuRequested.emit(pos)

    right_click()
    assert offered == [("&Copy", True), ("Make &constant from result…", True)]
    constant = tab.document.constants[0]
    assert constant.link == any_value(tab).ref and constant.unit == "µM"
    assert constant.name.isidentifier()
    # The next one gets another name.
    offered.clear()
    right_click()
    assert tab.document.constants[1].name == f"{constant.name}_2"
    assert tab.document.constants[1].link == constant.link
    tab.document.undo()
    tab.document.undo()
    assert tab.document.constants == []

    # Several cells, or a cell without a number, cannot be one.
    grid.selectAll()
    assert not action.isEnabled() and tab.make_constant() is False
    grid.clearSelection()
    grid.setCurrentIndex(grid.model().index(1, 0))
    assert not action.isEnabled()
    grid.setCurrentIndex(index)
    assert action.isEnabled()
    # New results have nothing selected.
    table = tab.document.tables[0]
    tab.document.execute(SetCellValue(table.id, table.columns[1].id, 0, 77.0))
    done(qtbot, tab)
    assert not action.isEnabled()
    assert len(editors) == 2


def test_suggested_names_avoid_circles(tab: DocumentTab) -> None:
    values = tab.result_values()
    assert values is not None
    ref = any_value(tab).ref
    first = values.suggested(ref).name
    values.problem = lambda name, _id: "taken by the equation" if name == first else None
    assert values.suggested(ref).name == f"{first}_2"
    values.problem = lambda _name, _id: "a circle whatever the name"
    assert values.suggested(ref).name  # ends, and the dialog gives the reason
