"""The *Crop image* dialog: which part of an image a panel of a layout shows (SPEC.md,
Layouts; docs/DESIGN.md, section 14).

A workbench dialog. The whole image is at the left with a frame around the part that is
kept: drag its edges, its corners or the frame itself, or type the pixels at the right.
The image is not changed; the panel only shows less of it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.colors import CURVIS
from curvis.charts.images import FULL, GOOD_DPI, MIN_CROP, Crop, ProjectImage, cropped, resolution
from curvis.charts.layout import Panel
from curvis.charts.render_qt.image_pictures import ImagePictures
from curvis.ui.dialogs import (
    DialogSkeleton,
    Severity,
    buddy_label,
    form_layout,
    secondary_label,
    size_workbench,
)

if TYPE_CHECKING:
    from curvis.compute.scheduler import Scheduler

HANDLE_PX = 8.0
REACH_PX = 6.0
"""An edge is dragged from this close to it."""
EDGES = ("left", "top", "right", "bottom")
KEPT = "The image itself is not changed. You can show all of it again at any time."

_CURSORS = {
    (-1, -1): Qt.CursorShape.SizeFDiagCursor,
    (1, 1): Qt.CursorShape.SizeFDiagCursor,
    (1, -1): Qt.CursorShape.SizeBDiagCursor,
    (-1, 1): Qt.CursorShape.SizeBDiagCursor,
    (0, -1): Qt.CursorShape.SizeVerCursor,
    (0, 1): Qt.CursorShape.SizeVerCursor,
    (-1, 0): Qt.CursorShape.SizeHorCursor,
    (1, 0): Qt.CursorShape.SizeHorCursor,
    (0, 0): Qt.CursorShape.SizeAllCursor,
}


def resolution_text(image: ProjectImage, panel: Panel) -> tuple[str, bool]:
    """What to say about the sharpness of ``image`` at the size of ``panel``, and whether
    it is below what journals ask for."""
    dpi = resolution(image, panel)
    if dpi is None:
        return "Vector image: sharp at any size.", False
    low = round(dpi) < GOOD_DPI
    text = f"{round(dpi):,} dpi at this size."
    return (f"{text} Journals ask for {GOOD_DPI} dpi or more." if low else text), low


class CropFrame(QWidget):
    """The whole image with the frame around the part that is kept."""

    changed = Signal(object)
    """(crop): the user dragged the frame."""

    def __init__(self, image: ProjectImage, pictures: ImagePictures, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAccessibleName("Image with the crop frame")
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)
        self.image = image
        self.crop = FULL
        self._pictures = pictures
        self._drag: tuple[tuple[int, int], QPointF, Crop] | None = None
        pictures.ready.connect(lambda _slot: self.update())

    def show_crop(self, crop: Crop) -> None:
        self.crop = crop
        self.update()

    def image_rect(self) -> QRectF:
        """The whole image in this widget."""
        room = QRectF(self.rect()).adjusted(HANDLE_PX, HANDLE_PX, -HANDLE_PX, -HANDLE_PX)
        scale = min(room.width() / self.image.width, room.height() / self.image.height)
        size = QPointF(self.image.width * scale, self.image.height * scale)
        return QRectF(room.center() - size / 2, room.center() + size / 2)

    def frame_rect(self) -> QRectF:
        r, c = self.image_rect(), self.crop
        return QRectF(
            r.left() + c.left * r.width(), r.top() + c.top * r.height(), c.width * r.width(),
            c.height * r.height(),
        )  # fmt: skip

    def part_at(self, at: QPointF) -> tuple[int, int] | None:
        """Which edges of the frame are at ``at`` ((0, 0): inside it), or None."""
        r = self.frame_rect()
        if not r.adjusted(-REACH_PX, -REACH_PX, REACH_PX, REACH_PX).contains(at):
            return None
        near = []
        for value, start, end in (
            (at.x(), r.left(), r.right()),
            (at.y(), r.top(), r.bottom()),
        ):
            first, last = abs(value - start), abs(value - end)
            near.append(0 if min(first, last) > REACH_PX else -1 if first < last else 1)
        return near[0], near[1]

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect, frame = self.image_rect(), self.frame_rect()
        ratio = self.devicePixelRatioF()
        painter.fillRect(rect, QColor(CURVIS.page))
        size = (round(rect.width() * ratio), round(rect.height() * ratio))
        picture = self._pictures.picture("crop", self.image.id, FULL, *size)
        if picture is not None:
            painter.drawImage(rect, picture)
        elif problem := self._pictures.problem("crop"):
            painter.setPen(QColor(CURVIS.ink))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), problem)
        off = QPainterPath()
        off.addRect(rect)
        off.addRect(frame)  # a hole
        shade = self.palette().color(QPalette.ColorRole.Shadow)
        shade.setAlphaF(0.55)
        painter.fillPath(off, shade)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 1.5))
        painter.drawRect(frame)
        painter.setBrush(self.palette().color(QPalette.ColorRole.Base))
        for x in (frame.left(), frame.center().x(), frame.right()):
            for y in (frame.top(), frame.center().y(), frame.bottom()):
                if (x, y) != (frame.center().x(), frame.center().y()):
                    half = HANDLE_PX / 2
                    painter.drawRect(QRectF(x - half, y - half, HANDLE_PX, HANDLE_PX))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        part = self.part_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and part is not None:
            self._drag = (part, event.position(), self.crop)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        if self._drag is None:
            part = self.part_at(event.position())
            if part is None:
                self.unsetCursor()
            else:
                self.setCursor(_CURSORS[part])
            return
        part, start, crop = self._drag
        rect = self.image_rect()
        by = event.position() - start
        x = _dragged(crop.left, crop.right, part[0], by.x() / rect.width(), part == (0, 0))
        y = _dragged(crop.top, crop.bottom, part[1], by.y() / rect.height(), part == (0, 0))
        self.changed.emit(Crop(x[0], y[0], x[1], y[1]))

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802 (Qt API)
        self._drag = None


def _dragged(start: float, end: float, side: int, by: float, whole: bool) -> tuple[float, float]:
    """One direction of the frame after a drag, inside the image."""
    if whole:
        by = max(-start, min(by, 1 - end))
        return start + by, end + by
    if side < 0:
        start = max(0.0, min(start + by, end - MIN_CROP))
    elif side > 0:
        end = min(1.0, max(end + by, start + MIN_CROP))
    return start, end


class CropDialog(QDialog):
    """Asks which part of ``image`` the ``panel`` shows (:attr:`panel`, once accepted)."""

    def __init__(
        self,
        panel: Panel,
        image: ProjectImage,
        scheduler: Scheduler | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Crop image")
        self.image = image
        self._old = self.panel = panel
        self.skeleton = DialogSkeleton(self, "Crop")
        self.pictures = ImagePictures(lambda _id: image, scheduler, self)
        row = QHBoxLayout()
        box = QGroupBox("Image")
        inside = QVBoxLayout(box)
        self.frame = CropFrame(image, self.pictures, box)
        self.frame.changed.connect(self.set_crop)
        inside.addWidget(self.frame)
        row.addWidget(box, 1)
        side = QGroupBox("Part to show")
        column = QVBoxLayout(side)
        form = form_layout()
        self.fields: dict[str, QDoubleSpinBox] = {}
        across, down = self._lengths
        for edge, text in zip(EDGES, ("&Left", "&Top", "&Right", "&Bottom"), strict=True):
            field = self.fields[edge] = QDoubleSpinBox()
            field.setRange(0, across if edge in ("left", "right") else down)
            field.setDecimals(1 if image.format.is_vector else 0)
            if not image.format.is_vector:
                field.setSuffix(" px")
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda _value, edge=edge: self._typed(edge))
            form.addRow(buddy_label(text, field), field)
        column.addLayout(form)
        self.reset_button = QPushButton("Show &whole image")
        self.reset_button.setAutoDefault(False)
        self.reset_button.clicked.connect(lambda: self.set_crop(FULL))
        column.addWidget(self.reset_button)
        note = secondary_label(KEPT)
        note.setWordWrap(True)
        column.addWidget(note)
        column.addStretch(1)
        side.setFixedWidth(230)
        row.addWidget(side)
        self.skeleton.body.addLayout(row)
        self.set_crop(panel.crop)
        size_workbench(self)
        self.fields["left"].setFocus()

    @property
    def _lengths(self) -> tuple[float, float]:
        return self.image.width, self.image.height

    @property
    def changed(self) -> bool:
        return self.panel.crop != self._old.crop

    def set_crop(self, crop: Crop) -> None:
        """Keep the part ``crop``, on whole pixels."""
        crop = self._on_pixels(crop)
        self.panel = cropped(self._old, self.image, crop) if crop != self._old.crop else self._old
        self.frame.show_crop(crop)
        across, down = self._lengths
        for edge, field in self.fields.items():
            with QSignalBlocker(field):
                length = across if edge in ("left", "right") else down
                field.setValue(getattr(crop, edge) * length)
        self.reset_button.setEnabled(crop != FULL)
        text, low = resolution_text(self.image, self.panel)
        size = f"{self.panel.width:.1f} × {self.panel.height:.1f} mm on the page. {text}"
        self.skeleton.set_status(size, Severity.WARNING if low else Severity.INFO)

    def _on_pixels(self, crop: Crop) -> Crop:
        if self.image.format.is_vector:
            return crop
        across, down = self._lengths

        def on(share: float, length: float) -> float:
            return round(share * length) / length

        new = Crop(
            on(crop.left, across), on(crop.top, down), on(crop.right, across), on(crop.bottom, down)
        )
        return new if min(new.width, new.height) >= MIN_CROP else crop

    def _typed(self, edge: str) -> None:
        across, down = self._lengths
        crop = self.panel.crop
        length = across if edge in ("left", "right") else down
        value = self.fields[edge].value() / length
        values = {e: getattr(crop, e) for e in EDGES}
        if edge in ("left", "top"):  # an edge does not go past the other one
            other = values["right" if edge == "left" else "bottom"]
            values[edge] = max(0.0, min(value, other - MIN_CROP))
        else:
            other = values["left" if edge == "right" else "top"]
            values[edge] = min(1.0, max(value, other + MIN_CROP))
        self.set_crop(Crop(**values))

    def done(self, result: int) -> None:
        self.pictures.close()
        super().done(result)
