"""The fill between a series' line and a baseline as polygons (curvis.charts.fill, step
6.3)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.analysis.area import area_under_curve
from curvis.charts.axes import axes_layout, shows_fill, xy_fill_look
from curvis.charts.breaks import warp_data
from curvis.charts.builder import default_spec
from curvis.charts.data import XYSeriesData, compute, gather
from curvis.charts.fill import fill_baseline, fill_polygons, polygon_area, split_at_baseline
from curvis.charts.spec import AreaFill, ChartFamily, ErrorBars, Scale
from tests.unit.charts_tables import replicate_table

NAN = np.nan


def series(x: list[float], y: list[float]) -> XYSeriesData:
    px, py = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    n = len(px)
    return XYSeriesData(
        source="s",
        name="S",
        px=px,
        py=py,
        err_low=np.full(n, NAN),
        err_high=np.full(n, NAN),
        rows=np.arange(n),
        x=px,
        y=py,
        error=np.full(n, NAN),
        n=np.ones(n, dtype=np.int64),
        replicates=py[:, None],
        error_bars=ErrorBars.NONE,
    )


def areas(polygons: list[tuple[np.ndarray, np.ndarray]]) -> float:
    return sum(polygon_area(p) for p in polygons)


def test_a_line_above_the_baseline_fills_one_polygon_above() -> None:
    above, below = fill_polygons(series([0, 1, 2], [1, 3, 1]), 0.0)
    assert below == [] or areas(below) == 0
    assert len(above) == 1
    assert areas(above) == pytest.approx(4.0)  # 2 + 2


def test_a_crossing_splits_the_fill_exactly_on_the_baseline() -> None:
    above, below = fill_polygons(series([0, 2], [2, -2]), 0.0)
    assert len(above) == 1 and len(below) == 1
    # crossing at x = 1: a triangle of area 1 on each side
    assert areas(above) == pytest.approx(1.0) and areas(below) == pytest.approx(1.0)
    assert above[0][0].max() == pytest.approx(1.0) and below[0][0].min() == pytest.approx(1.0)
    assert np.all(above[0][1] >= 0) and np.all(below[0][1] <= 0)


def test_the_split_adds_the_crossing_points_and_keeps_gaps() -> None:
    x, y = split_at_baseline(np.array([0.0, 2.0, NAN, 4.0, 5.0]), np.array([1, -1, 0, 1, 1.0]), 0)
    assert x[:3].tolist() == [0, 1, 2] and y[1] == 0.0
    assert np.isnan(x[3]) and x[4:].tolist() == [4, 5]


def test_a_missing_point_breaks_the_fill() -> None:
    above, _below = fill_polygons(series([0, 1, 2, 3, 4], [1, 1, NAN, 1, 1]), 0.0)
    assert len(above) == 2 and areas(above) == pytest.approx(2.0)


def test_a_point_on_the_baseline_ends_one_region_and_starts_the_next() -> None:
    above, below = fill_polygons(series([0, 1, 2], [1, 0, -1]), 0.0)
    assert areas(above) == pytest.approx(0.5) and areas(below) == pytest.approx(0.5)


def test_an_infinite_baseline_fills_nothing() -> None:
    assert fill_polygons(series([0, 1], [1, 2]), NAN) == ([], [])


@given(
    st.lists(st.tuples(st.floats(-1e3, 1e3), st.floats(-1e3, 1e3)), min_size=2, max_size=30),
    st.floats(-500, 500),
)
def test_the_fill_areas_are_the_analysis_areas(points: list, baseline: float) -> None:  # type: ignore[type-arg]
    """With X sorted and distinct, the polygons above and below cover the areas the
    area under the curve analysis reports."""
    x = np.array(sorted({p[0] for p in points}), dtype=float)
    if len(x) < 2:
        return
    y = np.array([p[1] for p in points[: len(x)]], dtype=float)
    above, below = fill_polygons(series(list(x), list(y)), baseline)
    result = area_under_curve(x, [y], baseline=baseline)
    scale = float(np.ptp(x)) * (float(np.ptp(y)) + abs(baseline) + 1)
    assert areas(above) == pytest.approx(result.area_above, rel=1e-9, abs=1e-9 * scale)
    assert areas(below) == pytest.approx(result.area_below, rel=1e-9, abs=1e-9 * scale)


def _spec_and_data(fill: AreaFill, **y_axis: object):  # type: ignore[no-untyped-def]
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    spec = replace(
        spec,
        series=(replace(spec.series[0], fill=fill), *spec.series[1:]),
        y_axis=replace(spec.y_axis, **y_axis),
    )
    return spec, compute(gather(table, spec, {}))


def test_the_look_defaults_to_the_series_colour_at_18_percent() -> None:
    spec, _data = _spec_and_data(AreaFill(on=True))
    style = spec.series[0]
    assert shows_fill(spec, style) and not shows_fill(spec, spec.series[1])
    above, below = xy_fill_look(style)
    assert above == below == (style.color, 0.18)
    two = replace(style, fill=AreaFill(True, 0, "#112233", "#445566", 0.5, None))
    assert xy_fill_look(two) == (("#112233", 0.5), ("#445566", 0.18))


def test_the_baseline_is_log10_on_a_log_axis() -> None:
    spec, _data = _spec_and_data(AreaFill(on=True, baseline=100.0), scale=Scale.LOG)
    assert fill_baseline(spec, spec.series[0]) == pytest.approx(2.0)


def test_the_fill_is_cut_at_an_x_break() -> None:
    spec, data = _spec_and_data(AreaFill(on=True, baseline=0.0))
    whole, _ = fill_polygons(data.xy[0], fill_baseline(spec, spec.series[0]))
    spec = replace(spec, x_axis=replace(spec.x_axis, break_from=40.0, break_to=60.0))
    layout = axes_layout(spec, data)
    warped = warp_data(data, layout).xy[0]
    cut, _ = fill_polygons(warped, fill_baseline(spec, spec.series[0]), layout)
    assert len(whole) == 1 and len(cut) == 2
    assert layout.x.warp is not None
    g0, g1 = layout.x.warp.gap
    assert cut[0][0].max() == pytest.approx(g0) and cut[1][0].min() == pytest.approx(g1)


def test_a_baseline_in_a_y_break_goes_to_the_nearer_side() -> None:
    spec, data = _spec_and_data(
        AreaFill(on=True, baseline=5.0), break_from=2.0, break_to=8.0, minimum=0.0
    )
    layout = axes_layout(spec, data)
    assert layout.y.warp is not None
    warped = warp_data(data, layout).xy[0]
    above, _ = fill_polygons(warped, fill_baseline(spec, spec.series[0]), layout)
    low_edge = min(float(p[1].min()) for p in above)
    assert low_edge == pytest.approx(min(layout.y.warp.gap), abs=1e-9) or low_edge == (
        pytest.approx(max(layout.y.warp.gap), abs=1e-9)
    )
