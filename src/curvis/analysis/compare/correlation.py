"""Correlation of two variables (Pearson r and Spearman rs) and the correlation matrix of
three or more.

Validated against R (validation/r/scripts/correlation.R), whose header holds the full
definitions; in short:

- A row is used when both values of the pair are present (pairwise); a matrix can leave
  out every row with any missing value first (listwise). Fewer than 3 pairs, or all x or
  all y equal, gives a :class:`Status` and NaN instead of numbers.
- With an infinite value Pearson's r is undefined and gives a status too; Spearman's rs
  is not affected, as an infinite value has a rank like any other.
- Pearson: as ``stats::cor.test``. t = sqrt(n - 2) r / sqrt(1 - r²) with n - 2 df,
  two-sided P; 95% CI by Fisher's z from 4 pairs.
- Spearman: rs is Pearson's r of the midranks. The P value as ``cor.test``: exact up to
  9 pairs, AS 89's Edgeworth series up to 1290 pairs, the t approximation with ties or
  more pairs (:class:`PMethod`). 95% CI by Fisher's z with Fieller's variance
  1.06 / (n - 3), from 11 pairs.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from functools import cache
from itertools import combinations

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.samples import FloatArray, mean

MIN_PAIRS = 3
PEARSON_CI_MIN_N = 4
SPEARMAN_CI_MIN_N = 11
FIELLER_VARIANCE = 1.06
CONFIDENCE = 0.95

EXACT_MAX_N = 9
"""Up to this many pairs (without ties) the Spearman P value is exact (R's prho.c)."""
EDGEWORTH_MAX_N = 1290
"""Up to this many pairs (without ties) the Spearman P value uses AS 89's Edgeworth
series; above it, and with ties, the t approximation (R's cor.test)."""

PEARSON = "Pearson correlation"
SPEARMAN = "Spearman correlation"


class Status(IntEnum):
    """Whether a method ran (the fixture's ``*_status``; 2 is not used, so the codes
    mean the same as in the normality tests)."""

    RAN = 0
    TOO_FEW = 1
    CONSTANT = 3
    INFINITE = 4
    """Pearson only, with an infinite value (not in the fixtures)."""


class PMethod(IntEnum):
    """How the Spearman P value was computed (the fixture's ``spearman_p_method``)."""

    EXACT = 0
    EDGEWORTH = 1
    T = 2

    @property
    def exact(self) -> bool:
        return self is PMethod.EXACT


@dataclass(frozen=True)
class PearsonResult:
    status: Status
    r: float = math.nan
    r2: float = math.nan
    t: float = math.nan
    df: float = math.nan
    p_value: float = math.nan
    ci_lower: float = math.nan
    ci_upper: float = math.nan

    @property
    def ran(self) -> bool:
        return self.status is Status.RAN


@dataclass(frozen=True)
class SpearmanResult:
    status: Status
    r: float = math.nan
    s: float = math.nan
    """S = (n³ - n)(1 - rs) / 6, the statistic of R's P value."""
    p_value: float = math.nan
    p_method: PMethod | None = None
    ci_lower: float = math.nan
    ci_upper: float = math.nan

    @property
    def ran(self) -> bool:
        return self.status is Status.RAN


@dataclass(frozen=True)
class CorrelationStats:
    """Pearson and Spearman correlation of one pair of variables."""

    n: int
    """The number of complete pairs."""
    pearson: PearsonResult
    spearman: SpearmanResult


@dataclass(frozen=True)
class MatrixEntry:
    """One pair (i, j), i < j, of a correlation matrix."""

    i: int
    j: int
    stats: CorrelationStats


def _z975() -> float:
    from scipy import special

    return float(special.ndtri(1 - (1 - CONFIDENCE) / 2))


def _status(x: FloatArray, y: FloatArray) -> Status:
    if len(x) < MIN_PAIRS:
        return Status.TOO_FEW
    if np.max(x) == np.min(x) or np.max(y) == np.min(y):
        return Status.CONSTANT
    return Status.RAN


_SAFE_EXPONENT = 200
"""Values with a largest size between 2^-200 and 2^200 are safe to square, sum and
multiply; a float reaches from 2^-1074 to 2^1024."""


def _safe_scale(values: FloatArray) -> FloatArray:
    """``values``, or if the largest |value| is extremely small or large, ``values`` times
    the power of 2 that brings it into [0.5, 1). Such a factor changes no digits, so r
    stays the same to the last bit."""
    _, exponent = math.frexp(max(float(np.max(values)), -float(np.min(values))))
    if abs(exponent) <= _SAFE_EXPONENT:
        return values
    return np.asarray(np.ldexp(values, -exponent), dtype=np.float64)


def pearson_r(x: FloatArray, y: FloatArray) -> float:
    """Pearson's r of complete pairs, as R's ``cor``: deviations from refined means,
    clamped to [-1, 1]. Exactly ±1 when the sums of squares and products are exact.

    r does not depend on the unit of x or y, so extreme values are scaled before the mean
    and extreme deviations before the sums: no sum overflows for huge values, nor do the
    squares of tiny ones underflow to 0."""
    x, y = _safe_scale(x), _safe_scale(y)
    dx = _safe_scale(x - mean(x))
    dy = _safe_scale(y - mean(y))
    sxy = float(np.dot(dx, dy))
    sxx = float(np.dot(dx, dx))
    syy = float(np.dot(dy, dy))
    return max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))


def _fisher_ci(r: float, variance: float) -> tuple[float, float]:
    if abs(r) == 1:
        return r, r
    z = math.atanh(r)
    half = _z975() * math.sqrt(variance)
    return math.tanh(z - half), math.tanh(z + half)


def _two_sided_t(t: float, df: float) -> float:
    """2 min(P(T <= t), P(T >= t)), as cor.test."""
    from scipy import special

    lower = float(special.stdtr(df, t))
    upper = float(special.stdtr(df, -t))
    return 2 * min(lower, upper)


def _t_ratio(r: float, df: float) -> float:
    """sqrt(df) r / sqrt(1 - r²), infinite for |r| = 1."""
    denominator = math.sqrt(1 - r * r)
    if denominator == 0:
        return math.copysign(math.inf, r)
    return math.sqrt(df) * r / denominator


def pearson(x: FloatArray, y: FloatArray) -> PearsonResult:
    """Pearson correlation of complete pairs ``x``, ``y``."""
    status = _status(x, y)
    if status is Status.RAN and not (np.isfinite(x).all() and np.isfinite(y).all()):
        status = Status.INFINITE
    if status is not Status.RAN:
        return PearsonResult(status)
    n = len(x)
    r = pearson_r(x, y)
    df = n - 2
    t = _t_ratio(r, df)
    p = _two_sided_t(t, df)
    lo, hi = _fisher_ci(r, 1 / (n - 3)) if n >= PEARSON_CI_MIN_N else (math.nan, math.nan)
    return PearsonResult(status, r, r * r, t, float(df), p, lo, hi)


# --- Spearman's P value ----------------------------------------------------------------

_EDGEWORTH = (
    0.2274,
    0.2531,
    0.1745,
    0.0758,
    0.1033,
    0.3932,
    0.0879,
    0.0151,
    0.0072,
    0.0831,
    0.0131,
    4.6e-4,
)


@cache
def _s_counts(n: int) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """The values of S = Σ (i - π(i))² over the n! permutations π, and how many
    permutations give each (n <= 9), by dynamic programming over the used ranks."""
    layer: dict[int, dict[int, int]] = {0: {0: 1}}
    for i in range(n):
        following: dict[int, dict[int, int]] = {}
        for mask, sums in layer.items():
            for j in range(n):
                bit = 1 << j
                if mask & bit:
                    continue
                d2 = (i - j) ** 2
                target = following.setdefault(mask | bit, {})
                for s, count in sums.items():
                    target[s + d2] = target.get(s + d2, 0) + count
        layer = following
    (counts,) = layer.values()
    values = tuple(sorted(counts))
    return values, tuple(counts[v] for v in values)


def _prho(n: int, s: float, lower_tail: bool) -> float:
    """P(S >= s), or P(S < s) if ``lower_tail``: R's ``prho`` (AS 89), exact for
    n <= 9, otherwise the Edgeworth series."""
    from scipy import special

    pv = 0.0 if lower_tail else 1.0
    if s <= 0:
        return pv
    n3 = float(n)
    n3 *= (n3 * n3 - 1.0) / 3.0
    if s > n3:
        return 1 - pv
    if n <= EXACT_MAX_N:
        nfac = math.factorial(n)
        if s == n3:
            ifr = 1
        else:
            values, counts = _s_counts(n)
            ifr = sum(c for v, c in zip(values, counts, strict=True) if s <= v)
        return (nfac - ifr if lower_tail else ifr) / nfac
    c1, c2, c3, c4, c5, c6, c7, c8, c9, c10, c11, c12 = _EDGEWORTH
    y = float(n)
    b = 1 / y
    x = (6.0 * (s - 1) * b / (y * y - 1) - 1) * math.sqrt(y - 1)
    y = x * x
    u = (
        x
        * b
        * (
            c1
            + b * (c2 + c3 * b)
            + y
            * (
                -c4
                + b * (c5 + c6 * b)
                - y * b * (c7 + c8 * b - y * (c9 - c10 * b + y * b * (c11 - c12 * y)))
            )
        )
    )
    y = u / math.exp(y / 2.0)
    normal = float(special.ndtr(x) if lower_tail else special.ndtr(-x))
    pv = (-y if lower_tail else y) + normal
    return min(1.0, max(0.0, pv))


def _r_round(value: float) -> float:
    """R's ``round`` to a whole number (halves to even)."""
    return float(round(value))


def _pspearman(q: float, n: int, lower_tail: bool, exact: bool) -> float:
    """cor.test's ``pspearman``."""
    if n <= EDGEWORTH_MAX_N and exact:
        return _prho(n, _r_round(q) + 2 * lower_tail, lower_tail)
    from scipy import special

    den = (n * (n * n - 1)) / 6
    r = 1 - q / den
    with np.errstate(divide="ignore", invalid="ignore"):
        t = float(np.float64(r) / np.sqrt((1 - np.float64(r) ** 2) / (n - 2)))
    # pt(t, n - 2, lower.tail = !lower_tail)
    return float(special.stdtr(n - 2, -t) if lower_tail else special.stdtr(n - 2, t))


def ranks(values: FloatArray) -> FloatArray:
    """Midranks, 1-based (R's ``rank``)."""
    from scipy import stats

    return np.asarray(stats.rankdata(values, method="average"), dtype=np.float64)


def spearman(x: FloatArray, y: FloatArray) -> SpearmanResult:
    """Spearman rank correlation of complete pairs ``x``, ``y``."""
    status = _status(x, y)
    if status is not Status.RAN:
        return SpearmanResult(status)
    n = len(x)
    r = pearson_r(ranks(x), ranks(y))
    ties = len(np.unique(x)) < n or len(np.unique(y)) < n
    exact = not ties
    if ties or n > EDGEWORTH_MAX_N:
        method = PMethod.T
    elif n <= EXACT_MAX_N:
        method = PMethod.EXACT
    else:
        method = PMethod.EDGEWORTH
    nn = float(n)
    q = (nn**3 - nn) * (1 - r) / 6
    if q > (nn**3 - nn) / 6:
        p = _pspearman(q, n, lower_tail=False, exact=exact)
    else:
        p = _pspearman(q, n, lower_tail=True, exact=exact)
    p = min(2 * p, 1.0)
    if n >= SPEARMAN_CI_MIN_N:
        lo, hi = _fisher_ci(r, FIELLER_VARIANCE / (n - 3))
    else:
        lo, hi = math.nan, math.nan
    return SpearmanResult(status, r, q, p, method, lo, hi)


# --- Pairs and matrices ----------------------------------------------------------------


def correlation(x: npt.ArrayLike, y: npt.ArrayLike) -> CorrelationStats:
    """Pearson and Spearman correlation of ``x`` and ``y`` (rows with a missing value
    in either are left out)."""
    xs = np.asarray(x, dtype=np.float64).ravel()
    ys = np.asarray(y, dtype=np.float64).ravel()
    if len(xs) != len(ys):
        raise ValueError("x and y must have the same length")
    ok = ~np.isnan(xs) & ~np.isnan(ys)
    px, py = xs[ok], ys[ok]
    return CorrelationStats(len(px), pearson(px, py), spearman(px, py))


def correlation_matrix(
    columns: Sequence[npt.ArrayLike], listwise: bool = False
) -> list[MatrixEntry]:
    """Every pair (i, j), i < j, of ``columns`` (of equal length). Missing values are
    left out pair by pair, or, if ``listwise``, every row with any missing value first."""
    data = [np.asarray(c, dtype=np.float64).ravel() for c in columns]
    if len({len(c) for c in data}) > 1:
        raise ValueError("the columns must have the same length")
    if listwise and data:
        keep = np.all([~np.isnan(c) for c in data], axis=0)
        data = [c[keep] for c in data]
    return [
        MatrixEntry(i, j, correlation(data[i], data[j]))
        for i, j in combinations(range(len(data)), 2)
    ]
