"""Correlation (step 8.4): the exact Spearman distribution, invariances, cross-checks with
SciPy, and the analysis as the Results panel shows it (the R fixtures are in
tests/validation)."""

import math
from itertools import permutations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import stats

from curvis.analysis import base
from curvis.analysis.base import AnalysisError, AnalysisInputs, SeriesData
from curvis.analysis.compare.correlation import (
    PMethod,
    Status,
    _prho,
    _s_counts,
    correlation,
    correlation_matrix,
    pearson_r,
)
from curvis.analysis.compare.correlation_analysis import CorrelationParams
from curvis.analysis.result import Result

RNG = np.random.default_rng(84)
X = RNG.normal(10, 2, 30)
Y = 0.6 * X + RNG.normal(0, 2, 30)


# --- Spearman's exact distribution -----------------------------------------------------


@pytest.mark.parametrize("n", range(2, 8))
def test_exact_distribution_matches_every_permutation(n: int) -> None:
    counts: dict[int, int] = {}
    for p in permutations(range(n)):
        s = sum((i - j) ** 2 for i, j in enumerate(p))
        counts[s] = counts.get(s, 0) + 1
    values, numbers = _s_counts(n)
    assert dict(zip(values, numbers, strict=True)) == counts


def test_exact_distribution_of_nine_pairs() -> None:
    values, numbers = _s_counts(9)
    assert sum(numbers) == math.factorial(9)
    assert values[0] == 0 and values[-1] == (9**3 - 9) // 3
    assert numbers == numbers[::-1]  # symmetric around (n³ - n) / 6


def test_exact_tails_add_up() -> None:
    for s in (2.0, 20.0, 50.0, 118.0):
        assert _prho(9, s, lower_tail=True) + _prho(9, s, lower_tail=False) == pytest.approx(1)


# --- statistics ----------------------------------------------------------------------


def test_pearson_matches_scipy() -> None:
    r = correlation(X, Y)
    expected = stats.pearsonr(X, Y)
    assert r.pearson.r == pytest.approx(expected.statistic, rel=1e-12)
    assert r.pearson.p_value == pytest.approx(expected.pvalue, rel=1e-9)
    ci = expected.confidence_interval(0.95)
    assert (r.pearson.ci_lower, r.pearson.ci_upper) == pytest.approx((ci.low, ci.high), rel=1e-9)
    assert r.pearson.r2 == pytest.approx(r.pearson.r**2)


def test_spearman_with_ties_matches_scipy() -> None:
    x, y = np.round(X), np.round(Y)
    r = correlation(x, y)
    expected = stats.spearmanr(x, y)
    assert r.spearman.p_method is PMethod.T
    assert r.spearman.r == pytest.approx(expected.statistic, rel=1e-12)
    assert r.spearman.p_value == pytest.approx(expected.pvalue, rel=1e-9)


@settings(max_examples=40, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.floats(-1e3, 1e3, allow_nan=False),
            st.floats(-1e3, 1e3, allow_nan=False),
        ),
        min_size=3,
        max_size=40,
    ),
    st.floats(0.5, 100),
    st.floats(-1e3, 1e3),
)
def test_r_does_not_depend_on_scale_or_offset(
    pairs: list[tuple[float, float]], scale: float, offset: float
) -> None:
    x = np.array([p[0] for p in pairs])
    y = np.array([p[1] for p in pairs])
    a = correlation(x, y)
    moved = x * scale + offset
    b = correlation(moved, y)
    if np.ptp(x) > 0 and np.ptp(moved) <= 1e-6 * np.max(np.abs(moved)) + 1e-9:
        return  # rounding of the offset can make values this close equal: other data
    assert a.spearman.status == b.spearman.status
    if a.pearson.ran and b.pearson.ran and np.ptp(x) > 1e-6 * np.max(np.abs(x)) + 1e-9:
        assert -1 <= a.pearson.r <= 1
        assert b.pearson.r == pytest.approx(a.pearson.r, abs=1e-6)


@pytest.mark.parametrize(
    "exponent", [-1060, -600, -540, -500, -210, -200, -190, 190, 200, 210, 500, 540, 1010]
)
def test_r_of_tiny_and_huge_values(exponent: int) -> None:
    """r is the same to the last bit after a change of unit, where the squares of the
    values underflow to 0 or overflow. (Whole numbers, so a power of 2 is exact.)"""
    x, y = np.round(X), np.round(Y)
    moved_x, moved_y = np.ldexp(x, exponent), np.ldexp(y, exponent)
    expected = correlation(x, y)
    assert 0 < expected.pearson.r < 1
    assert correlation(moved_x, y) == expected
    assert correlation(x, moved_y) == expected
    assert correlation(moved_x, moved_y) == expected


@pytest.mark.parametrize("size", [5e-324, 1e-170, 1e-160, 1e160, 1.7e308])
def test_r_is_one_for_a_tiny_or_huge_step(size: float) -> None:
    # Not exactly: the means are thirds, whose last bit depends on the processor.
    assert pearson_r(np.array([0.0, 0, 1]), np.array([0, 0, size])) == pytest.approx(1, rel=1e-12)
    r = pearson_r(np.array([0.0, 0, 1]), np.array([size, size, -size]))
    assert r == pytest.approx(-1, rel=1e-12)


def test_r_is_exactly_one_for_a_line() -> None:
    assert pearson_r(np.arange(1.0, 7), 2 * np.arange(1.0, 7)) == 1.0
    r = correlation(np.arange(1.0, 7), 2 * np.arange(1.0, 7))
    assert r.pearson.p_value == 0
    assert (r.pearson.ci_lower, r.pearson.ci_upper) == (1.0, 1.0)


@pytest.mark.parametrize(
    ("n", "method", "spearman_ci"),
    [
        (3, PMethod.EXACT, False),
        (9, PMethod.EXACT, False),
        (10, PMethod.EDGEWORTH, False),
        (11, PMethod.EDGEWORTH, True),
    ],
)
def test_p_method_and_ci_by_n(n: int, method: PMethod, spearman_ci: bool) -> None:
    r = correlation(X[:n], Y[:n])
    assert r.spearman.p_method is method
    assert math.isfinite(r.spearman.ci_lower) is spearman_ci
    assert math.isfinite(r.pearson.ci_lower) is (n >= 4)


def test_too_few_and_constant() -> None:
    assert correlation([1, 2], [3, 4]).pearson.status is Status.TOO_FEW
    r = correlation([1, 2, 3, np.nan], [5, 5, 5, 1])
    assert r.n == 3 and r.pearson.status is Status.CONSTANT
    assert math.isnan(r.spearman.r) and r.spearman.p_method is None


@pytest.mark.parametrize("infinite", [math.inf, -math.inf])
def test_an_infinite_value_has_a_rank_but_no_pearson_r(infinite: float) -> None:
    x, y = X.copy(), Y.copy()
    x[3] = infinite
    for r in (correlation(x, y), correlation(y, x)):
        assert r.pearson.status is Status.INFINITE
        assert math.isnan(r.pearson.r) and math.isnan(r.pearson.p_value)
    x[3] = math.copysign(1e6, infinite)  # the same ranks
    assert r.spearman == correlation(y, x).spearman
    # in a row that is left out, it does not matter
    x[3], y[3] = infinite, math.nan
    assert correlation(x, y).pearson.ran


def test_matrix_pairwise_and_listwise() -> None:
    a = np.array([1, 2, 3, 4, 5, np.nan])
    b = np.array([2, 1, 4, 3, np.nan, 6])
    c = np.array([1, 3, 2, 5, 4, 6])
    pairwise = correlation_matrix([a, b, c])
    assert [(e.i, e.j, e.stats.n) for e in pairwise] == [(0, 1, 4), (0, 2, 5), (1, 2, 5)]
    listwise = correlation_matrix([a, b, c], listwise=True)
    assert [e.stats.n for e in listwise] == [4, 4, 4]


# --- the analysis --------------------------------------------------------------------


def run(*columns: object, method: str = "pearson", listwise: bool = False) -> Result:
    series = []
    for i, c in enumerate(columns):
        cols = c if isinstance(c, tuple) else (c,)
        arrays = tuple(np.asarray(a, dtype=np.float64) for a in cols)
        series.append(SeriesData(f"s{i}", "ABCDEFG"[i], arrays))
    inputs = AnalysisInputs("Data", len(series[0].columns[0]), tuple(series))
    kind = base.get("correlation")
    return kind.run(inputs, CorrelationParams(method=method, listwise=listwise))


def value(result: Result, label: str) -> object:
    return next(v.value for v in result.values if v.label == label)


def test_two_columns_give_one_result() -> None:
    result = run(X, Y)
    assert result.method == "Pearson correlation"
    assert result.summary.startswith("A and B are positively correlated (r = ")
    assert value(result, "Number of pairs") == 30
    assert value(result, "Pearson r") == pytest.approx(stats.pearsonr(X, Y).statistic)


def test_spearman_states_the_p_value_method() -> None:
    result = run(X[:8], Y[:8], method="spearman")
    assert result.method == "Spearman correlation"
    assert value(result, "P value method") == "Exact"
    assert any("from 11 pairs" in n for n in result.notes)


def test_a_replicate_group_counts_by_its_row_means() -> None:
    a = np.array([1.0, 2, 3, 4, 5])
    b1 = np.array([2.0, 1, 4, 3, 6])
    b2 = np.array([4.0, 3, np.nan, 5, 8])
    result = run(a, (b1, b2))
    means = np.array([3.0, 2, 4, 4, 7])
    assert value(result, "Pearson r") == pytest.approx(stats.pearsonr(a, means).statistic)


def test_three_columns_give_a_matrix() -> None:
    z = RNG.normal(0, 1, 30)
    result = run(X, Y, z)
    assert [t.title for t in result.tables] == ["Pearson r", "Every pair"]
    matrix = result.tables[0]
    assert [row[0] for row in matrix.rows] == ["A", "B", "C"]
    assert matrix.rows[0][1] == 1.0
    assert matrix.rows[0][2] == matrix.rows[1][1]
    assert "P values are not adjusted for multiple comparisons." in result.notes


def test_a_constant_pair_is_named_in_the_warnings() -> None:
    result = run(X, Y, np.full(30, 2.0))
    assert len(result.warnings) == 2
    assert result.warnings[0].startswith("A and C: the values of one of them are all the same")


def test_an_infinite_value_gives_a_message_instead_of_pearson_r() -> None:
    x = X.copy()
    x[3] = math.inf
    with pytest.raises(AnalysisError, match="A and B: one of them has an infinite value"):
        run(x, Y)
    assert run(x, Y, method="spearman").method == "Spearman correlation"
    z = RNG.normal(0, 1, 30)
    result = run(x, Y, z)  # a matrix keeps the pair without it
    assert [row[3] is None or math.isnan(float(row[3])) for row in result.tables[1].rows] == [
        True,
        True,
        False,
    ]
    assert len(result.warnings) == 2 and "infinite" in result.warnings[0]


def test_nothing_to_compute_is_an_error() -> None:
    with pytest.raises(AnalysisError, match="at least 3 pairs"):
        run([1.0, 2, np.nan], [np.nan, 3, 4])


def test_the_matrix_reading_names_the_correlated_pairs() -> None:
    z = RNG.normal(0, 1, 30)
    result = run(X, Y, z)
    assert result.summary.startswith("1 of 3 pairs is significantly correlated (P < 0.05): A and B")
