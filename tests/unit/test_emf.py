"""The picture of a figure in a document, as a Windows metafile."""

import io
import struct

import numpy as np
from PIL import Image

from curvis.ole.emf import bitmap_from_png, emf


def _png(width: int = 5, height: int = 3, dpi: int = 300) -> tuple[np.ndarray, bytes]:
    pixels = np.random.default_rng(1).integers(0, 256, (height, width, 3), dtype=np.uint8)
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, "PNG", dpi=(dpi, dpi))
    return pixels, out.getvalue()


def test_the_bitmap_has_the_pixels_of_the_png() -> None:
    pixels, png = _png()
    bitmap = bitmap_from_png(png)
    with Image.open(io.BytesIO(_as_bmp(bitmap.dib))) as image:
        np.testing.assert_array_equal(np.asarray(image.convert("RGB")), pixels)


def _as_bmp(dib: bytes) -> bytes:
    return struct.pack("<2sIHHI", b"BM", len(dib) + 14, 0, 0, 54) + dib


def test_the_size_is_that_of_the_page() -> None:
    _pixels, png = _png(1062, 708)  # 9 × 6 cm at 300 dpi
    width, height = bitmap_from_png(png).size
    assert abs(width - 9000) < 10 and abs(height - 6000) < 10


def test_transparent_pixels_are_white() -> None:
    out = io.BytesIO()
    Image.new("RGBA", (2, 1), (0, 0, 0, 0)).save(out, "PNG")
    assert bitmap_from_png(out.getvalue()).rows[:6] == b"\xff" * 6


def test_the_metafile_is_a_chain_of_whole_records() -> None:
    _pixels, png = _png()
    bitmap = bitmap_from_png(png)
    data = emf(bitmap)
    at, kinds = 0, []
    while at < len(data):
        kind, size = struct.unpack_from("<II", data, at)
        assert size % 4 == 0 and size >= 8
        kinds.append(kind)
        at += size
    assert at == len(data) and kinds == [1, 21, 81, 14]
    frame = struct.unpack_from("<4i", data, 24)
    signature, _version, size, records = struct.unpack_from("<4sIII", data, 40)
    assert frame == (0, 0, *bitmap.size)
    assert (signature, size, records) == (b" EMF", len(data), 4)
    # The reference device has the resolution of the bitmap.
    pixels, _, millimetres, _ = struct.unpack_from("<4i", data, 72)
    assert pixels / millimetres * 25.4 == 300
    assert bitmap.rows in data
