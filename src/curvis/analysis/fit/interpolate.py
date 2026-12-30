"""Interpolating unknowns from a fitted curve (step 9.5): the X of samples whose Y was
measured, for standard curves.

**Unknowns** (:func:`unknown_rows`): the rows of a series with a Y value and no X. Y is the
mean of the row's m values. They take no part in the fit.

**X** (:class:`Interpolator`): where the curve equals Y, on the model's X (log10 of the
concentration for a fit on log X), between the lowest and the highest standard fitted. One
width of that range is searched on each side as well, to say where an unknown outside it
lies; :class:`Status` has the outcomes. X is given for a single solution inside the range,
or, when extrapolating, for the nearest one of those on one side of it. On a linear axis
whose standards are all 0 or more there is no X below 0.

**Solutions** (:func:`crossings`): the window is divided into :data:`GRID` points; each cell
where the difference changes sign holds one, refined to rounding, and each grid point where
it is exactly 0 is one, counted once. Cells where the curve has no value are passed over.

**95% CI**: every X around it with

    |f(X) - Y| <= t(0.975, nu) sqrt(a + c),  a = s² n / (m w(X)),  c = var(f(X)),

s² the residual variance, w the weight of a point, c from the fit's covariance. n is 1 when
every replicate is fitted; for row means it is the harmonic mean of the readings per fitted
row. nu is the fit's df, except for 1/SD² with the SD of the unknown's own m readings: then
the Welch-Satterthwaite (a + c)² / (a² / (m - 1) + c² / df). A limit that is not reached
inside the window is NaN.

Validated against ``validation/r/scripts/interpolation.R``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import IntEnum
from functools import cached_property
from typing import Protocol

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.weighting import PointTable, Weighting

type FloatArray = npt.NDArray[np.float64]

GRID = 4001
"""Points of the search window."""
EDGE = 1e-9
"""A solution this close to an end of the range (as a share of its width) is inside it."""


class Status(IntEnum):
    OK = 0
    BELOW = 1
    ABOVE = 2
    NOT_REACHED = 3
    SEVERAL = 4
    NO_FIT = 5
    BOTH_SIDES = 6


class Curve(Protocol):
    """A fitted curve on the model's X (a nonlinear or a polynomial fit)."""

    @property
    def df(self) -> int: ...
    @property
    def sy_x(self) -> float: ...
    def predict(self, at: npt.ArrayLike) -> FloatArray: ...
    def variance(self, at: npt.ArrayLike) -> FloatArray: ...


@dataclass(frozen=True)
class Unknown:
    row: int
    y: float
    n: int
    sd: float
    sd_df: float
    """The degrees of freedom of ``sd``: n - 1, or infinite for an Error column's value."""


@dataclass(frozen=True)
class Interpolated:
    """The outcome for one unknown, X in the units of the X column."""

    unknown: Unknown
    status: Status
    x: float = math.nan
    lower: float = math.nan
    upper: float = math.nan
    solutions: tuple[float, ...] = ()
    """Every X in the range, when there are several (:attr:`Status.SEVERAL`)."""


def unknown_rows(
    x: npt.ArrayLike,
    columns: Sequence[npt.ArrayLike],
    error: npt.ArrayLike | None = None,
    not_unknown: Sequence[int] = (),
) -> list[Unknown]:
    """The unknowns of a series. ``not_unknown``: rows whose X is excluded, not empty."""
    xs = np.asarray(x, dtype=np.float64)
    if not columns:
        return []
    m = np.column_stack([np.asarray(c, dtype=np.float64) for c in columns])
    have = np.isfinite(m)
    wanted = np.isnan(xs) & have.any(axis=1)
    wanted[list(not_unknown)] = False
    errors = None if error is None else np.asarray(error, dtype=np.float64)
    out = []
    for i in np.flatnonzero(wanted):
        v = m[i, have[i]]
        n = len(v)
        if errors is not None:
            sd, sd_df = float(errors[i]), math.inf
        else:
            sd, sd_df = (float(np.std(v, ddof=1)) if n >= 2 else math.nan), n - 1.0
        out.append(Unknown(int(i), math.fsum(v) / n, n, sd, sd_df))
    return out


def _root(g: Callable[[FloatArray], FloatArray], a: float, b: float) -> float:
    from scipy.optimize import brentq

    return float(
        brentq(
            lambda v: float(g(np.array([v]))[0]), a, b, xtol=1e-300, rtol=4 * np.finfo(float).eps
        )
    )


def crossings(g: Callable[[FloatArray], FloatArray], at: FloatArray, v: FloatArray) -> list[float]:
    """Every solution of g = 0 on the grid ``at``, where g has the values ``v``, sorted."""
    with np.errstate(all="ignore"):
        zeros = [float(z) for z in at[v == 0]]
        changes = np.flatnonzero((np.sign(v[1:]) * np.sign(v[:-1])) < 0)
        roots = [_root(g, float(at[i]), float(at[i + 1])) for i in changes]
    return sorted(zeros + roots)


@dataclass(frozen=True)
class Interpolator:
    """Reads the X of unknowns from one series' curve. Without a ``curve`` (no fit) every
    unknown is :attr:`Status.NO_FIT`."""

    curve: Curve | None
    standards: PointTable
    """The points fitted."""
    log_model: bool = False
    """The model is written on log10 of the concentration."""
    x_is_log: bool = False
    weighting: Weighting = Weighting.NONE
    means: bool = False
    """Row means were fitted."""
    extrapolate: bool = False
    intervals: bool = True

    @cached_property
    def _range(self) -> tuple[float, float]:
        x = self.standards.points.x
        x = x[np.isfinite(x)]
        return (float(x.min()), float(x.max())) if len(x) else (math.nan, math.nan)

    @cached_property
    def _row_n(self) -> float:
        n = self.standards.count
        return float(len(n) / np.sum(1.0 / n)) if self.means and len(n) else 1.0

    @property
    def _not_negative(self) -> bool:
        return not self.log_model and self._range[0] >= 0

    @cached_property
    def _grid(self) -> FloatArray:
        low, high = self._range
        width = high - low
        return np.linspace(low - width, high + width, GRID)

    @cached_property
    def _fitted(self) -> FloatArray:
        return self._f(self._grid)

    @cached_property
    def _variance(self) -> FloatArray:
        return self._var(self._grid)

    def _f(self, x: FloatArray) -> FloatArray:
        assert self.curve is not None
        with np.errstate(all="ignore"):
            return self.curve.predict(x)

    def _var(self, x: FloatArray) -> FloatArray:
        assert self.curve is not None
        with np.errstate(all="ignore"):
            return self.curve.variance(x)

    def _to_column(self, x: float) -> float:
        return float(10.0**x) if self.log_model and not self.x_is_log else float(x)

    def __call__(self, unknown: Unknown) -> Interpolated:
        low, high = self._range
        if self.curve is None or math.isnan(low):
            return Interpolated(unknown, Status.NO_FIT)
        y = unknown.y
        found = crossings(lambda x: self._f(x) - y, self._grid, self._fitted - y)
        edge = EDGE * (high - low)
        inside = [x for x in found if low - edge <= x <= high + edge]
        if len(inside) > 1:
            several = tuple(self._to_column(x) for x in inside)
            return Interpolated(unknown, Status.SEVERAL, solutions=several)
        if inside:
            return self._with_interval(unknown, Status.OK, inside[0])
        below = [x for x in found if x < low]
        above = [x for x in found if x > high]
        if below and above:
            return Interpolated(unknown, Status.BOTH_SIDES)
        if not found:
            return Interpolated(unknown, Status.NOT_REACHED)
        status, x = (Status.BELOW, max(below)) if below else (Status.ABOVE, min(above))
        if not self.extrapolate or (self._not_negative and x < 0):
            return Interpolated(unknown, status)
        return self._with_interval(unknown, status, x)

    def _with_interval(self, u: Unknown, status: Status, x: float) -> Interpolated:
        assert self.curve is not None
        at = self._to_column(x)
        if not self.intervals or self.curve.df <= 0:
            return Interpolated(u, status, at)

        def g(xs: FloatArray) -> FloatArray:
            return self._margin(u, xs, self._f(xs), self._var(xs))

        if not float(g(np.array([x]))[0]) > 0:
            return Interpolated(u, status, at)  # no SD for 1/SD², or a weight of infinity
        grid = self._grid
        v = self._margin(u, grid, self._fitted, self._variance)
        stop = 0.0 if self._not_negative else -math.inf
        left = self._limit(g, x, grid[(grid < x) & (grid >= stop)][::-1], v, stop)
        right = self._limit(g, x, grid[grid > x], v, math.inf)
        lower = math.nan if left is None else self._to_column(left)
        upper = math.nan if right is None else self._to_column(right)
        if left is None and self._not_negative and grid[0] <= 0:
            lower = 0.0  # the interval reaches 0, and stops there
        return Interpolated(u, status, at, lower, upper)

    def _limit(
        self,
        g: Callable[[FloatArray], FloatArray],
        x: float,
        outwards: FloatArray,
        v: FloatArray,
        stop: float,
    ) -> float | None:
        """The first limit from ``x`` along ``outwards`` (grid points, nearest first; ``v``:
        the margin on the whole grid), up to ``stop``."""
        values = v[np.searchsorted(self._grid, outwards)]
        if math.isfinite(stop) and (len(outwards) == 0 or outwards[-1] != stop):
            outwards = np.append(outwards, stop)
            values = np.append(values, g(np.array([stop])))
        points = np.concatenate([[x], outwards])
        signs = np.concatenate([[1.0], np.sign(values)])
        zero = signs[1:] == 0
        change = signs[1:] * signs[:-1] < 0  # False where the curve has no value
        hits = np.flatnonzero(zero | change)
        if len(hits) == 0:
            return None
        i = int(hits[0])
        if zero[i]:
            return float(points[i + 1])
        a, b = sorted((float(points[i]), float(points[i + 1])))
        with np.errstate(all="ignore"):
            return _root(g, a, b)

    def _margin(
        self, u: Unknown, x: FloatArray, fitted: FloatArray, variance: FloatArray
    ) -> FloatArray:
        """t² (a + c) - (f(X) - Y)²: positive inside the interval, 0 at its limits."""
        from scipy.special import stdtrit

        assert self.curve is not None
        df = float(self.curve.df)
        with np.errstate(all="ignore"):
            a = self.curve.sy_x**2 * self._inverse_weight(u, x, fitted) * self._row_n / u.n
            nu: FloatArray | float = df
            if self.weighting is Weighting.SD2 and 0 < u.sd_df < math.inf:
                nu = (a + variance) ** 2 / (a**2 / u.sd_df + variance**2 / df)
            q = stdtrit(nu, 0.975)
            return np.asarray(q**2 * (a + variance) - (fitted - u.y) ** 2, dtype=np.float64)

    def _inverse_weight(self, u: Unknown, x: FloatArray, fitted: FloatArray) -> FloatArray | float:
        """1 / w at ``x`` (the model's X), NaN when the unknown cannot be weighted."""
        w = self.weighting
        if w is Weighting.Y:
            return np.abs(fitted)
        if w is Weighting.Y2:
            return fitted**2
        if w in (Weighting.X, Weighting.X2):
            column = 10.0**x if self.log_model and not self.x_is_log else x
            return np.abs(column) if w is Weighting.X else column**2
        if w is Weighting.SD2:
            return u.sd**2 if u.sd > 0 else math.nan
        return 1.0


@dataclass(frozen=True)
class InSample:
    """An interpolated X in the original sample: what the diluted sample in the well held,
    times its dilution factor. NaN without a usable factor."""

    x: float = math.nan
    lower: float = math.nan
    upper: float = math.nan
    solutions: tuple[float, ...] = ()


def usable_factor(factor: float) -> bool:
    return math.isfinite(factor) and factor > 0


def in_sample(r: Interpolated, factor: float, x_is_log: bool = False) -> InSample:
    """``r`` in the original sample, for a sample that was diluted ``factor`` times. With X
    typed as log10 of the concentration, log10 of the factor is added. The factor is taken
    as exact, so the limits are multiplied by it too.

    Validated against ``validation/r/scripts/plate.R``."""
    if not usable_factor(factor):
        return InSample(solutions=(math.nan,) * len(r.solutions))

    def scaled(x: float) -> float:
        return x + math.log10(factor) if x_is_log else x * factor

    solutions = tuple(scaled(x) for x in r.solutions)
    return InSample(scaled(r.x), scaled(r.lower), scaled(r.upper), solutions)
