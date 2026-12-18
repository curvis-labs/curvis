"""Where saved equations (user-defined fits) are kept, for the Analyze dialog.

Equations are kept in **this project** (changed with undoable commands) or in **all
projects** (the Settings, saved at once), as saved styles are. :class:`EquationLibrary`
lists them, saves, renames, deletes, imports and exports them; the Analyze dialog asks
the user and then calls it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from curvis.analysis.fit.user import (
    FIT_FILE_SUFFIX,
    MAX_EQUATION_NAME,
    MAX_EQUATIONS,
    UserEquation,
    clean_name,
    find_equation,
    fit_file_content,
    read_fit_file,
)
from curvis.core import Document
from curvis.core.commands import CommandError

FIT_FILTER = f"Curvis equations (*{FIT_FILE_SUFFIX})"


class Place(StrEnum):
    """Where a saved equation is kept."""

    PROJECT = "project"
    SETTINGS = "settings"

    @property
    def label(self) -> str:
        return "this project" if self is Place.PROJECT else "all projects"


@dataclass(frozen=True)
class Saved:
    equation: UserEquation
    place: Place

    @property
    def key(self) -> str:
        return f"{self.place.value}:{self.equation.id}"


class EquationLibrary:
    """The equations saved in ``document`` and in the Settings (``settings`` reads them,
    ``set_settings`` stores them; without it, equations are kept in the project only).
    Raises :class:`CommandError` with a plain sentence when a change is refused."""

    def __init__(
        self,
        document: Document,
        settings: Callable[[], list[UserEquation]] = list,
        set_settings: Callable[[list[UserEquation]], None] | None = None,
        folder: Path | None = None,
    ) -> None:
        self.document = document
        self._settings = settings
        self._set_settings = set_settings
        self.folder = folder
        """The folder file dialogs open in (the last one used)."""

    @property
    def has_settings(self) -> bool:
        return self._set_settings is not None

    def entries(self) -> list[Saved]:
        """The project's equations, then those of all projects."""
        found = [Saved(e, Place.PROJECT) for e in self.document.equations]
        if self.has_settings:
            found += [Saved(e, Place.SETTINGS) for e in self._settings()]
        return found

    def find(self, key: str) -> Saved | None:
        return next((s for s in self.entries() if s.key == key), None)

    def names(self, place: Place) -> list[str]:
        return [s.equation.name for s in self.entries() if s.place is place]

    def save(self, equation: UserEquation, place: Place) -> Saved:
        """Keep ``equation`` in ``place``: it replaces the equation with its id there,
        or else one with its name."""
        if place is Place.PROJECT:
            from curvis.core.equation_commands import save_equation

            self.document.execute(save_equation(self.document, equation))
            saved = next(
                (e for e in self.document.equations if e.id == equation.id), None
            ) or find_equation(self.document.equations, equation.name)
            assert saved is not None
            return Saved(saved, place)
        equations = self._checked_settings()
        name = clean_name(equation.name)
        equation = replace(equation, name=name)
        index = next((i for i, e in enumerate(equations) if e.id == equation.id), None)
        if index is None:
            old = find_equation(equations, name)
            if old is not None:
                equation = replace(equation, id=old.id)
                index = equations.index(old)
        elif (clash := find_equation(equations[:index] + equations[index + 1 :], name)) is not None:
            raise CommandError(f"There is already an equation called '{clash.name}'.")
        if index is None:
            if len(equations) >= MAX_EQUATIONS:
                raise CommandError(f"The Settings keep at most {MAX_EQUATIONS} equations.")
            equations.append(equation)
        else:
            equations[index] = equation
        self._store(equations)
        return Saved(equation, place)

    def rename(self, saved: Saved, name: str) -> Saved:
        if saved.place is Place.PROJECT:
            from curvis.core.equation_commands import rename_equation

            self.document.execute(rename_equation(self.document, saved.equation.id, name))
            return Saved(self.document.equation(saved.equation.id), saved.place)
        return self.save(replace(saved.equation, name=name), saved.place)

    def delete(self, saved: Saved) -> None:
        if saved.place is Place.PROJECT:
            from curvis.core.equation_commands import remove_equation

            self.document.execute(remove_equation(self.document, saved.equation.id))
            return
        self._store([e for e in self._checked_settings() if e.id != saved.equation.id])

    def import_file(self, path: Path, place: Place) -> list[Saved]:
        """Read the ``.cvfit`` file ``path`` and keep its equations in ``place`` (one
        undo step in a project); each replaces an equation of the same name. Raises
        :class:`CommandError`."""
        try:
            found = read_fit_file(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise CommandError(f"'{path.name}' could not be read: {exc.strerror or exc}.") from None
        except ValueError as exc:
            raise CommandError(f"'{path.name}' could not be imported. {exc}") from None
        found = [
            replace(e, name=clean_name(e.name)[:MAX_EQUATION_NAME] or "Imported equation")
            for e in found
        ]
        if place is Place.PROJECT:
            from curvis.core.equation_commands import add_equations

            self.document.execute(add_equations(self.document, found))
            return [
                Saved(e, place)
                for name in (f.name for f in found)
                if (e := find_equation(self.document.equations, name)) is not None
            ]
        return [self.save(e, place) for e in found]

    @staticmethod
    def export_file(equations: Sequence[UserEquation], path: Path) -> None:
        """Write ``equations`` to the ``.cvfit`` file ``path`` (atomically). Raises
        ``OSError``."""
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(fit_file_content(equations), encoding="utf-8")
        tmp.replace(path)

    def _checked_settings(self) -> list[UserEquation]:
        if self._set_settings is None:
            raise CommandError("Equations cannot be kept in the Settings here.")
        return list(self._settings())

    def _store(self, equations: list[UserEquation]) -> None:
        assert self._set_settings is not None
        self._set_settings(equations)
