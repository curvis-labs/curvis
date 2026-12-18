"""Commands for the equations saved in a project (user-defined curve fits).

Saving, renaming, editing and deleting a project's equation are undoable
(:class:`SetEquation`). Analyses keep their own copy of the equation they fit, so they
do not change when a saved equation does. Equations kept in the Settings are not part
of the document and save like other settings.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from curvis.analysis.fit.user import (
    MAX_EQUATION_NAME,
    MAX_EQUATIONS,
    UserEquation,
    clean_name,
    equation_name_problem,
    find_equation,
)
from curvis.core.commands import Command, CommandError, CommandGroup

if TYPE_CHECKING:
    from curvis.core.document import Document


class SetEquation(Command):
    """Store ``equation`` in the project (adding it, or replacing the one with the same
    id). With ``remove=True`` the equation with that id is removed instead."""

    def __init__(self, equation: UserEquation, summary: str, remove: bool = False) -> None:
        self.equation = equation
        self.remove = remove
        self._summary = summary
        self._old: UserEquation | None = None
        self._at = 0

    def do(self, doc: Document) -> None:
        index = next((i for i, e in enumerate(doc.equations) if e.id == self.equation.id), None)
        if self.remove and index is None:
            raise CommandError("There is no such equation.")
        if not self.remove and index is None and len(doc.equations) >= MAX_EQUATIONS:
            raise CommandError(f"A project can keep at most {MAX_EQUATIONS} equations.")
        self._old = doc.equations[index] if index is not None else None
        equations = list(doc.equations)
        if self.remove:
            assert index is not None
            del equations[index]
        elif index is None:
            equations.append(self.equation)
        else:
            equations[index] = self.equation
        self._at = index if index is not None else len(equations) - 1
        doc.equations = equations

    def undo(self, doc: Document) -> None:
        equations = list(doc.equations)
        if self._old is None:
            del equations[self._at]
        elif self.remove:
            equations.insert(self._at, self._old)
        else:
            equations[self._at] = self._old
        doc.equations = equations

    @property
    def summary(self) -> str:
        return self._summary

    @property
    def touched_nodes(self) -> tuple[str, ...]:
        return ()


def _existing(doc: Document, equation_id: str) -> UserEquation:
    try:
        return doc.equation(equation_id)
    except KeyError:
        raise CommandError("There is no such equation.") from None


def save_equation(doc: Document, equation: UserEquation) -> Command:
    """A command that saves ``equation`` in the project under its name. The equation
    with the same id is replaced; otherwise one with the same name (ignoring case) is
    replaced (the caller asks first)."""
    name = clean_name(equation.name)
    problem = equation_name_problem(name)
    if problem is not None:
        raise CommandError(problem)
    equation = replace(equation, name=name)
    if any(e.id == equation.id for e in doc.equations):
        clash = find_equation([e for e in doc.equations if e.id != equation.id], name)
        if clash is not None:
            raise CommandError(f"There is already an equation called '{clash.name}'.")
        return SetEquation(equation, f"Edit equation '{name}'")
    old = find_equation(doc.equations, name)
    if old is not None:
        return SetEquation(replace(equation, id=old.id), f"Replace equation '{name}'")
    return SetEquation(equation, f"Save equation '{name}'")


def add_equations(doc: Document, equations: list[UserEquation]) -> Command:
    """A command that adds imported ``equations`` to the project in one undo step;
    each replaces an equation of the same name."""
    if not equations:
        raise CommandError("There are no equations to import.")
    commands: list[Command] = []
    pending = list(doc.equations)
    for equation in equations:
        name = clean_name(equation.name)[:MAX_EQUATION_NAME] or "Imported equation"
        old = find_equation(pending, name)
        if old is not None:
            item = replace(equation, name=name, id=old.id)
            pending = [item if e.id == old.id else e for e in pending]
        else:
            item = replace(equation, name=name)
            pending.append(item)
        commands.append(SetEquation(item, f"Import equation '{name}'"))
    if len(pending) > MAX_EQUATIONS:
        raise CommandError(f"A project can keep at most {MAX_EQUATIONS} equations.")
    if len(commands) == 1:
        return commands[0]
    return CommandGroup(f"Import {len(commands)} equations", commands)


def rename_equation(doc: Document, equation_id: str, name: str) -> Command:
    """A command that renames the project's equation ``equation_id``; a name another
    equation of the project has (ignoring case) is refused."""
    old = _existing(doc, equation_id)
    name = clean_name(name)
    problem = equation_name_problem(name)
    if problem is not None:
        raise CommandError(problem)
    other = find_equation([e for e in doc.equations if e.id != equation_id], name)
    if other is not None:
        raise CommandError(f"There is already an equation called '{other.name}'.")
    return SetEquation(replace(old, name=name), f"Rename equation '{old.name}' to '{name}'")


def remove_equation(doc: Document, equation_id: str) -> Command:
    """A command that deletes the project's equation ``equation_id``. Analyses that fit
    it keep their own copy."""
    old = _existing(doc, equation_id)
    return SetEquation(old, f"Delete equation '{old.name}'", remove=True)
