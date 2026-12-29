"""The zoom of the graph and of the page of a layout (SPEC.md, Graphs, Zoom): the slider,
the mouse and the keys, working on the page at every zoom, and that nothing else changes."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QHelpEvent,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QNativeGestureEvent,
    QPointingDevice,
    QWheelEvent,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip, QWidget
from pytestqt.qtbot import QtBot

from curvis.charts.layout import Panel
from curvis.charts.render_qt import layout_view
from curvis.charts.spec import ChartFamily
from curvis.core import AddTable, set_panels
from curvis.io.project import save
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import MainWindow
from curvis.ui.page_zoom import MAX_ZOOM, MIN_ZOOM, STEPS, PageZoom, slider_value
from tests.ui import test_annotations as notes
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.ui.test_layout_page import at, chosen, drag, drawn, four_tables, page_of, places
from tests.unit.charts_tables import replicate_table

NONE = Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier
LEFT, MIDDLE = Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton
NO_BUTTON = Qt.MouseButton.NoButton
ZOOMS = (0.25, 1.0, 4.0)


@pytest.fixture
def tab(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    """A project with one graph, shown."""
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    plot(tab, ChartFamily.XY)
    settle(qtbot, tab)
    tab.document.undo_stack.clear()
    return tab


@pytest.fixture
def figure(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    """A project with a layout of four graphs, shown."""
    tab = window._add_tab(four_tables(), None)
    tab.new_layout()
    for i, (x, y) in enumerate(((0, 0), (90, 0), (0, 60), (90, 60))):
        assert page_of(tab).add_graph_at(f"g{i}", x, y)
    drawn(qtbot, tab, 4)
    page_of(tab).view.select([])
    tab.document.undo_stack.clear()
    return tab


@pytest.fixture(params=["graph", "layout"])
def shown(request: pytest.FixtureRequest) -> DocumentTab:
    """A graph, and then a layout."""
    found = request.getfixturevalue("tab" if request.param == "graph" else "figure")
    assert isinstance(found, DocumentTab)
    return found


def zoom_of(tab: DocumentTab) -> PageZoom:
    assert tab.page_zoom is not None
    return tab.page_zoom


def zoom_to(qtbot: QtBot, tab: DocumentTab, share: float | None) -> PageZoom:
    """Zoom, and wait until the page is sharp."""
    zoom = zoom_of(tab)
    zoom.set_share(share)
    zoom.settle()
    if tab.current_layout_id is not None:
        drawn(qtbot, tab, len(page_of(tab).view.panels))
    return zoom


def wheel(
    zoom: PageZoom, at: QPointF, notches: float, modifiers: Qt.KeyboardModifier = NONE
) -> None:
    """Turn the wheel ``at`` a place of the view."""
    target = zoom._under
    place = QPointF(zoom.area.viewport().mapToGlobal(at))
    QApplication.sendEvent(
        target,
        QWheelEvent(
            target.mapFromGlobal(place), place, QPoint(), QPoint(0, round(120 * notches)),
            NO_BUTTON, modifiers, Qt.ScrollPhase.NoScrollPhase, False,
        ),
    )  # fmt: skip


def pointer(
    zoom: PageZoom, kind: QEvent.Type, at: QPointF, button: Qt.MouseButton, held: Qt.MouseButton
) -> None:
    target = zoom._under
    place = QPointF(zoom.area.viewport().mapToGlobal(at))
    QApplication.sendEvent(
        target, QMouseEvent(kind, target.mapFromGlobal(place), place, button, held, NONE)
    )


def pull(zoom: PageZoom, button: Qt.MouseButton, by: QPointF) -> None:
    """Drag the page with ``button`` from the middle of the view."""
    start = zoom._middle()
    pointer(zoom, QEvent.Type.MouseButtonPress, start, button, button)
    pointer(zoom, QEvent.Type.MouseMove, start + by, NO_BUTTON, button)
    pointer(zoom, QEvent.Type.MouseButtonRelease, start + by, button, NO_BUTTON)


def space(zoom: PageZoom, kind: QEvent.Type) -> None:
    QApplication.sendEvent(zoom._canvas, QKeyEvent(kind, Qt.Key.Key_Space, NONE, " "))


def scrolled(zoom: PageZoom) -> tuple[int, int]:
    return zoom._bars[0].value(), zoom._bars[1].value()


# --- the zoom and its control --------------------------------------------------------------


def test_fit_is_the_default_and_shows_its_percentage(shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    assert zoom.share is None and not zoom.can_scroll
    assert zoom.percent.text() == f"{round(100 * zoom.shown_share)}%"
    assert zoom.slider.value() == slider_value(zoom.shown_share)
    page, view = zoom.page.page_rect(), zoom.area.viewport().size()
    margin = zoom.page.zoom_margin
    assert page.width() + 2 * margin == pytest.approx(view.width(), abs=1) or (
        page.height() + 2 * margin == pytest.approx(view.height(), abs=1)
    )


def test_the_slider_has_100_percent_in_the_middle_and_catches_there(
    qtbot: QtBot, shown: DocumentTab
) -> None:
    zoom = zoom_of(shown)
    slider = zoom.slider
    middle = slider.height() // 2
    for x, share in ((0, MIN_ZOOM), (slider.width() // 2, 1.0), (slider.width(), MAX_ZOOM)):
        qtbot.mouseClick(slider, LEFT, pos=QPoint(x, middle))
        assert zoom.shown_share == pytest.approx(share, rel=0.01)
        assert zoom.percent.text() == f"{round(100 * share)}%"
    qtbot.mousePress(slider, LEFT, pos=QPoint(slider.width(), middle))
    qtbot.mouseMove(slider, QPoint(slider.width() // 2 + 2, middle))
    assert zoom.share == 1.0
    qtbot.mouseRelease(slider, LEFT, pos=QPoint(slider.width() // 2 + 2, middle))
    assert slider_value(2.0) - slider_value(1.0) == slider_value(1.0) - slider_value(0.5)


def test_the_slider_works_with_the_keys_and_follows(qtbot: QtBot, shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    zoom.set_share(1.0)
    qtbot.keyClick(zoom.slider, Qt.Key.Key_Right)
    assert 1.05 < zoom.shown_share < 1.1
    qtbot.keyClick(zoom.slider, Qt.Key.Key_End)
    assert zoom.shown_share == pytest.approx(4, rel=0.01)
    zoom.set_share(0.5)
    assert zoom.slider.value() == -100
    zoom.zoom_in()
    assert zoom.slider.value() == slider_value(2 / 3)
    zoom.fit()
    assert zoom.slider.value() == slider_value(zoom.shown_share)


def test_zoom_in_and_out_go_through_the_steps(shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    zoom.set_share(MIN_ZOOM)
    seen = [zoom.shown_share]
    for _ in STEPS:
        zoom.zoom_in()
        seen.append(zoom.shown_share)
    assert seen == pytest.approx([*STEPS, MAX_ZOOM], rel=0.01)
    for _ in STEPS:
        zoom.zoom_out()
    assert zoom.share == MIN_ZOOM


def test_zooming_in_past_the_limit_does_nothing(
    shown: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    """*Fit* can be larger than 400% in a large window: zooming in must not make it smaller."""
    zoom = zoom_of(shown)
    monkeypatch.setattr(PageZoom, "shown_share", property(lambda _self: 5.0))
    zoom.zoom_in()
    wheel(zoom, zoom._middle(), 1, CTRL)
    assert zoom.share is None
    zoom.zoom_out()
    assert zoom.share == MAX_ZOOM


def test_the_menu_of_the_percentage(shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    zoom._fill_menu()
    fit, one, two = zoom.menu.actions()
    assert [a.text().replace("&", "") for a in (fit, one, two)] == ["Fit", "100%", "200%"]
    assert fit.isChecked() and not one.isChecked()
    two.trigger()
    assert zoom.share == 2.0
    zoom._fill_menu()
    assert [a.isChecked() for a in zoom.menu.actions()] == [False, False, True]
    zoom.menu.actions()[0].trigger()
    assert zoom.share is None


def test_100_percent_is_96_pixels_per_inch(qtbot: QtBot, figure: DocumentTab) -> None:
    zoom_to(qtbot, figure, 1.0)
    view, layout = page_of(figure).view, figure.current_layout
    assert layout is not None
    assert view.page_rect().width() == pytest.approx(layout.width / 25.4 * 96)


def test_each_graph_and_layout_keeps_its_zoom(qtbot: QtBot, figure: DocumentTab) -> None:
    layout_id = figure.current_layout_id
    assert layout_id is not None
    zoom = zoom_to(qtbot, figure, 3.0)
    zoom._bars[0].setValue(400)
    before = scrolled(zoom)
    figure.select_table("T0")
    figure.show_graph()
    settle(qtbot, figure)
    assert zoom_of(figure) is not zoom and zoom_of(figure).share is None
    zoom_of(figure).set_share(2.0)
    figure.select_table("T1")
    assert zoom_of(figure).share is None
    figure.select_table("T0")
    assert zoom_of(figure).share == 2.0
    figure.select_layout(layout_id)
    assert zoom_of(figure).share == 3.0
    qtbot.wait(30)  # the window gives the page its room
    assert scrolled(zoom_of(figure)) == pytest.approx(before, abs=2)


def test_a_smaller_window_fits_again_or_keeps_the_middle(
    window: MainWindow, qtbot: QtBot, shown: DocumentTab
) -> None:
    zoom = zoom_of(shown)
    fitted = zoom.shown_share
    window.resize(window.width() - 200, window.height() - 250)
    qtbot.waitUntil(lambda: zoom.shown_share < fitted)
    zoom.set_share(3.0)
    middle = zoom._share_at(zoom._middle())
    window.resize(window.width() + 200, window.height() + 200)
    qtbot.wait(30)
    assert zoom.shown_share == pytest.approx(3.0, rel=0.01)
    assert zoom._share_at(zoom._middle()) == pytest.approx(middle, abs=0.01)


# --- the mouse -----------------------------------------------------------------------------


def test_ctrl_and_the_wheel_zoom_at_the_pointer(shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    zoom.set_share(2.0)
    zoom.settle()
    place = zoom._middle() + QPointF(40, -30)
    before = zoom._share_at(place)
    wheel(zoom, place, 2, CTRL)
    assert zoom.shown_share == pytest.approx(2 * 1.44, rel=0.01)
    assert zoom._share_at(place) == pytest.approx(before, abs=0.003)
    wheel(zoom, place, -2, CTRL)
    assert zoom.shown_share == pytest.approx(2, rel=0.01)
    assert zoom._share_at(place) == pytest.approx(before, abs=0.005)
    for _ in range(30):
        wheel(zoom, place, 1, CTRL)
    assert zoom.share == MAX_ZOOM


def test_a_pinch_zooms(shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    zoom.set_share(1.0)
    place = zoom._middle()
    around = QPointF(zoom.area.viewport().mapToGlobal(place))
    local = zoom._under.mapFromGlobal(around)
    for value in (0.1, 0.1):
        event = QNativeGestureEvent(
            Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(),
            2, local, local, around, value, QPointF(),
        )  # fmt: skip
        QApplication.sendEvent(zoom._under, event)
    assert zoom.shown_share == pytest.approx(1.21, rel=0.01)


def test_the_wheel_scrolls_a_page_larger_than_the_view(shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    wheel(zoom, zoom._middle(), -1)
    assert scrolled(zoom) == (0, 0) and zoom.share is None
    zoom.set_share(4.0)
    zoom.settle()
    x, y = scrolled(zoom)
    wheel(zoom, zoom._middle(), -1)
    assert scrolled(zoom)[0] == x and scrolled(zoom)[1] > y
    assert zoom.share == 4.0


def test_the_middle_button_moves_the_page(shown: DocumentTab) -> None:
    zoom = zoom_of(shown)
    zoom.set_share(4.0)
    zoom.settle()
    x, y = scrolled(zoom)
    pull(zoom, MIDDLE, QPointF(-50, 30))
    assert scrolled(zoom) == (x + 50, y - 30)
    assert zoom._pan is None
    assert not shown.document.undo_stack.can_undo


def test_space_and_a_drag_move_the_page_and_nothing_on_it(
    qtbot: QtBot, figure: DocumentTab
) -> None:
    zoom = zoom_to(qtbot, figure, 4.0)
    view = page_of(figure).view
    view.setFocus()
    before, (x, y) = places(figure), scrolled(zoom)
    space(zoom, QEvent.Type.KeyPress)
    assert zoom._under.cursor().shape() == Qt.CursorShape.OpenHandCursor
    pull(zoom, LEFT, QPointF(60, 40))
    space(zoom, QEvent.Type.KeyRelease)
    assert scrolled(zoom) == (x - 60, y - 40)
    assert places(figure) == before and not view.selection
    assert zoom._under.cursor().shape() != Qt.CursorShape.OpenHandCursor
    pull(zoom, LEFT, QPointF(8, 8))  # without Space a drag is for the panels again
    assert scrolled(zoom) == (x - 60, y - 40)


# --- the keys ------------------------------------------------------------------------------


def keys(window: MainWindow, action_id: str) -> str:
    return window.registry.action(action_id).shortcut().toString()


def press(window: MainWindow, text: str) -> None:
    """The action of the window that has the key now, as Qt would find it."""
    sequence = QKeySequence(text)
    found = [
        e.action
        for e in window.registry.entries()
        if sequence in e.action.shortcuts() and e.action.isEnabled()
    ]
    assert len(found) <= 1
    for action in found:
        action.trigger()


def focus(window: MainWindow, widget: QWidget) -> None:
    window.activateWindow()
    widget.setFocus()
    window._share_keys(widget)


def test_ctrl_minus_deletes_columns_only_in_the_table(
    window: MainWindow, qtbot: QtBot, tab: DocumentTab
) -> None:
    table = tab.document.tables[0]
    columns = len(table.columns)
    zoom = zoom_of(tab)
    zoom.set_share(2.0)
    focus(window, zoom._canvas)
    press(window, "Ctrl+-")
    assert zoom.share == 1.5 and len(table.columns) == columns
    press(window, "Ctrl+=")
    assert zoom.share == 2.0
    press(window, "Ctrl+0")
    assert zoom.share is None

    focus(window, tab.results_panel)  # neither
    press(window, "Ctrl+-")
    assert zoom.share is None and len(table.columns) == columns

    assert tab.table_view is not None
    focus(window, tab.table_view)
    assert keys(window, "view.zoom_out") == ""
    press(window, "Ctrl+-")
    assert len(tab.document.tables[0].columns) == columns - 1 and zoom.share is None


def test_the_keys_zoom_while_a_layout_is_shown(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab
) -> None:
    counts = [len(t.columns) for t in figure.document.tables]
    zoom = zoom_of(figure)
    for widget in (page_of(figure).view, page_of(figure).panel.filter, figure.table_tabs):
        focus(window, widget)
        zoom.set_share(2.0)
        press(window, "Ctrl+-")
        assert zoom.share == 1.5
    assert [len(t.columns) for t in figure.document.tables] == counts
    figure.select_table("T0")
    assert figure.table_view is not None
    focus(window, figure.table_view)
    assert keys(window, "table.delete_columns") == "Ctrl+-"
    assert not window.registry.action("view.zoom_in").isEnabled()
    assert window.registry.action("view.zoom_in").toolTip() == "Show a graph or a layout first"


def test_real_key_presses_reach_the_zoom(
    window: MainWindow, qtbot: QtBot, tab: DocumentTab
) -> None:
    zoom = zoom_of(tab)
    zoom.set_share(2.0)
    focus(window, zoom._canvas)
    columns = len(tab.document.tables[0].columns)
    QTest.keyClick(zoom._canvas, Qt.Key.Key_Minus, CTRL)
    assert zoom.share == 1.5 and len(tab.document.tables[0].columns) == columns


def test_ctrl_equals_is_still_subscript_in_a_field(
    window: MainWindow, qtbot: QtBot, tab: DocumentTab
) -> None:
    tab.edit_legend_label()
    field = tab.graph_panel.label_editor
    assert field is not None
    share = zoom_of(tab).share
    focus(window, field.edit)
    field.edit.selectAll()
    QTest.keyClick(field.edit, Qt.Key.Key_Equal, CTRL)
    assert zoom_of(tab).share == share
    _text, spans = field.edit.title()
    assert spans
    field.cancel()


# --- working on the page -------------------------------------------------------------------


@pytest.mark.parametrize("share", ZOOMS)
def test_select_drag_resize_and_snap_on_a_layout(
    qtbot: QtBot, figure: DocumentTab, share: float
) -> None:
    zoom = zoom_to(qtbot, figure, share)
    view = page_of(figure).view
    for bar in zoom._bars:
        bar.setValue(bar.maximum())
    qtbot.mouseClick(view, LEFT, pos=at(view, 130, 90))
    assert chosen(view) == {"g3"}
    qtbot.mouseClick(view, LEFT, pos=at(view, 40, 30))
    assert chosen(view) == {"g0"}
    drag(qtbot, view, at(view, 40, 30), at(view, 57, 41))
    x, y = places(figure)["g0"]
    # It can snap to a line within 6 px.
    assert (x, y) == pytest.approx((17, 11), abs=6 / view.zoom + 0.6)
    figure.document.undo()
    [panel] = [p for p in view.panels if p.graph_id == "g0"]
    view.select([panel.id])
    corner = at(view, panel.right, panel.bottom)
    drag(qtbot, view, corner, corner - at(view, 20, 10) + at(view, 0, 0))
    [smaller] = [p for p in view.panels if p.graph_id == "g0"]
    assert smaller.width == pytest.approx(panel.width - 20, abs=6 / view.zoom + 0.6)
    assert undo_text(figure) == "Resize panel" or smaller != panel


def undo_text(tab: DocumentTab) -> str | None:
    return tab.document.undo_stack.undo_text


@pytest.mark.parametrize("share", (1.0, 4.0))
def test_a_panel_snaps_to_one_that_is_off_screen(
    qtbot: QtBot, figure: DocumentTab, share: float
) -> None:
    zoom_to(qtbot, figure, share)
    view = page_of(figure).view
    reach = 3 / view.zoom  # half of the reach
    start = at(view, 40, 90)
    drag(qtbot, view, start, start + QPoint(round((90 + reach) * view.zoom), 0))
    assert places(figure)["g2"][0] == 90.0


@pytest.mark.parametrize("share", ZOOMS)
def test_draw_move_and_type_on_a_graph(qtbot: QtBot, tab: DocumentTab, share: float) -> None:
    zoom = zoom_to(qtbot, tab, share)
    for bar in zoom._bars:
        bar.setValue(bar.maximum() // 3)
    from curvis.charts.spec import AnnotationKind

    tab.add_annotation(AnnotationKind.ARROW)
    start, end = notes.at(tab, 0.3, 0.3), notes.at(tab, 0.7, 0.6)
    notes.drag(tab, start, end)
    [arrow] = notes.graph(tab).annotations
    frame = notes.chart(tab).page_frame()
    assert frame is not None
    tip = notes.chart(tab).from_page(frame.points(arrow)[-1])
    assert (tip.x(), tip.y()) == pytest.approx((end.x(), end.y()), abs=1.5)
    middle = notes.at(tab, 0.5, 0.45)
    notes.drag(tab, middle, middle + QPointF(30, 10))
    [moved] = notes.graph(tab).annotations
    assert moved.id == arrow.id and moved != arrow
    tab.add_annotation(AnnotationKind.TEXT)
    notes.click(tab, notes.at(tab, 0.2, 0.8))
    field = tab.graph_panel.text_editor
    assert field is not None and not field.is_closed
    field.edit.setPlainText("EC50")
    field.commit()
    assert [a.text for a in notes.graph(tab).annotations] == ["", "EC50"]


@pytest.mark.parametrize("share", ZOOMS)
def test_tooltips_and_double_clicks_find_what_is_there(
    qtbot: QtBot, tab: DocumentTab, share: float
) -> None:
    zoom = zoom_to(qtbot, tab, share)
    chart = notes.chart(tab)
    series, _item = chart._drawn.xy[0]
    vb = chart.plot_item.vb
    scene = vb.mapViewToScene(QPointF(float(series.px[2]), float(series.py[2])))
    place = QPointF(chart.plot_widget.mapFromScene(scene) + chart.plot_widget.pos())
    zoom.reveal(QRectF_around(place))
    view = chart.plot_widget
    local = (place - QPointF(view.pos())).toPoint()
    texts: list[str] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(QToolTip, "showText", lambda _at, text, *_a: texts.append(text))
        event = QHelpEvent(QEvent.Type.ToolTip, local, view.viewport().mapToGlobal(local))
        QApplication.sendEvent(view.viewport(), event)
    assert texts and series.name in texts[0]
    assert series.source in chart.series_at(place) or share < 1  # several within reach


def QRectF_around(place: QPointF):  # type: ignore[no-untyped-def]  # noqa: N802
    from PySide6.QtCore import QRectF

    return QRectF(place - QPointF(5, 5), place + QPointF(5, 5))


def test_an_open_field_stays_on_its_place(qtbot: QtBot, tab: DocumentTab) -> None:
    zoom_to(qtbot, tab, 1.0)
    tab.edit_legend_label()
    panel = tab.graph_panel
    field, chart = panel.label_editor, notes.chart(tab)
    assert field is not None
    field.edit.setPlainText("Typing")
    zoom_to(qtbot, tab, 3.0)
    assert not field.is_closed and field.edit.toPlainText() == "Typing"
    rect = chart.label_rect(panel._label_source)
    assert rect is not None and abs(field.geometry().center().y() - rect.center().y()) <= 3
    field.cancel()


def test_the_keyboard_scrolls_to_what_it_selects(qtbot: QtBot, figure: DocumentTab) -> None:
    zoom = zoom_to(qtbot, figure, 4.0)
    view = page_of(figure).view
    zoom._bars[0].setValue(0)
    zoom._bars[1].setValue(0)
    view.setFocus()
    view.select([])
    for _ in range(4):
        view._step(1)
    [last] = view.selection
    corner = at(view, last.x, last.y) + view.pos()
    assert last.graph_id == "g3" and zoom.area.viewport().rect().contains(corner)
    before = scrolled(zoom)
    for _ in range(3):
        qtbot.keyClick(view, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    assert scrolled(zoom)[1] < before[1]


# --- nothing else changes --------------------------------------------------------------------


def test_the_project_and_the_undo_steps_stay(
    qtbot: QtBot, shown: DocumentTab, tmp_path: Path
) -> None:
    before, after = tmp_path / "before.cvp", tmp_path / "after.cvp"
    save(shown.document, before)
    log, modified = len(shown.document.change_log), shown.is_modified
    for share in (*ZOOMS, None):
        zoom_to(qtbot, shown, share)
    save(shown.document, after)
    assert contents(before) == contents(after)
    assert not shown.document.undo_stack.can_undo
    assert len(shown.document.change_log) == log
    assert shown.is_modified == modified


def contents(path: Path) -> dict[str, bytes]:
    import zipfile

    with zipfile.ZipFile(path) as file:
        return {name: file.read(name) for name in file.namelist()}


def test_the_copied_picture_stays(qtbot: QtBot, tab: DocumentTab, tmp_path: Path) -> None:
    from curvis.charts.render_mpl.export import ExportFormat, export_graph

    spec = tab.document.graphs[0]
    assert tab.graph_engine is not None
    paths = []
    for share in (None, 4.0):
        zoom_to(qtbot, tab, share)
        paths.append(tmp_path / f"{share}.png")
        export_graph(spec, tab.graph_engine.data[spec.id], str(paths[-1]), ExportFormat.PNG, 100)
    first, second = (np.asarray(Image.open(p)) for p in paths)
    assert np.array_equal(first, second)


# --- sharp when it has settled ---------------------------------------------------------------


def pixels(image: QImage) -> np.ndarray:  # type: ignore[type-arg]
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    raw = np.frombuffer(image.constBits(), np.uint8)
    return raw.reshape(image.height(), image.bytesPerLine())[:, : 4 * image.width()].astype(int)


def test_a_graph_is_stretched_and_then_as_drawn_at_that_size(
    qtbot: QtBot, tab: DocumentTab
) -> None:
    zoom = zoom_to(qtbot, tab, 1.0)
    chart = notes.chart(tab)
    zoom.set_share(3.0)
    assert chart._held and chart._stretched.isVisible() and chart.scale == 1.0
    qtbot.waitUntil(lambda: not chart._held, timeout=2000)
    assert chart.scale == pytest.approx(3.0, rel=0.01) and not chart._stretched.isVisible()
    qtbot.wait(50)
    zoomed = pixels(chart.plot_widget.grab().toImage())
    chart._redraw()
    qtbot.wait(50)
    assert np.abs(zoomed - pixels(chart.plot_widget.grab().toImage())).mean() < 0.5


@pytest.mark.parametrize("start", (2.0, 4.0))
def test_the_old_size_is_not_seen_while_zooming_out(
    qtbot: QtBot, tab: DocumentTab, start: float
) -> None:
    """Beside the smaller page there is only the window, also before the zoom has settled."""
    zoom = zoom_to(qtbot, tab, start)
    qtbot.wait(50)
    zoom.set_share(0.5)
    chart = notes.chart(tab)
    assert chart._held
    held = pixels(chart.grab().toImage())
    held = held.reshape(held.shape[0], -1, 4)
    page = zoom.page.page_rect().toRect()
    around = np.ones(held.shape[:2], bool)
    around[page.top() : page.bottom() + 1, page.left() : page.right() + 1] = False
    beside = held[around]
    assert len(beside) > 1000 and (beside == beside[0]).all()


def test_an_axis_out_of_view_is_laid_out(qtbot: QtBot, tab: DocumentTab) -> None:
    """Scrolling to it must not move the graph."""
    zoom = zoom_to(qtbot, tab, 1.0)
    chart = notes.chart(tab)
    zoom_to(qtbot, tab, 4.0)
    qtbot.wait(50)
    assert scrolled(zoom)[0] > chart.plot_item.getAxis("left").width()
    before = chart.plot_rect()
    zoom._bars[0].setValue(0)
    qtbot.wait(50)
    assert chart.plot_rect() == before


def test_only_the_part_of_a_large_panel_on_screen_is_painted(
    qtbot: QtBot, figure: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    zoom = zoom_to(qtbot, figure, 4.0)
    view = page_of(figure).view
    for bar in zoom._bars:
        bar.setValue(bar.maximum() // 2)
    drawn(qtbot, figure, 4)
    whole = pixels(zoom.area.viewport().grab().toImage())
    assert all(d.graph.area is None for d in view._drawings.values())

    monkeypatch.setattr(layout_view, "WHOLE_PX", 200_000)
    zoom_to(qtbot, figure, 1.0)
    zoom_to(qtbot, figure, 4.0)
    for bar in zoom._bars:
        bar.setValue(0)
    drawn(qtbot, figure, 4)
    for bar in zoom._bars:
        bar.setValue(bar.maximum() // 2)
    drawn(qtbot, figure, 4)
    assert all(d.graph.area is not None for d in view._drawings.values())
    image = view.image_of(view.panels[0].id)
    size = view._pixels(view.panels[0])
    assert image is not None and image.width() * image.height() < size.width() * size.height()
    assert np.abs(whole - pixels(zoom.area.viewport().grab().toImage())).mean() < 0.5


def test_scrolling_does_not_lay_the_graphs_out_again(
    qtbot: QtBot, figure: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(layout_view, "WHOLE_PX", 200_000)
    zoom = zoom_to(qtbot, figure, 4.0)
    view = page_of(figure).view
    for bar in zoom._bars:
        for value in (bar.maximum(), 0, bar.maximum() // 2):
            bar.setValue(value)
            drawn(qtbot, figure, 4)
    count = view.redrawn
    for bar in zoom._bars:
        for value in (0, bar.maximum(), bar.maximum() // 2):
            bar.setValue(value)
            drawn(qtbot, figure, 4)
    assert view.redrawn == count


@pytest.mark.parametrize("kind", ["png", "svg"])
def test_an_image_is_sharp_where_it_is_on_screen(
    qtbot: QtBot,
    figure: DocumentTab,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    """The part on screen is in the same place as in the picture of the whole image."""
    path = tmp_path / f"Lines.{kind}"
    if kind == "png":
        lines = np.full((1200, 2400), 255, np.uint8)
        lines[:, ::100] = lines[:, 1::100] = lines[::100] = lines[1::100] = 0
        Image.fromarray(lines).save(path)
    else:
        bars = "".join(f'<rect x="{x}" width="2" height="1200"/>' for x in range(0, 2400, 100))
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2400 1200">{bars}</svg>'
        )
    figure.import_images([path])
    qtbot.waitUntil(lambda: bool(figure.document.images), timeout=10_000)
    view, layout = page_of(figure).view, figure.current_layout
    assert layout is not None
    [panel] = [p for p in layout.panels if p.image_id]
    figure.document.execute(set_panels(figure.document, layout.id, [on_top(panel)]))
    view.select([])

    def ready() -> bool:
        return view.is_drawn and view.image_of(panel.id) is not None

    zoom = zoom_of(figure)
    zoom.set_share(4.0)
    zoom.reveal(view.rect_of(layout_view.box_of(on_top(panel))))
    qtbot.wait(300)
    qtbot.waitUntil(ready, timeout=10_000)
    qtbot.wait(50)
    whole = pixels(zoom.area.viewport().grab().toImage())
    assert not view._parts
    monkeypatch.setattr(layout_view, "WHOLE_PX", 100_000)
    view.refresh()
    qtbot.waitUntil(lambda: bool(view._parts) and ready(), timeout=10_000)
    qtbot.wait(300)
    part = view._parts[panel.id]
    assert part.size[0] * part.size[1] > 0 and part.at.width() < 1
    assert np.abs(whole - pixels(zoom.area.viewport().grab().toImage())).mean() < 4
    zoom.set_share(0.25)
    qtbot.waitUntil(lambda: not view._parts, timeout=5000)


def on_top(panel: Panel) -> Panel:
    from dataclasses import replace

    return replace(panel, x=0.0, y=0.0, width=160.0, height=80.0)


def test_slider_values() -> None:
    assert [slider_value(s) for s in (0.1, 0.25, 0.5, 1, 2, 4, 9)] == [
        -200, -200, -100, 0, 100, 200, 200,
    ]  # fmt: skip
    assert math.isclose(2 ** (slider_value(1.5) / 100), 1.5, rel_tol=0.01)
