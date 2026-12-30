"""Reusing the analysis chain of a table (SPEC.md, Reusing a table): its calculated columns,
analyses and graphs, with the constants that take their value from the analyses.

:func:`duplicate_table` copies a table with its chain; :func:`plan_chain` puts the chain on
another table whose columns were matched (:mod:`curvis.core.chain_match`), and says what
cannot go along. Both make one command, so one undo step. A copy is independent: nothing
links it to the original.

Everything inside the chain points to the copy. What needs something without a match is left
out, with everything that needs it in turn: an analysis is never run on fewer groups than the
original, and a copy never shows a result of the original as if it were its own.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from copy import copy
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from curvis.analysis.base import Analysis, analysis_labels, x_column_id
from curvis.charts.builder import column_title, error_column_of, y_axis_title
from curvis.charts.spec import (
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    YAxis,
    spec_from_json,
    spec_problem,
    spec_to_json,
)
from curvis.core.calculation_commands import SetCalculation, add_calculation
from curvis.core.calculations import CalculatedColumn, Calculation, constant_node
from curvis.core.chain_match import Match, member_columns, series_id, series_name, table_items
from curvis.core.commands import (
    FROM_ANOTHER_PROJECT,
    AddTable,
    BulkRename,
    Command,
    CommandError,
    CommandGroup,
    GroupColumns,
    RemoveColumn,
    SetCategory,
    SetColumnRole,
    UngroupColumns,
)
from curvis.core.constants import JsonValue, ProjectConstant
from curvis.core.copying import (
    copied_analysis,
    copied_table,
    renamed,
    renamed_pairing,
    renamed_ref,
)
from curvis.core.document import Document
from curvis.core.graph_commands import graph_names
from curvis.core.linked_projects import analyses_shown
from curvis.data import (
    ColumnRole,
    Pairing,
    Series,
    Table,
    full_name,
    full_names,
    name_key,
    new_id,
    resolve_reference,
    series,
    survival_pairs,
)
from curvis.data.names import unique_name

if TYPE_CHECKING:
    from curvis.analysis.fit.user import UserEquation

NO_CHAIN = "This table has no calculated columns, analyses or graphs."
SAME_TARGET = "Two columns are matched to the same one."


def has_chain(doc: Document, table_id: str) -> bool:
    """True if the table has something to put on another one."""
    return (
        any(c.table_id == table_id for c in doc.calculations)
        or bool(doc.analyses_of(table_id))
        or bool(doc.graphs_of(table_id))
    )


class SetChain(Command):
    """Add ``analyses``, ``constants`` and ``graphs`` that were copied together. They are
    not checked: a copy of an analysis that cannot run says why, as the original does."""

    def __init__(
        self,
        analyses: Sequence[Analysis] = (),
        constants: Sequence[ProjectConstant] = (),
        graphs: Sequence[ChartSpec] = (),
    ) -> None:
        self.analyses = tuple(analyses)
        self.constants = tuple(constants)
        self.graphs = tuple(graphs)

    def do(self, doc: Document) -> None:
        doc.analyses = [*doc.analyses, *self.analyses]
        doc.constants.extend(self.constants)
        doc.graphs = [*doc.graphs, *self.graphs]

    def undo(self, doc: Document) -> None:
        analyses, graphs = {a.id for a in self.analyses}, {g.id for g in self.graphs}
        constants = {c.id for c in self.constants}
        doc.analyses = [a for a in doc.analyses if a.id not in analyses]
        doc.constants[:] = [c for c in doc.constants if c.id not in constants]
        doc.graphs = [g for g in doc.graphs if g.id not in graphs]

    @property
    def summary(self) -> str:
        return "Add analyses and graphs"

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return (
            *(constant_node(c.name) for c in self.constants),
            *(a.id for a in self.analyses),
            *(g.id for g in self.graphs),
        )


# --- constants ---------------------------------------------------------------------------


def equation_names(equations: Iterable[UserEquation]) -> set[str]:
    """Every name of a parameter or constant in ``equations``."""
    from curvis.formula import FormulaError, parse
    from curvis.formula.equation import equation_body

    names: set[str] = set()
    for equation in equations:
        with suppress(FormulaError):
            names.update(parse(equation_body(equation.equation)).constants)
    return names


def _used_names(doc: Document) -> set[str]:
    """Names that a new constant must not take: those of the constants, and every name in a
    formula or equation, since a constant of that name would change what it means."""
    from curvis.analysis.fit.user_analysis import user_equation
    from curvis.formula import FormulaError, parse

    names = {c.name for c in doc.constants}
    fits = (user_equation(a.params) for a in doc.analyses if a.type == "user_fit")
    names |= equation_names([*doc.equations, *(e for e in fits if e is not None)])
    for calculation in doc.calculations:
        with suppress(FormulaError):
            names.update(parse(calculation.formula).constants)
    return names


def _numbered(name: str, taken: Collection[str]) -> str:
    """``Km_2`` for "Km" and ``Km_3`` for "Km_2": the first name that can be used."""
    from curvis.formula.constants import constant_name_problem

    used = {t.casefold() for t in taken}
    match = re.fullmatch(r"(.+)_(\d{1,6})", name)
    base, n = (match[1], int(match[2]) + 1) if match else (name, 2)
    while True:
        candidate = f"{base}_{n}"
        if candidate.casefold() not in used and constant_name_problem(candidate) is None:
            return candidate
        n += 1


def _with_constants(analysis: Analysis, renames: Mapping[str, str]) -> Analysis:
    """``analysis`` (a user-defined fit) with other names for the constants it uses."""
    from curvis.analysis.fit.user import equation_to_text
    from curvis.analysis.fit.user_analysis import UserFitParams, user_equation
    from curvis.formula.equation import equation_body
    from curvis.formula.rewrite import rename_constants

    equation = user_equation(analysis.params) if renames else None
    if equation is None or not isinstance(analysis.params, UserFitParams):
        return analysis
    body = equation_body(equation.equation)
    start = equation.equation[: len(equation.equation) - len(body)]
    changed = replace(equation, equation=start + rename_constants(body, renames))
    return replace(analysis, params=replace(analysis.params, equation=equation_to_text(changed)))


# --- duplicating -------------------------------------------------------------------------


def _copy_name(name: str, taken: Iterable[str]) -> str:
    """ "Data 1 (2)" for "Data 1", and "Data 1 (3)" for "Data 1 (2)"."""
    base = re.sub(r" \(\d+\)$", "", name)
    return unique_name(base or name, [*taken, base])


def duplicate_table(
    doc: Document, table_id: str, *, with_data: bool = True, reserved: Collection[str] = ()
) -> Command:
    """A command that adds a copy of the table after it, with its whole chain.

    Without ``with_data`` the copy has the same columns, all empty. ``reserved`` are names a
    new constant must not take (global constants, and names in the equations saved for all
    projects)."""
    from curvis.formula.rewrite import rename_constants

    if doc.linked_of(table_id) is not None:
        raise CommandError(FROM_ANOTHER_PROJECT)
    try:
        table = doc.table(table_id)
    except KeyError:
        raise CommandError("There is no such table.") from None
    ids: dict[str, str] = {}
    new = copied_table(table, ids, with_values=with_data, with_plate=True)
    new.name = _copy_name(table.name, [t.name for t in doc.tables])
    analyses, graphs = doc.analyses_of(table_id), doc.graphs_of(table_id)
    ids.update({a.id: new_id() for a in analyses})
    ids.update({g.id: new_id() for g in graphs})

    taken = _used_names(doc) | set(reserved)
    renames: dict[str, str] = {}
    constants: list[ProjectConstant] = []
    for constant in doc.constants:
        if constant.link is not None and any(a.id == constant.link.analysis_id for a in analyses):
            name = renames[constant.name] = _numbered(constant.name, taken)
            taken.add(name)
            link = renamed_ref(constant.link, ids)
            constants.append(ProjectConstant(name, 0.0, constant.unit, link=link))

    commands: list[Command] = [AddTable(new, doc.table_index(table_id) + 1)]
    for calculation in doc.calculations:
        if calculation.table_id == table_id:
            copied = replace(
                calculation,
                table_id=new.id,
                formula=rename_constants(calculation.formula, renames),
                pairing=renamed_pairing(calculation.pairing, ids),
                params=_calculation_params(calculation, ids),
                columns=tuple(
                    CalculatedColumn(ids[c.column_id], ids.get(c.source_id, c.source_id))
                    for c in calculation.columns
                ),
                id=new_id(),
            )
            commands.append(SetCalculation(copied, "Store calculation"))
    chain = SetChain(
        [_with_constants(copied_analysis(a, ids), renames) for a in analyses],
        constants,
        [_titled(_copied_graph(g, ids), g, table, new) for g in graphs],
    )
    commands.append(chain)
    return CommandGroup(f"Duplicate table '{table.name}'", commands)


def _calculation_params(calculation: Calculation, ids: Mapping[str, str]) -> dict[str, JsonValue]:
    params = dict(calculation.params)
    column = params.get("column")
    if isinstance(column, str):
        params["column"] = ids.get(column, column)
    return params


def _copied_graph(graph: ChartSpec, ids: Mapping[str, str]) -> ChartSpec:
    return spec_from_json(renamed(spec_to_json(graph), ids))


def _automatic_titles(graph: ChartSpec, table: Table) -> list[str]:
    """The axis titles Curvis makes for ``graph`` from the names and units in ``table``."""
    drawn = {s.source for s in graph.series}
    found = [s for s in series(table) if series_id(s) in drawn]

    def unit(of: Sequence[Series]) -> str:
        units = {table.column(c).unit for s in of for c in s.column_ids}
        return units.pop() if len(units) == 1 else ""

    x_id = x_column_id(table)
    pairs = [p for p in survival_pairs(table) if p.source in drawn]
    of_values = unit(found)
    titles = [
        column_title(table.column(x_id)) if x_id is not None else "",
        column_title(table.column(pairs[0].time_id)) if pairs else "",
        y_axis_title(graph, YAxis.LEFT, table),
        y_axis_title(graph, YAxis.RIGHT, table),
        found[0].name if len(found) == 1 else "",
        of_values,
        unit(series(table)),
    ]
    return titles + [f"{what} ({of_values})" if of_values else what for what in _QQ_TITLES]


_QQ_TITLES = ("Actual", "Predicted")


def _titled(new: ChartSpec, graph: ChartSpec, source: Table, target: Table) -> ChartSpec:
    """``new``, a copy of ``graph``, with the titles that come from the names of ``source``
    made from those of ``target``. A title that was typed is kept."""
    titles: dict[str, str] = {}
    for old, now in zip(
        _automatic_titles(graph, source), _automatic_titles(new, target), strict=True
    ):
        if old:
            titles.setdefault(old, now)

    def titled(axis: AxisSpec) -> AxisSpec:
        title = titles.get(axis.title, axis.title)
        return axis if title == axis.title else replace(axis, title=title, title_spans=())

    new = replace(
        new, x_axis=titled(new.x_axis), y_axis=titled(new.y_axis), y2_axis=titled(new.y2_axis)
    )
    if new.title == source.name:
        new = replace(new, title=target.name, title_spans=())
    return new


# --- applying to another table -----------------------------------------------------------


@dataclass(frozen=True)
class LeftOut:
    name: str
    reason: str


@dataclass(frozen=True)
class PlannedChain:
    """What putting a chain on another table adds."""

    calculated: tuple[str, ...]
    """The names of the new columns."""
    analyses: tuple[str, ...]
    graphs: tuple[str, ...]
    constants: tuple[str, ...]
    left_out: tuple[LeftOut, ...]
    unused: tuple[str, ...]
    """What the other table has that nothing was matched to."""
    command: Command | None
    """None when there is nothing to add."""


class _LeftOutError(Exception):
    """Something cannot go along; the message says why."""


class _PendingError(Exception):
    """Something needs a part of the chain that is not there yet."""


def plan_chain(
    doc: Document,
    source_id: str,
    target_id: str,
    matches: Sequence[Match],
    reserved: Collection[str] = (),
) -> PlannedChain:
    """Put the chain of the table ``source_id`` on ``target_id``, whose items go with those of
    ``matches``. The document is not changed. ``reserved``: see :func:`duplicate_table`."""
    if source_id == target_id:
        raise CommandError("Pick another table.")
    if any(doc.linked_of(t) is not None for t in (source_id, target_id)):
        raise CommandError(FROM_ANOTHER_PROJECT)
    chosen = [m.target.id for m in matches if m.target is not None]
    if len(set(chosen)) != len(chosen):
        raise CommandError(SAME_TARGET)
    return _Chain(doc, source_id, target_id, matches, reserved).plan()


class _Chain:
    """Builds the copy on a scratch document, one part at a time, each once what it needs is
    there. The commands are undone at the end, so they can be run on the real document."""

    def __init__(
        self,
        doc: Document,
        source_id: str,
        target_id: str,
        matches: Sequence[Match],
        reserved: Collection[str],
    ) -> None:
        self.doc = doc
        self.source = doc.table(source_id)
        self.scratch = _scratch(doc, target_id)
        self.target = self.scratch.table(target_id)
        self.matches = matches
        self.taken = _used_names(doc) | set(reserved)
        self.commands: list[Command] = []
        self.calculations = [c for c in doc.calculations if c.table_id == source_id]
        self.output_of = {o.column_id: c for c in self.calculations for o in c.columns}
        self.series_of = {c: s for s in series(self.source) for c in s.column_ids}
        self.sources = {series_id(s): s for s in series(self.source)}

        self.columns: dict[str, str] = {}
        """The column in the target of each column of the source."""
        self.series: dict[str, str] = {}
        self.categories: dict[str, str] = {}
        self.outputs: dict[str, list[str]] = {}
        """The new columns of each calculated one: several when its group has more."""
        self.renames: dict[str, str] = {}
        """The new names of constants that follow the results."""
        self.done: dict[str, str] = {source_id: target_id}
        """The id of the copy of each analysis and calculation."""
        self.failed: dict[str, str] = {}
        """Why a calculation or an analysis is left out, by id."""
        self.new_analyses: dict[str, Analysis] = {}
        self.new_constants: list[ProjectConstant] = []
        self._take_matches()

    def _take_matches(self) -> None:
        clashing: set[str] = set()
        for match in self.matches:
            if match.target is None:
                continue
            for ours, theirs in member_columns(self.source, self.target, match).items():
                if self.columns.setdefault(ours, theirs) != theirs:
                    clashing.add(ours)  # a Time column whose pairs go to different ones
            if match.item.id in self.sources:
                self.series[match.item.id] = match.target.id
        for column_id in clashing:
            del self.columns[column_id]
        targets = {series_id(s): s for s in series(self.target)}
        found: dict[str, set[str | None]] = {}
        for ours, theirs in self.series.items():
            category = self.sources[ours].category_id
            if category is not None:
                found.setdefault(category, set()).add(targets[theirs].category_id)
        for category, where in found.items():
            [one, *others] = where
            if one is not None and not others:
                self.categories[category] = one

    # --- the plan ------------------------------------------------------------------------

    def plan(self) -> PlannedChain:
        pending: list[tuple[str, Callable[[], None]]] = [
            (c.id, lambda c=c: self._calculate(c))  # type: ignore[misc]
            for c in self.calculations
        ]
        analyses = self.doc.analyses_of(self.source.id)
        pending += [(a.id, lambda a=a: self._analyze(a)) for a in analyses]  # type: ignore[misc]
        progress = True
        while pending and progress:
            progress = False
            waiting = []
            for item_id, build in pending:
                try:
                    self._try(build)
                except _PendingError:
                    waiting.append((item_id, build))
                    continue
                except (_LeftOutError, CommandError) as exc:
                    self.failed[item_id] = str(exc)
                progress = True
            pending = waiting
        for item_id, _build in pending:
            self.failed[item_id] = "It depends on its own result."

        left_out = []
        calculated: list[str] = []
        for c in self.calculations:
            if c.id in self.failed:
                left_out.append(LeftOut(self._calculation_name(c), self.failed[c.id]))
            else:
                new = self.scratch.calculation(self.done[c.id])
                calculated += [self._target_name(o.column_id) for o in new.columns]
        labels = analysis_labels(analyses)
        left_out += [
            LeftOut(labels[a.id], self.failed[a.id]) for a in analyses if a.id in self.failed
        ]
        names = graph_names(self.doc, self.source.id)
        taken = list(graph_names(self.doc, self.target.id).values())
        graphs: list[ChartSpec] = []
        shown: list[str] = []
        for graph in self.doc.graphs_of(self.source.id):
            try:
                new_graph = self._graph(graph)
            except _LeftOutError as exc:
                left_out.append(LeftOut(names[graph.id], str(exc)))
                continue
            if new_graph.name:
                new_graph = replace(new_graph, name=unique_name(new_graph.name, taken))
                taken.append(new_graph.name)
            graphs.append(new_graph)
            shown.append(names[graph.id])

        for command in reversed(self.commands):
            command.undo(self.scratch)
        added = [self.new_analyses[a.id] for a in analyses if a.id in self.new_analyses]
        commands = list(self.commands)
        if added or graphs:
            commands.append(SetChain(added, self.new_constants, graphs))
        summary = f"Apply the analyses and graphs of '{self.source.name}' to '{self.target.name}'"
        used = {m.target.id for m in self.matches if m.target is not None}
        own = {o.column_id for c in self.doc.calculations for o in c.columns}
        return PlannedChain(
            tuple(calculated),
            tuple(labels[a.id] for a in analyses if a.id in self.new_analyses),
            tuple(shown),
            tuple(c.name for c in self.new_constants),
            tuple(left_out),
            tuple(
                i.name
                for i in table_items(self.target, own)
                if i.id not in used and not i.calculated
            ),
            CommandGroup(summary, commands) if commands else None,
        )

    def _try(self, build: Callable[[], None]) -> None:
        """Run ``build``; if it cannot finish, nothing of it stays."""
        n = len(self.commands)
        before = (
            dict(self.columns),
            dict(self.series),
            dict(self.categories),
            dict(self.outputs),
        )
        try:
            build()
        except (_LeftOutError, _PendingError, CommandError):
            for command in reversed(self.commands[n:]):
                command.undo(self.scratch)
            del self.commands[n:]
            self.columns, self.series, self.categories, self.outputs = before
            raise

    def _run(self, command: Command) -> None:
        command.do(self.scratch)
        self.commands.append(command)

    # --- what something needs ------------------------------------------------------------

    def _target_name(self, column_id: str) -> str:
        return full_name(self.target, self.target.column(column_id))

    def _calculation_name(self, calculation: Calculation) -> str:
        names = [
            full_name(self.source, self.source.column(o.column_id)) for o in calculation.columns
        ]
        return ", ".join(names)

    def _wait_for(self, calculation: Calculation, name: str) -> None:
        """Raise that ``name``, a result of ``calculation``, is not there (yet)."""
        if calculation.id in self.failed:
            raise _LeftOutError(f"'{name}' is left out.")
        if calculation.id not in self.done:
            raise _PendingError

    def _series(self, item_id: str) -> str:
        if item_id in self.series:
            return self.series[item_id]
        found = self.sources[item_id]
        name = series_name(self.source, found)
        made = [self.output_of.get(c) for c in found.column_ids]
        for calculation in made:
            if calculation is not None and None not in made:
                self._wait_for(calculation, name)
        if any(c is not None for c in made):
            raise _LeftOutError(f"'{name}' holds both typed and calculated columns.")
        raise _LeftOutError(f"'{name}' has no match.")

    def _column(self, column_id: str) -> str:
        if column_id in self.columns:
            return self.columns[column_id]
        try:
            name = full_name(self.source, self.source.column(column_id))
        except KeyError:
            raise _LeftOutError("A column it uses was deleted.") from None
        calculation = self.output_of.get(column_id)
        if calculation is not None:
            self._wait_for(calculation, name)
        elif column_id in self.series_of:
            self._series(series_id(self.series_of[column_id]))
        if column_id in self.series_of and self.series_of[column_id].group_id is None:
            raise _LeftOutError(f"'{name}' has several replicates in '{self.target.name}'.")
        raise _LeftOutError(f"'{name}' has no match.")

    def _input(self, item_id: str) -> str:
        """The copy of what an analysis or graph calls ``item_id``."""
        return self._series(item_id) if item_id in self.sources else self._column(item_id)

    def _x(self) -> None:
        """Check that the X column analyses and graphs read is the one that was matched."""
        ours = x_column_id(self.source)
        if ours is None:
            return
        theirs = self._column(ours)
        first = x_column_id(self.target)
        if theirs != first:
            assert first is not None
            name = full_name(self.source, self.source.column(ours))
            raise _LeftOutError(
                f"It would read '{self._target_name(first)}', the first X column, "
                f"and not the match of '{name}'."
            )

    def _constants(self, names: Iterable[str]) -> None:
        """Check that the constants ``names`` that follow this chain have a copy."""
        for constant in self.doc.constants:
            if constant.link is None or constant.name not in names:
                continue
            analysis_id = constant.link.analysis_id
            if all(a.id != analysis_id for a in self.doc.analyses_of(self.source.id)):
                continue
            if analysis_id in self.failed:
                raise _LeftOutError(
                    f"The analysis with the value of the constant '{constant.name}' is left out."
                )
            if analysis_id not in self.done:
                raise _PendingError

    @property
    def _ids(self) -> dict[str, str]:
        return {**self.columns, **self.categories, **self.series, **self.done}

    # --- calculated columns --------------------------------------------------------------

    def _role(self, column_ids: Sequence[str]) -> tuple[list[str], list[int], dict[str, list[str]]]:
        """The columns that go with those of a role; the size of each part of it; and, for a
        column whose whole group has the role and is matched to one with another number of
        replicates, all columns of that group."""
        columns: list[str] = []
        sizes: list[int] = []
        whole: dict[str, list[str]] = {}
        given, seen = set(column_ids), set[str]()
        for column_id in column_ids:
            if column_id in seen:
                continue
            found = self.series_of.get(column_id)
            if found is None or not given.issuperset(found.column_ids):
                columns.append(self._column(column_id))
                sizes.append(1)
                continue
            theirs = self._series(series_id(found))
            members = [
                c for s in series(self.target) if series_id(s) == theirs for c in s.column_ids
            ]
            ours = [self.columns.get(c) for c in found.column_ids]
            if len(ours) == len(members) and None not in ours:
                members = [c for c in ours if c is not None]  # keep the order of the pairs
            else:
                whole.update(dict.fromkeys(found.column_ids, members))
            seen.update(found.column_ids)
            columns += members
            sizes.append(len(members))
        return columns, sizes, whole

    def _calculate(self, calculation: Calculation) -> None:
        from curvis.formula import FormulaError, parse
        from curvis.formula.rewrite import rename_columns, rename_constants

        try:
            formula = parse(calculation.formula)
        except FormulaError:
            raise _LeftOutError("Its formula has an error.") from None
        if formula.deleted:
            raise _LeftOutError("A column it uses was deleted.")
        references: dict[str, str] = {}
        for name in formula.columns:
            try:
                column = resolve_reference(self.source, name)
            except LookupError:
                raise _LeftOutError("Its formula has an error.") from None
            references[name] = self._column(column.id)
        old = calculation.pairing
        a, a_sizes, whole = self._role(old.a_columns)
        b, b_sizes, whole_b = self._role(old.b_columns) if old.paired else ([], [], {})
        whole |= whole_b
        self._constants(formula.constants)
        if old.paired and len(old.a_columns) == 1 != len(a):
            name = full_name(self.source, self.source.column(old.a_columns[0]))
            raise _LeftOutError(f"'{name}' has several replicates in '{self.target.name}'.")
        if old.paired and len(a) > 1 and a_sizes != b_sizes and whole:
            raise _LeftOutError(
                f"The columns of {old.a_name} and {old.b_name} are not the same number any more."
            )
        self._one_group(calculation, whole)
        pairing: Pairing = replace(old, a_columns=tuple(a), b_columns=tuple(b))
        params = _calculation_params(calculation, {})
        reference = params.get("column")
        if isinstance(reference, str) and params.get("reference") in ("column", "column_mean"):
            params["column"] = self._column(reference)
        text = rename_columns(
            calculation.formula,
            {
                name: self._target_name(column_id)
                for name, column_id in references.items()
                if not self._reads(name, column_id)
            },
        )
        new = replace(
            calculation,
            table_id=self.target.id,
            formula=rename_constants(text, self.renames),
            pairing=pairing,
            params=params,
            columns=(),
            id=new_id(),
        )
        self._run(add_calculation(self.scratch, new))
        made = {o.source_id: o.column_id for o in self.scratch.calculation(new.id).columns}
        wanted: set[str] = set()
        for output in calculation.columns:
            if output.source_id in whole:
                outputs = [made[c] for c in whole[output.source_id]]
                wanted.update(outputs)
            else:
                outputs = [made[self._column(output.source_id)]]
            wanted.update(outputs)
            self.outputs[output.column_id] = outputs
            own = self.columns.get(output.source_id)
            if own in made:
                self.columns[output.column_id] = made[own]
        for column_id in [c for c in made.values() if c not in wanted]:
            self._run(RemoveColumn(self.target.id, column_id))  # one that was deleted
        self.done[calculation.id] = new.id
        try:
            for output in calculation.columns:
                self._shape(output.column_id, calculation)
        except (_LeftOutError, _PendingError, CommandError):
            del self.done[calculation.id]
            raise

    def _one_group(self, calculation: Calculation, whole: Collection[str]) -> None:
        """Check that what was calculated from a group with another number of replicates now
        is still one series: otherwise nothing says which new column belongs where."""
        found: dict[str, set[str]] = {}
        for output in calculation.columns:
            if output.source_id in whole and output.column_id in self.series_of:
                origin = self.series_of[output.source_id]
                made = series_id(self.series_of[output.column_id])
                found.setdefault(origin.name, set()).add(made)
        for name, made_series in found.items():
            if len(made_series) > 1:
                raise _LeftOutError(
                    f"'{name}' has another number of replicates in '{self.target.name}', and "
                    "the columns calculated from it are not one group."
                )

    def _reads(self, name: str, column_id: str) -> bool:
        """True if ``[name]`` already means the column ``column_id`` in the target."""
        try:
            return resolve_reference(self.target, name).id == column_id
        except LookupError:
            return False

    def _shape(self, column_id: str, calculation: Calculation) -> None:
        """Give the new columns of ``column_id`` the role, group, category and name it has."""
        column = self.source.column(column_id)
        table_id = self.target.id
        if column.role is not ColumnRole.Y:
            [new, *more] = self.outputs[column_id]
            if more:
                raise _LeftOutError(
                    f"'{column.name}' has the role {column.role.value} and cannot be a group."
                )
            if self.target.column(new).group_id is not None:
                self._run(UngroupColumns(table_id, [new]))
            self._run(SetColumnRole(table_id, new, column.role))
            self._name(column_id, new)
            return
        found = self.series_of[column_id]
        item_id = series_id(found)
        if item_id in self.series or any(c not in self.outputs for c in found.column_ids):
            return  # it was done, or another calculation makes the rest of the group
        columns = list(dict.fromkeys(c for o in found.column_ids for c in self.outputs[o]))
        groups = {self.target.column(c).group_id for c in columns}
        together = None
        if len(groups) == 1:
            [together] = groups
        whole = together is not None and {c.id for c in self.target.group_columns(together)} == set(
            columns
        )
        if len(columns) > 1 or found.group_id is not None:
            if not whole:
                name = unique_name(found.name, [g.name for g in self.target.replicate_groups])
                self._run(GroupColumns(table_id, columns, name))
                together = self.target.column(columns[0]).group_id
        elif together is not None:
            self._run(UngroupColumns(table_id, columns))
            together = None
        if found.category_id is not None:
            self._categorize(found, together, columns)
        self.series[item_id] = together or columns[0]
        if together is not None and self._custom_group_name(found, calculation):
            self._rename(groups={together: found.name})
        for ours in found.column_ids:
            if ours in self.columns:
                self._name(ours, self.columns[ours])

    def _categorize(self, found: Series, group: str | None, columns: Sequence[str]) -> None:
        assert found.category_id is not None
        table = self.target
        mapped = self.categories.get(found.category_id)
        category = (
            table.category_group(mapped)
            if mapped
            else self.source.category_group(found.category_id)
        ).name
        inside = [
            s.name
            for s in series(table)
            if s.category_id is not None
            and name_key(table.category_group(s.category_id).name) == name_key(category)
        ]
        if group is not None:
            name = table.replicate_group(group).name
            if name_key(name) in {name_key(n) for n in inside}:
                self._run(BulkRename(table.id, groups={group: unique_name(name, inside)}))
            self._run(SetCategory(table.id, [group], category))
        else:
            name = table.column(columns[0]).name
            prefix = f"{category}: "
            short = name[len(prefix) :] if name_key(name).startswith(name_key(prefix)) else name
            if name_key(short) in {name_key(n) for n in inside}:
                new = f"{prefix}{unique_name(short, inside)}"
                self._run(BulkRename(table.id, columns={columns[0]: new}))
            self._run(SetCategory(table.id, [], category, column_ids=[columns[0]]))
        where = next(s for s in series(table) if columns[0] in s.column_ids).category_id
        assert where is not None
        self.categories.setdefault(found.category_id, where)

    def _made_name(self, column_id: str) -> str:
        """The name Curvis gave the calculated column ``column_id``."""
        calculation = self.output_of[column_id]
        output = calculation.output_for(column_id)
        assert output is not None
        try:
            origin = self.source.column(output.source_id)
        except KeyError:
            return ""
        return full_name(self.source, origin) + calculation.suffix

    def _custom_group_name(self, found: Series, calculation: Calculation) -> bool:
        output = calculation.output_for(found.column_ids[0])
        origin = self.series_of.get(output.source_id) if output is not None else None
        if origin is None or found.group_id is None:
            return False
        return name_key(found.name) != name_key(origin.name + calculation.suffix)

    def _name(self, ours: str, theirs: str) -> None:
        """Keep the name of a calculated column that was renamed."""
        column = self.source.column(ours)
        full = full_name(self.source, column)
        if name_key(full) != name_key(self._made_name(ours)):
            others = [n for n in full_names(self.target) if n != self._target_name(theirs)]
            if name_key(column.name) not in {name_key(n) for n in others}:
                self._rename(columns={theirs: column.name})

    def _rename(
        self, columns: Mapping[str, str] | None = None, groups: Mapping[str, str] | None = None
    ) -> None:
        with suppress(CommandError):  # the name is taken: it keeps the one it has
            self._run(BulkRename(self.target.id, columns, groups))

    # --- analyses ------------------------------------------------------------------------

    def _analyze(self, analysis: Analysis) -> None:
        from curvis.analysis.fit.user_analysis import user_equation

        try:
            kind = analysis.analysis_type
        except KeyError:
            raise _LeftOutError("This version of Curvis does not have it.") from None
        chosen = {i: self._input(i) for i in analysis.inputs}
        if kind.uses_x:
            self._x()
        if getattr(analysis.params, "weighting", "") == "1/sd2":
            for ours in analysis.inputs:
                self._error_of(ours)
        if getattr(analysis.params, "interpolate", False) and analysis.params.dilution:  # type: ignore[attr-defined]
            self._column(analysis.params.dilution)  # type: ignore[attr-defined]
        equation = user_equation(analysis.params)
        if equation is not None:
            self._constants(equation_names([equation]))
        new = copied_analysis(analysis, {**self._ids, analysis.id: new_id()})
        inputs = [c.id for c in kind.candidates(self.target) if c.id in chosen.values()]
        if len(inputs) != len(analysis.inputs):
            raise _LeftOutError("Some of the data it uses has no match.")
        new = _with_constants(replace(new, inputs=tuple(inputs)), self.renames)
        problem = kind.problem(self.target) or kind.check(self.target, new.inputs, new.params)
        if problem is not None:
            raise _LeftOutError(problem)
        self.done[analysis.id] = new.id
        self.new_analyses[analysis.id] = new
        ids = self._ids
        for constant in self.doc.constants:
            if constant.link is not None and constant.link.analysis_id == analysis.id:
                name = self.renames[constant.name] = _numbered(constant.name, self.taken)
                self.taken.add(name)
                link = renamed_ref(constant.link, ids)
                self.new_constants.append(ProjectConstant(name, 0.0, constant.unit, link=link))

    def _error_of(self, item_id: str) -> None:
        """Check that a fit weighted by the Error column of a Y column finds its match."""
        found = self.sources[item_id]
        error = error_column_of(self.source, found.column_ids[0])
        if error is None:
            return
        theirs = self._column(error.id)
        members = [s for s in series(self.target) if series_id(s) == self.series[item_id]]
        own = error_column_of(self.target, members[0].column_ids[0])
        if own is None or own.id != theirs:
            raise _LeftOutError(
                f"'{self._target_name(theirs)}' is not the Error column to the right of "
                f"'{members[0].name}'."
            )

    # --- graphs --------------------------------------------------------------------------

    def _graph(self, graph: ChartSpec) -> ChartSpec:
        shown = analyses_shown(graph)
        for analysis_id, label in analysis_labels(self.doc.analyses_of(self.source.id)).items():
            if analysis_id in shown and analysis_id in self.failed:
                raise _LeftOutError(f"It shows '{label}', which is left out.")
        known = {c.id for c in self.source.columns} | set(self.sources)
        kept = []
        for s in graph.series:
            if graph.family is ChartFamily.INTERACTION:
                category = next((c for c in self.source.category_groups if c.id == s.source), None)
                if category is None:
                    continue
                if s.source not in self.categories:
                    raise _LeftOutError(f"The category '{category.name}' has no match.")
            elif s.source not in known:
                continue  # its column was deleted
            else:
                self._input(s.source)
            if s.error_column is not None and s.error_column not in self.columns:
                if s.error_bars is ErrorBars.ERROR_COLUMN and s.error_column in known:
                    self._column(s.error_column)
                bars = ErrorBars.NONE if s.error_bars is ErrorBars.ERROR_COLUMN else s.error_bars
                s = replace(s, error_column=None, error_bars=bars)
            kept.append(s)
        if graph.family is ChartFamily.XY:
            self._x()
        if graph.variant is ChartVariant.HEAT_MAP:
            namer = graph.heat_map.row_names
            if namer in {c.id for c in self.source.columns}:
                self._column(namer)
        old = replace(
            graph,
            series=tuple(kept),
            legend_labels=tuple(x for x in graph.legend_labels if self._same_names(x.sources)),
        )
        new = _copied_graph(old, {**self._ids, graph.id: new_id()})
        new = _titled(new, old, self.source, self.target)
        problem = spec_problem(new)
        if problem is not None:
            raise _LeftOutError(f"{problem[0].upper()}{problem[1:]}.")
        return new

    def _same_names(self, sources: Iterable[str]) -> bool:
        """True if what is called ``sources`` has the same names in the target. A label typed
        for a series would name another one wrongly."""

        def names(table: Table) -> dict[str, str]:
            return {
                **{c.id: c.name for c in table.columns},
                **{g.id: g.name for g in table.replicate_groups},
                **{c.id: c.name for c in table.category_groups},
            }

        ours, theirs, ids = names(self.source), names(self.target), self._ids
        return all(
            s in ours and name_key(ours[s]) == name_key(theirs.get(ids.get(s, ""), ""))
            for s in sources
        )


def _scratch(doc: Document, table_id: str) -> Document:
    """A document like ``doc`` whose table ``table_id`` can be changed."""
    table = doc.table(table_id)
    changing = Table(
        table.name,
        [copy(c) for c in table.columns],  # the arrays are read-only
        [replace(g) for g in table.replicate_groups],
        [replace(c) for c in table.category_groups],
        table.id,
        table.category_factor,
        plate=table.plate,
    )
    return Document(
        tables=[changing if t.id == table_id else t for t in doc.tables],
        constants=list(doc.constants),
        calculations=list(doc.calculations),
        analyses=list(doc.analyses),
        graphs=list(doc.graphs),
    )


__all__ = (
    "NO_CHAIN",
    "LeftOut",
    "PlannedChain",
    "SetChain",
    "duplicate_table",
    "equation_names",
    "has_chain",
    "plan_chain",
)
