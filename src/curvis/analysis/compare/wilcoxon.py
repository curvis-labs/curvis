"""Wilcoxon matched-pairs signed-rank test, two-sided, with the median of the
differences and the Hodges-Lehmann estimate with its exact 95% confidence interval.

Validated against R (validation/r/scripts/wilcoxon_signed_rank.R), whose header holds
the full definitions; in short:

- Values are paired by row; a pair with a missing value is left out. The differences
  are d = B - A.
- Zero differences are dropped before ranking (Wilcoxon's method), on both the exact
  and the approximate path. The other |d| are ranked; ties get midranks. V is the sum
  of the ranks of the positive differences.
- P value: exact when fewer than 50 differences are ranked, also with ties (the
  distribution of V given the tied ranks); otherwise the normal approximation with
  continuity correction and the tie-corrected variance, as R's ``wilcox.test``.
- Hodges-Lehmann estimate: the median of the Walsh averages (d_i + d_j) / 2, i <= j,
  of all differences (zeros included). Below 200 pairs its 95% interval inverts the
  exact conditional signed-rank test, 2.5% in each tail, over the segments between distinct Walsh
  averages; ``ci_level`` is the coverage achieved (exactly 1 - 2 P(V <= q - 1) without
  ties, which is below 95% for few pairs, and 100% with (-inf, inf) for 5 pairs or
  fewer). Without ties among the differences the ranks are 1..n on every segment, so
  the interval is the order-statistic interval [W_(q), W_(M + 1 - q)] of R's exact
  ``wilcox.test(conf.int = TRUE)``, computed directly.
- From 200 pairs the critical rank q comes from the normal approximation of V
  (tie-corrected variance, continuity correction) instead, and the Walsh averages are
  selected rather than listed, so 10,000 pairs take a fraction of a second.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.samples import FloatArray, complete_mask

EXACT_LIMIT = 50
"""The exact P value is used when fewer differences than this are ranked."""

EXACT_CI_LIMIT = 200
"""The exact interval is used for fewer pairs than this; from this many, the normal
approximation of the critical value (as GraphPad Prism's limit for exact values)."""

METHOD = "Wilcoxon matched-pairs signed rank test"
EXACT = "exact"
NORMAL = "normal approximation with continuity correction"

ALPHA = 0.05
_LIMIT = ALPHA / 2 + 10 * np.finfo(np.float64).eps
"""A tail at or below this rejects (R's tolerance for rounding in exact tails)."""


@dataclass(frozen=True)
class WilcoxonStats:
    n_pairs: int
    n_zero: int
    sum_positive: float
    sum_negative: float
    p_value: float
    """NaN when no difference is ranked (every difference is 0)."""
    exact: bool
    ties: bool
    """True when ranked |differences| are tied."""
    median_difference: float
    hl_estimate: float
    ci_lower: float
    ci_upper: float
    ci_level: float
    """The coverage the interval achieves (0.95 or more, or less with few pairs)."""

    @property
    def n_ranked(self) -> int:
        return self.n_pairs - self.n_zero

    @property
    def defined(self) -> bool:
        return self.n_ranked > 0


def differences(a: npt.ArrayLike, b: npt.ArrayLike) -> FloatArray:
    """B - A for the rows with a value in both."""
    x = np.asarray(a, dtype=np.float64).ravel()
    y = np.asarray(b, dtype=np.float64).ravel()
    if len(x) != len(y):
        raise ValueError("both groups need the same number of values")
    keep = complete_mask(x, y)
    return np.asarray(y[keep] - x[keep], dtype=np.float64)


def wilcoxon_signed_rank(a: npt.ArrayLike, b: npt.ArrayLike) -> WilcoxonStats:
    """Two-sided Wilcoxon signed-rank test of B against A, paired by position."""
    from scipy import stats

    d = differences(a, b)
    dz = d[d != 0]
    n = len(dz)
    ranks = stats.rankdata(np.abs(dz))
    sum_pos = float(np.sum(ranks[dz > 0]))
    sum_neg = float(np.sum(ranks[dz < 0]))
    ties = len(np.unique(ranks)) != n
    exact = 0 < n < EXACT_LIMIT
    if n == 0:
        p = math.nan
    elif exact:
        lower, upper = _tails(_doubled(ranks), round(2 * sum_pos))
        p = min(1.0, 2 * lower, 2 * upper)
    else:
        p = _normal_p(ranks, sum_pos)
    median = float(np.median(d)) if len(d) else math.nan
    if len(d):
        estimate, ci_lower, ci_upper, level = hodges_lehmann(d)
    else:
        estimate = ci_lower = ci_upper = level = math.nan
    return WilcoxonStats(
        len(d),
        len(d) - n,
        sum_pos,
        sum_neg,
        p,
        exact,
        ties,
        median,
        estimate,
        ci_lower,
        ci_upper,
        level,
    )


def _normal_p(ranks: FloatArray, v: float) -> float:
    from scipy import special

    n = len(ranks)
    _, counts = np.unique(ranks, return_counts=True)
    ties = float(np.sum(counts.astype(np.float64) ** 3 - counts))
    sigma = math.sqrt(n * (n + 1) * (2 * n + 1) / 24 - ties / 48)
    z = v - n * (n + 1) / 4
    z = (z - math.copysign(0.5, z) * (z != 0)) / sigma
    return 2 * min(float(special.ndtr(z)), float(special.ndtr(-z)))


def _doubled(ranks: FloatArray) -> tuple[int, ...]:
    """The ranks times 2 (midranks are halves, so these are integers), sorted."""
    return tuple(sorted(int(r) for r in np.rint(2 * ranks)))


@lru_cache(maxsize=256)
def _density(scores: tuple[int, ...]) -> FloatArray:
    """P(2V = s), s = 0..sum(scores), for V = half the sum of the scores whose sign is
    positive, each sign + or - with probability 1/2 (the null distribution of V given
    the doubled ranks ``scores``)."""
    total = sum(scores)
    prob = np.zeros(total + 1)
    prob[0] = 1.0
    for s in scores:
        shifted = np.zeros(total + 1)
        shifted[s:] = prob[: total + 1 - s]
        prob = (prob + shifted) / 2
    prob.flags.writeable = False
    return prob


def _tails(scores: tuple[int, ...], v2: int) -> tuple[float, float]:
    """P(V <= v) and P(V >= v) for 2V = ``v2``."""
    prob = _density(scores)
    return float(np.sum(prob[: v2 + 1])), float(np.sum(prob[v2:]))


def _size(scores: tuple[int, ...], upper: bool) -> float:
    """The largest one-sided tail P(V >= c) (``upper``) or P(V <= c) that rejects."""
    prob = _density(scores)
    tail = np.cumsum(prob[::-1])[::-1] if upper else np.cumsum(prob)
    small = tail[tail <= _LIMIT]
    return float(small.max()) if len(small) else 0.0


def hodges_lehmann(d: FloatArray) -> tuple[float, float, float, float]:
    """Estimate, 95% interval and its coverage for the differences ``d`` (see the
    module docstring)."""
    n = len(d)
    if n >= EXACT_CI_LIMIT:
        return _normal_interval(d)
    i, j = np.triu_indices(n)
    walsh = np.sort((d[i] + d[j]) / 2)
    estimate = float(np.median(walsh))
    if len(np.unique(d)) == n:
        lower, upper, level = _order_statistic_interval(walsh, n)
    else:
        lower, upper, level = _conditional_interval(d, np.unique(walsh))
    return estimate, lower, upper, level


def _normal_interval(d: FloatArray) -> tuple[float, float, float, float]:
    """From EXACT_CI_LIMIT pairs: [W_(q), W_(M + 1 - q)] with q from the normal
    approximation of V (tie-corrected variance, continuity correction):
    q = floor(mu - 1/2 - z sigma) + 1, z the 97.5% normal quantile; coverage
    1 - 2 Phi((q - 1/2 - mu) / sigma). The Walsh averages are selected, not stored."""
    from scipy import special

    n = len(d)
    walsh = WalshAverages(d)
    m = n * (n + 1) // 2
    upper_middle = walsh.kth(m // 2 + 1)
    estimate = upper_middle if m % 2 else (walsh.kth(m // 2) + upper_middle) / 2
    _, counts = np.unique(d, return_counts=True)
    ties = float(np.sum(counts.astype(np.float64) ** 3 - counts))
    mu = n * (n + 1) / 4
    sigma = math.sqrt(n * (n + 1) * (2 * n + 1) / 24 - ties / 48)
    z = float(special.ndtri(1 - ALPHA / 2))
    q = max(0, math.floor(mu - 0.5 - z * sigma) + 1)
    if q == 0:
        return estimate, -math.inf, math.inf, 1.0
    level = 1 - 2 * float(special.ndtr((q - 0.5 - mu) / sigma))
    return estimate, walsh.kth(q), walsh.kth(m + 1 - q), level


class WalshAverages:
    """The Walsh averages (d_i + d_j) / 2, i <= j, of ``d`` (computed in floating point
    exactly as when they are all listed), with selection of the k-th smallest in
    O(n log n) time per step and O(n) memory."""

    def __init__(self, d: FloatArray) -> None:
        self.d = np.sort(np.asarray(d, dtype=np.float64))

    def count_le(self, t: float) -> int:
        """The number of averages <= t."""
        d = self.d
        n = len(d)
        # For each i, the number of j (any j) with (d_i + d_j) / 2 <= t: a prefix of d,
        # because the rounded average never decreases as d_j grows. searchsorted finds
        # it up to rounding; the loops below settle the last steps exactly.
        j = np.searchsorted(d, 2 * t - d, side="right")
        while True:
            up = (j < n) & ((d + d[np.minimum(j, n - 1)]) / 2 <= t)
            if not up.any():
                break
            j = j + up
        while True:
            down = (j > 0) & ((d + d[np.maximum(j - 1, 0)]) / 2 > t)
            if not down.any():
                break
            j = j - down
        # Each pair i != j is counted twice, each i == j once (d_i itself).
        diagonal = int(np.count_nonzero(d <= t))
        return (int(np.sum(j)) + diagonal) // 2

    def kth(self, k: int) -> float:
        """The k-th smallest average (1-based)."""
        lo, hi = _key(float(self.d[0])), _key(float(self.d[-1]))
        while lo < hi:  # the smallest key whose value has at least k averages <= it
            mid = lo + (hi - lo) // 2
            if self.count_le(_value(mid)) >= k:
                hi = mid
            else:
                lo = mid + 1
        return _value(lo)


def _key(x: float) -> int:
    """An integer that orders doubles as their values (both zeros map to 0)."""
    bits = int(np.float64(x).view(np.int64))
    return bits if bits >= 0 else -(bits & 0x7FFFFFFFFFFFFFFF)


def _value(key: int) -> float:
    if key >= 0:
        return float(np.int64(key).view(np.float64))
    return -float(np.int64(-key).view(np.float64))


def _order_statistic_interval(walsh: FloatArray, n: int) -> tuple[float, float, float]:
    """Without tied differences: [W_(q), W_(M + 1 - q)], q the smallest count with
    P(V <= q - 1) <= alpha / 2 < P(V <= q), coverage 1 - 2 P(V <= q - 1)."""
    lower_tail = np.cumsum(_density(tuple(range(2, 2 * n + 1, 2))))[::2]  # P(V <= c)
    q = int(np.count_nonzero(lower_tail <= _LIMIT))
    if q == 0:
        return -math.inf, math.inf, 1.0
    m = len(walsh)
    return float(walsh[q - 1]), float(walsh[m - q]), 1 - 2 * float(lower_tail[q - 1])


def _conditional_interval(d: FloatArray, u: FloatArray) -> tuple[float, float, float]:
    """With tied differences: scan the segments between the distinct Walsh averages
    ``u`` from each end; a limit is the end of the first segment the one-sided exact
    test (given that segment's tied ranks) does not reject."""
    from scipy import stats

    m = len(u)
    points = np.concatenate([[u[0] - 1], (u[:-1] + u[1:]) / 2, [u[-1] + 1]])
    empty = np.isin(points, u)  # Walsh averages an ulp apart: no point between them

    def at(point: float) -> tuple[tuple[int, ...], int]:
        e = d - point
        ranks = stats.rankdata(np.abs(e))
        return _doubled(ranks), round(2 * float(np.sum(ranks[e > 0])))

    lower, a_lower = -math.inf, 0.0
    for s in range(m + 1):
        if empty[s]:
            continue
        scores, v2 = at(float(points[s]))
        if _tails(scores, v2)[1] > _LIMIT:
            if s > 0:
                lower = float(u[s - 1])
            break
        a_lower = _size(scores, upper=True)
    upper, a_upper = math.inf, 0.0
    for s in range(m, -1, -1):
        if empty[s]:
            continue
        scores, v2 = at(float(points[s]))
        if _tails(scores, v2)[0] > _LIMIT:
            if s < m:
                upper = float(u[s])
            break
        a_upper = _size(scores, upper=False)
    return lower, upper, 1 - a_lower - a_upper
