"""Links to calculated values: finding them again in a new result, never a wrong one, and
how they are written in a text."""

from __future__ import annotations

import copy
import functools
import math
from dataclasses import replace

import pytest

from curvis.analysis.anchored import (
    UNAVAILABLE,
    AnchoredValue,
    Found,
    LookedUp,
    Names,
    NumberStyle,
    ValueFormat,
    ValueRef,
    find,
    format_problem,
    label_of,
    look_up,
    place_of,
    ref_at,
    ref_from_json,
    sections,
    value_from_json,
    value_to_json,
    written,
)
from curvis.analysis.base import Analysis, types
from curvis.analysis.result import (
    Kind,
    PDisplay,
    Result,
    ResultColumn,
    ResultTable,
    Value,
)
from curvis.charts.spec import (
    VALUE_MARK,
    Annotation,
    AnnotationKind,
    ChartFamily,
    annotation_problem,
    spec_from_json,
    spec_to_json,
)
from curvis.compute.analysis_engine import analysis_job
from curvis.data import Table
from curvis.samples import SAMPLES
from tests.unit.charts_tables import column_table, linear_fit, sigmoid_table, two_way_table


def tables() -> list[Table]:
    built = [s.build().tables[0] for s in SAMPLES]
    return [*built, sigmoid_table(), two_way_table(), column_table()]


def run(table: Table, analysis: Analysis) -> Result:
    job = analysis_job(table, analysis)
    result = job.fn(*job.args)
    assert isinstance(result, Result)
    return result


@functools.cache
def example(type_id: str) -> tuple[Table, Analysis, Result] | None:
    """The analysis on the first table it runs on."""
    kind = next(t for t in types() if t.id == type_id)
    for table in tables():
        try:
            inputs = kind.default_inputs(table)
            analysis = Analysis(type_id, table.id, inputs, kind.default_params())
            return table, analysis, run(table, analysis)
        except Exception:  # not a table for this analysis
            continue
    return None


def cells(result: Result) -> list[tuple[int, int, int]]:
    """Every cell of the result tables that holds a number."""
    return [
        (s, r, c + section.first)
        for s, section in enumerate(sections(result))
        for r in range(len(section.cells))
        for c in range(len(section.columns))
        if section.found(r, c) is not None
    ]


def renamed(table: Table) -> Table:
    """``table`` with a new name for each column and group."""
    new = copy.deepcopy(table)
    for i, column in enumerate(new.columns):
        column.name = f"New {i}"
    groups = list(dict.fromkeys(g.name for g in new.replicate_groups))
    for group in new.replicate_groups:  # the same one in every category
        group.name = f"Group {chr(65 + groups.index(group.name))}"
    for i, category in enumerate(new.category_groups):
        category.name = f"Category {chr(65 + i)}"
    return new


IDS = [t.id for t in types()]


@pytest.mark.parametrize("type_id", IDS)
def test_every_number_of_every_analysis_is_found_again(type_id: str) -> None:
    made = example(type_id)
    if made is None:
        pytest.skip(f"{type_id} needs a table of its own")
    table, analysis, result = made
    names = Names.of(table, analysis)
    places = cells(result)
    assert places
    for place in places[:: max(1, len(places) // 60)]:
        ref = ref_at(analysis.id, result, names, *place)
        assert ref is not None
        assert place_of(ref, result, names) == place
        assert ref_from_json(value_to_json(AnchoredValue(ref))["ref"]) == ref


@pytest.mark.parametrize("type_id", IDS)
def test_renaming_never_gives_another_number(type_id: str) -> None:
    made = example(type_id)
    if made is None:
        pytest.skip(f"{type_id} needs a table of its own")
    table, analysis, result = made
    new_table = renamed(table)
    new = run(new_table, analysis)
    old_names, new_names = Names.of(table, analysis), Names.of(new_table, analysis)
    places = cells(result)
    kept = 0
    chosen = places[:: max(1, len(places) // 60)]
    for place in chosen:
        ref = ref_at(analysis.id, result, old_names, *place)
        assert ref is not None
        now = place_of(ref, new, new_names)
        assert now in (place, None)
        kept += now is not None
    assert kept == len(chosen)


def test_swapped_names_follow_the_data() -> None:
    table = sigmoid_table()
    analysis = linear_fit(table)
    result = run(table, analysis)
    names = Names.of(table, analysis)
    place = cells(result)[0]
    ref = ref_at(analysis.id, result, names, *place)
    assert ref is not None
    before = find(ref, result, names)
    swapped = copy.deepcopy(table)
    chosen = swapped.replicate_groups
    chosen[0].name, chosen[1].name = chosen[1].name, chosen[0].name
    now = run(swapped, analysis)
    assert find(ref, now, Names.of(swapped, analysis)) == before
    assert before is not None
    assert label_of(ref, Names.of(swapped, analysis)).endswith(f"({chosen[0].name})")


def small(rows: list[tuple[object, ...]]) -> Result:
    columns = (
        ResultColumn("Name", Kind.TEXT),
        ResultColumn("Mean"),
        ResultColumn("P", Kind.P_VALUE),
    )
    return Result("m", "s", tables=(ResultTable("T", columns, tuple(rows)),))  # type: ignore[arg-type]


def test_a_row_added_above_does_not_change_the_link() -> None:
    ref = ref_at("a", small([("x", 1.0, 0.5), ("y", 2.0, 0.6)]), Names(), 0, 1, 1)
    assert ref is not None
    assert find(ref, small([("new", 9.0, 0.1), ("x", 1.0, 0.5), ("y", 3.0, 0.6)]), Names()) == (
        Found(3.0)
    )
    assert find(ref, small([("x", 1.0, 0.5)]), Names()) is None


def test_rows_with_the_same_labels_are_counted_and_not_guessed() -> None:
    two = small([("x", 1.0, 0.5), ("x", 2.0, 0.6)])
    ref = ref_at("a", two, Names(), 0, 1, 1)
    assert ref is not None and (ref.nth, ref.of) == (1, 2)
    assert find(ref, two, Names()) == Found(2.0)
    three = small([("x", 1.0, 0.5), ("x", 2.0, 0.6), ("x", 3.0, 0.6)])
    assert find(ref, three, Names()) is None


def test_missing_values_and_texts_are_no_numbers() -> None:
    result = small([("x", None, math.nan), ("y", "(fixed)", 0.5)])
    assert ref_at("a", result, Names(), 0, 0, 0) is None
    assert ref_at("a", result, Names(), 0, 0, 1) is None
    assert ref_at("a", result, Names(), 0, 0, 2) is None
    assert ref_at("a", result, Names(), 0, 1, 1) is None
    assert ref_at("a", result, Names(), 0, 1, 2) is not None


@pytest.mark.parametrize(
    ("found", "form", "text"),
    [
        (Found(12.3456), ValueFormat(), "12.35"),
        (Found(0.0312, Kind.P_VALUE), ValueFormat(), "P = 0.0312"),
        (Found(0.00002, Kind.P_VALUE), ValueFormat(), "P < 0.001"),
        (Found(0.0312, Kind.P_VALUE), ValueFormat(NumberStyle.DECIMALS, 3), "0.031"),
        (Found(19.0, Kind.INTEGER), ValueFormat(), "19"),
        (Found(12.3456), ValueFormat(NumberStyle.SIGNIFICANT, 2), "12"),
        (Found(12.3456), ValueFormat(NumberStyle.DECIMALS, 1), "12.3"),
        (Found(12.3456), ValueFormat(NumberStyle.DECIMALS, 0), "12"),
        (Found(-0.001), ValueFormat(NumberStyle.DECIMALS, 1), "0.0"),
        (Found(math.inf), ValueFormat(), "∞"),
        (Found(0.0), ValueFormat(NumberStyle.SCIENTIFIC, 2), "0"),
    ],
)
def test_how_a_value_is_written(found: Found, form: ValueFormat, text: str) -> None:
    assert written(found, form).replace("−", "-") == text.replace("−", "-")


def test_scientific_and_the_p_value_setting() -> None:
    assert written(Found(1234.5), ValueFormat(NumberStyle.SCIENTIFIC, 3)) == "1.23 × 10³"
    exact = written(Found(0.00002, Kind.P_VALUE), display=PDisplay.EXACT)
    assert exact.startswith("P = ") and "<" not in exact


def test_digits_are_checked() -> None:
    assert format_problem(ValueFormat(NumberStyle.DECIMALS, 0)) is None
    assert format_problem(ValueFormat(NumberStyle.SIGNIFICANT, 0)) is not None
    assert format_problem(ValueFormat(NumberStyle.DECIMALS, 11)) is not None


REF = ValueRef("a", None, ("Km",))
OTHER = ValueRef("a", None, ("Vmax",))


def values(km: float | None) -> LookedUp:
    shown = (Value("Km", km), Value("Vmax", 80.0)) if km is not None else (Value("Vmax", 80.0),)
    return look_up([REF, OTHER], {"a": Result("m", "s", values=shown)}, lambda _a: Names())


def test_a_text_shows_what_the_value_is_now() -> None:
    text = Annotation(
        AnnotationKind.TEXT,
        0,
        0,
        text=f"Km {VALUE_MARK}, Vmax {VALUE_MARK}",
        inserted=(AnchoredValue(REF), AnchoredValue(OTHER)),
    )
    assert annotation_problem(text) is None
    assert text.shown_text == f"Km {UNAVAILABLE}, Vmax {UNAVAILABLE}"
    now = text.looked_up(values(12.5))
    assert now.shown_text == "Km 12.50, Vmax 80.00"
    assert now == text  # what it shows is not a change of the annotation
    assert now.looked_up(values(None)).shown_text == "Km ?, Vmax 80.00"
    assert annotation_problem(replace(text, inserted=())) is not None


def test_a_line_and_a_band_follow_values() -> None:
    line = Annotation(AnnotationKind.X_LINE, 3.0, 0.0).with_link(0, AnchoredValue(REF))
    assert annotation_problem(line) is None
    now = line.looked_up(values(12.3456789))
    assert now.values == (12.3456789,) and not now.lost
    assert now.looked_up(values(None)).lost
    assert now.looked_up(values(math.inf)).lost
    assert now.with_link(0, None).links == ()
    band = Annotation(AnnotationKind.Y_BAND, 0.0, 1.0, 0.0, 2.0).with_link(1, AnchoredValue(OTHER))
    assert sorted(band.looked_up(values(1.0)).values) == [1.0, 80.0]
    arrow = Annotation(AnnotationKind.ARROW, 0, 0, 1, 1)
    assert annotation_problem(replace(arrow, links=(AnchoredValue(REF),))) is not None


def test_links_are_saved() -> None:
    value = AnchoredValue(REF, ValueFormat(NumberStyle.DECIMALS, 2), "1.00")
    read = value_from_json(value_to_json(value))
    assert read == value and read.shown == "1.00"
    for broken in ({}, {"ref": {}}, {**value_to_json(value), "style": "roman"}):
        with pytest.raises(ValueError):
            value_from_json(broken)


def test_a_graph_with_links_is_saved() -> None:
    from curvis.charts.builder import default_spec

    spec = default_spec(sigmoid_table(), ChartFamily.XY)
    line = Annotation(AnnotationKind.X_LINE, 3.0, 0.0).with_link(0, AnchoredValue(REF))
    text = Annotation(AnnotationKind.TEXT, 0, 0, text=VALUE_MARK, inserted=(AnchoredValue(OTHER),))
    spec = replace(spec, annotations=(line, text))
    assert spec_from_json(spec_to_json(spec)) == spec
    assert spec.value_refs == (REF, OTHER)
