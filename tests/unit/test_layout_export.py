"""Layouts as PNG, TIFF, SVG and PDF, and for the clipboard (SPEC.md, Layouts). That they look
as on screen is checked in tests/ui/test_layout_image_diff.py."""

from __future__ import annotations

import io
import re
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageCms

from curvis.charts.builder import default_spec
from curvis.charts.data import ChartData, compute, gather
from curvis.charts.images import Crop, ImageFormat, ProjectImage
from curvis.charts.layout import LayoutSpec, LetterStyle, Panel
from curvis.charts.render_mpl.export import CMYK_PROFILE
from curvis.charts.render_mpl.layout_export import (
    COPY_PIXELS,
    MAX_PIXELS,
    LayoutContent,
    copy_dpi,
    copy_layout,
    draw_pixels,
    export_layout,
    is_too_large,
    page_pixels,
)
from curvis.charts.spec import ChartFamily, ChartSpec
from tests.unit.charts_tables import column_table, replicate_table

FORMATS = ["png", "tiff", "svg", "pdf"]
FONTS = {"g0": "dejavu_sans", "g1": "liberation_serif"}


def graphs() -> dict[str, tuple[ChartSpec, ChartData]]:
    """An XY graph g0 and a bar graph g1, each in a font of its own."""
    found = {}
    for table, family in ((replicate_table(), ChartFamily.XY), (column_table(), ChartFamily.BAR)):
        graph_id = f"g{len(found)}"
        spec = replace(default_spec(table, family), id=graph_id, font=FONTS[graph_id])
        found[graph_id] = spec, compute(gather(table, spec, {}))
    return found


def plain(name: str, color: tuple[int, ...], width: int = 40, height: int = 20) -> ProjectImage:
    """An image of one colour (with an alpha channel if ``color`` has one)."""
    pixels = np.full((height, width, len(color)), color, np.uint8)
    file = io.BytesIO()
    Image.fromarray(pixels).save(file, "PNG")
    return ProjectImage(name, ImageFormat.PNG, width, height, file.getvalue(), id=name)


def two_graphs(**changes: object) -> LayoutContent:
    panels = (Panel("g0", 0, 0, 88, 58), Panel("g1", 92, 0, 60, 45))
    layout = LayoutSpec("Figure 1", 180, 70, panels, font="liberation_sans")
    return LayoutContent(replace(layout, **changes), graphs())  # type: ignore[arg-type]


def with_images(panels: list[Panel], *images: ProjectImage) -> LayoutContent:
    layout = LayoutSpec("Figure 1", 100, 50, tuple(panels), letter_style=LetterStyle.NONE)
    return LayoutContent(layout, {}, {i.id: i for i in images})


def pdf_contents(raw: bytes) -> str:
    """The drawing operators of a PDF."""
    found = []
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        try:
            found.append(zlib.decompress(stream).decode("latin-1"))
        except zlib.error:
            continue
    return "\n".join(found)


# --- the page ------------------------------------------------------------------------------


@pytest.mark.parametrize("dpi", [150, 300])
@pytest.mark.parametrize("fmt", ["png", "tiff"])
def test_an_image_has_the_size_of_the_page(tmp_path: Path, fmt: str, dpi: int) -> None:
    path = export_layout(two_graphs(), str(tmp_path / f"f.{fmt}"), fmt, dpi)
    with Image.open(path) as image:
        assert image.size == (round(180 / 25.4 * dpi), round(70 / 25.4 * dpi))
        assert image.info["dpi"] == pytest.approx(
            (dpi, dpi), abs=0.02
        )  # PNG has whole pixels per metre
        assert image.mode == "RGB"
        assert image.getpixel((image.width - 1, image.height - 1)) == (255, 255, 255)
        if fmt == "tiff":
            assert image.info["compression"] == "tiff_lzw"


def test_a_drawing_has_the_size_of_the_page(tmp_path: Path) -> None:
    width, height = 180 / 25.4 * 72, 70 / 25.4 * 72
    svg = Path(export_layout(two_graphs(), str(tmp_path / "f.svg"), "svg")).read_text("utf-8")
    size = re.search(r'<svg [^>]*width="([\d.]+)pt" height="([\d.]+)pt"', svg)
    assert size is not None
    assert [float(v) for v in size.groups()] == pytest.approx([width, height], abs=1e-3)
    pdf = Path(export_layout(two_graphs(), str(tmp_path / "f.pdf"), "pdf")).read_bytes()
    box = re.search(rb"/MediaBox \[ ?0 0 ([\d.]+) ([\d.]+) ?\]", pdf)
    assert box is not None
    assert [float(v) for v in box.groups()] == pytest.approx([width, height], abs=1e-3)
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 1


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_empty_page_is_white(tmp_path: Path, fmt: str) -> None:
    content = LayoutContent(LayoutSpec("Figure 1", 40, 30))
    path = Path(export_layout(content, str(tmp_path / f"f.{fmt}"), fmt, 100))
    if fmt in ("png", "tiff"):
        with Image.open(path) as image:
            assert image.getextrema() == ((255, 255),) * 3
    else:
        assert path.stat().st_size > 100


@pytest.mark.parametrize("fmt", FORMATS)
def test_the_same_layout_gives_the_same_file(tmp_path: Path, fmt: str) -> None:
    content = two_graphs()
    first, second = (
        Path(export_layout(content, str(tmp_path / f"{n}.{fmt}"), fmt, 100)).read_bytes()
        for n in "ab"
    )
    if fmt == "svg":  # Matplotlib numbers its clip paths at random
        found = [re.sub(rb"p[0-9a-f]{10}|m[0-9a-f]{10}", b"id", f) for f in (first, second)]
        first, second = found
    assert first == second


# --- fonts and text ------------------------------------------------------------------------


def test_a_pdf_has_the_fonts_of_all_its_graphs(tmp_path: Path) -> None:
    raw = Path(export_layout(two_graphs(), str(tmp_path / "f.pdf"), "pdf")).read_bytes()
    names = {n.decode() for n in re.findall(rb"/BaseFont /[A-Z]{6}\+([\w-]+)", raw)}
    # The graphs' fonts, and the bold of the letters.
    assert names == {"DejaVuSans", "LiberationSerif", "LiberationSans-Bold"}
    assert raw.count(b"/FontFile2") == 3
    assert b"/Type3" not in raw


def test_text_of_a_size_is_as_large_in_every_panel(tmp_path: Path) -> None:
    """In points, whatever the size of the panel, in both drawings."""
    spec, data = graphs()["g0"]
    small, large = Panel("g0", 0, 0, 80, 55), Panel("g0", 0, 40, 170, 110)
    sizes = []
    for panel in (small, large):
        layout = LayoutSpec("F", 180, 160, (panel,), letter_style=LetterStyle.NONE)
        content = LayoutContent(layout, {"g0": (spec, data)})
        svg = Path(export_layout(content, str(tmp_path / "f.svg"), "svg")).read_text("utf-8")
        pdf = Path(export_layout(content, str(tmp_path / "f.pdf"), "pdf")).read_bytes()
        in_svg = {float(v) for v in re.findall(r"font-size: ([\d.]+)px", svg)}
        in_pdf = {float(v) for v in re.findall(r"/F\d+ ([\d.]+) Tf", pdf_contents(pdf))}
        assert "scale(" not in svg
        assert in_svg and in_svg == in_pdf
        sizes.append(in_svg)
    assert sizes[0] == sizes[1]


def test_text_stays_text_in_a_file_and_is_shapes_when_copied(tmp_path: Path) -> None:
    content = two_graphs()
    svg = Path(export_layout(content, str(tmp_path / "f.svg"), "svg")).read_text("utf-8")
    for title in (content.graphs["g0"][0].y_axis.title, ">A</text>", ">B</text>"):
        assert title in svg
    assert "Liberation Serif" in svg and "Liberation Sans" in svg
    copied = copy_layout(content, "svg").vector.decode("utf-8")
    assert "<text" not in copied


# --- panels --------------------------------------------------------------------------------


RED, BLUE = (200, 0, 0), (0, 0, 200)


def test_the_last_panel_is_on_top_and_the_page_cuts_them_off() -> None:
    red, blue = plain("red", RED), plain("blue", BLUE)
    panels = [
        Panel("", 10, 10, 40, 20, image_id="red"),
        Panel("", 30, 20, 40, 20, image_id="blue"),
        Panel("", -20, 35, 40, 20, image_id="red"),  # past the left and the bottom
        Panel("", 300, 0, 40, 20, image_id="red"),  # beside the page
    ]
    page = draw_pixels(with_images(panels, red, blue), 254)  # 10 pixels per mm
    assert page.size == (1000, 500)
    assert page.getpixel((200, 200)) == RED
    assert page.getpixel((400, 250)) == BLUE  # where they overlap
    assert page.getpixel((99, 200)) == (255, 255, 255) and page.getpixel((100, 200)) == RED
    assert page.getpixel((699, 300)) == BLUE and page.getpixel((700, 300)) == (255, 255, 255)
    assert page.getpixel((0, 499)) == RED and page.getpixel((199, 499)) == RED
    assert page.getpixel((200, 499)) == (255, 255, 255)


def test_what_is_under_a_clear_image_shows() -> None:
    red, clear = plain("red", RED), plain("clear", (0, 0, 200, 128))
    panels = [Panel("", 0, 0, 40, 20, image_id=i) for i in ("red", "clear")]
    page = draw_pixels(with_images(panels, red, clear), 100)
    assert page.getpixel((50, 30)) == pytest.approx((100, 0, 100), abs=2)


def test_a_drawing_cuts_a_panel_off_at_its_edges(tmp_path: Path) -> None:
    content = two_graphs()
    svg = Path(export_layout(content, str(tmp_path / "f.svg"), "svg")).read_text("utf-8")
    for i, panel in enumerate(content.layout.panels, 1):
        x, w = (f"{v / 25.4 * 72:.6f}" for v in (panel.x, panel.width))
        start = rf'<clipPath id="panel_{i}_clip">\s*'
        clip = re.search(start + r'<rect x="([^"]+)"[^>]*width="([^"]+)"', svg)
        assert clip is not None and clip.groups() == (x, w)
        assert f'<g id="panel_{i}" clip-path="url(#panel_{i}_clip)">' in svg
    # A program without clip paths would draw one that is not in defs.
    assert not re.search(r"<clipPath", re.sub(r"<defs>.*?</defs>", "", svg, flags=re.S))


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_graph_that_cannot_be_drawn_is_left_out(tmp_path: Path, fmt: str) -> None:
    content = two_graphs()
    spec, _data = content.graphs["g1"]
    content = replace(content, graphs={**content.graphs, "g1": (spec, None)})
    path = Path(export_layout(content, str(tmp_path / f"f.{fmt}"), fmt, 100))
    if fmt == "svg":
        svg = path.read_text("utf-8")
        assert 'id="panel_1"' in svg and 'id="panel_2"' not in svg
        assert ">B</text>" in svg  # it keeps its letter
    if fmt == "png":
        with Image.open(path) as image:
            under = image.crop((round(100 / 25.4 * 100), 40, image.width, image.height))
            assert under.getextrema() == ((255, 255),) * 3


# --- images --------------------------------------------------------------------------------


def images_in(svg: str) -> list[tuple[int, int]]:
    import base64

    found = re.findall(r'xlink:href="data:image/png;base64,([^"]+)"', svg)
    return [Image.open(io.BytesIO(base64.b64decode(f))).size for f in found]


def test_images_in_a_drawing_keep_their_pixels_up_to_600_dpi(tmp_path: Path) -> None:
    coarse, fine = plain("coarse", RED, 40, 20), plain("fine", BLUE, 1600, 800)
    panels = [
        Panel("", 0, 0, 25.4, 12.7, image_id="coarse"),
        Panel("", 40, 0, 25.4, 12.7, image_id="fine"),  # 1600 dpi
        Panel("", 40, 20, 50.8, 25.4, image_id="fine", crop=Crop(0, 0, 0.5, 0.5)),  # 400 dpi
    ]
    content = with_images(panels, coarse, fine)
    svg = Path(export_layout(content, str(tmp_path / "f.svg"), "svg")).read_text("utf-8")
    assert images_in(svg) == [(40, 20), (600, 300), (800, 400)]
    raw = Path(export_layout(content, str(tmp_path / "f.pdf"), "pdf")).read_bytes()
    found = {
        (int(width), int(height))
        for width, height in re.findall(rb"/Subtype /Image /Width (\d+) /Height (\d+)", raw)
    }
    assert found == {(40, 20), (600, 300), (800, 400)}
    copied = copy_layout(content, "svg").vector.decode("utf-8")
    assert images_in(copied) == [(40, 20), (300, 150), (600, 300)]


def test_an_image_that_cannot_be_read_says_which(tmp_path: Path) -> None:
    broken = replace(plain("Gel", RED), data=b"\x89PNG\r\n\x1a\nnothing")
    content = with_images([Panel("", 0, 0, 40, 20, image_id="Gel")], broken)
    for fmt in FORMATS:
        with pytest.raises(ValueError, match="The image “Gel” cannot be read"):
            export_layout(content, str(tmp_path / f"f.{fmt}"), fmt, 100)
    assert not list(tmp_path.iterdir())


# --- files ---------------------------------------------------------------------------------


def test_a_cmyk_tiff_has_its_profile(tmp_path: Path) -> None:
    path = export_layout(two_graphs(), str(tmp_path / "f.tiff"), "tiff", 150, "cmyk")
    with Image.open(path) as image:
        assert image.mode == "CMYK"
        assert image.getpixel((0, image.height - 1)) == (0, 0, 0, 0)
        profile = ImageCms.ImageCmsProfile(io.BytesIO(image.info["icc_profile"]))
    wanted = ImageCms.getOpenProfile(str(CMYK_PROFILE))
    assert ImageCms.getProfileDescription(profile) == ImageCms.getProfileDescription(wanted)


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_failed_export_leaves_the_old_file(
    tmp_path: Path, fmt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curvis.charts.render_mpl import layout_export

    def fail(*_args: object) -> None:
        raise ValueError("no")

    target = tmp_path / f"f.{fmt}"
    target.write_text("old")
    monkeypatch.setattr(layout_export, "add_page_annotations", fail)  # when most is drawn
    with pytest.raises(ValueError, match="no"):
        export_layout(two_graphs(), str(target), fmt, 100)
    assert target.read_text() == "old" and list(tmp_path.iterdir()) == [target]


def test_an_image_has_a_largest_size(tmp_path: Path) -> None:
    a4, a0 = LayoutSpec("F", 210, 297), LayoutSpec("F", 841, 1189)
    assert not is_too_large(a4, 1200) and not is_too_large(a0, 300)
    assert is_too_large(a0, 600)
    width, height = page_pixels(a0, 600)
    assert width * height > MAX_PIXELS
    with pytest.raises(ValueError, match="too large"):
        export_layout(LayoutContent(a0), str(tmp_path / "f.png"), "png", 600)
    assert not list(tmp_path.iterdir())
    export_layout(LayoutContent(a0), str(tmp_path / "f.pdf"), "pdf", 600)  # not an image


# --- the clipboard -------------------------------------------------------------------------


@pytest.mark.parametrize("vector", ["svg", "pdf"])
def test_a_copied_layout_is_an_image_and_a_drawing(vector: str) -> None:
    copied = copy_layout(two_graphs(), vector)  # type: ignore[arg-type]
    with Image.open(io.BytesIO(copied.png)) as image:
        assert image.size == page_pixels(two_graphs().layout, 300)
        assert image.info["dpi"] == pytest.approx((300, 300), abs=0.01)
    assert copied.vector_format == vector
    assert copied.vector.startswith(b"<?xml" if vector == "svg" else b"%PDF")


def test_a_very_large_page_is_copied_with_fewer_pixels() -> None:
    assert copy_dpi(LayoutSpec("F", 210, 297)) == 300
    a0 = LayoutSpec("F", 841, 1189)
    dpi = copy_dpi(a0)
    width, height = page_pixels(a0, dpi)
    assert 100 < dpi < 300 and width * height <= COPY_PIXELS * 1.001
