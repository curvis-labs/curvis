"""Legend labels: names typed for the entries of a graph's legend (SPEC.md, Graphs).

An entry of the legend is a :data:`LegendItem`: the series it stands for and its own name
(of a column, a replicate group or a category group). It stands for one series, or on a
grouped bar-family graph for every series of its colour. The graph stores the labels
(:class:`~curvis.charts.spec.LegendLabel`) apart from its series, so they are kept while
the graph is grouped another way and come back with the grouping they were typed for.

A label is shown only in the legend: tick labels, tooltips, results and the lists of the
dialogs keep the name in the table.

Pure functions, no Qt and no Matplotlib.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace

from curvis.charts.axes import is_grouped
from curvis.charts.richtext import Run, TextSpan, one_line, runs_of, spans_of
from curvis.charts.spec import ChartSpec, Grouping, LegendLabel

type LegendItem = tuple[tuple[str, ...], str]
"""(the series an entry of the legend stands for, the entry's own name)."""


def _grouping(spec: ChartSpec) -> Grouping:
    """The grouping ``spec`` is drawn with (a type that cannot be grouped ignores it)."""
    return spec.grouping if is_grouped(spec) else Grouping.NONE


def _owned(spec: ChartSpec, items: Sequence[LegendItem]) -> Iterator[tuple[int, LegendLabel]]:
    """Each label that counts for ``spec`` as it is drawn, with the index of its entry."""
    grouping = _grouping(spec)
    owner = {source: i for i, (sources, _name) in enumerate(items) for source in sources}
    for label in spec.legend_labels:
        if label.grouping is grouping:
            first = next((s for s in label.sources if s in owner), None)
            if first is not None:
                yield owner[first], label


def label_runs(spec: ChartSpec, items: Sequence[LegendItem]) -> list[tuple[Run, ...]]:
    """What the legend shows for each of ``items``: its label, or its own name."""
    shown: list[tuple[Run, ...]] = [(Run(name),) if name else () for _sources, name in items]
    labelled: set[int] = set()
    for index, label in _owned(spec, items):
        if index not in labelled:
            labelled.add(index)
            shown[index] = label.runs
    return shown


def with_legend_label(
    spec: ChartSpec,
    items: Sequence[LegendItem],
    index: int,
    text: str,
    spans: tuple[TextSpan, ...] = (),
) -> ChartSpec:
    """``spec`` with the entry ``items[index]`` labelled ``text``. A blank text, or the
    entry's own name without formatting, gives the entry its own name back."""
    sources, name = items[index]
    text, spans = spans_of(one_line(runs_of(text, spans)))
    old = [label for i, label in _owned(spec, items) if i == index]
    kept = tuple(label for label in spec.legend_labels if label not in old)
    if not text or (not spans and text == " ".join(name.split())):
        return replace(spec, legend_labels=kept)
    label = LegendLabel(sources, text, spans, _grouping(spec))
    return replace(spec, legend_labels=(*kept, label))


__all__ = ("LegendItem", "label_runs", "with_legend_label")
