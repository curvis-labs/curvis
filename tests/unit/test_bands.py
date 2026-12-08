"""Error bands as polygons (curvis.charts.bands, step 6.1)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.axes import axes_layout
from curvis.charts.bands import band_edges, band_outline, band_polygons, error_band
from curvis.charts.builder import default_spec
from curvis.charts.data import compute, gather
from curvis.charts.spec import ChartFamily, ErrorBars, ErrorDirection
from tests.unit.charts_tables import replicate_table

NAN = np.nan


def area(polygon: tuple[np.ndarray, np.ndarray]) -> float:
    """Shoelace area of a closed polygon."""
    x, y = polygon
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def test_one_polygon_for_a_band_without_gaps() -> None:
    x = np.array([0.0, 1.0, 2.0])
    polygons = band_polygons(x, np.array([0.0, 1.0, 0.0]), np.array([2.0, 3.0, 2.0]))
    assert len(polygons) == 1
    xs, ys = polygons[0]
    assert xs.tolist() == [0, 1, 2, 2, 1, 0]
    assert ys.tolist() == [2, 3, 2, 0, 1, 0]  # upper edge forward, lower edge back
    assert area(polygons[0]) == pytest.approx(4.0)  # 2 units high over 2 units


def test_a_point_without_an_error_bar_makes_a_gap() -> None:
    x = np.arange(5.0)
    low = np.array([0.0, 0.0, NAN, 0.0, 0.0])
    high = np.array([1.0, 1.0, NAN, 1.0, 1.0])
    polygons = band_polygons(x, low, high)
    assert [p[0][:2].tolist() for p in polygons] == [[0, 1], [3, 4]]
    # a run of one point has no width
    assert band_polygons(x, np.array([0, NAN, 0, NAN, 0]), np.array([1, NAN, 1, NAN, 1])) == []


def test_missing_x_breaks_the_band() -> None:
    polygons = band_polygons(np.array([0.0, NAN, 2.0, 3.0]), np.zeros(4), np.ones(4))
    assert len(polygons) == 1 and polygons[0][0][:2].tolist() == [2, 3]


def _series(direction: ErrorDirection, kind: ErrorBars = ErrorBars.SD):  # type: ignore[no-untyped-def]
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    look = replace(spec.series[0].error_style, direction=direction)
    series = (replace(spec.series[0], error_bars=kind, error_style=look), *spec.series[1:])
    spec = replace(spec, series=series)
    data = compute(gather(table, spec, {}))
    return spec, data, data.xy[0]


def test_edges_follow_the_error_bars_and_their_direction() -> None:
    _spec, _data, both = _series(ErrorDirection.BOTH)
    low, high = band_edges(both)
    np.testing.assert_allclose(low, both.py - both.err_low)
    np.testing.assert_allclose(high, both.py + both.err_high)
    _spec, _data, above = _series(ErrorDirection.ABOVE)
    low, high = band_edges(above)
    np.testing.assert_allclose(low, above.py)  # from the mean up only
    np.testing.assert_allclose(high, above.py + above.err_high)


def test_the_band_is_cut_at_an_x_break() -> None:
    spec, data, series = _series(ErrorDirection.BOTH)
    whole = error_band(series)
    spec = replace(spec, x_axis=replace(spec.x_axis, break_from=40.0, break_to=60.0))
    layout = axes_layout(spec, data)
    from curvis.charts.breaks import warp_data

    warped = warp_data(data, layout).xy[0]
    pieces = error_band(warped, layout)
    assert len(whole) == 1 and len(pieces) == 2
    assert layout.x.warp is not None
    g0, g1 = layout.x.warp.gap
    assert pieces[0][0].max() == pytest.approx(g0) and pieces[1][0].min() == pytest.approx(g1)


def test_outline_is_one_broken_line() -> None:
    polygons = band_polygons(np.arange(4.0), np.zeros(4), np.ones(4))
    xs, _ys = band_outline(polygons)
    assert len(xs) == len(polygons[0][0]) + 2 and np.isnan(xs[-1]) and xs[0] == xs[-2]
    assert band_outline([])[0].size == 0


@given(
    st.lists(
        st.tuples(
            st.floats(-1e3, 1e3),
            st.floats(0, 1e3),
            st.booleans(),
        ),
        min_size=0,
        max_size=30,
    )
)
def test_polygon_area_is_the_trapezoid_area_of_the_band(points: list) -> None:  # type: ignore[type-arg]
    """With X sorted, the band's polygons cover exactly the trapezoids between the edges
    of neighbouring points that both have a band."""
    points = sorted(points)
    x = np.array([p[0] for p in points], dtype=float)
    width = np.array([p[1] if p[2] else NAN for p in points], dtype=float)
    low, high = np.zeros(len(x)), width
    low = np.where(np.isnan(width), NAN, low)
    expected = sum(
        (x[i + 1] - x[i]) * (width[i] + width[i + 1]) / 2
        for i in range(len(x) - 1)
        if np.isfinite(width[i]) and np.isfinite(width[i + 1])
    )
    got = sum(area(p) for p in band_polygons(x, low, high))
    assert got == pytest.approx(expected, rel=1e-9, abs=1e-6)
