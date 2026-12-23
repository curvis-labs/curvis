"""The annotations of a graph on screen: one graphics item over the whole page, and one
behind the data for the bands.

It draws what :mod:`curvis.charts.annotations` says, as the export does
(``render_mpl.annotations``), from where the plot is on the page when it is painted, so
it follows every change of the layout. Moving and editing them is
:mod:`curvis.charts.render_qt.annotation_editor`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem

from curvis.charts.annotations import (
    DASHES,
    Drawn,
    Outline,
    PageFrame,
    TextLine,
    drawing,
)
from curvis.charts.spec import ChartSpec

type DrawText = Callable[[QPainter, TextLine, float], None]
"""(painter, line, pixels per point)"""


def paint_shapes(
    painter: QPainter, shapes: Iterable[Drawn], scale: float, draw_text: DrawText
) -> None:
    """Paint ``shapes``, whose places are in points from where the painter starts, with
    ``scale`` pixels per point."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for shape in shapes:
        if isinstance(shape, TextLine):
            painter.setPen(QColor(shape.color))
            draw_text(painter, shape, scale)
        else:
            _outline(painter, shape, scale)


def _outline(painter: QPainter, shape: Outline, scale: float) -> None:
    polygon = QPolygonF([QPointF(x * scale, y * scale) for x, y in shape.points])
    if shape.color is None:
        painter.setPen(Qt.PenStyle.NoPen)
    else:
        pen = QPen(QColor(shape.color), shape.width * scale)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        if shape.style in DASHES:
            pen.setDashPattern(list(DASHES[shape.style]))
        painter.setPen(pen)
    if shape.fill is None:
        painter.setBrush(Qt.BrushStyle.NoBrush)
    else:
        fill = QColor(shape.fill)
        fill.setAlphaF(shape.fill_alpha)
        painter.setBrush(fill)
    for clip in shape.clip or (None,):
        painter.save()
        if clip is not None:
            painter.setClipRect(
                QRectF(
                    QPointF(clip.left * scale, clip.top * scale),
                    QPointF(clip.right * scale, clip.bottom * scale),
                ),
                Qt.ClipOperation.IntersectClip,
            )
        if shape.closed:
            painter.drawPolygon(polygon)
        else:
            painter.drawPolyline(polygon)
        painter.restore()


class AnnotationsItem(QGraphicsItem):
    """The annotations of the chart, in the pixels of its page."""

    def __init__(
        self,
        parent: QGraphicsItem,
        frame: Callable[[], PageFrame | None],
        scale: Callable[[], float],
        draw_text: DrawText,
        *,
        behind: bool = False,
    ) -> None:
        super().__init__(parent)
        self._frame, self._scale, self._draw_text = frame, scale, draw_text
        self.spec: ChartSpec | None = None
        self._rect = QRectF()
        self._behind = behind
        self.setZValue(-1 if behind else 2000)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def set_spec(self, spec: ChartSpec | None, page: QRectF) -> None:
        if page != self._rect:
            self.prepareGeometryChange()
            self._rect = QRectF(page)
        self.spec = spec
        shown = spec.annotations if spec is not None else ()
        self.setVisible(any(a.kind.is_band is self._behind for a in shown))
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 (Qt API)
        return self._rect

    def paint(
        self, painter: QPainter, _option: QStyleOptionGraphicsItem, _widget: Any = None
    ) -> None:
        frame = self._frame()
        if self.spec is None or frame is None:
            return
        scale = self._scale()
        paint_shapes(
            painter, drawing(self.spec, frame, behind=self._behind), scale, self._draw_text
        )


__all__ = ("AnnotationsItem", "paint_shapes")
