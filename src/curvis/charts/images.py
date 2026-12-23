"""Images imported into a project, to put on layouts, as plain data (SPEC.md, Layouts).

A :class:`ProjectImage` holds the file as it was imported, byte for byte, and what is
needed to place it: its size. A panel of a layout names the image and holds its
:class:`Crop`; nothing else about an image can be changed. Reading and decoding files is in
:mod:`curvis.io.images`. No Qt here: the document model imports this module.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from curvis.charts.spec import _enum, _num, _obj, _str
from curvis.data.ids import new_id

if TYPE_CHECKING:
    from curvis.charts.layout import Panel

MIN_IMAGE_MM = 2.0
"""The shortest side of a panel with an image: the strip of a blot is low."""
MIN_CROP = 0.01
"""The least share of the width or the height of an image a crop keeps."""
GOOD_DPI = 300
"""Journals ask for at least this resolution."""
MM_PER_INCH = 25.4


class ImageFormat(StrEnum):
    """The kinds of file that can be imported."""

    PNG = "png"
    JPEG = "jpeg"
    TIFF = "tiff"
    SVG = "svg"

    @property
    def is_vector(self) -> bool:
        return self is ImageFormat.SVG


@dataclass(frozen=True)
class ProjectImage:
    """An image as the document stores it."""

    name: str
    """The name of the file it came from, without its ending."""
    format: ImageFormat
    width: float
    """In pixels, upright (an SVG: in its own units)."""
    height: float
    data: bytes = field(repr=False)
    """The file, unchanged."""
    id: str = field(default_factory=new_id)

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) and v > 0 for v in (self.width, self.height)):
            raise ValueError("an image needs a width and a height")
        if not self.name.strip():
            raise ValueError("an image needs a name")


@dataclass(frozen=True)
class Crop:
    """The part of an image that is shown: its edges as shares of the width and the height
    from the top left corner."""

    left: float = 0.0
    top: float = 0.0
    right: float = 1.0
    bottom: float = 1.0

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top


FULL = Crop()
"""The whole image."""


def crop_problem(crop: Crop) -> str | None:
    """Why ``crop`` is not valid, or None."""
    slack = 1e-9
    edges = (crop.left, crop.top, crop.right, crop.bottom)
    if not all(math.isfinite(v) and -slack <= v <= 1 + slack for v in edges):
        return "a crop is inside its image"
    if min(crop.width, crop.height) < MIN_CROP - slack:
        return f"a crop keeps at least {MIN_CROP:.0%} of the width and the height"
    return None


def aspect_of(image: ProjectImage, crop: Crop = FULL) -> float:
    """Width by height of the part of ``image`` that ``crop`` keeps."""
    return (image.width * crop.width) / (image.height * crop.height)


def resolution(image: ProjectImage, panel: Panel) -> float | None:
    """The dots per inch ``image`` has at the size of ``panel`` (None: an SVG, which is
    sharp at any size)."""
    if image.format.is_vector:
        return None
    return image.width * panel.crop.width / (panel.width / MM_PER_INCH)


def cropped(panel: Panel, image: ProjectImage, crop: Crop) -> Panel:
    """``panel`` showing the part ``crop`` of its image. What is still shown keeps its place
    and size on the page, unless the panel would get too small or too large."""
    scale = panel.width / panel.crop.width  # mm for the whole width
    down = scale * image.height / image.width
    width, height = fitted(scale * crop.width, aspect_of(image, crop))
    return replace(
        panel,
        x=panel.x + (crop.left - panel.crop.left) * scale,
        y=panel.y + (crop.top - panel.crop.top) * down,
        width=width,
        height=height,
        crop=crop,
    )


def fitted(width: float, aspect: float) -> tuple[float, float]:
    """The size of a panel with this ``aspect`` (width by height), ``width`` wide or as near
    to it as a panel can be."""
    from curvis.charts.layout import MAX_PAGE_MM

    width = max(width, MIN_IMAGE_MM, MIN_IMAGE_MM * aspect)
    width = min(width, MAX_PAGE_MM, MAX_PAGE_MM * aspect)
    return width, width / aspect


# --- JSON --------------------------------------------------------------------------------


def crop_to_json(crop: Crop) -> list[float]:
    return [crop.left, crop.top, crop.right, crop.bottom]


def crop_from_json(data: Any) -> Crop:
    if not isinstance(data, list) or len(data) != 4:
        raise ValueError("panel crop must be a list of four numbers")
    return Crop(*(_num(v, "panel crop") for v in data))


def image_to_json(image: ProjectImage) -> dict[str, Any]:
    """What ``project.json`` holds of ``image``; its bytes are a file of their own."""
    return {
        "id": image.id,
        "name": image.name,
        "format": image.format.value,
        "width": image.width,
        "height": image.height,
    }


def image_from_json(value: Any, data: bytes) -> ProjectImage:
    """The image :func:`image_to_json` stored, with its file ``data``. Raises
    ``ValueError`` if it is not valid."""
    obj = _obj(value, "image")
    return ProjectImage(
        name=_str(obj.get("name"), "image name"),
        format=_enum(ImageFormat, obj.get("format"), "image format"),
        width=_num(obj.get("width"), "image width"),
        height=_num(obj.get("height"), "image height"),
        data=data,
        id=_str(obj.get("id"), "image id"),
    )
