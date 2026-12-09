"""Benchmark: Match style on 20 graphs (step 6.4), before redraw."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from curvis.charts.builder import default_spec
from curvis.charts.data import ChartData, compute, gather
from curvis.charts.matching import cached_data, plan_match
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Frame,
    Gridlines,
    Symbol,
)
from curvis.charts.style import ALL_PARTS, RangeMode, extract_style
from curvis.core import AddTable, Document, add_graph, match_graphs
from tests.bench.test_graph import big_table

MATCH_TARGET_S = 0.050
GRAPHS = 20


def _project() -> tuple[Document, ChartSpec, dict[str, ChartData | None]]:
    doc = Document()
    table = big_table()
    doc.execute(AddTable(table))
    kinds = [
        (ChartFamily.XY, ChartVariant.SCATTER),
        (ChartFamily.BAR, ChartVariant.BAR),
        (ChartFamily.BAR, ChartVariant.BOX),
    ]
    for i in range(GRAPHS + 1):
        family, variant = kinds[i % len(kinds)]
        doc.execute(add_graph(doc, replace(default_spec(table, family), variant=variant)))
    source = doc.graphs[0]
    source = replace(
        source,
        frame=Frame.BOX,
        y_axis=replace(source.y_axis, gridlines=Gridlines.MAJOR),
        series=tuple(replace(s, symbol=Symbol.DIAMOND) for s in source.series),
    )
    doc.graphs[0] = source
    # What the graph engine already holds for each graph.
    latest = {g.id: compute(gather(table, g, {})) for g in doc.graphs}
    return doc, source, latest


def test_match_style_of_20_graphs(benchmark: Any) -> None:
    """Match 20 graphs (XY, bar and box) to an XY graph, all parts, one range that fits
    all: plan, then one undoable command."""
    doc, source, latest = _project()
    tables = {t.id: t for t in doc.tables}
    targets = list(doc.graphs[1:])
    order = [g.id for g in doc.graphs]
    originals = {g.id: g for g in doc.graphs}

    def compute_for(spec: ChartSpec) -> ChartData | None:
        return compute(gather(tables[spec.table_id], spec, {}))

    def setup() -> None:
        if doc.graph(targets[0].id) != targets[0]:
            doc.undo()

    def match() -> None:
        style = extract_style(source, {})
        plan = plan_match(
            style,
            targets,
            tables,
            cached_data(latest, originals, compute_for),
            parts=ALL_PARTS,
            range_mode=RangeMode.FIT_ALL,
            source=source,
            order=order,
        )
        doc.execute(match_graphs(doc, plan.specs, "XY graph"))

    benchmark.pedantic(match, setup=setup, rounds=30, warmup_rounds=3)
    assert all(doc.graph(t.id).frame is Frame.BOX for t in targets)
    assert benchmark.stats.stats.min < MATCH_TARGET_S
