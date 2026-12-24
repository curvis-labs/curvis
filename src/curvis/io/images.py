"""Reading image files for layouts: PNG, JPEG, TIFF and SVG (SPEC.md, Layouts).

:func:`read_image` checks a file and gives the :class:`~curvis.charts.images.ProjectImage`
the document stores, with the file unchanged. :func:`picture` gives the pixels to draw a
part of an image at a size. Both can take a while, so they run as scheduler jobs with
:data:`IMPORTS`.

Images are shown as they are: the colours of an embedded profile are turned into sRGB, the
orientation a camera stored is followed, and the 65,536 grays of a 16-bit image are shown
evenly from black to white, or over the display range ImageJ saved in the file. Nothing
else changes their brightness.
"""

from __future__ import annotations

import io
import re
import threading
import warnings
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from curvis.charts.images import Crop, ImageFormat, ProjectImage

if TYPE_CHECKING:
    from PIL.Image import Image

type Pixels = NDArray[np.uint8]
"""Rows of gray values (height × width) or of red, green, blue, alpha (height × width × 4)."""

IMPORTS = (
    "PIL.Image",
    "PIL.ImageOps",
    "PIL.ImageCms",
    "PIL.PngImagePlugin",
    "PIL.JpegImagePlugin",
    "PIL.TiffImagePlugin",
)
"""What jobs that call this module import, for :class:`curvis.compute.jobs.Job`."""

SUFFIXES = {
    ".png": ImageFormat.PNG,
    ".jpg": ImageFormat.JPEG,
    ".jpeg": ImageFormat.JPEG,
    ".tif": ImageFormat.TIFF,
    ".tiff": ImageFormat.TIFF,
    ".svg": ImageFormat.SVG,
}
MAX_BYTES = 200_000_000
MAX_PIXELS = 100_000_000
"""Larger images take too much memory: 100 megapixels is an A4 page at 900 dpi."""
CACHE_BYTES = 400_000_000
"""How much decoded images may take while they are kept for the next size or crop."""
DARK_SHARE = 0.25
"""A 16-bit image whose brightest pixel is below this share of the range looks dark."""

_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", ImageFormat.PNG),
    (b"\xff\xd8\xff", ImageFormat.JPEG),
    (b"II*\x00", ImageFormat.TIFF),
    (b"MM\x00*", ImageFormat.TIFF),
    (b"II+\x00", ImageFormat.TIFF),
    (b"MM\x00+", ImageFormat.TIFF),
)
_PHOTOMETRIC, _DESCRIPTION = 262, 270  # TIFF tags


class ImageError(ValueError):
    """An image file cannot be used; the message says why."""


@dataclass(frozen=True)
class Decoded:
    """The pixels of an image and what the user should know about them."""

    pixels: Pixels
    note: str = ""


def is_image_file(path: str | Path) -> bool:
    """Whether the name of the file has one of the endings that can be imported."""
    return Path(path).suffix.lower() in SUFFIXES


def read_image(path: str | Path) -> tuple[ProjectImage, str]:
    """The image in the file ``path``, and a note about how it is shown ("": none).

    Raises :class:`ImageError` if it cannot be used, and ``OSError`` if it cannot be read.
    """
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ImageError(f"'{path.name}' is larger than {MAX_BYTES // 1_000_000} MB.")
    data = path.read_bytes()
    name = " ".join(path.stem.split()) or "Image"
    kind = _format_of(data)
    if kind is None:
        raise ImageError(f"'{path.name}' is not a PNG, JPEG, TIFF or SVG image.")
    try:
        if kind.is_vector:
            width, height = _svg_size(data)
            return ProjectImage(name, kind, width, height, data), ""
        decoded = decode(kind, data)
    except ImageError as e:
        raise ImageError(f"'{path.name}' cannot be imported. {e}") from None
    height, width = decoded.pixels.shape[:2]
    return ProjectImage(name, kind, float(width), float(height), data), decoded.note


def _format_of(data: bytes) -> ImageFormat | None:
    """What ``data`` is, from how it starts: a file can have the wrong ending."""
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            return kind
    if re.search(rb"<(?:\w+:)?svg[\s>]", data[:100_000]):
        return ImageFormat.SVG
    return None


# --- pixels ------------------------------------------------------------------------------


def decode(kind: ImageFormat, data: bytes) -> Decoded:
    """All pixels of a PNG, JPEG or TIFF file, upright, 8 bits each."""
    from PIL import ImageOps
    from PIL.JpegImagePlugin import JpegImageFile
    from PIL.PngImagePlugin import PngImageFile
    from PIL.TiffImagePlugin import TiffImageFile

    # The readers by name: Image.open would load all others when a file is damaged.
    reader: Any = {
        ImageFormat.PNG: PngImageFile,
        ImageFormat.JPEG: JpegImageFile,
        ImageFormat.TIFF: TiffImageFile,
    }[kind]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # odd metadata does not matter here
            file = reader(io.BytesIO(data))
            if file.width * file.height > MAX_PIXELS:
                raise ImageError(f"It has more than {MAX_PIXELS // 1_000_000} megapixels.")
            pages = int(getattr(file, "n_frames", 1)) if kind is ImageFormat.TIFF else 1
            tags = dict(file.tag_v2) if kind is ImageFormat.TIFF else {}
            profile = file.info.get("icc_profile")
            file.load()
            image = ImageOps.exif_transpose(file)
            notes = [f"Only the first of its {pages} pages is shown."] if pages > 1 else []
            if image.mode.startswith("I;16"):
                pixels, note = _sixteen_bit(image, tags)
                notes += [note] if note else []
            else:
                pixels = _eight_bit(image, profile)
    except ImageError:
        raise
    except Exception as e:  # Pillow raises many kinds for damaged files
        raise ImageError("The file is damaged or of a kind Curvis cannot read.") from e
    return Decoded(pixels, " ".join(notes))


def _sixteen_bit(image: Image, tags: dict[int, Any]) -> tuple[Pixels, str]:
    """Grays of 16 bits as 8 bits: evenly over the whole range, or that saved by ImageJ."""
    values = np.asarray(image).astype(np.float32)
    low, high = _display_range(tags) or (0.0, 65535.0)
    note = ""
    if (low, high) == (0.0, 65535.0) and values.max(initial=0) < DARK_SHARE * high:
        note = (
            "It looks dark because it uses only a part of its 16-bit range. Set its display "
            "range in ImageJ, or save it as 8-bit, and import it again."
        )
    shown = np.clip((values - low) * (255.0 / (high - low)), 0, 255)
    pixels = np.rint(shown).astype(np.uint8)
    if tags.get(_PHOTOMETRIC) == 0:  # 0 is white; Pillow leaves this to the caller
        pixels = 255 - pixels
        note = ""
    return pixels, note


def _display_range(tags: dict[int, Any]) -> tuple[float, float] | None:
    """The range of grays ImageJ showed the image with, from its description."""
    text = tags.get(_DESCRIPTION)
    if not isinstance(text, str) or not text.startswith("ImageJ="):
        return None
    found = dict(re.findall(r"^(min|max)=([-+.\deE]+)\s*$", text, re.MULTILINE))
    try:
        low, high = float(found["min"]), float(found["max"])
    except (KeyError, ValueError):
        return None
    return (low, high) if low < high else None


def _eight_bit(image: Image, profile: bytes | None) -> Pixels:
    if image.mode in ("I", "F"):
        raise ImageError("It has 32 bits per pixel. Save it with 8 or 16 bits.")
    if image.mode in ("P", "PA"):
        image = image.convert("RGBA")
    elif image.mode == "1":
        image = image.convert("L")
    alpha = image.getchannel("A") if image.mode in ("RGBA", "LA") else None
    if image.mode in ("RGBA", "LA"):
        image = image.convert(image.mode[:-1])
    image = _srgb(image, profile)
    if image.mode == "L" and alpha is None:
        return np.asarray(image)
    image = image.convert("RGB")
    if alpha is None:
        return np.asarray(image.convert("RGBA"))
    image.putalpha(alpha)
    return np.asarray(image)


def _srgb(image: Image, profile: bytes | None) -> Image:
    """``image`` with the colours of its embedded profile as sRGB. Grays stay as they are
    stored."""
    from PIL import ImageCms

    if not profile or image.mode not in ("RGB", "CMYK"):
        return image
    try:
        given = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        new = ImageCms.profileToProfile(
            image, given, ImageCms.createProfile("sRGB"), outputMode="RGB"
        )
    except (ImageCms.PyCMSError, OSError):
        return image  # a damaged profile
    return new if new is not None else image


# --- pictures ----------------------------------------------------------------------------


class _Cache:
    """Images decoded last, for the next size or crop."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._kept: OrderedDict[str, Pixels] = OrderedDict()

    def pixels(self, image: ProjectImage) -> Pixels:
        with self._lock:
            if image.id in self._kept:
                self._kept.move_to_end(image.id)
                return self._kept[image.id]
        pixels = decode(image.format, image.data).pixels
        with self._lock:
            self._kept[image.id] = pixels
            while len(self._kept) > 1 and sum(p.nbytes for p in self._kept.values()) > CACHE_BYTES:
                self._kept.popitem(last=False)
        return pixels

    def clear(self) -> None:
        with self._lock:
            self._kept.clear()


_cache = _Cache()


def picture(image: ProjectImage, crop: Crop, width: int, height: int) -> Pixels:
    """The part ``crop`` of ``image`` as ``width`` × ``height`` pixels: red, green, blue,
    alpha."""
    if image.format.is_vector:
        return _svg_picture(image, crop, width, height)
    from PIL import Image

    pixels = _cache.pixels(image)
    rows, columns = pixels.shape[:2]
    left, right = _edges(crop.left, crop.right, columns)
    top, bottom = _edges(crop.top, crop.bottom, rows)
    # Cut first: what is cropped off must not shine through at the edges.
    small = Image.fromarray(pixels[top:bottom, left:right]).resize(
        (width, height), Image.Resampling.BICUBIC, reducing_gap=3.0
    )
    return np.asarray(small.convert("RGBA"))


def shown_pixels(image: ProjectImage, crop: Crop) -> tuple[int, int]:
    """How many pixels of its own the part ``crop`` of ``image`` has across and down (an SVG:
    units)."""
    left, right = _edges(crop.left, crop.right, round(image.width))
    top, bottom = _edges(crop.top, crop.bottom, round(image.height))
    return right - left, bottom - top


def _edges(start: float, end: float, length: int) -> tuple[int, int]:
    """The first pixel of ``length`` that is kept and the one after the last."""
    first = min(round(start * length), length - 1)
    return first, max(round(end * length), first + 1)


def forget() -> None:
    """Free the memory of decoded images (no layout is shown any more)."""
    _cache.clear()


# --- SVG ---------------------------------------------------------------------------------


def _svg_size(data: bytes) -> tuple[float, float]:
    from PySide6.QtCore import QByteArray
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(QByteArray(data))
    size = renderer.defaultSize()
    if not renderer.isValid() or size.width() <= 0 or size.height() <= 0:
        raise ImageError("The file is damaged or is empty.")
    box = renderer.viewBoxF()
    if box.width() > 0 and box.height() > 0:  # whole pixels would change its proportions
        return box.width(), box.height()
    return float(size.width()), float(size.height())


def _svg_picture(image: ProjectImage, crop: Crop, width: int, height: int) -> Pixels:
    from PySide6.QtCore import QByteArray, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    canvas = QImage(width, height, QImage.Format.Format_RGBA8888)
    canvas.fill(Qt.GlobalColor.transparent)
    across, down = width / crop.width, height / crop.height
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer = QSvgRenderer(QByteArray(image.data))
    renderer.render(painter, QRectF(-crop.left * across, -crop.top * down, across, down))
    painter.end()
    rows = np.frombuffer(canvas.constBits(), np.uint8).reshape(height, canvas.bytesPerLine())
    return rows[:, : 4 * width].reshape(height, width, 4).copy()
