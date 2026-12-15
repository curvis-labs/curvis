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
  residual df of the full model.
- Corrections, with k the means of a family and m its comparisons (or, with
  ``one_family``, all comparisons): Tukey (studentized range of k means, Tukey-Kramer),
  Dunnett (each family's comparisons against its control), Šídák 1 - (1 - p)^m and
  Bonferroni min(1, m p), each with its simultaneous 95% CI.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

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


@dataclass(frozen=True)
class CellComparisons:
    compare: Compare
    type: ComparisonType
    correction: Correction
    one_family: bool
    control: int
    comparisons_per_family: int
    """m used by Šídák and Bonferroni: per family, or all of them with one family."""
    df: int
    rows: tuple[CellComparison, ...]

    @property
    def method(self) -> str:
        return METHOD_NAMES[self.correction]


def allowed(
    type_: ComparisonType, correction: Correction, compare: Compare, one_family: bool
) -> str | None:
    """Why this combination is not offered, or None."""
    if correction == "tukey" and type_ != "pairs":
        return "Tukey's test compares all pairs."
    if correction == "dunnett" and type_ != "control":
        return "Dunnett's test compares each group with a control."
    if one_family and compare == "all_cells":
        return "Comparisons between all cells are already one family."
    if one_family and correction not in ("sidak", "bonferroni"):
        return "One family for all comparisons needs Šídák or Bonferroni."
    return None


def _families(stats: TwoWayStats, compare: Compare) -> list[tuple[int, list[tuple[int, int]]]]:
    """(by, [(i, j) cell of each compared level]) for each family."""
    a, b = stats.levels_a, stats.levels_b
    if compare == "within_b":
        return [(j, [(i, j) for i in range(a)]) for j in range(b)]
    if compare == "within_a":
        return [(i, [(i, j) for j in range(b)]) for i in range(a)]
    if compare == "all_cells":
        return [(-1, [(i, j) for i in range(a) for j in range(b)])]
    raise ValueError(f"no comparison {compare!r}")


def two_way_comparisons(
    stats: TwoWayStats,
    compare: Compare,
    type_: ComparisonType = "pairs",
    correction: Correction | None = None,
    control: int = -1,
    one_family: bool = False,
) -> CellComparisons:
    """Multiple comparisons of the cell means of ``stats`` on the pooled error."""
    from scipy import special

    from curvis.analysis.compare.distributions import (
        dunnett_critical,
        dunnett_sf,
        studentized_range_critical,
        studentized_range_sf,
    )

    if correction is None:
        correction = "tukey" if type_ == "pairs" else "dunnett"
    reason = allowed(type_, correction, compare, one_family)
    if reason is not None:
        raise ValueError(reason)
    families = _families(stats, compare)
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
    df = stats.df_residual
    ms_r = stats.ms_residual
    defined = stats.defined
    alpha = 1 - CONFIDENCE
    b = stats.levels_b
    cells = stats.cells

    crit = math.nan
    if defined and correction == "tukey":
        crit = studentized_range_critical(alpha, k, df) / math.sqrt(2)
    elif defined and correction == "sidak":
        alpha_m = -math.expm1(math.log1p(-alpha) / m)
        crit = float(special.stdtrit(df, 1 - alpha_m / 2))
    elif defined and correction == "bonferroni":
        crit = float(special.stdtrit(df, 1 - alpha / (2 * m)))

    rows: list[CellComparison] = []
    for by, members in families:
        samples = [cells[i][j] for i, j in members]
        family_crit = crit
        n_others = n_control = None
        if correction == "dunnett":
            n_others = np.array([samples[h].n for _, h in level_pairs], dtype=np.float64)
            n_control = float(samples[control].n)
            if defined:
                family_crit = dunnett_critical(alpha, n_others, n_control, df)
        for g, h in level_pairs:
            sg, sh = samples[g], samples[h]
            diff = sh.mean - sg.mean
            se = math.sqrt(ms_r * (1 / sg.n + 1 / sh.n))
            if compare == "all_cells":
                gi = members[g][0] * b + members[g][1]
                gj = members[h][0] * b + members[h][1]
            else:
                gi, gj = g, h
            if not defined:
                rows.append(CellComparison(by, gi, gj, diff, se, math.nan, math.nan))
                continue
            t = diff / se
            if correction == "tukey":
                p = studentized_range_sf(abs(t) * math.sqrt(2), k, df)
            elif correction == "dunnett":
                assert n_others is not None and n_control is not None
                p = dunnett_sf(abs(t), n_others, n_control, df)
            else:
                p_raw = 2 * float(special.stdtr(df, -abs(t)))
                if correction == "sidak":
                    # 1 - (1 - p)^m without cancellation; P = 1 stays 1.
                    p = 1.0 if p_raw >= 1 else -math.expm1(m * math.log1p(-p_raw))
                else:
                    p = min(1.0, m * p_raw)
            rows.append(
                CellComparison(
                    by, gi, gj, diff, se, t, p, diff - family_crit * se, diff + family_crit * se
                )
            )
    return CellComparisons(compare, type_, correction, one_family, control, m, df, tuple(rows))
