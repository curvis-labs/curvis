"""The widgets of the Plot window: the pictures of the graph types and the series picker
(docs/DESIGN.md, section 15).

- :class:`TypeGrid`: every graph type as a picture with its name, in sections. A type that
  is not available is gray; its reason is its tooltip, and stands next to the heading.
- :class:`SeriesPicker`: one line that says which series are drawn. It opens a list with a
  check box and the colour of each, *All* and *None*, and a search field for long lists.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QIcon,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.plot_types import SECTIONS, PlotType
from curvis.ui.dialogs import SPACING, secondary_label
from curvis.ui.resources import ICONS_DIR
from curvis.ui.theme import control_border, grid_line
from curvis.ui.toolbar_icons import PaletteIconEngine

PICTURE = QSize(64, 38)
TILE_WIDTH = 89
TILE_GAP = 6
TILES_PER_ROW = 5
TILE_PADDING = 5
SEARCH_FROM = 7
"""The list of series has a search field from this many on."""
LIST_ROWS = 8
SWATCH = 12


def type_picture(kind: PlotType) -> QIcon:
    """The picture of ``kind``, in the colours of the theme."""
    path = ICONS_DIR / "plot_types" / f"{kind.value}.svg"
    return QIcon(PaletteIconEngine(path.read_text(encoding="utf-8"), hover_highlighted=False))


class TypeTile(QAbstractButton):
    """One graph type: its picture with its name under it."""

    def __init__(self, kind: PlotType, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.setText(kind.label)
        self.setIcon(type_picture(kind))
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_problem(self, problem: str | None) -> None:
        self.setEnabled(problem is None)
        self.setToolTip(self.kind.about if problem is None else f"{problem}.")
        self.setAccessibleDescription(self.toolTip())

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        metrics = self.fontMetrics()
        width = max(TILE_WIDTH, metrics.horizontalAdvance(self.text()) + TILE_PADDING)
        return QSize(width, PICTURE.height() + metrics.height() + 3 * TILE_PADDING)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return self.sizeHint()

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 (Qt API)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt API)
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        chosen, enabled = self.isChecked(), self.isEnabled()
        role = QPalette.ColorRole
        highlight = palette.color(role.Highlight)
        painter.setBrush(palette.color(role.AlternateBase if chosen else role.Base))
        if chosen:
            painter.setPen(QPen(highlight, 2))
        elif enabled and self.underMouse():
            painter.setPen(QPen(control_border(palette), 1))
        else:
            painter.setPen(QPen(grid_line(palette), 1))
        inset = 1.0 if chosen else 0.5
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset), 4, 4)
        picture = QRect(QPoint((self.width() - PICTURE.width()) // 2, TILE_PADDING + 1), PICTURE)
        mode = QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled
        self.icon().paint(painter, picture, Qt.AlignmentFlag.AlignCenter, mode)
        group = QPalette.ColorGroup.Active if enabled else QPalette.ColorGroup.Disabled
        painter.setPen(palette.color(group, role.Text))
        name = self.rect().adjusted(0, picture.bottom() + 1, 0, -TILE_PADDING + 2)
        painter.drawText(name, Qt.AlignmentFlag.AlignCenter, self.text())
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(highlight, 1, Qt.PenStyle.DotLine))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(3.5, 3.5, -3.5, -3.5), 3, 3)


class ElidedLabel(QLabel):
    """A line of secondary text that is shortened with "…" where it does not fit; the
    tooltip has it in full."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = ""
        self.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def full_text(self) -> str:
        return self._full

    def _elide(self) -> None:
        metrics = self.fontMetrics()
        self.setText(metrics.elidedText(self._full, Qt.TextElideMode.ElideRight, self.width()))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return QSize(0, super().minimumSizeHint().height())

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._elide()
        return super().event(event)


def section_reason(problems: Mapping[PlotType, str | None], kinds: Sequence[PlotType]) -> str:
    """What the heading of a section says about its types that are not available: the reason
    they share, or each one's."""
    found = {k: p for k in kinds if (p := problems.get(k))}
    reasons = list(dict.fromkeys(found.values()))
    if len(found) == len(kinds):
        if len(reasons) == 1:
            return reasons[0]
        if all(r.startswith("Needs a ") for r in reasons):
            return "Needs " + " or ".join(r.removeprefix("Needs ") for r in reasons)
    return ", ".join(f"{k.label}: {r[0].lower()}{r[1:]}" for k, r in found.items())


class TypeGrid(QWidget):
    """The graph types in their sections. One is chosen at a time; the arrow keys move
    through those that are available, and choose them."""

    chosen = Signal(object)
    """The :class:`PlotType` the user chose."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tiles: dict[PlotType, TypeTile] = {}
        self.reasons: list[ElidedLabel] = []
        self._group = QButtonGroup(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING)
        for rows in (SECTIONS[:1], SECTIONS[1:2], SECTIONS[2:4], SECTIONS[4:]):
            row = QHBoxLayout()
            row.setSpacing(TILE_GAP)
            for i, (name, kinds) in enumerate(rows):
                last = i == len(rows) - 1
                row.addLayout(self._section(name, kinds, stretch=last), int(last))
            layout.addLayout(row)
        layout.addStretch(1)
        width = max(t.sizeHint().width() for t in self.tiles.values())
        for tile in self.tiles.values():
            tile.setFixedWidth(width)
        self._group.buttonClicked.connect(self._on_clicked)

    def _section(self, name: str, kinds: Sequence[PlotType], stretch: bool) -> QVBoxLayout:
        section = QVBoxLayout()
        section.setSpacing(2)
        heading = QHBoxLayout()
        heading.setSpacing(SPACING)
        title = QLabel(name)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        reason = ElidedLabel()
        self.reasons.append(reason)
        heading.addWidget(title)
        heading.addWidget(reason, 1)
        section.addLayout(heading)
        tiles = QGridLayout()
        tiles.setSpacing(TILE_GAP)
        for i, kind in enumerate(kinds):
            tile = TypeTile(kind, self)
            tile.setAccessibleName(f"{name}: {kind.label}")
            tile.installEventFilter(self)
            self.tiles[kind] = tile
            self._group.addButton(tile)
            tiles.addWidget(tile, *divmod(i, TILES_PER_ROW))
        if stretch:
            tiles.setColumnStretch(TILES_PER_ROW, 1)
        section.addLayout(tiles)
        return section

    def set_problems(self, problems: Mapping[PlotType, str | None]) -> None:
        for kind, tile in self.tiles.items():
            tile.set_problem(problems.get(kind))
        for label, (_name, kinds) in zip(self.reasons, SECTIONS, strict=True):
            label.set_full_text(section_reason(problems, kinds))

    def kind(self) -> PlotType | None:
        button = self._group.checkedButton()
        return button.kind if isinstance(button, TypeTile) else None

    def set_kind(self, kind: PlotType | None) -> None:
        if kind is not None:
            self.tiles[kind].setChecked(True)

    def choose(self, kind: PlotType) -> None:
        """Choose ``kind`` as a click does."""
        self.tiles[kind].click()

    def _on_clicked(self, button: QAbstractButton) -> None:
        if isinstance(button, TypeTile):
            self.chosen.emit(button.kind)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            step = {
                Qt.Key.Key_Left: (-1, False),
                Qt.Key.Key_Right: (1, False),
                Qt.Key.Key_Up: (-1, True),
                Qt.Key.Key_Down: (1, True),
            }.get(Qt.Key(event.key()))
            if step is not None and isinstance(watched, TypeTile):
                self._move(watched, *step)
                return True
        return super().eventFilter(watched, event)

    def _move(self, tile: TypeTile, by: int, rows: bool) -> None:
        """Choose the next available type in reading order, or the nearest one in the next
        row that has one."""
        usable = [t for t in self.tiles.values() if t.isEnabled()]
        if rows:
            ahead = [t for t in usable if (t.y() - tile.y()) * by > 0]
            if not ahead:
                return
            y = min((t.y() for t in ahead), key=lambda y: abs(y - tile.y()))
            found = min(
                (t for t in ahead if t.y() == y),
                key=lambda t: abs(t.x() - tile.x()),
            )
        else:
            found = usable[(usable.index(tile) + by) % len(usable)]
        if found is not tile:
            found.setFocus(Qt.FocusReason.OtherFocusReason)
            found.click()


def color_swatch(color: str | None) -> QIcon:
    """A square of ``color`` (None: empty, for a series that is not drawn)."""
    pixmap = QPixmap(SWATCH, SWATCH)
    pixmap.fill(QColor(color) if color else QColor(Qt.GlobalColor.transparent))
    return QIcon(pixmap)


def summary(names: Mapping[str, str], ticked: Sequence[str]) -> str:
    """The line of the series picker."""
    if not ticked:
        return "None"
    if len(ticked) < len(names):
        return f"{len(ticked)} of {len(names)}: " + ", ".join(names[s] for s in ticked)
    return names[ticked[0]] if len(names) == 1 else f"All {len(names)} series"


class SeriesPicker(QComboBox):
    """Which series are drawn, on one line; it opens their list."""

    changed = Signal()
    """The user ticked or unticked series."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._names: dict[str, str] = {}
        self._ticked: set[str] = set()
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(10)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.popup = SeriesPopup(self)

    def set_series(self, names: Mapping[str, str], ticked: Sequence[str]) -> None:
        self._names = dict(names)
        self._ticked = {s for s in names if s in ticked}
        self.popup.fill(self._names)
        self._show()

    def set_colors(self, colors: Mapping[str, str]) -> None:
        """The colours of the series that are drawn."""
        self.popup.set_colors(colors)

    def ticked(self) -> tuple[str, ...]:
        """The ticked series, in the order of the table."""
        return tuple(s for s in self._names if s in self._ticked)

    def tick(self, sources: Sequence[str], on: bool) -> None:
        """Tick or untick ``sources``, as the user does."""
        before = set(self._ticked)
        if on:
            self._ticked |= set(sources)
        else:
            self._ticked -= set(sources)
        if self._ticked != before:
            self._show()
            self.changed.emit()

    def _show(self) -> None:
        text = summary(self._names, self.ticked())
        self.clear()
        self.addItem(text)
        self.setToolTip(text if len(self.ticked()) < len(self._names) else "")
        self.popup.set_ticked(self._ticked)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        room = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxEditField,
            self,
        )
        text = self.fontMetrics().elidedText(
            self.currentText(), Qt.TextElideMode.ElideRight, room.width() - 4
        )
        option.currentText = text
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)

    def showPopup(self) -> None:  # noqa: N802 (Qt API)
        self.popup.open_under(self)

    def hidePopup(self) -> None:  # noqa: N802 (Qt API)
        self.popup.hide()
        super().hidePopup()


class SeriesPopup(QFrame):
    """The list of a :class:`SeriesPicker`."""

    def __init__(self, picker: SeriesPicker) -> None:
        super().__init__(picker, Qt.WindowType.Popup)
        self._picker = picker
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a series")
        self.search.setAccessibleName("Find a series")
        self.search.setClearButtonEnabled(True)
        self.all_button = QPushButton("&All")
        self.none_button = QPushButton("&None")
        self.list = QListWidget()
        self.list.setAccessibleName("Series to plot")
        self.list.setIconSize(QSize(SWATCH, SWATCH))
        self.list.setUniformItemSizes(True)
        self.nothing = secondary_label("No series has this name.")
        top = QGridLayout()
        top.setSpacing(SPACING // 2)
        top.addWidget(self.search, 0, 0)
        top.addWidget(self.all_button, 0, 1)
        top.addWidget(self.none_button, 0, 2)
        top.setColumnStretch(0, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(SPACING // 2)
        layout.addLayout(top)
        layout.addWidget(self.nothing)
        layout.addWidget(self.list, 1)
        self.search.textChanged.connect(lambda _t: self._filter())
        self.all_button.clicked.connect(lambda: self._picker.tick(self.listed(), True))
        self.none_button.clicked.connect(lambda: self._picker.tick(self.listed(), False))
        self.list.itemClicked.connect(self._flip)
        for widget in (self.search, self.list):
            widget.installEventFilter(self)

    def fill(self, names: Mapping[str, str]) -> None:
        current = [self._source(i) for i in self._items()]
        if current == list(names) and [i.text() for i in self._items()] == list(names.values()):
            return
        self.list.clear()
        for source, name in names.items():
            item = QListWidgetItem(color_swatch(None), name)
            item.setData(Qt.ItemDataRole.UserRole, source)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(item)
        many = len(names) >= SEARCH_FROM
        self.search.setVisible(many)
        self.search.clear()
        self._filter()

    def set_ticked(self, ticked: set[str]) -> None:
        for item in self._items():
            on = self._source(item) in ticked
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def set_colors(self, colors: Mapping[str, str]) -> None:
        for item in self._items():
            item.setIcon(color_swatch(colors.get(self._source(item))))

    def listed(self) -> list[str]:
        """The series that the search leaves in the list: *All* and *None* are for them."""
        return [self._source(i) for i in self._items() if not i.isHidden()]

    def open_under(self, widget: QWidget) -> None:
        self.search.clear()
        rows = min(max(self.list.count(), 2), LIST_ROWS)
        self.list.setFixedHeight(rows * max(self.list.sizeHintForRow(0), SWATCH + 4) + 6)
        self.adjustSize()
        width = max(widget.width(), self.sizeHint().width())
        self.resize(width, self.sizeHint().height())
        at = widget.mapToGlobal(QPoint(0, widget.height()))
        screen = widget.screen().availableGeometry()
        if at.y() + self.height() > screen.bottom():
            at.setY(widget.mapToGlobal(QPoint(0, 0)).y() - self.height())
        at.setX(max(screen.left(), min(at.x(), screen.right() - self.width())))
        self.move(at)
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(0)
        self.show()
        (self.search if self.search.isVisibleTo(self) else self.list).setFocus()

    def _items(self) -> list[QListWidgetItem]:
        return [self.list.item(row) for row in range(self.list.count())]

    @staticmethod
    def _source(item: QListWidgetItem) -> str:
        return str(item.data(Qt.ItemDataRole.UserRole))

    def _flip(self, item: QListWidgetItem) -> None:
        self._picker.tick([self._source(item)], item.checkState() is not Qt.CheckState.Checked)

    def _filter(self) -> None:
        text = self.search.text().strip().casefold()
        first = -1
        for row, item in enumerate(self._items()):
            hidden = text not in item.text().casefold()
            item.setHidden(hidden)
            if not hidden and first < 0:
                first = row
        self.nothing.setVisible(first < 0 and self.list.count() > 0)
        current = self.list.currentItem()
        if first >= 0 and (current is None or current.isHidden()):
            self.list.setCurrentRow(first)
        self.all_button.setEnabled(first >= 0)
        self.none_button.setEnabled(first >= 0)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if watched is self.search and key == Qt.Key.Key_Down:
                self.list.setFocus()
                return True
            item = self.list.currentItem()
            if watched is self.list and key == Qt.Key.Key_Space and item is not None:
                self._flip(item)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.hide()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)
