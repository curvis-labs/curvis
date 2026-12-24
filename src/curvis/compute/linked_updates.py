"""Whether the other projects that graphs were copied from have changed since (SPEC.md,
Layouts).

:class:`LinkedUpdates` looks at a file only when its modification time or size differs from
what was read last, and then compares its contents: saving the original without changing what
was copied is no update. Nothing in the document changes here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from curvis.compute.source_project import SourceProject, stamp_of
from curvis.core import Document, LinkedProject, PlannedCopy
from curvis.core.linked_projects import Stamp


class State(Enum):
    CHECKING = auto()
    SAME = auto()
    CHANGED = auto()
    MISSING = auto()
    """The file is not where it was."""
    UNREADABLE = auto()


@dataclass
class _Found:
    state: State
    path: Path | None = None
    stamp: Stamp = (0, 0)
    source: SourceProject | None = None
    problem: str = ""


def locate(project: LinkedProject, folder: Path | None) -> Path | None:
    """Where the original is: where it was, or beside this project (``folder``), as when both
    were moved or sent together; None if it is in neither place."""
    path = Path(project.path)
    if path.is_file():
        return path
    name = re.split(r"[\\/]", project.path)[-1]  # the path may be of another system
    beside = folder / name if folder is not None else None
    return beside if beside is not None and beside.is_file() else None


class LinkedUpdates(QObject):
    """Follows the originals of ``document``'s copied graphs."""

    changed = Signal()
    """The state of a project is another one."""
    checked = Signal()
    """No project is being checked any more."""

    def __init__(
        self,
        document: Document,
        open_source: Callable[[Path], SourceProject],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self._open = open_source
        self._found: dict[str, _Found] = {}

    def state(self, project_id: str) -> State:
        found = self._found.get(project_id)
        return found.state if found is not None else State.SAME

    def problem(self, project_id: str) -> str:
        """Why the file cannot be read ("": it can)."""
        found = self._found.get(project_id)
        return found.problem if found is not None else ""

    def in_state(self, state: State) -> list[LinkedProject]:
        return [p for p in self.document.linked if self.state(p.id) is state]

    @property
    def is_checking(self) -> bool:
        return bool(self.in_state(State.CHECKING))

    def check(self, folder: Path | None) -> None:
        """Look at the files again. ``folder`` is where this project is saved."""
        here = {p.id for p in self.document.linked}
        for project_id in [i for i in self._found if i not in here]:
            self._forget(project_id)
        for project in self.document.linked:
            self._check(project, folder)
        self.changed.emit()
        if not self.is_checking:
            self.checked.emit()

    def plan(self, project: LinkedProject) -> PlannedCopy | None:
        """The update of a project that has changed, from the file as it was read; None if
        there is nothing to update any more."""
        found = self._found.get(project.id)
        if found is None or found.state is not State.CHANGED or found.source is None:
            return None
        plan = found.source.plan(self.document, project=project)
        return plan if plan.changed else None

    def updated(self, project_id: str) -> None:
        """The update of a project was put in the document."""
        self._forget(project_id)
        self.changed.emit()

    def close(self) -> None:
        for project_id in list(self._found):
            self._forget(project_id)

    def _forget(self, project_id: str) -> None:
        found = self._found.pop(project_id, None)
        if found is not None and found.source is not None:
            found.source.close()
            found.source.deleteLater()

    def _check(self, project: LinkedProject, folder: Path | None) -> None:
        path = locate(project, folder)
        if path is None:
            self._forget(project.id)
            self._found[project.id] = _Found(State.MISSING)
            return
        try:
            stamp = stamp_of(path)
        except OSError as exc:
            self._forget(project.id)
            self._found[project.id] = _Found(State.UNREADABLE, path, problem=str(exc))
            return
        found = self._found.get(project.id)
        if found is not None and (found.path, found.stamp) == (path, stamp):
            if found.state is State.CHECKING:
                return
            if found.source is not None and found.source.is_ready:
                self._compare(project.id)  # undo may have brought the old data back
                return
        if stamp == project.stamp:
            self._forget(project.id)
            return
        self._forget(project.id)
        source = self._open(path)
        self._found[project.id] = _Found(State.CHECKING, path, stamp, source)
        source.ready.connect(lambda: self._read(project.id, source))
        source.failed.connect(lambda problem: self._failed(project.id, source, problem))

    def _compare(self, project_id: str) -> None:
        found = self._found[project_id]
        project = next((p for p in self.document.linked if p.id == project_id), None)
        if project is None or found.source is None:
            return
        plan = found.source.plan(self.document, project=project)
        found.state = State.CHANGED if plan.changed else State.SAME

    def _read(self, project_id: str, source: SourceProject) -> None:
        found = self._found.get(project_id)
        if found is not None and found.source is source:
            self._compare(project_id)
            self._done()

    def _failed(self, project_id: str, source: SourceProject, problem: str) -> None:
        found = self._found.get(project_id)
        if found is not None and found.source is source:
            found.state, found.problem = State.UNREADABLE, problem
            self._done()

    def _done(self) -> None:
        self.changed.emit()
        if not self.is_checking:
            self.checked.emit()
