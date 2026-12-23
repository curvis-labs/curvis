"""Formatted titles: runs and spans, wrapping, placing and the extent of a line."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.builder import default_spec
from curvis.charts.richtext import (
    SCRIPT_SCALE,
    SUB_DROP_EM,
    SUPER_RISE_EM,
    Run,
    Script,
    TextSpan,
    line_extent,
    one_line,
    place_line,
    runs_of,
    spans_of,
    spans_problem,
    typed_lines,
    with_style,
    wrap_runs,
)
from curvis.charts.spec import (
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    TextElement,
    TextStyle,
    TextStyles,
    spec_from_json,
    spec_to_json,
)
from tests.unit.charts_tables import replicate_table

SUB = Script.SUB
SUPER = Script.SUPER


def width(text: str, bold: bool, italic: bool, scale: float) -> float:
    """Every character 0.5 em wide (0.6 bold), times the scale."""
    return len(text) * (0.6 if bold else 0.5) * scale


def test_runs_cover_the_text_and_spans_come_back() -> None:
    spans = (TextSpan(2, 4, script=SUB), TextSpan(8, 15, italic=True))
    runs = runs_of("IC50 of E. coli", spans)
    assert runs == (
        Run("IC"),
        Run("50", script=SUB),
        Run(" of "),
        Run("E. coli", italic=True),
    )
    assert spans_of(runs) == ("IC50 of E. coli", spans)


def test_adjacent_runs_of_one_format_are_joined() -> None:
    runs = runs_of("abcd", (TextSpan(0, 2, bold=True), TextSpan(2, 4, bold=True)))
    assert runs == (Run("abcd", bold=True),)


@pytest.mark.parametrize(
    ("spans", "problem"),
    [
        ((TextSpan(0, 9, bold=True),), "within"),
        ((TextSpan(2, 2, bold=True),), "within"),
        ((TextSpan(0, 3, bold=True), TextSpan(2, 4, italic=True)), "overlap"),
        ((TextSpan(0, 2),), "format"),
    ],
)
def test_bad_spans_are_refused(spans: tuple[TextSpan, ...], problem: str) -> None:
    message = spans_problem("abcd", spans)
    assert message is not None and problem in message
    with pytest.raises(ValueError, match=problem):
        ChartSpec("t", ChartFamily.XY, ChartVariant.SCATTER, title="abcd", title_spans=spans)


def test_an_element_style_adds_to_each_run() -> None:
    runs = (Run("a"), Run("b", italic=True), Run("2", script=SUPER))
    assert with_style(runs, bold=True, italic=False) == (
        Run("a", bold=True),
        Run("b", bold=True, italic=True),
        Run("2", bold=True, script=SUPER),
    )
    assert with_style(runs, False, False) == runs


def test_place_line_puts_scripts_smaller_and_off_the_baseline() -> None:
    placed, total = place_line((Run("10"), Run("-3", script=SUPER), Run("x", script=SUB)), width)
    assert [p.x for p in placed] == pytest.approx([0.0, 1.0, 1.0 + 2 * 0.5 * SCRIPT_SCALE])
    assert [p.rise for p in placed] == [0.0, SUPER_RISE_EM, -SUB_DROP_EM]
    assert [p.scale for p in placed] == [1.0, SCRIPT_SCALE, SCRIPT_SCALE]
    assert total == pytest.approx(1.0 + 3 * 0.5 * SCRIPT_SCALE)


def test_a_line_reaches_further_with_scripts() -> None:
    assert line_extent((Run("ab"),), 0.76, 0.24) == (0.76, 0.24)
    up, down = line_extent((Run("a"), Run("2", script=SUPER), Run("i", script=SUB)), 0.76, 0.24)
    assert up == pytest.approx(SUPER_RISE_EM + SCRIPT_SCALE * 0.76)
    assert down == pytest.approx(SUB_DROP_EM + SCRIPT_SCALE * 0.24)


def test_wrapping_breaks_between_words_and_keeps_formats() -> None:
    runs = runs_of(
        "IC50 of E. coli cells", (TextSpan(2, 4, script=SUB), TextSpan(8, 15, italic=True))
    )
    lines = wrap_runs(runs, 5.0, width)  # 10 characters a line
    assert ["".join(r.text for r in line) for line in lines] == ["IC50 of E.", "coli cells"]
    assert lines[0] == (Run("IC"), Run("50", script=SUB), Run(" of "), Run("E.", italic=True))
    assert lines[1] == (Run("coli ", italic=True), Run("cells"))


def test_a_word_too_wide_is_shortened() -> None:
    lines = wrap_runs((Run("Concentration", bold=True),), 3.0, width)
    assert lines == ((Run("Conc…", bold=True),),)


def test_white_space_becomes_single_spaces() -> None:
    # A space takes the format of the word before it (plain after a script).
    assert one_line((Run("  a  "), Run("b", bold=True), Run("   c"))) == (
        Run("a "),
        Run("b ", bold=True),
        Run("c"),
    )
    assert one_line((Run("x"), Run("2", script=SUPER), Run(" y"))) == (
        Run("x"),
        Run("2", script=SUPER),
        Run(" y"),
    )
    assert wrap_runs((Run("   "),), 10.0, width) == ()


@given(st.text(alphabet="ab ⁻µ", max_size=12), st.data())
def test_spans_and_runs_are_inverses(text: str, data: st.DataObject) -> None:
    cuts = sorted(set(data.draw(st.lists(st.integers(0, len(text)), max_size=6))))
    spans = []
    for start, end in zip(cuts[::2], cuts[1::2], strict=False):
        if start < end:
            spans.append(TextSpan(start, end, bold=data.draw(st.booleans()), italic=True))
    runs = runs_of(text, tuple(spans))
    again, merged = spans_of(runs)
    assert again == text
    assert runs_of(text, merged) == runs


def test_text_styles_give_each_element_its_size() -> None:
    spec = default_spec(replicate_table(), ChartFamily.XY)
    assert spec.title_pt == pytest.approx(spec.text_size * 1.2)
    assert spec.tick_pt == spec.axis_title_pt == spec.legend_pt == spec.text_size
    styles = TextStyles(tick_labels=TextStyle(8.0, bold=True), title=TextStyle(14.0))
    spec = ChartSpec(spec.table_id, spec.family, spec.variant, text_styles=styles)
    assert (spec.title_pt, spec.tick_pt) == (14.0, 8.0)
    assert spec.text_styles.of(TextElement.TICK_LABELS).bold
    with pytest.raises(ValueError, match="text size"):
        ChartSpec(spec.table_id, spec.family, spec.variant, text_styles=TextStyles(TextStyle(99)))


def test_formats_and_styles_round_trip_through_json() -> None:
    spec = default_spec(replicate_table(), ChartFamily.XY)
    spec = ChartSpec(
        spec.table_id,
        spec.family,
        spec.variant,
        spec.series,
        title="IC50",
        title_spans=(TextSpan(2, 4, bold=True, script=SUB),),
        y_axis=AxisSpec("10-3", title_spans=(TextSpan(2, 4, script=SUPER),)),
        text_styles=TextStyles(legend=TextStyle(None, italic=True)),
    )
    assert spec_from_json(spec_to_json(spec)) == spec
    data = spec_to_json(spec)
    data["title_spans"][0]["end"] = 9
    with pytest.raises(ValueError, match="within"):
        spec_from_json(data)


def test_typed_lines_break_only_where_a_break_was_typed() -> None:
    bold = Run("a\n\nb  c", bold=True)
    assert typed_lines((Run("\n"), bold, Run(" d\n "))) == (
        (Run("a", bold=True),),
        (),  # a blank line between two others stays
        (Run("b c ", bold=True), Run("d")),
    )
    assert typed_lines((Run(" \n "),)) == ()
