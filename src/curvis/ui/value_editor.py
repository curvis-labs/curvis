"""The field that asks for the value of a line across the plot, or the two values of a band,
in place on the graph (SPEC.md, Graphs: lines and bands at axis values).

As :class:`~curvis.ui.title_field.InlineTitleEditor`, which does the same for texts: Enter
or a click elsewhere keeps the values, Esc cancels. Values that cannot be used are not
kept: Enter leaves the field open and says why, a click elsewhere cancels. The graph
follows what is typed (:attr:`AxisValueEditor.changed`).

The button beside a value lets it follow a calculated value; typing a number makes it an
ordinary one again.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.annotations import PageFrame, is_shown, new_across, on_axis
from curvis.charts.spec import Annotation, ChartSpec, YAxis, annotation_problem
from curvis.ui.dialogs import FIELD_WIDTH, SPACING, error_label, secondary_label
from curvis.ui.value_picker import FOLLOW_TIP, ValueSource, value_button, value_shortcut

NOT_A_NUMBER = "Enter a number."
NOT_VISIBLE = "Not visible now: the axis does not reach this."


class AxisValueEditor(QFrame):
    changed = Signal(object)
    """(annotation): with the values typed so far."""
    closed = Signal(bool)
    """(kept)"""

    def __init__(
        self,
        parent: QWidget,
        spec: ChartSpec,
        annotation: Annotation,
        frame: PageFrame,
        on_commit: Callable[[Annotation], None],
        restore_focus: QWidget | None = None,
        source: ValueSource | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("axisValueEditor")
        self.annotation = annotation
        self.problem = ""
        """Why what is typed cannot be used."""
        self._spec, self._frame = spec, frame
        self._on_commit, self._restore_focus = on_commit, restore_focus
        self._closed = False
        self._source, self._picking = source, False
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(SPACING // 2)
        outer.addLayout(row)
        axis = "XY"[annotation.kind.across or 0]
        self._first = annotation
        self._inputs: list[QWidget] = []
        """What the Tab key goes through; the field closes when none of them has the focus."""
        self.y_axis: QComboBox | None = None
        """Which Y axis the values are on, for a graph with two: "Left" or "Right" Y."""
        if annotation.kind.across == 1 and spec.has_right_axis:
            self.y_axis = QComboBox()
            for side in YAxis:
                self.y_axis.addItem(f"{side.label} Y", side)
            self.y_axis.setCurrentIndex(self.y_axis.findData(annotation.axis))
            self.y_axis.setAccessibleName("Y axis")
            self.y_axis.setToolTip("The Y axis whose values it follows")
            self.y_axis.activated.connect(lambda _i: self._on_y_axis())
            self.y_axis.installEventFilter(self)
            row.addWidget(self.y_axis)
        band = annotation.kind.is_band
        what = "" if self.y_axis else f"{axis} "  # the list says it already
        labels = (f"{what}from", "to") if band else (f"{what}=",)
        names = (f"{axis} from", f"{axis} to") if band else (f"{axis} value",)
        self.fields: list[QLineEdit] = []
        self.value_buttons: list[QToolButton] = []
        """Beside each field: follow a calculated value."""
        for i, (label, name) in enumerate(zip(labels, names, strict=True)):
            edit = QLineEdit(shown_number(annotation, i))
            edit.setAccessibleName(name)
            edit.setFixedWidth(FIELD_WIDTH * 3 // 5)
            edit.textChanged.connect(lambda _t: self._check())
            edit.textEdited.connect(lambda _t, i=i: self._on_typed(i))
            edit.installEventFilter(self)
            row.addWidget(QLabel(label))
            row.addWidget(edit)
            self.fields.append(edit)
            if source is not None:
                button = value_button(name, FOLLOW_TIP, source)
                button.clicked.connect(lambda _c=False, i=i: self.pick_value(i))
                value_shortcut(edit, button)
                row.addWidget(button)
                self.value_buttons.append(button)
        self._inputs += [*self.fields, *([self.y_axis] if self.y_axis else [])]
        row.addStretch(1)
        self.error, self.note = error_label(), secondary_label()
        for text in (self.error, self.note):
            text.setWordWrap(False)
            text.hide()
            outer.addWidget(text)

    def open(self, at: QPoint) -> None:
        """Show the field with its middle at ``at``, the first value selected."""
        self._at = at
        self._check()
        self.show()
        self.raise_()
        self.fields[0].setFocus(Qt.FocusReason.OtherFocusReason)
        self.fields[0].selectAll()

    def move_to(self, at: QPoint) -> None:
        """Put its middle at ``at``: the graph has another size on screen."""
        self._at = at
        self._place()

    @property
    def is_closed(self) -> bool:
        return self._closed

    def _on_y_axis(self) -> None:
        """Follow the other Y axis. Numbers the user typed or
        picked stay as they are; else a new line
        or band starts where one on that axis does, and an old one stays in place."""
        assert self.y_axis is not None
        axis, first = YAxis(self.y_axis.currentData()), self._first
        if axis is self.annotation.axis:
            return
        if self.annotation.linked or any(edit.isModified() for edit in self.fields):
            self.annotation = replace(self.annotation, axis=axis)
        else:
            if axis is first.axis:
                self.annotation = first
            elif self._spec.annotation(first.id) is None:
                new = new_across(self._spec, first.kind, self._frame, axis)
                self.annotation = replace(new, id=first.id)
            else:
                self.annotation = on_axis(first, self._frame, axis)
            self._show_values()
        self._check()
        self.fields[0].setFocus(Qt.FocusReason.OtherFocusReason)
        self.fields[0].selectAll()

    def _show_values(self) -> None:
        for i, edit in enumerate(self.fields):
            with QSignalBlocker(edit):  # checked when all are set
                edit.setText(shown_number(self.annotation, i))

    def _on_typed(self, index: int) -> None:
        """A number that is typed no longer follows a calculated value."""
        if self.annotation.link(index) is not None:
            self.annotation = self.annotation.with_link(index, None)
            self._check()

    def pick_value(self, index: int) -> None:
        """Ask which calculated value the value ``index`` follows."""
        if self._source is None or self._picking:
            return
        self._picking = True
        try:
            changed = follow_value(self._source, self.annotation, index)
            self.fields[index].setFocus(Qt.FocusReason.OtherFocusReason)
        finally:
            self._picking = False
        if changed is not None:
            self.annotation = changed
            with QSignalBlocker(self.fields[index]):
                self.fields[index].setText(shown_number(changed, index))
            self._check()

    def _in_list(self) -> bool:
        """Whether the user is in the open list of Y axes. It is a window of its own, which
        on some systems is still the active one just after it closes."""
        if self.y_axis is None:
            return False
        popup = self.y_axis.view().window()
        return popup in (QApplication.activePopupWidget(), QApplication.activeWindow())

    def _check(self) -> None:
        note = ""
        try:
            values = typed_values(self.annotation, self.fields)
        except ValueError:
            self.problem = NOT_A_NUMBER
        else:
            annotation = self.annotation.with_values(values)
            problem = annotation_problem(annotation) or ""
            self.problem = f"{problem[0].upper()}{problem[1:]}." if problem else ""
            if not problem:
                self.annotation = annotation
                self.changed.emit(annotation)
                seen = annotation.lost or is_shown(self._spec, annotation, self._frame)
                follows = self._source.follows(annotation) if self._source else ""
                note = " ".join(t for t in (follows, "" if seen else NOT_VISIBLE) if t)
        self.error.hide()  # while typing, a number is often not complete yet
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self._place()

    def _place(self) -> None:
        """Fit the field to what it says, within its parent."""
        parent, layout = self.parentWidget(), self.layout()
        assert parent is not None and layout is not None
        layout.activate()
        size = self.sizeHint()
        x = min(self._at.x() - size.width() // 2, parent.width() - size.width())
        y = min(self._at.y() - size.height() // 2, parent.height() - size.height())
        self.setGeometry(max(0, x), max(0, y), size.width(), size.height())

    def commit(self) -> None:
        """Keep the values and close (as Enter); if they cannot be used, say why."""
        if self._closed:
            return
        if self.problem:
            self.error.setText(self.problem)
            self.error.show()
            self._place()
            return
        self._close(kept=True)
        self._on_commit(self.annotation)

    def cancel(self) -> None:
        """Close without keeping the values."""
        if not self._closed:
            self._close(kept=False)

    def _close(self, *, kept: bool) -> None:
        self._closed = True
        target = self._restore_focus
        if target is not None and shiboken6.isValid(target) and _focused() in self._inputs:
            target.setFocus(Qt.FocusReason.OtherFocusReason)
        self.hide()
        self.closed.emit(kept)
        self.deleteLater()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched not in self._inputs or self._closed:
            return False
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.commit()
                return True
            if key == Qt.Key.Key_Escape:
                self.cancel()
                return True
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                # From one value to the other and the Y axis, not out of the field.
                step = 1 if key == Qt.Key.Key_Tab else -1
                at = next(i for i, w in enumerate(self._inputs) if w is watched)
                other = self._inputs[(at + step) % len(self._inputs)]
                other.setFocus(Qt.FocusReason.TabFocusReason)
                if isinstance(other, QLineEdit):
                    other.selectAll()
                return True
        elif (
            event.type() == QEvent.Type.FocusOut
            and isinstance(event, QFocusEvent)
            and event.reason() != Qt.FocusReason.PopupFocusReason  # its own menus
            and not self._in_list()
            and not self._picking
            and _focused() not in self._inputs
        ):
            if self.problem:
                self.cancel()
            else:
                self.commit()
        return False


def shown_number(annotation: Annotation, index: int, scale: float = 1.0) -> str:
    """What the field of a value shows ("?": the calculated value it follows is gone)."""
    link = annotation.link(index)
    if link is not None:
        # Not every digit: nobody types it, and it is kept in full (typed_values).
        return f"{annotation.values[index]:.6g}" if link.shown else link.text
    return f"{annotation.values[index] * scale:.10g}"


def typed_values(annotation: Annotation, fields: Sequence[QLineEdit]) -> list[float]:
    """The values in ``fields``; ValueError if one is not a number. One that follows a
    calculated value keeps all its digits, which the field does not show."""
    return [
        float(edit.text().strip().replace(",", "."))
        if annotation.link(i) is None
        else annotation.values[i]
        for i, edit in enumerate(fields)
    ]


def follow_value(source: ValueSource, annotation: Annotation, index: int) -> Annotation | None:
    """Ask for the calculated value that the value ``index`` of a line or band follows, and
    give the annotation that does (None: cancelled)."""
    value = source.pick(annotation.link(index), for_text=False)
    if value is None:
        return None
    changed = annotation.with_link(index, value)
    return changed.looked_up(source.look_up(*changed.refs))


def _focused() -> QWidget | None:
    return QApplication.focusWidget()


__all__ = ("AxisValueEditor", "follow_value", "shown_number", "typed_values")
