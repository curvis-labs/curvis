"""Shared parameters and comparing fits (step 9.3).

**Global fit.** One model is fitted to several series at once. Each free parameter is
either *shared* (one value for every series) or *separate* (one value per series); a
fixed parameter has its value in every series. The fitted vector theta holds the
shared parameters once and the separate ones once per series, in the model's parameter
order. The fit is one least-squares problem over every point of every series
(:class:`GlobalModel` wraps the model for :func:`~curvis.analysis.fit.engine.fit_model`,
so the global fit has the same engine, polish, ambiguity rules and statistics as a
single fit): n = all points, df = n - len(theta), one s² = RSS / df, the covariance
s² (JᵀJ)⁻¹ over theta. Each series then gets a view (:attr:`GlobalFit.series`): a
:class:`~curvis.analysis.fit.engine.NonlinearFit` with that series' parameters, their
SEs and CIs from the joint fit, the joint df and Sy.x, its own n and R² (its residuals
and the TSS about its own mean), and the block of the joint covariance of the entries
of theta it uses, so its confidence band and derived values come out as for a single
fit.

**Comparing.** A null fit nested in an alternative (it shares more parameters):

- F test: F = ((RSS0 - RSS1) / (df0 - df1)) / (RSS1 / df1), P from the F distribution
  on (df0 - df1, df1). When the two RSS agree to 1e-12 relative, F = 0 and P = 1. No
  test when a fit is not OK, df1 = 0 or RSS1 = 0. The alternative is preferred when
  P < 0.05.
- AICc = n ln(RSS / n) + 2K + 2K(K + 1) / (n - K - 1), K = len(theta) + 1 (as Prism);
  none when n - K - 1 <= 0 or RSS = 0. Difference = AICc0 - AICc1; the probability that
  the alternative is correct is 1 / (1 + exp(-difference / 2)).

Validated against ``validation/r/scripts/global_fit.R`` (minpack.lm, stats::anova,
stats::AIC, drc and lm).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import (
    Constraints,
    FitModel,
    FitStatus,
    NonlinearFit,
    fit_model,
)
from curvis.analysis.fit.points import Points

type FloatArray = npt.NDArray[np.float64]

ALPHA = 0.05
"""The F test prefers the more complex model when P < ALPHA."""
ROUNDING_RSS = 1e-24
"""With df = 0, an RSS below this times the sum of Y² is rounding error: the curves go
through every point, and the RSS is 0."""
SAME_RSS = 1e-12
"""Two RSS that agree to this (relative) give F = 0 and P = 1."""
MAX_NFEV = 1000
"""Model evaluations allowed to each start of a global fit, whatever its number of
values: with the analytic Jacobian a fit that converges takes far fewer, and one that
wanders (a start far from any minimum) stops in about a second and leaves the result to
the other starts, instead of the engine's default of 1000 per value."""


class CompareMethod(StrEnum):
    F_TEST = "f_test"
    AICC = "aicc"

    @property
    def label(self) -> str:
        return "Extra sum-of-squares F test" if self is CompareMethod.F_TEST else "AICc"


ALL_PARAMETERS = "all"
"""The comparison "does one curve fit all the series?"."""
ONE_CURVE_QUESTION = "Does one curve fit all the series?"
"""What a comparison with :data:`ALL_PARAMETERS` asks."""


def question(label: str) -> str:
    """What a comparison of the parameter shown as ``label`` asks."""
    return f"Is {label} different between the series?"


class GlobalModel(FitModel):
    """``model`` over the stacked points of every series, in the parameters theta."""

    def __init__(
        self,
        model: FitModel,
        sizes: Sequence[int],
        shared: Sequence[str],
        fixed: Mapping[str, float],
        series_labels: Sequence[str] = (),
    ) -> None:
        self.base = model
        self.name = model.name
        self.sizes = tuple(int(s) for s in sizes)
        self.count = len(self.sizes)
        names = model.parameters
        self.free = tuple(p for p in names if p not in fixed)
        self.shared = tuple(p for p in self.free if p in shared)
        self.fixed = dict(fixed)
        theta: list[str] = []
        index = np.zeros((self.count, len(names)), dtype=np.int64)
        for j, p in enumerate(names):
            if p in self.fixed:
                index[:, j] = -1
            elif p in self.shared:
                index[:, j] = len(theta)
                theta.append(p)
            else:
                for s in range(self.count):
                    index[s, j] = len(theta)
                    theta.append(f"{p}_{s + 1}")
        self.parameters = tuple(theta)
        self.index = index
        """index[s, j]: position in theta of parameter j of series s (-1: fixed)."""
        self.fixed_values = np.array([self.fixed.get(p, 0.0) for p in names])
        self.bounds_index = np.cumsum((0, *self.sizes))
        labels = list(series_labels) or [f"series {s + 1}" for s in range(self.count)]
        self.series_labels = tuple(labels)

    def theta_of(self, name: str, series: int) -> int:
        """Position in theta of parameter ``name`` of ``series`` (-1 when fixed)."""
        return int(self.index[series, self.base.parameters.index(name)])

    def expand(self, theta: FloatArray) -> FloatArray:
        """Every parameter of every series, shape (series, parameters); for ``theta`` of
        shape (sets, len(theta)), (sets, series, parameters)."""
        theta = np.asarray(theta, dtype=np.float64)
        p = np.empty((*theta.shape[:-1], self.count, len(self.fixed_values)))
        p[...] = self.fixed_values
        free = self.index >= 0
        p[..., free] = theta[..., self.index[free]]
        return p

    def theta_from(self, p: FloatArray) -> FloatArray:
        """theta from per-series parameters (a shared one: the mean of the series)."""
        p = np.asarray(p, dtype=np.float64)
        theta = np.zeros(len(self.parameters))
        counts = np.zeros(len(self.parameters))
        free = self.index >= 0
        np.add.at(theta, self.index[free], p[free])
        np.add.at(counts, self.index[free], 1.0)
        return theta / np.maximum(counts, 1.0)

    def _slices(self, x: FloatArray) -> list[slice]:
        if len(x) != self.bounds_index[-1]:
            # Only the engine's probe for an analytic Jacobian (one point) gets here.
            return [slice(0, len(x))] + [slice(0, 0)] * (self.count - 1)
        b = self.bounds_index
        return [slice(int(b[s]), int(b[s + 1])) for s in range(self.count)]

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        params = self.expand(p)
        out = np.empty((*params.shape[:-2], len(x)))
        for s, sl in enumerate(self._slices(x)):
            if sl.stop > sl.start:
                out[..., sl] = self.base.f(x[sl], params[..., s, :])
        return out

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray | None:
        params = self.expand(p)
        out = np.zeros((*params.shape[:-2], len(x), len(self.parameters)))
        for s, sl in enumerate(self._slices(x)):
            if sl.stop == sl.start:
                continue
            jac = self.base.jacobian(x[sl], params[..., s, :])
            if jac is None:
                return None
            for j in range(jac.shape[-1]):
                t = self.index[s, j]
                if t >= 0:
                    out[..., sl, t] = jac[..., j]
        return out

    def canonical(self, p: FloatArray, free: tuple[bool, ...]) -> FloatArray:
        """The model's canonical form, series by series, where it changes no shared
        parameter; otherwise the series keeps its fitted form."""
        params = self.expand(p)
        names = self.base.parameters
        base_free = self._base_free(free)
        changed = False
        for s in range(self.count):
            q = np.asarray(self.base.canonical(params[s], base_free), dtype=np.float64)
            if np.array_equal(q, params[s]):
                continue
            if any(q[names.index(nm)] != params[s, names.index(nm)] for nm in self.shared):
                continue
            params[s] = q
            changed = True
        return self.theta_from(params) if changed else p

    def rejected(self, p: FloatArray, free: tuple[bool, ...], x: FloatArray) -> str:
        """The first series' reason, if the model does not accept its parameters."""
        base_free = self._base_free(free)
        for params, label, sl in zip(
            self.expand(p), self.series_labels, self._slices(x), strict=True
        ):
            why = self.base.rejected(params, base_free, x[sl])
            if why:
                return f"{why} ({label})"
        return ""

    def _base_free(self, free: tuple[bool, ...]) -> tuple[bool, ...]:
        """``free`` (over theta) for the model's own parameters."""
        return tuple(bool(free[t]) if t >= 0 else False for t in self.index[0])


@dataclass(frozen=True)
class GlobalFit:
    """A global fit: the joint fit over theta and a view per series."""

    model: GlobalModel
    fit: NonlinearFit
    series: tuple[NonlinearFit, ...]

    @property
    def ok(self) -> bool:
        return self.fit.ok

    @property
    def shared(self) -> tuple[str, ...]:
        return self.model.shared


def fit_global(
    model: FitModel,
    points: Sequence[Points],
    shared: Sequence[str] = (),
    constraints: Constraints | None = None,
    starts: Sequence[FloatArray] = (),
    confidence: float = 0.95,
    max_nfev: int | None = None,
    labels: Mapping[str, str] | None = None,
    series_labels: Sequence[str] = (),
    weights: Sequence[npt.ArrayLike] | None = None,
) -> GlobalFit:
    """Fit ``model`` to every series of ``points`` at once, the parameters in ``shared``
    shared. ``starts`` are per-series parameters (shape (series, parameters), every
    parameter of the model), tried in order: the result is the OK fit with the lowest
    RSS, else the converged one with the lowest RSS, else the first. Bounds in
    ``constraints`` apply to every series. ``weights`` (one array per series, one weight
    per point) make it a weighted fit: RSS is then the weighted RSS and each series' R²
    the weighted R² (see :func:`~curvis.analysis.fit.engine.fit_model`)."""
    constraints = constraints or Constraints()
    gm = GlobalModel(model, [p.n for p in points], shared, constraints.fixed, series_labels)
    bounds: dict[str, tuple[float, float]] = {}
    for t, name in enumerate(gm.parameters):
        base = _base_name(gm, t)
        if base in constraints.bounds:
            bounds[name] = constraints.bounds[base]
    stacked = Points(
        np.concatenate([p.x for p in points]) if points else np.empty(0),
        np.concatenate([p.y for p in points]) if points else np.empty(0),
    )
    stacked_w = (
        np.concatenate([np.asarray(w, dtype=np.float64) for w in weights])
        if weights is not None and points
        else None
    )
    theta_labels = _theta_labels(gm, labels or {})
    best: NonlinearFit | None = None
    for start in starts or [np.full((gm.count, len(model.parameters)), 1.0)]:
        theta0 = gm.theta_from(np.asarray(start, dtype=np.float64))
        f = fit_model(
            gm,
            stacked,
            Constraints({}, bounds),
            theta0,
            confidence,
            max_nfev or MAX_NFEV,
            theta_labels,
            stacked_w,
        )
        if best is None or _better(f, best):
            best = f
        if f.status is FitStatus.TOO_FEW_POINTS:
            break
    assert best is not None
    y2 = float(stacked.y @ stacked.y) if stacked_w is None else float(stacked_w @ stacked.y**2)
    if best.converged and best.df == 0 and best.rss <= ROUNDING_RSS * y2:
        best = replace(best, rss=0.0)  # the curves go through every point
    return GlobalFit(gm, best, series_views(gm, best, points, weights))


def _base_name(gm: GlobalModel, t: int) -> str:
    _rows, cols = np.nonzero(gm.index == t)
    return gm.base.parameters[int(cols[0])]


def _theta_labels(gm: GlobalModel, labels: Mapping[str, str]) -> dict[str, str]:
    out = {}
    for t, name in enumerate(gm.parameters):
        base = _base_name(gm, t)
        shown = labels.get(base, base)
        if base in gm.shared:
            out[name] = shown
        else:
            series = int(np.nonzero(gm.index == t)[0][0])
            out[name] = f"{shown} ({gm.series_labels[series]})"
    return out


def _better(fit: NonlinearFit, than: NonlinearFit) -> bool:
    if fit.ok != than.ok:
        return fit.ok
    if fit.converged != than.converged:
        return fit.converged
    return fit.converged and fit.rss < than.rss


def series_views(
    gm: GlobalModel,
    f: NonlinearFit,
    points: Sequence[Points],
    weights: Sequence[npt.ArrayLike] | None = None,
) -> tuple[NonlinearFit, ...]:
    names = gm.base.parameters
    params = gm.expand(f.values)
    free_t = tuple(p not in gm.fixed for p in names)
    k = len(names)
    views = []
    for s, pts in enumerate(points):
        idx = gm.index[s]
        sel = idx >= 0
        se = np.full(k, np.nan)
        lo, hi = se.copy(), se.copy()
        se[sel] = f.se[idx[sel]]
        lo[sel] = f.ci_lower[idx[sel]]
        hi[sel] = f.ci_upper[idx[sel]]
        cov = f.cov[np.ix_(idx[sel], idx[sel])] if f.cov.size else np.full((0, 0), np.nan)
        rss = r2 = math.nan
        if f.converged and pts.n:
            r = pts.y - gm.base.f(pts.x, params[s])
            w = np.ones(pts.n) if weights is None else np.asarray(weights[s], dtype=np.float64)
            rss = float(np.dot(w * r, r))
            mean = float(np.dot(w, pts.y) / np.sum(w))
            tss = float(np.dot(w, (pts.y - mean) ** 2))
            r2 = 1.0 - rss / tss if tss > 0 else math.nan
        view = NonlinearFit(
            gm.base, f.status, f.message, names, free_t, params[s], se, lo, hi, pts.n,
            f.df, rss, r2, f.sy_x, f.confidence, cov, f.max_correlation, f.interval,
            {n.removesuffix(f"/{s}"): ci for n, ci in f.combined.items() if n.endswith(f"/{s}")},
        )  # fmt: skip
        views.append(view)
    return tuple(views)


def nested_shared(
    free: Sequence[str], shared: Sequence[str], compare: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The shared parameters of the (null, alternative) fits for ``compare`` (a free
    parameter, or :data:`ALL_PARAMETERS`), starting from the fit as set."""
    as_set = tuple(p for p in free if p in shared)
    if compare == ALL_PARAMETERS:
        return tuple(free), as_set
    if compare not in free:
        raise ValueError(f"{compare} is not a free parameter")
    null = tuple(p for p in free if p in shared or p == compare)
    alt = tuple(p for p in free if p in shared and p != compare)
    return null, alt


@dataclass(frozen=True)
class Comparison:
    """The F test and AICc of a null fit nested in an alternative one. Values are NaN
    where they cannot be computed; ``reason`` says why there is no test."""

    rss_null: float
    df_null: int
    rss_alt: float
    df_alt: int
    f: float
    dfn: int
    dfd: int
    p_value: float
    aicc_null: float
    aicc_alt: float
    reason: str = ""

    @property
    def has_f(self) -> bool:
        return not math.isnan(self.p_value)

    @property
    def has_aicc(self) -> bool:
        return not math.isnan(self.aicc_null) and not math.isnan(self.aicc_alt)

    @property
    def prefer_alt_f(self) -> bool | None:
        return self.p_value < ALPHA if self.has_f else None

    @property
    def aicc_difference(self) -> float:
        return self.aicc_null - self.aicc_alt if self.has_aicc else math.nan

    @property
    def probability_alt(self) -> float:
        if not self.has_aicc:
            return math.nan
        return float(1.0 / (1.0 + math.exp(min(-self.aicc_difference / 2.0, 700.0))))

    @property
    def prefer_alt_aicc(self) -> bool | None:
        return self.aicc_alt < self.aicc_null if self.has_aicc else None

    def prefer_alt(self, method: CompareMethod) -> bool | None:
        return self.prefer_alt_f if method is CompareMethod.F_TEST else self.prefer_alt_aicc


def aicc(n: int, rss: float, k: int) -> float:
    """AICc of a least-squares fit with ``k`` fitted values (K = k + 1)."""
    big_k = k + 1
    if n - big_k - 1 <= 0 or not rss > 0:
        return math.nan
    return n * math.log(rss / n) + 2 * big_k + 2 * big_k * (big_k + 1) / (n - big_k - 1)


def compare_fits(null: GlobalFit, alt: GlobalFit) -> Comparison:
    """Compare ``null`` with ``alt``, in which it is nested."""
    nan = math.nan
    f0, f1 = null.fit, alt.fit
    k0, k1 = len(null.model.parameters), len(alt.model.parameters)
    if not f0.ok or not f1.ok:
        which = "neither fit" if not (f0.ok or f1.ok) else "one of the fits"
        why = f"There is no comparison: {which} worked."
        return Comparison(nan, 0, nan, 0, nan, 0, 0, nan, nan, nan, why)
    dfn, dfd = f0.df - f1.df, f1.df
    a0, a1 = aicc(f0.n, f0.rss, k0), aicc(f1.n, f1.rss, k1)
    if dfd <= 0 or not f1.rss > 0:
        why = (
            "the model with more parameters has no degrees of freedom"
            if dfd <= 0
            else "the model with more parameters goes through every point"
        )
        why = f"There is no F test: {why}."
        return Comparison(f0.rss, f0.df, f1.rss, f1.df, nan, dfn, dfd, nan, a0, a1, why)
    if abs(f0.rss - f1.rss) <= SAME_RSS * f1.rss:
        fv, p = 0.0, 1.0
    else:
        from scipy import stats

        fv = ((f0.rss - f1.rss) / dfn) / (f1.rss / dfd)
        p = float(stats.f.sf(max(fv, 0.0), dfn, dfd))
    return Comparison(f0.rss, f0.df, f1.rss, f1.df, fv, dfn, dfd, p, a0, a1)


type Fitter = Callable[[Sequence[str], Sequence[FloatArray]], GlobalFit]
"""Fits the global model with the given shared parameters, trying the given per-series
starts after its own."""


def fit_and_compare(
    fitter: Fitter, free: Sequence[str], shared: Sequence[str], compare: str
) -> tuple[GlobalFit, GlobalFit, Comparison]:
    """The null and alternative fits for ``compare`` and their comparison. Each fit is
    also tried from the other's solution (the null's is a special case of the
    alternative, the alternative's averaged is a start for the null), so the nested
    fit is never worse than the simpler one because of a start."""
    s0, s1 = nested_shared(free, shared, compare)
    alt = fitter(s1, ())
    null = fitter(s0, (alt.model.expand(alt.fit.values),) if alt.fit.converged else ())
    if null.fit.converged and (
        not alt.fit.converged or null.fit.rss < alt.fit.rss * (1 - 1e-10) or not alt.ok
    ):
        again = fitter(s1, (null.model.expand(null.fit.values),))
        if _better(again.fit, alt.fit):
            alt = again
    return null, alt, compare_fits(null, alt)


def polynomial_model(degree: int) -> FitModel:
    """Y = b0 + b1 X + ... + bd X^d as a :class:`FitModel` (for global fits)."""
    return _Polynomial(degree)


class _Polynomial(FitModel):
    linear = True

    def __init__(self, degree: int) -> None:
        self.degree = degree
        self.name = "Linear regression" if degree == 1 else f"Polynomial of degree {degree}"
        self.parameters = tuple(f"b{j}" for j in range(degree + 1))

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        return np.asarray(np.polynomial.polynomial.polyval(x, p), dtype=np.float64)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray | None:
        return np.vander(x, self.degree + 1, increasing=True).astype(np.float64)


def automatic_starts(
    model: FitModel,
    points: Sequence[Points],
    single: Callable[[Points], FloatArray | None],
) -> list[FloatArray]:
    """Starts for a global fit of a built-in model: each series' own fit (``single``
    returns its parameters, or None when it does not converge), and the fit of all
    points together for every series. A series without its own fit takes the fit of all
    points."""
    pooled_points = Points(
        np.concatenate([p.x for p in points]), np.concatenate([p.y for p in points])
    )
    pooled = single(pooled_points) if pooled_points.n else None
    k = len(model.parameters)
    fallback = pooled if pooled is not None else np.ones(k)
    rows = []
    for p in points:
        own = single(p) if p.n else None
        rows.append(own if own is not None else fallback)
    starts = [np.array(rows, dtype=np.float64)]
    if pooled is not None:
        starts.append(np.tile(pooled, (len(points), 1)))
    return starts
