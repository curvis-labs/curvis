"""Which series of a graph is under the pointer (``ChartView.series_at``), and *Format graph…*
in the graph's own menu opening the Format dialog with that series selected (step 10.3)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QMenu
from pytestqt.qtbot import QtBot

from curvis.charts.builder import default_spec, with_variant
from curvis.charts.data import CurveData, compute, gather
from curvis.charts.render_qt.chart_view import ChartView
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorBarStyle,
    ErrorDisplay,
    LineStyle,
    Symbol,
)
from curvis.core import AddTable
from curvis.data import Table
from curvis.ui.format_dialog import AXES, GRAPH, SERIES, FormatDialog
from curvis.ui.main_window import MainWindow
from tests.ui.helpers import plot as make_graph
from tests.ui.test_graph_panel import chart_of, settle
from tests.ui.test_legend_place import draw, view_of
from tests.unit.charts_tables import column_table, replicate_table, survival_table


def xy(**style: object) -> tuple[Table, ChartSpec]:
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    series = tuple(replace(s, **style) for s in spec.series)  # type: ignore[arg-type]
    return table, replace(spec, series=series)


def drawn(qtbot: QtBot, table: Table, spec: ChartSpec) -> ChartView:
    view = view_of(qtbot, spec)
    draw(qtbot, view, spec, compute(gather(table, spec, {})))
    return view


def place(view: ChartView, x: float, y: float) -> QPointF:
    """A place in plot coordinates, in the view's."""
    return view._from_scene(view.plot_item.vb.mapViewToScene(QPointF(x, y)))


def sources(spec: ChartSpec) -> list[str]:
    return [s.source for s in spec.series]


def test_a_symbol_and_its_error_bar(qtbot: QtBot) -> None:
    table, spec = xy(line_style=LineStyle.NONE, error_bars=ErrorBars.RANGE)
    view = drawn(qtbot, table, spec)
    for series, _item in view._drawn.xy:
        at = place(view, series.px[2], series.py[2])
        assert view.series_at(at) == (series.source,)
        end = place(view, series.px[2], series.py[2] + series.err_high[2])
        assert view.series_at(end) == (series.source,)
    assert view.series_at(view.plot_rect().center()) == ()
    assert view.series_at(QPointF(1, 1)) == ()  # outside the plot


def test_a_line_between_two_points(qtbot: QtBot) -> None:
    table, spec = xy(symbol=Symbol.NONE, line_style=LineStyle.SOLID, error_bars=ErrorBars.NONE)
    view = drawn(qtbot, table, spec)
    for series, _item in view._drawn.xy:
        middle = (series.px[-2] + series.px[-1]) / 2, (series.py[-2] + series.py[-1]) / 2
        assert view.series_at(place(view, *middle)) == (series.source,)


def test_a_hidden_series_is_found_in_the_legend_only(qtbot: QtBot) -> None:
    table, spec = xy()
    first = spec.series[0].source
    view = drawn(qtbot, table, spec.with_series_visible(first, False))
    series = view._drawn.xy[0][0]
    assert view.series_at(place(view, series.px[2], series.py[2])) == ()
    for source, (sample, label) in zip(view.label_sources(), view.legend.items, strict=True):
        for part in (sample, label):
            at = view._from_scene(part.sceneBoundingRect().center())
            assert view.series_at(at) == (source,)


def test_a_fitted_curve_and_an_error_band(qtbot: QtBot) -> None:
    table, spec = xy(
        error_bars=ErrorBars.RANGE, error_style=ErrorBarStyle(show_as=ErrorDisplay.BAND)
    )
    view = view_of(qtbot, spec)
    data = compute(gather(table, spec, {}))
    second = data.xy[1]
    px = np.linspace(second.px[0], second.px[-1], 50)
    flat = np.full(50, 30.0)
    curve = CurveData(second.source, "Fit", px, flat, flat, flat, False)
    draw(qtbot, view, spec, replace(data, curves=(curve,)))
    assert view.series_at(place(view, px[25], 30.0)) == (second.source,)
    assert {source for source, _item in view._drawn.areas} == set(sources(spec))


@pytest.mark.parametrize("variant", ["bar", "horizontal_bar", "box", "violin", "column_scatter"])
def test_bars_and_boxes(qtbot: QtBot, variant: str) -> None:
    table = column_table()
    spec = with_variant(default_spec(table, ChartFamily.BAR), ChartVariant(variant), table)
    view = drawn(qtbot, table, spec)
    assert {h.source for h in view._drawn.hits} == set(sources(spec))
    for hit in view._drawn.hits:
        at = place(view, (hit.x0 + hit.x1) / 2, (hit.y0 + hit.y1) / 2)
        assert view.series_at(at) == (hit.source,)


def test_survival_curves_and_their_bands(qtbot: QtBot) -> None:
    table = survival_table()
    spec = replace(default_spec(table, ChartFamily.SURVIVAL), show_bands=True)
    view = drawn(qtbot, table, spec)
    for curve, _item in view._drawn.survival:
        # At the end, where the curves are apart
        assert view.series_at(place(view, curve.px[-1], curve.py[-1])) == (curve.source,)
    assert [source for source, _item in view._drawn.areas] == sources(spec)


def test_format_graph_opens_with_the_series_pointed_at(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    make_graph(tab, ChartFamily.XY)
    settle(qtbot, tab)
    chart, panel = chart_of(tab), tab.graph_panel
    opened: list[tuple[int, list[str], int]] = []

    def look(dialog: FormatDialog) -> bool:
        row = dialog.series_list.currentRow()
        opened.append((dialog.tabs.currentIndex(), dialog.selected_sources(), row))
        return False

    def first_action(menu: QMenu, _pos: object) -> None:
        menu.actions()[0].trigger()

    monkeypatch.setattr(tab, "_exec_dialog", look)
    monkeypatch.setattr(panel, "_exec_menu", first_action)
    first, second = sources(tab.document.graphs[0])
    series = chart._drawn.xy[1][0]
    panel._show_chart_menu(place(chart, series.px[2], series.py[2]).toPoint())
    panel._show_chart_menu(chart.plot_rect().center().toPoint())  # on no series
    assert opened == [(SERIES, [second], 1), (SERIES, [first], 0)]


def test_a_double_click_formats_what_is_under_the_pointer(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    make_graph(tab, ChartFamily.XY)
    settle(qtbot, tab)
    window.show()
    chart = chart_of(tab)
    opened: list[tuple[int, int, list[str]]] = []

    def look(dialog: FormatDialog) -> bool:
        axis = dialog.axes_list.currentRow()
        opened.append((dialog.tabs.currentIndex(), axis, dialog.selected_sources()))
        return False

    monkeypatch.setattr(tab, "_exec_dialog", look)
    first, second = sources(tab.document.graphs[0])
    series, plot = chart._drawn.xy[1][0], chart.plot_rect()
    places = {
        "series": place(chart, series.px[2], series.py[2]),
        "title": chart._from_scene(chart.title.sceneBoundingRect().center()),
        "X": QPointF(plot.center().x(), plot.bottom() + 12),
        "Y": QPointF(plot.left() - 12, plot.center().y()),
        "legend": chart._from_scene(chart.legend.items[1][0].sceneBoundingRect().center()),
    }
    left, viewport = Qt.MouseButton.LeftButton, chart.plot_widget.viewport()
    for position in places.values():
        at = position.toPoint() - chart.plot_widget.pos()
        qtbot.mouseClick(viewport, left, pos=at)
        qtbot.mouseDClick(viewport, left, pos=at)
        qtbot.mouseRelease(viewport, left, pos=at)
    assert opened == [
        (SERIES, 0, [second]),
        (GRAPH, 0, [first]),
        (AXES, 0, [first]),
        (AXES, 1, [first]),
        (SERIES, 0, [second]),
    ]
    assert all(s.visible for s in tab.document.graphs[0].series)


def test_a_shared_legend_entry_selects_all_its_series(qtbot: QtBot) -> None:
    from tests.ui.dialog_samples import graph_document

    doc, graph_id = graph_document("bar")
    spec = doc.graph(graph_id)
    view = drawn(qtbot, doc.table("t"), spec)
    entries = view._drawn.entries
    for source, (sample, _label) in zip(view.label_sources(), view.legend.items, strict=True):
        at = view._from_scene(sample.sceneBoundingRect().center())
        assert view.series_at(at) == entries[source] != ()


def test_inside_an_error_band_without_symbols_or_line(qtbot: QtBot) -> None:
    band = ErrorBarStyle(show_as=ErrorDisplay.BAND)
    table, spec = xy(
        symbol=Symbol.NONE,
        line_style=LineStyle.NONE,
        error_bars=ErrorBars.RANGE,
        error_style=band,
    )
    view = drawn(qtbot, table, spec)
    for series, _item in view._drawn.xy:
        middle = (series.px[-2] + series.px[-1]) / 2, (series.py[-2] + series.py[-1]) / 2
        assert view.series_at(place(view, *middle)) == (series.source,)
