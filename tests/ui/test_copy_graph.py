"""Copy graph: what the clipboard holds, and the action."""

import json
import subprocess
import sys

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QContextMenuEvent, QGuiApplication, QImage
from PySide6.QtWidgets import QApplication, QMenu
from pytestqt.qtbot import QtBot

from curvis import ole
from curvis.charts.render_mpl.export import CopiedGraph, copy_graph
from curvis.charts.spec import ChartFamily
from curvis.core import AddTable
from curvis.ui import graph_clipboard
from curvis.ui.document_tab import DocumentTab
from curvis.ui.graph_clipboard import SVG_TYPE, mime_data, set_pasteboard
from curvis.ui.main_window import MainWindow
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.unit.charts_tables import replicate_table


@pytest.fixture
def tab(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    plot(tab, ChartFamily.XY)
    settle(qtbot, tab)
    return tab


def _copied(tab: DocumentTab) -> CopiedGraph:
    spec = tab.document.graphs[0]
    return copy_graph(spec, tab._graph_data(spec), "svg")


def _check_image(image: QImage) -> None:
    assert (image.width(), image.height()) == (1062, 708)  # 9 × 6 cm at 300 dpi
    assert image.dotsPerMeterX() == pytest.approx(300 / 0.0254, abs=1)
    assert not image.hasAlphaChannel()
    assert image.pixelColor(0, 0).name() == "#ffffff"


def test_the_clipboard_holds_an_image_and_a_drawing(tab: DocumentTab) -> None:
    mime = mime_data(_copied(tab))
    assert mime.hasImage()
    _check_image(mime.imageData())
    svg = bytes(mime.data(SVG_TYPE).data())
    assert svg.startswith(b"<?xml") and b"</svg>" in svg
    assert not mime.hasText()  # a text editor pastes nothing rather than the SVG's code


def test_copy_graph_copies_the_graph_shown(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied: list[CopiedGraph] = []
    messages: list[str] = []
    monkeypatch.setattr(graph_clipboard, "set_clipboard", copied.append)
    tab.message.connect(messages.append)
    undo = tab.document.undo_stack.undo_text
    window.registry.action("graph.copy").trigger()
    qtbot.waitUntil(lambda: "Copied the graph." in messages, timeout=30_000)
    assert messages[0] == "Copying the graph…"
    assert len(copied) == 1 and copied[0].png.startswith(b"\x89PNG")
    assert copied[0].vector_format == ("pdf" if sys.platform == "darwin" else "svg")
    assert tab.document.undo_stack.undo_text == undo  # nothing in the project changed


def test_a_failed_copy_says_why(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_graph: CopiedGraph) -> None:
        raise OSError("the clipboard did not take it")

    messages: list[str] = []
    monkeypatch.setattr(graph_clipboard, "set_clipboard", refuse)
    tab.message.connect(messages.append)
    window.registry.action("graph.copy").trigger()
    expected = "Could not copy the graph: the clipboard did not take it"
    qtbot.waitUntil(lambda: expected in messages, timeout=30_000)


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows clipboard")
def test_windows_programs_see_the_bitmap_and_the_svg(tab: DocumentTab) -> None:
    import ctypes

    if QGuiApplication.platformName() != "windows":
        pytest.skip("needs Qt's windows platform")
    graph_clipboard.set_clipboard(_copied(tab))
    user32 = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]
    svg = user32.RegisterClipboardFormatW("image/svg+xml")
    cf_dib = 8
    assert user32.IsClipboardFormatAvailable(svg)
    assert user32.IsClipboardFormatAvailable(cf_dib)


@pytest.mark.skipif(sys.platform != "darwin", reason="the macOS pasteboard")
def test_macos_programs_see_the_pdf_and_the_png(tab: DocumentTab) -> None:
    spec = tab.document.graphs[0]
    graph = copy_graph(spec, tab._graph_data(spec), "pdf")
    # A pasteboard of its own, so the test leaves the clipboard alone.
    set_pasteboard({"com.adobe.pdf": graph.vector, "public.png": graph.png}, "org.curvis.test")
    script = """
        ObjC.import("AppKit");
        const board = $.NSPasteboard.pasteboardWithName("org.curvis.test");
        const types = ObjC.deepUnwrap(board.types);
        const size = (t) => Number(board.dataForType(t).length);
        JSON.stringify([types, size("com.adobe.pdf"), size("public.png")]);
    """
    run = subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", script], capture_output=True, text=True, check=True
    )
    types, pdf, png = json.loads(run.stdout)
    assert types.index("com.adobe.pdf") < types.index("public.png")
    assert (pdf, png) == (len(graph.vector), len(graph.png))


@pytest.mark.parametrize("place", [(0.4, 0.4), (0.9, 0.1), (0.02, 0.98)])
def test_right_clicking_the_graph_offers_copy_graph(
    window: MainWindow,
    tab: DocumentTab,
    monkeypatch: pytest.MonkeyPatch,
    place: tuple[float, float],
) -> None:
    window.show()
    tab.show_graph()
    panel = tab.graph_panel
    chart = panel.chart
    assert chart is not None
    shown: list[list[str]] = []

    def record(menu: QMenu, _pos: QPoint) -> None:
        shown.append([a.objectName() for a in menu.actions()])

    monkeypatch.setattr(panel, "_exec_menu", record)
    pos = QPoint(int(chart.width() * place[0]), int(chart.height() * place[1]))
    target = chart.childAt(pos) or chart  # what the mouse is over: the plot or the margin
    local = target.mapFrom(chart, pos)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, local, target.mapToGlobal(local))
    QApplication.sendEvent(target, event)
    copy = ["graph.copy", *(["graph.copy_with_data"] if ole.AVAILABLE else [])]
    assert [names[-len(copy) :] for names in shown] == [copy]  # below Format … (step 10.3)
    menu = panel.chart_menu()
    assert menu is not None
    assert menu.actions()[-len(copy)] == window.registry.action("graph.copy")
