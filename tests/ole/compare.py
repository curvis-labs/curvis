"""How much a picture of a figure differs from its export."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
from scipy.ndimage import maximum_filter, minimum_filter

type Pixels = npt.NDArray[np.uint8]

DPI = 381
"""15 pixels to the millimetre, so that a page is whole pixels. An export cuts off part of a
pixel at the top, and everything on it would then be up to a pixel higher than on the page."""
TOLERANCE = 60
"""Of a colour (0 to 255): edges are smoothed in different ways."""


def missed(got: Pixels, wanted: Pixels) -> npt.NDArray[np.bool_]:
    """The pixels of either image that the other has nowhere within one pixel."""
    height, width = (min(a, b) for a, b in zip(got.shape[:2], wanted.shape[:2], strict=True))
    assert abs(got.shape[0] - wanted.shape[0]) <= 1 and abs(got.shape[1] - wanted.shape[1]) <= 1
    one, two = (x[:height, :width, :3].astype(np.int16) for x in (got, wanted))
    result = np.zeros((height, width), dtype=np.bool_)
    for a, b in ((one, two), (two, one)):
        low: Any = minimum_filter(b, (3, 3, 1))
        high: Any = maximum_filter(b, (3, 3, 1))
        result |= ((a < low - TOLERANCE) | (a > high + TOLERANCE)).any(axis=-1)
    return result
