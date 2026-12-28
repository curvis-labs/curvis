"""*File > Export data…*: the dialog, where the files go, and what the status bar says."""

from __future__ import annotations

import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis, get
from curvis.core import add_analysis
from curvis.io.excel import read_excel
from curvis.io.importers import CsvOptions, read_csv
from curvis.settings import Settings
from curvis.ui import data_export
from curvis.ui.document_tab import DocumentTab
from curvis.ui.export_data_dialog import (
    NOTHING_TICKED,
    WAITING,
    DataExportChoice,
    DataFormat,
    ExportDataDialog,
)
from curvis.ui.main_window import MainWindow
from tests.ui.helpers import add_table

CSV = DataExportChoice(DataFormat.CSV)


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    """A project with one table of 2 × 2 numbers."""
    tab = window.new_document()
    assert tab.table_view is not None
    tab.table_view.model().write_block(0, 0, [["1.5", "2"], ["3", "4.25"]])
    window.scheduler.wait_idle()
    return tab


@pytest.fixture
def messages(tab: DocumentTab) -> list[str]:
    found: list[str] = []
    tab.message.connect(found.append)
    return found


def choose(monkeypatch: pytest.MonkeyPatch, tab: DocumentTab, choice: DataExportChoice) -> None:
    """Answer the dialog with ``choice``."""

    def exec_dialog(dialog: QDialog) -> int:
        monkeypatch.setattr(ExportDataDialog, "choice", choice)
        return 1

    monkeypatch.setattr(tab, "_exec_dialog", exec_dialog)


def save_as(monkeypatch: pytest.MonkeyPatch, path: Path | None) -> list[str]:
    """Answer the save dialog with ``path``; the names it suggested."""
    asked: list[str] = []

    def ask(_parent: object, _title: str, start: str, _filter: str) -> tuple[str, str]:
        asked.append(Path(start).name)
        return (str(path) if path else ""), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(ask))
    return asked


def folder(monkeypatch: pytest.MonkeyPatch, path: Path | None) -> None:
    answer = str(path) if path else ""
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *_a: answer))


def replacing(monkeypatch: pytest.MonkeyPatch, yes: bool) -> list[str]:
    """Answer the question about replacing files; the questions asked."""
    asked: list[str] = []
    buttons = QMessageBox.StandardButton

    def question(_parent: object, _title: str, text: str, *_buttons: object) -> object:
        asked.append(text)
        return buttons.Yes if yes else buttons.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    return asked


# --- the dialog ----------------------------------------------------------------------------


def dialog_for(qtbot: QtBot, choice: DataExportChoice | None = None, **kw: object):  # type: ignore[no-untyped-def]
    dialog = ExportDataDialog(choice or DataExportChoice(), shown_table="Data 1", **kw)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def test_ok_exports_everything_to_excel(qtbot: QtBot) -> None:
    dialog = dialog_for(qtbot, n_analyses=1, n_graphs=1)
    assert dialog.choice == DataExportChoice(DataFormat.EXCEL, True, True, True)
    assert dialog.skeleton.ok_button.isEnabled()
    with qtbot.waitSignal(dialog.accepted):
        qtbot.keyClick(dialog, Qt.Key.Key_Return)


def test_a_part_without_anything_is_off_and_keeps_its_choice(qtbot: QtBot) -> None:
    dialog = dialog_for(qtbot, n_analyses=1)
    assert not dialog.graphs.isEnabled() and not dialog.graphs.isChecked()
    assert dialog.choice.graphs  # ticked again once the project has a graph


def test_something_must_be_ticked(qtbot: QtBot) -> None:
    dialog = dialog_for(qtbot)
    dialog.tables.setChecked(False)
    assert not dialog.skeleton.ok_button.isEnabled()
    assert dialog.skeleton.feedback.text() == NOTHING_TICKED
    dialog.format_combo.setCurrentIndex(1)  # CSV has no check boxes
    assert dialog.skeleton.ok_button.isEnabled()


def test_export_waits_for_the_calculations(qtbot: QtBot) -> None:
    busy = True
    dialog = dialog_for(qtbot, busy=lambda: busy)
    assert dialog.skeleton.feedback.text() == WAITING and not dialog.skeleton.ok_button.isEnabled()
    busy = False
    dialog.refresh()
    assert dialog.skeleton.ok_button.isEnabled()


def test_a_table_too_large_for_a_sheet(qtbot: QtBot) -> None:
    dialog = dialog_for(qtbot, n_graphs=1, sheet_problem="Too large.")
    assert dialog.skeleton.feedback.text() == "Too large."
    dialog.tables.setChecked(False)
    assert dialog.skeleton.ok_button.isEnabled()
    dialog.tables.setChecked(True)
    dialog.format_combo.setCurrentIndex(1)
    assert dialog.skeleton.ok_button.isEnabled()


def test_the_csv_options(qtbot: QtBot) -> None:
    dialog = dialog_for(qtbot, replace(CSV, decimal_comma=True), n_tables=2)
    dialog.which.setCurrentIndex(1)
    assert dialog.choice == replace(CSV, all_tables=False, decimal_comma=True)
    assert not dialog_for(qtbot, CSV, n_tables=1).which.isEnabled()


# --- from the menu to the file -------------------------------------------------------------


def test_the_action_needs_a_project(window: MainWindow) -> None:
    action = window.registry.action("file.export_data")
    assert not action.isEnabled()
    window.new_document()
    assert action.isEnabled()


def test_the_dialog_starts_on_the_decimal_mark_of_the_settings(
    tab: DocumentTab, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[DataExportChoice] = []

    def cancel(dialog: QDialog) -> int:
        assert isinstance(dialog, ExportDataDialog)
        seen.append(dialog.choice)
        return 0

    monkeypatch.setattr(tab, "_exec_dialog", cancel)
    for comma in (False, True):
        settings.import_decimal_comma = comma
        assert not tab.export_data()
    assert [c.decimal_comma for c in seen] == [False, True]


def test_the_dialog_is_ready_once_the_calculations_are(
    window: MainWindow, qtbot: QtBot, tab: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    kind = get("descriptive_statistics")
    table = tab.document.tables[0]
    analysis = Analysis(kind.id, table.id, kind.default_inputs(table), kind.default_params())
    tab.document.execute(add_analysis(tab.document, analysis))

    def exec_dialog(dialog: QDialog) -> int:
        assert isinstance(dialog, ExportDataDialog)
        assert dialog.skeleton.feedback.text() == WAITING
        qtbot.waitUntil(dialog.skeleton.ok_button.isEnabled, timeout=30_000)
        return 0

    monkeypatch.setattr(tab, "_exec_dialog", exec_dialog)
    assert not tab.export_data()


def test_export_to_excel(
    window: MainWindow,
    qtbot: QtBot,
    tab: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily
    from curvis.core import add_graph

    document = tab.document
    table = document.tables[0]
    kind = get("descriptive_statistics")
    document.execute(add_graph(document, default_spec(table, ChartFamily.BAR)))
    inputs = kind.default_inputs(table)
    document.execute(
        add_analysis(document, Analysis(kind.id, table.id, inputs, kind.default_params()))
    )
    engine = tab.engine
    assert engine is not None
    qtbot.waitUntil(lambda: not engine.busy, timeout=30_000)
    choose(monkeypatch, tab, DataExportChoice())
    out = tmp_path / "out"
    out.mkdir()
    asked = save_as(monkeypatch, out / "My data")
    steps = document.undo_stack.undo_text
    window.registry.action("file.export_data").trigger()
    qtbot.waitUntil(lambda: "Exported My data.xlsx." in messages, timeout=60_000)
    assert asked == [f"{tab.title}.xlsx"]
    assert document.undo_stack.undo_text == steps  # the project did not change
    assert [p.name for p in out.iterdir()] == ["My data.xlsx"]
    with zipfile.ZipFile(out / "My data.xlsx") as book:
        names = book.namelist()
    assert sum(n.startswith("xl/worksheets/sheet") for n in names) == 3
    assert sum(n.startswith("xl/media/") for n in names) == 1
    data = read_excel(out / "My data.xlsx")
    assert data.columns[0].values.tolist() == [1.5, 3.0]


def test_one_csv_table_asks_for_a_file(
    qtbot: QtBot,
    tab: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    choose(monkeypatch, tab, replace(CSV, decimal_comma=True))
    asked = save_as(monkeypatch, tmp_path / "t.csv")
    assert tab.export_data()
    qtbot.waitUntil(lambda: "Exported t.csv." in messages, timeout=30_000)
    assert asked == [f"{tab.document.tables[0].name}.csv"]
    text = (tmp_path / "t.csv").read_text(encoding="utf-8-sig")
    assert "1,5;2" in text.splitlines()[1]


def test_several_csv_tables_ask_for_a_folder(
    qtbot: QtBot,
    tab: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    add = add_table(tab, "Second")
    assert add is not None
    out = tmp_path / "out"
    out.mkdir()
    choose(monkeypatch, tab, CSV)
    folder(monkeypatch, out)
    assert tab.export_data()
    qtbot.waitUntil(lambda: "Exported 2 tables to out." in messages, timeout=30_000)
    names = sorted(p.name for p in out.iterdir())
    assert names == sorted(f"{t.name}.csv" for t in tab.document.tables)
    first = read_csv(out / f"{tab.document.tables[0].name}.csv", CsvOptions())
    assert first.columns[0].values.tolist() == [1.5, 3.0]

    (out / "Second.csv").write_text("mine")
    asked = replacing(monkeypatch, yes=False)
    assert not tab.export_data()  # No: nothing is replaced
    assert len(asked) == 1 and "2 files" in asked[0] and "Second.csv" in asked[0]
    assert (out / "Second.csv").read_text() == "mine"


def test_a_file_whose_ending_was_left_out_is_not_replaced_unasked(
    tab: DocumentTab, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "t.xlsx").write_text("mine")
    choose(monkeypatch, tab, DataExportChoice())
    save_as(monkeypatch, tmp_path / "t")
    asked = replacing(monkeypatch, yes=False)
    assert not tab.export_data()
    assert len(asked) == 1 and (tmp_path / "t.xlsx").read_text() == "mine"


def test_only_the_table_shown(
    qtbot: QtBot,
    tab: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    add_table(tab, "Second")
    choose(monkeypatch, tab, replace(CSV, all_tables=False))
    asked = save_as(monkeypatch, tmp_path / "t.csv")
    assert tab.export_data()
    qtbot.waitUntil(lambda: "Exported t.csv." in messages, timeout=30_000)
    shown = tab.current_table
    assert shown is not None and asked == [f"{shown.name}.csv"]


@pytest.mark.parametrize("choice", [DataExportChoice(), CSV])
def test_cancelling_the_file_dialog_exports_nothing(
    tab: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    choice: DataExportChoice,
) -> None:
    choose(monkeypatch, tab, choice)
    save_as(monkeypatch, None)
    assert not tab.export_data()
    assert not messages and not tab._data_exports


def test_a_file_that_cannot_be_written(
    qtbot: QtBot,
    tab: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    choose(monkeypatch, tab, DataExportChoice())
    save_as(monkeypatch, tmp_path / "gone" / "t.xlsx")
    assert tab.export_data()
    qtbot.waitUntil(lambda: len(messages) == 2, timeout=30_000)
    assert messages[1].startswith("Could not export t.xlsx: ")
    assert "xlsx-" not in messages[1]
    tab._data_export_failed("t.xlsx", "[Errno 13]", "PermissionError")  # open in Excel
    assert messages[2] == f"Could not export t.xlsx: {data_export.MAY_BE_OPEN}"
