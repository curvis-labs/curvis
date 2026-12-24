"""What the document tab does with graphs from other projects: adding, updating and deleting
them (SPEC.md, Layouts)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from curvis.charts.arrange import free_place
from curvis.charts.layout import LayoutSpec, Panel
from curvis.core import (
    Command,
    CommandError,
    Document,
    LinkedProject,
    PlannedCopy,
    SetLinkedProject,
    UndoEvent,
    anchored_on,
    constants_on,
    copy_graphs,
    graph_name,
    layouts_anchored_on,
    left_without,
    remove_copied_graph,
    update_graphs,
)

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog

    from curvis.compute.linked_updates import LinkedUpdates
    from curvis.compute.source_project import SourceProject
    from curvis.ui.add_from_project_dialog import OtherProject
    from curvis.ui.layout_page import LayoutPage

UP_TO_DATE = "The graphs from other projects are up to date."


def quoted(names: Sequence[str]) -> str:
    """ "“A”", "“A” and “B”", "“A”, “B” and “C”"."""
    marked = [f"“{n}”" for n in names]
    return marked[0] if len(marked) == 1 else f"{', '.join(marked[:-1])} and {marked[-1]}"


class LinkedActions:
    """The document tab's graphs from other projects (a mixin)."""

    document: Document
    path: Path | None
    layout_page: LayoutPage | None
    _layout_id: str | None
    _other_projects: Callable[[], Sequence[OtherProject]]
    """The projects that are open or recent."""
    _updates: LinkedUpdates | None
    _asked_to_update: bool
    """*Update graphs from other projects* was picked: say what comes of it."""

    # provided by DocumentTab
    if TYPE_CHECKING:
        message: Any
        state_changed: Any
        scheduler: Any
        _global_constants: Any
        _p_display: Any

        @property
        def current_layout(self) -> LayoutSpec | None: ...
        def _execute(self, command: Command) -> bool: ...
        def _exec_dialog(self, dialog: QDialog) -> int: ...
        def _confirm(self, dialog: QDialog) -> bool: ...

    def _open_source(self, path: Path) -> SourceProject:
        from curvis.compute.source_project import SourceProject

        return SourceProject(
            path,
            self.scheduler,
            self._global_constants,
            self._p_display,
            self,  # type: ignore[arg-type]
        )

    # --- adding --------------------------------------------------------------------------

    def _linked_at(self, path: Path) -> LinkedProject | None:
        """What was copied from the file ``path`` before."""
        from curvis.compute.linked_updates import locate
        from curvis.ui.add_from_project_dialog import same_file

        folder = self.path.parent if self.path is not None else None
        for project in self.document.linked:
            found = locate(project, folder) or Path(project.path)
            if same_file(found, path):
                return project
        return None

    def add_from_project(self) -> bool:
        """Ask for graphs of another project, copy them into this one and put them on the
        layout shown (one undo step)."""
        from curvis.ui.add_from_project_dialog import AddFromProjectDialog, same_file

        layout_id = self._layout_id
        if layout_id is None or self.scheduler is None:
            return False
        own = self.path
        projects = [p for p in self._other_projects() if own is None or not same_file(p.path, own)]
        dialog = AddFromProjectDialog(
            self.document,
            projects,
            self._open_source,
            self,  # type: ignore[arg-type]
            self._linked_at,
            own,
        )
        plans: list[PlannedCopy] = []

        def keep() -> None:  # while the other project is still open
            if dialog.source is not None and dialog.ticked:
                plans.append(dialog.source.plan(self.document, dialog.ticked, dialog.linked))

        dialog.accepted.connect(keep)
        try:
            if not self._exec_dialog(dialog) or not plans:
                return False
        finally:
            dialog.close_source()
            dialog.deleteLater()
        return self._add_copies(plans[0], layout_id)

    def _add_copies(self, plan: PlannedCopy, layout_id: str) -> bool:
        from curvis.ui.layout_page import new_panel_size

        layout = self.document.layout(layout_id)
        here = {g.id for g in self.document.graphs}
        panels: list[Panel] = []
        for graph in plan.graphs:
            if graph.id in here:
                continue
            size = new_panel_size(layout, graph.aspect)
            panels.append(Panel(graph.id, *free_place(layout, *size), *size))
            layout = layout.with_panels(panels[-1:])
        try:
            command = copy_graphs(self.document, plan, layout_id, panels)
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        if not self._execute(command):
            return False
        if self._updates is not None:
            self._updates.updated(plan.project.id)
        if self.layout_page is not None and self._layout_id == layout_id:
            self.layout_page.view.select([p.id for p in panels])
        n = len(panels)
        count = "1 graph" if n == 1 else f"{n} graphs"
        self.message.emit(f"Added {count} from “{plan.project.name}”.")
        return True

    # --- updating ------------------------------------------------------------------------

    def check_linked(self) -> None:
        """Look whether the originals have changed; the side panel says so."""
        if self.scheduler is None or not (self.document.linked or self._updates):
            return
        if self._updates is None:
            from curvis.compute.linked_updates import LinkedUpdates

            self._updates = LinkedUpdates(
                self.document,
                self._open_source,
                self,  # type: ignore[arg-type]
            )
            self._updates.changed.connect(self._show_updates)
            self._updates.checked.connect(self._on_checked)
        self._updates.check(self.path.parent if self.path is not None else None)

    def _follow_linked(self, event: UndoEvent) -> None:
        """An update that is undone is offered again, and one that is redone is not."""
        if event.kind in ("undo", "redo") and isinstance(event.command, SetLinkedProject):
            self.check_linked()

    def _show_updates(self) -> None:
        from curvis.compute.linked_updates import State

        if self._updates is not None and self.layout_page is not None:
            changed = self._updates.in_state(State.CHANGED)
            self.layout_page.panel.show_updates([p.name for p in changed])

    def update_linked(self) -> bool:
        """Bring the graphs from other projects up to date, and say what came of it."""
        if self.scheduler is None or not self.document.linked:
            return False
        self._asked_to_update = True
        self.check_linked()  # goes on in _on_checked
        return True

    def _on_checked(self) -> None:
        """All files were looked at."""
        if self._asked_to_update:
            self._asked_to_update = False
            self._update_changed()

    def _update_changed(self) -> None:
        from curvis.compute.linked_updates import State

        updates = self._updates
        assert updates is not None
        done, notes = [], []
        for project in updates.in_state(State.CHANGED):
            plan = updates.plan(project)
            if plan is None or not self._execute(update_graphs(self.document, plan)):
                continue
            updates.updated(project.id)
            done.append(project.name)
            if plan.missing:
                they = ("is", "stays", "was") if len(plan.missing) == 1 else ("are", "stay", "were")
                notes.append(
                    f"{quoted(plan.missing)} {they[0]} no longer in “{project.name}” "
                    f"and {they[1]} as {'it' if len(plan.missing) == 1 else 'they'} {they[2]}."
                )
        if missing := updates.in_state(State.MISSING):
            were = "was" if len(missing) == 1 else "were"
            notes.append(
                f"{quoted([p.name for p in missing])} {were} not found. Right-click a graph "
                "from it to pick the file."
            )
        notes += [updates.problem(p.id) for p in updates.in_state(State.UNREADABLE)]
        if done:
            notes.insert(0, f"Updated the graphs from {quoted(done)}.")
        self.message.emit(" ".join(notes) or UP_TO_DATE)

    def _ask_original(self, project: LinkedProject) -> Path | None:
        """Ask where the original of ``project`` is (tests replace this)."""
        from PySide6.QtWidgets import QFileDialog

        from curvis.ui.add_from_project_dialog import PROJECT_FILTER

        name, _ = QFileDialog.getOpenFileName(
            self,  # type: ignore[arg-type]
            f"Pick the file of “{project.name}”",
            project.path,
            PROJECT_FILTER,
        )
        return Path(name) if name else None

    def pick_original(self, graph_id: str) -> bool:
        """Ask for the file that a copied graph came from, and update from it."""
        project = self.document.linked_of(self.document.graph(graph_id).table_id)
        path = self._ask_original(project) if project is not None else None
        if project is None or path is None or self.scheduler is None:
            return False
        source = self._open_source(path)

        def read() -> None:
            self._take_original(project.id, source)
            source.close()
            source.deleteLater()

        def failed(problem: str) -> None:
            self.message.emit(problem)
            source.close()
            source.deleteLater()

        source.ready.connect(read)
        source.failed.connect(failed)
        self.message.emit(f"Reading “{path.stem}”…")
        return True

    def _take_original(self, project_id: str, source: SourceProject) -> None:
        project = next((p for p in self.document.linked if p.id == project_id), None)
        if project is None or source.document is None:
            return
        there = {g.id for g in source.document.graphs}
        copied = [g for g in self.document.graphs if g.table_id in project.table_ids]
        if not any(project.original_id(g.id) in there for g in copied):
            self.message.emit(f"The graphs from “{project.name}” are not in “{source.name}”.")
            return
        plan = source.plan(self.document, project=project)
        if self._execute(update_graphs(self.document, plan)):
            if self._updates is not None:
                self._updates.updated(project_id)
            self.message.emit(f"Updated the graphs from “{source.name}”.")

    # --- deleting ------------------------------------------------------------------------

    def delete_copied_graph(self, graph_id: str) -> bool:
        """Delete a graph from another project, after a warning."""
        from curvis.ui.close_table_dialog import DeleteDialog
        from curvis.ui.layout_actions import on_layouts

        doc = self.document
        project = doc.linked_of(doc.graph(graph_id).table_id)
        if project is None:
            return False
        name = graph_name(doc, graph_id)
        _left, kept, _graphs = left_without(doc, graph_id)
        gone = {a.id for a in doc.analyses if a.table_id in project.table_ids}
        gone -= {a.id for a in kept}
        items = on_layouts(doc, [graph_id])
        if any(g.id != graph_id for g in anchored_on(doc, gone)) or layouts_anchored_on(doc, gone):
            items.append("Its results in the annotations of graphs and layouts")
        if constants := [c.name for c in constants_on(doc, gone)]:
            items.append(f"The values of the constants {quoted(constants)}")
        dialog = DeleteDialog(
            "Delete graph",
            f"Deleting “{name}” removes the copy from this project. "
            f"“{project.name}” is not changed.",
            "Delete graph",
            items,
            self,  # type: ignore[arg-type]
        )
        if not self._confirm(dialog):
            return False
        return self._execute(remove_copied_graph(doc, graph_id))
