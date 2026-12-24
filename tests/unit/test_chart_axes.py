"""The page and axes shared by the screen and export renderers."""

import itertools
import math
from dataclasses import replace

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from curvis.charts.axes import (
    ELLIPSIS,
    FONT_ASCENT_EM,
    FONT_DESCENT_EM,
    FONT_LINE_GAP_EM,
    MIN_PLOT_SHARE,
    PADDING,
    axes_layout,
    chart_font_path,
    column_major,
    fit_centred_title,
    label_ticks,
    legend_columns,
    linear_ticks,
    log_ticks,
    minor_ticks,
    nice_step,
    page_px,
    shorten_to_fit,
    stepped_ticks,
    tick_count,
    wrap_to_fit,
)
from curvis.charts.builder import default_spec
from curvis.charts.data import compute, gather
from curvis.charts.richtext import Run, Script, plain_text
from curvis.charts.spec import (
    MAX_TICKS,
    AxisSpec,
    ChartFamily,
    ChartVariant,
    LabelAngle,
    NumberFormat,
    Scale,
    Separator,
)
from tests.unit.charts_tables import DOSES, column_table, replicate_table


def xy(scale: Scale = Scale.LINEAR, **axis: float):  # type: ignore[no-untyped-def]
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    spec = replace(spec, x_axis=replace(spec.x_axis, scale=scale, **axis))
    return spec, compute(gather(table, spec, {}))


def test_page_px_follows_the_page_size() -> None:
    spec = default_spec(replicate_table(), ChartFamily.XY)  # Wide, 9 x 6 cm
    assert page_px(spec) == (340, 226)
    assert page_px(spec, 300) == (1062, 708)
    assert page_px(replace(spec, aspect_ratio="tall"), 300) == (472, 708)


def test_xy_ranges_are_the_data_padded_by_five_percent() -> None:
    spec, data = xy()
    layout = axes_layout(spec, data)
    low, high = min(DOSES), max(DOSES)
    assert layout.x.low == pytest.approx(low - PADDING * (high - low))
    assert layout.x.high == pytest.approx(high + PADDING * (high - low))
    tops = [s.py + s.err_high for s in data.xy]
    assert layout.y.high > max(float(t.max()) for t in tops)


def test_typed_limits_replace_the_automatic_ends() -> None:
    spec, data = xy(minimum=-5.0)
    layout = axes_layout(spec, data)
    assert layout.x.low == -5.0
    spec, data = xy(Scale.LOG, minimum=0.01, maximum=1000.0)
    big = replace(spec, aspect_ratio="custom", custom_size=(20.0, 12.0))
    layout = axes_layout(big, data)
    assert (layout.x.low, layout.x.high) == pytest.approx((-2.0, 3.0))
    assert [t.label for t in layout.x.major] == ["0.01", "0.1", "1", "10", "100", "1000"]


def test_a_small_page_gets_fewer_ticks() -> None:
    spec, data = xy(Scale.LOG, minimum=0.01, maximum=1000.0)
    layout = axes_layout(spec, data)  # Wide, 9 cm, with a legend
    assert [t.label for t in layout.x.major] == ["0.01", "1", "100"]
    assert layout.x.minor == (-1.0, 1.0, 3.0)  # the decades between are minor ticks
    narrow = replace(spec, aspect_ratio="tall", show_legend=False)
    tall = axes_layout(narrow, data)
    assert len(tall.x.major) <= 3 and len(tall.y.major) >= 4


def test_hidden_series_do_not_count() -> None:
    spec, data = xy()
    hidden = spec.with_series_visible(spec.series[1].source, False)
    assert axes_layout(hidden, data).y.high < axes_layout(spec, data).y.high


def test_bars_start_at_zero_and_hidden_bars_leave_no_gap() -> None:
    table = column_table()
    spec = default_spec(table, ChartFamily.BAR)
    data = compute(gather(table, spec, {}))
    layout = axes_layout(spec, data)
    assert layout.y.low == 0.0 and layout.y.high > 0
    assert (layout.x.low, layout.x.high) == (-0.6, 1.6)
    assert [t.label for t in layout.x.major] == ["Control", "Treated"]
    hidden = spec.with_series_visible(spec.series[0].source, False)
    layout = axes_layout(hidden, data)
    assert layout.positions == {spec.series[1].source: 0}
    assert (layout.x.low, layout.x.high) == (-0.6, 0.6)


def test_box_range_is_the_whiskers() -> None:
    table = column_table()
    spec = replace(default_spec(table, ChartFamily.BAR), variant=ChartVariant.BOX)
    data = compute(gather(table, spec, {}))
    layout = axes_layout(spec, data)
    assert layout.y.low == pytest.approx(1 - PADDING * 7)
    assert layout.y.high == pytest.approx(8 + PADDING * 7)


def test_empty_graph_has_a_unit_range() -> None:
    spec = default_spec(replicate_table(), ChartFamily.XY)
    layout = axes_layout(spec, None)
    assert (layout.x.low, layout.x.high) == (0.0, 1.0)


@pytest.mark.parametrize(
    ("span", "step"), [(10, 2), (1, 0.2), (100, 20), (7, 1), (3, 0.5), (0.04, 0.01)]
)
def test_nice_steps(span: float, step: float) -> None:
    assert nice_step(span) == pytest.approx(step)


def test_linear_tick_labels() -> None:
    labels = [t.label for t in linear_ticks(-0.3, 1.05)]
    assert labels == ["-0.2", "0.0", "0.2", "0.4", "0.6", "0.8", "1.0"]
    assert [t.label for t in linear_ticks(0, 100)] == ["0", "20", "40", "60", "80", "100"]
    assert [t.label for t in linear_ticks(0, 1e9)][1] == "2e+08"


def test_log_ticks() -> None:
    major, minor = log_ticks(-0.5, 2.2)
    assert [t.label for t in major] == ["1", "10", "100"]
    assert math.log10(2) in minor and math.log10(0.4) in minor
    major, minor = log_ticks(0.1, 0.6)  # less than a decade: linear values
    assert minor == () and [t.label for t in major] == ["1.5", "2", "2.5", "3", "3.5"]
    major, _ = log_ticks(-10, 10)
    assert len(major) <= 11


# --- tick options (step 5.2) ---------------------------------------------------------


def test_a_typed_step_starts_at_a_round_multiple() -> None:
    assert [t.value for t in stepped_ticks(-3.0, 31.0, 7.5)] == [0.0, 7.5, 15.0, 22.5, 30.0]
    assert [t.label for t in stepped_ticks(-3.0, 31.0, 7.5)] == [
        "0.0",
        "7.5",
        "15.0",
        "22.5",
        "30.0",
    ]
    assert [t.label for t in stepped_ticks(0.0, 1.0, 0.25)][:2] == ["0.00", "0.25"]
    assert tick_count(-3.0, 31.0, 7.5) == 5
    assert tick_count(0.0, 1e9, 1.0) > MAX_TICKS


def test_minor_ticks_fall_between_the_majors_and_past_them() -> None:
    major = stepped_ticks(-3.0, 31.0, 10.0)  # 0, 10, 20, 30
    minor = minor_ticks(major, -3.0, 31.0, 1)
    assert minor == pytest.approx((5.0, 15.0, 25.0))
    minor = minor_ticks(major, -3.0, 31.0, 4)
    assert minor[:4] == pytest.approx((-2.0, 2.0, 4.0, 6.0))
    assert not set(minor) & {t.value for t in major}
    assert minor_ticks(major, -3.0, 31.0, 0) == ()


def test_a_typed_step_is_used_and_too_many_ticks_fall_back_to_auto() -> None:
    spec, data = xy(major_step=25.0, minor_ticks=4)
    layout = axes_layout(spec, data).x
    assert [t.label for t in layout.major] == ["0", "25", "50", "75", "100"]
    assert len(layout.minor) >= 16
    spec, data = xy(major_step=0.5)  # 200 ticks: refused in the dialog, auto here
    assert len(axes_layout(spec, data).x.major) <= MAX_TICKS


def test_a_log_step_is_every_n_decades() -> None:
    major, minor = log_ticks(-3.2, 2.3, 2, fixed=True)
    assert [t.value for t in major] == [-3.0, -1.0, 1.0]
    assert minor
    major, _ = log_ticks(-10, 10, 1, fixed=True)  # no widening when the step is typed
    assert len(major) == 21
    spec, data = xy(Scale.LOG, minor_ticks=0, major_step=1.0)
    assert axes_layout(spec, data).x.minor == ()


def _labels(axis: AxisSpec, values: list[float], log: bool = False) -> list[str]:
    ticks = stepped_ticks(min(values), max(values), values[1] - values[0])
    return [t.label for t in label_ticks(ticks, axis, log=log)]


def test_number_formats() -> None:
    decimals = AxisSpec(number_format=NumberFormat.DECIMALS, decimals=3)
    assert _labels(decimals, [-0.5, 0.0, 0.5]) == ["-0.500", "0.000", "0.500"]
    assert _labels(replace(decimals, decimals=0), [-0.4, 0.0, 0.4])[1] == "0"
    ticks = label_ticks(
        stepped_ticks(0.0, 3000.0, 1500.0),
        replace(decimals, number_format=NumberFormat.SCIENTIFIC),
        log=False,
    )
    assert [t.label for t in ticks] == ["0", "1.5 \u00d7 103", "3 \u00d7 103"]
    assert ticks[1].runs == (Run("1.5 \u00d7 10"), Run("3", script=Script.SUPER))
    assert ticks[0].runs == ()  # plain text: drawn as the other labels


def test_powers_of_ten_on_a_log_axis() -> None:
    axis = AxisSpec(scale=Scale.LOG, number_format=NumberFormat.POWERS)
    major, _ = log_ticks(-3.0, 1.0)
    ticks = label_ticks(major, axis, log=True)
    assert ticks[0].runs == (Run("10"), Run("\u22123", script=Script.SUPER))
    assert ticks[3].runs == (Run("10"), Run("0", script=Script.SUPER))
    assert all(t.label == plain_text(t.runs) for t in ticks)


def test_separator_prefix_and_suffix() -> None:
    thin = AxisSpec(separator=Separator.THIN_SPACE, prefix="$", suffix=" k")
    assert _labels(thin, [0.0, 25_000.0, 50_000.0]) == ["$0 k", "$25\u2009000 k", "$50\u2009000 k"]
    comma = AxisSpec(separator=Separator.COMMA)
    assert _labels(comma, [0.0, 5000.0, 10_000.0]) == ["0", "5000", "10,000"]
    decimals = replace(comma, number_format=NumberFormat.DECIMALS, decimals=1)
    assert _labels(decimals, [-20_000.0, 0.0, 20_000.0])[0] == "-20,000.0"


def test_category_axes_keep_their_names() -> None:
    table = column_table()
    spec = default_spec(table, ChartFamily.BAR)
    spec = replace(
        spec, x_axis=replace(spec.x_axis, prefix="#", number_format=NumberFormat.SCIENTIFIC)
    )
    plain = default_spec(table, ChartFamily.BAR)
    data = compute(gather(table, spec, {}))
    assert axes_layout(spec, data).x.major == axes_layout(plain, data).x.major


@given(st.floats(-1e6, 1e6), st.floats(1e-6, 1e6))
def test_linear_ticks_lie_in_the_range(low: float, span: float) -> None:
    assume(span > abs(low) * 1e-9)  # a span below float precision has no ticks to show
    ticks = linear_ticks(low, low + span)
    assert 2 <= len(ticks) <= 12
    assert all(low - 1e-9 * span <= t.value <= low + span * (1 + 1e-9) for t in ticks)


def test_chart_font_ships_with_matplotlib() -> None:
    path = chart_font_path()
    assert path is not None and path.name == "DejaVuSans.ttf"


def test_unused_axis_spec_fields_do_not_matter() -> None:
    spec, data = xy()
    titled = replace(spec, x_axis=replace(spec.x_axis, title="Other"), y_axis=AxisSpec("Y"))
    assert axes_layout(titled, data).x == axes_layout(spec, data).x


# --- tick label angles, shortened labels and the legend's place --------------------------


def long_bars(names: list[str], **spec_changes: object):  # type: ignore[no-untyped-def]
    from curvis.data import Column, ColumnRole, Table

    table = Table("T", [Column.new(n, ColumnRole.Y, [1.0, 2.0, 3.0]) for n in names])
    spec = replace(default_spec(table, ChartFamily.BAR), **spec_changes)  # type: ignore[arg-type]
    return spec, compute(gather(table, spec, {}))


def test_short_category_labels_stay_horizontal() -> None:
    spec, data = long_bars(["A", "B", "C"])
    assert axes_layout(spec, data).x.label_angle == 0.0


def test_long_category_labels_turn_when_they_do_not_fit() -> None:
    names = [f"Treatment {i}" for i in range(6)]
    spec, data = long_bars(names)
    layout = axes_layout(spec, data)
    assert layout.x.label_angle in (45.0, 90.0)
    assert [t.label for t in layout.x.major] == names  # they fit turned: not shortened


def test_the_label_angle_can_be_chosen() -> None:
    spec, data = long_bars(["A", "B", "C"])
    for angle, degrees in ((LabelAngle.ANGLED, 45.0), (LabelAngle.VERTICAL, 90.0)):
        chosen = replace(spec, x_axis=replace(spec.x_axis, label_angle=angle))
        assert axes_layout(chosen, data).x.label_angle == degrees
    names = [f"Treatment {i}" for i in range(6)]
    spec, data = long_bars(names)
    level = replace(spec, x_axis=replace(spec.x_axis, label_angle=LabelAngle.HORIZONTAL))
    assert axes_layout(level, data).x.label_angle == 0.0


def test_turned_labels_too_long_for_the_page_are_shortened() -> None:
    name = "A very long treatment name that cannot fit on a small page"
    spec, data = long_bars(
        [name, name + " 2", name + " 3"], aspect_ratio="custom", custom_size=(5.0, 4.0)
    )
    labels = [t.label for t in axes_layout(spec, data).x.major]
    assert all(label.endswith("…") and len(label) < len(name) for label in labels)


def test_numbers_on_an_xy_axis_stay_horizontal() -> None:
    spec, data = xy()
    assert axes_layout(spec, data).x.label_angle == 0.0


def test_a_legend_too_wide_for_the_right_goes_under_the_plot() -> None:
    spec = default_spec(replicate_table(), ChartFamily.XY)  # Wide, 9 cm
    assert legend_columns(spec, ["Control", "Drug"]) == 0
    tall = replace(spec, aspect_ratio="tall")  # 4 cm wide
    columns = legend_columns(tall, ["Control", "Drug"])
    assert columns >= 1
    assert legend_columns(tall, []) == 0


def test_column_major_puts_matplotlib_entries_where_rows_put_them() -> None:
    assert column_major(5, 3) == [0, 3, 1, 4, 2]
    assert column_major(4, 2) == [0, 2, 1, 3]
    assert column_major(3, 3) == [0, 1, 2]


def test_font_metrics_are_dejavu_sans_typographic_ones() -> None:
    from matplotlib.ft2font import FT2Font

    path = chart_font_path()
    assert path is not None
    font = FT2Font(str(path))
    os2, em = font.get_sfnt_table("OS/2"), font.get_sfnt_table("head")["unitsPerEm"]
    assert os2["sTypoAscender"] / em == FONT_ASCENT_EM
    assert -os2["sTypoDescender"] / em == FONT_DESCENT_EM
    assert os2["sTypoLineGap"] / em == FONT_LINE_GAP_EM


def width(text: str) -> float:
    """One unit per character: enough to check the rule."""
    return float(len(text))


def test_a_text_that_fits_is_left_whole() -> None:
    assert shorten_to_fit("Dose by sex", 11, width) == "Dose by sex"
    assert shorten_to_fit("", 0, width) == ""


def test_a_text_too_wide_is_shortened_with_an_ellipsis() -> None:
    assert shorten_to_fit("Dose by sex and time", 10, width) == "Dose by s" + ELLIPSIS
    # No space before the ellipsis.
    assert shorten_to_fit("Dose by sex and time", 9, width) == "Dose by" + ELLIPSIS
    assert shorten_to_fit("Dose by sex", 0.5, width) == ELLIPSIS


@given(st.text(min_size=1, max_size=40), st.floats(0, 50))
def test_a_shortened_text_fits_and_keeps_the_most_it_can(text: str, room: float) -> None:
    shown = shorten_to_fit(text, room, width)
    if shown == text:
        assert width(text) <= room
        return
    assert shown.endswith(ELLIPSIS)
    kept = shown[: -len(ELLIPSIS)]
    assert text.startswith(kept)
    assert width(shown) <= room or kept == ""
    longer = text[: len(kept) + 1].rstrip() + ELLIPSIS
    assert width(longer) > room or len(longer) <= len(shown)


def test_a_title_that_fits_stays_on_one_line() -> None:
    assert wrap_to_fit("Dose by sex", 11, width) == ("Dose by sex",)
    assert wrap_to_fit("  ", 11, width) == ()


def test_a_title_too_wide_breaks_between_words() -> None:
    assert wrap_to_fit("Dose by sex and time", 11, width) == ("Dose by sex", "and time")
    assert wrap_to_fit("Response of cells to dose", 13, width) == (
        "Response of",
        "cells to dose",
    )


def test_a_word_wider_than_the_line_is_shortened() -> None:
    assert wrap_to_fit("Concentration of IL-6", 8, width) == ("Concent" + ELLIPSIS, "of IL-6")


@given(
    st.lists(st.text("abcdefgh", min_size=1, max_size=9), min_size=1, max_size=8), st.floats(4, 40)
)
def test_wrapped_lines_fit_and_keep_the_words(words: list[str], room: float) -> None:
    lines = wrap_to_fit(" ".join(words), room, width)
    assert all(width(line) <= room for line in lines)
    if all(width(word) <= room for word in words):
        assert " ".join(lines).split() == words
        # Greedy: the first word of each line did not fit on the line before.
        for before, after in itertools.pairwise(lines):
            assert width(f"{before} {after.split()[0]}") > room


# --- axis extras (step 5.3) -----------------------------------------------------------


def test_number_axes_carry_their_gridlines_and_reversal() -> None:
    from curvis.charts.spec import Gridlines

    spec, data = xy(reversed=True, gridlines=Gridlines.MAJOR)  # type: ignore[arg-type]
    layout = axes_layout(spec, data)
    assert layout.x.reversed and layout.x.gridlines is Gridlines.MAJOR
    assert not layout.y.reversed and layout.y.gridlines is Gridlines.NONE


def test_category_axes_have_no_gridlines() -> None:
    from curvis.charts.spec import Gridlines

    table = column_table()
    spec = default_spec(table, ChartFamily.BAR)
    axis = replace(spec.x_axis, gridlines=Gridlines.MAJOR, reversed=True)
    spec = replace(spec, x_axis=axis)
    layout = axes_layout(spec, compute(gather(table, spec, {})))
    assert layout.x.gridlines is Gridlines.NONE and not layout.x.reversed


def test_grid_color_is_a_light_tint_of_the_ink() -> None:
    from curvis.charts.axes import grid_color

    assert grid_color("#000000", "#ffffff") == "#cccccc"
    assert grid_color("#ffffff", "#000000") == "#333333"


# --- a long Y axis title -------------------------------------------------------------


def test_a_title_that_fits_leaves_the_plot_alone() -> None:
    assert fit_centred_title((20.0, 80.0), (30.0, 70.0), (0.0, 100.0)) == (0.0, 0.0)


def test_a_title_past_the_high_end_shrinks_the_plot_there() -> None:
    # Centred on 60, 70 long: it reaches 95 past a page that ends at 90.
    low, high = fit_centred_title((40.0, 80.0), (25.0, 95.0), (10.0, 90.0))
    # The plot ends at 70 now, centred on 55: the title runs from 20 to 90.
    assert (low, high) == (0.0, pytest.approx(10.0))


def test_a_title_past_the_low_end_shrinks_the_plot_there() -> None:
    low, high = fit_centred_title((20.0, 60.0), (5.0, 75.0), (10.0, 90.0))
    assert (low, high) == (pytest.approx(10.0), 0.0)


def test_an_off_centre_title_is_moved_by_its_own_extent() -> None:
    # The title's centre sits 5 above the plot's: it reaches 100, 10 past the page.
    low, high = fit_centred_title((40.0, 80.0), (30.0, 100.0), (10.0, 90.0))
    assert (low, high) == (0.0, pytest.approx(20.0))


def test_a_title_longer_than_the_page_leaves_the_plot_alone() -> None:
    assert fit_centred_title((20.0, 80.0), (-10.0, 110.0), (0.0, 100.0)) == (0.0, 0.0)


def test_the_plot_keeps_a_share_of_its_height() -> None:
    low, high = fit_centred_title((80.0, 100.0), (50.0, 130.0), (0.0, 100.0))
    assert (low, high) == (0.0, pytest.approx(20.0 * (1 - MIN_PLOT_SHARE)))


@given(
    start=st.floats(0.0, 400.0),
    size=st.floats(10.0, 400.0),
    length=st.floats(1.0, 500.0),
)
@example(start=257.35201583040424, size=10.0, length=500.0)  # as long as the page
def test_a_title_that_can_fit_does(start: float, size: float, length: float) -> None:
    room = (0.0, 500.0)
    end = min(start + size, room[1])
    assume(end - start > 1.0)
    low, high = fit_centred_title(
        (start, end), ((start + end - length) / 2, (start + end + length) / 2), room
    )
    assert low >= 0.0 and high >= 0.0 and low * high == 0.0
    if length > room[1] - room[0]:
        assert (low, high) == (0.0, 0.0)
        return
    new_start, new_end = start + low, end - high
    assert new_end - new_start >= MIN_PLOT_SHARE * (end - start) - 1e-9
    centre = (new_start + new_end) / 2
    if new_end - new_start > MIN_PLOT_SHARE * (end - start) + 1e-9:
        assert centre - length / 2 >= room[0] - 1e-6
        assert centre + length / 2 <= room[1] + 1e-6
