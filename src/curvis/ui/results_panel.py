"""The Results panel, docked to the right of the table (mockup: docs/mockups/index.html).

The combo box switches between the analyses of the shown table, *Edit…* reopens
the Analyze dialog with the stored parameters and *Delete…* deletes the analysis after a
warning. A result shows, in this order: its
plain-language reading, its assumption warnings (with the warning icon), then its
numbers in tables with exact method names, and the star thresholds. An analysis that
cannot run shows the error and what to change instead. While an analysis reruns, a
"Recalculating…" badge appears and the old numbers stay visible.

Ctrl+C copies the selected cells of a result table as tab-separated text, as they are
shown (the tooltip of a rounded number gives its full value). A right-click on a cell offers
that, and to make a constant that follows the number.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

import shiboken6
from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QAction, QFont, QGuiApplication, QKeyEvent, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QStyle,
    QTableView,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.base import analysis_labels
from curvis.analysis.result import (
    DEFAULT_P_DISPLAY,
    STARS_FOOTNOTE,
    Grid,
    PDisplay,
    Result,
    grids,
    render_p,
)
from curvis.core import Document
from curvis.ui.dialogs import SECTION_SPACING, SPACING, secondary_label
from curvis.ui.table.clipboard import to_tsv
from curvis.ui.toolbar_icons import ICON_SIZE

if TYPE_CHECKING:
    from curvis.compute.analysis_engine import AnalysisEngine

EMPTY_TEXT = "No analyses yet.\nPress Ctrl+Shift+A to analyze this table."
RECALCULATING = "Recalculating…"
COPY_HINT = "Ctrl+C copies the selected cells."
NORMALITY_HINT = "This test assumes each group comes from a normal distribution."
NORMALITY_BUTTON = "Test for &normality"
MAX_GRID_ROWS = 20
"""A result table with more rows than this scrolls on its own."""

type _Index = QModelIndex | QPersistentModelIndex


class GridModel(QAbstractTableModel):
    """One result section as a read-only table model."""

    def __init__(self, grid: Grid, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.grid = grid

    def rowCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: N802, B008 (Qt API)
        return 0 if parent.isValid() else len(self.grid.shown)

    def columnCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: N802, B008 (Qt API)
        return 0 if parent.isValid() else len(self.grid.header)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if not index.isValid():
            return None
        row, column = index.row(), index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.grid.shown[row][column]
        if role == Qt.ItemDataRole.ToolTipRole:
            full = self.grid.full[row][column]
            return full if full != self.grid.shown[row][column] else None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            horizontal = (
                Qt.AlignmentFlag.AlignRight
                if self.grid.numeric[column]
                else Qt.AlignmentFlag.AlignLeft
            )
            return horizontal | Qt.AlignmentFlag.AlignVCenter
        return None

    def headerData(  # noqa: N802 (Qt API)
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> object:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.grid.header[section]
        return None


class ResultGrid(QTableView):
    """A result table; Ctrl+C copies its selection."""

    def __init__(self, grid: Grid, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setModel(GridModel(grid, self))
        self.setAccessibleName(grid.title or "Results")
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        rows = self.verticalHeader()
        rows.hide()
        rows.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        rows.setDefaultSectionSize(self.fontMetrics().height() + 6)
        self.setWordWrap(False)
        self.setCornerButtonEnabled(True)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setHighlightSections(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._fit_height()

    @property
    def grid(self) -> Grid:
        model = self.model()
        assert isinstance(model, GridModel)
        return model.grid

    def _fit_height(self) -> None:
        rows = min(self.model().rowCount(), MAX_GRID_ROWS)
        height = self.horizontalHeader().sizeHint().height() + 2 * self.frameWidth()
        height += rows * self.verticalHeader().defaultSectionSize()
        height += self.horizontalScrollBar().sizeHint().height()  # room for it if needed
        self.setFixedHeight(height)

    def copy_text(self) -> str:
        """The selected cells as tab-separated text (headers too when whole columns are
        selected). Empty if nothing is selected."""
        indexes = self.selectionModel().selectedIndexes()
        if not indexes:
            return ""
        rows = sorted({i.row() for i in indexes})
        cols = sorted({i.column() for i in indexes})
        chosen = {(i.row(), i.column()) for i in indexes}
        grid = self.grid
        block: list[list[str]] = []
        if len(rows) == len(grid.shown) and len(grid.shown) > 1:
            block.append([grid.header[c] for c in cols])
        for r in rows:
            block.append([grid.shown[r][c] if (r, c) in chosen else "" for c in cols])
        return to_tsv(block)

    def copy_selection(self) -> bool:
        text = self.copy_text()
        if text:
            QGuiApplication.clipboard().setText(text)
        return bool(text)

    def event(self, event: QEvent) -> bool:
        # Take Ctrl+C before the window's Copy action (which copies table cells).
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and event.matches(QKeySequence.StandardKey.Copy)
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            event.accept()
            return
        super().keyPressEvent(event)


def _icon_row(icon: QStyle.StandardPixmap, text: str, parent: QWidget) -> tuple[QWidget, QLabel]:
    """The standard icon in front of a word-wrapped sentence (a warning or an error)."""
    row = QWidget(parent)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    picture = QLabel(row)
    size = row.fontMetrics().height()
    picture.setPixmap(row.style().standardIcon(icon).pixmap(size, size))
    label = QLabel(text, row)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
    layout.addWidget(label, 1)
    return row, label


class ResultsPanel(QWidget):
    """The results of the analyses of one table, one analysis at a time."""

    normality_requested = Signal(str)
    """The user asked for normality tests of the groups of the analysis with this id."""
    current_changed = Signal()
    selection_changed = Signal()
    """Other cells of the result tables are selected."""

    def __init__(
        self,
        document: Document,
        engine: AnalysisEngine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("resultsPanel")
        self.document = document
        self.engine = engine
        self.table_id: str | None = None
        self.p_display = DEFAULT_P_DISPLAY
        """How P values are shown (Settings, Results)."""
        self.grids: list[ResultGrid] = []
        self.menu_actions: list[QAction] = []
        """What a right-click on a result table offers besides copying."""
        self._chosen_in: ResultGrid | None = None  # the table selected in last
        self.warning_rows: list[QWidget] = []
        self.error_row: QWidget | None = None
        self.normality_button: QPushButton | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING, SPACING, SPACING, SPACING)
        layout.setSpacing(SPACING)
        header = QHBoxLayout()
        title = QLabel("Results", self)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        self.combo = QComboBox(self)
        self.combo.setAccessibleName("Analysis shown")
        self.combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo.setMinimumContentsLength(12)
        self.badge = secondary_label(RECALCULATING, self)
        self.badge.setWordWrap(False)
        self.badge.hide()
        # Icon-only buttons, the same as the Graph panel's toolbar (docs/DESIGN.md §7).
        self.toolbar = QToolBar("Results toolbar", self)
        self.toolbar.setObjectName("resultsToolbar")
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

        self.empty = secondary_label(EMPTY_TEXT, self)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setAccessibleName("Analysis results")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll_area, 1)
        self.content: QWidget | None = None

        self.combo.currentIndexChanged.connect(lambda _i: self._on_current_changed())
        if engine is not None:
            engine.analyses_changed.connect(self.refresh_list)
            engine.state_changed.connect(self._on_state_changed)
        self.refresh_list()

    # --- public ------------------------------------------------------------------------

    def set_toolbar_actions(self, actions: Sequence[QAction]) -> None:
        """Show ``actions`` (registered actions with icons) as the panel's icon-only
        toolbar, as the Graph panel does (docs/DESIGN.md §7)."""
        self.toolbar.clear()
        for action in actions:
            self.toolbar.addAction(action)
        self.toolbar.setVisible(bool(actions))

    @property
    def current_id(self) -> str | None:
        data = self.combo.currentData()
        return str(data) if data else None

    def set_p_display(self, display: PDisplay) -> None:
        """Show P values as ``display`` (the results are not run again)."""
        if display is not self.p_display:
            self.p_display = display
            self._show()

    def set_table(self, table_id: str | None, current: str | None = None) -> None:
        """Show the analyses of ``table_id``, starting on ``current`` (the analysis last shown for
        that table); without it, or when it is gone, on the first one."""
        self.table_id = table_id
        self._fill(current, switched=True)

    def set_current(self, analysis_id: str) -> None:
        index = self.combo.findData(analysis_id)
        if index >= 0:
            self.combo.setCurrentIndex(index)

    def has_focus_inside(self) -> bool:
        focus = QGuiApplication.focusObject()
        return isinstance(focus, QWidget) and self.isAncestorOf(focus)

    def copy_selection(self) -> bool:
        """Copy the selection of the focused result table (else of the first that has one)."""
        focus = QGuiApplication.focusObject()
        ordered = sorted(self.grids, key=lambda g: g is not focus)
        return any(g.copy_selection() for g in ordered)

    @property
    def selected_cell(self) -> tuple[int, int, int] | None:
        """The table, row and column of the one cell selected (in the table selected in
        last). None: no cell, or several."""
        grid = self._chosen_in
        if grid is None or grid not in self.grids:
            return None
        chosen = grid.selectionModel().selectedIndexes()
        if len(chosen) != 1:
            return None
        return self.grids.index(grid), chosen[0].row(), chosen[0].column()

    def _on_selected(self, grid: ResultGrid) -> None:
        self._chosen_in = grid
        self.selection_changed.emit()

    def grid_menu(self, grid: ResultGrid) -> QMenu:
        """The menu of a right-click on ``grid``."""
        menu = QMenu(self)
        copy = menu.addAction("&Copy")
        copy.setEnabled(grid.selectionModel().hasSelection())
        copy.triggered.connect(lambda: grid.copy_selection())
        if self.menu_actions:
            menu.addSeparator()
            menu.addActions(self.menu_actions)
        return menu

    def _show_grid_menu(self, grid: ResultGrid, pos: QPoint) -> None:
        self._on_selected(grid)  # its selection counts, also if it did not change
        menu = self.grid_menu(grid)
        self._exec_menu(menu, grid.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def _exec_menu(self, menu: QMenu, pos: QPoint) -> None:
        """Show ``menu`` until the user picks or leaves it (tests replace this)."""
        menu.exec(pos)

    def refresh_list(self) -> None:
        """Fill the combo box with the analyses of the shown table, keeping the current one
        (or showing a newly added one)."""
        self._fill(self.current_id, switched=False)

    def _fill(self, current: str | None, *, switched: bool) -> None:
        # after a switch of table none of the old table's items count as newly added
        items = range(0 if switched else self.combo.count())
        previous = {self.combo.itemData(i) for i in items}
        analyses = self.document.analyses_of(self.table_id) if self.table_id else []
        table = self.document.table(self.table_id).name if analyses and self.table_id else ""
        self.combo.blockSignals(True)
        self.combo.clear()
        labels = analysis_labels(analyses)
        for analysis in analyses:
            self.combo.addItem(f"{labels[analysis.id]} · {table}", analysis.id)
        added = [a.id for a in analyses if a.id not in previous]
        target = added[-1] if added and previous else current
        index = self.combo.findData(target) if target else -1
        self.combo.setCurrentIndex(index if index >= 0 else (0 if analyses else -1))
        self.combo.blockSignals(False)
        self._on_current_changed()

    # --- showing -----------------------------------------------------------------------

    def _on_current_changed(self) -> None:
        self._show()
        self.current_changed.emit()

    def _on_state_changed(self, analysis_id: str) -> None:
        if analysis_id != self.current_id:
            return
        # The same analysis with new numbers: stay at the rows the user is reading.
        places = [bar.value() for bar in self._scroll_bars()]
        self._show()
        if any(places) and self.content is not None:
            QApplication.sendPostedEvents(self.content)  # lays the new content out
            for bar, place in zip(self._scroll_bars(), places, strict=False):
                bar.setValue(place)

    def _scroll_bars(self) -> list[QScrollBar]:
        """Those of the panel and of each table in it."""
        bars = [self.scroll_area.verticalScrollBar()]
        for grid in self.grids:
            bars += [grid.verticalScrollBar(), grid.horizontalScrollBar()]
        return bars

    def _show(self) -> None:
        analysis_id = self.current_id
        has_analysis = analysis_id is not None
        self.empty.setVisible(not has_analysis)
        self.scroll_area.setVisible(has_analysis)
        self.combo.setEnabled(has_analysis)
        if analysis_id is None:
            self.badge.hide()
            self._set_content(None, None)
            return
        self.badge.setVisible(self.engine is not None and self.engine.is_stale(analysis_id))
        engine = self.engine
        result = engine.results.get(analysis_id) if engine else None
        error = engine.errors.get(analysis_id) if engine else None
        self._set_content(result, error)

    def _normality_row(self, parent: QWidget) -> QHBoxLayout:
        """The offer to test the groups for normality (t tests, one-way ANOVA)."""
        row = QHBoxLayout()
        row.setSpacing(SPACING)
        row.addWidget(secondary_label(NORMALITY_HINT, parent), 1)
        button = QPushButton(NORMALITY_BUTTON, parent)
        button.setToolTip("Add normality tests of these groups to the results")
        button.clicked.connect(self._on_normality)
        self.normality_button = button
        row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        return row

    def _on_normality(self) -> None:
        if self.current_id is not None:
            self.normality_requested.emit(self.current_id)

    def _set_content(self, result: Result | None, error: str | None) -> None:
        old = self.content
        self.grids = []
        self.warning_rows = []
        self.error_row = None
        self.normality_button = None
        content = QWidget()
        content.setObjectName("resultsContent")
        content.setBackgroundRole(QPalette.ColorRole.Window)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING)
        if error is not None:
            icon = QStyle.StandardPixmap.SP_MessageBoxCritical
            self.error_row, label = _icon_row(icon, error, content)
            label.setForegroundRole(QPalette.ColorRole.BrightText)
            layout.addWidget(self.error_row)
        elif result is not None:
            reading = QLabel(render_p(result.summary, self.p_display), content)
            reading.setObjectName("reading")
            reading.setWordWrap(True)
            reading.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            font = QFont(reading.font())
            font.setPointSizeF(font.pointSizeF() * 1.1)
            reading.setFont(font)
            layout.addWidget(reading)
            for warning in result.warnings:
                row, _label = _icon_row(
                    QStyle.StandardPixmap.SP_MessageBoxWarning,
                    render_p(warning, self.p_display),
                    content,
                )
                self.warning_rows.append(row)
                layout.addWidget(row)
            if result.check_normality:
                layout.addLayout(self._normality_row(content))
            for section in grids(result, self.p_display):
                layout.addSpacing(SECTION_SPACING - SPACING)
                heading = QLabel(section.title or result.method, content)
                bold = heading.font()
                bold.setBold(True)
                heading.setFont(bold)
                layout.addWidget(heading)
                grid = ResultGrid(section, content)
                grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                grid.customContextMenuRequested.connect(
                    lambda pos, grid=grid: self._show_grid_menu(grid, pos)
                )
                grid.selectionModel().selectionChanged.connect(
                    lambda _new, _old, grid=grid: self._on_selected(grid)
                )
                self.grids.append(grid)
                layout.addWidget(grid)
            # The star thresholds are always printed (CLAUDE.md, mockup note 4).
            notes = " ".join([*result.notes, STARS_FOOTNOTE, COPY_HINT])
            layout.addSpacing(SECTION_SPACING - SPACING)
            layout.addWidget(secondary_label(notes, content))
        elif self.current_id is not None:
            layout.addWidget(secondary_label("Running the analysis…", content))
        layout.addStretch(1)
        self.scroll_area.setWidget(content)  # deletes the old content
        self.content = content
        if old is not None and shiboken6.isValid(old):
            old.deleteLater()
        self._chosen_in = None
        self.selection_changed.emit()
