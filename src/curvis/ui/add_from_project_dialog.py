"""The Add from project dialog: graphs of another project, to copy into this one (SPEC.md,
Layouts; docs/DESIGN.md, section 14).

The project is one that is open, a recent one, or a file. It is read as it was last saved,
in the background, and never changed. Its graphs are listed under their tables, each with a
small picture.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from curvis.charts.render_qt.layout_view import Source
from curvis.compute.source_project import SourceProject
from curvis.core import Document, LinkedProject, graph_names
from curvis.ui.dialogs import (
    SPACING,
    DialogSkeleton,
    EmptyState,
    Severity,
    buddy_label,
    size_workbench,
)
from curvis.ui.layout_panel import PICTURE, Pictures

ID_ROLE = Qt.ItemDataRole.UserRole
PICK_PROJECT = "Pick the project that has the graphs."
PICK_GRAPHS = "Tick the graphs to add."
NO_GRAPHS = "This project has no graphs."
OWN_PROJECT = "This is the project you are in. Its graphs are in the side panel."
COPIED = "In this project"
"""Beside a graph that was copied before."""
PROJECT_FILTER = "Curvis projects (*.cvp);;All files (*)"


def same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return a == b


@dataclass(frozen=True)
class OtherProject:
    """A project that can be picked."""

    path: Path
    modified: bool = False
    """It is open, with changes that are not saved."""


class AddFromProjectDialog(QDialog):
    """Asks for graphs of one of ``projects`` to copy into ``document``."""

    def __init__(
        self,
        document: Document,
        projects: Sequence[OtherProject],
        open_source: Callable[[Path], SourceProject],
        parent: QWidget | None = None,
        find_project: Callable[[Path], LinkedProject | None] = lambda _path: None,
        own_path: Path | None = None,
    ) -> None:
        """``find_project`` gives what was copied from a file before; ``own_path`` is where
        ``document`` is saved."""
        super().__init__(parent)
        self.setWindowTitle("Add graphs from another project")
        self.document = document
        self._open_source = open_source
        self._find_project = find_project
        self._own_path = own_path
        self._projects: list[OtherProject] = []
        self.source: SourceProject | None = None
        self._problem = ""
        self._items: dict[str, QTreeWidgetItem] = {}
        self.pictures = Pictures(self._graph_source, self)
        self.pictures.ready.connect(self._show_picture)
        self.skeleton = DialogSkeleton(self, "Add graphs")
        assert self.skeleton.ok_button is not None
        self.skeleton.ok_button.setDefault(True)  # it is disabled until a graph is ticked

        row = QHBoxLayout()
        row.setSpacing(SPACING)
        self.project_box = QComboBox(self)
        self.project_box.setPlaceholderText("Pick a project")
        self.browse_button = QPushButton("&Browse…", self)
        self.browse_button.clicked.connect(self.browse)
        row.addWidget(buddy_label("&Project", self.project_box, self))
        row.addWidget(self.project_box, 1)
        row.addWidget(self.browse_button)
        self.skeleton.body.addLayout(row)
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("otherGraphs")
        self.tree.setAccessibleName("Graphs of the project")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(PICTURE)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, self.tree.header().ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(lambda _item, _column: self._update())
        self.tree.itemActivated.connect(self._toggle)
        self.empty = EmptyState(self.tree, "")
        self.skeleton.body.addWidget(self.tree, 1)

        for project in projects:
            self._add_project(project)
        self.project_box.setCurrentIndex(-1)
        self.project_box.currentIndexChanged.connect(self._on_project)
        if self._projects:
            self.project_box.setCurrentIndex(0)
        size_workbench(self)
        (self.tree if self._projects else self.browse_button).setFocus()
        self.finished.connect(lambda _result: self.close_source())
        self._update()

    # --- the project ---------------------------------------------------------------------

    def _add_project(self, project: OtherProject) -> int:
        self._projects.append(project)
        self.project_box.addItem(f"{project.path.stem} · {project.path.parent}")
        index = len(self._projects) - 1
        self.project_box.setItemData(index, str(project.path), Qt.ItemDataRole.ToolTipRole)
        return index

    def _ask_path(self) -> Path | None:
        """Ask for a project file (tests replace this)."""
        shown = self.project
        folder = str(shown.path.parent) if shown is not None else ""
        name, _ = QFileDialog.getOpenFileName(self, "Pick a project", folder, PROJECT_FILTER)
        return Path(name) if name else None

    def browse(self) -> None:
        path = self._ask_path()
        if path is None:
            return
        known = [p.path for p in self._projects]
        index = known.index(path) if path in known else self._add_project(OtherProject(path))
        self.project_box.setCurrentIndex(index)

    @property
    def project(self) -> OtherProject | None:
        index = self.project_box.currentIndex()
        return self._projects[index] if index >= 0 else None

    @property
    def linked(self) -> LinkedProject | None:
        """What was copied from the project shown before."""
        return self._find_project(self.project.path) if self.project is not None else None

    def close_source(self) -> None:
        """Let go of the project that was read."""
        self.pictures.close()
        if self.source is not None:
            self.source.close()
            self.source.deleteLater()
            self.source = None

    def _on_project(self) -> None:
        self.close_source()
        self._problem = ""
        self._items = {}
        self.tree.clear()
        project = self.project
        if (
            project is not None
            and self._own_path is not None
            and same_file(project.path, self._own_path)
        ):
            self._problem = OWN_PROJECT
        elif project is not None:
            source = self.source = self._open_source(project.path)
            source.loaded.connect(lambda: self._on_loaded(source))
            source.ready.connect(lambda: self._on_ready(source))
            source.failed.connect(lambda problem: self._on_failed(source, problem))
        self._update()

    def _on_loaded(self, source: SourceProject) -> None:
        if source is not self.source or source.document is None:
            return
        document, linked = source.document, self.linked
        copied = {linked.original_id(g.id) for g in self.document.graphs} if linked else set()
        blank = QPixmap(PICTURE)
        blank.fill(Qt.GlobalColor.transparent)
        with QSignalBlocker(self.tree):
            for table in document.all_tables:
                graphs = document.graphs_of(table.id)
                if not graphs:
                    continue
                names = graph_names(document, table.id)
                section = QTreeWidgetItem(self.tree, [document.table_label(table.id)])
                section.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = section.font(0)
                font.setBold(True)
                section.setFont(0, font)
                for graph in graphs:
                    name = names[graph.id]
                    text = f"{name} · {graph.title}" if graph.title else name
                    item = QTreeWidgetItem(section, [text])
                    item.setData(0, ID_ROLE, graph.id)
                    item.setIcon(0, QIcon(blank))
                    item.setSizeHint(0, QSize(0, PICTURE.height() + SPACING))
                    if graph.id in copied:
                        item.setText(1, COPIED)
                        item.setFlags(Qt.ItemFlag.NoItemFlags)
                    else:
                        item.setFlags(
                            Qt.ItemFlag.ItemIsEnabled
                            | Qt.ItemFlag.ItemIsSelectable
                            | Qt.ItemFlag.ItemIsUserCheckable
                        )
                        item.setCheckState(0, Qt.CheckState.Unchecked)
                    self._items[graph.id] = item
            self.tree.expandAll()
        engine = source.graph_engine
        if engine is not None:
            engine.state_changed.connect(lambda _graph_id: self._want_pictures())
        self._want_pictures()
        self._update()

    def _on_ready(self, source: SourceProject) -> None:
        if source is self.source:
            self._want_pictures()
            self._update()

    def _on_failed(self, source: SourceProject, problem: str) -> None:
        if source is self.source:
            self._problem = problem
            self._update()

    # --- the graphs ----------------------------------------------------------------------

    def _graph_source(self, graph_id: str) -> Source | None:
        source = self.source
        if source is None or source.document is None or source.graph_engine is None:
            return None
        engine = source.graph_engine
        try:
            spec = source.document.graph(graph_id)
        except KeyError:
            return None
        return Source(
            spec,
            engine.data.get(graph_id),
            engine.errors.get(graph_id, ""),
            engine.is_stale(graph_id),
        )

    def _want_pictures(self) -> None:
        self.pictures.ratio = self.devicePixelRatioF()
        self.pictures.want(list(self._items))

    def _show_picture(self, graph_id: str) -> None:
        item, picture = self._items.get(graph_id), self.pictures.of(graph_id)
        if item is None or picture is None:
            return
        icon = QIcon(picture)
        icon.addPixmap(picture, QIcon.Mode.Disabled)
        icon.addPixmap(picture, QIcon.Mode.Selected)
        with QSignalBlocker(self.tree):
            item.setIcon(0, icon)

    def _toggle(self, item: QTreeWidgetItem) -> None:
        """Enter or a double-click ticks a graph."""
        if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            on = item.checkState(0) == Qt.CheckState.Checked
            item.setCheckState(0, Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)

    def set_ticked(self, graph_ids: Sequence[str]) -> None:
        for graph_id, item in self._items.items():
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                on = graph_id in graph_ids
                item.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    @property
    def ticked(self) -> list[str]:
        """The ids, in the other project, of the graphs ticked."""
        return [i for i, item in self._items.items() if item.checkState(0) == Qt.CheckState.Checked]

    # --- feedback ------------------------------------------------------------------------

    def _update(self) -> None:
        project, source = self.project, self.source
        self.empty.label.setText("")
        if self._problem:
            self.skeleton.set_problem(self._problem, Severity.ERROR)
            return
        if project is None or source is None:
            self.skeleton.set_problem(PICK_PROJECT)
            return
        name = project.path.stem
        if source.document is None:
            self.empty.label.setText(f"Reading “{name}”…")
            self.skeleton.set_problem(f"Reading “{name}”…")
            return
        if not self._items:
            self.empty.label.setText(NO_GRAPHS)
            self.skeleton.set_problem(NO_GRAPHS)
            return
        n = len(self.ticked)
        if not n:
            self.skeleton.set_problem(PICK_GRAPHS)
        elif not source.is_ready:
            self.skeleton.set_problem(f"Calculating the results of “{name}”…")
        else:
            self.skeleton.set_problem(None)
            what = "1 graph is copied with its" if n == 1 else f"{n} graphs are copied with their"
            text, severity = f"{what} data and results. “{name}” is not changed.", Severity.INFO
            if project.modified:
                severity = Severity.WARNING
                text = f"“{name}” has unsaved changes. The graphs are copied as last saved."
            linked = self.linked
            if linked is not None and source.plan(self.document, (), linked).changed:
                severity = Severity.WARNING
                text = f"“{name}” has changed. The graphs copied before are updated, too."
            self.skeleton.set_status(text, severity)
