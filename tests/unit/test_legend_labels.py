"""Names typed for entries of the legend: what they apply to, and that they outlive a
renamed or deleted column, another grouping and another graph type (step 10.2)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from curvis.charts.builder import (
    default_spec,
    graph_series_names,
    legend_items,
    with_grouping,
    with_variant,
)
from curvis.charts.data import compute, gather
from curvis.charts.legend import LegendPlace, graph_layout, legend_names, outside_legend
from curvis.charts.legend_labels import with_legend_label
from curvis.charts.richtext import Run, Script, TextSpan, plain_text, runs_of
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Grouping,
    LegendLabel,
    spec_from_json,
    spec_to_json,
)
from curvis.charts.style import StylePart, apply_style, extract_style
from curvis.core import CommandError, Document, RenameColumn, add_graph, set_legend_label
from curvis.data import Table
from tests.unit.charts_tables import column_table, spectra_table, two_way_table

ITALIC = (TextSpan(0, len("E. coli"), italic=True),)


def shown(spec: ChartSpec, table: Table, **options: Any) -> list[str]:
    data = compute(gather(table, spec, {}))
    return [plain_text(runs) for runs in legend_names(spec, data, **options)]


def labelled(spec: ChartSpec, table: Table, index: int, text: str, *spans: TextSpan) -> ChartSpec:
    return with_legend_label(spec, legend_items(spec, table), index, text, spans)


def xy() -> tuple[ChartSpec, Table]:
    table = spectra_table(("a", "b", "c"))
    return default_spec(table, ChartFamily.XY), table


def grouped(by: Grouping) -> tuple[ChartSpec, Table]:
    table = two_way_table()
    spec = replace(default_spec(table, ChartFamily.BAR), show_legend=True)
    return with_grouping(spec, by, table), table


def test_a_label_replaces_the_name_in_the_legend_only() -> None:
    spec, table = xy()
    new = labelled(spec, table, 1, "E. coli WT", *ITALIC)
    assert shown(new, table) == ["a", "E. coli WT", "c"]
    data = compute(gather(table, new, {}))
    assert legend_names(new, data)[1] == (Run("E. coli ", italic=True), Run("WT"))
    assert [s.name for s in data.xy] == ["a", "b", "c"]
    assert list(graph_series_names(table, new).values()) == ["a", "b", "c"]


@pytest.mark.parametrize("text", ["", "   ", "b", " b "])
def test_a_blank_label_or_the_name_itself_gives_the_name_back(text: str) -> None:
    spec, table = xy()
    new = labelled(labelled(spec, table, 1, "Drug"), table, 1, text)
    assert new.legend_labels == ()
    assert shown(new, table) == ["a", "b", "c"]


def test_the_name_itself_can_be_formatted() -> None:
    spec, table = xy()
    new = labelled(spec, table, 1, "b", TextSpan(0, 1, bold=True))
    assert len(new.legend_labels) == 1


def test_white_space_is_tidied_with_its_formats() -> None:
    spec, table = xy()
    new = labelled(spec, table, 0, "  IC 50 ", TextSpan(5, 7, script=Script.SUB))
    (label,) = new.legend_labels
    assert label.text == "IC 50"
    assert label.runs == (Run("IC "), Run("50", script=Script.SUB))


def test_a_label_survives_renaming_its_column() -> None:
    spec, table = xy()
    doc = Document(tables=[table])
    doc.execute(add_graph(doc, spec))
    source = spec.series[1].source
    doc.execute(set_legend_label(doc, spec.id, source, "Drug A"))
    doc.execute(RenameColumn(table.id, source, "renamed"))
    assert shown(doc.graph(spec.id), doc.table(table.id)) == ["a", "Drug A", "c"]
    doc.execute(set_legend_label(doc, spec.id, source, ""))
    assert shown(doc.graph(spec.id), doc.table(table.id)) == ["a", "renamed", "c"]


def test_the_command_says_what_changed_and_can_be_undone() -> None:
    spec, table = xy()
    doc = Document(tables=[table])
    doc.execute(add_graph(doc, spec))
    source = spec.series[0].source
    doc.execute(set_legend_label(doc, spec.id, source, "E. coli"))
    assert doc.change_log.entries[-1].summary == "Change legend label 'a' to 'E. coli'"
    doc.execute(set_legend_label(doc, spec.id, source, "E. coli", ITALIC))
    assert doc.change_log.entries[-1].summary == "Format legend label 'E. coli'"
    with pytest.raises(CommandError, match="already has"):
        set_legend_label(doc, spec.id, source, "E. coli ", ITALIC)
    with pytest.raises(CommandError, match="no such series"):
        set_legend_label(doc, spec.id, "nope", "x")
    with pytest.raises(CommandError, match="no such graph"):
        set_legend_label(doc, "nope", source, "x")
    doc.undo()
    doc.undo()
    assert doc.graph(spec.id) == spec


def test_a_grouped_graph_labels_the_series_of_a_colour_together() -> None:
    spec, table = grouped(Grouping.BY_SERIES)
    assert shown(spec, table) == ["Male", "Female"]
    new = labelled(spec, table, 0, "XY mice")
    assert shown(new, table) == ["XY mice", "Female"]
    # The label stays when the first series it was typed for is gone.
    first = new.legend_labels[0].sources[0]
    fewer = replace(new, series=tuple(s for s in new.series if s.source != first))
    assert shown(fewer, table) == ["XY mice", "Female"]
    # Labelling again replaces it, though the entry has fewer series now.
    again = labelled(fewer, table, 0, "Males")
    assert [label.text for label in again.legend_labels] == ["Males"]


def test_a_label_counts_for_its_grouping_and_comes_back_with_it() -> None:
    spec, table = grouped(Grouping.BY_SERIES)
    new = labelled(spec, table, 0, "XY mice")
    other = with_grouping(new, Grouping.BY_CATEGORY, table)
    assert "XY mice" not in shown(other, table)
    both = labelled(other, table, 0, "Vehicle")
    assert shown(both, table)[0] == "Vehicle"
    back = with_grouping(both, Grouping.BY_SERIES, table)
    assert shown(back, table) == ["XY mice", "Female"]
    # A column scatter cannot be grouped: every series has its own entry.
    scatter = with_variant(back, ChartVariant.COLUMN_SCATTER, table)
    assert "XY mice" not in shown(replace(scatter, show_legend=True), table)
    assert shown(with_variant(scatter, ChartVariant.BAR, table), table) == ["XY mice", "Female"]


def test_a_label_survives_another_graph_type() -> None:
    table = column_table()
    spec = replace(default_spec(table, ChartFamily.BAR), show_legend=True)
    new = labelled(spec, table, 0, "Vehicle")
    for variant in (ChartVariant.BOX, ChartVariant.HISTOGRAM, ChartVariant.QQ_PLOT):
        changed = replace(with_variant(new, variant, table), show_legend=True)
        assert shown(changed, table)[0] == "Vehicle", variant


def test_match_style_leaves_labels_alone() -> None:
    spec, table = xy()
    source = labelled(spec, table, 0, "From")
    target = labelled(replace(default_spec(table, ChartFamily.XY)), table, 2, "Mine")
    names = graph_series_names(table, spec)
    style = extract_style(source, names)
    assert [s.name for s in style.series] == ["a", "b", "c"]
    result = apply_style(target, style, set(StylePart), names)
    assert result.spec.legend_labels == target.legend_labels


def test_labels_are_saved() -> None:
    spec, table = grouped(Grouping.BY_SERIES)
    new = labelled(spec, table, 0, "E. coli", *ITALIC)
    assert spec_from_json(spec_to_json(new)) == new
    old = spec_to_json(new)
    del old["legend_labels"]
    assert spec_from_json(old).legend_labels == ()


@pytest.mark.parametrize(
    "label",
    [LegendLabel((), "x"), LegendLabel(("a",), " "), LegendLabel(("a",), "x", (TextSpan(0, 5),))],
)
def test_a_wrong_label_is_refused(label: LegendLabel) -> None:
    spec, _table = xy()
    with pytest.raises(ValueError, match=r"legend label|formatted part"):
        replace(spec, legend_labels=(label,))


def test_a_shortened_label_keeps_its_formats() -> None:
    spec, _table = xy()
    text = "E. coli grown for a very long time at 37 degrees in medium with 10-3 M cisplatin"
    at = text.index("-3")
    runs = runs_of(text, (*ITALIC, TextSpan(at, at + 2, script=Script.SUPER)))
    legend = outside_legend(spec, [runs])
    assert legend.place is LegendPlace.BELOW
    (entry,) = legend.entries
    assert "…" in legend.names[0] and len(legend.names[0]) < len(text)
    assert entry[0] == Run("E. coli", italic=True)
    assert Run("-3", script=Script.SUPER) in entry


def test_a_long_label_makes_the_room_it_needs() -> None:
    spec, table = xy()
    new = labelled(spec, table, 0, "A label much longer than the name of its column in the table")
    data = compute(gather(table, new, {}))
    _layout, before = graph_layout(spec, data, legend_names(spec, data))
    _layout, after = graph_layout(new, data, legend_names(new, data))
    assert before is not None and before.place is LegendPlace.RIGHT
    assert after is not None and after.place is LegendPlace.BELOW
