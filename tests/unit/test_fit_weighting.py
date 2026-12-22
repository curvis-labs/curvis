"""Weighting, row means and fit diagnostics (step 9.4): the bookkeeping and the curve-fit
analyses with the options set. The numbers themselves are checked against R in
tests/validation (weighted_fit and fit_diagnostics fixtures)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from curvis.analysis.base import AnalysisError, AnalysisInputs, SeriesData, get
from curvis.analysis.fit.analyses import (
    WEIGHTING_CHOICES,
    DecayParams,
    Hill4Params,
    LinearParams,
)
from curvis.analysis.fit.points import ALL_X
from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation, equation_to_text
from curvis.analysis.fit.user_analysis import UserFitParams
from curvis.analysis.fit.weighting import (
    Weighting,
    fit_diagnostics,
    fixed_weights,
    runs_p,
    runs_test,
    table_points,
    weighable,
)
from curvis.analysis.result import Result

X = np.arange(1.0, 9.0)
RNG = np.random.default_rng(94)


def line(scale: float = 0.05) -> np.ndarray:
    return 2 + 3 * X + RNG.normal(0, scale * X)


def inputs(
    *series: tuple[np.ndarray, ...], x: np.ndarray = X, error: bool = False
) -> AnalysisInputs:
    out = []
    for i, cols in enumerate(series):
        if error:
            out.append(SeriesData(f"s{i}", f"S{i + 1}", cols[:1], error=cols[1]))
        else:
            out.append(SeriesData(f"s{i}", f"S{i + 1}", cols))
    return AnalysisInputs("Data", len(x), tuple(out), x.copy(), "X")


def table(result: Result, title: str) -> tuple[tuple[object, ...], ...]:
    return next(t for t in result.tables if t.title == title).rows


# --- module ----------------------------------------------------------------------------


def test_choices_match_the_enum() -> None:
    assert [v for v, _ in WEIGHTING_CHOICES] == [w.value for w in Weighting]


def test_row_means_and_sd() -> None:
    t = table_points(
        np.array([1.0, 2.0, 3.0]),
        [np.array([1.0, 2.0, np.nan]), np.array([3.0, np.nan, 5.0])],
        ALL_X,
        means=True,
    )
    assert t.points.y.tolist() == [2.0, 2.0, 5.0]
    assert t.sd is not None
    assert t.sd[0] == pytest.approx(math.sqrt(2))
    assert math.isnan(t.sd[1]) and math.isnan(t.sd[2])


def test_sd2_uses_the_error_column_without_replicates() -> None:
    t = table_points(
        np.array([1.0, 2.0, 3.0]), [np.array([1.0, 2.0, 3.0])], ALL_X,
        error=np.array([0.5, np.nan, 0.0]),
    )  # fmt: skip
    t, dropped = weighable(Weighting.SD2, t)
    assert dropped == 2
    assert fixed_weights(Weighting.SD2, t).tolist() == [4.0]


def test_x_weights_leave_out_x_zero() -> None:
    t = table_points(np.array([0.0, 2.0, 4.0]), [np.array([1.0, 2.0, 3.0])], ALL_X)
    t, dropped = weighable(Weighting.X2, t)
    assert dropped == 1
    assert fixed_weights(Weighting.X2, t).tolist() == [0.25, 0.0625]


def test_runs_p_small_cases() -> None:
    # 2 above, 2 below: 6 orderings; 2 runs in 2 of them (AABB, BBAA)
    assert runs_p(2, 2, 2) == pytest.approx(2 / 6)
    assert runs_p(4, 2, 2) == pytest.approx(1.0)


def test_runs_test_counts_one_value_per_x() -> None:
    x = np.array([1.0, 1.0, 2.0, 2.0, 3.0, 3.0])
    r = np.array([1.0, 3.0, -1.0, -2.0, 1.0, 1.0])
    out = runs_test(x, r, np.ones(6))
    assert (out.n_above, out.n_below, out.runs) == (2, 1, 3.0)


def test_replicates_test_needs_replicates() -> None:
    x = [np.array([1.0, 2.0, 3.0, 4.0])]
    d = fit_diagnostics(x, [np.array([1.0, 2.0, 3.0, 5.0])], [np.array([1.0, 2.0, 3.0, 4.0])],
                        [np.ones(4)], 2)  # fmt: skip
    assert not d.replicates.ran


# --- analyses ---------------------------------------------------------------------------


def test_unweighted_has_no_notes_and_residuals_are_y_minus_curve() -> None:
    a, b = line(), line()
    result = get("linear_regression").run(inputs((a, b)), LinearParams())
    assert result.notes == ()
    res = result.residuals[0]
    assert len(res.x) == 16
    assert np.allclose(np.array(res.y) - np.array(res.fitted), res.residual)
    assert res.weighted == res.residual


def test_relative_weighting_changes_the_fit_and_says_so() -> None:
    a, b = line(), line()
    plain = get("linear_regression").run(inputs((a, b)), LinearParams())
    weighted = get("linear_regression").run(inputs((a, b)), LinearParams(weighting="1/y2"))
    slope = lambda r: dict(table(r, "Best-fit values"))["Slope"]  # noqa: E731
    assert slope(plain) != slope(weighted)
    assert any("1/Y²" in n for n in weighted.notes)
    res = weighted.residuals[0]
    assert np.allclose(res.weighted, np.array(res.residual) / np.array(res.fitted))


def test_means_fit_one_point_per_row() -> None:
    result = get("linear_regression").run(inputs((line(), line())), LinearParams(means=True))
    assert dict(table(result, "Best-fit values"))["Number of points"] == "8"
    assert "Each row's mean was fitted as one point." in result.notes


def test_sd2_from_an_error_column() -> None:
    y = line()
    result = get("linear_regression").run(
        inputs((y, 0.05 * X), error=True), LinearParams(weighting="1/sd2")
    )
    assert dict(table(result, "Best-fit values"))["Fit"] == "OK"
    assert any("1/SD²" in n for n in result.notes)


def test_sd2_without_any_sd_has_no_fit() -> None:
    result = get("linear_regression").run(inputs((line(),)), LinearParams(weighting="1/sd2"))
    assert any("8 points left out" in n for n in result.notes)
    assert result.residuals == ()


def test_diagnostics_tables_only_when_asked() -> None:
    data = inputs((line(), line()))
    assert len(get("linear_regression").run(data, LinearParams()).tables) == 1
    result = get("linear_regression").run(
        data, LinearParams(runs_test=True, replicates_test=True, residual_normality=True)
    )
    titles = [t.title for t in result.tables]
    assert titles[1:] == ["Runs test", "Replicates test (lack of fit)", "Normality of residuals"]
    runs = table(result, "Runs test")[0]
    assert runs[0] == "S1" and runs[1] + runs[2] == 8  # type: ignore[operator]


def test_wrong_model_fails_the_runs_and_replicates_tests() -> None:
    x = np.repeat(np.arange(1.0, 13.0), 1)
    y = (x - 6.5) ** 2
    data = inputs((y + RNG.normal(0, 0.1, 12), y + RNG.normal(0, 0.1, 12)), x=x)
    result = get("linear_regression").run(data, LinearParams(runs_test=True, replicates_test=True))
    assert any("runs test" in w for w in result.warnings)
    assert any("lack of fit" in w for w in result.warnings)


def test_weighted_decay_dose_response_and_user_fit() -> None:
    t = np.array([0, 1, 2, 3, 4, 6, 8, 10, 15, 20], dtype=np.float64)
    y = 10 + 90 * np.exp(-0.2 * t)
    data = inputs((y * (1 + RNG.normal(0, 0.03, 10)), y * (1 + RNG.normal(0, 0.03, 10))), x=t)
    r = get("exp_decay").run(data, DecayParams(weighting="1/y2", residual_normality=True))
    assert dict(table(r, "Best-fit values"))["Fit"] == "OK"
    assert r.residuals
    e = UserEquation(
        "Decay", "Plateau + (Y0 - Plateau)*EXP(-K*X)",
        (ParameterSetting("Plateau", rule=Rule("y_min")),
         ParameterSetting("Y0", rule=Rule("y_at_x_min")), ParameterSetting("K", value=0.1)),
    )  # fmt: skip
    u = get("user_fit").run(data, UserFitParams(equation=equation_to_text(e), weighting="1/y2"))
    assert dict(table(u, "Best-fit values"))["Fit"] == "OK"
    # the same model, the same weighting: the same fit
    k = dict(table(r, "Best-fit values"))["K"]
    assert dict(table(u, "Best-fit values"))["K"] == pytest.approx(k, rel=1e-6)
    conc = np.array([1e-9, 3e-9, 1e-8, 3e-8, 1e-7, 3e-7, 1e-6, 3e-6])
    resp = 5 + 95 / (1 + (3e-8 / conc))
    h = get("hill_4pl").run(
        inputs((resp + RNG.normal(0, 2, 8), resp + RNG.normal(0, 2, 8)), x=conc),
        Hill4Params(weighting="1/y"),
    )
    assert dict(table(h, "Best-fit values"))["Fit"] == "OK"


def test_shared_weighted_fit_reports_all_series() -> None:
    a, b = line(), 1 + 3 * X + RNG.normal(0, 0.05 * X)
    result = get("linear_regression").run(
        inputs((a,), (b,)),
        LinearParams(shared="b1", weighting="1/x", replicates_test=True, runs_test=True),
    )
    assert [r[0] for r in table(result, "Runs test")] == ["S1", "S2"]
    assert [r[0] for r in table(result, "Replicates test (lack of fit)")] == ["All series"]
    assert len(result.residuals) == 2


def test_unknown_weighting_is_an_error() -> None:
    with pytest.raises(AnalysisError, match="no weighting"):
        get("linear_regression").run(inputs((line(),)), LinearParams(weighting="1/z"))
