"""The picture of a figure in a document (an EMF) looks like the export, for every kind of
graph: drawn by a small player of our own, and by Windows itself where there is one."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from curvis.charts.data import ChartData
from curvis.charts.layout import Panel
from curvis.charts.render_mpl import emf
from curvis.charts.render_mpl.emf import graph_metafile, layout_metafile
from curvis.charts.render_mpl.export import render_image
from curvis.charts.render_mpl.layout_export import LayoutContent, draw_pixels
from curvis.charts.spec import ChartSpec
from curvis.ole.emf import metafile_size
from tests.ole.compare import DPI, missed
from tests.ole.player import play, records
from tests.ui import test_image_diff as graphs
from tests.ui import test_layout_image_diff as layouts
from tests.unit import heat_map_cases
from tests.unit.test_layout_export import plain, with_images

type Case = tuple[ChartSpec, ChartData]

CASES: dict[str, Callable[[], Case]] = {
    **graphs.GRAPHS,
    **{f"extras-{c}": lambda c=c: graphs._extras(c) for c in graphs.EXTRA_CASES},  # type: ignore[misc]
    **{f"break-{c}": lambda c=c: graphs._broken(c) for c in graphs.BREAK_CASES},  # type: ignore[misc]
    **{f"lines-{c}": lambda c=c: graphs._lines(c) for c in graphs.LINE_CASES},  # type: ignore[misc]
    **{f"band-{c}": lambda c=c: graphs._band(c) for c in graphs.BAND_CASES},  # type: ignore[misc]
    **{f"fill-{c}": lambda c=c: graphs._fill(c) for c in graphs.FILL_CASES},  # type: ignore[misc]
    **{f"notes-{c}": lambda c=c: graphs._annotated(c) for c in graphs.ANNOTATION_CASES},  # type: ignore[misc]
    **{f"heat-map-{c}": build for c, build in heat_map_cases.GRAPHS.items()},
}
PICTURE = 81
FAILED = Path("build/image-diff")
SHAPE_KINDS = {62, 64}


def players() -> list[Callable[[bytes, float], np.ndarray]]:
    if sys.platform != "win32":
        return [play]
    from tests.ole.windows_player import play as windows_play

    return [play, windows_play]


def check(picture: bytes, wanted: np.ndarray, name: str) -> None:
    """Each player draws ``picture`` like ``wanted``; CI keeps the images if not."""
    for player in players():
        got = player(picture, DPI)
        wrong = missed(got, wanted)
        if wrong.mean() >= 0.001:
            height, width = wrong.shape
            marked = np.repeat(np.where(wrong, 0, 255).astype(np.uint8)[..., None], 3, axis=2)
            images = [x[:height, :width, :3] for x in (got, wanted, marked)]
            FAILED.mkdir(parents=True, exist_ok=True)
            Image.fromarray(np.hstack(images)).save(FAILED / f"emf-{name}.png")
            pytest.fail(f"{wrong.sum()} pixels differ ({player.__module__})")


@pytest.mark.parametrize("case", CASES)
def test_a_graph_looks_like_its_export(case: str, qapp: QApplication) -> None:
    spec, data = CASES[case]()
    check(graph_metafile(spec, data), render_image(spec, data, DPI)[0], case)


@pytest.mark.parametrize("case", layouts.CASES)
def test_a_layout_looks_like_its_export(case: str, qapp: QApplication) -> None:
    content = layouts.CASES[case]()
    check(layout_metafile(content), np.asarray(draw_pixels(content, DPI)), f"layout-{case}")


def _kinds(picture: bytes) -> list[int]:
    return [kind for kind, _body in records(picture)]


def test_only_what_is_transparent_becomes_an_image(qapp: QApplication) -> None:
    assert PICTURE not in _kinds(graph_metafile(*CASES["bar"]()))
    band = _kinds(graph_metafile(*CASES["band-sd"]()))
    last = max(i for i, kind in enumerate(band) if kind == PICTURE)
    assert set(band[last:]) >= SHAPE_KINDS  # lines and letters are drawn over it


def test_the_same_graph_gives_the_same_picture(qapp: QApplication) -> None:
    spec, data = CASES["line"]()
    assert graph_metafile(spec, data) == graph_metafile(spec, data)


def test_too_many_shapes_become_one_image(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    spec, data = CASES["scatter"]()
    size = metafile_size(graph_metafile(spec, data))
    monkeypatch.setattr(emf, "MOST_BYTES", 1000)
    picture = graph_metafile(spec, data)
    assert _kinds(picture).count(PICTURE) == 1 and not SHAPE_KINDS & set(_kinds(picture))
    assert metafile_size(picture) == size
    assert missed(play(picture, DPI), render_image(spec, data, DPI)[0]).mean() < 0.001


def images() -> dict[str, LayoutContent]:
    """Photos: one over the edges of the page, and a clear one over another."""
    red, clear = plain("red", (200, 30, 30)), plain("clear", (0, 0, 255, 128))
    return {
        "past the page": with_images([Panel("", -10, 30, 60, 30, image_id="red")], red),
        "clear": with_images(
            [
                Panel("", 10, 10, 40, 20, image_id="red"),
                Panel("", 30, 15, 60, 30, image_id="clear"),
            ],
            *(red, clear),
        ),
    }


@pytest.mark.parametrize("case", images())
def test_photos(case: str, qapp: QApplication) -> None:
    content = images()[case]
    wanted = np.asarray(draw_pixels(content, DPI))
    for player in players():
        assert not missed(player(layout_metafile(content), DPI), wanted).any()


def test_a_large_page_has_coordinates_that_old_metafiles_can_hold(qapp: QApplication) -> None:
    content = images()["clear"]
    content = replace(content, layout=replace(content.layout, width=1000, height=700))
    data = layout_metafile(content)
    assert metafile_size(data) == pytest.approx((100_000, 70_000), abs=5)
    assert int.from_bytes(data[16:20], "little") < 2**15
