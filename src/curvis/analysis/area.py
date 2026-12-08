"""Area under the curve: the trapezoid rule on an XY series, relative to a baseline.

The definitions are those of ``validation/r/scripts/area_under_curve.R`` (and SPEC.md,
Analyses: area under the curve), which made the reference fixtures in
``tests/validation/fixtures/area_under_curve``:

- **Points.** A row with a missing X, or without any Y value, is left out. Rows with
  the same X are one point: their values are pooled (mean, SD and n of the pooled
  values). Points are sorted by X and joined by straight lines; nothing is smoothed or
  extrapolated.
- **X range.** The line is cut at the range's ends by linear interpolation between the
  two neighbouring points; an end past the data moves to the data's end.
- **Baseline.** A typed value, or the Y at the first X of the range.
- **Areas.** Trapezoids of Y − baseline. A segment that crosses the baseline is split at
  the crossing, so its parts above and below are counted apart. The net area is the area
  above minus the area below.
- **Regions and peaks.** A region is a run of the line on one side of the baseline; a
  crossing or a point exactly on the baseline ends it. Peaks are the regions above (and
  below, when asked) whose point farthest from the baseline is at least a share of the
  Y span away from it.
- **SE of the net area.** The net area is a linear function of the point means, so
  SE² = Σ wᵢ² SDᵢ² / nᵢ (Bailer 1988, as Prism); the 95% CI is net ± z₀.₉₇₅ · SE.

Pure NumPy, no Qt: the analysis runs it in the scheduler, and the graph fill to a
baseline (step 6.3) uses :func:`pieces` for its crossings.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import numpy.typing as npt

type FloatArray = npt.NDArray[np.float64]
type IntArray = npt.NDArray[np.int64]

Z_975 = 1.959963984540054
"""The 97.5% quantile of the standard normal distribution (R: qnorm(0.975))."""


class BaselineMode(StrEnum):
    VALUE = "value"
    """A typed value."""
    FIRST_Y = "first_y"
    """The Y at the first X of the range (incremental AUC)."""


class AreaError(ValueError):
    """The data has no area to compute (the message says why)."""


@dataclass(frozen=True)
class AreaPoints:
    """The points of a series: sorted, distinct X with the pooled values' statistics."""

    x: FloatArray
    mean: FloatArray
    sd: FloatArray
    """NaN where n < 2."""
    n: IntArray


@dataclass(frozen=True)
class Peak:
    sign: int
    """1 above the baseline, -1 below."""
    start: float
    end: float
    x: float
    """X of the point farthest from the baseline (the first one on a tie)."""
    y: float
    area: float
    """Always positive."""
    percent: float
    """``area`` as a share of the sum of all peaks' areas, in %."""


@dataclass(frozen=True)
class AreaResult:
    n_points: int
    baseline: float
    x_start: float
    x_end: float
    area_above: float
    area_below: float
    """Positive."""
    net_area: float
    total_peak_area: float
    """The peaks above minus the peaks below."""
    peaks: tuple[Peak, ...]
    se: float
    """NaN when a point that counts has n < 2."""
    ci_lower: float
    ci_upper: float
    crosses: bool
    """Part of the line is above and part below the baseline."""


def pool_points(x: npt.ArrayLike, columns: Sequence[npt.ArrayLike]) -> AreaPoints:
    """The points of the replicate ``columns`` (each as long as ``x``), pooled by X."""
    xs = np.asarray(x, dtype=np.float64)
    if not columns:
        empty = np.empty(0)
        return AreaPoints(empty, empty, empty, np.empty(0, dtype=np.int64))
    values = np.column_stack([np.asarray(c, dtype=np.float64) for c in columns])
    has = ~np.isnan(values)
    keep = np.isfinite(xs) & has.any(axis=1)
    xs, values, has = xs[keep], values[keep], has[keep]
    unique, which = np.unique(xs, return_inverse=True)
    k = len(unique)
    means = np.empty(k)
    sds = np.full(k, np.nan)
    ns = np.zeros(k, dtype=np.int64)
    if k and not np.any(np.bincount(which, minlength=k) > 1):
        # One row per X (the common case): row statistics, vectorised.
        ns = has.sum(axis=1).astype(np.int64)
        means = np.nanmean(values, axis=1)
        many = ns >= 2
        if np.any(many):
            with np.errstate(invalid="ignore"):
                sds[many] = np.nanstd(values[many], axis=1, ddof=1)
    else:
        for i in range(k):
            pooled = values[which == i][has[which == i]]
            ns[i] = len(pooled)
            means[i] = float(np.mean(pooled))
            if len(pooled) >= 2:
                sds[i] = float(np.std(pooled, ddof=1))
    return AreaPoints(unique, means, sds, ns)


@dataclass(frozen=True)
class _Cut:
    """The line cut to the X range: its points, and the two ends as combinations of the
    original points (index i, weight 1 − t; index i + 1, weight t)."""

    x: FloatArray
    y: FloatArray
    inner: IntArray
    """Indices of the original points strictly inside the range."""
    ends: tuple[tuple[int, int, float], tuple[int, int, float]]


def _cut(points: AreaPoints, x_from: float, x_to: float) -> _Cut:
    x, y = points.x, points.mean
    k = len(x)
    low = x[0] if math.isnan(x_from) else max(x_from, float(x[0]))
    high = x[k - 1] if math.isnan(x_to) else min(x_to, float(x[k - 1]))
    if not low < high:
        raise AreaError("The X range holds no part of the curve.")

    def at(v: float) -> tuple[int, int, float]:
        exact = np.flatnonzero(x == v)
        if len(exact):
            i = int(exact[0])
            return i, i, 0.0
        i = int(np.flatnonzero(x < v)[-1])
        return i, i + 1, float((v - x[i]) / (x[i + 1] - x[i]))

    def value(end: tuple[int, int, float]) -> float:
        i, j, t = end
        return float(y[i]) if i == j else float((1 - t) * y[i] + t * y[j])

    first, last = at(float(low)), at(float(high))
    inner = np.flatnonzero((x > low) & (x < high)).astype(np.int64)
    xs = np.concatenate([[low], x[inner], [high]])
    ys = np.concatenate([[value(first)], y[inner], [value(last)]])
    return _Cut(xs, ys, inner, (first, last))


@dataclass(frozen=True)
class Pieces:
    """The line relative to the baseline in pieces: each segment, split at a crossing.
    ``d0``/``d1`` are Y − baseline at the piece's ends; ``seg`` is the index of the point
    each piece starts after."""

    x0: FloatArray
    x1: FloatArray
    d0: FloatArray
    d1: FloatArray
    seg: IntArray

    @property
    def area(self) -> FloatArray:
        return np.asarray((self.x1 - self.x0) * (self.d0 + self.d1) / 2, dtype=np.float64)

    @property
    def sign(self) -> IntArray:
        return np.sign(self.d0 + self.d1).astype(np.int64)


def pieces(x: npt.ArrayLike, d: npt.ArrayLike) -> Pieces:
    """The pieces of the line through (``x``, ``d``), ``d`` = Y − baseline, split where
    it crosses 0 at x₁ + (0 − d₁)(x₂ − x₁)/(d₂ − d₁)."""
    x = np.asarray(x, dtype=np.float64)
    d = np.asarray(d, dtype=np.float64)
    a0, a1, b0, b1 = x[:-1], x[1:], d[:-1], d[1:]
    seg = np.arange(len(a0), dtype=np.int64)
    cross = b0 * b1 < 0
    with np.errstate(divide="ignore", invalid="ignore"):
        xc = a0 + (0 - b0) * (a1 - a0) / (b1 - b0)
    # Each crossing segment becomes two pieces, in order.
    count = np.where(cross, 2, 1)
    at = np.repeat(np.arange(len(a0)), count)
    second = np.zeros(len(at), dtype=bool)
    second[np.cumsum(count)[cross] - 1] = True
    first_half = cross[at] & ~second
    x0 = np.where(second, xc[at], a0[at])
    x1 = np.where(first_half, xc[at], a1[at])
    d0 = np.where(second, 0.0, b0[at])
    d1 = np.where(first_half, 0.0, b1[at])
    return Pieces(x0, x1, d0, d1, seg[at])


def _net(x: FloatArray, d: FloatArray) -> float:
    return float(np.sum(np.diff(x) * (d[:-1] + d[1:]) / 2))


def _peaks(
    x: FloatArray, y: FloatArray, b: float, p: Pieces, min_share: float, below: bool
) -> list[Peak]:
    sign, d0, d1 = p.sign, p.d0, p.d1
    n = len(sign)
    if n == 0:
        return []
    nonzero = sign != 0
    previous_sign = np.concatenate([[0], sign[:-1]])
    previous_end = np.concatenate([[0.0], d1[:-1]])
    starts = nonzero & ((previous_sign != sign) | (d0 == 0) | (previous_end == 0))
    starts[0] = bool(nonzero[0])
    region = np.cumsum(starts) - 1
    region = np.where(nonzero, region, -1)
    count = int(starts.sum())
    if count == 0:
        return []
    in_region = region >= 0
    idx = np.flatnonzero(in_region)
    r = region[idx]
    first = np.full(count, n)
    last = np.full(count, -1)
    np.minimum.at(first, r, idx)
    np.maximum.at(last, r, idx)
    areas = np.zeros(count)
    np.add.at(areas, r, np.abs(p.area[idx]))
    region_sign = sign[first]
    # The points of each region: the ends of its pieces that lie in the piece and on
    # the region's side (crossing points are on the baseline and never count).
    q = np.concatenate([p.seg[idx], p.seg[idx] + 1])
    rr = np.concatenate([r, r])
    x0 = np.concatenate([p.x0[idx], p.x0[idx]])
    x1 = np.concatenate([p.x1[idx], p.x1[idx]])
    ok = (x[q] >= x0) & (x[q] <= x1) & ((y[q] - b) * region_sign[rr] > 0)
    q, rr = q[ok], rr[ok]
    height = np.abs(y[q] - b)
    # Highest first, then the lowest index (the first point on a tie), per region.
    order = np.lexsort((q, -height, rr))
    q, rr, height = q[order], rr[order], height[order]
    take = np.concatenate([[True], rr[1:] != rr[:-1]])
    top = np.full(count, -1)
    top_height = np.zeros(count)
    top[rr[take]] = q[take]
    top_height[rr[take]] = height[take]
    threshold = min_share / 100 * (float(np.max(y)) - float(np.min(y)))
    found: list[tuple[int, float, float, float, float, float]] = []
    for i in range(count):
        s = int(region_sign[i])
        if (s > 0 or below) and top[i] >= 0 and top_height[i] >= threshold:
            found.append(
                (
                    s,
                    float(p.x0[first[i]]),
                    float(p.x1[last[i]]),
                    float(x[top[i]]),
                    float(y[top[i]]),
                    float(areas[i]),
                )
            )
    total = sum(f[5] for f in found)
    return [
        Peak(s, start, end, px, py, area, 100 * area / total if total > 0 else math.nan)
        for s, start, end, px, py, area in found
    ]


def area_under_curve(
    x: npt.ArrayLike,
    columns: Sequence[npt.ArrayLike],
    *,
    baseline_mode: BaselineMode = BaselineMode.VALUE,
    baseline: float = 0.0,
    x_from: float = math.nan,
    x_to: float = math.nan,
    min_peak_percent: float = 10.0,
    peaks_below: bool = False,
) -> AreaResult:
    """The areas, peaks and SE of the series of replicate ``columns`` along ``x``.
    ``x_from``/``x_to`` NaN mean the data's own ends. Raises :class:`AreaError`."""
    points = pool_points(x, columns)
    if len(points.x) < 2:
        raise AreaError("Needs at least two points with an X and a Y value.")
    cut = _cut(points, x_from, x_to)
    xs, ys = cut.x, cut.y
    b = float(ys[0]) if baseline_mode is BaselineMode.FIRST_Y else float(baseline)
    p = pieces(xs, ys - b)
    area, sign = p.area, p.sign
    above = float(np.sum(area[sign > 0]))
    below = -float(np.sum(area[sign < 0]))
    net = above - below

    # Weights of the original means in the net area (the SE): trapezoid weights of the
    # cut points, the ends spread over their two neighbours, less the baseline's share.
    widths = np.diff(xs)
    c = np.zeros(len(xs))
    c[:-1] += widths / 2
    c[1:] += widths / 2
    w = np.zeros(len(points.x))
    w[cut.inner] += c[1:-1]
    for end, weight in ((cut.ends[0], c[0]), (cut.ends[1], c[-1])):
        i, j, t = end
        if i == j:
            w[i] += weight
        else:
            w[i] += weight * (1 - t)
            w[j] += weight * t
    if baseline_mode is BaselineMode.FIRST_Y:
        span = float(xs[-1] - xs[0])
        i, j, t = cut.ends[0]
        if i == j:
            w[i] -= span
        else:
            w[i] -= span * (1 - t)
            w[j] -= span * t
    used = np.abs(w) > 0
    if np.any(points.n[used] < 2):
        se = math.nan
    else:
        se = math.sqrt(float(np.sum(w[used] ** 2 * points.sd[used] ** 2 / points.n[used])))

    found = _peaks(xs, ys, b, p, min_peak_percent, peaks_below)
    return AreaResult(
        n_points=len(points.x),
        baseline=b,
        x_start=float(xs[0]),
        x_end=float(xs[-1]),
        area_above=above,
        area_below=below,
        net_area=net,
        total_peak_area=float(sum(pk.sign * pk.area for pk in found)),
        peaks=tuple(found),
        se=se,
        ci_lower=net - Z_975 * se,
        ci_upper=net + Z_975 * se,
        crosses=above > 0 and below > 0,
    )


def replicate_net_areas(
    x: npt.ArrayLike,
    columns: Sequence[npt.ArrayLike],
    *,
    baseline_mode: BaselineMode = BaselineMode.VALUE,
    baseline: float = 0.0,
    x_from: float = math.nan,
    x_to: float = math.nan,
) -> list[float]:
    """The net area of each replicate column on its own (NaN for a column with fewer
    than two points in the range)."""
    found: list[float] = []
    for column in columns:
        points = pool_points(x, [column])
        if len(points.x) < 2:
            found.append(math.nan)
            continue
        try:
            cut = _cut(points, x_from, x_to)
        except AreaError:
            found.append(math.nan)
            continue
        b = float(cut.y[0]) if baseline_mode is BaselineMode.FIRST_Y else float(baseline)
        found.append(_net(cut.x, cut.y - b))
    return found


__all__ = (
    "AreaError",
    "AreaPoints",
    "AreaResult",
    "BaselineMode",
    "Peak",
    "Pieces",
    "area_under_curve",
    "pieces",
    "pool_points",
    "replicate_net_areas",
)
