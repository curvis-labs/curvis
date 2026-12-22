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

from curvis.analysis.fit.engine import fit_model
from curvis.analysis.fit.points import ALL_X
from curvis.analysis.fit.weighting import Weighting, fixed_weights, table_points, weighable
from tests.validation.adapters import NIST_ROUNDING_LEVEL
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
