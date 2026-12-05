"""The mapping of a broken axis (SPEC.md, Graphs: axis breaks).

An axis with a break shows two parts of its range, ``low`` to ``start`` and ``end`` to
``high``, with a gap between them. Its **display coordinates** run over the same range,
``low`` to ``high``, so the other axis, the page and everything that measures in plot
units stay as they are:

- the lower part takes ``share × (1 − GAP_SHARE)`` of the axis, from ``low``;
- the gap takes ``GAP_SHARE`` of it;
- the upper part takes the rest, up to ``high``.

Values in the skipped range (strictly between ``start`` and ``end``) have no place:
:meth:`Warp.value` gives NaN. Both renderers draw display coordinates
(curvis.charts.breaks maps a graph's data and marks), so they draw the same parts, gaps
and cuts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

GAP_SHARE = 0.04
"""The gap between the two parts, as a share of the axis."""
BREAK_MARK_PT = 7.0
"""How far each of the two slanted lines at a break reaches across the axis line."""


@dataclass(frozen=True)
class Warp:
    low: float
    high: float
    start: float
    """The last value of the lower part."""
    end: float
    """The first value of the upper part."""
    share: float
    """The share of the axis (without the gap) the lower part gets."""

    @staticmethod
    def of(low: float, high: float, start: float, end: float, share: float | None) -> Warp:
        """The warp of a break from ``start`` to ``end`` on ``low``–``high``; ``share``
        None is Auto: in proportion to the values each part shows."""
        if share is None:
            share = (start - low) / ((start - low) + (high - end))
        return Warp(low, high, start, end, share)

    @property
    def gap(self) -> tuple[float, float]:
        """Where the gap is, in display coordinates."""
        span = self.high - self.low
        gap_start = self.low + self.share * (1 - GAP_SHARE) * span
        return gap_start, gap_start + GAP_SHARE * span

    def value(self, v: float) -> float:
        """``v`` in display coordinates (NaN in the skipped range or if not finite)."""
        if not math.isfinite(v):
            return math.nan
        gap_start, gap_end = self.gap
        if v <= self.start:
            return self.low + (v - self.low) * (gap_start - self.low) / (self.start - self.low)
        if v >= self.end:
            return gap_end + (v - self.end) * (self.high - gap_end) / (self.high - self.end)
        return math.nan

    def values(self, v: npt.ArrayLike) -> FloatArray:
        """:meth:`value` of each of ``v``."""
        a = np.asarray(v, dtype=np.float64)
        gap_start, gap_end = self.gap
        lower = self.low + (a - self.low) * (gap_start - self.low) / (self.start - self.low)
        upper = gap_end + (a - self.end) * (self.high - gap_end) / (self.high - self.end)
        with np.errstate(invalid="ignore"):
            out = np.where(a <= self.start, lower, np.where(a >= self.end, upper, np.nan))
        return np.asarray(out, dtype=np.float64)

    def clamped(self, v: npt.ArrayLike) -> FloatArray:
        """:meth:`values`, with a value in the skipped range put at the nearer end of the
        gap (for the corners of a shape, which has to stay closed)."""
        a = np.asarray(v, dtype=np.float64)
        middle = (self.start + self.end) / 2
        with np.errstate(invalid="ignore"):
            inside = (a > self.start) & (a < self.end)
            a = np.where(inside & (a < middle), self.start, np.where(inside, self.end, a))
        return self.values(a)

    def shows(self, v: float) -> bool:
        """True if ``v`` is in one of the two parts."""
        return v <= self.start or v >= self.end


__all__ = ("BREAK_MARK_PT", "GAP_SHARE", "Warp")
