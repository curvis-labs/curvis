"""Friedman test for matched treatments (rows are subjects), and Dunn's multiple
comparisons test after it, Holm-adjusted.

Validated against R (validation/r/scripts/friedman.R): ``friedman.test``,
``PMCMRplus::frdAllPairsSiegelTest`` and ``frdManyOneDemsarTest``, and
``p.adjust(method = "holm")``.

- A row with no values is ignored; a row with some but not all values is an incomplete
  subject and is left out (listwise), as for repeated-measures ANOVA.
- The values of each subject are ranked within the subject (ties get midranks).
  Q = 12 sum_j (R_j - n (k + 1) / 2)^2 / (n k (k + 1) - C / (k - 1)), with R_j the rank
  sums and C = sum(t^3 - t) over the ties within subjects, on k - 1 df; P is the upper
  tail of chi-square (an approximation; there is no exact P value). With every subject's
  values tied, Q and P are not defined (NaN).
- Dunn's z for treatments i < j is (Rbar_j - Rbar_i) / sqrt(k (k + 1) / (6 n)), with no
  tie correction (as GraphPad Prism), P = 2 P(Z >= |z|).
- Holm: over all k (k - 1) / 2 pairs, or over the k - 1 comparisons with the control.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.anova import holm_adjust, pairs
from curvis.analysis.compare.kruskal import DUNN, DunnComparison
from curvis.analysis.compare.rm_anova import complete_rows
from curvis.analysis.compare.samples import FloatArray

METHOD = "Friedman test"
__all__ = ["DUNN", "METHOD", "DunnComparison", "FriedmanStats", "dunn", "friedman"]


@dataclass(frozen=True)
class FriedmanStats:
    values: FloatArray
    """The complete subjects: an n x k matrix."""
    n_incomplete: int
    rank_sums: FloatArray
    q: float
    p_value: float
    ties: bool
    """True when values are tied within a subject."""

    @property
    def n_subjects(self) -> int:
        return int(self.values.shape[0])

    @property
    def k(self) -> int:
        return int(self.values.shape[1])

    @property
    def df(self) -> int:
        return self.k - 1

    @property
    def mean_ranks(self) -> FloatArray:
        return np.asarray(self.rank_sums / self.n_subjects, dtype=np.float64)

    @property
    def medians(self) -> FloatArray:
        return np.asarray(np.median(self.values, axis=0), dtype=np.float64)

    @property
    def defined(self) -> bool:
        """False when every subject's values are tied (Q and P are NaN)."""
        return not math.isnan(self.q)


def friedman(treatments: Sequence[npt.ArrayLike]) -> FriedmanStats:
    """Friedman test of ``treatments`` (equal-length columns; row i is subject i).
    Needs at least two treatments and two complete subjects."""
    from scipy import special, stats

    if len(treatments) < 2:
        raise ValueError("the Friedman test needs at least two treatments")
    y, incomplete = complete_rows(treatments)
    n, k = y.shape
    if n < 2:
        raise ValueError("the Friedman test needs at least two complete subjects")
    ranks = stats.rankdata(y, axis=1)
    rank_sums = np.asarray(np.sum(ranks, axis=0), dtype=np.float64)
    # sum(t^3 - t) over the groups of tied values: each of a group's t values has
    # max rank - min rank + 1 = t, and t values of t^2 - 1 make t^3 - t.
    sizes = stats.rankdata(y, method="max", axis=1) - stats.rankdata(y, method="min", axis=1) + 1
    tie_sum = float(np.sum(sizes**2 - 1))
    denominator = n * k * (k + 1) - tie_sum / (k - 1)
    if denominator > 0:
        q = 12 * float(np.sum((rank_sums - n * (k + 1) / 2) ** 2)) / denominator
        p = float(special.chdtrc(k - 1, q))
    else:
        q = p = math.nan
    return FriedmanStats(y, incomplete, rank_sums, q, p, tie_sum > 0)


def dunn(fr: FriedmanStats, control: int | None = None) -> list[DunnComparison]:
    """Dunn's test after the Friedman test, of all pairs (``control`` None) or of each
    treatment against ``control``, Holm-adjusted over the comparisons made. Against a
    control, i is the control and j the other treatment, in treatment order."""
    from scipy import special

    k = fr.k
    if control is None:
        chosen = pairs(k)
    else:
        if not 0 <= control < k:
            raise ValueError(f"control {control} is not a treatment")
        chosen = [(control, g) for g in range(k) if g != control]
    se = math.sqrt(k * (k + 1) / (6 * fr.n_subjects))
    mean_ranks = fr.mean_ranks
    rows: list[tuple[int, int, float, float, float]] = []
    for i, j in chosen:
        diff = float(mean_ranks[j] - mean_ranks[i])
        z = diff / se
        rows.append((i, j, diff, z, float(2 * special.ndtr(-abs(z)))))
    adjusted = holm_adjust([r[4] for r in rows])
    return [
        DunnComparison(i, j, diff, z, p, adj)
        for (i, j, diff, z, p), adj in zip(rows, adjusted, strict=True)
    ]
