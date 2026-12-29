"""The zoom of the graph in the Graph panel and of the page of a layout (SPEC.md, Graphs,
Zoom; docs/DESIGN.md, section 7).

:class:`PageZoom` holds the widget that shows the page (:class:`ZoomedPage`: a chart or a
layout) in a scroll area, with a slider and the percentage under it. The widget becomes as
large as the zoom asks, so everything in it (selecting, dragging, snapping, tooltips, fields
to type in) works as at any other size, and scrolling only moves it.

Only the view changes: the zoom is not in the document. It is kept for each graph and layout
(:meth:`PageZoom.show_page`) for as long as the project is open.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Protocol, cast

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QPointF,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QKeyEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QFrame,
    QHBoxLayout,
    QMenu,
    QScrollArea,
    QScrollBar,
    QSlider,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvis.ui.theme import control_border

MIN_ZOOM, MAX_ZOOM = 0.25, 4.0
STEPS = (0.25, 1 / 3, 0.5, 2 / 3, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0)
"""Where *Zoom in* and *Zoom out* go."""
MENU_ZOOMS = (1.0, 2.0)
"""In the menu of the percentage, after *Fit*."""
SETTLE_MS = 120
"""The page is drawn sharp when the zoom has not changed this long."""
WHEEL_STEP = 1.2
"""How much one notch of the wheel zooms."""
REVEAL_PX = 16
"""Room left around what is scrolled into view."""
SLIDER_WIDTH = 150
SLIDER_REACH = 200
"""The slider goes from minus this to this: 100 for each doubling, 0 at 100%."""
CATCH = 6
"""The slider stops at 100% when it is dragged this close to it."""


class ZoomedPage(Protocol):
    """What shows the page: a widget (:class:`~curvis.charts.render_qt.chart_view.ChartView`,
    :class:`~curvis.charts.render_qt.layout_view.LayoutView`)."""

    @property
    def rendered(self) -> Any:
        """Signal: it was drawn again, perhaps with another size of the page."""

    @property
    def zoom_canvas(self) -> QWidget:
        """The widget in it that has the mouse and the keyboard."""

    @property
    def zoom_margin(self) -> int:
        """Pixels around the page."""

    @property
    def zoom_share(self) -> float: ...
    def full_size(self) -> QSizeF | None: ...
    def page_rect(self) -> QRectF: ...
    def zoom_to(self, share: float | None, size: QSize, *, hold: bool = False) -> None: ...
    def settle_zoom(self) -> None: ...
    def scrolled(self) -> None: ...


@dataclass(frozen=True)
class _Kept:
    """The zoom of one graph or layout."""

    share: float | None = None
    """None: fit."""
    center: tuple[float, float] = (0.5, 0.5)
    """What is in the middle, as shares of the page."""


def slider_value(share: float) -> int:
    """Where the slider stands for a zoom."""
    value = round(100 * math.log2(share)) if share > 0 else -SLIDER_REACH
    return max(-SLIDER_REACH, min(SLIDER_REACH, value))


class ZoomSlider(QSlider):
    """A slider with 100% in the middle, where halving and doubling are equally far."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setObjectName("zoomSlider")
        self.setAccessibleName("Zoom")
        self.setRange(-SLIDER_REACH, SLIDER_REACH)
        self.setSingleStep(10)
        self.setPageStep(50)
        self.setFixedWidth(SLIDER_WIDTH)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # the mouse leaves it on the graph
        self.setToolTip("Zoom")

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return QSize(SLIDER_WIDTH, 24)

    def _x(self, value: int) -> float:
        reach = self.width() - 2 * _KNOB
        return _KNOB + reach * (value + SLIDER_REACH) / (2 * SLIDER_REACH)

    def _value_at(self, x: float) -> int:
        reach = max(1, self.width() - 2 * _KNOB)
        value = round((x - _KNOB) / reach * 2 * SLIDER_REACH - SLIDER_REACH)
        return 0 if abs(value) <= CATCH else value

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.setValue(self._value_at(event.position().x()))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if self.isSliderDown():
            self.setValue(self._value_at(event.position().x()))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(False)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette, middle = self.palette(), self.height() / 2
        line = control_border(palette)
        painter.setPen(QPen(palette.color(QPalette.ColorRole.PlaceholderText), 1))
        x = math.floor(self._x(0)) + 0.5
        painter.drawLine(QPointF(x, middle - 7), QPointF(x, middle + 7))
        painter.setPen(QPen(line, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(
            QPointF(self._x(-SLIDER_REACH), middle), QPointF(self._x(SLIDER_REACH), middle)
        )
        at = QPointF(self._x(self.value()), middle)
        knob = palette.color(QPalette.ColorRole.Highlight)
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Window), 2))
        painter.setBrush(knob)
        painter.drawEllipse(at, _KNOB - 1.5, _KNOB - 1.5)
        if self.hasFocus():
            painter.setPen(QPen(knob, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(at, _KNOB - 0.75, _KNOB - 0.75)


_KNOB = 9
"""Half of the room of the slider's knob."""


class PercentButton(QToolButton):
    """The percentage, with a small ▾ close to it as on the toolbars."""

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.features &= ~QStyleOptionToolButton.ToolButtonFeature.HasMenu
        option.text = ""
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        palette = self.palette()
        painter.setPen(palette.color(QPalette.ColorRole.ButtonText))
        room = self.rect().adjusted(4, 0, -16, 0)
        aligned = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(room, int(aligned), self.text())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(palette.color(QPalette.ColorRole.PlaceholderText))
        at = QPointF(self.width() - 8.5, self.height() / 2 + 1)
        painter.drawPolygon(
            QPolygonF([at + QPointF(-3.5, -2), at + QPointF(3.5, -2), at + QPointF(0, 2)])
        )


class PageZoom(QWidget):
    """A page to zoom and scroll, with its slider."""

    zoomed = Signal()
    """The page has another size or place."""

    def __init__(self, page: ZoomedPage, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.page = page
        self._widget = widget = cast(QWidget, page)
        self._kept: dict[str, _Kept] = {}
        self._key = ""
        self._share: float | None = None
        self._full: QSizeF | None = None
        self._working = False
        self._center = (0.5, 0.5)
        """What is in the middle of the view, as shares of the page."""
        self._center_size = QSize()
        """The size of the view then: it is kept while the view gets another size."""
        self._pan: tuple[QPointF, int, int] | None = None
        """Where the pointer and the scroll bars were as the page was taken."""
        self._pan_button = Qt.MouseButton.NoButton
        self._space = False
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE_MS)
        self._settle.timeout.connect(self.settle)

        self.area = QScrollArea(self)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.area.setMinimumSize(widget.minimumSize())
        widget.setMinimumSize(0, 0)
        self.area.setWidget(widget)
        widget.setAutoFillBackground(False)
        self.area.viewport().setAutoFillBackground(False)
        self._bars = (self.area.horizontalScrollBar(), self.area.verticalScrollBar())
        for bar in self._bars:
            bar.setSingleStep(20)
            bar.valueChanged.connect(self._on_scrolled)

        self.bar = QWidget(self)
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(8, 2, 8, 2)
        row.setSpacing(4)
        self.slider = ZoomSlider(self.bar)
        self.slider.valueChanged.connect(self._on_slider)
        self.slider.sliderReleased.connect(self.settle)
        self.percent = PercentButton(self.bar)
        self.percent.setObjectName("zoomPercent")
        self.percent.setAutoRaise(True)
        self.percent.setToolTip("Zoom")
        self.percent.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.percent.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.percent.setMinimumWidth(self.percent.fontMetrics().horizontalAdvance("0000%") + 24)
        self.menu = QMenu(self.percent)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.percent.setMenu(self.menu)
        row.addStretch(1)
        row.addWidget(self.slider)
        row.addWidget(self.percent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.area, 1)
        layout.addWidget(self.bar)

        self._canvas = canvas = page.zoom_canvas
        # Where the pointer is over the page: Qt sends the mouse to the viewport of a view.
        self._under = canvas.viewport() if isinstance(canvas, QAbstractScrollArea) else canvas
        self._watched: list[QObject] = [widget, self.area.viewport()]
        self._watched += [w for w in (canvas, self._under) if w is not widget]
        for watched in self._watched:
            watched.installEventFilter(self)
        page.rendered.connect(self._on_rendered)
        self._show_share()

    # --- the zoom ------------------------------------------------------------------------

    @property
    def share(self) -> float | None:
        """The zoom chosen, or None for *Fit*."""
        return self._share

    @property
    def shown_share(self) -> float:
        """The zoom the page is shown at."""
        return self.page.zoom_share

    def show_page(self, key: str) -> None:
        """The page shows the graph or layout ``key`` now: give it the zoom it had."""
        if key == self._key:
            return
        self._keep()
        self.page.settle_zoom()
        self._settle.stop()
        self._key = key
        kept = self._kept.get(key, _Kept())
        self._share, self._full = kept.share, self.page.full_size()
        self._center = kept.center
        self._fill()

    def set_share(
        self, share: float | None, at: QPointF | None = None, *, hold: bool = True
    ) -> None:
        """Zoom to ``share`` (None: fit). What is ``at`` a place of the view (None: its
        middle) stays there."""
        if self.page.full_size() is None:
            return
        if share is not None:
            share = max(MIN_ZOOM, min(MAX_ZOOM, share))
        if share == self._share:
            self._show_share()
            return
        at = at if at is not None else self._middle()
        place = self._share_at(at)
        self._share = share
        self._lay_out(place, at, hold=hold)
        self._center = self._share_at(self._middle()) if share is not None else (0.5, 0.5)
        if hold:
            self._settle.start()

    def fit(self) -> None:
        self.set_share(None)

    def zoom_in(self) -> None:
        now = self._now
        self._zoom_by(max(1.0, next((s for s in STEPS if s > now * 1.005), now) / now))

    def zoom_out(self) -> None:
        now = self._now
        self._zoom_by(next((s for s in reversed(STEPS) if s < now * 0.995), now) / now)

    @property
    def _now(self) -> float:
        """The zoom now, not rounded to whole pixels as :attr:`shown_share` is."""
        return self._share if self._share is not None else self.shown_share

    def _zoom_by(self, factor: float, at: QPointF | None = None) -> None:
        """Zoom in (``factor`` above 1) or out, as far as the limits. *Fit* can be past them,
        and then zooming on in that direction does nothing."""
        now = self._now
        share = max(MIN_ZOOM, min(MAX_ZOOM, now * factor))
        if (share - now) * (factor - 1) > 0:
            self.set_share(share, at)

    def settle(self) -> None:
        """Draw the page sharp now."""
        self._settle.stop()
        self.page.settle_zoom()

    def reveal(self, rect: QRectF) -> None:
        """Scroll as little as needed to show ``rect`` of the page's widget; of one larger
        than the view, its start."""
        view = self.area.viewport().size()
        offset = self._widget.pos()
        for bar, low, high, room, moved in (
            (self._bars[0], rect.left(), rect.right(), view.width(), offset.x()),
            (self._bars[1], rect.top(), rect.bottom(), view.height(), offset.y()),
        ):
            start, end = low + moved - REVEAL_PX, high + moved + REVEAL_PX - room
            if start > 0 and end > 0:
                bar.setValue(bar.value() + math.ceil(min(start, end)))
            elif start < 0 and end < 0:
                bar.setValue(bar.value() + math.floor(start))

    # --- the page in the view ------------------------------------------------------------

    def _middle(self) -> QPointF:
        size = self.area.viewport().size()
        return QPointF(size.width() / 2, size.height() / 2)

    def _share_at(self, at: QPointF) -> tuple[float, float]:
        """What is ``at`` a place of the view, as shares of the page."""
        page = self.page.page_rect()
        point = at - QPointF(self._widget.pos()) - page.topLeft()
        return point.x() / max(1.0, page.width()), point.y() / max(1.0, page.height())

    def _keep(self) -> None:
        if self._key:
            self._kept[self._key] = _Kept(self._share, self._center)

    def _lay_out(self, place: tuple[float, float], at: QPointF, *, hold: bool) -> None:
        """Give the page its size, with ``place`` (shares of it) ``at`` a place of the view."""
        if self._working:
            return
        self._working = True
        try:
            full, view = self.page.full_size(), self.area.size()
            off, on = Qt.ScrollBarPolicy.ScrollBarAlwaysOff, Qt.ScrollBarPolicy.ScrollBarAlwaysOn
            width, height = view.width(), view.height()
            across = down = False
            size = view
            if self._share is not None and full is not None:
                around = 2 * self.page.zoom_margin
                wide = round(full.width() * self._share) + around
                high = round(full.height() * self._share) + around
                for _ in range(2):  # a scroll bar can make the other one necessary
                    across, down = wide > width, high > height
                    width = view.width() - (self._bars[1].sizeHint().width() if down else 0)
                    height = view.height() - (self._bars[0].sizeHint().height() if across else 0)
                size = QSize(max(wide, width), max(high, height))
            self.area.setHorizontalScrollBarPolicy(on if across else off)
            self.area.setVerticalScrollBarPolicy(on if down else off)
            self.page.zoom_to(self._share, size, hold=hold)
            page = self.page.page_rect()
            for bar, room, start, end, share, there in (
                (self._bars[0], width, page.x(), page.width(), place[0], at.x()),
                (self._bars[1], height, page.y(), page.height(), place[1], at.y()),
            ):
                whole = size.width() if bar is self._bars[0] else size.height()
                bar.setRange(0, max(0, whole - room))
                bar.setPageStep(room)
                bar.setValue(round(start + share * end - there))
        finally:
            self._working = False
        self._center_size = self.area.viewport().size()
        self._show_share()
        self.page.scrolled()
        self.zoomed.emit()

    def _on_scrolled(self) -> None:
        if self._working:
            return
        # Not while the view gets another size, or has nothing to show for a moment.
        if self.area.viewport().size() == self._center_size and self.page.full_size():
            self._center = self._share_at(self._middle())
        self.page.scrolled()
        self.zoomed.emit()

    def _on_rendered(self) -> None:
        """Follow another size of the page (*Page setup*, the size in the Format dialog)."""
        full = self.page.full_size()
        if full != self._full and not self._working:
            self._full = full
            self._fill()
        self._show_share()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._fill()

    def _fill(self) -> None:
        """Fit the page to a new size of the view, or keep its middle there."""
        layout = self.layout()
        if layout is not None and not self._working:
            layout.activate()
            self._lay_out(self._center, self._middle(), hold=False)

    # --- the slider and the percentage ---------------------------------------------------

    def _show_share(self) -> None:
        shown = self.page.full_size() is not None
        share = self.shown_share
        text = f"{round(100 * share)}%"
        self.bar.setEnabled(shown)
        self.percent.setText(text)
        self.percent.setAccessibleName(f"Zoom, {text}")
        self.slider.setAccessibleDescription(text)
        if slider_value(share) != self.slider.value():
            self.slider.blockSignals(True)
            self.slider.setValue(slider_value(share))
            self.slider.blockSignals(False)
            self.slider.update()

    def _on_slider(self, value: int) -> None:
        self.set_share(2 ** (value / 100))

    def _fill_menu(self) -> None:
        self.menu.clear()
        for share, text in ((None, "&Fit"), *((z, f"{round(100 * z)}%") for z in MENU_ZOOMS)):
            action = self.menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(share == self._share)
            action.triggered.connect(lambda _c=False, share=share: self.set_share(share))

    # --- the mouse and the keyboard ------------------------------------------------------

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched not in self._watched:
            return False
        kind = event.type()
        if isinstance(event, QWheelEvent):
            return self._wheel(event)
        if isinstance(event, QNativeGestureEvent):
            return self._pinch(event)
        if isinstance(event, QMouseEvent):
            return self._mouse(event)
        if isinstance(event, QKeyEvent):
            return self._key_event(event)
        if kind == QEvent.Type.FocusOut and watched is self._canvas:
            self._hold_space(False)
        return False

    @property
    def can_scroll(self) -> bool:
        return any(bar.maximum() > 0 for bar in self._bars)

    def _in_view(self, position: QPointF) -> QPointF:
        return self.area.viewport().mapFromGlobal(position)

    def _wheel(self, event: QWheelEvent) -> bool:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            notches = event.angleDelta().y() / 120
            if notches and event.buttons() == Qt.MouseButton.NoButton:
                self._zoom_by(WHEEL_STEP**notches, self._in_view(event.globalPosition()))
            event.accept()
            return True
        if not self.can_scroll:
            return False
        delta = event.angleDelta()
        bar: QScrollBar = self._bars[0 if abs(delta.x()) > abs(delta.y()) else 1]
        QCoreApplication.sendEvent(bar, event)
        event.accept()
        return True

    def _pinch(self, event: QNativeGestureEvent) -> bool:
        if event.gestureType() != Qt.NativeGestureType.ZoomNativeGesture:
            return False
        self._zoom_by(max(0.1, 1 + event.value()), self._in_view(event.globalPosition()))
        event.accept()
        return True

    def _mouse(self, event: QMouseEvent) -> bool:
        kind, button = event.type(), event.button()
        if self._pan is not None:
            if kind == QEvent.Type.MouseMove:
                start, x, y = self._pan
                by = (event.globalPosition() - start).toPoint()
                self._bars[0].setValue(x - by.x())
                self._bars[1].setValue(y - by.y())
            elif kind == QEvent.Type.MouseButtonRelease and button == self._pan_button:
                self._pan = None
                self._show_cursor()
            return True
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            by_space = self._space and button == Qt.MouseButton.LeftButton
            middle = button == Qt.MouseButton.MiddleButton
            free = event.buttons() == button  # nothing else is being dragged
            if (by_space or middle) and free and self.can_scroll:
                values = (self._bars[0].value(), self._bars[1].value())
                self._pan, self._pan_button = (event.globalPosition(), *values), button
                self._show_cursor()
                return True
            return by_space
        # With Space held the page is only moved.
        return self._space and event.buttons() == Qt.MouseButton.NoButton

    def _key_event(self, event: QKeyEvent) -> bool:
        if event.key() != Qt.Key.Key_Space or event.type() == QEvent.Type.ShortcutOverride:
            return False
        if event.modifiers() or not self._canvas.hasFocus():
            if event.type() == QEvent.Type.KeyRelease:
                self._hold_space(False)
            return False
        if not event.isAutoRepeat():
            self._hold_space(event.type() == QEvent.Type.KeyPress)
        return True

    def _hold_space(self, held: bool) -> None:
        if held != self._space:
            self._space = held
            self._show_cursor()

    def _show_cursor(self) -> None:
        if self._pan is not None:
            self._under.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self._space and self.can_scroll:
            self._under.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self._under.unsetCursor()


__all__ = ("MAX_ZOOM", "MIN_ZOOM", "STEPS", "PageZoom", "ZoomSlider", "ZoomedPage", "slider_value")
