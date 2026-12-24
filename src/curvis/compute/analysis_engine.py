"""Keep the analyses of one document up to date.

Each :class:`~curvis.analysis.base.Analysis` is a node in the
:class:`~curvis.compute.calc_engine.CalcEngine`'s dependency graph, reading the columns
of its selected series. When those change (or a calculated column it reads gets new
values), the shared :class:`~curvis.compute.recalc.Recalculator` marks the analysis
stale and reruns it through the scheduler. A new or edited analysis runs at once.

Results are derived and kept here, not in the document. While an analysis is stale its
last result stays available, so the Results panel can show it with a "Recalculating…"
badge. An analysis that cannot run keeps the reason in :attr:`AnalysisEngine.errors`
instead of a result.

An analysis with profile-likelihood intervals gets those of its earlier runs with its next
job (:mod:`curvis.analysis.memory`), so an edit to one series computes only that series'.
When they take longer than :data:`FIRST_RESULT_S`, the best-fit values and curves come
first, graphs use them at once, and a second job completes the result.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping

from PySide6.QtCore import QObject, Signal

from curvis.analysis.base import Analysis, AnalysisError, run_with_exclusions, x_column_id
from curvis.analysis.fit.engine import Interval
from curvis.analysis.memory import Memory, Remembered, run_with_memory
from curvis.analysis.result import Result
from curvis.compute.calc_engine import CalcEngine
from curvis.compute.jobs import Job, JobError, Weight
from curvis.compute.linked_constants import NoValueError
from curvis.compute.recalc import UPSTREAM_ERROR, NodeJob
from curvis.core import Document, UndoEvent, constant_node
from curvis.data import Table

FIRST_RESULT_S = 0.25
"""Seconds an analysis may spend on its intervals before it shows its result without them."""

type _Signature = tuple[Analysis, tuple[str, ...], tuple[str, ...]]
"""An analysis, what it reads and the names in its results."""


def analysis_job(
    table: Table, analysis: Analysis, constants: Mapping[str, float] | None = None
) -> Job:
    """The job that runs ``analysis`` on ``table`` (main thread: copies the inputs out).

    ``constants`` (the project's and global constants by name) are passed to analyses
    that use them (a user-defined fit). Excluded values are left out, exactly as if they
    were deleted, and the result says how many there were. Raises
    :class:`AnalysisError` when the analysis cannot run.
    """
    kind = analysis.analysis_type
    n_excluded = 0
    x_excluded: tuple[int, ...] = ()
    if table.has_exclusions:
        ids = {c.id for c in table.columns}
        reads = [c for c in kind.reads(table, analysis) if c in ids]
        n_excluded = sum(table.column(c).n_excluded for c in reads)
        x_id = x_column_id(table)
        if x_id is not None:
            x_excluded = tuple(sorted(table.column(x_id).excluded))
        table = table.included()
    problem = kind.problem(table) or kind.check(table, analysis.inputs, analysis.params)
    if problem is not None:
        raise AnalysisError(f"{problem} Click Edit… to change the analysis.")
    inputs = kind.gather(table, analysis)
    if kind.uses_constants and constants:
        inputs = dataclasses.replace(inputs, constants=dict(constants))
    if x_excluded:
        inputs = dataclasses.replace(inputs, x_excluded=x_excluded)
    if n_excluded:
        args = (kind.run, n_excluded, inputs, analysis.params)
        return Job(run_with_exclusions, args, imports=kind.imports)
    return Job(kind.run, (inputs, analysis.params), imports=kind.imports)


def _names(table: Table, analysis: Analysis) -> tuple[str, ...]:
    """The names of the groups in the results of ``analysis``. A renamed column is a change
    of its data to the recalculator; a renamed group is not."""
    chosen = analysis.analysis_type.selected(table, analysis.inputs)
    factor = table.category_factor if table.category_groups else ""
    return (*(c.name for c in chosen), *(g.name for g in table.category_groups), factor)


class AnalysisEngine(QObject):
    """Runs the analyses of ``document`` in ``calc_engine``'s graph and scheduler."""

    analyses_changed = Signal()
    """Analyses were added, removed or edited."""
    state_changed = Signal(str)
    """An analysis (by id) became stale, or got a new result or error."""

    def __init__(
        self, document: Document, calc_engine: CalcEngine, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.calc_engine = calc_engine
        self.results: dict[str, Result] = {}
        """Latest result of each analysis that ran without an error."""
        self.errors: dict[str, str] = {}
        """Why an analysis has no result, for each analysis whose last run failed."""
        self._signatures: dict[str, _Signature] = {}
        self._memories: dict[str, Memory] = {}
        self._definitions_changed = False
        recalculator = calc_engine.recalculator
        recalculator.stale.connect(self._on_stale)
        recalculator.node_finished.connect(self._on_finished)
        recalculator.node_failed.connect(self._on_failed)
        recalculator.node_cancelled.connect(self._on_cancelled)
        calc_engine.attach(self)
        calc_engine.use_results(self.results)
        self._unsubscribe = document.undo_stack.subscribe(self._after_event)

    # --- public ----------------------------------------------------------------------

    def is_stale(self, analysis_id: str) -> bool:
        """True while the analysis waits for, or is running, a new computation."""
        return self.calc_engine.recalculator.is_stale(analysis_id)

    @property
    def busy(self) -> bool:
        return any(self.is_stale(a) for a in self._signatures)

    def close(self) -> None:
        self._unsubscribe()
        recalculator = self.calc_engine.recalculator
        for signal, slot in (
            (recalculator.stale, self._on_stale),
            (recalculator.node_finished, self._on_finished),
            (recalculator.node_failed, self._on_failed),
            (recalculator.node_cancelled, self._on_cancelled),
        ):
            signal.disconnect(slot)

    # --- NodeProvider ------------------------------------------------------------------

    def owns(self, node: str) -> bool:
        return node in self._signatures

    def sync(self) -> list[str]:
        """Declare every analysis in the graph; return those whose definition changed."""
        old = self._signatures
        new: dict[str, _Signature] = {}
        for analysis in self.document.analyses:
            try:
                table = self.document.table(analysis.table_id)
                reads = tuple(analysis.analysis_type.reads(table, analysis))
                if self.document.linked_of(table.id) is not None:
                    # It has its own constants, whatever those here are called.
                    reads = tuple(r for r in reads if not r.startswith(constant_node("")))
                names = _names(table, analysis)
            except KeyError:
                reads, names = (), ()
            new[analysis.id] = (analysis, reads, names)
        for node in old:
            if node not in new:
                self.calc_engine.forget(node)
                self.results.pop(node, None)
                self.errors.pop(node, None)
                self._memories.pop(node, None)
        changed = [n for n, signature in new.items() if old.get(n) != signature]
        for node in changed:
            self.calc_engine.declare(node, new[node][1])
        if changed or list(old) != list(new):
            self._definitions_changed = True
        self._signatures = new
        # New or edited analyses, and those whose reads changed (a column added to a
        # selected group) or whose groups were renamed: their results are different, so they
        # run again.
        return changed

    def plan(self, node: str) -> NodeJob | None:
        try:
            analysis = self.document.analysis(node)
        except KeyError:
            return None
        try:
            table = self.document.table(analysis.table_id)
        except KeyError:
            raise AnalysisError("The table of this analysis was deleted.") from None
        try:
            kind = analysis.analysis_type
        except KeyError:
            raise AnalysisError(f"Curvis has no analysis of type '{analysis.type}'.") from None
        circle = self.calc_engine.circle(node)
        if circle is not None:
            raise AnalysisError(f"This analysis depends on its own result: {circle}.")
        constants: dict[str, float] = {}
        linked = self.document.linked_of(table.id)
        if kind.uses_constants and linked is not None:
            from curvis.formula.constants import BUILTIN_VALUES

            constants = {**BUILTIN_VALUES, **linked.constants.get(analysis.id, {})}
        elif kind.uses_constants:
            try:
                constants = self.calc_engine.constant_values(node)
            except NoValueError as exc:
                raise AnalysisError(str(exc)) from None
        job = analysis_job(table, analysis, constants)
        if getattr(analysis.params, "intervals", "") == Interval.PROFILE.value:
            return self._in_two_steps(node, job, kind.weight)
        return NodeJob(job, kind.weight)

    def _in_two_steps(self, node: str, job: Job, weight: Weight) -> NodeJob:
        """``job`` with the memory of ``node``: first what is ready in time, then the rest."""

        def step(budget: float | None, memory: Memory) -> Job:
            return Job(run_with_memory, (job.fn, job.args, memory, budget), imports=job.imports)

        memory = self._memories.get(node, Memory())

        def then(first: Remembered) -> NodeJob | None:
            if not first.pending:
                return None
            return NodeJob(step(None, memory), weight)

        return NodeJob(step(FIRST_RESULT_S, memory), weight, then)

    # --- following the recalculator ----------------------------------------------------

    def _after_event(self, _event: UndoEvent) -> None:
        if self._definitions_changed:
            self._definitions_changed = False
            self.analyses_changed.emit()

    def _on_stale(self, nodes: list[str]) -> None:
        for node in nodes:
            if node in self._signatures:
                self.state_changed.emit(node)

    def _on_finished(self, node: str, result: object) -> None:
        if node not in self._signatures:
            return
        completed = isinstance(result, Remembered) and not result.pending
        if isinstance(result, Remembered):
            if completed:
                memory = self._memories.get(node, Memory())
                self._memories[node] = memory.followed_by(result.used)
            result = result.result
        if not isinstance(result, Result):
            return
        linked = self.calc_engine.linked
        before = linked.of_analysis(node) if completed else {}
        self.results[node] = result
        if completed:
            # What reads this ran with its first result, but a constant can follow one of
            # the confidence limits, which that did not have.
            now = linked.of_analysis(node)
            changed = [n for n, value in now.items() if value != before[n] and not self.is_stale(n)]
            if changed:
                self.calc_engine.recalculator.recompute(changed)
        self.errors.pop(node, None)
        self.state_changed.emit(node)

    def _on_failed(self, node: str, error: JobError) -> None:
        if node not in self._signatures:
            return
        known = error.error_type in (AnalysisError.__name__, UPSTREAM_ERROR)
        reason = self.calc_engine.why_failed(node, error)
        message = reason if known else f"The analysis failed: {error.message}"
        self.errors[node] = message
        self.results.pop(node, None)
        self.state_changed.emit(node)

    def _on_cancelled(self, node: str) -> None:
        if node in self._signatures:
            self.state_changed.emit(node)
