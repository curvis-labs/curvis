"""A picture as an enhanced metafile (EMF): the kind of picture an embedded object has.

The records are written here (MS-EMF) rather than by Windows, so they are the same everywhere
and can be tested. :func:`emf` holds one bitmap; :mod:`curvis.charts.render_mpl.emf` draws a
graph or layout with lines and shapes.
"""

from __future__ import annotations

import io
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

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
    return bitmap(np.asarray(page)[..., :3], dpi)


def bitmap(pixels: npt.NDArray[np.uint8], dpi: float) -> Bitmap:
    """RGB ``pixels``, the top row first."""
    import numpy as np

    height, width = pixels.shape[:2]
    rows = np.zeros((height, (width * 3 + 3) // 4 * 4), dtype=np.uint8)  # whole DWORDs
    rows[:, : width * 3] = pixels[::-1, :, ::-1].reshape(height, width * 3)
    return Bitmap(width, height, dpi, rows.tobytes())


def record(kind: int, body: bytes = b"") -> bytes:
    """One record of a metafile; ``body`` is a whole number of 4 bytes."""
    return struct.pack("<II", kind, len(body) + 8) + body


def metafile(
    drawing: Sequence[bytes], width: int, height: int, dpi: float, handles: int = 1
) -> bytes:
    """An enhanced metafile of ``width`` × ``height`` units, ``dpi`` to the inch, drawn by
    ``drawing``: records, each part one or more. ``handles`` is one more than the highest number
    of a pen or brush in them."""
    contents = b"".join([*drawing, record(_EOF, struct.pack("<III", 0, 0, 20))])
    size = 108 + len(contents)
    scale = HIMETRIC_PER_INCH / dpi
    # The reference device: 254 mm wide and high, at ``dpi``.
    device = (round(dpi * 10),) * 2
    header = record(
        _HEADER,
        struct.pack("<4i", 0, 0, width - 1, height - 1)
        + struct.pack("<4i", 0, 0, round(width * scale), round(height * scale))
        + struct.pack("<4sIIIHH", b" EMF", 0x10000, size, _count(contents) + 1, handles, 0)
        + struct.pack("<III", 0, 0, 0)
        + struct.pack("<4i", *device, 254, 254)
        + struct.pack("<III", 0, 0, 0)
        + struct.pack("<2i", 254_000, 254_000),
    )
    return header + contents


def _count(records: bytes) -> int:
    count = at = 0
    while at < len(records):
        at += struct.unpack_from("<I", records, at + 4)[0]
        count += 1
    return count


def metafile_size(data: bytes) -> tuple[int, int]:
    """Width and height of the metafile ``data`` in hundredths of a millimetre."""
    left, top, right, bottom = struct.unpack_from("<4i", data, 24)
    return right - left, bottom - top


def picture_record(bitmap: Bitmap, box: tuple[int, int, int, int]) -> bytes:
    """Draw ``bitmap`` in ``box`` (left, top, width, height)."""
    left, top, width, height = box
    offset = 80  # of the BITMAPINFOHEADER in its record
    return record(
        _STRETCH_DIBITS,
        struct.pack("<4i", left, top, left + width - 1, top + height - 1)
        + struct.pack("<6i", left, top, 0, 0, bitmap.width, bitmap.height)
        + struct.pack("<4I", offset, 40, offset + 40, len(bitmap.rows))
        + struct.pack("<IIii", 0, _SRCCOPY, width, height)
        + bitmap.info
        + bitmap.rows,
    )


SMOOTH_PICTURES = record(_SET_STRETCH_MODE, struct.pack("<I", _HALFTONE))


def emf(bitmap: Bitmap) -> bytes:
    """``bitmap`` as an enhanced metafile of its own size."""
    w, h = bitmap.width, bitmap.height
    return metafile([SMOOTH_PICTURES, picture_record(bitmap, (0, 0, w, h))], w, h, bitmap.dpi)


__all__ = (
    "HIMETRIC_PER_INCH",
    "SMOOTH_PICTURES",
    "Bitmap",
    "bitmap",
    "bitmap_from_png",
    "emf",
    "metafile",
    "metafile_size",
    "picture_record",
    "record",
)
