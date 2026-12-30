"""The wells of a plate: what is in them and their readings, drawn as the plate lies on the
bench. The view only shows a :class:`~curvis.data.plate.Plate`, keeps the selection (always
one block) and asks for changes with its signals; its owner runs the commands.

Keys: the arrows move, with Shift they select; Ctrl+A selects all; Enter, F2 or a digit
types a reading, Enter then goes one well down and Tab one to the right; Delete clears.
Outside a field Tab leaves the plate for the fields under it.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFocusEvent,
    QFont,
    QFontMetrics,
    QHelpEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
)
from PySide6.QtWidgets import QAbstractScrollArea, QLineEdit, QSizePolicy, QToolTip, QWidget

from curvis.data.plate import Plate, Well, WellRole
from curvis.data.plate_fill import Block, parse_reading
from curvis.ui.plate.colors import PlateColors, plate_colors
from curvis.ui.table.format import fitted_number_text, number_text
from curvis.ui.theme import grid_line

LETTERS = {WellRole.STANDARD: "S", WellRole.CONTROL: "C", WellRole.BLANK: "B"}
SHORT_PROBLEMS = {"No concentration": "No conc."}
PAD = 4
MAX_COLUMN = 130
SMALL_PLATE = 96
"""Plates with more wells have room for one line of text per well."""

_ELIDE = Qt.TextElideMode.ElideRight
_LEFT_TOP = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
_K = Qt.Key
_ARROWS = {_K.Key_Up: (-1, 0), _K.Key_Down: (1, 0), _K.Key_Left: (0, -1), _K.Key_Right: (0, 1)}
_CENTER = Qt.AlignmentFlag.AlignCenter
_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def value_text(value: float, max_chars: int = 7) -> str:
    """A concentration, factor or reading, short enough for a well."""
    return fitted_number_text(value, max_chars)


def reading_decimals(plate: Plate) -> int:
    """How many decimals the readings are shown with: as many as they have, up to 3 (more
    when all are small), so that they line up."""
    values = [y for y in plate.readings if y is not None]
    top = max((abs(y) for y in values), default=0.0)
    most = 3 if top >= 0.1 or top == 0 else 3 - math.floor(math.log10(top))
    found = 0
    for y in values:
        if y.is_integer():
            continue
        text = f"{y:.{most}f}".rstrip("0")
        found = max(found, len(text) - text.index(".") - 1)
        if found == most:
            break
    return found


def reading_text(value: float, decimals: int, max_chars: int = 7) -> str:
    text = f"{value:.{decimals}f}"
    return text if len(text) <= max_chars else fitted_number_text(value, max_chars)


def detail_text(well: Well, unit: str) -> str:
    """The last line of a sample or control: its concentration and dilution factor."""
    if not well.role.is_named:
        return ""
    parts = []
    if well.concentration is not None:
        parts.append(f"{value_text(well.concentration)} {unit}")
    if well.dilution is None:
        parts.append("No DF")
    elif well.dilution != 1:
        parts.append(f"DF {value_text(well.dilution)}")
    return " · ".join(parts)


def content_text(well: Well) -> str:
    """The name of a sample or control, or the concentration of a standard."""
    if well.role is WellRole.STANDARD:
        return "" if well.concentration is None else value_text(well.concentration)
    return well.name


def short_text(well: Well) -> str:
    """One line for a well of a 384-well plate: "S1000", "12" (Sample 12), "C high"."""
    letter = LETTERS.get(well.role, "")
    if well.role is WellRole.STANDARD:
        value = well.concentration
        return letter if value is None else letter + value_text(value, 5)
    words = well.name.split()
    return " ".join([letter, words[-1]] if letter and words else words[-1:] or [letter])


def well_text(plate: Plate, i: int) -> str:
    """Everything about a well, for its tooltip and for screen readers."""
    well, y = plate.wells[i], plate.readings[i]
    lines = [plate.well_name(i)]
    if well.role is not WellRole.EMPTY:
        lines[0] += f": {well.role.label}"
        if well.name:
            lines[0] += f", {well.name}"
    if well.concentration is not None:
        lines.append(f"Concentration: {number_text(well.concentration)} {plate.unit}")
    if well.role.is_named:
        factor = "none" if well.dilution is None else number_text(well.dilution)
        lines.append(f"Dilution factor: {factor}")
    if y is not None:
        lines.append(f"Reading: {number_text(y)}" + (" (left out)" if i in plate.left_out else ""))
    if problem := plate.problems.get(i):
        lines.append(f"{problem}, so it is not in the table")
    return "\n".join(lines)


class ReadingEditor(QLineEdit):
    """The field over a well. ``finished`` sends its text and where to go: rows, columns."""

    finished = Signal(str, int, int)
    canceled = Signal()

    def __init__(self, parent: QWidget, rect: QRect, text: str) -> None:
        super().__init__(text, parent)
        self.setObjectName("readingEditor")
        self.setAccessibleName("Reading")
        self.setFrame(False)
        self.setStyleSheet(
            "QLineEdit#readingEditor { border: 2px solid palette(highlight);"
            " background: palette(base); color: palette(text); padding: 0 2px; }"
        )
        self.setAlignment(_RIGHT)
        self.setGeometry(rect)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            step = {
                _K.Key_Tab: (0, 1),
                _K.Key_Backtab: (0, -1),
                _K.Key_Return: (1, 0),
                _K.Key_Enter: (1, 0),
            }.get(_K(event.key()))
            if step is not None:
                self.finished.emit(self.text(), *step)
                return True
            if event.key() == _K.Key_Escape:
                self.canceled.emit()
                return True
        return super().event(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 (Qt API)
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.finished.emit(self.text(), 0, 0)


class PlateView(QAbstractScrollArea):
    selection_changed = Signal()
    reading_typed = Signal(int, object)
    """A new reading for a well: a number, or None for an empty one."""
    refused = Signal(str)
    """Why what was typed is not a reading."""
    clear_requested = Signal()
    copy_requested = Signal()
    paste_requested = Signal()
    menu_requested = Signal(QPoint)

    def __init__(self, plate: Plate, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("plateView")
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.viewport().setMouseTracking(False)
        self.setAccessibleName("Plate")
        self.plate = plate
        self._decimals = reading_decimals(plate)
        self.by_reading = False
        """Whether the wells are coloured by their reading, not by their role."""
        self.anchor = (0, 0)
        self.current = (0, 0)
        self.editor: ReadingEditor | None = None
        self._editing = 0
        self._describe()

    # --- plate and selection -----------------------------------------------------------

    def set_plate(self, plate: Plate) -> None:
        if plate is self.plate:
            return
        resized = plate.size != self.plate.size
        self.plate = plate
        self._decimals = reading_decimals(plate)
        if resized:
            self.close_editor()
            self.anchor = self.current = (0, 0)
            self.updateGeometry()
            self._update_bars()
        self._describe()
        self.viewport().update()

    def show_readings(self, on: bool) -> None:
        self.by_reading = on
        self.viewport().update()

    @property
    def block(self) -> Block:
        """The selected wells."""
        (r0, c0), (r1, c1) = self.anchor, self.current
        return Block(min(r0, r1), min(c0, c1), max(r0, r1), max(c0, c1))

    @property
    def current_well(self) -> int:
        return self.plate.index(*self.anchor)

    def select(self, anchor: tuple[int, int], current: tuple[int, int] | None = None) -> None:
        """Select the block from ``anchor`` (the current well) to ``current``."""
        rows, columns = self.plate.rows, self.plate.columns

        def inside(at: tuple[int, int]) -> tuple[int, int]:
            return min(max(at[0], 0), rows - 1), min(max(at[1], 0), columns - 1)

        self.anchor, self.current = inside(anchor), inside(anchor if current is None else current)
        self._scroll_to(self.current)
        self._describe()
        self.viewport().update()
        self.selection_changed.emit()

    def select_all(self) -> None:
        self.select((0, 0), (self.plate.rows - 1, self.plate.columns - 1))

    def _describe(self) -> None:
        self.setAccessibleDescription(
            f"{self.block.label(self.plate)} selected. {well_text(self.plate, self.current_well)}"
        )

    # --- geometry ----------------------------------------------------------------------

    @property
    def one_line(self) -> bool:
        return self.plate.size > SMALL_PLATE

    def _font(self, scale: float, bold: bool = False) -> QFont:
        font = QFont(self.font())
        size = font.pointSizeF()
        if size > 0:
            font.setPointSizeF(size * scale)
        else:
            font.setPixelSize(max(round(font.pixelSize() * scale), 6))
        font.setBold(bold)
        return font

    @property
    def _small(self) -> QFont:
        return self._font(0.77 if self.one_line else 0.85)

    @property
    def row_height(self) -> int:
        small = QFontMetrics(self._small).height()
        return small + 8 if self.one_line else self.fontMetrics().height() + 2 * small + 4

    @property
    def header_size(self) -> tuple[int, int]:
        """(width of the row letters, height of the column numbers)."""
        metrics = self.fontMetrics()
        return metrics.horizontalAdvance("M") + 14, metrics.height() + 6

    def _least_width(self) -> int:
        small = QFontMetrics(self._small)
        if self.one_line:
            return small.horizontalAdvance("S1000") + 4
        wide = self.fontMetrics().horizontalAdvance("0.0000") + small.horizontalAdvance("S")
        return max(wide, small.horizontalAdvance("Sample 88")) + 2 * PAD

    @property
    def column_width(self) -> int:
        room = self.viewport().width() - self.header_size[0] - 1
        return min(max(room // self.plate.columns, self._least_width()), MAX_COLUMN)

    def _content(self, column_width: int) -> QSize:
        left, top = self.header_size
        return QSize(
            left + column_width * self.plate.columns + 1,
            top + self.row_height * self.plate.rows + 1,
        )

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        size = self._content(self._least_width())
        bar = self.horizontalScrollBar()
        # Room for the scroll bar, so that it does not hide the last row.
        extra = bar.sizeHint().height() if self.width() < size.width() else 0
        return size + QSize(0, extra)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        left, top = self.header_size
        return QSize(left + 3 * self._least_width(), top + 2 * self.row_height)

    def _offset(self) -> QPoint:
        return QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())

    def well_rect(self, row: int, column: int) -> QRect:
        """Where a well is drawn, in the viewport."""
        left, top = self.header_size
        w, h = self.column_width, self.row_height
        return QRect(left + column * w, top + row * h, w, h).translated(-self._offset())

    def _position_at(self, pos: QPoint) -> tuple[int, int]:
        """The row and column under ``pos``; -1 on the letters or numbers."""
        left, top = self.header_size
        offset = self._offset()
        row = -1 if pos.y() < top else (pos.y() + offset.y() - top) // self.row_height
        column = -1 if pos.x() < left else (pos.x() + offset.x() - left) // self.column_width
        return row, column

    def _update_bars(self) -> None:
        size, port = self._content(self.column_width), self.viewport().size()
        for bar, whole, page, step in (
            (self.horizontalScrollBar(), size.width(), port.width(), self.column_width),
            (self.verticalScrollBar(), size.height(), port.height(), self.row_height),
        ):
            bar.setRange(0, max(whole - page, 0))
            bar.setPageStep(page)
            bar.setSingleStep(step)

    def _scroll_to(self, at: tuple[int, int]) -> None:
        rect, (left, top) = self.well_rect(*at), self.header_size
        for bar, start, end, low, high in (
            (self.horizontalScrollBar(), rect.left(), rect.right(), left, self.viewport().width()),
            (self.verticalScrollBar(), rect.top(), rect.bottom(), top, self.viewport().height()),
        ):
            if start < low:
                bar.setValue(bar.value() + start - low)
            elif end >= high:
                bar.setValue(bar.value() + end - high + 2)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._update_bars()
        self.updateGeometry()
        if self.editor is not None:
            self.editor.setGeometry(self.well_rect(*self.plate.position(self._editing)))

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802 (Qt API)
        if self.editor is not None:
            self.editor.setGeometry(self.well_rect(*self.plate.position(self._editing)))
        self.viewport().update()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt API)
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.updateGeometry()
            self._update_bars()

    # --- painting ------------------------------------------------------------------------

    def reading_range(self) -> tuple[float, float] | None:
        """The lowest and highest reading that count, or None."""
        plate = self.plate
        values = [
            y for i, y in enumerate(plate.readings) if y is not None and i not in plate.left_out
        ]
        return (min(values), max(values)) if values else None

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self.viewport())
        palette, plate = self.palette(), self.plate
        colors = plate_colors(palette)
        painter.fillRect(event.rect(), palette.color(QPalette.ColorRole.Window))
        w, h = self.column_width, self.row_height
        first = self.well_rect(0, 0)
        wells = QRect(first.topLeft(), QSize(w * plate.columns, h * plate.rows))
        painter.fillRect(wells, palette.color(QPalette.ColorRole.Base))
        span = self.reading_range() if self.by_reading else None
        small, letter_font, struck = self._small, self._font(0.77, bold=True), QFont(self.font())
        struck.setStrikeOut(True)
        struck.setItalic(True)
        block = self.block
        for i in range(plate.size):
            row, column = plate.position(i)
            rect = QRect(first.left() + column * w, first.top() + row * h, w, h)
            if not rect.intersects(event.rect()):
                continue
            selected = block.top <= row <= block.bottom and block.left <= column <= block.right
            fill = self._fill(colors, i, span)
            if fill is not None:
                painter.fillRect(rect, fill)
            if selected and block.n > 1:
                painter.fillRect(rect, colors.selected)
            self._paint_well(painter, colors, i, rect, fill, (small, letter_font, struck))
        painter.setPen(grid_line(palette))
        for column in range(plate.columns + 1):
            x = wells.left() + column * w - (1 if column else 0)
            painter.drawLine(x, wells.top(), x, wells.bottom())
        for row in range(plate.rows + 1):
            y = wells.top() + row * h - (1 if row else 0)
            painter.drawLine(wells.left(), y, wells.right(), y)
        self._paint_outlines(painter, colors)
        self._paint_headers(painter)
        painter.end()

    def _fill(self, colors: PlateColors, i: int, span: tuple[float, float] | None) -> QColor | None:
        if not self.by_reading:
            return colors.fills.get(self.plate.wells[i].role)
        y = self.plate.readings[i]
        if span is None or y is None or i in self.plate.left_out:
            return None
        low, high = span
        return colors.reading((y - low) / (high - low) if high > low else 0.0)

    def _paint_well(
        self,
        painter: QPainter,
        colors: PlateColors,
        i: int,
        rect: QRect,
        fill: QColor | None,
        fonts: tuple[QFont, QFont, QFont],
    ) -> None:
        plate = self.plate
        well, y, out = plate.wells[i], plate.readings[i], i in plate.left_out
        if well.role is WellRole.EMPTY and y is None:
            return
        palette = self.palette()
        plain = palette.color(QPalette.ColorRole.Text)
        text = plain if fill is None else colors.on(fill) if self.by_reading else colors.text
        problem = plate.problems.get(i)
        # On a reading's colour, the text colour is the only one that is always readable.
        error = palette.color(QPalette.ColorRole.BrightText) if fill is None else colors.error
        if self.by_reading and fill is not None:
            error = text
        small, letter_font, struck = fonts
        painter.setPen(text)
        metrics = QFontMetrics(small)
        inner = rect.adjusted(PAD, 1, -PAD - 1, -2)
        if self.one_line:
            painter.setFont(small)
            if self.by_reading:
                label = "" if y is None else reading_text(y, self._decimals, 5)
            else:
                label = short_text(well)
                if problem:
                    painter.setPen(error)
                    label = "⚠"
            painter.drawText(rect, _CENTER, metrics.elidedText(label, _ELIDE, rect.width() - 2))
        else:
            if letter := LETTERS.get(well.role):
                painter.setFont(letter_font)
                painter.drawText(inner, _LEFT_TOP, letter)
            line = self.fontMetrics().height()
            if y is not None:
                painter.setFont(struck if out else self.font())
                room = inner.width() - (metrics.horizontalAdvance("S") + 2 if letter else 0)
                chars = room // max(self.fontMetrics().horizontalAdvance("0"), 1)
                painter.drawText(
                    QRect(inner.left(), inner.top(), inner.width(), line),
                    _RIGHT,
                    reading_text(y, self._decimals, min(chars, 7)),
                )
            painter.setFont(small)
            second = QRect(inner.left(), inner.top() + line, inner.width(), metrics.height())
            if problem:
                painter.setPen(error)
                label = f"⚠ {SHORT_PROBLEMS.get(problem, problem)}"
            else:
                label = content_text(well)
            painter.drawText(second, _LEFT, metrics.elidedText(label, _ELIDE, second.width()))
            painter.setPen(text)
            detail = detail_text(well, plate.unit)
            if detail:
                third = second.translated(0, metrics.height())
                painter.drawText(third, _LEFT, metrics.elidedText(detail, _ELIDE, third.width()))
        if out:
            line_color = QColor(text)
            line_color.setAlphaF(0.55)
            painter.setPen(line_color)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.drawLine(rect.topLeft(), rect.bottomRight())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _paint_outlines(self, painter: QPainter, colors: PlateColors) -> None:
        plate = self.plate
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for i in plate.replicates(self.current_well):
            if i == self.current_well:
                continue
            fill = None if self.by_reading else colors.fills.get(plate.wells[i].role)
            pen = QPen(self.palette().color(QPalette.ColorRole.Text))
            if fill is not None:
                pen.setColor(colors.text)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawRect(self.well_rect(*plate.position(i)).adjusted(2, 2, -4, -4))
        pen = QPen(colors.current, 3)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)
        painter.drawRect(self.well_rect(*self.anchor).adjusted(1, 1, -3, -3))

    def _paint_headers(self, painter: QPainter) -> None:
        """The column numbers and row letters; they stay in place when the wells scroll."""
        palette, plate = self.palette(), self.plate
        left, top = self.header_size
        port, block = self.viewport().rect(), self.block
        first = self.well_rect(0, 0)
        w, h = self.column_width, self.row_height
        right = min(first.left() + w * plate.columns, port.right() + 1)
        bottom = min(first.top() + h * plate.rows, port.bottom() + 1)
        painter.save()
        painter.fillRect(0, 0, right, top, palette.color(QPalette.ColorRole.Button))
        painter.fillRect(0, 0, left, bottom, palette.color(QPalette.ColorRole.Button))
        text, line = palette.color(QPalette.ColorRole.ButtonText), grid_line(palette)
        bold = QFont(self.font())
        bold.setBold(True)
        painter.setClipRect(QRect(left, 0, right - left, top))
        for column in range(plate.columns):
            rect = QRect(first.left() + column * w, 0, w, top)
            painter.setFont(bold if block.left <= column <= block.right else self.font())
            painter.setPen(text)
            painter.drawText(rect, _CENTER, str(column + 1))
            painter.setPen(line)
            painter.drawLine(rect.topRight(), rect.bottomRight())
        painter.setClipRect(QRect(0, top, left, bottom - top))
        for row in range(plate.rows):
            rect = QRect(0, first.top() + row * h, left, h)
            painter.setFont(bold if block.top <= row <= block.bottom else self.font())
            painter.setPen(text)
            painter.drawText(rect, _CENTER, chr(ord("A") + row))
            painter.setPen(line)
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.restore()
        painter.setPen(line)
        painter.drawLine(0, top - 1, right - 1, top - 1)
        painter.drawLine(left - 1, 0, left - 1, bottom - 1)

    # --- mouse -----------------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        row, column = self._position_at(event.position().toPoint())
        plate = self.plate
        if row >= plate.rows or column >= plate.columns:
            return
        if event.button() == Qt.MouseButton.RightButton:
            block = self.block
            if block.top <= row <= block.bottom and block.left <= column <= block.right:
                return  # its menu is for the whole selection
        extend = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        last = (plate.rows - 1, plate.columns - 1)
        if row < 0 and column < 0:
            self.select_all()
        elif row < 0:
            self.select((0, self.anchor[1] if extend else column), (last[0], column))
        elif column < 0:
            self.select((self.anchor[0] if extend else row, 0), (row, last[1]))
        else:
            self.select(self.anchor if extend else (row, column), (row, column))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.buttons() & Qt.MouseButton.LeftButton:
            at = self._position_at(event.position().toPoint())
            at = (
                min(max(at[0], 0), self.plate.rows - 1),
                min(max(at[1], 0), self.plate.columns - 1),
            )
            if at != self.current:
                self.select(self.anchor, at)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        row, column = self._position_at(event.position().toPoint())
        if 0 <= row < self.plate.rows and 0 <= column < self.plate.columns:
            self.edit_reading()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 (Qt API)
        self.menu_requested.emit(event.globalPos())

    def viewportEvent(self, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            row, column = self._position_at(event.pos())
            if 0 <= row < self.plate.rows and 0 <= column < self.plate.columns:
                text = well_text(self.plate, self.plate.index(row, column))
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    # --- keys and typing ---------------------------------------------------------------------

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        key, modifiers = event.key(), event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        shift = modifiers == Qt.KeyboardModifier.ShiftModifier
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        rows, columns = self.plate.rows, self.plate.columns
        if key in _ARROWS and (shift or not modifiers):
            d_row, d_column = _ARROWS[_K(key)]
            at = self.current if shift else self.anchor
            to = (at[0] + d_row, at[1] + d_column)
            self.select(self.anchor if shift else to, to)
        elif event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all()
        elif event.matches(QKeySequence.StandardKey.Copy):
            self.copy_requested.emit()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.paste_requested.emit()
        elif key in (_K.Key_Home, _K.Key_End):
            row = self.current[0] if not control else 0 if key == _K.Key_Home else rows - 1
            to = (row, 0 if key == _K.Key_Home else columns - 1)
            extend = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
            self.select(self.anchor if extend else to, to)
        elif key in (_K.Key_Delete, _K.Key_Backspace) and not modifiers:
            self.clear_requested.emit()
        elif key in (_K.Key_Return, _K.Key_Enter, _K.Key_F2) and not modifiers:
            self.edit_reading()
        elif event.text() and event.text() in "0123456789.,-+" and not control:
            self.edit_reading(event.text())
        else:
            super().keyPressEvent(event)

    def edit_reading(self, typed: str | None = None) -> ReadingEditor:
        """Open the field over the current well, with ``typed`` in place of its reading."""
        self.close_editor()
        self._editing = i = self.current_well
        self.select(self.anchor)
        y = self.plate.readings[i]
        text = typed if typed is not None else "" if y is None else number_text(y)
        rect = self.well_rect(*self.anchor)
        rect.setHeight(min(rect.height(), self.fontMetrics().height() + 8))
        editor = ReadingEditor(self.viewport(), rect, text)
        self.editor = editor
        editor.finished.connect(self._on_typed)
        editor.canceled.connect(lambda: self.close_editor(focus=True))
        if typed is None:
            editor.selectAll()
        editor.show()
        editor.setFocus()
        return editor

    def close_editor(self, *, focus: bool = False) -> None:
        editor, self.editor = self.editor, None
        if editor is not None:
            editor.blockSignals(True)
            if focus:
                self.setFocus()
            editor.hide()
            editor.deleteLater()

    def _on_typed(self, text: str, d_row: int, d_column: int) -> None:
        value = parse_reading(text)
        if text.strip() and value is None:
            self.refused.emit(f"“{text.strip()}” is not a number. Type a reading such as 0.51.")
            if d_row or d_column:
                if self.editor is not None:
                    self.editor.selectAll()
                return
            value = self.plate.readings[self._editing]  # a click elsewhere: it stays as it was
        well, moves = self._editing, bool(d_row or d_column)
        self.close_editor(focus=moves)
        if value != self.plate.readings[well]:
            self.reading_typed.emit(well, value)
        if moves:
            row, column = self.plate.position(well)
            self.select((row + d_row, column + d_column))
