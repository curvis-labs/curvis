"""Chart specs: validation, helpers and the JSON form stored in project files."""

import json
import math
from dataclasses import replace

import pytest

from curvis.charts.spec import (
    AreaFill,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorBarStyle,
    ErrorDisplay,
    FitOverlay,
    Frame,
    Gridlines,
    LabelAngle,
    LineStyle,
    NumberFormat,
    Scale,
    Separator,
    SeriesSpec,
    Symbol,
    TickDirection,
    spec_from_json,
    spec_to_json,
)


def full_spec() -> ChartSpec:
    return ChartSpec(
        table_id="t1",
        family=ChartFamily.XY,
        variant=ChartVariant.LINE,
        series=(
            SeriesSpec(
                "g1",
                "#1d3557",
                Symbol.SQUARE,
                9.0,
                LineStyle.DASH,
                2.0,
                ErrorBars.SEM,
                error_style=ErrorBarStyle(show_as=ErrorDisplay.BAND, opacity=0.4),
                fill=AreaFill(True, 2.5, "#112233", "#445566", 0.3, None),
            ),
            SeriesSpec(
                "c2",
                "#00a6a6",
                error_bars=ErrorBars.ERROR_COLUMN,
                error_column="e3",
                visible=False,
                in_legend=False,
            ),
        ),
        x_axis=replace(
            AxisSpec("Dose (µM)", 0.001, 100.0, True, Scale.LOG, LabelAngle.VERTICAL),
            gridlines=Gridlines.MAJOR_MINOR,
            reversed=True,
        ),
        y_axis=replace(
            AxisSpec("Response", None, 120.0, False),
            major_step=20.0,
            minor_ticks=3,
            number_format=NumberFormat.DECIMALS,
            decimals=1,
            separator=Separator.COMMA,
            prefix="~",
            suffix=" %",
            break_from=40.0,
            break_to=80.0,
            break_share=0.25,
        ),
        title="Assay",
        aspect_ratio="custom",
        custom_size=(12.0, 8.5),
        text_size=12.0,
        overlays=(FitOverlay("a1", show_band=True),),
        show_legend=False,
        frame=Frame.BOX,
        tick_direction=TickDirection.IN,
        axis_width=1.5,
        tick_length=6.0,
    )


def test_json_round_trip_keeps_everything() -> None:
    spec = full_spec()
    data = json.loads(json.dumps(spec_to_json(spec)))
    assert spec_from_json(data) == spec


def test_json_fills_in_missing_style_keys() -> None:
    data = {
        "id": "g",
        "table_id": "t",
        "family": "bar",
        "variant": "box",
        "series": [{"source": "s", "color": "#123456"}],
    }
    spec = spec_from_json(data)
    assert spec.series[0] == SeriesSpec("s", "#123456")
    assert spec.aspect_ratio == "wide" and spec.x_axis == AxisSpec()
    assert spec.show_legend is False  # a bar graph saved before legends were stored
    data["family"], data["variant"] = "xy", "scatter"
    assert spec_from_json(data).show_legend is True


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("family", "pie", "family cannot be 'pie'"),
        ("variant", "box", "does not belong"),
        ("text_size", "big", "text_size must be a number"),
        ("text_size", 1.0, "text size must be from"),
        ("aspect_ratio", "5:4", "unknown aspect ratio"),
        ("aspect_ratio", "4:3", "unknown aspect ratio"),
        ("show_legend", "yes", "true or false"),
        ("series", [{"source": "s", "color": "red"}], "not #rrggbb"),
        ("x_axis", {"minimum": 5, "maximum": 1}, "below its maximum"),
        ("x_axis", {"minimum": 0, "maximum": 1, "scale": "log"}, "above 0"),
        ("overlays", [{"analysis_id": "a"}, {"analysis_id": "a"}], "overlaid twice"),
        ("x_axis", {"label_angle": "30"}, "label_angle cannot be '30'"),
        ("y_axis", {"major_step": 0}, "positive number"),
        ("y_axis", {"major_step": "big"}, "major_step must be a number"),
        ("x_axis", {"scale": "log", "minimum": 1, "major_step": 1.5}, "whole number of decades"),
        ("y_axis", {"minor_ticks": 10}, "0 to 9 minor ticks"),
        ("x_axis", {"scale": "log", "minimum": 1, "minor_ticks": 4}, "on \\(Auto\\) or off"),
        ("y_axis", {"number_format": "powers"}, "for log axes"),
        ("y_axis", {"number_format": "roman"}, "number_format cannot be 'roman'"),
        ("y_axis", {"decimals": 7}, "0 to 6 decimals"),
        ("y_axis", {"separator": "dot"}, "separator cannot be 'dot'"),
        ("y_axis", {"suffix": "x" * 21}, "at most 20 characters"),
        ("y_axis", {"gridlines": "all"}, "gridlines cannot be 'all'"),
        ("y_axis", {"reversed": "yes"}, "true or false"),
        ("frame", "round", "frame cannot be 'round'"),
        ("tick_direction", "up", "tick_direction cannot be 'up'"),
        ("y_axis", {"break_from": 40}, "both a from and a to"),
        ("y_axis", {"break_from": 80, "break_to": 40}, "below its to value"),
        ("y_axis", {"break_from": 40, "break_to": 40}, "below its to value"),
        ("y_axis", {"break_from": "a", "break_to": 40}, "break_from must be a number"),
        ("x_axis", {"scale": "log", "break_from": 1, "break_to": 5}, "log axis cannot"),
        ("y_axis", {"break_from": 4, "break_to": 5, "break_share": 0.95}, "10% to 90%"),
        ("y_axis", {"minimum": 50, "break_from": 40, "break_to": 60}, "above the start"),
        ("y_axis", {"maximum": 50, "break_from": 10, "break_to": 60}, "below the end"),
        ("axis_width", "thick", "axis_width must be a number"),
        ("axis_width", 0.2, "axis line width is 0.25 to 5 pt"),
        ("axis_width", 5.5, "axis line width is 0.25 to 5 pt"),
        ("axis_width", 0, "axis line width is 0.25 to 5 pt"),
        ("tick_length", -1, "tick length is 0 to 20 pt"),
        ("tick_length", 20.5, "tick length is 0 to 20 pt"),
        ("tick_length", True, "tick_length must be a number"),
        (
            "series",
            [{"source": "s", "color": "#123456", "error_style": {"show_as": "x"}}],
            "cannot be 'x'",
        ),
        (
            "series",
            [{"source": "s", "color": "#123456", "error_style": {"opacity": 1.5}}],
            "0 to 1",
        ),
        (
            "series",
            [{"source": "s", "color": "#123456", "fill": {"below_opacity": -0.1}}],
            "fill opacity must be from 0 to 1",
        ),
        (
            "series",
            [{"source": "s", "color": "#123456", "fill": {"color": "red"}}],
            "fill colour 'red' is not #rrggbb",
        ),
        (
            "series",
            [{"source": "s", "color": "#123456", "fill": {"on": 1}}],
            "fill on must be true or false",
        ),
    ],
)
def test_json_rejects_bad_values(key: str, value: object, message: str) -> None:
    data = spec_to_json(full_spec())
    data[key] = value
    if key == "aspect_ratio":
        data["custom_size"] = None
    with pytest.raises(ValueError, match=message):
        spec_from_json(data)


def test_spec_rejects_duplicate_series_and_missing_error_column() -> None:
    s = SeriesSpec("a", "#000000")
    with pytest.raises(ValueError, match="twice"):
        ChartSpec("t", ChartFamily.BAR, ChartVariant.BAR, series=(s, s))
    with pytest.raises(ValueError, match="need the column"):
        ChartSpec(
            "t",
            ChartFamily.XY,
            ChartVariant.SCATTER,
            series=(replace(s, error_bars=ErrorBars.ERROR_COLUMN),),
        )


def test_helpers_return_changed_copies() -> None:
    spec = full_spec()
    hidden = spec.with_series_visible("g1", False)
    assert hidden.series_for("g1").visible is False  # type: ignore[union-attr]
    assert spec.series_for("g1").visible is True  # type: ignore[union-attr]
    with pytest.raises(KeyError):
        spec.with_series_visible("nope", False)
    assert spec.with_overlay(FitOverlay("a1")) is spec
    assert spec.with_overlay(FitOverlay("a2")).overlays[-1] == FitOverlay("a2")


def test_page_sizes() -> None:
    assert full_spec().page_size_cm == (12.0, 8.5)
    assert full_spec().aspect == pytest.approx(12 / 8.5)
    sizes = {
        name: replace(full_spec(), aspect_ratio=name, custom_size=None).page_size_cm
        for name in ("tall", "wide", "square")
    }
    assert sizes == {"tall": (4.0, 6.0), "wide": (9.0, 6.0), "square": (6.0, 6.0)}
    assert replace(full_spec(), aspect_ratio="tall").aspect == pytest.approx(4 / 6)


def test_variant_labels() -> None:
    assert ChartVariant.SCATTER.label == "Scatter"
    assert ChartVariant.HORIZONTAL_BAR.label == "Horizontal bar"


def test_axis_lines_are_auto_by_default_and_take_the_ends_of_their_ranges() -> None:
    spec = ChartSpec("t", ChartFamily.XY, ChartVariant.SCATTER)
    assert (spec.axis_width, spec.tick_length) == (None, None)
    assert (spec.axis_width_pt, spec.tick_length_pt) == (0.75, 3.75)
    assert spec.minor_tick_length_pt == pytest.approx(2.5)
    for width, length in ((0.25, 0.0), (5.0, 20.0)):
        typed = replace(spec, axis_width=width, tick_length=length)
        assert (typed.axis_width_pt, typed.tick_length_pt) == (width, length)
        assert typed.minor_tick_length_pt == pytest.approx(length * 2 / 3)
    with pytest.raises(ValueError, match="axis line width"):
        replace(spec, axis_width=math.nan)
    with pytest.raises(ValueError, match="tick length"):
        replace(spec, tick_length=math.inf)


def test_a_fill_on_a_log_y_axis_needs_a_baseline_above_0() -> None:
    spec = full_spec()
    log = replace(
        spec.y_axis,
        scale=Scale.LOG,
        minimum=None,
        maximum=None,
        minor_ticks=None,
        major_step=None,
        break_from=None,
        break_to=None,
    )
    first = spec.series[0]
    with pytest.raises(ValueError, match="above 0 on a log Y axis"):
        replace(spec, y_axis=log, series=(replace(first, fill=AreaFill(on=True)), *spec.series[1:]))
    # Off, or above 0: fine.
    replace(spec, y_axis=log, series=(replace(first, fill=AreaFill()), *spec.series[1:]))
    replace(
        spec,
        y_axis=log,
        series=(replace(first, fill=AreaFill(on=True, baseline=1.0)), *spec.series[1:]),
    )
