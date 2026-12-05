"""Error bar types (95% CI, range, IQR) and their formatting: direction, line width,
colour and caps, in the plot data, the bar marks, both renderers and the spec's JSON.
The numbers themselves are validated against R in tests/validation (``error_bars``)."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.axes import (
    BOX_LINE_PT,
    CAP_SHARE,
    ERROR_BAR_WIDTH_PT,
    axes_layout,
    xy_error_bar_look,
)
from curvis.charts.breaks import error_lines as _error_lines
from curvis.charts.builder import default_spec, with_variant
from curvis.charts.data import box_stats, compute, gather, row_quartiles
from curvis.charts.marks import Lines, Rect, bar_marks
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorBarStyle,
    ErrorDirection,
    spec_from_json,
    spec_to_json,
)
from curvis.charts.tooltips import describe_category, describe_point
from curvis.data import Table
from tests.unit.charts_tables import column_table, replicate_table


def styled(spec: ChartSpec, kind: ErrorBars, **look: object) -> ChartSpec:
    series = tuple(
        replace(s, error_bars=kind, error_style=ErrorBarStyle(**look))  # type: ignore[arg-type]
        for s in spec.series
    )
    return replace(spec, series=series)


def bar_spec(table: Table, kind: ErrorBars, **look: object) -> ChartSpec:
    return styled(default_spec(table, ChartFamily.BAR), kind, **look)


def drawn(spec: ChartSpec, table: Table):  # type: ignore[no-untyped-def]
    data = compute(gather(table, spec, {}))
    layout = axes_layout(spec, data)
    return data, layout, bar_marks(spec, data, layout)


# --- statistics ----------------------------------------------------------------------


@given(
    st.lists(
        st.lists(
            st.one_of(st.floats(-1e6, 1e6, allow_nan=False), st.just(math.nan)),
            min_size=4,
            max_size=4,
        ),
        min_size=1,
        max_size=12,
    )
)
def test_row_quartiles_are_box_stats_for_each_group(groups: list[list[float]]) -> None:
    data = np.array(groups, dtype=np.float64).T  # values x groups
    q1, median, q3 = row_quartiles(data)
    for j, group in enumerate(groups):
        b = box_stats(group)
        np.testing.assert_array_equal([q1[j], median[j], q3[j]], [b.q1, b.median, b.q3])


def test_bars_with_iqr_show_the_median_and_the_quartiles() -> None:
    table = column_table()  # Control 1, 2, 4, 8
    data, _layout, marks = drawn(bar_spec(table, ErrorBars.IQR), table)
    control = data.categories[0]
    b = box_stats([1.0, 2.0, 4.0, 8.0])
    assert (control.center, control.low, control.high) == (b.median, b.q1, b.q3)
    assert control.mean == 3.75  # still the mean, for tooltips
    bar = next(s for s in marks.shapes if isinstance(s, Rect))
    assert bar.y1 == b.median
    # Auto: away from zero, so only above the median.
    assert (control.err_low, control.err_high) == (0.0, b.q3 - b.median)


@pytest.mark.parametrize("kind", [ErrorBars.CI95, ErrorBars.RANGE])
def test_ci_and_range_bars_show_the_mean(kind: ErrorBars) -> None:
    table = column_table()
    control = compute(gather(table, bar_spec(table, kind), {})).categories[0]
    assert control.center == control.mean == 3.75
    if kind is ErrorBars.RANGE:
        assert (control.low, control.high) == (1.0, 8.0)
    else:
        assert control.low < control.mean < control.high
        assert control.high - control.mean == pytest.approx(control.mean - control.low)


def test_xy_points_with_iqr_are_medians() -> None:
    table = replicate_table()
    spec = styled(default_spec(table, ChartFamily.XY), ErrorBars.IQR)
    control = compute(gather(table, spec, {})).xy[0]
    group = table.group_columns(table.replicate_groups[0].id)
    for i in range(len(control.y)):
        b = box_stats([c.values[i] for c in group])
        assert (control.y[i], control.low[i], control.high[i]) == (b.median, b.q1, b.q3)
        assert control.err_low[i] == b.median - b.q1
        assert control.err_high[i] == b.q3 - b.median


def test_one_value_has_no_ci_and_a_zero_range() -> None:
    table = column_table()
    one = table.columns[1]
    one.values = np.array([5.0, np.nan, np.nan, np.nan])
    ci = compute(gather(table, bar_spec(table, ErrorBars.CI95), {})).categories[1]
    assert math.isnan(ci.low) and (ci.err_low, ci.err_high) == (0.0, 0.0)
    span = compute(gather(table, bar_spec(table, ErrorBars.RANGE), {})).categories[1]
    assert (span.low, span.high) == (5.0, 5.0) and span.err_high == 0.0


# --- direction -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("direction", "below", "above"),
    [
        (ErrorDirection.AUTO, False, True),
        (ErrorDirection.BOTH, True, True),
        (ErrorDirection.ABOVE, False, True),
        (ErrorDirection.BELOW, True, False),
    ],
)
def test_bar_directions(direction: ErrorDirection, below: bool, above: bool) -> None:
    table = column_table()
    data, _layout, marks = drawn(bar_spec(table, ErrorBars.SD, direction=direction), table)
    control = data.categories[0]
    assert (control.err_low > 0, control.err_high > 0) == (below, above)
    (error, *_rest) = [line for line in marks.lines if line.width_pt == BOX_LINE_PT]
    caps = [seg for seg in error.segments if seg[0][1] == seg[1][1]]
    assert len(caps) == below + above  # a cap only at an end the bar reaches


def test_auto_bars_go_down_from_a_negative_mean() -> None:
    table = column_table()
    table.columns[0].values = np.array([-1.0, -2.0, -4.0, -8.0])
    control = compute(gather(table, bar_spec(table, ErrorBars.SEM), {})).categories[0]
    assert control.err_low > 0 and control.err_high == 0.0


def test_xy_directions_hide_one_side() -> None:
    table = replicate_table()
    base = default_spec(table, ChartFamily.XY)
    both = compute(gather(table, styled(base, ErrorBars.SD), {})).xy[0]
    assert np.all(np.isfinite(both.err_low)) and np.all(np.isfinite(both.err_high))
    above = compute(
        gather(table, styled(base, ErrorBars.SD, direction=ErrorDirection.ABOVE), {})
    ).xy[0]
    assert np.all(np.isnan(above.err_low))
    np.testing.assert_array_equal(above.err_high, both.err_high)
    below = compute(
        gather(table, styled(base, ErrorBars.SD, direction=ErrorDirection.BELOW), {})
    ).xy[0]
    assert np.all(np.isnan(below.err_high))
    # Export: per point the bar, a gap and one cap (NaN where the other cap would be).
    _xs, ys = _error_lines(above, 0.1)
    rows = ys.reshape(-1, 9)
    assert np.all(np.isfinite(rows[:, 3:5])) and np.all(np.isnan(rows[:, 6:8]))
    _xs, ys = _error_lines(above, 0.0)
    assert ys.reshape(-1, 3).shape[0] == len(above.py)  # no caps at all


def test_column_scatter_direction() -> None:
    table = column_table()
    spec = with_variant(default_spec(table, ChartFamily.BAR), ChartVariant.COLUMN_SCATTER, table)
    auto = compute(gather(table, styled(spec, ErrorBars.SD), {})).categories[0]
    assert auto.plot_low < auto.plot_mean < auto.plot_high  # both ways
    up = compute(
        gather(table, styled(spec, ErrorBars.SD, direction=ErrorDirection.ABOVE), {})
    ).categories[0]
    assert math.isnan(up.plot_low) and up.plot_high == auto.plot_high


# --- line width, colour and caps ----------------------------------------------------------


def test_bar_error_bars_take_their_width_colour_and_caps() -> None:
    table = column_table()
    spec = bar_spec(table, ErrorBars.SD, line_width=2.0, color="#ff0000", cap_width=0.0)
    _data, _layout, marks = drawn(spec, table)
    errors = [line for line in marks.lines if line.color == "#ff0000"]
    assert len(errors) == 2  # one per bar
    for error in errors:
        assert error.width_pt == 2.0
        assert all(seg[0][0] == seg[1][0] for seg in error.segments)  # no caps, only bars


def test_bar_cap_width_in_points() -> None:
    table = column_table()
    narrow = drawn(bar_spec(table, ErrorBars.SD, cap_width=4.0), table)[2]
    wide = drawn(bar_spec(table, ErrorBars.SD, cap_width=8.0), table)[2]

    def cap(marks) -> float:  # type: ignore[no-untyped-def]
        line: Lines = marks.lines[0]
        ((x0, _y0), (x1, _y1)) = line.segments[1]
        return x1 - x0

    assert cap(wide) == pytest.approx(2 * cap(narrow))


def test_auto_column_scatter_error_bars_are_drawn_with_the_mean_in_ink() -> None:
    table = column_table()
    spec = with_variant(default_spec(table, ChartFamily.BAR), ChartVariant.COLUMN_SCATTER, table)
    marks = drawn(spec, table)[2]
    assert all(line.color == spec.palette.ink for line in marks.over)
    marks = drawn(styled(spec, ErrorBars.SD, color="#00ff00"), table)[2]
    assert {line.color for line in marks.over} == {spec.palette.ink, "#00ff00"}


def test_xy_error_bar_look() -> None:
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    data = compute(gather(table, spec, {}))
    layout = axes_layout(spec, data)
    span = layout.x.high - layout.x.low
    style = spec.series[0]
    assert xy_error_bar_look(spec, style, layout) == (
        style.color,
        ERROR_BAR_WIDTH_PT,
        pytest.approx(CAP_SHARE * span),
    )
    custom = replace(style, error_style=ErrorBarStyle(line_width=2.0, color="#ff00ff"))
    color, width, _cap = xy_error_bar_look(spec, custom, layout)
    assert (color, width) == ("#ff00ff", 2.0)
    four = replace(style, error_style=ErrorBarStyle(cap_width=4.0))
    eight = replace(style, error_style=ErrorBarStyle(cap_width=8.0))
    cap4, cap8 = (xy_error_bar_look(spec, s, layout)[2] for s in (four, eight))
    assert cap8 == pytest.approx(2 * cap4) and cap4 > 0
    none = replace(style, error_style=ErrorBarStyle(cap_width=0.0))
    assert xy_error_bar_look(spec, none, layout)[2] == 0.0


# --- spec ---------------------------------------------------------------------------------


def test_error_style_round_trips_through_json() -> None:
    table = column_table()
    spec = bar_spec(
        table,
        ErrorBars.IQR,
        direction=ErrorDirection.BOTH,
        line_width=1.5,
        color="#123456",
        cap_width=0.0,
    )
    again = spec_from_json(spec_to_json(spec))
    assert again == spec
    plain = default_spec(table, ChartFamily.BAR)
    assert spec_from_json(spec_to_json(plain)).series[0].error_style == ErrorBarStyle()


def test_a_series_without_an_error_style_reads_as_auto() -> None:
    table = column_table()
    data = spec_to_json(default_spec(table, ChartFamily.BAR))
    for s in data["series"]:
        del s["error_style"]
    assert spec_from_json(data).series[0].error_style == ErrorBarStyle()


@pytest.mark.parametrize(
    "look",
    [
        {"color": "red"},
        {"line_width": 0.0},
        {"line_width": math.inf},
        {"cap_width": -1.0},
    ],
)
def test_bad_error_styles_are_refused(look: dict[str, object]) -> None:
    table = column_table()
    with pytest.raises(ValueError, match="error bar"):
        bar_spec(table, ErrorBars.SD, **look)


# --- tooltips -----------------------------------------------------------------------------


def test_tooltips_name_the_interval() -> None:
    table = column_table()
    ci = compute(gather(table, bar_spec(table, ErrorBars.CI95), {})).categories[0]
    text = describe_category(ci, ChartVariant.BAR)
    assert "Mean: 3.75" in text and "95% CI: " in text and " to " in text
    iqr = compute(gather(table, bar_spec(table, ErrorBars.IQR), {})).categories[0]
    text = describe_category(iqr, ChartVariant.BAR)
    assert "Median: 3" in text and "IQR: " in text and "Mean" not in text
    span = compute(gather(table, bar_spec(table, ErrorBars.RANGE), {})).categories[0]
    assert "Range: 1 to 8" in describe_category(span, ChartVariant.BAR)
    xy_table = replicate_table()
    spec = styled(default_spec(xy_table, ChartFamily.XY), ErrorBars.IQR)
    point = compute(gather(xy_table, spec, {})).xy[0]
    assert describe_point(point, 0).splitlines()[2].startswith("Median: ")
