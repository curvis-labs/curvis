"""Weighting and fit diagnostics (step 9.4).

**Points.** :func:`table_points` takes the points of one series as :func:`~curvis.
analysis.fit.points.fit_points` does (every replicate value a point, column by column;
missing values and points outside the X range left out), or with ``means`` one point per
row (the mean of its values). Each point keeps the X of the column (the concentration
for a fit on log X), its row and the SD of its row: the sample SD of the row's values in
that series, or the row's value in an Error column.

**Weights** (:class:`Weighting`): none; 1/X and 1/X² (1/|X|, 1/X², X of the column);
1/SD²; 1/Y and 1/Y², which use the fitted curve (1/|Ycurve|, 1/Ycurve²). A point that
cannot be weighted (X = 0; no SD or SD = 0) is left out (:func:`weighable`).

**Fitting** (:func:`fit_weighted`): with fixed weights one weighted fit. With 1/Y or
1/Y², as GraphPad Prism: an unweighted fit, then rounds of weighted fits, each from the
last round's parameters with the weights of its curve held fixed, until no parameter
changes by more than :data:`SETTLED` of max(|value|, SE); at most :data:`MAX_ROUNDS`.
The result is a weighted least-squares fit whose weights are those of its own curve.

**Diagnostics**: residuals and weighted residuals sqrt(w) (y - Ycurve); the runs test
(:func:`runs_test`), the replicates test (:func:`replicates_test`) and the normality
tests of the weighted residuals.

Validated against ``validation/r/scripts/weighted_fit.R``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.normality import NormalityStats
from curvis.analysis.fit.engine import FitStatus
from curvis.analysis.fit.global_fit import GlobalFit
from curvis.analysis.fit.points import ALL_X, Points, XRange

type FloatArray = npt.NDArray[np.float64]
type IntArray = npt.NDArray[np.int64]

SETTLED = 1e-10
"""1/Y and 1/Y² weighting stops when no parameter changes by more than this times
max(|value|, SE) in a round."""
MAX_ROUNDS = 100
ON_CURVE = 1e-9
"""A mean residual within this of the RMS weighted residual (see :func:`runs_test`) is
on the curve."""
ALPHA = 0.05


class Weighting(StrEnum):
    NONE = "none"
    Y = "1/y"
    Y2 = "1/y2"
    X = "1/x"
    X2 = "1/x2"
    SD2 = "1/sd2"

    @property
    def label(self) -> str:
        return _LABELS[self]

    @property
    def from_curve(self) -> bool:
        return self in (Weighting.Y, Weighting.Y2)


_LABELS = {
    Weighting.NONE: "No weighting",
    Weighting.Y: "1/Y",
    Weighting.Y2: "1/Y² (relative)",
    Weighting.X: "1/X",
    Weighting.X2: "1/X²",
    Weighting.SD2: "1/SD²",
}


@dataclass(frozen=True)
class PointTable:
    """The points of one series and what weighting needs of each."""

    points: Points
    """On the model's X scale (log10 of the concentration for a fit on log X)."""
    x_column: FloatArray
    row: IntArray
    sd: FloatArray
    count: IntArray
    """The number of values in the point's row (in that series)."""

    @property
    def n(self) -> int:
        return self.points.n

    def subset(self, keep: npt.NDArray[np.bool_]) -> PointTable:
        return PointTable(
            Points(self.points.x[keep], self.points.y[keep]),
            self.x_column[keep],
            self.row[keep],
            self.sd[keep],
            self.count[keep],
        )


def table_points(
    x: npt.ArrayLike,
    columns: Sequence[npt.ArrayLike],
    x_range: XRange | None = None,
    *,
    error: npt.ArrayLike | None = None,
    means: bool = False,
    log_x: bool = False,
    x_is_log: bool = False,
    sd: bool = True,
    no_negative_x: bool = False,
) -> PointTable:
    """The points of one series (see the module docstring). ``log_x``: the model is
    written on log10 of X; unless ``x_is_log``, negative X values are left out and X is
    turned into its log. ``no_negative_x``: they are left out on a linear X too. Without
    ``sd`` (and without ``means``) the rows' SDs are not computed (NaN): only 1/SD²
    weighting needs them."""
    x_range = x_range or ALL_X
    xs = np.asarray(x, dtype=np.float64)
    nrows = len(xs)
    m = np.full((nrows, len(columns)), np.nan)
    for j, c in enumerate(columns):
        a = np.asarray(c, dtype=np.float64)
        if len(a) != nrows:
            raise ValueError("every Y column must have the length of the X column")
        m[:, j] = np.where(np.isfinite(a), a, np.nan)
    bad_x = ~np.isfinite(xs) | (xs < x_range.low) | (xs > x_range.high)
    if (log_x and not x_is_log) or no_negative_x:
        bad_x |= xs < 0
    m[bad_x, :] = np.nan
    have = np.isfinite(m)
    counts = have.sum(axis=1)
    if means or (sd and error is None):
        # Each row's sum correctly rounded (math.fsum), as R's rowSums (long double) gives it.
        sums = np.array([math.fsum(r[np.isfinite(r)]) for r in m]) if nrows else np.empty(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            row_mean = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)
            dev = np.where(have, m - row_mean[:, None], 0.0)
            row_sd = np.where(
                counts >= 2, np.sqrt(np.sum(dev**2, axis=1) / np.maximum(counts - 1, 1)), np.nan
            )
    else:
        row_mean = row_sd = np.full(nrows, np.nan)
    if error is not None:
        e = np.asarray(error, dtype=np.float64)
        if len(e) != nrows:
            raise ValueError("the Error column must have the length of the X column")
        row_sd = np.where(np.isfinite(e), e, np.nan)
    if means:
        rows = np.flatnonzero(counts > 0)
        y = row_mean[rows]
    else:
        cols, rws = np.nonzero(have.T)  # column by column, row by row
        rows = rws
        y = m[rws, cols]
    xc = xs[rows]
    if log_x and not x_is_log:
        with np.errstate(divide="ignore"):
            xm = np.log10(xc)
    else:
        xm = xc.copy()
    return PointTable(
        Points(xm, y), xc, rows.astype(np.int64), row_sd[rows], counts[rows].astype(np.int64)
    )


def fixed_weights(weighting: Weighting, table: PointTable) -> FloatArray:
    """The weights that do not depend on the fit (1 for 1/Y and 1/Y²); NaN where a point
    cannot be weighted."""
    with np.errstate(divide="ignore", invalid="ignore"):
        if weighting is Weighting.X:
            w = 1.0 / np.abs(table.x_column)
        elif weighting is Weighting.X2:
            w = 1.0 / table.x_column**2
        elif weighting is Weighting.SD2:
            w = 1.0 / table.sd**2
        else:
            w = np.ones(table.n)
    return np.where(np.isfinite(w) & (w > 0), w, np.nan)


def weighable(weighting: Weighting, table: PointTable) -> tuple[PointTable, int]:
    """The points that can be weighted, and how many were left out."""
    if weighting in (Weighting.NONE, Weighting.Y, Weighting.Y2):
        return table, 0  # their fixed weights are all 1
    keep = np.isfinite(fixed_weights(weighting, table))
    return table.subset(keep), int(table.n - keep.sum())


def curve_weights(weighting: Weighting, fitted: FloatArray) -> FloatArray:
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        return 1.0 / np.abs(fitted) if weighting is Weighting.Y else 1.0 / fitted**2


type WeightedFitter = Callable[[Sequence[FloatArray] | None, Sequence[FloatArray]], GlobalFit]
"""Fits with the given weights (None: unweighted). Without starts it uses its own
automatic starts; with starts (per-series parameters) only those."""

ZERO_CURVE_MESSAGE = (
    "The fit did not converge: the curve is 0 at a point, so it cannot be weighted by {}."
)
NOT_SETTLED_MESSAGE = "The weighted fit did not converge: the weights kept changing."


@dataclass(frozen=True)
class WeightedFit:
    fit: GlobalFit
    weights: tuple[FloatArray, ...]
    """The final weights of each series' points."""
    rounds: int = 0


def _failed(g: GlobalFit, message: str) -> GlobalFit:
    f = replace(g.fit, status=FitStatus.NOT_CONVERGED, message=message)
    views = tuple(replace(v, status=FitStatus.NOT_CONVERGED, message=message) for v in g.series)
    return replace(g, fit=f, series=views)


def fit_weighted(
    fitter: WeightedFitter, weighting: Weighting, tables: Sequence[PointTable]
) -> WeightedFit:
    """The weighted fit (see the module docstring); ``tables`` must hold only points that
    can be weighted (:func:`weighable`)."""
    if not weighting.from_curve:
        w = tuple(fixed_weights(weighting, t) for t in tables)
        weights = None if weighting is Weighting.NONE else w
        return WeightedFit(fitter(weights, ()), w)
    g = fitter(None, ())
    ones = tuple(np.ones(t.n) for t in tables)
    if not g.ok:
        return WeightedFit(g, ones)
    for rounds in range(1, MAX_ROUNDS + 1):
        w = tuple(
            curve_weights(weighting, v.predict(t.points.x))
            for v, t in zip(g.series, tables, strict=True)
        )
        if any(not np.all(np.isfinite(a)) for a in w):
            return WeightedFit(_failed(g, ZERO_CURVE_MESSAGE.format(weighting.label)), ones)
        start = g.model.expand(g.fit.values)
        h = fitter(w, (start,))
        if not h.ok:
            return WeightedFit(h, w, rounds)
        se = np.where(np.isfinite(h.fit.se), h.fit.se, 0.0)
        free = np.array(h.fit.free)
        a, b = g.fit.values[free], h.fit.values[free]
        scale = np.maximum(np.maximum(np.abs(b), se[free]), 1e-300)
        change = float(np.max(np.abs(a - b) / scale)) if len(a) else 0.0
        g = h
        if rounds > 1 and change <= SETTLED:
            return WeightedFit(g, w, rounds)
    return WeightedFit(_failed(g, NOT_SETTLED_MESSAGE), ones, MAX_ROUNDS)


# --- Diagnostics -----------------------------------------------------------------------


@dataclass(frozen=True)
class RunsTest:
    n_above: int
    n_below: int
    runs: float
    expected: float
    p_value: float

    @property
    def ran(self) -> bool:
        return not math.isnan(self.p_value)


def runs_p(runs: int, na: int, nb: int) -> float:
    """P(R <= runs) for ``na`` values above and ``nb`` below in random order (exact)."""
    from scipy.special import gammaln

    def lchoose(n: int, k: int) -> float:
        if k < 0 or k > n:
            return -math.inf
        return float(gammaln(n + 1) - gammaln(k + 1) - gammaln(n - k + 1))

    total = lchoose(na + nb, na)
    p = 0.0
    for r in range(2, runs + 1):
        if r % 2 == 0:
            k = r // 2
            p += 2.0 * math.exp(lchoose(na - 1, k - 1) + lchoose(nb - 1, k - 1) - total)
        else:
            k = (r - 1) // 2
            p += math.exp(lchoose(na - 1, k) + lchoose(nb - 1, k - 1) - total)
            p += math.exp(lchoose(na - 1, k - 1) + lchoose(nb - 1, k) - total)
    return min(p, 1.0)


def runs_test(x: FloatArray, residuals: FloatArray, weights: FloatArray) -> RunsTest:
    """Runs of the curve's residuals in increasing X, one value per X: the weighted mean
    residual there. A mean residual m at an X with mean weight w̄ is on the curve, and
    left out, when |m| sqrt(w̄) <= :data:`ON_CURVE` times the RMS weighted residual.
    P is one-tailed: the probability of as few runs or fewer."""
    nan = math.nan
    if len(residuals) == 0:
        return RunsTest(0, 0, nan, nan, nan)
    levels, inverse = np.unique(x, return_inverse=True)
    sw = np.bincount(inverse, weights=weights)
    swr = np.bincount(inverse, weights=weights * residuals)
    counts = np.bincount(inverse)
    mean_r = swr / sw
    mean_w = sw / counts
    rms = math.sqrt(float(np.mean(weights * residuals**2)))
    signs = np.sign(mean_r)
    signs[np.abs(mean_r) * np.sqrt(mean_w) <= ON_CURVE * rms] = 0
    signs = signs[signs != 0]
    na, nb = int(np.sum(signs > 0)), int(np.sum(signs < 0))
    del levels
    if na == 0 or nb == 0:
        return RunsTest(na, nb, nan, nan, nan)
    runs = 1 + int(np.sum(signs[1:] != signs[:-1]))
    expected = 2.0 * na * nb / (na + nb) + 1.0
    return RunsTest(na, nb, float(runs), expected, runs_p(runs, na, nb))


@dataclass(frozen=True)
class ReplicatesTest:
    sd_replicates: float
    df_replicates: int
    sd_lack_of_fit: float
    df_lack_of_fit: int
    f: float
    p_value: float

    @property
    def ran(self) -> bool:
        return not math.isnan(self.sd_replicates)


def replicates_test(
    tables: Sequence[PointTable],
    residuals: Sequence[FloatArray],
    weights: Sequence[FloatArray],
    fitted_values: int,
    wrss: float,
) -> ReplicatesTest:
    """Lack of fit: the scatter of the replicates about the (weighted) mean of their X
    group (series and X) against the scatter of those means about the curve."""
    nan = math.nan
    n = sum(t.n for t in tables)
    keys = [(s, float(v)) for s, t in enumerate(tables) for v in t.x_column]
    groups = len(set(keys))
    df_rep = n - groups
    df_lof = groups - fitted_values
    if n == 0 or df_rep <= 0 or df_lof <= 0:
        return ReplicatesTest(nan, df_rep, nan, df_lof, nan, nan)
    ss_rep = 0.0
    for t, w in zip(tables, weights, strict=True):
        _levels, inv = np.unique(t.x_column, return_inverse=True)
        mean = np.bincount(inv, weights=w * t.points.y) / np.bincount(inv, weights=w)
        ss_rep += float(np.sum(w * (t.points.y - mean[inv]) ** 2))
    del residuals
    ss_lof = max(wrss - ss_rep, 0.0)
    f = p = nan
    if ss_rep > 0:
        from scipy import stats

        f = (ss_lof / df_lof) / (ss_rep / df_rep)
        p = float(stats.f.sf(f, df_lof, df_rep))
    return ReplicatesTest(
        math.sqrt(ss_rep / df_rep), df_rep, math.sqrt(ss_lof / df_lof), df_lof, f, p
    )


@dataclass(frozen=True)
class Diagnostics:
    """The residuals of a fit and its diagnostic tests."""

    residuals: tuple[FloatArray, ...]
    weighted_residuals: tuple[FloatArray, ...]
    runs: tuple[RunsTest, ...]
    """Per series."""
    replicates: ReplicatesTest
    normality: NormalityStats


def fit_diagnostics(
    x: Sequence[FloatArray],
    y: Sequence[FloatArray],
    fitted: Sequence[FloatArray],
    weights: Sequence[FloatArray],
    fitted_values: int,
) -> Diagnostics:
    """Residuals and diagnostics of one fit: per series its points' X (of the column), Y,
    fitted value and weight; ``fitted_values`` is the number of values the fit estimated
    (every series together)."""
    from curvis.analysis.compare.normality import normality

    res = tuple(np.asarray(yy - f, dtype=np.float64) for yy, f in zip(y, fitted, strict=True))
    wres = tuple(np.sqrt(w) * r for w, r in zip(weights, res, strict=True))
    runs = tuple(runs_test(xx, r, w) for xx, r, w in zip(x, res, weights, strict=True))
    tables = [
        PointTable(Points(np.asarray(xx), np.asarray(yy)), np.asarray(xx),
                   np.arange(len(xx), dtype=np.int64), np.full(len(xx), np.nan),
                   np.ones(len(xx), dtype=np.int64))
        for xx, yy in zip(x, y, strict=True)
    ]  # fmt: skip
    wrss = float(sum(np.sum(w * r**2) for w, r in zip(weights, res, strict=True)))
    lof = replicates_test(tables, res, weights, fitted_values, wrss)
    values = np.concatenate(wres) if wres else np.empty(0)
    return Diagnostics(res, wres, runs, lof, normality(values))
