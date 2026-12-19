"""Shared parameters and comparing fits (step 9.3): the engine's bookkeeping and the
curve-fit analyses with Share and Compare set. The numbers themselves are checked
against R in tests/validation (global_fit fixtures)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from curvis.analysis.base import AnalysisError, AnalysisInputs, SeriesData, get
from curvis.analysis.fit.analyses import DecayParams, Hill4Params, LinearParams
from curvis.analysis.fit.engine import Constraints
from curvis.analysis.fit.global_fit import (
    ALL_PARAMETERS,
    Comparison,
    GlobalModel,
    aicc,
    compare_fits,
    fit_global,
    nested_shared,
    polynomial_model,
)
from curvis.analysis.fit.global_results import percent
from curvis.analysis.fit.kinetics import EXP_DECAY
from curvis.analysis.fit.points import Points
from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation, equation_to_text
from curvis.analysis.fit.user_analysis import UserFitParams

T = np.array([0, 1, 2, 3, 4, 6, 8, 10, 15, 20, 30], dtype=np.float64)
RNG = np.random.default_rng(93)


def decay(k: float, y0: float = 100.0, plateau: float = 10.0) -> np.ndarray:
    return plateau + (y0 - plateau) * np.exp(-k * T) + RNG.normal(0, 2, len(T))


def inputs(*columns: np.ndarray, x: np.ndarray = T) -> AnalysisInputs:
    series = tuple(SeriesData(f"s{i}", f"Series {i + 1}", (c,)) for i, c in enumerate(columns))
    return AnalysisInputs("Data", len(x), series, x.copy(), "X")


# --- engine ----------------------------------------------------------------------------


def test_theta_holds_shared_parameters_once() -> None:
    gm = GlobalModel(EXP_DECAY.model, [3, 4], ["plateau"], {"y0": 100.0})
    assert gm.parameters == ("plateau", "k_1", "k_2")
    p = gm.expand(np.array([10.0, 0.1, 0.2]))
    assert p.tolist() == [[100.0, 10.0, 0.1], [100.0, 10.0, 0.2]]
    assert gm.theta_from(p).tolist() == [10.0, 0.1, 0.2]


def test_jacobian_of_a_shared_parameter_spans_every_series() -> None:
    gm = GlobalModel(polynomial_model(1), [2, 3], ["b1"], {})
    x = np.array([1.0, 2.0, 1.0, 2.0, 3.0])
    jac = gm.jacobian(x, np.array([0.0, 0.0, 2.0]))
    assert gm.parameters == ("b0_1", "b0_2", "b1")
    assert jac is not None
    assert jac[:, 0].tolist() == [1, 1, 0, 0, 0]
    assert jac[:, 1].tolist() == [0, 0, 1, 1, 1]
    assert jac[:, 2].tolist() == x.tolist()


def test_views_share_values_and_the_joint_df() -> None:
    a, b = decay(0.15), decay(0.3)
    pts = [Points(T, a), Points(T, b)]
    g = fit_global(EXP_DECAY.model, pts, ["y0", "plateau"], starts=[np.array([[100, 10, 0.1]] * 2)])
    assert g.ok
    v1, v2 = g.series
    assert v1.value("y0") == v2.value("y0")
    assert v1.value("k") != v2.value("k")
    assert v1.df == v2.df == 22 - 4
    assert v1.se[0] == v2.se[0]
    assert v1.n == v2.n == 11
    assert v1.cov.shape == (3, 3)


def test_nested_models() -> None:
    free = ["bottom", "top", "log_ec50", "hill_slope"]
    assert nested_shared(free, ["hill_slope"], "log_ec50") == (
        ("log_ec50", "hill_slope"),
        ("hill_slope",),
    )
    # The compared parameter shared in the fit as set: the alternative frees it.
    assert nested_shared(free, ["log_ec50"], "log_ec50") == (("log_ec50",), ())
    assert nested_shared(free, ["top"], ALL_PARAMETERS) == (tuple(free), ("top",))
    with pytest.raises(ValueError):
        nested_shared(free, [], "nonsense")


def test_aicc_needs_degrees_of_freedom() -> None:
    assert math.isnan(aicc(4, 1.0, 3))
    assert math.isnan(aicc(10, 0.0, 2))
    assert aicc(10, 2.0, 2) == pytest.approx(10 * math.log(0.2) + 6 + 24 / 6)


def test_probability_and_preference() -> None:
    c = Comparison(10.0, 8, 5.0, 6, 3.0, 2, 6, 0.04, 12.0, 8.0)
    assert c.prefer_alt_f is True
    assert c.aicc_difference == 4.0
    assert c.probability_alt == pytest.approx(1 / (1 + math.exp(-2)))
    assert c.prefer_alt_aicc is True
    assert percent(0.999999) == "> 99.99%"
    assert percent(0.25) == "25%"


def test_identical_series_give_f_zero() -> None:
    a = decay(0.2)
    pts = [Points(T, a), Points(T, a.copy())]
    start = [np.array([[100, 10, 0.2]] * 2)]
    null = fit_global(EXP_DECAY.model, pts, ["y0", "plateau", "k"], starts=start)
    alt = fit_global(EXP_DECAY.model, pts, [], starts=start)
    c = compare_fits(null, alt)
    assert (c.f, c.p_value) == (0.0, 1.0)


def test_a_failed_fit_gives_no_comparison() -> None:
    flat = np.full(len(T), 5.0)
    pts = [Points(T, flat), Points(T, flat)]
    start = [np.array([[100, 10, 0.2]] * 2)]
    null = fit_global(EXP_DECAY.model, pts, ["k"], Constraints(), start)
    alt = fit_global(EXP_DECAY.model, pts, [], Constraints(), start)
    c = compare_fits(null, alt)
    assert not c.has_f and "no comparison" in c.reason


# --- analyses ----------------------------------------------------------------------------


def test_decay_compare_rate_constants() -> None:
    kind = get("exp_decay")
    params = DecayParams(shared="y0, plateau", compare="k")
    result = kind.run(inputs(decay(0.15), decay(0.3), decay(0.22)), params)
    assert result.summary.startswith("K differs between the series (F(2, 28) = ")
    assert result.summary.endswith("a K for each series is preferred.")
    assert [t.title for t in result.tables] == [
        "Best-fit values: a K for each series",
        "Best-fit values: one K for all series",
        "Comparison of fits (Extra sum-of-squares F test)",
    ]
    values = {v.label: v.value for v in result.values}
    assert values["DFn"] == 2 and values["DFd"] == 28
    assert values["P value"] < 0.001
    assert any(n.startswith("Shared between the series: Y0, Plateau") for n in result.notes)
    rows = {row[0]: row[1:] for row in result.tables[0].rows}
    assert rows["Y0"][0] == rows["Y0"][1] == rows["Y0"][2]
    assert len(set(rows["K"])) == 3
    assert rows["Degrees of freedom"] == ("28", "28", "28")
    assert len(result.curves) == 3


def test_one_curve_with_aicc() -> None:
    kind = get("exp_decay")
    a = decay(0.2)
    params = DecayParams(compare=ALL_PARAMETERS, compare_method="aicc")
    result = kind.run(inputs(a, decay(0.2)), params)
    assert "is more likely to be correct" in result.summary
    labels = [v.label for v in result.values]
    assert "Probability that the more complex model is correct" in labels


def test_sharing_without_comparison() -> None:
    kind = get("hill_4pl")
    conc = 10.0 ** np.arange(-10, -4.5, 0.5)
    y1 = 2 + 96 / (1 + 10 ** ((-7.5 - np.log10(conc)) * 1.1)) + RNG.normal(0, 3, len(conc))
    y2 = 2 + 96 / (1 + 10 ** ((-6.5 - np.log10(conc)) * 1.1)) + RNG.normal(0, 3, len(conc))
    params = Hill4Params(shared="bottom, top, hill_slope")
    result = kind.run(inputs(y1, y2, x=conc), params)
    assert result.tables[0].title == "Best-fit values"
    rows = {row[0]: row[1:] for row in result.tables[0].rows}
    assert rows["Hill slope"][0] == rows["Hill slope"][1]
    assert rows["EC50"][0] != rows["EC50"][1]
    assert not result.values


def test_lines_compare_slopes() -> None:
    x = np.arange(1.0, 11.0)
    params = LinearParams(compare="b1")
    result = get("linear_regression").run(
        inputs(2 + 1.5 * x + RNG.normal(0, 0.5, 10), 4 + 2.5 * x + RNG.normal(0, 0.5, 10), x=x),
        params,
    )
    assert result.summary.startswith("Slope differs between the series")


def test_user_equation_shares_a_parameter() -> None:
    e = UserEquation(
        "Decay",
        "Plateau + (Y0 - Plateau)*EXP(-K*X)",
        (
            ParameterSetting("Plateau", rule=Rule("y_min")),
            ParameterSetting("Y0", rule=Rule("y_at_x_min")),
            ParameterSetting("K", value=0.1),
        ),
    )
    params = UserFitParams(equation=equation_to_text(e), shared="Plateau", compare="K")
    result = get("user_fit").run(inputs(decay(0.15), decay(0.3)), params)
    assert result.summary.startswith("K differs between the series")


def test_sharing_needs_two_series() -> None:
    with pytest.raises(AnalysisError, match="two or more series"):
        get("exp_decay").run(inputs(decay(0.2)), DecayParams(shared="plateau"))


def test_check_refuses_unknown_and_fixed_parameters() -> None:
    from curvis.data import Column, Table

    table = Table(
        "t",
        [
            Column.new("x", "X", T),
            Column.new("a", "Y", decay(0.1)),
            Column.new("b", "Y", decay(0.2)),
        ],
    )
    kind = get("exp_decay")
    ids = kind.default_inputs(table)
    assert kind.check(table, ids, DecayParams(shared="plateau", compare="k")) is None
    assert "no parameter" in (kind.check(table, ids, DecayParams(shared="nope")) or "")
    fixed = DecayParams(fixed="plateau = 10", compare="plateau")
    assert "is fixed" in (kind.check(table, ids, fixed) or "")
    every = DecayParams(shared="y0, plateau, k", compare=ALL_PARAMETERS)
    assert "nothing to compare" in (kind.check(table, ids, every) or "")
    assert "two or more series" in (kind.check(table, ids[:1], DecayParams(compare="k")) or "")
