"""What a document holds of a figure: a small Curvis project and a picture of its graph."""

from __future__ import annotations

import functools
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from curvis.ole.emf import Bitmap, bitmap_from_png

if TYPE_CHECKING:
    from curvis.core import Document


@dataclass(frozen=True)
class Figure:
    """The contents of a figure; replaced as a whole when it is saved."""

    project: bytes
    """A project file (.cvp)."""
    png: bytes
    """The graph at the resolution of its picture in the document."""

    @functools.cached_property
    def bitmap(self) -> Bitmap:
        return bitmap_from_png(self.png)


def project_bytes(document: Document) -> bytes:
    """``document`` as a project file."""
    from curvis.io.project import save

    with tempfile.TemporaryDirectory(prefix="curvis-") as folder:
        path = Path(folder) / "figure.cvp"
        save(document, path)
        return path.read_bytes()


def read_project(data: bytes) -> Document:
    """The project in ``data``; :class:`~curvis.io.project.ProjectFileError` if it is not one."""
    from curvis.io.project import load

    with tempfile.TemporaryDirectory(prefix="curvis-") as folder:
        path = Path(folder) / "figure.cvp"
        path.write_bytes(data)
        return load(path)


__all__ = ("Figure", "project_bytes", "read_project")
