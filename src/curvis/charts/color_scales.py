"""The colour scales of heat maps (SPEC.md, Heat maps).

Each remains readable with colour blindness: a sequential scale gets steadily lighter or
darker, and the two halves of a diverging one differ in hue as well as getting darker away
from its middle (tests/unit/test_color_scales.py simulates it). None contains grey but for
the light middle of the diverging ones, so grey is free for empty cells that are too small
for a diagonal line.

The colours are those of Matplotlib's ``viridis``, ``magma``, ``Blues``, ``RdBu_r`` and
``PRGn`` (the last three from ColorBrewer), kept here as a few colours to blend between, as
Matplotlib is not loaded for drawing on screen.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

import numpy as np
import numpy.typing as npt

type FloatArray = npt.NDArray[np.float64]
type RGB = npt.NDArray[np.uint8]

STEPS = 257
"""Colours of a scale (odd, so that a diverging one has its middle exactly)."""


@dataclass(frozen=True)
class ColorScale:
    id: str
    name: str
    colors: tuple[str, ...]
    """From the lowest value to the highest, evenly spaced."""
    diverging: bool = False
    """It has a middle, from which it goes to a colour on either side."""


VIRIDIS = ColorScale(
    "viridis",
    "Viridis",
    (
        "#440154", "#48186a", "#472d7b", "#424086", "#3b528b", "#33638d", "#2c728e", "#26828e",
        "#21918c", "#1fa088", "#28ae80", "#3fbc73", "#5ec962", "#84d44b", "#addc30", "#d8e219",
        "#fde725",
    ),
)  # fmt: skip
MAGMA = ColorScale(
    "magma",
    "Magma",
    (
        "#000004", "#0a0822", "#1d1147", "#36106b", "#51127c", "#6a1c81", "#832681", "#9c2e7f",
        "#b73779", "#d0416f", "#e75263", "#f56b5c", "#fc8961", "#fea772", "#fec488", "#fde2a3",
        "#fcfdbf",
    ),
)  # fmt: skip
BLUES = ColorScale(
    "blues",
    "Blues",
    (
        "#f7fbff", "#deebf7", "#c6dbef", "#9dcae1", "#6aaed6", "#4191c6", "#2070b4", "#08509b",
        "#08306b",
    ),
)  # fmt: skip
BLUE_RED = ColorScale(
    "blue_red",
    "Blue-red",
    (
        "#053061", "#2065ab", "#4393c3", "#90c4dd", "#d1e5f0", "#f7f6f6", "#fddbc7", "#f3a481",
        "#d6604d", "#b1182b", "#67001f",
    ),
    diverging=True,
)  # fmt: skip
PURPLE_GREEN = ColorScale(
    "purple_green",
    "Purple-green",
    (
        "#40004b", "#752982", "#9970ab", "#c1a4ce", "#e7d4e8", "#f6f7f6", "#d9f0d3", "#a5da9f",
        "#5aae61", "#1a7736", "#00441b",
    ),
    diverging=True,
)  # fmt: skip

SCALES = {s.id: s for s in (VIRIDIS, MAGMA, BLUES, BLUE_RED, PURPLE_GREEN)}
"""By id, in the order the dialogs list them."""


@cache
def table(scale_id: str, reverse: bool = False) -> RGB:
    """The :data:`STEPS` colours of a scale (rows of red, green and blue)."""
    colors = SCALES[scale_id].colors
    stops = np.array([[int(c[i : i + 2], 16) for i in (1, 3, 5)] for c in colors], np.float64)
    at, places = np.linspace(0, 1, STEPS), np.linspace(0, 1, len(colors))
    found = np.column_stack([np.interp(at, places, stops[:, k]) for k in range(3)])
    rgb = np.rint(found).astype(np.uint8)
    if reverse:
        rgb = rgb[::-1].copy()
    rgb.flags.writeable = False
    return rgb


def shares(
    values: npt.ArrayLike, low: float, high: float, middle: float | None = None
) -> FloatArray:
    """Where ``values`` are on a scale that goes from ``low`` to ``high``, from 0 to 1;
    those outside get the end they are nearest to, and a missing value stays NaN.

    With a ``middle`` (a diverging scale), that value is at 0.5, and equal distances above
    and below it are equally far from it: the end farther from it decides how far."""
    v = np.asarray(values, dtype=np.float64)
    with np.errstate(invalid="ignore", over="ignore"):
        if middle is None:
            # Halves, so that the width of a huge range does not overflow.
            found = (v / 2 - low / 2) / ((high / 2 - low / 2) or 1.0)
        else:
            reach = max(high / 2 - middle / 2, middle / 2 - low / 2) or 1.0
            found = 0.5 + (v / 2 - middle / 2) / reach / 2
    return np.asarray(np.clip(found, 0.0, 1.0), dtype=np.float64)


def colors_at(share: FloatArray, scale_id: str, reverse: bool = False) -> RGB:
    """The colours at ``share`` (0 to 1) of a scale; one more axis than ``share``. A missing
    share gets the first colour: the caller draws it in another way."""
    index = np.nan_to_num(share * (STEPS - 1), nan=0.0)
    return np.asarray(table(scale_id, reverse)[np.rint(index).astype(np.intp)], dtype=np.uint8)


def luminance(rgb: npt.ArrayLike) -> FloatArray:
    """The relative luminance (WCAG) of colours whose last axis is red, green and blue."""
    c = np.asarray(rgb, dtype=np.float64) / 255
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return np.asarray(linear @ np.array([0.2126, 0.7152, 0.0722]), dtype=np.float64)


def rgb_of(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
