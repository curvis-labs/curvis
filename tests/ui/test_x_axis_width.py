"""The X axis is as wide as the plot, whatever was drawn before."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from curvis.charts.axes import page_px
from curvis.charts.builder import default_spec
from curvis.charts.data import compute, gather
from curvis.charts.render_qt.chart_view import ChartView
from curvis.charts.spec import ChartFamily
from tests.unit.charts_tables import column_table


def test_the_x_axis_spans_the_plot_after_a_graph_without_data(qtbot: QtBot) -> None:
    """The bug report: a graph is drawn without its data until they are computed, so its
    X axis gets its ticks later. The axis was then fixed at the width of a tick label."""
    table = column_table()
    spec = default_spec(table, ChartFamily.BAR)
    view = ChartView()
    qtbot.addWidget(view)
    view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    view.resize(*page_px(spec, 96))
    view.show()
    for data in (None, compute(gather(table, spec, {})), None, compute(gather(table, spec, {}))):
        view.render_chart(spec, data)
        qtbot.wait(20)
        plot = view.plot_item.vb.sceneBoundingRect()
        axis = view.plot_item.getAxis("bottom")
        box = axis.mapRectToScene(axis.rect())
        assert box.left() == pytest.approx(plot.left(), abs=1)
        assert box.right() == pytest.approx(plot.right(), abs=1)
