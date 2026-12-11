"""Normality tests of one group's values: Shapiro-Wilk, D'Agostino-Pearson omnibus K²,
Anderson-Darling, and Kolmogorov-Smirnov with the Lilliefors P value.

Validated against R (validation/r/scripts/normality.R), whose header holds the full
definitions; in short:

- Missing values are left out. A test that cannot run has a :class:`Status` and NaN
  for its numbers: too few values (below 3, 20, 8 and 5), too many (Shapiro-Wilk above
  5000), or all values equal (checked after the count).
- Shapiro-Wilk: Royston's algorithm AS R94, ported from R's ``swilk.c`` in double
  precision. Data with a range below 1e-10 (which R's ``shapiro.test`` refuses) are
  standardized first; W and P do not depend on scale.
- D'Agostino-Pearson: K² = z_skew² + z_kurt² (D'Agostino 1970; Anscombe and Glynn 1983,
  with a sign-preserving cube root), P = exp(-K² / 2), the chi-square upper tail with
  2 df. As ``fBasics::dagoTest``, from 20 values.
- Anderson-Darling: as ``nortest::ad.test`` (standardized with the sample SD; P from
  Stephens' modified statistic).
- Kolmogorov-Smirnov: as ``nortest::lillie.test`` (P from Dallal and Wilkinson, above
  0.1 from Stephens' modified statistic).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.samples import FloatArray, mean, present


class Status(IntEnum):
    """Whether a test ran (the fixture's ``*_status``)."""

    RAN = 0
    TOO_FEW = 1
    TOO_MANY = 2
    CONSTANT = 3


SW_MIN, SW_MAX = 3, 5000
DP_MIN = 20
AD_MIN = 8
KS_MIN = 5

SHAPIRO_WILK = "Shapiro-Wilk"
DAGOSTINO_PEARSON = "D'Agostino-Pearson omnibus"
ANDERSON_DARLING = "Anderson-Darling"
KOLMOGOROV_SMIRNOV = "Kolmogorov-Smirnov (Lilliefors P value)"


@dataclass(frozen=True)
class TestResult:
    """One normality test of one group."""

    name: str
    status: Status
    statistic: float
    """W, K², A² or D; NaN when the test did not run."""
    p_value: float
    min_n: int
    max_n: int | None = None

    @property
    def ran(self) -> bool:
        return self.status is Status.RAN


@dataclass(frozen=True)
class DagostinoResult(TestResult):
    skew_z: float = math.nan
    kurt_z: float = math.nan


@dataclass(frozen=True)
class NormalityStats:
    """The four tests of one group's values."""

    n: int
    shapiro_wilk: TestResult
    dagostino_pearson: DagostinoResult
    anderson_darling: TestResult
    kolmogorov_smirnov: TestResult

    @property
    def tests(self) -> tuple[TestResult, ...]:
        return (
            self.shapiro_wilk,
            self.dagostino_pearson,
            self.anderson_darling,
            self.kolmogorov_smirnov,
        )


def _status(x: FloatArray, min_n: int, max_n: int | None = None) -> Status:
    n = len(x)
    if n < min_n:
        return Status.TOO_FEW
    if max_n is not None and n > max_n:
        return Status.TOO_MANY
    if np.max(x) == np.min(x):
        return Status.CONSTANT
    return Status.RAN


def _sd(x: FloatArray) -> float:
    """The sample SD (n - 1), with the refined mean."""
    m = mean(x)
    return math.sqrt(float(np.sum((x - m) ** 2)) / (len(x) - 1))


def normality(values: npt.ArrayLike) -> NormalityStats:
    """The four normality tests of ``values`` (missing values left out)."""
    x = np.sort(present(values))
    return NormalityStats(
        len(x), shapiro_wilk(x), dagostino_pearson(x), anderson_darling(x), lilliefors(x)
    )


# --- Shapiro-Wilk ------------------------------------------------------------------

_SMALL = 1e-19
_G = (-2.273, 0.459)
_C1 = (0.0, 0.221157, -0.147981, -2.07119, 4.434685, -2.706056)
_C2 = (0.0, 0.042981, -0.293762, -1.752461, 5.682633, -3.582633)
_C3 = (0.544, -0.39978, 0.025054, -6.714e-4)
_C4 = (1.3822, -0.77857, 0.062767, -0.0020322)
_C5 = (-1.5861, -0.31082, -0.083751, 0.0038915)
_C6 = (-0.4803, -0.082676, 0.0030302)


def _poly(c: Sequence[float], x: float) -> float:
    """swilk.c's poly(): c[0] + c[1] x + ... in its order of operations."""
    result = c[0]
    if len(c) > 1:
        p = x * c[-1]
        for j in range(len(c) - 2, 0, -1):
            p = (p + c[j]) * x
        result += p
    return result


def _swilk_coefficients(n: int) -> list[float]:
    """a[1..n/2] of swilk.c (index 0 unused)."""
    from scipy.special import ndtri

    nn2 = n // 2
    a = [0.0] * (nn2 + 1)
    if n == 3:
        a[1] = math.sqrt(0.5)
        return a
    an25 = n + 0.25
    m = ndtri((np.arange(1, nn2 + 1) - 0.375) / an25)
    summ2 = 0.0
    for i in range(1, nn2 + 1):
        a[i] = float(m[i - 1])
        summ2 += a[i] * a[i]
    summ2 *= 2.0
    ssumm2 = math.sqrt(summ2)
    rsn = 1.0 / math.sqrt(n)
    a1 = _poly(_C1, rsn) - a[1] / ssumm2
    if n > 5:
        i1 = 3
        a2 = -a[2] / ssumm2 + _poly(_C2, rsn)
        fac = math.sqrt(
            (summ2 - 2.0 * (a[1] * a[1]) - 2.0 * (a[2] * a[2]))
            / (1.0 - 2.0 * (a1 * a1) - 2.0 * (a2 * a2))
        )
        a[2] = a2
    else:
        i1 = 2
        fac = math.sqrt((summ2 - 2.0 * (a[1] * a[1])) / (1.0 - 2.0 * (a1 * a1)))
    a[1] = a1
    for i in range(i1, nn2 + 1):
        a[i] /= -fac
    return a


def _swilk(x: FloatArray) -> tuple[float, float]:
    """W and P of the sorted values ``x`` (3 to 5000, range > 0), as R's swilk.c."""
    from scipy.special import ndtr

    n = len(x)
    a_half = _swilk_coefficients(n)
    rng = float(x[-1] - x[0])
    # The coefficients of all n values in sorted order: -a[1], -a[2], ..., +a[2], +a[1]
    # (0 for the middle value of an odd n).
    half = np.asarray(a_half[1:], dtype=np.float64)
    middle = [0.0] if n % 2 else []
    coef = np.concatenate([-half, middle, half[::-1]])
    # swilk.c accumulates sa (from the coefficients) and sx in its loop order.
    sa = 0.0
    for c in coef:
        sa += c
    xs = x / rng
    sx = 0.0
    for v in xs:
        sx += float(v)
    sa /= n
    sx /= n
    asa = coef - sa
    xsx = xs - sx
    ssa = ssx = sax = 0.0
    for i in range(n):
        ssa += float(asa[i] * asa[i])
        ssx += float(xsx[i] * xsx[i])
        sax += float(asa[i] * xsx[i])
    ssassx = math.sqrt(ssa * ssx)
    w1 = (ssassx - sax) * (ssassx + sax) / (ssa * ssx)
    w = 1.0 - w1
    if n == 3:
        pi6 = 1.90985931710274
        stqr = 1.04719755119660
        return w, max(0.0, pi6 * (math.asin(math.sqrt(w)) - stqr))
    y = math.log(w1)
    lx = math.log(n)
    if n <= 11:
        gamma = _poly(_G, n)
        if y >= gamma:
            return w, 1e-99
        y = -math.log(gamma - y)
        m = _poly(_C3, n)
        s = math.exp(_poly(_C4, n))
    else:
        m = _poly(_C5, lx)
        s = math.exp(_poly(_C6, lx))
    return w, float(ndtr(-(y - m) / s))


def shapiro_wilk(values: npt.ArrayLike) -> TestResult:
    x = np.sort(present(values))
    status = _status(x, SW_MIN, SW_MAX)
    if status is not Status.RAN:
        return TestResult(SHAPIRO_WILK, status, math.nan, math.nan, SW_MIN, SW_MAX)
    rng = float(x[-1] - x[0])
    if rng < 1e-10:
        # R refuses such data; the test does not depend on scale (module docstring).
        x = (x - mean(x)) / _sd(x)
        rng = float(x[-1] - x[0])
    if rng < 1:
        x = x / rng  # as shapiro.test, before swilk.c
    w, p = _swilk(x)
    return TestResult(SHAPIRO_WILK, status, w, p, SW_MIN, SW_MAX)


# --- D'Agostino-Pearson ------------------------------------------------------------


def dagostino_pearson(values: npt.ArrayLike) -> DagostinoResult:
    x = present(values)
    status = _status(x, DP_MIN)
    if status is not Status.RAN:
        return DagostinoResult(DAGOSTINO_PEARSON, status, math.nan, math.nan, DP_MIN)
    n = float(len(x))
    d = x - mean(x)
    m2 = mean(d**2)
    b1 = mean(d**3) / m2**1.5
    b2 = mean(d**4) / m2**2
    # Skewness (D'Agostino 1970).
    y = b1 * math.sqrt((n + 1) * (n + 3) / (6 * (n - 2)))
    beta2 = 3 * (n**2 + 27 * n - 70) * (n + 1) * (n + 3) / ((n - 2) * (n + 5) * (n + 7) * (n + 9))
    w2 = math.sqrt(2 * (beta2 - 1)) - 1
    delta = 1 / math.sqrt(math.log(math.sqrt(w2)))
    alpha = math.sqrt(2 / (w2 - 1))
    skew_z = delta * math.log(y / alpha + math.sqrt((y / alpha) ** 2 + 1))
    # Kurtosis (Anscombe and Glynn 1983).
    mean_b2 = 3 * (n - 1) / (n + 1)
    var_b2 = 24 * n * (n - 2) * (n - 3) / ((n + 1) ** 2 * (n + 3) * (n + 5))
    u = (b2 - mean_b2) / math.sqrt(var_b2)
    beta1 = (
        6
        * (n**2 - 5 * n + 2)
        / ((n + 7) * (n + 9))
        * math.sqrt(6 * (n + 3) * (n + 5) / (n * (n - 2) * (n - 3)))
    )
    a = 6 + 8 / beta1 * (2 / beta1 + math.sqrt(1 + 4 / beta1**2))
    base = (1 - 2 / a) / (1 + u * math.sqrt(2 / (a - 4)))
    root = math.copysign(abs(base) ** (1 / 3), base)
    kurt_z = (1 - 2 / (9 * a) - root) / math.sqrt(2 / (9 * a))
    k2 = skew_z**2 + kurt_z**2
    return DagostinoResult(
        DAGOSTINO_PEARSON, status, k2, math.exp(-k2 / 2), DP_MIN, None, skew_z, kurt_z
    )


# --- Anderson-Darling --------------------------------------------------------------


def anderson_darling(values: npt.ArrayLike) -> TestResult:
    from scipy.special import log_ndtr

    x = np.sort(present(values))
    status = _status(x, AD_MIN)
    if status is not Status.RAN:
        return TestResult(ANDERSON_DARLING, status, math.nan, math.nan, AD_MIN)
    n = len(x)
    z = (x - mean(x)) / _sd(x)
    i = np.arange(1, n + 1)
    h = (2 * i - 1) * (log_ndtr(z) + log_ndtr(-z)[::-1])
    a = -n - mean(h)
    aa = (1 + 0.75 / n + 2.25 / n**2) * a
    if aa < 0.2:
        p = 1 - math.exp(-13.436 + 101.14 * aa - 223.73 * aa**2)
    elif aa < 0.34:
        p = 1 - math.exp(-8.318 + 42.796 * aa - 59.938 * aa**2)
    elif aa < 0.6:
        p = math.exp(0.9177 - 4.279 * aa - 1.38 * aa**2)
    elif aa < 10:
        p = math.exp(1.2937 - 5.709 * aa + 0.0186 * aa**2)
    else:
        p = 3.7e-24
    return TestResult(ANDERSON_DARLING, status, a, p, AD_MIN)


# --- Kolmogorov-Smirnov (Lilliefors) -----------------------------------------------

_KS_POLY_1 = (2.76773, -19.828315, 80.709644, -138.55152, 81.218052)
_KS_POLY_2 = (-4.901232, 40.662806, -97.490286, 94.029866, -32.355711)
_KS_POLY_3 = (6.198765, -19.558097, 23.186922, -12.234627, 2.423045)


def _stephens(c: Sequence[float], kk: float) -> float:
    """nortest's c0 + c1 kk + c2 kk^2 + c3 kk^3 + c4 kk^4, term by term as R adds them."""
    return c[0] + c[1] * kk + c[2] * kk**2 + c[3] * kk**3 + c[4] * kk**4


def lilliefors(values: npt.ArrayLike) -> TestResult:
    from scipy.special import ndtr

    x = np.sort(present(values))
    status = _status(x, KS_MIN)
    if status is not Status.RAN:
        return TestResult(KOLMOGOROV_SMIRNOV, status, math.nan, math.nan, KS_MIN)
    n = len(x)
    p_norm = ndtr((x - mean(x)) / _sd(x))
    i = np.arange(1, n + 1)
    k = float(max(np.max(i / n - p_norm), np.max(p_norm - (i - 1) / n)))
    if n <= 100:
        kd, nd = k, float(n)
    else:
        kd, nd = k * (n / 100) ** 0.49, 100.0
    p = math.exp(
        -7.01256 * kd**2 * (nd + 2.78019)
        + 2.99587 * kd * math.sqrt(nd + 2.78019)
        - 0.122119
        + 0.974598 / math.sqrt(nd)
        + 1.67997 / nd
    )
    if p > 0.1:
        kk = (math.sqrt(n) - 0.01 + 0.85 / math.sqrt(n)) * k
        if kk <= 0.302:
            p = 1.0
        elif kk <= 0.5:
            p = _stephens(_KS_POLY_1, kk)
        elif kk <= 0.9:
            p = _stephens(_KS_POLY_2, kk)
        elif kk <= 1.31:
            p = _stephens(_KS_POLY_3, kk)
        else:
            p = 0.0
    return TestResult(KOLMOGOROV_SMIRNOV, status, k, p, KS_MIN)
