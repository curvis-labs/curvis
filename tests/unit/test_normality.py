"""Normality tests and QQ points (step 8.3): when a test cannot run, invariances, and
cross-checks with SciPy and statsmodels (the R fixtures are in tests/validation)."""

from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curvis.analysis import base
from curvis.analysis.base import AnalysisError, AnalysisInputs, SeriesData
from curvis.analysis.compare.normality import (
    Status,
    anderson_darling,
    dagostino_pearson,
    lilliefors,
    normality,
    shapiro_wilk,
)
from curvis.analysis.compare.normality_analysis import NormalityParams
from curvis.analysis.result import Result
from curvis.charts.qq import plotting_positions, qq_points

RNG = np.random.default_rng(83)
NORMAL = RNG.normal(10, 2, 40)
SKEWED = RNG.lognormal(0, 1, 40)


# --- when a test runs ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "ran"),
    [
        (2, (False, False, False, False)),
        (3, (True, False, False, False)),
        (5, (True, False, False, True)),
        (8, (True, False, True, True)),
        (19, (True, False, True, True)),
        (20, (True, True, True, True)),
    ],
)
def test_each_test_has_its_minimum_n(n: int, ran: tuple[bool, ...]) -> None:
    r = normality(NORMAL[:n])
    assert tuple(t.ran for t in r.tests) == ran
    for t in r.tests:
        assert t.ran or (t.status is Status.TOO_FEW and np.isnan(t.statistic))


def test_shapiro_wilk_takes_at_most_5000_values() -> None:
    r = normality(RNG.normal(size=5001))
    assert r.shapiro_wilk.status is Status.TOO_MANY
    assert all(t.ran for t in r.tests[1:])


def test_constant_values_have_no_test_but_too_few_comes_first() -> None:
    r = normality([3.0] * 12)
    assert [t.status for t in r.tests] == [
        Status.CONSTANT,
        Status.TOO_FEW,
        Status.CONSTANT,
        Status.CONSTANT,
    ]


def test_missing_values_are_left_out() -> None:
    with_gaps = np.concatenate([NORMAL[:20], [np.nan, np.nan], NORMAL[20:]])
    assert normality(with_gaps) == normality(NORMAL)


# --- invariances ---------------------------------------------------------------------


@settings(max_examples=30, deadline=None)
@given(
    scale=st.floats(1e-9, 1e9),
    shift=st.floats(-1e3, 1e3),
)
def test_the_tests_do_not_depend_on_scale_or_location(scale: float, shift: float) -> None:
    base_r = normality(SKEWED)
    moved = normality(SKEWED * scale + shift * scale)
    for a, b in zip(base_r.tests, moved.tests, strict=True):
        assert b.statistic == pytest.approx(a.statistic, rel=1e-7)
        assert b.p_value == pytest.approx(a.p_value, rel=1e-6)


def test_tiny_spread_is_tested_although_r_refuses_it() -> None:
    small = shapiro_wilk(1e-9 + NORMAL * 1e-13)
    assert small.ran
    assert small.statistic == pytest.approx(shapiro_wilk(NORMAL).statistic, rel=1e-9)


# --- cross-checks --------------------------------------------------------------------


@pytest.mark.parametrize("values", [NORMAL, SKEWED, RNG.uniform(size=300)])
def test_shapiro_wilk_matches_scipy(values: np.ndarray) -> None:
    from scipy import stats

    expected = stats.shapiro(values)
    found = shapiro_wilk(values)
    assert found.statistic == pytest.approx(expected.statistic, rel=1e-12)
    assert found.p_value == pytest.approx(expected.pvalue, rel=1e-9)


@pytest.mark.parametrize("values", [NORMAL, SKEWED, RNG.standard_t(3, 200)])
def test_dagostino_pearson_matches_scipy(values: np.ndarray) -> None:
    from scipy import stats

    expected = stats.normaltest(values)
    found = dagostino_pearson(values)
    assert found.statistic == pytest.approx(expected.statistic, rel=1e-10)
    assert found.p_value == pytest.approx(expected.pvalue, rel=1e-9)


@pytest.mark.parametrize("values", [NORMAL, SKEWED])
def test_anderson_darling_statistic_matches_scipy(values: np.ndarray) -> None:
    from scipy import stats

    expected = stats.anderson(values, dist="norm", method="interpolate")
    assert anderson_darling(values).statistic == pytest.approx(expected.statistic, rel=1e-10)


@pytest.mark.parametrize("values", [NORMAL, SKEWED, RNG.normal(size=250)])
def test_lilliefors_statistic_matches_statsmodels(values: np.ndarray) -> None:
    from statsmodels.stats.diagnostic import lilliefors as sm_lilliefors

    d, _p = sm_lilliefors(values, dist="norm", pvalmethod="approx")
    assert lilliefors(values).statistic == pytest.approx(d, rel=1e-12)


# --- QQ points -----------------------------------------------------------------------


def test_plotting_positions_are_r_ppoints() -> None:
    assert plotting_positions(4) == pytest.approx((np.arange(1, 5) - 0.375) / 4.25)
    assert plotting_positions(11) == pytest.approx((np.arange(1, 12) - 0.5) / 11)
    assert len(plotting_positions(0)) == 0


def test_qq_points_predict_from_the_mean_and_sd() -> None:
    from scipy.special import ndtri

    q = qq_points([3.0, np.nan, 1.0, 2.0])
    assert list(q.sorted) == [1.0, 2.0, 3.0]
    assert q.predicted == pytest.approx(2.0 + 1.0 * ndtri(plotting_positions(3)))
    assert np.isnan(qq_points([4.0]).predicted).all()


# --- the analysis --------------------------------------------------------------------


def _inputs(*groups: tuple[str, np.ndarray | list[float]]) -> AnalysisInputs:
    length = max(len(g) for _n, g in groups)
    series = []
    for name, values in groups:
        column = np.full(length, np.nan)
        column[: len(values)] = values
        series.append(SeriesData(name.lower(), name, (column,)))
    return AnalysisInputs("T", length, tuple(series))


def _run(data: AnalysisInputs, **params: bool) -> Result:
    kind = base.get("normality_tests")
    return kind.run(data, replace(NormalityParams(), **params))


def test_the_result_has_a_table_per_test_and_reads_which_groups_depart() -> None:
    result = _run(_inputs(("Normal", NORMAL), ("Skewed", SKEWED)))
    assert result.method == "Normality tests"
    assert [t.title for t in result.tables] == [
        "Shapiro-Wilk normality test",
        "D'Agostino-Pearson omnibus normality test",
        "Anderson-Darling normality test",
        "Kolmogorov-Smirnov normality test (Lilliefors P value)",
    ]
    assert result.summary == (
        "Skewed (every test) departs significantly from a normal distribution (P < 0.05)."
    )
    sw = result.tables[0]
    assert [c.label for c in sw.columns] == ["Group", "n", "W", "P value", "Passed (P ≥ 0.05)?"]
    assert [row[-1] for row in sw.rows] == ["Yes", "No"]
    assert result.warnings == ()


def test_passing_groups_and_unticked_tests() -> None:
    result = _run(_inputs(("Normal", NORMAL)), anderson_darling=False, kolmogorov_smirnov=False)
    assert len(result.tables) == 2
    assert result.summary.startswith("No group departs significantly")


def test_groups_too_small_for_a_test_say_so() -> None:
    result = _run(_inputs(("Normal", NORMAL), ("Few", NORMAL[:10]), ("Two", [1.0, 2.0])))
    assert "D'Agostino-Pearson needs at least 20 values; Few has 10." in result.warnings
    assert (
        "Two has only 2 values, too few for any of the tests (Shapiro-Wilk needs at least 3)."
        in result.warnings
    )


def test_constant_groups_get_one_warning() -> None:
    result = _run(_inputs(("Normal", NORMAL), ("Flat", [2.0] * 25)))
    flat = [w for w in result.warnings if "Flat" in w]
    assert flat == [
        "All values in Flat are the same, so no normality test applies. Check that the data "
        "are entered correctly."
    ]


def test_no_test_that_can_run_is_an_error() -> None:
    with pytest.raises(AnalysisError, match="No normality test could run"):
        _run(_inputs(("Two", [1.0, 2.0])))
    with pytest.raises(AnalysisError, match="Tick at least one normality test"):
        _run(
            _inputs(("Normal", NORMAL)),
            shapiro_wilk=False,
            dagostino_pearson=False,
            anderson_darling=False,
            kolmogorov_smirnov=False,
        )


def test_the_dialog_needs_a_ticked_test() -> None:
    from curvis.data import Column, Table

    table = Table("T", [Column.new("A", "Y", list(NORMAL), id="a")])
    kind = base.get("normality_tests")
    none = NormalityParams(False, False, False, False)
    assert kind.check(table, ["a"], none) == "Tick at least one normality test."
    assert kind.check(table, ["a"], NormalityParams()) is None
    assert kind.describe(table, ["a"], NormalityParams(dagostino_pearson=False)) == (
        "The Shapiro-Wilk, Anderson-Darling and Kolmogorov-Smirnov normality tests of A."
    )


@pytest.mark.parametrize(
    ("type_id", "params", "offered"),
    [
        ("t_test", {}, True),
        ("t_test", {"test": "student"}, True),
        ("t_test", {"test": "paired"}, False),
        ("one_way_anova", {}, True),
        ("one_way_anova", {"design": "repeated"}, False),
        ("mann_whitney", {}, False),
    ],
)
def test_tests_that_assume_normality_offer_the_normality_tests(
    type_id: str, params: dict[str, str], offered: bool
) -> None:
    data = _inputs(("A", NORMAL[:12]), ("B", NORMAL[12:24]), ("C", NORMAL[24:36]))
    if type_id != "one_way_anova":
        data = replace(data, series=data.series[:2])
    kind = base.get(type_id)
    result = kind.run(data, replace(kind.default_params(), **params))
    assert result.check_normality is offered
