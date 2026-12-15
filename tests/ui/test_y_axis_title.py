"""A Y axis title longer than the plot is high: the plot shrinks so that the title fits
the page, on screen as on export (the image-diff tests compare the two)."""

from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtCore import QRectF, Qt
from pytestqt.qtbot import QtBot

from curvis.charts.axes import PAGE_PAD_PT, page_px, points_to_px
from curvis.charts.builder import default_spec
from curvis.charts.data import compute, gather
from curvis.charts.render_qt.chart_view import ChartView
from curvis.charts.spec import ChartFamily, ChartSpec, LabelAngle
from tests.unit.charts_tables import column_table

DPI = 192


def membrane(y_title: str) -> tuple[ChartSpec, object]:
    """The bug report: bars with turned category labels and a title."""
    table = column_table()
    spec = default_spec(table, ChartFamily.BAR)
    spec = replace(
        spec,
        title="Membrane thickness",
        text_size=12.0,
        x_axis=replace(spec.x_axis, label_angle=LabelAngle.ANGLED),
        y_axis=replace(spec.y_axis, title=y_title),
    )
    return spec, compute(gather(table, spec, {}))


def show(qtbot: QtBot, view: ChartView, y_title: str) -> None:
    spec, data = membrane(y_title)
    view.render_chart(spec, data)  # type: ignore[arg-type]
    for _ in range(4):
        qtbot.wait(1)


def make_view(qtbot: QtBot) -> ChartView:
    spec, _data = membrane("")
    view = ChartView()
    qtbot.addWidget(view)
    view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    view.resize(*page_px(spec, DPI))
    view.show()
    return view


def title_box(view: ChartView) -> QRectF:
    label = view.plot_item.getAxis("left").label
    return label.mapRectToScene(label.boundingRect())


def plot_box(view: ChartView) -> QRectF:
    return view.plot_item.vb.sceneBoundingRect()


def test_a_long_y_axis_title_fits_the_page(qtbot: QtBot) -> None:
    view = make_view(qtbot)
    show(qtbot, view, "Thickness")
    short = plot_box(view)
    show(qtbot, view, "Membrane thickness [nm]")
    page = view.plot_widget.ci.geometry()
    pad = points_to_px(PAGE_PAD_PT, DPI)
    title = title_box(view)
    assert title.top() >= page.top() + pad - 1
    assert title.bottom() <= page.bottom() - pad + 1
    plot = plot_box(view)
    assert plot.bottom() == pytest.approx(short.bottom())  # shrunk at the top only
    assert plot.top() > short.top() + 10


def test_a_shorter_title_gives_the_plot_its_height_back(qtbot: QtBot) -> None:
    view = make_view(qtbot)
    show(qtbot, view, "Thickness")
    short = plot_box(view)
    show(qtbot, view, "Membrane thickness [nm]")
    show(qtbot, view, "Thickness")
    assert plot_box(view) == short


def test_a_title_longer_than_the_page_leaves_the_plot_alone(qtbot: QtBot) -> None:
    view = make_view(qtbot)
    show(qtbot, view, "Thickness")
    short = plot_box(view)
    show(qtbot, view, "Membrane thickness of the cells after treatment [nm]")
    assert plot_box(view) == short
