"""Graphs from other projects on layouts (SPEC.md, Layouts; docs/DESIGN.md section 14): the
Add from project dialog, the side panel, updating and deleting copies."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from curvis.compute.linked_updates import State
from curvis.core import SetCellValue, edit_graph, remove_graph
from curvis.io.project import load, save
from curvis.ui.add_from_project_dialog import (
    COPIED,
    NO_GRAPHS,
    OWN_PROJECT,
    PICK_GRAPHS,
    PICK_PROJECT,
    AddFromProjectDialog,
    OtherProject,
)
from curvis.ui.close_table_dialog import DeleteDialog
from curvis.ui.dialogs import Severity
from curvis.ui.document_tab import DocumentTab
from curvis.ui.layout_panel import ID_ROLE
from curvis.ui.linked_actions import UP_TO_DATE
from curvis.ui.main_window import COPIED_GRAPH, NOTHING_LINKED, MainWindow
from tests.ui.test_layout_page import drawn, figure, four_tables, page_of, tab

__all__ = ("figure", "tab")  # fixtures


@pytest.fixture
def other(tmp_path: Path) -> Path:
    path = tmp_path / "Kinetics.cvp"
    save(four_tables(), path)
    return path


@pytest.fixture
def page(tab: DocumentTab) -> DocumentTab:
    """The project with an empty layout, nothing to undo."""
    tab.new_layout()
    tab.document.undo_stack.clear()
    return tab


def ready(qtbot: QtBot, dialog: AddFromProjectDialog) -> None:
    qtbot.waitUntil(lambda: dialog.source is not None and dialog.source.is_ready, timeout=10_000)


def pick(
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
    tab: DocumentTab,
    path: Path,
    graphs: list[str],
    seen: Callable[[AddFromProjectDialog], None] = lambda _dialog: None,
) -> bool:
    """Add ``graphs`` of the project at ``path`` with the dialog."""

    def answer(dialog: QDialog) -> int:
        assert isinstance(dialog, AddFromProjectDialog)
        monkeypatch.setattr(dialog, "_ask_path", lambda: path)
        dialog.browse()
        ready(qtbot, dialog)
        dialog.set_ticked(graphs)
        seen(dialog)
        assert dialog.skeleton.ok_button is not None
        if dialog.skeleton.ok_button.isEnabled():
            dialog.accept()
        else:
            dialog.reject()
        return dialog.result()

    monkeypatch.setattr(tab, "_exec_dialog", answer)
    return tab.add_from_project()


def change(path: Path, value: float = 40.0, table: str = "T0") -> None:
    """Change a value in the project at ``path`` and save it."""
    document = load(path)
    document.execute(SetCellValue(table, f"{table}y", 3, value))
    save(document, path)
    stat = path.stat()  # a new time, also where the clock is coarse
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))


def checked(qtbot: QtBot, tab: DocumentTab) -> None:
    tab.check_linked()
    updates = tab._updates
    assert updates is not None
    qtbot.waitUntil(lambda: not updates.is_checking, timeout=10_000)


def said(tab: DocumentTab) -> list[str]:
    messages: list[str] = []
    tab.message.connect(messages.append)
    return messages


def titles(tab: DocumentTab) -> list[str]:
    """The headings of the side panel's list."""
    tree = page_of(tab).panel.list
    items = [tree.item(i) for i in range(tree.count())]
    return [i.text() for i in items if i.data(ID_ROLE) is None]


def copy_id(tab: DocumentTab) -> str:
    [graph] = [g for g in tab.document.graphs if tab.document.linked_of(g.table_id)]
    return graph.id


def test_graphs_are_copied_and_put_on_the_page(
    page: DocumentTab, other: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    before, messages = other.read_bytes(), said(page)
    tables = [t.name for t in page.document.tables]
    assert pick(qtbot, monkeypatch, page, other, ["g0", "g2"])
    drawn(qtbot, page, 2)
    assert messages == ["Added 2 graphs from “Kinetics”."]
    assert len(page_of(page).view.selection) == 2
    assert titles(page)[-1] == "From Kinetics"
    assert [t.name for t in page.document.tables] == tables  # no tab for a copied table
    assert len(page.tab_ids()) == len(tables) + 1
    page.document.undo()  # one step
    assert not page.document.linked and len(page.document.graphs) == 4
    assert "From Kinetics" not in titles(page)
    page.document.redo()
    drawn(qtbot, page, 2)
    assert other.read_bytes() == before


def test_the_dialog_says_what_to_do(
    page: DocumentTab, other: Path, tmp_path: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad, empty = tmp_path / "Bad.cvp", tmp_path / "Empty.cvp"
    bad.write_bytes(b"no project")
    document = four_tables()
    for i in range(4):
        document.execute(remove_graph(document, f"g{i}"))
    save(document, empty)

    def answer(dialog: QDialog) -> int:
        assert isinstance(dialog, AddFromProjectDialog)
        feedback = dialog.skeleton.feedback
        assert feedback.text() == PICK_PROJECT
        paths = iter((bad, empty, other))
        monkeypatch.setattr(dialog, "_ask_path", lambda: next(paths))
        dialog.browse()
        qtbot.waitUntil(lambda: feedback.severity is Severity.ERROR, timeout=10_000)
        dialog.browse()
        qtbot.waitUntil(lambda: feedback.text() == NO_GRAPHS, timeout=10_000)
        dialog.browse()
        ready(qtbot, dialog)
        assert feedback.text() == PICK_GRAPHS
        dialog.set_ticked(["g1"])
        assert feedback.text() == (
            "1 graph is copied with its data and results. “Kinetics” is not changed."
        )
        dialog.reject()
        return 0

    monkeypatch.setattr(page, "_exec_dialog", answer)
    assert not page.add_from_project()
    assert not page.document.linked


def test_the_project_itself_cannot_be_picked(page: DocumentTab, other: Path, qtbot: QtBot) -> None:
    dialog = AddFromProjectDialog(
        page.document, [OtherProject(other)], page._open_source, own_path=other
    )
    qtbot.addWidget(dialog)
    assert dialog.skeleton.feedback.text() == OWN_PROJECT
    assert dialog.source is None


def test_open_and_recent_projects_can_be_picked(
    window: MainWindow, other: Path, tmp_path: Path, qtbot: QtBot
) -> None:
    second, gone = tmp_path / "Second.cvp", tmp_path / "Gone.cvp"
    shutil.copy(other, second)
    shutil.copy(other, gone)
    for path in (gone, second, other):
        window.settings.add_recent_project(path)
    gone.unlink()
    opened = window._add_tab(load(second), second)
    opened.document.execute(SetCellValue("T0", "T0y", 0, 5.0))
    found = window._other_projects()
    assert [(p.path, p.modified) for p in found] == [(second, True), (other, False)]


def test_a_graph_is_copied_once_and_a_changed_project_is_updated_too(
    page: DocumentTab, other: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    change(other)
    texts: list[str] = []

    def seen(dialog: AddFromProjectDialog) -> None:
        assert dialog._items["g0"].text(1) == COPIED
        assert dialog.ticked == ["g1"]
        texts.append(dialog.skeleton.feedback.text())

    assert pick(qtbot, monkeypatch, page, other, ["g0", "g1"], seen)
    assert texts == ["“Kinetics” has changed. The graphs copied before are updated, too."]
    [project] = page.document.linked
    assert len(project.tables) == 2
    assert project.tables[0].columns[1].values[3] == 40.0


def test_a_change_is_offered_and_brought_only_when_asked(
    page: DocumentTab, other: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    graph_id = copy_id(page)
    page.document.execute(
        edit_graph(page.document, replace(page.document.graph(graph_id), title="Mine"))
    )
    panel = page_of(page).panel
    checked(qtbot, page)
    assert panel.updates.isHidden()

    change(other)
    checked(qtbot, page)
    assert not panel.updates.isHidden()
    assert panel.updates_text.text() == "“Kinetics” has changed."
    assert page.document.linked[0].tables[0].columns[1].values[3] == 8.0

    messages = said(page)
    panel.update_button.click()
    qtbot.waitUntil(lambda: bool(messages), timeout=10_000)
    assert messages == ["Updated the graphs from “Kinetics”."]
    assert page.document.linked[0].tables[0].columns[1].values[3] == 40.0
    assert page.document.graph(graph_id).title == "Mine"
    assert panel.updates.isHidden()

    page.document.undo()
    checked(qtbot, page)
    assert not panel.updates.isHidden()  # offered again
    page.document.redo()
    checked(qtbot, page)
    assert panel.updates.isHidden()


def test_a_save_that_changes_nothing_copied_is_no_update(
    page: DocumentTab, other: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    change(other, table="T3")
    checked(qtbot, page)
    assert page_of(page).panel.updates.isHidden()
    messages = said(page)
    assert page.update_linked()
    qtbot.waitUntil(lambda: bool(messages), timeout=10_000)
    assert messages == [UP_TO_DATE]


def test_coming_back_to_the_window_looks_for_changes(
    window: MainWindow,
    page: DocumentTab,
    other: Path,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    change(other)
    monkeypatch.setattr(window, "isActiveWindow", lambda: True)
    window.changeEvent(QEvent(QEvent.Type.ActivationChange))
    panel = page_of(page).panel
    qtbot.waitUntil(lambda: not panel.updates.isHidden(), timeout=10_000)


def test_a_moved_original_is_no_problem_and_can_be_picked(
    page: DocumentTab, other: Path, tmp_path: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    graph_id = copy_id(page)
    folder = tmp_path / "moved"
    folder.mkdir()
    moved = folder / "Kinetics 2.cvp"
    other.rename(moved)
    change(moved)
    checked(qtbot, page)
    updates = page._updates
    assert updates is not None
    assert updates.state(page.document.linked[0].id) is State.MISSING
    assert page_of(page).panel.updates.isHidden()  # no nagging
    messages = said(page)
    page.update_linked()
    assert messages == ["“Kinetics” was not found. Right-click a graph from it to pick the file."]
    wrong = folder / "Wrong.cvp"
    document = four_tables()
    document.execute(remove_graph(document, "g0"))
    save(document, wrong)
    monkeypatch.setattr(page, "_ask_original", lambda _project: wrong)
    assert page.pick_original(graph_id)
    text = "The graphs from “Kinetics” are not in “Wrong”."
    qtbot.waitUntil(lambda: messages[-1] == text, timeout=10_000)
    monkeypatch.setattr(page, "_ask_original", lambda _project: moved)
    assert page.pick_original(graph_id)
    text = "Updated the graphs from “Kinetics 2”."
    qtbot.waitUntil(lambda: messages[-1] == text, timeout=10_000)
    [project] = page.document.linked
    assert project.path == str(moved) and project.tables[0].columns[1].values[3] == 40.0


def test_an_original_beside_the_project_is_found(
    page: DocumentTab, other: Path, tmp_path: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    folder = tmp_path / "sent"
    folder.mkdir()
    page.path = folder / "Figure.cvp"
    change(other)
    other.rename(folder / other.name)
    checked(qtbot, page)
    assert not page_of(page).panel.updates.isHidden()


def test_a_graph_gone_from_the_original_stays(
    page: DocumentTab, other: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0", "g1"])
    document = load(other)
    document.execute(remove_graph(document, "g1"))
    save(document, other)
    change(other)
    messages = said(page)
    page.update_linked()
    qtbot.waitUntil(lambda: bool(messages), timeout=10_000)
    assert messages[0].startswith("Updated the graphs from “Kinetics”. ")
    assert "is no longer in “Kinetics” and stays as it was." in messages[0]
    assert len(page.document.graphs) == 6


def test_a_copy_is_deleted_after_a_warning(
    page: DocumentTab, other: Path, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    graph_id = copy_id(page)
    texts: list[str] = []

    def confirm(dialog: QDialog) -> bool:
        assert isinstance(dialog, DeleteDialog)
        texts.append(dialog.lead.text())
        return True

    monkeypatch.setattr(page, "_confirm", confirm)
    panel = page_of(page).panel
    tree = panel.list
    tree.setCurrentRow(tree.count() - 1)
    assert tree.current_graph_id == graph_id
    menu = panel.list.context_menu()
    assert menu is not None
    assert [a.text() for a in menu.actions()] == [
        "&Add to page",
        "&Pick original file…",
        "&Delete graph…",
    ]
    qtbot.keyClick(panel.list, Qt.Key.Key_Delete)
    assert texts[0].endswith("“Kinetics” is not changed.")
    assert not page.document.linked and not page.document.layouts[0].panels
    page.document.undo()
    assert page.document.linked and len(page.document.layouts[0].panels) == 1


def test_the_actions_say_why_they_are_off(
    window: MainWindow,
    page: DocumentTab,
    other: Path,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = window.registry.action
    assert action("layout.add_from_project").isEnabled()
    assert not action("layout.update_linked").isEnabled()
    assert action("layout.update_linked").toolTip() == NOTHING_LINKED
    pick(qtbot, monkeypatch, page, other, ["g0"])
    assert action("layout.update_linked").isEnabled()
    assert action("graph.format").isEnabled()
    assert not action("layout.go_to_graph").isEnabled()
    assert action("layout.go_to_graph").toolTip() == COPIED_GRAPH


def test_copies_are_saved_with_the_project(
    window: MainWindow,
    page: DocumentTab,
    other: Path,
    tmp_path: Path,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pick(qtbot, monkeypatch, page, other, ["g0"])
    path = tmp_path / "Figure.cvp"
    save(page.document, path)
    other.unlink()
    again = window._add_tab(load(path), path)
    again.select_layout(again.document.layouts[0].id)
    drawn(qtbot, again, 1)
    assert titles(again)[-1] == "From Kinetics"
