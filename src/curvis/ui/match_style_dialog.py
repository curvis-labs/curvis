"""The Match style dialog (docs/DESIGN.md section 13, docs/mockups/match-style.html).

Makes the ticked graphs look like another graph or a saved style. The left column picks
the source (*Look like*) and the targets (*Apply to*); the right one what to match, the
axis range and a live preview of one ticked graph before and after. *Match* is one undo
step, run by the caller with :attr:`MatchStyleDialog.plan`.

The plan is made from the plot data the graphs already have (the graph engine's), so the
dialog computes nothing heavy; the *After* preview's data is computed through the
scheduler when matching changes it (a new error-bar type or scale).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from PySide6.QtCore import QPoint, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.anchored import LookedUp
from curvis.analysis.result import DEFAULT_P_DISPLAY, PDisplay, Result
from curvis.charts.builder import graph_series_names
from curvis.charts.data import ChartData, anchored_values, compute, data_key, gather
from curvis.charts.matching import MatchPlan, cached_data, feedback, plan_match
from curvis.charts.spec import ChartFamily, ChartSpec
from curvis.charts.style import (
    GraphStyle,
    MatchReason,
    RangeMode,
    SavedStyle,
    SeriesMatch,
    StyleLocation,
    StylePart,
    extract_style,
    find_style,
    slot_style,
)
from curvis.compute import Scheduler
from curvis.core import CommandError, Document, graph_names
from curvis.ui.dialogs import (
    SPACING,
    DialogSkeleton,
    buddy_label,
    columns,
    secondary_label,
    size_workbench,
)

KIND_ROLE = Qt.ItemDataRole.UserRole
ID_ROLE = Qt.ItemDataRole.UserRole + 1
STYLE, GRAPH, SECTION = "style", "graph", "section"

NOTHING_TICKED = "Tick a graph to change."
PICK_A_STYLE = "Pick a saved style to edit"
PICK_A_STYLE_TO_DELETE = "Pick a saved style to delete"
PICK_A_GRAPH = "Pick a graph to save its style"
NOT_FOR_A_STYLE = "A saved style holds no axis range"
PREVIEW_NODE = "match-preview"

PART_TEXTS = {
    StylePart.SIZE_AND_LEGEND: "&Size and legend",
    StylePart.COLORS: "&Colors",
    StylePart.AXES: "&Axes and ticks",
    StylePart.SERIES: "Se&ries styles",
    StylePart.FONT: "&Font and text sizes",
    StylePart.COMPARISONS: "Compar&ison labels",
    StylePart.ANNOTATIONS: "A&nnotation styles",
}
"""In the dialog's order: two columns, filled row by row."""
RANGE_TEXTS = {
    RangeMode.KEEP: "&Keep each graph's own",
    RangeMode.SOURCE: "Same as the s&ource",
    RangeMode.FIT_ALL: "One range that fits all the &graphs",
}


def graph_type(spec: ChartSpec) -> str:
    """The short type shown at the right of a graph (XY, Bar, Box …)."""
    if spec.family is ChartFamily.XY:
        return "XY"
    if spec.family is ChartFamily.BAR:
        return spec.variant.label
    return spec.family.label


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _swatch(color: str, size: int = 12) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


class MatchStyleDialog(QDialog):
    """Pick a graph or a saved style to look like, and the graphs to change.

    ``shown`` is the graph shown in the Graph panel (ticked at first); ``last_source``
    the source used last (picked at first, else the first other graph). ``latest`` is the
    graph engine's plot data by graph id. ``settings_styles`` reads the styles kept in
    all projects and ``set_settings_styles`` stores them. ``edit``, ``import_style`` and
    ``export`` run the saved-style actions (the document tab owns those dialogs).
    """

    def __init__(
        self,
        document: Document,
        shown: str | None,
        *,
        latest: Mapping[str, ChartData] | None = None,
        results: Mapping[str, Result] | None = None,
        p_display: PDisplay = DEFAULT_P_DISPLAY,
        scheduler: Scheduler | None = None,
        settings_styles: Callable[[], list[SavedStyle]] = list,
        set_settings_styles: Callable[[list[SavedStyle]], None] | None = None,
        last_source: str | None = None,
        save_style: Callable[[GraphStyle, str, str], SavedStyle | None] | None = None,
        edit: Callable[[SavedStyle, StyleLocation], SavedStyle | None] | None = None,
        import_style: Callable[[], tuple[SavedStyle, StyleLocation] | None] | None = None,
        export: Callable[[SavedStyle], object] | None = None,
        delete: Callable[[SavedStyle, StyleLocation], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Match style")
        self.document = document
        self._latest: Mapping[str, ChartData] = latest or {}
        self._results: Mapping[str, Result] = results or {}
        self._p_display = p_display
        self._scheduler = scheduler
        self._settings_styles = settings_styles
        self._set_settings_styles = set_settings_styles
        self._save_style = save_style
        self._edit = edit
        self._import = import_style
        self._export = export
        self._delete = delete
        self.plan: MatchPlan | None = None
        self._after_data: tuple[object, ChartData] | None = None
        self._pending: object = None
        self._names = self._graph_labels()
        self._build()
        size_workbench(self)
        self._fill_sources(self._first_source(shown, last_source))
        self._fill_targets({shown} if shown else set())
        if scheduler is not None:
            scheduler.finished.connect(self._on_job_finished)
        self._update()

    # --- names ---------------------------------------------------------------------------

    def _graph_labels(self) -> dict[str, str]:
        """Each graph's name, with its title when it has one ("Bar graph 2 · Viability")."""
        labels: dict[str, str] = {}
        for table in self.document.all_tables:
            names = graph_names(self.document, table.id)
            for graph in self.document.graphs_of(table.id):
                name = names[graph.id]
                labels[graph.id] = f"{name} · {graph.title}" if graph.title else name
        return labels

    def graph_name(self, graph_id: str) -> str:
        graph = self.document.graph(graph_id)
        return graph_names(self.document, graph.table_id)[graph_id]

    # --- building ------------------------------------------------------------------------

    def _build(self) -> None:
        self.skeleton = DialogSkeleton(self, "Match")
        body = self.skeleton.body
        lead = secondary_label(
            "Make the ticked graphs look like the graph or saved style you pick. "
            "Data, titles and analyses stay as they are."
        )
        lead.setWordWrap(True)
        body.addWidget(lead)
        left, right = columns(body)
        left.addWidget(self._build_sources(), 2)
        left.addWidget(self._build_targets(), 3)
        right.addWidget(self._build_parts())
        right.addWidget(self._build_preview(), 1)

    def _build_sources(self) -> QGroupBox:
        box = QGroupBox("&Look like")
        layout = QVBoxLayout(box)
        self.sources = QTreeWidget()
        self.sources.setAccessibleName("Look like")
        self.sources.setColumnCount(2)
        self.sources.setHeaderHidden(True)
        self.sources.setRootIsDecorated(False)
        self.sources.setIndentation(SPACING)
        self.sources.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.sources.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.sources.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.sources, 1)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Save as st&yle…")
        self.edit_button = QPushButton("&Edit…")
        self.import_button = QPushButton("I&mport…")
        self.delete_button = QPushButton("&Delete")
        for button in (self.save_button, self.edit_button, self.import_button, self.delete_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.sources.currentItemChanged.connect(lambda *_: self._on_source_changed())
        self.sources.itemDoubleClicked.connect(lambda item, _c: self._on_double_click(item))
        self.sources.customContextMenuRequested.connect(self._show_source_menu)
        self.save_button.clicked.connect(self.save_as_style)
        self.edit_button.clicked.connect(self.edit_style)
        self.import_button.clicked.connect(self.import_style)
        self.delete_button.clicked.connect(self.delete_style)
        self.import_button.setEnabled(self._import is not None)
        rename = QShortcut(QKeySequence(Qt.Key.Key_F2), self.sources)
        rename.setContext(Qt.ShortcutContext.WidgetShortcut)
        rename.activated.connect(self.rename_style)
        return box

    def _build_targets(self) -> QGroupBox:
        box = QGroupBox("Apply &to")
        layout = QVBoxLayout(box)
        self.all_graphs = QCheckBox("All gra&phs")
        self.all_graphs.setTristate(True)
        layout.addWidget(self.all_graphs)
        self.targets = QTreeWidget()
        self.targets.setAccessibleName("Apply to")
        self.targets.setColumnCount(2)
        self.targets.setHeaderHidden(True)
        self.targets.setIndentation(SPACING)
        header = self.targets.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.targets, 1)
        self.all_graphs.clicked.connect(self._on_all_clicked)
        self.targets.itemChanged.connect(lambda _item, _c: self._on_targets_changed())
        return box

    def _build_parts(self) -> QGroupBox:
        box = QGroupBox("What to match")
        layout = QVBoxLayout(box)
        grid = QGridLayout()
        grid.setHorizontalSpacing(2 * SPACING)
        self.part_boxes: dict[StylePart, QCheckBox] = {}
        for i, (part, text) in enumerate(PART_TEXTS.items()):
            check = QCheckBox(text)
            check.setChecked(True)
            check.toggled.connect(lambda _on: self._update())
            self.part_boxes[part] = check
            grid.addWidget(check, i // 2, i % 2)
        layout.addLayout(grid)
        self.range_group = QButtonGroup(self)
        self.range_buttons: dict[RangeMode, QRadioButton] = {}
        # The label beside the choices, not above them: the dialog must fit 540 px.
        ranges = QGridLayout()
        ranges.setHorizontalSpacing(2 * SPACING)
        ranges.addWidget(QLabel("Axis range"), 0, 0)
        for row, (mode, text) in enumerate(RANGE_TEXTS.items()):
            button = QRadioButton(text)
            self.range_group.addButton(button)
            self.range_buttons[mode] = button
            ranges.addWidget(button, row, 1)
        ranges.setColumnStretch(1, 1)
        self.range_buttons[RangeMode.KEEP].setChecked(True)
        self.range_buttons[RangeMode.FIT_ALL].setToolTip(
            "Every ticked graph and the source get the same range, which shows all their data"
        )
        layout.addLayout(ranges)
        self.range_group.buttonToggled.connect(self._on_range_toggled)
        # Always its full height: at the minimum size the preview gives up the room, so
        # the check boxes are never squeezed (macOS styles allow them 1 px less).
        box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        return box

    def _on_range_toggled(self, _button: QRadioButton, on: bool) -> None:
        if on:
            self._update()

    def _build_preview(self) -> QGroupBox:
        from curvis.charts.render_qt.chart_view import ChartView

        box = QGroupBox("Preview")
        layout = QVBoxLayout(box)
        self.preview_combo = QComboBox()
        self.preview_combo.setAccessibleName("Graph previewed")
        row = QHBoxLayout()
        row.addWidget(buddy_label("Pre&view", self.preview_combo))
        row.addWidget(self.preview_combo, 1)
        layout.addLayout(row)
        charts = QHBoxLayout()
        self.now_view = ChartView()
        self.now_view.setAccessibleName("The graph now")
        self.after_view = ChartView()
        self.after_view.setAccessibleName("The graph after Match")
        for title, view in (("Now", self.now_view), ("After", self.after_view)):
            column = QVBoxLayout()
            label = secondary_label(title)
            # One word: wrapping would make the preview ask for its full height.
            label.setWordWrap(False)
            column.addWidget(label)
            view.setMinimumHeight(2 * view.fontMetrics().lineSpacing())
            column.addWidget(view, 1)
            charts.addLayout(column, 1)
        layout.addLayout(charts, 1)
        self.series_view = QTreeWidget()
        self.series_view.setAccessibleName("How the series are matched")
        self.series_view.setColumnCount(3)
        self.series_view.setHeaderLabels(["Series", "Looks like", "Why"])
        self.series_view.setRootIsDecorated(False)
        self.series_view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.series_view.setMaximumHeight(80)
        self.series_view.setMinimumHeight(36)
        layout.addWidget(self.series_view)
        self.preview_combo.activated.connect(lambda _i: self._update_preview())
        return box

    # --- sources -------------------------------------------------------------------------

    def _project_styles(self) -> list[SavedStyle]:
        return list(self.document.styles)

    def _first_source(self, shown: str | None, last: str | None) -> tuple[str, str] | None:
        project = {s.id for s in self.document.styles}
        settings = {s.id for s in self._settings_styles()}
        if last is not None and (last in project or last in settings):
            return STYLE, last
        graphs = [g.id for g in self.document.graphs]
        if last is not None and last in graphs and last != shown:
            return GRAPH, last
        other = next((g for g in graphs if g != shown), None)
        if other is not None:
            return GRAPH, other
        if self.document.styles or settings:
            first = (self.document.styles or self._settings_styles())[0]
            return STYLE, first.id
        return None

    def _fill_sources(self, pick: tuple[str, str] | None) -> None:
        tree = self.sources
        with QSignalBlocker(tree):
            tree.clear()
            styles = [(s, StyleLocation.SETTINGS) for s in self._settings_styles()]
            styles += [(s, StyleLocation.PROJECT) for s in self._project_styles()]
            if styles:
                section = self._section(tree, "Saved styles")
                for saved, where in styles:
                    item = QTreeWidgetItem(section, [saved.name, where.label])
                    item.setData(0, KIND_ROLE, STYLE)
                    item.setData(0, ID_ROLE, saved.id)
                    item.setData(1, KIND_ROLE, where.value)
                    item.setForeground(1, self.palette().placeholderText())
                    item.setToolTip(0, f"Saved style, kept in {where.label.lower()}")
            if self.document.graphs:
                section = self._section(tree, "Graphs")
                for table in self.document.all_tables:
                    for graph in self.document.graphs_of(table.id):
                        item = QTreeWidgetItem(
                            section, [self._names[graph.id], self.document.table_label(table.id)]
                        )
                        item.setData(0, KIND_ROLE, GRAPH)
                        item.setData(0, ID_ROLE, graph.id)
                        item.setForeground(1, self.palette().placeholderText())
            tree.expandAll()
            found = self._source_item(pick) if pick is not None else None
            if found is None:
                found = next(iter(self._items(tree, (STYLE, GRAPH))), None)
            if found is not None:
                tree.setCurrentItem(found)
        self._on_source_changed(update=False)

    @staticmethod
    def _section(tree: QTreeWidget, text: str) -> QTreeWidgetItem:
        section = QTreeWidgetItem(tree, [text])
        section.setData(0, KIND_ROLE, SECTION)
        section.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = section.font(0)
        font.setBold(True)
        section.setFont(0, font)
        section.setFirstColumnSpanned(True)
        return section

    @staticmethod
    def _items(tree: QTreeWidget, kinds: Sequence[str]) -> list[QTreeWidgetItem]:
        found = []
        it = QTreeWidgetItemIterator(tree)
        while it.value() is not None:
            item = it.value()
            if item.data(0, KIND_ROLE) in kinds:
                found.append(item)
            it += 1
        return found

    def _source_item(self, pick: tuple[str, str]) -> QTreeWidgetItem | None:
        kind, ident = pick
        return next(
            (i for i in self._items(self.sources, (kind,)) if i.data(0, ID_ROLE) == ident), None
        )

    def source(self) -> tuple[str, str] | None:
        """(STYLE or GRAPH, id) of the source picked, or None."""
        item = self.sources.currentItem()
        if item is None or item.data(0, KIND_ROLE) not in (STYLE, GRAPH):
            return None
        return str(item.data(0, KIND_ROLE)), str(item.data(0, ID_ROLE))

    def pick_source(self, kind: str, ident: str) -> None:
        item = self._source_item((kind, ident))
        if item is not None:
            self.sources.setCurrentItem(item)

    def saved_source(self) -> tuple[SavedStyle, StyleLocation] | None:
        """The saved style picked as the source, and where it is kept."""
        item = self.sources.currentItem()
        if item is None or item.data(0, KIND_ROLE) != STYLE:
            return None
        where = StyleLocation(str(item.data(1, KIND_ROLE)))
        styles = (
            self._project_styles() if where is StyleLocation.PROJECT else self._settings_styles()
        )
        found = next((s for s in styles if s.id == item.data(0, ID_ROLE)), None)
        return (found, where) if found is not None else None

    def source_graph(self) -> ChartSpec | None:
        picked = self.source()
        if picked is None or picked[0] != GRAPH:
            return None
        return self.document.graph(picked[1])

    def source_style(self) -> GraphStyle | None:
        graph = self.source_graph()
        if graph is not None:
            table = self.document.table(graph.table_id)
            return extract_style(graph, graph_series_names(table, graph))
        saved = self.saved_source()
        return saved[0].style if saved is not None else None

    def source_label(self) -> str:
        """The source in the change log: a graph's name, or a style's in quotes."""
        graph = self.source_graph()
        if graph is not None:
            return self.graph_name(graph.id)
        saved = self.saved_source()
        return f"style '{saved[0].name}'" if saved is not None else "?"

    def _on_source_changed(self, *, update: bool = True) -> None:
        graph = self.source_graph() is not None
        style = self.saved_source() is not None
        for button, tip in (
            (self.edit_button, PICK_A_STYLE),
            (self.delete_button, PICK_A_STYLE_TO_DELETE),
        ):
            button.setEnabled(style and (button is not self.edit_button or self._edit is not None))
            button.setToolTip("" if style else tip)
        self.save_button.setEnabled(graph and self._save_style is not None)
        self.save_button.setToolTip("" if graph else PICK_A_GRAPH)
        same = self.range_buttons[RangeMode.SOURCE]
        same.setEnabled(not style)
        same.setToolTip(NOT_FOR_A_STYLE if style else "The source's range, Auto or typed")
        if style and same.isChecked():
            self.range_buttons[RangeMode.KEEP].setChecked(True)
        if hasattr(self, "_target_items"):
            self._mark_source_target()
        if update:
            self._update()

    # --- targets -------------------------------------------------------------------------

    def _fill_targets(self, ticked: set[str]) -> None:
        tree = self.targets
        self._target_items: dict[str, QTreeWidgetItem] = {}
        with QSignalBlocker(tree):
            tree.clear()
            for table in self.document.all_tables:
                graphs = self.document.graphs_of(table.id)
                if not graphs:
                    continue
                section = self._section(tree, self.document.table_label(table.id))
                for graph in graphs:
                    item = QTreeWidgetItem(section, [self._names[graph.id], graph_type(graph)])
                    item.setData(0, KIND_ROLE, GRAPH)
                    item.setData(0, ID_ROLE, graph.id)
                    item.setFlags(
                        Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsUserCheckable
                        | Qt.ItemFlag.ItemIsSelectable
                    )
                    item.setCheckState(
                        0, Qt.CheckState.Checked if graph.id in ticked else Qt.CheckState.Unchecked
                    )
                    item.setForeground(1, self.palette().placeholderText())
                    self._target_items[graph.id] = item
            tree.expandAll()
        self._mark_source_target()

    def _mark_source_target(self) -> None:
        """The source is shown dimmed and cannot be ticked."""
        source = self.source_graph()
        with QSignalBlocker(self.targets):
            for graph_id, item in self._target_items.items():
                is_source = source is not None and graph_id == source.id
                flags = Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable
                if is_source:
                    item.setCheckState(0, Qt.CheckState.Unchecked)
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                    item.setText(1, "Source")
                    item.setToolTip(0, "The source cannot be ticked")
                else:
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | flags)
                    item.setText(1, graph_type(self.document.graph(graph_id)))
                    item.setToolTip(0, "")
        self._update_all_box()

    def ticked(self) -> list[str]:
        """Ids of the ticked graphs, in the document's order."""
        return [
            g.id
            for g in self.document.graphs
            if g.id in self._target_items
            and self._target_items[g.id].checkState(0) == Qt.CheckState.Checked
        ]

    def set_ticked(self, graph_ids: Sequence[str]) -> None:
        with QSignalBlocker(self.targets):
            for graph_id, item in self._target_items.items():
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(
                        0,
                        Qt.CheckState.Checked if graph_id in graph_ids else Qt.CheckState.Unchecked,
                    )
        self._on_targets_changed()

    def _tickable(self) -> list[QTreeWidgetItem]:
        return [
            i for i in self._target_items.values() if i.flags() & Qt.ItemFlag.ItemIsUserCheckable
        ]

    def _update_all_box(self) -> None:
        items = self._tickable()
        n = sum(i.checkState(0) == Qt.CheckState.Checked for i in items)
        state = (
            Qt.CheckState.Checked
            if items and n == len(items)
            else Qt.CheckState.PartiallyChecked
            if n
            else Qt.CheckState.Unchecked
        )
        with QSignalBlocker(self.all_graphs):
            self.all_graphs.setCheckState(state)
        self.all_graphs.setEnabled(bool(items))

    def _on_all_clicked(self) -> None:
        items = self._tickable()
        tick = not all(i.checkState(0) == Qt.CheckState.Checked for i in items)
        self.set_ticked([str(i.data(0, ID_ROLE)) for i in items] if tick else [])

    def _on_targets_changed(self) -> None:
        self._update_all_box()
        self._update()

    # --- what to match -------------------------------------------------------------------

    def parts(self) -> set[StylePart]:
        return {part for part, box in self.part_boxes.items() if box.isChecked()}

    def range_mode(self) -> RangeMode:
        return next(m for m, b in self.range_buttons.items() if b.isChecked())

    # --- plan and feedback ---------------------------------------------------------------

    def _anchored(self, spec: ChartSpec) -> LookedUp | None:
        return anchored_values(self.document, spec, self._results, self._p_display)

    def _data_for(self) -> Callable[[ChartSpec], ChartData | None]:
        def compute_for(spec: ChartSpec) -> ChartData | None:
            try:
                table = self.document.table(spec.table_id)
            except KeyError:
                return None
            anchored = self._anchored(spec)
            return compute(gather(table, spec, self._results, self._p_display, anchored))

        originals = {g.id: g for g in self.document.graphs}
        return cached_data(self._latest, originals, compute_for)

    def _update(self) -> None:
        style = self.source_style()
        ticked = self.ticked()
        if style is None:
            self.plan = None
            self.skeleton.set_problem("Pick a graph or a saved style to look like.")
        elif not ticked:
            self.plan = None
            self.skeleton.set_problem(NOTHING_TICKED)
        else:
            tables = {t.id: t for t in self.document.all_tables}
            self.plan = plan_match(
                style,
                [self.document.graph(g) for g in ticked],
                tables,
                self._data_for(),
                parts=self.parts(),
                range_mode=self.range_mode(),
                source=self.source_graph(),
                order=[g.id for g in self.document.graphs],
            )
            names = {g.id: self.graph_name(g.id) for g in self.document.graphs}
            line = feedback(self.plan, names)
            if self.plan.specs:
                self.skeleton.set_problem(None)
                self.skeleton.set_status(line)
            else:
                self.skeleton.set_problem(line)
        self._fill_preview_choices(ticked)
        self._update_preview()

    def _fill_preview_choices(self, ticked: Sequence[str]) -> None:
        combo = self.preview_combo
        keep = combo.currentData()
        with QSignalBlocker(combo):
            combo.clear()
            n = len(ticked)
            for i, graph_id in enumerate(ticked):
                combo.addItem(f"{self._names[graph_id]} ({i + 1} of {n})", graph_id)
            combo.setCurrentIndex(max(0, combo.findData(keep)))
        combo.setEnabled(bool(ticked))

    def previewed(self) -> str | None:
        data = self.preview_combo.currentData()
        return data if isinstance(data, str) else None

    def _update_preview(self) -> None:
        graph_id = self.previewed()
        self.series_view.clear()
        if graph_id is None or self.plan is None:
            return
        now = self.document.graph(graph_id)
        self.now_view.render_chart(now, self._now_data(now))
        matched = self.plan.matched.get(graph_id)
        after = matched.spec if matched is not None else now
        self._render_after(now, after)
        self._fill_series_view(now, matched.series if matched is not None else ())

    def _now_data(self, now: ChartSpec) -> ChartData | None:
        """The graph engine's plot data of ``now`` (computed when it has none yet)."""
        found = self._latest.get(now.id)
        if (
            found is None
            and self._after_data is not None
            and self._after_data[0]
            == (
                now.id,
                data_key(now),
            )
        ):
            found = self._after_data[1]
        return found if found is not None else self._data_for()(now)

    def after_spec(self) -> ChartSpec | None:
        """The previewed graph after Match (for tests)."""
        graph_id = self.previewed()
        if graph_id is None or self.plan is None or graph_id not in self.plan.matched:
            return None
        return self.plan.matched[graph_id].spec

    def _render_after(self, now: ChartSpec, after: ChartSpec) -> None:
        key = data_key(after)
        latest = self._latest.get(now.id)
        if latest is None and data_key(now) == key:
            latest = self._now_data(now)
        if latest is not None and data_key(now) == key:
            self.after_view.render_chart(after, latest)
            return
        if self._after_data is not None and self._after_data[0] == (now.id, key):
            self.after_view.render_chart(after, self._after_data[1])
            return
        try:
            table = self.document.table(after.table_id)
        except KeyError:
            return
        anchored = self._anchored(after)
        inputs = gather(table, after, self._results, self._p_display, anchored)
        self._pending = (now.id, key)
        if self._scheduler is None:
            self._after_data = (self._pending, compute(inputs))
            self.after_view.render_chart(after, self._after_data[1])
            return
        from curvis.compute import Job

        self.after_view.render_chart(after, None)
        self._scheduler.submit(PREVIEW_NODE, Job(compute, (inputs,)), delay_ms=0)

    def _on_job_finished(self, node: str, result: object) -> None:
        if node != PREVIEW_NODE or not isinstance(result, ChartData):
            return
        self._after_data = (self._pending, result)
        after = self.after_spec()
        if after is not None and self._pending == (after.id, data_key(after)):
            self.after_view.render_chart(after, result)

    def _fill_series_view(self, now: ChartSpec, matches: Sequence[SeriesMatch]) -> None:
        style = self.source_style()
        if style is None:
            return
        table = self.document.table(now.table_id)
        names = graph_series_names(table, now)
        n = len(style.series)
        for match in matches:
            look = slot_style(style, match.slot)
            if match.reason is MatchReason.PATTERN:
                looks, why = "Next in pattern", f"the source has {n}"
            else:
                looks = look.name or f"Series {match.slot + 1}"
                why = (
                    "same name"
                    if match.reason is MatchReason.NAME
                    else f"{ordinal(match.slot + 1)} series"
                )
            item = QTreeWidgetItem(
                self.series_view, [names.get(match.source, match.source), looks, why]
            )
            item.setIcon(1, _swatch(look.color))
            item.setForeground(2, self.palette().placeholderText())

    # --- saved styles --------------------------------------------------------------------

    def _on_double_click(self, item: QTreeWidgetItem) -> None:
        if item.data(0, KIND_ROLE) == STYLE:
            self.edit_style()

    def _show_source_menu(self, pos: QPoint) -> None:
        menu = self.source_menu()
        if menu is not None:
            menu.exec(self.sources.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def source_menu(self) -> QMenu | None:
        """The context menu of a saved style: Edit…, Rename, Export…, Delete."""
        if self.saved_source() is None:
            return None
        menu = QMenu(self)
        menu.addAction("&Edit…", self.edit_style).setEnabled(self._edit is not None)
        menu.addAction("&Rename", self.rename_style)
        menu.addAction("E&xport…", self.export_style).setEnabled(self._export is not None)
        menu.addAction("&Delete", self.delete_style)
        return menu

    def _refresh_sources(self, pick: tuple[str, str] | None = None) -> None:
        self._names = self._graph_labels()
        self._fill_sources(pick or self.source())
        self._update()

    def save_as_style(self) -> SavedStyle | None:
        graph = self.source_graph()
        style = self.source_style()
        if graph is None or style is None or self._save_style is None:
            return None
        saved = self._save_style(style, self.graph_name(graph.id), self._names[graph.id])
        if saved is not None:
            self._refresh_sources((STYLE, saved.id))
        return saved

    def edit_style(self) -> None:
        picked = self.saved_source()
        if picked is None or self._edit is None:
            return
        saved = self._edit(*picked)
        if saved is not None:
            self._refresh_sources((STYLE, saved.id))

    def import_style(self) -> None:
        if self._import is None:
            return
        found = self._import()
        if found is not None:
            self._refresh_sources((STYLE, found[0].id))

    def export_style(self) -> None:
        picked = self.saved_source()
        if picked is not None and self._export is not None:
            self._export(picked[0])

    def delete_style(self) -> None:
        picked = self.saved_source()
        if picked is None:
            return
        saved, where = picked
        if self._delete is not None and not self._delete(saved, where):
            return
        if where is StyleLocation.SETTINGS:
            if self._set_settings_styles is not None:
                self._set_settings_styles([s for s in self._settings_styles() if s.id != saved.id])
        else:
            from curvis.core import remove_style

            self.document.execute(remove_style(self.document, saved.id))
        self._refresh_sources(None)
        if self.source() is None or self.source() == (STYLE, saved.id):
            self._fill_sources(self._first_source(None, None))
            self._update()

    def rename_style(self) -> None:
        """Edit the picked saved style's name in place."""
        item = self.sources.currentItem()
        if item is None or item.data(0, KIND_ROLE) != STYLE:
            return
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self.sources.itemChanged.connect(self._on_renamed)
        self.sources.editItem(item, 0)

    def _on_renamed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        self.sources.itemChanged.disconnect(self._on_renamed)
        picked = self.saved_source()
        if picked is None:
            return
        saved, where = picked
        name = " ".join(item.text(0).split())
        self.rename_to(saved, where, name)

    def rename_to(self, saved: SavedStyle, where: StyleLocation, name: str) -> bool:
        """Rename ``saved``; a blank name or one another style there has is refused (the
        feedback line says why) and the old name is kept."""
        problem: str | None = None
        if where is StyleLocation.PROJECT:
            from curvis.core import rename_style

            try:
                if name != saved.name:
                    self.document.execute(rename_style(self.document, saved.id, name))
            except CommandError as exc:
                problem = str(exc)
        else:
            styles = self._settings_styles()
            others = [s for s in styles if s.id != saved.id]
            if not name:
                problem = "A style needs a name."
            elif find_style(others, name) is not None:
                problem = f"There is already a style called '{name}'."
            elif self._set_settings_styles is not None:
                self._set_settings_styles(
                    [replace(s, name=name) if s.id == saved.id else s for s in styles]
                )
        self._refresh_sources((STYLE, saved.id))
        if problem is not None:
            self.skeleton.set_status(f"{problem} The old name was kept.")
            return False
        return True

    def done(self, result: int) -> None:
        if self._scheduler is not None:
            self._scheduler.cancel(PREVIEW_NODE)
            self._scheduler.finished.disconnect(self._on_job_finished)
        super().done(result)


__all__ = ("MatchStyleDialog", "graph_type")
