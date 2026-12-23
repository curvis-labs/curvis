"""The field that asks for the value of a line across the plot, or the two values of a band,
in place on the graph (SPEC.md, Graphs: lines and bands at axis values).

As :class:`~curvis.ui.title_field.InlineTitleEditor`, which does the same for texts: Enter
or a click elsewhere keeps the values, Esc cancels. Values that cannot be used are not
kept: Enter leaves the field open and says why, a click elsewhere cancels. The graph
follows what is typed (:attr:`AxisValueEditor.changed`).
"""

from __future__ import annotations

from collections.abc import Callable

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.annotations import PageFrame, is_shown
from curvis.charts.spec import Annotation, ChartSpec, YAxis, annotation_problem
from curvis.ui.dialogs import FIELD_WIDTH, SPACING, error_label, secondary_label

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
    ) -> None:
        super().__init__(parent)
        self.setObjectName("axisValueEditor")
        self.annotation = annotation
        self.problem = ""
        """Why what is typed cannot be used."""
        self._spec, self._frame = spec, frame
        self._on_commit, self._restore_focus = on_commit, restore_focus
        self._closed = False
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(SPACING // 2)
        outer.addLayout(row)
        axis = "XY"[annotation.kind.across or 0]
        if axis == "Y" and annotation.axis is YAxis.RIGHT and spec.has_right_axis:
            axis = "Right Y"
        band = annotation.kind.is_band
        labels = (f"{axis} from", "to") if band else (f"{axis} =",)
        names = (f"{axis} from", f"{axis} to") if band else (f"{axis} value",)
        self.fields: list[QLineEdit] = []
        for label, name, value in zip(labels, names, annotation.values, strict=True):
            edit = QLineEdit(f"{value:.10g}")
            edit.setAccessibleName(name)
            edit.setFixedWidth(FIELD_WIDTH * 3 // 5)
            edit.textChanged.connect(lambda _t: self._check())
            edit.installEventFilter(self)
            row.addWidget(QLabel(label))
            row.addWidget(edit)
            self.fields.append(edit)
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

    @property
    def is_closed(self) -> bool:
        return self._closed

    def _check(self) -> None:
        note = ""
        try:
            values = [float(edit.text().strip().replace(",", ".")) for edit in self.fields]
        except ValueError:
            self.problem = NOT_A_NUMBER
        else:
            annotation = self.annotation.with_values(values)
            problem = annotation_problem(annotation) or ""
            self.problem = f"{problem[0].upper()}{problem[1:]}." if problem else ""
            if not problem:
                self.annotation = annotation
                self.changed.emit(annotation)
                note = "" if is_shown(self._spec, annotation, self._frame) else NOT_VISIBLE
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
        if target is not None and shiboken6.isValid(target) and _focused() in self.fields:
            target.setFocus(Qt.FocusReason.OtherFocusReason)
        self.hide()
        self.closed.emit(kept)
        self.deleteLater()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched not in self.fields or self._closed:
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
                # From one value to the other, not out of the field.
                at = self.fields.index(watched)
                other = self.fields[(at + 1) % len(self.fields)]
                other.setFocus(Qt.FocusReason.TabFocusReason)
                other.selectAll()
                return True
        elif (
            event.type() == QEvent.Type.FocusOut
            and isinstance(event, QFocusEvent)
            and event.reason() != Qt.FocusReason.PopupFocusReason  # its own menus
            and _focused() not in self.fields
        ):
            if self.problem:
                self.cancel()
            else:
                self.commit()
        return False


def _focused() -> QWidget | None:
    return QApplication.focusWidget()


__all__ = ("AxisValueEditor",)
