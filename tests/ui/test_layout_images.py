"""Images on layouts (SPEC.md, Layouts; docs/DESIGN.md section 14): importing and dropping
files, placing, resizing and cropping them, and deleting one from the project."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from curvis import ole
from curvis.charts.images import FULL, Crop
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.render_qt.image_pictures import UNREADABLE
from curvis.charts.render_qt.layout_view import LayoutView
from curvis.io.project import load, save
from curvis.ui.close_table_dialog import DeleteDialog
from curvis.ui.crop_dialog import CropDialog
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import ONE_IMAGE, ONE_PANEL, MainWindow
from tests.ui.test_layout_page import LEFT, NONE, at, drag, figure, page_of, tab, undo_steps

__all__ = ("figure", "tab")  # fixtures


@pytest.fixture
def gel(tmp_path: Path) -> Path:
    """1,200 × 600 pixels: black at the left, light gray at the right."""
    pixels = np.zeros((600, 1200), np.uint8)
    pixels[:, 600:] = 200
    path = tmp_path / "Gel 7.tif"
    Image.fromarray(pixels).save(path)
    return path


@pytest.fixture
def page(tab: DocumentTab) -> DocumentTab:
    """The project with an empty layout, nothing to undo."""
    tab.new_layout()
    tab.document.undo_stack.clear()
    return tab


def layout_of(tab: DocumentTab) -> LayoutSpec:
    layout = tab.current_layout
    assert layout is not None
    return layout


def add(
    qtbot: QtBot, tab: DocumentTab, *paths: Path, at: tuple[float, float] | None = None
) -> None:
    before = len(tab.document.images)
    assert tab.import_images(paths, at)
    qtbot.waitUntil(lambda: len(tab.document.images) == before + len(paths), timeout=10_000)
    view = page_of(tab).view
    qtbot.waitUntil(lambda: view.is_drawn, timeout=10_000)


def only(tab: DocumentTab) -> Panel:
    [panel] = layout_of(tab).panels
    return panel


def gray(view: LayoutView, x: float, y: float) -> int:
    """How light the page is at this place (mm)."""
    image = view.grab().toImage()
    ratio, place = image.devicePixelRatio(), at(view, x, y)
    return image.pixelColor(round(place.x() * ratio), round(place.y() * ratio)).lightness()


# --- import --------------------------------------------------------------------------------


def test_import_an_image_with_the_button(
    window: MainWindow, qtbot: QtBot, page: DocumentTab, gel: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page, "_ask_image_files", lambda: [gel])
    said: list[str] = []
    page.message.connect(said.append)
    window.registry.action("layout.import_image").trigger()
    qtbot.waitUntil(lambda: bool(page.document.images), timeout=10_000)
    assert page.document.images[0].data == gel.read_bytes()
    panel, view = only(page), page_of(page).view
    assert (panel.x, panel.y, panel.width, panel.height) == (0, 0, 88, 44)
    assert view.selection == (panel,) and said[-1] == "Imported 1 image."
    side = page_of(page).panel
    assert side.title.text() == "Gel 7"
    assert side.sharpness.text() == "346 dpi at this size."
    qtbot.waitUntil(lambda: view.image_of(panel.id) is not None, timeout=10_000)
    view.select([])
    assert gray(view, 20, 30) == 0 and gray(view, 70, 30) == 200
    assert undo_steps(page) == 1  # the image and its panel
    page.document.undo()
    assert not page.document.images and not layout_of(page).panels


def test_several_files_do_not_overlap_and_a_bad_one_says_why(
    qtbot: QtBot, page: DocumentTab, gel: Path, tmp_path: Path
) -> None:
    scheme = tmp_path / "Scheme.svg"
    scheme.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20"><rect width="40" '
        'height="20" fill="red"/></svg>'
    )
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\nnothing")
    said: list[str] = []
    page.message.connect(said.append)
    page.import_images([gel, broken, scheme])
    qtbot.waitUntil(lambda: len(page.document.images) == 2, timeout=10_000)
    first, second = layout_of(page).panels
    assert second.x == pytest.approx(first.right + 4) and second.y == first.y
    assert said[-1].startswith("Imported 2 images. 'broken.png' cannot be imported.")
    assert undo_steps(page) == 1


def test_drop_a_file_on_the_page(qtbot: QtBot, page: DocumentTab, gel: Path) -> None:
    view = page_of(page).view
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(gel))])
    place = QPointF(at(view, 100, 60))
    enter = QDragEnterEvent(place.toPoint(), Qt.DropAction.CopyAction, data, LEFT, NONE)
    view.dragEnterEvent(enter)
    assert enter.isAccepted()
    view.dropEvent(QDropEvent(place, Qt.DropAction.CopyAction, data, LEFT, NONE))
    qtbot.waitUntil(lambda: bool(page.document.images), timeout=10_000)
    panel = only(page)
    assert panel.x + panel.width / 2 == pytest.approx(100, abs=0.5)
    assert panel.y + panel.height / 2 == pytest.approx(60, abs=0.5)
    other = QMimeData()
    other.setUrls([QUrl.fromLocalFile("/tmp/notes.txt")])
    refused = QDragEnterEvent(place.toPoint(), Qt.DropAction.CopyAction, other, LEFT, NONE)
    refused.ignore()
    view.dragEnterEvent(refused)
    assert not refused.isAccepted()


# --- placing -------------------------------------------------------------------------------


def test_an_image_is_resized_in_its_proportions(qtbot: QtBot, page: DocumentTab, gel: Path) -> None:
    add(qtbot, page, gel)
    view, side = page_of(page).view, page_of(page).panel
    assert view.handle_at(QPointF(at(view, 88, 22))) is None  # none at the sides
    drag(qtbot, view, at(view, 88, 44), at(view, 130, 50))
    wide = only(page)
    assert wide.width == pytest.approx(130, abs=0.6) and wide.width == pytest.approx(
        2 * wide.height
    )
    assert side.sharpness.text().startswith("⚠ 23")
    assert "300 dpi or more" in side.sharpness.text()
    side.fields["height"].setValue(3)  # as low as the strip of a blot
    low = only(page)
    assert (low.width, low.height) == pytest.approx((6, 3))
    assert undo_steps(page) == 3


def test_letters_and_snapping_treat_images_as_panels(
    qtbot: QtBot, figure: DocumentTab, gel: Path
) -> None:
    add(qtbot, figure, gel, at=(45, 110))
    from curvis.charts.arrange import letters

    assert sorted(letters(layout_of(figure)).values()) == list("ABCDE")
    page = page_of(figure)
    page.view.select_all()
    page.remove()
    assert len(figure.document.images) == 1  # it stays in the project
    item = page.panel.list
    assert item.graph_ids()[-1] == figure.document.images[0].id
    assert page.add_graph(figure.document.images[0].id)  # Enter in the list
    assert only(figure).image_id == figure.document.images[0].id


def test_what_can_be_done_with_an_image(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab, gel: Path
) -> None:
    add(qtbot, figure, gel, at=(45, 110))
    page, action = page_of(figure), window.registry.action
    assert action("layout.crop_image").isEnabled()
    for action_id in ("graph.format", "layout.go_to_graph"):
        assert not action(action_id).isEnabled() and action(action_id).toolTip() == ONE_PANEL
    texts = [a.text() for a in page.context_menu().actions() if not a.isSeparator()]
    assert texts == [
        "&Crop image…",
        "&Letter the panel",
        "Mo&ve letter",
        "Line up with &others",
        "Re&move from layout",
        "Cop&y layout",
        *(["Copy &with data"] if ole.AVAILABLE else []),
        "E&xport layout…",
    ]
    page.view.select([layout_of(figure).panels[0].id])
    assert action("graph.format").isEnabled()
    crop = action("layout.crop_image")
    assert not crop.isEnabled() and crop.toolTip() == ONE_IMAGE
    assert page.panel.sharpness.isHidden()


def test_images_are_saved(qtbot: QtBot, page: DocumentTab, gel: Path, tmp_path: Path) -> None:
    add(qtbot, page, gel)
    path = tmp_path / "figure.cvp"
    save(page.document, path)
    loaded = load(path)
    assert loaded.images == page.document.images and loaded.layouts == page.document.layouts


# --- crop ----------------------------------------------------------------------------------


def in_dialog(
    tab: DocumentTab, monkeypatch: pytest.MonkeyPatch, act: object, result: int = 1
) -> None:
    def run(dialog: QDialog) -> int:
        assert isinstance(dialog, CropDialog) and callable(act)
        dialog.show()
        act(dialog)
        dialog.done(result)
        return result

    monkeypatch.setattr(tab, "_exec_dialog", run)


def test_crop_with_a_double_click(
    qtbot: QtBot, page: DocumentTab, gel: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(qtbot, page, gel)

    def act(dialog: CropDialog) -> None:
        frame = dialog.frame
        rect = frame.image_rect()
        start, end = QPointF(rect.left(), rect.center().y()), QPointF(rect.center())
        qtbot.mousePress(frame, LEFT, pos=start.toPoint())
        qtbot.mouseMove(frame, end.toPoint())
        qtbot.mouseRelease(frame, LEFT, pos=end.toPoint())
        assert dialog.fields["left"].value() == pytest.approx(600, abs=5)
        dialog.fields["left"].setValue(600)
        dialog.fields["bottom"].setValue(300)
        assert "44.0 × 22.0 mm on the page. 346 dpi" in dialog.skeleton.feedback.text()

    in_dialog(page, monkeypatch, act)
    view = page_of(page).view
    qtbot.mouseDClick(view, LEFT, pos=at(view, 40, 20))
    panel = only(page)
    assert panel.crop == Crop(0.5, 0, 1, 0.5)
    assert (panel.x, panel.y, panel.width, panel.height) == pytest.approx((44, 0, 44, 22))
    qtbot.waitUntil(lambda: view.image_of(panel.id) is not None, timeout=10_000)
    view.select([])
    assert gray(view, 46, 11) == 200  # nothing of the black half is left
    assert undo_steps(page) == 2
    view.select([panel.id])
    in_dialog(page, monkeypatch, lambda dialog: dialog.reset_button.click())
    assert page.crop_image() and only(page).crop == FULL
    in_dialog(page, monkeypatch, lambda _dialog: None)
    assert not page.crop_image()  # nothing changed


def test_the_frame_stays_in_the_image(
    qtbot: QtBot, page: DocumentTab, gel: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(qtbot, page, gel)

    def act(dialog: CropDialog) -> None:
        dialog.set_crop(Crop(0.25, 0.25, 0.75, 0.75))
        frame = dialog.frame
        middle = frame.frame_rect().center()
        qtbot.mousePress(frame, LEFT, pos=middle.toPoint())
        qtbot.mouseMove(frame, (middle + QPointF(5000, 0)).toPoint())
        qtbot.mouseRelease(frame, LEFT, pos=middle.toPoint())
        assert (dialog.panel.crop.left, dialog.panel.crop.right) == pytest.approx((0.5, 1))
        dialog.fields["right"].setValue(0)  # not past the left edge
        assert dialog.panel.crop.width == pytest.approx(0.01)

    in_dialog(page, monkeypatch, act, result=0)
    page.crop_image()
    assert only(page).crop == FULL


# --- deleting ------------------------------------------------------------------------------


def test_deleting_an_image_names_the_layouts(
    qtbot: QtBot, page: DocumentTab, gel: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(qtbot, page, gel)
    image = page.document.images[0]
    asked: list[DeleteDialog] = []

    def confirm(dialog: DeleteDialog) -> bool:
        asked.append(dialog)
        return len(asked) > 1

    monkeypatch.setattr(page, "_confirm", confirm)
    cards = page_of(page).panel.list
    cards.setCurrentRow(cards.count() - 1)
    menu = cards.context_menu()
    assert menu is not None
    assert [a.text() for a in menu.actions()] == ["&Add to page", "&Delete image"]
    qtbot.keyClick(cards, Qt.Key.Key_Delete)
    assert asked[0].items == ["Its panels on the layout “Figure 1”"]
    assert page.document.images == [image]
    qtbot.keyClick(cards, Qt.Key.Key_Delete)
    assert not page.document.images and not layout_of(page).panels
    page.document.undo()
    assert page.document.images == [image] and len(layout_of(page).panels) == 1


def test_a_file_that_cannot_be_read_any_more_says_so(
    qtbot: QtBot, page: DocumentTab, gel: Path
) -> None:
    from dataclasses import replace

    add(qtbot, page, gel)
    page.document.images = [replace(page.document.images[0], data=b"damaged", id="broken")]
    view = page_of(page).view
    pictures = view.pictures
    assert pictures is not None
    pictures.picture("x", "broken", FULL, 10, 10)
    qtbot.waitUntil(lambda: pictures.problem("x") == UNREADABLE, timeout=10_000)
    assert pictures.is_idle
