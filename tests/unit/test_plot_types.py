"""The graph types of the Plot window, and the graphs it makes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pytest

from curvis.analysis.base import Analysis
from curvis.analysis.compare.two_way_analysis import TwoWayParams
from curvis.charts.builder import (
    NEEDS_CATEGORIES,
    NEEDS_SURVIVAL,
    NEEDS_TWO_WAY,
    NEEDS_X,
    NEEDS_Y,
    SURVIVAL_ONLY,
    default_spec,
    residual_spec,
    with_grouping,
)
from curvis.charts.plot_types import (
    CHANGEABLE,
    NEEDS_FIT,
    NEW_GRAPHS_ONLY,
    SECTIONS,
    XY_TYPES,
    Choice,
    Plotter,
    PlotType,
    error_bars_of,
    error_choices,
    plot_type,
    with_error_bars,
    with_plot_type,
)
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ErrorBars,
    ErrorDisplay,
    GraphDefaults,
    Grouping,
    LineStyle,
    Symbol,
)
from curvis.charts.style import ALL_PARTS, apply_style, extract_style
from curvis.data import Column, ColumnRole, Table
from tests.ui.dialog_samples import grouped_document, survival_document, two_way_document
from tests.unit.charts_tables import column_table, linear_fit, replicate_table, spread_table


def fit(table: Table) -> Analysis:
    return replace(linear_fit(table), id="fit")


def anova(table: Table, id: str = "anova") -> Analysis:
    return Analysis("two_way_anova", table.id, (), TwoWayParams(), id=id)


def grouped() -> Table:
    return grouped_document().table("t")


def categories() -> Table:
    return two_way_document().table("t")


def survival() -> Table:
    return survival_document().table("t")


def error_table() -> Table:
    return Table(
        "Errors",
        [
            Column.new("X", ColumnRole.X, [1.0, 2.0, 3.0], id="x"),
            Column.new("A", ColumnRole.Y, [1.0, 2.0, 3.0], id="a"),
            Column.new("A error", ColumnRole.ERROR, [0.1, 0.2, 0.3], id="ae"),
            Column.new("B", ColumnRole.Y, [2.0, 3.0, 4.0], id="b"),
        ],
        id="t",
    )


def ok(plotter: Plotter) -> ChartSpec:
    """The graph of OK without any other choice."""
    kind = plotter.opening_type()
    assert kind is not None
    return plotter.spec(Choice(kind, plotter.start(kind), plotter.start_analysis(kind)))


def same(a: ChartSpec, b: ChartSpec) -> bool:
    return replace(a, id="") == replace(b, id="")


# --- what OK alone makes ---------------------------------------------------------------------

TABLES: dict[str, tuple[Callable[[], Table], ChartFamily]] = {
    "replicates": (replicate_table, ChartFamily.XY),
    "calculated": (grouped, ChartFamily.XY),
    "error column": (error_table, ChartFamily.XY),
    "columns": (column_table, ChartFamily.BAR),
    "spread": (spread_table, ChartFamily.BAR),
    "categories": (categories, ChartFamily.BAR),
    "survival": (survival, ChartFamily.SURVIVAL),
}


@pytest.mark.parametrize("name", TABLES)
def test_ok_alone_makes_the_graph_that_plot_made_before(name: str) -> None:
    make, family = TABLES[name]
    table = make()
    for defaults in (GraphDefaults(), GraphDefaults(aspect_ratio="square", text_size=8)):
        assert same(
            ok(Plotter(table, defaults=defaults)),
            default_spec(table, family, (), defaults=defaults),
        )


@pytest.mark.parametrize("name", TABLES)
def test_ok_alone_with_selected_columns(name: str) -> None:
    make, family = TABLES[name]
    table = make()
    selected = [table.columns[-1].id]
    made = ok(Plotter(table, selected=selected))
    assert same(made, default_spec(table, family, (), selected=selected))


def test_the_default_style_is_applied_and_names_the_type() -> None:
    table = replicate_table()
    lines = with_plot_type(default_spec(table, ChartFamily.XY), PlotType.POINTS_LINE, table)
    style = extract_style(lines, {s.source: s.source for s in lines.series})
    plotter = Plotter(table, defaults=GraphDefaults(style=style))
    before = apply_style(default_spec(table, ChartFamily.XY), style, ALL_PARTS, {}).spec
    assert plotter.opening_type() is plot_type(before)
    assert [s.line_style for s in ok(plotter).series] == [s.line_style for s in before.series]


def test_fits_of_the_table_are_laid_over_it() -> None:
    table = replicate_table()
    made = ok(Plotter(table, [fit(table)]))
    assert same(made, default_spec(table, ChartFamily.XY, [fit(table)]))
    assert [o.analysis_id for o in made.overlays] == ["fit"]


def test_interaction_and_residual_plots_are_the_ones_made_elsewhere() -> None:
    table = categories()
    plotter = Plotter(table, [anova(table, "old"), anova(table)])
    choice = Choice(PlotType.INTERACTION, plotter.start(PlotType.INTERACTION))
    made = plotter.spec(choice)
    assert same(made, default_spec(table, ChartFamily.INTERACTION, [anova(table)]))
    assert plotter.spec(replace(choice, analysis_id="old")).analysis_id == "old"

    xy = replicate_table()
    plotter = Plotter(xy, [fit(xy)])
    kind = PlotType.RESIDUALS
    assert same(plotter.spec(Choice(kind, plotter.start(kind))), residual_spec(xy, fit(xy)))


def test_a_table_without_anything_to_plot() -> None:
    table = Table("Empty", [Column.new("X", ColumnRole.X, [1.0], id="x")])
    assert Plotter(table).opening_type() is None


# --- types -----------------------------------------------------------------------------------


def test_every_type_is_shown_once() -> None:
    shown = [kind for _name, kinds in SECTIONS for kind in kinds]
    assert sorted(shown) == sorted(PlotType)
    assert all(kind.label and kind.about.endswith(".") for kind in PlotType)


def test_a_type_that_cannot_be_drawn_has_a_reason() -> None:
    columns, times = Plotter(column_table()), Plotter(survival())
    assert columns.problem(PlotType.LINE_ONLY) == NEEDS_X
    assert columns.problem(PlotType.KAPLAN_MEIER) == NEEDS_SURVIVAL
    assert columns.problem(PlotType.INTERACTION) == NEEDS_TWO_WAY
    assert columns.problem(PlotType.RESIDUALS) == NEEDS_FIT
    assert columns.problem(PlotType.VIOLIN) is None
    assert times.problem(PlotType.HISTOGRAM) == NEEDS_Y


@pytest.mark.parametrize("name", TABLES)
def test_every_available_type_makes_a_graph_of_that_type(name: str) -> None:
    table = TABLES[name][0]()
    plotter = Plotter(table)
    for kind in PlotType:
        if plotter.problem(kind) is None:
            assert plot_type(plotter.spec(Choice(kind, plotter.start(kind)))) is kind


@pytest.mark.parametrize("name", ["replicates", "error column"])
def test_the_xy_types_are_formats_of_one_graph(name: str) -> None:
    """Going from one to another and back in the Format dialog gives the graphs that the Plot
    window makes."""
    table = TABLES[name][0]()
    plotter = Plotter(table)
    made = {k: plotter.spec(Choice(k, plotter.start(k))) for k in XY_TYPES}
    line_only = made[PlotType.LINE_ONLY]
    assert all(s.symbol is Symbol.NONE for s in line_only.series)
    assert all(s.error_style.show_as is ErrorDisplay.BAND for s in line_only.series)
    for first in XY_TYPES:
        for second in XY_TYPES:
            there = with_plot_type(made[first], second, table)
            assert same(there, made[second]), (first, second)
            assert same(with_plot_type(there, first, table), made[first]), (first, second)


def test_leaving_line_only_gives_the_symbols_back() -> None:
    table = replicate_table()
    before = default_spec(table, ChartFamily.XY)
    before = replace(before, series=tuple(replace(s, symbol=Symbol.DIAMOND) for s in before.series))
    line = with_plot_type(before, PlotType.LINE_ONLY, table)
    assert with_plot_type(line, PlotType.SCATTER, table, before) == before
    # As bars with individual values it needs symbols too.
    bars = with_plot_type(line, PlotType.COLUMN_SCATTER, table)
    assert all(s.symbol is not Symbol.NONE for s in bars.series)


# --- series and options ----------------------------------------------------------------------


def test_picked_series_are_drawn_even_without_values() -> None:
    table = Table(
        "T",
        [
            Column.new("X", ColumnRole.X, [1.0, 2.0], id="x"),
            Column.new("A", ColumnRole.Y, [1.0, 2.0], id="a"),
            Column.new("B", ColumnRole.Y, [np.nan, np.nan], id="b"),
        ],
    )
    assert list(Plotter(table).names(PlotType.SCATTER)) == ["a"]
    assert list(Plotter(table, calculated={"b"}).names(PlotType.SCATTER)) == ["a", "b"]
    plotter = Plotter(table, selected=["b"])
    assert plotter.start(PlotType.SCATTER) == ("b",)
    assert list(plotter.names(PlotType.SCATTER)) == ["a", "b"]
    both = plotter.spec(Choice(PlotType.SCATTER, ("a", "b")))
    assert [s.source for s in both.series] == ["a", "b"]
    with pytest.raises(ValueError, match="Pick a series"):
        plotter.spec(Choice(PlotType.SCATTER, ()))


def test_series_of_two_categories_are_told_apart() -> None:
    names = list(Plotter(categories()).names(PlotType.BAR).values())
    assert len(set(names)) == len(names) == 4
    assert "Control (Male)" in names


def test_error_bars_of_an_xy_graph_with_an_error_column() -> None:
    table = error_table()
    spec = default_spec(table, ChartFamily.XY)
    assert error_choices(spec, table) == (ErrorBars.NONE, ErrorBars.ERROR_COLUMN)
    assert error_bars_of(spec, table) is ErrorBars.ERROR_COLUMN
    off = with_error_bars(spec, ErrorBars.NONE, table)
    assert [s.error_bars for s in off.series] == [ErrorBars.NONE, ErrorBars.NONE]
    assert with_error_bars(off, ErrorBars.ERROR_COLUMN, table) == spec
    alone = replace(spec, series=spec.series[1:])
    assert error_choices(alone, table) == ()
    assert error_choices(Plotter(table).spec(Choice(PlotType.BOX, ("a",))), table) is None


def test_options_apply_to_the_types_that_have_them() -> None:
    table = categories()
    plotter = Plotter(table)
    choice = Choice(
        PlotType.BAR,
        plotter.start(PlotType.BAR),
        error_bars=ErrorBars.SEM,
        show_points=True,
        grouping=Grouping.BY_CATEGORY,
    )
    bar = plotter.spec(choice)
    assert bar.show_points and bar.grouping is Grouping.BY_CATEGORY
    assert {s.error_bars for s in bar.series} == {ErrorBars.SEM}
    plain = default_spec(table, ChartFamily.BAR)
    assert [s.color for s in bar.series] == [
        s.color for s in with_grouping(plain, Grouping.BY_CATEGORY, table).series
    ]
    histogram = plotter.spec(replace(choice, kind=PlotType.HISTOGRAM))
    assert not histogram.show_points


# --- changing a graph ------------------------------------------------------------------------


@pytest.mark.parametrize("name", TABLES)
def test_a_graph_opens_as_it_is_and_ok_changes_nothing(name: str) -> None:
    table = TABLES[name][0]()
    first = Plotter(table)
    for kind in PlotType:
        if first.problem(kind) is not None:
            continue
        graph = first.spec(Choice(kind, first.start(kind)))
        graph = replace(graph, series=graph.series[::-1], title="Mine")
        assert ok(Plotter(table, current=graph)) == graph


def test_a_change_keeps_the_rest_of_the_format() -> None:
    table = replicate_table()
    graph = default_spec(table, ChartFamily.XY)
    styled = tuple(replace(s, color="#123456", size=9.0) for s in graph.series)
    graph = replace(graph, title="Mine", series=styled, text_size=8.0)
    plotter = Plotter(table, current=graph)
    changed = plotter.spec(Choice(PlotType.LINE_ONLY, plotter.start(PlotType.LINE_ONLY)))
    assert (changed.id, changed.title, changed.text_size) == (graph.id, "Mine", 8.0)
    assert {(s.color, s.size) for s in changed.series} == {("#123456", 9.0)}


def test_unticked_series_are_removed_and_ticked_ones_follow_the_format() -> None:
    table = replicate_table()
    graph = with_plot_type(default_spec(table, ChartFamily.XY), PlotType.LINE_ONLY, table)
    first, second = (s.source for s in graph.series)
    one = Plotter(table, current=graph).spec(Choice(PlotType.LINE_ONLY, (second,)))
    assert [s.source for s in one.series] == [second]
    one = with_error_bars(one, ErrorBars.SEM, table)
    both = Plotter(table, current=one).spec(Choice(PlotType.LINE_ONLY, (first, second)))
    assert [s.source for s in both.series] == [second, first]
    new = both.series[1]
    assert new.symbol is Symbol.NONE and new.line_style is LineStyle.SOLID
    assert new.error_bars is ErrorBars.SEM
    assert new.error_style.show_as is ErrorDisplay.BAND
    assert new.color != both.series[0].color


def test_a_graph_changes_only_to_types_of_the_table() -> None:
    table = replicate_table()
    plotter = Plotter(table, [fit(table)], current=default_spec(table, ChartFamily.XY))
    assert {k for k in PlotType if plotter.problem(k) is None} == {
        k for k in CHANGEABLE if k is not PlotType.STACKED_BAR
    }
    assert plotter.problem(PlotType.STACKED_BAR) == NEEDS_CATEGORIES
    assert plotter.problem(PlotType.RESIDUALS) == NEW_GRAPHS_ONLY
    curves = survival()
    plotter = Plotter(curves, current=default_spec(curves, ChartFamily.SURVIVAL))
    assert plotter.problem(PlotType.KAPLAN_MEIER) is None
    assert plotter.problem(PlotType.BAR) == SURVIVAL_ONLY


def test_an_interaction_graph_can_draw_another_anova() -> None:
    table = categories()
    renamed = replace(anova(table, "new"), params=TwoWayParams(factor_name="Dose"))
    analyses = [anova(table), renamed]
    graph = default_spec(table, ChartFamily.INTERACTION, analyses[:1])
    plotter = Plotter(table, analyses, current=graph)
    kind = PlotType.INTERACTION
    changed = plotter.spec(Choice(kind, plotter.start(kind), "new"))
    assert changed.analysis_id == "new" and changed.x_axis.title == "Dose"


def test_a_residual_plot_of_a_deleted_fit_still_opens() -> None:
    table = replicate_table()
    graph = residual_spec(table, fit(table))
    assert ok(Plotter(table, current=graph)) == graph
    plotter = Plotter(table, current=graph)
    assert list(plotter.names(PlotType.RESIDUALS)) == [s.source for s in graph.series]
