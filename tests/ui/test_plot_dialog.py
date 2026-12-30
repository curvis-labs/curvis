"""The Plot window: new graphs, Change graph type, the keyboard and large tables."""

from __future__ import annotations

import time

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog
from pytestqt.qtbot import QtBot

from curvis.charts.plot_types import NOTHING_TO_PLOT, Plotter, PlotType, plot_type
from curvis.charts.spec import ChartFamily, ErrorBars, Grouping
from curvis.compute import Scheduler
from curvis.core import AddTable, Document
from curvis.data import Column, ColumnRole, Table
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import MainWindow
from curvis.ui.plot_dialog import PlotDialog
from curvis.ui.plot_widgets import SEARCH_FROM, section_reason, summary
from tests.ui.dialog_samples import (
    many_series_document,
    sample_document,
    survival_document,
    two_way_document,
)
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.unit.charts_tables import column_table, replicate_table

K = Qt.Key


def open_plot(qtbot: QtBot, doc: Document) -> PlotDialog:
    dialog = PlotDialog(doc, Plotter(doc.tables[0], doc.analyses))
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    return dialog


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    return tab


def script(
    monkeypatch: pytest.MonkeyPatch, tab: DocumentTab, *kinds: PlotType, accept: bool = True
) -> list[str]:
    """Run the Plot window without showing it: choose ``kinds`` one after another, then OK.
    Returns the titles of the windows run."""
    seen: list[str] = []

    def run(dialog: QDialog) -> int:
        assert isinstance(dialog, PlotDialog)
        seen.append(dialog.windowTitle())
        for kind in kinds:
            dialog.types.choose(kind)
        dialog.done(int(accept))
        return int(accept)

    monkeypatch.setattr(tab, "_exec_dialog", run)
    return seen


# --- from the main window --------------------------------------------------------------------


def test_plot_makes_a_graph_and_shows_it(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    (seen, steps) = script(monkeypatch, tab), tab.document.undo_stack.count
    window.registry.action("graph.plot").trigger()
    settle(qtbot, tab)
    (graph,) = tab.document.graphs
    assert plot_type(graph) is PlotType.SCATTER
    assert tab.current_graph_id == graph.id and tab.showing_graph
    assert tab.document.undo_stack.count == steps + 1
    assert seen == [f"Plot {tab.document.tables[0].name}"]


def test_cancel_makes_nothing(
    window: MainWindow, tab: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    script(monkeypatch, tab, PlotType.BOX, accept=False)
    window.registry.action("graph.plot").trigger()
    assert tab.document.graphs == []


def test_only_the_series_of_selected_columns_are_ticked(
    window: MainWindow, tab: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert tab.table_view is not None
    tab.table_view.select_columns(5, 5)  # Drug 2
    script(monkeypatch, tab)
    window.registry.action("graph.plot").trigger()
    drug = tab.document.tables[0].replicate_groups[1]
    assert [s.source for s in tab.document.graphs[0].series] == [drug.id]


def test_change_graph_type_is_one_undo_step(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    plot(tab, ChartFamily.XY)
    settle(qtbot, tab)
    before = tab.document.graphs[0]
    seen, steps = script(monkeypatch, tab, PlotType.BOX), tab.document.undo_stack.count
    window.registry.action("graph.type").trigger()
    settle(qtbot, tab)
    assert seen == ["Change graph type"]
    (graph,) = tab.document.graphs
    assert graph.id == before.id and plot_type(graph) is PlotType.BOX
    assert tab.document.undo_stack.count == steps + 1
    assert tab.document.undo_stack.undo_text == "Change graph type to box"
    tab.document.undo()
    assert tab.document.graphs == [before]
    settle(qtbot, tab)


@pytest.mark.parametrize("kinds", [(), (PlotType.VIOLIN, PlotType.SCATTER)])
def test_ok_without_a_change_leaves_the_graph(
    window: MainWindow,
    tab: DocumentTab,
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
    kinds: tuple[PlotType, ...],
) -> None:
    plot(tab, ChartFamily.XY)
    settle(qtbot, tab)
    before, steps = tab.document.graphs, tab.document.undo_stack.count
    seen = script(monkeypatch, tab, *kinds)
    window.registry.action("graph.type").trigger()
    assert len(seen) == 1
    assert tab.document.graphs == before and tab.document.undo_stack.count == steps


# --- the window ------------------------------------------------------------------------------


def test_unavailable_types_say_why(qtbot: QtBot) -> None:
    doc = Document()
    doc.execute(AddTable(column_table()))
    dialog = open_plot(qtbot, doc)
    tiles = dialog.types.tiles
    assert not tiles[PlotType.SCATTER].isEnabled()
    assert tiles[PlotType.SCATTER].toolTip() == "Needs an X column with values."
    assert [r.full_text() for r in dialog.types.reasons] == [
        "Needs an X column with values",
        "Stacked bar: needs series in category groups",
        "",
        "",
        "Needs a Time + Event pair",
        "Needs a two-way ANOVA, a curve fit or a correlation of three or more variables",
    ]
    assert dialog.kind is PlotType.BAR


def test_the_heading_names_the_one_type_that_is_missing() -> None:
    kinds = (PlotType.INTERACTION, PlotType.RESIDUALS)
    problems = {PlotType.INTERACTION: "Needs a two-way ANOVA", PlotType.RESIDUALS: None}
    assert section_reason(problems, kinds) == "Interaction: needs a two-way ANOVA"


def test_a_table_with_nothing_to_plot_says_so(qtbot: QtBot) -> None:
    doc = Document()
    doc.execute(AddTable(Table("T", [Column.new("X", ColumnRole.X, [1.0])])))
    dialog = open_plot(qtbot, doc)
    assert dialog.kind is None and dialog.skeleton.feedback.text() == NOTHING_TO_PLOT
    assert dialog.skeleton.ok_button is not None and not dialog.skeleton.ok_button.isEnabled()
    assert not dialog.series.isVisible() and not dialog.error_bars.isVisible()


def test_every_type_can_be_chosen_with_the_arrow_keys(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, sample_document())
    usable = [k for k, tile in dialog.types.tiles.items() if tile.isEnabled()]
    assert len(usable) == 12 and dialog.kind is usable[0]
    seen = []
    for _ in usable:
        focus = dialog.focusWidget()
        assert focus is dialog.types.tiles[dialog.kind]  # type: ignore[index]
        seen.append(dialog.kind)
        assert dialog.spec is not None and plot_type(dialog.spec) is dialog.kind
        qtbot.keyClick(focus, K.Key_Right)
    assert seen == usable and dialog.kind is usable[0]  # and round to the first
    qtbot.keyClick(dialog.focusWidget(), K.Key_Right)
    qtbot.keyClick(dialog.focusWidget(), K.Key_Down)
    assert dialog.kind is PlotType.HORIZONTAL_BAR
    qtbot.keyClick(dialog.focusWidget(), K.Key_Up)
    assert dialog.kind is PlotType.POINTS_LINE
    qtbot.keyClick(dialog.focusWidget(), K.Key_Up)
    assert dialog.kind is PlotType.POINTS_LINE  # there is no row above


def test_tab_goes_from_the_types_to_the_options_and_enter_plots(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, two_way_document())
    order = []
    for _ in range(9):
        qtbot.keyClick(dialog.focusWidget(), K.Key_Tab)
        order.append(dialog.focusWidget())
    found = [
        w
        for w in order
        if w in (dialog.series, dialog.error_bars, dialog.clusters, dialog.show_points)
    ]
    assert found == [dialog.series, dialog.error_bars, dialog.clusters, dialog.show_points]
    dialog.show_points.setFocus()
    qtbot.keyClick(dialog.show_points, K.Key_Space)
    dialog.error_bars.setFocus()
    qtbot.keyClick(dialog.error_bars, K.Key_Down)
    assert dialog.spec is not None and dialog.spec.show_points
    assert {s.error_bars for s in dialog.spec.series} == {ErrorBars.SEM}
    dialog.types.tiles[PlotType.BAR].setFocus()
    qtbot.keyClick(dialog.types.tiles[PlotType.BAR], K.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_options_follow_the_type(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, two_way_document())
    shown = {
        PlotType.BAR: (True, True, True),
        PlotType.COLUMN_SCATTER: (True, True, False),
        PlotType.VIOLIN: (False, True, True),
        PlotType.QQ_PLOT: (False, False, False),
    }
    for kind, expected in shown.items():
        dialog.types.choose(kind)
        rows = (dialog.error_bars, dialog.clusters, dialog.show_points)
        assert tuple(w.isVisible() for w in rows) == expected, kind
    # What was chosen for one type stays for the others that have it.
    dialog.types.choose(PlotType.BAR)
    dialog.clusters.set_value(Grouping.BY_CATEGORY)
    dialog.clusters.activated.emit(dialog.clusters.currentIndex())
    dialog.types.choose(PlotType.HISTOGRAM)
    dialog.types.choose(PlotType.BOX)
    assert dialog.spec is not None and dialog.spec.grouping is Grouping.BY_CATEGORY


def test_the_options_for_what_values_show_are_reached_and_set_from_the_keyboard(
    qtbot: QtBot,
) -> None:
    cases = (
        (two_way_document, PlotType.STACKED_BAR, "show_as", "stacked_percent"),
        (two_way_document, PlotType.HISTOGRAM, "show_as", "histogram_percent"),
        (two_way_document, PlotType.HISTOGRAM, "cumulative", "cumulative"),
        (two_way_document, PlotType.BEFORE_AFTER, "show_mean", "show_mean"),
        (lambda: many_series_document(2), PlotType.POINTS_LINE, "points", "replicate_points"),
        (survival_document, PlotType.KAPLAN_MEIER, "show_as", "survival_percent"),
    )
    for make, kind, name, option in cases:
        dialog = open_plot(qtbot, make())
        dialog.types.choose(kind)
        dialog.types.tiles[kind].setFocus()
        widget = getattr(dialog.values, name)
        for _ in range(12):
            if dialog.focusWidget() is widget:
                break
            qtbot.keyClick(dialog.focusWidget(), K.Key_Tab)
        assert dialog.focusWidget() is widget, (kind, name)
        assert dialog.spec is not None and not getattr(dialog.spec, option)
        qtbot.keyClick(widget, K.Key_Down if name in ("show_as", "points") else K.Key_Space)
        assert getattr(dialog.spec, option), (kind, name)


def test_every_bar_graph_offers_individual_values(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, two_way_document())
    for kind in (PlotType.BAR, PlotType.HORIZONTAL_BAR, PlotType.STACKED_BAR):
        dialog.types.choose(kind)
        assert dialog.show_points.isVisible(), kind
    dialog.values.show_as.setCurrentIndex(1)
    dialog.values.show_as.activated.emit(1)
    dialog.show_points.click()
    assert dialog.spec is not None
    assert dialog.spec.stacked_percent and dialog.spec.show_points


def test_a_stacked_bar_always_has_clusters(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, two_way_document())
    dialog.clusters.set_value(Grouping.NONE)
    dialog.clusters.activated.emit(dialog.clusters.currentIndex())
    assert dialog.spec is not None and dialog.spec.grouping is Grouping.NONE
    dialog.types.choose(PlotType.STACKED_BAR)
    assert dialog.spec is not None and dialog.spec.grouping is not Grouping.NONE
    assert dialog.clusters.findText("Not grouped") < 0
    dialog.types.choose(PlotType.BAR)
    assert dialog.spec is not None and dialog.spec.grouping is Grouping.NONE


def test_error_bars_become_a_band_on_line_only(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, many_series_document(2))
    assert dialog.error_label.text() == "&Error bars"
    dialog.types.choose(PlotType.LINE_ONLY)
    assert dialog.error_label.text() == "&Error band"
    assert dialog.error_bars.value() is ErrorBars.SD


def test_the_confidence_band_of_survival_curves(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, survival_document())
    assert dialog.kind is PlotType.KAPLAN_MEIER and dialog.show_bands.isChecked()
    dialog.show_bands.click()
    assert dialog.spec is not None and not dialog.spec.show_bands


# --- the series picker -----------------------------------------------------------------------


def test_the_summary_line() -> None:
    names = {"a": "A", "b": "B", "c": "C"}
    assert summary(names, ["a", "b", "c"]) == "All 3 series"
    assert summary(names, ["a", "c"]) == "2 of 3: A, C"
    assert summary(names, []) == "None"
    assert summary({"a": "A"}, ["a"]) == "A"


def test_pick_series_from_50_with_the_keyboard(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, many_series_document(50))
    picker, popup = dialog.series, dialog.series.popup
    size = dialog.size()
    assert picker.currentText() == "All 50 series"
    picker.setFocus()
    qtbot.keyClick(picker, K.Key_Space)
    assert popup.isVisible() and popup.search.hasFocus()
    assert popup.height() < 320  # the list scrolls
    popup.none_button.click()
    assert dialog.spec is None and dialog.skeleton.feedback.text() == "Pick a series to plot."
    qtbot.keyClicks(popup.search, "12")
    assert [picker._names[s] for s in popup.listed()] == [
        n for n in picker._names.values() if "12" in n
    ]
    popup.all_button.click()  # the ones found
    assert len(picker.ticked()) == len(popup.listed()) > 0
    popup.search.clear()
    qtbot.keyClick(popup.search, K.Key_Down)
    popup.list.setCurrentRow(0)
    qtbot.keyClick(popup.list, K.Key_Space)
    assert picker.ticked()[0] == picker.popup.listed()[0]
    qtbot.keyClick(popup.list, K.Key_Escape)
    assert not popup.isVisible() and dialog.isVisible()
    assert dialog.size() == size
    assert dialog.spec is not None
    assert tuple(s.source for s in dialog.spec.series) == picker.ticked()


def test_a_short_list_has_no_search_field(qtbot: QtBot) -> None:
    for count, search in ((SEARCH_FROM - 1, False), (SEARCH_FROM, True)):
        dialog = open_plot(qtbot, many_series_document(count))
        dialog.series.showPopup()
        assert dialog.series.popup.search.isVisible() is search
        dialog.series.hidePopup()


def test_a_click_on_a_row_ticks_it(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, many_series_document(3))
    dialog.series.showPopup()
    rows = dialog.series.popup.list
    at = rows.visualItemRect(rows.item(1)).center()
    qtbot.mouseClick(rows.viewport(), Qt.MouseButton.LeftButton, pos=at)
    assert dialog.series.currentText() == "2 of 3: Control, 6 nM"
    at.setX(rows.visualItemRect(rows.item(1)).left() + 8)  # its check box
    qtbot.mouseClick(rows.viewport(), Qt.MouseButton.LeftButton, pos=at)
    assert dialog.series.currentText() == "All 3 series"


def test_ticks_stay_when_the_type_changes(qtbot: QtBot) -> None:
    dialog = open_plot(qtbot, many_series_document(4))
    dialog.series.tick(dialog.series.ticked()[:1], False)
    ticked = dialog.series.ticked()
    dialog.types.choose(PlotType.BAR)
    assert dialog.series.ticked() == ticked
    assert dialog.spec is not None
    assert tuple(s.source for s in dialog.spec.series) == ticked


# --- large tables ----------------------------------------------------------------------------


def test_a_100_000_row_table_does_not_block_the_window(qtbot: QtBot) -> None:
    rng = np.random.default_rng(1)
    columns = [Column.new("X", ColumnRole.X, np.arange(100_000.0))]
    columns += [Column.new(f"Y{i}", ColumnRole.Y, rng.normal(size=100_000)) for i in range(4)]
    doc = Document()
    doc.execute(AddTable(Table("Big", columns)))
    scheduler = Scheduler(debounce_ms=0)
    try:
        dialog = PlotDialog(doc, Plotter(doc.tables[0]), scheduler=scheduler)
        qtbot.addWidget(dialog)
        for kind in (PlotType.VIOLIN, PlotType.HISTOGRAM, PlotType.BAR):
            start = time.perf_counter()
            dialog.types.choose(kind)
            assert time.perf_counter() - start < 0.25, kind
        qtbot.waitUntil(dialog.preview_ready, timeout=20_000)
        assert dialog.preview.spec == dialog.spec  # only the last one is drawn
        dialog.reject()
    finally:
        scheduler.shutdown()
    QApplication.processEvents()
