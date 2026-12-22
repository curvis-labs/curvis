"""The five-parameter logistic (5PL): a dose-response or standard curve that need not be
symmetric about its midpoint (docs/models.md).

On X' = log10(concentration):

    Y = Bottom + (Top - Bottom) / (1 + 10^((LogXb - X') * HillSlope))^S
    LogXb = LogEC50 + log10(2^(1/S) - 1) / HillSlope

LogEC50 is where the curve is halfway between Bottom and Top, for every S; S = 1 is the
4PL. Concentration 0 (X' = -inf) takes the curve's limit. S stays within
:data:`S_BOUNDS`; a fit that ends there is ambiguous.

With S other than 1, swapping Top and Bottom gives another curve, so the fit cannot be
rewritten as the 4PL's can: one that ends with Top below Bottom (both free) is not
accepted (:meth:`FivePL.rejected`), and the next start is tried.

Automatic initial values: with LogEC50, the slope and S fixed the curve is linear in Bottom
and Top, so a grid of the three is searched with the plateaus solved exactly.
Validated against minpack.lm and drc::LL.5 (``validation/r/scripts/five_pl.R``).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import FitModel, Ordered, parameter_columns, stack_columns
from curvis.analysis.fit.nonlinear import CurveSpec, Derived, best_linear, finite_levels, ranked

type FloatArray = npt.NDArray[np.float64]

LN2 = math.log(2.0)
LN10 = math.log(10.0)
S_BOUNDS = (0.01, 100.0)
GRID_QUANTILES = (0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9)
GRID_SLOPES = (0.5, 1.0, 2.0, 4.0)
GRID_S = (0.2, 0.5, 1.0, 2.0, 5.0)

BOTTOM, TOP, LOG_EC50, HILL_SLOPE, S = range(5)


def _shift(s: npt.ArrayLike) -> FloatArray:
    """(LogXb - LogEC50) * HillSlope = log10(2^(1/S) - 1)."""
    return np.asarray(np.log10(np.expm1(LN2 / np.asarray(s, dtype=np.float64))), dtype=np.float64)


def _shape(z: FloatArray, s: npt.ArrayLike) -> tuple[FloatArray, FloatArray]:
    """(1 + 10^z)^-S and ln(1 + 10^z), also where 10^z overflows. Call inside
    ``np.errstate(all="ignore")``."""
    log_term = np.logaddexp(0.0, z * LN10)
    return np.asarray(np.exp(-np.asarray(s) * log_term), dtype=np.float64), log_term


class FivePL(FitModel):
    name = "Five-parameter logistic"
    parameters = ("bottom", "top", "log_ec50", "hill_slope", "s")
    log10_parameters = ("log_ec50",)
    linear_parameters = ("bottom", "top")
    ordered = (Ordered("bottom", "top", ("bottom", "top")),)

    def _z(self, x: FloatArray, lec: Any, h: Any, s: Any) -> FloatArray:
        z = (lec - x) * h
        # A slope of 0 at concentration 0 (0 * inf): the curve is flat at its midpoint.
        return np.where(np.isnan(z), 0.0, z) + _shift(s)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b, t, lec, h, s = parameter_columns(p)
        with np.errstate(all="ignore"):
            g, _ = _shape(self._z(x, lec, h, s), s)
            return np.asarray(b + (t - b) * g, dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b, t, lec, h, s = parameter_columns(p)
        span = t - b
        with np.errstate(all="ignore"):
            z = self._z(x, lec, h, s)
            g, log_term = _shape(z, s)
            # d g / d z = -S g u / (1 + u) ln 10, u = 10^z; u / (1 + u) = 1 / (1 + 10^-z)
            dz = -s * g * np.exp(-np.logaddexp(0.0, -z * LN10)) * LN10
            shift_ds = -LN2 / (s * s * LN10) / -np.expm1(-LN2 / s)
            out = stack_columns([
                1.0 - g, g, span * dz * h, span * dz * (lec - x),
                span * (dz * shift_ds - g * log_term),
            ])  # fmt: skip
        out[~np.isfinite(out)] = 0.0  # at concentration 0: the limit is 0
        return out

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        low, high = (float(np.min(y)), float(np.max(y))) if len(y) else (0.0, 1.0)
        levels = finite_levels(x)
        middle = float(np.median(levels)) if len(levels) else 0.0
        fallback = np.array([low, high, middle, 1.0, 1.0])
        if len(levels) < 2:
            return [fallback]
        at = np.unique(np.quantile(levels, GRID_QUANTILES))
        slopes = np.array([*GRID_SLOPES, *(-h for h in GRID_SLOPES)])
        lec, h, s = (a.ravel() for a in np.meshgrid(at, slopes, GRID_S, indexing="ij"))
        with np.errstate(all="ignore"):
            z = (lec[:, None] - x[None, :]) * h[:, None] + _shift(s)[:, None]
            g, _ = _shape(z, s[:, None])
        coef, rss = best_linear(np.stack([1.0 - g, g], axis=2), y)
        rss = np.where(coef[:, 1] >= coef[:, 0], rss, np.inf)  # Top at or above Bottom
        return ranked(np.column_stack([coef, lec, h, s]), rss) or [fallback]

    def rejected(self, p: FloatArray, free: tuple[bool, ...], x: FloatArray) -> str:
        if free[BOTTOM] and free[TOP] and p[TOP] < p[BOTTOM]:
            return "the fit ended with Top below Bottom"
        return ""


def _ten_to(v: float) -> float:
    return float(10.0**v)


FIVE_PL = CurveSpec(
    key="five_pl",
    model=FivePL(),
    labels={
        "bottom": "Bottom",
        "top": "Top",
        "log_ec50": "LogEC50",
        "hill_slope": "Hill slope",
        "s": "S",
    },
    derived=(Derived("ec50", "EC50", of="log_ec50", transform=_ten_to),),
    log_x=True,
    aliases={"slope": "hill_slope", "asymmetry": "s"},
    bounds={"s": S_BOUNDS},
)
