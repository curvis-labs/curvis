"""One open document: its model, file path and the widget shown in its tab (the selected
table, with the Results and Graph panels to its right, one at a time, and the table
tabs along the bottom)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from weakref import WeakKeyDictionary

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.result import DEFAULT_P_DISPLAY, PDisplay
from curvis.charts.colors import ColorScheme
from curvis.charts.richtext import TextSpan
from curvis.charts.spec import (
    Annotation,
    AnnotationKind,
    ChartFamily,
    ChartSpec,
    GraphDefaults,
)
from curvis.charts.style import SavedStyle
from curvis.core import (
    LAST_TABLE,
    NO_CHAIN,
    AddTable,
    Command,
    CommandError,
    CommandGroup,
    Document,
    MoveTable,
    RemoveTable,
    RenameTable,
    UndoEvent,
    graph_name,
    new_table_name,
)
from curvis.core.constants import ProjectConstant
from curvis.data import Table
from curvis.data.names import file_name
from curvis.settings.store import DECIMAL_PLACES_DEFAULT
from curvis.ui.data_export import DataExportActions
from curvis.ui.graph_panel import GraphPanel
from curvis.ui.layout_actions import LayoutActions, on_layouts
from curvis.ui.layout_export import LayoutExportActions
from curvis.ui.linked_actions import LinkedActions
from curvis.ui.page_zoom import PageZoom
from curvis.ui.plate.actions import PlateActions
from curvis.ui.results_panel import ResultsPanel
from curvis.ui.style_actions import StyleActions
from curvis.ui.table import TableModel, TableView, ViewPosition
from curvis.ui.table_tabs import TableTabs

if TYPE_CHECKING:
    from curvis.analysis.anchored import ValueRef
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.user import UserEquation
    from curvis.charts.annotations import Align
    from curvis.charts.data import ChartData
    from curvis.charts.layout import LayoutSpec
    from curvis.charts.parts import ChartPart
    from curvis.charts.plot_types import Plotter
    from curvis.charts.render_mpl.export import CopiedGraph, ExportFormat, TiffColors
    from curvis.compute import Scheduler
    from curvis.compute.analysis_engine import AnalysisEngine
    from curvis.compute.calc_engine import CalcEngine
    from curvis.compute.graph_engine import GraphEngine
    from curvis.data.plate import PlateLayout
    from curvis.ui.add_from_project_dialog import OtherProject
    from curvis.ui.analyze_dialog import AnalyzeDialog
    from curvis.ui.calculate_dialog import CalculateDialog
    from curvis.ui.constants_dialog import ResultValues
    from curvis.ui.embedded import DocumentFigure
    from curvis.ui.plate.pane import PlatePane

RESULTS_PANEL_WIDTH = 520
"""Starting width of the Results and Graph panels."""
RESULTS_TAB, GRAPH_TAB = 0, 1
NO_LEGEND = "The graph has no legend with labels to edit."


@dataclass(frozen=True)
class TableState:
    """What a table showed when another table was selected: the place in the table and
    the graph and analysis shown next to it. Selecting the table again brings it back."""

    position: ViewPosition
    graph_id: str | None
    analysis_id: str | None
    plate: PlateState | None = None


@dataclass(frozen=True)
class PlateState:
    """What was shown of a table's plate."""

    shown: bool
    by_reading: bool
    anchor: tuple[int, int]
    current: tuple[int, int]


ONLY_TABLE = "This project has only one table. Add another one first."
SELECT_A_NUMBER = "Select one number in the results first"
NOT_INTERPOLATED = "Turn on Interpolate unknowns in a curve fit first"


def interpolation_problem(analysis: Analysis | None) -> str | None:
    """Why ``analysis`` has no interpolated X to write (no full stop), or None."""
    on = analysis is not None and getattr(analysis.params, "interpolate", False)
    return None if on else NOT_INTERPOLATED


class DocumentTab(
    QWidget,
    StyleActions,
    LayoutActions,
    LayoutExportActions,
    DataExportActions,
    LinkedActions,
    PlateActions,
):
    """The tab of one document: the view of its selected table, or a placeholder.

    The table tabs along the bottom select the table. The table view, the Results and
    the Graph panel and every table action follow the selected table. Commands keep the
    selection; when the selected table is removed its neighbour is selected, and a table
    that is added (or brought back by undo) is selected. Undoing an added table goes back
    to the table that was selected before it. After the tables come the layouts: one that is
    selected fills the tab in place of the table (:mod:`curvis.ui.layout_actions`).

    ``message`` sends short notes for the status bar, such as why an edit was refused.
    With a ``scheduler``, the tab keeps the document's calculated columns and analyses up
    to date. ``recent_analyses`` gives the recently used analysis types (newest first);
    ``analysis_used`` is sent with the type of each analysis that is run.
    """

    message = Signal(str)
    manage_constants_requested = Signal()
    analysis_used = Signal(str)
    state_changed = Signal()
    """What the tab's actions can act on changed (e.g. the analysis shown)."""

    def __init__(
        self,
        document: Document,
        path: Path | None,
        parent: QWidget | None = None,
        *,
        decimal_places: int = DECIMAL_PLACES_DEFAULT,
        scheduler: Scheduler | None = None,
        global_constants: Callable[[], Sequence[ProjectConstant]] = list,
        recent_analyses: Callable[[], Sequence[str]] = list,
        graph_defaults: Callable[[], GraphDefaults] = GraphDefaults,
        palettes: Callable[[], Sequence[ColorScheme]] = list,
        styles: Callable[[], list[SavedStyle]] = list,
        set_styles: Callable[[list[SavedStyle]], None] | None = None,
        equations: Callable[[], list[UserEquation]] = list,
        set_equations: Callable[[list[UserEquation]], None] | None = None,
        export_defaults: Callable[[], tuple[str, int]] = lambda: ("png", 300),
        decimal_comma: Callable[[], bool] = lambda: False,
        p_display: PDisplay = DEFAULT_P_DISPLAY,
        other_projects: Callable[[], Sequence[OtherProject]] = list,
        plate_layouts: Callable[[], list[PlateLayout]] = list,
        set_plate_layouts: Callable[[list[PlateLayout]], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self._other_projects = other_projects
        self._plate_layouts = plate_layouts
        self._set_plate_layouts = set_plate_layouts
        self._updates = None
        self._asked_to_update = False
        self._graph_defaults = graph_defaults
        """What a new graph copies from the Settings, read when the graph is made."""
        self._palettes = palettes
        self._styles = styles
        """The styles kept in all projects (the Settings)."""
        self._set_styles = set_styles
        self._equations = equations
        """The equations kept in all projects (the Settings)."""
        self._set_equations = set_equations
        self._equation_folder: Path | None = path.parent if path is not None else None
        self._last_match_source: str | None = None
        """The source of this tab's last Match style (picked first next time)."""
        self._style_folder: Path | None = path.parent if path is not None else None
        self._export_defaults = export_defaults
        self._decimal_comma = decimal_comma
        """Whether the Settings write decimals with a comma."""
        self._data_exports = {}
        self._data_choice = None
        self.path = path
        self.file_mtime_ns: int | None = None
        """The modification time of ``path`` when the project was last opened or saved."""
        self.embedded: DocumentFigure | None = None
        """The figure of a Word or PowerPoint document that this tab edits, if it does."""
        self.embedded_id = ""
        """The graph or layout that is its picture."""
        self.check_file_changed = False
        """A recovered project: Save warns first if ``path`` changed after
        ``file_mtime_ns`` (another program, or another copy of the project, saved it)."""
        self._decimal_places = decimal_places
        self._global_constants = global_constants
        self._recent_analyses = recent_analyses
        self.engine: CalcEngine | None = None
        self.analysis_engine: AnalysisEngine | None = None
        self.graph_engine: GraphEngine | None = None
        self.scheduler = scheduler
        self._pending_exports: dict[str, Path] = {}
        self._pending_images = {}
        self._image_folder = None
        self._waiting_for_pictures = {}
        self._copied = "graph"
        self._figure_project: tuple[bytes, str] | None = None
        """The project that goes on the clipboard with the graph or layout being copied, and
        the id of that; None for a plain picture."""
        self._copy_node = f"copy-graph:{id(self)}"
        self._export_settings: tuple[str, int] | None = None
        """The format and resolution of this tab's last export; the first one starts
        from the Settings."""
        self._export_colors = "rgb"
        """The colours of this tab's last TIFF."""
        self._export_folder: Path | None = path.parent if path is not None else None
        if scheduler is not None:
            scheduler.finished.connect(self._on_job_finished)
            scheduler.failed.connect(self._on_job_failed)
            from curvis.compute.analysis_engine import AnalysisEngine
            from curvis.compute.calc_engine import CalcEngine
            from curvis.compute.graph_engine import GraphEngine

            self.engine = CalcEngine(document, scheduler, global_constants, self)
            self.engine.values_changed.connect(self._on_values_changed)
            self.analysis_engine = AnalysisEngine(document, self.engine, self)
            self.graph_engine = GraphEngine(document, self.engine, self.analysis_engine, self)
        self.table_view: TableView | None = None
        self.plate_pane: PlatePane | None = None
        """Holds the plate and ``table_view`` while the table shown has a plate."""
        self.placeholder = QLabel("This project has no tables yet.", self)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setEnabled(False)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        self.side_tabs = QTabWidget(self.splitter)
        self.side_tabs.setObjectName("sidePanels")
        self.side_tabs.setDocumentMode(True)
        self.side_tabs.setMinimumWidth(260)
        self.results_panel = ResultsPanel(document, self.analysis_engine, self.side_tabs)
        self._p_display = p_display
        self.results_panel.set_p_display(p_display)
        if self.graph_engine is not None:
            self.graph_engine.p_display = p_display
        self.results_panel.normality_requested.connect(self.test_normality)
        self.results_panel.current_changed.connect(self.state_changed)
        self.results_panel.selection_changed.connect(self.state_changed)
        self.graph_panel = GraphPanel(document, self.graph_engine, self.side_tabs)
        self.graph_panel.current_changed.connect(self.state_changed)
        self.graph_panel.toggle_requested.connect(self._toggle_series)
        self.graph_panel.rename_requested.connect(self.rename_graph)
        self.graph_panel.match_requested.connect(self.match_style)
        self.graph_panel.label_requested.connect(self.edit_legend_label)
        self.graph_panel.annotation_changed.connect(self._set_annotations)
        self.graph_panel.annotation_deleted.connect(self._delete_annotations)
        self.graph_panel.annotation_selection_changed.connect(self.state_changed)
        self.graph_panel.part_format_requested.connect(
            lambda part, series: self.format_graph(part=part, series=series)
        )
        self.graph_panel.annotation_format_requested.connect(
            lambda annotation_id: self.format_graph(annotation=annotation_id)
        )
        self.graph_panel.hint.connect(self.message)
        self.side_tabs.addTab(self.results_panel, "Results")
        self.side_tabs.addTab(self.graph_panel, "Graph")
        self.side_tabs.currentChanged.connect(lambda _i: self.state_changed.emit())
        self.splitter.addWidget(self.side_tabs)
        self.splitter.setStretchFactor(0, 1)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self.table_tabs = TableTabs(self)
        self.layout_page = None
        """The page of the layout shown (made when the first one is)."""
        self._layout_id = None
        self._layout_buttons = {}
        self.table_tabs.current_changed.connect(self.select_tab)
        self.table_tabs.new_layout_requested.connect(self.new_layout)
        self.table_tabs.new_requested.connect(self.new_table)
        self.table_tabs.new_plate_requested.connect(self.new_plate)
        self.table_tabs.rename_requested.connect(self.rename_tab)
        self.table_tabs.close_requested.connect(self.close_tab)
        self.table_tabs.move_requested.connect(self.move_table)
        self.table_tabs.duplicate_requested.connect(
            lambda table_id, with_data: self.duplicate_table(table_id, with_data=with_data)
        )
        self.table_tabs.apply_requested.connect(self.apply_to_table)
        self.table_tabs.apply_problem = self.apply_problem
        self._layout.addWidget(self.placeholder, 1)
        self._layout.addWidget(self.splitter, 1)
        self._layout.addWidget(self.table_tabs, 0)
        self._table_id: str | None = None
        self._table_index = 0
        self._side_width = RESULTS_PANEL_WIDTH
        self._views: dict[str, TableState] = {}
        """Per table, where the user was when another table was selected (this session
        only; not saved with the project)."""
        # command that added a table -> the table selected before it (for its undo)
        self._selected_before: WeakKeyDictionary[Command, str | None] = WeakKeyDictionary()
        self._show_table(document.tables[0].id if document.tables else None)
        self._unsubscribe = document.undo_stack.subscribe(self._on_undo_event)
        self.destroyed.connect(lambda *_: self._unsubscribe())

    @property
    def title(self) -> str:
        """The file name without extension, or the document name for a new project."""
        if self.embedded is not None:
            return self.embedded.title
        return self.path.stem if self.path is not None else self.document.name

    @property
    def is_modified(self) -> bool:
        """True when there are changes since the last save (or since it was created)."""
        return not self.document.undo_stack.is_clean

    @property
    def is_computing(self) -> bool:
        """True while results or graphs are not up to date with the data."""
        return self.engine is not None and self.engine.busy

    @property
    def global_constants(self) -> Sequence[ProjectConstant]:
        """The constants of the Settings."""
        constants: Sequence[ProjectConstant] = self._global_constants()
        return constants

    def set_p_display(self, display: PDisplay) -> None:
        """Show P values as ``display`` (Settings, Results): in the results and on
        comparison brackets that show P values."""
        self._p_display = display
        self.results_panel.set_p_display(display)
        if self.graph_engine is not None:
            self.graph_engine.set_p_display(display)
        if self.layout_page is not None:
            self.layout_page.refresh_values()

    def set_decimal_places(self, places: int) -> None:
        self._decimal_places = places
        if self.table_view is not None:
            self.table_view.model().set_decimal_places(places)

    def close_engine(self) -> None:
        """Stop recomputing (the tab is closing)."""
        if self.layout_page is not None:
            self.layout_page.close_page()
        if self._updates is not None:
            self._updates.close()
            self._updates = None
        if self.scheduler is not None:
            self.scheduler.finished.disconnect(self._on_job_finished)
            self.scheduler.failed.disconnect(self._on_job_failed)
            self.scheduler = None
        if self.graph_engine is not None:
            self.graph_engine.close()
            self.graph_engine = None
        if self.analysis_engine is not None:
            self.analysis_engine.close()
            self.analysis_engine = None
        if self.engine is not None:
            self.engine.close()
            self.engine = None

    # --- calculations ----------------------------------------------------------------------

    def result_values(self) -> ResultValues | None:
        """What the project's constants can take their value from."""
        from curvis.ui.constants_dialog import ResultValues
        from curvis.ui.value_picker import ValueSource

        if self.engine is None or self.analysis_engine is None:
            return None
        results = self.analysis_engine.results
        source = ValueSource(self.document, self._table_id, results, self._p_display, self)
        return ResultValues(source, self.engine.link_problem)

    def selected_value(self) -> ValueRef | None:
        """The link to the number selected in the Results panel (None: not one number that
        a constant can have)."""
        cell, analysis_id = self.results_panel.selected_cell, self.current_analysis_id
        values = self.result_values() if cell and analysis_id else None
        if values is None or cell is None or analysis_id is None:
            return None
        ref = values.source.ref_in_grid(analysis_id, *cell)
        return ref if ref is not None and values.number(ref) is not None else None

    def make_constant(self) -> bool:
        """Ask for the name and unit of a new project constant that follows the number
        selected in the Results panel, and add it; True if it was added."""
        from curvis.core import AddConstant
        from curvis.ui.constants_dialog import ConstantEditor

        ref, values = self.selected_value(), self.result_values()
        if ref is None or values is None:
            self.message.emit(f"{SELECT_A_NUMBER}.")
            return False
        editor = ConstantEditor("Add constant", values.suggested(ref), self, values, new=True)
        try:
            if self._exec_dialog(editor) != QDialog.DialogCode.Accepted:
                return False
            constant = editor.constant()
        finally:
            editor.deleteLater()
        if not self._execute(AddConstant(constant)):
            return False
        self.message.emit(f"Added the constant {constant.name}: use its name in formulas.")
        return True

    def _linked_values(self) -> dict[str, float]:
        return self.engine.linked.known() if self.engine is not None else {}

    def calculate(self) -> bool:
        """Open the Calculate dialog for the shown table; True if columns were added."""
        if self.table_view is None:
            return False
        from curvis.ui.calculate_dialog import CalculateDialog, selected_sources

        model = self.table_view.model()
        selected = [c.id for c in model.columns_at(self.table_view.selected_columns())]
        dialog = CalculateDialog(
            self.document,
            model.table_id,
            selected=selected_sources(model.table, selected),
            global_constants=self._global_constants(),
            linked_values=self._linked_values,
            manage_constants=self.manage_constants_requested.emit,
            parent=self,
        )
        return self._run_dialog(dialog, editing=False)

    def edit_calculation(self, column_id: str | None = None) -> bool:
        """Reopen the Calculate dialog for the calculation of ``column_id`` (default: current)."""
        if self.table_view is None:
            return False
        column_id = column_id or self.table_view.current_calculated_column()
        calculation = self.document.calculation_of(column_id) if column_id else None
        if calculation is None:
            self.message.emit("This column is not calculated.")
            return False
        from curvis.ui.calculate_dialog import CalculateDialog

        dialog = CalculateDialog(
            self.document,
            calculation.table_id,
            calculation=calculation,
            global_constants=self._global_constants(),
            linked_values=self._linked_values,
            manage_constants=self.manage_constants_requested.emit,
            parent=self,
        )
        return self._run_dialog(dialog, editing=True)

    def _run_dialog(self, dialog: CalculateDialog, *, editing: bool) -> bool:
        from curvis.core import add_calculation, edit_calculation

        try:
            if self._exec_dialog(dialog) != QDialog.DialogCode.Accepted:
                return False
            calculation = dialog.calculation()
            try:
                build = edit_calculation if editing else add_calculation
                self.document.execute(build(self.document, calculation))
            except CommandError as exc:
                self.message.emit(str(exc))
                return False
            return True
        finally:
            dialog.deleteLater()

    # --- analyses --------------------------------------------------------------------------

    @property
    def current_analysis_id(self) -> str | None:
        """The analysis shown in the Results panel."""
        return self.results_panel.current_id

    def analyze(self) -> bool:
        """Open the Analyze dialog for the shown table; True if an analysis was added."""
        if self.table_view is None:
            return False
        from curvis.ui.analyze_dialog import AnalyzeDialog

        dialog = AnalyzeDialog(
            self.document,
            self.table_view.model().table_id,
            recent=self._recent_analyses(),
            **self._analyze_context(),
            parent=self,
        )
        return self._run_analyze_dialog(dialog, editing=False)

    def _analyze_context(self) -> dict[str, Any]:
        """What the Analyze dialog reads besides the document: the saved equations and
        the constants."""
        from curvis.formula.constants import resolve_constants
        from curvis.ui.equation_library import EquationLibrary

        library = EquationLibrary(
            self.document, self._equations, self._set_equations, self._equation_folder
        )

        def constants() -> dict[str, float]:
            if self.engine is not None:
                return self.engine.constant_values()
            return resolve_constants(self._global_constants(), self.document.constants)

        def manage_constants() -> dict[str, float]:
            self.manage_constants_requested.emit()
            return constants()

        return {
            "equations": library,
            "constants": constants(),
            "manage_constants": manage_constants,
        }

    def edit_analysis(self, analysis_id: str | None = None) -> bool:
        """Reopen the Analyze dialog with the stored parameters of ``analysis_id`` (default:
        the analysis shown in the Results panel)."""
        analysis_id = analysis_id or self.current_analysis_id
        if analysis_id is None:
            self.message.emit("There is no analysis to edit.")
            return False
        from curvis.ui.analyze_dialog import AnalyzeDialog

        analysis = self.document.analysis(analysis_id)
        dialog = AnalyzeDialog(
            self.document,
            analysis.table_id,
            analysis=analysis,
            recent=self._recent_analyses(),
            **self._analyze_context(),
            parent=self,
        )
        return self._run_analyze_dialog(dialog, editing=True)

    def test_normality(self, analysis_id: str | None = None) -> bool:
        """Show normality tests of the groups of ``analysis_id`` (default: the one shown):
        an existing normality analysis of the same groups, else a new one with the default
        options, added as one undoable step. True if one is shown."""
        from curvis.analysis.base import Analysis, get
        from curvis.core import add_analysis

        analysis_id = analysis_id or self.current_analysis_id
        if analysis_id is None:
            return False
        try:
            source = self.document.analysis(analysis_id)
        except KeyError:
            return False
        kind = "normality_tests"
        for existing in self.document.analyses_of(source.table_id):
            if existing.type == kind and set(existing.inputs) == set(source.inputs):
                self.results_panel.set_current(existing.id)
                self.show_results()
                return True
        analysis = Analysis(kind, source.table_id, source.inputs, get(kind).default_params())
        try:
            self.document.execute(add_analysis(self.document, analysis))
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        self.results_panel.set_current(analysis.id)
        self.show_results()
        self.analysis_used.emit(kind)
        return True

    def delete_analysis(self, analysis_id: str | None = None) -> bool:
        """Delete ``analysis_id`` (default: the one shown) after a warning, as an
        undoable step. Its fitted curves leave the graphs that show them."""
        from curvis.core import (
            anchored_on,
            constants_on,
            drawn_by,
            layouts_anchored_on,
            overlaid_on,
            remove_analysis,
        )
        from curvis.core.analysis_commands import drawn_kind
        from curvis.ui.close_table_dialog import DeleteDialog, values_lost

        analysis_id = analysis_id or self.current_analysis_id
        if analysis_id is None:
            return False
        try:
            analysis = self.document.analysis(analysis_id)
        except KeyError:
            return False
        try:
            name = analysis.title
        except KeyError:
            name = analysis.type
        graphs = len(overlaid_on(self.document, analysis_id))
        items = (
            [f"Its fitted curves on {graphs} graph{'s' if graphs > 1 else ''}"] if graphs else []
        )
        kinds: dict[str, int] = {}
        for g in drawn_by(self.document, analysis_id):
            kinds[drawn_kind(g)] = kinds.get(drawn_kind(g), 0) + 1
        for kind, count in kinds.items():
            items.append(f"{count} {kind}{'s' if count > 1 else ''} drawn from it")
        gone = {g.id for g in drawn_by(self.document, analysis_id)}
        annotated = [g for g in anchored_on(self.document, {analysis_id}) if g.id not in gone]
        constants = constants_on(self.document, {analysis_id})
        pages = [x.name for x in layouts_anchored_on(self.document, {analysis_id})]
        items += values_lost(len(annotated), [c.name for c in constants], pages)
        dialog = DeleteDialog(
            "Delete analysis",
            f"Deleting “{name}” removes the analysis and its results from the project.",
            "Delete analysis",
            items,
            self,
        )
        if not self._confirm(dialog):
            return False
        try:
            self.document.execute(remove_analysis(self.document, analysis_id))
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        return True

    def copy(self) -> None:
        """Copy the selection of the Results panel when it has the focus, else of the plate or
        the table."""
        if self.results_panel.has_focus_inside():
            self.results_panel.copy_selection()
        elif self.shown_plate is not None:
            self.copy_readings()
        elif self.table_view is not None:
            self.table_view.copy_selection()

    def _run_analyze_dialog(self, dialog: AnalyzeDialog, *, editing: bool) -> bool:
        from curvis.core import add_analysis, edit_analysis

        try:
            if self._exec_dialog(dialog) != QDialog.DialogCode.Accepted:
                return False
            analysis = dialog.analysis()
            try:
                if editing:
                    command = edit_analysis(self.document, analysis)
                else:
                    command = self._with_overlays(add_analysis(self.document, analysis), analysis)
                self.document.execute(command)
            except CommandError as exc:
                self.message.emit(str(exc))
                return False
            self.results_panel.set_current(analysis.id)
            self.show_results()
            self.analysis_used.emit(analysis.type)
            return True
        finally:
            dialog.deleteLater()

    def _with_overlays(self, command: Command, analysis: Analysis) -> Command:
        """``command`` (adding ``analysis``) together with laying a new fit's curves over
        the XY graphs of its table, as one undo step."""
        from curvis.charts.builder import is_fit, with_fit
        from curvis.core import CommandGroup, edit_graph

        if not is_fit(analysis):
            return command
        graphs = [
            g for g in self.document.graphs_of(analysis.table_id) if g.family is ChartFamily.XY
        ]
        if not graphs:
            return command
        overlays = [edit_graph(self.document, with_fit(g, analysis), "Overlay fit") for g in graphs]
        return CommandGroup(command.summary, [command, *overlays])

    # --- graphs ----------------------------------------------------------------------------

    @property
    def current_graph_id(self) -> str | None:
        """The graph shown in the Graph panel."""
        return self.graph_panel.current_id

    @property
    def showing_graph(self) -> bool:
        return self.side_tabs.currentIndex() == GRAPH_TAB

    @property
    def page_zoom(self) -> PageZoom | None:
        """The zoom of the layout or graph on screen (None: neither is)."""
        if self.current_layout_id is not None:
            return self.layout_page.zoom if self.layout_page is not None else None
        if self.showing_graph and self.current_graph_id is not None:
            return self.graph_panel.zoom
        return None

    def zoom_in(self) -> None:
        if self.page_zoom is not None:
            self.page_zoom.zoom_in()

    def zoom_out(self) -> None:
        if self.page_zoom is not None:
            self.page_zoom.zoom_out()

    def zoom_to_fit(self) -> None:
        if self.page_zoom is not None:
            self.page_zoom.fit()

    def plotter(self, graph_id: str | None = None) -> Plotter | None:
        """What makes a new graph of the shown table (of the whole columns selected in it, if
        any), or changes the graph ``graph_id``."""
        from curvis.charts.plot_types import Plotter

        document = self.document
        calculated = {c.column_id for calc in document.calculations for c in calc.columns}
        if graph_id is not None:
            graph = document.graph(graph_id)
            table = document.table(graph.table_id)
            return Plotter(table, document.analyses, calculated=calculated, current=graph)
        if self.table_view is None:
            return None
        model = self.table_view.model()
        return Plotter(
            document.table(model.table_id),
            document.analyses,
            defaults=self._graph_defaults(),
            calculated=calculated,
            selected=[c.id for c in model.columns_at(self.table_view.whole_selected_columns())],
        )

    def plot(self) -> bool:
        """Open the Plot window for a new graph of the shown table. When whole columns are
        selected, only their series are ticked; otherwise all of them."""
        plotter = self.plotter()
        spec = self._run_plot_dialog(plotter) if plotter is not None else None
        return spec is not None and self.add_graph(spec)

    def _run_plot_dialog(self, plotter: Plotter) -> ChartSpec | None:
        """The graph chosen in the Plot window; None when cancelled or left as it is."""
        from curvis.ui.plot_dialog import PlotDialog

        dialog = PlotDialog(
            self.document,
            plotter,
            scheduler=self.scheduler,
            results=self.analysis_engine.results if self.analysis_engine is not None else {},
            parent=self,
            p_display=self._p_display,
        )
        try:
            return dialog.spec if self._exec_dialog(dialog) and dialog.changed else None
        finally:
            dialog.deleteLater()

    def add_graph(self, spec: ChartSpec) -> bool:
        """Add the new graph ``spec`` to the project and show it; one undo step."""
        from curvis.core import add_graph

        try:
            self.document.execute(add_graph(self.document, spec))
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        self.show_graph()
        self.graph_panel.set_current(spec.id)
        return True

    def plot_residuals(self, analysis_id: str | None = None) -> bool:
        """Make a residual plot of the curve fit ``analysis_id`` (default: the one shown
        in the Results panel) and show it."""
        from curvis.charts.builder import residual_problem, residual_spec

        analysis_id = analysis_id or self.current_analysis_id
        if analysis_id is None:
            return False
        analysis = next((a for a in self.document.analyses if a.id == analysis_id), None)
        problem = residual_problem(analysis)
        if problem is not None or analysis is None:
            self.message.emit(f"{problem}.")
            return False
        table = self.document.table(analysis.table_id)
        return self.add_graph(residual_spec(table, analysis, self._graph_defaults()))

    def write_interpolated(self, analysis_id: str | None = None) -> bool:
        """Add the interpolated X of the curve fit ``analysis_id`` (default: the one shown
        in the Results panel) to its table, one column per series, as one undoable step."""
        from curvis.core import write_interpolated

        analysis_id = analysis_id or self.current_analysis_id
        engine = self.analysis_engine
        if analysis_id is None or engine is None:
            return False
        analysis = next((a for a in self.document.analyses if a.id == analysis_id), None)
        problem = interpolation_problem(analysis)
        if problem is not None or analysis is None:
            self.message.emit(f"{problem}.")
            return False
        if engine.is_stale(analysis_id):
            self.message.emit("The fit is still being calculated. Try again in a moment.")
            return False
        result = engine.results.get(analysis_id)
        found = result.interpolated if result is not None else ()
        try:
            self.document.execute(write_interpolated(self.document, analysis.table_id, found))
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        written = sum(any(x == x for x in s.x) for s in found)
        where = "a new column" if written == 1 else f"{written} new columns"
        diluted = any(s.in_sample for s in found)
        times = ", multiplied by the dilution factor" if diluted else ""
        self.message.emit(f"Interpolated X written to {where}{times}.")
        return True

    def delete_graph(self, graph_id: str | None = None) -> bool:
        """Delete ``graph_id`` (default: the one shown) after a warning, as an undoable
        step."""
        from curvis.core import remove_graph
        from curvis.ui.close_table_dialog import DeleteDialog

        graph_id = graph_id or self.current_graph_id
        if graph_id is None:
            return False
        name = self.graph_panel.name_of(graph_id)
        dialog = DeleteDialog(
            "Delete graph",
            f"Deleting “{name}” removes the graph from the project.",
            "Delete graph",
            on_layouts(self.document, [graph_id]),
            parent=self,
        )
        if not self._confirm(dialog):
            return False
        try:
            self.document.execute(remove_graph(self.document, graph_id))
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        return True

    def rename_graph(self, graph_id: str | None = None) -> bool:
        """Edit the name of ``graph_id`` (default: the one shown) in place, over the
        Graph panel's list. A refused name keeps the old one and says why."""
        from curvis.core import graph_name, rename_graph

        graph_id = graph_id or self.current_graph_id
        if graph_id is None:
            return False
        self.show_graph()

        def commit(text: str) -> bool:
            name = " ".join(text.split())
            unchanged = not self.document.graph(graph_id).name if not name else False
            if unchanged or name == graph_name(self.document, graph_id):
                return True
            try:
                command = rename_graph(self.document, graph_id, name)
            except CommandError as exc:
                self.message.emit(f"{exc} The old name was kept.")
                return True
            self._execute(command)
            return True

        editor = self.graph_panel.edit_name(graph_id, commit, self.graph_panel.combo)
        return editor is not None

    def edit_legend_label(self, source: str | None = None) -> bool:
        """Edit a label in the legend of the graph shown in place: that of the entry of the
        series ``source`` (default: the first). Tab goes on to the next one, Shift+Tab to the
        previous."""
        from curvis.charts.builder import legend_items
        from curvis.charts.legend_labels import label_runs
        from curvis.charts.richtext import spans_of
        from curvis.core import set_legend_label

        graph_id = self.current_graph_id
        if graph_id is None:
            return False
        self.show_graph()
        chart = self.graph_panel.chart
        sources = chart.label_sources() if chart is not None else []
        graph = self.document.graph(graph_id)
        if not sources or not graph.show_legend:
            self.message.emit(NO_LEGEND)
            return False
        source = source if source in sources else sources[0]
        items = legend_items(graph, self.document.table(graph.table_id))
        index = next((i for i, (found, _name) in enumerate(items) if source in found), None)
        if index is None:
            return False
        old = spans_of(label_runs(graph, items)[index])

        def commit(text: str, spans: tuple[TextSpan, ...], step: int) -> None:
            if (text, spans) != old:
                # Refused when nothing changes: spaces typed, or the name itself.
                with suppress(CommandError):
                    self._execute(set_legend_label(self.document, graph_id, source, text, spans))
            at = sources.index(source) + step
            if step and 0 <= at < len(sources):
                self.edit_legend_label(sources[at])

        return self.graph_panel.edit_label(source, old, items[index][1], commit) is not None

    def comparison_choices(self, graph_id: str | None = None) -> list[tuple[str, str]]:
        """(analysis id, name) of the analyses of the graph's table whose comparisons it
        can show, in the order they were made."""
        from curvis.analysis.base import analysis_labels
        from curvis.charts.builder import comparison_problem, is_comparison

        graph_id = graph_id or self.current_graph_id
        if graph_id is None:
            return []
        spec = self.document.graph(graph_id)
        if comparison_problem(spec) is not None:
            return []
        analyses = self.document.analyses_of(spec.table_id)
        labels = analysis_labels(analyses)
        return [(a.id, labels[a.id]) for a in analyses if is_comparison(a, spec.family)]

    def set_comparisons(self, analysis_id: str | None, graph_id: str | None = None) -> bool:
        """Show the comparisons of ``analysis_id`` on the graph ``graph_id`` (default: the
        one shown) as brackets, keeping how they are labelled; None hides them. One undo
        step."""
        from curvis.charts.builder import new_comparisons
        from curvis.core import edit_graph

        graph_id = graph_id or self.current_graph_id
        if graph_id is None:
            return False
        spec = self.document.graph(graph_id)
        old = spec.comparisons
        if analysis_id is None:
            if old is None:
                return False
            changed, summary = replace(spec, comparisons=None), "Hide comparisons"
        else:
            if old is not None and old.analysis_id == analysis_id:
                return False
            new = new_comparisons(spec, analysis_id)
            changed, summary = replace(spec, comparisons=new), "Show comparisons"
        try:
            self.document.execute(edit_graph(self.document, changed, summary))
        except (ValueError, CommandError) as exc:
            self.message.emit(str(exc))
            return False
        return True

    def change_graph_type(self, graph_id: str | None = None) -> bool:
        """Open the Plot window for the graph ``graph_id`` (default: the one shown), to change
        its type, series and options; one undo step."""
        from curvis.charts.plot_types import PlotType, plot_type
        from curvis.core import edit_graph

        graph_id = graph_id or self.current_graph_id
        plotter = self.plotter(graph_id) if graph_id is not None else None
        spec = self._run_plot_dialog(plotter) if plotter is not None else None
        if spec is None or graph_id is None:
            return False
        kind = plot_type(spec)
        same = kind is plot_type(self.document.graph(graph_id))
        name = kind.label if kind is PlotType.QQ_PLOT else kind.label.lower()
        summary = "Change graph" if same else f"Change graph type to {name}"
        try:
            self.document.execute(edit_graph(self.document, spec, summary))
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        return True

    def add_annotation(self, kind: AnnotationKind) -> bool:
        """Let the user place a new text, arrow, line or rectangle on the graph or the layout
        shown."""
        if self.current_layout_id is not None:
            return self.annotate_layout(kind)
        if self.current_graph_id is None:
            return False
        self.show_graph()
        self.graph_panel.start_annotation(kind)
        return True

    def align_annotations(self, how: Align) -> None:
        """Line up the annotations selected on the graph shown, or the panels selected on
        the layout shown."""
        if self.current_layout_id is not None:
            self.align_panels(how)
            return
        self.show_graph()
        self.graph_panel.align_annotations(how)

    def _set_annotations(self, annotations: Sequence[Annotation], verb: str) -> None:
        from curvis.core import set_annotations

        graph_id = self.current_graph_id
        if graph_id is not None:
            try:
                command = set_annotations(self.document, graph_id, annotations, verb)
            except CommandError as exc:
                self.message.emit(str(exc))
            else:
                self._execute(command)

    def _delete_annotations(self, annotation_ids: Sequence[str]) -> None:
        from curvis.core import delete_annotations

        graph_id = self.current_graph_id
        if graph_id is not None:
            try:
                command = delete_annotations(self.document, graph_id, annotation_ids)
            except CommandError as exc:
                self.message.emit(str(exc))
            else:
                self._execute(command)

    def format_graph(
        self,
        graph_id: str | None = None,
        annotation: str = "",
        part: ChartPart | None = None,
        series: tuple[str, ...] = (),
    ) -> bool:
        """Open the Format dialog for ``graph_id`` (default: the one shown), on its
        annotation with the id ``annotation`` or on the options of ``part`` (with ``series``
        selected) if given; Apply stores the changes as one undo step."""
        from curvis.core import edit_graph
        from curvis.ui.format_dialog import FormatDialog

        if self.current_layout_id is not None:
            graph_id = graph_id or self.layout_graph_id
        else:
            graph_id = graph_id or self.current_graph_id
        if graph_id is None:
            return False
        engine = self.graph_engine
        dialog = FormatDialog(
            self.document,
            graph_id,
            scheduler=self.scheduler,
            results=self.analysis_engine.results if self.analysis_engine is not None else {},
            data=engine.data.get(graph_id) if engine is not None else None,
            palettes=self._palettes(),
            parent=self,
            p_display=self._p_display,
        )
        if annotation:
            dialog.show_annotation(annotation)
        elif part is not None:
            dialog.show_part(part, series)
        try:
            if not self._exec_dialog(dialog) or not dialog.changed:
                return False
            try:
                self.document.execute(edit_graph(self.document, dialog.spec, "Format graph"))
            except CommandError as exc:
                self.message.emit(str(exc))
                return False
            return True
        finally:
            dialog.deleteLater()

    def export_graph(self, graph_id: str | None = None) -> bool:
        """Ask for a format and a file, then export ``graph_id`` (default: the one shown)
        in a worker process."""
        from curvis.charts.render_mpl.export import ExportFormat, TiffColors
        from curvis.ui.export_dialog import ExportDialog

        graph_id = graph_id or self.current_graph_id
        if graph_id is None:
            return False
        spec = self.document.graph(graph_id)
        fmt, dpi = self._export_settings or self._export_defaults()
        dialog = ExportDialog(
            spec,
            fmt=ExportFormat(fmt),
            dpi=dpi,
            colors=TiffColors(self._export_colors),
            parent=self,
        )
        try:
            if not self._exec_dialog(dialog):
                return False
            chosen, dpi, colors = dialog.export_format, dialog.dpi.value(), dialog.colors
            self._export_colors = dialog.colors_combo.currentData()
        finally:
            dialog.deleteLater()
        self._export_settings = (chosen.value, dpi)
        path = self._ask_export_path(spec, chosen)
        if path is None:
            return False
        self._export_folder = path.parent
        return self.start_export(graph_id, path, chosen, dpi, colors)

    def start_export(
        self,
        graph_id: str,
        path: Path,
        fmt: ExportFormat,
        dpi: int,
        colors: TiffColors | str = "rgb",
    ) -> bool:
        """Write the graph ``graph_id`` to ``path``, off the UI thread when there is a
        scheduler. The status bar says when it is done."""
        from curvis.charts.render_mpl.export import export_graph

        spec = self.document.graph(graph_id)
        data = self._graph_data(spec)
        if self.scheduler is None:
            try:
                export_graph(spec, data, str(path), fmt, dpi, colors)
            except (OSError, ValueError) as exc:
                self.message.emit(f"Could not export {path.name}: {exc}")
                return False
            self.message.emit(f"Exported {path.name}.")
            return True
        from curvis.compute import Job

        node = f"export:{path}"
        self._pending_exports[node] = path
        self.message.emit(f"Exporting {path.name}…")
        job = Job(export_graph, (spec, data, str(path), fmt.value, dpi, str(colors)))
        self.scheduler.submit(node, job, weight="heavy", delay_ms=0)
        return True

    def _graph_data(self, spec: ChartSpec) -> ChartData:
        """What ``spec`` draws now, computed here when the Graph panel's is out of date."""
        from curvis.charts.data import anchored_values, compute, gather

        engine = self.graph_engine
        data = engine.data.get(spec.id) if engine is not None else None
        if data is None or (engine is not None and engine.is_stale(spec.id)):
            results = self.analysis_engine.results if self.analysis_engine is not None else {}
            table = self.document.table(spec.table_id)
            anchored = anchored_values(self.document, spec, results, self._p_display)
            data = compute(gather(table, spec, results, self._p_display, anchored))
        return data

    def copy_graph_with_data(self) -> bool:
        """Put the graph shown on the clipboard with its data, so that it opens in Curvis
        from a Word or PowerPoint document (Windows only)."""
        from curvis.charts.render_mpl.emf import copy_graph

        graph_id = self.current_graph_id
        if graph_id is None or not self._take_project("graph", graph_id):
            return False
        spec = self.document.graph(graph_id)
        return self._copy_drawn(copy_graph, (spec, self._graph_data(spec)))

    def _take_project(self, what: str, figure_id: str) -> bool:
        """Keep the project of the graph or layout ``figure_id`` until its picture is drawn."""
        from curvis.ui.embedded import project_of

        self._copied = what
        try:
            self._figure_project = project_of(self, figure_id), figure_id
        except OSError as exc:
            self.message.emit(f"Could not copy the {what}: {exc}")
            return False
        return True

    def copy_graph(self, graph_id: str | None = None) -> bool:
        """Put the graph ``graph_id`` (default: the one shown) on the clipboard, as an image
        and a drawing, drawn in a worker process. The status bar says when it is done."""
        from curvis.charts.render_mpl.export import copy_graph
        from curvis.ui.graph_clipboard import vector_format

        graph_id = graph_id or self.current_graph_id
        if graph_id is None:
            return False
        self._figure_project = None
        self._copied = "graph"
        spec = self.document.graph(graph_id)
        return self._copy_drawn(copy_graph, (spec, self._graph_data(spec), vector_format()))

    def _copy_drawn(self, draw: Callable[..., CopiedGraph], args: tuple[Any, ...]) -> bool:
        """Put the graph that ``draw`` draws on the clipboard."""
        if self.scheduler is None:
            return self._put_on_clipboard(draw(*args))
        from curvis.compute import Job

        self.message.emit("Copying the graph…")
        self._forget_pictures(self._copy_node)  # of a layout copied before
        # One node for all graphs of the tab: only the last one copied counts.
        self.scheduler.submit(self._copy_node, Job(draw, args), weight="heavy", delay_ms=0)
        return True

    def _put_on_clipboard(self, graph: CopiedGraph) -> bool:
        from curvis.ui.embedded import COPIED
        from curvis.ui.graph_clipboard import set_clipboard, set_figure

        figure, self._figure_project = self._figure_project, None
        try:
            if figure is not None:
                project, shown = figure
                set_figure(project, graph, shown)
                self.message.emit(COPIED.format(self._copied))
                return True
            set_clipboard(graph)
        except OSError as exc:
            self.message.emit(f"Could not copy the {self._copied}: {exc}")
            return False
        self.message.emit(f"Copied the {self._copied}.")
        return True

    def _ask_export_path(self, spec: ChartSpec | LayoutSpec, fmt: ExportFormat) -> Path | None:
        """Ask where to save the export (tests replace this)."""
        from PySide6.QtWidgets import QFileDialog

        name = export_file_name(self.document, spec)
        title = "Export graph" if isinstance(spec, ChartSpec) else "Export layout"
        folder = self._export_folder or Path.home()
        start = str(folder / f"{name}{fmt.suffixes[0]}")
        filters = f"{fmt.label} ({' '.join(f'*{s}' for s in fmt.suffixes)})"
        chosen, _filter = QFileDialog.getSaveFileName(self, title, start, filters)
        if not chosen:
            return None
        path = Path(chosen)
        return (
            path
            if path.suffix.lower() in fmt.suffixes
            else path.with_name(f"{path.name}{fmt.suffixes[0]}")
        )

    def _on_job_finished(self, node: str, result: object) -> None:
        if self._on_pictures_ready(node, result):
            return
        if node == self._copy_node:
            self._put_on_clipboard(cast("CopiedGraph", result))
            return
        if self._on_images_read(node, result) or self._on_data_exported(node):
            return
        path = self._pending_exports.pop(node, None)
        if path is not None:
            self.message.emit(f"Exported {path.name}.")

    def _on_job_failed(self, node: str, error: object) -> None:
        node = self._failed_drawing(node)
        if node == self._copy_node:
            self.message.emit(
                f"Could not copy the {self._copied}: {getattr(error, 'message', error)}"
            )
            return
        if self._pending_images.pop(node, None) is not None:
            self.message.emit(f"Could not import: {getattr(error, 'message', error)}")
            return
        if self._on_data_export_failed(node, error):
            return
        path = self._pending_exports.pop(node, None)
        if path is not None:
            reason = getattr(error, "message", str(error))
            self.message.emit(f"Could not export {path.name}: {reason}")

    def show_results(self) -> None:
        self.side_tabs.setCurrentIndex(RESULTS_TAB)

    def show_graph(self) -> None:
        self.side_tabs.setCurrentIndex(GRAPH_TAB)

    def _toggle_series(self, graph_id: str, source: str, visible: bool) -> None:
        from curvis.core import set_series_visible

        try:
            self.document.execute(set_series_visible(self.document, graph_id, source, visible))
        except CommandError as exc:
            self.message.emit(str(exc))

    def _confirm(self, dialog: QDialog) -> bool:
        """Show the warning ``dialog``; True if the user chose to go on."""
        try:
            return bool(self._exec_dialog(dialog) == QDialog.DialogCode.Accepted)
        finally:
            dialog.deleteLater()

    def _exec_dialog(self, dialog: QDialog) -> int:
        """Show ``dialog`` modally (tests replace this)."""
        return dialog.exec()

    def _on_values_changed(self, table_id: str) -> None:
        if self.table_view is not None and self.table_view.model().table_id == table_id:
            self.table_view.model().refresh_values()

    # --- table view ------------------------------------------------------------------------

    @property
    def current_table_id(self) -> str | None:
        """The selected table."""
        return self._table_id

    @property
    def current_table(self) -> Table | None:
        return self.document.table(self._table_id) if self._table_id is not None else None

    def _shown_table_id(self) -> str | None:
        return self.table_view.model().table_id if self.table_view is not None else None

    def select_table(self, table_id: str) -> None:
        """Show the table ``table_id``."""
        self.leave_layout()
        if table_id != self._table_id:
            self._show_table(table_id)

    @property
    def shown_table_view(self) -> TableView | None:
        """The table view, or None while a layout or its plate is shown in its place."""
        if self.current_layout_id is not None or self.shown_plate is not None:
            return None
        return self.table_view

    @property
    def shows_table(self) -> bool:
        """Whether a table is shown, or its plate: what can be plotted and analyzed."""
        return self.table_view is not None and self.current_layout_id is None

    def _main_widget(self) -> QWidget | None:
        """The plate or the table view, whichever is shown."""
        return self.table_view if self.plate_pane is None else self.plate_pane.main_widget

    def tab_ids(self) -> list[str]:
        """The ids of the tabs along the bottom: the tables, then the layouts."""
        return [*(t.id for t in self.document.tables), *(x.id for x in self.document.layouts)]

    @property
    def current_tab_id(self) -> str | None:
        """The layout or the table shown."""
        return self.current_layout_id or self._table_id

    def _is_layout(self, tab_id: str) -> bool:
        return any(x.id == tab_id for x in self.document.layouts)

    def select_tab(self, tab_id: str) -> None:
        """Show the table or the layout ``tab_id``."""
        if self._is_layout(tab_id):
            self.select_layout(tab_id)
        else:
            self.select_table(tab_id)

    def rename_tab(self, tab_id: str) -> bool:
        return self.rename_layout(tab_id) if self._is_layout(tab_id) else self.rename_table(tab_id)

    def close_tab(self, tab_id: str) -> bool:
        return self.delete_layout(tab_id) if self._is_layout(tab_id) else self.close_table(tab_id)

    def select_next_table(self, step: int = 1) -> None:
        """Select the next (``step`` 1) or previous (-1) table or layout; stops at the
        ends."""
        ids, shown = self.tab_ids(), self.current_tab_id
        if shown not in ids:
            return
        index = ids.index(shown) + step
        if 0 <= index < len(ids):
            self.select_tab(ids[index])

    def new_table(self) -> bool:
        """Add a blank table after the selected one and select it (one undo step)."""
        index = (
            self.document.table_index(self._table_id) + 1
            if self._table_id is not None
            else len(self.document.tables)
        )
        table = Table.blank(new_table_name(self.document))
        return self._execute(AddTable(table, index))

    def _names_in_equations(self) -> set[str]:
        """Names a new constant must not take: those of the global constants, and every name
        in the equations saved for all projects."""
        from curvis.core import equation_names

        names = {c.name for c in self._global_constants()}
        return names | equation_names(self._equations())

    def duplicate_table(self, table_id: str | None = None, *, with_data: bool = True) -> bool:
        """Add a copy of ``table_id`` (default: the selected table) after it, with its
        calculated columns, analyses and graphs, and select it (one undo step)."""
        from curvis.core import duplicate_table

        table_id = table_id or self._table_id
        if table_id is None:
            return False
        try:
            command = duplicate_table(
                self.document, table_id, with_data=with_data, reserved=self._names_in_equations()
            )
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        return self._execute(command)

    def apply_problem(self, table_id: str | None = None) -> str:
        """Why Apply to another table cannot be used, or an empty text."""
        from curvis.core import has_chain

        table_id = table_id or self._table_id
        if table_id is None or not has_chain(self.document, table_id):
            return NO_CHAIN
        return "" if len(self.document.tables) > 1 else ONLY_TABLE

    def apply_to_table(self, table_id: str | None = None) -> bool:
        """Ask for another table, and put the calculated columns, analyses and graphs of
        ``table_id`` (default: the selected table) on it (one undo step)."""
        table_id = table_id or self._table_id
        problem = self.apply_problem(table_id)
        if table_id is None or problem:
            self.message.emit(problem)
            return False
        from curvis.ui.apply_chain_dialog import ApplyChainDialog, summary

        dialog = ApplyChainDialog(self.document, table_id, self._names_in_equations(), self)
        try:
            if self._exec_dialog(dialog) != QDialog.DialogCode.Accepted:
                return False
            target, plan = dialog.target, dialog.plan
        finally:
            dialog.deleteLater()
        if target is None or plan is None or plan.command is None:
            return False
        if not self._execute(plan.command):
            return False
        self.select_table(target.id)
        self.message.emit(f"Added {summary(plan)} to “{target.name}”.")
        return True

    def close_table(self, table_id: str | None = None) -> bool:
        """Delete ``table_id`` (default: the selected table), with its calculated
        columns, analyses and graphs, after the warning; an empty table goes without
        asking. The last table cannot be closed."""
        table_id = table_id or self._table_id
        if table_id is None:
            return False
        if len(self.document.tables) <= 1:
            self.message.emit(LAST_TABLE)
            return False
        table = self.document.table(table_id)
        analyses = self.document.analyses_of(table_id)
        graphs = self.document.graphs_of(table_id)
        if not (is_empty_table(table) and not analyses and not graphs):
            from curvis.core import anchored_on, constants_on, layouts_anchored_on
            from curvis.ui.close_table_dialog import CloseTableDialog

            ids = {a.id for a in analyses}
            others = sum(1 for g in anchored_on(self.document, ids) if g.table_id != table_id)
            constants = [c.name for c in constants_on(self.document, ids)]
            dialog = CloseTableDialog(
                table.name,
                analyses,
                graphs,
                self,
                annotated=others,
                constants=constants,
                layouts=on_layouts(self.document, [g.id for g in graphs]),
                annotated_layouts=[x.name for x in layouts_anchored_on(self.document, ids)],
            )
            try:
                if self._exec_dialog(dialog) != QDialog.DialogCode.Accepted:
                    return False
            finally:
                dialog.deleteLater()
        return self._execute(RemoveTable(table_id))

    def rename_table(self, table_id: str | None = None) -> bool:
        """Edit the name of ``table_id`` (default: the selected table) in its tab."""
        table_id = table_id or self._table_id
        if table_id is None:
            return False

        def commit(text: str) -> bool:
            name = text.strip()
            table = self.document.table(table_id)
            if not name:
                self.message.emit("Enter a table name. The old name was kept.")
            elif name != table.name:
                other = self.document.table_by_name(name)
                if other is not None and other.id != table_id:
                    self.message.emit(
                        f"'{other.name}' is already used in this project. The old name was kept."
                    )
                else:
                    self._execute(RenameTable(table_id, name))
            return True

        # The view shown when the field closes: selecting a table replaces the view, and
        # edit_name itself selects ``table_id``.
        editor = self.table_tabs.edit_name(table_id, commit, self._main_widget)
        return editor is not None

    def move_selected_table(self, step: int = 1) -> bool:
        """Move the selected table one place right (``step`` 1) or left (-1)."""
        if self._table_id is None:
            return False
        index = self.document.table_index(self._table_id) + step
        if not 0 <= index < len(self.document.tables):
            return False
        return self.move_table(self._table_id, index)

    def move_table(self, table_id: str, index: int) -> bool:
        """Move ``table_id`` to position ``index`` (a dragged tab). Tables stay before the
        layouts, and layouts keep their order."""
        index = min(index, len(self.document.tables) - 1)
        if self._is_layout(table_id) or index == self.document.table_index(table_id):
            self._sync_tabs()
            return False
        ok = self._execute(MoveTable(table_id, index))
        if not ok:
            self._sync_tabs()
        return ok

    def _execute(self, command: Command) -> bool:
        try:
            self.document.execute(command)
        except CommandError as exc:
            self.message.emit(str(exc))
            return False
        return True

    def _on_undo_event(self, event: UndoEvent) -> None:
        ids = [t.id for t in self.document.tables]
        command = event.command
        wanted = _table_to_select(event)
        if command is not None and event.kind in ("do", "redo") and wanted is not None:
            # a table was added: undo goes back to the table selected before it
            self._selected_before[command] = self._table_id
        elif command is not None and event.kind == "undo":
            wanted = wanted or self._selected_before.get(command)
        if wanted is None or wanted not in ids:
            wanted = self._table_id
        if wanted not in ids:
            # the selected table is gone: select its neighbour
            wanted = ids[min(self._table_index, len(ids) - 1)] if ids else None
        if _table_to_select(event) is not None:
            self.leave_layout()  # a table was added or brought back: show it
        if wanted != self._shown_table_id():
            self._show_table(wanted)
        else:
            self._sync_plate()
            self._sync_tabs()
        self._follow_layouts(event)
        self._follow_linked(event)

    def focus_next_pane(self, step: int = 1) -> None:
        """Move the keyboard focus to the next pane (F6), or the previous one (Shift+F6):
        the table, the side panel shown (Results or Graph) and the table tabs. Tab cannot
        leave the table, where it moves between cells, so these keys are the way out."""
        page = self.layout_page
        shown = (
            (page.view, page.panel)
            if page is not None and self.current_layout_id is not None
            else (self.plate_pane or self.table_view, self.side_tabs.currentWidget())
        )
        panes: list[QWidget] = [w for w in (*shown, self.table_tabs) if w is not None]
        panes = [p for p in panes if p.isVisible()]
        if not panes:
            return
        focus = QApplication.focusWidget()
        here = next(
            (
                i
                for i, p in enumerate(panes)
                if focus is not None and (focus is p or p.isAncestorOf(focus))
            ),
            -1,
        )
        if here < 0:
            here = 0 if step < 0 else len(panes) - 1  # outside every pane: start from the ends
        target = panes[(here + step) % len(panes)]
        if target is self.plate_pane and self.plate_pane is not None:
            target = self.plate_pane.main_widget
        first_focusable(target).setFocus(Qt.FocusReason.TabFocusReason)

    def _sync_tabs(self) -> None:
        tables = self.document.tables
        if self._table_id is not None:
            self._table_index = self.document.table_index(self._table_id)
            if self.table_view is not None:
                name = self.document.table(self._table_id).name
                self.table_view.setAccessibleName(f"Table {name}")
        self.table_tabs.set_tables(
            [(t.id, t.name) for t in tables],
            self.current_tab_id,
            [(x.id, x.name) for x in self.document.layouts],
            [t.id for t in tables if t.plate is not None],
        )

    def _show_panes(self) -> None:
        """Show the layout, the table with its side panel, or that there is no table."""
        on_layout = self.current_layout_id is not None
        if self.layout_page is not None:
            self.layout_page.setVisible(on_layout)
        self.placeholder.setVisible(self.table_view is None and not on_layout)
        self.splitter.setVisible(self.table_view is not None and not on_layout)
        self.table_tabs.setVisible(self.table_view is not None or on_layout)

    def _show_table(self, table_id: str | None) -> None:
        if self.table_view is not None:
            shown = self.table_view.model().table_id
            self._views[shown] = TableState(
                self.table_view.position(),
                self.graph_panel.current_id,
                self.results_panel.current_id,
                self._plate_state(),
            )
            sizes = self.splitter.sizes()
            if len(sizes) == 2 and sizes[1] > 0:
                self._side_width = sizes[1]  # the side panel keeps its width
            self.table_view.model().detach()
            self.table_view.setParent(None)
            self.table_view.deleteLater()
            self.table_view = None
            if self.plate_pane is not None:
                self.plate_pane.setParent(None)
                self.plate_pane.deleteLater()
                self.plate_pane = None
        self._table_id = table_id
        if table_id is not None:
            model = TableModel(self.document, table_id, decimal_places=self._decimal_places)
            if self.engine is not None:
                model.set_calculation_errors(self.engine.errors.get)
            self.table_view = TableView(model, self)
            model.setParent(self.table_view)
            self.table_view.error.connect(self.message)
            self.table_view.calculate_requested.connect(self.calculate)
            self.table_view.edit_calculation_requested.connect(self.edit_calculation)
            self.table_view.selection_changed.connect(self.state_changed)
            plate = model.table.plate
            if plate is not None:
                from curvis.ui.plate.pane import PlatePane

                self.plate_pane = PlatePane(plate, self.table_view, self)
                self._connect_plate(self.plate_pane)
            self.splitter.insertWidget(0, self.plate_pane or self.table_view)
            self.splitter.setStretchFactor(0, 1)
            self.splitter.setStretchFactor(1, 0)
            total = max(self.width(), 2 * self._side_width)
            self.splitter.setSizes([total - self._side_width, self._side_width])
        state = self._views.get(table_id) if table_id is not None else None
        if state is not None and self.table_view is not None:
            self.table_view.restore_position(state.position)
            self._restore_plate(state.plate)
        self._show_panes()
        self._sync_tabs()
        self.results_panel.set_table(table_id, state.analysis_id if state else None)
        self.graph_panel.set_table(table_id, state.graph_id if state else None)
        self.state_changed.emit()

    def _plate_state(self) -> PlateState | None:
        pane = self.plate_pane
        if pane is None:
            return None
        view = pane.view
        return PlateState(pane.plate_shown, view.by_reading, view.anchor, view.current)

    def _restore_plate(self, state: PlateState | None) -> None:
        if self.plate_pane is not None and state is not None:
            self.plate_pane.view.select(state.anchor, state.current)
            self.plate_pane.show_readings(state.by_reading)
            if not state.shown:
                self.plate_pane.show_plate(False)


def first_focusable(container: QWidget) -> QWidget:
    """The first widget in ``container`` that Tab can reach (``container`` if none)."""
    if container.focusPolicy() & Qt.FocusPolicy.TabFocus and container.isEnabled():
        return container
    widget = container.nextInFocusChain()
    while widget is not None and widget is not container:
        if (
            container.isAncestorOf(widget)
            and widget.isVisibleTo(container)
            and widget.isEnabled()
            and widget.focusPolicy() & Qt.FocusPolicy.TabFocus
            and widget.focusProxy() is None
        ):
            return widget
        widget = widget.nextInFocusChain()
    return container


def is_empty_table(table: Table) -> bool:
    """True for a table without values in any column (it closes without asking)."""
    import numpy as np

    plate = table.plate
    if plate is not None and not plate.is_empty:
        return False
    for column in table.columns:
        if column.role.is_numeric:
            if not bool(np.isnan(column.values).all()):
                return False
        elif any(v not in (None, "") for v in column.values):
            return False
    return True


def _table_to_select(event: UndoEvent) -> str | None:
    """The table a command adds, or that undo brings back: it becomes the selected one."""
    command = event.command
    if command is None:
        return None
    commands = command.commands if isinstance(command, CommandGroup) else [command]
    for c in commands:
        if isinstance(c, AddTable) and event.kind in ("do", "redo"):
            return c.table.id
        if isinstance(c, RemoveTable) and event.kind == "undo":
            return c.table_id
    return None


def export_file_name(document: Document, spec: ChartSpec | LayoutSpec) -> str:
    """The name the Export dialog suggests for the graph ``spec``, without the extension:
    its table's name, then its own ("Tumour volume_Bar graph 2"), without the characters
    a file name cannot hold. For a layout, the name on its tab ("Figure 1")."""
    if not isinstance(spec, ChartSpec):
        return file_name(spec.name, "Figure")
    parts = (document.table(spec.table_id).name, graph_name(document, spec.id))
    return file_name("_".join(p for p in (file_name(n, "") for n in parts) if p), "Graph")
