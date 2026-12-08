"""Area under the curve (curvis.analysis.area and the analysis, step 6.2): hand-worked
cases and properties. The R fixtures are checked in tests/validation."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.analysis import base
from curvis.analysis.area import (
    AreaError,
    BaselineMode,
    area_under_curve,
    pieces,
    pool_points,
    replicate_net_areas,
)
from curvis.analysis.area_analysis import METHOD, AreaParams
from curvis.analysis.base import AnalysisError, AnalysisInputs, SeriesData
from curvis.data import Column, ColumnRole, Table


def test_a_triangle() -> None:
    r = area_under_curve([0, 1, 2], [[0, 2, 0]])
    assert (r.area_above, r.area_below, r.net_area) == (2.0, 0.0, 2.0)
    assert len(r.peaks) == 1
    peak = r.peaks[0]
    assert (peak.start, peak.end, peak.x, peak.y, peak.area, peak.percent) == (0, 2, 1, 2, 2, 100)
    assert math.isnan(r.se)  # one column: no SE


def test_a_crossing_splits_the_segment() -> None:
    # d = 1 at x = 0 and -1 at x = 2: crosses at x = 1, a triangle of 0.5 on each side.
    r = area_under_curve([0, 2], [[1, -1]])
    assert r.area_above == pytest.approx(0.5) and r.area_below == pytest.approx(0.5)
    assert r.net_area == pytest.approx(0) and r.crosses
    assert [(p.start, p.end) for p in r.peaks] == [(0, 1)]
    below = area_under_curve([0, 2], [[1, -1]], peaks_below=True)
    assert [p.sign for p in below.peaks] == [1, -1]
    assert below.total_peak_area == pytest.approx(0)


def test_pieces_are_in_order_and_meet_at_the_crossings() -> None:
    p = pieces([0, 1, 2, 3], [1, -1, 1, 1])
    assert p.x0.tolist() == [0, 0.5, 1, 1.5, 2]
    assert p.x1.tolist() == [0.5, 1, 1.5, 2, 3]
    assert p.d0.tolist() == [1, 0, -1, 0, 1] and p.d1.tolist() == [0, -1, 0, 1, 1]
    assert p.sign.tolist() == [1, -1, -1, 1, 1]


def test_replicates_give_an_se_by_bailers_method() -> None:
    # Two points, two values each: net = (x2 - x1) (m1 + m2) / 2, so
    # SE^2 = (1/2)^2 (s1^2/2 + s2^2/2) with width 1.
    r = area_under_curve([0, 1], [[1, 3], [3, 5]])
    s = math.sqrt(2.0)  # SD of (1, 3) and of (3, 5)
    assert r.se == pytest.approx(math.sqrt(0.25 * (s**2 / 2 + s**2 / 2)))
    assert r.ci_lower == pytest.approx(r.net_area - 1.959963984540054 * r.se)


def test_the_first_y_baseline_is_a_mean_too() -> None:
    r = area_under_curve([0, 1, 2], [[1, 3, 2], [3, 5, 4]], baseline_mode=BaselineMode.FIRST_Y)
    assert r.baseline == 2.0 and r.net_area == pytest.approx(0.5 * (0 + 2) + 0.5 * (2 + 1))
    # Weights: 0.5 - 2, 1, 0.5; each SD^2 / n = 1.
    assert r.se == pytest.approx(math.sqrt(1.5**2 + 1 + 0.25))


def test_points_are_pooled_by_x_and_sorted() -> None:
    p = pool_points([2, 1, 1, math.nan], [[4, 1, 3, 9]])
    assert p.x.tolist() == [1, 2] and p.mean.tolist() == [2, 4] and p.n.tolist() == [2, 1]
    assert p.sd[0] == pytest.approx(math.sqrt(2)) and math.isnan(p.sd[1])


def test_too_few_points_and_an_empty_range_are_refused() -> None:
    with pytest.raises(AreaError, match="two points"):
        area_under_curve([1, 2], [[1, math.nan]])
    with pytest.raises(AreaError, match="X range"):
        area_under_curve([1, 2], [[1, 2]], x_from=5)


def test_a_replicate_with_one_point_has_no_area() -> None:
    areas = replicate_net_areas([0, 1, 2], [[1, 2, 3], [1, math.nan, math.nan]])
    assert areas[0] == 4 and math.isnan(areas[1])


@given(
    st.lists(st.floats(-100, 100), min_size=2, max_size=40),
    st.floats(-50, 50),
)
def test_above_minus_below_is_the_plain_trapezoid_area(ys: list[float], b: float) -> None:
    x = np.arange(len(ys), dtype=float)
    r = area_under_curve(x, [ys], baseline=b)
    plain = float(np.sum((np.array(ys[:-1]) + np.array(ys[1:])) / 2 - b))
    assert r.area_above >= 0 and r.area_below >= 0
    assert r.net_area == pytest.approx(plain, abs=1e-9 * (1 + r.area_above + r.area_below))
    assert sum(p.area for p in r.peaks) <= r.area_above + r.area_below + 1e-9
    for p in r.peaks:
        assert p.start <= p.x <= p.end


# --- the analysis ------------------------------------------------------------------------


def inputs(*columns: list[float], x: list[float] | None = None) -> AnalysisInputs:
    xs = np.asarray(x if x is not None else range(len(columns[0])), dtype=float)
    data = tuple(np.asarray(c, dtype=float) for c in columns)
    return AnalysisInputs("T", len(xs), (SeriesData("s", "Drug", data),), xs, "Time")


def test_the_analysis_reports_tables_and_a_reading() -> None:
    kind = base.get("area_under_curve")
    result = kind.run(inputs([0, 2, 1, -1], [0, 2.2, 0.8, -1.2]), kind.default_params())
    assert result.method == METHOD
    assert [t.title for t in result.tables] == ["Area", "Peaks", "Area of each replicate"]
    assert result.summary.startswith("The net area under Drug is ")
    assert any("below the baseline" in w for w in result.warnings)
    assert any("1.96 × SE" in n for n in result.notes)


def test_one_column_has_no_replicate_table_and_errors_name_the_series() -> None:
    kind = base.get("area_under_curve")
    params = replace(kind.default_params(), per_replicate=True)
    result = kind.run(inputs([0, 1, 0]), params)
    assert [t.title for t in result.tables] == ["Area", "Peaks"]
    with pytest.raises(AnalysisError, match="Drug: Needs at least two points"):
        kind.run(inputs([1, math.nan]), params)


def test_describe_and_check() -> None:
    kind = base.get("area_under_curve")
    table = Table(
        "T",
        [Column.new("t", ColumnRole.X, [0, 1, 2]), Column.new("Drug", ColumnRole.Y, [1, 2, 1])],
    )
    ids = kind.default_inputs(table)
    text = kind.describe(table, ids, kind.default_params())
    assert text == (
        "Area under the curve of Drug by the trapezoid rule, above and below a baseline "
        "of 0, with its peaks."
    )
    first = AreaParams(baseline_mode="first_y", x_range="1 to 2")
    assert "the Y at the first X within the X range" in kind.describe(table, ids, first)
    assert kind.check(table, ids, AreaParams(x_range="5 to 1")) is not None
    assert kind.check(table, ids, kind.default_params()) is None
    no_x = Table("T", [Column.new("Drug", ColumnRole.Y, [1, 2])])
    assert kind.problem(no_x) == "Needs an X column with values."
