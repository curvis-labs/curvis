"""Adding, moving, resizing and picking the annotations of a graph on screen (SPEC.md,
Graphs: annotations).

:class:`AnnotationEditor` watches the mouse and the keyboard of a
:class:`~curvis.charts.render_qt.chart_view.ChartView`. It changes nothing in the
document: it says what the user did (:attr:`~AnnotationEditor.added`,
:attr:`~AnnotationEditor.changed`, …), and the owner turns that into undoable commands.
Until the chart is drawn again, it shows the annotations as the user left them.

- **Adding.** After :meth:`~AnnotationEditor.start`, the user drags from one end to the
  other (or clicks, for one of a default size). Enter puts it in the middle of the plot
  and Esc cancels.
- **Mouse.** A click selects, a drag moves, a drag on a handle resizes; Shift keeps lines
  at a multiple of 45°, rectangles square, and moves level or upright. A double-click
  edits.
- **Keyboard.** Tab goes through the annotations and then on to the next widget; the arrow
  keys move the selected one (Shift: further), Enter edits it, Delete removes it and Esc
  lets it go.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent, QPainter, QPalette, QPen
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem

from curvis.charts.annotations import (
    Box,
    PageFrame,
    Point,
    handles,
    is_hit,
    is_shown,
    moved,
    new_annotation,
    snapped,
    squared,
    text_box,
    with_handle,
)
from curvis.charts.spec import Annotation, AnnotationKind, ChartSpec

if TYPE_CHECKING:
    from curvis.charts.render_qt.chart_view import ChartView

HANDLE_PX = 8.0
REACH_PX = 6.0
"""An annotation is picked this close to it, in pixels."""
DRAG_PX = 3.0
"""The pointer moves at least this far before a press becomes a drag."""
STEP_PT, BIG_STEP_PT = 1.0, 10.0
"""How far an arrow key moves an annotation, without and with Shift."""

_ARROWS = {
    Qt.Key.Key_Left: (-1, 0),
    Qt.Key.Key_Right: (1, 0),
    Qt.Key.Key_Up: (0, -1),
    Qt.Key.Key_Down: (0, 1),
}


@dataclass
class _Drag:
    start: Point
    annotation: Annotation | None = None
    """As it was (None: a new one is being drawn)."""
    handle: int | None = None
    """The handle dragged (None: the whole annotation)."""
    going: bool = False
    result: Annotation | None = None


class SelectionItem(QGraphicsItem):
    """The handles of the selected annotation, or the box round a selected text."""

    def __init__(self, editor: AnnotationPicker) -> None:
        super().__init__(editor.chart.plot_widget.ci)
        self._editor = editor
        self._rect = QRectF()
        self.setZValue(2001)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def follow(self, page: QRectF) -> None:
        if page != self._rect:
            self.prepareGeometryChange()
            self._rect = QRectF(page)
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        return self._rect

    def paint(
        self, painter: QPainter, _option: QStyleOptionGraphicsItem, _widget: Any = None
    ) -> None:
        editor = self._editor
        annotation, frame, spec = editor.selected, editor.frame, editor.spec
        if annotation is None or frame is None or spec is None:
            return
        if not is_shown(spec, annotation, frame):
            return
        px = editor.px
        palette = editor.chart.palette()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = palette.color(QPalette.ColorRole.Highlight)
        if annotation.kind is AnnotationKind.TEXT:
            box = editor.text_box(annotation).grown(2 / px if px else 0)
            painter.setPen(QPen(color, 1.0, Qt.PenStyle.DashLine))
            painter.drawRect(QRectF(box.left * px, box.top * px, box.width * px, box.height * px))
            return
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(palette.color(QPalette.ColorRole.Base))
        half = HANDLE_PX / 2
        for x, y in handles(annotation, frame):
            painter.drawRect(QRectF(x * px - half, y * px - half, HANDLE_PX, HANDLE_PX))


class AnnotationPicker(QObject):
    """Marks one annotation of a chart as selected, and finds the one at a place."""

    selection_changed = Signal()

    def __init__(self, chart: ChartView) -> None:
        super().__init__(chart)
        self.chart = chart
        self._selected = ""
        self._view = chart.plot_widget
        self._viewport = self._view.viewport()  # kept: events still come as it is deleted
        self.item = SelectionItem(self)
        self._viewport.installEventFilter(self)
        chart.rendered.connect(self._on_rendered)

    @property
    def px(self) -> float:
        """Pixels per point."""
        return self.chart._px(1.0)

    @property
    def frame(self) -> PageFrame | None:
        return self.chart.page_frame()

    @property
    def spec(self) -> ChartSpec | None:
        return self.chart.spec

    @property
    def selected(self) -> Annotation | None:
        spec = self.spec
        return spec.annotation(self._selected) if spec is not None and self._selected else None

    def select(self, annotation_id: str) -> None:
        """Mark the annotation with this id ("": none)."""
        self._selected = annotation_id
        self._refresh()

    def text_box(self, annotation: Annotation) -> Box:
        spec, frame = self.spec, self.frame
        assert spec is not None and frame is not None
        return text_box(spec, annotation, frame, self.chart.annotation_width(annotation))

    def at(self, position: QPointF) -> Annotation | None:
        """The annotation at ``position`` (in the chart), the one on top first."""
        spec, frame = self.spec, self.frame
        if spec is None or frame is None:
            return None
        point, reach = self.chart.page_point(position), REACH_PX / self.px
        for annotation in reversed(spec.annotations):
            text = annotation.kind is AnnotationKind.TEXT
            width = self.chart.annotation_width(annotation) if text else 0.0
            inside = annotation.id == self._selected
            if is_hit(spec, annotation, frame, point, reach, width=width, inside=inside):
                return annotation
        return None

    def _on_rendered(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        self.item.follow(self._view.ci.geometry())


class AnnotationMarker(AnnotationPicker):
    """For the preview of the Format dialog: shows which annotation is selected in the
    dialog's list. A click on another one picks it; nothing is moved here."""

    picked = Signal(str)
    active = False
    """True while the dialog lists the annotations."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if (
            self.active
            and watched is self._viewport
            and isinstance(event, QMouseEvent)
            and event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        ):
            found = self.at(event.position() + QPointF(self._view.pos()))
            if found is not None:
                self.picked.emit(found.id)
                return True
        return False


class AnnotationEditor(AnnotationPicker):
    added = Signal(object)
    """(annotation): a new arrow, line or rectangle was drawn."""
    text_placed = Signal(object)
    """(annotation): a new text has its place, and no text yet."""
    changed = Signal(object, str)
    """(annotation, "Move" or "Resize"): the annotation with its id was changed."""
    deleted = Signal(str)
    edit_requested = Signal(str)
    """(id): double-clicked, or Enter."""
    tool_changed = Signal()

    def __init__(self, chart: ChartView) -> None:
        super().__init__(chart)
        self.tool: AnnotationKind | None = None
        """The kind being added, while the chart waits for its place."""
        self._shown: ChartSpec | None = None
        """The spec with the user's last change, until the chart is drawn with it."""
        self._drag: _Drag | None = None
        self._nudge: tuple[Annotation, float, float] | None = None
        self._view.installEventFilter(self)

    # --- state ---------------------------------------------------------------------------

    @property
    def spec(self) -> ChartSpec | None:
        return self._shown if self._shown is not None else self.chart.spec

    def select(self, annotation_id: str) -> None:
        """Select the annotation with this id ("": none)."""
        if annotation_id == self._selected:
            return
        self._finish_nudge()
        self._selected = annotation_id
        found = self.selected
        # What a screen reader says about the chart.
        self._view.setAccessibleDescription(
            f"{found.kind.label} selected{': ' + found.text if found.text else ''}"
            if found is not None
            else ""
        )
        self._refresh()
        self.selection_changed.emit()

    def select_at(self, position: QPointF) -> Annotation | None:
        """Select what is at ``position`` in the chart (for a context menu)."""
        found = self.at(position)
        self.select(found.id if found is not None else "")
        return found

    # --- adding --------------------------------------------------------------------------

    def start(self, kind: AnnotationKind) -> None:
        """Wait for the user to place an annotation of ``kind``."""
        self.select("")
        self.tool = kind
        self._view.setFocus(Qt.FocusReason.OtherFocusReason)
        self._view.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.tool_changed.emit()

    def cancel(self) -> None:
        """Stop adding, or let go of what is being dragged."""
        self._drag = None
        self._nudge = None
        self._shown = None
        self._stop_tool()
        self._refresh()

    def _stop_tool(self) -> None:
        if self.tool is not None:
            self.tool = None
            self._view.viewport().unsetCursor()
            self.tool_changed.emit()

    def _add(self, annotation: Annotation) -> None:
        self._stop_tool()
        if annotation.kind is AnnotationKind.TEXT:
            self._refresh()
            self.text_placed.emit(annotation)
            return
        self._show(annotation)
        self.added.emit(annotation)
        self.select(annotation.id)

    def _add_in_middle(self) -> None:
        frame = self.frame
        if self.tool is None or frame is None:
            return
        kind, center = self.tool, frame.plot.center
        placed = new_annotation(kind, frame, center)
        if kind is not AnnotationKind.TEXT:
            # Its middle in the middle, not its start.
            x, y = Box.around(frame.points(placed)).center
            placed = moved(placed, frame, center[0] - x, center[1] - y)
        self._add(placed)

    # --- showing -------------------------------------------------------------------------

    def _on_rendered(self) -> None:
        shown, spec = self._shown, self.chart.spec
        if shown is not None and spec is not None and shown.id != spec.id:
            self._drag = self._nudge = None  # another graph
        if self._drag is None and self._nudge is None:
            self._shown = None
        if self._selected and self.selected is None:
            self.select("")  # deleted, or another graph
        self._refresh()

    def _show(self, annotation: Annotation) -> None:
        """Show the chart with ``annotation`` as it is now."""
        spec = self.spec
        if spec is not None:
            self._shown = spec.with_annotation(annotation)
            self._refresh()

    def _refresh(self) -> None:
        page = self._view.ci.geometry()
        self.chart.annotations.set_spec(self.spec, page)
        self.item.follow(page)

    # --- mouse ---------------------------------------------------------------------------

    def _handle_at(self, position: QPointF) -> int | None:
        annotation, frame = self.selected, self.frame
        if annotation is None or frame is None:
            return None
        point, reach = self.chart.page_point(position), (HANDLE_PX / 2 + 2) / self.px
        found = [
            (math.dist(point, handle), i) for i, handle in enumerate(handles(annotation, frame))
        ]
        near = min(found, default=None)
        return near[1] if near is not None and near[0] <= reach * math.sqrt(2) else None

    def _press(self, position: QPointF) -> bool:
        frame = self.frame
        if frame is None:
            return False
        point = self.chart.page_point(position)
        if self.tool is not None:
            self._drag = _Drag(point)
            return True
        self._finish_nudge()
        handle = self._handle_at(position)
        annotation = self.selected if handle is not None else self.at(position)
        self.select(annotation.id if annotation is not None else "")
        if annotation is None:
            return False
        self._view.setFocus(Qt.FocusReason.MouseFocusReason)
        self._drag = _Drag(point, annotation, handle)
        return True

    def _move(self, position: QPointF, shift: bool) -> None:
        drag, frame = self._drag, self.frame
        if drag is None or frame is None:
            return
        point = self.chart.page_point(position)
        if not drag.going and math.dist(point, drag.start) * self.px < DRAG_PX:
            return
        drag.going = True
        if drag.annotation is None:
            assert self.tool is not None
            if self.tool is AnnotationKind.TEXT:
                return
            if shift:
                straight = squared if self.tool is AnnotationKind.RECTANGLE else snapped
                point = straight(drag.start, point)
            new = new_annotation(self.tool, frame, drag.start, point)
            if drag.result is not None:
                new = replace(new, id=drag.result.id)
            drag.result = new
        elif drag.handle is not None:
            drag.result = with_handle(drag.annotation, frame, drag.handle, point, straight=shift)
        else:
            dx, dy = point[0] - drag.start[0], point[1] - drag.start[1]
            if shift:
                dx, dy = (dx, 0.0) if abs(dx) >= abs(dy) else (0.0, dy)
            drag.result = moved(drag.annotation, frame, dx, dy)
        self._show(drag.result)

    def _release(self) -> None:
        drag, self._drag = self._drag, None
        frame = self.frame
        if drag is None or frame is None:
            return
        if drag.annotation is None:
            if self.tool is not None:
                self._add(drag.result or new_annotation(self.tool, frame, drag.start))
        elif drag.result is not None and drag.result != drag.annotation:
            verb = "Move" if drag.handle is None else "Resize"
            self.changed.emit(drag.result, verb)

    def _hover(self, position: QPointF) -> None:
        if self.tool is not None:
            return
        viewport = self._view.viewport()
        if self._handle_at(position) is not None:
            viewport.setCursor(Qt.CursorShape.CrossCursor)
        elif self.at(position) is not None:
            viewport.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            viewport.unsetCursor()

    # --- keyboard ------------------------------------------------------------------------

    def _wants(self, event: QKeyEvent) -> bool:
        """True for a key that is the selected annotation's (or the tool's) now, so that no
        shortcut of the window takes it (Delete clears cells of the table)."""
        key = Qt.Key(event.key())
        shift_only = not (event.modifiers() & ~_PLAIN)
        if not shift_only:
            return False
        if self.tool is not None:
            return key in (Qt.Key.Key_Escape, *_ENTER)
        if self.selected is None:
            return False
        return key in (*_ARROWS, *_ENTER, *_DELETE, Qt.Key.Key_Escape)

    def _key(self, event: QKeyEvent) -> bool:
        key = Qt.Key(event.key())
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and self.tool is None:
            return self._step(-1 if key == Qt.Key.Key_Backtab else 1)
        if not self._wants(event):
            return False
        if key == Qt.Key.Key_Escape:
            if self.tool is not None or self._drag is not None:
                self.cancel()
            else:
                self.select("")
            return True
        if self.tool is not None:
            self._add_in_middle()
            return True
        annotation = self.selected
        assert annotation is not None
        if key in _ENTER:
            self._finish_nudge()
            self.edit_requested.emit(annotation.id)
        elif key in _DELETE:
            self._nudge = None
            self.deleted.emit(annotation.id)
        else:
            step = BIG_STEP_PT if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else STEP_PT
            dx, dy = _ARROWS[key]
            self._push(dx * step, dy * step)
        return True

    def _step(self, by: int) -> bool:
        """Select the next annotation shown, or none after the last (then the focus goes
        on to the next widget)."""
        ids = self._shown_ids()
        at = ids.index(self._selected) + by if self._selected in ids else -1
        if 0 <= at < len(ids):
            self.select(ids[at])
            return True
        self.select("")
        return False

    def _shown_ids(self) -> list[str]:
        spec, frame = self.spec, self.frame
        if spec is None or frame is None:
            return []
        return [a.id for a in spec.annotations if is_shown(spec, a, frame)]

    def _push(self, dx: float, dy: float) -> None:
        """Move the selected annotation; one undo step for as long as the key is down."""
        annotation, frame = self.selected, self.frame
        if annotation is None or frame is None:
            return
        start, x, y = self._nudge if self._nudge is not None else (annotation, 0.0, 0.0)
        self._nudge = (start, x + dx, y + dy)
        self._show(moved(start, frame, x + dx, y + dy))

    def _finish_nudge(self) -> None:
        nudge, self._nudge = self._nudge, None
        if nudge is None:
            return
        annotation = self.selected
        if annotation is not None and annotation != nudge[0]:
            self.changed.emit(annotation, "Move")

    # --- events --------------------------------------------------------------------------

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched is self._viewport:
            return self._mouse_event(event)
        kind = event.type()
        if isinstance(event, QKeyEvent):
            if kind == QEvent.Type.ShortcutOverride and self._wants(event):
                event.accept()
                return True
            if kind == QEvent.Type.KeyPress:
                return self._key(event)
            if kind == QEvent.Type.KeyRelease and not event.isAutoRepeat():
                self._finish_nudge()
        elif isinstance(event, QFocusEvent):
            if event.lostFocus():
                self._finish_nudge()
            elif event.reason() in _BY_TAB:
                ids = self._shown_ids()
                if ids:
                    backwards = event.reason() == Qt.FocusReason.BacktabFocusReason
                    self.select(ids[-1 if backwards else 0])
        return False

    def _mouse_event(self, event: QEvent) -> bool:
        if not isinstance(event, QMouseEvent) or self.chart.spec is None:
            return False
        kind = event.type()
        position = event.position() + QPointF(self._view.pos())
        left = event.button() == Qt.MouseButton.LeftButton
        if kind == QEvent.Type.MouseButtonPress and left:
            return self._press(position)
        if kind == QEvent.Type.MouseMove:
            if self._drag is not None:
                self._move(position, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                return True
            self._hover(position)
            return self.tool is not None
        if kind == QEvent.Type.MouseButtonRelease and left and self._drag is not None:
            self._release()
            return True
        if kind == QEvent.Type.MouseButtonDblClick and left:
            if self.tool is not None:
                return self._press(position)
            found = self.at(position)
            if found is not None:
                self.select(found.id)
                self.edit_requested.emit(found.id)
                return True
        return False


_ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)
_BY_TAB = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
_DELETE = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
_PLAIN = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier

__all__ = ("AnnotationEditor", "AnnotationMarker", "AnnotationPicker", "SelectionItem")
