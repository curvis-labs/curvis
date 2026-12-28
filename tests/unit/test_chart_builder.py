"""The default chart spec of a table (the Plot menu)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.builder import (
    NEEDS_SURVIVAL,
    NEEDS_TWO_WAY,
    NEEDS_X,
    NEEDS_Y,
    default_spec,
    error_column_of,
    family_problem,
    graph_series_names,
    variant_problem,
    with_fit,
)
from curvis.charts.colors import CURVIS
from curvis.charts.spec import (
    AxisSpec,
    ChartFamily,
    ChartVariant,
    ErrorBars,
    FitOverlay,
    LineStyle,
    Scale,
)
from curvis.data import Column, ColumnRole, Table
from tests.unit.charts_tables import (
    column_table,
    error_table,
    hill_fit,
    linear_fit,
    replicate_table,
    spread_table,
    survival_table,
)


def test_replicate_groups_become_one_series_each_with_sd() -> None:
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    assert spec.variant is ChartVariant.SCATTER
    assert [s.source for s in spec.series] == [g.id for g in table.replicate_groups]
    assert all(s.error_bars is ErrorBars.SD for s in spec.series)
    assert [s.color for s in spec.series] == list(CURVIS.series[:2])
    assert len({s.symbol for s in spec.series}) == 2
    assert all(s.line_style is LineStyle.NONE for s in spec.series)
    assert spec.x_axis.title == "Dose (µM)" and spec.title == "Assay"
    assert spec.overlays == ()


def test_sem_can_be_asked_for() -> None:
    spec = default_spec(replicate_table(), ChartFamily.XY, error_bars=ErrorBars.SEM)
    assert {s.error_bars for s in spec.series} == {ErrorBars.SEM}


def test_y_column_uses_the_error_column_to_its_right() -> None:
    table = error_table()
    a, err, b = (table.column_by_name(n) for n in ("A", "A err", "B"))
    assert a and err and b
    spec = default_spec(table, ChartFamily.XY)
    by = {s.source: s for s in spec.series}
    assert by[a.id].error_bars is ErrorBars.ERROR_COLUMN and by[a.id].error_column == err.id
    assert by[b.id].error_bars is ErrorBars.NONE and by[b.id].error_column is None
    assert error_column_of(table, b.id) is None  # a text column, then "Stray", follow B


def test_grouped_column_has_no_error_column() -> None:
    table = replicate_table()
    first_y = table.columns[1]
    assert error_column_of(table, first_y.id) is None


def test_fits_are_overlaid_and_concentrations_get_a_log_axis() -> None:
    table = replicate_table()
    other = replicate_table()
    fits = [hill_fit(table), linear_fit(table), hill_fit(other)]
    spec = default_spec(table, ChartFamily.XY, fits)
    assert spec.overlays == (FitOverlay(fits[0].id), FitOverlay(fits[1].id))
    assert spec.x_axis.scale is Scale.LOG
    log_entered = default_spec(table, ChartFamily.XY, [hill_fit(table, x_is_log=True)])
    assert log_entered.x_axis.scale is Scale.LINEAR


def test_with_fit_switches_an_untouched_axis_to_log() -> None:
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    fit = hill_fit(table)
    assert with_fit(spec, fit).x_axis.scale is Scale.LOG
    assert with_fit(with_fit(spec, fit), fit).overlays == (FitOverlay(fit.id),)
    limited = spec.__class__(**{**spec.__dict__, "x_axis": AxisSpec(minimum=1.0, maximum=5.0)})
    assert with_fit(limited, fit).x_axis.scale is Scale.LINEAR
    assert with_fit(spec, linear_fit(table)).x_axis.scale is Scale.LINEAR


def test_bar_has_one_bar_per_series_with_sd() -> None:
    table = column_table()
    spec = default_spec(table, ChartFamily.BAR)
    assert spec.variant is ChartVariant.BAR
    assert [s.source for s in spec.series] == [c.id for c in table.columns]
    assert {s.error_bars for s in spec.series} == {ErrorBars.SD}
    assert spec.overlays == ()


def test_family_problems() -> None:
    columns = column_table()
    assert family_problem(columns, ChartFamily.XY) == NEEDS_X
    assert family_problem(columns, ChartFamily.BAR) is None
    assert family_problem(columns, ChartFamily.SURVIVAL) == NEEDS_SURVIVAL
    assert family_problem(columns, ChartFamily.INTERACTION) == NEEDS_TWO_WAY
    empty_x = Table(
        "T", [Column.new("X", ColumnRole.X, [float("nan")]), Column.new("A", ColumnRole.Y, [1])]
    )
    assert family_problem(empty_x, ChartFamily.XY) == NEEDS_X
    only_x = Table("T", [Column.new("X", ColumnRole.X, [1.0])])
    assert family_problem(only_x, ChartFamily.XY) == NEEDS_Y
    assert family_problem(only_x, ChartFamily.BAR) == NEEDS_Y
    survival = Table(
        "T", [Column.new("T", ColumnRole.TIME, [1]), Column.new("E", ColumnRole.EVENT, [1])]
    )
    assert family_problem(survival, ChartFamily.SURVIVAL) is None
    unpaired = Table(  # an Event column needs a Time column on its left
        "T", [Column.new("E", ColumnRole.EVENT, [1]), Column.new("T", ColumnRole.TIME, [1])]
    )
    assert family_problem(unpaired, ChartFamily.SURVIVAL) == NEEDS_SURVIVAL
    with pytest.raises(ValueError, match=NEEDS_X):
        default_spec(columns, ChartFamily.XY)


ROLES = st.sampled_from(list(ColumnRole))


def allowed(role: ColumnRole, values: list[float]) -> list[float]:
    """``values`` made valid for ``role``: times 0 or more, events 0 or 1."""
    if role is ColumnRole.TIME:
        return [abs(v) for v in values]
    if role is ColumnRole.EVENT:
        return [v if v != v else float(abs(v) >= 1) for v in values]
    return values


@given(
    st.lists(
        st.tuples(ROLES, st.lists(st.floats(allow_nan=True), min_size=3, max_size=3)), max_size=6
    )
)
def test_every_table_gives_a_spec_or_a_reason(
    columns: list[tuple[ColumnRole, list[float]]],
) -> None:
    table = Table(
        "T",
        [
            Column.new(f"C{i}", role, allowed(role, values) if role.is_numeric else ["x"] * 3)
            for i, (role, values) in enumerate(columns)
        ],
    )
    for family in ChartFamily:
        problem = family_problem(table, family)
        if problem is None:
            spec = default_spec(table, family)
            assert spec.family is family and spec.table_id == table.id
        else:
            assert problem and not problem.endswith(".")


# --- legends and graph types ---------------------------------------------------------------


def test_new_graphs_show_a_legend_on_xy_and_on_bars_with_categories() -> None:
    from dataclasses import replace

    from curvis.data import CategoryGroup

    table = replicate_table()
    assert default_spec(table, ChartFamily.XY).show_legend is True
    assert default_spec(table, ChartFamily.BAR).show_legend is False
    categorised = replace(table, category_groups=[CategoryGroup("Day 1")])
    assert default_spec(categorised, ChartFamily.BAR).show_legend is True


def test_graph_type_within_a_family_keeps_everything_else() -> None:
    from dataclasses import replace

    from curvis.charts.builder import with_variant

    spec = replace(default_spec(replicate_table(), ChartFamily.BAR), title="Kept")
    box = with_variant(spec, ChartVariant.BOX, replicate_table())
    assert box == replace(spec, variant=ChartVariant.BOX)


def test_graph_type_across_families_keeps_series_and_style() -> None:
    from dataclasses import replace

    from curvis.charts.builder import with_variant

    table = error_table()
    xy = default_spec(table, ChartFamily.XY)
    xy = replace(xy, series=tuple(replace(s, size=11.0) for s in xy.series), title="T")
    bar = with_variant(xy, ChartVariant.BOX, table)
    assert bar.family is ChartFamily.BAR and bar.variant is ChartVariant.BOX
    assert [s.source for s in bar.series] == [s.source for s in xy.series]
    assert {s.size for s in bar.series} == {11.0} and bar.title == "T"
    assert {s.error_bars for s in bar.series} <= {ErrorBars.SD, ErrorBars.NONE}
    assert bar.x_axis == AxisSpec()
    back = with_variant(bar, ChartVariant.LINE, table)
    assert back.variant is ChartVariant.LINE
    first = back.series[0]
    assert first.error_bars is ErrorBars.ERROR_COLUMN and first.error_column == table.columns[2].id
    assert back.x_axis.title == "X"


def test_scatter_and_line_differ_only_in_the_format_of_the_series() -> None:
    from dataclasses import replace

    from curvis.charts.builder import with_variant
    from curvis.charts.spec import ChartSpec, LineStyle, Symbol

    table = replicate_table()
    scatter = default_spec(table, ChartFamily.XY)
    assert scatter.shown_variant is ChartVariant.SCATTER
    line = with_variant(scatter, ChartVariant.LINE, table)
    assert {s.line_style for s in line.series} == {LineStyle.SOLID}
    assert with_variant(line, ChartVariant.SCATTER, table) == scatter

    def styled(spec: ChartSpec, **changes: object) -> ChartSpec:
        return replace(spec, series=tuple(replace(s, **changes) for s in spec.series))  # type: ignore[arg-type]

    # the type follows the line style, whichever type was chosen first
    assert styled(line, line_style=LineStyle.NONE).shown_variant is ChartVariant.SCATTER
    dashed = styled(scatter, line_style=LineStyle.DASH)
    assert dashed.shown_variant is ChartVariant.LINE
    assert with_variant(dashed, ChartVariant.LINE, table).series == dashed.series
    # a line without symbols gets them back as a scatter, which would be empty otherwise
    bare = styled(line, symbol=Symbol.NONE)
    assert with_variant(bare, ChartVariant.SCATTER, table) == scatter


def test_graph_type_needs_what_the_family_needs() -> None:
    from curvis.charts.builder import variant_problem, with_variant

    table = column_table()
    bar = default_spec(table, ChartFamily.BAR)
    assert variant_problem(table, ChartVariant.SCATTER) == NEEDS_X
    assert variant_problem(table, ChartVariant.BOX) is None
    for variant in (
        ChartVariant.HORIZONTAL_BAR,
        ChartVariant.VIOLIN,
        ChartVariant.COLUMN_SCATTER,
        ChartVariant.HISTOGRAM,
    ):
        assert variant_problem(table, variant) is None
    assert (
        variant_problem(table, ChartVariant.KAPLAN_MEIER) == "This chart type cannot be drawn yet"
    )
    with pytest.raises(ValueError, match=NEEDS_X):
        with_variant(bar, ChartVariant.SCATTER, table)


def test_a_survival_graph_draws_each_time_event_pair() -> None:
    table = Table(
        "Trial",
        [
            Column.new("Days", ColumnRole.TIME, [1, 2], unit="d"),
            Column.new("Drug", ColumnRole.EVENT, [1, 0]),
            Column.new("Placebo", ColumnRole.EVENT, [1, 1]),
        ],
    )
    spec = default_spec(table, ChartFamily.SURVIVAL)
    assert spec.variant is ChartVariant.KAPLAN_MEIER
    assert [s.source for s in spec.series] == [table.columns[1].id, table.columns[2].id]
    assert spec.x_axis.title == "Days (d)"
    assert spec.y_axis.title == "Survival probability"
    assert spec.show_legend and spec.show_bands
    assert graph_series_names(table, spec) == {
        table.columns[1].id: "Drug",
        table.columns[2].id: "Placebo",
    }
    assert variant_problem(table, ChartVariant.LINE, spec) == "A survival graph keeps its type"


# --- Plot with whole columns selected ------------------------------------------------------


def test_only_the_series_of_selected_columns_are_plotted() -> None:
    table = spread_table()
    control, low, high = (c.id for c in table.columns[:3])
    spec = default_spec(table, ChartFamily.BAR, selected=[low, high])
    assert [s.source for s in spec.series] == [low, high]
    # The colours start from the palette's first, as in a graph of those columns only.
    assert [s.color for s in spec.series] == [CURVIS.series_color(0), CURVIS.series_color(1)]
    assert control not in {s.source for s in spec.series}


def test_one_column_of_a_replicate_group_selects_the_group() -> None:
    table = replicate_table()
    control, drug = table.replicate_groups
    one_drug_column = table.group_columns(drug.id)[1].id
    spec = default_spec(table, ChartFamily.XY, selected=[one_drug_column])
    assert [s.source for s in spec.series] == [drug.id]
    assert spec.y_axis.title == "Drug"  # names its only series, as for one-series tables
    assert control.id not in {s.source for s in spec.series}


def test_without_a_selected_series_every_series_is_plotted() -> None:
    table = replicate_table()
    everything = default_spec(table, ChartFamily.XY)
    assert len(everything.series) == 2
    # Nothing selected, or only the X column: all series, as before.
    assert default_spec(table, ChartFamily.XY, selected=[]).series == everything.series
    x_only = default_spec(table, ChartFamily.XY, selected=[table.columns[0].id])
    assert x_only.series == everything.series


def test_selected_event_column_plots_only_its_survival_curve() -> None:
    table = survival_table()
    days, _drug, placebo = (c.id for c in table.columns)
    spec = default_spec(table, ChartFamily.SURVIVAL, selected=[placebo])
    assert [s.source for s in spec.series] == [placebo]
    # The shared Time column belongs to every pair.
    assert len(default_spec(table, ChartFamily.SURVIVAL, selected=[days]).series) == 2
