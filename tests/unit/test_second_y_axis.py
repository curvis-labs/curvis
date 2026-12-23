"""The second, right-hand Y axis of XY graphs (step 10.4)."""

import json
import math
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.annotations import (
    Box,
    Outline,
    PageFrame,
    draw_one,
    moved,
    new_across,
    on_axis,
    snap_shift,
)
from curvis.charts.axes import AxesLayout, axes_layout
from curvis.charts.breaks import on_left_scale, warp_data
from curvis.charts.builder import default_spec, with_variant, with_y_axis
from curvis.charts.data import ChartData, compute, data_key, gather
from curvis.charts.legend import graph_layout
from curvis.charts.matching import drawn_ranges, feedback, plan_match
from curvis.charts.richtext import Run
from curvis.charts.spec import (
    Annotation,
    AnnotationKind,
    AreaFill,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Gridlines,
    NumberFormat,
    Scale,
    YAxis,
    spec_from_json,
    spec_to_json,
)
from curvis.charts.style import (
    ALL_PARTS,
    SKIP_LOG,
    SKIP_RIGHT_AXIS,
    Y2,
    RangeMode,
    StylePart,
    X,
    Y,
    apply_style,
    extract_style,
    number_axes,
    style_from_json,
    style_to_json,
)
from curvis.core import AddTable, Document, add_graph
from curvis.data import Column, ColumnRole, Table
from curvis.io import project
from curvis.io.project import load, save

GLUCOSE = [2000.0, 1950.0, 1700.0, 1000.0, 200.0, 20.0]


def growth_table() -> Table:
    return Table(
        "Growth",
        [
            Column.new("Time", ColumnRole.X, [0, 2, 4, 6, 8, 10], unit="h"),
            Column.new("OD", ColumnRole.Y, [0.05, 0.1, 0.4, 1.1, 1.8, 2.0]),
            Column.new("Glucose", ColumnRole.Y, GLUCOSE, unit="mg/L"),
        ],
    )


def growth(**y2: object) -> tuple[Table, ChartSpec]:
    """Two series, the second on the right-hand axis."""
    table = growth_table()
    spec = default_spec(table, ChartFamily.XY)
    spec = with_y_axis(spec, [spec.series[1].source], YAxis.RIGHT, table)
    return table, replace(spec, y2_axis=replace(spec.y2_axis, **y2))  # type: ignore[arg-type]


def drawn(table: Table, spec: ChartSpec) -> tuple[ChartData, AxesLayout]:
    data = compute(gather(table, spec, {}))
    return data, axes_layout(spec, data)


# --- which axis a series is on -----------------------------------------------------------


def test_the_axes_are_named_after_the_series_on_them() -> None:
    table, spec = growth()
    assert (spec.y_axis.title, spec.y2_axis.title) == ("OD", "Glucose (mg/L)")
    back = with_y_axis(spec, [spec.series[1].source], YAxis.LEFT, table)
    assert (back.y_axis.title, back.y2_axis.title) == ("", "")
    assert back == default_spec_like(back, table)


def default_spec_like(spec: ChartSpec, table: Table) -> ChartSpec:
    fresh = default_spec(table, ChartFamily.XY)
    return replace(fresh, id=spec.id)


def test_a_typed_title_is_kept() -> None:
    table, spec = growth()
    spec = replace(spec, y2_axis=replace(spec.y2_axis, title="Sugar"))
    back = with_y_axis(spec, [spec.series[1].source], YAxis.LEFT, table)
    assert back.y2_axis.title == "Sugar"
    assert not back.has_right_axis


def test_only_xy_graphs_draw_it_and_other_types_keep_it() -> None:
    table, spec = growth()
    bar = with_variant(spec, ChartVariant.BAR, table)
    assert spec.has_right_axis and not bar.has_right_axis
    assert axes_layout(bar, compute(gather(table, bar, {}))).y2 is None
    assert with_variant(bar, ChartVariant.SCATTER, table).has_right_axis


def test_a_fill_its_new_log_axis_cannot_show_is_refused() -> None:
    table, spec = growth(scale=Scale.LOG)
    first = replace(spec.series[0], fill=AreaFill(on=True))
    spec = replace(spec, series=(first, spec.series[1]))
    with pytest.raises(ValueError, match="right Y axis is a log axis"):
        with_y_axis(spec, [first.source], YAxis.RIGHT, table)
    with pytest.raises(ValueError, match="above 0 on a log Y axis"):
        replace(spec, series=(replace(first, axis=YAxis.RIGHT), spec.series[1]))


def test_a_fill_on_a_linear_right_axis_does_not_stop_a_change_of_type() -> None:
    """A log left axis cannot show a fill to 0, but the series is on the right one."""
    table, spec = growth()
    filled = replace(spec.series[1], fill=AreaFill(on=True))
    spec = replace(
        spec, series=(spec.series[0], filled), y_axis=replace(spec.y_axis, scale=Scale.LOG)
    )
    box = with_variant(spec, ChartVariant.BOX, table)
    assert box.series[1].fill.on


# --- layout ------------------------------------------------------------------------------


def test_each_axis_covers_its_own_series() -> None:
    table, spec = growth(number_format=NumberFormat.DECIMALS, decimals=1)
    _data, layout = drawn(table, spec)
    assert layout.y.high < 3 and layout.y2 is not None and layout.y2.high > 2000
    assert all("." in t.label for t in layout.y2.major)
    assert layout.right == {spec.series[1].source}


def test_without_a_series_on_the_right_the_layout_is_as_before() -> None:
    table = growth_table()
    spec = default_spec(table, ChartFamily.XY)
    _data, layout = drawn(table, spec)
    assert layout.y2 is None and layout.right_axis is None and layout.right_room == 0
    assert layout.of(spec.series[0].source) is layout


def test_a_left_axis_without_series_has_no_ticks() -> None:
    table, spec = growth()
    spec = with_y_axis(spec, [s.source for s in spec.series], YAxis.RIGHT, table)
    _data, layout = drawn(table, spec)
    assert layout.y.major == () and layout.y.minor == ()
    assert layout.y2 is not None and layout.y2.major


@pytest.mark.parametrize("left_reversed", [False, True])
@pytest.mark.parametrize("right_reversed", [False, True])
@pytest.mark.parametrize("log", [False, True])
def test_values_keep_their_height_on_the_right_axis(
    left_reversed: bool, right_reversed: bool, log: bool
) -> None:
    """A value mapped to the left axis is as high on the plot as on the right one."""
    table, spec = growth(reversed=right_reversed, scale=Scale.LOG if log else Scale.LINEAR)
    spec = replace(spec, y_axis=replace(spec.y_axis, reversed=left_reversed))
    data, layout = drawn(table, spec)
    y2 = layout.y2
    assert y2 is not None
    values = np.log10(GLUCOSE) if log else np.array(GLUCOSE)
    height = (values - y2.low) / (y2.high - y2.low)
    if right_reversed:
        height = 1 - height
    mapped = on_left_scale(data, layout)
    py = next(s for s in mapped.xy if s.source == spec.series[1].source).py
    found = (py - layout.y.low) / (layout.y.high - layout.y.low)
    if left_reversed:
        found = 1 - found
    np.testing.assert_allclose(found, height, atol=1e-12)
    left = next(s for s in mapped.xy if s.source == spec.series[0].source)
    np.testing.assert_array_equal(left.py, data.xy[0].py)
    # The ticks go where their values are.
    right = layout.right_axis
    assert right is not None
    for tick, own in zip(right.major, y2.major, strict=True):
        assert tick.label == own.label
        assert math.isclose(tick.value, float(layout.to_left(np.array([own.value]))[0]))


@given(
    st.integers(100, 900).map(float),  # a break may start or end at a point: it is shown
    st.integers(1000, 1900).map(float),
    st.booleans(),
    st.none() | st.floats(0.2, 0.8),
)
def test_a_break_on_the_right_axis_keeps_order(
    start: float, end: float, reverse: bool, share: float | None
) -> None:
    table, spec = growth(break_from=start, break_to=end, reversed=reverse, break_share=share)
    data, layout = drawn(table, spec)
    y2, right = layout.y2, layout.right_axis
    assert y2 is not None and y2.warp is not None and right is not None
    assert right.warp is not None and layout.y.warp is None
    own = y2.warp.values(np.array(GLUCOSE))
    shown = ~np.isnan(own)
    warped = next(s for s in warp_data(data, layout).xy if s.source == spec.series[1].source)
    np.testing.assert_allclose(warped.py[shown], layout.to_left(own)[shown], rtol=1e-9)
    assert np.isnan(warped.py[~shown]).all()


def test_the_right_axis_takes_room_from_a_legend_on_the_right() -> None:
    table, spec = growth()
    _data, layout = drawn(table, spec)
    assert 0 < layout.right_room < 0.5
    data = compute(gather(table, spec, {}))
    names = [(Run(name),) for name in ("OD", "Glucose")]
    whole, legend = graph_layout(spec, data, names)
    assert whole.right_room == layout.right_room and legend is not None


def test_the_scale_of_each_axis_is_part_of_the_plot_data() -> None:
    _table, spec = growth()
    log = replace(spec, y2_axis=replace(spec.y2_axis, scale=Scale.LOG))
    titled = replace(spec, y2_axis=replace(spec.y2_axis, title="Sugar"))
    assert data_key(log) != data_key(spec) == data_key(titled)


# --- projects ----------------------------------------------------------------------------


def _document(spec: ChartSpec, table: Table) -> Document:
    doc = Document(name="Growth")
    doc.execute(AddTable(table))
    doc.execute(add_graph(doc, spec))
    return doc


def test_a_project_keeps_it(tmp_path: Path) -> None:
    table, spec = growth(scale=Scale.LOG, gridlines=Gridlines.MAJOR, suffix=" mg/L")
    assert spec_from_json(json.loads(json.dumps(spec_to_json(spec)))) == spec
    save(_document(spec, table), tmp_path / "g.cvp")
    assert load(tmp_path / "g.cvp").graphs[0] == spec


def test_an_older_project_has_everything_on_the_left(tmp_path: Path) -> None:
    table = growth_table()
    line = Annotation(AnnotationKind.Y_LINE, 0, 1)
    spec = replace(default_spec(table, ChartFamily.XY), annotations=(line,))
    new, old = tmp_path / "new.cvp", tmp_path / "old.cvp"
    save(_document(spec, table), new)
    with zipfile.ZipFile(new) as source, zipfile.ZipFile(old, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "project.json":
                data = json.loads(content)
                data["schema_version"] = 30
                for graph in data["document"]["graphs"]:
                    del graph["y2_axis"]
                    for annotation in graph["annotations"]:
                        del annotation["axis"]
                    for style in graph["series"]:
                        del style["axis"]
                migrated = project.MIGRATIONS[30](json.loads(json.dumps(data)))
                assert [s["axis"] for s in migrated["document"]["graphs"][0]["series"]] == ["y"] * 2
                content = json.dumps(data).encode()
            target.writestr(name, content)
    assert load(old).graphs[0] == spec


# --- lines and bands at Y values ---------------------------------------------------------


def _frame(**y2: object) -> tuple[ChartSpec, PageFrame]:
    table, spec = growth(minimum=0.0, maximum=2000.0, **y2)
    spec = replace(spec, y_axis=replace(spec.y_axis, minimum=0.0, maximum=2.0))
    _data, layout = drawn(table, spec)
    return spec, PageFrame((300.0, 200.0), Box(50, 20, 250, 120), layout)


def _heights(spec: ChartSpec, annotation: Annotation, frame: PageFrame) -> list[float]:
    shapes = draw_one(spec, annotation, frame)
    return [round(s.points[0][1], 6) for s in shapes if isinstance(s, Outline)]


def test_a_line_follows_the_axis_chosen() -> None:
    spec, frame = _frame()
    left = Annotation(AnnotationKind.Y_LINE, 0, 0.5)
    right = Annotation(AnnotationKind.Y_LINE, 0, 1000, axis=YAxis.RIGHT)
    assert _heights(spec, left, frame) == [95]
    assert _heights(spec, right, frame) == [70]
    spec, upside_down = _frame(reversed=True)
    assert _heights(spec, replace(right, y=500), upside_down) == [45]
    spec, broken = _frame(break_from=300.0, break_to=1200.0)
    assert _heights(spec, right, broken) == []  # in the range the right axis skips


def test_changing_the_axis_of_a_line_leaves_it_in_place() -> None:
    spec, frame = _frame()
    line = Annotation(AnnotationKind.Y_LINE, 0, 0.5)
    other = on_axis(line, frame, YAxis.RIGHT)
    assert (other.y, other.axis) == (500.0, YAxis.RIGHT)
    assert _heights(spec, other, frame) == _heights(spec, line, frame)
    assert on_axis(other, frame, YAxis.LEFT).y == 0.5


def test_a_line_on_the_right_axis_moves_and_snaps_by_its_values() -> None:
    spec, frame = _frame()
    band = Annotation(AnnotationKind.Y_BAND, 0, 500, 0, 1000, axis=YAxis.RIGHT)
    assert moved(band, frame, 0, -25).values == (1000.0, 1500.0)
    assert snap_shift(spec, band, frame, 0, -24, 5) == (0, -25)


def test_a_new_line_follows_the_only_axis_with_series() -> None:
    table, spec = growth()
    assert new_across(spec, AnnotationKind.Y_LINE, _frame()[1]).axis is YAxis.LEFT
    spec = with_y_axis(spec, [s.source for s in spec.series], YAxis.RIGHT, table)
    _data, layout = drawn(table, spec)
    frame = PageFrame((300.0, 200.0), Box(50, 20, 250, 120), layout)
    line = new_across(spec, AnnotationKind.Y_LINE, frame)
    assert (line.axis, line.y) == (YAxis.RIGHT, 0.0)
    assert new_across(spec, AnnotationKind.X_LINE, frame).axis is YAxis.LEFT


# --- Match style -------------------------------------------------------------------------


def test_match_style_copies_both_y_axes() -> None:
    _table, source = growth(scale=Scale.LOG, gridlines=Gridlines.MAJOR)
    _table, target = growth()
    matched = apply_style(target, extract_style(source, {}))
    assert matched.skipped == ()
    assert matched.spec.y2_axis.scale is Scale.LOG
    assert matched.spec.y2_axis.gridlines is Gridlines.MAJOR
    assert matched.spec.y_axis.scale is Scale.LINEAR
    assert matched.spec.y2_axis.title == target.y2_axis.title
    assert number_axes(source) == {X, Y, Y2}


def test_match_style_between_graphs_with_and_without_a_second_axis() -> None:
    table, two = growth(scale=Scale.LOG)
    one = default_spec(table, ChartFamily.XY)
    to_one = apply_style(one, extract_style(two, {}))
    assert to_one.skipped == (SKIP_RIGHT_AXIS,)
    assert not to_one.spec.has_right_axis and to_one.spec.y2_axis == AxisSpec()
    to_two = apply_style(two, extract_style(one, {}))
    assert to_two.skipped == ()
    assert to_two.spec.y2_axis == two.y2_axis  # its own options stay
    assert [s.axis for s in to_two.spec.series] == [YAxis.LEFT, YAxis.RIGHT]


def test_the_feedback_names_the_skipped_axis() -> None:
    table, two = growth()
    one = replace(default_spec(table, ChartFamily.XY), show_legend=False)
    plan = plan_match(
        extract_style(two, {}), [one], {table.id: table}, lambda _s: None, parts=ALL_PARTS
    )
    assert feedback(plan, {one.id: "Graph 1"}).endswith(
        "A right Y axis is skipped on Graph 1, which has none."
    )


def test_a_log_right_axis_is_skipped_where_a_fill_needs_a_linear_one() -> None:
    _table, source = growth(scale=Scale.LOG)
    _table, target = growth()
    filled = replace(target.series[1], fill=AreaFill(on=True))
    target = replace(target, series=(target.series[0], filled))
    matched = apply_style(target, extract_style(source, {}), {StylePart.AXES})
    assert matched.skipped == (SKIP_LOG,)
    assert matched.spec.y2_axis.scale is Scale.LINEAR


def test_ranges_are_matched_axis_by_axis() -> None:
    table, source = growth(minimum=0.0, maximum=3000.0)
    target = replace(source, id="other", y2_axis=replace(source.y2_axis, maximum=2500.0))
    data = compute(gather(table, source, {}))
    assert drawn_ranges(source, data)[Y2] == (0.0, 3000.0)
    plan = plan_match(
        extract_style(source, {}),
        [target],
        {table.id: table},
        lambda _s: data,
        parts=ALL_PARTS,
        range_mode=RangeMode.SOURCE,
        source=source,
    )
    assert plan.specs[0].y2_axis.maximum == 3000.0


def test_a_saved_style_keeps_it_and_older_versions_can_read_the_rest() -> None:
    _table, spec = growth(scale=Scale.LOG)
    style = extract_style(spec, {})
    stored = json.loads(json.dumps(style_to_json(style)))
    assert stored["number_axes"] == ["x", "y"]
    assert style_from_json(stored) == style
    del stored["y2_axis"]
    assert style_from_json(stored).number_axes == {X, Y}
