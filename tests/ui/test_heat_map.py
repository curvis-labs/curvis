"""Heat maps in the window: drawn alike on screen and in exports, their tooltips, and the
Plot and Format dialogs."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from curvis.charts.axes import axes_layout
from curvis.charts.color_scales import rgb_of, table
from curvis.charts.data import ChartData
from curvis.charts.heat_map import Cell
from curvis.charts.marks import bar_marks
from curvis.charts.parts import ChartPart
from curvis.charts.plot_types import PlotType
from curvis.charts.render_mpl import figure
from curvis.charts.spec import ROW_NUMBERS, ChartFamily, ChartSpec
from curvis.charts.style import SavedStyle, extract_style
from curvis.core import AddTable, add_analysis
from curvis.core.style_commands import save_style
from curvis.ui.document_tab import DocumentTab
from curvis.ui.format_dialog import AXES, COLORS, SERIES, FormatDialog
from curvis.ui.main_window import MainWindow
from curvis.ui.plot_dialog import PlotDialog
from curvis.ui.style_actions import sample_document
from curvis.ui.style_dialogs import EditStyleDialog
from tests.ui.helpers import plot
from tests.ui.image_diff import draw_both, miss
from tests.ui.test_graph_panel import chart_of
from tests.ui.test_image_diff import PAGE_THRESHOLD, SCALE, _exported, theme  # noqa: F401
from tests.ui.test_interaction_graph import settle_all
from tests.unit.heat_map_cases import GRAPHS, correlation_of, expression_table, look

CELL_ERROR = 3
"""Largest difference of a cell's colour from its own, in 8-bit steps."""


def wrong_cells(spec: ChartSpec, data: ChartData, image: np.ndarray, box: tuple[float, ...]) -> int:
    """How many cells (and how much of the colour bar) do not have their colour in ``image``,
    whose plot area is ``box``. They are looked at near a corner, away from their value and
    the line through an empty one."""
    layout = axes_layout(spec, data, (0.0, 0.0))
    marks = bar_marks(spec, data, layout)
    width, height = layout.x.high - layout.x.low, layout.y.high - layout.y.low
    wrong = 0
    for cells in marks.cells:
        rows, columns = cells.colors.shape[:2]
        w, h = (cells.x1 - cells.x0) / columns, (cells.y1 - cells.y0) / rows
        bar = columns == 1
        off = 0.2 if rows < 20 else 0.35  # small cells: away from their edges
        for i in range(rows // 10, rows - rows // 10) if bar else range(rows):
            for j in range(columns):
                x = cells.x0 + (j + (0.5 if bar else off)) * w
                y = cells.y0 + (i + (0.5 if bar else off)) * h
                px = int(box[0] + (x - layout.x.low) / width * box[2])
                py = int(box[1] + (y - layout.y.low) / height * box[3])
                seen = image[py, px].astype(int)
                if np.abs(seen - cells.colors[i, j]).max() > (12 if bar else CELL_ERROR):
                    wrong += 1
    return wrong


@pytest.mark.parametrize("graph", GRAPHS)
def test_the_screen_and_the_export_match(graph: str, theme: str) -> None:  # noqa: F811
    spec, data = GRAPHS[graph]()
    screen, screen_box, export, export_box = draw_both(spec, data)
    assert np.allclose(screen_box, export_box, atol=5)
    assert wrong_cells(spec, data, np.asarray(screen), screen_box) == 0
    assert wrong_cells(spec, data, np.asarray(export), export_box) == 0
    ink = [rgb_of(spec.palette.ink)]
    found = [tuple(int(c) for c in color) for color in ink]
    page = tuple(int(c) for c in rgb_of(spec.palette.page))
    assert miss(screen, export, found, 8, page) <= PAGE_THRESHOLD  # type: ignore[arg-type]


@pytest.mark.parametrize("fmt", ["png", "tiff", "svg", "pdf"])
@pytest.mark.parametrize("graph", ["values", "typed-range", "matrix"])
def test_every_export_has_the_cells(
    graph: str, fmt: str, qapp: QApplication, tmp_path: Path
) -> None:
    spec, data = GRAPHS[graph]()
    box = draw_both(spec, data)[3]
    image = np.asarray(_exported(spec, data, fmt, tmp_path))
    assert wrong_cells(spec, data, image, box) == 0


@pytest.mark.parametrize("fmt", ["svg", "pdf"])
def test_no_lines_show_between_vector_cells(fmt: str, qapp: QApplication, tmp_path: Path) -> None:
    """Cells of one colour look like one area."""
    spec, data = GRAPHS["small-cells"]()
    assert data.heat is not None
    even = np.full_like(data.heat.values, 5.0)
    state = np.zeros_like(data.heat.state)
    data = replace(data, heat=replace(data.heat, values=even, cells=even, state=state))
    x, y, w, h = (round(v) for v in draw_both(spec, data)[3])
    layout = axes_layout(spec, data, (0.0, 0.0))
    share = 40 / (layout.x.high - layout.x.low)  # the cells, without the colour bar
    image = np.asarray(_exported(spec, data, fmt, tmp_path)).astype(int)
    inside = image[y + 6 : y + h - 6, x + 6 : x + int(w * share) - 6]
    assert np.abs(inside - inside[0, 0]).max() <= 2


def test_very_many_cells_are_exported_as_an_image(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
) -> None:
    spec, data = GRAPHS["matrix"]()
    monkeypatch.setattr(figure, "MAX_VECTOR_CELLS", 30)
    box = draw_both(spec, data)[3]
    for fmt in ("svg", "pdf"):
        image = np.asarray(_exported(spec, data, fmt, tmp_path))
        assert wrong_cells(spec, data, image, box) == 0
    assert SCALE == 2.0


# --- in the window -------------------------------------------------------------------------


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(expression_table(), 0))
    return tab


def test_a_heat_map_in_the_graph_panel(tab: DocumentTab, qtbot: QtBot) -> None:
    assert plot(tab, PlotType.HEAT_MAP)
    settle_all(qtbot, tab)
    chart = chart_of(tab)
    chart.resize(700, 520)
    qtbot.wait(20)
    vb = chart.plot_item.vb
    tip = chart.tooltip_at(vb.mapViewToScene(QPointF(1.2, 0.3)))
    value = tab.document.tables[0].column("s2").values[0]
    assert tip == f"Sample 2 · Gene 1\nValue: {value:g}"
    assert chart.layout_ is not None and chart.layout_.color_bar is not None
    middle = sum(chart.layout_.color_bar) / 2
    on_bar = vb.mapViewToScene(QPointF(middle, 3.0))
    at = QPointF(chart.plot_widget.mapFromScene(on_bar) + chart.plot_widget.pos())
    assert chart.part_at(at) is ChartPart.COLOR_BAR
    assert chart.tooltip_at(on_bar) is None


def test_the_matrix_follows_and_goes_with_its_correlation(
    tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curvis.core import SetCellValue

    analysis = correlation_of(tab.document.tables[0])
    tab.document.execute(add_analysis(tab.document, analysis))
    assert plot(tab, PlotType.CORRELATION_MATRIX)
    settle_all(qtbot, tab)
    graph = tab.document.graphs[0]
    assert tab.graph_engine is not None
    before = tab.graph_engine.data[graph.id].heat
    tab.document.execute(SetCellValue("t", "s1", 0, 40.0))
    settle_all(qtbot, tab)
    after = tab.graph_engine.data[graph.id].heat
    assert before is not None and after is not None
    assert before.values[0, 1] != after.values[0, 1]
    asked: list[list[str]] = []

    def confirm(dialog: object) -> bool:
        asked.append(list(getattr(dialog, "items", [])))
        return True

    monkeypatch.setattr(tab, "_confirm", confirm)
    assert tab.delete_analysis(analysis.id)
    assert asked == [["1 heat map drawn from it"]] and tab.document.graphs == []
    tab.document.undo_stack.undo()
    assert tab.document.graphs == [graph]


def test_a_new_row_name_is_drawn(tab: DocumentTab, qtbot: QtBot) -> None:
    from curvis.core import SetCellValue

    assert plot(tab, PlotType.HEAT_MAP)
    settle_all(qtbot, tab)
    tab.document.execute(SetCellValue("t", "gene", 0, "Actb"))
    settle_all(qtbot, tab)
    chart = chart_of(tab)
    assert chart.layout_ is not None and chart.layout_.y.major[0].label == "Actb"


def test_the_plot_window(tab: DocumentTab, qtbot: QtBot) -> None:
    analysis = correlation_of(tab.document.tables[0])
    tab.document.execute(add_analysis(tab.document, analysis))
    plotter = tab.plotter()
    assert plotter is not None
    dialog = PlotDialog(tab.document, plotter)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.types.choose(PlotType.HEAT_MAP)
    cells = dialog.cells
    assert cells.row_names.isVisible() and cells.scaling.isVisible()
    assert not cells.columns.isVisible()  # no replicates
    assert not dialog.error_bars.isVisible() and not dialog.clusters.isVisible()
    assert [cells.row_names.itemText(i) for i in range(cells.row_names.count())] == [
        "Gene",
        "Row numbers",
    ]
    cells.row_names.setCurrentIndex(1)
    cells.row_names.activated.emit(1)
    cells.show_values.click()
    assert dialog.spec is not None
    assert dialog.spec.heat_map.row_names == ROW_NUMBERS and dialog.spec.heat_map.show_values
    dialog.types.choose(PlotType.CORRELATION_MATRIX)
    assert not cells.row_names.isVisible() and not cells.scaling.isVisible()
    assert cells.show_values.isVisible() and dialog.spec.analysis_id == analysis.id
    dialog.types.choose(PlotType.BAR)
    assert not cells.show_values.isVisible() and dialog.error_bars.isVisible()


def test_the_format_dialog(tab: DocumentTab, qtbot: QtBot) -> None:
    assert plot(tab, PlotType.HEAT_MAP)
    settle_all(qtbot, tab)
    dialog = FormatDialog(tab.document, tab.document.graphs[0].id)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.show_legend.text().replace("&", "") == "Show color bar"
    assert not dialog.legend_position.isVisible() and dialog.cells.row_names.isVisible()

    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    assert not dialog.axis_from.isEnabled()
    dialog.axes_list.setCurrentRow(2)
    assert dialog.axes_list.buttons[2].text().replace("&", "") == "Color bar"
    assert dialog.axis_from.isEnabled() and not dialog.log.isEnabled()
    qtbot.keyClicks(dialog.axis_from, "2")
    qtbot.keyClicks(dialog.axis_to, "8")
    assert (dialog.spec.y2_axis.minimum, dialog.spec.y2_axis.maximum) == (2.0, 8.0)

    dialog.set_section(SERIES)
    assert dialog.series_list.isVisible() and not dialog.options.isVisible()

    dialog.set_section(COLORS)
    colors = dialog.color_scale
    assert colors.isVisible() and not dialog.scheme_combo.isVisible()
    assert not colors.middle.isVisible()
    colors.scale.setCurrentIndex(colors.scale.findData("blue_red"))
    colors.scale.activated.emit(0)
    assert colors.middle.isVisible() and dialog.spec.heat_map.diverging
    colors.middle.selectAll()
    qtbot.keyClicks(colors.middle, "5")
    assert dialog.spec.heat_map.middle == 5.0
    colors.middle.selectAll()
    qtbot.keyClicks(colors.middle, "x")
    ok = dialog.skeleton.ok_button
    assert ok is not None and not ok.isEnabled() and colors.error.isVisible()
    colors.middle.selectAll()
    qtbot.keyClicks(colors.middle, "4")
    assert ok.isEnabled() and dialog.spec.heat_map.middle == 4.0

    dialog.show_part(ChartPart.COLOR_BAR)
    assert dialog.tabs.currentIndex() == AXES and dialog.axes_list.currentRow() == 2


def test_the_color_range_can_be_set_without_the_bar(tab: DocumentTab, qtbot: QtBot) -> None:
    assert plot(tab, PlotType.HEAT_MAP)
    settle_all(qtbot, tab)
    dialog = FormatDialog(tab.document, tab.document.graphs[0].id)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.show_legend.click()
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(2)
    qtbot.keyClicks(dialog.axis_from, "2")
    assert dialog.spec.y2_axis.minimum == 2.0 and not dialog.spec.show_legend


def test_edit_a_saved_style_of_a_heat_map(tab: DocumentTab, qtbot: QtBot) -> None:
    assert plot(tab, PlotType.HEAT_MAP) and plot(tab, PlotType.BAR)
    heat, bar = tab.document.graphs
    style = extract_style(look(heat, color_scale="magma"), {})
    tab.document.execute(save_style(tab.document, "Dark", style))
    saved: SavedStyle = tab.document.styles[0]
    graphs = [(heat.id, "Heat map"), (bar.id, "Bar graph")]
    dialog = EditStyleDialog(tab.document, saved, graphs)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.preview_with.count() == 1 and not dialog.changed  # heat maps only
    dialog.set_section(COLORS)
    dialog.color_scale.reverse.click()
    assert dialog.edited_style() == replace(style, reverse_colors=True)
    # Without a graph, a sample shows it.
    alone = EditStyleDialog(tab.document, saved, [], sample=sample_document)
    qtbot.addWidget(alone)
    assert alone.spec.family is ChartFamily.HEAT_MAP and not alone.changed


def test_match_style_uses_one_color_range(qtbot: QtBot) -> None:
    from curvis.charts.matching import plan_match
    from curvis.charts.style import COLOR, RangeMode, axis_ranges

    one, data = GRAPHS["table"]()
    other, more = GRAPHS["middle"]()
    assert more.heat is not None
    wide = replace(more, heat=replace(more.heat, values=more.heat.values * 2, high=30.0))
    source = look(one, color_scale="blue_red", middle=1.0)
    found = {one.id: data, other.id: wide}
    plan = plan_match(
        extract_style(source, {}),
        [other],
        {one.table_id: expression_table()},
        lambda spec: found[spec.id],
        parts=frozenset(),
        range_mode=RangeMode.FIT_ALL,
        source=source,
        order=[one.id, other.id],
    )
    ranges = {axis_ranges(s)[COLOR] for s in plan.specs}
    assert len(plan.specs) == 2 and len(ranges) == 1
    assert {s.heat_map.middle for s in plan.specs} == {1.0}
    assert ranges == {(-28.0, 30.0)}


def test_empty_cells_have_the_color_of_the_page() -> None:
    spec, data = GRAPHS["table"]()
    cells = bar_marks(spec, data, axes_layout(spec, data, (0.0, 0.0))).cells[0]
    assert data.heat is not None
    empty = data.heat.state != Cell.VALUE
    assert np.all(cells.colors[empty] == rgb_of(spec.palette.page))
    assert not np.any(np.all(table("viridis") == rgb_of(spec.palette.page), axis=1))
