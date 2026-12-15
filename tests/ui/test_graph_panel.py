"""The Graph panel: plotting a table, redrawing after edits and fits, legend clicks and
hover tooltips."""

from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QDialog, QToolTip
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import Hill4Params
from curvis.charts.marks import Rect
from curvis.charts.render_qt.chart_view import ChartView, MarksItem
from curvis.charts.spec import ChartFamily, ChartVariant, FitOverlay, Scale
from curvis.core import AddTable, SetCellValue, add_analysis, edit_graph
from curvis.ui.close_table_dialog import DeleteDialog
from curvis.ui.document_tab import GRAPH_TAB, RESULTS_TAB, DocumentTab
from curvis.ui.graph_panel import EMPTY_TEXT
from curvis.ui.main_window import MainWindow
from tests.unit.charts_tables import column_table, replicate_table, sigmoid_table


def settle(qtbot: QtBot, tab: DocumentTab) -> None:
    engine = tab.graph_engine
    assert engine is not None
    qtbot.waitUntil(
        lambda: (
            not any(engine.is_stale(g.id) for g in tab.document.graphs)
            and all(g.id in engine.data for g in tab.document.graphs)
        ),
        timeout=10_000,
    )


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    return tab


def chart_of(tab: DocumentTab) -> ChartView:
    chart = tab.graph_panel.chart
    assert chart is not None
    return chart


def test_empty_state_until_a_graph_is_made(tab: DocumentTab) -> None:
    tab.show_graph()
    assert tab.graph_panel.stack.currentWidget() is tab.graph_panel.empty
    assert tab.graph_panel.empty.text() == EMPTY_TEXT


def test_plot_xy_from_the_menu(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    window.registry.action("graph.new.xy").trigger()
    settle(qtbot, tab)
    assert tab.side_tabs.currentIndex() == GRAPH_TAB
    (graph,) = tab.document.graphs
    assert tab.current_graph_id == graph.id
    chart = chart_of(tab)
    assert [s.name for s, _item in chart._drawn.xy] == ["Control", "Drug"]
    assert [source for source, _ in chart.legend_entries()] == [s.source for s in graph.series]
    assert window.registry.action("graph.delete").isEnabled()
    assert tab.graph_panel.combo.currentText() == "XY graph · Assay"


def test_graph_redraws_after_a_data_edit(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    table = tab.document.tables[0]
    first = table.group_columns(table.replicate_groups[0].id)[0]
    tab.document.execute(SetCellValue(table.id, first.id, 0, 40.0))
    assert tab.graph_panel.badge.isVisibleTo(tab.graph_panel)
    settle(qtbot, tab)
    series, item = chart_of(tab)._drawn.xy[0]
    assert series.y[0] == pytest.approx((40 + 11 + 12) / 3)
    _x, y = item.getData()
    assert y[0] == pytest.approx(21.0)
    assert not tab.graph_panel.badge.isVisibleTo(tab.graph_panel)


def click_legend(qtbot: QtBot, chart: ChartView, index: int) -> None:
    _source, sample = chart.legend_entries()[index]
    view = chart.plot_widget
    pos = view.mapFromScene(sample.sceneBoundingRect().center())
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)


def test_legend_click_hides_a_series_as_an_undo_step(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    chart = chart_of(tab)
    control = tab.document.tables[0].replicate_groups[0]
    click_legend(qtbot, chart, 0)
    graph = tab.document.graphs[0]
    assert graph.series_for(control.id).visible is False  # type: ignore[union-attr]
    assert tab.document.undo_stack.undo_text == "Hide series 'Control'"
    settle(qtbot, tab)
    assert not chart._drawn.xy[0][1].isVisible()
    assert chart._drawn.xy[1][1].isVisible()

    tab.document.undo()
    settle(qtbot, tab)
    assert chart._drawn.xy[0][1].isVisible()
    assert tab.document.graphs[0].series_for(control.id).visible is True  # type: ignore[union-attr]


def point_scene_pos(chart: ChartView, series: int, index: int) -> QPointF:
    data, _item = chart._drawn.xy[series]
    vb = chart.plot_item.vb
    return vb.mapViewToScene(QPointF(float(data.px[index]), float(data.py[index])))


def test_hovering_a_point_shows_its_table_values(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    chart = chart_of(tab)
    chart.resize(640, 480)
    qtbot.wait(10)
    text = chart.tooltip_at(point_scene_pos(chart, 1, 2))
    assert text is not None
    assert text.splitlines() == [
        "Drug · row 3",
        "Dose (µM): 0.1",
        "Mean: 55.00",
        "SD: 1.000",
        "n: 3",
        "Values: 54, 55, 56",
    ]
    far = point_scene_pos(chart, 1, 2) + QPointF(40, 40)
    assert chart.tooltip_at(far) is None


def test_tooltip_stays_while_the_pointer_rests(tab: DocumentTab, qtbot: QtBot) -> None:
    """Qt sends a tooltip event when the pointer rests; the graphics scene answers it by
    hiding tooltips no item set, so the chart answers it itself."""
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    chart = chart_of(tab)
    chart.resize(640, 480)
    chart.show()
    qtbot.waitExposed(chart)
    view = chart.plot_widget
    at = view.mapFromScene(point_scene_pos(chart, 1, 2))
    chart._on_mouse_moved(view.mapToScene(at))
    assert QToolTip.isVisible()
    rest = QHelpEvent(QEvent.Type.ToolTip, at, view.viewport().mapToGlobal(at))
    QApplication.sendEvent(view.viewport(), rest)
    assert rest.isAccepted()
    qtbot.wait(600)  # longer than Qt's delay before it hides a tooltip
    assert QToolTip.isVisible()
    assert QToolTip.text().startswith("Drug · row 3")
    QToolTip.hideText()


def test_tooltip_on_a_log_axis_shows_the_typed_x(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    graph = tab.document.graphs[0]
    log = replace(graph, x_axis=replace(graph.x_axis, scale=Scale.LOG))
    tab.document.execute(edit_graph(tab.document, log))
    settle(qtbot, tab)
    chart = chart_of(tab)
    data, _ = chart._drawn.xy[0]
    np.testing.assert_allclose(data.px, np.log10(data.x))
    text = chart.tooltip_at(point_scene_pos(chart, 0, 0))
    assert text is not None and "Dose (µM): 0.001" in text.splitlines()


def assert_page_fits(chart: ChartView) -> None:
    """The whole page is drawn inside the view: nothing is cropped."""
    view = chart.plot_widget
    page = view.ci.geometry()
    assert page.width() == pytest.approx(view.width(), abs=0.5)
    assert page.height() == pytest.approx(view.height(), abs=0.5)
    assert chart.plot_item.geometry().bottom() <= view.height() + 0.5


def test_a_smaller_page_fits_the_panel(tab: DocumentTab, qtbot: QtBot) -> None:
    """From a tall page to a wide one the zoom goes down; the axes, title and legend of
    the old zoom must not keep the layout taller than the panel (the page was cropped)."""
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    chart = chart_of(tab)
    chart.resize(500, 800)
    qtbot.wait(10)
    graph = tab.document.graphs[0]
    for aspect in ("tall", "wide", "square", "wide"):
        tab.document.execute(edit_graph(tab.document, replace(graph, aspect_ratio=aspect)))
        settle(qtbot, tab)
        assert_page_fits(chart)


def test_a_narrower_panel_fits_the_page(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    chart = chart_of(tab)
    chart.resize(1200, 800)
    qtbot.wait(10)
    assert_page_fits(chart)
    chart.resize(400, 800)
    qtbot.wait(10)
    assert_page_fits(chart)


def test_bar_and_box(window: MainWindow, qtbot: QtBot) -> None:
    tab = window.new_document()
    tab.document.execute(AddTable(column_table(), 0))
    assert not window.registry.action("graph.new.xy").isEnabled()
    window.registry.action("graph.new.bar").trigger()
    settle(qtbot, tab)
    chart = chart_of(tab)
    assert [c.name for c in chart._drawn.categories] == ["Control", "Treated"]
    vb = chart.plot_item.vb
    inside = vb.mapViewToScene(QPointF(0.0, 1.0))
    assert chart.tooltip_at(inside) == "Control\nMean: 3.750\nSD: 3.096\nn: 4"
    assert chart.legend_entries() == []  # bars are named on the axis

    box = replace(tab.document.graphs[0], variant=ChartVariant.BOX)
    tab.document.execute(edit_graph(tab.document, box))
    settle(qtbot, tab)
    marks = [item for item in chart.plot_item.items if isinstance(item, MarksItem)]
    assert len(marks) == 1
    # A box (Q1 to Q3) per series, lightly filled in its colour.
    boxes = [s for s in marks[0]._marks.shapes if isinstance(s, Rect)]
    assert len(boxes) == len(chart.spec.series) and all(b.fill_alpha < 1 for b in boxes)
    text = chart.tooltip_at(vb.mapViewToScene(QPointF(1.0, 6.0)))
    assert text is not None and text.startswith("Treated\nMaximum: 7")


def test_a_new_fit_is_overlaid_on_the_xy_graphs(window: MainWindow, qtbot: QtBot) -> None:
    tab = window.new_document()
    tab.document.execute(AddTable(sigmoid_table(), 0))
    tab.plot(ChartFamily.XY)
    tab.plot(ChartFamily.BAR)
    settle(qtbot, tab)
    table = tab.document.tables[0]
    fit = Analysis("hill_4pl", table.id, (table.replicate_groups[0].id,), Hill4Params())
    command = tab._with_overlays(add_analysis(tab.document, fit), fit)
    tab.document.execute(command)
    xy, bar = tab.document.graphs
    assert xy.overlays == (FitOverlay(fit.id),) and xy.x_axis.scale is Scale.LOG
    assert bar.overlays == ()
    tab.graph_panel.set_current(xy.id)
    qtbot.waitUntil(lambda: bool(chart_of(tab).data and chart_of(tab).data.curves), timeout=10_000)
    tab.document.undo()  # one step: the fit and its overlay
    assert tab.document.analyses == [] and tab.document.graphs[0].overlays == ()


def test_delete_graph_and_switch_panels(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def exec_dialog(self: DocumentTab, dialog: QDialog) -> int:
        assert isinstance(dialog, DeleteDialog)
        asked.append(dialog.lead.text())
        return QDialog.DialogCode.Accepted if len(asked) > 1 else QDialog.DialogCode.Rejected

    monkeypatch.setattr(DocumentTab, "_exec_dialog", exec_dialog)
    tab.plot(ChartFamily.XY)
    settle(qtbot, tab)
    window.registry.action("view.results").trigger()
    assert tab.side_tabs.currentIndex() == RESULTS_TAB
    window.registry.action("view.graph").trigger()
    assert tab.side_tabs.currentIndex() == GRAPH_TAB
    window.registry.action("graph.delete").trigger()  # Cancel
    assert len(tab.document.graphs) == 1
    assert asked == ["Deleting “XY graph · Assay” removes the graph from the project."]
    window.registry.action("graph.delete").trigger()  # Delete graph
    assert tab.document.graphs == []
    assert tab.graph_panel.stack.currentWidget() is tab.graph_panel.empty
    assert not window.registry.action("graph.delete").isEnabled()
    tab.document.undo()
    settle(qtbot, tab)
    assert tab.graph_panel.stack.currentWidget() is chart_of(tab)


# --- renaming -------------------------------------------------------------------------------


def combo_texts(tab: DocumentTab) -> list[str]:
    combo = tab.graph_panel.combo
    return [combo.itemText(i) for i in range(combo.count())]


def two_graphs(window: MainWindow, tab: DocumentTab) -> None:
    window.registry.action("graph.new.xy").trigger()
    window.registry.action("graph.new.xy").trigger()
    tab.document.undo_stack.clear()
    assert combo_texts(tab) == ["XY graph · Assay", "XY graph 2 · Assay"]


def test_rename_a_graph_in_place(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    two_graphs(window, tab)
    window.registry.action("graph.rename").trigger()
    editor = tab.graph_panel.editor
    assert editor is not None and editor.text() == "XY graph 2" and editor.selectedText()
    qtbot.keyClicks(editor, "Dose response")
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    assert editor.is_closed
    assert combo_texts(tab) == ["XY graph · Assay", "Dose response"]
    assert tab.graph_panel.combo.currentText() == "Dose response"
    assert tab.document.undo_stack.count == 1
    tab.document.undo()
    assert combo_texts(tab) == ["XY graph · Assay", "XY graph 2 · Assay"]


def test_a_taken_graph_name_keeps_the_old_name(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    two_graphs(window, tab)
    tab.rename_graph()
    editor = tab.graph_panel.editor
    assert editor is not None
    qtbot.keyClicks(editor, "xy graph")
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    assert editor.is_closed and combo_texts(tab) == ["XY graph · Assay", "XY graph 2 · Assay"]
    assert "already a graph called 'XY graph · Assay'" not in window.statusBar().currentMessage()
    assert "already a graph called 'XY graph'" in window.statusBar().currentMessage()
    assert tab.document.undo_stack.count == 0


def test_esc_cancels_a_graph_rename(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    two_graphs(window, tab)
    tab.rename_graph()
    editor = tab.graph_panel.editor
    assert editor is not None
    qtbot.keyClicks(editor, "Nope")
    qtbot.keyClick(editor, Qt.Key.Key_Escape)
    assert editor.is_closed and combo_texts(tab) == ["XY graph · Assay", "XY graph 2 · Assay"]
    assert tab.document.undo_stack.count == 0


def test_rename_shortcut(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    two_graphs(window, tab)
    action = window.registry.action("graph.rename")
    assert action.shortcut().toString() == "Ctrl+Shift+M"
    window._update_state()
    qtbot.keyClick(
        window,
        Qt.Key.Key_M,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    editor = tab.graph_panel.editor
    assert editor is not None and editor.text() == "XY graph 2"
    editor.cancel()


def test_graph_list_context_menu_renames(window: MainWindow, tab: DocumentTab) -> None:
    two_graphs(window, tab)
    menu = tab.graph_panel.context_menu()
    assert menu is not None
    rename, match = menu.actions()  # Match style… since step 6.4
    assert rename.text() == "&Rename graph"
    assert match.text() == "Match st&yle…"
    rename.trigger()
    editor = tab.graph_panel.editor
    assert editor is not None and editor.text() == "XY graph 2"
    editor.cancel()


def test_rename_needs_a_graph(window: MainWindow, tab: DocumentTab) -> None:
    window._update_state()
    assert not window.registry.action("graph.rename").isEnabled()
    assert tab.graph_panel.context_menu() is None
    window.registry.action("graph.new.xy").trigger()
    window._update_state()
    assert window.registry.action("graph.rename").isEnabled()
