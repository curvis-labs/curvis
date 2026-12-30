"""Commands for analyses: add, change and remove an analysis definition.

The commands store only the definition (type, source table, inputs, parameters). The
results are derived: the analysis engine (:mod:`curvis.compute.analysis_engine`)
computes them after the command and again whenever the inputs change.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING

import numpy as np

from curvis.analysis.base import Analysis
from curvis.core.commands import (
    FROM_ANOTHER_PROJECT,
    AddColumn,
    Command,
    CommandError,
    CommandGroup,
)
from curvis.data.column import Column
from curvis.data.layout import full_names
from curvis.data.names import unique_name
from curvis.data.roles import ColumnRole

if TYPE_CHECKING:
    from curvis.analysis.result import InterpolatedSeries
    from curvis.charts.spec import ChartSpec
    from curvis.core.constants import ProjectConstant
    from curvis.core.document import Document


class SetAnalysis(Command):
    """Store ``analysis`` (adding it, or replacing the one with the same id).

    With ``remove=True`` the analysis with that id is removed instead.
    """

    def __init__(self, analysis: Analysis, summary: str, remove: bool = False) -> None:
        self.analysis = analysis
        self.remove = remove
        self._summary = summary
        self._old: Analysis | None = None
        self._at = 0

    def do(self, doc: Document) -> None:
        new = self.analysis
        index = next((i for i, a in enumerate(doc.analyses) if a.id == new.id), None)
        if self.remove:
            if index is None:
                raise CommandError("There is no such analysis.")
        else:
            _check_analysis(doc, new)
        self._old = doc.analyses[index] if index is not None else None
        analyses = list(doc.analyses)
        if self.remove:
            assert index is not None
            del analyses[index]
        elif index is None:
            analyses.append(new)
        else:
            analyses[index] = new
        self._at = index if index is not None else len(analyses) - 1
        doc.analyses = analyses

    def undo(self, doc: Document) -> None:
        analyses = list(doc.analyses)
        if self._old is None:
            del analyses[self._at]
        elif self.remove:
            analyses.insert(self._at, self._old)
        else:
            analyses[self._at] = self._old
        doc.analyses = analyses

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (self.analysis.id,)


INTERPOLATED_X = "Interpolated X"
IN_SAMPLE = "Interpolated X in the sample"
"""The name for values that are multiplied by the dilution factor."""


def write_interpolated(
    doc: Document, table_id: str, series: Sequence[InterpolatedSeries]
) -> CommandGroup:
    """Add a column at the end of the table for each of ``series``, with the interpolated X
    in the unknowns' rows. The values are plain numbers: they do not follow the fit.

    The columns have the role X, so they are no new series, and an analysis or graph keeps
    using the table's own X column, which comes first."""
    written = [s for s in series if any(not math.isnan(x) for x in s.x)]
    if not written:
        raise CommandError("There is no interpolated X to write.")
    try:
        table = doc.table(table_id)
    except KeyError:
        raise CommandError("The table of this analysis is gone.") from None
    unit = next((c.unit for c in table.columns if c.role is ColumnRole.X), "")
    taken = full_names(table)
    commands: list[Command] = []
    for s in written:
        values = np.full(table.n_rows, np.nan)
        values[list(s.rows)] = s.x
        name = IN_SAMPLE if s.in_sample else INTERPOLATED_X
        if len(series) > 1:
            name += f" ({s.name})"
        name = unique_name(name, taken)
        taken.append(name)
        commands.append(AddColumn(table_id, Column.new(name, ColumnRole.X, values, unit=unit)))
    return CommandGroup("Write interpolated X to the table", commands)


def _check_analysis(doc: Document, analysis: Analysis) -> None:
    if doc.linked_of(analysis.table_id) is not None:
        raise CommandError(FROM_ANOTHER_PROJECT)
    try:
        table = doc.table(analysis.table_id)
    except KeyError:
        raise CommandError("The table of this analysis is gone.") from None
    try:
        kind = analysis.analysis_type
    except KeyError:
        raise CommandError(f"There is no analysis of type {analysis.type!r}.") from None
    if not isinstance(analysis.params, kind.params_type):
        raise CommandError(f"The parameters do not belong to {kind.name}.")
    problem = kind.check(table, analysis.inputs, analysis.params)
    if problem is not None:
        raise CommandError(problem)


def add_analysis(doc: Document, analysis: Analysis) -> Command:
    """A command that adds ``analysis`` to the document."""
    try:
        name = analysis.title
        table = doc.table(analysis.table_id).name
    except KeyError:
        name, table = "analysis", "?"
    return SetAnalysis(analysis, f"Analyze '{table}': {name.lower()}")


def edit_analysis(doc: Document, analysis: Analysis) -> Command:
    """A command that replaces the analysis with ``analysis.id`` by ``analysis``."""
    try:
        doc.analysis(analysis.id)
    except KeyError:
        raise CommandError("There is no such analysis.") from None
    try:
        name = analysis.title
    except KeyError:
        name = "analysis"
    return SetAnalysis(analysis, f"Edit analysis ({name.lower()})")


def remove_analysis(doc: Document, analysis_id: str) -> Command:
    """A command that removes the analysis ``analysis_id``, and its fitted curves and
    comparison brackets from the graphs that show them, as one undo step."""
    from dataclasses import replace

    from curvis.core.commands import CommandGroup
    from curvis.core.graph_commands import SetGraph

    try:
        analysis = doc.analysis(analysis_id)
    except KeyError:
        raise CommandError("There is no such analysis.") from None
    try:
        name = analysis.title
    except KeyError:
        name = "analysis"
    summary = f"Delete analysis ({name.lower()})"
    command: Command = SetAnalysis(analysis, summary, remove=True)
    overlaid = overlaid_on(doc, analysis_id)
    drawing = drawn_by(doc, analysis_id)
    comparing = compared_on(doc, analysis_id)
    if not overlaid and not drawing and not comparing:
        return command
    graphs: list[Command] = [
        SetGraph(
            replace(g, overlays=tuple(o for o in g.overlays if o.analysis_id != analysis_id)),
            "Remove fit",
        )
        for g in overlaid
    ]
    graphs += [SetGraph(replace(g, comparisons=None), "Remove comparisons") for g in comparing]
    graphs += [SetGraph(g, f"Delete {drawn_kind(g)}", remove=True) for g in drawing]
    return CommandGroup(summary, [*graphs, command])


def overlaid_on(doc: Document, analysis_id: str) -> list[ChartSpec]:
    """The graphs that draw the fitted curves of ``analysis_id``."""
    return [g for g in doc.graphs if any(o.analysis_id == analysis_id for o in g.overlays)]


def compared_on(doc: Document, analysis_id: str) -> list[ChartSpec]:
    """The graphs that show the comparisons of ``analysis_id`` as brackets."""
    return [
        g
        for g in doc.graphs
        if g.comparisons is not None and g.comparisons.analysis_id == analysis_id
    ]


def anchored_on(doc: Document, analysis_ids: Collection[str]) -> list[ChartSpec]:
    """The graphs whose annotations take values from the analyses ``analysis_ids``."""
    return [g for g in doc.graphs if any(r.analysis_id in analysis_ids for r in g.value_refs)]


def constants_on(doc: Document, analysis_ids: Collection[str]) -> list[ProjectConstant]:
    """The project constants that take their value from the analyses ``analysis_ids``."""
    return [c for c in doc.constants if c.link and c.link.analysis_id in analysis_ids]


def drawn_by(doc: Document, analysis_id: str) -> list[ChartSpec]:
    """The graphs that draw the results of ``analysis_id`` (interaction graphs,
    residual plots and correlation matrices)."""
    return [g for g in doc.graphs if g.analysis_id == analysis_id]


def drawn_kind(graph: ChartSpec) -> str:
    """What a graph drawn from an analysis is: "interaction graph", "residual plot" or
    "heat map"."""
    from curvis.charts.spec import ChartVariant

    return {
        ChartVariant.RESIDUALS: "residual plot",
        ChartVariant.CORRELATION_MATRIX: "heat map",
    }.get(graph.variant, "interaction graph")
