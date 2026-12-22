"""User-defined curve fits: initial-value rules, settings, JSON and .cvfit files, the
fit and the analysis (curvis.analysis.fit.user, curvis.analysis.fit.user_analysis)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from curvis.analysis.base import AnalysisInputs, SeriesData, get
from curvis.analysis.fit.engine import FitStatus
from curvis.analysis.fit.points import Points
from curvis.analysis.fit.user import (
    ParameterSetting,
    Rule,
    UserEquation,
    equation_from_json,
    equation_from_text,
    equation_to_json,
    equation_to_text,
    fit_file_content,
    fit_user_equation,
    read_fit_file,
)
from curvis.analysis.fit.user_analysis import UserFitParams, user_equation

DECAY = "Plateau + (Y0 - Plateau)*EXP(-K*X)"
T = np.array([0.0, 1, 2, 3, 4, 6, 8, 10, 15, 20, 30])


def decay(t: np.ndarray, plateau: float = 10.0, y0: float = 100.0, k: float = 0.15) -> np.ndarray:
    return plateau + (y0 - plateau) * np.exp(-k * t)


def noisy() -> np.ndarray:
    return decay(T) + np.array([1.0, -2, 0.5, 1.5, -1, 0.3, -0.7, 1.2, -0.4, 0.8, -0.6])


DECAY_EQUATION = UserEquation(
    "One-phase decay",
    DECAY,
    (
        ParameterSetting("Plateau", rule=Rule.Y_AT_X_MAX),
        ParameterSetting("Y0", rule=Rule.Y_AT_X_MIN),
        ParameterSetting("K", value=0.1),
    ),
)


# --- rules -------------------------------------------------------------------------


def test_rules() -> None:
    x = np.array([1.0, 1.0, 2.0, 3.0, 3.0, 4.0])
    y = np.array([5.0, 7.0, 9.0, 1.0, 9.0, 4.0])
    expected = {
        Rule.Y_AT_X_MIN: 6.0,
        Rule.Y_AT_X_MAX: 4.0,
        Rule.Y_MIN: 1.0,
        Rule.Y_MAX: 9.0,
        Rule.Y_MID: 5.0,
        Rule.X_MIN: 1.0,
        Rule.X_MAX: 4.0,
        Rule.X_MID: 2.5,
        Rule.X_AT_Y_MIN: 3.0,
        Rule.X_AT_Y_MAX: 2.0,  # 9 at X = 2 and X = 3: the smallest X
        Rule.X_AT_Y_MID: 1.0,  # 5 is nearest the middle Y (5), at X = 1
    }
    for rule, value in expected.items():
        assert rule.compute(x, y) == value, rule
        assert rule.label


def test_a_rule_without_points_is_nan() -> None:
    assert math.isnan(Rule.Y_MAX.compute(np.empty(0), np.empty(0)))


def test_initial_value_is_rule_times_factor() -> None:
    s = ParameterSetting("K", rule=Rule.X_MID, factor=0.5)
    assert s.initial(np.array([0.0, 10.0]), np.array([1.0, 2.0])) == 2.5
    assert ParameterSetting("K", value=3.0, fixed=7.0).initial(np.empty(0), np.empty(0)) == 7.0


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        (ParameterSetting("K", value=math.inf), "initial value of K"),
        (ParameterSetting("K", lower=2.0, upper=1.0), "lower limit of K"),
        (ParameterSetting("K", value=5.0, upper=1.0), "outside its limits"),
        (ParameterSetting("K", label="Rate", fixed=math.nan), "fixed value of Rate"),
    ],
)
def test_setting_problems(setting: ParameterSetting, message: str) -> None:
    problem = setting.problem()
    assert problem is not None and message in problem


def test_a_rule_may_start_outside_the_limits() -> None:
    assert ParameterSetting("K", rule=Rule.Y_MAX, upper=1.0).problem() is None


# --- JSON and files ----------------------------------------------------------------


def test_json_round_trip() -> None:
    e = UserEquation(
        "Mine",
        DECAY,
        (
            ParameterSetting("Plateau", label="Floor", rule=Rule.Y_MIN, factor=0.5),
            ParameterSetting("Y0", value=100.0, lower=0.0),
            ParameterSetting("K", fixed=0.2, upper=1.0),
        ),
    )
    assert equation_from_json(equation_to_json(e)) == e
    assert equation_from_text(equation_to_text(e)) == e
    assert equation_to_json(e)["parameters"][1]["lower"] == 0.0


@pytest.mark.parametrize(
    "data",
    [[], {"name": "a"}, {"name": "a", "equation": "A*X", "parameters": {}}, {"version": 99}],
)
def test_bad_json_is_refused(data: object) -> None:
    with pytest.raises(ValueError):
        equation_from_json(data)


def test_fit_file_round_trip_gives_new_ids() -> None:
    read = read_fit_file(fit_file_content([DECAY_EQUATION]))
    assert len(read) == 1
    assert read[0].id != DECAY_EQUATION.id
    assert (read[0].name, read[0].equation, read[0].parameters) == (
        DECAY_EQUATION.name,
        DECAY_EQUATION.equation,
        DECAY_EQUATION.parameters,
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "not a Curvis equation file"),
        ('{"format": "curvis-style"}', "not a Curvis equation file"),
        ('{"format": "curvis-fit", "version": 2, "equations": []}', "newer version"),
        ('{"format": "curvis-fit", "version": 1, "equations": []}', "no equations"),
        ('{"format": "curvis-fit", "version": 1, "equations": [{"x": 1}]}', "damaged"),
    ],
)
def test_bad_fit_files(text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        read_fit_file(text)


# --- fitting -----------------------------------------------------------------------


def test_fit_from_rules() -> None:
    f = fit_user_equation(DECAY_EQUATION, Points(T, noisy()))
    assert f.ok
    assert f.value("K") == pytest.approx(0.15, rel=0.05)
    assert f.names == ("Plateau", "Y0", "K")


def test_fixed_and_bounded() -> None:
    e = UserEquation(
        "d",
        DECAY,
        (
            ParameterSetting("Plateau", fixed=10.0),
            ParameterSetting("Y0", value=90.0),
            ParameterSetting("K", value=0.1, upper=0.12),
        ),
    )
    f = fit_user_equation(e, Points(T, noisy()))
    assert f.status is FitStatus.AMBIGUOUS
    assert "K ended on its limit" in f.message
    assert not f.free[0]


def test_a_small_value_is_not_on_a_bound_of_0() -> None:
    """Kd = 1.5e-10 M with Kd >= 0: near 0 only in these units."""
    x = np.array([0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32]) * 1e-10
    y = 800 * x / (1.5e-10 + x) + np.array([5.0, -8, 6, -4, 9, -7, 3, -5, 4])
    e = UserEquation(
        "molar",
        "Bmax*X/(Kd + X)",
        (ParameterSetting("Bmax", value=700.0), ParameterSetting("Kd", value=2e-10, lower=0.0)),
    )
    f = fit_user_equation(e, Points(x, y))
    assert f.status is FitStatus.OK, f.message
    assert f.value("Kd") == pytest.approx(1.5e-10, rel=0.1)


def test_no_value_at_the_initial_values_says_where() -> None:
    e = UserEquation("log", "A*LN(X) + B", (ParameterSetting("A"), ParameterSetting("B")))
    f = fit_user_equation(e, Points(np.array([0.0, 1.0, 3.0, 4.0]), np.array([0.0, 1, 2, 3])))
    assert not f.converged
    assert "no value at X = 0" in f.message


def test_a_zero_control_is_the_plateau_of_a_log_dose_equation() -> None:
    """LOG10(0) = -inf in an equation: the 0 control is used, at the curve's limit
    (Bottom), as in the built-in dose-response fits."""
    e = UserEquation(
        "dose",
        "Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - LOG10(X))*Hill))",
        (
            ParameterSetting("Bottom", rule=Rule.Y_MIN),
            ParameterSetting("Top", rule=Rule.Y_MAX),
            ParameterSetting("LogEC50", value=0.0),
            ParameterSetting("Hill", value=1.0),
        ),
    )
    x = np.array([0.0, 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30, 100])
    y = 5 + 85 / (1 + 10 ** ((0.2 - np.log10(x, where=x > 0, out=np.full(10, -np.inf))) * 1.1))
    y = y + np.array([0.8, -0.5, 0.3, -1.1, 0.6, 0.2, -0.4, 0.9, -0.3, 0.1])
    f = fit_user_equation(e, Points(x, y))
    assert f.ok
    assert f.n == 10
    fit, low, high = f.band(np.array([0.0]))
    assert fit[0] == f.value("Bottom")
    assert low[0] < fit[0] < high[0]


def test_constants_are_used() -> None:
    e = UserEquation("c", "A*X + T", (ParameterSetting("A"),))
    f = fit_user_equation(e, Points(np.array([0.0, 1, 2]), np.array([5.0, 7, 9])), {"T": 5.0})
    assert f.converged
    assert f.value("A") == pytest.approx(2.0)


# --- the analysis --------------------------------------------------------------------


def params(e: UserEquation = DECAY_EQUATION, x_range: str = "") -> UserFitParams:
    return UserFitParams(x_range=x_range, equation=equation_to_text(e))


def inputs(*columns: np.ndarray, constants: dict[str, float] | None = None) -> AnalysisInputs:
    series = tuple(SeriesData(f"s{i}", f"Series {i + 1}", (c,)) for i, c in enumerate(columns))
    return AnalysisInputs("Data", len(T), series, T.copy(), "Time", constants=constants or {})


def test_analysis_fits_every_series() -> None:
    kind = get("user_fit")
    result = kind.run(inputs(noisy(), decay(T, 0.0, 50.0, 0.3)), params())
    assert result.method == "User-defined equation fit (least squares)"
    assert result.summary == "Fitted the equation to all 2 series."
    table = result.tables[0]
    labels = [row[0] for row in table.rows]
    assert labels[:4] == ["Fit", "Plateau", "Y0", "K"]
    assert "Equation: Y = Plateau + (Y0 - Plateau)*EXP(-K*X)" in result.notes
    assert len(result.curves) == 2


def test_analysis_title_is_the_equation_name() -> None:
    kind = get("user_fit")
    assert kind.title(params()) == "One-phase decay"
    assert kind.title(UserFitParams()) == "User-defined equation"


def test_analysis_with_a_constant_and_fixed_value() -> None:
    e = UserEquation(
        "Offset", "A*X + T + B", (ParameterSetting("A"), ParameterSetting("B", fixed=1.0))
    )
    y = 2 * T + 6
    result = get("user_fit").run(inputs(y, constants={"T": 5.0}), params(e))
    rows = {row[0]: row[1:] for row in result.tables[0].rows}
    assert rows["A"][0] == pytest.approx(2.0)
    assert rows["SE of B"] == ("(fixed)",)
    assert "Constants: T = 5.000." in result.notes
    assert "Fixed: B = 1.000." in result.notes


def test_a_deleted_constant_becomes_a_parameter_and_stops_the_fit() -> None:
    from curvis.analysis.base import AnalysisError

    e = UserEquation("Offset", "A*X + T", (ParameterSetting("A"),))
    with pytest.raises(AnalysisError, match="T is now a parameter"):
        get("user_fit").run(inputs(2 * T + 5), params(e))


def test_check_messages() -> None:
    from curvis.data import Column, Table

    table = Table("t", [Column.new("x", "X", T), Column.new("y", "Y", noisy())])
    kind = get("user_fit")
    ids = kind.default_inputs(table)
    assert kind.check(table, ids, params()) is None
    assert "Choose an equation" in (kind.check(table, ids, UserFitParams()) or "")
    bad = UserEquation("b", "A*X +", ())
    assert "cannot be used" in (kind.check(table, ids, params(bad)) or "")
    all_fixed = UserEquation("f", "A*X", (ParameterSetting("A", fixed=1.0),))
    assert "at least one parameter" in (kind.check(table, ids, params(all_fixed)) or "")


def test_sketch_uses_initial_values() -> None:
    kind = get("user_fit")
    data = kind.sketch_data_with(params(), T, noisy())  # type: ignore[attr-defined]
    assert data is not None
    without = kind.sketch_data(params())
    assert without is not None


def test_damaged_equation_text_reads_as_none() -> None:
    assert user_equation(UserFitParams(equation="{")) is None
