"""Export layout and Copy layout: the actions, the menus, the dialog and its warnings, and
what is written and copied (SPEC.md, Layouts; docs/DESIGN.md section 14)."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMenu
from pytestqt.qtbot import QtBot

from curvis import ole
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.render_mpl.export import CopiedGraph, ExportFormat, TiffColors
from curvis.charts.spec import AnnotationKind
from curvis.core import rename_layout
from curvis.ui import graph_clipboard
from curvis.ui.document_tab import DocumentTab, export_file_name
from curvis.ui.export_dialog import TOO_LARGE, ExportDialog
from curvis.ui.graph_clipboard import SVG_TYPE, mime_data
from curvis.ui.main_window import NO_LAYOUT, MainWindow
from curvis.ui.toolbars import LAYOUT_BUTTONS
from tests.ui.test_layout_annotations import annotated
from tests.ui.test_layout_images import add, gel
from tests.ui.test_layout_page import at, figure, page_of, tab, undo_steps
from tests.ui.test_toolbars import native

__all__ = ("annotated", "figure", "gel", "tab")  # fixtures

BOTH = ["layout.copy", "layout.export"]
WITH_DATA = ["layout.copy_with_data"] if ole.AVAILABLE else []
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">'
    '<rect width="300" height="200" fill="#00c800"/>'
    '<text x="20" y="100" font-size="60">Scheme</text></svg>'
)


def layout_of(tab: DocumentTab) -> LayoutSpec:
    layout = tab.current_layout
    assert layout is not None
    return layout


@pytest.fixture
def messages(tab: DocumentTab) -> list[str]:
    found: list[str] = []
    tab.message.connect(found.append)
    return found


def answer(
    monkeypatch: pytest.MonkeyPatch, tab: DocumentTab, fmt: ExportFormat, target: Path | None
) -> list[ExportDialog]:
    """Answer the dialog with ``fmt`` at 150 dpi and the file dialog with ``target``."""
    seen: list[ExportDialog] = []

    def exec_dialog(dialog: QDialog) -> int:
        assert isinstance(dialog, ExportDialog)
        seen.append(dialog)
        dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(fmt))
        dialog.dpi.setValue(150)
        return 1

    monkeypatch.setattr(tab, "_exec_dialog", exec_dialog)
    monkeypatch.setattr(tab, "_ask_export_path", lambda spec, chosen: target)
    return seen


# --- where they are ------------------------------------------------------------------------


def test_the_toolbar_and_the_graph_menu_have_them(window: MainWindow, figure: DocumentTab) -> None:
    ids = [b.action_id for b in LAYOUT_BUTTONS if b is not None and hasattr(b, "action_id")]
    assert [i for i in ids if i in BOTH] == BOTH
    for action_id in BOTH:
        action = window.registry.action(action_id)
        assert action.isEnabled()
        menus = [m for m in window.findChildren(QMenu) if action in m.actions()]
        assert menus, action_id


def test_the_shortcut_copies_what_is_shown(
    window: MainWindow, figure: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl+Shift+C is Copy layout on a layout and Copy graph elsewhere: one is always off."""
    layout, graph = (window.registry.action(i) for i in ("layout.copy", "graph.copy"))
    assert layout.shortcut() == graph.shortcut() == QKeySequence("Ctrl+Shift+C")
    assert layout.toolTip() == f"Copy layout ({native(layout)})"
    assert (layout.isEnabled(), graph.isEnabled()) == (True, False)
    figure.select_table("T0")
    figure.show_graph()
    assert (layout.isEnabled(), graph.isEnabled()) == (False, True)
    for action_id in BOTH:
        assert window.registry.action(action_id).toolTip() == NO_LAYOUT
    assert not figure.copy_layout() and not figure.export_layout()

    # The keys themselves, in the graph and then on the page.
    copied: list[str] = []
    layout.triggered.connect(lambda: copied.append("layout"))
    graph.triggered.connect(lambda: copied.append("graph"))
    monkeypatch.setattr(graph_clipboard, "set_clipboard", lambda _graph: None)
    window.show()
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    keys = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    qtbot.keyClick(window, Qt.Key.Key_C, keys)
    figure.select_layout(figure.document.layouts[0].id)
    qtbot.keyClick(window, Qt.Key.Key_C, keys)
    assert copied == ["graph", "layout"]


@pytest.mark.parametrize("place", ["page", "panel", "image", "letter", "annotation"])
def test_a_right_click_anywhere_on_the_page_offers_them(
    qtbot: QtBot,
    annotated: DocumentTab,
    gel: Path,
    monkeypatch: pytest.MonkeyPatch,
    place: str,
) -> None:
    add(qtbot, annotated, gel, at=(130, 105))
    page = page_of(annotated)
    page.view.select([])
    shown: list[list[str]] = []

    def record(menu: QMenu, _at: QPoint) -> None:
        shown.append([a.objectName() for a in menu.actions()])

    monkeypatch.setattr(page, "_exec_menu", record)
    image = layout_of(annotated).panels[-1]
    places = {
        "page": (89, 59),
        "panel": (40, 30),
        "image": ((image.x + image.right) / 2, (image.y + image.bottom) / 2),
        "letter": (image.x + 2, image.y + 2),
        "annotation": (35, 105),  # the middle of the arrow
    }
    pos = at(page.view, *places[place])
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, page.view.mapToGlobal(pos))
    QApplication.sendEvent(page.view, event)
    (names,) = shown
    end = [BOTH[0], *WITH_DATA, BOTH[1]]
    assert names[-len(end) :] == end
    first = {
        "page": "layout.page_setup",
        "panel": "graph.format",
        "image": "layout.crop_image",
        "letter": "layout.reset_letter",
    }
    if place in first:
        assert names[0] == first[place]
    else:
        assert page.annotations is not None
        assert [a.kind for a in page.annotations.selection] == [AnnotationKind.ARROW]


# --- the dialog ----------------------------------------------------------------------------


def test_the_dialog_says_the_size_of_the_page(qtbot: QtBot) -> None:
    dialog = ExportDialog(LayoutSpec("Figure 1", 180, 120))
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "Export layout"
    text = dialog.size_note.text()
    assert "180 × 120 mm, 2,126 × 1,417 pixels" in text
    dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(ExportFormat.PDF))
    assert dialog.size_note.text().endswith("180 × 120 mm.")
    assert "fonts embedded" in dialog.hint.text()
    assert dialog.skeleton.ok_button is not None and dialog.skeleton.ok_button.isEnabled()


def test_an_image_that_is_too_large_cannot_be_exported(qtbot: QtBot) -> None:
    dialog = ExportDialog(LayoutSpec("Poster", 841, 1189), warnings=["1 panel is cut off."])
    qtbot.addWidget(dialog)
    button, status = dialog.skeleton.ok_button, dialog.skeleton.feedback.label
    assert button is not None
    assert button.isEnabled() and "1 panel is cut off." in status.text()
    dialog.dpi.setValue(600)
    assert not button.isEnabled() and TOO_LARGE in status.text()
    dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(ExportFormat.PDF))
    assert button.isEnabled() and TOO_LARGE not in status.text()
    assert "1 panel is cut off." in status.text()


def test_the_warnings_say_what_would_be_missing(
    qtbot: QtBot, figure: DocumentTab, gel: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert figure._export_warnings(layout_of(figure)) == []
    add(qtbot, figure, gel)  # 1,200 pixels wide
    layout = layout_of(figure)
    *others, image = layout.panels
    wide = replace(image, x=60, width=150, height=75)
    layout = replace(layout, panels=(*others, wide))
    engine = figure.graph_engine
    assert engine is not None
    monkeypatch.setitem(engine.errors, "g1", "no data")
    assert figure._export_warnings(layout) == [
        "1 graph cannot be drawn now and is left out.",
        "1 panel reaches past the page and is cut off.",
        "1 image has less than 300 dpi.",
    ]
    monkeypatch.setitem(engine.errors, "g2", "no data")
    second = Panel("", 170, 0, 150, 75, image_id=image.image_id)
    assert figure._export_warnings(replace(layout, panels=(*layout.panels, second))) == [
        "2 graphs cannot be drawn now and are left out.",
        "2 panels reach past the page and are cut off.",
        "2 images have less than 300 dpi.",
    ]


# --- the file ------------------------------------------------------------------------------


def test_the_name_on_the_tab_is_the_file_name(
    figure: DocumentTab, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[tuple[str, str]] = []

    def ask(_parent: object, title: str, start: str, _filters: str) -> tuple[str, str]:
        asked.append((title, start))
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(ask))
    figure._export_folder = tmp_path
    assert figure._ask_export_path(layout_of(figure), ExportFormat.PDF) is None
    assert asked == [("Export layout", str(tmp_path / "Figure 1.pdf"))]
    figure.document.execute(rename_layout(figure.document, layout_of(figure).id, "Fig. 2: a/b"))
    name = export_file_name(figure.document, layout_of(figure))
    assert "/" not in name and ":" not in name and name.startswith("Fig. 2")


@pytest.mark.parametrize("fmt", list(ExportFormat))
def test_export_writes_the_layout(
    window: MainWindow,
    qtbot: QtBot,
    figure: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fmt: ExportFormat,
) -> None:
    target = tmp_path / f"Figure 1.{fmt.value}"
    answer(monkeypatch, figure, fmt, target)
    steps = undo_steps(figure)
    window.registry.action("layout.export").trigger()
    qtbot.waitUntil(lambda: f"Exported {target.name}." in messages, timeout=30_000)
    assert messages[0] == f"Exporting {target.name}…"
    assert undo_steps(figure) == steps  # nothing in the project changed
    assert figure._export_settings == (fmt.value, 150)  # offered next time
    assert [p.name for p in tmp_path.iterdir()] == [target.name]
    if fmt.is_image:
        with Image.open(target) as image:
            assert image.size == (round(180 / 25.4 * 150), round(120 / 25.4 * 150))
            for x, y in ((0, 0), (90, 0), (0, 60), (90, 60)):
                part = np.asarray(
                    image.crop([round(v / 25.4 * 150) for v in (x, y, x + 80, y + 50)])
                )
                assert (part < 100).any()  # each panel has its graph


def test_cancel_exports_nothing(
    figure: DocumentTab, messages: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    answer(monkeypatch, figure, ExportFormat.PNG, None)
    assert not figure.export_layout()
    monkeypatch.setattr(figure, "_exec_dialog", lambda dialog: 0)
    assert not figure.export_layout()
    assert not messages and not figure._pending_exports


def test_a_failed_export_says_why(
    qtbot: QtBot, figure: DocumentTab, messages: list[str], tmp_path: Path
) -> None:
    target = tmp_path / "missing" / "Figure 1.png"
    figure.start_layout_export(target, ExportFormat.PNG, 150, TiffColors.RGB)
    qtbot.waitUntil(lambda: any(m.startswith("Could not export") for m in messages), timeout=30_000)
    assert not target.exists() and not figure._pending_exports


@pytest.mark.parametrize("fmt", [ExportFormat.PNG, ExportFormat.SVG])
def test_an_svg_on_the_page_is_exported_with_its_text(
    qtbot: QtBot, figure: DocumentTab, messages: list[str], tmp_path: Path, fmt: ExportFormat
) -> None:
    scheme = tmp_path / "Scheme.svg"
    scheme.write_text(SVG)
    add(qtbot, figure, scheme, at=(60, 30))
    panel = layout_of(figure).panels[-1]
    target = tmp_path / f"out.{fmt.value}"
    figure.start_layout_export(target, fmt, 150)
    assert figure._waiting_for_pictures  # drawn first, on a thread
    qtbot.waitUntil(lambda: "Exported" in messages[-1], timeout=30_000)
    assert not figure._waiting_for_pictures
    if fmt is ExportFormat.SVG:
        assert "data:image/png;base64," in target.read_text("utf-8")
        return
    with Image.open(target) as image:
        box = [v / 25.4 * 150 for v in (panel.x, panel.y, panel.right, panel.bottom)]
        part = np.asarray(image.crop([round(v) for v in box])).astype(int)
    assert (abs(part - (0, 200, 0)).max(axis=2) < 3).mean() > 0.5
    assert (part.max(axis=2) < 60).sum() > 100  # its text


# --- the clipboard -------------------------------------------------------------------------


def test_copy_puts_the_page_on_the_clipboard(
    window: MainWindow,
    qtbot: QtBot,
    figure: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copied: list[CopiedGraph] = []
    monkeypatch.setattr(graph_clipboard, "set_clipboard", copied.append)
    window.registry.action("layout.copy").trigger()
    qtbot.waitUntil(lambda: "Copied the layout." in messages, timeout=30_000)
    assert messages[0] == "Copying the layout…"
    (graph,) = copied
    assert graph.vector_format == ("pdf" if sys.platform == "darwin" else "svg")
    mime = mime_data(graph)
    image = mime.imageData()
    assert (image.width(), image.height()) == (2126, 1417)  # 180 × 120 mm at 300 dpi
    assert image.dotsPerMeterX() == pytest.approx(300 / 0.0254, abs=1)
    if graph.vector_format == "svg":
        assert b"</svg>" in bytes(mime.data(SVG_TYPE).data())


def test_only_the_last_thing_copied_counts(
    qtbot: QtBot,
    figure: DocumentTab,
    messages: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A graph copied while the SVG images of a layout are still being drawn."""
    copied: list[CopiedGraph] = []
    monkeypatch.setattr(graph_clipboard, "set_clipboard", copied.append)
    scheme = tmp_path / "Scheme.svg"
    scheme.write_text(SVG)
    add(qtbot, figure, scheme, at=(60, 30))
    assert figure.copy_layout()
    figure.select_table("T0")
    figure.show_graph()
    assert figure.copy_graph()
    qtbot.waitUntil(lambda: "Copied the graph." in messages, timeout=30_000)
    qtbot.wait(300)
    assert len(copied) == 1 and "Copied the layout." not in messages


def test_a_failed_copy_says_why(
    qtbot: QtBot, figure: DocumentTab, messages: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_graph: CopiedGraph) -> None:
        raise OSError("the clipboard did not take it")

    monkeypatch.setattr(graph_clipboard, "set_clipboard", refuse)
    figure.copy_layout()
    expected = "Could not copy the layout: the clipboard did not take it"
    qtbot.waitUntil(lambda: expected in messages, timeout=30_000)
