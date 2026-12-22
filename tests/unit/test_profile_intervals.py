"""Profile-likelihood intervals (docs/models.md): what a limit means, checked with refits
that hold the parameter, and the rules for exact data, bounds, order and signs. The limits
themselves are compared with R in tests/validation (profile_likelihood fixtures)."""

import math

import numpy as np
import pytest
from scipy import optimize, stats

from curvis.analysis import base
from curvis.analysis.base import AnalysisInputs, SeriesData
from curvis.analysis.fit.engine import Interval
from curvis.analysis.fit.global_fit import fit_global
from curvis.analysis.fit.growth import GOMPERTZ_GROWTH
from curvis.analysis.fit.kinetics import EXP_DECAY, MICHAELIS_MENTEN
from curvis.analysis.fit.nonlinear import CurveSpec, fit_curve
from curvis.analysis.fit.options import PROFILE_NOTE, SYMMETRIC_NOTE
from curvis.analysis.fit.points import Points
from curvis.analysis.fit.profile import Combination, profile_fits, profile_global
from curvis.analysis.result import Result

T = np.repeat([0, 1, 2, 3, 4, 6, 8, 10, 15, 20.0], 2)
S = np.repeat([0.5, 1, 2, 4, 8, 16, 32.0], 2)


def points(spec: CurveSpec, x: np.ndarray, truth: list[float], sd: float, seed: int = 1) -> Points:
    y = spec.model.f(x, np.array(truth, dtype=np.float64))
    return Points(x, y + np.random.default_rng(seed).normal(0, sd, len(x)))


DATA = {
    "michaelis_menten": (MICHAELIS_MENTEN, points(MICHAELIS_MENTEN, S, [100, 5], 6)),
    "exp_decay": (EXP_DECAY, points(EXP_DECAY, T, [100, 10, 0.2], 6)),
    "gompertz_growth": (GOMPERTZ_GROWTH, points(GOMPERTZ_GROWTH, T, [5, 100, 0.25], 4)),
}


@pytest.mark.parametrize("key", list(DATA))
def test_the_rss_at_each_limit_is_at_the_threshold(key: str) -> None:
    """With a parameter held at a limit, the others fitted again by SciPy give
    (W - RSS) / (RSS / df) = t²."""
    spec, p = DATA[key]
    f = fit_curve(spec, p)
    (g,) = profile_fits([f], [p])
    assert g.interval is Interval.PROFILE and f.interval is not Interval.PROFILE
    t = stats.t.ppf(0.975, f.df)
    for j in range(len(f.values)):
        others = np.arange(len(f.values)) != j
        for limit in (g.ci_lower[j], g.ci_upper[j]):

            def residual(free: np.ndarray, j: int = j, limit: float = limit) -> np.ndarray:
                full = np.insert(free, j, limit)
                return p.y - spec.model.f(p.x, full)

            scale = np.abs(f.values[others])
            again = optimize.least_squares(
                residual, f.values[others], x_scale=scale, xtol=1e-14, ftol=1e-14, gtol=1e-14
            )
            distance = (2 * again.cost - f.rss) / (f.rss / f.df)
            assert distance == pytest.approx(t**2, rel=1e-4), (key, f.names[j])


def test_fits_done_together_get_the_intervals_they_get_alone() -> None:
    data = [points(EXP_DECAY, T, [100, 10, k], 5, seed) for seed, k in enumerate((0.1, 0.2, 0.4))]
    data.append(Points(T[:14], data[0].y[:14]))  # fewer points than the others
    fits = [fit_curve(EXP_DECAY, p) for p in data]
    together = profile_fits(fits, data)
    for p, f, g in zip(data, fits, together, strict=True):
        (alone,) = profile_fits([f], [p])
        np.testing.assert_allclose(g.ci_lower, alone.ci_lower, rtol=1e-6)
        np.testing.assert_allclose(g.ci_upper, alone.ci_upper, rtol=1e-6)


def test_a_combination_has_its_own_interval() -> None:
    """The span of a decay: the same limits as the parameter it is in Span = Y0 - Plateau."""
    p = DATA["exp_decay"][1]
    f = fit_curve(EXP_DECAY, p)
    (g,) = profile_fits([f], [p], combinations=[Combination("span", {"y0": 1, "plateau": -1})])
    low, high = g.combined["span"]
    span = f.values[0] - f.values[1]
    assert low < span < high
    t = stats.t.ppf(0.975, f.df)
    for limit in (low, high):

        def residual(free: np.ndarray, limit: float = limit) -> np.ndarray:
            return p.y - (free[0] + limit * np.exp(-free[1] * p.x))

        again = optimize.least_squares(residual, f.values[1:], x_scale=np.abs(f.values[1:]))
        assert (2 * again.cost - f.rss) / (f.rss / f.df) == pytest.approx(t**2, rel=1e-4)


def test_replicates_and_a_weight_of_two_count_the_same() -> None:
    p = DATA["michaelis_menten"][1]
    twice = Points(np.concatenate([p.x, p.x]), np.concatenate([p.y, p.y]))
    f = fit_curve(MICHAELIS_MENTEN, twice)
    (g,) = profile_fits([f], [twice])
    order = np.random.default_rng(0).permutation(len(twice.x))
    mixed = Points(twice.x[order], twice.y[order])
    (h,) = profile_fits([fit_curve(MICHAELIS_MENTEN, mixed)], [mixed])
    np.testing.assert_allclose(g.ci_lower, h.ci_lower, rtol=1e-7)
    np.testing.assert_allclose(g.ci_upper, h.ci_upper, rtol=1e-7)


def test_exact_data_keep_the_symmetric_interval() -> None:
    p = Points(S, MICHAELIS_MENTEN.model.f(S, np.array([100, 5.0])))
    f = fit_curve(MICHAELIS_MENTEN, p)
    (g,) = profile_fits([f], [p])
    np.testing.assert_array_equal(g.ci_lower, f.ci_lower)
    np.testing.assert_array_equal(g.ci_upper, f.ci_upper)


def test_a_fit_that_failed_is_returned_as_it_is() -> None:
    p = Points(S, np.full(len(S), 3.0))
    f = fit_curve(MICHAELIS_MENTEN, p)
    assert not f.ok
    assert profile_fits([f], [p]) == [f]


def test_a_bound_ends_the_interval() -> None:
    p = DATA["exp_decay"][1]
    f = fit_curve(EXP_DECAY, p)
    (free,) = profile_fits([f], [p])
    bound = (free.ci_lower[2] + f.values[2]) / 2  # K, inside its interval
    (held,) = profile_fits([f], [p], bounds={"k": (float(bound), math.inf)})
    assert held.ci_lower[2] == bound
    assert held.ci_upper[2] == pytest.approx(free.ci_upper[2], rel=1e-6)


def test_an_open_side_is_infinite_and_a_km_never_crosses_zero() -> None:
    x = np.repeat([1, 2, 3.0], 3)
    p = Points(x, 100 * x / (12 + x) + np.random.default_rng(0).normal(0, 1.5, 9))
    f = fit_curve(MICHAELIS_MENTEN, p)
    assert f.ok and f.ci_lower[1] < 0
    (g,) = profile_fits([f], [p])
    assert g.ci_lower[1] >= 0 and g.ci_upper[1] == math.inf


def test_shared_fits_are_profiled_together() -> None:
    data = [points(EXP_DECAY, T, [100, 10, k], 5, seed) for seed, k in enumerate((0.1, 0.3))]
    g = fit_global(EXP_DECAY.model, data, ["plateau"])
    assert g.ok
    h = profile_global(g, data)
    first, second = h.series
    at = first.names.index("plateau")
    assert first.ci_lower[at] == second.ci_lower[at]
    assert first.ci_upper[at] == second.ci_upper[at]
    assert np.all(h.fit.ci_lower < h.fit.values) and np.all(h.fit.values < h.fit.ci_upper)


# --- in the results --------------------------------------------------------------------------


def decay_result(**params: object) -> Result:
    p = DATA["exp_decay"][1]
    kind = base.get("exp_decay")
    series = SeriesData("s", "Drug", (p.y[::2], p.y[1::2]))
    inputs = AnalysisInputs("T", len(p.x) // 2, (series,), p.x[::2], "Time")
    return kind.run(inputs, kind.params_type(**params))


def limits(result: Result) -> tuple[float, float, float]:
    found = {str(r[0]): r[1] for r in result.tables[0].rows}
    return tuple(  # type: ignore[return-value]
        float(found[label])  # type: ignore[arg-type]
        for label in ("K", "Lower 95% CI of K", "Upper 95% CI of K")
    )


def test_a_new_fit_uses_profile_likelihood_and_names_the_method() -> None:
    result = decay_result()
    k, low, high = limits(result)
    assert abs((high - k) - (k - low)) > 0.02 * (high - low)
    assert PROFILE_NOTE in result.notes and SYMMETRIC_NOTE not in result.notes


def test_symmetric_intervals_are_still_there() -> None:
    result = decay_result(intervals="symmetric")
    k, low, high = limits(result)
    assert high - k == pytest.approx(k - low)
    assert SYMMETRIC_NOTE in result.notes and PROFILE_NOTE not in result.notes


def test_the_choice_changes_only_the_intervals() -> None:
    a, b = decay_result(), decay_result(intervals="symmetric")
    assert a.curves == b.curves and a.method == b.method
    for one, other in zip(a.tables[0].rows, b.tables[0].rows, strict=True):
        if "95% CI" not in str(one[0]):
            assert one == other
