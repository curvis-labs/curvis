"""The side panel of a layout: the graphs and images to put on the page, and the place and size
of what is selected there (SPEC.md, Layouts; docs/DESIGN.md, section 14).

:class:`GraphList` lists every graph under the name of its table, each as a small picture,
and under them the imported images. They are dragged onto the page, or added with Enter or
a double-click. The pictures are drawn one at a time, a moment after the last change, so
they never slow down the page.

The panel changes nothing itself: it says what the user asks for, and the owner
(:class:`~curvis.ui.layout_page.LayoutPage`) runs the commands.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QMimeData,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QRect,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QContextMenuEvent,
    QDrag,
    QFont,
    QHideEvent,
    QKeyEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.images import FULL, ProjectImage, fitted
from curvis.charts.layout import FAR_MM, MAX_PAGE_MM, MIN_PANEL_MM, Panel
from curvis.charts.render_qt.graph_image import GraphImage
from curvis.charts.render_qt.image_pictures import ImagePictures
from curvis.charts.render_qt.layout_view import GRAPH_MIME, Source
from curvis.charts.spec import ChartSpec
from curvis.core import Document, graph_names
from curvis.ui.crop_dialog import resolution_text
from curvis.ui.dialogs import SPACING, buddy_label, secondary_label
from curvis.ui.linked_actions import quoted
from curvis.ui.theme import control_border
from curvis.ui.toolbar_icons import ICON_SIZE

if TYPE_CHECKING:
    from collections.abc import Callable

    from curvis.charts.data import ChartData

ID_ROLE = Qt.ItemDataRole.UserRole
USED_ROLE = Qt.ItemDataRole.UserRole + 1
"""True for a graph that is on the page."""

PICTURE = QSize(104, 70)
"""The room a picture of a graph has on its card."""
CARD_PAD = 6
PICTURE_WAIT_MS = 300
"""Pictures are drawn when nothing has changed this long."""
ON_PAGE = "On this page"
ADD_TIP = "Drag onto the page, or press Enter"
NO_GRAPHS = "There are no graphs yet. Show a table and click Plot to make one, or import an image."
NO_MATCH = "No graph or image has this name."
IMAGES = "Images"
"""The heading over the images."""
ONE_ANNOTATION = "Drag it or use the arrow keys to move it. Double-click it to change it."
ONE_LETTER = "Drag it or use the arrow keys to move it."
LETTER_MOVED = "To put it back in the corner of its panel, right-click it."
ANNOTATIONS = "Drag them or use the arrow keys to move them. Right-click them to line them up."
NOTHING_SELECTED = (
    "Click a panel to set its place and size. Shift+click, or drag over the empty page, "
    "to select several."
)
ALIGN_IDS = tuple(
    f"graph.align.{how}" for how in ("left", "center", "right", "top", "middle", "bottom")
)
DISTRIBUTE_IDS = ("layout.distribute.horizontal", "layout.distribute.vertical")
ONE_IDS = {
    "graph.format": (0, 0),
    "layout.go_to_graph": (0, 1),
    "layout.crop_image": (0, 0),
    "layout.remove_panels": (1, 0),
    "layout.letter_panels": (1, 1),
    "layout.line_up": (2, 0),
}
"""The buttons under the place and size of one panel, and their row and column. An image
has *Crop image* in place of what is for graphs."""


class Pictures(QObject):
    """Small pictures of the graphs, drawn one at a time when there is time for it, and of
    the images."""

    ready = Signal(str)
    """(graph id)"""

    def __init__(
        self,
        source: Callable[[str], Source | None],
        parent: QObject,
        images: ImagePictures | None = None,
    ) -> None:
        super().__init__(parent)
        self._images = images
        if images is not None:
            images.ready.connect(self.ready)
        self._source = source
        self._image: GraphImage | None = None
        self._pictures: dict[str, tuple[ChartSpec, ChartData | None, QPixmap]] = {}
        self._queue: list[str] = []
        self._now: tuple[str, ChartSpec, ChartData | None] | None = None
        self.ratio = 1.0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._next)

    def of(self, graph_id: str) -> QPixmap | None:
        found = self._pictures.get(graph_id)
        if found is not None:
            return found[2]
        image = self._images.find(graph_id) if self._images is not None else None
        if self._images is None or image is None:
            return None
        room = QSizeF(PICTURE * self.ratio)
        size = QSizeF(image.width, image.height).scaled(room, Qt.AspectRatioMode.KeepAspectRatio)
        width, height = max(1, round(size.width())), max(1, round(size.height()))
        picture = self._images.picture(graph_id, graph_id, FULL, width, height)
        if picture is None:
            return None
        pixmap = QPixmap.fromImage(picture)
        pixmap.setDevicePixelRatio(self.ratio)
        return pixmap

    def want(self, graph_ids: Sequence[str]) -> None:
        """Draw the pictures of ``graph_ids`` that are missing or out of date."""
        self._queue = [g for g in graph_ids if self._old(g)]
        if self._queue:
            self._timer.start(PICTURE_WAIT_MS)

    def stop(self) -> None:
        self._timer.stop()
        self._queue = []

    def close(self) -> None:
        self.stop()
        if self._image is not None:
            self._image.close()
            self._image = None
        if self._images is not None:
            self._images.close()

    def _old(self, graph_id: str) -> bool:
        source, have = self._source(graph_id), self._pictures.get(graph_id)
        if source is None or source.waiting:
            return False
        return have is None or have[1] is not source.data or have[0] != source.spec

    def _next(self) -> None:
        if self._now is not None:
            return
        while self._queue:
            graph_id = self._queue.pop(0)
            source = self._source(graph_id)
            if source is None or not self._old(graph_id):
                continue
            if self._image is None:
                self._image = GraphImage(self)
                self._image.settled.connect(self._done)
            self._now = (graph_id, source.spec, source.data)
            # The graph at its own size, small: everything in it gets smaller alike.
            size = QSize(PICTURE * self.ratio * 2)
            width = min(size.width(), size.height() * source.spec.aspect)
            pixels = QSize(max(1, round(width)), max(1, round(width / source.spec.aspect)))
            self._image.draw(replace(source.spec, annotations=()), source.data, pixels)
            return

    def _done(self) -> None:
        now, self._now = self._now, None
        if now is None or self._image is None:
            return
        if self._image.image is not None:
            image = self._image.image.scaled(
                PICTURE * self.ratio,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            image.setDevicePixelRatio(self.ratio)
            self._pictures[now[0]] = (now[1], now[2], QPixmap.fromImage(image))
            self.ready.emit(now[0])
        if self._queue:
            self._timer.start(0)


class CardDelegate(QStyledItemDelegate):
    """Draws a graph as a card, and the name of a table as a heading."""

    def __init__(self, pictures: Pictures, parent: QObject) -> None:
        super().__init__(parent)
        self._pictures = pictures

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        painter.save()
        palette = option.palette
        name = str(index.data(Qt.ItemDataRole.DisplayRole))
        graph_id = index.data(ID_ROLE)
        metrics = option.fontMetrics
        if graph_id is None:
            font = QFont(option.font)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Text))
            flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom
            painter.drawText(option.rect.adjusted(2, 0, -2, -4), int(flags), name)
            painter.restore()
            return
        card = option.rect.adjusted(2, 2, -3, -3)
        focused = bool(option.state & QStyle.StateFlag.State_Selected)
        border = palette.color(QPalette.ColorRole.Highlight) if focused else control_border(palette)
        painter.setPen(QPen(border, 2 if focused else 1))
        painter.setBrush(palette.color(QPalette.ColorRole.Base))
        painter.drawRect(card)
        room = QRect(card.left() + CARD_PAD, card.top() + CARD_PAD, 0, 0)
        room.setSize(QSize(card.width() - 2 * CARD_PAD, PICTURE.height()))
        picture = self._pictures.of(graph_id)
        if picture is not None:
            size = picture.deviceIndependentSize().toSize()
            at = room.center() - QRect(0, 0, size.width(), size.height()).center()
            painter.drawPixmap(at, picture)
        text = QRect(room.left(), room.bottom() + 4, room.width(), metrics.height())
        painter.setPen(palette.color(QPalette.ColorRole.Text))
        painter.drawText(
            text,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            metrics.elidedText(name, Qt.TextElideMode.ElideRight, text.width()),
        )
        if index.data(USED_ROLE):
            painter.setPen(palette.color(QPalette.ColorRole.PlaceholderText))
            painter.drawText(
                text.translated(0, metrics.height()),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                metrics.elidedText(ON_PAGE, Qt.TextElideMode.ElideRight, text.width()),
            )
        painter.restore()


class GraphList(QListWidget):
    """The graphs of the project under the names of their tables, as cards."""

    add_requested = Signal(str)
    """(id of a graph or an image): Enter or a double-click."""
    delete_image_requested = Signal(str)
    """(image id): Delete, or the menu of an image."""
    delete_copy_requested = Signal(str)
    """(id of a graph from another project)"""
    pick_original_requested = Signal(str)
    """(id of a graph from another project): its menu."""

    def __init__(self, pictures: Pictures, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("layoutGraphs")
        self.setAccessibleName("Graphs and images of the project")
        self._image_ids: frozenset[str] = frozenset()
        self._copied: frozenset[str] = frozenset()
        self.pictures = pictures
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(True)
        self.setSpacing(0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setItemDelegate(CardDelegate(pictures, self))
        self.itemDoubleClicked.connect(self._add)
        pictures.ready.connect(lambda _graph_id: self.viewport().update())

    def show_graphs(
        self,
        tables: Sequence[tuple[str, Sequence[tuple[str, str]]]],
        used: Collection[str],
        images: Collection[str] = (),
        copied: Collection[str] = (),
    ) -> None:
        """List ``tables``, each with its name and its graphs as (id, name). ``used`` are on
        the page, ``images`` are the ids that are images, and ``copied`` those of graphs from
        other projects."""
        self._image_ids = frozenset(images)
        self._copied = frozenset(copied)
        rows: list[tuple[str | None, str, bool]] = []
        for table, graphs in tables:
            rows.append((None, table, False))
            rows += [(graph_id, name, graph_id in used) for graph_id, name in graphs]
        items = [self.item(i) for i in range(self.count())]
        if rows == [(i.data(ID_ROLE), i.text(), bool(i.data(USED_ROLE))) for i in items]:
            return
        current = self.current_graph_id
        place = self.verticalScrollBar().value()
        self.clear()
        for graph_id, name, on_page in rows:
            item = QListWidgetItem(name)
            item.setData(ID_ROLE, graph_id)
            item.setData(USED_ROLE, on_page)
            if graph_id is None:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            else:
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsDragEnabled
                )
                item.setToolTip(f"{name}\n{ADD_TIP}")
                if on_page:
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{name}, {ON_PAGE.lower()}")
            self.addItem(item)
            if graph_id is not None and graph_id == current:
                self.setCurrentItem(item)
        self._size_items()
        self.verticalScrollBar().setValue(place)

    @property
    def current_graph_id(self) -> str | None:
        item = self.currentItem()
        found = item.data(ID_ROLE) if item is not None else None
        return found if isinstance(found, str) else None

    def graph_ids(self) -> list[str]:
        ids = [self.item(i).data(ID_ROLE) for i in range(self.count())]
        return [i for i in ids if i is not None]

    def _size_items(self) -> None:
        """Two cards or more beside each other, and headings as wide as the list."""
        width = self.viewport().width() - 2
        line = self.fontMetrics().height()
        across = max(1, width // (PICTURE.width() + 2 * CARD_PAD + 6))
        card = QSize(width // across, PICTURE.height() + 2 * line + 2 * CARD_PAD + 10)
        for i in range(self.count()):
            item = self.item(i)
            heading = item.data(ID_ROLE) is None
            item.setSizeHint(QSize(width, line + 14) if heading else card)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt API)
        self._size_items()
        super().resizeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.currentItem()
            if item is not None:
                self._add(item)
            return
        current = self.current_graph_id
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and current is not None:
            if current in self._image_ids:
                self.delete_image_requested.emit(current)
                return
            if current in self._copied:
                self.delete_copy_requested.emit(current)
                return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 (Qt API)
        menu = self.context_menu()
        if menu is not None:
            menu.exec(event.globalPos())

    def context_menu(self) -> QMenu | None:
        """What can be done with the image selected, or the graph from another project; one
        of this project has no menu here."""
        current = self.current_graph_id
        if current is None or current not in self._image_ids | self._copied:
            return None
        menu = QMenu(self)
        menu.addAction("&Add to page", lambda: self.add_requested.emit(current))
        if current in self._copied:
            menu.addAction(
                "&Pick original file…", lambda: self.pick_original_requested.emit(current)
            )
            menu.addAction("&Delete graph…", lambda: self.delete_copy_requested.emit(current))
            return menu
        menu.addAction("&Delete image", lambda: self.delete_image_requested.emit(current))
        return menu

    def focusInEvent(self, event: object) -> None:  # noqa: N802 (Qt API)
        super().focusInEvent(event)  # type: ignore[arg-type]
        if self.currentItem() is None:
            first = next((i for i in range(self.count()) if self.item(i).data(ID_ROLE)), None)
            if first is not None:
                self.setCurrentRow(first)

    def startDrag(self, _actions: Qt.DropAction) -> None:  # noqa: N802 (Qt API)
        graph_id = self.current_graph_id
        if graph_id is None:
            return
        drag = QDrag(self)
        drag.setMimeData(graph_mime(graph_id))
        picture = self.pictures.of(graph_id)
        if picture is not None:
            drag.setPixmap(picture)
            drag.setHotSpot(QRect(0, 0, PICTURE.width(), PICTURE.height()).center())
        drag.exec(Qt.DropAction.CopyAction)

    def _add(self, item: QListWidgetItem) -> None:
        graph_id = item.data(ID_ROLE)
        if isinstance(graph_id, str):
            self.add_requested.emit(graph_id)


def graph_mime(graph_id: str) -> QMimeData:
    """What a graph dragged onto the page carries."""
    data = QMimeData()
    data.setData(GRAPH_MIME, graph_id.encode())
    return data


class LayoutPanel(QWidget):
    """The graphs to put on a layout, and the selected panels."""

    add_requested = Signal(str)
    """(id of a graph or an image)"""
    delete_image_requested = Signal(str)
    delete_copy_requested = Signal(str)
    pick_original_requested = Signal(str)
    changed = Signal(object, str)
    """(panels, "Move" or "Resize"): a place or a size was typed."""

    def __init__(
        self,
        document: Document,
        source: Callable[[str], Source | None],
        parent: QWidget,
        images: ImagePictures | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("layoutPanel")
        self.document = document
        self.pictures = Pictures(source, self, images)
        self._used: frozenset[str] = frozenset()
        self._panel: Panel | None = None
        self._filling = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACING, SPACING, SPACING, SPACING)
        layout.setSpacing(SPACING)

        header = QHBoxLayout()
        header.addWidget(_heading("Graphs", self))
        self.filter = QLineEdit(self)
        self.filter.setPlaceholderText("Filter")
        self.filter.setAccessibleName("Filter graphs and images")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(lambda _text: self.refresh_list())
        header.addWidget(self.filter, 1)
        self._header = header
        layout.addLayout(header)
        self.updates = QWidget(self)
        self._updates_row = QHBoxLayout(self.updates)
        self._updates_row.setContentsMargins(0, 0, 0, 0)
        self._updates_row.setSpacing(SPACING)
        self.updates_text = QLabel("", self.updates)
        self.updates_text.setTextFormat(Qt.TextFormat.PlainText)
        self.updates_text.setWordWrap(True)
        self._updates_row.addWidget(self.updates_text, 1)
        self.updates.setVisible(False)
        layout.addWidget(self.updates)
        self.list = GraphList(self.pictures, self)
        self.list.add_requested.connect(self.add_requested)
        self.list.delete_image_requested.connect(self.delete_image_requested)
        self.list.delete_copy_requested.connect(self.delete_copy_requested)
        self.list.pick_original_requested.connect(self.pick_original_requested)
        layout.addWidget(self.list, 1)
        self.empty = secondary_label("", self)
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty)

        self.title = _heading("", self)
        layout.addWidget(self.title)
        self.hint = secondary_label(NOTHING_SELECTED, self)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.one = QWidget(self)
        grid = QGridLayout(self.one)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(SPACING)
        self.fields: dict[str, QDoubleSpinBox] = {}
        for i, (key, text) in enumerate(
            (("x", "X"), ("width", "Width"), ("y", "Y"), ("height", "Height"))
        ):
            field = self.fields[key] = QDoubleSpinBox(self.one)
            field.setDecimals(1)
            field.setSuffix(" mm")
            field.setKeyboardTracking(False)
            if key in ("x", "y"):
                field.setRange(-FAR_MM, FAR_MM)
            else:
                field.setRange(MIN_PANEL_MM, MAX_PAGE_MM)
            field.setAccessibleName(f"{text} in mm")
            field.valueChanged.connect(lambda value, key=key: self._typed(key, value))
            row, column = divmod(i, 2)
            grid.addWidget(buddy_label(text, field), row, 2 * column)
            grid.addWidget(field, row, 2 * column + 1)
            grid.setColumnStretch(2 * column + 1, 1)
        layout.addWidget(self.one)
        self.sharpness = secondary_label("", self)
        self.sharpness.setWordWrap(True)
        layout.addWidget(self.sharpness)
        self.several = QWidget(self)
        self._rows = QGridLayout(self.several)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setHorizontalSpacing(1)  # seven buttons beside the longest label
        self._rows.setVerticalSpacing(4)
        layout.addWidget(self.several)
        self.actions_row = QWidget(self)
        self._buttons = QGridLayout(self.actions_row)
        self._buttons.setContentsMargins(0, 0, 0, 0)
        self._buttons.setSpacing(4)
        layout.addWidget(self.actions_row)
        self.note = secondary_label("", self)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self._graph_buttons: list[QToolButton] = []
        self._image_buttons: list[QToolButton] = []
        self.show_selection(())
        self.show_note("")

    # --- the actions ---------------------------------------------------------------------

    def set_actions(self, actions: Mapping[str, QAction]) -> None:
        """Put the registered actions of the window on the panel, as buttons."""
        self._header.addWidget(self._button(actions["layout.add_from_project"], self))
        self._header.addWidget(self._button(actions["layout.import_image"], self))
        self.update_button = self._button(actions["layout.update_linked"], self.updates)
        self.update_button.setAutoRaise(False)
        self.update_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._updates_row.addWidget(self.update_button, 0, Qt.AlignmentFlag.AlignTop)
        for row, (text, ids) in enumerate((("Align", ALIGN_IDS), ("Distribute", DISTRIBUTE_IDS))):
            self._rows.addWidget(QLabel(text, self.several), row, 0)
            for column, action_id in enumerate(ids, 1):
                button = self._button(actions[action_id], self.several)
                self._rows.addWidget(button, row, column)
        line_up = self._button(actions["layout.line_up"], self.several)
        self._rows.addWidget(line_up, 0, len(ALIGN_IDS) + 1)
        self._rows.setColumnStretch(len(ALIGN_IDS) + 2, 1)
        for action_id, place in ONE_IDS.items():
            button = self._button(actions[action_id], self.actions_row)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self._buttons.addWidget(button, *place, Qt.AlignmentFlag.AlignLeft)
            if action_id in ("graph.format", "layout.go_to_graph", "layout.line_up"):
                self._graph_buttons.append(button)
            elif action_id == "layout.crop_image":
                self._image_buttons.append(button)
        self._buttons.setColumnStretch(2, 1)

    @staticmethod
    def _button(action: QAction, parent: QWidget) -> QToolButton:
        button = QToolButton(parent)
        button.setDefaultAction(action)
        button.setAutoRaise(True)
        button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setAccessibleName(action.text().replace("&", "").rstrip("…"))
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        return button

    # --- the list ------------------------------------------------------------------------

    def set_used(self, graph_ids: Collection[str]) -> None:
        """The graphs and images on the page."""
        self._used = frozenset(graph_ids)
        self.refresh_list()

    def show_updates(self, names: Sequence[str]) -> None:
        """Offer to update the graphs from the projects ``names``, which have changed."""
        if names:
            have = "has" if len(names) == 1 else "have"
            self.updates_text.setText(f"{quoted(names)} {have} changed.")
        self.updates.setVisible(bool(names))

    def refresh_list(self) -> None:
        """List the graphs and images whose name, or whose table's name, has the text of the
        filter."""
        wanted = self.filter.text().strip().casefold()
        tables = []
        for table in self.document.tables:
            names = graph_names(self.document, table.id)
            graphs = [
                (graph.id, names[graph.id])
                for graph in self.document.graphs_of(table.id)
                if wanted in names[graph.id].casefold()
                or wanted in table.name.casefold()
                or wanted in graph.title.casefold()
            ]
            if graphs:
                tables.append((table.name, graphs))
        images = [
            (i.id, i.name)
            for i in self.document.images
            if wanted in i.name.casefold() or wanted in IMAGES.casefold()
        ]
        if images:
            tables.append((IMAGES, images))
        copied: list[str] = []
        for project in self.document.linked:
            several = len({g.table_id for g in self.document.graphs} & project.table_ids) > 1
            graphs = []
            for table in project.tables:
                names = graph_names(self.document, table.id)
                for graph in self.document.graphs_of(table.id):
                    words = (names[graph.id], table.name, graph.title, project.name)
                    if any(wanted in w.casefold() for w in words):
                        name = names[graph.id]
                        graphs.append((graph.id, f"{name} · {table.name}" if several else name))
            if graphs:
                tables.append((f"From {project.name}", graphs))
                copied += [i for i, _name in graphs]
        self.list.show_graphs(tables, self._used, [i for i, _name in images], copied)
        self.list.setVisible(bool(tables))
        self.empty.setText(NO_MATCH if self.document.graphs or self.document.images else NO_GRAPHS)
        self.empty.setVisible(not tables)
        self.refresh_pictures()

    def refresh_pictures(self) -> None:
        if self.isVisible():
            self.pictures.ratio = self.devicePixelRatioF()
            self.pictures.want(self.list.graph_ids())

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt API)
        super().showEvent(event)
        self.refresh_pictures()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 (Qt API)
        self.pictures.stop()
        super().hideEvent(event)

    # --- what is selected ----------------------------------------------------------------

    def show_selection(
        self, panels: Sequence[Panel], name: str = "", image: ProjectImage | None = None
    ) -> None:
        """Show the place and size of one panel (whose graph or ``image`` is called
        ``name``), or what several can do."""
        one = len(panels) == 1
        self._panel = panels[0] if one else None
        self.title.setText(
            name if one else f"{len(panels)} panels selected" if panels else "Selected panel"
        )
        self.hint.setText(NOTHING_SELECTED)
        self.hint.setVisible(not panels)
        self.one.setVisible(one)
        self.several.setVisible(len(panels) > 1)
        self.actions_row.setVisible(bool(panels))
        for button in self._graph_buttons:
            button.setVisible(one and image is None)
        for button in self._image_buttons:
            button.setVisible(one and image is not None)
        self.sharpness.setVisible(one and image is not None)
        if one and image is not None:
            text, low = resolution_text(image, panels[0])
            self.sharpness.setText(f"⚠ {text}" if low else text)
        if self._panel is not None:
            self._filling = True
            for key in ("width", "height"):
                self.fields[key].setMinimum(self._panel.min_side)
            for key, field in self.fields.items():
                field.setValue(getattr(self._panel, key))
            self._filling = False

    def show_annotations(self, names: Sequence[str]) -> None:
        """Say which annotations are selected in place of panels."""
        self.show_selection(())
        one = len(names) == 1
        self.title.setText(names[0] if one else f"{len(names)} annotations selected")
        self.hint.setText(ONE_ANNOTATION if one else ANNOTATIONS)

    def show_letter(self, name: str, moved: bool) -> None:
        """Say that the letter of the panel called ``name`` is selected in place of panels."""
        self.show_selection(())
        self.title.setText(f"Letter of {name}")
        self.hint.setText(f"{ONE_LETTER} {LETTER_MOVED}" if moved else ONE_LETTER)

    def show_note(self, text: str) -> None:
        """Say ``text`` under the panel ("": nothing)."""
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _typed(self, key: str, value: float) -> None:
        if self._filling or self._panel is None:
            return
        changes: dict[str, float] = {key: value}
        if self._panel.image_id and key in ("width", "height"):  # it keeps its proportions
            aspect = self._panel.width / self._panel.height
            width, height = fitted(value if key == "width" else value * aspect, aspect)
            changes = {"width": width, "height": height}
        verb = "Move" if key in ("x", "y") else "Resize"
        self.changed.emit((replace(self._panel, **changes),), verb)  # type: ignore[arg-type]


def _heading(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    label.setMinimumWidth(20)  # a long name is cut off, it does not widen the panel
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label
