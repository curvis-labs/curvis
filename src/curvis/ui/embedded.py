"""Figures in Word and PowerPoint documents, as the window sees them (SPEC.md, Copy with data):
copying a graph or layout with its data, and a tab whose Save goes to the document.

Nothing here needs Windows; :mod:`curvis.ole` does the talking."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from PySide6.QtCore import QDeadlineTimer, QEventLoop
from PySide6.QtWidgets import QApplication

if TYPE_CHECKING:
    from curvis.charts.render_mpl.export import CopiedGraph
    from curvis.ole.figure import Figure
    from curvis.ui.document_tab import DocumentTab

SETTLE_MS = 10_000
"""How long Save waits for results that are still being calculated."""

COPIED = (
    "Copied the {} with its data. Everyone who gets the document you paste it in can see the data."
)
SAVED = "Updated the figure in the document."
NOTHING_LEFT = "The graph or layout of this figure was deleted. Undo that, then save again."


class DocumentFigure(Protocol):
    """The figure of a document that a tab edits."""

    @property
    def title(self) -> str:
        """What the tab is called."""

    def update(self, figure: Figure) -> None:
        """Put the changed figure in the document; ``OSError`` if that fails."""

    def closed(self) -> None:
        """The tab was closed."""


def project_of(tab: DocumentTab, figure_id: str) -> bytes:
    """The project file of the graph or layout ``figure_id`` alone, with only what it needs."""
    from curvis.core.figure_project import figure_document
    from curvis.ole.figure import project_bytes

    engine = tab.engine
    reads: Callable[[str], tuple[str, ...]] = (
        engine.graph.reads if engine is not None else lambda _node: ()
    )
    return project_bytes(figure_document(tab.document, figure_id, reads, tab.global_constants))


def draw_figure(tab: DocumentTab, figure_id: str) -> Figure:
    """The project in ``tab`` and the picture of its graph or layout ``figure_id``, both as
    they are now.

    Drawn here and not by the scheduler: the document waits for it when it is closing."""
    from curvis.ole.figure import Figure, project_bytes

    deadline = QDeadlineTimer(SETTLE_MS)
    flags = QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
    while tab.is_computing and not deadline.hasExpired():
        QApplication.processEvents(flags, 20)
    picture = _picture(tab, figure_id)
    return Figure(project_bytes(tab.document), picture.png, picture.vector, figure_id)


def _picture(tab: DocumentTab, figure_id: str) -> CopiedGraph:
    from curvis.charts.render_mpl.emf import PHOTO_DPI, copy_graph, copy_layout
    from curvis.charts.render_mpl.layout_export import with_svg_pictures

    layout = next((x for x in tab.document.layouts if x.id == figure_id), None)
    if layout is None:
        spec = tab.document.graph(figure_id)
        return copy_graph(spec, tab._graph_data(spec))
    content = tab._content_of(layout)
    if content.has_svg:
        content = with_svg_pictures(content, PHOTO_DPI, vector=True)
    return copy_layout(content)


__all__ = (
    "COPIED",
    "NOTHING_LEFT",
    "SAVED",
    "DocumentFigure",
    "draw_figure",
    "project_of",
)
