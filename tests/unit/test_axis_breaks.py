"""Axis breaks (step 5.4): the warp, the ticks of a broken axis, and how data and marks
are mapped and cut. The drawing itself is compared in tests/ui/test_image_diff.py."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.axes import AxesLayout, AxisLayout, axes_layout, axis_warp
from curvis.charts.breaks import cut, has_break, warp_data, warp_marks
from curvis.charts.builder import default_spec
from curvis.charts.data import compute, gather
from curvis.charts.marks import Hit, Marks, Rect, bar_marks
from curvis.charts.spec import AxisSpec, ChartFamily, Scale, axis_break_problem
from curvis.charts.warp import GAP_SHARE, Warp
from tests.unit.charts_tables import column_table, replicate_table

WARP = Warp.of(0.0, 100.0, 20.0, 80.0, None)  # Auto: both parts show 20, so half each


def test_auto_share_is_in_proportion_to_the_values_shown() -> None:
    assert WARP.share == pytest.approx(0.5)
    assert Warp.of(0.0, 100.0, 30.0, 90.0, None).share == pytest.approx(0.75)
    assert Warp.of(0.0, 100.0, 30.0, 90.0, 0.2).share == 0.2


def test_the_gap_takes_its_share_between_the_parts() -> None:
    gap_start, gap_end = WARP.gap
    assert gap_start == pytest.approx(0.5 * (1 - GAP_SHARE) * 100)
    assert gap_end - gap_start == pytest.approx(GAP_SHARE * 100)
    assert WARP.value(0.0) == 0.0 and WARP.value(100.0) == pytest.approx(100.0)
    assert WARP.value(20.0) == pytest.approx(gap_start)
    assert WARP.value(80.0) == pytest.approx(gap_end)
    assert math.isnan(WARP.value(50.0)) and math.isnan(WARP.value(math.inf))


def test_values_match_value_and_clamped_moves_to_the_nearer_end() -> None:
    v = np.array([0.0, 10.0, 20.0, 30.0, 60.0, 80.0, 95.0, np.nan])
    expected = [WARP.value(x) for x in v]
    np.testing.assert_allclose(WARP.values(v), expected, equal_nan=True)
    gap_start, gap_end = WARP.gap
    np.testing.assert_allclose(WARP.clamped([30.0, 60.0]), [gap_start, gap_end])
    assert WARP.shows(20.0) and WARP.shows(80.0) and not WARP.shows(50.0)


@given(
    st.floats(-1e6, 1e6),
    st.floats(0.01, 0.98),
    st.floats(0.01, 0.98),
    st.floats(1e-3, 1e6),
    st.one_of(st.none(), st.floats(0.1, 0.9)),
)
def test_the_warp_keeps_order(
    low: float, a: float, b: float, span: float, share: float | None
) -> None:
    lo, hi = sorted((a, b))
    if hi - lo < 1e-3:
        return
    w = Warp.of(low, low + span, low + lo * span, low + hi * span, share)
    xs = np.linspace(low, low + span, 201)
    ys = w.values(xs)
    shown = ys[np.isfinite(ys)]
    assert np.all(np.diff(shown) >= -1e-9 * span)
    assert shown[0] == pytest.approx(low) and shown[-1] == pytest.approx(low + span)


def _xy(**y: object):  # type: ignore[no-untyped-def]
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    spec = replace(spec, y_axis=replace(spec.y_axis, **y))
    return spec, compute(gather(table, spec, {}))


def test_a_broken_axis_has_ticks_in_both_parts_and_none_in_the_gap() -> None:
    spec, data = _xy()
    plain = axes_layout(spec, data).y
    start = plain.low + 0.3 * (plain.high - plain.low)
    end = plain.low + 0.6 * (plain.high - plain.low)
    spec, data = _xy(break_from=start, break_to=end)
    y = axes_layout(spec, data).y
    assert y.warp is not None and (y.low, y.high) == (plain.low, plain.high)
    gap_start, gap_end = y.warp.gap
    values = [t.value for t in y.major]
    assert any(v < gap_start for v in values) and any(v > gap_end for v in values)
    assert not any(gap_start < v < gap_end for v in values + list(y.minor))
    assert all(math.isfinite(v) for v in values)


def test_labels_either_side_of_the_gap_do_not_run_into_each_other() -> None:
    spec, data = _xy()
    plain = axes_layout(spec, data).y
    step = plain.major[1].value - plain.major[0].value
    # A break from one tick to the next: both are drawn at the edges of the gap.
    a, b = plain.major[1].value, plain.major[1].value + step
    spec, data = _xy(break_from=a, break_to=b, major_step=step)
    y = axes_layout(spec, data).y
    assert y.warp is not None
    gap_start, gap_end = y.warp.gap
    at = {round(t.value, 6): t.label for t in y.major}
    assert at[round(gap_start, 6)] != "" and at[round(gap_end, 6)] == ""


def test_a_break_outside_the_range_or_on_a_log_axis_is_left_out() -> None:
    axis = AxisSpec(break_from=5.0, break_to=8.0)
    assert axis_warp(axis, 0.0, 10.0) is not None
    assert axis_warp(axis, 6.0, 10.0) is None
    assert axis_warp(axis, 0.0, 7.0) is None
    assert axis_warp(replace(axis, scale=Scale.LOG), 0.0, 10.0) is None
    assert axis_warp(AxisSpec(), 0.0, 10.0) is None


def test_validation_messages() -> None:
    assert axis_break_problem(AxisSpec()) is None
    assert axis_break_problem(AxisSpec(break_from=1.0, break_to=2.0)) is None
    assert "both" in str(axis_break_problem(AxisSpec(break_to=2.0)))
    assert "below its to" in str(axis_break_problem(AxisSpec(break_from=2.0, break_to=1.0)))
    log = AxisSpec(scale=Scale.LOG, break_from=1.0, break_to=2.0)
    assert "log axis" in str(axis_break_problem(log))


LAYOUT = AxesLayout(AxisLayout(0.0, 10.0, ()), AxisLayout(0.0, 100.0, (), warp=WARP))


def test_cut_ends_a_line_at_the_gap_edges() -> None:
    gap_start, gap_end = WARP.gap
    xs = np.array([0.0, 10.0])
    ys = WARP.values([0.0, 100.0])  # from the lower part to the upper one
    cx, cy = cut(xs, ys, LAYOUT)
    finite = np.isfinite(cy)
    assert np.isnan(cy).sum() == 1  # one break in the line
    assert gap_start in cy[finite] and gap_end in cy[finite]
    assert np.all(np.isfinite(cx[finite]))
    assert cx[finite][0] == 0.0 and cx[finite][-1] == 10.0


def test_cut_leaves_a_line_without_a_break_alone() -> None:
    plain = AxesLayout(AxisLayout(0.0, 10.0, ()), AxisLayout(0.0, 100.0, ()))
    assert not has_break(plain) and has_break(LAYOUT)
    xs, ys = np.array([0.0, 5.0, 10.0]), np.array([1.0, 50.0, 99.0])
    cx, cy = cut(xs, ys, plain)
    np.testing.assert_array_equal(cx, xs)
    np.testing.assert_array_equal(cy, ys)


def test_points_in_the_skipped_range_are_not_drawn() -> None:
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    data = compute(gather(table, spec, {}))
    y = data.xy[0].py
    start, end = float(np.nanmin(y)) + 0.1, float(np.nanmax(y)) - 0.1
    spec = replace(spec, y_axis=replace(spec.y_axis, break_from=start, break_to=end))
    layout = axes_layout(spec, data)
    shown = warp_data(data, layout)
    skipped = (y > start) & (y < end)
    assert skipped.any()
    assert np.all(np.isnan(shown.xy[0].py[skipped]))
    assert np.all(np.isfinite(shown.xy[0].py[~skipped & np.isfinite(y)]))


def test_a_bar_across_the_gap_is_drawn_in_two_pieces() -> None:
    gap_start, gap_end = WARP.gap
    marks = Marks()
    marks.shapes.append(Rect(0.0, 0.0, 1.0, 90.0, "#000000", 1.0, "#000000", 1.0))
    marks.hits.append(Hit(0.0, 0.0, 1.0, 50.0, "s"))
    shown = warp_marks(marks, LAYOUT)
    rects = [s for s in shown.shapes if isinstance(s, Rect)]
    assert [(r.y0, r.y1) for r in rects] == pytest.approx(
        [(0.0, gap_start), (gap_end, WARP.value(90.0))]
    )
    assert shown.hits[0].y1 == pytest.approx(gap_end)  # clamped to the nearer edge


def test_bar_graphs_with_a_break_keep_every_bar() -> None:
    table = column_table()
    spec = default_spec(table, ChartFamily.BAR)
    data = compute(gather(table, spec, {}))
    plain = axes_layout(spec, data)
    low, high = plain.y.low, plain.y.high
    y = replace(spec.y_axis, break_from=low + 0.2 * (high - low), break_to=low + 0.3 * (high - low))
    spec = replace(spec, y_axis=y)
    layout = axes_layout(spec, data)
    assert layout.y.warp is not None
    marks = warp_marks(bar_marks(spec, data, layout), layout)
    for shape in marks.shapes:
        if isinstance(shape, Rect):
            assert all(math.isfinite(v) for v in (shape.y0, shape.y1))
