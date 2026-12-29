"""Duplicate table and Apply to another table in the window (SPEC.md, Reusing a table)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QDialog
from pytestqt.qtbot import QtBot

from curvis.charts.layout import LayoutSpec
from curvis.core import NO_CHAIN, AddTable, How, RemoveTable, add_layout
from curvis.data import Column, ColumnRole, Table
from curvis.ui.apply_chain_dialog import ApplyChainDialog
from curvis.ui.document_tab import ONLY_TABLE, DocumentTab
from curvis.ui.main_window import NO_PROJECT, NO_TABLE, MainWindow
from tests.ui.test_table_tabs import names, project, shown, tab_texts  # noqa: F401

ACTIONS = ("table.duplicate", "table.duplicate_empty", "table.apply")


def answer(
    tab: DocumentTab,
    monkeypatch: pytest.MonkeyPatch,
    act: Callable[[ApplyChainDialog], None] = lambda _dialog: None,
    accept: bool = True,
) -> list[ApplyChainDialog]:
    """Script the dialog: ``act`` on it, then click Apply or Cancel."""
    seen: list[ApplyChainDialog] = []

    def run(dialog: QDialog) -> int:
        assert isinstance(dialog, ApplyChainDialog)
        seen.append(dialog)
        act(dialog)
        if accept:
            assert dialog.skeleton.ok_button is not None
            assert dialog.skeleton.ok_button.isEnabled()
        code = QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected
        return int(code.value)

    monkeypatch.setattr(tab, "_exec_dialog", run)
    return seen


def computed(tab: DocumentTab, qtbot: QtBot) -> None:
    qtbot.waitUntil(lambda: not tab.is_computing, timeout=20_000)


def outcome(dialog: ApplyChainDialog) -> dict[str, list[tuple[str, str]]]:
    tree = dialog.outcome
    out = {}
    for i in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(i)
        assert top is not None
        rows = [top.child(j) for j in range(top.childCount())]
        out[top.text(0)] = [(r.text(0), r.text(1)) for r in rows]
    return out


def test_duplicate_with_data(window: MainWindow, project: DocumentTab, qtbot: QtBot) -> None:  # noqa: F811
    computed(project, qtbot)
    window.registry.action("table.duplicate").trigger()
    assert names(project) == ["Viability", "Viability (2)", "Survival"]
    assert tab_texts(project) == names(project) and shown(project) == "Viability (2)"
    computed(project, qtbot)
    doc = project.document
    new = doc.tables[1]
    [fit] = doc.analyses_of(new.id)
    assert project.analysis_engine is not None
    results = project.analysis_engine.results
    assert results[fit.id].tables == results["fitV"].tables
    assert len(doc.graphs_of(new.id)) == 1
    window.registry.action("edit.undo").trigger()
    assert names(project) == ["Viability", "Survival"] and shown(project) == "Viability"
    window.registry.action("edit.redo").trigger()
    assert shown(project) == "Viability (2)" and len(doc.analyses) == 2


def test_duplicate_without_data(window: MainWindow, project: DocumentTab, qtbot: QtBot) -> None:  # noqa: F811
    window.registry.action("table.duplicate_empty").trigger()
    computed(project, qtbot)
    new = project.document.tables[1]
    assert new.n_rows == 0 and [c.name for c in new.columns] == ["Dose", "Response"]
    [fit] = project.document.analyses_of(new.id)
    assert project.analysis_engine is not None
    assert project.analysis_engine.errors[fit.id]  # it says what it needs


def test_the_menu_of_a_tab(
    project: DocumentTab,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def actions(index: int) -> dict:  # type: ignore[type-arg]
        menu = project.table_tabs.context_menu(index)
        return {a.text().replace("&", ""): a for a in menu.actions()}

    apply = actions(1)["Apply to another table…"]  # Survival has no analyses
    assert not apply.isEnabled() and apply.toolTip() == NO_CHAIN
    project.select_table("tS")
    seen = answer(project, monkeypatch, accept=False)
    actions(0)["Apply to another table…"].trigger()
    assert [d.source.name for d in seen] == ["Viability"]
    actions(1)["Duplicate table"].trigger()
    assert names(project) == ["Viability", "Survival", "Survival (2)"]
    actions(1)["Duplicate table without data"].trigger()
    assert names(project)[2] == "Survival (3)"


def test_apply_to_another_table(
    window: MainWindow,
    project: DocumentTab,  # noqa: F811
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    messages: list[str] = []
    project.message.connect(messages.append)
    seen = answer(project, monkeypatch)
    window.registry.action("table.apply").trigger()
    assert len(seen) == 1
    computed(project, qtbot)
    doc = project.document
    assert shown(project) == "Survival"
    assert [a.type for a in doc.analyses_of("tS")] == ["linear_regression"]
    assert messages[-1] == "Added 1 analysis and 1 graph to “Survival”."
    assert not project.analysis_engine.errors  # type: ignore[union-attr]
    window.registry.action("edit.undo").trigger()
    assert not doc.analyses_of("tS") and not doc.graphs_of("tS")


def test_cancel_changes_nothing(
    window: MainWindow,
    project: DocumentTab,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = answer(project, monkeypatch, accept=False)
    window.registry.action("table.apply").trigger()
    assert seen and not project.document.undo_stack.can_undo


def test_why_the_actions_are_off(window: MainWindow, project: DocumentTab) -> None:  # noqa: F811
    apply = window.registry.action("table.apply")
    assert all(window.registry.action(i).isEnabled() for i in ACTIONS)
    project.select_table("tS")
    assert not apply.isEnabled() and apply.toolTip() == NO_CHAIN
    project.select_table("tV")
    assert apply.isEnabled()
    project.document.execute(add_layout(project.document, LayoutSpec("Figure 1")))
    project.select_tab(project.document.layouts[0].id)
    for action_id in ACTIONS:
        action = window.registry.action(action_id)
        assert not action.isEnabled() and action.toolTip() == NO_TABLE
    project.select_table("tV")
    project._execute(RemoveTable("tS"))
    assert not apply.isEnabled() and apply.toolTip() == ONLY_TABLE
    project.document.undo_stack.set_clean()
    assert window.close_tab(project)
    assert not apply.isEnabled() and apply.toolTip() == NO_PROJECT


# --- the dialog --------------------------------------------------------------------------


@pytest.fixture
def dialog(project: DocumentTab, qtbot: QtBot) -> ApplyChainDialog:  # noqa: F811
    """Viability on Plate 2, which has two other Y columns, or on Survival."""
    columns = [Column.new("Dose", ColumnRole.X, [1.0, 2, 3], id="px")]
    columns += [Column.new(n, ColumnRole.Y, [1.0, 2, 4], id=n) for n in ("Alpha", "Beta")]
    project.document.execute(AddTable(Table("Plate 2", columns, id="p2")))
    made = ApplyChainDialog(project.document, "tV")
    qtbot.addWidget(made)
    made.show()
    return made


def test_the_table_with_the_same_names_is_suggested(dialog: ApplyChainDialog) -> None:
    assert dialog.target is not None and dialog.target.name == "Survival"
    assert [m.how for m in dialog.matches] == [How.NAME, How.NAME]
    assert dialog.skeleton.feedback.text() == "1 analysis and 1 graph will be added to “Survival”."
    assert list(outcome(dialog)) == ["Added"]


def test_changing_a_match(dialog: ApplyChainDialog, qtbot: QtBot) -> None:
    dialog.set_target("p2")
    texts = [dialog.list.item(r, 2).text() for r in range(2)]  # type: ignore[union-attr]
    assert texts == ["Same name", "Same role and place: check"]
    assert "Check the match made by place." in dialog.skeleton.feedback.text()
    assert outcome(dialog)["Not used in “Plate 2”"] == [("Beta", "")]
    box = dialog.boxes[1]
    assert [box.itemText(i) for i in range(box.count())] == ["No match", "Alpha", "Beta"]
    box.setFocus()
    qtbot.keyClick(box, Qt.Key.Key_Down)  # by keyboard
    assert dialog.matches[1].target is not None and dialog.matches[1].target.name == "Beta"
    assert dialog.matches[1].how is How.CHOSEN
    assert outcome(dialog)["Not used in “Plate 2”"] == [("Alpha", "")]
    assert "Check" not in dialog.skeleton.feedback.text()
    qtbot.keyClick(box, Qt.Key.Key_Home)
    ok = dialog.skeleton.ok_button
    assert ok is not None and not ok.isEnabled()
    assert dialog.skeleton.feedback.text() == "Nothing can be added with these matches."
    assert outcome(dialog)["Left out"][0] == ("Linear regression", "'Response' has no match.")


def test_a_column_that_was_taken_is_swapped(project: DocumentTab, qtbot: QtBot) -> None:  # noqa: F811
    doc = project.document
    for table_id, columns in (("one", "AB"), ("two", "AB")):
        made = [Column.new(n, ColumnRole.Y, [1.0, 2], id=table_id + n) for n in columns]
        doc.execute(AddTable(Table(table_id, made, id=table_id)))
    dialog = ApplyChainDialog(doc, "one")
    qtbot.addWidget(dialog)
    dialog.set_target("two")
    dialog.choose(0, "twoB")
    assert [m.target.id for m in dialog.matches if m.target] == ["twoB", "twoA"]
    assert [b.currentText() for b in dialog.boxes] == ["B", "A"]
    dialog.choose(0, None)
    dialog.choose(0, "twoA")
    assert [m.target and m.target.id for m in dialog.matches] == ["twoA", None]


def test_the_wheel_does_not_change_a_match(dialog: ApplyChainDialog) -> None:
    dialog.set_target("p2")
    box = dialog.boxes[1]
    at = QPointF(box.rect().center())
    wheel = QWheelEvent(
        at,
        QPointF(box.mapToGlobal(at.toPoint())),
        QPoint(),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(box, wheel)
    assert box.currentText() == "Alpha" and dialog.matches[1].how is How.PLACE
