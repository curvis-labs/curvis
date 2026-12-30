"""An exported layout matches the page on screen, in every format. See IMAGE_DIFF.md."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from curvis.charts.images import MM_PER_INCH
from curvis.charts.layout import LetterStyle, Panel
from curvis.charts.render_mpl.layout_export import LayoutContent
from tests.ui.image_diff import PAGE_RADIUS, PLOT_RADIUS, _rgb, key_colors, miss
from tests.ui.layout_diff import DPI, IMAGE_COLORS, exported, layout_content, screen
from tests.ui.lined_up_layout import lined_up, lined_up_content
from tests.ui.test_image_diff import FAILED, PLOT_THRESHOLD
from tests.unit import graph_type_cases, heat_map_cases

GRAPHS_THRESHOLD = 0.05
"""Largest miss allowed for the graphs (measured: at most 0.0094). Lower than for a graph
alone: a panel 4 mm from its place misses 0.098."""


def figure() -> LayoutContent:
    return layout_content()


def overlapping() -> LayoutContent:
    """Panels over each other: the image over two graphs, one of them over the other. And one
    past the right and the bottom of the page. (Qt reads no clip paths, but the page itself
    ends there.)"""
    content = layout_content()
    panels = (
        Panel("g0", 0, 0, 88, 58),
        Panel("g1", 60, 30, 88, 58),
        Panel("", 40, 45, 50, 25, image_id="gel"),
        Panel("g3", 130, 125, 88, 58),
    )
    return replace(content, layout=replace(content.layout, panels=panels))


def corners() -> LayoutContent:
    """Graphs that make room for their letter: Y axis titles about as long as their panel is
    high, and tick labels that would be in the corner."""
    content = layout_content()
    titles = {
        "g0": ("", "Response (% of ctrl)"),
        "g1": ("Groups", "Tumour volume (mm³)"),
        "g2": ("", ""),  # its tick labels are at the edge of the panel
        "g3": ("", "Relative growth of the treated cells (% of control)"),  # in several lines
    }
    graphs = {}
    for graph_id, (title, y_title) in titles.items():
        spec, data = content.graphs[graph_id]
        y_axis = replace(spec.y_axis, title=y_title)
        graphs[graph_id] = replace(spec, title=title, y_axis=y_axis), data
    panels = tuple(Panel(f"g{i}", 92 * (i % 2), 50 * (i // 2), 88, 46) for i in range(4))
    layout = replace(
        content.layout,
        panels=panels,
        height=100,
        letter_style=LetterStyle.PARENTHESES,
        annotations=(),
    )
    return replace(content, layout=layout, graphs=graphs)


def corners_lined_up() -> LayoutContent:
    """Long Y axis titles whose lines depend on the room that the other graphs need."""
    content = corners()
    return replace(content, layout=lined_up(content.layout, "all"))


def more_types() -> LayoutContent:
    """The graph types and options of step 11.2c. Without annotations: where two histograms
    overlap, their mixed color is close to that of the rectangle."""
    content = layout_content()
    names = ("stacked-100-values", "before-after-mean", "scatter-replicates", "histogram-percent")
    graphs = {}
    for i, name in enumerate(names):
        spec, data = graph_type_cases.drawn(name)
        graphs[f"g{i}"] = replace(spec, id=f"g{i}"), data
    layout = replace(content.layout, annotations=())
    return replace(content, layout=layout, graphs=graphs)


def heat_maps() -> LayoutContent:
    """Heat maps that are lined up with each other and with a line graph (step 11.3)."""
    content = lined_up_content()
    graphs = dict(content.graphs)
    for i, name in ((0, "table"), (1, "matrix-values"), (3, "titles")):
        spec, data = heat_map_cases.GRAPHS[name]()
        graphs[f"g{i}"] = replace(spec, id=f"g{i}"), data
    return replace(content, graphs=graphs)


CASES = {
    "heat_maps": heat_maps,
    "figure": figure,
    "overlapping": overlapping,
    "corners": corners,
    "more_types": more_types,
    "lined_up": lined_up_content,
    "corners_lined_up": corners_lined_up,
}


@pytest.fixture(scope="module", params=CASES)
def case(
    request: pytest.FixtureRequest, qapp: QApplication
) -> Iterator[tuple[str, LayoutContent, Image.Image]]:
    content = CASES[request.param]()
    yield request.param, content, screen(content)


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_an_exported_layout_matches_the_screen(
    case: tuple[str, LayoutContent, Image.Image], fmt: str, tmp_path: Path
) -> None:
    name, content, shown = case
    export = exported(content, fmt, tmp_path)
    assert export.size == shown.size
    # What lies on the page itself is at its place to a pixel or two; text in the graphs may
    # move as in an exported graph.
    drawn = [_rgb(a.style.color or "") for a in content.layout.annotations]
    graphs = sorted({c for spec, _data in content.graphs.values() for c in key_colors(spec)})
    found = {
        "annotations": (miss(shown, export, drawn, PLOT_RADIUS), PLOT_THRESHOLD),
        "images": (miss(shown, export, IMAGE_COLORS, PLOT_RADIUS), PLOT_THRESHOLD),
        "graphs": (miss(shown, export, graphs, PAGE_RADIUS), GRAPHS_THRESHOLD),
    }
    report = f"{name} in {fmt}: " + ", ".join(f"{k} {v:.4f}" for k, (v, _most) in found.items())
    print(report)
    if any(v > most for v, most in found.values()):
        FAILED.mkdir(parents=True, exist_ok=True)
        shown.save(FAILED / f"layout-{name}-screen.png")
        export.save(FAILED / f"layout-{name}-{fmt}.png")
        pytest.fail(report)


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_a_moved_letter_is_exported_where_the_screen_shows_it(
    fmt: str, qapp: QApplication, tmp_path: Path
) -> None:
    content = layout_content()
    *others, gel = content.layout.panels
    moved = replace(gel, letter_x=150.0, letter_y=20.0)  # where the page is empty
    content = replace(content, layout=replace(content.layout, panels=(*others, moved)))
    scale = DPI / MM_PER_INCH
    area = tuple(round(v * scale) for v in (155, 143, 175, 155))
    boxes = []
    for picture in (screen(content), exported(content, fmt, tmp_path)):
        dark = picture.crop(area).convert("L").point(lambda v: 255 if v < 128 else 0)
        box = dark.getbbox()
        assert box is not None
        boxes.append(box)
    assert boxes[0] == pytest.approx(boxes[1], abs=2)


def test_a_tiff_has_the_pixels_of_a_png(tmp_path: Path) -> None:
    content = layout_content()
    png, tiff = (exported(content, fmt, tmp_path) for fmt in ("png", "tiff"))
    assert png.tobytes() == tiff.tobytes()


def test_the_measure_sees_a_moved_panel(
    case: tuple[str, LayoutContent, Image.Image], tmp_path: Path
) -> None:
    name, content, shown = case
    if name != "figure":
        pytest.skip("once is enough")
    first, *others = content.layout.panels
    moved = replace(content.layout, panels=(replace(first, x=4.0), *others))
    export = exported(replace(content, layout=moved), "png", tmp_path)
    colors = key_colors(content.graphs["g0"][0])
    assert miss(shown, export, colors, PAGE_RADIUS) > GRAPHS_THRESHOLD
