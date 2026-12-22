"""Gompertz growth: growth that slows down towards a largest size.

    Y = YM * (Y0 / YM)^exp(-K * X)

For sizes or counts, not for their logarithms. Y0 and YM have the same sign: |Y0 / YM| is
used, and Y0 is reported with the sign of YM. Validated against minpack.lm and stats::nls
with SSgompertz (``validation/r/scripts/gompertz_growth.R``); equations in docs/models.md.

Automatic initial values: with K and ln(YM / Y0) fixed the curve is linear in YM, so a
grid of the two (the second at the first X) is searched with YM solved exactly.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import FitModel, SmoothForm, parameter_columns, stack_columns
from curvis.analysis.fit.nonlinear import CurveSpec, best_linear, finite_levels, ranked

type FloatArray = npt.NDArray[np.float64]

GRID_DEPTHS = np.concatenate([np.logspace(-1.0, 1.3, 14), [-0.3, -1.0, -2.5]])
"""ln(YM / Y) at the first X; negative for a curve that shrinks towards YM."""
GRID_RATES = np.logspace(-0.5, 1.7, 14)
"""K times the X span."""


class _FromInitialRate(FitModel):
    """The Gompertz curve with its relative growth rate at X = 0, R = K ln(YM / Y0), in the
    place of YM: Y = Y0 exp(R (1 - exp(-K X)) / K). Where K passes through 0 YM goes to
    infinity and comes back from 0, while this is Y0 exp(R X)."""

    name = "Gompertz growth"
    parameters = ("y0", "ym", "k")  # R stands in the place of YM
    keeps_sign = ("y0",)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, rate, k = parameter_columns(p)
        with np.errstate(all="ignore"):
            return np.asarray(y0 * np.exp(rate * _run(x, k)[0]), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, rate, k = parameter_columns(p)
        with np.errstate(all="ignore"):
            u, du = _run(x, k)
            g = np.exp(rate * u)
            return stack_columns([g * np.ones_like(u), y0 * g * u, y0 * g * rate * du])


def _run(x: FloatArray, k: FloatArray | float) -> tuple[FloatArray, FloatArray]:
    """(1 - exp(-k x)) / k and its derivative to k, also at and near k = 0."""
    z = np.asarray(k * x, dtype=np.float64)
    small = np.abs(z) < 1e-3
    safe = np.where(small, 1.0, z)
    ratio = np.where(small, 1 - z / 2 + z**2 / 6 - z**3 / 24 + z**4 / 120, -np.expm1(-safe) / safe)
    slope = np.where(
        small,
        -1 / 2 + z / 3 - z**2 / 8 + z**3 / 30 - z**4 / 144,
        (np.exp(-safe) * (1 + safe) - 1) / safe**2,
    )
    return x * ratio, x**2 * slope


def _initial_rate(p: FloatArray) -> tuple[float, FloatArray]:
    y0, ym, k = (float(v) for v in p)
    depth = math.log(abs(ym / y0))
    return k * depth, np.array([-k / y0, k / ym, depth])


class GompertzGrowth(FitModel):
    name = "Gompertz growth"
    parameters = ("y0", "ym", "k")
    keeps_sign = ("y0",)
    smooth = SmoothForm(_FromInitialRate(), "ym", _initial_rate)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, ym, k = parameter_columns(p)
        with np.errstate(all="ignore"):
            log_ratio = np.log(np.abs(y0 / ym))
            return np.asarray(ym * np.exp(log_ratio * np.exp(-k * x)), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        y0, ym, k = parameter_columns(p)
        with np.errstate(all="ignore"):
            e = np.exp(-k * x)
            log_ratio = np.log(np.abs(y0 / ym))
            g = np.exp(log_ratio * e)
            return stack_columns([ym * g * e / y0, g * (1.0 - e), -ym * g * log_ratio * x * e])

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        levels = finite_levels(x)
        top = float(np.max(y)) if len(y) else 1.0
        if len(levels) < 2:
            return [np.array([top / 2 or 0.5, top or 1.0, 1.0])]
        x0, width = float(levels[0]), float(levels[-1] - levels[0])
        depth, k = (a.ravel() for a in np.meshgrid(GRID_DEPTHS, GRID_RATES / width))
        with np.errstate(all="ignore"):
            g = np.exp(-depth[:, None] * np.exp(-k[:, None] * (x[None, :] - x0)))
            coef, rss = best_linear(g[:, :, None], y)
            ym = coef[:, 0]
            y0 = ym * np.exp(-depth * np.exp(k * x0))
        rss = np.where(y0 != 0, rss, math.inf)  # a Y0 that underflows cannot be a start
        return ranked(np.column_stack([y0, ym, k]), rss) or [np.array([top / 10, top, 1 / width])]

    def canonical(self, p: FloatArray, free: tuple[bool, ...]) -> FloatArray:
        if free[0]:
            return np.array([math.copysign(p[0], p[1]), p[1], p[2]])
        return p


GOMPERTZ_GROWTH = CurveSpec(
    key="gompertz_growth",
    model=GompertzGrowth(),
    labels={"y0": "Y0", "ym": "YM", "k": "K"},
)
