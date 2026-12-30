"""Small widgets of the plate and its dialogs: a row of buttons with one choice, the list of
concentration units, and the preview of filled wells."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from PySide6.QtCore import QRect, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from curvis.data.plate import UNIT_GROUPS, Plate, Well
from curvis.data.plate_fill import Block
from curvis.ui.plate.colors import plate_colors
from curvis.ui.plate.view import LETTERS, content_text, detail_text
from curvis.ui.theme import grid_line

OTHER = "Other…"


class Choice(QWidget):
    """Buttons beside each other, of which one is pressed (or none, for a mixed selection).
    The arrow keys move between them."""

    chosen = Signal(str)
    """The user pressed the button with this value."""

    def __init__(
        self, name: str, options: Sequence[tuple[str, str]], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setAccessibleName(name)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        for value, text in options:
            button = QPushButton(text, self)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setAccessibleDescription(name)
            button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _on=False, v=value: self.chosen.emit(v))
            self.group.addButton(button)
            self.buttons[value] = button
            row.addWidget(button)
        row.addStretch(1)

    @property
    def value(self) -> str:
        """The pressed one, or an empty text."""
        return next((v for v, b in self.buttons.items() if b.isChecked()), "")

    def set_value(self, value: str) -> None:
        """Press the button of ``value`` (none for a value that has no button)."""
        self.group.setExclusive(False)
        for v, button in self.buttons.items():
            button.setChecked(v == value)
        self.group.setExclusive(True)


class UnitCombo(QComboBox):
    """The concentration units, and *Other…*, for which the owner asks (``other_requested``)."""

    picked = Signal(str)
    """The user chose this unit, another one than before."""
    other_requested = Signal()

    def __init__(self, unit: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._unit = ""
        self.set_unit(unit)
        self.activated.connect(self._on_activated)

    @property
    def unit(self) -> str:
        return self._unit

    def set_unit(self, unit: str) -> None:
        """Show ``unit``, which may be one the list does not have."""
        if unit == self._unit and self.currentText() == unit:
            return
        with QSignalBlocker(self):
            self.clear()
            known = False
            for n, (_kind, units) in enumerate(UNIT_GROUPS):
                if n:
                    self.insertSeparator(self.count())
                self.addItems([name for name, _size in units])
                known = known or any(name == unit for name, _size in units)
            self.insertSeparator(self.count())
            if not known:
                self.addItem(unit)
            self.addItem(OTHER)
            self._unit = unit
            self.setCurrentIndex(self.findText(unit))

    def _on_activated(self, _index: int) -> None:
        text = self.currentText()
        with QSignalBlocker(self):
            self.setCurrentIndex(self.findText(self._unit))
        if text == OTHER:
            self.other_requested.emit()
        elif text != self._unit:
            self.picked.emit(text)


class Preview(QWidget):
    """The selected wells as they will be."""

    def __init__(self, plate: Plate, block: Block, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._plate, self._block = plate, block
        self._changes: Mapping[int, Well] = {}
        self.setAccessibleName("Preview")

    def set_changes(self, changes: Mapping[int, Well]) -> None:
        self._changes = changes
        names = [f"{self._plate.well_name(i)}: {self._text(w)}" for i, w in changes.items()]
        self.setAccessibleDescription("; ".join(names))
        self.update()

    def _text(self, well: Well) -> str:
        detail = detail_text(well, self._plate.unit)
        return " ".join(t for t in (content_text(well), detail) if t)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return QSize(300, 210)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return QSize(220, 150)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        palette, block, plate = self.palette(), self._block, self._plate
        colors = plate_colors(palette)
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Base))
        font = QFont(self.font())
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() * 0.8)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        width, height = self.width() - 1, self.height() - 1
        elide, center = Qt.TextElideMode.ElideRight, Qt.AlignmentFlag.AlignCenter
        for i in block.wells(plate):
            row, column = plate.position(i)
            r, c = row - block.top, column - block.left
            x, y = c * width // block.width, r * height // block.height
            rect = QRect(
                x,
                y,
                (c + 1) * width // block.width - x,
                (r + 1) * height // block.height - y,
            )
            well = self._changes.get(i)
            if well is not None:
                painter.fillRect(rect, colors.fills[well.role])
                painter.setPen(colors.text)
                first = " ".join(t for t in (LETTERS.get(well.role, ""), content_text(well)) if t)
                lines = [t for t in (first, detail_text(well, plate.unit)) if t]
                if rect.height() < 2 * metrics.height():
                    lines = lines[:1]
                if rect.height() >= metrics.height() - 2:
                    text = "\n".join(metrics.elidedText(t, elide, rect.width() - 4) for t in lines)
                    painter.drawText(rect, center, text)
            painter.setPen(grid_line(palette))
            painter.drawRect(rect)
        painter.end()


def ask_with(combo: UnitCombo, ask: Callable[[], str | None]) -> None:
    """Show the unit that ``ask`` returns when *Other…* is chosen."""

    def other() -> None:
        unit = ask()
        if unit:
            combo.set_unit(unit)

    combo.picked.connect(combo.set_unit)
    combo.other_requested.connect(other)
