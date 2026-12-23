"""Comparing survival curves (step 8.5): the statistics beyond the R fixtures, the
analysis' results, and the P value on survival graphs."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.analysis.base import Analysis, AnalysisError, AnalysisInputs, SeriesData, load_builtin
from curvis.analysis.compare.anova import holm_adjust
from curvis.analysis.result import CurveP, Kind, PDisplay, Result
from curvis.analysis.survival.compare import (
    Correction,
    GroupError,
    Ratio,
    Status,
    Weight,
    adjust,
    compare_survival,
)
from curvis.analysis.survival.compare_analysis import (
    NO_TEST,
    CompareSurvivalCurves,
    CompareSurvivalParams,
)
from curvis.charts.builder import default_spec, is_comparison, new_comparisons
from curvis.charts.data import NO_CURVE_P, compute, gather
from curvis.charts.legend import Corner, LegendLayout, LegendPlace, graph_layout, p_text_corner
from curvis.charts.richtext import Run
from curvis.charts.spec import ChartFamily, Comparisons, LegendPosition, PLabel, spec_problem
from tests.unit.charts_tables import survival_table

load_builtin()

A = ([2, 3, 5, 7, 9, 11, 13], [1, 1, 1, 0, 1, 1, 0])
B = ([4, 6, 8, 10, 12, 14, 16], [1, 0, 1, 1, 0, 1, 1])
C = ([1, 2, 2, 3, 4, 5, 6], [1, 1, 1, 1, 0, 1, 1])


def inputs(*groups: tuple[list[float], list[float]], unit: str = "d") -> AnalysisInputs:
    names = "ABCDEF"
    series = tuple(
        SeriesData(names[i], names[i], (np.array(t, float), np.array(e, float)))
        for i, (t, e) in enumerate(groups)
    )
    return AnalysisInputs("T", max(len(t) for t, _ in groups), series, time_unit=unit)


def run(*groups: tuple[list[float], list[float]], **params: str) -> Result:
    return CompareSurvivalCurves.run(inputs(*groups), CompareSurvivalParams(**params))


# --- statistics ------------------------------------------------------------------------


@given(st.lists(st.floats(0, 1, allow_nan=False), min_size=1, max_size=12))
def test_holm_matches_the_anova_helper_without_missing_values(p: list[float]) -> None:
    assert adjust(p, Correction.HOLM) == pytest.approx(holm_adjust(p))


def test_adjust_leaves_missing_p_values_out_of_the_count() -> None:
    assert adjust([0.01, math.nan, 0.04], Correction.BONFERRONI)[::2] == [0.02, 0.08]
    assert math.isnan(adjust([0.01, math.nan, 0.04], Correction.HOLM)[1])
    assert adjust([0.3, 0.6], Correction.BONFERRONI) == [0.6, 1.0]
    assert adjust([0.3], Correction.NONE) == [0.3]


def test_a_bad_group_is_named_by_its_index() -> None:
    with pytest.raises(GroupError) as found:
        compare_survival([[1, 2], [np.nan, np.nan]], [[1, 1], [1, 0]])
    assert found.value.group == 1
    with pytest.raises(GroupError, match="Events must be"):
        compare_survival([[1, 2], [3, 4]], [[1, 2], [1, 0]])
    with pytest.raises(ValueError, match="at least two groups"):
        compare_survival([[1, 2]], [[1, 1]])


def test_the_reciprocal_swaps_the_limits() -> None:
    back = Ratio(2.0, 1.0, 4.0).reciprocal()
    assert (back.estimate, back.lower, back.upper) == (0.5, 0.25, 1.0)
    assert not Ratio.none().defined


def test_swapping_two_groups_inverts_the_hazard_ratios() -> None:
    ab = compare_survival([A[0], B[0]], [A[1], B[1]]).all
    ba = compare_survival([B[0], A[0]], [B[1], A[1]]).all
    assert ab.two is not None and ba.two is not None
    assert ab.logrank.chisq == pytest.approx(ba.logrank.chisq, rel=1e-12)
    assert ab.two.hr_mh.estimate == pytest.approx(1 / ba.two.hr_mh.estimate, rel=1e-12)
    assert ab.two.hr_logrank.lower == pytest.approx(1 / ba.two.hr_logrank.upper, rel=1e-12)


def test_ten_thousand_subjects_take_little_time() -> None:
    rng = np.random.default_rng(1)
    time = [np.round(rng.exponential(10, 5000), 1), np.round(rng.exponential(14, 5000), 1)]
    event = [rng.integers(0, 2, 5000).astype(float) for _ in range(2)]
    result = compare_survival(time, event).all
    assert result.logrank.status is Status.RAN and result.logrank.p < 1e-6


# --- the analysis ------------------------------------------------------------------------


def test_two_groups_read_with_the_mantel_haenszel_hazard_ratio() -> None:
    result = run(A, B)
    assert result.method == "Log-rank (Mantel-Cox) test"
    assert result.summary.startswith("Survival of A and B does not differ significantly")
    assert "the hazard ratio A/B is" in result.summary
    assert [v.label for v in result.values] == ["P value", "Chi-square", "DF"]
    assert result.values[0].kind is Kind.P_VALUE
    titles = [t.title for t in result.tables]
    assert titles == ["Groups", "Tests", "Hazard ratio and ratio of medians"]
    ratios = [row[0] for row in result.tables[2].rows]
    assert ratios == [
        "Hazard ratio A/B (Mantel-Haenszel)",
        "Hazard ratio B/A (Mantel-Haenszel)",
        "Hazard ratio A/B (Log-rank)",
        "Hazard ratio B/A (Log-rank)",
        "Ratio of median survival A/B",
        "Ratio of median survival B/A",
    ]
    assert result.curve_p is not None and result.curve_p.test == "Log-rank"


def test_gehan_is_shown_first_when_chosen() -> None:
    result = run(A, B, test=Weight.GEHAN.value)
    assert result.method == "Gehan-Breslow-Wilcoxon test"
    assert result.curve_p is not None and result.curve_p.test == "Gehan-Breslow-Wilcoxon"
    assert any(n.startswith("Log-rank (Mantel-Cox) test: ") for n in result.notes)


def test_three_groups_have_a_trend_test_and_holm_adjusted_pairs() -> None:
    result = run(A, B, C)
    tests = {row[0]: row for row in result.tables[1].rows}
    assert "Log-rank test for trend" in tests and tests["Log-rank test for trend"][2] == 1
    pairs = result.tables[-1]
    assert pairs.title == "Pairs (Log-rank (Mantel-Cox) test)"
    assert [c.label for c in pairs.columns][:4] == [
        "Comparison",
        "Chi-square",
        "Unadjusted P value",
        "Adjusted P value",
    ]
    assert [row[0] for row in pairs.rows] == ["A vs. B", "A vs. C", "B vs. C"]
    raw = [float(row[2]) for row in pairs.rows]  # type: ignore[arg-type]
    assert [row[3] for row in pairs.rows] == pytest.approx(holm_adjust(raw))
    assert result.summary.endswith("; 1 of 3 pairs differs significantly.")
    assert any("scores the groups 1, 2, 3" in n for n in result.notes)
    assert any("Holm's method" in n for n in result.notes)


def test_pairs_without_a_correction_have_one_p_value_column() -> None:
    result = run(A, B, C, correction=Correction.NONE.value)
    pairs = result.tables[-1]
    assert [c.label for c in pairs.columns][2] == "P value"
    assert pairs.columns[2].kind is Kind.P_VALUE
    assert "not adjusted for multiple comparisons" in " ".join(result.notes)


def test_a_pair_without_a_test_says_so() -> None:
    censored = ([3, 5, 7], [0, 0, 0])
    result = run(A, censored, ([4, 6, 9], [0, 0, 0]))
    row = result.tables[-1].rows[-1]
    assert row[0] == "B vs. C" and row[2] == "No test" and row[3] == "No test"


def test_no_events_gives_no_p_value_and_says_why() -> None:
    result = run(([3, 5, 7], [0, 0, 0]), ([4, 6, 8], [0, 0, 0]))
    assert result.values == ()
    assert NO_TEST in result.warnings
    assert result.curve_p is None
    assert "cannot be compared" in result.summary


def test_a_pair_without_subjects_is_named() -> None:
    with pytest.raises(AnalysisError, match=r"^B: No subject has both"):
        run(A, ([math.nan], [1]))


def test_the_hazard_ratios_that_disagree_are_flagged() -> None:
    early = ([1, 2, 3, 4], [1, 1, 1, 1])
    late = ([10, 11, 12, 13, 14, 15, 16, 17, 18, 19], [1, 0, 1, 0, 1, 0, 1, 1, 0, 1])
    result = run(early, late)
    assert any("differ a lot" in w for w in result.warnings)


# --- the P value on survival graphs ------------------------------------------------------


def _survival_graph(result: Result | None, **changes: object) -> tuple[object, object, object]:
    table = survival_table()
    spec = replace(
        default_spec(table, ChartFamily.SURVIVAL),
        comparisons=Comparisons("cmp", PLabel.P_VALUE),
        **changes,  # type: ignore[arg-type]
    )
    results = {"cmp": result} if result is not None else {}
    return table, spec, compute(gather(table, spec, results, PDisplay.EXACT))


def test_the_graph_shows_the_test_and_its_p_value() -> None:
    result = Result("x", "y", curve_p=CurveP("Log-rank", 0.0346))
    _table, _spec, data = _survival_graph(result)
    assert data.p_text == "Log-rank\nP = 0.0346"  # type: ignore[attr-defined]


def test_without_a_p_value_the_graph_says_so() -> None:
    _table, _spec, data = _survival_graph(None)
    assert data.p_text == ""  # type: ignore[attr-defined]
    assert NO_CURVE_P in data.notes  # type: ignore[attr-defined]


def test_the_p_value_goes_in_a_free_corner_away_from_an_inside_legend() -> None:
    result = Result("x", "y", curve_p=CurveP("Log-rank", 0.0346))
    _t, spec, data = _survival_graph(
        result, aspect_ratio="wide", show_legend=True, legend_position=LegendPosition.INSIDE
    )
    from curvis.charts.legend import legend_names

    layout, legend = graph_layout(spec, data, legend_names(spec, data))  # type: ignore[arg-type]
    assert legend is not None and legend.place is LegendPlace.INSIDE
    assert p_text_corner(spec, data, layout, legend) is Corner.LOWER_LEFT  # type: ignore[arg-type]
    taken = LegendLayout(LegendPlace.INSIDE, 9.0, ((Run("a"),),), 1, corner=Corner.LOWER_LEFT)
    assert p_text_corner(spec, data, layout, taken) is not Corner.LOWER_LEFT  # type: ignore[arg-type]


def test_survival_graphs_take_compare_survival_curves_only() -> None:
    table = survival_table()
    spec = default_spec(table, ChartFamily.SURVIVAL)
    compare = Analysis("compare_survival", table.id, (), CompareSurvivalParams())
    km = Analysis("kaplan_meier", table.id, (), CompareSurvivalParams())
    assert is_comparison(compare, ChartFamily.SURVIVAL)
    assert not is_comparison(km, ChartFamily.SURVIVAL)
    assert not is_comparison(compare)  # not as brackets on a bar graph
    assert new_comparisons(spec, compare.id) == Comparisons(compare.id, PLabel.P_VALUE)
    assert spec_problem(replace(spec, comparisons=Comparisons(compare.id))) is None
