"""The plots of a layout line up, on screen and in every export format (SPEC.md, Layouts,
Lined-up plots). Measured on the pictures: the axis lines and the ink of the axis titles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QSize
from PySide6.QtWidgets import QApplication, QScrollArea, QToolButton
from pytestqt.qtbot import QtBot

from curvis.charts.images import MM_PER_INCH
from curvis.charts.layout import LayoutSpec
from curvis.charts.render_mpl.emf import layout_metafile
from curvis.charts.render_mpl.layout_export import LayoutContent
from curvis.charts.render_qt import layout_view
from curvis.charts.render_qt.layout_view import LayoutView, Source
from curvis.charts.spec import ChartVariant
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import NO_SHARED_EDGE, TWO_GRAPHS, MainWindow
from tests.ole.player import play
from tests.ui import layout_diff
from tests.ui.lined_up_layout import SIZE, curve_table, drawn, graphs, lined_up, lined_up_content
from tests.ui.test_layout_page import LEFT, NONE, at, figure, page_of, tab, undo_steps
from tests.ui.test_layout_page import drawn as drawn_page

__all__ = ("figure", "tab")  # fixtures

DPI = 600
"""A pixel is 0.04 mm."""
SLACK_MM = 0.1


@dataclass(frozen=True)
class Measured:
    """Where things are in a panel, in mm from its upper left corner."""

    left: float
    """The Y axis line."""
    top: float
    """The upper end of it."""
    bottom: float
    """The X axis line."""
    right: float
    """The right end of it."""
    y_title: tuple[float, float]
    """From where to where the ink of the Y axis title is, across."""
    under: list[tuple[float, float]]
    """What is under the middle of the plot, from the top: a tick label, the X axis title, and
    a legend."""


def measure(page: Image.Image, dpi: float, x: float, y: float) -> Measured:
    """The panel whose corner is at ``x``, ``y`` mm on the picture ``page``."""
    scale = dpi / MM_PER_INCH
    corners = (x, y, x + SIZE[0], y + SIZE[1])
    pixels = np.asarray(page.convert("L").crop([round(v * scale) for v in corners]))
    ink = pixels < 110  # the axis lines are almost black, the series are not
    columns, rows = _longest(ink.T), _longest(ink)
    left = int(np.argmax(columns >= 0.95 * columns.max()))
    bottom = len(rows) - 1 - int(np.argmax(rows[::-1] >= 0.95 * rows.max()))
    # A tick label of a right Y axis can be on the row of the X axis line.
    top = max(_runs(ink[:, left]), key=_length)[0]
    right = max(_runs(ink[bottom]), key=_length)[1] - 1
    middle = (left + right) // 2
    reach = round(3 * scale)
    beneath = (pixels[bottom + round(0.5 * scale) :, middle - reach : middle + reach] < 128).any(1)
    offset = bottom + round(0.5 * scale)
    title = _runs((pixels[:, : left - round(1.5 * scale)] < 128).any(0))[0]
    return Measured(
        left / scale,
        top / scale,
        bottom / scale,
        right / scale,
        (title[0] / scale, title[1] / scale),
        [((a + offset) / scale, (b + offset) / scale) for a, b in _runs(beneath)],
    )


def _longest(ink: np.ndarray) -> np.ndarray:
    """The longest unbroken run of ink in each row."""
    found = np.zeros(len(ink), int)
    now = np.zeros(len(ink), int)
    for column in ink.T:
        now = np.where(column, now + 1, 0)
        found = np.maximum(found, now)
    return found


def _runs(ink: np.ndarray) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], ink.astype(int), [0]])))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2)]


def _length(run: tuple[int, int]) -> int:
    return run[1] - run[0]


def pictures(content: LayoutContent, how: str, folder: Path) -> tuple[Image.Image, float]:
    if how == "screen":
        return layout_diff.screen(content), DPI
    if how == "emf":
        found = play(layout_metafile(content), DPI)
        return Image.fromarray(found), DPI
    return layout_diff.exported(content, how, folder), DPI


@pytest.fixture
def sharp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(layout_diff, "DPI", DPI)


def near(a: object, b: object) -> bool:
    return bool(a == pytest.approx(b, abs=SLACK_MM))


@pytest.mark.parametrize("how", ["screen", "png", "tiff", "pdf", "svg", "emf"])
def test_plots_and_axis_titles_are_in_line(
    how: str, sharp: None, qapp: QApplication, tmp_path: Path
) -> None:
    content = lined_up_content()
    page, dpi = pictures(content, how, tmp_path)
    a, b, c, d = (measure(page, dpi, p.x, p.y) for p in content.layout.panels)
    report = f"{how}: {a}\n{b}\n{c}\n{d}"
    print(report)
    for one, other in ((a, c), (b, d)):  # one under the other
        assert near(one.left, other.left), report
        assert near(one.right, other.right), report
        assert near(one.y_title, other.y_title), report
    for one, other in ((a, b), (c, d)):  # side by side
        assert near(one.top, other.top), report
        assert near(one.bottom, other.bottom), report
        # Of the last there is a legend under the title.
        assert any(near(one.under[-1], run) for run in other.under), report


def test_the_measure_sees_plots_out_of_line(
    sharp: None, qapp: QApplication, tmp_path: Path
) -> None:
    content = lined_up_content()
    content = replace(content, layout=lined_up(content.layout, ""))
    page, dpi = pictures(content, "png", tmp_path)
    a, b, c, d = (measure(page, dpi, p.x, p.y) for p in content.layout.panels)
    assert not near(a.left, c.left)
    assert not near(a.right, c.right)
    assert not near(a.bottom, b.bottom)
    assert not near(c.bottom, d.bottom)
    assert not any(near(c.under[-1], run) for run in d.under)


# --- the view --------------------------------------------------------------------------------


class Shown:
    """The four graphs on a page on screen, with sources that a test can change."""

    def __init__(self, qtbot: QtBot) -> None:
        self.qtbot = qtbot
        self.graphs = graphs()
        self.view = LayoutView(self.source, lambda _i: None)
        qtbot.addWidget(self.view)
        self.view.resize(900, 640)
        self.layout: LayoutSpec = lined_up_content().layout
        self.view.show_layout(self.layout)
        self.wait()

    def source(self, graph_id: str) -> Source | None:
        return Source(*self.graphs[graph_id])

    def wait(self) -> None:
        self.qtbot.waitUntil(lambda: self.view.is_drawn, timeout=10_000)

    def show(self, change: Callable[[LayoutSpec], LayoutSpec]) -> None:
        self.layout = change(self.layout)
        self.view.show_layout(self.layout)
        self.wait()

    def plots(self) -> dict[str, tuple[float, float, float, float]]:
        """Where the plots are in their panels, in mm: left, top, right, bottom."""
        found = {}
        for panel in self.view.panels:
            box = self.view._drawings[panel.id].graph.plot
            assert box is not None
            w, h = panel.width, panel.height
            found[panel.id] = (box.left * w, box.top * h, box.right * w, box.bottom * h)
        return found

    def in_line(self) -> bool:
        p0, p1, p2, p3 = (self.plots()[f"p{i}"] for i in range(4))
        return (
            near(p0[::2], p2[::2]) and near(p1[::2], p3[::2])
            and near(p0[1::2], p1[1::2]) and near(p2[1::2], p3[1::2])
        )  # fmt: skip


@pytest.fixture
def shown(qtbot: QtBot) -> Shown:
    return Shown(qtbot)


def test_wider_tick_labels_move_only_the_plots_in_line_with_them(shown: Shown) -> None:
    assert shown.in_line()
    before, count = shown.plots(), shown.view.redrawn
    images = {i: shown.view.image_of(i) for i in before}
    spec, data = drawn(curve_table(1_000_000.0), ChartVariant.LINE, show_legend=False)
    shown.graphs["g0"] = replace(spec, id="g0"), data
    shown.view.refresh("g0")
    shown.wait()
    after = shown.plots()
    assert shown.in_line()
    assert after["p0"][0] > before["p0"][0] + 1  # mm: its own labels
    assert after["p2"][0] > before["p2"][0] + 1  # under it
    for other in ("p1", "p3"):
        assert after[other] == before[other]
        assert shown.view.image_of(other) is images[other]  # not even painted again
    assert shown.view.redrawn - count <= 4  # the edited graph, then both once more


def test_an_edit_that_changes_no_room_draws_one_graph(shown: Shown) -> None:
    count = shown.view.redrawn
    spec, data = shown.graphs["g0"]
    series = (replace(spec.series[0], color="#aa0000"),)
    shown.graphs["g0"] = replace(spec, series=series), data
    shown.view.refresh("g0")
    shown.wait()
    assert shown.view.redrawn == count + 1
    assert shown.in_line()


def test_without_lining_up_and_with_one_panel_left_out(shown: Shown) -> None:
    before = shown.plots()
    shown.show(lambda x: lined_up(x, ""))
    alone = shown.plots()
    assert not shown.in_line()
    assert all(near(alone[i][0], before[i][0]) for i in ("p0",))  # it needed the most

    def without_p1(layout: LayoutSpec) -> LayoutSpec:
        layout = lined_up(layout, "all")
        return layout.with_panels([replace(layout.panels[1], line_up="")])

    shown.show(without_p1)
    now = shown.plots()
    assert near(now["p1"], alone["p1"])
    assert near(now["p0"][1::2], alone["p0"][1::2])  # nothing beside it to line up with
    assert near(now["p0"][::2], now["p2"][::2])


def test_a_panel_moved_out_of_line_gets_its_room_back(shown: Shown) -> None:
    shown.show(lambda x: lined_up(x, ""))
    alone = shown.plots()
    shown.show(lambda x: lined_up(x, "all"))
    assert shown.in_line()
    shown.show(lambda x: x.with_panels([replace(x.panels[1], x=91.0, y=1.0, height=56.0)]))
    now = shown.plots()
    assert near(now["p1"][0], alone["p1"][0])
    assert near(now["p0"][1::2], alone["p0"][1::2])


def test_a_new_size_of_the_window_keeps_them_in_line(shown: Shown) -> None:
    shown.view.resize(1300, 900)
    shown.qtbot.wait(200)
    shown.wait()
    assert shown.in_line()


@pytest.mark.parametrize("whole", [True, False])
def test_they_are_in_line_after_every_zoom(
    shown: Shown, monkeypatch: pytest.MonkeyPatch, whole: bool
) -> None:
    monkeypatch.setattr(layout_view, "WHOLE_PX", 100_000_000 if whole else 200_000)
    for zoom in (4.0, 0.3, 1.7, 4.0, 1.0, 0.25, 4.0):
        shown.view.zoom_to(zoom, QSize(round(700 * zoom), round(480 * zoom)))
        shown.wait()
        assert shown.in_line(), (zoom, shown.plots())


def test_zoomed_in_they_stay_in_line_also_off_screen(
    shown: Shown, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of a large panel only the part on screen is painted."""
    monkeypatch.setattr(layout_view, "WHOLE_PX", 1_000_000)
    fit = shown.plots()
    area = QScrollArea()
    shown.qtbot.addWidget(area)
    area.setWidget(shown.view)
    area.resize(900, 640)
    area.show()
    shown.view.zoom_to(4.0, QSize(2800, 1900))

    def scroll(x: float, y: float) -> None:
        for bar, share in ((area.horizontalScrollBar(), x), (area.verticalScrollBar(), y)):
            bar.setValue(round(bar.maximum() * share))
        shown.view.scrolled()
        shown.qtbot.wait(100)
        shown.wait()

    scroll(0, 0)
    assert shown.view._drawings["p0"].graph.area is not None
    assert shown.in_line()
    large = shown.plots()
    for panel_id, plot in fit.items():
        # pyqtgraph keeps up to 10 pixels free beside tick labels: 2.1 mm at the smaller size.
        assert large[panel_id] == pytest.approx(plot, abs=2.2)
    count = shown.view.redrawn
    for x, y in ((1, 0), (1, 1), (0, 1), (0.5, 0.5), (0, 0)):
        scroll(x, y)
        assert shown.plots() == large
    assert shown.view.redrawn == count  # painted only
    # The graph under it is off screen now.
    spec, data = drawn(curve_table(1_000_000.0), ChartVariant.LINE, show_legend=False)
    shown.graphs["g0"] = replace(spec, id="g0"), data
    shown.view.refresh("g0")
    shown.wait()
    assert shown.in_line()
    assert shown.plots()["p2"][0] > large["p2"][0] + 1  # mm
    scroll(0, 1)
    assert shown.in_line()


# --- the actions -----------------------------------------------------------------------------


def groups(figure: DocumentTab) -> list[set[str]]:
    """The graphs lined up with each other."""
    layout = figure.current_layout
    assert layout is not None
    found: dict[str, set[str]] = {}
    for panel in layout.panels:
        if panel.line_up:
            found.setdefault(panel.line_up, set()).add(panel.graph_id)
    return sorted(found.values(), key=min)


def test_the_graphs_selected_are_lined_up_in_one_undo_step(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab
) -> None:
    page, action = page_of(figure), window.registry.action("layout.line_up")
    assert groups(figure) == []  # a new layout
    assert not action.isEnabled() and action.toolTip() == TWO_GRAPHS
    a, b, c, d = (p.id for p in page.view.panels)
    page.view.select([a])
    assert not action.isEnabled() and action.toolTip() == TWO_GRAPHS
    page.view.select([a, c])
    assert action.isEnabled() and not action.isChecked()
    action.trigger()
    assert groups(figure) == [{"g0", "g2"}] and action.isChecked()
    assert undo_steps(figure) == 1
    page.view.select([b, d])
    assert action.isEnabled() and not action.isChecked()
    action.trigger()
    assert groups(figure) == [{"g0", "g2"}, {"g1", "g3"}]
    page.view.select([a, b, c, d])
    assert not action.isChecked()  # two sets
    action.trigger()
    assert groups(figure) == [{"g0", "g1", "g2", "g3"}]
    assert action.isChecked()
    page.view.select([b])  # nothing to do for one graph
    assert not action.isEnabled() and not action.isChecked()
    page.view.select([a, c, d])  # one of the four is not selected: these three without it
    assert action.isEnabled() and not action.isChecked()
    action.trigger()
    assert groups(figure) == [{"g0", "g2", "g3"}] and action.isChecked()
    action.trigger()
    assert groups(figure) == [] and not action.isChecked()
    figure.document.undo()
    figure.document.undo()
    assert len(groups(figure)[0]) == 4


def test_graphs_without_a_shared_edge_say_what_to_do(
    window: MainWindow, figure: DocumentTab
) -> None:
    page, action = page_of(figure), window.registry.action("layout.line_up")
    first, *_others, last = page.view.panels
    page.view.select([first.id, last.id])  # from corner to corner
    assert not action.isEnabled() and action.toolTip() == NO_SHARED_EDGE


def test_line_up_plots_is_with_the_align_actions(window: MainWindow, figure: DocumentTab) -> None:
    page, action = page_of(figure), window.registry.action("layout.line_up")
    first, second = page.view.panels[:2]
    page.view.select([first.id, second.id])
    buttons = [b for b in page.panel.several.findChildren(QToolButton) if b.isVisibleTo(page.panel)]
    assert action in [b.defaultAction() for b in buttons]
    assert len([b for b in buttons if b.defaultAction() is action]) == 1
    menus = [m.menu() for m in page.context_menu().actions() if m.menu() is not None]
    align = next(m for m in menus if m.title() == "&Align")
    assert action in align.actions()  # with the keyboard: Shift+F10 or the menu key
    page.view.select([first.id])
    row = page.panel.actions_row.findChildren(QToolButton)
    assert action not in [b.defaultAction() for b in row]
    assert action not in page.context_menu().actions()
    entry = next(e for e in window.registry.entries() if e.id == "layout.line_up")
    assert entry.category == "Align"


def test_other_plots_stay_still_while_a_panel_is_dragged(qtbot: QtBot, figure: DocumentTab) -> None:
    page = page_of(figure)
    page.view.select([p.id for p in page.view.panels])
    assert figure.toggle_line_up()
    page.view.select([])
    figure.document.undo_stack.clear()
    view = drawn_page(qtbot, figure, 4)
    first, second = view.panels[:2]
    images = {p.id: view.image_of(p.id) for p in view.panels}
    start = at(view, second.x + 30, second.y + 20)
    qtbot.mousePress(view, LEFT, NONE, start)
    for step in (4, 9, 15):
        qtbot.mouseMove(view, start + QPoint(0, step))
        qtbot.wait(30)
        assert all(view.image_of(p.id) is images[p.id] for p in view.panels if p.id != second.id)
    qtbot.mouseRelease(view, LEFT, NONE, start + QPoint(0, 15))
    drawn_page(qtbot, figure, 4)
    assert undo_steps(figure) == 1
    assert page.view.panels[1].y != first.y
