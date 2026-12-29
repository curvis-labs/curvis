"""A graph on a layout leaves the corner of its letter free, on screen and in exports
(SPEC.md, Layouts)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from curvis.charts.annotations import Box
from curvis.charts.axes import MIN_PLOT_SHARE, LetterCorner, clear_corner
from curvis.charts.layout import LayoutSpec, LetterStyle, Panel
from curvis.charts.page import LETTER_GAP_PT, PT_PER_MM, letter_corners
from curvis.charts.render_mpl.layout_export import LayoutContent, draw_pixels
from curvis.charts.render_qt.chart_view import render_page
from curvis.charts.render_qt.graph_image import GraphImage
from curvis.charts.spec import ChartSpec, TextStyle
from curvis.ui.document_tab import DocumentTab
from tests.ui.image_diff import as_array, qimage_to_pil
from tests.ui.layout_diff import four_graphs
from tests.ui.test_layout_page import drawn, figure, page_of, tab

__all__ = ("figure", "tab")  # fixtures

SIZE = (88.0, 46.0)
TITLES = {
    "none": "",
    "short": "Signal",
    "page": "Response (% of ctrl)",  # about as long as the page is high
    "lines": "Relative growth of the treated cells (% of control)",
}


def ink(pixels: np.ndarray, corner: LetterCorner, scale: float) -> int:  # type: ignore[type-arg]
    """How many pixels of the corner are not white, without half of the gap round the letter:
    an axis line ends in a square cap, a little past the plot."""
    down, across = (int((v - LETTER_GAP_PT / 2) * scale) for v in (corner.height, corner.width))
    return int((pixels[:down, :across, :3] < 200).any(axis=2).sum())


@pytest.mark.parametrize("letter_size", [12.0, 20.0])
@pytest.mark.parametrize("style", [LetterStyle.UPPER, LetterStyle.PARENTHESES])
@pytest.mark.parametrize("title", TITLES)
@pytest.mark.parametrize("graph", ["g0", "g1"])
def test_nothing_is_drawn_under_the_letter(
    graph: str, title: str, style: LetterStyle, letter_size: float, qapp: QApplication
) -> None:
    spec, data = four_graphs()[graph]
    spec = replace(spec, title="", y_axis=replace(spec.y_axis, title=TITLES[title]))
    panel = Panel(graph, 0, 0, *SIZE)
    text = TextStyle(letter_size, bold=True)
    layout = LayoutSpec("F", *SIZE, (panel,), letter_style=style, letter_text=text)
    corner = letter_corners(layout)[panel.id]

    sized = replace(spec, aspect_ratio="custom", custom_size=(SIZE[0] / 10, SIZE[1] / 10))
    image, _plot = render_page(sized, data, 2.0, corner)
    assert ink(as_array(qimage_to_pil(image)), corner, 192 / 72) == 0

    # The export, with the letter in white: only the graph is left.
    from curvis.charts.render_mpl import layout_export

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(layout_export, "add_page_annotations", lambda *_args: None)
        page = draw_pixels(LayoutContent(layout, {graph: (spec, data)}), 192)
    assert ink(np.asarray(page), corner, 192 / 72) == 0


def test_the_corner_is_as_large_as_the_letter() -> None:
    panels = (Panel("a", 0, 0, 88, 58), Panel("b", 90, 0, 88, 58, lettered=False))
    layout = LayoutSpec("F", panels=panels)
    (corner,) = letter_corners(layout).values()  # none for the panel without a letter
    assert 10 < corner.height < 15 and 12 < corner.width < 16
    small = replace(layout, letter_text=TextStyle(6.0))
    assert letter_corners(small)[panels[0].id].height < corner.height
    lower = letter_corners(replace(layout, letter_style=LetterStyle.PARENTHESES))
    assert lower[panels[0].id].height > corner.height  # "(a)" reaches lower
    assert not letter_corners(replace(layout, letter_style=LetterStyle.NONE))


def test_a_graph_makes_no_room_for_a_letter_that_was_moved() -> None:
    panels = (Panel("a", 0, 0, 88, 58, letter_x=20), Panel("b", 90, 0, 88, 58))
    assert list(letter_corners(LayoutSpec("F", panels=panels))) == [panels[1].id]


def test_the_plot_makes_way_only_when_it_has_to() -> None:
    corner = LetterCorner(14, 13)
    assert clear_corner(corner, left=20, top=2, plot=100) == 0  # beside the letter
    assert clear_corner(corner, left=2, top=15, plot=100) == 0  # below it
    assert clear_corner(corner, left=2, top=3, plot=100) == 10
    assert clear_corner(corner, left=2, top=3, plot=8) == 8 * (1 - MIN_PLOT_SHARE)


def test_a_graph_is_drawn_again_when_its_letter_goes(qtbot: QtBot, figure: DocumentTab) -> None:
    """Without Y axis title and graph title, the plot starts higher without a letter
    (unless it is in line with another)."""
    from curvis.core import edit_graph

    graph = figure.document.graph("g0")
    bare = replace(graph, title="", y_axis=replace(graph.y_axis, title=""))
    figure.document.execute(edit_graph(figure.document, bare))
    assert figure.toggle_line_up()
    view = drawn(qtbot, figure, 4)
    panel = next(p for p in view.panels if p.graph_id == "g0")

    def plot() -> Box:
        found = view._drawings[panel.id].graph.plot
        assert found is not None
        return found

    with_letter = plot().top
    assert with_letter * panel.height * PT_PER_MM > 11
    page_of(figure).view.select([panel.id])
    assert figure.toggle_letters()
    qtbot.waitUntil(lambda: plot().top < with_letter - 0.02, timeout=5000)


def test_a_removed_title_gives_its_room_back(qtbot: QtBot) -> None:
    """A graph drawn with a title and then without one is as if it never had one."""
    spec, data = four_graphs()["g1"]
    spec = replace(spec, aspect_ratio="custom", custom_size=(8.8, 5.8))
    bare = replace(spec, title="")

    def plot_top(*specs: ChartSpec) -> float:
        graph = GraphImage()
        try:
            for one in specs:
                with qtbot.waitSignal(graph.settled, timeout=5000):
                    graph.draw(one, data, QSize(420, 277))
            assert graph.plot is not None
            return graph.plot.top
        finally:
            graph.close()

    assert plot_top(spec, bare) == pytest.approx(plot_top(bare), abs=0.002)
    assert plot_top(spec) > plot_top(bare) + 0.05
