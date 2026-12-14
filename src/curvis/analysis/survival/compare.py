"""Comparing survival curves: the log-rank (Mantel-Cox) and Gehan-Breslow-Wilcoxon
tests, the log-rank test for trend, hazard ratios, the ratio of median survival times
and pairwise comparisons.

Validated against R (validation/r/scripts/survival_comparison.R, whose header holds the
full definitions; decisions confirmed by the project owner on Dec 14, 2026). In short:

- Subjects with a missing time or event are left out; times that differ only by
  rounding are one time (:func:`merge_near_ties` on the pooled subjects compared).
- At each distinct event time, with n at risk and d events in all and n_g, d_g in group
  g, and a weight w (1 for log-rank, n for Gehan-Breslow-Wilcoxon):
  U_g = Σ w (d_g − n_g d / n) and the hypergeometric covariance
  V_gh = Σ w² d (n − d) / (n − 1) (n_g / n) (δ_gh − n_h / n), as R's ``survdiff``.
  Groups with a weighted expected count of 0 are left out; of the m left the first is
  dropped, and χ² = Uᵀ V⁻¹ U on m − 1 df.
- Trend (three or more groups): (sᵀU)² / (sᵀVs) on 1 df, scores 1, 2, 3 … in group
  order, with the log-rank U and V.
- Two groups: hazard ratios of the first to the second by Mantel-Haenszel
  (exp((O − E) / V), SE 1/√V) and by log-rank ((O_A/E_A) / (O_B/E_B), SE √(1/E_A + 1/E_B)),
  and the ratio of the medians with the CI exp(ln ratio ∓ z √(1/O_A + 1/O_B)).
- Three or more groups: every pair compared on its own subjects, the P values of each
  test adjusted by Holm or Bonferroni over the pairs that have a test.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from itertools import combinations

import numpy as np
import numpy.typing as npt

from curvis.analysis.survival.km import Z, check_survival_data, merge_near_ties, quantile_time

type FloatArray = npt.NDArray[np.float64]

LOGRANK = "Log-rank (Mantel-Cox) test"
GEHAN = "Gehan-Breslow-Wilcoxon test"
TREND = "Log-rank test for trend"
HR_MH = "Mantel-Haenszel"
HR_LOGRANK = "Log-rank"


class GroupError(ValueError):
    """A group's values cannot be used; ``group`` is its index."""

    def __init__(self, group: int, message: str) -> None:
        super().__init__(message)
        self.group = group


class Status(IntEnum):
    """Whether a test ran (the fixture's ``status``)."""

    RAN = 0
    NO_TEST = 1
    """No events, fewer than two groups with someone at risk at an event time, or no
    variance (every event at a time when everyone at risk has it)."""


class Weight(StrEnum):
    LOGRANK = "logrank"
    GEHAN = "gehan"


class Correction(StrEnum):
    HOLM = "holm"
    BONFERRONI = "bonferroni"
    NONE = "none"


@dataclass(frozen=True)
class CurveTest:
    """A log-rank-type test of k groups."""

    status: Status
    observed: FloatArray
    """Weighted observed events of each group (the events themselves for log-rank)."""
    expected: FloatArray
    """Weighted expected events of each group under the null hypothesis."""
    u: FloatArray
    var: FloatArray
    """k × k covariance matrix of ``u``."""
    chisq: float
    df: float
    p: float


@dataclass(frozen=True)
class Ratio:
    """An estimate with its 95% confidence interval (NaN when there is none)."""

    estimate: float
    lower: float
    upper: float

    @classmethod
    def none(cls) -> Ratio:
        return cls(math.nan, math.nan, math.nan)

    @property
    def defined(self) -> bool:
        return not math.isnan(self.estimate)

    def reciprocal(self) -> Ratio:
        """The ratio the other way round, with its limits swapped."""
        with np.errstate(divide="ignore"):
            return Ratio(
                *(float(np.float64(1.0) / v) for v in (self.estimate, self.upper, self.lower))
            )


@dataclass(frozen=True)
class TwoGroups:
    """Hazard ratios and the ratio of medians of group A (first) to group B (second)."""

    hr_mh: Ratio
    hr_logrank: Ratio
    median_ratio: Ratio


@dataclass(frozen=True)
class Comparison:
    """Everything for one set of groups."""

    n: tuple[int, ...]
    n_events: tuple[int, ...]
    median: tuple[float, ...]
    logrank: CurveTest
    gehan: CurveTest
    trend_chisq: float
    trend_p: float
    two: TwoGroups | None
    """Only for exactly two groups."""

    @property
    def k(self) -> int:
        return len(self.n)


@dataclass(frozen=True)
class PairComparison:
    i: int
    j: int
    comparison: Comparison


@dataclass(frozen=True)
class SurvivalComparison:
    """The comparison of all groups and, for three or more, of every pair."""

    all: Comparison
    pairs: tuple[PairComparison, ...]

    def adjusted(self, weight: Weight, correction: Correction) -> list[float]:
        """The pairs' P values of one test, adjusted (NaN where a pair has no test)."""
        p = [
            (pc.comparison.logrank if weight is Weight.LOGRANK else pc.comparison.gehan).p
            for pc in self.pairs
        ]
        return adjust(p, correction)


def _chisq_sf(x: float, df: float) -> float:
    from scipy import special

    return float(special.chdtrc(df, x))


def adjust(p: Sequence[float], correction: Correction) -> list[float]:
    """R's ``p.adjust`` (Holm or Bonferroni): NaN values stay NaN and do not count."""
    values = np.asarray(p, dtype=np.float64)
    out = values.copy()
    ok = ~np.isnan(values)
    m = int(ok.sum())
    if correction is Correction.NONE or m == 0:
        return [float(v) for v in out]
    kept = values[ok]
    if correction is Correction.BONFERRONI:
        out[ok] = np.minimum(1.0, m * kept)
    else:
        order = np.argsort(kept, kind="stable")
        scaled = (m - np.arange(m)) * kept[order]
        adjusted = np.empty(m)
        adjusted[order] = np.minimum(1.0, np.maximum.accumulate(scaled))
        out[ok] = adjusted
    return [float(v) for v in out]


def _clean(
    times: Sequence[npt.ArrayLike], events: Sequence[npt.ArrayLike]
) -> tuple[list[FloatArray], list[FloatArray]]:
    if len(times) != len(events):
        raise ValueError("Each group needs a Time and an Event column.")
    ts: list[FloatArray] = []
    es: list[FloatArray] = []
    for g, (t_in, e_in) in enumerate(zip(times, events, strict=True)):
        t = np.asarray(t_in, dtype=np.float64)
        e = np.asarray(e_in, dtype=np.float64)
        problem = check_survival_data(t, e)
        if problem is not None:
            raise GroupError(g, problem)
        keep = ~np.isnan(t) & ~np.isnan(e)
        if not keep.any():
            raise GroupError(g, "No subject has both a time and an event.")
        ts.append(t[keep])
        es.append(e[keep])
    return ts, es


def _last_sum(x: FloatArray) -> FloatArray:
    """Column sums added in time order, as survdiff does (so symmetric data give exact 0)."""
    if len(x) == 0:
        return np.zeros(x.shape[1])
    total: FloatArray = np.cumsum(x, axis=0)[-1]
    return total


@dataclass(frozen=True)
class RiskSets:
    """At each distinct event time of pooled subjects: the number at risk (``n_g``) and
    the events (``d_g``) of each group, one row per time."""

    n_g: FloatArray
    d_g: FloatArray


def risk_sets(time: FloatArray, event: FloatArray, group: npt.NDArray[np.intp], k: int) -> RiskSets:
    """The risk sets of pooled subjects (missing values already left out), with times
    that differ only by rounding merged."""
    t = merge_near_ties(time)
    is_event = event == 1
    times = np.unique(t[is_event])
    m = len(times)
    n_g = np.empty((m, k))
    d_g = np.empty((m, k))
    for g in range(k):
        in_g = group == g
        tg = np.sort(t[in_g])
        n_g[:, g] = len(tg) - np.searchsorted(tg, times, side="left")
        d_g[:, g] = np.bincount(np.searchsorted(times, t[in_g & is_event]), minlength=m)
    return RiskSets(n_g, d_g)


def curve_test(sets: RiskSets, weight: Weight) -> CurveTest:
    """A weighted log-rank test of the groups of ``sets``."""
    n_g, d_g = sets.n_g, sets.d_g
    m, k = n_g.shape
    nan = math.nan
    if m == 0:
        zero = np.zeros(k)
        return CurveTest(Status.NO_TEST, zero, zero, zero, np.zeros((k, k)), nan, nan, nan)
    n = n_g.sum(axis=1)
    d = d_g.sum(axis=1)
    w = np.ones(m) if weight is Weight.LOGRANK else n
    obs = _last_sum(w[:, None] * d_g)
    expected = _last_sum(w[:, None] * n_g * d[:, None] / n[:, None])
    u = obs - expected
    multi = n > 1
    f = np.zeros(m)
    f[multi] = w[multi] ** 2 * d[multi] * (n[multi] - d[multi]) / (n[multi] - 1)
    p = n_g / n[:, None]
    var = np.diag(_last_sum(f[:, None] * p)) - (p * f[:, None]).T @ p
    keep = expected > 0
    if keep.sum() < 2:
        return CurveTest(Status.NO_TEST, obs, expected, u, var, nan, nan, nan)
    u_r = u[keep][1:]
    v_r = var[np.ix_(keep, keep)][1:, 1:]
    if not np.any(v_r):
        return CurveTest(Status.NO_TEST, obs, expected, u, var, nan, nan, nan)
    chisq = float(np.sum(np.linalg.solve(v_r, u_r) * u_r))
    df = float(keep.sum() - 1)
    return CurveTest(Status.RAN, obs, expected, u, var, chisq, df, _chisq_sf(chisq, df))


def _ci(log_estimate: float, se: float) -> Ratio:
    return Ratio(
        math.exp(log_estimate), math.exp(log_estimate - Z * se), math.exp(log_estimate + Z * se)
    )


def _two_groups(lr: CurveTest, n_events: Sequence[int], medians: Sequence[float]) -> TwoGroups:
    hr_mh = hr_lr = median_ratio = Ratio.none()
    if lr.status is Status.RAN:
        v = float(lr.var[0, 0])
        o_a, o_b = float(lr.observed[0]), float(lr.observed[1])
        e_a, e_b = float(lr.expected[0]), float(lr.expected[1])
        hr_mh = _ci((o_a - e_a) / v, 1 / math.sqrt(v))
        if o_a > 0 and o_b > 0 and e_a > 0 and e_b > 0:
            hr_lr = _ci(math.log((o_a / e_a) / (o_b / e_b)), math.sqrt(1 / e_a + 1 / e_b))
    m_a, m_b = medians
    if math.isfinite(m_a) and math.isfinite(m_b) and m_a > 0 and m_b > 0:
        median_ratio = _ci(math.log(m_a / m_b), math.sqrt(1 / n_events[0] + 1 / n_events[1]))
    return TwoGroups(hr_mh, hr_lr, median_ratio)


def median_survival(time: FloatArray, event: FloatArray) -> float:
    """The Kaplan-Meier median of one group, as :func:`~curvis.analysis.survival.km.kaplan_meier`
    gives it (without the rest of the estimate, which the comparison does not need)."""
    t = merge_near_ties(time)
    times, inverse = np.unique(t, return_inverse=True)
    n_event = np.bincount(inverse, weights=event, minlength=len(times))
    n_at = np.bincount(inverse, minlength=len(times))
    n_risk = len(t) - np.concatenate(([0], np.cumsum(n_at)[:-1]))
    survival = np.cumprod(1.0 - n_event / n_risk)
    return quantile_time(np.concatenate(([0.0], times)), np.concatenate(([0.0], 1 - survival)), 0.5)


def _compare(
    times: Sequence[FloatArray], events: Sequence[FloatArray], medians: Sequence[float]
) -> Comparison:
    k = len(times)
    time = np.concatenate(times)
    event = np.concatenate(events)
    group = np.repeat(np.arange(k), [len(t) for t in times])
    sets = risk_sets(time, event, group, k)
    lr = curve_test(sets, Weight.LOGRANK)
    gehan = curve_test(sets, Weight.GEHAN)
    trend_chisq = trend_p = math.nan
    if k >= 3 and lr.status is Status.RAN:
        s = np.arange(1, k + 1, dtype=np.float64)
        den = float(s @ lr.var @ s)
        if den > 0:
            trend_chisq = float(np.dot(s, lr.u)) ** 2 / den
            trend_p = _chisq_sf(trend_chisq, 1.0)
    n_events = tuple(int(e.sum()) for e in events)
    return Comparison(
        n=tuple(len(t) for t in times),
        n_events=n_events,
        median=tuple(medians),
        logrank=lr,
        gehan=gehan,
        trend_chisq=trend_chisq,
        trend_p=trend_p,
        two=_two_groups(lr, n_events, medians) if k == 2 else None,
    )


def compare_survival(
    times: Sequence[npt.ArrayLike], events: Sequence[npt.ArrayLike]
) -> SurvivalComparison:
    """Compare the survival of two or more groups (one Time and one Event array each).

    Raises ``ValueError`` if there are fewer than two groups, and :class:`GroupError` if a
    value is invalid or a group has no subject with both a time and an event.
    """
    if len(times) < 2:
        raise ValueError("Comparing survival curves needs at least two groups.")
    ts, es = _clean(times, events)
    medians = [median_survival(t, e) for t, e in zip(ts, es, strict=True)]
    pairs: tuple[PairComparison, ...] = ()
    if len(ts) >= 3:
        pairs = tuple(
            PairComparison(i, j, _compare([ts[i], ts[j]], [es[i], es[j]], [medians[i], medians[j]]))
            for i, j in combinations(range(len(ts)), 2)
        )
    return SurvivalComparison(_compare(ts, es, medians), pairs)
