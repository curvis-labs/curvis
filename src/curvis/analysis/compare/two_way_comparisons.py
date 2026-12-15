"""Multiple comparisons of the cell means after two-way ANOVA (simple effects).

Validated against R (validation/r/scripts/two_way_comparisons.R): ``emmeans::contrast``
with ``adjust = "sidak"`` and ``"bonferroni"``, ``ptukey`` and ``multcomp::glht``; Tukey
and Dunnett P values are the exact integrals of ``distributions``.

- ``compare``: ``"within_b"`` compares the levels of factor A (the series) within each
  level of B (each category), one family per category; ``"within_a"`` compares the
  levels of B within each level of A; ``"all_cells"`` compares every cell with every
  other, one family, cells numbered A-major (cell (i, j) = i b + j).
- ``type``: ``"pairs"`` (g, h), g < h, difference mean_h - mean_g; or ``"control"``,
  the control level c against every other level h, difference mean_h - mean_c.
- Pooled error: SE = sqrt(MS_residual (1/n_g + 1/n_h)), t = difference / SE on the
  residual df of the full model. After repeated-measures two-way ANOVA
  (:mod:`curvis.analysis.compare.two_way_rm_anova`) each pair of cells has its own
  pooled error and df; :func:`compare_cells` takes them from a function.
- Corrections, with k the means of a family and m its comparisons (or, with
  ``one_family``, all comparisons): Tukey (studentized range of k means, Tukey-Kramer),
  Dunnett (each family's comparisons against its control), Šídák 1 - (1 - p)^m and
  Bonferroni min(1, m p), each with its simultaneous 95% CI.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.anova import CONFIDENCE, pairs
from curvis.analysis.compare.two_way_anova import TwoWayStats

type Compare = Literal["within_b", "within_a", "all_cells"]
type ComparisonType = Literal["pairs", "control"]
type Correction = Literal["tukey", "dunnett", "sidak", "bonferroni"]

COMPARES: tuple[Compare, ...] = ("within_b", "within_a", "all_cells")
CORRECTIONS: tuple[Correction, ...] = ("tukey", "dunnett", "sidak", "bonferroni")

METHOD_NAMES: dict[Correction, str] = {
    "tukey": "Tukey's multiple comparisons test",
    "dunnett": "Dunnett's multiple comparisons test",
    "sidak": "Šídák's multiple comparisons test",
    "bonferroni": "Bonferroni's multiple comparisons test",
}


@dataclass(frozen=True)
class CellComparison:
    """Level ``j`` against level ``i`` (difference mean_j - mean_i) within family ``by``.

    For ``within_b`` and ``within_a``, ``i`` and ``j`` are levels of the compared
    factor and ``by`` is the level of the other factor; for ``all_cells`` they are flat
    cell indices (A-major) and ``by`` is -1.
    """

    by: int
    i: int
    j: int
    difference: float
    se: float
    t: float
    p_value: float
    ci_lower: float = math.nan
    ci_upper: float = math.nan
    df: float = math.nan


@dataclass(frozen=True)
class CellComparisons:
    compare: Compare
    type: ComparisonType
    correction: Correction
    one_family: bool
    control: int
    comparisons_per_family: int
    """m used by Šídák and Bonferroni: per family, or all of them with one family."""
    df: float
    """The df of every comparison when they share one (ordinary two-way ANOVA); after
    repeated measures each row has its own (:attr:`CellComparison.df`)."""
    rows: tuple[CellComparison, ...]

    @property
    def method(self) -> str:
        return METHOD_NAMES[self.correction]


def allowed(
    type_: ComparisonType,
    correction: Correction,
    compare: Compare,
    one_family: bool,
    repeated: bool = False,
) -> str | None:
    """Why this combination is not offered, or None. ``repeated``: after
    repeated-measures ANOVA, where the comparisons of all cells mix error terms."""
    if correction == "tukey" and type_ != "pairs":
        return "Tukey's test compares all pairs."
    if correction == "dunnett" and type_ != "control":
        return "Dunnett's test compares each group with a control."
    if one_family and compare == "all_cells":
        return "Comparisons between all cells are already one family."
    if one_family and correction not in ("sidak", "bonferroni"):
        return "One family for all comparisons needs Šídák or Bonferroni."
    if repeated and compare == "all_cells" and correction not in ("sidak", "bonferroni"):
        return "With repeated measures, comparing all cells needs Šídák or Bonferroni."
    return None


def _families(a: int, b: int, compare: Compare) -> list[tuple[int, list[tuple[int, int]]]]:
    """(by, [(i, j) cell of each compared level]) for each family."""
    if compare == "within_b":
        return [(j, [(i, j) for i in range(a)]) for j in range(b)]
    if compare == "within_a":
        return [(i, [(i, j) for j in range(b)]) for i in range(a)]
    if compare == "all_cells":
        return [(-1, [(i, j) for i in range(a) for j in range(b)])]
    raise ValueError(f"no comparison {compare!r}")


type PairError = Callable[[tuple[int, int], tuple[int, int]], tuple[float, float]]
"""(SE, df) of the difference between two cells (i, j); SE 0 when undefined."""


def two_way_comparisons(
    stats: TwoWayStats,
    compare: Compare,
    type_: ComparisonType = "pairs",
    correction: Correction | None = None,
    control: int = -1,
    one_family: bool = False,
) -> CellComparisons:
    """Multiple comparisons of the cell means of ``stats`` on the pooled error."""
    ms_r = stats.ms_residual
    df = stats.df_residual
    cells = stats.cells

    def error(g: tuple[int, int], h: tuple[int, int]) -> tuple[float, float]:
        return math.sqrt(ms_r * (1 / cells[g[0]][g[1]].n + 1 / cells[h[0]][h[1]].n)), df

    return compare_cells(
        stats.cell_means,
        stats.n,
        error,
        compare,
        type_,
        correction,
        control,
        one_family,
        shared_df=df,
    )


def compare_cells(
    means: npt.NDArray[np.float64],
    n: npt.NDArray[np.int64],
    error: PairError,
    compare: Compare,
    type_: ComparisonType = "pairs",
    correction: Correction | None = None,
    control: int = -1,
    one_family: bool = False,
    *,
    repeated: bool = False,
    shared_df: float = math.nan,
) -> CellComparisons:
    """Multiple comparisons of the cell ``means`` (a x b, with counts ``n``), each pair
    on the SE and df ``error`` gives. Tukey and Dunnett need one df per family."""
    from scipy import special

    from curvis.analysis.compare.distributions import (
        dunnett_critical,
        dunnett_sf,
        studentized_range_critical,
        studentized_range_sf,
    )

    if correction is None:
        if repeated and compare == "all_cells":
            correction = "sidak"
        else:
            correction = "tukey" if type_ == "pairs" else "dunnett"
    reason = allowed(type_, correction, compare, one_family, repeated)
    if reason is not None:
        raise ValueError(reason)
    a, b = means.shape
    families = _families(a, b, compare)
    k = len(families[0][1])
    if type_ == "control":
        if not 0 <= control < k:
            raise ValueError(f"control {control} does not exist")
        level_pairs = [(control, h) for h in range(k) if h != control]
    else:
        control = -1
        level_pairs = pairs(k)
    m_family = len(level_pairs)
    m = m_family * len(families) if one_family else m_family
    alpha = 1 - CONFIDENCE
    crit_cache: dict[float, float] = {}

    def t_crit(df: float) -> float:
        if df not in crit_cache:
            if correction == "tukey":
                crit_cache[df] = studentized_range_critical(alpha, k, df) / math.sqrt(2)
            elif correction == "sidak":
                alpha_m = -math.expm1(math.log1p(-alpha) / m)
                crit_cache[df] = float(special.stdtrit(df, 1 - alpha_m / 2))
            else:
                crit_cache[df] = float(special.stdtrit(df, 1 - alpha / (2 * m)))
        return crit_cache[df]

    rows: list[CellComparison] = []
    for by, members in families:
        errors = [error(members[g], members[h]) for g, h in level_pairs]
        defined = all(se > 0 for se, _ in errors)
        family_df = errors[0][1]
        if (
            defined
            and correction in ("tukey", "dunnett")
            and any(d != family_df for _, d in errors)
        ):
            raise ValueError("Tukey's and Dunnett's tests need one error term per family")
        n_others = np.array([n[members[h]] for _, h in level_pairs], dtype=np.float64)
        n_control = float(n[members[control]]) if type_ == "control" else math.nan
        dunnett_crit = math.nan
        if correction == "dunnett" and defined:
            dunnett_crit = dunnett_critical(alpha, n_others, n_control, family_df)
        for (g, h), (se, df) in zip(level_pairs, errors, strict=True):
            cg, ch = members[g], members[h]
            diff = float(means[ch] - means[cg])
            if compare == "all_cells":
                gi, gj = cg[0] * b + cg[1], ch[0] * b + ch[1]
            else:
                gi, gj = g, h
            if not defined:
                rows.append(CellComparison(by, gi, gj, diff, se, math.nan, math.nan, df=df))
                continue
            t = diff / se
            if correction == "tukey":
                p = studentized_range_sf(abs(t) * math.sqrt(2), k, df)
                crit = t_crit(df)
            elif correction == "dunnett":
                p = dunnett_sf(abs(t), n_others, n_control, df)
                crit = dunnett_crit
            else:
                p_raw = 2 * float(special.stdtr(df, -abs(t)))
                if correction == "sidak":
                    # 1 - (1 - p)^m without cancellation; P = 1 stays 1.
                    p = 1.0 if p_raw >= 1 else -math.expm1(m * math.log1p(-p_raw))
                else:
                    p = min(1.0, m * p_raw)
                crit = t_crit(df)
            rows.append(
                CellComparison(by, gi, gj, diff, se, t, p, diff - crit * se, diff + crit * se, df)
            )
    return CellComparisons(
        compare, type_, correction, one_family, control, m, shared_df, tuple(rows)
    )
