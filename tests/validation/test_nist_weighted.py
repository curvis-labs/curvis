"""The NIST StRD nonlinear datasets have no weights. Fitted with equal weights, as 1/SD²
weighting with a constant Error column does (step 9.4), every one of them must still give
its certified values from NIST's second starting values: weights are relative, so the
parameters, their SEs and df do not change, and the weighted RSS and Sy.x are the
certified ones times w and √w."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from curvis.analysis.fit.engine import _jacobian, _polish, fit_model
from curvis.analysis.fit.points import ALL_X
from curvis.analysis.fit.weighting import Weighting, fixed_weights, table_points, weighable
from tests.validation.adapters import NIST_ROUNDING_LEVEL, weighted_fit
from tests.validation.harness import compare, fixture_paths, load_fixture
from tests.validation.nist_models import NistModel

NLS = [p for p in fixture_paths() if p.parent.name == "nist_nls" and p.stem.endswith("_start2")]
SD = 2.5
"""The constant Error column: every weight is 1/SD² = 0.16."""


def test_every_nist_dataset_is_here() -> None:
    assert len(NLS) == 26


@pytest.mark.parametrize("path", NLS, ids=lambda p: p.stem.removesuffix("_start2"))
def test_equal_weights_give_the_certified_values(path: Path) -> None:
    fixture = load_fixture(path)
    x = np.asarray(fixture.inputs["x"], dtype=np.float64)
    y = np.asarray(fixture.inputs["y"], dtype=np.float64)
    table = table_points(x, [y], ALL_X, error=np.full(len(x), SD))
    table, left_out = weighable(Weighting.SD2, table)
    assert left_out == 0
    w = fixed_weights(Weighting.SD2, table)
    assert np.all(w == 1 / SD**2)
    start = fixture.inputs["start"]
    model = NistModel(fixture.inputs["dataset"], len(start))
    f = fit_model(model, table.points, start=start, weights=w)
    assert f.converged, f.message  # an ambiguous fit converged too (as in nist_nls)
    out: dict[str, object] = {"parameters": f.values, "df": f.df}
    if fixture.inputs["dataset"] not in NIST_ROUNDING_LEVEL:
        scale = 1 / SD**2
        out.update(se=f.se, rss=f.rss / scale, sy_x=f.sy_x / math.sqrt(scale))
    assert compare(fixture, out) == []


def test_the_last_steps_do_not_stop_at_the_rounding_of_the_rss() -> None:
    # Lanczos3's residuals are ~1e-5 of Y, so the RSS barely sees a parameter that is 1e-6
    # off. When the steps were judged by the RSS alone, where they stopped depended on the
    # rounding of the machine: up to 8e-7 off here, and past 1e-6 on a Windows runner.
    path = next(p for p in NLS if p.stem == "lanczos3_start2")
    fixture = load_fixture(path)
    x = np.asarray(fixture.inputs["x"], dtype=np.float64)
    y = np.asarray(fixture.inputs["y"], dtype=np.float64)
    certified = np.asarray(fixture.expected["parameters"], dtype=np.float64)
    k = len(certified)
    model = NistModel(fixture.inputs["dataset"], k)
    limit = np.full(k, np.inf)
    sw = np.full(len(x), math.sqrt(0.7))
    # Starts along the direction the RSS sees least.
    flattest = np.linalg.svd(_jacobian(model, x, certified) * certified)[2][-1]
    rng = np.random.default_rng(1)
    for size in 10 ** rng.uniform(-8, -5, 600) * rng.choice([-1, 1], 600):
        start = certified * (1 + size * flattest)
        p = _polish(model, x, y, start, np.full(k, True), -limit, limit, sw)
        np.testing.assert_allclose(p, certified, rtol=2e-7)


@pytest.mark.parametrize("case", ["dr_compare_ec50_relative", "dr_one_curve_relative"])
def test_row_order_does_not_move_a_p_value_of_1_over_y2_fits(case: str) -> None:
    """The order of the rows changes only the rounding. It moved these P values by 3e-8,
    past the tolerance of 1e-8, as another processor's rounding did (macOS)."""
    path = next(p for p in fixture_paths() if p.parent.name == "weighted_fit" and p.stem == case)
    fixture = load_fixture(path)
    inputs, expected = fixture.inputs, fixture.expected["p_value"][0]
    rng = np.random.default_rng(0)
    for _ in range(12):
        order = rng.permutation(len(inputs["x"]))
        shuffled = {
            **inputs,
            "x": [inputs["x"][i] for i in order],
            "y": [[[c[i] for i in order] for c in s] for s in inputs["y"]],
        }
        p = float(np.ravel(weighted_fit(shuffled)["p_value"])[0])
        assert p / expected == pytest.approx(1, abs=1e-9)
