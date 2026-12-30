"""The tables of a project as tabs along the bottom of its tab (docs/DESIGN.md section 8).

One tab per table, then one per layout (with an icon), then the buttons *New table*, *New
plate* and *New layout*, each an icon with a plus. A table with a plate has an icon
too. The bar only shows and asks: the owner
(:class:`~curvis.ui.document_tab.DocumentTab`) runs the commands.

- Clicking a tab selects the table (``current_changed``).
- Double-clicking a tab, or *Rename* in its context menu, asks to rename it in place
  (``rename_requested``; the owner calls :meth:`TableTabs.edit_name`).
- The close button and *Close table…* ask to close it (``close_requested``). There is
  no close button while the project has only one table.
- Dragging a tab asks to move the table (``move_requested``) when the drag ends.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QEnterEvent, QIcon, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QHBoxLayout,
    QMenu,
    QStyle,
    QStyleOptionTab,
    QTabBar,
    QWidget,
)

from curvis.ui.inline_edit import FocusTarget, InlineEditor
from curvis.ui.toolbar_icons import ICON_SIZE, toolbar_icon

NEW_TABLE_TIP = "New table (Ctrl+Shift+N)"
NEW_LAYOUT_TIP = "New layout"
NEW_PLATE_TIP = "New plate"


class TableTabBar(QTabBar):
    """The tab bar; reports a finished drag as one move."""

    drag_finished = Signal(str, int)
    """A tab was dragged: (table id, its new position)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tableTabs")
        self.setShape(QTabBar.Shape.RoundedSouth)
        self.setDocumentMode(True)
        self.setMovable(True)
        self.setExpanding(False)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.TextElideMode.ElideNone)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._pressed: tuple[str, int] | None = None

    def label_rect(self, index: int) -> QRect:
        """Where the style draws the text of an unselected tab ``index``, relative to
        the tab's own rectangle."""
        option = QStyleOptionTab()
        self.initStyleOption(option, index)
        option.state &= ~QStyle.StateFlag.State_Selected
        rect = self.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, option, self)
        return rect.translated(-option.rect.topLeft())

    def table_id(self, index: int) -> str:
        data = self.tabData(index)
        return data if isinstance(data, str) else ""

    def ids(self) -> list[str]:
        return [self.table_id(i) for i in range(self.count())]

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        index = self.tabAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and index >= 0:
            self._pressed = (self.table_id(index), index)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        super().mouseReleaseEvent(event)
        pressed, self._pressed = self._pressed, None
        if pressed is None or event.button() != Qt.MouseButton.LeftButton:
            return
        table_id, before = pressed
        ids = self.ids()
        if table_id in ids and ids.index(table_id) != before:
            self.drag_finished.emit(table_id, ids.index(table_id))


class NewTab(QAbstractButton):
    """A button after the last tab, drawn as an unselected tab of ``bar`` with the same
    height, so it reads as "one more". ``icon`` (a toolbar icon) says of what."""

    def __init__(
        self, bar: TableTabBar, name: str, tip: str, icon: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._bar = bar
        self._hovered = False
        self.setIcon(toolbar_icon(icon))
        self.setToolTip(tip)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        height = self._tab_height()
        return QSize(max(height + height // 3, 2 * ICON_SIZE), height)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return self.sizeHint()

    def _tab_height(self) -> int:
        if self._bar.count():
            return self._bar.tabRect(0).height() or self._bar.sizeHint().height()
        return self.fontMetrics().height() + 12

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 (Qt API)
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt API)
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        option = QStyleOptionTab()
        option.initFrom(self)
        option.rect = self.rect()
        option.shape = self._bar.shape()
        option.documentMode = self._bar.documentMode()
        option.position = QStyleOptionTab.TabPosition.End
        option.selectedPosition = QStyleOptionTab.SelectedPosition.NotAdjacent
        option.text = ""
        option.state &= ~QStyle.StateFlag.State_Selected
        if self._hovered:
            option.state |= QStyle.StateFlag.State_MouseOver
        if self.isDown():
            option.state |= QStyle.StateFlag.State_Sunken
        painter = QPainter(self)
        style = self._bar.style()
        style.drawControl(QStyle.ControlElement.CE_TabBarTabShape, option, painter, self._bar)
        mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
        self.icon().paint(painter, self.icon_rect(), mode=mode)
        painter.end()

    def icon_rect(self) -> QRect:
        """Where the icon is drawn: in the middle, on the line of the tabs' names."""
        label = self._bar.label_rect(0) if self._bar.count() else self.rect()
        rect = QRect(0, 0, ICON_SIZE, ICON_SIZE)
        rect.moveCenter(QPoint(self.rect().center().x(), label.center().y()))
        return rect


class TableTabs(QWidget):
    """The tab bar with the *New table* and *New layout* buttons after the last tab."""

    current_changed = Signal(str)
    """The user selected the table or layout with this id."""
    new_requested = Signal()
    new_layout_requested = Signal()
    new_plate_requested = Signal()
    rename_requested = Signal(str)
    close_requested = Signal(str)
    duplicate_requested = Signal(str, bool)
    """Copy the table (id), with its data or without."""
    apply_requested = Signal(str)
    """Put the analyses and graphs of the table (id) on another one."""
    move_requested = Signal(str, int)
    """Move the table (id) to this position."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bar = TableTabBar(self)
        self.plus = NewTab(self.bar, "New table", NEW_TABLE_TIP, "new_table", self)
        self.plus.setObjectName("newTableButton")
        self.plus.clicked.connect(self.new_requested)
        self.plus_plate = NewTab(self.bar, "New plate", NEW_PLATE_TIP, "new_plate", self)
        self.plus_plate.setObjectName("newPlateButton")
        self.plus_plate.clicked.connect(self.new_plate_requested)
        self.plus_layout = NewTab(self.bar, "New layout", NEW_LAYOUT_TIP, "new_layout", self)
        self.plus_layout.setObjectName("newLayoutButton")
        self.plus_layout.clicked.connect(self.new_layout_requested)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)  # the buttons sit right after the last tab, like another tab
        layout.addWidget(self.bar, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.plus, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.plus_plate, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.plus_layout, 0, Qt.AlignmentFlag.AlignTop)
        layout.addStretch(1)
        self.editor: InlineEditor | None = None
        self._syncing = False
        self._layouts: frozenset[str] = frozenset()
        """The ids that are layouts."""
        self._plates: frozenset[str] = frozenset()
        """The ids of the tables with a plate."""
        self._closable_tables = False
        self.apply_problem: Callable[[str], str] = lambda _table_id: ""
        """Why the chain of a table cannot go on another one, or an empty text."""
        self.bar.currentChanged.connect(self._on_current_changed)
        self.bar.tabBarDoubleClicked.connect(self._on_double_click)
        self.bar.tabCloseRequested.connect(
            lambda i: self.close_requested.emit(self.bar.table_id(i))
        )
        self.bar.drag_finished.connect(self.move_requested)
        self.bar.customContextMenuRequested.connect(self._show_menu)

    @property
    def current_id(self) -> str | None:
        index = self.bar.currentIndex()
        return self.bar.table_id(index) if index >= 0 else None

    def set_tables(
        self,
        tables: Sequence[tuple[str, str]],
        current: str | None,
        layouts: Sequence[tuple[str, str]] = (),
        plates: Sequence[str] = (),
    ) -> None:
        """Show ``tables``, then ``layouts``, as (id, name) pairs and select ``current``.
        The tables in ``plates`` have a plate, and get its icon."""
        self._syncing = True
        try:
            bar = self.bar
            closable = len(tables) > 1
            shown = [(bar.table_id(i), bar.tabText(i)) for i in range(bar.count())]
            wanted = [*tables, *layouts]
            layout_ids = frozenset(layout_id for layout_id, _name in layouts)
            plate_ids = frozenset(plates)
            now = (shown, self._layouts, self._plates, self._closable_tables)
            if now != (wanted, layout_ids, plate_ids, closable):
                self._layouts, self._closable_tables = layout_ids, closable
                self._plates = plate_ids
                while bar.count():
                    bar.removeTab(bar.count() - 1)
                bar.setTabsClosable(closable or bool(layouts))
                for table_id, name in wanted:
                    index = bar.addTab(name)
                    bar.setTabData(index, table_id)
                    bar.setTabToolTip(index, name)
                    if table_id in layout_ids:
                        bar.setTabIcon(index, toolbar_icon("layout"))
                        continue
                    if table_id in plate_ids:
                        bar.setTabIcon(index, toolbar_icon("plate"))
                    if not closable:  # the last table stays
                        for side in (
                            QTabBar.ButtonPosition.LeftSide,
                            QTabBar.ButtonPosition.RightSide,
                        ):
                            bar.setTabButton(index, side, None)
                self.plus.updateGeometry()
                self.plus_plate.updateGeometry()
                self.plus_layout.updateGeometry()
                # Give the bar its new width now, so selecting a tab below does not
                # scroll a bar that is still as narrow as before.
                bar.updateGeometry()
                layout = self.layout()
                if layout is not None:
                    layout.activate()
            ids = bar.ids()
            if current in ids:
                bar.setCurrentIndex(ids.index(current))
        finally:
            self._syncing = False

    def edit_name(
        self, table_id: str, commit: Callable[[str], bool], restore_focus: FocusTarget | None
    ) -> InlineEditor | None:
        """Edit the name of the tab of ``table_id`` in place; ``commit`` gets the text and
        returns False to keep the field open."""
        ids = self.bar.ids()
        if table_id not in ids:
            return None
        index = ids.index(table_id)
        self.bar.setCurrentIndex(index)
        rect = self.bar.tabRect(index).adjusted(2, 2, -2, -2)
        rect.setWidth(max(rect.width(), 120))
        self.editor = InlineEditor(
            self.bar,
            rect,
            self.bar.tabText(index),
            lambda text, _step: commit(text),
            restore_focus=restore_focus,
        )
        return self.editor

    def context_menu(self, index: int) -> QMenu:
        """The menu of the tab at ``index``: Rename, the ways to reuse a table, Close table…
        (or Delete layout…), New table, New plate…, New layout."""
        table_id = self.bar.table_id(index)
        menu = QMenu(self)
        menu.addAction("&Rename", lambda: self.rename_requested.emit(table_id))
        is_layout = table_id in self._layouts
        if not is_layout:
            menu.addAction(
                "D&uplicate table", lambda: self.duplicate_requested.emit(table_id, True)
            )
            menu.addAction(
                "Duplicate table &without data",
                lambda: self.duplicate_requested.emit(table_id, False),
            )
            apply = menu.addAction(
                "&Apply to another table…", lambda: self.apply_requested.emit(table_id)
            )
            problem = self.apply_problem(table_id)
            apply.setEnabled(not problem)
            apply.setToolTip(problem)
            menu.setToolTipsVisible(True)
        close = menu.addAction(
            "&Delete layout…" if is_layout else "&Close table…",
            lambda: self.close_requested.emit(table_id),
        )
        close.setEnabled(is_layout or self._closable_tables)
        menu.addSeparator()
        menu.addAction("&New table", self.new_requested.emit)
        menu.addAction("New &plate…", self.new_plate_requested.emit)
        menu.addAction("New &layout", self.new_layout_requested.emit)
        return menu

    def _show_menu(self, pos: QPoint) -> None:
        index = self.bar.tabAt(pos)
        if index < 0:
            return
        self.bar.setCurrentIndex(index)
        self.context_menu(index).exec(self.bar.mapToGlobal(pos))

    def _on_current_changed(self, index: int) -> None:
        if not self._syncing and index >= 0:
            self.current_changed.emit(self.bar.table_id(index))

    def _on_double_click(self, index: int) -> None:
        if index >= 0:
            self.rename_requested.emit(self.bar.table_id(index))
