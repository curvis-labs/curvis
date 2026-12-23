"""The Graph panel, next to the table (SPEC.md: the user toggles between the Results and
the Graph panel).

The combo box switches between the graphs of the shown table. The graph redraws when
the graph engine has new plot data for it (after a data edit or a fit); while it is
being recomputed the old drawing stays with a "Recalculating…" badge. Notes such as
"1 series is no longer in the table." show under the graph.

The chart itself (:class:`~curvis.charts.render_qt.chart_view.ChartView`, which needs
pyqtgraph) is made when the first graph is shown, so opening a project stays quick.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QStackedWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.richtext import TextSpan
from curvis.charts.spec import ChartSpec
from curvis.core import Document, default_graph_names
from curvis.ui.dialogs import SPACING, secondary_label
from curvis.ui.inline_edit import InlineEditor
from curvis.ui.title_field import InlineTitleEditor
from curvis.ui.toolbar_icons import ICON_SIZE

if TYPE_CHECKING:
    from curvis.charts.render_qt.chart_view import ChartView
    from curvis.compute.graph_engine import GraphEngine

EMPTY_TEXT = "No graphs yet.\nClick Plot to draw this table."
RECALCULATING = "Recalculating…"


def combo_text(graph: ChartSpec, default_name: str) -> str:
    """How the combo box lists a graph: its own name, or its default name with its title
    ("Bar graph 2 · Tumour volume")."""
    if graph.name:
        return graph.name
    return f"{default_name} · {graph.title}" if graph.title else default_name


class GraphPanel(QWidget):
    """The graphs of one table, one at a time."""

    toggle_requested = Signal(str, str, bool)
    """(graph id, series source, visible): a legend entry was clicked."""
    format_requested = Signal()
    """The graph was double-clicked."""
    current_changed = Signal()
    rename_requested = Signal(str)
    """(graph id): *Rename graph* was chosen in the graph list's context menu."""
    label_requested = Signal(str)
    """(series source): the name of a legend entry was double-clicked."""
    match_requested = Signal(str)
    """(graph id): *Match style…* was chosen in the graph list's context menu."""

    def __init__(
        self,
        document: Document,
        engine: GraphEngine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("graphPanel")
        self.document = document
        self.engine = engine
        self.table_id: str | None = None
        self.chart: ChartView | None = None
        self._copy_action: QAction | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING, SPACING, SPACING, SPACING)
        layout.setSpacing(SPACING)
        header = QHBoxLayout()
        title = QLabel("Graph", self)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        self.combo = QComboBox(self)
        self.combo.setAccessibleName("Graph shown")
        self.combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo.setMinimumContentsLength(12)
        self.combo.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.combo.customContextMenuRequested.connect(lambda _pos: self._show_menu())
        self.editor: InlineEditor | None = None
        self.label_editor: InlineTitleEditor | None = None
        self._label_source = ""
        self.badge = secondary_label(RECALCULATING, self)
        self.badge.setWordWrap(False)
        self.badge.hide()
        self.toolbar = QToolBar("Graph toolbar", self)
        self.toolbar.setObjectName("graphToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setFloatable(False)
        self.toolbar.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.toolbar.setContentsMargins(0, 0, 0, 0)
        self.toolbar.hide()  # until the window gives it its actions
        header.addWidget(title)
        header.addWidget(self.combo, 1)
        header.addWidget(self.badge)
        header.addWidget(self.toolbar)
        layout.addLayout(header)

        self.stack = QStackedWidget(self)
        self.empty = secondary_label(EMPTY_TEXT, self.stack)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.empty)
        layout.addWidget(self.stack, 1)
        self.notes = secondary_label("", self)
        self.notes.hide()
        layout.addWidget(self.notes)

        self.combo.currentIndexChanged.connect(lambda _i: self._on_current_changed())
        if engine is not None:
            engine.graphs_changed.connect(self.refresh_list)
            engine.state_changed.connect(self._on_state_changed)
        self.refresh_list()

    # --- public ------------------------------------------------------------------------

    def set_toolbar_actions(self, actions: Sequence[QAction]) -> None:
        """Show ``actions`` (registered actions with icons) as the panel's toolbar
        (docs/DESIGN.md §7, docs/mockups/graph-panel.html)."""
        self.toolbar.clear()
        self._copy_action = next((a for a in actions if a.objectName() == "graph.copy"), None)
        for action in actions:
            self.toolbar.addAction(action)
            if action.menu() is not None:
                button = self.toolbar.widgetForAction(action)
                if isinstance(button, QToolButton):
                    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.toolbar.setVisible(bool(actions))

    @property
    def current_id(self) -> str | None:
        data = self.combo.currentData()
        return str(data) if data else None

    def set_table(self, table_id: str | None, current: str | None = None) -> None:
        """Show the graphs of ``table_id``, starting on ``current`` (the graph last shown for
        that table); without it, or when it is gone, on the first one."""
        self.table_id = table_id
        self._fill(current, switched=True)

    def name_of(self, graph_id: str) -> str:
        """The graph's name as the combo box lists it ("XY graph 2 · Title", or the name
        it was given)."""
        index = self.combo.findData(graph_id)
        return self.combo.itemText(index) if index >= 0 else "graph"

    def edit_name(
        self, graph_id: str, commit: Callable[[str], bool], restore_focus: QWidget | None
    ) -> InlineEditor | None:
        """Edit the name of ``graph_id`` in place, over the graph list; ``commit`` gets
        the text and returns False to keep the field open."""
        self.set_current(graph_id)
        if self.current_id != graph_id:
            return None
        graph = self.document.graph(graph_id)
        text = graph.name or default_graph_names(self.document.graphs_of(graph.table_id))[graph_id]
        self.editor = InlineEditor(
            self.combo.parentWidget() or self,
            self.combo.geometry(),
            text,
            lambda value, _step: commit(value),
            restore_focus=restore_focus,
        )
        self.editor.setAccessibleName("Graph name")
        return self.editor

    def edit_label(
        self,
        source: str,
        label: tuple[str, tuple[TextSpan, ...]],
        name: str,
        commit: Callable[[str, tuple[TextSpan, ...], int], None],
    ) -> InlineTitleEditor | None:
        """Edit the label of the legend entry of the series ``source`` in place: it shows
        ``label`` now, and is called ``name`` in the table (None: the legend shown does not
        list it)."""
        rect = self.chart.label_rect(source) if self.chart is not None else None
        if self.chart is None or rect is None:
            return None
        self.label_editor = InlineTitleEditor(
            self.chart, rect.toRect(), "Legend label", commit, restore_focus=self.combo
        )
        self._label_source = source
        self.label_editor.open(*label, name)
        return self.label_editor

    def _follow_label(self) -> None:
        """Keep an open label field over its label when the graph is drawn again (the
        label before it was changed, or the data)."""
        editor = self.label_editor
        if editor is None or editor.is_closed or self.chart is None:
            return
        rect = self.chart.label_rect(self._label_source)
        if rect is not None:
            editor.place(rect.toRect())

    def context_menu(self) -> QMenu | None:
        """The graph list's menu: *Rename graph* and *Match style…* (None while no graph
        is shown)."""
        graph_id = self.current_id
        if graph_id is None:
            return None
        menu = QMenu(self)
        menu.addAction("&Rename graph", lambda: self.rename_requested.emit(graph_id))
        menu.addAction("Match st&yle…", lambda: self.match_requested.emit(graph_id))
        return menu

    def _show_menu(self) -> None:
        menu = self.context_menu()
        if menu is not None:
            menu.exec(self.combo.mapToGlobal(self.combo.rect().bottomLeft()))
            menu.deleteLater()

    def chart_menu(self) -> QMenu | None:
        """The graph's own menu: *Copy graph*, the registered action (None before the
        window gives the panel its actions)."""
        if self._copy_action is None:
            return None
        menu = QMenu(self)
        menu.addAction(self._copy_action)
        return menu

    def _show_chart_menu(self, pos: QPoint) -> None:
        menu = self.chart_menu()
        if menu is not None and self.chart is not None:
            self._exec_menu(menu, self.chart.mapToGlobal(pos))
            menu.deleteLater()

    def _exec_menu(self, menu: QMenu, pos: QPoint) -> None:
        """Show ``menu`` until the user picks or leaves it (tests replace this)."""
        menu.exec(pos)

    def set_current(self, graph_id: str) -> None:
        index = self.combo.findData(graph_id)
        if index >= 0:
            self.combo.setCurrentIndex(index)

    def refresh_list(self) -> None:
        """Fill the combo box with the graphs of the shown table, keeping the current one
        (or showing a newly added one)."""
        self._fill(self.current_id, switched=False)

    def _fill(self, current: str | None, *, switched: bool) -> None:
        # after a switch of table none of the old table's items count as newly added
        items = range(0 if switched else self.combo.count())
        previous = {self.combo.itemData(i) for i in items}
        graphs = self.document.graphs_of(self.table_id) if self.table_id else []
        self.combo.blockSignals(True)
        self.combo.clear()
        defaults = default_graph_names(graphs)
        for graph in graphs:
            self.combo.addItem(combo_text(graph, defaults[graph.id]), graph.id)
        added = [g.id for g in graphs if g.id not in previous]
        target = added[-1] if added and previous else current
        index = self.combo.findData(target) if target else -1
        self.combo.setCurrentIndex(index if index >= 0 else (0 if graphs else -1))
        self.combo.blockSignals(False)
        self._on_current_changed()

    # --- showing -----------------------------------------------------------------------

    def _on_current_changed(self) -> None:
        self._show()
        self.current_changed.emit()

    def _on_state_changed(self, graph_id: str) -> None:
        if graph_id == self.current_id:
            self._show()

    def _ensure_chart(self) -> ChartView:
        if self.chart is None:
            from curvis.charts.render_qt.chart_view import ChartView

            self.chart = ChartView(self.stack)
            self.chart.series_toggled.connect(self._on_series_toggled)
            self.chart.double_clicked.connect(self.format_requested)
            self.chart.labels_editable = True
            self.chart.label_activated.connect(self.label_requested)
            # The plot leaves right-clicks to the chart around it.
            self.chart.plot_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            self.chart.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.chart.customContextMenuRequested.connect(self._show_chart_menu)
            self.stack.addWidget(self.chart)
        return self.chart

    def _show(self) -> None:
        graph_id = self.current_id
        self.combo.setEnabled(graph_id is not None)
        if graph_id is None:
            self.badge.hide()
            self.notes.hide()
            self.stack.setCurrentWidget(self.empty)
            return
        try:
            spec = self.document.graph(graph_id)
        except KeyError:
            return
        engine = self.engine
        self.badge.setVisible(engine is not None and engine.is_stale(graph_id))
        chart = self._ensure_chart()
        self.stack.setCurrentWidget(chart)
        data = engine.data.get(graph_id) if engine is not None else None
        error = engine.errors.get(graph_id) if engine is not None else None
        stale = engine is not None and engine.is_stale(graph_id)
        if data is None or not stale or chart.spec is None or chart.spec.id != graph_id:
            chart.render_chart(spec, data)
            self._follow_label()
        notes = [error] if error else list(data.notes if data is not None else ())
        if chart.message:
            notes.append(chart.message)
        self.notes.setText(" ".join(notes))
        self.notes.setVisible(bool(notes))

    def _on_series_toggled(self, source: str, visible: bool) -> None:
        if self.current_id is not None:
            self.toggle_requested.emit(self.current_id, source, visible)
