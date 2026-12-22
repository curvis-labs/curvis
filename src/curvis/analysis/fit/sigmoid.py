"""The Boltzmann sigmoid, for a sigmoidal curve on a linear X such as a voltage.

    Y = Bottom + (Top - Bottom) / (1 + exp((V50 - X) / Slope))

A positive Slope rises, a negative one falls; the larger, the shallower. The curve can be
written with Top and Bottom swapped and the slope negated: Curvis reports the form with
Top >= Bottom. Validated against minpack.lm and stats::nls with SSfpl
(``validation/r/scripts/boltzmann.R``) and NIST's Rat42; equations in docs/models.md.

Automatic initial values: for a fixed V50 and Slope the curve is linear in Bottom and
Top, so a grid of the two is searched with the plateaus solved exactly.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import FitModel, parameter_columns, stack_columns
from curvis.analysis.fit.nonlinear import CurveSpec, best_linear, finite_levels, ranked

type FloatArray = npt.NDArray[np.float64]

GRID_QUANTILES = np.linspace(0.0, 1.0, 11)
GRID_WIDTHS = (0.01, 0.03, 0.06, 0.12, 0.25, 0.5)
"""Slopes tried, as shares of the X span."""


class Boltzmann(FitModel):
    name = "Boltzmann sigmoid"
    parameters = ("bottom", "top", "v50", "slope")
    keeps_sign = ("slope",)
    linear_parameters = ("bottom", "top")

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b, t, v50, s = parameter_columns(p)
        with np.errstate(all="ignore"):
            return np.asarray(b + (t - b) / (1.0 + np.exp((v50 - x) / s)), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray:
        b, t, v50, s = parameter_columns(p)
        with np.errstate(all="ignore"):
            z = (v50 - x) / s
            g = 1.0 / (1.0 + np.exp(z))
            w = (t - b) * g * (1.0 - g) / s
            return stack_columns([1.0 - g, g, -w, w * z])

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        return self.starts(x, y)[0]

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        levels = finite_levels(x)
        if len(levels) < 2:
            at = float(levels[0]) if len(levels) else 0.0
            return [np.array([0.0, 1.0, at, 1.0])]
        width = float(levels[-1] - levels[0])
        mids = np.unique(np.quantile(levels, GRID_QUANTILES))
        v50, s = (a.ravel() for a in np.meshgrid(mids, width * np.array(GRID_WIDTHS)))
        with np.errstate(all="ignore"):
            g = 1.0 / (1.0 + np.exp((v50[:, None] - x[None, :]) / s[:, None]))
        coef, rss = best_linear(np.stack([1.0 - g, g], axis=2), y)
        fallback = np.array([float(np.min(y)), float(np.max(y)), float(np.mean(levels)), width / 8])
        # A falling curve comes out with Top below Bottom: canonical() turns it round.
        return ranked(np.column_stack([coef, v50, s]), rss) or [fallback]

    def canonical(self, p: FloatArray, free: tuple[bool, ...]) -> FloatArray:
        if free[0] and free[1] and free[3] and p[1] < p[0]:
            return np.array([p[1], p[0], p[2], -p[3]])
        return p


BOLTZMANN = CurveSpec(
    key="boltzmann",
    model=Boltzmann(),
    labels={"bottom": "Bottom", "top": "Top", "v50": "V50", "slope": "Slope"},
)
