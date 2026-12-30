"""The main window: the launcher, one tab per open document, menus and the command palette."""

from __future__ import annotations

import functools
import os
from collections.abc import Callable, Sequence
from enum import Enum, auto
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QCursor,
    QGuiApplication,
    QKeySequence,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QMainWindow,
    QMenu,
    QMessageBox,
    QStackedWidget,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvis import ole
from curvis.charts.annotations import Align
from curvis.charts.arrange import Direction
from curvis.charts.layout import LetterStyle, PageSize
from curvis.charts.spec import AnnotationKind
from curvis.charts.style import SavedStyle
from curvis.core import LAST_TABLE, Document, UndoEvent
from curvis.data import ColumnRole, Table
from curvis.data.plate import WellRole
from curvis.settings import Settings
from curvis.ui.actions import ActionRegistry
from curvis.ui.document_tab import (
    NOT_INTERPOLATED,
    SELECT_A_NUMBER,
    DocumentTab,
    interpolation_problem,
)
from curvis.ui.launcher import SAMPLE_NAMES, LauncherWidget
from curvis.ui.page_setup_dialog import page_label
from curvis.ui.plate.actions import NO_PLATE
from curvis.ui.table import TableView
from curvis.ui.table.view import EXCLUDE_SHORTCUT
from curvis.ui.toolbars import (
    build_layout_toolbar,
    build_main_toolbar,
    build_plate_toolbar,
    build_table_toolbar,
    graph_panel_actions,
    layout_actions,
    results_panel_actions,
    set_tooltips,
)

if TYPE_CHECKING:
    from curvis.analysis.fit.user import UserEquation
    from curvis.compute import JobError, Scheduler
    from curvis.core import Command
    from curvis.data.plate import PlateLayout
    from curvis.io.importers import CsvOptions
    from curvis.io.recovery import RecoveredCopy, RecoveryStore
    from curvis.ui.add_from_project_dialog import OtherProject
    from curvis.ui.autosave import Autosave
    from curvis.ui.embedded import DocumentFigure
    from curvis.ui.updates import UpdateBar, UpdateController

PROJECT_SUFFIX = ".cvp"
PROJECT_FILTER = "Curvis projects (*.cvp)"
IMPORT_FILTER = (
    "Data files (*.csv *.tsv *.txt *.xlsx *.xls *.pzfx *.prism);;"
    "Text data (*.csv *.tsv *.txt);;Excel workbooks (*.xlsx *.xls);;"
    "Prism files (*.pzfx *.prism);;All files (*)"
)

STATUS_MESSAGE_MS = 6000
"""How long a note such as a refused edit stays in the status bar."""

TABLE_ACTIONS = (
    "edit.copy",
    "edit.paste",
    "edit.clear",
    "edit.exclude",
    "edit.include",
    "table.insert_column_left",
    "table.insert_column_right",
    "table.rename_column",
    "table.delete_columns",
    *(f"table.role.{role.name.lower()}" for role in ColumnRole),
    "table.group",
    "table.ungroup",
    "table.set_category",
    "table.remove_category",
    "table.rename_category_factor",
    "table.bulk_rename",
    "table.move_left",
    "table.move_right",
    "table.calculate",
    "table.edit_calculation",
    "table.add_column",
    "analyze.analyze",
    "graph.plot",
    "view.results",
    "view.graph",
    "view.next_pane",
    "view.previous_pane",
)
"""Actions that need a table view in the current tab."""

NO_PROJECT = "Open or create a project first"
NO_TABLE = "Show a table first"
TABLE_BESIDE_PLATE = "Show the table of this plate first"
ON_PLATE = (
    "edit.copy",
    "edit.paste",
    "edit.clear",
    "analyze.analyze",
    "graph.plot",
    "view.results",
    "view.graph",
    "view.next_pane",
    "view.previous_pane",
)
"""The table actions that also work while a plate is shown."""
PLATE_ACTIONS = (
    "plate.number_samples",
    "plate.dilution_series",
    "plate.leave_out",
    "plate.use_again",
    "plate.subtract_blank",
    "plate.readings",
    "plate.save_layout",
    *(f"plate.role.{role.value}" for role in WellRole),
)
"""Actions that need a plate shown in the current tab."""
NOTHING_TO_UNDO = "Nothing to undo"
NOTHING_TO_REDO = "Nothing to redo"
SELECT_TO_GROUP = "Select columns to group"
SELECT_FOR_CATEGORY = "Select columns to set their category"
NO_GRAPH = "There is no graph to delete"
NO_GRAPH_TO_FORMAT = "There is no graph to format"
NO_GRAPH_TO_ANNOTATE = "There is no graph to annotate"
NO_GRAPH_TO_COPY = "There is no graph to copy"
NO_GRAPH_TO_EXPORT = "There is no graph to export"
NO_GRAPH_TO_CHANGE = "There is no graph to change"
NO_GRAPH_TO_RENAME = "There is no graph to rename"
NO_LABELS_TO_EDIT = "There is no graph with a legend to edit"
LEGEND_HIDDEN = "The graph has no legend; turn it on with Show legend in Format graph"
NO_GRAPH_TO_MATCH = "There is no graph to match"
NOTHING_TO_MATCH = "Needs another graph or a saved style"
NO_SAVED_STYLE = "There is no saved style to edit"
NO_GRAPH_TO_COMPARE = "There is no graph to show comparisons on"
NO_COMPARISONS = (
    "Run a t-test, Mann-Whitney U test, one-way ANOVA or Kruskal-Wallis test on this table first"
)
HIDE_COMPARISONS = "&Hide comparisons"
NO_ANALYSIS = {
    "analyze.edit": "There is no analysis to edit",
    "analyze.delete": "There is no analysis to delete",
    "analyze.residuals": "There is no curve fit to plot",
    "analyze.write_interpolated": NOT_INTERPOLATED,
    "analyze.make_constant": SELECT_A_NUMBER,
}
LAST_TAB_SELECTED = "This is the last tab"
FIRST_TAB_SELECTED = "This is the first tab"
LAST_TABLE_SELECTED = "This is the last table"
FIRST_TABLE_SELECTED = "This is the first table"

ANNOTATE_ACTIONS = {
    "graph.annotate.text": (AnnotationKind.TEXT, "Add &text"),
    "graph.annotate.arrow": (AnnotationKind.ARROW, "Add &arrow"),
    "graph.annotate.line": (AnnotationKind.LINE, "Add &line"),
    "graph.annotate.rectangle": (AnnotationKind.RECTANGLE, "Add &rectangle"),
    "graph.annotate.x_line": (AnnotationKind.X_LINE, "Add line at &X"),
    "graph.annotate.y_line": (AnnotationKind.Y_LINE, "Add line at &Y"),
    "graph.annotate.x_band": (AnnotationKind.X_BAND, "Add &band over X"),
    "graph.annotate.y_band": (AnnotationKind.Y_BAND, "A&dd band over Y"),
}
"""The kinds of annotation of the *Annotate graph* menu."""
ALIGN_ACTIONS = {
    "graph.align.left": (Align.LEFT, "Align &left"),
    "graph.align.center": (Align.CENTER, "Align &center"),
    "graph.align.right": (Align.RIGHT, "Align &right"),
    "graph.align.top": (Align.TOP, "Align &top"),
    "graph.align.middle": (Align.MIDDLE, "Align &middle"),
    "graph.align.bottom": (Align.BOTTOM, "Align &bottom"),
}
"""What lines up the selected annotations: with each other, or a single one in the plot."""
NOTHING_TO_ALIGN = "Select an annotation on the graph first"
TWO_PANELS = "Select two or more panels to align"
NO_LETTERS = "The letters of this layout are off"
ONE_LETTER = "Select one panel with a letter first"
LETTER_IN_PLACE = "The letter is in the corner of its panel"
ONLY_ON_GRAPHS = "A line or band at axis values goes on a graph"
THREE_PANELS = "Select three or more panels to distribute"
NO_LAYOUT = "Show a layout first"
NO_PANEL = "Select a panel first"
TWO_GRAPHS = "Select two or more graphs to line up their plots"
NO_SHARED_EDGE = "Align the panels first: none of them start or end at the same place"
NOTHING_TO_ZOOM = "Show a graph or a layout first"
ZOOM_KEYS = {"view.zoom_in": "Ctrl+=", "view.zoom_out": "Ctrl+-", "view.zoom_fit": "Ctrl+0"}
"""They are the keys of these actions only while a layout is shown or the graph is active."""
DELETE_COLUMN_KEY = "Ctrl+-"
"""It deletes columns only while the table is active."""
ONE_PANEL = "Select one panel with a graph first"
COPIED_GRAPH = "This graph is from another project, where its table is"
NOTHING_LINKED = "There are no graphs from other projects"
ONE_IMAGE = "Select one panel with an image first"
NOTHING_ON_LAYOUT = "Put a graph on the layout first"
LAYOUT_ACTIONS = (
    "layout.rename",
    "layout.delete",
    "layout.page",
    "layout.page_setup",
    "layout.letters",
    "layout.annotate",
    "layout.text",
    "layout.import_image",
    "layout.add_from_project",
    "layout.copy",
    "layout.export",
)
"""Actions that need a layout shown in the current tab."""
PAGE_ACTIONS = {
    f"layout.page.{size.value}": size for size in PageSize if size is not PageSize.CUSTOM
}
"""The page sizes of the *Page size* menu."""
LETTER_ACTIONS = {
    f"layout.letters.{style.value}": (style, "&None" if style is LetterStyle.NONE else style.label)
    for style in LetterStyle
}
"""The styles of the *Letters* menu."""
DISTRIBUTE_ACTIONS = {
    "layout.distribute.horizontal": (Direction.HORIZONTAL, "Distribute &horizontally"),
    "layout.distribute.vertical": (Direction.VERTICAL, "Distribute &vertically"),
}

ANALYSIS_ACTIONS = ("analyze.edit", "analyze.delete")
"""Actions that need an analysis shown in the Results panel."""


FORMULA_WARM_UP = "formula:warm-up"
"""Scheduler node that builds the formula parser after start-up. Its result is ignored;
if it fails, the first formula builds the parser instead and reports the problem."""

FORMULA_WARM_UP_DELAY_MS = 1000
"""Delay after the window is shown, so the warm-up does not compete with start-up."""


class SaveChoice(Enum):
    """Answer to "Save changes to 'X'?"."""

    SAVE = auto()
    DISCARD = auto()
    CANCEL = auto()


def _file_key(path: Path) -> str:
    """Key that treats two spellings of the same file as equal."""
    return os.path.normcase(str(path.resolve(strict=False)))


DISCARD_RECOVERED_QUESTION = "Discard the recovered copy of '{name}'? Its changes are lost."
FILE_CHANGED_QUESTION = (
    "'{name}' was changed after this recovered copy was made. Save the recovered project "
    "over it anyway?"
)


def _mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


class MainWindow(QMainWindow):
    """Top-level window with one tab per open document.

    With a ``recovery`` store, every open project with unsaved changes gets a recovery
    copy at the interval set in Settings (:mod:`curvis.ui.autosave`), and the launcher
    offers the copies a session that did not close normally left behind.
    """

    warm_up_done = Signal()
    """The formula warm-up job has finished (or failed): start-up is over."""

    def __init__(
        self,
        settings: Settings | None = None,
        parent: QWidget | None = None,
        *,
        recovery: RecoveryStore | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Curvis")
        self.resize(1200, 800)
        self.settings = settings if settings is not None else Settings()
        self.registry = ActionRegistry(self)
        self._scheduler: Scheduler | None = None
        self._pending_opens: dict[str, Path] = {}  # scheduler node -> file
        # scheduler node -> (file, tab and table to import into; None for a new project)
        self._pending_imports: dict[str, tuple[Path, DocumentTab | None, str | None]] = {}
        self._untitled_count = 0
        self.recovery = recovery
        self._autosave: Autosave | None = None
        self._pending_recoveries: dict[str, RecoveredCopy] = {}  # scheduler node -> copy
        self._sample_menu: QMenu | None = None
        self._table_actions_created = False
        self._active = "table"
        """What Ctrl+- and its like are for (:meth:`_share_keys`): "table", "graph", "layout"
        or "" (nothing)."""

        self.launcher = LauncherWidget(self)
        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("documentTabs")
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.stack = QStackedWidget(self)
        self.stack.addWidget(self.launcher)
        self.stack.addWidget(self.tabs)
        # The update bar (curvis.ui.updates) goes above the stack when an update is found.
        central = QWidget(self)
        self._central_layout = QVBoxLayout(central)
        self._central_layout.setContentsMargins(0, 0, 0, 0)
        self._central_layout.setSpacing(0)
        self._central_layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self._update_bar: UpdateBar | None = None
        self._updates: UpdateController | None = None

        self._create_actions()
        self._create_menus()
        self.main_toolbar: QToolBar | None = None
        self.table_toolbar: QToolBar | None = None
        self.plate_toolbar: QToolBar | None = None
        self.layout_toolbar: QToolBar | None = None

        self.launcher.new_requested.connect(self.new_document)
        self.launcher.tile_chosen.connect(self.new_from_sample)
        self.launcher.open_requested.connect(self.open_document)
        self.launcher.recent_chosen.connect(self.open_path)
        self.launcher.remove_requested.connect(self.settings.remove_recent_project)
        self.launcher.recovered_open_requested.connect(self.open_recovered)
        self.launcher.recovered_discard_requested.connect(self.discard_recovered)
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        self.tabs.tabCloseRequested.connect(self._on_tab_close_requested)
        self.settings.changed.connect(self._on_setting_changed)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.focusChanged.connect(self._on_focus_changed)

        self._refresh_recent()
        self._start_recovery()
        self._update_state()

    def _start_recovery(self) -> None:
        """Lock this session's recovery folder and list what a crashed session left."""
        if self.recovery is None:
            return
        try:
            self.recovery.start()
        except OSError:
            self.recovery = None  # an unusable app data folder must not stop the app
            return
        self.launcher.set_recovered(self.recovery.scan())

    @property
    def autosave(self) -> Autosave | None:
        """Writes the recovery copies; made with the first tab (it needs the scheduler)."""
        if self._autosave is None and self.recovery is not None:
            from curvis.ui.autosave import MINUTE_MS, Autosave

            self._autosave = Autosave(
                self.recovery, self.scheduler, self.settings.autosave_minutes * MINUTE_MS, self
            )
            self._autosave.failed.connect(self._show_status)
        return self._autosave

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt API)
        # The main toolbar is made when the window is first shown, not with the shell,
        # so building the window stays quick; it is in place before the first paint.
        self._ensure_main_toolbar()
        super().showEvent(event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt API)
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            tab = self.tabs.currentWidget() if hasattr(self, "tabs") else None
            if isinstance(tab, DocumentTab) and tab.current_layout is not None:
                tab.check_linked()  # another project may have been saved meanwhile

    def _ensure_main_toolbar(self) -> QToolBar:
        """The main toolbar, made on first use (first show, or the table toolbar)."""
        if self.main_toolbar is None:
            self.main_toolbar = build_main_toolbar(self, self.registry)
        return self.main_toolbar

    # --- actions and menus ----------------------------------------------------------

    def _create_actions(self) -> None:
        r = self.registry
        k = QKeySequence.StandardKey
        r.register("file.new", "&New project", self.new_document, category="File", shortcut=k.New)
        r.register("file.open", "&Open…", self.open_document, category="File", shortcut=k.Open)
        r.register(
            "file.import",
            "&Import data…",
            self.import_data,
            category="File",
            shortcut="Ctrl+Shift+I",
        )
        r.register(
            "file.export_data",
            "&Export data…",
            self._tab_call(DocumentTab.export_data),
            category="File",
        )
        r.register("file.save", "&Save", self.save_current, category="File", shortcut=k.Save)
        r.register(
            "file.save_as",
            "Save &as…",
            self.save_current_as,
            category="File",
            shortcut="Ctrl+Shift+S",
        )
        r.register(
            "file.close",
            "&Close project",
            self.close_current,
            category="File",
            shortcut="Ctrl+W",
        )
        r.register(
            "file.quit",
            "&Quit",
            self.close,
            category="File",
            shortcut="Ctrl+Q",
            menu_role=QAction.MenuRole.QuitRole,
        )
        r.register("edit.undo", "&Undo", self.undo, category="Edit", shortcut=k.Undo)
        r.register("edit.redo", "&Redo", self.redo, category="Edit", shortcut=k.Redo)
        r.register(
            "edit.settings",
            "Se&ttings…",
            self.show_settings,
            category="Edit",
            shortcut="Ctrl+,",
            menu_role=QAction.MenuRole.PreferencesRole,
        )
        r.register(
            "help.check_updates",
            "Check for &updates…",
            self.check_for_updates,
            category="Help",
            menu_role=QAction.MenuRole.ApplicationSpecificRole,
        )
        r.register(
            "help.about",
            "&About Curvis",
            self.show_about,
            category="Help",
            menu_role=QAction.MenuRole.AboutRole,
        )
        r.register(
            "view.command_palette",
            "&Command palette…",
            self.show_command_palette,
            category="View",
            shortcut="Ctrl+K",
        )

    def _create_menus(self) -> None:
        a = self.registry.action
        file_menu = self.menuBar().addMenu("&File")
        file_menu.setToolTipsVisible(True)  # why Close table… is disabled
        file_menu.addAction(a("file.new"))
        file_menu.addActions([a("file.open"), a("file.import")])
        # The samples' menu and actions are made when first needed (start-up time).
        file_menu.aboutToShow.connect(self.ensure_sample_actions)
        file_menu.addSeparator()
        file_menu.addActions([a("file.save"), a("file.save_as"), a("file.export_data")])
        file_menu.addSeparator()
        file_menu.addActions([a("file.close"), a("file.quit")])
        self._file_menu = file_menu
        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.addActions([a("edit.undo"), a("edit.redo")])
        edit_menu.addSeparator()
        self._edit_menu = edit_menu
        self._settings_separator = edit_menu.addSeparator()
        edit_menu.addAction(a("edit.settings"))
        view_menu = self.menuBar().addMenu("&View")
        view_menu.setToolTipsVisible(True)
        view_menu.addAction(a("view.command_palette"))
        self._view_menu = view_menu
        help_menu = self.menuBar().addMenu("&Help")
        help_menu.addAction(a("help.check_updates"))
        help_menu.addSeparator()
        help_menu.addAction(a("help.about"))
        self._help_menu = help_menu

    def _create_table_actions(self) -> None:
        """Actions and menus for tables, made when the first document opens.

        The launcher does not need them, so the window shell stays quick to build.
        """
        if self._table_actions_created:
            return
        self._table_actions_created = True
        r = self.registry
        k = QKeySequence.StandardKey
        r.register(
            "edit.copy",
            "&Copy",
            self._tab_call(DocumentTab.copy),
            category="Edit",
            shortcut=k.Copy,
        )
        r.register(
            "edit.paste",
            "&Paste",
            self._edit_call(DocumentTab.paste_readings, TableView.paste),
            category="Edit",
            shortcut=k.Paste,
        )
        r.register(
            "edit.clear",
            "C&lear cells",
            self._edit_call(DocumentTab.clear_readings, TableView.clear_selected_cells),
            category="Edit",
            shortcut=k.Delete,
        )
        r.register(
            "edit.exclude",
            "E&xclude or include values",
            self._table_call(TableView.exclude_selected),
            category="Edit",
            shortcut=EXCLUDE_SHORTCUT,
        )
        r.register(
            "edit.include",
            "&Include values",
            self._table_call(TableView.include_selected),
            category="Edit",
        )
        r.register(
            "table.insert_column_left",
            "Insert column &left",
            self._table_call(TableView.insert_column_left),
            category="Table",
        )
        r.register(
            "table.insert_column_right",
            "Insert column &right",
            self._table_call(TableView.insert_column_right),
            category="Table",
            shortcut="Ctrl+Shift+=",
        )
        r.register(
            "table.rename_column",
            "Re&name column",
            self._table_call(TableView.rename_current_column),
            category="Table",
        )
        r.register(
            "table.delete_columns",
            "&Delete column",
            self._table_call(TableView.delete_selected_columns),
            category="Table",
            shortcut=DELETE_COLUMN_KEY,
        )
        for action_id, text, method in (
            ("view.zoom_in", "Zoom &in", DocumentTab.zoom_in),
            ("view.zoom_out", "Zoom &out", DocumentTab.zoom_out),
            ("view.zoom_fit", "Zoom to &fit", DocumentTab.zoom_to_fit),
        ):
            r.register(action_id, text, self._tab_call(method), category="View")
        for role in ColumnRole:
            r.register(
                f"table.role.{role.name.lower()}",
                f"Set column role to {role.value}",
                self._table_call(TableView.set_role_of_selected, role),
                category="Table",
            )
        r.register(
            "table.group",
            "&Group as replicates…",
            self._table_call(TableView.group_selected),
            category="Table",
            shortcut="Ctrl+G",
        )
        r.register(
            "table.ungroup",
            "&Ungroup",
            self._table_call(TableView.ungroup_selected),
            category="Table",
            shortcut="Ctrl+Shift+G",
        )
        r.register(
            "table.set_category",
            "Set &category…",
            self._table_call(TableView.set_category_of_selected),
            category="Table",
        )
        r.register(
            "table.remove_category",
            "Remove from categor&y",
            self._table_call(TableView.remove_category_of_selected),
            category="Table",
        )
        r.register(
            "table.rename_category_factor",
            "Rename category &factor…",
            self._table_call(TableView.rename_category_factor),
            category="Table",
        )
        r.register(
            "table.move_left",
            "Move column or group &left",
            self._table_call(TableView.move_selected_left),
            category="Table",
            shortcut="Alt+Shift+Left",
        )
        r.register(
            "table.move_right",
            "Move column or group righ&t",
            self._table_call(TableView.move_selected_right),
            category="Table",
            shortcut="Alt+Shift+Right",
        )
        r.register(
            "table.bulk_rename",
            "&Bulk rename…",
            self._table_call(TableView.bulk_rename),
            category="Table",
            shortcut="Ctrl+Shift+R",
        )
        r.register(
            "table.calculate",
            "Ca&lculate…",
            self._tab_call(DocumentTab.calculate),
            category="Table",
            shortcut="Ctrl+Shift+K",
        )
        r.register(
            "table.edit_calculation",
            "&Edit calculation…",
            self._tab_call(DocumentTab.edit_calculation),
            category="Table",
            shortcut="Ctrl+Shift+E",
        )
        r.register(
            "table.constants",
            "C&onstants…",
            self.show_constants,
            category="Table",
        )
        r.register(
            "table.add_column",
            "&Add column",
            self._table_call(TableView.add_column),
            category="Table",
        )
        r.register("graph.plot", "&Plot…", self._tab_call(DocumentTab.plot), category="Graph")
        r.register(
            "graph.delete",
            "&Delete graph",
            self._tab_call(DocumentTab.delete_graph),
            category="Graph",
        )
        r.register(
            "graph.rename",
            "&Rename graph",
            self._tab_call(DocumentTab.rename_graph),
            category="Graph",
            shortcut="Ctrl+Shift+M",
        )
        r.register(
            "graph.legend_labels",
            "Edit le&gend labels",
            self._tab_call(DocumentTab.edit_legend_label),
            category="Graph",
        )
        r.register(
            "graph.format",
            "&Format graph…",
            self._tab_call(DocumentTab.format_graph),
            category="Graph",
            shortcut="Ctrl+Shift+F",
        )
        r.register(
            "graph.match_style",
            "&Match style…",
            self._tab_call(DocumentTab.match_style),
            category="Graph",
            shortcut="Ctrl+Shift+L",
        )
        r.register(
            "graph.edit_style",
            "&Edit style…",
            self._tab_call(DocumentTab.edit_style),
            category="Graph",
        )
        r.register(
            "graph.import_style",
            "&Import style…",
            self._tab_call(DocumentTab.import_style_action),
            category="Graph",
        )
        r.register(
            "graph.copy",
            "Cop&y graph",
            self._tab_call(DocumentTab.copy_graph),
            category="Graph",
            shortcut="Ctrl+Shift+C",
        )
        if ole.AVAILABLE:
            r.register(
                "graph.copy_with_data",
                "Copy &with data",
                self._tab_call(DocumentTab.copy_graph_with_data),
                category="Graph",
            )
        r.register(
            "graph.export",
            "&Export graph…",
            self._tab_call(DocumentTab.export_graph),
            category="Graph",
            shortcut="Ctrl+Shift+X",
        )
        r.register(
            "graph.type",
            "Change graph &type…",
            self._tab_call(DocumentTab.change_graph_type),
            category="Graph",
        )
        comparisons = r.register(
            "graph.comparisons",
            "Show &comparisons",
            self.show_comparisons_menu,
            category="Graph",
        )
        self.comparisons_menu = QMenu("Show &comparisons", self)
        self.comparisons_menu.aboutToShow.connect(self._fill_comparisons_menu)
        comparisons.setMenu(self.comparisons_menu)
        annotate = r.register(
            "graph.annotate", "&Annotate graph", self.show_annotate_menu, category="Graph"
        )
        self.annotate_menu = QMenu("&Annotate graph", self)
        for action_id, (kind, text) in ANNOTATE_ACTIONS.items():
            r.register(action_id, text, self._annotate_call(kind), category="Annotate graph")
            if kind is AnnotationKind.X_LINE:
                self.annotate_menu.addSeparator()
            self.annotate_menu.addAction(r.action(action_id))
        self.annotate_menu.addSeparator()
        for action_id, (how, text) in ALIGN_ACTIONS.items():
            r.register(action_id, text, self._align_call(how), category="Align")
        self.align_menu = self.annotate_menu.addMenu("Align a&nnotations")
        self.align_menu.setToolTipsVisible(True)
        self.align_menu.addActions([r.action(action_id) for action_id in ALIGN_ACTIONS])
        self.align_menu.insertSeparator(r.action("graph.align.top"))
        annotate.setMenu(self.annotate_menu)
        r.register(
            "view.results",
            "&Results panel",
            self._tab_call(DocumentTab.show_results),
            category="View",
        )
        r.register(
            "view.next_pane",
            "Ne&xt pane",
            self._tab_call(functools.partial(DocumentTab.focus_next_pane, step=1)),
            category="View",
            shortcut="F6",
        )
        r.register(
            "view.previous_pane",
            "Previous pa&ne",
            self._tab_call(functools.partial(DocumentTab.focus_next_pane, step=-1)),
            category="View",
            shortcut="Shift+F6",
        )
        r.register(
            "view.graph",
            "&Graph panel",
            self._tab_call(DocumentTab.show_graph),
            category="View",
        )
        r.register(
            "analyze.analyze",
            "&Analyze…",
            self._tab_call(DocumentTab.analyze),
            category="Analyze",
            shortcut="Ctrl+Shift+A",
        )
        r.register(
            "analyze.edit",
            "&Edit analysis…",
            self._tab_call(DocumentTab.edit_analysis),
            category="Analyze",
        )
        r.register(
            "analyze.delete",
            "&Delete analysis",
            self._tab_call(DocumentTab.delete_analysis),
            category="Analyze",
        )
        r.register(
            "analyze.residuals",
            "Plot &residuals",
            self._tab_call(DocumentTab.plot_residuals),
            category="Analyze",
        )
        r.register(
            "analyze.write_interpolated",
            "&Write interpolated X to the table",
            self._tab_call(DocumentTab.write_interpolated),
            category="Analyze",
        )
        r.register(
            "analyze.make_constant",
            "Make &constant from result…",
            self._tab_call(DocumentTab.make_constant),
            category="Analyze",
        )
        r.register(
            "table.new",
            "New &table",
            self._tab_call(DocumentTab.new_table),
            category="File",
            shortcut="Ctrl+Shift+N",
        )
        r.register(
            "plate.new", "New &plate…", self._tab_call(DocumentTab.new_plate), category="File"
        )
        r.register(
            "table.rename",
            "&Rename table",
            self._tab_call(DocumentTab.rename_table),
            category="File",
        )
        r.register(
            "table.duplicate",
            "D&uplicate table",
            self._tab_call(DocumentTab.duplicate_table),
            category="File",
        )
        r.register(
            "table.duplicate_empty",
            "Duplicate table without &data",
            self._tab_call(functools.partial(DocumentTab.duplicate_table, with_data=False)),
            category="File",
        )
        r.register(
            "table.apply",
            "&Apply to another table…",
            self._tab_call(DocumentTab.apply_to_table),
            category="File",
        )
        r.register(
            "table.move_table_left",
            "Move table le&ft",
            self._tab_call(functools.partial(DocumentTab.move_selected_table, step=-1)),
            category="View",
        )
        r.register(
            "table.move_table_right",
            "Move table righ&t",
            self._tab_call(functools.partial(DocumentTab.move_selected_table, step=1)),
            category="View",
        )
        r.register(
            "table.close",
            "Close ta&ble…",
            self._tab_call(DocumentTab.close_table),
            category="File",
        )
        r.register(
            "table.next",
            "&Next table",
            self._tab_call(functools.partial(DocumentTab.select_next_table, step=1)),
            category="View",
            shortcut="Ctrl+PgDown",
        )
        r.register(
            "table.previous",
            "Pre&vious table",
            self._tab_call(functools.partial(DocumentTab.select_next_table, step=-1)),
            category="View",
            shortcut="Ctrl+PgUp",
        )
        self._register_plate_actions()
        self._register_layout_actions()
        a = self.registry.action
        self._edit_menu.insertActions(
            self._settings_separator,
            [
                a("edit.copy"),
                a("edit.paste"),
                a("edit.clear"),
                a("edit.exclude"),
                a("edit.include"),
            ],
        )
        table_menu = QMenu("&Table", self)
        self.menuBar().insertMenu(self._view_menu.menuAction(), table_menu)
        table_menu.addActions(
            [
                a("table.add_column"),
                a("table.insert_column_left"),
                a("table.insert_column_right"),
                a("table.rename_column"),
                a("table.delete_columns"),
            ]
        )
        role_menu = table_menu.addMenu("Column &role")
        for role in ColumnRole:
            role_menu.addAction(a(f"table.role.{role.name.lower()}"))
        table_menu.addSeparator()
        table_menu.addActions(
            [
                a("table.group"),
                a("table.ungroup"),
                a("table.set_category"),
                a("table.remove_category"),
                a("table.rename_category_factor"),
            ]
        )
        table_menu.addSeparator()
        table_menu.addActions([a("table.move_left"), a("table.move_right")])
        table_menu.addAction(a("table.bulk_rename"))
        table_menu.addSeparator()
        table_menu.addActions(
            [a("table.calculate"), a("table.edit_calculation"), a("table.constants")]
        )
        self._add_plate_menu()
        analyze_menu = QMenu("&Analyze", self)
        self.menuBar().insertMenu(self._view_menu.menuAction(), analyze_menu)
        analyze_menu.addAction(a("analyze.analyze"))
        analyze_menu.addSeparator()
        analyze_menu.addActions(
            [
                a("analyze.edit"),
                a("analyze.residuals"),
                a("analyze.write_interpolated"),
                a("analyze.make_constant"),
                a("analyze.delete"),
            ]
        )
        graph_menu = QMenu("&Graph", self)
        self.menuBar().insertMenu(self._view_menu.menuAction(), graph_menu)
        graph_menu.addAction(a("graph.plot"))
        graph_menu.addSeparator()
        graph_menu.addActions(
            [
                a("graph.type"),
                a("graph.comparisons"),
                a("graph.rename"),
                a("graph.legend_labels"),
                a("graph.annotate"),
                a("graph.format"),
                a("graph.match_style"),
                a("graph.copy"),
                *([a("graph.copy_with_data")] if ole.AVAILABLE else []),
                a("graph.export"),
            ]
        )
        self._add_layout_menu(graph_menu)
        styles_menu = graph_menu.addMenu("&Styles")
        styles_menu.addActions([a("graph.edit_style"), a("graph.import_style")])
        graph_menu.addSeparator()
        graph_menu.addAction(a("graph.delete"))
        self._view_menu.insertActions(
            self._view_menu.actions()[0],
            [a("view.results"), a("view.graph"), a("view.next_pane"), a("view.previous_pane")],
        )
        self._view_menu.insertSeparator(a("view.command_palette"))
        self._view_menu.insertActions(
            a("view.command_palette"),
            [
                a("table.next"),
                a("table.previous"),
                a("table.move_table_left"),
                a("table.move_table_right"),
            ],
        )
        self._view_menu.insertSeparator(a("view.command_palette"))
        self._view_menu.insertActions(a("view.command_palette"), [a(i) for i in ZOOM_KEYS])
        self._view_menu.insertSeparator(a("view.command_palette"))
        before = self._sample_menu.menuAction() if self._sample_menu else a("file.open")
        table_actions = [
            a(f"table.{name}")
            for name in ("new", "rename", "duplicate", "duplicate_empty", "apply")
        ]
        table_actions.insert(1, a("plate.new"))
        self._file_menu.insertActions(before, [*table_actions, a("layout.new")])
        self._file_menu.insertAction(a("file.close"), a("table.close"))
        self._ensure_main_toolbar()  # first in the row
        self.table_toolbar = build_table_toolbar(self, self.registry)
        self.plate_toolbar = build_plate_toolbar(self, self.registry)
        self.layout_toolbar = build_layout_toolbar(self, self.registry)

    def _register_plate_actions(self) -> None:
        r = self.registry
        for action_id, text, method in (
            ("plate.number_samples", "&Number samples…", DocumentTab.number_samples),
            ("plate.dilution_series", "&Dilution series…", DocumentTab.dilution_series),
            ("plate.use_again", "&Use left-out wells again", DocumentTab.use_wells),
            ("plate.save_layout", "&Save plate layout…", DocumentTab.save_plate_layout),
            ("plate.manage_layouts", "&Manage plate layouts…", DocumentTab.manage_plate_layouts),
        ):
            r.register(action_id, text, self._tab_call(method), category="Plate")
        # The keys of Exclude values, which is disabled while a plate is shown.
        r.register(
            "plate.leave_out",
            "&Leave out",
            self._tab_call(DocumentTab.leave_out_wells),
            category="Plate",
            shortcut=EXCLUDE_SHORTCUT,
        )
        for role in WellRole:
            r.register(
                f"plate.role.{role.value}",
                f"Set wells to {role.value}",
                self._tab_call(functools.partial(DocumentTab.set_well_role, role=role)),
                category="Plate",
            )
        for action_id, text, method in (
            ("plate.subtract_blank", "Subtract the mean &blank", DocumentTab.subtract_blank),
            ("plate.readings", "&Color by reading", DocumentTab.switch_coloring),
        ):
            r.register(action_id, text, self._tab_call(method), category="Plate").setCheckable(True)
        r.register(
            "plate.switch",
            "Show the &table",
            self._tab_call(DocumentTab.switch_plate),
            category="Plate",
            shortcut="Ctrl+Shift+P",
        )
        layouts = r.register(
            "plate.layouts", "Plate la&youts", self._show_plate_layouts, category="Plate"
        )
        self.plate_layouts_menu = QMenu("Plate la&youts", self)
        self.plate_layouts_menu.setToolTipsVisible(True)
        self.plate_layouts_menu.aboutToShow.connect(self._fill_plate_layouts_menu)
        layouts.setMenu(self.plate_layouts_menu)

    def _add_plate_menu(self) -> None:
        a = self.registry.action
        menu = QMenu("&Plate", self)
        menu.setToolTipsVisible(True)
        self.menuBar().insertMenu(self._view_menu.menuAction(), menu)
        roles = menu.addMenu("Well &role")
        roles.setToolTipsVisible(True)
        roles.addActions([a(f"plate.role.{role.value}") for role in WellRole])
        menu.addActions([a("plate.number_samples"), a("plate.dilution_series")])
        menu.addSeparator()
        menu.addActions([a("plate.leave_out"), a("plate.use_again"), a("plate.subtract_blank")])
        menu.addSeparator()
        menu.addActions([a("plate.save_layout"), a("plate.layouts"), a("plate.manage_layouts")])
        menu.addSeparator()
        menu.addActions([a("plate.readings"), a("plate.switch")])

    def _fill_plate_layouts_menu(self) -> None:
        menu, tab = self.plate_layouts_menu, self.current_tab
        menu.clear()
        menu.addAction(self.registry.action("plate.save_layout"))
        if tab is not None:
            tab.fill_plate_layouts_menu(menu)
        menu.addSeparator()
        menu.addAction(self.registry.action("plate.manage_layouts"))

    def _show_plate_layouts(self) -> None:
        """Open the saved plate layouts under their button (or at the pointer)."""
        toolbar = self.plate_toolbar
        button = toolbar.widgetForAction(self.registry.action("plate.layouts")) if toolbar else None
        if isinstance(button, QToolButton) and button.isVisible():
            button.showMenu()
        else:
            self.plate_layouts_menu.popup(QCursor.pos())

    def _register_layout_actions(self) -> None:
        r = self.registry
        for action_id, text, method in (
            ("layout.new", "New la&yout", DocumentTab.new_layout),
            ("layout.rename", "&Rename layout", DocumentTab.rename_layout),
            ("layout.delete", "&Delete layout…", DocumentTab.delete_layout),
            ("layout.page_setup", "Page &setup…", DocumentTab.page_setup),
            ("layout.go_to_graph", "&Go to graph", DocumentTab.go_to_graph),
            ("layout.import_image", "&Import image…", DocumentTab.import_images),
            ("layout.add_from_project", "Add &from project…", DocumentTab.add_from_project),
            ("layout.update_linked", "&Update graphs from projects", DocumentTab.update_linked),
            ("layout.crop_image", "&Crop image…", DocumentTab.crop_image),
            ("layout.export", "E&xport layout…", DocumentTab.export_layout),
            ("layout.remove_panels", "Re&move from layout", DocumentTab.remove_selected_panels),
        ):
            r.register(action_id, text, self._tab_call(method), category="Layout")
        # The keys of Copy graph, which is disabled while a layout is shown.
        r.register(
            "layout.copy",
            "Cop&y layout",
            self._tab_call(DocumentTab.copy_layout),
            category="Layout",
            shortcut="Ctrl+Shift+C",
        )
        if ole.AVAILABLE:
            r.register(
                "layout.copy_with_data",
                "Copy &with data",
                self._tab_call(DocumentTab.copy_layout_with_data),
                category="Layout",
            )
        r.register(
            "layout.text",
            "Letters and anno&tations…",
            self._tab_call(DocumentTab.format_layout_text),
            category="Layout",
        )
        letter = r.register(
            "layout.letter_panels",
            "&Letter the panel",
            self._tab_call(DocumentTab.toggle_letters),
            category="Layout",
        )
        letter.setCheckable(True)
        line_up = r.register(
            "layout.line_up",
            "Line &up plots",
            self._tab_call(DocumentTab.toggle_line_up),
            category="Align",
        )
        line_up.setCheckable(True)
        r.register(
            "layout.move_letter",
            "Mo&ve letter",
            self._tab_call(DocumentTab.move_letter),
            category="Layout",
        )
        r.register(
            "layout.reset_letter",
            "Put letter &back",
            self._tab_call(DocumentTab.reset_letters),
            category="Layout",
        )
        letters = r.register(
            "layout.letters",
            "&Letters",
            self._show_layout_menu("layout.letters"),
            category="Layout",
        )
        self.letters_menu = QMenu("&Letters", self)
        for action_id, (style, text) in LETTER_ACTIONS.items():
            set_style = functools.partial(DocumentTab.set_letter_style, style=style)
            action = r.register(action_id, text, self._tab_call(set_style), category="Letters")
            action.setCheckable(True)
            self.letters_menu.addAction(action)
        self.letters_menu.addSeparator()
        self.letters_menu.addAction(r.action("layout.text"))
        letters.setMenu(self.letters_menu)
        annotate = r.register(
            "layout.annotate",
            "&Annotate layout",
            self._show_layout_menu("layout.annotate"),
            category="Layout",
        )
        self.layout_annotate_menu = QMenu("&Annotate layout", self)
        self.layout_annotate_menu.addActions(
            [r.action(i) for i, (kind, _t) in ANNOTATE_ACTIONS.items() if kind.across is None]
        )
        self.layout_annotate_menu.addSeparator()
        self.layout_annotate_menu.addAction(r.action("layout.text"))
        annotate.setMenu(self.layout_annotate_menu)
        for action_id, (way, text) in DISTRIBUTE_ACTIONS.items():
            call = functools.partial(DocumentTab.distribute_panels, way=way)
            r.register(action_id, text, self._tab_call(call), category="Layout")
        page = r.register(
            "layout.page", "&Page size", self._show_layout_menu("layout.page"), category="Layout"
        )
        self.page_menu = QMenu("&Page size", self)
        for action_id, size in PAGE_ACTIONS.items():
            set_size = functools.partial(DocumentTab.set_page_size, size=size)
            action = r.register(
                action_id, page_label(size), self._tab_call(set_size), category="Page size"
            )
            action.setCheckable(True)
            self.page_menu.addAction(action)
        self.page_menu.addSeparator()
        self.page_menu.addAction(r.action("layout.page_setup"))
        page.setMenu(self.page_menu)

    def _add_layout_menu(self, graph_menu: QMenu) -> None:
        """The *Layout* submenu of the Graph menu."""
        a = self.registry.action
        menu = graph_menu.addMenu("&Layout")
        menu.setToolTipsVisible(True)
        menu.addActions([a("layout.new"), a("layout.rename")])
        menu.addSeparator()
        menu.addActions([a("layout.page"), a("layout.page_setup")])
        menu.addActions([a("layout.letters"), a("layout.annotate")])
        menu.addActions([a("layout.add_from_project"), a("layout.update_linked")])
        menu.addActions([a("layout.import_image"), a("layout.crop_image")])
        menu.addSeparator()
        menu.addAction(a("layout.line_up"))
        menu.addActions([a(action_id) for action_id in DISTRIBUTE_ACTIONS])
        menu.addActions([a("layout.go_to_graph"), a("layout.letter_panels")])
        menu.addActions([a("layout.move_letter"), a("layout.reset_letter")])
        menu.addAction(a("layout.remove_panels"))
        menu.addSeparator()
        menu.addAction(a("layout.copy"))
        if ole.AVAILABLE:
            menu.addAction(a("layout.copy_with_data"))
        menu.addAction(a("layout.export"))
        menu.addSeparator()
        menu.addAction(a("layout.delete"))

    # --- documents --------------------------------------------------------------------

    @property
    def current_tab(self) -> DocumentTab | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, DocumentTab) else None

    def document_tabs(self) -> list[DocumentTab]:
        tabs = (self.tabs.widget(i) for i in range(self.tabs.count()))
        return [t for t in tabs if isinstance(t, DocumentTab)]

    def _other_projects(self) -> list[OtherProject]:
        """The projects to copy graphs from: those open and saved, then recent ones."""
        from curvis.ui.add_from_project_dialog import OtherProject

        found = [OtherProject(t.path, t.is_modified) for t in self.document_tabs() if t.path]
        known = {_file_key(p.path) for p in found}
        for recent in self.settings.recent_projects:
            if _file_key(recent.path) not in known and recent.path.is_file():
                found.append(OtherProject(recent.path))
        return found

    def new_document(self) -> DocumentTab:
        """Open a blank project in a new tab."""
        self._untitled_count += 1
        name = "Untitled" if self._untitled_count == 1 else f"Untitled {self._untitled_count}"
        return self._add_tab(Document(name=name, tables=[Table.blank()]), None)

    def ensure_sample_actions(self) -> QMenu:
        """*New from sample* in the File menu and its actions (one per sample, in the command
        palette too), made the first time the File menu or the palette opens."""
        if self._sample_menu is None:
            r = self.registry
            for key, name in SAMPLE_NAMES.items():
                r.register(
                    f"file.sample.{key}",
                    f"&{name}",
                    functools.partial(self.new_from_sample, key),
                    category="New from sample",
                )
            menu = QMenu("New from sa&mple", self._file_menu)
            menu.addActions([r.action(f"file.sample.{key}") for key in SAMPLE_NAMES])
            # after New project (and New table, Rename table), before Open
            self._file_menu.insertMenu(r.action("file.open"), menu)
            self._sample_menu = menu
        return self._sample_menu

    def new_from_sample(self, key: str) -> DocumentTab:
        """Open the sample project ``key`` as a new, untitled copy: it has no file, so
        Save asks where to save it, and it is not added to the recent projects. A sample
        with a layout opens on it."""
        from curvis.samples import sample

        tab = self._add_tab(sample(key).build(), None)
        if tab.document.layouts:
            tab.select_layout(tab.document.layouts[0].id)
        return tab

    def open_document(self) -> None:
        """Ask for a project file and open it."""
        path = self._ask_open_path()
        if path is not None:
            self.open_path(path)

    def open_path(self, path: Path) -> None:
        """Open the project at ``path`` in a new tab, or switch to it if it is open already."""
        path = Path(path)
        for tab in self.document_tabs():
            if tab.path is not None and _file_key(tab.path) == _file_key(path):
                self.tabs.setCurrentWidget(tab)
                return
        if not path.is_file():
            self._show_error("Cannot open project", f"'{path}' does not exist.")
            self.settings.remove_recent_project(path)
            return
        from curvis.compute import Job

        node = f"open:{_file_key(path)}"
        self._pending_opens[node] = path
        # pyarrow first, so it loads a step at a time (curvis.compute.import_order).
        job = Job(_load_project, (str(path),), imports=("pyarrow", "curvis.io.project"))
        self.scheduler.submit(node, job, delay_ms=0)

    @property
    def scheduler(self) -> Scheduler:
        """The job scheduler, started on first use so it does not slow down start-up."""
        if self._scheduler is None:
            from curvis.compute import Scheduler

            self._scheduler = Scheduler(parent=self)
            self._scheduler.finished.connect(self._on_job_finished)
            self._scheduler.failed.connect(self._on_job_failed)
        return self._scheduler

    def warm_up_formulas(self) -> None:
        """Build the formula parser on a worker thread, ahead of the first formula."""
        from curvis.compute import Job
        from curvis.formula import warm_up

        self.scheduler.submit(FORMULA_WARM_UP, Job(warm_up), delay_ms=0)

    def _warm_up_finished(self) -> None:
        self.warm_up_done.emit()  # start-up ends here (app.py freezes start-up objects)
        # Then the analyses' modules load whenever the user is idle, a step at a time,
        # so the first analysis does not wait for them (curvis.compute.preload).
        from curvis.analysis.base import light_imports

        self.scheduler.preloader.preload(light_imports())

    def _on_job_finished(self, node: str, result: object) -> None:
        if node == FORMULA_WARM_UP:
            self._warm_up_finished()
            return
        if node in self._pending_imports:
            self._finish_import(*self._pending_imports.pop(node), result)
            return
        if node in self._pending_recoveries:
            assert isinstance(result, Document)
            self._finish_recovery(self._pending_recoveries.pop(node), result)
            return
        path = self._pending_opens.pop(node, None)
        if path is None:
            return
        assert isinstance(result, Document)
        tab = self._add_tab(result, path)
        tab.file_mtime_ns = _mtime_ns(path)
        self.settings.add_recent_project(path)
        from curvis.core import fix_name_clashes

        for note in fix_name_clashes(result):
            self._show_status(note)

    def _on_job_failed(self, node: str, error: JobError) -> None:
        if node == FORMULA_WARM_UP:
            self._warm_up_finished()
            return
        if node in self._pending_imports:
            source, _tab, _table = self._pending_imports.pop(node)
            self._show_error(
                "Cannot import data", f"'{source.name}' could not be imported.\n\n{error.message}"
            )
            return
        if node in self._pending_recoveries:
            copy = self._pending_recoveries.pop(node)
            self.launcher.mark_unrecoverable(copy)
            self._show_error(
                "Cannot recover project",
                f"The recovered copy of '{copy.name}' cannot be read.\n\n{error.message}",
            )
            return
        path = self._pending_opens.pop(node, None)
        if path is None:
            return
        self._show_error(
            "Cannot open project", f"'{path.name}' could not be opened.\n\n{error.message}"
        )

    def _add_tab(
        self, document: Document, path: Path | None, *, copy_id: str | None = None
    ) -> DocumentTab:
        self._create_table_actions()
        tab = DocumentTab(
            document,
            path,
            self.tabs,
            decimal_places=self.settings.decimal_places,
            scheduler=self.scheduler,
            global_constants=lambda: self.settings.global_constants,
            recent_analyses=lambda: self.settings.recent_analyses,
            graph_defaults=self.settings.graph_defaults,
            palettes=lambda: self.settings.palettes,
            styles=lambda: self.settings.styles,
            set_styles=self._set_settings_styles,
            equations=lambda: self.settings.equations,
            set_equations=self._set_settings_equations,
            export_defaults=lambda: (self.settings.export_format, self.settings.png_dpi),
            decimal_comma=lambda: self.settings.import_decimal_comma,
            p_display=self.settings.p_display,
            other_projects=self._other_projects,
            plate_layouts=lambda: self.settings.plate_layouts,
            set_plate_layouts=self._set_settings_plate_layouts,
        )
        tab.message.connect(self._show_status)
        tab.manage_constants_requested.connect(self.show_constants)
        tab.analysis_used.connect(self.settings.add_recent_analysis)
        tab.state_changed.connect(functools.partial(self._on_tab_state_changed, tab))
        tab.set_layout_actions(layout_actions(self.registry))
        tab.graph_panel.set_toolbar_actions(graph_panel_actions(self.registry))
        if ole.AVAILABLE:
            tab.graph_panel.copy_with_data_action = self.registry.action("graph.copy_with_data")
        tab.results_panel.set_toolbar_actions(results_panel_actions(self.registry))
        tab.results_panel.menu_actions = [self.registry.action("analyze.make_constant")]
        index = self.tabs.addTab(tab, tab.title)
        self.tabs.setTabToolTip(index, str(path) if path else tab.title)
        document.undo_stack.subscribe(functools.partial(self._on_undo_event, tab))
        if self.autosave is not None:
            self.autosave.add(tab, copy_id)
        self.tabs.setCurrentIndex(index)
        self.stack.setCurrentWidget(self.tabs)
        self._update_state()
        return tab

    # --- figures in documents ----------------------------------------------------------

    def open_figure(
        self, document: Document, figure: DocumentFigure, shown: str = ""
    ) -> DocumentTab:
        """Open the figure of a Word or PowerPoint document in a new tab, at the graph or
        layout ``shown`` (default: its first graph). Save puts it back in the document."""
        tab = self._add_tab(document, None)
        tab.embedded = figure
        if any(x.id == shown for x in document.layouts):
            tab.embedded_id = shown
            tab.select_layout(shown)
        elif document.graphs:
            graph = next((g for g in document.graphs if g.id == shown), document.graphs[0])
            tab.embedded_id = graph.id
            tab.select_table(graph.table_id)
            tab.show_graph()
            tab.graph_panel.set_current(graph.id)
        self._update_tab(tab)
        return tab

    def _save_figure(self, tab: DocumentTab) -> bool:
        from curvis.ui.embedded import NOTHING_LEFT, SAVED, draw_figure

        assert tab.embedded is not None
        graphs, layouts = tab.document.graphs, tab.document.layouts
        if tab.embedded_id not in {*(g.id for g in graphs), *(x.id for x in layouts)}:
            self._show_error("Cannot update figure", NOTHING_LEFT)
            return False
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error = ""
        try:
            tab.embedded.update(draw_figure(tab, tab.embedded_id))
        except (OSError, ValueError) as exc:
            error = str(exc)
        finally:
            QGuiApplication.restoreOverrideCursor()
        if error:
            self._show_error(
                "Cannot update figure", f"The figure in the document was not changed.\n\n{error}"
            )
            return False
        tab.document.undo_stack.set_clean()
        if self.autosave is not None:
            self.autosave.saved(tab)
        self._update_tab(tab)
        self._show_status(SAVED)
        return True

    # --- recovery -------------------------------------------------------------------

    def open_recovered(self, copy: RecoveredCopy) -> None:
        """Open a recovered project: with unsaved changes and its original file (if it
        had one), so Save writes there; a project that was never saved opens untitled."""
        if self.recovery is None or not copy.recoverable:
            return
        from curvis.compute import Job

        node = f"recover:{copy.folder.name}/{copy.copy_id}"
        if node in self._pending_recoveries:
            return
        self._pending_recoveries[node] = copy
        job = Job(
            _load_project, (str(copy.project_path),), imports=("pyarrow", "curvis.io.project")
        )
        self.scheduler.submit(node, job, delay_ms=0)

    def _finish_recovery(self, copy: RecoveredCopy, document: Document) -> None:
        assert self.recovery is not None and copy.info is not None
        try:
            copy_id: str | None = self.recovery.claim(copy)
        except OSError:
            copy_id = None  # left where it is: offered again after the next crash
        self.launcher.remove_recovered(copy)
        info = copy.info
        document.undo_stack.set_modified()
        tab = self._add_tab(document, info.original_path, copy_id=copy_id)
        if info.original_path is not None:
            tab.file_mtime_ns = info.original_mtime_ns
            tab.check_file_changed = True
        self._update_tab(tab)

    def discard_recovered(self, copy: RecoveredCopy) -> None:
        """Delete a recovered copy, after asking."""
        if self.recovery is None:
            return
        if not self._ask_discard_recovered(copy):
            return
        self.recovery.discard(copy)
        self.launcher.remove_recovered(copy)

    # --- import ---------------------------------------------------------------------

    def import_data(self) -> None:
        """Ask for a file, show the Import dialog, then import the file.

        CSV, TSV and Excel files go through the Import dialog; Prism files through the
        Prism import dialog, which adds their data tables as new tables.
        """
        path = self._ask_import_path()
        if path is None:
            return
        from curvis.io.prism import is_prism

        if is_prism(path):
            self.import_prism(path)
            return
        from curvis.ui.import_dialog import ImportDialog

        self.scheduler.start_process_pool()  # warm up the workers while the dialog is open
        dialog = ImportDialog(
            path, self.scheduler, self, default_decimal_comma=self.settings.import_decimal_comma
        )
        try:
            if self._exec_import_dialog(dialog):
                self.start_import(path, dialog.options())
        finally:
            dialog.deleteLater()

    def start_import(self, path: Path, options: CsvOptions) -> None:
        """Read ``path`` in a worker process, then put it into the selected table.

        The columns fill the table's empty columns first and are added at the end
        otherwise, as one undo step. Without an open project, a new one is made.
        """
        from curvis.compute import Job
        from curvis.io.importers import read_data

        node = f"import:{_file_key(path)}"
        tab = self.current_tab
        table_id = tab.current_table_id if tab is not None else None
        self._pending_imports[node] = (path, tab, table_id)
        self._show_status(f"Importing {path.name}…")
        job = Job(read_data, (str(path), options))
        self.scheduler.submit(node, job, weight="heavy", delay_ms=0)

    def _finish_import(
        self, path: Path, tab: DocumentTab | None, table_id: str | None, result: object
    ) -> None:
        from curvis.core import AddTable, CommandError, CommandGroup, ImportColumns
        from curvis.io.importers import CsvData

        assert isinstance(result, CsvData)
        if tab is None or tab not in self.document_tabs():
            tab = self.new_document()
            table_id = None
        document = tab.document
        if table_id is None or all(t.id != table_id for t in document.tables):
            table_id = tab.current_table_id
        source = f"'{path.name}'"
        command: Command
        if table_id is not None:
            command = ImportColumns(table_id, result.columns, source)
        else:
            table = Table.blank()
            table_id = table.id
            command = CommandGroup(
                f"Import {source}",
                [AddTable(table), ImportColumns(table.id, result.columns, source)],
            )
        try:
            document.execute(command)
        except CommandError as exc:
            self._show_error("Cannot import data", f"'{path.name}' could not be imported.\n\n{exc}")
            return
        self.tabs.setCurrentWidget(tab)
        tab.select_table(table_id)
        rows = f"{result.n_rows:,} row{'s' if result.n_rows != 1 else ''}"
        columns = len(result.columns)
        into = document.table(table_id).name
        self._show_status(
            f"Imported {rows} and {columns} column{'s' if columns != 1 else ''} "
            f"from {path.name} into {into}."
        )

    def import_prism(self, path: Path) -> None:
        """Show the Prism import dialog for ``path``, then add the tables picked."""
        from curvis.ui.prism_import_dialog import PrismImportDialog

        dialog = PrismImportDialog(path, self.scheduler, self)
        try:
            if self._exec_import_dialog(dialog):
                self.add_imported_tables(path, [t.table for t in dialog.chosen()])
        finally:
            dialog.deleteLater()

    def add_imported_tables(self, path: Path, tables: Sequence[Table]) -> None:
        """Add ``tables`` (from a Prism file) after the selected table, as one undo step.

        A selected table that is still blank (no values, analyses or graphs) is replaced.
        Names that are taken get " (2)", " (3)", …. Without an open project, a new one
        is made.
        """
        from curvis.core import AddTable, CommandError, CommandGroup, RemoveTable
        from curvis.data.names import unique_name

        if not tables:
            return
        tab = self.current_tab
        if tab is None:
            tab = self.new_document()
        document = tab.document
        current = tab.current_table_id
        index = document.table_index(current) + 1 if current is not None else None
        taken = [t.name for t in document.tables]
        commands: list[Command] = []
        for offset, table in enumerate(tables):
            table.name = unique_name(table.name, taken)
            taken.append(table.name)
            at = None if index is None else index + offset
            commands.append(AddTable(table, at))
        if current is not None and _is_blank_table(document, current):
            commands.append(RemoveTable(current))
        try:
            document.execute(CommandGroup(f"Import '{path.name}'", commands))
        except CommandError as exc:
            self._show_error("Cannot import data", f"'{path.name}' could not be imported.\n\n{exc}")
            return
        self.tabs.setCurrentWidget(tab)
        tab.select_table(tables[0].id)
        count = len(tables)
        self._show_status(
            f"Imported {count} table{'s' if count != 1 else ''} from {path.name}. "
            "Analyses and graphs are not imported."
        )

    def save_current(self) -> bool:
        tab = self.current_tab
        return self.save_tab(tab) if tab is not None else False

    def save_current_as(self) -> bool:
        tab = self.current_tab
        return self.save_tab_as(tab) if tab is not None else False

    def save_tab(self, tab: DocumentTab) -> bool:
        """Save ``tab`` to its file (asking for one if it has none). True if saved.

        A recovered project warns first if its file was changed after the copy was made.
        """
        if tab.embedded is not None:
            return self._save_figure(tab)
        if tab.path is None:
            return self.save_tab_as(tab)
        if tab.check_file_changed and tab.file_mtime_ns is not None:
            now = _mtime_ns(tab.path)
            if now is not None and now > tab.file_mtime_ns and not self._ask_overwrite_changed(tab):
                return False
        return self._write(tab, tab.path)

    def save_tab_as(self, tab: DocumentTab) -> bool:
        path = self._ask_save_path(tab)
        if path is None:
            return False
        if path.suffix.lower() != PROJECT_SUFFIX:
            path = path.with_name(path.name + PROJECT_SUFFIX)
        return self._write(tab, path)

    def _write(self, tab: DocumentTab, path: Path) -> bool:
        # Saved on the main thread: the document must not change while it is written.
        from curvis.io import project

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            project.save(tab.document, path)
        except OSError as exc:
            error = exc.strerror or str(exc)
        else:
            error = ""
        finally:
            QGuiApplication.restoreOverrideCursor()
        if error:
            self._show_error("Cannot save project", f"'{path}' could not be saved.\n\n{error}")
            return False
        if tab.embedded is not None:  # a copy: the tab still edits the figure of the document
            self.settings.add_recent_project(path)
            self._show_status(f"Saved a copy as {path.name}.")
            return True
        tab.path = path
        tab.file_mtime_ns = _mtime_ns(path)
        tab.check_file_changed = False
        tab.document.undo_stack.set_clean()
        if self.autosave is not None:
            self.autosave.saved(tab)
        self.settings.add_recent_project(path)
        self._update_tab(tab)
        return True

    def close_current(self) -> bool:
        tab = self.current_tab
        return self.close_tab(tab) if tab is not None else False

    def close_tab(self, tab: DocumentTab) -> bool:
        """Close ``tab``, asking to save unsaved changes first. True if it was closed."""
        if tab.is_modified:
            self.tabs.setCurrentWidget(tab)
            choice = self._ask_save(tab)
            if choice is SaveChoice.CANCEL:
                return False
            if choice is SaveChoice.SAVE and not self.save_tab(tab):
                return False
        self.tabs.removeTab(self.tabs.indexOf(tab))
        if self._autosave is not None:
            self._autosave.remove(tab)
        tab.close_engine()
        if tab.embedded is not None:
            tab.embedded.closed()
        tab.deleteLater()
        if self.tabs.count() == 0:
            self.stack.setCurrentWidget(self.launcher)
        self._update_state()
        return True

    def close_all(self) -> bool:
        """Close every tab; stops (and returns False) if the user cancels."""
        return all(self.close_tab(tab) for tab in self.document_tabs())

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt API)
        if not self.close_all():
            event.ignore()
            return
        if self._scheduler is not None:
            self._scheduler.shutdown(wait=False)
        if self.recovery is not None:
            self.recovery.close()  # a clean exit: nothing to recover
        event.accept()

    # --- edit -------------------------------------------------------------------------

    def undo(self) -> None:
        if (tab := self.current_tab) is not None:
            tab.document.undo()

    def redo(self) -> None:
        if (tab := self.current_tab) is not None:
            tab.document.redo()

    def _table_call(self, method: Callable[..., object], *args: object) -> Callable[[], None]:
        """A callback that runs ``method`` on the current tab's table view, if any."""

        def call() -> None:
            tab = self.current_tab
            if tab is not None and tab.shown_table_view is not None:
                method(tab.shown_table_view, *args)

        return call

    def show_comparisons_menu(self) -> None:
        """Open the comparisons menu under the panel's button (or at the pointer)."""
        tab = self.current_tab
        action = self.registry.action("graph.comparisons")
        button = tab.graph_panel.toolbar.widgetForAction(action) if tab is not None else None
        if button is not None and button.isVisible():
            self.comparisons_menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
        else:
            self.comparisons_menu.popup(QCursor.pos())

    def _annotate_call(self, kind: AnnotationKind) -> Callable[[], None]:
        return self._tab_call(functools.partial(DocumentTab.add_annotation, kind=kind))

    def _align_call(self, how: Align) -> Callable[[], None]:
        return self._tab_call(functools.partial(DocumentTab.align_annotations, how=how))

    def _show_layout_menu(self, action_id: str) -> Callable[[], None]:
        """Opens the menu of a button of the layout toolbar under it (or at the pointer)."""

        def show() -> None:
            toolbar, action = self.layout_toolbar, self.registry.action(action_id)
            button = toolbar.widgetForAction(action) if toolbar else None
            menu = action.menu()
            if isinstance(button, QToolButton) and button.isVisible():
                button.showMenu()
            elif isinstance(menu, QMenu):
                menu.popup(QCursor.pos())

        return show

    def show_annotate_menu(self) -> None:
        """Open the annotations menu under the panel's button (or at the pointer)."""
        tab = self.current_tab
        action = self.registry.action("graph.annotate")
        button = tab.graph_panel.toolbar.widgetForAction(action) if tab is not None else None
        if button is not None and button.isVisible():
            self.annotate_menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
        else:
            self.annotate_menu.popup(QCursor.pos())

    def _fill_comparisons_menu(self) -> None:
        """The analyses of the graph's table whose comparisons it can show (the one it
        shows checked), and *Hide comparisons*."""
        menu = self.comparisons_menu
        menu.clear()
        tab = self.current_tab
        graph_id = tab.current_graph_id if tab is not None else None
        if tab is None or graph_id is None:
            return
        spec = tab.document.graph(graph_id)
        shown = spec.comparisons.analysis_id if spec.comparisons is not None else None
        choices = tab.comparison_choices(graph_id)
        if not choices:
            menu.addAction(NO_COMPARISONS).setEnabled(False)
        for analysis_id, name in choices:
            item = menu.addAction(
                name.replace("&", "&&"),
                functools.partial(tab.set_comparisons, analysis_id, graph_id),
            )
            item.setCheckable(True)
            item.setChecked(analysis_id == shown)
        if shown is not None:
            menu.addSeparator()
            menu.addAction(HIDE_COMPARISONS, functools.partial(tab.set_comparisons, None, graph_id))

    def _set_settings_equations(self, equations: list[UserEquation]) -> None:
        self.settings.equations = equations

    def _set_settings_styles(self, styles: list[SavedStyle]) -> None:
        self.settings.styles = styles

    def _set_settings_plate_layouts(self, layouts: list[PlateLayout]) -> None:
        self.settings.plate_layouts = layouts

    def _tab_call(self, method: Callable[..., object]) -> Callable[[], None]:
        """A callback that runs ``method`` on the current document tab, if any."""

        def call() -> None:
            tab = self.current_tab
            if tab is not None:
                method(tab)

        return call

    def show_constants(self) -> None:
        """Show the Constants dialog for the current project and the global constants."""
        from curvis.ui.constants_dialog import ConstantsDialog

        tab = self.current_tab
        document = tab.document if tab else None
        dialog = ConstantsDialog(
            document, self.settings, self, tab.result_values() if tab else None
        )
        engine = tab.analysis_engine if tab else None
        if engine is not None:  # a change can make the analyses run again
            engine.state_changed.connect(dialog.refresh)
        try:
            self._exec_constants_dialog(dialog)
        finally:
            if engine is not None:
                engine.state_changed.disconnect(dialog.refresh)
            dialog.deleteLater()

    def _exec_constants_dialog(self, dialog: QDialog) -> None:
        dialog.exec()

    def _show_status(self, message: str) -> None:
        self.statusBar().showMessage(message, STATUS_MESSAGE_MS)

    def show_settings(self) -> None:
        from curvis.ui.settings_dialog import SettingsDialog

        SettingsDialog(self.settings, self).exec()

    def show_about(self) -> None:
        from curvis.ui.about_dialog import AboutDialog

        AboutDialog(self).exec()

    # --- updates ----------------------------------------------------------------------

    @property
    def updates(self) -> UpdateController:
        """Checks for and installs updates; made on first use (start-up time)."""
        if self._updates is None:
            from curvis.ui.updates import UpdateController

            self._updates = UpdateController(self, self.settings)
        return self._updates

    def update_bar(self) -> UpdateBar:
        """The bar above the launcher and the tabs that says an update is out."""
        if self._update_bar is None:
            from curvis.ui.updates import UpdateBar

            self._update_bar = UpdateBar(self)
            self._central_layout.insertWidget(0, self._update_bar)
        return self._update_bar

    def check_for_updates(self) -> None:
        self.updates.check_now()

    def check_for_updates_at_start(self) -> None:
        """The quiet check at start-up, if Settings allow it."""
        if self.settings.check_for_updates:
            self.updates.check_at_start()

    def quit_for_update(self) -> None:
        """Quit so the update can replace Curvis (projects are already closed)."""
        self.close()
        QApplication.quit()

    def show_command_palette(self) -> None:
        from curvis.ui.command_palette import CommandPalette

        self.ensure_sample_actions()
        CommandPalette(self.registry, self).exec()

    # --- state ------------------------------------------------------------------------

    def _on_undo_event(self, tab: DocumentTab, _event: UndoEvent) -> None:
        self._update_tab(tab)

    def _on_tab_state_changed(self, tab: DocumentTab) -> None:
        if tab is self.current_tab:
            self._update_state()

    def _on_current_tab_changed(self, _index: int) -> None:
        self._update_state()

    def _on_tab_close_requested(self, index: int) -> None:
        widget = self.tabs.widget(index)
        if isinstance(widget, DocumentTab):
            self.close_tab(widget)

    def _on_setting_changed(self, key: str) -> None:
        if key == Settings.RECENT:
            self._refresh_recent()
        elif key == Settings.DECIMAL_PLACES:
            for tab in self.document_tabs():
                tab.set_decimal_places(self.settings.decimal_places)
        elif key == Settings.P_DISPLAY:
            for tab in self.document_tabs():
                tab.set_p_display(self.settings.p_display)
        elif key == Settings.AUTOSAVE_MINUTES:
            if self._autosave is not None:
                from curvis.ui.autosave import MINUTE_MS

                self._autosave.set_interval(self.settings.autosave_minutes * MINUTE_MS)
        elif key == Settings.GLOBAL_CONSTANTS:
            for tab in self.document_tabs():
                if tab.engine is not None:
                    tab.engine.global_constants_changed()

    def _refresh_recent(self) -> None:
        self.launcher.set_recent_projects(self.settings.recent_projects)

    def _update_tab(self, tab: DocumentTab) -> None:
        index = self.tabs.indexOf(tab)
        if index >= 0:
            self.tabs.setTabText(index, f"{tab.title}*" if tab.is_modified else tab.title)
            self.tabs.setTabToolTip(index, str(tab.path) if tab.path else tab.title)
        if tab is self.current_tab:
            self._update_state()

    def _edit_call(
        self, on_plate: Callable[[DocumentTab], object], on_table: Callable[[TableView], object]
    ) -> Callable[[], None]:
        """A callback for the plate of the current tab while it is shown, else its table."""

        def call() -> None:
            tab = self.current_tab
            if tab is None:
                return
            if tab.shown_plate is not None:
                on_plate(tab)
            elif tab.shown_table_view is not None:
                on_table(tab.shown_table_view)

        return call

    def _on_focus_changed(self, _old: QWidget | None, now: QWidget | None) -> None:
        if self._table_actions_created:
            self._share_keys(now)

    def _share_keys(self, focus: QWidget | None) -> None:
        """Give Ctrl+- and its like to what is active: the zoom while a layout is shown or
        the focus is in the Graph panel, *Delete column* while it is in the table. One action
        at a time has them, so that a key can never do the other thing. While the focus is
        in a menu, a toolbar or another window, nothing changes."""
        tab = self.current_tab
        active = self._active
        if tab is not None and tab.current_layout_id is not None:
            active = "layout"
        elif tab is not None and focus is not None and tab.isAncestorOf(focus):
            table = tab.table_view
            if tab.graph_panel.isAncestorOf(focus):
                active = "graph"
            elif table is not None and (table is focus or table.isAncestorOf(focus)):
                active = "table"
            else:
                active = ""
        elif active == "layout":
            active = "table"
        if active == self._active:
            return
        self._active = active
        a, zooms = self.registry.action, active in ("layout", "graph")
        delete = a("table.delete_columns")
        delete.setShortcut(QKeySequence())  # first, so that no two actions have the key
        for action_id, keys in ZOOM_KEYS.items():
            a(action_id).setShortcut(QKeySequence(keys if zooms else ""))
        if active == "table":
            delete.setShortcut(QKeySequence(DELETE_COLUMN_KEY))

    def _update_state(self) -> None:
        """Enable actions and set the window title for the current tab."""
        a = self.registry.action
        tab = self.current_tab
        reasons: dict[str, str] = {}
        for action_id in ("file.save", "file.save_as", "file.close", "file.export_data"):
            a(action_id).setEnabled(tab is not None)
            reasons[action_id] = NO_PROJECT
        has_table = tab is not None and tab.shown_table_view is not None
        if self._table_actions_created:
            self._update_table_tab_actions(tab, reasons)
            self._update_table_actions(tab, reasons)
            self._update_plate_actions(tab, reasons)
            self._update_layout_actions(tab, reasons)
            zoomable = tab is not None and tab.page_zoom is not None
            for action_id in ZOOM_KEYS:
                a(action_id).setEnabled(zoomable)
                a(action_id).setToolTip("" if zoomable else NOTHING_TO_ZOOM)
                reasons[action_id] = NOTHING_TO_ZOOM
            self._share_keys(QApplication.focusWidget())
        stack = tab.document.undo_stack if tab is not None else None
        reasons["edit.undo"] = NOTHING_TO_UNDO if stack is not None else NO_PROJECT
        reasons["edit.redo"] = NOTHING_TO_REDO if stack is not None else NO_PROJECT
        undo, redo = a("edit.undo"), a("edit.redo")
        undo.setEnabled(stack is not None and stack.can_undo)
        redo.setEnabled(stack is not None and stack.can_redo)
        undo.setText(f"&Undo {stack.undo_text}" if stack and stack.can_undo else "&Undo")
        redo.setText(f"&Redo {stack.redo_text}" if stack and stack.can_redo else "&Redo")
        if tab is None:
            self.setWindowTitle("Curvis")
            self.setWindowModified(False)
            self.setWindowFilePath("")
        else:
            self.setWindowTitle(f"{tab.title}[*] — Curvis")
            self.setWindowModified(tab.is_modified)
            self.setWindowFilePath(str(tab.path) if tab.path else "")
        if self.table_toolbar is not None:
            self.table_toolbar.setVisible(has_table)
        if self.plate_toolbar is not None:
            self.plate_toolbar.setVisible(tab is not None and tab.shown_plate is not None)
        if self.layout_toolbar is not None:
            self.layout_toolbar.setVisible(tab is not None and tab.current_layout_id is not None)
        set_tooltips(self.registry, reasons)

    def _update_table_tab_actions(self, tab: DocumentTab | None, reasons: dict[str, str]) -> None:
        """Enable New table, Rename table, Close table, Next / Previous table and Move
        table left / right, and say why when they are not."""
        a = self.registry.action
        on_layout = tab is not None and tab.current_layout_id is not None
        a("table.new").setEnabled(tab is not None)
        a("table.rename").setEnabled(tab is not None and not on_layout)
        reasons["table.new"] = NO_PROJECT
        reasons["table.rename"] = NO_TABLE if on_layout else NO_PROJECT
        tables = tab.document.tables if tab is not None else []
        selected = tab.current_table_id if tab is not None else None
        # -1 while the selected table is being removed (before the tab selects another)
        index = next((i for i, t in enumerate(tables) if t.id == selected), -1)
        ids = tab.tab_ids() if tab is not None else []
        shown = tab.current_tab_id if tab is not None else None
        at = ids.index(shown) if shown in ids else -1
        apply_problem = tab.apply_problem() if tab is not None else ""
        states = {
            "table.close": (len(tables) > 1, LAST_TABLE),
            "table.duplicate": (index >= 0, NO_TABLE),
            "table.duplicate_empty": (index >= 0, NO_TABLE),
            "table.apply": (tab is not None and not apply_problem, apply_problem),
            "table.next": (0 <= at < len(ids) - 1, LAST_TAB_SELECTED),
            "table.previous": (at > 0, FIRST_TAB_SELECTED),
            "table.move_table_left": (index > 0, FIRST_TABLE_SELECTED),
            "table.move_table_right": (0 <= index < len(tables) - 1, LAST_TABLE_SELECTED),
        }
        if on_layout:
            for action_id in (
                "table.close",
                "table.duplicate",
                "table.duplicate_empty",
                "table.apply",
                "table.move_table_left",
                "table.move_table_right",
            ):
                states[action_id] = (False, NO_TABLE)
        for action_id, (enabled, reason) in states.items():
            action = a(action_id)
            action.setEnabled(enabled)
            # Menu and palette only (no toolbar button): the tooltip says why it is off.
            action.setToolTip("" if enabled else (reason if tab is not None else NO_PROJECT))

    def _update_table_actions(self, tab: DocumentTab | None, reasons: dict[str, str]) -> None:
        """Enable the table, analysis and graph actions, and say why when they are not."""

        a = self.registry.action
        view = tab.shown_table_view if tab is not None else None
        on_plate = tab is not None and tab.shown_plate is not None
        shown = tab is not None and tab.shows_table
        for action_id in TABLE_ACTIONS:
            a(action_id).setEnabled(view is not None or (on_plate and action_id in ON_PLATE))
            reasons[action_id] = TABLE_BESIDE_PLATE if on_plate else NO_TABLE
        has_analysis = shown and tab is not None and tab.current_analysis_id
        for action_id in ANALYSIS_ACTIONS:
            a(action_id).setEnabled(bool(has_analysis))
            reasons[action_id] = NO_ANALYSIS[action_id]
        a("analyze.make_constant").setEnabled(
            bool(has_analysis and tab is not None and tab.selected_value() is not None)
        )
        reasons["analyze.make_constant"] = SELECT_A_NUMBER
        self._update_fit_actions(tab if has_analysis else None, reasons)
        has_graph = shown and tab is not None and tab.current_graph_id is not None
        for action_id, reason in (
            ("graph.delete", NO_GRAPH),
            ("graph.format", NO_GRAPH_TO_FORMAT),
            ("graph.annotate", NO_GRAPH_TO_ANNOTATE),
            *((action_id, NO_GRAPH_TO_ANNOTATE) for action_id in ANNOTATE_ACTIONS),
            ("graph.copy", NO_GRAPH_TO_COPY),
            *([("graph.copy_with_data", NO_GRAPH_TO_COPY)] if ole.AVAILABLE else []),
            ("graph.export", NO_GRAPH_TO_EXPORT),
            ("graph.type", NO_GRAPH_TO_CHANGE),
            ("graph.rename", NO_GRAPH_TO_RENAME),
        ):
            a(action_id).setEnabled(has_graph)
            reasons[action_id] = reason
        editor = tab.graph_panel.annotations if has_graph and tab is not None else None
        alignable = editor is not None and editor.selected is not None
        for action_id in ALIGN_ACTIONS:
            action = a(action_id)
            action.setEnabled(alignable)
            # Menus and palette only (no toolbar button): the tooltip says why it is off.
            action.setToolTip("" if alignable else NOTHING_TO_ALIGN)
            reasons[action_id] = NOTHING_TO_ALIGN
        listed = False
        if has_graph and tab is not None:
            graphs = (g for g in tab.document.graphs if g.id == tab.current_graph_id)
            graph = next(graphs, None)  # None while it is removed
            listed = (
                graph is not None and graph.show_legend and any(s.in_legend for s in graph.series)
            )
        a("graph.legend_labels").setEnabled(listed)
        reasons["graph.legend_labels"] = LEGEND_HIDDEN if has_graph else NO_LABELS_TO_EDIT
        saved = bool(tab is not None and (tab.document.styles or self.settings.styles))
        matchable = has_graph and tab is not None and (len(tab.document.graphs) > 1 or saved)
        a("graph.match_style").setEnabled(matchable)
        reasons["graph.match_style"] = NOTHING_TO_MATCH if has_graph else NO_GRAPH_TO_MATCH
        a("graph.edit_style").setEnabled(saved)
        reasons["graph.edit_style"] = NO_SAVED_STYLE if tab is not None else NO_PROJECT
        a("graph.import_style").setEnabled(tab is not None)
        reasons["graph.import_style"] = NO_PROJECT
        self._update_comparisons_action(tab if has_graph else None, reasons)
        if view is not None:
            selected = bool(view.selected_columns())
            a("table.group").setEnabled(selected)
            reasons["table.group"] = SELECT_TO_GROUP
            a("table.set_category").setEnabled(selected)
            reasons["table.set_category"] = SELECT_FOR_CATEGORY

    def _update_plate_actions(self, tab: DocumentTab | None, reasons: dict[str, str]) -> None:
        a = self.registry.action
        pane = tab.shown_plate if tab is not None else None
        plate = pane.plate if pane is not None else None
        states = dict.fromkeys(PLATE_ACTIONS, (pane is not None, NO_PLATE))
        states["plate.new"] = (tab is not None, NO_PROJECT)
        states["plate.manage_layouts"] = (tab is not None, NO_PROJECT)
        states["plate.layouts"] = states["plate.number_samples"]
        states["plate.switch"] = (tab is not None and tab.has_plate, NO_PLATE)
        a("plate.switch").setText("Show the &table" if pane is not None else "Show the &plate")
        a("plate.subtract_blank").setChecked(plate is not None and plate.subtract_blank)
        a("plate.readings").setChecked(pane is not None and pane.view.by_reading)
        for action_id, (enabled, reason) in states.items():
            a(action_id).setEnabled(enabled)
            a(action_id).setToolTip("" if enabled else reason)
            reasons[action_id] = reason

    def _update_layout_actions(self, tab: DocumentTab | None, reasons: dict[str, str]) -> None:
        """Enable the layout actions, and while a layout is shown those of its graphs, and
        say why when they are not."""
        a = self.registry.action
        a("layout.new").setEnabled(tab is not None)
        layout = tab.current_layout if tab is not None else None
        chosen = tab.selected_panel_count if tab is not None and layout is not None else 0
        states = dict.fromkeys(LAYOUT_ACTIONS, (layout is not None, NO_LAYOUT))
        if ole.AVAILABLE:
            states["layout.copy_with_data"] = states["layout.copy"]
        states |= dict.fromkeys(DISTRIBUTE_ACTIONS, (chosen > 2, THREE_PANELS))
        graph = tab is not None and tab.layout_graph_id is not None
        copied = tab is not None and tab.copy_selected
        reason = COPIED_GRAPH if copied else ONE_PANEL
        states["layout.go_to_graph"] = (graph and not copied, reason)
        linked = tab is not None and layout is not None and bool(tab.document.linked)
        states["layout.update_linked"] = (linked, NOTHING_LINKED)
        states["layout.crop_image"] = (tab is not None and tab.image_selected, ONE_IMAGE)
        states["layout.remove_panels"] = (chosen > 0, NO_PANEL)
        page = a("layout.page")
        page.setIconText(page_label(layout.page_size) if layout is not None else "Page size")
        for action_id, size in PAGE_ACTIONS.items():
            states[action_id] = (layout is not None, NO_LAYOUT)
            a(action_id).setChecked(layout is not None and layout.page_size is size)
        for action_id, (style, _text) in LETTER_ACTIONS.items():
            states[action_id] = (layout is not None, NO_LAYOUT)
            a(action_id).setChecked(layout is not None and layout.letter_style is style)
        off = layout is not None and layout.letter_style is LetterStyle.NONE
        lettered, movable, moved = tab.letter_states if tab is not None else (0, False, False)
        states["layout.letter_panels"] = (lettered > 0 and not off, NO_LETTERS if off else NO_PANEL)
        states["layout.move_letter"] = (movable, NO_LETTERS if off else ONE_LETTER)
        put_back = LETTER_IN_PLACE if lettered else NO_PANEL
        states["layout.reset_letter"] = (moved and not off, NO_LETTERS if off else put_back)
        graphs, can, lined_up = tab.line_up_state if tab is not None else (0, False, False)
        states["layout.line_up"] = (can or lined_up, NO_SHARED_EDGE if graphs > 1 else TWO_GRAPHS)
        a("layout.line_up").setChecked(lined_up)
        a("layout.letter_panels").setChecked(tab is not None and tab.panels_lettered)
        a("layout.letter_panels").setText(
            "&Letter the panels" if lettered > 1 else "&Letter the panel"
        )
        if tab is not None and layout is not None:
            annotated = tab.selected_layout_annotations
            states |= dict.fromkeys(ALIGN_ACTIONS, (chosen > 1 or annotated > 0, TWO_PANELS))
            for action_id, (kind, _text) in ANNOTATE_ACTIONS.items():
                states[action_id] = (kind.across is None, ONLY_ON_GRAPHS)
            states["graph.format"] = (graph, ONE_PANEL)
            others = len(tab.document.graphs) > 1 or tab.document.styles or self.settings.styles
            states["graph.match_style"] = (
                bool(layout.graph_ids and others),
                NOTHING_TO_MATCH if layout.graph_ids else NOTHING_ON_LAYOUT,
            )
            for action_id in ("view.next_pane", "view.previous_pane"):
                a(action_id).setEnabled(True)
        for action_id, (enabled, reason) in states.items():
            a(action_id).setEnabled(enabled)
            a(action_id).setToolTip("" if enabled else reason)
            reasons[action_id] = reason

    def _update_fit_actions(self, tab: DocumentTab | None, reasons: dict[str, str]) -> None:
        """*Plot residuals* needs a curve fit shown in the Results panel, and *Write
        interpolated X to the table* one that interpolates unknowns."""
        from curvis.charts.builder import residual_problem

        problem = NO_ANALYSIS["analyze.residuals"]
        unwritable = NO_ANALYSIS["analyze.write_interpolated"]
        if tab is not None and tab.current_analysis_id is not None:
            found = next(
                (x for x in tab.document.analyses if x.id == tab.current_analysis_id), None
            )
            problem = residual_problem(found) or ""
            unwritable = interpolation_problem(found) or ""
        self.registry.action("analyze.residuals").setEnabled(not problem)
        reasons["analyze.residuals"] = problem
        self.registry.action("analyze.write_interpolated").setEnabled(not unwritable)
        reasons["analyze.write_interpolated"] = unwritable

    def _update_comparisons_action(self, tab: DocumentTab | None, reasons: dict[str, str]) -> None:
        """*Show comparisons* needs an ungrouped bar, box, violin or column scatter graph."""
        from curvis.charts.builder import comparison_problem

        action = self.registry.action("graph.comparisons")
        spec = None
        if tab is not None and tab.current_graph_id is not None:
            spec = next((g for g in tab.document.graphs if g.id == tab.current_graph_id), None)
        problem = NO_GRAPH_TO_COMPARE if spec is None else comparison_problem(spec) or ""
        action.setEnabled(not problem)
        reasons["graph.comparisons"] = problem

    # --- dialogs (tests replace these) ---------------------------------------------------

    def _ask_save(self, tab: DocumentTab) -> SaveChoice:
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            f"Save changes to '{tab.title}' before closing?",
            buttons.Save | buttons.Discard | buttons.Cancel,
            buttons.Save,
        )
        return {buttons.Save: SaveChoice.SAVE, buttons.Discard: SaveChoice.DISCARD}.get(
            answer, SaveChoice.CANCEL
        )

    def _ask_discard_recovered(self, copy: RecoveredCopy) -> bool:
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self,
            "Discard recovered project",
            DISCARD_RECOVERED_QUESTION.format(name=copy.name),
            buttons.Discard | buttons.Cancel,
            buttons.Cancel,
        )
        return answer == buttons.Discard

    def _ask_overwrite_changed(self, tab: DocumentTab) -> bool:
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.warning(
            self,
            "File changed",
            FILE_CHANGED_QUESTION.format(name=tab.path.name if tab.path else tab.title),
            buttons.Save | buttons.Cancel,
            buttons.Cancel,
        )
        return answer == buttons.Save

    def _ask_open_path(self) -> Path | None:
        name, _ = QFileDialog.getOpenFileName(self, "Open project", "", PROJECT_FILTER)
        return Path(name) if name else None

    def _ask_save_path(self, tab: DocumentTab) -> Path | None:
        start = str(tab.path) if tab.path else f"{tab.title}{PROJECT_SUFFIX}"
        name, _ = QFileDialog.getSaveFileName(self, "Save project", start, PROJECT_FILTER)
        return Path(name) if name else None

    def _ask_import_path(self) -> Path | None:
        name, _ = QFileDialog.getOpenFileName(self, "Import data", "", IMPORT_FILTER)
        return Path(name) if name else None

    def _exec_import_dialog(self, dialog: QDialog) -> bool:
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)


def _is_blank_table(document: Document, table_id: str) -> bool:
    """True for a table with no values, groups, calculated columns, analyses or graphs."""
    table = document.table(table_id)
    if table.replicate_groups or table.category_groups:
        return False
    if any(a.table_id == table_id for a in document.analyses):
        return False
    if any(g.table_id == table_id for g in document.graphs):
        return False
    for column in table.columns:
        if document.is_calculated(column.id):
            return False
        if column.role.is_numeric:
            if not np.isnan(column.values).all():
                return False
        elif any(v not in (None, "") for v in column.values):
            return False
    return True


def _load_project(path: str) -> Document:
    """Scheduler job: load a project file (runs on a worker thread)."""
    from curvis.io import project

    return project.load(path)
