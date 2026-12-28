"""Graph styles apart from their data links: extract, apply, store (step 6.4)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from curvis.charts.colors import CURVIS, ColorScheme
from curvis.charts.fonts import FONTS
from curvis.charts.spec import (
    ASPECT_PRESETS,
    SYMBOL_CYCLE,
    Anchor,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    AreaFill,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Comparisons,
    ErrorBars,
    ErrorBarStyle,
    ErrorDisplay,
    FitOverlay,
    Frame,
    Gridlines,
    LabelAngle,
    LegendPosition,
    LineStyle,
    NumberFormat,
    PLabel,
    Scale,
    SeriesSpec,
    Symbol,
    TextStyle,
    TextStyles,
    TickDirection,
    YAxis,
)
from curvis.charts.style import (
    ALL_PARTS,
    SKIP_ANNOTATIONS,
    SKIP_BANDS,
    SKIP_BREAK,
    SKIP_COMPARISONS,
    SKIP_LOG,
    SKIP_STEP,
    GraphStyle,
    MatchReason,
    SavedStyle,
    StylePart,
    X,
    Y,
    apply_style,
    axis_ranges,
    extract_style,
    fit_all_range,
    match_series,
    number_axes,
    slot_style,
    style_file_json,
    style_from_file_json,
    style_from_json,
    style_to_json,
    with_ranges,
)

COLORS = st.sampled_from(["#112233", "#aa0000", "#00aa00", "#0000aa", "#808080", "#ffcc00"])
VARIANTS = [v for v in ChartVariant]


def data_links(spec: ChartSpec) -> object:
    """Everything Match style must never change."""
    return (
        spec.id,
        spec.table_id,
        spec.family,
        spec.variant,
        spec.name,
        spec.title,
        spec.title_spans,
        spec.x_axis.title,
        spec.x_axis.title_spans,
        spec.x_axis.show_labels,
        spec.y_axis.title,
        spec.y_axis.title_spans,
        spec.y_axis.show_labels,
        spec.y2_axis.title,
        spec.y2_axis.title_spans,
        spec.y2_axis.show_labels,
        tuple((s.source, s.visible, s.in_legend, s.error_column, s.axis) for s in spec.series),
        spec.overlays,
        spec.analysis_id,
        spec.comparisons.analysis_id if spec.comparisons else None,
        spec.grouping,
        spec.show_points,
        spec.violin_trim,
        spec.bins,
        spec.show_bands,
        tuple(replace(a, style=AnnotationStyle()) for a in spec.annotations),
    )


@st.composite
def axes(draw: st.DrawFn) -> AxisSpec:
    log = draw(st.booleans())
    low = draw(st.none() | st.floats(0.5, 10))
    high = draw(st.none() | st.floats(200, 1000))
    brk = None if log else draw(st.none() | st.tuples(st.floats(20, 40), st.floats(60, 90)))
    step = draw(st.none() | (st.integers(1, 3).map(float) if log else st.floats(5, 500)))
    return AxisSpec(
        title=draw(st.sampled_from(["", "Dose", "Response (%)"])),
        minimum=low,
        maximum=high,
        show_labels=draw(st.booleans()),
        scale=Scale.LOG if log else Scale.LINEAR,
        label_angle=draw(st.sampled_from(list(LabelAngle))),
        major_step=step,
        minor_ticks=draw(st.sampled_from([None, 0]))
        if log
        else draw(st.none() | st.integers(0, 9)),
        number_format=draw(
            st.sampled_from(
                [NumberFormat.AUTO, NumberFormat.POWERS]
                if log
                else [NumberFormat.AUTO, NumberFormat.DECIMALS]
            )
        ),
        decimals=draw(st.integers(0, 6)),
        prefix=draw(st.sampled_from(["", "$"])),
        suffix=draw(st.sampled_from(["", " %"])),
        gridlines=draw(st.sampled_from(list(Gridlines))),
        reversed=draw(st.booleans()),
        break_from=brk[0] if brk else None,
        break_to=brk[1] if brk else None,
        break_share=draw(st.none() | st.floats(0.1, 0.9)) if brk else None,
    )


@st.composite
def series_specs(draw: st.DrawFn, n: int, family: ChartFamily) -> tuple[SeriesSpec, ...]:
    out = []
    for i in range(n):
        error = draw(st.sampled_from(list(ErrorBars)))
        if error is ErrorBars.ERROR_COLUMN and family is not ChartFamily.XY:
            error = ErrorBars.SD
        out.append(
            SeriesSpec(
                source=f"s{i}",
                color=draw(COLORS),
                symbol=draw(st.sampled_from(list(Symbol))),
                size=draw(st.floats(2, 12)),
                line_style=draw(st.sampled_from(list(LineStyle))),
                line_width=draw(st.floats(0, 4)),
                error_bars=error,
                error_column=f"e{i}" if error is ErrorBars.ERROR_COLUMN else None,
                error_style=ErrorBarStyle(
                    show_as=draw(st.sampled_from(list(ErrorDisplay))),
                    line_width=draw(st.none() | st.floats(0.5, 3)),
                    color=draw(st.none() | COLORS),
                ),
                fill=AreaFill(on=draw(st.booleans()), baseline=draw(st.floats(1, 5))),
                visible=draw(st.booleans()),
                in_legend=draw(st.booleans()),
                axis=draw(st.sampled_from(list(YAxis))),
            )
        )
    return tuple(out)


@st.composite
def annotations(draw: st.DrawFn) -> Annotation:
    kind = draw(st.sampled_from(list(AnnotationKind)))
    lines = [LineStyle.SOLID, LineStyle.DASH, LineStyle.DOT]
    if kind is AnnotationKind.RECTANGLE or kind.is_band:
        lines.append(LineStyle.NONE)
    x, y = draw(st.floats(-10, 10)), draw(st.floats(-10, 10))
    x, y = (0.0 if kind.across == 1 else x), (0.0 if kind.across == 0 else y)
    return Annotation(
        kind,
        x,
        y,
        x + 1.0 if kind is AnnotationKind.X_BAND else 0.0,
        y + 1.0 if kind is AnnotationKind.Y_BAND else 0.0,
        anchor=Anchor.DATA if kind.across is not None else draw(st.sampled_from(list(Anchor))),
        text="Peak" if kind is AnnotationKind.TEXT else "",
        style=AnnotationStyle(
            color=draw(st.none() | COLORS),
            line_width=draw(st.floats(0.25, 10)),
            line_style=draw(st.sampled_from(lines)),
            fill="#ffcc00" if kind is AnnotationKind.RECTANGLE else None,
            text_size=draw(st.none() | st.floats(6, 20)),
        ),
    )


@st.composite
def specs(draw: st.DrawFn) -> ChartSpec:
    variant = draw(st.sampled_from(VARIANTS))
    family = variant.family
    n = draw(st.integers(1, 5))
    comparisons = None
    if family is ChartFamily.BAR and draw(st.booleans()):
        comparisons = Comparisons(
            "cmp", label=draw(st.sampled_from(list(PLabel))), show_ns=draw(st.booleans())
        )
    aspect = draw(st.sampled_from([*ASPECT_PRESETS, "custom"]))
    try:
        spec = ChartSpec(
            table_id="t",
            family=family,
            variant=variant,
            series=draw(series_specs(n, family)),
            name=draw(st.sampled_from(["", "Panel A"])),
            title=draw(st.sampled_from(["", "Viability"])),
            x_axis=draw(axes()),
            y_axis=draw(axes()),
            y2_axis=draw(axes()),
            aspect_ratio=aspect,
            custom_size=(draw(st.floats(3, 20)), draw(st.floats(3, 20)))
            if aspect == "custom"
            else None,
            palette=draw(
                st.sampled_from(
                    [CURVIS, ColorScheme("p", "P", "#ffffff", "#000000", ("#aa0000", "#00aa00"))]
                )
            ),
            font=draw(st.sampled_from(list(FONTS))),
            text_size=draw(st.floats(6, 20)),
            text_styles=TextStyles(title=TextStyle(draw(st.none() | st.floats(6, 30)), True)),
            overlays=(FitOverlay("fit"),)
            if family is ChartFamily.XY and draw(st.booleans())
            else (),
            show_legend=draw(st.booleans()),
            legend_position=draw(st.sampled_from(list(LegendPosition))),
            analysis_id="anova" if family is ChartFamily.INTERACTION else None,
            comparisons=comparisons,
            frame=draw(st.sampled_from(list(Frame))),
            tick_direction=draw(st.sampled_from(list(TickDirection))),
            axis_width=draw(st.none() | st.floats(0.25, 5)),
            tick_length=draw(st.none() | st.floats(0, 20)),
            annotations=tuple(draw(st.lists(annotations(), max_size=3))),
        )
    except ValueError:
        assume(False)
        raise
    return spec


def names_of(spec: ChartSpec, pool: list[str]) -> dict[str, str]:
    return {s.source: pool[i % len(pool)] for i, s in enumerate(spec.series)}


NAMES = st.lists(st.sampled_from(["Control", "Drug A", "Drug B", "control", "Vehicle"]), min_size=1)
PARTS = st.sets(st.sampled_from(list(StylePart)))
HC = [HealthCheck.too_slow, HealthCheck.filter_too_much]


@settings(max_examples=200, deadline=None, suppress_health_check=HC)
@given(specs(), NAMES)
def test_applying_a_graphs_own_style_changes_nothing(spec: ChartSpec, pool: list[str]) -> None:
    names = names_of(spec, pool)
    matched = apply_style(spec, extract_style(spec, names), ALL_PARTS, names)
    assert matched.spec == spec
    assert matched.skipped == ()


@settings(max_examples=300, deadline=None, suppress_health_check=HC)
@given(specs(), specs(), NAMES, NAMES, PARTS, st.booleans())
def test_applying_never_changes_data_links(
    target: ChartSpec,
    source: ChartSpec,
    pool: list[str],
    source_pool: list[str],
    parts: set[StylePart],
    with_drawn: bool,
) -> None:
    style = extract_style(source, names_of(source, source_pool))
    drawn = {X: (1.0, 50.0), Y: (0.5, 2000.0)} if with_drawn else None
    matched = apply_style(target, style, parts, names_of(target, pool), drawn=drawn)
    assert data_links(matched.spec) == data_links(target)
    assert axis_ranges(matched.spec) == axis_ranges(target)
    # what was not ticked stays as it was
    if StylePart.FONT not in parts:
        assert (matched.spec.font, matched.spec.text_size) == (target.font, target.text_size)
    if StylePart.SIZE_AND_LEGEND not in parts:
        assert matched.spec.page_size_cm == target.page_size_cm
    if StylePart.COLORS not in parts:
        assert matched.spec.palette == target.palette
        assert [s.color for s in matched.spec.series] == [s.color for s in target.series]
    if StylePart.ANNOTATIONS not in parts:
        assert matched.spec.annotations == target.annotations
    if StylePart.AXES not in parts:
        assert (matched.spec.x_axis, matched.spec.y_axis) == (target.x_axis, target.y_axis)


@settings(max_examples=100, deadline=None, suppress_health_check=HC)
@given(specs(), NAMES)
def test_a_style_survives_json(spec: ChartSpec, pool: list[str]) -> None:
    style = extract_style(spec, names_of(spec, pool))
    text = json.dumps(style_to_json(style))
    assert style_from_json(json.loads(text)) == style


# --- series matching ---------------------------------------------------------------------


def test_series_are_matched_by_name_then_position_then_pattern() -> None:
    sources = ["a", "b", "c", "d"]
    names = {"a": "Drug", "b": "CONTROL", "c": "Other", "d": "More"}
    found = match_series(sources, names, ["Control", "Vehicle"])
    assert [(m.source, m.slot, m.reason) for m in found] == [
        ("a", 1, MatchReason.POSITION),
        ("b", 0, MatchReason.NAME),
        ("c", 2, MatchReason.PATTERN),
        ("d", 3, MatchReason.PATTERN),
    ]


def test_duplicate_names_take_slots_in_order() -> None:
    found = match_series(["a", "b"], {"a": "X", "b": "X"}, ["X", "X"])
    assert [m.slot for m in found] == [0, 1]


def test_more_series_than_the_source_continue_its_pattern() -> None:
    palette = ColorScheme("p", "P", "#ffffff", "#000000", ("#aa0000", "#00aa00", "#0000aa"))
    style = GraphStyle(
        palette=palette,
        series=(
            slot("A", "#aa0000", Symbol.CIRCLE, LineStyle.SOLID),
            slot("B", "#00aa00", Symbol.SQUARE, LineStyle.DASH),
        ),
    )
    third, fourth = slot_style(style, 2), slot_style(style, 3)
    assert third.color == "#0000aa" and third.symbol is SYMBOL_CYCLE[2]
    assert third.line_style is LineStyle.SOLID  # the rest cycles through the source's
    assert fourth.color == "#aa0000" and fourth.symbol is SYMBOL_CYCLE[3]
    assert fourth.line_style is LineStyle.DASH


def test_one_symbol_for_every_series_stays_one_symbol() -> None:
    style = GraphStyle(
        series=(slot("A", "#aa0000", Symbol.SQUARE), slot("B", "#00aa00", Symbol.SQUARE))
    )
    assert slot_style(style, 2).symbol is Symbol.SQUARE


def slot(
    name: str, color: str, symbol: Symbol = Symbol.CIRCLE, line: LineStyle = LineStyle.SOLID
) -> object:
    from curvis.charts.style import SeriesStyle

    return SeriesStyle(name=name, color=color, symbol=symbol, line_style=line)


# --- what is skipped ---------------------------------------------------------------------


def xy(**changes: object) -> ChartSpec:
    base = ChartSpec(
        table_id="t",
        family=ChartFamily.XY,
        variant=ChartVariant.SCATTER,
        series=(SeriesSpec("s0", "#112233"), SeriesSpec("s1", "#445566")),
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def bar(**changes: object) -> ChartSpec:
    base = ChartSpec(
        table_id="t",
        family=ChartFamily.BAR,
        variant=ChartVariant.BAR,
        series=(SeriesSpec("s0", "#112233"), SeriesSpec("s1", "#445566")),
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_an_error_band_is_skipped_on_a_bar_graph() -> None:
    band = ErrorBarStyle(show_as=ErrorDisplay.BAND)
    source = xy(series=tuple(replace(s, error_style=band) for s in xy().series))
    matched = apply_style(bar(), extract_style(source, {}))
    assert SKIP_BANDS in matched.skipped
    assert all(s.error_style.show_as is ErrorDisplay.BARS for s in matched.spec.series)


def test_comparison_labels_are_skipped_without_comparisons() -> None:
    source = bar(comparisons=Comparisons("a", PLabel.P_VALUE, show_ns=True))
    matched = apply_style(xy(), extract_style(source, {}))
    assert SKIP_COMPARISONS in matched.skipped
    target = bar(comparisons=Comparisons("other"))
    done = apply_style(target, extract_style(source, {})).spec
    assert done.comparisons == Comparisons("other", PLabel.P_VALUE, show_ns=True)


def test_annotations_take_the_style_of_their_kind_but_stay_what_they_are() -> None:
    arrow, text = AnnotationKind.ARROW, AnnotationKind.TEXT
    red, blue = AnnotationStyle("#ff0000", 2.0), AnnotationStyle("#0000ff", 3.0)
    source = xy(
        annotations=(
            Annotation(arrow, 1, 1, 2, 2, style=red),
            Annotation(arrow, 3, 3, 4, 4, style=blue),
        )
    )
    mine = (*(Annotation(arrow, i, 0, i, 5) for i in range(3)), Annotation(text, 1, 1, text="Me"))
    matched = apply_style(bar(annotations=mine), extract_style(source, {}))
    assert matched.spec.annotations == (
        replace(mine[0], style=red),
        replace(mine[1], style=blue),
        replace(mine[2], style=blue),  # more than the source has: like its last one
        mine[3],
    )
    # The source's own annotations are never copied.
    assert apply_style(bar(), extract_style(source, {})).spec.annotations == ()
    other = apply_style(bar(annotations=mine[3:]), extract_style(source, {}))
    assert SKIP_ANNOTATIONS in other.skipped


def test_a_log_scale_is_skipped_on_bars() -> None:
    source = replace(xy(), y_axis=AxisSpec(scale=Scale.LOG, number_format=NumberFormat.POWERS))
    matched = apply_style(bar(), extract_style(source, {}))
    assert SKIP_LOG in matched.skipped
    assert matched.spec.y_axis.scale is Scale.LINEAR
    assert matched.spec.y_axis.number_format is NumberFormat.AUTO


def test_a_break_outside_the_graphs_range_is_skipped() -> None:
    source = xy(y_axis=AxisSpec(break_from=50, break_to=400))
    matched = apply_style(xy(), extract_style(source, {}), drawn={Y: (0.0, 30.0), X: (0, 1)})
    assert SKIP_BREAK in matched.skipped and not matched.spec.y_axis.has_break
    inside = apply_style(xy(), extract_style(source, {}), drawn={Y: (0.0, 900.0), X: (0, 1)})
    assert inside.spec.y_axis.has_break and not inside.skipped


def test_a_step_that_gives_too_many_ticks_is_skipped() -> None:
    source = xy(y_axis=AxisSpec(major_step=1.0))
    matched = apply_style(xy(), extract_style(source, {}), drawn={Y: (0.0, 1000.0)})
    assert SKIP_STEP in matched.skipped and matched.spec.y_axis.major_step is None


def test_the_value_axis_of_a_horizontal_bar_graph_matches_the_bars_y_axis() -> None:
    source = bar(y_axis=AxisSpec(gridlines=Gridlines.MAJOR, reversed=True))
    target = replace(bar(), variant=ChartVariant.HORIZONTAL_BAR)
    done = apply_style(target, extract_style(source, {})).spec
    assert done.x_axis.gridlines is Gridlines.MAJOR and done.x_axis.reversed
    assert done.y_axis.gridlines is Gridlines.NONE  # the categories keep theirs
    assert number_axes(target) == {Y}


def test_series_style_and_colors_follow_the_names() -> None:
    source = xy(
        series=(
            SeriesSpec("c", "#aa0000", symbol=Symbol.SQUARE),
            SeriesSpec("d", "#00aa00", symbol=Symbol.TRIANGLE),
        )
    )
    style = extract_style(source, {"c": "Control", "d": "Drug"})
    matched = apply_style(xy(), style, ALL_PARTS, {"s0": "drug", "s1": "Control"})
    first, second = matched.spec.series
    assert (first.color, first.symbol) == ("#00aa00", Symbol.TRIANGLE)
    assert (second.color, second.symbol) == ("#aa0000", Symbol.SQUARE)


# --- ranges ------------------------------------------------------------------------------


def test_with_ranges_types_the_ranges_and_drops_a_break_outside() -> None:
    spec = xy(y_axis=AxisSpec(break_from=50, break_to=400))
    done, notes = with_ranges(spec, {Y: (0.0, 100.0), X: (None, None)})
    assert (done.y_axis.minimum, done.y_axis.maximum) == (0.0, 100.0)
    assert not done.y_axis.has_break and notes == [SKIP_BREAK]
    log = xy(x_axis=AxisSpec(scale=Scale.LOG))
    kept, _ = with_ranges(log, {X: (-1.0, 10.0)})
    assert kept.x_axis.minimum is None  # a log axis cannot start at or below 0


def test_fit_all_range_holds_every_range() -> None:
    assert fit_all_range([(0, 10), (-2, 5), (3, 30)], log=False) == (-2, 30)
    assert fit_all_range([(0, 10), (1, 100)], log=True) == (1, 100)
    assert fit_all_range([], log=False) is None


# --- files -------------------------------------------------------------------------------


def test_style_files_round_trip_and_refuse_others() -> None:
    saved = SavedStyle("Lab figures", extract_style(xy(), {"s0": "A", "s1": "B"}))
    loaded = style_from_file_json(json.loads(json.dumps(style_file_json(saved))))
    assert (loaded.name, loaded.style) == (saved.name, saved.style)
    assert loaded.id != saved.id
    with pytest.raises(ValueError, match="not a Curvis style file"):
        style_from_file_json({"format": "other"})
    newer = {**style_file_json(saved), "version": 99}
    with pytest.raises(ValueError, match="newer version"):
        style_from_file_json(newer)
    bad = style_file_json(saved)
    bad["style"]["text_size"] = 500
    with pytest.raises(ValueError):
        style_from_file_json(bad)


def test_a_line_style_saved_before_version_2_keeps_its_lines() -> None:
    """Line graphs drew a solid line for None then; a scatter had none."""
    series = [{"name": "A", "color": "#1d3557", "line_style": "none"}]
    for version, variant, expected in (
        (1, "line", LineStyle.SOLID),
        (1, "interaction", LineStyle.SOLID),
        (1, "scatter", LineStyle.NONE),
        (2, "line", LineStyle.NONE),
    ):
        style = style_from_json({"version": version, "variant": variant, "series": series})
        assert style.series[0].line_style is expected
