"""Every built-in nonlinear model typed as a user-defined equation reproduces the
built-in fixtures (step 9.2): the same parameters with their SEs and CIs, R², Sy.x, df,
n and confidence band, from the same initial values the built-in fit tries.

Derived values (EC50, half-life, span …) are left out: a user-defined fit reports its
parameters only. A 0 control (X' = log10(0) = -inf) takes the curve's limit in an
equation as in the built-in models, so those fixtures are reproduced too.
Where the built-in model reports a canonical form (Top above Bottom,
the phases of a biphasic curve in order, a positive SD), a fit that ends at the same
curve written the other way is fitted again from that form, as a user would do by
setting the initial values.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest

from curvis.analysis.fit.engine import NonlinearFit
from curvis.analysis.fit.nonlinear import TRIES, CurveSpec, curve_points
from curvis.analysis.fit.points import Points
from curvis.analysis.fit.user import ParameterSetting, UserEquation, fit_user_equation
from tests.validation.adapters import _x_range
from tests.validation.harness import FIXTURE_DIR, Fixture, compare, load_fixture

LOGISTIC_G = "1/(1 + 10^((log_ec50_{i} - X)*hill_slope_{i}))"
EQUATIONS = {
    "exp_decay": "plateau + (y0 - plateau)*EXP(-k*X)",
    "exp_association": "y0 + (plateau - y0)*(1 - EXP(-k*X))",
    "michaelis_menten": "vmax*X/(km + X)",
    "gaussian": "baseline + amplitude*EXP(-0.5*((X - center)/sd)^2)",
    "biphasic": (
        "bottom + (top - bottom)*(frac*"
        + LOGISTIC_G.format(i=1)
        + " + (1 - frac)*"
        + LOGISTIC_G.format(i=2)
        + ")"
    ),
    "bell_shaped": (
        "dip + (plateau_1 - dip)/(1 + 10^((X - log_ec50_1)*hill_slope_1)) + (plateau_2 - dip)*"
        + LOGISTIC_G.format(i=2)
    ),
    "boltzmann": "bottom + (top - bottom)/(1 + EXP((v50 - X)/slope))",
    "one_site_binding": "bmax*X/(kd + X)",
    "two_site_binding": "bmax_1*X/(kd_1 + X) + bmax_2*X/(kd_2 + X)",
    "competitive_binding": "bottom + (top - bottom)/(1 + 10^(X - log_ic50))",
    "two_phase_association": (
        "y0 + (plateau - y0)*(frac_fast*(1 - EXP(-k_fast*X))"
        " + (1 - frac_fast)*(1 - EXP(-k_slow*X)))"
    ),
    "two_phase_decay": (
        "plateau + (y0 - plateau)*(frac_fast*EXP(-k_fast*X) + (1 - frac_fast)*EXP(-k_slow*X))"
    ),
    "substrate_inhibition": "vmax*X/(km + X*(1 + X/ki))",
    "allosteric_sigmoidal": "vmax*X^hill_slope/(k_half^hill_slope + X^hill_slope)",
    "gompertz_growth": "ym*(y0/ym)^EXP(-k*X)",
    "dose_response": "bottom + (top - bottom)/(1 + 10^((log_ec50 - X)*hill_slope))",
}


def _spec(analysis: str) -> CurveSpec | None:
    from tests.validation.adapters import _curve_spec

    return None if analysis == "dose_response" else _curve_spec(analysis)


def _cases() -> list[Any]:
    out = []
    for analysis in EQUATIONS:
        for path in sorted((FIXTURE_DIR / analysis).glob("*.json")):
            out.append(pytest.param(path, id=f"{analysis}/{path.stem}"))
    return out


def _model_and_points(fixture: Fixture) -> tuple[Any, Points, dict[str, float]]:
    from curvis.analysis.fit.dose_response import LOGISTIC, dose_response_points

    inputs = fixture.inputs
    x_is_log = bool(inputs.get("x_is_log", False))
    if fixture.analysis == "dose_response":
        points = dose_response_points(inputs["x"], inputs["y"], x_is_log, _x_range(inputs))
        fixed = {"bottom": 0.0} if inputs["model"] == "3pl" else {}
        return LOGISTIC, points, fixed
    spec = _spec(fixture.analysis)
    assert spec is not None
    points = curve_points(spec, inputs["x"], inputs["y"], x_is_log, _x_range(inputs))
    return spec.model, points, {k: float(v) for k, v in inputs["fixed"].items()}


def _starts(model: Any, points: Points, fixed: Mapping[str, float]) -> list[np.ndarray]:
    """The initial values the built-in fit tries, in its order."""
    if len(points.x) == 0:
        return [np.ones(len(model.parameters))]
    starts = [np.asarray(s, dtype=np.float64) for s in model.starts(points.x, points.y)[:TRIES]]
    if model.name == "Hill four-parameter logistic":  # and the retries of fit_dose_response
        finite = points.x[np.isfinite(points.x)]
        for q in (0.25, 0.5, 0.75):
            for h in (0.5, 2.0, -0.5, -2.0):
                start = starts[0].copy()
                start[2] = float(np.quantile(finite, q)) if len(finite) else 0.0
                start[3] = h
                starts.append(start)
    for s in starts:
        for name, value in fixed.items():
            s[model.parameters.index(name)] = value
    return starts


def _fit(
    equation: str, model: Any, points: Points, start: np.ndarray, fixed: Mapping[str, float]
) -> NonlinearFit:
    settings = tuple(
        ParameterSetting(p, fixed=fixed[p]) if p in fixed else ParameterSetting(p, value=float(v))
        for p, v in zip(model.parameters, start, strict=True)
    )
    return fit_user_equation(UserEquation("built-in", equation, settings), points)


def _better(fit: NonlinearFit, than: NonlinearFit | None) -> bool:
    if than is None:
        return True
    if fit.ok != than.ok:
        return fit.ok
    return fit.converged and (not than.converged or fit.rss < than.rss)


def _outputs(fixture: Fixture, f: NonlinearFit, at: np.ndarray) -> dict[str, Any]:
    nan = float("nan")
    ok = f.ok
    out: dict[str, Any] = {"fit_ok": [ok], "n": [f.n], "df": [f.df if ok else nan]}
    for i, name in enumerate(f.names):
        if not f.free[i]:
            continue
        out[name] = [float(f.values[i]) if ok else nan]
        out[f"{name}_se"] = [float(f.se[i]) if ok else nan]
        out[f"{name}_ci_lower"] = [float(f.ci_lower[i]) if ok else nan]
        out[f"{name}_ci_upper"] = [float(f.ci_upper[i]) if ok else nan]
    out["r_squared"] = [f.r_squared if ok else nan]
    out["sy_x"] = [f.sy_x if ok else nan]
    fit, lower, upper = f.band(at)
    if not ok:
        fit = lower = upper = np.full(len(at), nan)
    out["band_fit"], out["band_lower"], out["band_upper"] = fit, lower, upper
    return out


@pytest.mark.parametrize("path", _cases())
def test_builtin_model_as_user_equation(path: Any) -> None:
    from curvis.analysis.fit.dose_response import log_x

    fixture = load_fixture(path)
    equation = EQUATIONS[fixture.analysis]
    model, points, fixed = _model_and_points(fixture)
    best: NonlinearFit | None = None
    for start in _starts(model, points, fixed):
        f = _fit(equation, model, points, start, fixed)
        if _better(f, best):
            best = f
        if f.ok:
            break
    assert best is not None
    if best.ok:
        # The fit's values are in the equation's order; canonical() takes the model's.
        order = [best.names.index(p) for p in model.parameters]
        values = best.values[order]
        free = tuple(p not in fixed for p in model.parameters)
        canonical = np.asarray(model.canonical(values.copy(), free), dtype=np.float64)
        if model.rejected(canonical, np.array(free), points.x):
            # A rule of the built-in model that an equation cannot know (a Ki far above the
            # data is no inhibition): R gives no fit.
            assert fixture.analysis == "substrate_inhibition"
            assert not np.asarray(fixture.expected["fit_ok"]).any()
            return
        if not np.array_equal(canonical, values):
            best = _fit(equation, model, points, canonical, fixed)
    log = fixture.analysis == "dose_response" or (
        (spec := _spec(fixture.analysis)) is not None and spec.log_x
    )
    at = np.asarray(fixture.inputs["at"], dtype=np.float64)
    if log:
        at = log_x(at, bool(fixture.inputs.get("x_is_log", False)))
    mismatches = [
        m
        for m in compare(fixture, _outputs(fixture, best, at))
        if m.reason != "missing from the Curvis result"  # derived values
    ]
    assert not mismatches, "\n".join(str(m) for m in mismatches)


LOG_DOSE_RESPONSE = "bottom + (top - bottom)/(1 + 10^((log_ec50 - LOG10(X))*hill_slope))"


@pytest.mark.parametrize(
    "path",
    [
        pytest.param(p, id=f"dose_response/{p.stem}")
        for p in sorted((FIXTURE_DIR / "dose_response").glob("zero_control*.json"))
    ],
)
def test_zero_control_typed_with_log10_of_concentrations(path: Any) -> None:
    """The user's way to type a dose-response curve on concentrations: LOG10(X) in the
    equation and the X column as it is. The 0 control takes the curve's limit (Bottom,
    or Top for a falling curve), as in the built-in fit."""
    from curvis.analysis.fit.points import fit_points

    fixture = load_fixture(path)
    inputs = fixture.inputs
    assert not inputs.get("x_is_log", False)
    model, logged, fixed = _model_and_points(fixture)
    points = fit_points(inputs["x"], inputs["y"], _x_range(inputs))
    assert np.any(points.x == 0)
    best: NonlinearFit | None = None
    for start in _starts(model, logged, fixed):
        f = _fit(LOG_DOSE_RESPONSE, model, points, start, fixed)
        if _better(f, best):
            best = f
        if f.ok:
            break
    assert best is not None and best.ok
    at = np.asarray(inputs["at"], dtype=np.float64)
    mismatches = [
        m
        for m in compare(fixture, _outputs(fixture, best, at))
        if m.reason != "missing from the Curvis result"
    ]
    assert not mismatches, "\n".join(str(m) for m in mismatches)
