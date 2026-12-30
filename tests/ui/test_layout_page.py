"""Layouts on screen (SPEC.md, Layouts; docs/DESIGN.md section 14): the tab, the page, the
side panel, and the actions on the panels."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent, QImage
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from curvis.charts.axes import SCREEN_DPI, page_px
from curvis.charts.builder import default_spec
from curvis.charts.layout import Panel
from curvis.charts.render_qt.chart_view import render_page
from curvis.charts.render_qt.graph_image import GraphImage
from curvis.charts.render_qt.layout_view import MARGIN_PX, LayoutView
from curvis.charts.spec import ChartFamily
from curvis.core import AddTable, Document, SetCellValue, add_graph, edit_graph
from curvis.data import Column, ColumnRole, Table
from curvis.io.project import load, save
from curvis.ui.close_table_dialog import CloseTableDialog, DeleteDialog
from curvis.ui.document_tab import DocumentTab
from curvis.ui.layout_page import LayoutPage
from curvis.ui.layout_panel import graph_mime
from curvis.ui.main_window import MainWindow
from curvis.ui.match_style_dialog import MatchStyleDialog
from curvis.ui.page_setup_dialog import PageSetupDialog

NONE = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
CTRL = Qt.KeyboardModifier.ControlModifier
LEFT = Qt.MouseButton.LeftButton


def table(name: str, table_id: str) -> Table:
    return Table(
        name,
        [
            Column.new("Dose", ColumnRole.X, [1, 2, 3, 4], id=f"{table_id}x"),
            Column.new("Response", ColumnRole.Y, [2, 4, 7, 8], id=f"{table_id}y"),
        ],
        id=table_id,
    )


def four_tables() -> Document:
    """Four tables T0 to T3, each with one graph g0 to g3."""
    doc = Document(name="Figure", tables=[table(f"Assay {i}", f"T{i}") for i in range(4)])
    for i in range(4):
        spec = replace(default_spec(doc.table(f"T{i}"), ChartFamily.XY), id=f"g{i}")
        doc.execute(add_graph(doc, spec))
    doc.undo_stack.clear()
    return doc


def page_of(tab: DocumentTab) -> LayoutPage:
    assert tab.layout_page is not None
    return tab.layout_page


def drawn(qtbot: QtBot, tab: DocumentTab, panels: int) -> LayoutView:
    """The page, once every panel shows its graph."""
    view = page_of(tab).view
    engine = tab.graph_engine
    assert engine is not None

    def ready() -> bool:
        ids = [p.id for p in view.panels]
        fresh = not any(engine.is_stale(p.graph_id) for p in view.panels)
        return (
            len(ids) == panels
            and fresh
            and view.is_drawn
            and all(view.image_of(i) is not None for i in ids)
        )

    qtbot.waitUntil(ready, timeout=10000)
    qtbot.wait(20)
    return view


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    return window._add_tab(four_tables(), None)


@pytest.fixture
def figure(tab: DocumentTab, qtbot: QtBot) -> DocumentTab:
    """The project with a layout of its four graphs, in two rows; nothing to undo."""
    tab.new_layout()
    page = page_of(tab)
    places = ((0, 0), (90, 0), (0, 60), (90, 60))
    for i, (x, y) in enumerate(places):
        assert page.add_graph_at(f"g{i}", x, y)
    drawn(qtbot, tab, 4)
    page.view.select([])
    tab.document.undo_stack.clear()
    return tab


def at(view: LayoutView, x: float, y: float) -> QPoint:
    """A place in mm on the page, in the widget."""
    page = view.page_rect()
    return QPointF(page.left() + x * view.zoom, page.top() + y * view.zoom).toPoint()


def drag(
    qtbot: QtBot,
    view: LayoutView,
    start: QPoint,
    end: QPoint,
    modifier: Qt.KeyboardModifier = NONE,
) -> None:
    qtbot.mousePress(view, LEFT, modifier, start)
    qtbot.mouseMove(view, (start + end) / 2)
    qtbot.mouseMove(view, end)
    qtbot.mouseRelease(view, LEFT, modifier, end)


def chosen(view: LayoutView) -> set[str]:
    return {p.graph_id for p in view.selection}


def places(tab: DocumentTab) -> dict[str, tuple[float, float]]:
    layout = tab.current_layout
    assert layout is not None
    return {p.graph_id: (round(p.x, 1), round(p.y, 1)) for p in layout.panels}


def undo_steps(tab: DocumentTab) -> int:
    n = 0
    while tab.document.undo_stack.can_undo:
        tab.document.undo()
        n += 1
    for _ in range(n):
        tab.document.redo()
    return n


# --- the tab -------------------------------------------------------------------------------


def test_a_new_layout_gets_a_tab_and_fills_the_project(
    window: MainWindow, tab: DocumentTab
) -> None:
    assert tab.layout_page is None  # made when the first layout is shown
    window.registry.action("layout.new").trigger()
    bar = tab.table_tabs.bar
    assert [bar.tabText(i) for i in range(bar.count())][-1] == "Figure 1"
    assert not bar.tabIcon(bar.count() - 1).isNull()
    assert bar.currentIndex() == 4
    assert page_of(tab).isVisible()
    assert not tab.splitter.isVisible()
    assert window.layout_toolbar is not None and window.layout_toolbar.isVisible()
    assert window.table_toolbar is not None and not window.table_toolbar.isVisible()

    tab.document.undo()
    assert tab.document.layouts == []
    assert tab.splitter.isVisible() and tab.current_layout_id is None
    tab.document.redo()
    assert tab.current_layout is not None


def test_the_new_layout_button_adds_a_layout(qtbot: QtBot, tab: DocumentTab) -> None:
    tabs = tab.table_tabs
    tabs.show()
    qtbot.mouseClick(tabs.plus_layout, LEFT)
    assert [x.name for x in tab.document.layouts] == ["Figure 1"]
    assert tab.current_layout is not None and len(tab.document.tables) == 4
    assert tabs.plus_layout.toolTip() == "New layout"
    assert tabs.plus_layout.accessibleName() == "New layout"
    table, layout = tabs.plus.geometry(), tabs.plus_layout.geometry()
    plate = tabs.plus_plate.geometry()
    assert (plate.left(), layout.left()) == (table.right() + 1, plate.right() + 1)
    assert layout.width() == plate.width() == table.width()
    assert (layout.top(), layout.height()) == (table.top(), table.height())


def test_the_tab_keys_go_from_the_tables_to_the_layouts(
    window: MainWindow, tab: DocumentTab
) -> None:
    tab.new_layout()
    assert not window.registry.action("table.next").isEnabled()
    window.registry.action("table.previous").trigger()
    assert tab.current_layout_id is None and tab.current_table_id == "T3"
    window.registry.action("table.next").trigger()
    assert tab.current_layout_id is not None


def test_table_actions_are_off_on_a_layout_and_say_why(
    window: MainWindow, tab: DocumentTab
) -> None:
    a = window.registry.action
    assert not a("layout.page_setup").isEnabled()
    assert a("layout.page_setup").toolTip() == "Show a layout first"
    tab.new_layout()
    for action_id in ("table.calculate", "analyze.analyze", "graph.plot", "table.rename"):
        assert not a(action_id).isEnabled(), action_id
    assert a("table.calculate").toolTip() == "Show a table first"
    assert a("layout.page_setup").isEnabled()
    assert a("graph.align.left").toolTip() == "Select two or more panels to align"
    tab.select_table("T0")
    assert a("table.calculate").isEnabled() and not a("layout.page_setup").isEnabled()


def test_rename_and_delete_a_layout(
    qtbot: QtBot, figure: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    figure.rename_layout()
    editor = figure.table_tabs.editor
    assert editor is not None
    editor.setText("Main figure")
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    layout = figure.current_layout
    assert layout is not None and layout.name == "Main figure"

    asked: list[QDialog] = []

    def accept(self: DocumentTab, dialog: QDialog) -> int:
        asked.append(dialog)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(DocumentTab, "_exec_dialog", accept)
    figure.close_tab(layout.id)
    assert isinstance(asked[0], DeleteDialog) and "are kept" in asked[0].lead.text()
    assert figure.document.layouts == [] and len(figure.document.graphs) == 4
    assert figure.splitter.isVisible()
    figure.document.undo()
    assert figure.current_layout_id == layout.id  # brought back, and shown


def test_the_only_table_has_no_close_button_beside_a_layout(window: MainWindow) -> None:
    tab = window._add_tab(Document(tables=[table("Only", "T")]), None)
    tab.new_layout()
    bar = tab.table_tabs.bar
    sides = (bar.ButtonPosition.LeftSide, bar.ButtonPosition.RightSide)
    assert not any(bar.tabButton(0, side) for side in sides)
    assert any(bar.tabButton(1, side) for side in sides)


def test_a_layout_tab_cannot_go_between_the_tables(tab: DocumentTab) -> None:
    tab.new_layout()
    layout_id = tab.current_layout_id
    assert layout_id is not None
    assert not tab.move_table(layout_id, 0)
    assert tab.table_tabs.bar.ids()[-1] == layout_id
    assert tab.move_table("T0", 4)  # behind the layout: the last table
    assert [t.id for t in tab.document.tables] == ["T1", "T2", "T3", "T0"]


def test_a_new_table_is_shown_instead_of_the_layout(tab: DocumentTab) -> None:
    tab.new_layout()
    tab.new_table()
    assert tab.current_layout_id is None
    assert tab.current_table is not None and tab.current_table.name.startswith("Table")


# --- four graphs of four tables ------------------------------------------------------------


def test_a_layout_of_four_tables_is_saved_and_only_the_edited_graph_is_drawn_again(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab, tmp_path: Path
) -> None:
    path = tmp_path / "figure.cvp"
    save(figure.document, path)
    doc = load(path)
    assert doc.layouts == figure.document.layouts
    tab = window._add_tab(doc, path)
    tab.select_layout(doc.layouts[0].id)
    view = drawn(qtbot, tab, 4)

    before = {p.graph_id: view.image_of(p.id) for p in view.panels}
    count = view.redrawn
    doc.execute(SetCellValue("T2", "T2y", 1, 40.0))
    qtbot.waitUntil(lambda: view.redrawn > count, timeout=10000)
    drawn(qtbot, tab, 4)
    assert view.redrawn == count + 1
    after = {p.graph_id: view.image_of(p.id) for p in view.panels}
    assert [g for g in before if before[g] != after[g]] == ["g2"]


def test_a_changed_format_shows_on_the_page(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    count = view.redrawn
    doc = figure.document
    doc.execute(edit_graph(doc, replace(doc.graph("g1"), title="Changed"), "Format graph"))
    qtbot.waitUntil(lambda: view.redrawn > count, timeout=10000)
    drawn(qtbot, figure, 4)
    assert view.redrawn == count + 1


def test_a_panel_looks_as_the_graph_at_its_size(qtbot: QtBot, tab: DocumentTab) -> None:
    """The same pixels as the Graph panel's own drawing of a graph of that size."""
    engine = tab.graph_engine
    assert engine is not None
    qtbot.waitUntil(lambda: "g0" in engine.data, timeout=10000)
    spec = replace(tab.document.graph("g0"), aspect_ratio="custom", custom_size=(8.8, 5.8))
    graph = GraphImage()
    try:
        from PySide6.QtCore import QSize

        with qtbot.waitSignal(graph.settled, timeout=5000):
            graph.draw(spec, engine.data["g0"], QSize(*page_px(spec, SCREEN_DPI * 1.5)))
        wanted, plot = render_page(spec, engine.data["g0"], 1.5)
        assert graph.image == wanted
        assert graph.plot is not None
        assert graph.plot.left * wanted.width() == pytest.approx(plot.left(), abs=1)
    finally:
        graph.close()


# --- the mouse -----------------------------------------------------------------------------


def test_click_shift_click_and_a_rectangle_select(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    qtbot.mouseClick(view, LEFT, NONE, at(view, 40, 30))
    assert chosen(view) == {"g0"}
    qtbot.mouseClick(view, LEFT, SHIFT, at(view, 130, 30))
    qtbot.mouseClick(view, LEFT, CTRL, at(view, 40, 80))
    assert chosen(view) == {"g0", "g1", "g2"}
    qtbot.mouseClick(view, LEFT, SHIFT, at(view, 130, 30))
    assert chosen(view) == {"g0", "g2"}
    qtbot.mouseClick(view, LEFT, NONE, at(view, 40, 30))  # one of them: it alone
    assert chosen(view) == {"g0"}

    corner = at(view, 0, 0) - QPoint(MARGIN_PX // 2, MARGIN_PX // 2)
    drag(qtbot, view, corner, at(view, 100, 20))  # from beside the page
    assert chosen(view) == {"g0", "g1"}
    below = at(view, 0, 0) - QPoint(MARGIN_PX // 2, -at(view, 0, 70).y())
    drag(qtbot, view, below, at(view, 20, 75), SHIFT)
    assert chosen(view) == {"g0", "g1", "g2"}
    qtbot.mouseClick(view, LEFT, NONE, corner)
    assert chosen(view) == set()
    assert not figure.document.undo_stack.can_undo


def test_a_drag_moves_and_snaps_in_one_step(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    drag(qtbot, view, at(view, 130, 30), at(view, 130, 30) + QPoint(3, 0))
    # The page's edge (92 + 88 = 180) and the gap beside g0 are both 2 mm away: snapped.
    assert places(figure)["g1"] in ((92, 0), (90, 0))
    drag(qtbot, view, at(view, 40, 30), at(view, 55, 41))
    x, y = places(figure)["g0"]
    assert x == pytest.approx(15, abs=1.6) and y == pytest.approx(11, abs=1.6)
    while figure.document.undo_stack.can_undo:
        figure.document.undo()
    assert places(figure) == {"g0": (0, 0), "g1": (90, 0), "g2": (0, 60), "g3": (90, 60)}


def test_a_group_moves_together_in_one_step(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    view.select([p.id for p in view.panels if p.graph_id in ("g0", "g2")])
    drag(qtbot, view, at(view, 40, 30), at(view, 70, 30))
    now = places(figure)
    assert now["g0"][0] == now["g2"][0] == pytest.approx(30, abs=2)
    assert now["g2"][1] - now["g0"][1] == 60
    assert undo_steps(figure) == 1


def test_a_handle_resizes_and_draws_the_graph_again(qtbot: QtBot, figure: DocumentTab) -> None:
    page = page_of(figure)
    view = page.view
    panel = next(p for p in view.panels if p.graph_id == "g0")
    view.select([panel.id])
    old = view.image_of(panel.id)
    assert old is not None
    width = old.width()
    corner = at(view, panel.right, panel.bottom)
    drag(qtbot, view, corner, corner - QPoint(100, 60))
    layout = figure.current_layout
    assert layout is not None
    new = layout.panel(panel.id)
    assert new is not None
    assert (new.x, new.y) == (0, 0) and new.width < panel.width and new.height < panel.height
    drawn(qtbot, figure, 4)
    image = view.image_of(panel.id)
    assert isinstance(image, QImage) and image.width() < width
    assert undo_steps(figure) == 1


def test_esc_puts_a_drag_back(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    qtbot.mousePress(view, LEFT, NONE, at(view, 40, 30))
    qtbot.mouseMove(view, at(view, 80, 50))
    assert view.panels[0].x > 5
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    qtbot.mouseRelease(view, LEFT, NONE, at(view, 80, 50))
    assert view.panels[0].x == 0
    assert not figure.document.undo_stack.can_undo


def test_a_double_click_formats_the_graph(
    qtbot: QtBot, figure: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, object]] = []
    monkeypatch.setattr(
        DocumentTab,
        "format_graph",
        lambda self, graph_id=None, part=None, series=(): asked.append((graph_id, part)),
    )
    view = page_of(figure).view
    qtbot.mouseDClick(view, LEFT, NONE, at(view, 130, 90))
    assert [graph_id for graph_id, _part in asked] == ["g3"]


def test_a_dropped_graph_is_added_where_it_is_shown(qtbot: QtBot, tab: DocumentTab) -> None:
    tab.new_layout()
    view = page_of(tab).view
    data = graph_mime("g1")  # the event does not keep it alive
    event = QDropEvent(
        QPointF(at(view, 100, 50)),
        Qt.DropAction.CopyAction,
        data,
        LEFT,
        NONE,
    )
    view.dropEvent(event)
    layout = tab.current_layout
    assert layout is not None
    (panel,) = layout.panels
    assert panel.graph_id == "g1" and panel.width == 88
    assert panel.x + panel.width / 2 == pytest.approx(100, abs=2)
    assert chosen(view) == {"g1"}


# --- the keyboard --------------------------------------------------------------------------


def test_keys_move_select_and_remove(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    view.setFocus()
    view.select([view.panels[0].id])
    qtbot.keyClick(view, Qt.Key.Key_Right)
    qtbot.keyClick(view, Qt.Key.Key_Down, SHIFT)
    assert places(figure)["g0"] == (1, 10)
    assert undo_steps(figure) == 2
    qtbot.keyClick(view, Qt.Key.Key_Tab)  # row by row: g1 starts above g0 now
    assert len(chosen(view)) == 1
    qtbot.keyClick(view, Qt.Key.Key_A, CTRL)
    assert len(chosen(view)) == 4
    qtbot.keyClick(view, Qt.Key.Key_Delete)
    layout = figure.current_layout
    assert layout is not None and layout.panels == ()
    assert len(figure.document.graphs) == 4
    figure.document.undo()
    assert len(places(figure)) == 4
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert chosen(view) == set()


def test_a_held_arrow_key_is_one_step(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    view.setFocus()
    view.select([view.panels[0].id])
    for _ in range(5):
        qtbot.keyPress(view, Qt.Key.Key_Right)
    qtbot.keyRelease(view, Qt.Key.Key_Right)
    assert places(figure)["g0"] == (5, 0)
    assert undo_steps(figure) == 1


# --- the side panel ------------------------------------------------------------------------


def test_the_list_has_every_graph_filters_and_adds_with_enter(
    qtbot: QtBot, tab: DocumentTab
) -> None:
    tab.new_layout()
    panel = page_of(tab).panel
    assert panel.list.graph_ids() == ["g0", "g1", "g2", "g3"]
    qtbot.waitUntil(
        lambda: all(panel.pictures.of(f"g{i}") is not None for i in range(4)), timeout=10000
    )
    panel.filter.setText("assay 2")
    assert panel.list.graph_ids() == ["g2"]
    panel.list.setFocus()
    panel.list.setCurrentRow(1)
    qtbot.keyClick(panel.list, Qt.Key.Key_Return)
    assert places(tab) == {"g2": (0, 0)}
    panel.filter.setText("nothing like it")
    assert panel.empty.text() == "No graph or image has this name." and not panel.list.isVisible()


def test_the_arrow_keys_reach_the_graphs_of_every_table(qtbot: QtBot, tab: DocumentTab) -> None:
    tab.new_layout()
    graphs = page_of(tab).panel.list
    graphs.setFocus()
    graphs.setCurrentRow(1)
    seen = [graphs.current_graph_id]
    for _ in range(3):
        qtbot.keyClick(graphs, Qt.Key.Key_Down)
        seen.append(graphs.current_graph_id)
    assert seen == ["g0", "g1", "g2", "g3"]


def test_typed_millimetres_place_and_size_the_panel(figure: DocumentTab) -> None:
    page = page_of(figure)
    page.view.select([page.view.panels[0].id])
    page.panel.fields["x"].setValue(12.5)
    page.panel.fields["height"].setValue(40)
    layout = figure.current_layout
    assert layout is not None
    panel = layout.panels[0]
    assert (panel.x, panel.y, panel.height) == (12.5, 0, 40)
    assert undo_steps(figure) == 2


def test_align_and_distribute_are_one_step_each(window: MainWindow, figure: DocumentTab) -> None:
    page = page_of(figure)
    a = window.registry.action
    ids = {p.graph_id: p.id for p in page.view.panels}
    page.view.select([ids["g0"], ids["g3"]])
    assert a("graph.align.top").isEnabled()
    assert not a("layout.distribute.horizontal").isEnabled()
    a("graph.align.left").trigger()
    assert places(figure)["g3"] == (0, 60)
    assert undo_steps(figure) == 1
    figure.document.undo()
    page.view.select_all()
    page.change_panels([replace(p, x=p.x / 2) for p in page.view.selection], "Move")
    page.view.select_all()
    steps = undo_steps(figure)
    a("layout.distribute.vertical").trigger()
    assert undo_steps(figure) in (steps, steps + 1)  # nothing to do is no step


def test_match_style_starts_with_the_graphs_of_the_layout(
    qtbot: QtBot, tab: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab.new_layout()
    page = page_of(tab)
    page.add_graph("g2")
    page.add_graph("g3")
    ticked: list[list[str]] = []

    def look(self: DocumentTab, dialog: QDialog) -> int:
        assert isinstance(dialog, MatchStyleDialog)
        ticked.append(dialog.ticked())
        return 0

    monkeypatch.setattr(DocumentTab, "_exec_dialog", look)
    tab.match_style()
    assert ticked == [["g2", "g3"]]


def test_go_to_graph_shows_it_beside_its_table(window: MainWindow, figure: DocumentTab) -> None:
    page = page_of(figure)
    page.view.select([p.id for p in page.view.panels if p.graph_id == "g2"])
    window.registry.action("layout.go_to_graph").trigger()
    assert figure.current_layout_id is None and figure.current_table_id == "T2"
    assert figure.showing_graph and figure.current_graph_id == "g2"


# --- the page size -------------------------------------------------------------------------


def test_a_smaller_page_moves_nothing_and_says_so(
    window: MainWindow, figure: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = places(figure)
    window.registry.action("layout.page.single").trigger()
    layout = figure.current_layout
    assert layout is not None and (layout.width, layout.height) == (85, 120)
    assert places(figure) == before
    note = page_of(figure).panel.note
    assert note.isVisible() and "4 panels reach past the page" in note.text()
    assert "past the page" in window.statusBar().currentMessage()
    figure.document.undo()
    assert not note.isVisible()

    def custom(self: DocumentTab, dialog: QDialog) -> int:
        assert isinstance(dialog, PageSetupDialog)
        dialog.size_box.setCurrentIndex(dialog.size_box.count() - 1)
        dialog.width_field.setValue(200)
        dialog.height_field.setValue(150)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(DocumentTab, "_exec_dialog", custom)
    window.registry.action("layout.page_setup").trigger()
    layout = figure.current_layout
    assert layout is not None and (layout.width, layout.height) == (200, 150)


# --- deleting graphs and tables ------------------------------------------------------------


def test_the_delete_warnings_name_the_layouts(
    figure: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[DeleteDialog] = []

    def accept(self: DocumentTab, dialog: QDialog) -> int:
        assert isinstance(dialog, DeleteDialog)
        asked.append(dialog)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(DocumentTab, "_exec_dialog", accept)
    figure.delete_graph("g1")
    assert asked[0].items == ["Its panels on the layout “Figure 1”"]
    assert set(places(figure)) == {"g0", "g2", "g3"}
    figure.document.undo()
    assert len(places(figure)) == 4 and figure.current_layout_id is not None

    figure.close_table("T0")
    assert isinstance(asked[1], CloseTableDialog)
    assert "Its panels on the layout “Figure 1”" in asked[1].items
    assert set(places(figure)) == {"g1", "g2", "g3"}
    figure.document.undo()
    assert figure.document.layouts[0].graph_ids == ("g0", "g1", "g2", "g3")


def test_a_closed_project_lets_go_of_its_page(window: MainWindow, figure: DocumentTab) -> None:
    page = page_of(figure)
    assert window.close_tab(figure)
    assert page.view._drawings == {} and page.engine is None


def test_f6_goes_through_the_page_the_side_panel_and_the_tabs(figure: DocumentTab) -> None:
    page = page_of(figure)
    page.view.setFocus()
    figure.focus_next_pane()
    assert page.panel.filter.hasFocus()
    figure.focus_next_pane()
    assert figure.table_tabs.bar.hasFocus()
    figure.focus_next_pane()
    assert page.view.hasFocus()


def test_an_added_table_and_layout_keep_working_without_graphs(tab: DocumentTab) -> None:
    tab.document.execute(AddTable(table("Extra", "T9")))
    tab.new_layout()
    layout = tab.current_layout
    assert layout is not None
    assert not page_of(tab).add_graph("gone")
    assert not page_of(tab).change_panels([Panel("g0", 0, 0, 50, 50)], "Move")
