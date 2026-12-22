"""The nonlinear curve-fit engine, on lmfit (Levenberg-Marquardt, MINPACK).

A :class:`FitModel` defines a curve: its parameters, its value and (optionally) its
analytic Jacobian, data-driven initial values and, where a curve can be written in two
ways, a canonical form. :func:`fit_model` fits it to points by unweighted least squares
with fixed parameters and bounds, and reports each free parameter with its asymptotic
standard error and confidence interval.

Definitions (as in ``validation/r/scripts/dose_response.R``):

- df = n - number of free parameters; s² = RSS / df.
- Covariance: s² (JᵀJ)⁻¹, with J the Jacobian of the model in the free parameters at
  the minimum (analytic if the model has one, else central differences).
- CI: estimate -/+ t(0.975, df) SE (for 95%). R² = 1 - RSS / TSS; Sy.x = sqrt(RSS / df).
- Confidence band: fitted value -/+ t(0.975, df) sqrt(g C gᵀ), g the gradient of the
  model in the free parameters (the delta method).

After lmfit stops, a few Gauss-Newton steps (each halved until it lowers the RSS)
finish the minimisation, so the parameters match R to well within 1e-6. When the
curve goes almost exactly through the points, the RSS is too coarse to judge the last
steps, so these are judged by their length.

A fit is **ambiguous** when it converged but the data do not determine the parameters:
a parameter has no effect on the curve, JᵀJ is numerically singular, two parameters
are correlated with |r| > 0.9999, a parameter ended on one of its bounds, or the model
does not accept where it ended (:meth:`FitModel.rejected`). Its
numbers are kept (for diagnostics and the NIST tests) but are not reported as results.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.points import Points

type FloatArray = npt.NDArray[np.float64]

MAX_CORRELATION = 0.9999
"""Two parameters correlated beyond this make a fit ambiguous."""
NOT_CONVERGED_MESSAGE = (
    "The fit did not converge. Check the data, or fix a parameter to a known value."
)
BAD_RESIDUAL = 1e100
"""Residual used where the curve is not defined, so the minimiser steps back."""
CLOSE_FIT = 1e-3
"""Residuals smaller than this share of Y (as root sums of squares) make the RSS too coarse
to judge the last steps of a fit."""
MIN_RCOND = 1e-12
"""Smallest reciprocal condition number of the column-scaled JᵀJ."""


@dataclass(frozen=True)
class Ordered:
    """Two parameters whose order is part of the reported form of a curve (``low`` <=
    ``high``), when every parameter in ``needs`` is free (otherwise the curve is reported as
    fitted). A refit for a profile-likelihood interval keeps the order."""

    low: str
    high: str
    needs: tuple[str, ...]


def parameter_columns(p: FloatArray) -> tuple[Any, ...]:
    """Each parameter of ``p`` for use with X: numbers for one parameter vector, columns of
    shape (sets, 1) for many (``p`` of shape (sets, parameters))."""
    p = np.asarray(p, dtype=np.float64)
    return tuple(p) if p.ndim == 1 else tuple(p[:, i, None] for i in range(p.shape[1]))


def stack_columns(columns: Sequence[Any]) -> FloatArray:
    """A Jacobian from its columns, which broadcast to (points,) or (sets, points)."""
    shape = np.broadcast_shapes(*(np.shape(c) for c in columns))
    out = np.empty((*shape, len(columns)))
    for i, c in enumerate(columns):
        out[..., i] = c
    return out


@dataclass(frozen=True)
class SmoothForm:
    """The same curve with another parameter in the place of ``replaces``, which runs off to
    infinity where a rate passes through 0 while the curve itself changes smoothly."""

    model: FitModel
    replaces: str
    value: Callable[[FloatArray], tuple[float, FloatArray]]
    """The new parameter from all the old ones, and its derivatives."""


class FitModel(ABC):
    """A curve Y = f(X; p). Subclasses set :attr:`parameters` and implement :meth:`f`.

    :meth:`f` and :meth:`jacobian` also take many parameter vectors at once: ``p`` of shape
    (sets, parameters), with X one row for all or one per set, gives (sets, points) and
    (sets, points, parameters). The profile-likelihood intervals fit that way."""

    name: str = ""
    parameters: tuple[str, ...] = ()
    keeps_sign: tuple[str, ...] = ()
    """Parameters that mean nothing on the other side of 0 (a Kd, an SD): their
    profile-likelihood interval ends there."""
    log10_parameters: tuple[str, ...] = ()
    """Parameters that are the log10 of a concentration."""
    ordered: tuple[Ordered, ...] = ()
    linear_parameters: tuple[str, ...] = ()
    """Parameters the curve is linear in together, when the others are held (plateaus,
    amplitudes): the refits for a profile-likelihood interval solve for them exactly."""
    linear: bool = False
    """Linear in every parameter: the profile-likelihood interval is the symmetric one."""
    smooth: SmoothForm | None = None
    """The form in which the other parameters are profiled."""

    def identity(self) -> tuple[Any, ...]:
        """Plain data that tells this curve from every other one (a key for its intervals).
        A model whose curve depends on more than its class adds that here."""
        return (type(self).__module__, type(self).__qualname__)

    @abstractmethod
    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        """The curve at ``x`` for parameter values ``p`` (in :attr:`parameters` order)."""

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray | None:
        """d f / d p, shape (len(x), len(p)), or None to use central differences."""
        return None

    def guess(self, x: FloatArray, y: FloatArray) -> FloatArray:
        """Initial values from the data."""
        raise NotImplementedError(f"{type(self).__name__} has no automatic initial values")

    def starts(self, x: FloatArray, y: FloatArray) -> list[FloatArray]:
        """Initial values to try, best first (default: :meth:`guess` alone)."""
        return [np.asarray(self.guess(x, y), dtype=np.float64)]

    def canonical(self, p: FloatArray, free: tuple[bool, ...]) -> FloatArray:
        """The same curve in its reported form (default: ``p`` itself). ``free`` marks
        the parameters that are free and unbounded, which alone may change."""
        return p

    def rejected(self, p: FloatArray, free: tuple[bool, ...], x: FloatArray) -> str:
        """Why ``p``, where a fit to points at ``x`` ended, is not a form of the curve that
        is reported ("": it is). Such a fit is ambiguous. ``free`` as in :meth:`canonical`."""
        return ""


class FitStatus(StrEnum):
    OK = "ok"
    AMBIGUOUS = "ambiguous"
    NOT_CONVERGED = "not converged"
    TOO_FEW_POINTS = "too few points"


class Interval(StrEnum):
    """How the confidence intervals of the parameters are made."""

    SYMMETRIC = "symmetric"
    """Estimate -/+ t SE."""
    PROFILE = "profile"
    """Profile likelihood (:mod:`curvis.analysis.fit.profile`)."""
    PENDING = "pending"
    """Profile likelihood, not calculated yet: the limits are NaN."""


@dataclass(frozen=True)
class Constraints:
    """Fixed parameter values and (low, high) bounds, by parameter name."""

    fixed: Mapping[str, float] = field(default_factory=dict)
    bounds: Mapping[str, tuple[float, float]] = field(default_factory=dict)


NO_CONSTRAINTS = Constraints()


@dataclass(frozen=True)
class NonlinearFit:
    """A fitted model. ``values`` holds every parameter (fixed ones too); ``se`` and the
    CI are NaN for fixed parameters and when they cannot be computed."""

    model: FitModel
    status: FitStatus
    message: str
    """Why the fit is not OK (one plain sentence), or ""."""
    names: tuple[str, ...]
    free: tuple[bool, ...]
    values: FloatArray
    se: FloatArray
    ci_lower: FloatArray
    ci_upper: FloatArray
    n: int
    df: int
    rss: float
    r_squared: float
    sy_x: float
    confidence: float
    cov: FloatArray
    """Covariance of the free parameters (NaN when JᵀJ is singular)."""
    max_correlation: float = math.nan
    interval: Interval = Interval.SYMMETRIC
    combined: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    """Profile-likelihood intervals of linear combinations of parameters, by name."""

    @property
    def ok(self) -> bool:
        return self.status is FitStatus.OK

    @property
    def converged(self) -> bool:
        """The minimisation converged (the fit may still be ambiguous)."""
        return self.status in (FitStatus.OK, FitStatus.AMBIGUOUS)

    def value(self, name: str) -> float:
        return float(self.values[self.names.index(name)])

    def predict(self, at: npt.ArrayLike) -> FloatArray:
        x = np.asarray(at, dtype=np.float64)
        if not self.converged:
            return np.full(x.shape, np.nan)
        return self.model.f(x, self.values)

    def variance(self, at: npt.ArrayLike) -> FloatArray:
        """The variance of the fitted value at ``at`` (the delta method); NaN without df."""
        x = np.asarray(at, dtype=np.float64)
        if self.df <= 0 or not np.all(np.isfinite(self.cov)) or not self.converged:
            return np.full(x.shape, np.nan)
        g = _jacobian(self.model, x, self.values)[:, np.array(self.free)]
        return np.asarray(np.maximum(np.sum((g @ self.cov) * g, axis=1), 0.0), dtype=np.float64)

    def band(self, at: npt.ArrayLike) -> tuple[FloatArray, FloatArray, FloatArray]:
        """The fitted curve and the limits of its confidence band at ``at``."""
        x = np.asarray(at, dtype=np.float64)
        fit = self.predict(x)
        if self.df <= 0 or not np.all(np.isfinite(self.cov)) or not self.converged:
            nan = np.full(x.shape, np.nan)
            return fit, nan, nan.copy()
        se_fit = np.sqrt(self.variance(x))
        from scipy import stats  # lazy: the sketches use the models

        q = float(stats.t.ppf(0.5 + self.confidence / 2, self.df))
        return fit, fit - q * se_fit, fit + q * se_fit


def _jacobian(model: FitModel, x: FloatArray, p: FloatArray) -> FloatArray:
    jac = model.jacobian(x, p)
    if jac is not None:
        return np.asarray(jac, dtype=np.float64).reshape(len(x), len(p))
    # Central differences: error ~ h², h ~ eps^(1/3) relative to each parameter.
    out = np.empty((len(x), len(p)))
    for j in range(len(p)):
        h = 6e-6 * max(abs(p[j]), 1e-8)
        up, down = p.copy(), p.copy()
        up[j] += h
        down[j] -= h
        out[:, j] = (model.f(x, up) - model.f(x, down)) / (up[j] - down[j])
    return out


def _rss(
    model: FitModel, x: FloatArray, y: FloatArray, p: FloatArray, sw: FloatArray | None = None
) -> float:
    r = y - model.f(x, p)
    if sw is not None:
        r = sw * r
    value = float(np.dot(r, r))
    return value if math.isfinite(value) else math.inf


def _polish(
    model: FitModel,
    x: FloatArray,
    y: FloatArray,
    p: FloatArray,
    free: npt.NDArray[np.bool_],
    low: FloatArray,
    high: FloatArray,
    sw: FloatArray | None = None,
) -> FloatArray:
    """Gauss-Newton steps from ``p``, each halved until it lowers the RSS (and stays in
    bounds); stops when a step no longer lowers it. ``sw``: square roots of the weights."""
    rss = _rss(model, x, y, p, sw)
    for _ in range(50):
        jac = _jacobian(model, x, p)[:, free]
        r = y - model.f(x, p)
        if sw is not None:
            jac = sw[:, None] * jac
            r = sw * r
        try:
            step, *_ = np.linalg.lstsq(jac, r, rcond=None)
        except np.linalg.LinAlgError:
            break
        if not np.all(np.isfinite(step)):
            break
        if np.all(np.abs(step) <= 1e-12 * np.maximum(np.abs(p[free]), 1e-300)):
            break  # at the minimum to working precision
        for k in range(30):
            q = p.copy()
            q[free] = p[free] + step / 2.0**k
            if np.any(q < low) or np.any(q > high):
                continue
            rss_q = _rss(model, x, y, q, sw)
            if rss_q < rss:
                break
        else:
            break
        done = rss - rss_q <= 1e-15 * rss
        p, rss = q, rss_q
        if done:
            break
    # With weights from the curve (1/Y, 1/Y²) the weighted RSS changes in proportion to an
    # error in the parameters, not to its square, so weighted fits need the last steps too.
    if sw is not None or rss < CLOSE_FIT**2 * float(np.dot(y, y)):
        p = _finish(model, x, y, p, free, low, high, sw)
    return p


def _finish(
    model: FitModel,
    x: FloatArray,
    y: FloatArray,
    p: FloatArray,
    free: npt.NDArray[np.bool_],
    low: FloatArray,
    high: FloatArray,
    sw: FloatArray | None = None,
) -> FloatArray:
    """The last Gauss-Newton steps, judged by their own length instead of the RSS.

    Near the minimum the RSS changes with the square of the distance, so its rounding
    error hides steps that still matter: when the residuals are far smaller than Y (NIST's
    Lanczos3), up to 1e-6 of a parameter. The step itself is accurate there. A step is
    taken only when it is tiny and the next one, from where it ends, is shorter (length:
    the change of the fitted values)."""

    def step_at(p: FloatArray) -> tuple[FloatArray, float]:
        jac = _jacobian(model, x, p)[:, free]
        r = y - model.f(x, p)
        if sw is not None:
            jac = sw[:, None] * jac
            r = sw * r
        try:
            step, *_ = np.linalg.lstsq(jac, r, rcond=None)
        except np.linalg.LinAlgError:
            return np.full(jac.shape[1], np.nan), math.inf
        change = jac @ step
        length = float(np.dot(change, change))
        return step, length if math.isfinite(length) else math.inf

    rss = _rss(model, x, y, p, sw)
    step, length = step_at(p)
    for _ in range(10):
        if not length <= 1e-8 * rss or np.any(np.abs(step) > 1e-4 * np.abs(p[free])):
            break  # not a last step
        if np.all(np.abs(step) <= 1e-12 * np.abs(p[free])):
            break  # at the minimum to working precision
        q = p.copy()
        q[free] = p[free] + step
        if np.any(q < low) or np.any(q > high):
            break
        step_q, length_q = step_at(q)
        if not length_q < length:
            break
        p, step, length = q, step_q, length_q
    return p


def fit_model(
    model: FitModel,
    points: Points,
    constraints: Constraints | None = None,
    start: npt.ArrayLike | None = None,
    confidence: float = 0.95,
    max_nfev: int | None = None,
    labels: Mapping[str, str] | None = None,
    weights: npt.ArrayLike | None = None,
) -> NonlinearFit:
    """Fit ``model`` to ``points`` from ``start`` (default: the model's guess).

    ``max_nfev`` limits the model evaluations (default 1000 per free parameter + 1;
    a fit that reaches it has not converged). ``labels`` are the parameters' display
    names, used in :attr:`NonlinearFit.message` (default: the parameter names).

    ``weights`` (one per point, positive) make it weighted least squares: it minimises
    wRSS = sum w (y - f)², which is the unweighted problem in sqrt(w) y and sqrt(w) f.
    ``rss`` is then wRSS, the covariance s² (JᵀWJ)⁻¹ with s² = wRSS / df, and R² is
    1 - wRSS / sum w (y - weighted mean)²."""
    import lmfit

    constraints = constraints or NO_CONSTRAINTS
    x, y = points.x, points.y
    sw: FloatArray | None = None
    if weights is not None:
        w = np.asarray(weights, dtype=np.float64)
        if w.shape != y.shape or not np.all(np.isfinite(w) & (w > 0)):
            raise ValueError("weights must be positive and one per point")
        sw = np.sqrt(w)
    names = model.parameters
    shown = tuple((labels or {}).get(nm, nm) for nm in names)
    k_all = len(names)
    unknown = (set(constraints.fixed) | set(constraints.bounds)) - set(names)
    if unknown:
        raise ValueError(f"{model.name} has no parameters {sorted(unknown)}")
    free_t = tuple(name not in constraints.fixed for name in names)
    free = np.array(free_t)
    k = int(free.sum())
    n = len(x)
    low = np.array([constraints.bounds.get(nm, (-math.inf, math.inf))[0] for nm in names])
    high = np.array([constraints.bounds.get(nm, (-math.inf, math.inf))[1] for nm in names])
    for nm, value in constraints.fixed.items():
        i = names.index(nm)
        low[i] = high[i] = value

    def result(
        status: FitStatus, message: str, p: FloatArray, *, rss: float = math.nan
    ) -> NonlinearFit:
        nan = np.full(k_all, np.nan)
        return NonlinearFit(
            model, status, message, names, free_t, p, nan, nan.copy(), nan.copy(), n,
            n - k, rss, math.nan, math.nan, confidence, np.full((k, k), np.nan),
        )  # fmt: skip

    if n < max(k, 1):
        return result(
            FitStatus.TOO_FEW_POINTS,
            f"The fit needs at least {k} points; there are {n}.",
            np.full(k_all, np.nan),
        )

    p0 = np.asarray(model.guess(x, y) if start is None else start, dtype=np.float64).copy()
    for nm, value in constraints.fixed.items():
        p0[names.index(nm)] = value
    p0 = np.clip(p0, low, high)

    params = lmfit.Parameters()
    for i, nm in enumerate(names):
        if free[i]:
            params.add(nm, value=float(p0[i]), min=low[i], max=high[i])
        else:
            params.add(nm, value=float(p0[i]), vary=False)
    var_index = np.flatnonzero(free)

    def values_of(pars: lmfit.Parameters) -> FloatArray:
        return np.array([pars[nm].value for nm in names], dtype=np.float64)

    def residual(pars: lmfit.Parameters) -> FloatArray:
        r = model.f(x, values_of(pars)) - y
        if sw is not None:
            r = sw * r
        # A step into a region where the curve is not defined (NaN, overflow) must
        # look bad, not stop the fit: Levenberg-Marquardt then takes a shorter step.
        return np.where(np.isfinite(r), r, BAD_RESIDUAL)

    has_jac = model.jacobian(x[:1], p0) is not None

    def jac(pars: lmfit.Parameters) -> FloatArray:
        j = _jacobian(model, x, values_of(pars))[:, var_index]
        if sw is not None:
            j = sw[:, None] * j
        return np.where(np.isfinite(j), j, 0.0)

    kws: dict[str, object] = {"ftol": 1e-12, "xtol": 1e-12}
    if has_jac:
        kws["Dfun"] = jac
    with np.errstate(all="ignore"):
        try:
            out = lmfit.minimize(
                residual, params, method="leastsq", max_nfev=max_nfev or 1000 * (k + 1), **kws
            )
        except (ValueError, ArithmeticError, np.linalg.LinAlgError):
            return result(FitStatus.NOT_CONVERGED, NOT_CONVERGED_MESSAGE, p0)
        p = values_of(out.params)
        # MINPACK's info 6-8 mean the tolerances were too small to reach: it stopped at
        # the best point it could find, which the polish then checks.
        converged = out.ier in (1, 2, 3, 4, 6, 7, 8) and bool(np.all(np.isfinite(p)))
        if not converged:
            return result(
                FitStatus.NOT_CONVERGED,
                NOT_CONVERGED_MESSAGE,
                p,
            )
        p = _polish(model, x, y, p, free, low, high, sw)
        # Only parameters that are free and unbounded may change form: a bound or a fixed
        # value refers to the parameter as the user wrote it.
        unbounded = tuple(
            bool(free[i]) and nm not in constraints.bounds for i, nm in enumerate(names)
        )
        p = np.asarray(model.canonical(p, unbounded), dtype=np.float64)
        rss = _rss(model, x, y, p, sw)
        if not math.isfinite(rss):
            return result(FitStatus.NOT_CONVERGED, NOT_CONVERGED_MESSAGE, p)
        jac_free = _jacobian(model, x, p)[:, free]
        if sw is not None:
            jac_free = sw[:, None] * jac_free

    df = n - k
    if sw is None:
        tss = float(np.sum((y - np.mean(y)) ** 2))
    else:
        w = sw * sw
        tss = float(np.sum(w * (y - np.dot(w, y) / np.sum(w)) ** 2))
    r_squared = 1.0 - rss / tss if tss > 0 else math.nan
    se = np.full(k_all, np.nan)
    ci_low, ci_high = se.copy(), se.copy()
    cov = np.full((k, k), np.nan)
    status, message = FitStatus.OK, ""
    max_corr = math.nan

    norms = np.sqrt(np.sum(jac_free**2, axis=0))
    no_effect = _no_effect(norms, p[var_index], y if sw is None else sw * y)
    if k > 1 and tss == 0:
        status = FitStatus.AMBIGUOUS
        message = (
            "The fit is ambiguous: every Y value is the same, so the data cannot "
            "determine the shape of the curve."
        )
    elif k and (not np.all(np.isfinite(norms)) or np.any(no_effect)):
        flat = [shown[i] for i, z in zip(var_index, no_effect, strict=True) if z]
        status = FitStatus.AMBIGUOUS
        verb = "do" if len(flat) > 1 else "does"
        message = (
            f"The fit is ambiguous: {', '.join(flat) or 'a parameter'} {verb} not change the curve."
        )
    elif k:
        sv = np.linalg.svd(jac_free / norms, compute_uv=False)
        if sv.min() < math.sqrt(MIN_RCOND) * sv.max():
            status = FitStatus.AMBIGUOUS
            message = "The fit is ambiguous: the data cannot determine all the parameters."
        else:
            _u, s, vt = np.linalg.svd(jac_free / norms, full_matrices=False)
            c_scaled = (vt.T / s**2) @ vt  # (JsᵀJs)⁻¹
            d = np.sqrt(np.diag(c_scaled))
            corr = c_scaled / np.outer(d, d)
            max_corr = float(np.max(np.abs(corr - np.eye(k)))) if k > 1 else 0.0
            if max_corr > MAX_CORRELATION:
                # The upper triangle: rounding must not decide which one is named first.
                pair = np.unravel_index(np.argmax(np.abs(np.triu(corr, 1))), corr.shape)
                a, b = (shown[var_index[i]] for i in pair)
                status = FitStatus.AMBIGUOUS
                message = (
                    f"The fit is ambiguous: {a} and {b} depend on each other too strongly "
                    "for the data to determine them."
                )
            if df > 0:
                s2 = rss / df
                cov = c_scaled / np.outer(norms, norms) * s2
                se_free = np.sqrt(np.diag(cov))
                from scipy import stats  # lazy: the sketches use the models

                qt = float(stats.t.ppf(0.5 + confidence / 2, df))
                se[var_index] = se_free
                ci_low[var_index] = p[var_index] - qt * se_free
                ci_high[var_index] = p[var_index] + qt * se_free
    refused = model.rejected(p, unbounded, x)
    if status is FitStatus.OK and refused:
        status = FitStatus.AMBIGUOUS
        message = f"The fit is ambiguous: {refused}."
    if status is FitStatus.OK:
        y_size = math.sqrt(float(np.sum((y if sw is None else sw * y) ** 2)))
        at_bound = [
            shown[i]
            for i, norm in zip(var_index, norms, strict=True)
            if _on_limit(p[i], low[i], norm, y_size) or _on_limit(p[i], high[i], norm, y_size)
        ]
        if at_bound:
            status = FitStatus.AMBIGUOUS
            message = f"The fit is ambiguous: {', '.join(at_bound)} ended on its limit."
    sy_x = math.sqrt(rss / df) if df > 0 else math.nan
    return NonlinearFit(
        model, status, message, names, free_t, p, se, ci_low, ci_high, n, df, rss,
        r_squared, sy_x, confidence, cov, max_corr,
    )  # fmt: skip


NO_EFFECT = 1e-12
"""A parameter whose change by max(|value|, 1) moves the curve (RMS over the points) by
less than this times the RMS of Y does not change the curve beyond rounding."""


def _no_effect(norms: FloatArray, values: FloatArray, y: FloatArray) -> npt.NDArray[np.bool_]:
    """Free parameters that have no effect on the curve: their Jacobian column is 0, or
    so small that the curve depends on them only at rounding level (e.g. the LogEC50 of
    a phase whose span is ~1e-16)."""
    n = max(len(y), 1)
    y_scale = math.sqrt(float(np.dot(y, y)) / n)
    effect = norms * np.maximum(np.abs(values), 1.0) / math.sqrt(n)
    with np.errstate(invalid="ignore"):
        tiny = effect <= NO_EFFECT * y_scale if y_scale > 0 else np.zeros(len(norms), bool)
    return np.asarray((norms <= 1e-300) | tiny, dtype=np.bool_)


def _on_limit(value: float, limit: float, norm: float, y_size: float) -> bool:
    """On its bound, or so near that moving there changes the curve by less than 1e-9 of
    the size of Y (`norm`: of the parameter's Jacobian column). A fixed distance would
    take a Kd of 1.5e-10 M for the bound 0."""
    return math.isfinite(limit) and (value == limit or abs(value - limit) * norm <= 1e-9 * y_size)
