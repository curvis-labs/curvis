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

import functools
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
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

from curvis.charts.annotations import Align, anchored, new_across, with_text_align
from curvis.charts.richtext import TextSpan
from curvis.charts.spec import Anchor, Annotation, AnnotationKind, ChartSpec, TextAlign
from curvis.core import Document, default_graph_names
from curvis.ui.dialogs import SPACING, secondary_label
from curvis.ui.inline_edit import InlineEditor
from curvis.ui.title_field import InlineTitleEditor
from curvis.ui.toolbar_icons import ICON_SIZE
from curvis.ui.value_editor import AxisValueEditor
from curvis.ui.value_picker import ValueSource

if TYPE_CHECKING:
    from curvis.charts.parts import ChartPart
    from curvis.charts.render_qt.annotation_editor import AnnotationEditor
    from curvis.charts.render_qt.chart_view import ChartView
    from curvis.compute.graph_engine import GraphEngine

PLACE_HINTS = {
    AnnotationKind.TEXT: "Click where the text goes. Esc cancels.",
    AnnotationKind.ARROW: "Drag from the start of the arrow to its tip. Esc cancels.",
    AnnotationKind.LINE: "Drag from one end of the line to the other. Esc cancels.",
    AnnotationKind.RECTANGLE: "Drag from one corner of the rectangle to the other. Esc cancels.",
}
"""What the status bar says while a new annotation waits for its place."""

ALIGN_LABELS = {
    Align.LEFT: "&Left",
    Align.CENTER: "&Center",
    Align.RIGHT: "&Right",
    Align.TOP: "&Top",
    Align.MIDDLE: "&Middle",
    Align.BOTTOM: "&Bottom",
}

TEXT_HINT = "Enter keeps the text. Shift+Enter starts a new line. Esc cancels."
"""What the status bar says while a text annotation is typed."""
VALUE_HINT = "Type the value on the axis. Enter keeps it. Esc cancels."
"""What the status bar says while the values of a line or band are typed."""
FOLLOW_HINT = "Double-click it to change that."
"""What the status bar adds when a line or band that follows a calculated value is selected."""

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
    current_changed = Signal()
    rename_requested = Signal(str)
    """(graph id): *Rename graph* was chosen in the graph list's context menu."""
    label_requested = Signal(str)
    """(series source): the name of a legend entry was double-clicked."""
    match_requested = Signal(str)
    """(graph id): *Match style…* was chosen in the graph list's context menu."""

    annotation_changed = Signal(object, str)
    """(annotation, how: "Move", "Resize", "Change"): an annotation of the graph shown was
    added or changed."""
    annotation_deleted = Signal(object)
    """(ids)"""
    annotation_selection_changed = Signal()
    part_format_requested = Signal(object, object)
    """(ChartPart, sources of the series pointed at): *Format …* in the graph's own menu,
    or a double-click on that part."""
    annotation_format_requested = Signal(str)
    """(annotation id): *Format annotation…*, or a double-click on an arrow, line or
    rectangle."""
    hint = Signal(str)
    """Something to say in the status bar."""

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
        self.annotations: AnnotationEditor | None = None
        """The annotations of the chart (made with it)."""
        self.text_editor: InlineTitleEditor | None = None
        """The field of the text annotation being typed."""
        self.value_editor: AxisValueEditor | None = None
        """The field of the line or band across the plot whose values are typed."""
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

    def chart_menu(
        self, part: ChartPart | None = None, series: tuple[str, ...] = ()
    ) -> QMenu | None:
        """The graph's own menu: what can be done with the selected annotation, or *Format …*
        for the ``part`` of the graph (and its ``series``) pointed at, and
        *Copy graph*, the registered action (None before the window gives the panel its
        actions, with nothing to format)."""
        annotation = self.annotations.selected if self.annotations is not None else None
        if self._copy_action is None and annotation is None and part is None:
            return None
        menu = QMenu(self)
        if annotation is not None:
            self._fill_annotation_menu(menu, annotation)
        elif part is not None:
            menu.addAction(
                f"&Format {part.value}…", lambda: self.part_format_requested.emit(part, series)
            )
            menu.addSeparator()
        if self._copy_action is not None:
            menu.addAction(self._copy_action)
        return menu

    def _fill_annotation_menu(self, menu: QMenu, annotation: Annotation) -> None:
        assert self.annotations is not None
        selection = self.annotations.selection
        if len(selection) > 1:
            self._add_align_menu(menu, "&Align with each other")
            menu.addSeparator()
            ids = tuple(a.id for a in selection)
            menu.addAction(
                f"De&lete {len(ids)} annotations", lambda: self.annotation_deleted.emit(ids)
            )
            menu.addSeparator()
            return
        if annotation.kind is AnnotationKind.TEXT:
            menu.addAction("&Edit text", lambda: self.edit_annotation(annotation.id))
        elif annotation.kind.across is not None:
            what = "&Edit values" if annotation.kind.is_band else "&Edit value"
            menu.addAction(what, lambda: self.edit_annotation(annotation.id))
        menu.addAction(
            "&Format annotation…", lambda: self.annotation_format_requested.emit(annotation.id)
        )
        menu.addSeparator()
        if annotation.kind.across is None:
            self._add_place_menu(menu, annotation)
        menu.addAction(
            f"De&lete {annotation.kind.noun}",
            lambda: self.annotation_deleted.emit((annotation.id,)),
        )
        menu.addSeparator()

    def _add_place_menu(self, menu: QMenu, annotation: Annotation) -> None:
        """What an annotation is anchored to and lined up with (a line or band across the
        plot has no choice)."""
        for anchor, text in (
            (Anchor.DATA, "Anchor to the &data"),
            (Anchor.PAGE, "Anchor to the &page"),
        ):
            item = menu.addAction(
                text, functools.partial(self.anchor_annotation, annotation.id, anchor)
            )
            item.setCheckable(True)
            item.setChecked(annotation.anchor is anchor)
        menu.addSeparator()
        if annotation.kind is AnnotationKind.TEXT:
            lines = menu.addMenu("Align &text")
            for side in TextAlign:
                item = lines.addAction(
                    f"&{side.label}", functools.partial(self.align_text, annotation.id, side)
                )
                item.setCheckable(True)
                item.setChecked(annotation.align is side)
        on_page = annotation.anchor is Anchor.PAGE
        self._add_align_menu(menu, f"Align &in the {'page' if on_page else 'plot'}")
        menu.addSeparator()

    def _add_align_menu(self, menu: QMenu, title: str) -> None:
        align = menu.addMenu(title)
        for how, text in ALIGN_LABELS.items():
            if how is Align.TOP:
                align.addSeparator()
            align.addAction(text, functools.partial(self.align_annotations, how))

    # --- annotations -------------------------------------------------------------------

    def align_annotations(self, how: Align) -> None:
        """Line up the selected annotations with each other, or a single one in the plot or
        the page (what it is anchored to)."""
        if self.annotations is not None:
            self.annotations.align(how)

    def align_text(self, annotation_id: str, align: TextAlign) -> None:
        """Align the lines of a text annotation to another side, where it is now."""
        spec = self.chart.spec if self.chart is not None else None
        frame = self.chart.page_frame() if self.chart is not None else None
        annotation = spec.annotation(annotation_id) if spec is not None else None
        if self.chart is None or annotation is None or frame is None or annotation.align is align:
            return
        width = self.chart.annotation_width(annotation)
        changed = with_text_align(annotation, frame, align, width)
        self.annotation_changed.emit((changed,), "Align")

    def start_annotation(self, kind: AnnotationKind) -> None:
        """Let the user place a new annotation of ``kind`` on the graph shown, or type the
        values of a line or band across it."""
        if self.current_id is None or self.annotations is None:
            return
        if kind.across is not None:
            spec, frame = self.annotations.spec, self.annotations.frame
            if spec is not None and frame is not None:
                self.annotations.cancel()
                self.annotations.select("")
                self._type_values(new_across(spec, kind, frame))
            return
        self.annotations.start(kind)
        self.hint.emit(PLACE_HINTS[kind])

    def anchor_annotation(self, annotation_id: str, anchor: Anchor) -> None:
        """Anchor an annotation to the data or the page, where it is now."""
        spec = self.chart.spec if self.chart is not None else None
        frame = self.chart.page_frame() if self.chart is not None else None
        annotation = spec.annotation(annotation_id) if spec is not None else None
        if annotation is None or frame is None or annotation.anchor is anchor:
            return
        self.annotation_changed.emit((anchored(annotation, frame, anchor),), "Change")

    def edit_annotation(self, annotation_id: str) -> None:
        """Edit the text of a text annotation, or the values of a line or band across the
        plot, in place; the others open the Format dialog."""
        editor = self.annotations
        annotation = editor.spec.annotation(annotation_id) if editor and editor.spec else None
        if annotation is None:
            return
        if annotation.kind is AnnotationKind.TEXT:
            self._type_text(annotation)
        elif annotation.kind.across is not None:
            self._type_values(annotation)
        else:
            self.annotation_format_requested.emit(annotation_id)

    def value_source(self) -> ValueSource | None:
        """The calculated values an annotation can use."""
        engine = self.engine
        if engine is None or engine.analysis_engine is None:
            return None
        results = engine.analysis_engine.results
        return ValueSource(self.document, self.table_id, results, engine.p_display, self)

    def _on_annotation_selected(self) -> None:
        """Say what a line or band follows, because it cannot be dragged away from it."""
        chosen = self.annotations.selected if self.annotations is not None else None
        source = self.value_source() if chosen is not None and chosen.linked else None
        if chosen is not None and source is not None:
            self.hint.emit(f"{source.follows(chosen)} {FOLLOW_HINT}")
        self.annotation_selection_changed.emit()

    def _type_text(self, annotation: Annotation) -> None:
        """Type the text of ``annotation`` where it is. Left blank, a new one is not added,
        and one that was there is deleted."""
        chart, editor = self.chart, self.annotations
        if chart is None or editor is None or editor.frame is None:
            return
        old = (annotation.text, annotation.spans)

        def commit(text: str, spans: tuple[TextSpan, ...], _step: int) -> None:
            values = field.edit.values()
            if (text, spans, values) == (*old, annotation.inserted):
                return
            if text.strip():
                changed = replace(annotation, text=text, spans=spans, inserted=values)
                self.annotation_changed.emit((changed,), "Edit")
                editor.select(annotation.id)
            elif old[0]:
                self.annotation_deleted.emit((annotation.id,))

        box = editor.text_box(annotation)
        at = QRectF(
            chart.from_page((box.left, box.top)), chart.from_page((box.right, box.bottom))
        ).toRect()
        field = InlineTitleEditor(
            chart,
            at,
            "Annotation text",
            commit,
            restore_focus=chart.plot_widget,
            multiline=True,
            values=self.value_source(),
        )
        self.text_editor = field
        field.closed.connect(lambda: self.hint.emit(""))
        field.open(*old, "Type a text", annotation.inserted)
        self.hint.emit(TEXT_HINT)

    def _type_values(self, annotation: Annotation) -> None:
        """Type the values of a line or band across the plot, over its middle. The graph
        shows it as it is typed; a new one is added only when the values are kept."""
        chart, editor = self.chart, self.annotations
        if chart is None or editor is None or editor.spec is None or editor.frame is None:
            return
        spec, frame = editor.spec, editor.frame
        old = spec.annotation(annotation.id)

        def commit(changed: Annotation) -> None:
            if changed != old:
                self.annotation_changed.emit((changed,), "Edit")
            editor.select(changed.id)

        def closed(kept: bool) -> None:
            if not kept:
                editor.cancel()
            self.hint.emit("")

        points = frame.points(annotation)
        x = sum(min(max(p[0], frame.plot.left), frame.plot.right) for p in points) / 2
        y = sum(min(max(p[1], frame.plot.top), frame.plot.bottom) for p in points) / 2
        field = AxisValueEditor(
            chart, spec, annotation, frame, commit, chart.plot_widget, self.value_source()
        )
        self.value_editor = field
        field.changed.connect(editor.preview)
        field.closed.connect(closed)
        field.open(chart.from_page((x, y)).toPoint())
        self.hint.emit(VALUE_HINT)

    def _show_chart_menu(self, pos: QPoint) -> None:
        if self.annotations is not None:
            self.annotations.cancel()
            self.annotations.select_at(QPointF(pos))
        if self.chart is None:
            return
        shown = self.current_id is not None and self.chart.spec is not None
        at = QPointF(pos)
        menu = (
            self.chart_menu(self.chart.part_at(at), self.chart.series_at(at))
            if shown
            else self.chart_menu()
        )
        if menu is not None:
            self._exec_menu(menu, self.chart.mapToGlobal(pos))
            menu.deleteLater()

    def _format_part_at(self, at: QPointF) -> None:
        """A double-click formats what the menu there offers to format."""
        if self.chart is not None and self.current_id is not None and self.chart.spec is not None:
            self.part_format_requested.emit(self.chart.part_at(at), self.chart.series_at(at))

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
            from curvis.charts.render_qt.annotation_editor import AnnotationEditor
            from curvis.charts.render_qt.chart_view import ChartView

            self.chart = ChartView(self.stack)
            self.chart.series_toggled.connect(self._on_series_toggled)
            self.chart.double_clicked.connect(self._format_part_at)
            self.chart.labels_editable = True
            self.chart.label_activated.connect(self.label_requested)
            # The plot leaves right-clicks to the chart around it.
            self.chart.plot_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            self.chart.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.chart.customContextMenuRequested.connect(self._show_chart_menu)
            self.stack.addWidget(self.chart)
            editor = self.annotations = AnnotationEditor(self.chart)
            editor.added.connect(lambda a: self.annotation_changed.emit((a,), "Add"))
            editor.changed.connect(self.annotation_changed)
            editor.deleted.connect(self.annotation_deleted)
            editor.text_placed.connect(self._type_text)
            editor.edit_requested.connect(self.edit_annotation)
            editor.tool_changed.connect(self._on_tool_changed)
            editor.selection_changed.connect(self._on_annotation_selected)
        return self.chart

    def _on_tool_changed(self) -> None:
        if self.annotations is not None and self.annotations.tool is None:
            self.hint.emit("")  # placed or cancelled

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
