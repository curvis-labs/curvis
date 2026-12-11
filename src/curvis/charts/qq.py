"""The points of a normal QQ plot (SPEC.md, Graphs: Bar family).

Validated against R (validation/r/scripts/normality.R, fixtures ``qq_plot``): for the n
values in increasing order, the normal quantiles z = qnorm(ppoints(n)) and the values a
normal distribution with the data's mean and sample SD predicts there,
mean + SD z. Curvis draws them as GraphPad Prism does: actual values on X, predicted
values on Y, with the line of identity. The line R's ``qqline`` draws (through the
quartiles) is computed too, as a check.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.samples import FloatArray, mean, present


@dataclass(frozen=True)
class QQPoints:
    sorted: FloatArray
    """The values, in increasing order (X)."""
    quantile: FloatArray
    """The normal quantile of each value's plotting position."""
    predicted: FloatArray
    """mean + SD * quantile (Y); NaN for fewer than 2 values."""
    line_slope: float
    line_intercept: float
    """qqline's line on axes (quantile, value); NaN with no values."""

    @property
    def n(self) -> int:
        return len(self.sorted)


def plotting_positions(n: int) -> FloatArray:
    """R's ``ppoints(n)``: (i - a) / (n + 1 - 2a), a = 3/8 for n <= 10, else 1/2."""
    if n == 0:
        return np.empty(0)
    a = 0.375 if n <= 10 else 0.5
    return np.asarray((np.arange(1, n + 1) - a) / (n + 1 - 2 * a), dtype=np.float64)


def qq_points(values: npt.ArrayLike) -> QQPoints:
    """The QQ plot of ``values`` (missing values left out)."""
    from scipy.special import ndtri

    x = np.sort(present(values))
    n = len(x)
    z = np.asarray(ndtri(plotting_positions(n)), dtype=np.float64)
    if n >= 2:
        m = mean(x)
        sd = math.sqrt(float(np.sum((x - m) ** 2)) / (n - 1))
        predicted = m + sd * z
    else:
        predicted = np.full(n, math.nan)
    if n:
        q1, q3 = (float(v) for v in np.quantile(x, [0.25, 0.75]))
        z1, z3 = float(ndtri(0.25)), float(ndtri(0.75))
        slope = (q3 - q1) / (z3 - z1)
        intercept = q1 - slope * z1
    else:
        slope = intercept = math.nan
    return QQPoints(x, z, predicted, slope, intercept)
