"""Images for layouts: reading files as they are, and the part and size a panel shows."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageCms, TiffImagePlugin

from curvis.charts.images import (
    FULL,
    Crop,
    ImageFormat,
    ProjectImage,
    aspect_of,
    cropped,
    fitted,
    resolution,
)
from curvis.charts.layout import LayoutSpec, Panel
from curvis.core import (
    CommandError,
    Document,
    add_layout,
    import_images,
    remove_image,
    set_panels,
)
from curvis.data import Table
from curvis.io import images as reader
from curvis.io.images import ImageError, decode, picture, read_image

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20">'
    b'<rect width="20" height="20" fill="#ff0000"/></svg>'
)
GRAYS = np.linspace(0, 65535, 48 * 64).astype(np.uint16).reshape(48, 64)


def write(path: Path, image: Image.Image, **options: Any) -> Path:
    image.save(path, **options)
    return path


def tiff(path: Path, pixels: np.ndarray, tags: dict[int, Any] | None = None) -> Path:
    info = TiffImagePlugin.ImageFileDirectory_v2()
    for tag, value in (tags or {}).items():
        info[tag] = value
    return write(path, Image.fromarray(pixels), tiffinfo=info)


def pixels_of(path: Path) -> np.ndarray:
    image, _note = read_image(path)
    return decode(image.format, image.data).pixels


# --- files ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind"),
    [("a.png", ImageFormat.PNG), ("a.jpg", ImageFormat.JPEG), ("a.tif", ImageFormat.TIFF)],
)
def test_the_file_is_kept_unchanged(tmp_path: Path, name: str, kind: ImageFormat) -> None:
    path = write(tmp_path / name, Image.new("RGB", (30, 20), "#336699"))
    image, note = read_image(path)
    assert (image.name, image.format, image.width, image.height) == ("a", kind, 30, 20)
    assert image.data == path.read_bytes() and note == ""
    assert np.abs(pixels_of(path)[5, 5].astype(int) - [0x33, 0x66, 0x99, 255]).max() <= 2


def test_a_wrong_ending_does_not_matter(tmp_path: Path) -> None:
    path = tmp_path / "blot.tif"
    Image.new("L", (30, 20), 77).save(path, "PNG")
    assert read_image(path)[0].format is ImageFormat.PNG
    assert (pixels_of(path) == 77).all()


def test_transparency_and_palettes(tmp_path: Path) -> None:
    clear = write(tmp_path / "clear.png", Image.new("RGBA", (8, 8), (10, 20, 30, 40)))
    assert pixels_of(clear)[0, 0].tolist() == [10, 20, 30, 40]
    colors = Image.new("RGB", (8, 8), (200, 0, 0)).convert("P", palette=Image.Palette.ADAPTIVE)
    assert pixels_of(write(tmp_path / "p.png", colors))[0, 0].tolist() == [200, 0, 0, 255]
    assert (pixels_of(write(tmp_path / "bw.png", Image.new("1", (8, 8), 1))) == 255).all()


@pytest.mark.parametrize("name", ["photo.jpg", "photo.tif"])
def test_the_orientation_of_a_photo_is_followed(tmp_path: Path, name: str) -> None:
    photo = Image.new("RGB", (40, 20), "white")
    exif = photo.getexif()
    exif[0x0112] = 6  # turned by 90 degrees
    image, _note = read_image(write(tmp_path / name, photo, exif=exif))
    assert (image.width, image.height) == (20, 40)


def test_a_color_profile_is_turned_into_srgb(tmp_path: Path) -> None:
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    same = write(tmp_path / "s.png", Image.new("RGB", (8, 8), "#336699"), icc_profile=profile)
    assert np.abs(pixels_of(same)[0, 0].astype(int) - [0x33, 0x66, 0x99, 255]).max() <= 1
    broken = write(tmp_path / "b.png", Image.new("RGB", (8, 8), "#336699"), icc_profile=b"no")
    assert pixels_of(broken)[0, 0].tolist() == [0x33, 0x66, 0x99, 255]


# --- 16 bits -------------------------------------------------------------------------------


def test_sixteen_bits_are_shown_evenly_from_black_to_white(tmp_path: Path) -> None:
    expected = np.rint(GRAYS / 257).astype(np.uint8)
    big = Image.frombytes("I;16B", (64, 48), GRAYS.astype(">u2").tobytes())
    for path in (
        tiff(tmp_path / "gel.tif", GRAYS),
        write(tmp_path / "gel.png", Image.fromarray(GRAYS)),
        write(tmp_path / "big.tif", big),
    ):
        assert read_image(path)[1] == ""
        assert np.array_equal(pixels_of(path), expected)


def test_white_is_zero(tmp_path: Path) -> None:
    """Many gel scanners store 0 as white."""
    path = tiff(tmp_path / "scan.tif", GRAYS, {262: 0})
    assert np.array_equal(pixels_of(path), 255 - np.rint(GRAYS / 257).astype(np.uint8))


def test_the_display_range_of_imagej(tmp_path: Path) -> None:
    text = "ImageJ=1.54f\nunit=pixel\nmin=1000.0\nmax=5000.0\n"
    values = np.array([[0, 1000, 3000, 5000, 9000]], np.uint16)
    path = tiff(tmp_path / "gel.tif", values, {270: text})
    assert pixels_of(path)[0].tolist() == [0, 0, 128, 255, 255]
    assert read_image(path)[1] == ""


def test_a_dark_image_says_why(tmp_path: Path) -> None:
    path = tiff(tmp_path / "gel.tif", GRAYS // 16)  # a 12-bit camera
    assert "uses only a part of its 16-bit range" in read_image(path)[1]
    assert np.array_equal(pixels_of(path), np.rint((GRAYS // 16) / 257).astype(np.uint8))


# --- files that cannot be used -------------------------------------------------------------


def test_files_that_cannot_be_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = tmp_path / "notes.png"
    text.write_text("hello")
    with pytest.raises(ImageError, match="is not a PNG, JPEG, TIFF or SVG image"):
        read_image(text)
    whole = write(tmp_path / "a.png", Image.effect_noise((200, 200), 50))
    cut = tmp_path / "cut.png"
    cut.write_bytes(whole.read_bytes()[:5000])
    with pytest.raises(ImageError, match="damaged"):
        read_image(cut)
    with pytest.raises(ImageError, match="32 bits per pixel"):
        read_image(tiff(tmp_path / "f.tif", GRAYS.astype(np.float32)))
    broken = tmp_path / "x.svg"
    broken.write_bytes(b"<svg ><rect")
    with pytest.raises(ImageError, match="damaged or is empty"):
        read_image(broken)
    monkeypatch.setattr(reader, "MAX_PIXELS", 1000)
    with pytest.raises(ImageError, match="megapixels"):
        read_image(whole)
    monkeypatch.setattr(reader, "MAX_BYTES", 1000)
    with pytest.raises(ImageError, match="larger than"):
        read_image(whole)


def test_only_the_first_page_is_shown(tmp_path: Path) -> None:
    pages = [Image.new("L", (8, 8), v) for v in (10, 20, 30)]
    path = tmp_path / "pages.tif"
    pages[0].save(path, save_all=True, append_images=pages[1:])
    assert read_image(path)[1] == "Only the first of its 3 pages is shown."
    assert (pixels_of(path) == 10).all()


# --- the part that is drawn ----------------------------------------------------------------


def test_a_picture_shows_the_crop(tmp_path: Path) -> None:
    pixels = np.zeros((100, 200), np.uint8)
    pixels[:, 100:] = 250
    image, _ = read_image(write(tmp_path / "half.png", Image.fromarray(pixels)))
    whole = picture(image, FULL, 20, 10)
    assert whole.shape == (10, 20, 4) and whole[5, 2, 0] == 0 and whole[5, 17, 0] == 250
    right = picture(image, Crop(0.5, 0, 1, 1), 30, 30)
    assert (right[:, :, 0] == 250).all() and (right[:, :, 3] == 255).all()
    reader.forget()  # it is read from the file again
    assert np.array_equal(right, picture(image, Crop(0.5, 0, 1, 1), 30, 30))


def test_an_svg_is_sharp_at_any_size(tmp_path: Path) -> None:
    path = tmp_path / "scheme.svg"
    path.write_bytes(SVG)
    image, note = read_image(path)
    assert (image.format, image.width, image.height, note) == (ImageFormat.SVG, 40, 20, "")
    whole = picture(image, FULL, 400, 200)
    assert whole[100, 198].tolist() == [255, 0, 0, 255] and whole[100, 202, 3] == 0
    left = picture(image, Crop(0, 0, 0.5, 1), 50, 50)
    assert (left == [255, 0, 0, 255]).all()


# --- size and crop of a panel --------------------------------------------------------------

GEL = ProjectImage("Gel", ImageFormat.TIFF, 1200, 600, b"")


def panel(width: float = 100.0, crop: Crop = FULL) -> Panel:
    size = fitted(width, aspect_of(GEL, crop))
    return Panel("", 10, 20, *size, image_id=GEL.id, crop=crop)


def test_resolution_at_the_size_of_the_panel() -> None:
    assert resolution(GEL, panel(101.6)) == pytest.approx(300)
    assert resolution(GEL, panel(50.8, Crop(0, 0, 0.5, 1))) == pytest.approx(300)
    assert resolution(replace(GEL, format=ImageFormat.SVG), panel()) is None


def test_what_stays_after_a_crop_does_not_move() -> None:
    new = cropped(panel(), GEL, Crop(0.2, 0.5, 0.7, 1.0))
    assert (new.x, new.y, new.width, new.height) == pytest.approx((30, 45, 50, 25))
    back = cropped(new, GEL, FULL)
    assert (back.x, back.y, back.width, back.height) == pytest.approx((10, 20, 100, 50))


def test_a_strip_of_a_blot_can_be_low() -> None:
    assert fitted(60, 20) == (60, 3)
    assert fitted(10, 20) == (40, 2)  # at least 2 mm high
    assert fitted(5000, 0.5) == (600, 1200)


# --- commands ------------------------------------------------------------------------------


def test_importing_and_deleting_are_one_step_each() -> None:
    doc = Document(tables=[Table.blank()])
    doc.execute(add_layout(doc, LayoutSpec("Figure 1")))
    before = doc.layouts
    command = import_images(doc, [GEL], doc.layouts[0].id, [panel()])
    assert command.summary == "Import image 'Gel'"
    doc.execute(command)
    assert doc.images == [GEL] and doc.layouts[0].image_ids == (GEL.id,)
    assert doc.layouts[0].graph_ids == ()
    doc.undo()
    assert doc.images == [] and doc.layouts == before
    doc.redo()
    moved = replace(doc.layouts[0].panels[0], x=5.0)
    move = set_panels(doc, doc.layouts[0].id, [moved], "Move")
    assert move.summary == "Move 'Gel' on 'Figure 1'"
    delete = remove_image(doc, GEL.id)
    assert delete.summary == "Delete image 'Gel'"
    doc.execute(delete)
    assert doc.images == [] and doc.layouts[0].panels == ()
    doc.undo()
    assert doc.images == [GEL] and len(doc.layouts[0].panels) == 1
    with pytest.raises(CommandError):
        remove_image(doc, "other")
    with pytest.raises(CommandError):
        doc.execute(import_images(doc, [GEL]))


def test_a_panel_shows_a_graph_or_an_image() -> None:
    with pytest.raises(ValueError, match="a graph or an image"):
        LayoutSpec("x", panels=(Panel("g", 0, 0, 20, 20, image_id="i"),))
    with pytest.raises(ValueError, match="inside its image"):
        LayoutSpec("x", panels=(Panel("", 0, 0, 20, 20, image_id="i", crop=Crop(-0.5)),))
    with pytest.raises(ValueError, match="at least 1%"):
        LayoutSpec("x", panels=(Panel("", 0, 0, 20, 20, image_id="i", crop=Crop(0.5, 0, 0.5)),))
