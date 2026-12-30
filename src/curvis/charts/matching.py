"""Plan a *Match style*: the specs the ticked graphs get, and what the dialog says.

:func:`plan_match` applies a style (:mod:`curvis.charts.style`) to each ticked graph,
sets the axis ranges the dialog asks for, and collects what was skipped. It reads the
plot data the graphs already have (the graph engine's), so matching recomputes nothing
unless *One range that fits all* meets a graph whose plot data the style changes (a
new error-bar type or scale).

No Qt here.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from curvis.charts.axes import axes_layout
from curvis.charts.builder import error_column_of, graph_series_names
from curvis.charts.data import ChartData, data_key
from curvis.charts.spec import ChartFamily, ChartSpec, Scale
from curvis.charts.style import (
    SKIP_REASONS,
    GraphStyle,
    Matched,
    Range,
    RangeMode,
    StylePart,
    apply_style,
    axis_key,
    axis_ranges,
    fit_all_range,
    number_axes,
    with_ranges,
)
from curvis.data import Table

type DataFor = Callable[[ChartSpec], ChartData | None]
"""The plot data of a spec (None: unknown)."""


@dataclass(frozen=True)
class MatchPlan:
    """What *Match* would do."""

    matched: dict[str, Matched]
    """By graph id: each ticked graph matched."""
    specs: tuple[ChartSpec, ...]
    """Every spec that changes (the ticked graphs, and the source graph's range with *One
    range that fits all*), in the document's order."""
    skipped: dict[str, tuple[str, ...]]
    """By graph id: what was skipped on it."""


def drawn_ranges(spec: ChartSpec, data: ChartData | None) -> dict[str, tuple[float, float]]:
    """The range each number axis of ``spec`` shows with ``data``, by role, in data
    units (empty without data)."""
    if data is None:
        return {}
    layout = axes_layout(spec, data)
    found: dict[str, tuple[float, float]] = {}
    for role in number_axes(spec):
        key = axis_key(spec, role)
        drawn = {"x_axis": layout.x, "y_axis": layout.y, "y2_axis": layout.y2}[key]
        if drawn is None:  # pragma: no cover - number_axes lists it only when it is drawn
            continue
        low, high = drawn.low, drawn.high
        if getattr(spec, key).scale is Scale.LOG:
            low, high = 10.0**low, 10.0**high
        if math.isfinite(low) and math.isfinite(high) and low < high:
            found[role] = (low, high)
    return found


def _auto_ranges(spec: ChartSpec, data: ChartData | None) -> dict[str, tuple[float, float]]:
    """The ranges Auto gives ``spec`` (its typed ranges left out)."""
    cleared, _ = with_ranges(spec, {role: (None, None) for role in number_axes(spec)})
    return drawn_ranges(cleared, data)


def error_columns(table: Table | None, spec: ChartSpec) -> set[str]:
    """The sources of ``spec`` that have an Error column in ``table``."""
    if table is None:
        return set()
    ids = {c.id for c in table.columns}
    return {
        s.source
        for s in spec.series
        if s.source in ids and error_column_of(table, s.source) is not None
    }


def plan_match(
    style: GraphStyle,
    targets: Sequence[ChartSpec],
    tables: Mapping[str, Table],
    data: DataFor,
    *,
    parts: Collection[StylePart],
    range_mode: RangeMode = RangeMode.KEEP,
    source: ChartSpec | None = None,
    order: Sequence[str] = (),
) -> MatchPlan:
    """Match ``targets`` to ``style`` (taken from ``source``, a graph, or a saved style
    when None). ``data`` gives a spec's plot data: the graph engine's latest when the
    spec draws the same data, else computed. ``order`` is the document's graph ids, to
    list the changed specs in."""
    matched: dict[str, Matched] = {}
    skipped: dict[str, list[str]] = {}
    for target in targets:
        table = tables.get(target.table_id)
        names = graph_series_names(table, target) if table is not None else {}
        result = apply_style(
            target,
            style,
            parts,
            names,
            drawn=drawn_ranges(target, data(target)),
            error_columns=error_columns(table, target),
        )
        matched[target.id] = result
        skipped[target.id] = list(result.skipped)
    changed: dict[str, ChartSpec] = {t.id: matched[t.id].spec for t in targets}
    if range_mode is RangeMode.SOURCE and source is not None:
        ranges = axis_ranges(source)
        for target in targets:
            spec, notes = with_ranges(_with_middle(changed[target.id], source), ranges)
            changed[target.id] = spec
            skipped[target.id] += notes
    elif range_mode is RangeMode.FIT_ALL:
        group = [changed[t.id] for t in targets]
        if source is not None:
            group.append(source)
        # The same value has the same colour on all only around one middle.
        first = source if source is not None else group[0]
        group = [_with_middle(spec, first) for spec in group]
        fitted = _fit_all(group, data)
        for spec in group:
            new, notes = with_ranges(spec, fitted)
            if spec.id in changed:
                changed[spec.id] = new
                skipped[spec.id] += notes
            elif new != source:
                changed[spec.id] = new
    for graph_id, spec in changed.items():
        if graph_id in matched:
            matched[graph_id] = replace(matched[graph_id], spec=spec)
    rank = {graph_id: i for i, graph_id in enumerate(order)}
    specs = sorted(changed.values(), key=lambda s: rank.get(s.id, len(rank)))
    return MatchPlan(
        matched,
        tuple(specs),
        {k: tuple(dict.fromkeys(v)) for k, v in skipped.items()},
    )


def _with_middle(spec: ChartSpec, like: ChartSpec) -> ChartSpec:
    """``spec`` with the middle of the colours of ``like``, if both are heat maps with a
    diverging colour scale."""
    if ChartFamily.HEAT_MAP is spec.family is like.family and (
        spec.heat_map.diverging and like.heat_map.diverging
    ):
        return replace(spec, heat_map=replace(spec.heat_map, middle=like.heat_map.middle))
    return spec


def _fit_all(specs: Sequence[ChartSpec], data: DataFor) -> dict[str, Range]:
    """One range per role that holds what Auto shows on each of ``specs``."""
    found: dict[str, list[tuple[float, float]]] = {}
    scales: dict[str, set[Scale]] = {}
    for spec in specs:
        for role, drawn in _auto_ranges(spec, data(spec)).items():
            found.setdefault(role, []).append(drawn)
            scales.setdefault(role, set()).add(getattr(spec, axis_key(spec, role)).scale)
    fitted: dict[str, Range] = {}
    for role, ranges in found.items():
        log = scales[role] == {Scale.LOG}
        joined = fit_all_range(ranges, log=log)
        if joined is not None:
            fitted[role] = joined
    return fitted


def cached_data(
    latest: Mapping[str, ChartData],
    originals: Mapping[str, ChartSpec],
    compute_for: Callable[[ChartSpec], ChartData | None] | None = None,
) -> DataFor:
    """A :data:`DataFor` that gives the graph engine's ``latest`` data while a spec draws
    the same data as its graph in ``originals``, else ``compute_for`` (if any)."""

    def get(spec: ChartSpec) -> ChartData | None:
        original = originals.get(spec.id)
        found = latest.get(spec.id)
        if found is not None and original is not None and data_key(original) == data_key(spec):
            return found
        return compute_for(spec) if compute_for is not None else found

    return get


def feedback(plan: MatchPlan, names: Mapping[str, str]) -> str:
    """The Match style dialog's feedback line: "3 graphs will change. Error bands are
    skipped on Box graph 1, which has none." (``names`` by graph id)."""
    n = len(plan.specs)
    if n == 0:
        head = "The ticked graphs already look like this."
    else:
        head = f"{n} graph{'' if n == 1 else 's'} will change."
    by_part: dict[str, list[str]] = {}
    for graph_id, notes in plan.skipped.items():
        for note in notes:
            by_part.setdefault(note, []).append(names.get(graph_id, "a graph"))
    sentences = [head]
    for note, graphs in by_part.items():
        verb = "is" if note.startswith(("A ", "An ")) else "are"
        where = _join(graphs)
        reason = SKIP_REASONS.get(note, "")
        if len(graphs) > 1:
            reason = reason.replace("which has", "which have").replace("its range", "their range")
            reason = reason.replace("which does", "which do")
            reason = reason.replace("which shows", "which show")
        sentences.append(f"{note} {verb} skipped on {where}" + (f", {reason}." if reason else "."))
    return " ".join(sentences)


def _join(items: Sequence[str]) -> str:
    if len(items) > 3:
        return f"{items[0]}, {items[1]} and {len(items) - 2} more"
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]
