"""The images of a project as they are drawn on screen: the part and the size a panel needs.

:class:`ImagePictures` makes them with the scheduler, so a large gel never holds up the
window. Until a new size is ready, the last picture of the same part is shown stretched.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from curvis.charts.images import Crop, ProjectImage
from curvis.compute.jobs import Job

if TYPE_CHECKING:
    from curvis.compute.scheduler import Scheduler

RESIZE_MS = 40
"""While a panel is resized, its picture is made again this long after the last change."""
UNREADABLE = "This image cannot be read."

_numbers = itertools.count(1)


@dataclass
class _Slot:
    """What one place shows, and what it waits for."""

    wanted: tuple[str, Crop, int, int] | None = None
    ready: tuple[str, Crop, int, int] | None = None
    picture: QImage | None = None
    problem: str = ""


class ImagePictures(QObject):
    """Pictures of images for the places (``slot``) of one widget."""

    ready = Signal(str)
    """(slot): its picture has changed."""

    def __init__(
        self,
        find: Callable[[str], ProjectImage | None],
        scheduler: Scheduler | None,
        parent: QObject | None = None,
    ) -> None:
        """``find`` gives the image with an id. Without a ``scheduler`` pictures are made
        at once."""
        super().__init__(parent)
        self.find = find
        self._scheduler = scheduler
        self._node = f"picture:{next(_numbers)}:"
        self._slots: dict[str, _Slot] = {}
        self._closed = False
        if scheduler is not None:
            scheduler.finished.connect(self._on_finished)
            scheduler.failed.connect(self._on_failed)

    def picture(
        self, slot: str, image_id: str, crop: Crop, width: int, height: int
    ) -> QImage | None:
        """The picture to draw now; one that fits better is made if there is none yet."""
        state = self._slots.setdefault(slot, _Slot())
        wanted = (image_id, crop, max(1, width), max(1, height))
        if state.wanted != wanted and not self._closed:
            image = self.find(image_id)
            if image is None:
                return None
            self._make(slot, state, image, wanted)
        if state.ready is None or state.ready[:2] != wanted[:2]:
            return None
        return state.picture

    def problem(self, slot: str) -> str:
        state = self._slots.get(slot)
        return state.problem if state is not None else ""

    @property
    def is_idle(self) -> bool:
        return all(s.wanted == s.ready or s.problem for s in self._slots.values())

    def keep(self, slots: set[str]) -> None:
        """Forget all other slots."""
        for slot in [s for s in self._slots if s not in slots]:
            del self._slots[slot]
            if self._scheduler is not None:
                self._scheduler.cancel(self._node + slot)

    def close(self) -> None:
        """Let go of the pictures; no new ones are made."""
        self._closed = True
        self.keep(set())
        if self._scheduler is not None:
            self._scheduler.finished.disconnect(self._on_finished)
            self._scheduler.failed.disconnect(self._on_failed)
            self._scheduler = None

    def _make(
        self, slot: str, state: _Slot, image: ProjectImage, wanted: tuple[str, Crop, int, int]
    ) -> None:
        from curvis.io.images import IMPORTS, ImageError, picture

        again = state.wanted is not None and state.wanted[:2] == wanted[:2]
        state.wanted, state.problem = wanted, ""
        job = Job(picture, (image, *wanted[1:]), imports=IMPORTS)
        if self._scheduler is not None:
            self._scheduler.submit(self._node + slot, job, delay_ms=RESIZE_MS if again else 0)
            return
        try:
            self._store(state, job())
        except (ImageError, OSError):
            state.problem = UNREADABLE

    @staticmethod
    def _store(state: _Slot, pixels: Any) -> None:
        height, width = pixels.shape[:2]
        data = pixels.tobytes()
        picture = QImage(data, width, height, 4 * width, QImage.Format.Format_RGBA8888)
        # Premultiplied is what the painter draws fastest; it is a copy with its own memory.
        state.picture = picture.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        state.ready = state.wanted

    def _on_finished(self, node: str, pixels: object) -> None:
        state = self._slots.get(node.removeprefix(self._node))
        if state is not None and node.startswith(self._node):
            self._store(state, pixels)
            self.ready.emit(node.removeprefix(self._node))

    def _on_failed(self, node: str, _error: object) -> None:
        state = self._slots.get(node.removeprefix(self._node))
        if state is not None and node.startswith(self._node):
            state.problem = UNREADABLE
            self.ready.emit(node.removeprefix(self._node))
