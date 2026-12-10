"""Group-comparison statistics: checks that do not need R.

The R fixtures (tests/validation) are the main validation. These tests check exact
identities, compare with brute force, and push the numerical integration to extremes
the fixtures do not reach.
"""

import itertools
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import special, stats

import curvis.analysis.compare.distributions as dist
from curvis.analysis.compare.anova import holm_adjust, one_way_anova, tukey
from curvis.analysis.compare.kruskal import dunn, kruskal_wallis
from curvis.analysis.compare.mann_whitney import mann_whitney, rank_sum_distribution
from curvis.analysis.compare.samples import sample
from curvis.analysis.compare.ttest import Problem, TTestKind, t_test

# --- distributions -------------------------------------------------------------------


@pytest.mark.parametrize("df", [1, 2, 3, 7, 30, 295, 10_000])
@pytest.mark.parametrize("q", [0.2, 1.0, 3.0, 8.0, 20.0, 60.0])
def test_studentized_range_of_two_means_is_a_t_test(df: float, q: float) -> None:
    """For k = 2, P(Q > q) = P(|T| > q / sqrt(2)) exactly."""
    expected = 2 * special.stdtr(df, -q / math.sqrt(2))
    assert dist.studentized_range_sf(q, 2, df) == pytest.approx(expected, rel=1e-10)


@pytest.mark.parametrize("df", [1, 4, 40, 5_000])
@pytest.mark.parametrize("c", [0.5, 2.0, 6.0, 25.0])
def test_dunnett_with_one_comparison_is_a_t_test(df: float, c: float) -> None:
    expected = 2 * special.stdtr(df, -c)
    assert dist.dunnett_sf(c, np.array([7.0]), 4.0, df) == pytest.approx(expected, rel=1e-10)


def test_dunnett_with_independent_limit_matches_sidak() -> None:
    """With a huge control group the comparisons are nearly independent and, with df
    large, normal: P = 1 - (1 - p1)^m for the one-comparison p1."""
    n = np.array([5.0, 5.0, 5.0])
    c, m = 2.2, 3
    p1 = 2 * special.ndtr(-c)
    got = dist.dunnett_sf(c, n, 1e9, 1e7)
    assert got == pytest.approx(1 - (1 - p1) ** m, rel=1e-5)


@pytest.mark.parametrize(
    ("n", "n_control", "df", "c"),
    [
        (np.array([200.0, 2.0]), 2.0, 200.0, 3.0),  # very unequal groups: sharp edges in z
        (np.array([3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0]), 3.0, 1.0, 5.0),  # df = 1
        (np.array([10.0, 12.0]), 11.0, 50_000.0, 2.5),  # very large df
        (np.array([6.0, 6.0]), 6.0, 15.0, 40.0),  # P far below 1e-10
    ],
)
def test_dunnett_does_not_change_with_finer_integration(
    n: np.ndarray, n_control: float, df: float, c: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    coarse = dist.dunnett_sf(c, n, n_control, df)
    for name in ("_U_PANELS", "_Z_PANELS_MIN"):
        monkeypatch.setattr(dist, name, getattr(dist, name) * 3)
    for name in ("_U_PANEL_WIDTH", "_Z_PANEL_WIDTH"):
        monkeypatch.setattr(dist, name, getattr(dist, name) / 3)
    monkeypatch.setattr(dist, "_U_PANELS_MAX", 512)
    monkeypatch.setattr(dist, "_Z_PANELS_MAX", 512)
    monkeypatch.setattr(dist, "DROP", 80.0)
    fine = dist.dunnett_sf(c, n, n_control, df)
    assert 0 < fine < 1
    assert coarse == pytest.approx(fine, rel=1e-10)


@pytest.mark.parametrize(("k", "df"), [(3, 2), (5, 12), (10, 100)])
def test_critical_values_have_the_wanted_tail(k: int, df: float) -> None:
    q = dist.studentized_range_critical(0.05, k, df)
    assert dist.studentized_range_sf(q, k, df) == pytest.approx(0.05, rel=1e-10)
    n = np.full(k - 1, 4.0)
    c = dist.dunnett_critical(0.05, n, 4.0, df)
    assert dist.dunnett_sf(c, n, 4.0, df) == pytest.approx(0.05, rel=1e-10)


def test_studentized_range_agrees_with_scipy_where_scipy_is_accurate() -> None:
    for k, df, q in [(3, 10, 2.5), (6, 40, 4.0), (4, 8, 1.0)]:
        expected = stats.studentized_range.sf(q, k, df)
        assert dist.studentized_range_sf(q, k, df) == pytest.approx(expected, rel=1e-8)


def test_zero_and_missing_statistics() -> None:
    assert dist.studentized_range_sf(0.0, 3, 10) == 1.0
    assert math.isnan(dist.studentized_range_sf(math.nan, 3, 10))
    assert dist.dunnett_sf(0.0, np.array([3.0]), 3.0, 4) == 1.0
    # df = 4: heavy tails, so even c = 1e6 leaves P ~ 1e-23, between the one-comparison
    # P and the Bonferroni bound.
    one = 2 * special.stdtr(4, -1e6)
    assert one <= dist.dunnett_sf(1e6, np.array([3.0, 3.0]), 3.0, 4) <= 2 * one


# --- t test and ANOVA ----------------------------------------------------------------


def test_anova_of_two_groups_is_students_t_test_squared() -> None:
    a, b = [1.0, 2.5, 3.1, 4.0], [2.2, 3.9, 4.8, 5.5, 6.1]
    t = t_test(a, b, TTestKind.STUDENT)
    anova = one_way_anova([a, b])
    assert anova.f == pytest.approx(t.t**2, rel=1e-12)
    assert anova.p_value == pytest.approx(t.p_value, rel=1e-10)


def test_paired_t_test_is_a_one_sample_test_of_the_differences() -> None:
    a = np.array([5.0, 6.1, np.nan, 7.3, 4.4])
    b = np.array([5.9, 6.0, 8.0, 8.1, np.nan])
    r = t_test(a, b, TTestKind.PAIRED)
    expected = stats.ttest_1samp([0.9, -0.1, 0.8], 0.0)
    assert r.n_pairs == 3
    assert r.t == pytest.approx(expected.statistic, rel=1e-12)
    assert r.p_value == pytest.approx(expected.pvalue, rel=1e-10)


def test_undefined_t_tests_say_why() -> None:
    assert t_test([1.0], [2.0], TTestKind.STUDENT).problem is Problem.TOO_FEW
    assert t_test([1.0], [2.0, 3.0], TTestKind.WELCH).problem is Problem.TOO_FEW
    r = t_test([2.0, 2.0], [3.0, 3.0], TTestKind.WELCH)
    assert r.problem is Problem.NO_VARIATION and math.isnan(r.p_value)
    assert r.difference == 1.0


def test_tukey_on_equal_groups_gives_p_one() -> None:
    a = one_way_anova([[1.0, 2.0, 3.0]] * 3)
    assert [c.p_value for c in tukey(a)] == [1.0, 1.0, 1.0]


def test_holm_adjust_matches_r() -> None:
    # p.adjust(c(0.01, 0.04, 0.03, 0.005), "holm") in R: 0.03 0.06 0.06 0.02
    assert holm_adjust([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert holm_adjust([0.5, 0.9]) == [1.0, 1.0]


def test_the_mean_keeps_its_precision_with_a_large_offset() -> None:
    s = sample([1e9 + 0.1, 1e9 + 0.2, 1e9 + 0.3, np.nan])
    assert s.n == 3
    assert s.mean == 1e9 + 0.2
    assert sample([4.2, 4.2, 4.2]).ss == 0.0


# --- Mann-Whitney ----------------------------------------------------------------------


def brute_force_p(a: list[float], b: list[float]) -> float:
    """Two-sided exact P by enumerating every split of the ranks (R's definition)."""
    ranks = stats.rankdata(a + b)
    u = sum(ranks[: len(a)]) - len(a) * (len(a) + 1) / 2
    us = [
        sum(ranks[list(c)]) - len(a) * (len(a) + 1) / 2
        for c in itertools.combinations(range(len(ranks)), len(a))
    ]
    lower = sum(x <= u + 1e-8 for x in us) / len(us)
    upper = sum(x >= u - 1e-8 for x in us) / len(us)
    return min(1.0, 2 * lower, 2 * upper)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.integers(0, 6), min_size=1, max_size=6),
    st.lists(st.integers(0, 6), min_size=1, max_size=6),
)
def test_exact_p_with_ties_matches_enumeration(a: list[int], b: list[int]) -> None:
    fa, fb = [float(v) for v in a], [float(v) for v in b]
    r = mann_whitney(fa, fb)
    assert r.exact
    assert r.p_value == pytest.approx(brute_force_p(fa, fb), rel=1e-12)


def test_rank_sum_distribution_with_half_ranks() -> None:
    density, scale = rank_sum_distribution(np.array([1.5, 1.5, 3.0, 4.0]), 2)
    assert scale == 2
    assert density.sum() == pytest.approx(1.0)
    # 6 pairs: sums 3 (1.5+1.5), 4.5 (x2), 5.5 (x2), 7.
    support = np.flatnonzero(density) / scale
    assert list(support) == [3.0, 4.5, 5.5, 7.0]
    assert density[np.flatnonzero(density)] == pytest.approx([1 / 6, 2 / 6, 2 / 6, 1 / 6])


def test_large_groups_use_the_normal_approximation() -> None:
    rng = np.random.default_rng(5)
    a, b = rng.normal(0, 1, 60), rng.normal(0.4, 1, 70)
    r = mann_whitney(a, b)
    assert not r.exact
    expected = stats.mannwhitneyu(a, b, method="asymptotic", use_continuity=True)
    assert r.u == expected.statistic
    assert r.p_value == pytest.approx(expected.pvalue, rel=1e-10)


# --- Dunn's test -----------------------------------------------------------------------


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.lists(st.integers(0, 6).map(float), min_size=1, max_size=9), min_size=3, max_size=5)
)
def test_dunn_p_values_match_scikit_posthocs(groups: list[list[float]]) -> None:
    """Curvis computes Dunn's P from z; scikit-posthocs' posthoc_dunn is the cross-check.
    Small integers give many ties."""
    import scikit_posthocs

    kw = kruskal_wallis(groups)
    if not kw.defined:
        return
    table = scikit_posthocs.posthoc_dunn(groups, p_adjust=None, sort=False)
    for c in dunn(kw):
        expected = float(table.loc[c.i + 1, c.j + 1])
        assert c.p_unadjusted == pytest.approx(expected, rel=1e-12, abs=1e-300)


# --- Wilcoxon signed-rank and Friedman -----------------------------------------------


def _brute_signrank_p(d: np.ndarray) -> float:
    """Two-sided exact P by enumerating all 2^n sign patterns of the tied ranks."""
    ranks = stats.rankdata(np.abs(d))
    v = float(np.sum(ranks[d > 0]))
    sums = [
        float(np.sum(ranks[np.array(signs, dtype=bool)]))
        for signs in itertools.product((0, 1), repeat=len(d))
    ]
    lower = np.mean([s <= v + 1e-9 for s in sums])
    upper = np.mean([s >= v - 1e-9 for s in sums])
    return float(min(1.0, 2 * lower, 2 * upper))


@given(st.lists(st.integers(-4, 4), min_size=1, max_size=10))
@settings(max_examples=60, deadline=None)
def test_wilcoxon_exact_p_matches_enumeration(diffs: list[int]) -> None:
    from curvis.analysis.compare.wilcoxon import wilcoxon_signed_rank

    d = np.array(diffs, dtype=np.float64)
    r = wilcoxon_signed_rank(np.zeros(len(d)), d)
    nonzero = d[d != 0]
    if len(nonzero) == 0:
        assert math.isnan(r.p_value)
        return
    assert r.sum_positive + r.sum_negative == len(nonzero) * (len(nonzero) + 1) / 2
    assert r.p_value == pytest.approx(_brute_signrank_p(nonzero), rel=1e-12)
    swapped = wilcoxon_signed_rank(d, np.zeros(len(d)))
    assert swapped.p_value == pytest.approx(r.p_value, rel=1e-12)
    assert (swapped.sum_positive, swapped.sum_negative) == (r.sum_negative, r.sum_positive)


@given(st.lists(st.integers(-400, 400), min_size=1, max_size=25, unique=True))
@settings(max_examples=60, deadline=None)
def test_wilcoxon_interval_scan_equals_order_statistics_without_ties(diffs: list[int]) -> None:
    """Without tied differences the scan over segments (used for tied data) and the
    order-statistic interval agree. (Quarters keep the arithmetic exact: with values
    far apart in magnitude, rounding can tie |d - theta| in the scan.)"""
    from curvis.analysis.compare import wilcoxon as w

    d = np.array(diffs, dtype=np.float64) / 4
    i, j = np.triu_indices(len(d))
    walsh = np.sort((d[i] + d[j]) / 2)
    fast = w._order_statistic_interval(walsh, len(d))
    scan = w._conditional_interval(d, np.unique(walsh))
    assert scan[2] == pytest.approx(fast[2], rel=1e-12)
    for a, b in zip(scan[:2], fast[:2], strict=True):
        assert a == b or a == pytest.approx(b, rel=1e-12)


def test_wilcoxon_interval_has_at_least_95_percent_and_shifts_with_the_data() -> None:
    from curvis.analysis.compare.wilcoxon import wilcoxon_signed_rank

    rng = np.random.default_rng(8)
    a = rng.normal(0, 1, 30)
    d = np.round(rng.normal(1, 1, 30), 1)
    r = wilcoxon_signed_rank(a, a + d)
    shifted = wilcoxon_signed_rank(a, a + d + 10)
    assert 0.95 <= r.ci_level < 1
    assert r.ci_lower <= r.hl_estimate <= r.ci_upper
    assert shifted.ci_lower == pytest.approx(r.ci_lower + 10)
    assert shifted.hl_estimate == pytest.approx(r.hl_estimate + 10)


def test_friedman_is_invariant_to_monotone_changes_within_rows() -> None:
    from curvis.analysis.compare.friedman import dunn as friedman_dunn
    from curvis.analysis.compare.friedman import friedman

    rng = np.random.default_rng(4)
    y = rng.normal(0, 1, (9, 4)) + np.arange(4)
    transformed = np.exp(y) * 3 + rng.normal(0, 5, (9, 1))  # per-row shift keeps ranks
    a, b = friedman(list(y.T)), friedman(list(transformed.T))
    assert a.q == b.q and a.p_value == b.p_value
    assert [c.z for c in friedman_dunn(a)] == [c.z for c in friedman_dunn(b)]


def test_friedman_of_two_treatments_is_a_sign_test_statistic() -> None:
    """For k = 2 without ties, Q = (n_+ - n_-)^2 / n (the squared sign-test z)."""
    from curvis.analysis.compare.friedman import friedman

    rng = np.random.default_rng(5)
    a = rng.normal(0, 1, 15)
    b = a + rng.normal(0.3, 1, 15)
    plus = int(np.sum(b > a))
    assert friedman([a, b]).q == pytest.approx((plus - (15 - plus)) ** 2 / 15, rel=1e-12)


@given(
    st.lists(st.integers(-30, 30), min_size=1, max_size=40),
    st.sampled_from([1.0, 0.1, 1e-7, 3.7e5]),
)
@settings(max_examples=80, deadline=None)
def test_walsh_selection_equals_sorting(values: list[int], scale: float) -> None:
    from curvis.analysis.compare.wilcoxon import WalshAverages

    d = np.array(values, dtype=np.float64) * scale
    i, j = np.triu_indices(len(d))
    walsh = np.sort((d[i] + d[j]) / 2)
    selector = WalshAverages(d)
    for k in sorted({1, len(walsh), (len(walsh) + 1) // 2, max(1, len(walsh) // 3)}):
        assert selector.kth(k) == walsh[k - 1]


def test_wilcoxon_interval_from_200_pairs_is_close_to_the_exact_one() -> None:
    from curvis.analysis.compare import wilcoxon as w

    rng = np.random.default_rng(6)
    d = rng.normal(0.3, 1, 200)
    i, j = np.triu_indices(200)
    walsh = np.sort((d[i] + d[j]) / 2)
    exact = w._order_statistic_interval(walsh, 200)
    estimate, lower, upper, level = w._normal_interval(d)
    assert estimate == float(np.median(walsh))
    assert level == pytest.approx(exact[2], abs=2e-3)
    # the critical rank differs by at most one
    assert abs(np.searchsorted(walsh, lower) - np.searchsorted(walsh, exact[0])) <= 1
    assert abs(np.searchsorted(walsh, upper) - np.searchsorted(walsh, exact[1])) <= 1
