"""A figure of a Word or PowerPoint document in a tab: Save goes to the document. The
document is a stand-in here; test_word_figures.py has the real thing, on Windows."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from curvis import ole
from curvis.charts.spec import ChartFamily
from curvis.core import AddTable, SetCellValue, remove_graph
from curvis.ole.figure import Figure, read_project
from curvis.ui import graph_clipboard
from curvis.ui.document_tab import DocumentTab
from curvis.ui.embedded import COPIED, project_of_graph
from curvis.ui.main_window import MainWindow, SaveChoice
from tests.ui.conftest import Prompts
from tests.ui.test_graph_panel import settle
from tests.unit.charts_tables import column_table, replicate_table


class Document:
    """A document with one figure."""

    title = "Figure in Report.docx"

    def __init__(self) -> None:
        self.figures: list[Figure] = []
        self.is_closed = False
        self.error = ""

    def update(self, figure: Figure) -> None:
        if self.error:
            raise OSError(self.error)
        self.figures.append(figure)

    def closed(self) -> None:
        self.is_closed = True


@pytest.fixture
def source(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    tab.document.execute(AddTable(column_table(), 1))
    tab.select_table(tab.document.tables[0].id)
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    return tab


@pytest.fixture
def report() -> Document:
    return Document()


@pytest.fixture
def tab(window: MainWindow, source: DocumentTab, report: Document, qtbot: QtBot) -> DocumentTab:
    project = read_project(project_of_graph(source, source.document.graphs[0].id))
    tab = window.open_figure(project, report)
    settle(qtbot, tab)
    return tab


def _edit(tab: DocumentTab, value: float) -> None:
    table = tab.document.tables[0]
    tab.document.execute(SetCellValue(table.id, table.columns[1].id, 0, value))


def test_the_figure_opens_at_its_graph(window: MainWindow, tab: DocumentTab) -> None:
    assert window.current_tab is tab
    assert tab.showing_graph and tab.current_graph_id == tab.document.graphs[0].id
    assert window.tabs.tabText(window.tabs.currentIndex()) == "Figure in Report.docx"
    assert len(tab.document.tables) == 1 and not tab.is_modified


def test_save_puts_the_data_and_the_picture_in_the_document(
    window: MainWindow, tab: DocumentTab, report: Document, prompts: Prompts
) -> None:
    assert window.save_current()
    _edit(tab, 55)
    assert tab.is_modified
    assert window.save_current()  # right after the edit: the picture is of the new value
    before, after = report.figures
    assert read_project(after.project).tables[0].columns[1].values[0] == 55
    assert before.png != after.png and after.bitmap.width == before.bitmap.width
    assert not tab.is_modified and tab.path is None
    assert prompts.errors == [] and prompts.save_paths == []


def test_a_failed_update_says_so_and_stays_unsaved(
    window: MainWindow, tab: DocumentTab, report: Document, prompts: Prompts
) -> None:
    _edit(tab, 55)
    report.error = "the document is read-only"
    assert not window.save_current()
    assert tab.is_modified and "read-only" in prompts.errors[0][1]


def test_without_its_graph_there_is_no_picture(
    window: MainWindow, tab: DocumentTab, report: Document, prompts: Prompts
) -> None:
    tab.document.execute(remove_graph(tab.document, tab.embedded_graph_id))
    assert not window.save_current()
    assert report.figures == [] and "deleted" in prompts.errors[0][1]


def test_closing_asks_and_tells_the_document(
    window: MainWindow, tab: DocumentTab, report: Document, prompts: Prompts
) -> None:
    _edit(tab, 55)
    prompts.save_choices = [SaveChoice.CANCEL, SaveChoice.SAVE]
    assert not window.close_current() and not report.is_closed
    assert window.close_current() and report.is_closed
    assert len(report.figures) == 1 and prompts.asked_save[0] == "Figure in Report.docx"


def test_save_as_makes_a_copy(
    window: MainWindow, tab: DocumentTab, report: Document, prompts: Prompts, tmp_path: Path
) -> None:
    _edit(tab, 55)
    prompts.save_paths = [tmp_path / "copy.cvp"]
    assert window.save_current_as()
    assert (tmp_path / "copy.cvp").is_file()
    assert tab.path is None and tab.is_modified and report.figures == []
    assert window.save_current() and len(report.figures) == 1


def test_copy_for_word(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    monkeypatch.setattr(ole, "AVAILABLE", True)  # before the window makes its menus
    window: MainWindow = request.getfixturevalue("window")
    source: DocumentTab = request.getfixturevalue("source")
    copied: list[bytes] = []
    plain: list[object] = []
    messages: list[str] = []
    monkeypatch.setattr(graph_clipboard, "set_figure", lambda p, _g: copied.append(p))
    monkeypatch.setattr(graph_clipboard, "set_clipboard", plain.append)
    source.message.connect(messages.append)
    window.registry.action("graph.copy_for_word").trigger()
    qtbot.waitUntil(lambda: COPIED in messages, timeout=30_000)
    assert len(read_project(copied[0]).tables) == 1 and plain == []
    window.registry.action("graph.copy").trigger()  # as before
    qtbot.waitUntil(lambda: "Copied the graph." in messages, timeout=30_000)
    assert len(copied) == 1 and len(plain) == 1
