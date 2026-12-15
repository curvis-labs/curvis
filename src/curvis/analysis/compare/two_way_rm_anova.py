"""Repeated-measures two-way ANOVA: one factor repeated (a mixed, or split-plot,
design) or both, with the Greenhouse-Geisser correction, Tukey's test on the marginal
means of each factor and the multiple comparisons of the cell means.

Validated against R (validation/r/scripts/two_way_rm_anova.R): ``car::Anova`` on the
multivariate linear model (Type III, Greenhouse-Geisser), ``stats::aov`` with an
``Error()`` term, ``emmeans`` on it, and ``lme4::lmer`` with Kenward-Roger df.

Factor A is the series, factor B the category groups. ``cells[i][j]`` holds the values
of series i in category j, one per subject, in row order:

- ``repeated = "a"``: the series are repeated. Each category holds its own subjects;
  element r of every series of category j is subject r of that category.
- ``repeated = "b"``: the categories are repeated. Each series holds its own subjects;
  element r of series i in every category is subject r of that series.
- ``repeated = "both"``: element r of every cell is subject r.

A subject with no values is ignored; one with some but not all of its values is left
out (listwise) and counted in ``n_incomplete``.

Mixed design (G between, W within subjects; g and w levels; group h has n_h subjects):
with P orthonormal w x (w - 1) contrasts, D = Y P and z = Y 1 / sqrt(w) per subject,
SS_G = sum n_h (zbar_h - zbar)^2 on g - 1 df against SS_S = sum (z - zbar_h)^2 on N - g;
SS_W = |mean_h dbar_h|^2 / (sum_h (1/n_h) / g^2) (Type III) and
SS_GW = trace sum_h n_h (dbar_h - dtilde)(dbar_h - dtilde)' against SS_E = trace E,
E = sum (d - dbar_h)(d - dbar_h)', on (w - 1)(N - g) df. Both repeated: for each effect
an orthonormal contrast basis L (P_a (x) 1/sqrt(b), 1/sqrt(a) (x) P_b, P_a (x) P_b),
D = Y L, SS = n |dbar|^2 against trace E on r (n - 1) df. Greenhouse-Geisser
epsilon = trace(E)^2 / (r trace(E^2)). Sums of squares are computed on values centred
on their mean (exact for data on a large offset); an effect whose contrasts of the cell
means are exactly 0 has SS exactly 0; an error SS at the rounding level of the data is
0, and the F test against it is then not defined (NaN).

Comparisons assume sphericity and use the pooled error of the univariate model (the
Greenhouse-Geisser correction applies only to the F tests): within subjects MS_E on its
df; between subjects the Satterthwaite combination of the strata (see
:meth:`TwoWayRMStats.pair_error`).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

from curvis.analysis.compare.anova import CONFIDENCE, Comparison, pairs
from curvis.analysis.compare.samples import mean
from curvis.analysis.compare.two_way_comparisons import (
    CellComparisons,
    Compare,
    ComparisonType,
    Correction,
    compare_cells,
)

type FloatArray = npt.NDArray[np.float64]
type Repeated = Literal["a", "b", "both"]

REPEATED: tuple[Repeated, ...] = ("a", "b", "both")

ROUNDING = 64 * np.finfo(np.float64).eps
"""Error sums of squares below (this times the largest |value|)^2 per value are
rounding noise."""


@dataclass(frozen=True)
class RMEffect:
    """One effect of the ANOVA table, with the error term it is tested against."""

    ss: float
    df: int
    f: float
    p_value: float
    ss_error: float
    df_error: int
    epsilon: float
    """Greenhouse-Geisser epsilon (1 for an effect between subjects or on a factor with
    two levels; NaN when the error SS is 0)."""
    gg_p_value: float

    @property
    def ms(self) -> float:
        return self.ss / self.df

    @property
    def ms_error(self) -> float:
        return self.ss_error / self.df_error

    @property
    def defined(self) -> bool:
        return self.ss_error > 0


@dataclass(frozen=True)
class TwoWayRMStats:
    repeated: Repeated
    groups: tuple[FloatArray, ...]
    """The complete subjects: one matrix per category ("a"), per series ("b"), or a
    single n x ab matrix with A-major columns ("both")."""
    n_incomplete: int
    cell_means: FloatArray
    """a x b."""
    a: RMEffect
    b: RMEffect
    interaction: RMEffect
    ss_subjects: float
    df_subjects: int

    @property
    def levels_a(self) -> int:
        return int(self.cell_means.shape[0])

    @property
    def levels_b(self) -> int:
        return int(self.cell_means.shape[1])

    @property
    def n_subjects(self) -> tuple[int, ...]:
        """Complete subjects per group (one entry for "both")."""
        return tuple(int(g.shape[0]) for g in self.groups)

    @property
    def n(self) -> npt.NDArray[np.int64]:
        """Subjects in each cell, a x b."""
        a, b = self.cell_means.shape
        counts = np.array(self.n_subjects, dtype=np.int64)
        if self.repeated == "a":
            return np.tile(counts, (a, 1))
        if self.repeated == "b":
            return np.tile(counts[:, None], (1, b))
        return np.full((a, b), counts[0], dtype=np.int64)

    @property
    def marginal_means_a(self) -> FloatArray:
        return np.asarray(self.cell_means.mean(axis=1), dtype=np.float64)

    @property
    def marginal_means_b(self) -> FloatArray:
        return np.asarray(self.cell_means.mean(axis=0), dtype=np.float64)

    def between(self, factor: str) -> bool:
        """True for the factor whose levels are different subjects."""
        return (self.repeated, factor) in (("a", "b"), ("b", "a"))

    def effect(self, factor: str) -> RMEffect:
        if factor == "a":
            return self.a
        if factor == "b":
            return self.b
        raise ValueError(f"no factor {factor!r}")

    def pair_error(self, g: tuple[int, int], h: tuple[int, int]) -> tuple[float, float]:
        """SE and df of the difference between cells g and h on the pooled error
        (SE 0 when the variance of the difference is 0)."""
        if self.repeated == "both":
            a, b = self.levels_a, self.levels_b
            n = self.n_subjects[0]
            ms = (self.a.ms_error, self.b.ms_error, self.interaction.ms_error)
            dfs = (self.a.df_error, self.b.df_error, self.interaction.df_error)
            if g[1] == h[1]:
                coef = (1 / b, 0.0, (b - 1) / b)
            elif g[0] == h[0]:
                coef = (0.0, 1 / a, (a - 1) / a)
            else:
                coef = (1 / b, 1 / a, 1 - 1 / a - 1 / b)
            v, df = _satterthwaite(coef, ms, dfs)
            return math.sqrt(2 * v / n), df
        within = self.a if self.repeated == "a" else self.b
        between = self.b if self.repeated == "a" else self.a
        group = 1 if self.repeated == "a" else 0  # the index naming the subjects' group
        n1 = self.n[g]
        n2 = self.n[h]
        if g[group] == h[group]:
            return math.sqrt(2 * within.ms_error / n1), float(within.df_error)
        w = self.levels_a if self.repeated == "a" else self.levels_b
        v, df = _satterthwaite(
            (1 / w, (w - 1) / w),
            (between.ms_error, within.ms_error),
            (between.df_error, within.df_error),
        )
        return math.sqrt(v * (1 / n1 + 1 / n2)), df


def _satterthwaite(
    coef: Sequence[float], ms: Sequence[float], dfs: Sequence[int]
) -> tuple[float, float]:
    """sum c_k MS_k and its Satterthwaite df; terms with c_k = 0 drop out."""
    terms = [(c * m, d) for c, m, d in zip(coef, ms, dfs, strict=True) if c != 0]
    v = sum(t for t, _ in terms)
    if not v > 0:
        return 0.0, math.nan
    return v, v**2 / sum(t**2 / d for t, d in terms)


def _orthonormal_contrasts(m: int) -> FloatArray:
    """An m x (m - 1) matrix with orthonormal columns orthogonal to 1."""
    helmert = np.zeros((m, m - 1))
    for k in range(1, m):
        helmert[:k, k - 1] = 1.0
        helmert[k, k - 1] = -k
        helmert[:, k - 1] /= math.sqrt(k * (k + 1))
    return helmert


def _col_means(y: FloatArray) -> FloatArray:
    return np.array([mean(y[:, j]) for j in range(y.shape[1])], dtype=np.float64)


def _complete(columns: Sequence[npt.ArrayLike]) -> tuple[FloatArray, int]:
    arrays = [np.asarray(c, dtype=np.float64).ravel() for c in columns]
    if len({len(c) for c in arrays}) > 1:
        raise ValueError("every cell of one group of subjects needs the same number of rows")
    full = np.column_stack(arrays)
    present = (~np.isnan(full)).sum(axis=1)
    complete = present == full.shape[1]
    return full[complete], int(np.count_nonzero((present > 0) & ~complete))


def _exact_zero(mu: FloatArray) -> dict[str, bool]:
    """Effects whose contrasts of the cell means are exactly 0: equal marginal means,
    or rows that differ by constants (no interaction)."""
    rows = np.array([mean(r) for r in mu])
    cols = np.array([mean(c) for c in mu.T])
    steps = mu - mu[0]
    return {
        "a": bool(np.all(rows == rows[0])),
        "b": bool(np.all(cols == cols[0])),
        "interaction": bool(np.all(steps == steps[:, :1])),
    }


def _effect(ss: float, df: int, ss_e: float, df_e: int, eps: float = 1.0) -> RMEffect:
    from scipy import special

    if ss_e > 0:
        f = (ss / df) / (ss_e / df_e)
        p = float(special.fdtrc(df, df_e, f))
        gg_p = float(special.fdtrc(eps * df, eps * df_e, f))
    else:
        f = p = eps = gg_p = math.nan
    return RMEffect(ss, df, f, p, ss_e, df_e, eps, gg_p)


def _epsilon(e: FloatArray) -> float:
    r = int(e.shape[0])
    if r == 1:
        return 1.0
    trace = float(np.trace(e))
    squares = float(np.sum(e * e))
    if squares == 0:
        return math.nan  # no error variation: the test is not defined anyway
    return float(trace**2) / (r * squares)


def _rounded(ss: float, scale: float, count: int) -> float:
    return ss if ss > (ROUNDING * scale) ** 2 * count else 0.0


def two_way_rm_anova(cells: Sequence[Sequence[npt.ArrayLike]], repeated: Repeated) -> TwoWayRMStats:
    """Repeated-measures two-way ANOVA of ``cells`` (a rows of b cells)."""
    if repeated not in REPEATED:
        raise ValueError(f"no design {repeated!r}")
    a = len(cells)
    b = len(cells[0]) if a else 0
    if a < 2 or b < 2 or any(len(row) != b for row in cells):
        raise ValueError("two-way ANOVA needs at least two levels of each factor")
    if repeated == "a":
        parts = [_complete([cells[i][j] for i in range(a)]) for j in range(b)]
    elif repeated == "b":
        parts = [_complete(list(cells[i])) for i in range(a)]
    else:
        parts = [_complete([cells[i][j] for i in range(a) for j in range(b)])]
    groups = tuple(p[0] for p in parts)
    n_incomplete = sum(p[1] for p in parts)
    all_y = np.concatenate([g.ravel() for g in groups])
    if len(all_y) == 0:
        raise ValueError("repeated-measures ANOVA needs complete subjects")
    scale = float(np.max(np.abs(all_y)))
    centre = mean(all_y)
    centred = [g - centre for g in groups]

    if repeated == "both":
        y = groups[0]
        n = y.shape[0]
        if n < 2:
            raise ValueError("repeated-measures ANOVA needs at least two complete subjects")
        mu = _col_means(y).reshape(a, b)
        zero = _exact_zero(mu)
        yc = centred[0]
        pa, pb = _orthonormal_contrasts(a), _orthonormal_contrasts(b)

        def test(basis: npt.ArrayLike, is_zero: bool) -> RMEffect:
            lmat = np.asarray(basis, dtype=np.float64)
            d = yc @ lmat
            dbar = _col_means(d)
            ss = 0.0 if is_zero else n * float(np.sum(dbar**2))
            r = d - dbar
            e = r.T @ r
            ss_e = _rounded(float(np.trace(e)), scale, y.size)
            k = lmat.shape[1]
            return _effect(ss, k, ss_e, k * (n - 1), _epsilon(e))

        ea = test(np.kron(pa, np.full((b, 1), 1 / math.sqrt(b))), zero["a"])
        eb = test(np.kron(np.full((a, 1), 1 / math.sqrt(a)), pb), zero["b"])
        eab = test(np.kron(pa, pb), zero["interaction"])
        subject_means = np.array([mean(row) for row in yc])
        ss_subjects = a * b * float(np.sum((subject_means - mean(yc.ravel())) ** 2))
        return TwoWayRMStats(repeated, groups, n_incomplete, mu, ea, eb, eab, ss_subjects, n - 1)

    w = a if repeated == "a" else b
    g = len(groups)
    n_h = np.array([m.shape[0] for m in groups], dtype=np.float64)
    big_n = int(n_h.sum())
    if np.any(n_h < 1) or big_n - g < 1:
        raise ValueError(
            "repeated-measures ANOVA needs a complete subject in every group and more "
            "subjects than groups"
        )
    group_means = np.array([_col_means(m) for m in groups])  # g x w
    mu = group_means.T if repeated == "a" else group_means
    zero = _exact_zero(mu)
    within_zero = zero["a"] if repeated == "a" else zero["b"]
    between_zero = zero["b"] if repeated == "a" else zero["a"]

    p = _orthonormal_contrasts(w)
    z = [m @ np.full(w, 1 / math.sqrt(w)) for m in centred]
    zbar_h = np.array([mean(v) for v in z])
    zbar = mean(np.concatenate(z))
    ss_g = 0.0 if between_zero else float(np.sum(n_h * (zbar_h - zbar) ** 2))
    ss_s = float(sum(np.sum((v - zb) ** 2) for v, zb in zip(z, zbar_h, strict=True)))
    d = [m @ p for m in centred]
    dbar_h = np.array([_col_means(x) for x in d])  # g x (w - 1)
    dbar = dbar_h.mean(axis=0)
    c_un = float(np.sum(1 / n_h)) / g**2
    ss_w = 0.0 if within_zero else float(np.sum(dbar**2)) / c_un
    dtilde = (dbar_h * n_h[:, None]).sum(axis=0) / big_n
    dev = dbar_h - dtilde
    ss_gw = 0.0 if zero["interaction"] else float(np.sum(n_h * np.sum(dev**2, axis=1)))
    e = np.zeros((w - 1, w - 1))
    for x, xb in zip(d, dbar_h, strict=True):
        r = x - xb
        e += r.T @ r
    ss_e = _rounded(float(np.trace(e)), scale, all_y.size)
    ss_s = _rounded(ss_s, scale, all_y.size)
    df_s = big_n - g
    df_e = (w - 1) * df_s
    eps = _epsilon(e)
    between = _effect(ss_g, g - 1, ss_s, df_s)
    within = _effect(ss_w, w - 1, ss_e, df_e, eps)
    inter = _effect(ss_gw, (g - 1) * (w - 1), ss_e, df_e, eps)
    ea, eb = (within, between) if repeated == "a" else (between, within)
    return TwoWayRMStats(repeated, groups, n_incomplete, mu, ea, eb, inter, ss_s, df_s)


def tukey_marginal_rm(stats: TwoWayRMStats, factor: str) -> list[Comparison]:
    """Tukey's test on the unweighted marginal means of ``factor`` ("a" or "b"), on
    the error term the factor is tested against."""
    from curvis.analysis.compare.distributions import (
        studentized_range_critical,
        studentized_range_sf,
    )

    effect = stats.effect(factor)
    if factor == "a":
        marg, counts = stats.marginal_means_a, stats.n
    else:
        marg, counts = stats.marginal_means_b, stats.n.T
    m, other = counts.shape
    df = effect.df_error
    ms_e = effect.ms_error
    if stats.between(factor):
        ses = [
            [math.sqrt(ms_e / other * (1 / counts[i, 0] + 1 / counts[j, 0])) for j in range(m)]
            for i in range(m)
        ]
    elif stats.repeated == "both":
        se = math.sqrt(2 * ms_e / (other * stats.n_subjects[0]))
        ses = [[se] * m for _ in range(m)]
    else:
        se = math.sqrt(2 * ms_e * float(np.sum(1 / counts[0])) / other**2)
        ses = [[se] * m for _ in range(m)]
    defined = effect.defined
    crit = studentized_range_critical(1 - CONFIDENCE, m, df) if defined else math.nan
    out: list[Comparison] = []
    for i, j in pairs(m):
        diff = float(marg[j] - marg[i])
        se_ij = ses[i][j]
        if not defined:
            out.append(Comparison(i, j, diff, se_ij, math.nan, math.nan))
            continue
        half = se_ij / math.sqrt(2)
        q = abs(diff) / half
        p = studentized_range_sf(q, m, df)
        out.append(Comparison(i, j, diff, se_ij, q, p, diff - crit * half, diff + crit * half))
    return out


def rm_comparisons(
    stats: TwoWayRMStats,
    compare: Compare,
    type_: ComparisonType = "pairs",
    correction: Correction | None = None,
    control: int = -1,
    one_family: bool = False,
) -> CellComparisons:
    """Multiple comparisons of the cell means on the pooled repeated-measures error."""
    return compare_cells(
        stats.cell_means,
        stats.n,
        stats.pair_error,
        compare,
        type_,
        correction,
        control,
        one_family,
        repeated=True,
    )
