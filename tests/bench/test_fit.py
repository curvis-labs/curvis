"""Benchmarks for the curve fits. Target: 12 points × 20 series in < 200 ms for the 4PL
(CLAUDE.md) and for every other nonlinear curve, run as the app runs it
(``AnalysisType.run``: the fits, the Result table and the fitted curves with their
confidence bands for graphs)."""

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from curvis.analysis import base
from curvis.analysis.base import AnalysisInputs, SeriesData
from curvis.analysis.fit.dose_response import LOGISTIC

TARGET_S = 0.200
FIVE_PL_TARGET_S = 0.500
INTERPOLATE_TARGET_S = 0.500
N_SERIES = 20
CONC = 10.0 ** np.linspace(-9, -4, 12)


def dose_series(three: bool = False, rising: bool = False) -> AnalysisInputs:
    """20 series of 12 noisy points, with EC50s and slopes that differ per series (with
    ``rising`` all slopes positive, so the series can share a top and a bottom)."""
    rng = np.random.default_rng(0)
    series = []
    for i in range(N_SERIES):
        p = np.array(
            [
                0.0 if three else 5.0,
                95.0,
                -6.5 + rng.normal(0, 0.4),
                (1 if rising else rng.choice([-1, 1])) * rng.uniform(0.7, 1.6),
            ]
        )
        y = LOGISTIC.f(np.log10(CONC), p) + rng.normal(0, 3, len(CONC))
        series.append(SeriesData(f"s{i}", f"Series {i}", (y,)))
    return AnalysisInputs("T", len(CONC), tuple(series), CONC, "Concentration")


@pytest.fixture(autouse=True)
def warm() -> None:
    """Import lmfit and SciPy and fit once, so the timings leave out start-up."""
    kind = base.get("hill_4pl")
    kind.run(dose_series(), kind.default_params())


def symmetric(type_id: str) -> Any:
    """The default options with symmetric intervals: the time of the fits themselves. The
    profile-likelihood intervals have benchmarks of their own, below."""
    return replace(base.get(type_id).default_params(), intervals="symmetric")


def fit_20_series(benchmark: Any, type_id: str) -> None:
    kind = base.get(type_id)
    data = dose_series(three=type_id == "hill_3pl")
    result = benchmark(kind.run, data, symmetric(type_id))
    fit_row = next(r for r in result.tables[0].rows if r[0] == "Fit")
    assert fit_row[1:] == ("OK",) * N_SERIES
    assert len(result.curves) == N_SERIES
    assert benchmark.stats.stats.mean < TARGET_S


def test_4pl_12_points_by_20_series(benchmark: Any) -> None:
    fit_20_series(benchmark, "hill_4pl")


def test_3pl_12_points_by_20_series(benchmark: Any) -> None:
    fit_20_series(benchmark, "hill_3pl")


def test_linear_regression_12_points_by_20_series(benchmark: Any) -> None:
    rng = np.random.default_rng(1)
    x = np.arange(12.0)
    series = tuple(
        SeriesData(f"s{i}", f"S{i}", (2 + 0.5 * x + rng.normal(0, 1, 12),)) for i in range(N_SERIES)
    )
    kind = base.get("linear_regression")
    result = benchmark(kind.run, AnalysisInputs("T", 12, series, x, "X"), kind.default_params())
    assert len(result.curves) == N_SERIES
    assert benchmark.stats.stats.mean < TARGET_S


def curve_series(type_id: str) -> AnalysisInputs:
    """20 series of 12 points of the curve of ``type_id``, parameters varied per series,
    with realistic noise (3% of the span for the 7-parameter models, 5% otherwise)."""
    from curvis.analysis.fit.analyses import NonlinearCurve

    kind = base.get(type_id)
    assert isinstance(kind, NonlinearCurve)
    model = kind.spec().model
    rng = np.random.default_rng(2)
    designs: dict[str, tuple[Any, Any, float]] = {
        "biphasic": (np.linspace(-10, -3, 12), [0, 100, 0.4, -8, -5, 1, 1], 3),
        "bell_shaped": (np.linspace(-10, -3, 12), [0, 100, 10, -8, -5, 1, 1], 3),
        "exp_association": (np.linspace(0, 30, 12), [5, 80, 0.2], 4),
        "exp_decay": (np.linspace(0, 30, 12), [100, 10, 0.15], 4.5),
        "michaelis_menten": (2.0 ** np.arange(-2, 10), [120, 6], 6),
        "gaussian": (np.linspace(0, 20, 12), [5, 50, 10, 2.5], 2.5),
        "boltzmann": (np.linspace(-80, 40, 12), [0, 100, -20, 8], 3),
        "one_site_binding": (np.linspace(0, 20, 12), [100, 2], 3),
        "competitive_binding": (np.linspace(-10, -4, 12), [10, 100, -7], 3),
        "substrate_inhibition": (np.linspace(0, 40, 12), [100, 2, 20], 1.5),
        "allosteric_sigmoidal": (np.linspace(0, 20, 12), [100, 5, 3], 3),
        "gompertz_growth": (np.linspace(0, 20, 12), [2, 100, 0.3], 3),
    }
    x, truth, sd = designs[type_id]
    series = []
    for i in range(N_SERIES):
        p = np.asarray(truth, dtype=np.float64) * rng.uniform(0.95, 1.05, len(truth))
        y = model.f(x, p) + rng.normal(0, sd, len(x))
        series.append(SeriesData(f"s{i}", f"Series {i}", (y,)))
    shown_x = 10.0**x if kind.spec().log_x else x
    return AnalysisInputs("T", len(x), tuple(series), shown_x, "X")


def fit_curves(benchmark: Any, type_id: str) -> None:
    kind = base.get(type_id)
    result = benchmark(kind.run, curve_series(type_id), symmetric(type_id))
    fit_row = next(r for r in result.tables[0].rows if r[0] == "Fit")
    assert fit_row[1:].count("OK") >= N_SERIES - 1
    assert benchmark.stats.stats.mean < TARGET_S


def test_biphasic_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "biphasic")


def test_bell_shaped_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "bell_shaped")


def test_exp_association_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "exp_association")


def test_exp_decay_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "exp_decay")


def test_michaelis_menten_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "michaelis_menten")


def test_gaussian_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "gaussian")


def test_user_defined_4pl_12_points_by_20_series(benchmark: Any) -> None:
    """The 4PL typed as a user-defined equation, started from rules on the data."""
    from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation, equation_to_text
    from curvis.analysis.fit.user_analysis import UserFitParams

    log_x = np.log10(CONC)
    data = dose_series()
    data = AnalysisInputs("T", len(CONC), data.series, log_x, "log Concentration")
    equation = UserEquation(
        "4PL",
        "Y = Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - X)*Hill))",
        (
            ParameterSetting("Bottom", rule=Rule.Y_MIN),
            ParameterSetting("Top", rule=Rule.Y_MAX),
            ParameterSetting("LogEC50", rule=Rule.X_AT_Y_MID),
            ParameterSetting("Hill", value=1.0),
        ),
    )
    kind = base.get("user_fit")
    params = UserFitParams(equation=equation_to_text(equation), intervals="symmetric")
    result = benchmark(kind.run, data, params)
    assert len(result.curves) >= N_SERIES - 2  # one start: a few slopes of −1 may not converge
    assert benchmark.stats.stats.mean < TARGET_S


def shared_fit_20_series(benchmark: Any, compare: str = "", target: float = TARGET_S) -> Any:
    """The 4PL over 20 rising series with Top and Bottom shared: one fit of 42 values to
    240 points (step 9.3), with ``compare`` also the fit it is compared with."""
    import dataclasses

    kind = base.get("hill_4pl")
    params = dataclasses.replace(symmetric("hill_4pl"), shared="bottom, top", compare=compare)
    result = benchmark(kind.run, dose_series(rising=True), params)
    fit_row = next(r for r in result.tables[0].rows if r[0] == "Fit")
    assert fit_row[1:] == ("OK",) * N_SERIES
    assert len(result.curves) == N_SERIES
    assert benchmark.stats.stats.mean < target
    return result


def test_4pl_shared_12_points_by_20_series(benchmark: Any) -> None:
    shared_fit_20_series(benchmark)


def test_4pl_shared_compare_logec50_12_points_by_20_series(benchmark: Any) -> None:
    """Is the LogEC50 different between the 20 series? Two models, each fitted from
    several starts, and the F test: held to the target of two fits."""
    result = shared_fit_20_series(benchmark, compare="log_ec50", target=2 * TARGET_S)
    assert any(t.title.startswith("Comparison") for t in result.tables)


def standard_curves() -> AnalysisInputs:
    """20 rising series of 12 standards with 4 unknowns each (rows without an X)."""
    data = dose_series(rising=True)
    rng = np.random.default_rng(5)
    x = np.concatenate([CONC, np.full(4, np.nan)])
    series = tuple(
        SeriesData(s.id, s.name, (np.concatenate([s.columns[0], rng.uniform(20, 80, 4)]),))
        for s in data.series
    )
    return AnalysisInputs("T", len(x), series, x, "Concentration")


def test_5pl_12_points_by_20_series(benchmark: Any) -> None:
    """The 5PL fits one more parameter from more starts than the 4PL. Twelve points at 3%
    noise often leave S undetermined, so not every fit is OK."""
    kind = base.get("five_pl")
    result = benchmark(kind.run, dose_series(), symmetric("five_pl"))
    fit_row = next(r for r in result.tables[0].rows if r[0] == "Fit")
    assert len(fit_row) == N_SERIES + 1
    assert benchmark.stats.stats.mean < FIVE_PL_TARGET_S


def test_interpolate_80_unknowns(benchmark: Any) -> None:
    """The 4PL fits of 20 standard curves and 4 unknowns on each, with 95% CIs."""
    kind = base.get("hill_4pl")
    params = replace(symmetric("hill_4pl"), interpolate=True)
    result = benchmark(kind.run, standard_curves(), params)
    assert sum(len(s.x) for s in result.interpolated) == 4 * N_SERIES
    assert benchmark.stats.stats.mean < INTERPOLATE_TARGET_S


def test_4pl_profile_intervals_12_points_by_20_series(benchmark: Any) -> None:
    """The fits as a new analysis makes them, with profile-likelihood intervals (hundreds
    of refits per series), within the target of the 4PL."""
    kind = base.get("hill_4pl")
    result = benchmark(kind.run, dose_series(), kind.default_params())
    fit_row = next(r for r in result.tables[0].rows if r[0] == "Fit")
    assert fit_row[1:] == ("OK",) * N_SERIES
    assert benchmark.stats.stats.mean < TARGET_S


def test_boltzmann_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "boltzmann")


def test_one_site_binding_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "one_site_binding")


def test_competitive_binding_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "competitive_binding")


def test_substrate_inhibition_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "substrate_inhibition")


def test_allosteric_sigmoidal_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "allosteric_sigmoidal")


def test_gompertz_growth_12_points_by_20_series(benchmark: Any) -> None:
    fit_curves(benchmark, "gompertz_growth")
