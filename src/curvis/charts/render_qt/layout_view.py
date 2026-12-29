"""The page of a layout on screen: its graphs, and selecting, moving and resizing them
(SPEC.md, Layouts).

:class:`LayoutView` shows a :class:`~curvis.charts.layout.LayoutSpec`, zoomed to fit or as
:meth:`~LayoutView.zoom_to` says (:mod:`curvis.ui.page_zoom`). Each
panel is a graph drawn off screen at the size of the panel
(:class:`~curvis.charts.render_qt.graph_image.GraphImage`), so its text keeps its size in
points, and is drawn again only when its graph, its data or its size change. Graphs that
change together are drawn one after another, each in its own turn of the event loop. Of a
panel with more than :data:`WHOLE_PX` pixels only the part on screen is painted, with some
room around it, over the last image of the whole panel.

The view changes nothing in the document: it says what the user did
(:attr:`~LayoutView.changed`, :attr:`~LayoutView.remove_requested`, …) and the owner turns
that into undoable commands. Until it shows the layout again
(:meth:`~LayoutView.show_layout`), the view keeps the panels as the user left them.

- **Mouse.** A click selects, with Shift or Ctrl it adds or takes out; a drag moves what is
  selected, a drag on a handle resizes one panel, and a drag that starts beside the panels
  selects those the rectangle touches (Shift: also). Panels snap (:mod:`curvis.charts.
  arrange`). A double-click formats the graph.
- **Keyboard.** Tab goes through the panels and then on to the next widget; the arrow keys
  move by 1 mm (Shift: 10 mm), one undo step for as long as the key is down; Enter formats
  the graph, Delete takes panels off the page, Ctrl+A selects all and Esc none.
- **Letters** are dragged as panels are, one at a time, and snap to the corner of their panel
  and to each other. The arrow keys move the one selected by 0.5 mm (Shift: 5 mm), Delete
  leaves it out, and Enter or a double-click formats the letters. They stay on the page.
- **Annotations** are over the panels, and picked, moved and edited as those of a graph
  (:class:`~curvis.charts.render_qt.annotation_editor.AnnotationEditor`). Either panels, a
  letter or annotations are selected, never two of these. Tab goes on from the last panel to
  the annotations.
- **Images** are drawn by :class:`~curvis.charts.render_qt.image_pictures.ImagePictures`.
  They keep their proportions, so they have handles at the corners only, and Enter or a
  double-click asks to crop them.
- **Drop.** A graph or an image dragged from the list (:data:`GRAPH_MIME`) shows where it
  will go. Image files can be dropped too.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import (
    QEvent,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFocusEvent,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QWidget

from curvis.analysis.anchored import LookedUp
from curvis.charts.annotations import (
    Box,
    PageFrame,
    TextLine,
    drawing,
    text_lines,
    text_size,
)
from curvis.charts.arrange import (
    Handle,
    Place,
    Snap,
    around,
    box_of,
    moved,
    reading_order,
    resized,
    snap_letter,
    snap_move,
    snap_resize,
    touched,
)
from curvis.charts.axes import SCREEN_DPI, LetterCorner
from curvis.charts.colors import CURVIS
from curvis.charts.data import ChartData
from curvis.charts.fonts import chart_font_info
from curvis.charts.images import MM_PER_INCH, Crop
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.line_up import NO_ROOM, Estimates, LineUp, PlotRoom, fits, taking_part
from curvis.charts.page import (
    PT_PER_MM,
    letter_corners,
    letter_lines,
    page_frame,
    page_spec,
    placed_letters,
)
from curvis.charts.render_qt.annotation_editor import (
    AnnotationEditor,
    AnnotationMarker,
    paint_selection,
)
from curvis.charts.render_qt.annotations import paint_shapes
from curvis.charts.render_qt.chart_view import RunFonts, chart_font_family
from curvis.charts.render_qt.graph_image import GraphImage
from curvis.charts.render_qt.image_pictures import ImagePictures
from curvis.charts.richtext import place_line
from curvis.charts.spec import Annotation, ChartSpec

GRAPH_MIME = "application/x-curvis-graph"
"""What a graph or an image dragged from the list carries: its id."""

MARGIN_PX = 24
"""Around the page."""
MAX_ZOOM = 6.0
"""Pixels per mm at most, so a small page does not fill a large window."""
HANDLE_PX = 8.0
SNAP_PX = 6.0
"""An edge goes to a line this close, in pixels."""
DRAG_PX = 3.0
"""The pointer moves at least this far before a press becomes a drag."""
STEP_MM, BIG_STEP_MM = 1.0, 10.0
"""How far an arrow key moves panels, without and with Shift."""
LETTER_STEP_MM, BIG_LETTER_STEP_MM = 0.5, 5.0
"""How far an arrow key moves a letter, without and with Shift."""
MOVE_LETTER = "Move the letter of"
"""How a panel was changed whose letter was moved."""
REZOOM_MS = 120
"""Graphs are drawn again for a new size of the window when it has not changed this long."""
WHOLE_PX = 4_000_000
"""A panel with more pixels than this is painted only where it is on screen."""
PX_PER_MM = SCREEN_DPI / MM_PER_INCH
"""Pixels per mm at a zoom of 100%."""
_PART = ":part"
"""After the id of a panel: the sharp picture of the part of its image on screen."""
EMPTY_PAGE = "Drag graphs here from the list, or pick one there and press Enter."

_HANDLES: tuple[Handle, ...] = (
    (-1, -1),
    (0, -1),
    (1, -1),
    (-1, 0),
    (1, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
)
_CURSORS = {
    (-1, -1): Qt.CursorShape.SizeFDiagCursor,
    (1, 1): Qt.CursorShape.SizeFDiagCursor,
    (1, -1): Qt.CursorShape.SizeBDiagCursor,
    (-1, 1): Qt.CursorShape.SizeBDiagCursor,
    (0, -1): Qt.CursorShape.SizeVerCursor,
    (0, 1): Qt.CursorShape.SizeVerCursor,
    (-1, 0): Qt.CursorShape.SizeHorCursor,
    (1, 0): Qt.CursorShape.SizeHorCursor,
}
_ARROWS = {
    Qt.Key.Key_Left: (-1, 0),
    Qt.Key.Key_Right: (1, 0),
    Qt.Key.Key_Up: (0, -1),
    Qt.Key.Key_Down: (0, 1),
}
_ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)
_DELETE = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
_ADD = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
_PLAIN = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier


type Shares = tuple[float, float]
"""Of the width and the height of a panel."""


@dataclass(frozen=True)
class Source:
    """What a panel draws: its graph and the latest plot data of it."""

    spec: ChartSpec
    data: ChartData | None
    problem: str = ""
    """Why there is no plot data."""
    waiting: bool = False
    """The plot data is out of date: what was drawn stays until the new data is there."""


@dataclass
class _Drag:
    """What the pointer does between a press and its release."""

    start: QPointF
    panels: tuple[Panel, ...] = ()
    """Those that are moved or resized, as they were (none: a rectangle is drawn)."""
    handle: Handle | None = None
    kept: frozenset[str] = frozenset()
    """What stays selected while the rectangle is drawn."""
    clicked: str = ""
    """The panel to select alone if the pointer does not move."""
    letter: bool = False
    """The letter of the one panel is moved, not the panel."""
    moving: bool = False


class _Drawing:
    """The image of one panel, and what it was drawn from."""

    def __init__(self, view: LayoutView, panel_id: str) -> None:
        self.graph = GraphImage(view)
        self.graph.drawn.connect(lambda: view.panel_drawn(panel_id))
        self.graph.settled.connect(lambda: view.panel_settled(panel_id))
        self.key: tuple[ChartSpec, ChartData | None, QSize, LetterCorner | None, Shares] | None
        self.key = None

    def is_of(
        self,
        spec: ChartSpec,
        data: ChartData | None,
        size: QSize,
        corner: LetterCorner | None,
        taken: Shares,
    ) -> bool:
        """Whether the graph was drawn like this last."""
        key = self.key
        if key is None or key[1] is not data:
            return False
        return key[2:] == (size, corner, taken) and key[0] == spec

    def needs(
        self,
        spec: ChartSpec,
        data: ChartData | None,
        size: QSize,
        corner: LetterCorner | None,
        taken: Shares,
        seen: QRect | None,
        in_line: bool,
    ) -> bool:
        """Whether it has to be drawn or painted again to show the part ``seen`` (None: all
        of it). A graph ``in_line`` with others is laid out off screen too: they may need the
        room it takes."""
        off_screen = seen is not None and seen.isEmpty()
        if off_screen and not in_line and self.key is not None:
            size = self.key[2]  # drawn at its new size when it comes on screen
        if not self.is_of(spec, data, size, corner, taken):
            return True
        area = self.graph.area
        if seen is None or seen.isEmpty():
            return seen is None and area is not None
        return area is not None and not area.contains(seen)


@dataclass(frozen=True)
class _Part:
    """The part of an image that is drawn sharp."""

    crop: Crop
    """As shares of the whole image."""
    size: tuple[int, int]
    """In pixels."""
    at: QRectF
    """As shares of the panel."""
    zoom: float


def _with_room(seen: QRect, size: QSize) -> QRect:
    """``seen`` with half of its size around it, within a panel of ``size``."""
    dx, dy = seen.width() // 2, seen.height() // 2
    return seen.adjusted(-dx, -dy, dx, dy).intersected(QRect(QPoint(0, 0), size))


def image_files(data: QMimeData) -> tuple[str, ...]:
    """The image files that are dragged in from outside Curvis."""
    from curvis.io.images import is_image_file

    paths = [url.toLocalFile() for url in data.urls() if url.isLocalFile()]
    return tuple(p for p in paths if is_image_file(p))


class LayoutView(QWidget):
    """A layout, with its panels to select, move and resize."""

    selection_changed = Signal()
    changed = Signal(object, str)
    """(panels, "Move", "Resize" or "Move the letter of"): the panels with their ids were
    changed."""
    remove_requested = Signal(object)
    """(ids of panels)"""
    letter_removed = Signal(str)
    """(id of the panel): its letter is to be left out."""
    letter_format_requested = Signal()
    dropped = Signal(str, float, float)
    """(id, x, y): a graph or an image was dropped with its corner here, in mm."""
    files_dropped = Signal(object, float, float)
    """(paths, x, y): image files were dropped here, in mm."""
    crop_requested = Signal(str)
    """(panel id)"""
    format_requested = Signal(str, object, object)
    """(graph id, ChartPart or None, sources of the series pointed at)"""
    menu_requested = Signal(QPoint)
    """(where, on the screen)"""
    reached = Signal(QRectF)
    """(where, in this widget): the keyboard selected or moved something there."""
    rendered = Signal()
    """The annotations are shown as they are in the document (for their editor)."""

    def __init__(
        self,
        source: Callable[[str], Source | None],
        new_size: Callable[[str], tuple[float, float] | None],
        parent: QWidget | None = None,
        *,
        pictures: ImagePictures | None = None,
        preview: bool = False,
    ) -> None:
        """``source`` gives what a graph id draws, and ``new_size`` the size in mm its new
        panel would have. ``pictures`` draws the images. A ``preview`` only marks an
        annotation (:attr:`marker`)."""
        super().__init__(parent)
        self.setObjectName("layoutView")
        self.setAccessibleName("Layout page")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setMinimumSize(200, 160)
        self.layout_: LayoutSpec | None = None
        self.zoom = 1.0
        """Pixels per mm."""
        self.fixed_zoom: float | None = None
        """The zoom asked for (1 = 96 pixels per inch); None: as large as fits."""
        self._parts: dict[str, _Part] = {}
        """By panel: the part of its image that is drawn sharp."""
        self.redrawn = 0
        """How many graphs were drawn (for the tests and benchmarks)."""
        self.pictures = pictures
        if pictures is not None:
            pictures.ready.connect(lambda slot: self.panel_drawn(slot.removesuffix(_PART)))
        self._source = source
        self._new_size = new_size
        self._preview: dict[str, Panel] = {}
        """Panels as the user has just left them."""
        self._selected: frozenset[str] = frozenset()
        self._letter = ""
        """The panel whose letter is selected."""
        self._drawings: dict[str, _Drawing] = {}
        self._queue: list[str] = []
        self._unsettled: list[str] = []
        """Panels drawn once, to be checked when all of them show the new data."""
        self._settling: set[str] = set()
        """Panels being checked."""
        self._line_up = LineUp()
        self._estimates = Estimates()
        self._taken: dict[str, Shares] = {}
        """What the plots give up to line up, by the id of their panel."""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._draw_next)
        self._drag: _Drag | None = None
        self._band: Box | None = None
        self._nudge: tuple[tuple[Panel, ...], float, float] | None = None
        self._ghost: tuple[str, Box] | None = None
        self._snap = Snap()
        self.spec: ChartSpec | None = None
        """The annotations, as those of a graph (:func:`~curvis.charts.page.page_spec`), with
        the calculated values in them as they are now."""
        self._drawn_spec: ChartSpec | None = None
        """:attr:`spec` as the user is changing it."""
        self._values: LookedUp | None = None
        self.marker = AnnotationMarker(self) if preview else None
        self.annotations = AnnotationEditor(self, takes_tab=False) if not preview else None
        if preview:
            self.setAcceptDrops(False)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if self.annotations is not None:
            self.annotations.selection_changed.connect(self._on_annotation_selected)
            self.annotations.reached.connect(self.reached)

    # --- what is shown -------------------------------------------------------------------

    def show_layout(self, layout: LayoutSpec | None) -> None:
        """Show ``layout`` (None: nothing) as it is in the document."""
        other = layout is None or self.layout_ is None or layout.id != self.layout_.id
        self.layout_ = layout
        self._preview = {}
        self._drag = self._nudge = self._band = None
        self._snap = Snap()
        ids = {p.id for p in layout.panels} if layout is not None else set()
        for panel_id in [i for i in self._drawings if i not in ids]:
            self._drawings.pop(panel_id).graph.close()
            self._settling.discard(panel_id)
        self._queue = [i for i in self._queue if i in ids]
        if self.pictures is not None:
            self._parts = {i: p for i, p in self._parts.items() if i in ids}
            self.pictures.keep(ids | {i + _PART for i in self._parts})
        self._fit()
        self.show_values(self._values)
        self.refresh()
        kept = frozenset() if other else self._selected & ids
        letter = self._letter if not other and self._letter in self._letters() else ""
        if (kept, letter) != (self._selected, self._letter):
            self._selected, self._letter = kept, letter
            self.selection_changed.emit()
        elif kept or letter:
            self.selection_changed.emit()  # their places can be others
        self.update()

    def show_values(self, values: LookedUp | None) -> None:
        """Show the annotations with the calculated ``values`` they use (None: none)."""
        self._values = values
        spec = page_spec(self.layout_) if self.layout_ is not None else None
        if spec is not None and values is not None:
            spec = spec.looked_up(values)
        self.spec = self._drawn_spec = spec
        self.rendered.emit()
        self.update()

    @property
    def has_values(self) -> bool:
        return self._values is not None

    def refresh(self, graph_id: str | None = None) -> None:
        """Draw the panels again whose graph, data or size changed (only those of
        ``graph_id``, if given)."""
        corners = self._corners()
        self._line_up.start()
        self._estimate()
        late = False
        for panel in self.panels:
            if panel.image_id:
                late = late or self._part_is_late(panel)
                continue
            if graph_id is not None and panel.graph_id != graph_id:
                continue
            found = self._source(panel.graph_id)
            if found is None:
                continue
            drawing = self._drawings.get(panel.id)
            if found.waiting and (drawing is not None or found.data is None):
                continue  # drawn when the new data is there
            if panel.id not in self._queue and (
                drawing is None
                or drawing.needs(
                    found.spec, found.data, self._pixels(panel), corners.get(panel.id),
                    self._shares(panel.id), self._seen(panel), bool(panel.line_up),
                )
            ):  # fmt: skip
                self._queue.append(panel.id)
        if (self._queue or self._unsettled or late) and not self._timer.isActive():
            self._timer.start(0)
        self._line_up_plots()  # other panels can be in line now

    def close_drawings(self) -> None:
        """Let go of the graphs drawn (the layout is not shown any more)."""
        self._timer.stop()
        self._queue = []
        self._unsettled = []
        self._settling = set()
        self._line_up = LineUp()
        for drawn in self._drawings.values():
            drawn.graph.close()
        self._drawings = {}
        self._parts = {}
        if self.pictures is not None:
            self.pictures.close()

    @property
    def panels(self) -> tuple[Panel, ...]:
        """The panels as they are shown, the last on top."""
        if self.layout_ is None:
            return ()
        return tuple(self._preview.get(p.id, p) for p in self.layout_.panels)

    @property
    def is_drawn(self) -> bool:
        """Whether every panel shows its graph as it is."""
        images = self.pictures is None or self.pictures.is_idle
        waiting = self._queue or self._unsettled or self._settling
        return images and not waiting and not self._timer.isActive()

    def image_of(self, panel_id: str) -> QImage | None:
        panel = next((p for p in self.panels if p.id == panel_id), None)
        if panel is not None and panel.image_id:
            if self.pictures is None:
                return None
            size = self._image_size(panel)
            return self.pictures.picture(
                panel_id, panel.image_id, panel.crop, size.width(), size.height()
            )
        drawing = self._drawings.get(panel_id)
        return drawing.graph.image if drawing is not None else None

    # --- the selection -------------------------------------------------------------------

    @property
    def selection(self) -> tuple[Panel, ...]:
        return tuple(p for p in self.panels if p.id in self._selected)

    def select(self, panel_ids: Collection[str]) -> None:
        ids = frozenset(panel_ids) & {p.id for p in self.panels}
        if ids == self._selected and not self._letter:
            return
        self._finish_nudge()
        self._selected, self._letter = ids, ""
        if ids and self.annotations is not None:
            self.annotations.select("")
        self.selection_changed.emit()
        self.update()

    @property
    def letter_panel(self) -> Panel | None:
        """The panel whose letter is selected."""
        return next((p for p in self.panels if p.id == self._letter), None)

    def select_letter(self, panel_id: str) -> bool:
        """Select the letter of a panel, to move it. False if it has none."""
        if panel_id not in self._letters():
            return False
        if panel_id != self._letter:
            self._finish_nudge()
            self._selected, self._letter = frozenset(), panel_id
            if self.annotations is not None:
                self.annotations.select("")
            self.selection_changed.emit()
            self.update()
        return True

    def _on_annotation_selected(self) -> None:
        if self.annotations is not None and self.annotations.selection:
            self.select([])

    def select_all(self) -> None:
        self.select([p.id for p in self.panels])

    # --- where things are ----------------------------------------------------------------

    def page_rect(self) -> QRectF:
        """The page in this widget."""
        if self.layout_ is None:
            return QRectF()
        width, height = self.layout_.width * self.zoom, self.layout_.height * self.zoom
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def rect_of(self, box: Box) -> QRectF:
        """``box`` (mm on the page) in this widget."""
        page, zoom = self.page_rect(), self.zoom
        return QRectF(
            page.left() + box.left * zoom, page.top() + box.top * zoom, box.width * zoom,
            box.height * zoom,
        )  # fmt: skip

    def to_page(self, position: QPointF) -> tuple[float, float]:
        """A place in this widget in mm on the page."""
        page = self.page_rect()
        return (position.x() - page.left()) / self.zoom, (position.y() - page.top()) / self.zoom

    # --- for the annotations (annotation_editor.AnnotationHost), in points ---------------

    @property
    def annotation_canvas(self) -> QWidget:
        return self

    @property
    def annotation_layer(self) -> None:
        return None

    @property
    def annotation_px(self) -> float:
        return self.zoom / PT_PER_MM

    def page_frame(self) -> PageFrame | None:
        return page_frame(self.layout_) if self.layout_ is not None else None

    def page_point(self, position: QPointF) -> tuple[float, float]:
        x, y = self.to_page(position)
        return x * PT_PER_MM, y * PT_PER_MM

    def from_page(self, point: tuple[float, float]) -> QPointF:
        px = self.annotation_px
        return self.page_rect().topLeft() + QPointF(point[0] * px, point[1] * px)

    def series_at(self, _position: QPointF) -> tuple[str, ...]:
        return ()

    def annotation_width(self, annotation: Annotation) -> float:
        """The width of the widest line of the text of ``annotation``, in points."""
        if self.spec is None:
            return 0.0
        size = text_size(self.spec, annotation.style)
        fonts = self._fonts(size)
        widths = [place_line(line, fonts.measure)[1] for line in text_lines(annotation)]
        return max(widths, default=0.0) * size

    def draw_annotations(self, spec: ChartSpec | None) -> None:
        """Draw the annotations of ``spec``: those being changed."""
        self._drawn_spec = spec
        self.update()

    def _fonts(self, size: float) -> RunFonts:
        """The fonts of the page for text of ``size`` points."""
        assert self.layout_ is not None
        pixels = size * self.annotation_px
        return RunFonts(
            chart_font_family(self.layout_.font), pixels * 72 / (self.logicalDpiY() or 96), pixels
        )

    def _draw_text(self, painter: QPainter, line: TextLine, scale: float) -> None:
        fonts = self._fonts(line.size)
        x = line.x * scale
        if line.align.share:
            x -= line.align.share * place_line(line.runs, fonts.measure)[1] * fonts.em
        fonts.draw(painter, line.runs, x, line.y * scale)

    # --- the letters ---------------------------------------------------------------------

    def _letters(self) -> dict[str, TextLine]:
        """The letters as they are shown, by the id of their panel."""
        if self.layout_ is None:
            return {}
        return placed_letters(replace(self.layout_, panels=self.panels))

    def _letter_box(self, line: TextLine) -> Box:
        """The room of a letter on the page, in mm."""
        assert self.layout_ is not None
        font, size = chart_font_info(self.layout_.font), line.size / PT_PER_MM
        left, base = line.x / PT_PER_MM, line.y / PT_PER_MM
        width = place_line(line.runs, self._fonts(line.size).measure)[1] * size
        return Box(left, base - font.ascent_em * size, left + width, base + font.descent_em * size)

    def letter_box(self, panel_id: str) -> Box | None:
        """The room of the letter of a panel on the page, in mm (None: it has none)."""
        line = self._letters().get(panel_id)
        return self._letter_box(line) if line is not None else None

    def letter_at(self, position: QPointF) -> str:
        """The panel whose letter is at ``position``, or ""."""
        if not self.page_rect().contains(position):
            return ""
        point = self.to_page(position)
        found = [i for i, line in self._letters().items() if self._letter_box(line).contains(point)]
        return found[-1] if found else ""

    def _with_letter_at(self, panel: Panel, x: float, y: float) -> Panel:
        """``panel`` with the corner of its letter at ``x``, ``y`` mm on the page, or as near
        to it as the letter can be without leaving the page."""
        box, (width, height) = self.letter_box(panel.id), self._page_size()
        if box is not None:
            x = max(0.0, min(x, width - box.width))
            y = max(0.0, min(y, height - box.height))
        return replace(panel, letter_x=x - panel.x, letter_y=y - panel.y)

    def _move_letter_to(self, panel: Panel, dx: float, dy: float) -> None:
        x, y = panel.x + panel.letter_x + dx, panel.y + panel.letter_y + dy
        others = [
            (p.x + p.letter_x, p.y + p.letter_y)
            for p in self.panels
            if p.id != panel.id and p.id in self._letters()
        ]
        snap = snap_letter((x, y), panel, others, SNAP_PX / self.zoom)
        new = self._with_letter_at(panel, x + snap.dx, y + snap.dy)
        # No line for a place that the edge of the page keeps the letter from.
        self._snap = replace(
            snap,
            x_guides=snap.x_guides if abs(new.x + new.letter_x - x - snap.dx) < 1e-6 else (),
            y_guides=snap.y_guides if abs(new.y + new.letter_y - y - snap.dy) < 1e-6 else (),
        )
        self._show([new])

    # --- panels at a place ---------------------------------------------------------------

    def panel_at(self, position: QPointF) -> Panel | None:
        point = self.to_page(position)
        return next((p for p in reversed(self.panels) if box_of(p).contains(point)), None)

    def handle_at(self, position: QPointF) -> Handle | None:
        chosen = self.selection
        if len(chosen) != 1:
            return None
        rects = self._handle_rects(chosen[0])
        return next((h for h, r in rects if r.adjusted(-2, -2, 2, 2).contains(position)), None)

    def _handle_rects(self, panel: Panel) -> list[tuple[Handle, QRectF]]:
        rect, size = self.rect_of(box_of(panel)), HANDLE_PX
        center = rect.center()
        return [
            (
                (h, v),
                QRectF(
                    center.x() + h * rect.width() / 2 - size / 2,
                    center.y() + v * rect.height() / 2 - size / 2,
                    size,
                    size,
                ),
            )
            for h, v in _HANDLES
            if (h and v) or not panel.image_id
        ]

    def _fit(self) -> None:
        if self.layout_ is None:
            return
        if self.fixed_zoom is not None:
            self.zoom = self.fixed_zoom * PX_PER_MM
            return
        across = (self.width() - 2 * MARGIN_PX) / self.layout_.width
        down = (self.height() - 2 * MARGIN_PX) / self.layout_.height
        self.zoom = max(0.1, min(across, down, MAX_ZOOM))

    def _place(self, panel: Panel) -> Place:
        drawing = self._drawings.get(panel.id)
        share = drawing.graph.plot if drawing is not None else None
        if share is None:
            return Place(box_of(panel))
        w, h = panel.width, panel.height
        plot = Box(
            panel.x + share.left * w,
            panel.y + share.top * h,
            panel.x + share.right * w,
            panel.y + share.bottom * h,
        )
        return Place(box_of(panel), plot)

    # --- drawing the graphs --------------------------------------------------------------

    def _corners(self) -> dict[str, LetterCorner]:
        """What the letters cover of the panels."""
        if self.layout_ is None:
            return {}
        return letter_corners(replace(self.layout_, panels=self.panels))

    def _pixels(self, panel: Panel) -> QSize:
        scale = self.zoom * self.devicePixelRatioF()
        return QSize(max(1, round(panel.width * scale)), max(1, round(panel.height * scale)))

    def _seen(self, panel: Panel) -> QRect | None:
        """The part of ``panel`` on screen, in its pixels, if only that is painted (None: it
        is small enough to paint all of it)."""
        size = self._pixels(panel)
        if size.width() * size.height() <= WHOLE_PX:
            return None
        rect = self.rect_of(box_of(panel))
        shown = self.visibleRegion().boundingRect().toRectF().intersected(rect)
        if shown.isEmpty():
            return QRect()
        ratio = self.devicePixelRatioF()
        shown.translate(-rect.topLeft())
        in_pixels = QRectF(shown.topLeft() * ratio, shown.size() * ratio).toAlignedRect()
        return in_pixels.intersected(QRect(QPoint(0, 0), size))

    # --- images larger than the screen ---------------------------------------------------

    def _image_size(self, panel: Panel) -> QSize:
        """How large the picture of the whole image of ``panel`` is made: as it is shown, but
        with no more pixels than it has itself, or than :data:`WHOLE_PX`."""
        size, own = self._pixels(panel), self._own_pixels(panel)
        share = min(1.0, math.sqrt(WHOLE_PX / (size.width() * size.height())))
        if own is not None:
            share = min(share, own[0] * panel.crop.width / size.width())
        if share >= 1:
            return size
        return QSize(max(1, round(size.width() * share)), max(1, round(size.height() * share)))

    def _own_pixels(self, panel: Panel) -> tuple[float, float] | None:
        """The pixels of the whole image of ``panel`` (None: an SVG, sharp at any size)."""
        image = self.pictures.find(panel.image_id) if self.pictures is not None else None
        return None if image is None or image.format.is_vector else (image.width, image.height)

    def _part_is_late(self, panel: Panel) -> bool:
        """Whether another part of the image of ``panel`` is to be drawn sharp."""
        seen, part = self._sharp_part(panel), self._parts.get(panel.id)
        if seen is None:
            return part is not None
        if seen.isEmpty():
            return False
        size = self._pixels(panel)
        if part is None or part.zoom != self.zoom:
            return True
        shares = QRectF(
            seen.x() / size.width(), seen.y() / size.height(),
            seen.width() / size.width(), seen.height() / size.height(),
        )  # fmt: skip
        return not part.at.adjusted(-1e-6, -1e-6, 1e-6, 1e-6).contains(shares)

    def _sharp_part(self, panel: Panel) -> QRect | None:
        """The part of the image of ``panel`` on screen, if the picture of the whole image is
        not as sharp as it could be (None)."""
        seen, own = self._seen(panel), self._own_pixels(panel)
        if seen is None or self.pictures is None:
            return None
        width = self._image_size(panel).width()
        if own is not None and width >= math.floor(own[0] * panel.crop.width):
            return None  # it has no more pixels
        return seen

    def _update_parts(self) -> None:
        """Have the parts of the images on screen drawn sharp."""
        for panel in self.panels:
            if not panel.image_id or not self._part_is_late(panel):
                continue
            seen = self._sharp_part(panel)
            if seen is None:
                self._parts.pop(panel.id, None)
            else:
                self._parts[panel.id] = self._new_part(panel, seen)
            self.panel_drawn(panel.id)
        if self.pictures is not None:
            self.pictures.keep({p.id for p in self.panels} | {i + _PART for i in self._parts})

    def _new_part(self, panel: Panel, seen: QRect) -> _Part:
        size, crop = self._pixels(panel), panel.crop
        area = _with_room(seen, size)
        edges = [
            crop.left + crop.width * area.x() / size.width(),
            crop.top + crop.height * area.y() / size.height(),
            crop.left + crop.width * (area.x() + area.width()) / size.width(),
            crop.top + crop.height * (area.y() + area.height()) / size.height(),
        ]
        own = self._own_pixels(panel)
        share = 1.0
        if own is not None:  # cut between two pixels, so that it lies exactly on the whole
            (w, h), limits = own, (crop.left, crop.top, crop.right, crop.bottom)
            edges = [
                max(math.floor(edges[0] * w) / w, limits[0]),
                max(math.floor(edges[1] * h) / h, limits[1]),
                min(math.ceil(edges[2] * w) / w, limits[2]),
                min(math.ceil(edges[3] * h) / h, limits[3]),
            ]
            share = min(1.0, w * crop.width / size.width())
        part = Crop(*edges)
        at = QRectF(
            (part.left - crop.left) / crop.width, (part.top - crop.top) / crop.height,
            part.width / crop.width, part.height / crop.height,
        )  # fmt: skip
        pixels = (
            max(1, round(at.width() * size.width() * share)),
            max(1, round(at.height() * size.height() * share)),
        )
        return _Part(part, pixels, at, self.zoom)

    def _draw_next(self) -> None:
        """Draw the graph of the first panel waiting."""
        self._update_parts()
        panels = {p.id: p for p in self.panels}
        corners = self._corners()
        while self._queue:
            panel = panels.get(self._queue.pop(0))
            found = self._source(panel.graph_id) if panel is not None else None
            if panel is None or found is None:
                continue
            size = self._pixels(panel)
            drawing = self._drawings.get(panel.id)
            if drawing is None:
                drawing = self._drawings[panel.id] = _Drawing(self, panel.id)
            corner, seen = corners.get(panel.id), self._seen(panel)
            key = (found.spec, found.data, size, corner, self._shares(panel.id))
            if not drawing.needs(*key, seen, bool(panel.line_up)):
                continue
            area = None
            if seen is not None:  # off screen: laid out, for the panels that snap to it
                area = _with_room(seen, size) if not seen.isEmpty() else QRect(0, 0, 1, 1)
            if area is not None and drawing.is_of(*key):
                drawing.graph.move(area)
                break
            drawing.key = key
            cm = (panel.width / 10, panel.height / 10)
            spec = replace(found.spec, aspect_ratio="custom", custom_size=cm)
            self.redrawn += 1
            drawing.graph.draw(
                spec, found.data, size, hold=True, corner=corner, least=self._least(panel),
                taken=key[4], area=area,
            )  # fmt: skip
            if panel.id not in self._unsettled:
                self._unsettled.append(panel.id)
            break
        if self._queue:
            self._timer.start(0)
        elif not any(s.waiting for p in panels.values() if (s := self._source(p.graph_id))):
            waiting, self._unsettled = self._unsettled, []
            for panel_id in waiting:
                if panel_id in self._drawings:
                    self._settling.add(panel_id)
                    self._drawings[panel_id].graph.settle()

    # --- lining up the plots (curvis.charts.line_up) -------------------------------------

    def _in_line(self) -> tuple[Panel, ...]:
        """The panels whose plots line up. While panels are dragged, the others stay as they
        are: it goes by where the panels are in the document."""
        return taking_part(self.layout_) if self.layout_ is not None else ()

    def _shares(self, panel_id: str) -> Shares:
        return self._taken.get(panel_id, (0.0, 0.0))

    def _estimate(self) -> None:
        """Work out how much the plots give up, for their tick labels."""
        graphs = {}
        panels = self._in_line()
        for graph_id in {p.graph_id for p in panels}:
            found = self._source(graph_id)
            if found is not None and found.waiting:
                return  # when the new data is there
            if found is not None and found.data is not None:
                graphs[graph_id] = (found.spec, found.data)
        self._taken = self._estimates.shares_taken(panels, graphs)

    def _least(self, panel: Panel) -> PlotRoom | None:
        """The room the graph in ``panel`` leaves at least (None: it is not in line)."""
        if all(p.id != panel.id for p in self._in_line()):
            return None
        least = self._line_up.of(panel.id)
        return least if fits(panel, least) else NO_ROOM  # it is being made smaller

    def panel_settled(self, panel_id: str) -> None:
        """A graph is drawn as it stays, unless it has to line up with others."""
        self._settling.discard(panel_id)
        self._line_up_plots()

    def _line_up_plots(self) -> None:
        """Once every graph is drawn: draw those again whose plot is not in line."""
        dragged = self._drag is not None and self._drag.moving
        if self._queue or self._unsettled or self._settling or dragged:
            return
        panels = [
            p for p in self._in_line()
            if (d := self._drawings.get(p.id)) is not None and d.key is not None
            and d.key[1] is not None
        ]  # fmt: skip
        ids = {p.id for p in panels}
        for panel_id, drawn in self._drawings.items():
            if (panel_id in ids) != (drawn.graph.chart.least is not None):
                drawn.graph.chart.make_room(NO_ROOM if panel_id in ids else None)
                self._settling.add(panel_id)
        needs = {i: self._drawings[i].graph.chart.needed for i in ids}
        changed = self._line_up.update(panels, needs) & self._drawings.keys()
        self._settling |= changed
        for panel_id in tuple(self._settling):
            self.redrawn += 1
            least = self._line_up.of(panel_id) if panel_id in ids else None
            self._drawings[panel_id].graph.make_room(least)

    def panel_drawn(self, panel_id: str) -> None:
        panel = next((p for p in self.panels if p.id == panel_id), None)
        if panel is not None:
            self.update(self.rect_of(box_of(panel)).toAlignedRect().adjusted(-6, -6, 6, 6))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._resized()

    def _resized(self) -> None:
        zoom = self.zoom
        self._fit()
        if zoom == self.zoom or self.layout_ is None:
            return
        drawn = bool(self._drawings) or any(p.image_id for p in self.panels)
        self.refresh()
        if drawn:  # their images are stretched until the window keeps its size
            self._timer.start(REZOOM_MS)
        self.update()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt API)
        super().showEvent(event)
        self.scrolled()

    # --- for the zoom of the page (ui/page_zoom.py, ZoomedPage) ---------------------------

    @property
    def zoom_canvas(self) -> QWidget:
        return self

    @property
    def zoom_margin(self) -> int:
        return MARGIN_PX

    @property
    def zoom_share(self) -> float:
        """The zoom now: 1 at 96 pixels per inch."""
        return self.zoom / PX_PER_MM

    def full_size(self) -> QSizeF | None:
        """The page in pixels at 100% (None: no layout)."""
        if self.layout_ is None:
            return None
        return QSizeF(self.layout_.width * PX_PER_MM, self.layout_.height * PX_PER_MM)

    def zoom_to(self, share: float | None, size: QSize, *, hold: bool = False) -> None:
        """Show the page at ``share`` (None: as large as fits) in a widget of ``size``. The
        images of the panels are stretched until the zoom has not changed for a moment;
        without ``hold`` they are drawn again right away."""
        self.fixed_zoom = share
        self.resize(size)
        self._resized()
        if not hold:
            self.settle_zoom()

    def settle_zoom(self) -> None:
        """Draw the panels at the zoom reached."""
        if self._timer.isActive():
            self._timer.start(0)

    def scrolled(self) -> None:
        """Another part of the page is on screen."""
        if any(self._seen(p) is not None for p in self.panels):
            self.refresh()

    # --- painting ------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(event.rect(), palette.color(QPalette.ColorRole.Window).darker(108))
        layout = self.layout_
        if layout is None:
            return
        page = self.page_rect()
        painter.fillRect(page, QColor(CURVIS.page))
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Mid), 0))
        painter.drawRect(page)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        panels = self.panels
        if not panels and self._ghost is None:
            painter.setPen(QColor(CURVIS.ink))
            painter.drawText(
                page.adjusted(12, 12, -12, -12),
                int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                EMPTY_PAGE,
            )
        for panel in panels:
            self._paint_panel(painter, panel, event.rect().toRectF())
        self._paint_over(painter)
        self._paint_marks(painter)

    def _paint_over(self, painter: QPainter) -> None:
        """The letters and the annotations, over the panels, and what is selected of them."""
        frame, spec = self.page_frame(), self._drawn_spec
        if self.layout_ is None or frame is None or spec is None:
            return
        letters = letter_lines(replace(self.layout_, panels=self.panels))
        painter.save()
        painter.translate(self.page_rect().topLeft())
        shapes = [*letters, *drawing(spec, frame)]
        paint_shapes(painter, shapes, self.annotation_px, self._draw_text)
        picker = self.annotations if self.annotations is not None else self.marker
        if picker is not None:
            paint_selection(painter, picker)
        painter.restore()

    def _paint_panel(self, painter: QPainter, panel: Panel, area: QRectF) -> None:
        rect = self.rect_of(box_of(panel))
        if not rect.intersects(area):
            return
        image = self.image_of(panel.id)
        drawing = self._drawings.get(panel.id)
        if drawing is not None and drawing.graph.area is not None:
            self._paint_part(painter, rect, drawing)
        elif image is not None:
            painter.drawImage(self._sharp(rect, image), image)
        else:
            painter.fillRect(rect, QColor(CURVIS.page))
        part = self._parts.get(panel.id)
        if part is not None and self.pictures is not None:
            sharp = self.pictures.picture(panel.id + _PART, panel.image_id, part.crop, *part.size)
            if sharp is not None:
                painter.drawImage(self._place_part(rect, part.at), sharp)
        if panel.image_id:
            problem = self.pictures.problem(panel.id) if self.pictures is not None else ""
        else:
            found = self._source(panel.graph_id)
            problem = found.problem if found is not None else ""
        if problem:
            painter.setPen(QColor(CURVIS.ink))
            flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
            painter.drawText(rect.adjusted(8, 8, -8, -8), int(flags), problem)

    @staticmethod
    def _place_part(rect: QRectF, at: QRectF) -> QRectF:
        """The part ``at`` (shares) of ``rect``."""
        w, h = rect.width(), rect.height()
        return QRectF(rect.x() + at.x() * w, rect.y() + at.y() * h, at.width() * w, at.height() * h)

    def _paint_part(self, painter: QPainter, rect: QRectF, drawing: _Drawing) -> None:
        """Paint the part of a graph that was drawn, over the last image of the whole graph
        where that part does not cover what is on screen."""
        graph = drawing.graph
        if graph.area is None or graph.image is None or drawing.key is None:
            return
        area, size, ratio = graph.area, drawing.key[2], self.devicePixelRatioF()
        width, height = size.width() / ratio, size.height() / ratio
        if abs(width - rect.width()) <= 1 and abs(height - rect.height()) <= 1:
            # At its size: on whole pixels, so that nothing is blurred.
            left, top = round(rect.left() * ratio) / ratio, round(rect.top() * ratio) / ratio
            rect = QRectF(left, top, width, height)
        at = QRectF(
            area.x() / size.width(), area.y() / size.height(),
            area.width() / size.width(), area.height() / size.height(),
        )  # fmt: skip
        target = self._place_part(rect, at)
        shown = self.visibleRegion().boundingRect().toRectF().intersected(rect)
        if not target.adjusted(-1, -1, 1, 1).contains(shown):
            if graph.whole is not None:
                painter.drawImage(rect, graph.whole)
            else:
                painter.fillRect(rect, QColor(CURVIS.page))
        painter.drawImage(target, graph.image)

    def _sharp(self, rect: QRectF, image: QImage) -> QRectF:
        """Where to draw ``image`` for ``rect``: on whole pixels when it has the size of the
        panel, so that nothing is blurred."""
        ratio = self.devicePixelRatioF()
        width, height = image.width() / ratio, image.height() / ratio
        if abs(width - rect.width()) > 1 or abs(height - rect.height()) > 1:
            return rect  # stretched until it is drawn again
        left, top = round(rect.left() * ratio) / ratio, round(rect.top() * ratio) / ratio
        return QRectF(left, top, width, height)

    def _paint_marks(self, painter: QPainter) -> None:
        """The selection, the lines panels snap to, the rectangle and what is dragged in."""
        highlight = self.palette().color(QPalette.ColorRole.Highlight)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        outline = QPen(highlight, 1.5)
        chosen = self.selection
        painter.setPen(outline)
        for panel in chosen:
            painter.drawRect(self.rect_of(box_of(panel)))
        if len(chosen) == 1:
            painter.setBrush(self.palette().color(QPalette.ColorRole.Base))
            for _handle, rect in self._handle_rects(chosen[0]):
                painter.drawRect(rect)
        letter = self.letter_box(self._letter) if self._letter else None
        if letter is not None:
            painter.drawRect(self.rect_of(letter))
        faint = QColor(highlight)
        faint.setAlphaF(0.12)
        painter.setBrush(faint)
        if self._ghost is not None:
            painter.setPen(outline)
            painter.drawRect(self.rect_of(self._ghost[1]))
        if self._band is not None:
            painter.setPen(QPen(highlight, 1))
            painter.drawRect(self.rect_of(self._band))
        page = self.page_rect()
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.BrightText), 1))
        for x in self._snap.x_guides:
            at = page.left() + x * self.zoom
            painter.drawLine(QPointF(at, page.top()), QPointF(at, page.bottom()))
        for y in self._snap.y_guides:
            at = page.top() + y * self.zoom
            painter.drawLine(QPointF(page.left(), at), QPointF(page.right(), at))

    # --- the mouse -----------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() != Qt.MouseButton.LeftButton or self.layout_ is None:
            return
        if self.annotations is None:
            return  # a preview
        self._finish_nudge()
        at, add = event.position(), bool(event.modifiers() & _ADD)
        handle = None if add else self.handle_at(at)
        if handle is not None:
            self._drag = _Drag(at, self.selection, handle)
            return
        if not add and self.select_letter(self.letter_at(at)):
            panel = self.letter_panel
            assert panel is not None
            self._drag = _Drag(at, (panel,), letter=True)
            return
        panel = self.panel_at(at)
        if panel is None:
            kept = self._selected if add else frozenset()
            self.select(kept)
            self._drag = _Drag(at, kept=kept)
            return
        clicked = ""
        if add:
            self.select(self._selected ^ {panel.id})
            if panel.id not in self._selected:
                return
        elif panel.id not in self._selected:
            self.select([panel.id])
        else:
            clicked = panel.id
        self._drag = _Drag(at, self.selection, clicked=clicked)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        drag = self._drag
        if drag is None:
            self._hover(event.position())
            return
        by = event.position() - drag.start
        if not drag.moving and max(abs(by.x()), abs(by.y())) < DRAG_PX:
            return
        drag.moving = True
        if not drag.panels:
            self._band = Box.around([self.to_page(drag.start), self.to_page(event.position())])
            self.select(drag.kept | {p.id for p in touched(self.panels, self._band)})
        elif drag.letter:
            self._move_letter_to(drag.panels[0], by.x() / self.zoom, by.y() / self.zoom)
        elif drag.handle is None:
            self._move_to(drag.panels, by.x() / self.zoom, by.y() / self.zoom)
        else:
            self._resize_to(drag.panels[0], drag.handle, by.x() / self.zoom, by.y() / self.zoom)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        drag = self._drag
        if drag is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self._drag = self._band = None
        self._snap = Snap()
        self.update()
        if not drag.moving:
            if drag.clicked:
                self.select([drag.clicked])
        elif drag.panels:
            if drag.letter:
                self._send(drag.panels, MOVE_LETTER)
            else:
                self._send(drag.panels, "Move" if drag.handle is None else "Resize")

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if event.button() != Qt.MouseButton.LeftButton or self.annotations is None:
            return
        if self.letter_at(event.position()):
            self._drag = None
            self.letter_format_requested.emit()
            return
        panel = self.panel_at(event.position())
        if panel is None:
            return
        self._drag = None
        self.select([panel.id])
        if panel.image_id:
            self.crop_requested.emit(panel.id)
            return
        drawing = self._drawings.get(panel.id)
        if drawing is None:
            self.format_requested.emit(panel.graph_id, None, ())
            return
        x, y = self.to_page(event.position())
        part, series = drawing.graph.part_at(
            (x - panel.x) / panel.width, (y - panel.y) / panel.height
        )
        self.format_requested.emit(panel.graph_id, part, series)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 (Qt API)
        editor = self.annotations
        if editor is None:
            return
        editor.cancel()
        if event.reason() == QContextMenuEvent.Reason.Mouse:
            if editor.select_at(QPointF(event.pos())) is not None:
                self.menu_requested.emit(event.globalPos())
                return
            if self.select_letter(self.letter_at(QPointF(event.pos()))):
                self.menu_requested.emit(event.globalPos())
                return
            panel = self.panel_at(QPointF(event.pos()))
            if panel is None:
                self.select([])
            elif panel.id not in self._selected:
                self.select([panel.id])
            self.menu_requested.emit(event.globalPos())
            return
        chosen, frame = self.selection, self.page_frame()
        letter = self.letter_box(self._letter) if self._letter else None
        box = around(chosen) if chosen else letter
        rect = self.rect_of(box) if box is not None else self.page_rect()
        if editor.selected is not None and frame is not None:
            points = [self.from_page(p) for p in frame.points(editor.selected)]
            rect = QRectF(points[0], points[-1])
        self.menu_requested.emit(self.mapToGlobal(rect.center().toPoint()))

    def _hover(self, position: QPointF) -> None:
        if self.annotations is None or self.annotations.holds(position):
            return  # its editor sets the pointer
        handle = self.handle_at(position)
        if handle is not None:
            self.setCursor(_CURSORS[handle])
        elif self.letter_at(position):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif self.panel_at(position) is not None:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.unsetCursor()

    def _others(self, ids: Collection[str]) -> list[Place]:
        return [self._place(p) for p in self.panels if p.id not in ids]

    def _page_size(self) -> tuple[float, float]:
        assert self.layout_ is not None
        return self.layout_.width, self.layout_.height

    def _move_to(self, panels: Sequence[Panel], dx: float, dy: float) -> None:
        place = self._place(panels[0]) if len(panels) == 1 else Place(around(panels))
        if len(panels) == 1:  # its plot moves with it from where it started
            now = next(p for p in self.panels if p.id == panels[0].id)
            place = place.moved(panels[0].x - now.x, panels[0].y - now.y)
            place = Place(box_of(panels[0]), place.plot)
        others = self._others({p.id for p in panels})
        self._snap = snap_move(place.moved(dx, dy), others, self._page_size(), SNAP_PX / self.zoom)
        self._show(moved(panels, dx + self._snap.dx, dy + self._snap.dy))

    def _resize_to(self, panel: Panel, handle: Handle, dx: float, dy: float) -> None:
        new = resized(panel, handle, dx, dy)
        self._snap = snap_resize(
            self._place(new), handle, self._others({panel.id}), self._page_size(),
            SNAP_PX / self.zoom, in_proportion=bool(panel.image_id),
        )  # fmt: skip
        self._show([resized(new, handle, self._snap.dx, self._snap.dy)])
        self.refresh()

    def _show(self, panels: Sequence[Panel]) -> None:
        self._preview.update({p.id: p for p in panels})
        self.selection_changed.emit()
        self.update()

    def _send(self, before: Sequence[Panel], verb: str) -> None:
        now = tuple(p for p in self.panels if p.id in {b.id for b in before})
        if set(now) != set(before):
            self.changed.emit(now, verb)
        else:
            self._preview = {}

    def cancel(self) -> bool:
        """Put back what is being dragged; False if nothing is."""
        if self._drag is None:
            return False
        self._drag = self._band = None
        self._snap = Snap()
        self._preview = {}
        self.refresh()
        self.selection_changed.emit()
        self.update()
        return True

    # --- the keyboard --------------------------------------------------------------------

    def event(self, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and self._wants(event)
        ):
            event.accept()
            return True
        return super().event(event)

    def _wants(self, event: QKeyEvent) -> bool:
        if event.matches(QKeySequence.StandardKey.SelectAll):
            return True
        if event.modifiers() & ~_PLAIN:
            return False
        key = Qt.Key(event.key())
        if key == Qt.Key.Key_Escape:
            return self._drag is not None or bool(self._selected or self._letter)
        if key in _ENTER:
            return len(self._selected) == 1 or bool(self._letter)
        return bool(self._selected or self._letter) and (key in _ARROWS or key in _DELETE)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        if not self._wants(event):
            super().keyPressEvent(event)
            return
        key = Qt.Key(event.key())
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all()
        elif key == Qt.Key.Key_Escape:
            if not self.cancel():
                self.select([])
        elif self._letter:
            self._letter_key(key, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        elif key in _ENTER:
            self._finish_nudge()
            panel = self.selection[0]
            if panel.image_id:
                self.crop_requested.emit(panel.id)
            else:
                self.format_requested.emit(panel.graph_id, None, ())
        elif key in _DELETE:
            self._finish_nudge()
            self.remove_requested.emit(tuple(p.id for p in self.selection))
        else:
            big = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            step = BIG_STEP_MM if big else STEP_MM
            dx, dy = _ARROWS[key]
            start, x, y = self._nudge if self._nudge is not None else (self.selection, 0.0, 0.0)
            self._nudge = (start, x + dx * step, y + dy * step)
            self._show(moved(start, *self._nudge[1:]))
            self.reached.emit(self.rect_of(box_of(self.selection[0])))

    def _letter_key(self, key: Qt.Key, shift: bool) -> None:
        """What Enter, Delete and the arrow keys do with the letter selected."""
        panel = self.letter_panel
        if panel is None:
            return
        if key in _ENTER:
            self._finish_nudge()
            self.letter_format_requested.emit()
        elif key in _DELETE:
            self._finish_nudge()
            self.letter_removed.emit(panel.id)
        else:
            step = BIG_LETTER_STEP_MM if shift else LETTER_STEP_MM
            dx, dy = _ARROWS[key]
            if self._nudge is None:
                self._nudge = ((panel,), 0.0, 0.0)
            x, y = panel.x + panel.letter_x, panel.y + panel.letter_y
            self._show([self._with_letter_at(panel, x + dx * step, y + dy * step)])
            box = self.letter_box(panel.id)
            if box is not None:
                self.reached.emit(self.rect_of(box))

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        if not event.isAutoRepeat():
            self._finish_nudge()
        super().keyReleaseEvent(event)

    def _finish_nudge(self) -> None:
        nudge, self._nudge = self._nudge, None
        if nudge is not None:
            self._send(nudge[0], MOVE_LETTER if self._letter else "Move")

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 (Qt API)
        super().focusInEvent(event)
        if self._chosen_ids():
            return
        if event.reason() == Qt.FocusReason.TabFocusReason:
            self._step(1)
        elif event.reason() == Qt.FocusReason.BacktabFocusReason:
            self._step(-1)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 (Qt API)
        self._finish_nudge()
        super().focusOutEvent(event)

    def focusNextPrevChild(self, forward: bool) -> bool:  # noqa: N802 (Qt API)
        """Tab selects the next panel or annotation, and leaves the page after the last."""
        if self.hasFocus() and self._chosen_ids() and self._step(1 if forward else -1):
            return True
        return super().focusNextPrevChild(forward)

    def _chosen_ids(self) -> list[str]:
        editor = self.annotations
        held = self._selected | {self._letter}  # Tab goes on from the panel of a letter
        chosen = [p.id for p in reading_order(self.panels) if p.id in held]
        return chosen or ([a.id for a in editor.selection] if editor is not None else [])

    def _step(self, by: int) -> bool:
        """Select the panel or annotation after (-1: before) the one selected, or the first
        (the last). False if there is none."""
        editor = self.annotations
        if editor is None:
            return False
        panels, chosen = [p.id for p in reading_order(self.panels)], self._chosen_ids()
        ids = [*panels, *editor.shown_ids()]
        known = [i for i in chosen if i in ids]
        if known:
            at = ids.index(known[-1] if by > 0 else known[0]) + by
        else:
            at = 0 if by > 0 else len(ids) - 1
        if not 0 <= at < len(ids):
            return False
        if ids[at] in panels:
            self.select([ids[at]])
            self.reached.emit(self.rect_of(box_of(self.selection[0])))
        else:
            editor.select(ids[at])
            editor.show_reached()
        return True

    # --- dropping a graph ----------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 (Qt API)
        data = event.mimeData()
        if self.layout_ is not None and (data.hasFormat(GRAPH_MIME) or image_files(data)):
            event.acceptProposedAction()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802 (Qt API)
        if not event.mimeData().hasFormat(GRAPH_MIME):
            event.acceptProposedAction()
            return
        graph_id = bytes(event.mimeData().data(GRAPH_MIME).data()).decode()
        self._hold(graph_id, event.position())
        if self._ghost is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 (Qt API)
        self._let_go()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 (Qt API)
        if not event.mimeData().hasFormat(GRAPH_MIME):
            if files := image_files(event.mimeData()):
                event.acceptProposedAction()
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                self.files_dropped.emit(files, *self.to_page(event.position()))
            return
        graph_id = bytes(event.mimeData().data(GRAPH_MIME).data()).decode()
        self._hold(graph_id, event.position())
        ghost = self._ghost
        self._let_go()
        if ghost is not None:
            event.acceptProposedAction()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.dropped.emit(graph_id, ghost[1].left, ghost[1].top)

    def _hold(self, graph_id: str, position: QPointF) -> None:
        """Show where the graph goes if it is dropped now: with its middle under the
        pointer, snapped."""
        size = self._new_size(graph_id)
        self._ghost = None
        self._snap = Snap()
        if size is not None and self.page_rect().contains(position):
            x, y = self.to_page(position)
            place = Place(Box(x - size[0] / 2, y - size[1] / 2, x + size[0] / 2, y + size[1] / 2))
            self._snap = snap_move(place, self._others(()), self._page_size(), SNAP_PX / self.zoom)
            self._ghost = (graph_id, place.moved(self._snap.dx, self._snap.dy).box)
        self.update()

    def _let_go(self) -> None:
        self._ghost = None
        self._snap = Snap()
        self.update()
