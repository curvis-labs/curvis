"""A one-line title field that can format parts of its text (SPEC.md, Graphs: formatted
titles).

:class:`TitleEdit` reads like a line edit and shows superscript, subscript, bold and italic
parts as they will be drawn. Formatting comes only from the buttons of
:class:`TitleField` and their shortcuts (Ctrl+Shift+= superscript, Ctrl+= subscript, Ctrl+B,
Ctrl+I), never from typed codes, so "a_b" stays as typed. *Symbol* inserts Greek letters and
common symbols at the cursor.

With a :class:`~curvis.ui.value_picker.ValueSource` the text can hold calculated values
(annotations). Each is one character of the document, :data:`~curvis.charts.spec.VALUE_MARK`,
drawn as what it shows, so it is formatted, selected and deleted as a whole.

The field gives its content as plain text and :class:`~curvis.charts.richtext.TextSpan`
tuples, as the chart spec stores a title.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import shiboken6
from PySide6.QtCore import (
    QEvent,
    QMimeData,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QHelpEvent,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPyTextObject,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QTextEdit,
    QToolButton,
    QToolTip,
    QWidget,
)

from curvis.analysis.anchored import AnchoredValue, value_from_json, value_to_json
from curvis.charts.richtext import Run, Script, TextSpan, runs_of, spans_of
from curvis.charts.spec import VALUE_MARK
from curvis.ui.toolbar_icons import toolbar_icon
from curvis.ui.value_picker import INSERT_TIP, ValueSource, value_button

_V = QTextCharFormat.VerticalAlignment

GREEK = "αβγδεζηθικλμνξπρστυφχψω"
GREEK_CAPITALS = "ΓΔΘΛΞΠΣΦΨΩ"
SYMBOLS = (
    ("µ", "Micro"),
    ("°", "Degree"),
    ("±", "Plus or minus"),
    ("×", "Times"),
    ("·", "Middle dot"),
    ("−", "Minus"),
    ("≤", "Less than or equal to"),
    ("≥", "Greater than or equal to"),
    ("≈", "Approximately"),
    ("→", "Arrow"),
    ("Å", "Ångström"),
    ("‰", "Per mille"),
)
"""Symbols of the Symbol menu besides the Greek letters, with their names."""


class Format:
    SUPER = "superscript"
    SUB = "subscript"
    BOLD = "bold"
    ITALIC = "italic"


FORMAT_NAMES = {
    Format.SUPER: ("Superscript", "Ctrl+Shift+="),
    Format.SUB: ("Subscript", "Ctrl+="),
    Format.BOLD: ("Bold", "Ctrl+B"),
    Format.ITALIC: ("Italic", "Ctrl+I"),
}


def _has(fmt: QTextCharFormat, kind: str) -> bool:
    if kind == Format.BOLD:
        return fmt.fontWeight() >= QFont.Weight.Bold.value
    if kind == Format.ITALIC:
        return fmt.fontItalic()
    if kind == Format.SUPER:
        return fmt.verticalAlignment() == _V.AlignSuperScript
    return fmt.verticalAlignment() == _V.AlignSubScript


def _set(fmt: QTextCharFormat, kind: str, on: bool) -> None:
    if kind == Format.BOLD:
        fmt.setFontWeight(QFont.Weight.Bold.value if on else QFont.Weight.Normal.value)
    elif kind == Format.ITALIC:
        fmt.setFontItalic(on)
    elif kind == Format.SUPER:
        fmt.setVerticalAlignment(_V.AlignSuperScript if on else _V.AlignNormal)
    else:
        fmt.setVerticalAlignment(_V.AlignSubScript if on else _V.AlignNormal)


def _format_of(run: Run) -> QTextCharFormat:
    fmt = QTextCharFormat()
    _set(fmt, Format.BOLD, run.bold)
    _set(fmt, Format.ITALIC, run.italic)
    if run.script is Script.SUPER:
        _set(fmt, Format.SUPER, True)
    elif run.script is Script.SUB:
        _set(fmt, Format.SUB, True)
    else:
        fmt.setVerticalAlignment(_V.AlignNormal)
    return fmt


MAX_LINES = 5
"""A field with several lines grows up to this many, then scrolls."""
_BREAKS = ("\u2028", "\u2029")
"""What a line break is in a Qt document."""


VALUE_OBJECT = QTextFormat.ObjectTypes.UserObject.value + 1
"""The kind of a calculated value among the objects in a Qt text."""
VALUE_KEY = QTextFormat.Property.UserProperty.value + 1
"""The number of a calculated value in its :class:`TitleEdit`."""
VALUE_MIME = "application/x-curvis-annotation-text"
"""A copied text with its calculated values, to paste in another annotation."""
VALUE_TINT = 0.18
"""How strongly the highlight colour is behind a calculated value."""


class _ValueObject(QPyTextObject):
    """Draws the calculated values in a text: what they show, on a light tint."""

    def __init__(self, edit: TitleEdit) -> None:
        super().__init__(edit)
        self._edit = edit
        self.selected: list[tuple[QRectF, QTextFormat]] = []
        """The selected values drawn since the field began to paint."""

    def _look(self, fmt: QTextFormat) -> tuple[str, QFont, float]:
        """The text, its font and how far it is raised."""
        char = fmt.toCharFormat()
        value = self._edit.value_at(char)
        font = QFont(self._edit.font())
        font.setBold(_has(char, Format.BOLD))
        font.setItalic(_has(char, Format.ITALIC))
        raised = 0.0
        if _has(char, Format.SUPER) or _has(char, Format.SUB):
            if _has(char, Format.SUPER):
                raised = QFontMetricsF(font).ascent() / 3
            font.setPointSizeF(font.pointSizeF() * 2 / 3)
        return value.text if value is not None else "", font, raised

    def intrinsicSize(  # noqa: N802 (Qt API)
        self, doc: QTextDocument, position: int, fmt: QTextFormat
    ) -> QSizeF:
        text, font, raised = self._look(fmt)
        metrics = QFontMetricsF(font)
        # An object stands on the line, so it has the height above it; the rest hangs out.
        return QSizeF(metrics.horizontalAdvance(text) + 2, metrics.ascent() + raised)

    def drawObject(  # noqa: N802 (Qt API)
        self,
        painter: QPainter,
        rect: QRectF | QRect,
        doc: QTextDocument,
        position: int,
        fmt: QTextFormat,
    ) -> None:
        cursor = self._edit.textCursor()
        chosen = cursor.selectionStart() <= position < cursor.selectionEnd()
        if chosen:
            self.selected.append((QRectF(rect), fmt))
        self.draw(painter, QRectF(rect), fmt, chosen=chosen)

    def draw(self, painter: QPainter, rect: QRectF, fmt: QTextFormat, *, chosen: bool) -> None:
        text, font, raised = self._look(fmt)
        metrics = QFontMetricsF(font)
        top = rect.bottom() - raised - metrics.ascent()
        height = metrics.ascent() + metrics.descent()
        palette = self._edit.palette()
        tint = palette.color(QPalette.ColorRole.Highlight)
        tint.setAlphaF(1.0 if chosen else VALUE_TINT)
        role = QPalette.ColorRole.HighlightedText if chosen else QPalette.ColorRole.Text
        painter.save()
        painter.fillRect(QRectF(rect.left(), top, rect.width(), height), tint)
        painter.setFont(font)
        painter.setPen(palette.color(role))
        painter.drawText(QRectF(rect.left() + 1, top, rect.width(), height), text)
        painter.restore()


class TitleEdit(QTextEdit):
    """A text field that shows formatted parts of its text. It has one line; with
    ``multiline`` Shift+Enter starts a new one, and the field grows with its lines."""

    textEdited = Signal(str)  # noqa: N815 (as QLineEdit's)
    """The user changed the text or its formatting (not :meth:`setText`)."""
    formatAtCursor = Signal()  # noqa: N815 (Qt naming)
    """The format at the cursor may have changed (the buttons show it)."""

    valueRequested = Signal()  # noqa: N815 (Qt naming)
    """The keys that insert a calculated value were pressed."""

    resized = Signal()
    """The number of lines, and so the height of the field, changed."""

    def __init__(self, parent: QWidget | None = None, *, multiline: bool = False) -> None:
        super().__init__(parent)
        self._loading = False
        self._values: dict[int, AnchoredValue] = {}
        """The calculated values that were put in the text, by the number in their format."""
        self.takes_values = False
        """Whether a copied calculated value can be pasted here (else it becomes text)."""
        self.describe: Callable[[AnchoredValue], str] | None = None
        """What the tooltip of a calculated value says."""
        self._value_object = _ValueObject(self)
        self.multiline = multiline
        self._lines = 1
        self.setProperty("oneLine", True)  # a line edit to the dialog design checks
        self.setAcceptRichText(False)
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(2)
        self.document().documentLayout().registerHandler(VALUE_OBJECT, self._value_object)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._probe = QLineEdit(self)  # measures a line edit's height in this style
        self._probe.hide()
        self.textChanged.connect(self._on_changed)
        # From the document: a dialog blocks this widget's own signals while it fills it.
        self.document().blockCountChanged.connect(self._on_lines)
        self.cursorPositionChanged.connect(self.formatAtCursor)
        self.selectionChanged.connect(self.formatAtCursor)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        # As high as a line edit, with room for a superscript above the letters.
        self._probe.setFont(self.font())
        more = min(self._lines, MAX_LINES) - 1
        height = self._probe.sizeHint().height() + 2 + more * self.fontMetrics().lineSpacing()
        return QSize(super().sizeHint().width(), height)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return QSize(60, self.sizeHint().height())

    # --- content ------------------------------------------------------------------------

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:  # noqa: N802 (as QLineEdit's)
        self.set_title(text, ())

    def set_title(
        self, text: str, spans: tuple[TextSpan, ...], values: tuple[AnchoredValue, ...] = ()
    ) -> None:
        """Show ``text`` with its formatted parts, and ``values`` in place of its marks,
        keeping the cursor at the end."""
        shown = [v.shown for v in self.values()]
        if (text, spans, values) == (*self.title(), self.values()) and shown == [
            v.shown for v in values
        ]:
            return
        self._loading = True
        try:
            self.clear()
            cursor = QTextCursor(self.document())
            left = iter(values)
            for run in runs_of(text, spans):
                fmt = _format_of(run)
                first, *rest = run.text.split(VALUE_MARK)
                cursor.insertText(first, fmt)
                for part in rest:
                    value = next(left, None)
                    if value is not None:
                        self._insert(cursor, value, fmt)
                    cursor.insertText(part, fmt)
            cursor.setCharFormat(_format_of(Run("")))
            self.setTextCursor(cursor)
        finally:
            self._loading = False

    def _insert(self, cursor: QTextCursor, value: AnchoredValue, like: QTextCharFormat) -> None:
        """Put ``value`` in the text at ``cursor``, formatted as ``like``."""
        key = len(self._values) + 1
        self._values[key] = value
        fmt = QTextCharFormat(like)
        fmt.setObjectType(VALUE_OBJECT)
        fmt.setProperty(VALUE_KEY, key)
        cursor.insertText(VALUE_MARK, fmt)

    def value_at(self, fmt: QTextCharFormat) -> AnchoredValue | None:
        """The calculated value with the format ``fmt``."""
        key = fmt.property(VALUE_KEY)
        return self._values.get(key) if isinstance(key, int) else None

    def values(self) -> tuple[AnchoredValue, ...]:
        """The calculated values in the text, in order."""
        text = self.document().toRawText()
        return tuple(
            value
            for position, letter in enumerate(text)
            if letter == VALUE_MARK and (value := self._value_after(position)) is not None
        )

    def _value_after(self, position: int) -> AnchoredValue | None:
        """The calculated value that is the character at ``position``."""
        if self.document().characterAt(position) != VALUE_MARK:
            return None
        cursor = QTextCursor(self.document())
        cursor.setPosition(position + 1)
        return self.value_at(cursor.charFormat())

    def selected_value(self) -> AnchoredValue | None:
        """The calculated value that is the whole selection."""
        cursor = self.textCursor()
        if cursor.selectionEnd() - cursor.selectionStart() != 1:
            return None
        return self._value_after(cursor.selectionStart())

    def insert_value(self, value: AnchoredValue) -> None:
        """Put a calculated value at the cursor, in place of what is selected."""
        cursor = self.textCursor()
        like = _format_of(Run(""))
        for kind in FORMAT_NAMES:
            if self.has_format(kind):
                _set(like, kind, True)
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        self._insert(cursor, value, like)
        cursor.endEditBlock()
        cursor.setCharFormat(like)  # what is typed next is ordinary text
        self.setTextCursor(cursor)

    def title(self) -> tuple[str, tuple[TextSpan, ...]]:
        """The text and its formatted parts."""
        runs: list[Run] = []
        block = self.document().begin()
        while block.isValid():
            if block.blockNumber():
                runs.append(Run("\n"))
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.isValid():
                    fmt = fragment.charFormat()
                    script = (
                        Script.SUPER
                        if _has(fmt, Format.SUPER)
                        else Script.SUB
                        if _has(fmt, Format.SUB)
                        else Script.NORMAL
                    )
                    runs.append(
                        Run(
                            fragment.text(),
                            _has(fmt, Format.BOLD),
                            _has(fmt, Format.ITALIC),
                            script,
                        )
                    )
                it += 1
            block = block.next()
        return spans_of(runs)

    def _on_lines(self, lines: int) -> None:
        self._lines = lines
        self.updateGeometry()
        self.resized.emit()

    def _on_changed(self) -> None:
        if not self._loading:
            self.textEdited.emit(self.text())

    # --- formatting -----------------------------------------------------------------------

    def has_format(self, kind: str) -> bool:
        """True when the selection (or the text typed next) has ``kind`` throughout."""
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return _has(self.currentCharFormat(), kind)
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        probe = QTextCursor(self.document())
        for position in range(start, end):
            if self.document().characterAt(position) in _BREAKS:
                continue
            probe.setPosition(position + 1)
            if not _has(probe.charFormat(), kind):
                return False
        return True

    def toggle(self, kind: str) -> None:
        """Turn ``kind`` on for the selection (or the text typed next), or off when it
        has it throughout already."""
        on = not self.has_format(kind)
        fmt = QTextCharFormat()
        _set(fmt, kind, on)
        cursor = self.textCursor()
        if cursor.hasSelection():
            cursor.mergeCharFormat(fmt)
        else:
            self.mergeCurrentCharFormat(fmt)
        self.formatAtCursor.emit()
        self.textEdited.emit(self.text())

    def insert_symbol(self, symbol: str) -> None:
        self.textCursor().insertText(symbol)
        self.setFocus()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.multiline and mods & Qt.KeyboardModifier.ShiftModifier:
                self.textCursor().insertText("\n")
                self.ensureCursorVisible()
            else:
                event.ignore()  # Enter is the dialog's
            return
        if ctrl and key in (Qt.Key.Key_Equal, Qt.Key.Key_Plus):
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier) or key == Qt.Key.Key_Plus
            self.toggle(Format.SUPER if shift else Format.SUB)
            return
        if ctrl and key == Qt.Key.Key_B:
            self.toggle(Format.BOLD)
            return
        if ctrl and key == Qt.Key.Key_I:
            self.toggle(Format.ITALIC)
            return
        if ctrl and mods & Qt.KeyboardModifier.ShiftModifier and key == Qt.Key.Key_V:
            self.valueRequested.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source: QMimeData) -> None:  # noqa: N802 (Qt API)
        """Paste as plain text, on one line unless the field can have more. The calculated
        values in a copied annotation come along."""
        if self.takes_values and source.hasFormat(VALUE_MIME):
            copied = _copied(bytes(source.data(VALUE_MIME).data()))
            if copied is not None:
                text, values = copied
                cursor = self.textCursor()
                like = QTextCharFormat(_format_of(Run("")))
                cursor.beginEditBlock()
                cursor.removeSelectedText()
                first, *rest = text.split(VALUE_MARK)
                cursor.insertText(first, like)
                for value, part in zip(values, rest, strict=True):
                    self._insert(cursor, value, like)
                    cursor.insertText(part, like)
                cursor.endEditBlock()
                cursor.setCharFormat(like)
                self.setTextCursor(cursor)
                return
        plain = source.text().replace(VALUE_MARK, "")
        lines = plain.splitlines() if self.multiline else [plain]
        self.textCursor().insertText("\n".join(" ".join(line.split()) for line in lines))

    def createMimeDataFromSelection(self) -> QMimeData:  # noqa: N802 (Qt API)
        """Copy the text as it reads, and with its calculated values for another
        annotation."""
        cursor = self.textCursor()
        marked = cursor.selectedText()
        for line_break in _BREAKS:
            marked = marked.replace(line_break, "\n")
        values = [
            v
            for p in range(cursor.selectionStart(), cursor.selectionEnd())
            if (v := self._value_after(p)) is not None
        ]
        data = QMimeData()
        shown = iter(values)
        first, *rest = marked.split(VALUE_MARK)
        data.setText(first + "".join(f"{next(shown).text}{part}" for part in rest))
        if values:
            packed = {"text": marked, "values": [value_to_json(v) for v in values]}
            data.setData(VALUE_MIME, json.dumps(packed).encode())
        return data

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        """Qt washes the selection colour over a selected value, which makes it hard to
        read: such a value is drawn again on top."""
        self._value_object.selected.clear()
        super().paintEvent(event)
        again = list(self._value_object.selected)
        if again:
            painter = QPainter(self.viewport())
            painter.translate(
                -self.horizontalScrollBar().value(), -self.verticalScrollBar().value()
            )
            for rect, fmt in again:
                self._value_object.draw(painter, rect, fmt, chosen=True)
            painter.end()

    def viewportEvent(self, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        """The tooltip of a calculated value says which it is."""
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            value = self._value_under(event.pos())
            if value is not None and self.describe is not None:
                QToolTip.showText(event.globalPos(), self.describe(value), self)
                return True
        return super().viewportEvent(event)

    def _value_under(self, at: QPoint) -> AnchoredValue | None:
        position = self.cursorForPosition(at).position()
        # The position nearest to the mouse is before or after the value.
        for p in (position - 1, position):
            if p < 0 or self._value_after(p) is None:
                continue
            cursor = QTextCursor(self.document())
            cursor.setPosition(p)
            left = self.cursorRect(cursor).left()
            cursor.setPosition(p + 1)
            if left <= at.x() <= self.cursorRect(cursor).left():
                return self._value_after(p)
        return None

    def canInsertFromMimeData(self, source: QMimeData) -> bool:  # noqa: N802 (Qt API)
        return source.hasText()


def _copied(data: bytes) -> tuple[str, list[AnchoredValue]] | None:
    """The text and the calculated values that :data:`VALUE_MIME` holds."""
    try:
        packed: Any = json.loads(data)
        text, values = packed["text"], [value_from_json(v) for v in packed["values"]]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(text, str) or text.count(VALUE_MARK) != len(values):
        return None
    return text, values


class TitleField(QWidget):
    """A :class:`TitleEdit` with buttons that format the selected text and a Symbol menu, and
    with ``values`` one that inserts a calculated value."""

    def __init__(
        self,
        name: str,
        parent: QWidget | None = None,
        *,
        multiline: bool = False,
        values: ValueSource | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.edit = TitleEdit(multiline=multiline)
        if multiline:
            self.edit.setToolTip("Shift+Enter starts a new line")
        # The buttons stay beside the first line.
        side = Qt.AlignmentFlag.AlignTop if multiline else Qt.AlignmentFlag(0)
        self.edit.setAccessibleName(name)
        layout.addWidget(self.edit, 1)
        self.buttons: dict[str, QToolButton] = {}
        icons = {
            Format.SUPER: "format_superscript",
            Format.SUB: "format_subscript",
            Format.BOLD: "format_bold",
            Format.ITALIC: "format_italic",
        }
        for kind, (label, keys) in FORMAT_NAMES.items():
            button = QToolButton()
            button.setIcon(toolbar_icon(icons[kind]))
            button.setCheckable(True)
            button.setAccessibleName(f"{label} ({name.lower()})")
            button.setToolTip(f"{label} ({keys})")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the selection stays in the field
            button.clicked.connect(lambda _c=False, k=kind: self._toggle(k))
            layout.addWidget(button, 0, side)
            self.buttons[kind] = button
        self.symbol_button = QToolButton()
        self.symbol_button.setIcon(toolbar_icon("insert_symbol"))
        self.symbol_button.setAccessibleName(f"Insert a symbol ({name.lower()})")
        self.symbol_button.setToolTip("Insert a Greek letter or a symbol")
        self.symbol_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.symbol_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.symbol_menu = self._symbol_menu()
        self.symbol_button.setMenu(self.symbol_menu)
        layout.addWidget(self.symbol_button, 0, side)
        self.picking = False
        """True while the dialog that picks a calculated value is open."""
        self._source = values
        self.value_button: QToolButton | None = None
        if values is not None:
            self.value_button = value_button(name, INSERT_TIP, values)
            self.value_button.clicked.connect(self.pick_value)
            layout.addWidget(self.value_button, 0, side)
            self.edit.takes_values = True
            self.edit.describe = lambda value: values.label(value.ref)
            self.edit.valueRequested.connect(self.value_button.click)
        self.edit.formatAtCursor.connect(self._show_format)
        self._show_format()

    def pick_value(self) -> None:
        """Ask for a calculated value and put it in the text (in place of the one that is
        selected)."""
        if self._source is None or self.picking:
            return
        self.picking = True
        try:
            value = self._source.pick(self.edit.selected_value(), for_text=True)
            self.edit.setFocus()
        finally:
            self.picking = False
        if value is not None:
            self.edit.insert_value(value)

    def _symbol_menu(self) -> QMenu:
        menu = QMenu(self)
        greek = menu.addMenu("&Greek letters")
        for letter in GREEK:
            self._symbol_action(greek, letter, letter)
        capitals = menu.addMenu("Greek &capitals")
        for letter in GREEK_CAPITALS:
            self._symbol_action(capitals, letter, letter)
        menu.addSeparator()
        for symbol, name in SYMBOLS:
            self._symbol_action(menu, symbol, f"{symbol}  {name}")
        return menu

    def _symbol_action(self, menu: QMenu, symbol: str, text: str) -> None:
        action = menu.addAction(text)
        action.setData(symbol)

        def insert(_checked: bool = False) -> None:
            self.edit.insert_symbol(symbol)

        action.triggered.connect(insert)

    def _toggle(self, kind: str) -> None:
        self.edit.toggle(kind)
        self.edit.setFocus()

    def _show_format(self) -> None:
        for kind, button in self.buttons.items():
            button.setChecked(self.edit.has_format(kind))

    # QLineEdit-like access, for the dialog and its tests
    def text(self) -> str:
        return self.edit.text()


class InlineTitleEditor(QFrame):
    """A :class:`TitleField` that edits a formatted text in place, over the text it
    replaces (docs/DESIGN.md, section 7): the labels in a graph's legend. As
    :class:`~curvis.ui.inline_edit.InlineEditor`:

    - Enter, or a click elsewhere, keeps the text; Esc cancels. With ``multiline``,
      Shift+Enter starts a new line.
    - Tab and Shift+Tab keep it and ask for the next or previous one (``step`` 1 or -1).

    ``on_commit(text, spans, step)`` gets the text; the field closes. ``at`` is where the
    text it replaces starts and how high it is, in ``parent``; the field stays within
    ``parent``. While it is open its formatting shortcuts win over the window's."""

    closed = Signal()

    def __init__(
        self,
        parent: QWidget,
        at: QRect,
        name: str,
        on_commit: Callable[[str, tuple[TextSpan, ...], int], None],
        restore_focus: QWidget | None = None,
        *,
        multiline: bool = False,
        values: ValueSource | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("inlineTitleEditor")
        self._on_commit = on_commit
        self._restore_focus = restore_focus
        self._closed = False
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        self.field = TitleField(name, multiline=multiline, values=values)
        self.edit = self.field.edit
        layout.addWidget(self.field)
        self._at = at
        self.edit.installEventFilter(self)
        self.edit.resized.connect(self._grow)

    def open(
        self,
        text: str,
        spans: tuple[TextSpan, ...],
        placeholder: str,
        values: tuple[AnchoredValue, ...] = (),
    ) -> None:
        """Show the field with ``text`` selected (``values``: the calculated ones in it)."""
        self.edit.set_title(text, spans, values)
        self.edit.setPlaceholderText(placeholder)
        self.place(self._at)
        self.show()
        self.raise_()
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self.edit.selectAll()

    @property
    def at(self) -> QRect:
        """The place of the text it replaces."""
        return self._at

    def place(self, at: QRect) -> None:
        """Put the field over ``at`` (the text it replaces has moved)."""
        self._at = at
        parent = self.parentWidget()
        assert parent is not None
        hint = self.sizeHint()
        width = min(max(INLINE_WIDTH, self._at.width() + hint.width()), parent.width())
        x = max(0, min(self._at.left() - 6, parent.width() - width))
        y = self._at.center().y() - hint.height() // 2
        y = max(0, min(y, parent.height() - hint.height()))
        self.setGeometry(x, y, width, hint.height())

    def _grow(self) -> None:
        """Make room for the lines downwards, as far as the parent goes."""
        parent = self.parentWidget()
        if self.isVisible() and parent is not None:
            layout = self.layout()
            assert layout is not None
            layout.activate()
            height = self.sizeHint().height()
            y = max(0, min(self.y(), parent.height() - height))
            self.setGeometry(self.x(), y, self.width(), height)

    @property
    def is_closed(self) -> bool:
        return self._closed

    def commit(self, step: int = 0) -> None:
        """Keep the text and close (as Enter, Tab or Shift+Tab)."""
        if self._closed:
            return
        text, spans = self.edit.title()
        self._close()
        self._on_commit(text, spans, step)

    def cancel(self) -> None:
        """Close without keeping the text."""
        if not self._closed:
            self._close()

    def _close(self) -> None:
        self._closed = True
        target = self._restore_focus
        if target is not None and self.edit.hasFocus() and shiboken6.isValid(target):
            target.setFocus(Qt.FocusReason.OtherFocusReason)
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched is not self.edit or self._closed:
            return False
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride and isinstance(event, QKeyEvent):
            if _is_format_key(event):
                event.accept()  # the window has actions on some of these keys
                return True
        elif kind == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.edit.multiline and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    return False  # a new line
                self.commit()
                return True
            if key == Qt.Key.Key_Escape:
                self.cancel()
                return True
            if key == Qt.Key.Key_Backtab or (
                key == Qt.Key.Key_Tab and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self.commit(-1)
                return True
            if key == Qt.Key.Key_Tab and not event.modifiers():
                self.commit(1)
                return True
        elif (
            kind == QEvent.Type.FocusOut
            and isinstance(event, QFocusEvent)
            and event.reason() != Qt.FocusReason.PopupFocusReason  # its own menus
            and not self.field.picking  # nor its own dialog
        ):
            self.commit()
        return False


INLINE_WIDTH = 260
"""Smallest width of an :class:`InlineTitleEditor`, in pixels (its parent permitting)."""


def _is_format_key(event: QKeyEvent) -> bool:
    keys = (Qt.Key.Key_Equal, Qt.Key.Key_Plus, Qt.Key.Key_B, Qt.Key.Key_I)
    mods = event.modifiers()
    if event.key() == Qt.Key.Key_V:
        return mods == Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    return bool(mods & Qt.KeyboardModifier.ControlModifier) and event.key() in keys


__all__ = ("Format", "InlineTitleEditor", "TitleEdit", "TitleField")
