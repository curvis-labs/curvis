"""Binding curves: one-site and two-site saturation binding, and competitive binding.

Equations (docs/models.md):

    one site:     Y = Bmax * X / (Kd + X)
    two sites:    Y = Bmax_1 * X / (Kd_1 + X) + Bmax_2 * X / (Kd_2 + X)
    competition:  Y = Bottom + (Top - Bottom) / (1 + 10^(X' - LogIC50)),  X' = log10(X)

The saturation curves are for specific binding: nonspecific binding is subtracted first.
Two sites are reported with Kd_1 <= Kd_2. Competition is the 4PL with a Hill slope of -1;
with the radioligand's concentration L and its Kd it also gives Ki = IC50 / (1 + L / Kd)
(Cheng and Prusoff), L and Kd counting as known exactly. Every parameter is unbounded.
Validated against minpack.lm and stats::nls (``validation/r/scripts/binding.R``).

Automatic initial values: with the Kds (or LogIC50) fixed the curves are linear in the
other parameters, so a grid of them is searched with those solved exactly.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import FitModel, Ordered, parameter_columns, stack_columns
from curvis.analysis.fit.kinetics import MichaelisMenten
from curvis.analysis.fit.nonlinear import CurveSpec, Derived, best_linear, finite_levels, ranked

type FloatArray = npt.NDArray[np.float64]

LN10 = math.log(10.0)
GRID_KDS = 13
"""Kds of the two-site grid (every pair is tried)."""
GRID_IC50S = 25


class OneSiteBinding(MichaelisMenten):
    """Michaelis-Menten's curve with the names of a binding experiment."""

    name = "One-site binding"
    parameters = ("bmax", "kd")
    keeps_sign = ("kd",)
    linear_parameters = ("bmax",)


class TwoSiteBinding(FitModel):
    name = "Two-site binding"
    parameters = ("bmax_1", "kd_1", "bmax_2", "kd_2")
    keeps_sign = ("kd_1", "kd_2")
    linear_parameters = ("bmax_1", "bmax_2")
    ordered = (Ordered("kd_1", "kd_2", parameters),)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b1, k1, b2, k2 = parameter_columns(p)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.asarray(b1 * x / (k1 + x) + b2 * x / (k2 + x), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b1, k1, b2, k2 = parameter_columns(p)
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            d1, d2 = k1 + x, k2 + x
            return stack_columns([x / d1, -b1 * x / d1**2, x / d2, -b2 * x / d2**2])

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        levels = finite_levels(np.abs(x))
        levels = levels[levels > 0]
        if len(levels) == 0:
            return [np.array([1.0, 1.0, 1.0, 10.0])]
        low, high = math.log10(levels[0]), math.log10(levels[-1])
        kds = np.logspace(low - 0.5, high + 0.5, GRID_KDS)
        i, j = np.triu_indices(GRID_KDS, k=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            h = x[None, :] / (kds[:, None] + x[None, :])
        coef, rss = best_linear(np.stack([h[i], h[j]], axis=2), y)
        found = ranked(np.column_stack([coef[:, 0], kds[i], coef[:, 1], kds[j]]), rss)
        return found or [np.array([1.0, kds[3], 1.0, kds[-4]])]

    def canonical(self, p: FloatArray, free: tuple[bool, ...]) -> FloatArray:
        if all(free) and p[1] > p[3]:
            return p[[2, 3, 0, 1]]
        return p


class CompetitiveBinding(FitModel):
    """On X' = log10(concentration of the competitor); X' = -inf (none) gives Top."""

    name = "Competitive binding"
    parameters = ("bottom", "top", "log_ic50")
    log10_parameters = ("log_ic50",)
    linear_parameters = ("bottom", "top")

    def _g(self, x: FloatArray, log_ic50: Any) -> FloatArray:
        return np.asarray(1.0 / (1.0 + np.power(10.0, x - log_ic50)), dtype=np.float64)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b, t, l50 = parameter_columns(p)
        with np.errstate(over="ignore", invalid="ignore"):
            return np.asarray(b + (t - b) * self._g(x, l50), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b, t, l50 = parameter_columns(p)
        with np.errstate(over="ignore", invalid="ignore"):
            g = self._g(x, l50)
            return stack_columns([1.0 - g, g, (t - b) * g * (1.0 - g) * LN10])

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        levels = finite_levels(x)
        if len(levels) == 0:
            return [np.array([0.0, 1.0, 0.0])]
        at = np.linspace(levels[0] - 0.5, levels[-1] + 0.5, GRID_IC50S)
        with np.errstate(over="ignore", invalid="ignore"):
            g = self._g(x[None, :], at[:, None])
        coef, rss = best_linear(np.stack([1.0 - g, g], axis=2), y)
        fallback = np.array([float(np.min(y)), float(np.max(y)), float(np.median(levels))])
        return ranked(np.column_stack([coef, at]), rss) or [fallback]


def _ten_to(v: float) -> float:
    return float(10.0**v)


ONE_SITE_BINDING = CurveSpec(
    key="one_site_binding",
    model=OneSiteBinding(),
    labels={"bmax": "Bmax", "kd": "Kd"},
)

TWO_SITE_BINDING = CurveSpec(
    key="two_site_binding",
    model=TwoSiteBinding(),
    labels={"bmax_1": "Bmax 1", "kd_1": "Kd 1", "bmax_2": "Bmax 2", "kd_2": "Kd 2"},
)

COMPETITIVE_BINDING = CurveSpec(
    key="competitive_binding",
    model=CompetitiveBinding(),
    labels={"bottom": "Bottom", "top": "Top", "log_ic50": "LogIC50"},
    derived=(Derived("ic50", "IC50", of="log_ic50", transform=_ten_to),),
    log_x=True,
)
"""Without a Ki; see :func:`competitive_binding`."""


def has_ki(radioligand: float, kd: float) -> bool:
    """A Ki needs both values, a concentration of 0 or more and a Kd above 0."""
    return math.isfinite(radioligand) and math.isfinite(kd) and radioligand >= 0 and kd > 0


def competitive_binding(radioligand: float = math.nan, kd: float = math.nan) -> CurveSpec:
    """Competitive binding, with the Ki when the radioligand's concentration and its Kd
    (in one unit) are given."""
    if not has_ki(radioligand, kd):
        return COMPETITIVE_BINDING
    factor = 1.0 + radioligand / kd

    def ki(log_ic50: float) -> float:
        return _ten_to(log_ic50) / factor

    derived = (*COMPETITIVE_BINDING.derived, Derived("ki", "Ki", of="log_ic50", transform=ki))
    return replace(COMPETITIVE_BINDING, derived=derived)
