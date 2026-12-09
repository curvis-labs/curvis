"""Matching real graphs of a project, and the commands for saved styles (step 6.4)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from curvis.charts.builder import default_spec
from curvis.charts.data import compute, gather
from curvis.charts.matching import cached_data, feedback, plan_match
from curvis.charts.spec import (
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBarStyle,
    ErrorDisplay,
    Frame,
    Gridlines,
    Symbol,
)
from curvis.charts.style import ALL_PARTS, RangeMode, extract_style
from curvis.core import (
    CommandError,
    Document,
    add_graph,
    edit_style,
    match_graphs,
    remove_style,
    rename_style,
    save_style,
)
from tests.unit.charts_tables import replicate_table


def project() -> tuple[Document, ChartSpec, ChartSpec, ChartSpec]:
    table = replicate_table()
    doc = Document(tables=[table])
    xy = default_spec(table, ChartFamily.XY)
    bar = default_spec(table, ChartFamily.BAR)
    box = replace(default_spec(table, ChartFamily.BAR), variant=ChartVariant.BOX)
    for spec in (xy, bar, box):
        doc.execute(add_graph(doc, spec))
    return doc, xy, bar, box


def data_for(doc: Document):  # type: ignore[no-untyped-def]
    def compute_for(spec: ChartSpec):  # type: ignore[no-untyped-def]
        return compute(gather(doc.table(spec.table_id), spec, {}))

    latest = {g.id: compute_for(g) for g in doc.graphs}
    return cached_data(latest, {g.id: g for g in doc.graphs}, compute_for)


def test_match_is_one_undo_step_and_keeps_the_data() -> None:
    doc, xy, bar, box = project()
    band = ErrorBarStyle(show_as=ErrorDisplay.BAND)
    source = replace(
        xy,
        frame=Frame.BOX,
        y_axis=replace(xy.y_axis, gridlines=Gridlines.MAJOR),
        series=tuple(replace(s, symbol=Symbol.DIAMOND, error_style=band) for s in xy.series),
    )
    doc.graphs[0] = source
    style = extract_style(source, {})
    tables = {t.id: t for t in doc.tables}
    plan = plan_match(
        style,
        [bar, box],
        tables,
        data_for(doc),
        parts=ALL_PARTS,
        source=source,
        order=[g.id for g in doc.graphs],
    )
    assert [s.id for s in plan.specs] == [bar.id, box.id]
    for spec in plan.specs:
        assert spec.frame is Frame.BOX and spec.y_axis.gridlines is Gridlines.MAJOR
        assert all(s.error_style.show_as is ErrorDisplay.BARS for s in spec.series)
    line = feedback(plan, {bar.id: "Bar graph", box.id: "Bar graph 2"})
    assert line == (
        "2 graphs will change. Error bands are skipped on Bar graph and Bar graph 2, "
        "which have none."
    )
    before = list(doc.graphs)
    doc.execute(match_graphs(doc, plan.specs, "XY graph"))
    assert doc.change_log.entries[-1].summary == "Match style of 2 graphs to XY graph"
    assert doc.graph(bar.id).frame is Frame.BOX
    doc.undo()
    assert doc.graphs == before


def test_one_range_fits_every_graph_and_the_source() -> None:
    doc, _xy, bar, box = project()
    tables = {t.id: t for t in doc.tables}
    style = extract_style(bar, {})
    plan = plan_match(
        style,
        [box],
        tables,
        data_for(doc),
        parts=ALL_PARTS,
        range_mode=RangeMode.FIT_ALL,
        source=bar,
        order=[g.id for g in doc.graphs],
    )
    ranges = {(s.y_axis.minimum, s.y_axis.maximum) for s in plan.specs}
    assert {s.id for s in plan.specs} == {bar.id, box.id}
    assert len(ranges) == 1
    low, high = ranges.pop()
    assert low is not None and high is not None and low <= 0 < high
    # each graph's data fits
    data = data_for(doc)
    for spec in (bar, box):
        boxes = [c.box for c in data(spec).categories]
        assert low <= min(b.min for b in boxes) and max(b.max for b in boxes) <= high


def test_same_as_the_source_copies_the_typed_range() -> None:
    doc, _xy, bar, box = project()
    source = replace(bar, y_axis=AxisSpec(minimum=0.0, maximum=50.0))
    plan = plan_match(
        extract_style(source, {}),
        [box],
        {t.id: t for t in doc.tables},
        data_for(doc),
        parts=ALL_PARTS,
        range_mode=RangeMode.SOURCE,
        source=source,
    )
    (spec,) = plan.specs
    assert (spec.y_axis.minimum, spec.y_axis.maximum) == (0.0, 50.0)


def test_matching_nothing_new_is_refused() -> None:
    doc, xy, *_ = project()
    with pytest.raises(CommandError):
        match_graphs(doc, [xy], "XY graph")


def test_project_styles_save_rename_edit_delete_and_undo() -> None:
    doc, xy, bar, _ = project()
    doc.execute(save_style(doc, "Lab figures", extract_style(xy, {})))
    (saved,) = doc.styles
    assert doc.change_log.entries[-1].summary == "Save style 'Lab figures'"
    doc.execute(save_style(doc, "lab FIGURES", extract_style(bar, {})))
    assert len(doc.styles) == 1 and doc.styles[0].id == saved.id  # replaced
    assert doc.styles[0].style == extract_style(bar, {})
    doc.undo()
    assert doc.styles == [saved]
    doc.execute(rename_style(doc, saved.id, "Poster"))
    assert doc.styles[0].name == "Poster"
    doc.execute(save_style(doc, "Other", extract_style(bar, {})))
    with pytest.raises(CommandError, match="already a style"):
        rename_style(doc, saved.id, "other")
    doc.execute(edit_style(doc, saved.id, replace(saved.style, text_size=14.0)))
    assert doc.style(saved.id).style.text_size == 14.0
    doc.execute(remove_style(doc, saved.id))
    assert [s.name for s in doc.styles] == ["Other"]
    doc.undo()
    assert [s.name for s in doc.styles] == ["Poster", "Other"]
    with pytest.raises(CommandError):
        save_style(doc, "   ", extract_style(xy, {}))
