"""Adding, moving, resizing and picking the annotations of a graph or a layout on screen
(SPEC.md, Graphs: annotations; Layouts).

:class:`AnnotationEditor` watches the mouse and the keyboard of what shows them
(:class:`AnnotationHost`): a :class:`~curvis.charts.render_qt.chart_view.ChartView` or a
:class:`~curvis.charts.render_qt.layout_view.LayoutView`. It changes nothing in the
document: it says what the user did (:attr:`~AnnotationEditor.added`,
:attr:`~AnnotationEditor.changed`, …), and the owner turns that into undoable commands.
Until the chart is drawn again, it shows the annotations as the user left them.

- **Adding.** After :meth:`~AnnotationEditor.start`, the user drags from one end to the
  other (or clicks, for one of a default size). Enter puts it in the middle of the plot
  and Esc cancels.
- **Mouse.** A click selects, a drag moves, a drag on a handle resizes; Shift keeps lines
  at a multiple of 45°, rectangles square, and moves level or upright. A double-click
  edits. A click with Ctrl or Shift adds an annotation to those selected, or takes it out;
  they are then moved, deleted and lined up (:meth:`~AnnotationEditor.align`) together.
- **Lines and bands across the plot** snap to the ticks of their axis while they are
  dragged. New ones are not placed here: their values are typed in a field on the graph.
- **Keyboard.** Tab goes through the annotations and then on to the next widget; the arrow
  keys move the selected one (Shift: further), Enter edits it, Delete removes it and Esc
  lets it go. Ctrl+A selects all of them once one is selected.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol, cast

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QFocusEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QGraphicsItem,
    QGraphicsLayoutItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

from curvis.charts.annotations import (
    Align,
    Box,
    PageFrame,
    Point,
    handles,
    is_hit,
    is_shown,
    lined_up,
    moved,
    new_annotation,
    snap_point,
    snap_shift,
    snapped,
    squared,
    text_box,
    with_handle,
)
from curvis.charts.spec import Annotation, AnnotationKind, ChartSpec

HANDLE_PX = 8.0
REACH_PX = 6.0
"""An annotation is picked this close to it, in pixels."""
SNAP_PX = 6.0
"""A line or an edge of a band across the plot goes to a tick this close, in pixels."""
DRAG_PX = 3.0
"""The pointer moves at least this far before a press becomes a drag."""
STEP_PT, BIG_STEP_PT = 1.0, 10.0
"""How far an arrow key moves an annotation, without and with Shift."""

_NONE = Qt.KeyboardModifier.NoModifier
_ADDING = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
_ARROWS = {
    Qt.Key.Key_Left: (-1, 0),
    Qt.Key.Key_Right: (1, 0),
    Qt.Key.Key_Up: (0, -1),
    Qt.Key.Key_Down: (0, 1),
}


class AnnotationHost(Protocol):
    """What shows the annotations: a widget, whose places are given in pixels."""

    @property
    def spec(self) -> ChartSpec | None:
        """The graph with the annotations (for a layout: its page as one)."""

    @property
    def rendered(self) -> Any:
        """Signal: it was drawn again."""

    @property
    def annotation_canvas(self) -> QWidget:
        """The widget in it that has the mouse and the keyboard."""

    @property
    def annotation_layer(self) -> Any:
        """The graphics item the selection is drawn in (None: the host paints it itself,
        with :func:`paint_selection`)."""

    @property
    def annotation_px(self) -> float:
        """Pixels per point."""

    def page_frame(self) -> PageFrame | None: ...
    def page_point(self, position: QPointF) -> Point: ...
    def from_page(self, point: Point) -> QPointF: ...
    def annotation_width(self, annotation: Annotation) -> float: ...
    def series_at(self, position: QPointF) -> tuple[str, ...]: ...
    def draw_annotations(self, spec: ChartSpec | None) -> None: ...
    def palette(self) -> QPalette: ...


@dataclass
class _Drag:
    start: Point
    annotation: Annotation | None = None
    """As it was (None: a new one is being drawn)."""
    handle: int | None = None
    """The handle dragged (None: the whole annotation)."""
    group: tuple[Annotation, ...] = ()
    """All that move with it, as they were."""
    toggle: str = ""
    """Without a drag, this one is added to the selection or taken out of it."""
    going: bool = False
    result: Annotation | None = None
    """The new annotation, or the one resized."""
    results: tuple[Annotation, ...] = ()
    """The group, moved."""


def paint_selection(painter: QPainter, editor: AnnotationPicker) -> None:
    """The handles of the selected annotation, or the box round a selected text; a box
    round each when several are selected. The painter starts at the corner of the page."""
    frame, spec = editor.frame, editor.spec
    if frame is None or spec is None:
        return
    px = editor.px
    palette = editor.chart.palette()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    color = palette.color(QPalette.ColorRole.Highlight)
    selection = [a for a in editor.selection if is_shown(spec, a, frame)]
    boxed = [a for a in selection if a.kind is AnnotationKind.TEXT or len(editor.selection) > 1]
    for annotation in boxed:
        text = annotation.kind is AnnotationKind.TEXT
        box = editor.text_box(annotation) if text else Box.around(frame.points(annotation))
        box = box.grown((2 if text else 4) / px if px else 0)
        painter.setPen(QPen(color, 1.0, Qt.PenStyle.DashLine))
        painter.drawRect(QRectF(box.left * px, box.top * px, box.width * px, box.height * px))
    if boxed or not selection:
        return
    [annotation] = selection
    painter.setPen(QPen(color, 1.5))
    painter.setBrush(palette.color(QPalette.ColorRole.Base))
    half = HANDLE_PX / 2
    for x, y in handles(annotation, frame):
        painter.drawRect(QRectF(x * px - half, y * px - half, HANDLE_PX, HANDLE_PX))


class SelectionItem(QGraphicsItem):
    """The selection over a chart."""

    def __init__(self, editor: AnnotationPicker, layer: QGraphicsItem) -> None:
        super().__init__(layer)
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
        paint_selection(painter, self._editor)


class AnnotationPicker(QObject):
    """Marks one annotation of a chart as selected, and finds the one at a place."""

    selection_changed = Signal()

    def __init__(self, chart: AnnotationHost) -> None:
        super().__init__(cast(QObject, chart))
        self.chart = chart
        self._selected = ""
        self._view = view = chart.annotation_canvas
        # Kept: events still come as it is deleted.
        self._viewport = view.viewport() if isinstance(view, QAbstractScrollArea) else view
        layer = chart.annotation_layer
        self._layer: QGraphicsLayoutItem | None = layer
        self.item = SelectionItem(self, layer) if layer is not None else None
        self._viewport.installEventFilter(self)
        chart.rendered.connect(self._on_rendered)

    @property
    def px(self) -> float:
        """Pixels per point."""
        return self.chart.annotation_px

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

    @property
    def selection(self) -> tuple[Annotation, ...]:
        """All that are selected, the one with the options (:attr:`selected`) among them."""
        return (self.selected,) if self.selected is not None else ()

    def select(self, annotation_id: str) -> None:
        """Mark the annotation with this id ("": none)."""
        self._selected = annotation_id
        self._refresh()

    def text_box(self, annotation: Annotation) -> Box:
        spec, frame = self.spec, self.frame
        assert spec is not None and frame is not None
        return text_box(spec, annotation, frame, self.chart.annotation_width(annotation))

    def at(self, position: QPointF) -> Annotation | None:
        """The annotation at ``position`` (in the chart), the one on top first. Bands are
        behind the data: a series there is not theirs, unless the band is selected."""
        spec, frame = self.spec, self.frame
        if spec is None or frame is None:
            return None
        point, reach = self.chart.page_point(position), REACH_PX / self.px
        selected = {a.id for a in self.selection}
        # The last is on top, and the bands are under all others (sorted is stable).
        for annotation in sorted(reversed(spec.annotations), key=lambda a: a.kind.is_band):
            text = annotation.kind is AnnotationKind.TEXT
            width = self.chart.annotation_width(annotation) if text else 0.0
            inside = annotation.id in selected
            if not is_hit(spec, annotation, frame, point, reach, width=width, inside=inside):
                continue
            if annotation.kind.is_band and not inside and self.chart.series_at(position):
                return None
            return annotation
        return None

    def _on_rendered(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        if self.item is not None and self._layer is not None:
            self.item.follow(self._layer.geometry())
        else:
            self._view.update()

    def _place(self, event: QMouseEvent) -> QPointF:
        """Where a mouse event is, in the host."""
        inside = cast(object, self._view) is not self.chart
        return event.position() + QPointF(self._view.pos()) if inside else event.position()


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
            found = self.at(self._place(event))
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
    """(annotations, "Move", "Resize" or "Align"): those with their ids were changed."""
    deleted = Signal(object)
    """(ids)"""
    edit_requested = Signal(str)
    """(id): double-clicked, or Enter."""
    tool_changed = Signal()
    reached = Signal(QRectF)
    """(where, in the host): the keyboard selected or moved something there."""

    def __init__(self, chart: AnnotationHost, *, takes_tab: bool = True) -> None:
        """``takes_tab``: Tab goes through the annotations (False: the host does that)."""
        super().__init__(chart)
        self.tool: AnnotationKind | None = None
        """The kind being added, while the chart waits for its place."""
        self._shown: ChartSpec | None = None
        """The spec with the user's last change, until the chart is drawn with it."""
        self._drag: _Drag | None = None
        self._nudge: tuple[tuple[Annotation, ...], float, float] | None = None
        self._others: frozenset[str] = frozenset()
        """The ids selected with :attr:`_selected`."""
        self._takes_tab = takes_tab
        self._view.installEventFilter(self)

    # --- state ---------------------------------------------------------------------------

    @property
    def spec(self) -> ChartSpec | None:
        return self._shown if self._shown is not None else self.chart.spec

    @property
    def selection(self) -> tuple[Annotation, ...]:
        spec = self.spec
        ids = self._others | {self._selected}
        return tuple(a for a in spec.annotations if a.id in ids) if spec is not None else ()

    def select(self, annotation_id: str, *others: str) -> None:
        """Select the annotation with this id ("": none), and ``others`` with it."""
        with_it = frozenset(others) - {annotation_id}
        if (annotation_id, with_it) == (self._selected, self._others):
            return
        self._finish_nudge()
        self._selected, self._others = annotation_id, with_it
        found = self.selected
        # What a screen reader says about the chart.
        said = ""
        if with_it:
            said = f"{len(self.selection)} annotations selected"
        elif found is not None:
            said = f"{found.kind.label} selected{': ' + found.shown_text if found.text else ''}"
        self._view.setAccessibleDescription(said)
        self._refresh()
        self.selection_changed.emit()

    def select_at(self, position: QPointF) -> Annotation | None:
        """Select what is at ``position`` in the chart (for a context menu)."""
        found = self.at(position)
        if found is not None and found in self.selection:
            self.select(found.id, *self._others, self._selected)  # still all of them
        else:
            self.select(found.id if found is not None else "")
        return found

    def _toggle(self, annotation_id: str) -> None:
        """Add an annotation to the selection, or take it out."""
        ids = [a.id for a in self.selection]
        if annotation_id not in ids:
            self.select(annotation_id, *ids)
            return
        ids.remove(annotation_id)
        first = self._selected if self._selected in ids else ids[-1] if ids else ""
        self.select(first, *ids)

    def preview(self, annotation: Annotation) -> None:
        """Show the chart with ``annotation``, without changing it (:meth:`cancel` ends it)."""
        self._show((annotation,))

    def align(self, how: Align) -> None:
        """Line up the selected annotations with each other, or a single one in the plot."""
        spec, frame = self.spec, self.frame
        if spec is None or frame is None or not self.selection:
            return
        self._finish_nudge()
        old = self.selection
        new = lined_up(spec, old, frame, how, self.chart.annotation_width)
        if new != old:
            self._show(new)
            self.changed.emit(new, "Align")

    # --- adding --------------------------------------------------------------------------

    def start(self, kind: AnnotationKind) -> None:
        """Wait for the user to place an annotation of ``kind``."""
        self.select("")
        self.tool = kind
        self._view.setFocus(Qt.FocusReason.OtherFocusReason)
        self._viewport.setCursor(Qt.CursorShape.CrossCursor)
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
            self._viewport.unsetCursor()
            self.tool_changed.emit()

    def _add(self, annotation: Annotation) -> None:
        self._stop_tool()
        if annotation.kind is AnnotationKind.TEXT:
            self._refresh()
            self.text_placed.emit(annotation)
            return
        self._show((annotation,))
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
        self.show_reached()

    # --- showing -------------------------------------------------------------------------

    def _on_rendered(self) -> None:
        shown, spec = self._shown, self.chart.spec
        if shown is not None and spec is not None and shown.id != spec.id:
            self._drag = self._nudge = None  # another graph
        if self._drag is None and self._nudge is None:
            self._shown = None
        ids = [a.id for a in self.selection]
        if self._selected and self._selected not in ids:
            self.select(ids[-1] if ids else "", *ids)  # deleted, or another graph
        self._refresh()

    def _show(self, annotations: Sequence[Annotation]) -> None:
        """Show the chart with ``annotations`` as they are now."""
        spec = self.spec
        if spec is not None:
            for annotation in annotations:
                spec = spec.with_annotation(annotation)
            self._shown = spec
            self._refresh()

    def _refresh(self) -> None:
        self.chart.draw_annotations(self.spec)
        super()._refresh()

    # --- mouse ---------------------------------------------------------------------------

    def _handle_at(self, position: QPointF) -> int | None:
        annotation, frame = self.selected, self.frame
        if annotation is None or frame is None or self._others:
            return None
        point, reach = self.chart.page_point(position), (HANDLE_PX / 2 + 2) / self.px
        found = [
            (math.dist(point, handle), i) for i, handle in enumerate(handles(annotation, frame))
        ]
        near = min(found, default=None)
        return near[1] if near is not None and near[0] <= reach * math.sqrt(2) else None

    def _press(self, position: QPointF, modifiers: Qt.KeyboardModifier = _NONE) -> bool:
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
        adding = handle is None and bool(modifiers & _ADDING)
        if annotation is None:
            if not adding:  # a miss while picking several keeps them
                self.select("")
            return False
        selected = annotation in self.selection
        if not selected and not adding:
            self.select(annotation.id)
        self._view.setFocus(Qt.FocusReason.MouseFocusReason)
        # What was selected moves along with it; Shift may also keep a move level, so what a
        # click with it means is only known when the button is let go.
        group = self.selection if selected or adding else (annotation,)
        if annotation not in group:
            group = (*group, annotation)
        toggle = annotation.id if adding else ""
        self._drag = _Drag(point, annotation, handle, group, toggle)
        return True

    def _move(self, position: QPointF, shift: bool) -> None:
        drag, frame = self._drag, self.frame
        spec = self.spec
        if drag is None or frame is None or spec is None:
            return
        point, reach = self.chart.page_point(position), SNAP_PX / self.px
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
            own = frame.of(drag.annotation)
            point = snap_point(spec, drag.annotation.kind, own, point, reach)
            drag.result = with_handle(drag.annotation, frame, drag.handle, point, straight=shift)
        else:
            dx, dy = point[0] - drag.start[0], point[1] - drag.start[1]
            if shift:
                dx, dy = (dx, 0.0) if abs(dx) >= abs(dy) else (0.0, dy)
            if drag.toggle and drag.annotation not in self.selection:
                self._toggle(drag.annotation.id)
            if len(drag.group) == 1:
                dx, dy = snap_shift(spec, drag.annotation, frame, dx, dy, reach)
            drag.results = tuple(moved(a, frame, dx, dy) for a in drag.group)
            self._show(drag.results)
            return
        self._show((drag.result,))

    def _release(self) -> None:
        drag, self._drag = self._drag, None
        frame = self.frame
        if drag is None or frame is None:
            return
        if drag.annotation is None:
            if self.tool is not None:
                self._add(drag.result or new_annotation(self.tool, frame, drag.start))
        elif drag.toggle and not drag.going:
            self._toggle(drag.toggle)
        elif drag.result is not None and drag.result != drag.annotation:
            self.changed.emit((drag.result,), "Resize")
        elif drag.results and drag.results != drag.group:
            self.changed.emit(drag.results, "Move")
        elif not drag.going and self._others:
            self.select(drag.annotation.id)  # a plain click on one of several

    def _hover(self, position: QPointF) -> None:
        if self.tool is not None:
            return
        viewport = self._viewport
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
        if event.matches(QKeySequence.StandardKey.SelectAll):
            return self.tool is None and self.selected is not None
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
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and self.tool is None and self._takes_tab:
            return self._step(-1 if key == Qt.Key.Key_Backtab else 1)
        if not self._wants(event):
            return False
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select(self._selected, *self.shown_ids())
            return True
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
            self.deleted.emit(tuple(a.id for a in self.selection))
        else:
            step = BIG_STEP_PT if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else STEP_PT
            dx, dy = _ARROWS[key]
            self._push(dx * step, dy * step)
        return True

    def _step(self, by: int) -> bool:
        """Select the next annotation shown, or none after the last (then the focus goes
        on to the next widget)."""
        ids = self.shown_ids()
        at = ids.index(self._selected) + by if self._selected in ids else -1
        if 0 <= at < len(ids):
            self.select(ids[at])
            self.show_reached()
            return True
        self.select("")
        return False

    def show_reached(self) -> None:
        """Say where the selection is, so that it can be scrolled into view."""
        frame = self.frame
        if frame is None or not self.selection:
            return
        boxes = [
            self.text_box(a) if a.kind is AnnotationKind.TEXT else Box.around(frame.points(a))
            for a in self.selection
        ]
        left, top = min(b.left for b in boxes), min(b.top for b in boxes)
        right, bottom = max(b.right for b in boxes), max(b.bottom for b in boxes)
        self.reached.emit(
            QRectF(self.chart.from_page((left, top)), self.chart.from_page((right, bottom)))
        )

    def holds(self, position: QPointF) -> bool:
        """Whether a press at ``position`` is for an annotation, or for the tool."""
        return (
            self.tool is not None
            or self._handle_at(position) is not None
            or self.at(position) is not None
        )

    def shown_ids(self) -> list[str]:
        spec, frame = self.spec, self.frame
        if spec is None or frame is None:
            return []
        return [a.id for a in spec.annotations if is_shown(spec, a, frame)]

    def _push(self, dx: float, dy: float) -> None:
        """Move what is selected; one undo step for as long as the key is down."""
        frame = self.frame
        if self.selected is None or frame is None:
            return
        start, x, y = self._nudge if self._nudge is not None else (self.selection, 0.0, 0.0)
        self._nudge = (start, x + dx, y + dy)
        self._show([moved(a, frame, x + dx, y + dy) for a in start])
        self.show_reached()

    def _finish_nudge(self) -> None:
        nudge, self._nudge = self._nudge, None
        if nudge is None:
            return
        spec = self.spec
        found = [spec.annotation(a.id) for a in nudge[0]] if spec is not None else []
        now = tuple(a for a in found if a is not None)
        if len(now) == len(nudge[0]) and now != nudge[0]:
            self.changed.emit(now, "Move")

    # --- events --------------------------------------------------------------------------

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched is self._viewport and (
            isinstance(event, QMouseEvent) or watched is not self._view
        ):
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
            elif event.reason() in _BY_TAB and self._takes_tab:
                ids = self.shown_ids()
                if ids:
                    backwards = event.reason() == Qt.FocusReason.BacktabFocusReason
                    self.select(ids[-1 if backwards else 0])
                    self.show_reached()
        return False

    def _mouse_event(self, event: QEvent) -> bool:
        if not isinstance(event, QMouseEvent) or self.chart.spec is None:
            return False
        kind = event.type()
        position = self._place(event)
        left = event.button() == Qt.MouseButton.LeftButton
        if kind == QEvent.Type.MouseButtonPress and left:
            return self._press(position, event.modifiers())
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

__all__ = (
    "AnnotationEditor",
    "AnnotationHost",
    "AnnotationMarker",
    "AnnotationPicker",
    "SelectionItem",
    "paint_selection",
)
