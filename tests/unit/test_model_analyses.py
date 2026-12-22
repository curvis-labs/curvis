"""The curve-fit analyses of step 9.6: the text of their results, their warnings and the
radioligand values of competitive binding. The numbers are validated against R in
tests/validation (test_fit_analyses.py)."""

import math

import numpy as np
import pytest

from curvis.analysis import base
from curvis.analysis.base import AnalysisInputs, SeriesData
from curvis.analysis.fit.model_analyses import CompetitiveParams
from curvis.analysis.result import Result
from curvis.data import Column, Table

CONC = 10.0 ** np.arange(-10, -3.9, 0.5)
RNG = np.random.default_rng(96)


def run(type_id: str, x: np.ndarray, y: np.ndarray, sd: float, **params: object) -> Result:
    """The analysis on three noisy replicates of ``y``."""
    kind = base.get(type_id)
    columns = tuple(y + RNG.normal(0, sd, len(y)) for _ in range(3))
    inputs = AnalysisInputs("T", len(x), (SeriesData("s", "Drug", columns),), x, "X")
    return kind.run(inputs, kind.params_type(**params))


def rows(result: Result) -> dict[str, object]:
    return {str(row[0]): row[1] for row in result.tables[0].rows}


def value(result: Result, label: str) -> float:
    return float(rows(result)[label])  # type: ignore[arg-type]


def table(x: list[float]) -> Table:
    return Table("T", [Column.new("x", "X", x), Column.new("y", "Y", x)])


# --- competitive binding ---------------------------------------------------------------------


def competition(**params: object) -> Result:
    return run("competitive_binding", CONC, 10 + 90 / (1 + CONC / 1e-7), 2, **params)


def test_ki_is_the_ic50_over_one_plus_the_radioligand_over_its_kd() -> None:
    result = competition(radioligand="2", radioligand_kd="0.5")
    assert value(result, "Ki") == pytest.approx(value(result, "IC50") / 5)
    assert value(result, "Upper 95% CI of Ki") == pytest.approx(
        value(result, "Upper 95% CI of IC50") / 5
    )
    assert "and its Ki is " in result.summary
    assert any("The two count as known exactly" in n for n in result.notes)


@pytest.mark.parametrize("given", [{}, {"radioligand": "2"}, {"radioligand_kd": "0.5"}])
def test_without_both_radioligand_values_a_note_says_what_ki_needs(given: dict[str, str]) -> None:
    result = competition(**given)
    assert "Ki" not in rows(result) and "IC50" in rows(result)
    assert any(
        n.startswith("To get Ki, fill in the radioligand concentration") for n in result.notes
    )


@pytest.mark.parametrize(
    ("radioligand", "kd", "message"),
    [
        ("-1", "2", "The radioligand concentration must be 0 or more."),
        ("1", "0", "The radioligand Kd must be above 0."),
        ("1", "-2", "The radioligand Kd must be above 0."),
        ("some", "2", "radioligand concentration"),
        ("inf", "2", "radioligand concentration"),
        ("1", "nan", "radioligand Kd"),
    ],
)
def test_radioligand_values_that_cannot_be_are_refused(
    radioligand: str, kd: str, message: str
) -> None:
    kind = base.get("competitive_binding")
    params = CompetitiveParams(radioligand=radioligand, radioligand_kd=kd)
    problem = kind.check(table([1.0, 2.0, 3.0, 4.0]), ("y",), params)
    assert problem is not None and message.lower() in problem.lower()


def test_a_radioligand_concentration_of_zero_gives_the_ic50_as_ki() -> None:
    result = competition(radioligand="0", radioligand_kd="0.5")
    assert value(result, "Ki") == pytest.approx(value(result, "IC50"))


# --- warnings --------------------------------------------------------------------------------


def test_weak_inhibition_warns_with_either_interval() -> None:
    x = np.array([0.5, 1, 2, 4, 8, 16, 32, 64.0])
    rng = np.random.default_rng(0)
    y = 100 * x / (4 + x + x**2 / 1000) + rng.normal(0, 3, len(x))
    kind = base.get("substrate_inhibition")
    inputs = AnalysisInputs("T", len(x), (SeriesData("s", "E", (y,)),), x, "S")
    for intervals, low_or_open in (("profile", math.inf), ("symmetric", 0.0)):
        result = kind.run(inputs, kind.params_type(intervals=intervals))  # type: ignore[call-arg]
        assert rows(result)["Fit"] == "OK"
        if intervals == "profile":
            assert value(result, "Upper 95% CI of Ki") == low_or_open
        else:
            assert value(result, "Lower 95% CI of Ki") <= low_or_open
        assert any("do not show inhibition" in w for w in result.warnings), intervals


def test_clear_inhibition_does_not_warn() -> None:
    x = np.array([0.5, 1, 2, 4, 8, 16, 32, 64.0])
    result = run("substrate_inhibition", x, 100 * x / (2 + x + x**2 / 20), 1)
    assert result.warnings == ()
    assert result.summary.startswith("Drug has Vmax = ")


def test_binding_that_does_not_level_off_is_an_extrapolation() -> None:
    x = np.array([1, 2, 3, 4, 6, 8, 10.0])
    result = run("one_site_binding", x, 100 * x / (30 + x), 0.2)
    assert any("Kd is above the highest concentration" in w for w in result.warnings)
    assert any("subtract the nonspecific binding first" in n for n in result.notes)


def test_a_slow_phase_longer_than_the_data_is_an_extrapolation() -> None:
    t = np.arange(0, 12.0, 0.5)
    y = 10 + 90 * (0.5 * np.exp(-2 * t) + 0.5 * np.exp(-0.04 * t))
    result = run("two_phase_decay", t, y, 0.05)
    assert rows(result)["Fit"] == "OK"
    assert any("half-life of the slow phase is longer" in w for w in result.warnings)
    assert "decays in two phases, with half-lives of" in result.summary


def test_phases_in_opposite_directions_warn() -> None:
    t = np.arange(0, 30.0)
    y = 10 + 90 * (-0.6 * np.exp(-0.8 * t) + 1.6 * np.exp(-0.1 * t))
    result = run("two_phase_decay", t, y, 0.2)
    assert rows(result)["Fit"] == "OK"
    assert any("FracFast is outside 0 to 1" in w for w in result.warnings)


def test_a_v50_outside_the_data_is_an_extrapolation() -> None:
    v = np.arange(-80, 1.0, 10)
    result = run("boltzmann", v, 1 / (1 + np.exp((5 - v) / 12)), 0.001)
    assert rows(result)["Fit"] == "OK"
    assert any("V50 is outside the range" in w for w in result.warnings)


def test_a_falling_boltzmann_curve_has_a_negative_slope() -> None:
    v = np.arange(-100, 21.0, 10)
    result = run("boltzmann", v, 1 / (1 + np.exp((v + 45) / 7)), 0.02)
    assert value(result, "Slope") < 0
    assert result.summary.startswith("The curve of Drug falls with V50 = ")


def test_growth_that_has_not_slowed_down_is_an_extrapolation() -> None:
    t = np.arange(0, 9.0)
    result = run("gompertz_growth", t, 1000 * (2 / 1000) ** np.exp(-0.15 * t), 0.3)
    assert rows(result)["Fit"] == "OK"
    assert any("YM is more than twice the largest Y" in w for w in result.warnings)


def test_growth_that_speeds_up_gives_no_fit_or_warns() -> None:
    """The automatic initial values look for growth that slows down. With YM known, K < 0
    can be fitted; it is reported with a warning."""
    t = np.arange(0, 11.0)
    y = 5 ** np.exp(0.08 * t)
    assert rows(run("gompertz_growth", t, y, 0.02))["Fit"] == "Not converged"
    result = run("gompertz_growth", t, y, 0.02, fixed="YM = 1")
    assert rows(result)["Fit"] == "OK" and value(result, "K") < 0
    assert any("K is negative" in w for w in result.warnings)


def test_two_sites_are_reported_with_the_higher_affinity_first() -> None:
    x = np.geomspace(0.05, 500, 16)
    result = run("two_site_binding", x, 40 * x / (0.5 + x) + 60 * x / (20 + x), 0.3)
    assert value(result, "Kd 1") < value(result, "Kd 2")
    assert result.summary.startswith("Drug binds at two sites, with Kd = ")


def test_a_khalf_above_the_data_is_an_extrapolation() -> None:
    x = np.array([1, 2, 3, 4, 5, 6, 7, 8.0])
    result = run("allosteric_sigmoidal", x, 100 / (1 + (10 / x) ** 2), 0.1)
    assert any("Khalf is above the highest substrate" in w for w in result.warnings)
