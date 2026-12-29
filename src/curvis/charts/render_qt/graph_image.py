"""A graph as an image, drawn off screen by a :class:`~curvis.charts.render_qt.chart_view.
ChartView`: for the panels of a layout and the small pictures in its list of graphs.

The chart lays itself out while it is painted (its tick labels can turn out to need more
room), so a graph is painted again until nothing moves: :attr:`GraphImage.drawn` is sent for
each new image, :attr:`GraphImage.settled` when the last one is final. Nothing here waits
for the event loop, so the app stays responsive.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter

from curvis.charts.annotations import Box
from curvis.charts.axes import LetterCorner
from curvis.charts.data import ChartData
from curvis.charts.line_up import PlotRoom
from curvis.charts.parts import ChartPart
from curvis.charts.render_qt.chart_view import ChartView
from curvis.charts.spec import ChartSpec

MAX_ROUNDS = 6
"""How often a graph is painted at most before it is taken as final."""


class GraphImage(QObject):
    """Draws one graph after another, or the same one again when it changes."""

    drawn = Signal()
    """:attr:`image` is new."""
    settled = Signal()
    """:attr:`image` will not change until the next :meth:`draw`."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.image: QImage | None = None
        self.plot: Box | None = None
        """Where the plot (its axis lines) is, as shares of the width and the height."""
        # Its own window that is never on screen: a chart needs to be shown to lay out.
        self.chart = ChartView()
        self.chart.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.chart.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.chart.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Only _paint draws it: its window would be painted for nobody.
        self.chart.plot_widget.viewport().setUpdatesEnabled(False)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._next_round)
        self._rounds = 0
        self._moved = False
        self._held = False
        self.chart.plot_widget.scene().changed.connect(self._on_scene_changed)

    def draw(
        self,
        spec: ChartSpec,
        data: ChartData | None,
        size: QSize,
        hold: bool = False,
        corner: LetterCorner | None = None,
        least: PlotRoom | None = None,
        taken: tuple[float, float] = (0.0, 0.0),
    ) -> None:
        """Draw ``spec`` with ``data`` on ``size`` pixels, which must have the aspect of its
        page. With ``hold`` it is painted once, and again only after :meth:`settle`.
        The graph stays out of ``corner`` (points), and leaves the room ``least`` in a plot
        that gives up the shares ``taken`` of the page (:mod:`curvis.charts.line_up`)."""
        chart = self.chart
        if chart.size() != size:
            chart.forget()  # drawn once, at its new size
            chart.resize(size)
        if not chart.isVisible():
            chart.show()
        chart.render_chart(spec, data, corner, least, taken)
        self._rounds = 0
        self._held = hold
        self._timer.stop()
        self._paint()

    def make_room(self, least: PlotRoom | None) -> None:
        """Leave the room ``least`` round the plot of the graph drawn, and paint it again."""
        self.chart.make_room(least)
        self._rounds = 0
        self._held = False
        self._paint()

    def settle(self) -> None:
        """Paint a graph drawn with ``hold`` again until nothing moves."""
        if self._held:
            self._held = False
            self._timer.start()

    def close(self) -> None:
        self._timer.stop()
        self.chart.close()
        self.chart.deleteLater()

    def part_at(self, x: float, y: float) -> tuple[ChartPart, tuple[str, ...]]:
        """The part of the graph at a place given in shares of its size, and the series
        there."""
        at = QPointF(x * self.chart.width(), y * self.chart.height())
        return self.chart.part_at(at), self.chart.series_at(at)

    def _on_scene_changed(self, _regions: object) -> None:
        self._moved = True
        if self._rounds and not self._held and not self._timer.isActive():
            self._timer.start()

    def _paint(self) -> None:
        view = self.chart.plot_widget
        spec = self.chart.spec
        if spec is None or view.width() <= 0 or view.height() <= 0:
            return
        # Not premultiplied: text without coloured fringes, as in chart_view.render_page.
        image = QImage(view.size(), QImage.Format.Format_ARGB32)
        image.fill(QColor(spec.palette.page))
        painter = QPainter(image)
        view.render(painter)
        painter.end()
        self._rounds += 1
        self._moved = False
        frame = self.chart.page_frame()
        if frame is not None:
            (width, height), plot = frame.page, frame.plot
            self.plot = Box(
                plot.left / width, plot.top / height, plot.right / width, plot.bottom / height
            )
        if image != self.image:
            self.image = image
            self.drawn.emit()
        if not self._held:
            self._timer.start()

    def _next_round(self) -> None:
        if self._moved and self._rounds < MAX_ROUNDS:
            self._paint()
        else:
            self._rounds = 0
            self.settled.emit()
