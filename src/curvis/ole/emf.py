"""A picture as an enhanced metafile (EMF): the kind of picture an embedded object has.

The metafile holds one bitmap, so it is as sharp as its resolution. The records are written
here (MS-EMF) rather than by Windows, so they are the same everywhere and can be tested.
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass

HIMETRIC_PER_INCH = 2540
"""Windows gives the size of an object in hundredths of a millimetre."""

_HEADER, _EOF, _SET_STRETCH_MODE, _STRETCH_DIBITS = 1, 14, 21, 81
_HALFTONE, _SRCCOPY = 4, 0x00CC0020


@dataclass(frozen=True)
class Bitmap:
    """Pixels as Windows stores them: rows from the bottom up, blue, green, red."""

    width: int
    height: int
    dpi: float
    rows: bytes

    @property
    def size(self) -> tuple[int, int]:
        """Width and height in hundredths of a millimetre."""
        scale = HIMETRIC_PER_INCH / self.dpi
        return round(self.width * scale), round(self.height * scale)

    @property
    def info(self) -> bytes:
        """The BITMAPINFOHEADER."""
        per_metre = round(self.dpi / 0.0254)
        return struct.pack(
            "<IiiHHIIiiII",
            *(40, self.width, self.height, 1, 24, 0, len(self.rows), per_metre, per_metre, 0, 0),
        )

    @property
    def dib(self) -> bytes:
        """The bitmap as the clipboard has it (CF_DIB)."""
        return self.info + self.rows


def bitmap_from_png(png: bytes) -> Bitmap:
    """The pixels of a PNG, on white, at the resolution it says it has."""
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(png)) as image:
        dpi = float(image.info.get("dpi", (96.0, 96.0))[0])
        rgba = image.convert("RGBA")
    page = Image.new("RGBA", rgba.size, "white")
    page.alpha_composite(rgba)
    pixels = np.asarray(page)[::-1, :, 2::-1]
    height, width = pixels.shape[:2]
    rows = np.zeros((height, (width * 3 + 3) // 4 * 4), dtype=np.uint8)  # whole DWORDs
    rows[:, : width * 3] = pixels.reshape(height, width * 3)
    return Bitmap(width, height, dpi, rows.tobytes())


def _record(kind: int, body: bytes) -> bytes:
    return struct.pack("<II", kind, len(body) + 8) + body


def emf(bitmap: Bitmap) -> bytes:
    """``bitmap`` as an enhanced metafile of its own size."""
    w, h = bitmap.width, bitmap.height
    bounds = (0, 0, w - 1, h - 1)
    offset = 80  # of the BITMAPINFOHEADER in its record
    records = [
        _record(_SET_STRETCH_MODE, struct.pack("<I", _HALFTONE)),
        _record(
            _STRETCH_DIBITS,
            struct.pack("<4i", *bounds)
            + struct.pack("<6i", 0, 0, 0, 0, w, h)
            + struct.pack("<4I", offset, 40, offset + 40, len(bitmap.rows))
            + struct.pack("<IIii", 0, _SRCCOPY, w, h)
            + bitmap.info
            + bitmap.rows,
        ),
        _record(_EOF, struct.pack("<III", 0, 0, 20)),
    ]
    size = 108 + sum(map(len, records))
    # The reference device: 254 mm wide and high, at the resolution of the bitmap.
    device = (round(bitmap.dpi * 10),) * 2
    header = _record(
        _HEADER,
        struct.pack("<4i", *bounds)
        + struct.pack("<4i", 0, 0, *bitmap.size)
        + struct.pack("<4sIIIHH", b" EMF", 0x10000, size, len(records) + 1, 1, 0)
        + struct.pack("<III", 0, 0, 0)
        + struct.pack("<4i", *device, 254, 254)
        + struct.pack("<III", 0, 0, 0)
        + struct.pack("<2i", 254_000, 254_000),
    )
    return header + b"".join(records)


__all__ = ("HIMETRIC_PER_INCH", "Bitmap", "bitmap_from_png", "emf")
