"""Heat maps: their cells, colour range, layout and marks, and how they are stored."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from curvis.charts.axes import axes_layout
from curvis.charts.builder import (
    CORRELATION_TITLE,
    HEAT_MAP_ONLY,
    MATRIX_ONLY,
    Z_SCORE_TITLE,
    correlation_spec,
    default_spec,
    with_scaling,
)
from curvis.charts.color_scales import table as scale_table
from curvis.charts.heat_map import Cell, color_range, row_name_column
from curvis.charts.marks import VALUES_DO_NOT_FIT, bar_marks, cell_texts, heat_map_notes
from curvis.charts.plot_types import Choice, Plotter, PlotType
from curvis.charts.spec import (
    ROW_NUMBERS,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Frame,
    NumberFormat,
    Scale,
    Scaling,
    spec_from_json,
    spec_problem,
    spec_to_json,
)
from curvis.charts.style import (
    ALL_PARTS,
    COLOR,
    SKIP_COLOR_SCALE,
    SKIP_SERIES,
    apply_style,
    axis_ranges,
    extract_style,
    number_axes,
    style_from_json,
    style_to_json,
)
from curvis.charts.tooltips import describe_heat_cell
from curvis.data import Column, ColumnRole, ReplicateGroup, Table
from tests.unit.charts_tables import replicate_table
from tests.unit.heat_map_cases import (
    GRAPHS,
    correlation_of,
    drawn,
    expression_table,
    look,
    of_table,
    replicate_heat_table,
    results_of,
)


def heat(table: Table, **changes: object):  # type: ignore[no-untyped-def]
    found = drawn(table, look(default_spec(table, ChartFamily.HEAT_MAP), **changes))[1].heat
    assert found is not None
    return found


# --- cells -------------------------------------------------------------------------------


def test_the_cells_are_the_table() -> None:
    table = expression_table()
    found = heat(table)
    assert found.columns == tuple(f"Sample {j}" for j in range(1, 7))
    assert found.rows == tuple(f"Gene {i}" for i in range(1, 9))
    for j in range(6):
        values = table.column(f"s{j + 1}").values.copy()
        if j == 4:
            values[1] = np.nan
        np.testing.assert_array_equal(found.values[:, j], values)


def test_empty_and_excluded_cells_are_told_apart() -> None:
    found = heat(expression_table())
    assert found.state[3, 2] == Cell.EMPTY and found.state[1, 4] == Cell.EXCLUDED
    assert np.count_nonzero(found.state) == 3
    assert describe_heat_cell(found, 3, 2) == "Sample 3 · Gene 4\nNo value"
    assert describe_heat_cell(found, 1, 4) == "Sample 5 · Gene 2\nExcluded"


def test_replicates_give_their_mean_or_a_column_each() -> None:
    table = replicate_heat_table()
    means = heat(table)
    assert means.columns == ("Control", "Drug") and means.rows == ("0.5", "1", "10")
    np.testing.assert_array_equal(means.values, [[2, 5], [3, 8], [5, 8]])
    assert describe_heat_cell(means, 1, 0) == "Control · 1\nMean: 3.000\nn: 2"
    each = heat(table, every_replicate=True)
    assert each.columns == tuple(f"{g} {i}" for g in ("Control", "Drug") for i in (1, 2, 3))
    assert each.state[1, 1] == Cell.EMPTY and each.n is None


def test_rows_are_named_by_text_then_x_then_number() -> None:
    table = expression_table()
    spec = default_spec(table, ChartFamily.HEAT_MAP)
    named = row_name_column(table, spec)
    assert named is not None and named.id == "gene"
    assert row_name_column(table, look(spec, row_names=ROW_NUMBERS)) is None
    # One that is gone is replaced as Auto would.
    gone = row_name_column(table, look(spec, row_names="gone"))
    assert gone is not None and gone.id == "gene"
    assert heat(table, row_names=ROW_NUMBERS).rows == tuple(str(i) for i in range(1, 9))
    plain = Table("T", [Column.new("A", ColumnRole.Y, [1.0, 2.0])])
    assert heat(plain).rows == ("1", "2")


def test_empty_rows_at_the_end_are_left_out() -> None:
    nan = math.nan
    table = Table("T", [Column.new("A", ColumnRole.Y, [1.0, nan, 3.0, nan, nan])])
    found = heat(table)
    assert found.rows == ("1", "2", "3") and found.state[1, 0] == Cell.EMPTY


def test_an_empty_table_draws_nothing() -> None:
    table = Table("T", [Column.new("A", ColumnRole.Y, [math.nan, math.nan])])
    spec, data = drawn(table, default_spec(table, ChartFamily.HEAT_MAP))
    assert not bar_marks(spec, data, axes_layout(spec, data)).cells


def test_hidden_and_missing_series() -> None:
    table = expression_table()
    spec = default_spec(table, ChartFamily.HEAT_MAP)
    first, *rest = spec.series
    hidden = replace(spec, series=(replace(first, visible=False), *rest))
    found = drawn(table, hidden)[1].heat
    assert found is not None and found.columns[0] == "Sample 2"
    gone = replace(spec, series=(replace(first, source="gone"), *rest))
    assert drawn(table, gone)[1].notes == ("1 series is no longer in the table.",)


# --- z-scores (against R: tests/validation/fixtures/heat_map) --------------------------------


def test_z_scores_keep_the_values_for_the_tooltip() -> None:
    found = heat(expression_table(), scaling=Scaling.ROW)
    np.testing.assert_allclose(np.nanmean(found.values, axis=1), 0, atol=1e-12)
    np.testing.assert_allclose(np.nanstd(found.values, axis=1, ddof=1), 1)
    assert found.state[3, 2] == Cell.EMPTY and found.state[1, 4] == Cell.EXCLUDED
    tip = describe_heat_cell(found, 0, 1)
    assert "z-score" in tip and f"{found.cells[0, 1]:g}" in tip


def test_rows_without_z_scores_are_empty_and_counted() -> None:
    inf = math.inf
    columns = ([4.0, 1.0, 1.0, 0.1], [4.0, inf, math.nan, 0.5], [4.0, 3.0, math.nan, 0.9])
    table = Table("T", [Column.new(f"C{i}", ColumnRole.Y, c) for i, c in enumerate(columns)])
    spec = look(default_spec(table, ChartFamily.HEAT_MAP), scaling=Scaling.ROW)
    data = drawn(table, spec)[1]
    assert data.heat is not None
    n, e = Cell.NO_SCORE, Cell.EMPTY
    assert data.heat.state.tolist() == [[n, n, n], [n, n, n], [n, e, e], [0, 0, 0]]
    assert any(note.startswith("3 rows have no z-scores") for note in data.notes)
    np.testing.assert_allclose(data.heat.values[3], [-1, 0, 1], atol=1e-12)
    assert "z-score" in describe_heat_cell(data.heat, 0, 0)


def test_replicates_that_cancel_out_give_no_z_scores() -> None:
    """Means that are 0 but for rounding are equal, however small their rounding is."""
    groups = [ReplicateGroup(n, id=n) for n in "ab"]
    cells = {"a": (1.1, -0.4, -0.7), "b": (0.5, -0.2, -0.3)}
    columns = [
        Column.new(f"{g}{i}", ColumnRole.Y, [v, v + 1000 * (g == "a")], group_id=g)
        for g, values in cells.items()
        for i, v in enumerate(values)
    ]
    found = heat(Table("T", columns, groups), scaling=Scaling.ROW)
    assert found.cells[0, 0] != found.cells[0, 1]
    assert np.all(found.state[0] == Cell.NO_SCORE) and np.all(found.state[1] == Cell.VALUE)


# --- correlation matrices ------------------------------------------------------------------


@pytest.mark.parametrize(("method", "symbol"), [("pearson", "r"), ("spearman", "rs")])
def test_the_matrix_is_that_of_the_analysis(method: str, symbol: str) -> None:
    table = expression_table()
    analysis = correlation_of(table, method)
    results = results_of(table, analysis)
    spec, data = drawn(table, correlation_spec(table, analysis), results)
    found = data.heat
    assert found is not None and found.symbol == symbol
    assert found.rows == found.columns == tuple(f"Sample {j}" for j in range(1, 7))
    np.testing.assert_array_equal(found.values, found.values.T)
    np.testing.assert_array_equal(np.diag(found.values), np.ones(6))
    # The same numbers as the results table of the analysis.
    shown = results[analysis.id].tables[0]
    for i, row in enumerate(shown.rows):
        for j in range(6):
            value = row[j + 1]
            if isinstance(value, float):
                assert found.values[i, j] == value
    assert color_range(spec, found) == (-1.0, 1.0)
    tip = describe_heat_cell(found, 0, 1).splitlines()
    assert tip[0] == "Sample 1 and Sample 2" and tip[1].startswith(f"{symbol}: ")


def test_a_matrix_can_leave_out_variables_and_change_their_order() -> None:
    table = expression_table()
    analysis = correlation_of(table)
    spec = correlation_spec(table, analysis)
    whole = drawn(table, spec, results_of(table, analysis))[1].heat
    some = replace(spec, series=(spec.series[4], spec.series[0], spec.series[2]))
    found = drawn(table, some, results_of(table, analysis))[1].heat
    assert found is not None and whole is not None
    at = [4, 0, 2]
    np.testing.assert_array_equal(found.values, whole.values[np.ix_(at, at)])


def test_a_constant_variable_has_no_correlation() -> None:
    table = expression_table()
    columns = [c for c in table.columns if c.id != "s2"]
    columns.insert(2, Column.new("Same", ColumnRole.Y, [4.0] * 8, id="s2"))
    table = Table("T", columns, id="t")
    analysis = correlation_of(table)
    found = drawn(table, correlation_spec(table, analysis), results_of(table, analysis))[1].heat
    assert found is not None
    assert found.state[0, 1] == found.state[1, 0] == Cell.NO_RESULT
    assert "not computed" in describe_heat_cell(found, 0, 1)


def test_a_matrix_without_results_says_so() -> None:
    table = expression_table()
    data = drawn(table, correlation_spec(table, correlation_of(table)))[1]
    assert data.heat is None and "has no results" in data.notes[0]


# --- colours -----------------------------------------------------------------------------


def test_the_automatic_range() -> None:
    spec, data = of_table()
    assert data.heat is not None
    low, high = float(np.nanmin(data.heat.values)), float(np.nanmax(data.heat.values))
    assert color_range(spec, data.heat) == (low, high)
    # A diverging scale reaches equally far to both sides of its middle.
    around = look(spec, color_scale="blue_red", middle=5.0)
    low, high = color_range(around, data.heat)
    assert 5.0 - low == pytest.approx(high - 5.0)
    typed = replace(around, y2_axis=AxisSpec(maximum=8.0))
    assert color_range(typed, data.heat) == (2.0, 8.0)


def test_one_value_has_a_range() -> None:
    table = Table("T", [Column.new("A", ColumnRole.Y, [4.0, 4.0])])
    spec, data = drawn(table, default_spec(table, ChartFamily.HEAT_MAP))
    low, high = color_range(spec, data.heat)
    assert low < 4.0 < high


def test_the_first_row_is_at_the_top_and_has_its_colors() -> None:
    spec, data = of_table()
    layout = axes_layout(spec, data, (0.0, 0.0))
    assert layout.y.reversed and layout.y.major[0].label == "Gene 1"
    cells, bar = bar_marks(spec, data, layout).cells
    assert data.heat is not None
    i, j = np.unravel_index(np.nanargmax(data.heat.values), data.heat.values.shape)
    np.testing.assert_array_equal(cells.colors[i, j], scale_table("viridis")[-1])
    # The highest value is at the top of the colour bar.
    assert np.abs(bar.colors[0, 0].astype(int) - scale_table("viridis")[-1]).max() <= 2
    assert layout.color_bar is not None and layout.color_bar[0] > cells.x1


def test_values_beyond_a_typed_range_point_the_bar() -> None:
    spec, data = GRAPHS["typed-range"]()
    layout = axes_layout(spec, data, (0.0, 0.0))
    assert len(bar_marks(spec, data, layout).shapes) == 4  # two corners at either end
    inside = replace(spec, y2_axis=AxisSpec(minimum=-50.0, maximum=7.0))
    assert len(bar_marks(inside, data, axes_layout(inside, data)).shapes) == 2


def test_names_are_thinned_evenly() -> None:
    spec, data = GRAPHS["small-cells"]()
    layout = axes_layout(spec, data, (0.0, 0.0))
    at = [t.value for t in layout.y.major]
    steps = set(np.diff(at).tolist())
    assert at[0] == 0 and len(steps) == 1 and steps.pop() in (5.0, 10.0, 20.0)


# --- values in the cells ---------------------------------------------------------------------


def test_values_have_the_same_decimals() -> None:
    spec, data = of_table(show_values=True)
    assert data.heat is not None
    texts = cell_texts(spec, data.heat)[2]
    assert len(texts) == 45 and {len(t.split(".")[1]) for t in texts} <= {1, 2}
    assert len({len(t.split(".")[1]) for t in texts}) == 1
    formatted = replace(
        spec, y2_axis=replace(spec.y2_axis, number_format=NumberFormat.DECIMALS, decimals=0)
    )
    assert all(t.lstrip("-").isdigit() for t in cell_texts(formatted, data.heat)[2])


def test_values_that_do_not_fit_are_not_drawn_and_a_note_says_so() -> None:
    spec, data = of_table(show_values=True)
    assert heat_map_notes(spec, data) == []
    layout = axes_layout(spec, data, (0.0, 0.0))
    assert bar_marks(spec, data, layout).cell_text is not None
    small, many = GRAPHS["small-cells"]()
    small = look(small, show_values=True)
    assert heat_map_notes(small, many) == [VALUES_DO_NOT_FIT]
    assert bar_marks(small, many, axes_layout(small, many)).cell_text is None


# --- the graph -----------------------------------------------------------------------------


def test_new_graphs() -> None:
    table = expression_table()
    spec = default_spec(table, ChartFamily.HEAT_MAP)
    assert spec.variant is ChartVariant.HEAT_MAP and spec.y2_axis.title == "log2"
    assert spec.show_legend and spec.frame is Frame.BOX and not spec.heat_map.diverging
    matrix = correlation_spec(table, correlation_of(table))
    assert matrix.heat_map.diverging and matrix.y2_axis.title == CORRELATION_TITLE


def test_scaling_changes_the_colors_and_title_of_a_new_graph_only() -> None:
    table = expression_table()
    spec = default_spec(table, ChartFamily.HEAT_MAP)
    typed = replace(spec, y2_axis=replace(spec.y2_axis, minimum=1.0))
    scaled = with_scaling(typed, Scaling.ROW, table)
    assert scaled.y2_axis.title == Z_SCORE_TITLE and scaled.y2_axis.minimum is None
    assert scaled.heat_map.color_scale == "blue_red"
    assert with_scaling(scaled, Scaling.COLUMN, table).y2_axis == scaled.y2_axis
    assert with_scaling(scaled, Scaling.NONE, table) == spec
    own = look(replace(spec, y2_axis=replace(spec.y2_axis, title="Mine")), color_scale="magma")
    kept = with_scaling(own, Scaling.ROW, table)
    assert kept.y2_axis.title == "Mine" and kept.heat_map.color_scale == "magma"


@pytest.mark.parametrize("graph", GRAPHS)
def test_json_round_trip(graph: str) -> None:
    spec = GRAPHS[graph]()[0]
    assert spec_from_json(spec_to_json(spec)) == spec


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"color_scale": "rainbow"}, "unknown colour scale"),
        ({"middle": math.inf}, "middle of a colour scale"),
    ],
)
def test_bad_options_are_refused(change: dict[str, object], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        spec = of_table(**change)[0]
        raise ValueError(spec_problem(spec))


def test_a_color_bar_is_linear() -> None:
    spec = of_table()[0]
    with pytest.raises(ValueError, match="linear"):
        bad = replace(spec, y2_axis=AxisSpec(scale=Scale.LOG))
        raise ValueError(spec_problem(bad))


# --- the Plot window's graphs ------------------------------------------------------------------


def test_the_plotter_makes_both() -> None:
    table = expression_table()
    analysis = correlation_of(table)
    plotter = Plotter(table)
    assert plotter.problem(PlotType.CORRELATION_MATRIX) is not None
    plotter = Plotter(table, [analysis])
    choice = Choice(PlotType.HEAT_MAP, ("s1", "s3"), row_names=ROW_NUMBERS, show_values=True)
    spec = plotter.spec(choice)
    assert [s.source for s in spec.series] == ["s1", "s3"]
    assert spec.heat_map.row_names == ROW_NUMBERS and spec.heat_map.show_values
    kind = PlotType.CORRELATION_MATRIX
    matrix = plotter.spec(Choice(kind, plotter.start(kind), scaling=Scaling.ROW))
    assert matrix.analysis_id == analysis.id and matrix.heat_map.scaling is Scaling.NONE
    for graph, reason in ((spec, HEAT_MAP_ONLY), (matrix, MATRIX_ONLY)):
        again = Plotter(table, [analysis], current=graph)
        assert again.problem(PlotType.BAR) == reason
        own = again.opening_type()
        assert own is not None and again.problem(own) is None
        assert again.spec(Choice(own, again.start(own))) == graph


def test_a_matrix_of_x_has_x_as_a_variable() -> None:
    table = replicate_table()
    analysis = correlation_of(table)
    plotter = Plotter(table, [analysis])
    kind = PlotType.CORRELATION_MATRIX
    assert list(plotter.names(kind).values()) == ["Dose", "Control", "Drug"]
    spec = plotter.spec(Choice(kind, plotter.start(kind)))
    changed = Plotter(table, [analysis], current=spec)
    fewer = changed.spec(Choice(kind, changed.start(kind)[1:]))
    assert len(fewer.series) == 2
    more = Plotter(table, [analysis], current=fewer)
    assert len(more.spec(Choice(kind, tuple(more.names(kind)))).series) == 3


# --- Match style ---------------------------------------------------------------------------


def styled(spec: ChartSpec, source: ChartSpec) -> tuple[ChartSpec, tuple[str, ...]]:
    found = apply_style(spec, extract_style(source, {}), ALL_PARTS, {})
    assert spec_problem(found.spec) is None
    return found.spec, found.skipped


def test_match_style_copies_the_color_scale_and_the_look_of_the_bar() -> None:
    table = expression_table()
    source = GRAPHS["titles"]()[0]
    axis = replace(source.y2_axis, major_step=2.0, minimum=0.0)
    source = replace(source, y2_axis=axis, show_legend=False)
    target = correlation_spec(table, correlation_of(table))
    new, skipped = styled(target, source)
    assert new.heat_map.color_scale == "magma" and new.heat_map.reverse_colors
    assert new.y2_axis.major_step == 2.0 and new.y2_axis.number_format is NumberFormat.DECIMALS
    assert new.y2_axis.title == target.y2_axis.title and new.y2_axis.minimum is None
    assert not new.show_legend and skipped == ()
    assert number_axes(new) == {COLOR} and axis_ranges(source) == {COLOR: (0.0, None)}


def test_match_style_between_a_heat_map_and_another_graph() -> None:
    heat_map = GRAPHS["titles"]()[0]
    bar = default_spec(replicate_table(), ChartFamily.BAR)
    new, skipped = styled(bar, heat_map)
    assert new.series == bar.series and new.frame is bar.frame and SKIP_COLOR_SCALE in skipped
    assert new.show_legend == bar.show_legend
    new, skipped = styled(heat_map, replace(bar, font="inter"))
    assert new.heat_map == heat_map.heat_map and new.y2_axis == heat_map.y2_axis
    assert new.show_legend and new.frame is Frame.BOX and new.font == "inter"
    assert skipped == (SKIP_SERIES,)


def test_a_saved_style_keeps_the_color_scale() -> None:
    style = extract_style(GRAPHS["titles"]()[0], {})
    assert style_from_json(style_to_json(style)) == style
    data = style_to_json(style)
    data["color_scale"] = "rainbow"
    with pytest.raises(ValueError, match="unknown colour scale"):
        style_from_json(data)
