"""The Graph panel: plotting a table, redrawing after edits and fits, legend clicks and
hover tooltips."""

from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QDialog, QToolTip
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import Hill4Params
from curvis.charts.marks import Rect
from curvis.charts.render_qt.chart_view import EDIT_LABEL_TIP, ChartView, MarksItem
from curvis.charts.richtext import Run, Script
from curvis.charts.spec import ChartFamily, ChartVariant, FitOverlay, Scale
from curvis.core import AddTable, SetCellValue, add_analysis, edit_graph
from curvis.ui.close_table_dialog import DeleteDialog
from curvis.ui.document_tab import GRAPH_TAB, RESULTS_TAB, DocumentTab
from curvis.ui.graph_panel import EMPTY_TEXT
from curvis.ui.main_window import MainWindow
from curvis.ui.title_field import InlineTitleEditor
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


# --- editing legend labels in place (step 10.2) ----------------------------------------


def xy_graph(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> ChartView:
    window.resize(1200, 800)
    window.show()
    window.registry.action("graph.new.xy").trigger()
    settle(qtbot, tab)
    qtbot.wait(20)
    tab.document.undo_stack.clear()
    return chart_of(tab)


def label_editor(tab: DocumentTab) -> InlineTitleEditor:
    editor = tab.graph_panel.label_editor
    assert editor is not None and not editor.is_closed
    return editor


def test_double_click_a_legend_name_to_edit_it(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    chart = xy_graph(window, tab, qtbot)
    formatted: list[bool] = []
    tab.graph_panel.part_format_requested.disconnect()
    tab.graph_panel.part_format_requested.connect(lambda *_: formatted.append(True))
    source = chart.label_sources()[1]
    rect = chart.label_rect(source)
    assert rect is not None
    at = rect.center().toPoint() - chart.plot_widget.pos()
    scene = chart.plot_widget.mapToScene(at)
    assert chart.tooltip_at(QPointF(scene)) == EDIT_LABEL_TIP
    viewport = chart.plot_widget.viewport()
    qtbot.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=at)
    qtbot.mouseDClick(viewport, Qt.MouseButton.LeftButton, pos=at)
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=at)
    editor = label_editor(tab)
    assert editor.edit.text() == "Drug" and editor.edit.textCursor().selectedText() == "Drug"
    assert chart.rect().contains(editor.geometry())
    qtbot.keyClicks(editor.edit, "Drug A")
    qtbot.keyClick(editor.edit, Qt.Key.Key_Return)
    assert editor.is_closed and not formatted
    settle(qtbot, tab)
    assert chart.legend_names() == ["Control", "Drug A"]
    assert [g.name for g in tab.document.tables[0].replicate_groups] == ["Control", "Drug"]
    assert tab.document.undo_stack.count == 1
    tab.document.undo()
    settle(qtbot, tab)
    assert chart.legend_names() == ["Control", "Drug"]
    # Elsewhere on the graph a double-click still opens the Format dialog.
    corner = QPoint(5, 5)
    qtbot.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=corner)
    qtbot.mouseDClick(viewport, Qt.MouseButton.LeftButton, pos=corner)
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=corner)
    assert formatted == [True]


def test_tab_goes_through_the_labels_and_esc_cancels(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    chart = xy_graph(window, tab, qtbot)
    window._update_state()
    window.registry.action("graph.legend_labels").trigger()
    first = label_editor(tab)
    assert first.edit.text() == "Control"
    qtbot.keyClicks(first.edit, "Vehicle")
    qtbot.keyClick(first.edit, Qt.Key.Key_Tab)
    assert first.is_closed
    second = label_editor(tab)
    assert second.edit.text() == "Drug"
    settle(qtbot, tab)  # the graph is drawn with the first label: the field stays open
    rect = chart.label_rect(chart.label_sources()[1])
    assert rect is not None and abs(second.geometry().center().y() - rect.center().y()) <= 2
    assert not second.is_closed
    qtbot.keyClicks(second.edit, "nope")
    qtbot.keyClick(second.edit, Qt.Key.Key_Escape)
    assert second.is_closed and chart.legend_names() == ["Vehicle", "Drug"]
    assert tab.document.undo_stack.count == 1
    # Shift+Tab goes back; leaving a label as it is adds no undo step.
    tab.edit_legend_label(chart.label_sources()[1])
    third = label_editor(tab)
    qtbot.keyClick(third.edit, Qt.Key.Key_Backtab)
    assert third.is_closed
    assert label_editor(tab).edit.text() == "Vehicle"
    # A blank label gives the name in the table back; a click elsewhere keeps it.
    label_editor(tab).edit.setText("")
    label_editor(tab).commit()
    settle(qtbot, tab)
    assert chart.legend_names() == ["Control", "Drug"]


def test_format_keys_work_in_place(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    """Ctrl+Shift+= is Calculate in the window, but superscript in the field."""
    chart = xy_graph(window, tab, qtbot)
    tab.edit_legend_label()
    editor = label_editor(tab)
    qtbot.keyClicks(editor.edit, "10")
    qtbot.keyClick(
        editor.edit,
        Qt.Key.Key_Equal,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    qtbot.keyClicks(editor.edit, "-3")
    qtbot.keyClick(editor.edit, Qt.Key.Key_Return)
    settle(qtbot, tab)
    plan = chart.legend_plan
    assert plan is not None
    assert plan.entries[0] == (Run("10"), Run("-3", script=Script.SUPER))
    assert chart.legend_texts() == ["10-3", "Drug"]


def test_editing_labels_needs_a_legend(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    window._update_state()
    action = window.registry.action("graph.legend_labels")
    assert not action.isEnabled()
    xy_graph(window, tab, qtbot)
    window._update_state()
    assert action.isEnabled()
    graph = tab.document.graphs[0]
    tab.document.execute(edit_graph(tab.document, replace(graph, show_legend=False)))
    window._update_state()
    assert not action.isEnabled()
    assert not tab.edit_legend_label()
