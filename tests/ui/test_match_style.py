"""Match style and saved styles in the app (step 6.4, docs/DESIGN.md section 13)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from curvis.charts.spec import ChartFamily, Frame, Gridlines, Symbol
from curvis.charts.style import (
    STYLE_FILE_FORMAT,
    RangeMode,
    StyleLocation,
    StylePart,
    extract_style,
)
from curvis.core import AddTable, edit_graph, save_style
from curvis.settings import Settings
from curvis.ui import style_dialogs
from curvis.ui.close_table_dialog import DeleteDialog
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import NOTHING_TO_MATCH, MainWindow
from curvis.ui.match_style_dialog import GRAPH, NOTHING_TICKED, STYLE, MatchStyleDialog
from curvis.ui.style_dialogs import EditStyleDialog, PickStyleDialog, SaveStyleDialog
from curvis.ui.toolbars import GRAPH_BUTTONS
from tests.unit.charts_tables import replicate_table


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    return tab


def settle(qtbot: QtBot, tab: DocumentTab) -> None:
    engine = tab.graph_engine
    assert engine is not None
    qtbot.waitUntil(
        lambda: all(g.id in engine.data and not engine.is_stale(g.id) for g in tab.document.graphs),
        timeout=10_000,
    )


def three_graphs(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> tuple[str, str, str]:
    """An XY graph with a style of its own, a bar graph and a second XY graph."""
    window.registry.action("graph.new.xy").trigger()
    window.registry.action("graph.new.bar").trigger()
    window.registry.action("graph.new.xy").trigger()
    xy, bar, xy2 = tab.document.graphs
    styled = xy.__class__(
        **{
            **xy.__dict__,
            "frame": Frame.BOX,
            "y_axis": xy.y_axis.__class__(**{**xy.y_axis.__dict__, "gridlines": Gridlines.MAJOR}),
            "series": tuple(
                s.__class__(**{**s.__dict__, "symbol": Symbol.DIAMOND}) for s in xy.series
            ),
        }
    )
    tab.document.execute(edit_graph(tab.document, styled))
    tab.document.undo_stack.clear()
    settle(qtbot, tab)
    return xy.id, bar.id, xy2.id


def run_dialogs(monkeypatch: pytest.MonkeyPatch, *steps: Callable[[QDialog], int]) -> list[QDialog]:
    """Answer the dialogs the tab opens, in turn, with ``steps``."""
    seen: list[QDialog] = []
    queue = list(steps)

    def exec_dialog(_tab: DocumentTab, dialog: QDialog) -> int:
        seen.append(dialog)
        return queue.pop(0)(dialog)

    monkeypatch.setattr(DocumentTab, "_exec_dialog", exec_dialog)
    return seen


def test_the_action_is_in_the_toolbar_menu_and_palette(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    ids = [b.action_id for b in GRAPH_BUTTONS]
    assert ids.index("graph.match_style") == ids.index("graph.format") + 1
    action = window.registry.action("graph.match_style")
    assert action.shortcut() == QKeySequence("Ctrl+Shift+L")
    assert any(e.id == "graph.match_style" for e in window.registry.entries())
    window.registry.action("graph.new.xy").trigger()
    window._update_state()
    assert not action.isEnabled()
    assert NOTHING_TO_MATCH in action.toolTip()
    window.registry.action("graph.new.xy").trigger()
    window._update_state()
    assert action.isEnabled()


def test_match_makes_the_ticked_graphs_look_like_the_source_in_one_undo_step(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    xy, bar, xy2 = three_graphs(window, tab, qtbot)
    tab.graph_panel.set_current(xy2)

    def match(dialog: QDialog) -> int:
        assert isinstance(dialog, MatchStyleDialog)
        assert dialog.source() == (GRAPH, xy)  # the first other graph
        assert dialog.ticked() == [xy2]  # the graph shown
        dialog.set_ticked([bar, xy2])
        assert dialog.skeleton.feedback.text() == "2 graphs will change."
        after = dialog.after_spec()  # the graph shown stays the one previewed
        assert after is not None and after.id == xy2
        assert [r[1] for r in rows(dialog)] == ["Control", "Drug"]
        return QDialog.DialogCode.Accepted

    run_dialogs(monkeypatch, match)
    before = list(tab.document.graphs)
    window.registry.action("graph.match_style").trigger()
    doc = tab.document
    assert doc.graph(xy2).frame is Frame.BOX and doc.graph(bar).frame is Frame.BOX
    assert all(s.symbol is Symbol.DIAMOND for s in doc.graph(xy2).series)
    assert all(s.symbol is Symbol.DIAMOND for s in doc.graph(bar).series)
    assert doc.graph(bar).family is ChartFamily.BAR  # the graph type never changes
    assert [g.title for g in doc.graphs] == [g.title for g in before]
    assert doc.change_log.entries[-1].summary == "Match style of 2 graphs to XY graph"
    doc.undo()
    assert doc.graphs == before


def rows(dialog: MatchStyleDialog) -> list[tuple[str, str, str]]:
    view = dialog.series_view
    return [
        tuple(view.topLevelItem(i).text(c) for c in range(3))  # type: ignore[misc]
        for i in range(view.topLevelItemCount())
    ]


def test_nothing_ticked_disables_match_with_a_reason(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    _xy, bar, _ = three_graphs(window, tab, qtbot)
    dialog = tab.match_style_dialog(bar)
    qtbot.addWidget(dialog)
    dialog.set_ticked([])
    ok = dialog.skeleton.ok_button
    assert ok is not None and not ok.isEnabled()
    assert dialog.skeleton.feedback.text() == NOTHING_TICKED
    dialog.all_graphs.click()
    assert dialog.ticked() == [g for g in (bar, tab.document.graphs[2].id)]
    # the source cannot be ticked
    item = dialog._target_items[dialog.source()[1]]  # type: ignore[index]
    assert not item.flags() & Qt.ItemFlag.ItemIsUserCheckable


def test_parts_and_one_range_for_all(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    xy, _bar, xy2 = three_graphs(window, tab, qtbot)
    dialog = tab.match_style_dialog(xy2)
    qtbot.addWidget(dialog)
    for part, box in dialog.part_boxes.items():
        box.setChecked(part is StylePart.FONT)
    dialog.range_buttons[RangeMode.FIT_ALL].setChecked(True)
    assert dialog.plan is not None
    changed = {s.id: s for s in dialog.plan.specs}
    assert set(changed) == {xy, xy2}  # the source gets the shared range too
    assert changed[xy2].frame is Frame.OPEN  # Axes and ticks not ticked
    ranges = {(s.y_axis.minimum, s.y_axis.maximum) for s in changed.values()}
    assert len(ranges) == 1 and None not in ranges.pop()


def test_save_as_style_keeps_it_in_the_project_and_can_be_undone(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    _xy, bar, _ = three_graphs(window, tab, qtbot)

    def name_it(dialog: QDialog) -> int:
        assert isinstance(dialog, SaveStyleDialog)
        assert dialog.name == "XY graph" and dialog.location is StyleLocation.PROJECT
        dialog.name_edit.setText("Lab figures")
        return QDialog.DialogCode.Accepted

    run_dialogs(monkeypatch, name_it)
    dialog = tab.match_style_dialog(bar)
    qtbot.addWidget(dialog)
    dialog.save_as_style()
    (saved,) = tab.document.styles
    assert saved.name == "Lab figures"
    assert dialog.source() == (STYLE, saved.id)
    assert not dialog.range_buttons[RangeMode.SOURCE].isEnabled()
    assert dialog.edit_button.isEnabled() and dialog.delete_button.isEnabled()
    tab.document.undo()
    assert tab.document.styles == []


def test_a_name_used_there_asks_to_replace(qtbot: QtBot) -> None:
    taken = {StyleLocation.PROJECT: ["Lab figures"], StyleLocation.SETTINGS: []}
    dialog = SaveStyleDialog("lab figures", taken)
    qtbot.addWidget(dialog)
    ok = dialog.skeleton.ok_button
    assert ok is not None and ok.text() == "Replace" and dialog.replaces
    dialog.settings.setChecked(True)
    assert ok.text() == "Save" and not dialog.replaces
    dialog.name_edit.setText("  ")
    assert not ok.isEnabled()


def test_styles_in_all_projects_are_kept_in_the_settings(
    window: MainWindow,
    tab: DocumentTab,
    settings: Settings,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _xy, bar, _ = three_graphs(window, tab, qtbot)

    def in_settings(dialog: QDialog) -> int:
        assert isinstance(dialog, SaveStyleDialog)
        dialog.name_edit.setText("Poster")
        dialog.settings.setChecked(True)
        return QDialog.DialogCode.Accepted

    run_dialogs(monkeypatch, in_settings, lambda _d: QDialog.DialogCode.Accepted)
    dialog = tab.match_style_dialog(bar)
    qtbot.addWidget(dialog)
    dialog.save_as_style()
    (saved,) = settings.styles
    assert saved.name == "Poster" and tab.document.styles == []
    assert dialog.rename_to(saved, StyleLocation.SETTINGS, "Poster 2027")
    assert settings.styles[0].name == "Poster 2027"
    # new graphs take it when the Settings say so
    settings.new_graph_style_id = saved.id
    tab.plot(ChartFamily.XY)
    assert tab.document.graphs[-1].frame is Frame.BOX
    dialog.pick_source(STYLE, saved.id)
    dialog.delete_style()  # asks first (answered by the second step)
    assert settings.styles == []


def test_export_then_import_a_style_file(
    window: MainWindow,
    tab: DocumentTab,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    xy, _bar, _ = three_graphs(window, tab, qtbot)
    doc = tab.document
    style = extract_style(doc.graph(xy), {})
    doc.execute(save_style(doc, "Lab figures", style))
    path = tmp_path / "lab.cvstyle"
    monkeypatch.setattr(style_dialogs, "ask_export_path", lambda *_a: path)
    monkeypatch.setattr(style_dialogs, "ask_import_path", lambda *_a: path)
    assert tab.export_style(doc.styles[0])
    data = json.loads(path.read_text("utf-8"))
    assert data["format"] == STYLE_FILE_FORMAT and data["name"] == "Lab figures"

    def keep_in_settings(dialog: QDialog) -> int:
        assert isinstance(dialog, SaveStyleDialog)
        assert dialog.windowTitle() == "Import style" and dialog.name == "Lab figures"
        dialog.settings.setChecked(True)
        return QDialog.DialogCode.Accepted

    run_dialogs(monkeypatch, keep_in_settings)
    window.registry.action("graph.import_style").trigger()
    (imported,) = window.settings.styles
    assert imported.style == style and imported.name == "Lab figures"
    path.write_text("{}", "utf-8")
    run_dialogs(monkeypatch)
    assert tab.import_style() is None  # not a style file: said in the status bar


def test_edit_style_changes_the_style_not_the_graphs(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    xy, bar, _ = three_graphs(window, tab, qtbot)
    doc = tab.document
    doc.execute(save_style(doc, "Lab figures", extract_style(doc.graph(xy), {})))
    doc.execute(save_style(doc, "Poster", extract_style(doc.graph(bar), {})))
    graphs = list(doc.graphs)

    def pick(dialog: QDialog) -> int:
        assert isinstance(dialog, PickStyleDialog)
        dialog.list.setCurrentRow(0)
        return QDialog.DialogCode.Accepted

    def edit(dialog: QDialog) -> int:
        assert isinstance(dialog, EditStyleDialog)
        assert dialog.windowTitle() == "Edit style · Lab figures"
        assert not dialog.name_edit.isVisibleTo(dialog)
        dialog.text_size.setValue(14.0)
        dialog.add_slot()
        assert dialog.series_list.item(dialog.series_list.count() - 1).text() == (
            "Further series continue the pattern"
        )
        return QDialog.DialogCode.Accepted

    run_dialogs(monkeypatch, pick, edit)
    window.registry.action("graph.edit_style").trigger()
    edited = doc.styles[0].style
    assert edited.text_size == 14.0 and len(edited.series) == 3
    assert doc.graphs == graphs
    assert doc.change_log.entries[-1].summary == "Edit style 'Lab figures'"
    doc.undo()
    assert doc.styles[0].style.text_size != 14.0


def test_edit_style_draws_a_sample_graph_without_graphs(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.registry.action("graph.new.bar").trigger()
    doc = tab.document
    doc.execute(save_style(doc, "Bars", extract_style(doc.graphs[0], {})))
    doc.graphs.clear()

    def look(dialog: QDialog) -> int:
        assert isinstance(dialog, EditStyleDialog)
        assert not dialog.preview_with.isEnabled()
        assert dialog.preview_with.currentText() == "A sample graph"
        assert dialog.spec.family is ChartFamily.BAR
        return QDialog.DialogCode.Rejected

    run_dialogs(monkeypatch, look)
    assert not tab.edit_style()


def test_deleting_a_project_style_asks_and_can_be_undone(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    xy, bar, _ = three_graphs(window, tab, qtbot)
    doc = tab.document
    doc.execute(save_style(doc, "Lab figures", extract_style(doc.graph(xy), {})))
    seen = run_dialogs(monkeypatch, lambda _d: QDialog.DialogCode.Rejected)
    dialog = tab.match_style_dialog(bar)
    qtbot.addWidget(dialog)
    dialog.pick_source(STYLE, doc.styles[0].id)
    dialog.delete_style()
    assert isinstance(seen[0], DeleteDialog) and len(doc.styles) == 1
    run_dialogs(monkeypatch, lambda _d: QDialog.DialogCode.Accepted)
    dialog.delete_style()
    assert doc.styles == []
    assert dialog.source() is not None and dialog.source()[0] == GRAPH  # type: ignore[index]
    doc.undo()
    assert [s.name for s in doc.styles] == ["Lab figures"]
