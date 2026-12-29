"""Stacked bars, before-after graphs and the options for what values show (step 11.2c).
Their numbers are compared with R in tests/validation; here is what is drawn from them."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.analysis.compare.ttest import TTestKind, t_test
from curvis.analysis.compare.wilcoxon import wilcoxon_signed_rank
from curvis.charts.axes import axes_layout
from curvis.charts.builder import (
    STACKED_PERCENT_TITLE,
    default_spec,
    with_grouping,
    with_value_options,
    with_variant,
)
from curvis.charts.plot_types import Choice, Plotter, PlotType, error_choices
from curvis.charts.spec import (
    Annotation,
    AnnotationKind,
    ChartFamily,
    ChartVariant,
    ErrorBars,
    Grouping,
    LineStyle,
    spec_from_json,
    spec_to_json,
)
from curvis.charts.style import ALL_PARTS, apply_style, extract_style
from curvis.data import Column, ColumnRole, Table
from tests.unit.charts_tables import (
    replicate_table,
    spread_table,
    survival_table,
    two_way_table,
)
from tests.unit.graph_type_cases import (
    GRAPHS,
    bars,
    data_of,
    drawn,
    negative_table,
    pairs_table,
)

V = ChartVariant


@pytest.mark.parametrize("name", GRAPHS)
def test_a_graph_survives_json_and_its_own_style(name: str) -> None:
    _table, spec = GRAPHS[name]()
    assert spec_from_json(spec_to_json(spec)) == spec
    names = {s.source: s.source for s in spec.series}
    assert apply_style(spec, extract_style(spec, names), ALL_PARTS, names).spec == spec


# --- stacked bars ----------------------------------------------------------------------------


def test_parts_stack_up_and_negative_ones_down() -> None:
    table, spec = bars(negative_table(), V.STACKED_BAR, Grouping.BY_CATEGORY)
    parts = {c.source: c for c in data_of(table, spec).categories}
    control, low, high = (parts[f"{n}_Male"] for n in ("Control", "Low", "High"))
    assert control.part and low.part and high.part
    assert control.part.start == 0 and control.part.end == control.mean
    assert low.part.start == 0 and low.part.end == low.mean < 0
    assert high.part.start == control.mean
    assert high.part.end == pytest.approx(control.mean + high.mean)
    # Error bars point away from 0, by the part's own error.
    assert high.part.error_end == pytest.approx(high.part.end + high.error)
    assert low.part.error_end == pytest.approx(low.part.end - low.error)


def test_a_bar_with_a_negative_mean_has_no_shares_and_is_named() -> None:
    table, spec = bars(negative_table(), V.STACKED_BAR, Grouping.BY_CATEGORY, stacked_percent=True)
    data = data_of(table, spec)
    assert {c.category for c in data.categories if c.part is None} == {"Male"}
    assert any("Male" in n and "negative mean" in n for n in data.notes)
    female = [c.part for c in data.categories if c.part is not None]
    assert sum(p.share for p in female) == pytest.approx(100)
    assert all(math.isnan(p.error_end) for p in female)
    assert spec.y_axis.title == STACKED_PERCENT_TITLE


@pytest.mark.parametrize("percent", [False, True])
def test_individual_values_scatter_around_the_end_of_their_part(percent: bool) -> None:
    table, spec = bars(two_way_table(), V.STACKED_BAR, stacked_percent=percent, show_points=True)
    data = data_of(table, spec)
    top = axes_layout(spec, data).y.high
    for c in data.categories:
        assert c.part is not None and len(c.values) == c.n == 6
        assert float(np.mean(c.values)) == pytest.approx(c.part.end)
        assert float(np.max(c.values)) < top


def test_error_bars_of_a_stacked_bar() -> None:
    table = two_way_table()
    bar = default_spec(table, ChartFamily.BAR)
    ranged = replace(bar, series=tuple(replace(s, error_bars=ErrorBars.RANGE) for s in bar.series))
    stacked = with_variant(ranged, V.STACKED_BAR, table)
    assert {s.error_bars for s in stacked.series} == {ErrorBars.SD}
    assert set(error_choices(stacked, table) or ()) == {
        ErrorBars.NONE,
        ErrorBars.SD,
        ErrorBars.SEM,
        ErrorBars.CI95,
    }
    assert not error_choices(replace(stacked, stacked_percent=True), table)


def test_every_bar_graph_offers_its_individual_values() -> None:
    from curvis.charts.spec import POINTS_VARIANTS

    assert {V.BAR, V.HORIZONTAL_BAR, V.STACKED_BAR} <= set(POINTS_VARIANTS)


# --- before-after ----------------------------------------------------------------------------


def test_a_gap_breaks_the_line_and_the_mean_uses_complete_rows() -> None:
    table, spec = bars(pairs_table(), V.BEFORE_AFTER, show_mean=True)
    data = data_of(table, spec)
    before, after, later = data.categories
    assert (before.joined_to, after.joined_to, later.joined_to) == (
        None,
        before.source,
        after.source,
    )
    np.testing.assert_array_equal(before.row_values, table.columns[0].values)
    assert before.n == after.n == later.n == 3
    assert before.mean == pytest.approx(np.mean([4.0, 5.5, 6.1]))
    # Row 5 has Before and Later but not After between them: two symbols without a line.
    # Row 6 has Before and After, which are joined.
    assert any("2 values" in n for n in data.notes)


values = st.one_of(
    st.just(math.nan), st.floats(-50, 50, allow_nan=False).map(lambda v: round(v, 2))
)


@given(st.lists(st.tuples(values, values), min_size=3, max_size=20))
def test_the_joined_pairs_are_those_of_the_paired_tests(rows: list[tuple[float, float]]) -> None:
    a, b = (np.array(v) for v in zip(*rows, strict=True))
    table = Table("T", [Column.new("A", ColumnRole.Y, a), Column.new("B", ColumnRole.Y, b)])
    if any(np.count_nonzero(~np.isnan(v)) == 0 for v in (a, b)):
        return
    _t, spec = bars(table, V.BEFORE_AFTER)
    first, second = data_of(table, spec).categories
    joined = ~np.isnan(first.row_values) & ~np.isnan(second.row_values)
    assert first.n == second.n == np.count_nonzero(joined)
    if np.count_nonzero(joined) < 2 or np.ptp((a - b)[joined]) == 0:
        return
    assert t_test(a, b, TTestKind.PAIRED).n_pairs == first.n
    assert wilcoxon_signed_rank(a, b).n_pairs == first.n


def test_series_that_cannot_be_matched_say_so() -> None:
    table = replicate_table()
    extra = Column.new("Single", ColumnRole.Y, np.arange(6.0))
    table = Table("T", [*table.columns, extra], table.replicate_groups)
    plotter = Plotter(table)
    kind = PlotType.BEFORE_AFTER
    with pytest.raises(ValueError, match="same number of columns"):
        plotter.spec(Choice(kind, tuple(plotter.names(kind))))


# --- options ---------------------------------------------------------------------------------


def test_histogram_percent_and_cumulative() -> None:
    table, spec = bars(spread_table(), V.HISTOGRAM)
    counts = data_of(table, spec).histogram
    spec = with_value_options(spec, table, cumulative=True, histogram_percent=True)
    shares = data_of(table, spec).histogram
    assert counts is not None and shares is not None
    for (_s, n), h in zip(counts.counts, shares.heights, strict=True):
        np.testing.assert_allclose(h, 100 * np.cumsum(n) / np.sum(n))
        assert h[-1] == pytest.approx(100)
    assert spec.y_axis.title == "Cumulative percent of values"


def test_a_typed_title_stays() -> None:
    table, spec = bars(spread_table(), V.HISTOGRAM)
    typed = replace(spec, y_axis=replace(spec.y_axis, title="Cells"))
    assert with_value_options(typed, table, histogram_percent=True).y_axis.title == "Cells"


def test_what_is_typed_on_a_survival_axis_is_converted_and_back() -> None:
    table = survival_table()
    spec = default_spec(table, ChartFamily.SURVIVAL)
    spec = replace(
        spec,
        y_axis=replace(spec.y_axis, minimum=0.07, maximum=1.0, major_step=0.2),
        annotations=(Annotation(AnnotationKind.TEXT, 5.0, 0.5, text="Half"),),
    )
    percent = with_value_options(spec, table, survival_percent=True)
    axis = percent.y_axis
    assert (axis.minimum, axis.maximum, axis.major_step) == (7.0, 100.0, 20.0)
    assert axis.title == "Percent survival" and percent.annotations[0].y == 50.0
    assert with_value_options(percent, table, survival_percent=False) == spec


def test_every_replicate_is_a_symbol_and_the_line_goes_through_the_means() -> None:
    table = replicate_table()
    line = with_variant(default_spec(table, ChartFamily.XY), V.LINE, table)
    mean = data_of(table, line).xy[0]
    shown = data_of(table, with_value_options(line, table, replicate_points=True)).xy[0]
    np.testing.assert_array_equal(shown.y, mean.y)
    assert shown.dots_y is not None and len(shown.dots_y) == 18
    assert np.all(np.isnan(shown.err_high))


@pytest.mark.parametrize("name", GRAPHS)
def test_everything_drawn_is_inside_the_axis(name: str) -> None:
    spec, data = drawn(name)
    axis = axes_layout(spec, data).y
    low, high = axis.low, axis.high
    for c in data.categories:
        assert not len(c.values) or (low <= np.min(c.values) and np.max(c.values) <= high)
    for s in data.xy:
        if s.dots_y is not None and len(s.dots_y) and "right" not in name:
            assert low <= np.min(s.dots_y) and np.max(s.dots_y) <= high


def test_old_defaults_stay() -> None:
    """OK alone in the Plot window makes the graphs it made before."""
    for table in (replicate_table(), two_way_table(), spread_table(), survival_table()):
        plotter = Plotter(table)
        for kind in PlotType:
            if plotter.problem(kind) is not None:
                continue
            spec = plotter.spec(Choice(kind, plotter.start(kind), plotter.start_analysis(kind)))
            assert not any(
                (
                    spec.histogram_percent,
                    spec.cumulative,
                    spec.stacked_percent,
                    spec.show_mean,
                    spec.replicate_points,
                    spec.survival_percent,
                )
            )


def test_lines_of_before_after_do_not_leak_into_other_types() -> None:
    table, spec = bars(pairs_table(), V.BEFORE_AFTER)
    assert all(s.line_style is LineStyle.SOLID for s in spec.series)
    bar = with_variant(spec, V.BAR, table)
    assert bar.series == default_spec(table, ChartFamily.BAR).series


def test_a_column_scatter_can_be_clustered() -> None:
    table = two_way_table()
    spec = with_variant(default_spec(table, ChartFamily.BAR), V.COLUMN_SCATTER, table)
    grouped = with_grouping(spec, Grouping.BY_CATEGORY, table)
    places = [axes_layout(s, data_of(table, s)).positions for s in (spec, grouped)]
    assert places[0] != places[1]
