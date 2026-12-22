"""Profile-likelihood confidence intervals of curve-fit parameters (step 9.6).

Definition (docs/models.md, "Profile-likelihood intervals"; ``validation/r/R/profile.R``):
W(v) is the lowest RSS left when one parameter is held at v and the others are fitted
again. The interval holds the values around the estimate with

    (W(v) - RSS) / (RSS / df) <= t(0.975, df)²,

each limit being the first crossing going outward. Parameters in
:attr:`~curvis.analysis.fit.engine.FitModel.keeps_sign` stay on their side of 0, the pairs in
``ordered`` keep their order, bounds hold, and a side that the data leave open has the limit
±inf (0 for a parameter that keeps its sign, on the way to 0).

Computation. One interval takes hundreds of small refits, so the refits of all limits of
all series are done together:

- each limit is a generator (:func:`_search`) that asks for refits and continues with
  their results: outward from the best fit until the threshold is passed, then Newton
  steps to the crossing, each refit started from the last ones. Just beyond the crossing
  the refit is tried from other places too (the best fit, and each other parameter moved
  up and down); if one has a lower RSS, the search goes on from there;
- :class:`_Refitter` runs the refits asked for in one round as one batch of
  Levenberg-Marquardt fits with the analytic Jacobian. Replicates at the same X count as
  one point with their total weight (the scatter about their mean is a constant).

With shared parameters the series are fitted together again. Given the shared parameters
the other series do not depend on a series' own parameter, so only the shared ones and
those of the same series are moved for the other starts.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import FitModel, Interval, NonlinearFit, SmoothForm
from curvis.analysis.fit.global_fit import GlobalFit, GlobalModel, series_views
from curvis.analysis.fit.points import Points
from curvis.analysis.memory import OutOfTime, current, key_of

type FloatArray = npt.NDArray[np.float64]
type BoolArray = npt.NDArray[np.bool_]
type IntArray = npt.NDArray[np.int64]

FACTOR = 1e6
"""A parameter that keeps its sign (or the log10 of a concentration) has no limit on a side
where W is still below the threshold at this factor from the estimate."""
STANDARD_ERRORS = 100.0
"""The same for the other parameters, in SEs."""
EXACT = 1e-8
"""With residuals below this share of Y, W is rounding: the interval is the symmetric one."""
LOG_REACH = 100.0
"""A refitted parameter that keeps its sign stays within exp(±this) of its estimate: the
curve no longer depends on it there."""
LOG_STEP = 5.0
"""… and moves by a factor exp(±this) at most in one step."""
STUCK = 1e10
"""Damping at which no step lowers the RSS any more: rounding decides."""
PLAIN_STEPS = 6
"""Refits that take more iterations than this also solve for their linear parameters at each
one, which follows a narrow valley much faster but costs an iteration more."""
NEWTON_STEPS = 12
"""After this many iterations the second derivatives of the curve count too. Without them a
refit that leaves large residuals creeps along a narrow valley."""
LOWER = 1 - 1e-7
"""Another start counts when its RSS is lower than this share of the first."""
NARROW = 1e-6
"""W jumps over the threshold when it is on either side of it this close together, relative
to the distance from the estimate."""
RESTARTS = 8
"""How often a search goes on from a lower RSS found just beyond a crossing. More are only
needed where the data say next to nothing about the parameter."""
ENUMERATED = 4
"""With more bounds and ordered pairs than this, a refit that breaks some of them is
repeated with just those held, instead of trying every combination."""
CHUNK = 2_000_000
"""Jacobian values evaluated at once (bounded memory on big data)."""

ROUGH = (1e-7, 50)
FULL = (1e-10, 100)
"""Relative change of the RSS that ends a refit, and its iterations at most."""
STALLED = (1e-3, 1e-6)
STALL_STEPS = 8
"""A rough and a full refit also end when this many iterations together lower the RSS by less
than this share: a parameter on its way to infinity, where the curve hardly changes."""


@dataclass(frozen=True)
class Combination:
    """A linear combination of parameters whose interval is wanted too (span, width …):
    ``coefficients`` by parameter name."""

    name: str
    coefficients: Mapping[str, float]


# --- the problem --------------------------------------------------------------------------


@dataclass
class _Problem:
    """One parameter vector theta (free parameters only) with its best fit. ``map``: theta
    of the model from this problem's (for a linear combination in the place of one
    parameter), or None."""

    row: int
    """Its series (0 for a global fit, which has every series)."""
    theta: FloatArray
    se: FloatArray
    rss: float
    constant: float
    """The part of every RSS that is scatter about the means of replicates."""
    size: float
    df: int
    t: float
    lower: FloatArray
    upper: FloatArray
    logged: BoolArray
    log10: BoolArray
    pairs: tuple[tuple[int, int], ...]
    map: FloatArray | None = None

    def __post_init__(self) -> None:
        self.sign = np.where(self.logged, np.sign(self.theta), 1.0)
        self.u = self.to_u(self.theta)
        slope = np.where(self.logged, np.abs(self.theta), 1.0)
        self.se_u = self.se / slope
        self.bounded = np.isfinite(self.lower) | np.isfinite(self.upper)
        self.any_bounded = bool(self.bounded.any())

    def to_u(self, theta: FloatArray) -> FloatArray:
        """The scale of the search: theta, or s·ln|theta| for a parameter that keeps its
        sign s, which rises with theta for either sign."""
        with np.errstate(divide="ignore"):
            return np.where(self.logged, self.sign * np.log(np.abs(theta)), theta)

    def value(self, u: float, j: int) -> float:
        return float(self.sign[j] * math.exp(self.sign[j] * u)) if self.logged[j] else float(u)


@dataclass
class _Request:
    problem: int
    u: FloatArray
    """Starts, shape (refits, parameters)."""
    moving: BoolArray
    ties: tuple[tuple[tuple[int, int], ...], ...] | None
    """For each refit the pairs (lead, follow) held equal, or None when there are none."""
    rough: bool


@dataclass
class _Solved:
    u: FloatArray
    rss: FloatArray
    gradient: FloatArray
    """dW/du of every coordinate at the solution (0 for the ones that were fitted)."""

    def lowest(self) -> tuple[FloatArray, float, FloatArray]:
        i = int(np.argmin(self.rss))
        return self.u[i], float(self.rss[i]), self.gradient[i]


class _Refitter:
    """Levenberg-Marquardt for many refits at once.

    ``index[s, j]`` is the position in theta of parameter j of series s (-1: fixed); a
    problem's series are the rows ``rows[row]`` of ``x``, ``y`` and ``sw`` (square roots
    of the weights, 0 where a series has fewer points)."""

    def __init__(
        self,
        model: FitModel,
        index: IntArray,
        fixed: FloatArray,
        rows: IntArray,
        x: FloatArray,
        y: FloatArray,
        sw: FloatArray,
        problems: Sequence[_Problem],
    ) -> None:
        self.model = model
        self.index = index
        self.free = index >= 0
        self.fixed = fixed
        self.rows = rows
        self.x, self.y, self.sw = x, y, sw
        self.problems = problems
        self.size = len(problems[0].theta)
        self.row = np.array([q.row for q in problems])
        self.logged = np.array([q.logged for q in problems])
        self.any_logged = bool(self.logged.any())
        self.sign = np.array([q.sign for q in problems])
        self.centre = np.array([q.u for q in problems])
        self.constant = np.array([q.constant for q in problems])
        self.mapped = any(q.map is not None for q in problems)
        eye = np.eye(self.size)
        self.maps = np.array([eye if q.map is None else q.map for q in problems])
        named = [model.parameters[int(np.nonzero(index == j)[1][0])] for j in range(self.size)]
        self.linear = np.array([n in model.linear_parameters for n in named], dtype=np.bool_)
        self.simple = len(index) == 1 and bool(np.array_equal(index[0], np.arange(self.size)))
        self.chunk = max(1, CHUNK // max(1, len(index) * x.shape[1] * index.shape[1]))

    def _parameters(self, q: IntArray, u: FloatArray) -> tuple[FloatArray, FloatArray | None]:
        """Every parameter of every series, shape (refits · series, parameters), and
        d theta / d u where it is not 1."""
        slope = None
        theta = u
        if self.any_logged:
            logged = self.logged[q]
            sign, centre = self.sign[q], self.centre[q]
            held = np.minimum(np.maximum(u, centre - LOG_REACH), centre + LOG_REACH)
            grown = np.exp(np.where(logged, sign * held, 0.0))
            theta = np.where(logged, sign * grown, u)
            slope = np.where(logged, grown, 1.0)
        if self.mapped:
            theta = np.einsum("bij,bj->bi", self.maps[q], theta)
        if self.simple:
            return theta, slope
        p = np.empty((len(u), *self.index.shape))
        p[...] = self.fixed
        p[:, self.free] = theta[:, self.index[self.free]]
        return p.reshape(-1, self.index.shape[1]), slope

    def _residuals(self, q: IntArray, u: FloatArray) -> tuple[FloatArray, FloatArray]:
        p, _ = self._parameters(q, u)
        rows = self.rows[self.row[q]].ravel()
        r = self.sw[rows] * (self.y[rows] - self.model.f(self.x[rows], p))
        rss = np.einsum("bn,bn->b", r, r).reshape(len(q), -1).sum(axis=1)
        return r, np.where(np.isfinite(rss), rss, np.inf)

    def _normal(self, q: IntArray, u: FloatArray, r: FloatArray) -> tuple[FloatArray, FloatArray]:
        """JᵀJ and Jᵀr in the coordinates u."""
        p, slope = self._parameters(q, u)
        rows = self.rows[self.row[q]].ravel()
        jac = self.model.jacobian(self.x[rows], p)
        assert jac is not None
        jac = jac * self.sw[rows][:, :, None]
        bad = ~np.isfinite(jac)
        if bad.any():
            jac[bad] = 0.0
        turned = jac.swapaxes(1, 2)
        a = turned @ jac
        g = (turned @ r[:, :, None])[:, :, 0]
        if not self.simple:
            series, k = self.index.shape
            blocks, parts = a.reshape(-1, series, k, k), g.reshape(-1, series, k)
            a = np.zeros((len(q), self.size, self.size))
            g = np.zeros((len(q), self.size))
            for s in range(series):
                own = np.flatnonzero(self.free[s])
                at = self.index[s, own]
                a[:, at[:, None], at] += blocks[:, s][:, own[:, None], own]
                g[:, at] += parts[:, s][:, own]
        if self.mapped:
            m = self.maps[q]
            a = m.swapaxes(1, 2) @ a @ m
            g = np.einsum("bij,bi->bj", m, g)
        if slope is not None:
            a = a * slope[:, :, None] * slope[:, None, :]
            g = g * slope
        return a, g

    def _curvature(
        self, q: IntArray, u: FloatArray, r: FloatArray, scale: FloatArray, free: BoolArray,
        follow: IntArray,
    ) -> FloatArray:  # fmt: skip
        """Half the second derivatives of the RSS in the coordinates u · scale, by central
        differences of its gradient."""
        count, k = u.shape
        h = np.where(free, 1e-5 * np.maximum(np.abs(u), 1e-3), 0.0)
        shift = np.einsum("bi,ij->bij", h, np.eye(k))  # [refit, moved coordinate, all]
        both = np.concatenate([u[:, None, :] + shift, u[:, None, :] - shift]).reshape(-1, k)
        many = np.tile(np.repeat(q, k), 2)
        if follow.size:
            again = np.tile(np.repeat(follow, k, axis=0), (2, 1))
            both = np.take_along_axis(both, again, axis=1)
        r_both, _ = self._residuals(many, both)
        a, g = self._normal(many, both, r_both)
        if follow.size:
            _, g = _fold(a, g, again)
        up, down = g.reshape(2, count, k, k)
        half = (down - up) / np.where(h > 0, 2 * h, 1.0)[:, :, None]
        half = (half + half.swapaxes(1, 2)) / 2
        scaled = half / (scale[:, :, None] * scale[:, None, :])
        return np.where(np.isfinite(scaled), scaled, 0.0)

    def _settled(
        self, q: IntArray, u: FloatArray, moving: BoolArray, follow: IntArray, plain: bool
    ) -> tuple[FloatArray, FloatArray, FloatArray]:
        """``u`` with the parameters the curve is linear in at their best for the others
        (where that lowers the RSS; not when ``plain``), with the residuals and the RSS."""
        r, rss = self._residuals(q, u)
        free = moving & self.linear
        if plain or not free.any():
            return u, r.reshape(len(q), -1), rss
        a, g = self._normal(q, u, r)
        if follow.size:
            a, g = _fold(a, g, follow)
        scale = np.sqrt(np.einsum("bii->bi", a))
        free &= scale > 0
        scale = np.where(free, scale, 1.0)
        both = free[:, :, None] & free[:, None, :]
        scaled = np.where(both, a / (scale[:, :, None] * scale[:, None, :]), 0.0)
        scaled = scaled + np.eye(self.size) * np.where(free, 1e-13, 1.0)[:, None, :]
        v = u + _solve(scaled, np.where(free, g, 0.0) / scale) / scale
        if follow.size:
            v = np.take_along_axis(v, follow, axis=1)
        r_v, rss_v = self._residuals(q, v)
        better = rss_v < rss
        r, r_v = r.reshape(len(q), -1), r_v.reshape(len(q), -1)
        return (
            np.where(better[:, None], v, u),
            np.where(better[:, None], r_v, r),
            np.where(better, rss_v, rss),
        )

    def solve(self, requests: Sequence[_Request]) -> list[_Solved]:
        counts = [len(r.u) for r in requests]
        q = np.repeat([r.problem for r in requests], counts)
        u = np.concatenate([r.u for r in requests])
        moving = np.concatenate([r.moving for r in requests])
        rough = np.repeat([r.rough for r in requests], counts)
        ties: list[tuple[int, int, int]] = []
        offset = 0
        for r, n in zip(requests, counts, strict=True):
            if r.ties is not None:
                ties += [(offset + i, *t) for i, own in enumerate(r.ties) for t in own]
            offset += n
        tied = np.array(ties, dtype=np.int64).reshape(-1, 3)
        found = _Solved(np.empty_like(u), np.empty(len(u)), np.empty_like(u))
        for start in range(0, len(u), self.chunk):
            part = slice(start, start + self.chunk)
            inside = (tied[:, 0] >= start) & (tied[:, 0] < start + self.chunk)
            own = tied[inside] - np.array([start, 0, 0])
            with np.errstate(all="ignore"):
                out = self._fit(q[part], u[part], moving[part], own, rough[part])
            found.u[part], found.rss[part], found.gradient[part] = out
        found.rss += self.constant[q]
        ends = np.cumsum(counts)
        return [
            _Solved(found.u[a:b], found.rss[a:b], found.gradient[a:b])
            for a, b in zip(ends - counts, ends, strict=True)
        ]

    def _fit(
        self, q: IntArray, u: FloatArray, moving: BoolArray, ties: IntArray, rough: BoolArray
    ) -> tuple[FloatArray, FloatArray, FloatArray]:
        count, k = u.shape
        u = u.copy()
        # The one that follows is not fitted: it has the value of its lead.
        moving = moving.copy()
        moving[ties[:, 0], ties[:, 2]] = False
        follow = np.zeros((count, 0), dtype=np.int64)
        if len(ties):  # follow[i, j]: the coordinate whose value coordinate j takes
            follow = np.tile(np.arange(k), (count, 1))
            for i, lead, second in ties:
                follow[i, second] = lead
            for _ in range(2):  # chains: a pair may lead another
                follow = np.take_along_axis(follow, follow, axis=1)
            u = np.take_along_axis(u, follow, axis=1)
        tolerance = np.where(rough, ROUGH[0], FULL[0])
        most = np.where(rough, ROUGH[1], FULL[1])
        r, rss = self._residuals(q, u)
        r = r.reshape(count, -1)
        a = np.zeros((count, k, k))
        g = np.zeros((count, k))
        damping = np.full(count, 1e-4)
        fresh = np.isfinite(rss)
        active = np.flatnonzero(fresh)
        eye = np.eye(k)
        stalled = np.where(rough, STALLED[0], STALLED[1])
        before = rss.copy()
        for iteration in range(FULL[1] + 1):
            if iteration >= NEWTON_STEPS and iteration % STALL_STEPS == 0:
                active = active[before[active] - rss[active] > stalled[active] * rss[active]]
            if iteration % STALL_STEPS == 0:
                before = rss.copy()
            new = active[fresh[active]]
            if len(new):
                a_new, g_new = self._normal(q[new], u[new], r[new].reshape(-1, self.x.shape[1]))
                if len(ties):
                    a_new, g_new = _fold(a_new, g_new, follow[new])
                a[new], g[new] = a_new, g_new
                fresh[new] = False
            active = active[moving[active].any(axis=1) & (iteration < most[active])]
            if len(active) == 0:
                break
            free = moving[active]
            ga = np.where(free, g[active], 0.0)
            scale = np.sqrt(np.einsum("bii->bi", a[active]))
            scale = np.where(free & (scale > 0), scale, 1.0)
            both = free[:, :, None] & free[:, None, :]
            scaled = np.where(both, a[active] / (scale[:, :, None] * scale[:, None, :]), 0.0)
            held = ~free | (np.einsum("bii->bi", scaled) == 0)
            if self.any_logged:
                # One that ran off towards 0 or infinity: the curve no longer depends on it,
                # and its step would only hide those of the others.
                spent = self.logged[q[active]] & (
                    (scale * LOG_REACH) ** 2 < tolerance[active, None] * rss[active, None]
                )
                if (spent & ~held).any():
                    held |= spent
                    scaled = np.where(held[:, :, None] | held[:, None, :], 0.0, scaled)
                    ga = np.where(held, 0.0, ga)
            lam = damping[active]
            # The linear ones follow the others exactly: only the others are damped.
            damped = np.where(self.linear, 1e-13, lam[:, None])
            scaled = scaled + eye * (np.where(held, 1.0, 0.0) + damped)[:, None, :]
            right = ga / scale
            if iteration < NEWTON_STEPS:
                step = _solve(scaled, right)
                predicted = np.einsum("bi,bi->b", step, right + damped * step)
            else:
                move_free = ~held
                half = self._curvature(
                    q[active], u[active], r[active], scale, move_free, follow[active]
                )
                # Those that are held get a curvature of their own (1e3), so that no direction
                # mixes them with the others.
                half = np.where(move_free[:, :, None] & move_free[:, None, :], half, 0.0)
                half = half + eye * np.where(move_free, 0.0, 1e3)[:, None, :]
                values, vectors = np.linalg.eigh(half)
                along = np.einsum("bij,bi->bj", vectors, right)
                # Downhill also where the RSS curves down.
                size = np.maximum(np.abs(values), 1e-12) + lam[:, None]
                step = np.where(held, 0.0, np.einsum("bij,bj->bi", vectors, along / size))
                predicted = np.sum((along / size) * (2 * along - values * along / size), axis=1)
            enough = tolerance[active] * rss[active]
            done = ~(predicted > enough)
            if done.any() and iteration < NEWTON_STEPS:
                # Short steps can also mean strong damping, in a narrow valley: it is at the
                # minimum only when the undamped step would not lower the RSS either.
                at = np.flatnonzero(done & (lam > 1e-9))
                if len(at):
                    whole = scaled[at] - eye * np.where(self.linear, 0.0, lam[at, None])[:, None, :]
                    whole += eye * 1e-12
                    left = np.einsum("bi,bi->b", _solve(whole, right[at]), right[at])
                    again = at[(left > 10 * enough[at]) & (lam[at] < STUCK)]
                    done[again] = False
            go = ~done
            rows = active[go]
            if len(rows):
                move = (step / scale)[go]
                if self.any_logged:
                    logged = self.logged[q[rows]]
                    move = np.where(logged, np.clip(move, -LOG_STEP, LOG_STEP), move)
                u_new = u[rows] + move
                if len(ties):
                    u_new = np.take_along_axis(u_new, follow[rows], axis=1)
                u_new, r_new, rss_new = self._settled(
                    q[rows],
                    u_new,
                    moving[rows],
                    follow[rows],
                    not PLAIN_STEPS <= iteration < NEWTON_STEPS,
                )
                gain = rss[rows] - rss_new
                better = gain > 0
                won = rows[better]
                u[won], rss[won] = u_new[better], rss_new[better]
                r[won] = r_new[better]
                fresh[won] = True
                ratio = gain / predicted[go]
                lam_new = np.where(ratio > 0.75, 0.1, np.where(ratio < 0.25, 6.0, 1.0)) * lam[go]
                lam_new = np.where(better, lam_new, lam[go] * 10.0)
                damping[rows] = np.maximum(lam_new, 1e-12)
                done[go] = lam_new > STUCK
            active = active[~done]
        return u, rss, -2.0 * g


def _fold(a: FloatArray, g: FloatArray, follow: IntArray) -> tuple[FloatArray, FloatArray]:
    """The normal equations with each coordinate's part added to the one it follows."""
    k = g.shape[1]
    take = (follow[:, :, None] == np.arange(k)).astype(np.float64)  # du_j / du_lead
    return take.swapaxes(1, 2) @ a @ take, np.einsum("bij,bi->bj", take, g)


def _solve(a: FloatArray, b: FloatArray) -> FloatArray:
    try:
        return np.asarray(np.linalg.solve(a, b[:, :, None])[:, :, 0], dtype=np.float64)
    except np.linalg.LinAlgError:  # exactly singular: a little more damping
        a = a + 1e-10 * np.eye(a.shape[1])
        return np.asarray((np.linalg.pinv(a) @ b[:, :, None])[:, :, 0], dtype=np.float64)


# --- one limit ----------------------------------------------------------------------------


type _Steps[T] = Generator[_Request, _Solved, T]


@dataclass(frozen=True)
class _At:
    """W at one value of the parameter: the refit, its signed distance to the threshold (in
    units of t) and how fast that changes with u."""

    u: FloatArray
    rss: float
    excess: float
    slope: float


def _allowed(q: _Problem, u: FloatArray) -> BoolArray:
    ok = np.ones(len(u), dtype=np.bool_)
    if q.any_bounded:
        ok = np.all((u >= q.lower) & (u <= q.upper), axis=1)
    for low, high in q.pairs:
        ok &= u[:, low] <= u[:, high]
    return np.asarray(ok, dtype=np.bool_)


def _refits(n: int, q: _Problem, u: FloatArray, moving: BoolArray, rough: bool) -> _Steps[_Solved]:
    """The refits from ``u`` within the bounds and the order of the pairs: first as if there
    were none, then, for a refit that breaks them, with bounded parameters on their bounds
    and pairs equal; the lowest RSS that respects them all."""
    found = yield _Request(n, u, moving, None, rough)
    if not q.pairs and not q.any_bounded:
        return found
    good = _allowed(q, found.u) & np.isfinite(found.rss)
    if good.all():
        return found
    broken = np.flatnonzero(~good)
    bounds = [int(b) for b in np.flatnonzero(q.bounded)]
    if len(bounds) + len(q.pairs) <= ENUMERATED:
        yield from _every_way(n, q, u, moving, rough, found, broken, bounds)
    else:
        for i in broken:
            own = [b for b in bounds if moving[i, b]]
            best = yield from _in_turn(n, q, u[i], moving[i], rough, found.u[i], own)
            found.u[i], found.rss[i], found.gradient[i] = best
    return found


def _every_way(
    n: int, q: _Problem, u: FloatArray, moving: BoolArray, rough: bool, found: _Solved,
    broken: IntArray, bounds: Sequence[int],
) -> _Steps[None]:  # fmt: skip
    """The ``broken`` refits again with every combination of bounds and pairs held, the best
    of each put into ``found``."""
    sides = [range(3)] * len(bounds) + [range(2)] * len(q.pairs)
    states = [s for s in itertools.product(*sides) if any(s)]
    ready = []
    for i in broken:
        found.u[i], found.rss[i], found.gradient[i] = u[i], math.inf, 0.0
        for state in states:
            if any(side and not moving[i, b] for b, side in zip(bounds, state, strict=False)):
                continue
            held = _held(q, u[i], moving[i], bounds, state)
            if held is not None:
                ready.append((int(i), *held))
    if not ready:
        return
    got = yield _Request(
        n, np.array([r[1] for r in ready]), np.array([r[2] for r in ready]),
        tuple(r[3] for r in ready), rough,
    )  # fmt: skip
    rss = np.where(_allowed(q, got.u), got.rss, np.inf)
    for m, r in enumerate(ready):
        i = r[0]
        if rss[m] < found.rss[i]:
            found.u[i], found.rss[i], found.gradient[i] = got.u[m], rss[m], got.gradient[m]


def _in_turn(
    n: int, q: _Problem, start: FloatArray, moving: BoolArray, rough: bool, free: FloatArray,
    bounded: Sequence[int],
) -> _Steps[tuple[FloatArray, float, FloatArray]]:  # fmt: skip
    """One broken refit again with the bounds and pairs held that it breaks, until it breaks
    no more."""
    state = [0] * (len(bounded) + len(q.pairs))
    u = free
    for _ in range(len(state)):
        before = list(state)
        for i, b in enumerate(bounded):
            if u[b] < q.lower[b]:
                state[i] = 1
            elif u[b] > q.upper[b]:
                state[i] = 2
        for i, (low, high) in enumerate(q.pairs):
            if u[low] > u[high]:
                state[len(bounded) + i] = 1
        held = _held(q, start, moving, bounded, state)
        if state == before or held is None:
            break
        got = yield _Request(n, held[0][None], held[1][None], (held[2],), rough)
        u = got.u[0]
        if _allowed(q, got.u)[0]:
            return u, float(got.rss[0]), got.gradient[0]
    return start, math.inf, np.zeros_like(start)


def _held(
    q: _Problem, start: FloatArray, moving: BoolArray, bounded: Sequence[int], state: Sequence[int]
) -> tuple[FloatArray, BoolArray, tuple[tuple[int, int], ...]] | None:
    """A refit with some bounded parameters on a bound (1 lower, 2 upper) and some pairs equal
    (1); None when a bound is infinite or two that are held differ."""
    u, moves = start.copy(), moving.copy()
    for b, side in zip(bounded, state, strict=False):
        if side:
            u[b] = q.lower[b] if side == 1 else q.upper[b]
            moves[b] = False
    if not np.all(np.isfinite(u)):
        return None
    ties = []
    for (low, high), equal in zip(q.pairs, state[len(bounded) :], strict=True):
        if equal:
            # The one that is fitted follows the one that is held, if one is.
            lead, follow = (low, high) if moves[high] else (high, low)
            if not moves[follow] and u[low] != u[high]:
                return None
            u[follow] = u[lead]
            ties.append((lead, follow))
    return u, moves, tuple(ties)


def _search(n: int, q: _Problem, j: int, side: int, movable: IntArray) -> _Steps[float]:
    """The limit of coordinate ``j`` of problem ``q`` (number ``n``) on ``side`` (-1 lower, 1
    upper). ``movable``: the other parameters that are moved for the other starts."""
    k = len(q.u)
    t = q.t
    others = np.ones(k, dtype=np.bool_)
    others[j] = False
    log_like = bool(q.logged[j] or q.log10[j])
    se = float(q.se_u[j])

    def at(u: FloatArray, rss: float, gradient: FloatArray) -> _At:
        root = math.sqrt(max(rss / q.rss - 1.0, 0.0) * q.df) if math.isfinite(rss) else math.inf
        slope = side * float(gradient[j]) * q.df / (2.0 * q.rss * root) if root > 0 else 0.0
        return _At(u, rss, root - t, slope if math.isfinite(slope) else 0.0)

    def follow(v: float, *starts: _At) -> _Steps[_At]:
        """W(v) from the solutions ``starts``."""
        u = np.array([s.u for s in starts])
        u[:, j] = v
        found = yield from _refits(n, q, u, np.broadcast_to(others, u.shape), False)
        return at(*found.lowest())

    starts = _moved(q, movable)

    def everywhere(v: float, *near: _At) -> _Steps[_At]:
        """W(v) from ``near`` and from every other start."""
        best = yield from follow(v, *near)
        rows = [np.array([q.u]), *([starts[1]] if len(starts[0]) else [])]
        u = np.concatenate(rows)
        u[:, j] = v
        if len(starts[0]):
            # The rest follow the parameter that was moved before it is let go: the others at
            # the best fit would pull it straight back.
            moving = np.tile(others, (len(starts[0]), 1))
            moving[np.arange(len(starts[0])), starts[0]] = False
            settled = yield from _refits(n, q, u[1:], moving, True)
            good = np.isfinite(settled.rss)
            u[1:][good] = settled.u[good]
        found = yield from _refits(n, q, u, np.broadcast_to(others, u.shape), True)
        other = at(*found.lowest())
        if other.rss < best.rss * LOWER:
            better = yield from follow(v, other)
            # Followed to the end it can break the order of a pair; W is no higher than this.
            return better if better.rss < other.rss else other
        return best

    if q.logged[j]:
        reach = math.log(FACTOR)
    elif q.log10[j]:
        reach = math.log10(FACTOR)
    else:
        reach = STANDARD_ERRORS * se
    end = float(q.u[j]) + side * reach
    bound = float(q.lower[j] if side < 0 else q.upper[j])
    if math.isfinite(bound):
        end = bound
    # W is known to about eps |Y| |r|, relative to the RSS.
    fuzz = 1e-5 * t + 1e-15 * q.size / math.sqrt(q.rss) * q.df
    inside = _At(q.u, q.rss, -t, 0.0)
    step = min(t * se, 2.0 if log_like else math.inf) / 2
    smallest = step * 1e-3
    for again in range(RESTARTS + 1):
        halved = 0
        while True:  # outward until the threshold is passed
            v = float(inside.u[j]) + side * step
            if side * (v - end) >= 0:
                v = end
            new = yield from follow(v, inside)
            if new.excess - inside.excess > 0.6 * t and step > smallest:
                halved += 1
                if halved % 3 == 0:  # it may have lost the lowest RSS on the way
                    new = yield from everywhere(v, inside)
                if new.excess - inside.excess > 0.6 * t:
                    step /= 2
                    continue
            if new.excess >= 0:
                break
            inside = new
            if v == end:
                if math.isfinite(bound):
                    return bound
                if q.logged[j] and side != q.sign[j]:
                    return 0.0
                return side * math.inf
            step *= 2
            if new.slope > 0:  # a little past the threshold, or half of t
                step = min(step, min(0.5 * t, -1.05 * new.excess + 0.01 * t) / new.slope)
            step = max(min(step, 3.0) if log_like else step, smallest)
        # A jump is found to within this.
        narrow = NARROW * max(abs(float(new.u[j]) - float(q.u[j])), 1e-4 * se)
        found = yield from _crossing(follow, inside, new, j, 0.1 * fuzz, narrow)
        jump = abs(found.excess) > fuzz
        root = float(found.u[j])
        past = root + side * 1e-3 * abs(root - float(q.u[j]))
        if side * (past - end) < 0:
            near = yield from follow(past, found, new)
            beyond = yield from everywhere(past, found, new)
            if beyond.excess < 0 and again < RESTARTS:
                inside, step = beyond, max(abs(root - float(q.u[j])) / 8, smallest)
                continue
            lower = beyond.rss < near.rss * LOWER
        else:
            lower = True
        if lower or jump:
            here = yield from everywhere(root, found)
            if here.excess < -fuzz:
                # A lower RSS from another start: the crossing on that solution.
                found = yield from _crossing(everywhere, here, new, j, 0.1 * fuzz, narrow)
                root = float(found.u[j])
        return q.value(root, j)
    raise AssertionError("unreachable")


def _crossing(
    w: Callable[..., _Steps[_At]], inside: _At, outside: _At, j: int, close: float, narrow: float
) -> _Steps[_At]:
    """Where W reaches the threshold between ``inside`` (below it) and ``outside``: Newton
    steps, with bisection when they leave the bracket or do not shrink it."""
    a, b = inside, outside
    if abs(b.excess) <= close:
        return b
    last = math.inf
    for i in range(200):
        ua, ub = float(a.u[j]), float(b.u[j])
        width = abs(ub - ua)
        if width <= narrow:
            break
        side = 1.0 if ub > ua else -1.0
        best = a if abs(a.excess) <= abs(b.excess) else b
        v = float(best.u[j]) - side * best.excess / best.slope if best.slope > 0 else math.nan
        if not (min(ua, ub) < v < max(ua, ub)) or (i % 3 == 2 and width > 0.5 * last):
            v = (ua + ub) / 2
        if i % 3 == 2:
            last = width
        if v in (ua, ub):
            break
        new = yield from w(v, a, b)
        if abs(new.excess) <= close:
            return new
        if new.excess < 0:
            a = new
        else:
            b = new
    return a if abs(a.excess) <= abs(b.excess) else b


def _moved(q: _Problem, movable: IntArray) -> tuple[IntArray, FloatArray]:
    """The best fit with each other parameter moved, by t SE; when that crosses 0, also to a
    tenth of it, on its own side. (A refit cannot cross 0 by itself where the curve is a
    straight line there and its plateau runs off to infinity: a rate K of exponential
    decay.) One that keeps its sign also by a factor exp(5), towards a phase that is a
    straight line or a site that is always full."""
    which, rows = [], []
    for i in movable:
        centre = float(q.u[i])
        d = min(q.t * float(q.se_u[i]), 3.0 if q.logged[i] else math.inf)
        places = [centre - d, centre + d]
        if q.logged[i]:
            places += [centre - 5.0, centre + 5.0]
        elif min(p * centre for p in places) < 0:
            places.append(centre / 10)
        for to in places:
            u = q.u.copy()
            u[i] = min(max(to, float(q.lower[i])), float(q.upper[i]))
            which.append(int(i))
            rows.append(u)
    return np.array(which, dtype=np.int64), np.array(rows).reshape(-1, len(q.u))


def _run(refitter: _Refitter, searches: Sequence[_Steps[float]]) -> list[float]:
    """Every search to its end, the refits they ask for in each round done together. Stops
    when the job is no longer wanted: a newer edit is waiting for the worker."""
    from curvis.compute.jobs import check_cancelled

    memory = current()
    limits = [math.nan] * len(searches)
    waiting = []
    for i, s in enumerate(searches):
        waiting.append((i, s, next(s)))
    while waiting:
        check_cancelled()
        if memory is not None:
            memory.check_time()
        solved = refitter.solve([r for _, _, r in waiting])
        still = []
        for (i, s, _), found in zip(waiting, solved, strict=True):
            try:
                still.append((i, s, s.send(found)))
            except StopIteration as stop:
                limits[i] = stop.value
        waiting = still
    return limits


# --- fits ---------------------------------------------------------------------------------


def _means(points: Points, w: FloatArray) -> tuple[FloatArray, FloatArray, FloatArray, float]:
    """The points with those at the same X as one (their weighted mean, their total weight),
    and the weighted sum of squares about these means."""
    x, inverse = np.unique(points.x, return_inverse=True)
    total = np.bincount(inverse, weights=w)
    y = np.bincount(inverse, weights=w * points.y) / total
    return x, y, total, float(np.dot(w, (points.y - y[inverse]) ** 2))


def _stack(rows: Sequence[FloatArray], fill: Sequence[float]) -> FloatArray:
    out = np.empty((len(rows), max(len(r) for r in rows)))
    for i, (r, f) in enumerate(zip(rows, fill, strict=True)):
        out[i, : len(r)] = r
        out[i, len(r) :] = f
    return out


@dataclass
class _Task:
    """One fit whose parameters and combinations are profiled: its series' rows, the names of
    theta and the model parameter each stands for."""

    fit: NonlinearFit
    names: tuple[str, ...]
    base: tuple[str, ...]
    series: tuple[int, ...]
    """The series of each theta (-1: shared)."""
    bounds: Mapping[str, tuple[float, float]]
    combinations: Sequence[Combination]


def _problem(task: _Task, model: FitModel, free: Sequence[str], row: int, constant: float,
             rss: float, size: float, t: float) -> _Problem:  # fmt: skip
    f = task.fit
    keep = np.array([b in model.keeps_sign for b in task.base], dtype=np.bool_)
    theta = f.values[np.array(f.free)]
    se = f.se[np.array(f.free)]
    k = len(theta)
    lower, upper = np.full(k, -math.inf), np.full(k, math.inf)
    for i, b in enumerate(task.base):
        if b in task.bounds:
            lower[i], upper[i] = task.bounds[b]
    keep &= (theta != 0) & ~np.isfinite(lower) & ~np.isfinite(upper)
    pairs: list[tuple[int, int]] = []
    for o in model.ordered:
        if not all(n in free for n in o.needs):
            continue
        for s in sorted({*task.series} - {-1}) or [-1]:
            low, high = (
                next(i for i, b in enumerate(task.base) if b == n and task.series[i] in (-1, s))
                for n in (o.low, o.high)
            )
            # A pair of opposite signs that both keep them cannot trade places.
            same = keep[low] == keep[high] and (not keep[low] or theta[low] * theta[high] > 0)
            if same and theta[low] <= theta[high] and (low, high) not in pairs:
                pairs.append((low, high))
    log10 = np.array([b in model.log10_parameters for b in task.base], dtype=np.bool_)
    return _Problem(row, theta, se, rss, constant, size, f.df, t, lower, upper, keep, log10,
                    tuple(pairs))  # fmt: skip


def _combined(q: _Problem, c: FloatArray, cov: FloatArray) -> tuple[_Problem, int]:
    """The problem with the linear combination ``c`` in the place of the parameter with the
    largest coefficient, and that place."""
    swap = int(np.argmax(np.abs(c)))
    back = np.eye(len(c))
    back[swap] = -c / c[swap]
    back[swap, swap] = 1.0 / c[swap]
    theta, se, log10 = q.theta.copy(), q.se.copy(), q.log10.copy()
    theta[swap] = float(c @ q.theta)
    se[swap] = math.sqrt(max(float(c @ cov @ c), 0.0))
    log10[swap] = bool(np.all(q.log10[c != 0]))
    pairs = tuple(p for p in q.pairs if swap not in p)
    return replace(q, theta=theta, se=se, log10=log10, pairs=pairs, map=back), swap


@dataclass(frozen=True)
class _Limits:
    """The intervals of one fit, as an analysis keeps them for its next run."""

    lower: FloatArray
    upper: FloatArray
    combined: Mapping[str, tuple[float, float]]


def _profile(
    model: FitModel,
    index: IntArray,
    fixed: FloatArray,
    points: Sequence[tuple[Points, FloatArray | None]],
    rows: IntArray,
    tasks: Sequence[_Task],
) -> list[NonlinearFit]:
    """The fits of ``tasks`` with their profile intervals. Task i has the series
    ``rows[i]`` of ``points``. Fits that an earlier run of the analysis had, of the same
    points, get their intervals from its memory. The others get none yet
    (:attr:`~curvis.analysis.fit.engine.Interval.PENDING`) when the run has no time left."""
    memory = current()
    if memory is None:
        return _computed(model, index, fixed, points, rows, tasks)
    out: list[NonlinearFit | None] = []
    keys = []
    for own, task in zip(rows, tasks, strict=True):
        f = task.fit
        data = [(points[r][0].x, points[r][0].y, points[r][1]) for r in own]
        keys.append(key_of(
            model.identity(), index, fixed, data, f.free, f.values, f.se, f.cov, f.rss, f.df,
            f.confidence, sorted(task.bounds.items()),
            [(c.name, sorted(c.coefficients.items())) for c in task.combinations],
        ))  # fmt: skip
        kept: _Limits | None = memory.get(keys[-1])
        out.append(None if kept is None else replace(
            f, ci_lower=kept.lower, ci_upper=kept.upper, interval=Interval.PROFILE,
            combined=kept.combined,
        ))  # fmt: skip
    new = [i for i, f in enumerate(out) if f is None]
    if new:
        memory.start()
        try:
            memory.check_time()
            found = _computed(model, index, fixed, points, rows[new], [tasks[i] for i in new])
        except OutOfTime:
            memory.pending = True
            for i in new:
                f = tasks[i].fit
                unknown = np.full(len(f.values), math.nan)
                out[i] = replace(f, ci_lower=unknown, ci_upper=unknown, interval=Interval.PENDING)
        else:
            for i, g in zip(new, found, strict=True):
                out[i] = g
                memory.keep(keys[i], _Limits(g.ci_lower, g.ci_upper, g.combined))
    return [f for f in out if f is not None]


def _computed(
    model: FitModel,
    index: IntArray,
    fixed: FloatArray,
    points: Sequence[tuple[Points, FloatArray | None]],
    rows: IntArray,
    tasks: Sequence[_Task],
) -> list[NonlinearFit]:
    """:func:`_profile` without the memory. The parameters are profiled in the smooth form
    of the model where it has one, except the one that is replaced there."""
    form = model.smooth
    if form is not None:
        at = model.parameters.index(form.replaces)
        own = index[:, at]
        others = np.delete(index, at, axis=1)
        # One value for all series can only be replaced by one value.
        separate = len(set(own.tolist())) == len(own) or len(np.unique(others, axis=0)) == 1
        if (own >= 0).all() and separate and all(form.replaces not in t.bounds for t in tasks):
            one = _profile_these(
                model, index, fixed, points, rows, tasks, lambda b: b == form.replaces
            )
            smooth = [_smooth(t, form, index, fixed) for t in tasks]
            rest = _profile_these(
                form.model, index, fixed, points, rows, smooth, lambda b: b != form.replaces
            )
            out = []
            for task, a, b in zip(tasks, one, rest, strict=True):
                keep = np.ones(len(a.free), dtype=np.bool_)
                keep[np.array(a.free)] = [n == form.replaces for n in task.base]
                out.append(replace(
                    a,
                    ci_lower=np.where(keep, a.ci_lower, b.ci_lower),
                    ci_upper=np.where(keep, a.ci_upper, b.ci_upper),
                ))  # fmt: skip
            return out
    return _profile_these(model, index, fixed, points, rows, tasks, lambda _: True)


def _smooth(task: _Task, form: SmoothForm, index: IntArray, fixed: FloatArray) -> _Task:
    """The task with the values and SEs of the smooth form."""
    f = task.fit
    free = np.array(f.free)
    theta, se = f.values[free], f.se[free]
    new_theta, new_se = theta.copy(), se.copy()
    at = form.model.parameters.index(form.replaces)
    for own in index:
        is_free = own >= 0
        p = np.where(is_free, theta[own], fixed)
        value, slope = form.value(p)
        d = np.zeros(len(theta))
        d[own[is_free]] = slope[is_free]
        new_theta[own[at]] = value
        new_se[own[at]] = math.sqrt(max(float(d @ f.cov @ d), 0.0))
    values, errors = f.values.copy(), f.se.copy()
    values[free], errors[free] = new_theta, new_se
    return replace(task, fit=replace(f, values=values, se=errors), combinations=())


def _profile_these(
    model: FitModel,
    index: IntArray,
    fixed: FloatArray,
    points: Sequence[tuple[Points, FloatArray | None]],
    rows: IntArray,
    tasks: Sequence[_Task],
    wants: Callable[[str], bool],
) -> list[NonlinearFit]:
    """:func:`_profile` for the parameters whose name ``wants`` accepts."""
    from scipy import stats

    data = []
    for p, w in points:
        data.append(_means(p, np.ones(p.n) if w is None else np.asarray(w, dtype=np.float64)))
    x = _stack([d[0] for d in data], [float(d[0][-1]) for d in data])
    y = _stack([d[1] for d in data], [0.0] * len(data))
    sw = np.sqrt(_stack([d[2] for d in data], [0.0] * len(data)))
    free = [n for n, i in zip(model.parameters, index[0], strict=True) if i >= 0]
    problems: list[_Problem] = []
    jobs: list[tuple[int, int, int]] = []  # task, problem, coordinate
    wanted: list[tuple[int, str]] = []  # task, combination ("" for a parameter)
    for i, task in enumerate(tasks):
        f = task.fit
        constant = float(sum(data[r][3] for r in rows[i]))
        size = math.sqrt(sum(
            float(np.dot(np.ones(p.n) if w is None else w, p.y**2))
            for p, w in (points[r] for r in rows[i])
        ))  # fmt: skip
        if f.df <= 0 or math.sqrt(f.rss) <= EXACT * size:
            continue
        t = float(stats.t.ppf(0.5 + f.confidence / 2, f.df))
        q = _problem(task, model, free, i, constant, f.rss, size, t)
        problems.append(q)
        for j in range(len(q.theta)):
            if not wants(task.base[j]):
                continue
            jobs.append((i, len(problems) - 1, j))
            wanted.append((i, ""))
        for c in task.combinations:
            coefficients = np.array([c.coefficients.get(n, 0.0) for n in task.names])
            if np.count_nonzero(coefficients) > 1:
                combined, j = _combined(q, coefficients, f.cov)
                problems.append(combined)
                jobs.append((i, len(problems) - 1, j))
                wanted.append((i, c.name))
    limits: list[float] = []
    if jobs:
        refitter = _Refitter(model, index, fixed, rows, x, y, sw, problems)
        # The RSS of the best fit as the refitter computes it, so that they compare exactly.
        _, at_best = refitter._residuals(
            np.arange(len(problems)), np.array([q.u for q in problems])
        )
        for q, rss in zip(problems, at_best, strict=True):
            q.rss = float(rss) + q.constant
        searches = []
        for i, n, j in jobs:
            own = tasks[i].series
            movable = np.array(
                [m for m in range(len(own)) if m != j and (own[j] == -1 or own[m] in (-1, own[j]))],
                dtype=np.int64,
            )
            searches += [_search(n, problems[n], j, side, movable) for side in (-1, 1)]
        limits = _run(refitter, searches)
    lower = [t.fit.ci_lower.copy() for t in tasks]
    upper = [t.fit.ci_upper.copy() for t in tasks]
    combined_limits: list[dict[str, tuple[float, float]]] = [{} for _ in tasks]
    for m, ((i, _, j), (_, name)) in enumerate(zip(jobs, wanted, strict=True)):
        low, high = limits[2 * m], limits[2 * m + 1]
        if name:
            combined_limits[i][name] = (low, high)
        else:
            at = int(np.flatnonzero(np.array(tasks[i].fit.free))[j])
            lower[i][at], upper[i][at] = low, high
    return [
        replace(t.fit, ci_lower=lo, ci_upper=hi, interval=Interval.PROFILE, combined=c)
        for t, lo, hi, c in zip(tasks, lower, upper, combined_limits, strict=True)
    ]


def profile_fits(
    fits: Sequence[NonlinearFit],
    points: Sequence[Points],
    weights: Sequence[FloatArray | None] | None = None,
    bounds: Mapping[str, tuple[float, float]] | None = None,
    combinations: Sequence[Combination] = (),
) -> list[NonlinearFit]:
    """Single-series fits of one model (with the same fixed parameters) with
    profile-likelihood intervals in the place of the symmetric ones. A fit that is not OK
    is returned as it is. ``weights``: those of each fit. ``combinations``: linear
    combinations of parameters, whose intervals are in
    :attr:`~curvis.analysis.fit.engine.NonlinearFit.combined`; one that uses a fixed
    parameter is left out."""
    out = list(fits)
    ok = [i for i, f in enumerate(fits) if f.ok]
    if not ok:
        return out
    model = fits[ok[0]].model
    if model.linear:
        for i in ok:
            out[i] = replace(fits[i], interval=Interval.PROFILE)
        return out
    free = fits[ok[0]].free
    names = tuple(n for n, is_free in zip(model.parameters, free, strict=True) if is_free)
    index = np.full((1, len(free)), -1, dtype=np.int64)
    index[0, np.array(free)] = np.arange(len(names))
    use = [c for c in combinations if all(n in names for n, v in c.coefficients.items() if v)]
    tasks = [_Task(fits[i], names, names, (0,) * len(names), bounds or {}, use) for i in ok]
    data = [(points[i], None if weights is None else weights[i]) for i in ok]
    rows = np.arange(len(ok))[:, None]
    found = _profile(model, index, fits[ok[0]].values, data, rows, tasks)
    for i, f in zip(ok, found, strict=True):
        out[i] = f
    return out


def profile_global(
    g: GlobalFit,
    points: Sequence[Points],
    weights: Sequence[FloatArray] | None = None,
    bounds: Mapping[str, tuple[float, float]] | None = None,
    combinations: Sequence[Combination] = (),
) -> GlobalFit:
    """A global fit with profile-likelihood intervals, every series fitted together again
    in each refit. Each series' view has its own parameters' intervals."""
    if not g.ok:
        return g
    gm: GlobalModel = g.model
    model = gm.base
    if model.linear:
        fit = replace(g.fit, interval=Interval.PROFILE)
        return GlobalFit(gm, fit, series_views(gm, fit, points, weights))
    base, series = [], []
    for t in range(len(gm.parameters)):
        at_series, at_name = np.nonzero(gm.index == t)
        name = model.parameters[int(at_name[0])]
        base.append(name)
        series.append(-1 if name in gm.shared else int(at_series[0]))
    wanted = []
    for c in combinations:
        if any(v and n in gm.fixed for n, v in c.coefficients.items()):
            continue
        for s in range(gm.count):
            theta = {gm.parameters[gm.theta_of(n, s)]: v for n, v in c.coefficients.items() if v}
            wanted.append(Combination(f"{c.name}/{s}", theta))
    task = _Task(g.fit, gm.parameters, tuple(base), tuple(series), bounds or {}, wanted)
    data = [(p, None if weights is None else weights[s]) for s, p in enumerate(points)]
    rows = np.arange(gm.count)[None, :]
    fit = _profile(model, gm.index, gm.fixed_values, data, rows, [task])[0]
    return GlobalFit(gm, fit, series_views(gm, fit, points, weights))
