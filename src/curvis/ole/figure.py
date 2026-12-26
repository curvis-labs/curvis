"""What a document holds of a figure: a small Curvis project and a picture of its graph
or layout."""

from __future__ import annotations

import functools
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from curvis.ole.emf import Bitmap, bitmap_from_png, emf, metafile_size

if TYPE_CHECKING:
    from curvis.core import Document
    from curvis.io.project import ProjectFileError


@dataclass(frozen=True)
class Figure:
    """The contents of a figure; replaced as a whole when it is saved."""

    project: bytes
    """A project file (.cvp)."""
    png: bytes
    """The picture as pixels, for programs that take no drawing."""
    drawing: bytes = b""
    """The picture as an enhanced metafile. Figures of the trial version have none."""
    shown: str = ""
    """The id of the graph or layout in the picture ("": the only graph)."""

    @functools.cached_property
    def metafile(self) -> bytes:
        return self.drawing or emf(self.bitmap)

    @property
    def size(self) -> tuple[int, int]:
        """Width and height in hundredths of a millimetre."""
        return metafile_size(self.metafile)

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


def cannot_open(problem: ProjectFileError) -> str:
    """What to tell the user about a figure whose project cannot be read."""
    from curvis.io.project import NewerVersionError

    if isinstance(problem, NewerVersionError):
        return (
            "This figure was made with a newer version of Curvis. Update Curvis to open it. "
            "The figure in the document was not changed."
        )
    return "This figure cannot be opened: the data in the document is damaged."


__all__ = ("Figure", "cannot_open", "project_bytes", "read_project")
