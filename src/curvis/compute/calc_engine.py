"""Keep the calculated columns of one document up to date.

The :class:`CalcEngine` declares every calculated column in a
:class:`~curvis.core.DependencyGraph` (it reads the columns its formula refers to, the
columns of its roles and its constants) and lets a
:class:`~curvis.compute.recalc.Recalculator` recompute it through the scheduler when
any of those change.

After every do, undo or redo the engine first brings the graph up to date with the
document's calculations (before the recalculator looks at the graph), then recomputes
the columns whose definition changed: a new or edited calculation, a renamed or added
column that a formula refers to.

Other derived nodes (analyses) share the engine's graph and recalculator through
:meth:`CalcEngine.attach`, so they are recomputed in one dependency order with the
calculated columns they read. So are the constants that take their value from a result
(:mod:`curvis.compute.linked_constants`), which stand between an analysis and what uses it.

Values of calculated columns are derived data: the engine writes the results straight
into the column, not through a command, so recomputing is never an undo step. Formula
errors leave the column empty (NaN) and are kept in :attr:`CalcEngine.errors`.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QObject, Signal

from curvis.analysis.result import Result
from curvis.compute.jobs import Job, JobError
from curvis.compute.linked_constants import LinkedConstants, NoValueError
from curvis.compute.recalc import UPSTREAM_ERROR, NodeJob, Recalculator
from curvis.compute.scheduler import Scheduler
from curvis.core import (
    CalculatedColumn,
    Calculation,
    CycleError,
    DependencyGraph,
    Document,
    ProjectConstant,
    UndoEvent,
    constant_node,
)
from curvis.data import AmbiguousColumnError, Table, resolve_reference, role_values
from curvis.data.column import included_values

type _Signature = tuple[object, ...]


class NodeProvider(Protocol):
    """Declares more nodes in a :class:`CalcEngine`'s graph and plans their jobs."""

    def sync(self) -> list[str]:
        """Bring the provider's nodes in the graph up to date with the document.

        Called after every do, undo or redo, before stale nodes are found. Returns the
        nodes whose definition changed, which are then recomputed.
        """

    def owns(self, node: str) -> bool:
        """True if ``node`` is one of the provider's nodes."""

    def plan(self, node: str) -> NodeJob | None:
        """The job that recomputes ``node`` (see :data:`~curvis.compute.recalc.Planner`)."""


def _evaluate(
    formula: str,
    columns: dict[str, npt.NDArray[Any]],
    constants: dict[str, float],
    n_rows: int,
    roles: dict[str, npt.NDArray[np.float64]],
) -> npt.NDArray[np.float64]:
    from curvis.formula import evaluate

    return evaluate(formula, columns, constants, n_rows, roles)


class CalcEngine(QObject):
    """Recomputes the calculated columns of ``document`` with ``scheduler``.

    ``global_constants`` returns the user's global constants (from the settings).
    """

    values_changed = Signal(str)
    """Id of a table whose calculated columns got new values or errors."""

    def __init__(
        self,
        document: Document,
        scheduler: Scheduler,
        global_constants: Callable[[], Sequence[ProjectConstant]] = list,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.global_constants = global_constants
        self.graph = DependencyGraph()
        self.errors: dict[str, str] = {}
        """Why a calculated column (by id) holds no values, for each column that failed."""
        self._signatures: dict[str, _Signature] = {}
        self._graph_errors: dict[str, str] = {}  # problems found while declaring a node
        self._circles: dict[str, tuple[tuple[str, ...], str]] = {}
        """Nodes that would depend on themselves: what they read, and why they cannot. The
        graph leaves out what such a node reads."""
        self._pending: list[str] = []
        self._providers: list[NodeProvider] = []
        self._global_names = {c.name for c in global_constants()}
        # The graph must be up to date before the recalculator reads it after a command,
        # and definition changes are recomputed after it has marked its stale nodes.
        self._unsubscribe_sync = document.undo_stack.subscribe(self._sync_on_event)
        self.recalculator = Recalculator(document, self.graph, scheduler, self._plan, self)
        self._unsubscribe_run = document.undo_stack.subscribe(self._run_pending)
        self.linked = LinkedConstants(document, self.recalculator.is_stale)
        self.recalculator.node_finished.connect(self._on_finished)
        self.recalculator.node_failed.connect(self._on_failed)
        self._sync()
        # What uses a constant from the results waits for them (use_results).
        waiting = set(self.graph.downstream(self.linked.nodes))
        self.recalculator.recompute([n for n in self._signatures if n not in waiting])

    # --- public ----------------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self.recalculator.busy

    def is_stale(self, column_id: str) -> bool:
        return self.recalculator.is_stale(column_id)

    def recompute_all(self) -> None:
        """Recompute every calculated column (e.g. after opening a project)."""
        self.recalculator.recompute(list(self._signatures))

    def attach(self, provider: NodeProvider) -> None:
        """Add the nodes of ``provider`` to the graph and compute them."""
        self._providers.append(provider)
        changed = provider.sync()
        if changed:
            self.recalculator.recompute(changed)

    def use_results(self, results: Mapping[str, Result]) -> None:
        """Take the values of linked constants from ``results``, by analysis id, which the
        caller keeps up to date."""
        self.linked.results = results
        self.recalculator.recompute(self.linked.nodes)

    def constant_values(self, node: str | None = None) -> dict[str, float]:
        """Every constant by name, with the values of the linked ones that ``node`` reads
        (None: of all that have one); :class:`NoValueError` if one of those has none. The
        others are NaN."""
        from curvis.formula import resolve_constants

        linked = self.linked.values(self.graph.reads(node)) if node else self.linked.known()
        return resolve_constants(self.global_constants(), self.document.constants, linked)

    def why_failed(self, node: str, error: JobError) -> str:
        """Why ``node`` failed. If an analysis failed whose result it uses through a
        constant, that is the constant."""
        if error.error_type == UPSTREAM_ERROR:
            try:
                self.linked.values(self.graph.reads(node))
            except NoValueError as exc:
                return str(exc)
        return error.message

    def link_problem(self, name: str, analysis_id: str) -> str | None:
        """Why the constant ``name`` cannot follow a result of ``analysis_id``: it would
        depend on itself (None: it can)."""
        path = self.graph.cycle(constant_node(name), [analysis_id])
        if path is None:
            return None
        if len(path) == 3:
            return (
                f"The equation of {_node_name(analysis_id, self.document)} uses the name "
                f"{name}. Choose another name or value."
            )
        circle = _circle(path, self.document)
        return f"This value depends on the constant itself: {circle}. Choose another value."

    def constants_changed(self, names: Sequence[str]) -> None:
        """The constants ``names`` were added, changed or removed outside a command."""
        self.recalculator.changed([constant_node(n) for n in names], delay_ms=0)

    def global_constants_changed(self) -> None:
        """The global constants changed: recompute what uses the old or the new ones."""
        current = {c.name for c in self.global_constants()}
        self.constants_changed(sorted(self._global_names | current))
        self._global_names = current

    def close(self) -> None:
        self._unsubscribe_sync()
        self._unsubscribe_run()
        self.recalculator.close()

    # --- declaring nodes ---------------------------------------------------------------

    def declare(self, node: str, reads: Iterable[str]) -> None:
        """Declare what ``node`` reads. If it would depend on itself, it reads nothing and
        :meth:`circle` says why, until a change opens the circle."""
        reads = tuple(reads)
        self._circles.pop(node, None)
        try:
            self.graph.set_reads(node, reads)
        except CycleError as exc:
            self.graph.set_reads(node, [])
            self._circles[node] = (reads, _circle(exc.path, self.document))

    def forget(self, node: str) -> None:
        self.graph.remove_node(node)
        self._circles.pop(node, None)

    def circle(self, node: str) -> str | None:
        """The circle ``node`` would close ("a → b → a"), or None."""
        found = self._circles.get(node)
        return found[1] if found is not None else None

    def _reopen(self) -> list[str]:
        """Declare the nodes in circles again; return those that are in none any more."""
        for node, (reads, _message) in list(self._circles.items()):
            self.declare(node, reads)
            if node not in self._circles:
                return [node, *self._reopen()]
        return []

    # --- following the document --------------------------------------------------------

    def _sync_on_event(self, _event: UndoEvent) -> None:
        self._pending = self._sync()
        for provider in self._providers:
            self._pending += provider.sync()
        self._pending += self._reopen()

    def _run_pending(self, _event: UndoEvent) -> None:
        pending, self._pending = self._pending, []
        if pending:
            self.recalculator.recompute(pending)

    def _sync(self) -> list[str]:
        """Declare every calculated column and linked constant in the graph; return those
        whose definition changed."""
        constants = self.linked.sync(self.declare, self.forget)
        old = self._signatures
        new: dict[str, _Signature] = {}
        reads: dict[str, list[str]] = {}
        for calculation in self.document.calculations:
            try:
                table = self.document.table(calculation.table_id)
            except KeyError:
                continue
            for output in calculation.columns:
                node_reads = _reads(calculation, output, table)
                reads[output.column_id] = node_reads
                new[output.column_id] = (
                    calculation.formula,
                    calculation.pairing,
                    calculation.target_index(output),
                    tuple(node_reads),
                )
        for node in old:  # only this engine's nodes: providers manage their own
            if node not in new:
                self.forget(node)
                self.errors.pop(node, None)
                self._graph_errors.pop(node, None)
        changed = [n for n, signature in new.items() if old.get(n) != signature]
        for node in changed:
            self._graph_errors.pop(node, None)
            if node in reads[node]:
                self.declare(node, [n for n in reads[node] if n != node])
                self._graph_errors[node] = "The formula reads its own result."
                continue
            self.declare(node, reads[node])
        self._signatures = new
        return constants + changed

    # --- computing -----------------------------------------------------------------------

    def _plan(self, node: str) -> NodeJob | None:
        if self.linked.owns(node):
            circle = self.circle(node)
            if circle is not None:
                name = _node_name(node, self.document)
                raise NoValueError(f"The constant '{name}' depends on its own value: {circle}")
            self.linked.values([node])  # fails if it has none
            return None
        if node not in self._signatures:
            provider = next((p for p in self._providers if p.owns(node)), None)
            return provider.plan(node) if provider is not None else None
        found = self._find(node)
        if found is None:
            return None
        calculation, output, table = found
        if node in self._graph_errors:
            raise ValueError(self._graph_errors[node])
        circle = self.circle(node)
        if circle is not None:
            raise ValueError(f"The formula depends on its own result: {circle}")
        index = calculation.target_index(output)
        if index < 0:
            raise ValueError("The column it was calculated from was deleted.")
        from curvis.formula import parse

        formula = parse(calculation.formula)
        columns: dict[str, npt.NDArray[Any]] = {}
        for name in formula.columns:
            try:
                column = resolve_reference(table, name)
            except AmbiguousColumnError as exc:
                raise ValueError(str(exc)) from None
            except LookupError:
                continue  # evaluating reports the unknown column, with its place
            # Formulas see excluded values as missing, as analyses and graphs do.
            columns[name] = np.array(included_values(column), copy=True)
        try:
            roles = role_values(table.included(), calculation.pairing, index, set(formula.roles))
        except KeyError:
            raise ValueError("A column used by this calculation was deleted.") from None
        constants = self.constant_values(node)
        job = Job(_evaluate, (calculation.formula, columns, constants, table.n_rows, roles))
        return NodeJob(job, "light")

    def _on_finished(self, node: str, result: object) -> None:
        found = self._find(node)
        if found is None or not isinstance(result, np.ndarray):
            return
        _calculation, _output, table = found
        if len(result) != table.n_rows:
            return  # the table changed size; a newer run is on its way
        column = table.column(node)
        result.flags.writeable = False
        column.values = result
        self.errors.pop(node, None)
        self.values_changed.emit(table.id)

    def _on_failed(self, node: str, error: JobError) -> None:
        found = self._find(node)
        if found is None:
            return
        _calculation, _output, table = found
        self.errors[node] = self.why_failed(node, error)
        empty = np.full(table.n_rows, math.nan)
        empty.flags.writeable = False
        table.column(node).values = empty
        self.values_changed.emit(table.id)

    def _find(self, node: str) -> tuple[Calculation, CalculatedColumn, Table] | None:
        calculation = self.document.calculation_of(node)
        if calculation is None:
            return None
        output = calculation.output_for(node)
        try:
            table = self.document.table(calculation.table_id)
            table.column(node)
        except KeyError:
            return None
        assert output is not None
        return calculation, output, table


def _reads(calculation: Calculation, output: CalculatedColumn, table: Table) -> list[str]:
    """Nodes a calculated column reads: columns by name, role columns and constants."""
    from curvis.formula import FormulaError, parse

    try:
        formula = parse(calculation.formula)
    except FormulaError:
        return []
    reads: list[str] = []
    for name in formula.columns:
        with contextlib.suppress(LookupError):
            reads.append(resolve_reference(table, name).id)
    index = calculation.target_index(output)
    if index >= 0:
        sources = calculation.pairing.role_sources(index)
        for key in formula.roles:
            reads += sources.get(key, [])
    reads += [constant_node(c) for c in formula.constants]
    return list(dict.fromkeys(reads))


def _circle(path: Sequence[str], document: Document) -> str:
    return " → ".join(_node_name(node, document) for node in path)


def _node_name(node: str, document: Document) -> str:
    """What a column, constant or analysis is called."""
    for table in document.all_tables:
        for column in table.columns:
            if column.id == node:
                return table.full_name(column)
    for analysis in document.analyses:
        if analysis.id == node:
            try:
                return analysis.title
            except KeyError:
                return analysis.type
    return node.removeprefix(constant_node(""))
