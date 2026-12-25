"""Figures in Word and PowerPoint documents, as the window sees them (a trial; ROADMAP.md,
step 10.6b): copying a graph with its data, and a tab whose Save goes to the document.

Nothing here needs Windows; :mod:`curvis.ole` does the talking."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from PySide6.QtCore import QDeadlineTimer, QEventLoop
from PySide6.QtWidgets import QApplication

if TYPE_CHECKING:
    from curvis.ole.figure import Figure
    from curvis.ui.document_tab import DocumentTab

SETTLE_MS = 10_000
"""How long Save waits for results that are still being calculated."""

COPIED = "Copied the graph with its data. Paste it in Word or PowerPoint and double-click it there."
SAVED = "Updated the figure in the document."
NO_GRAPH_LEFT = "The graph of this figure was deleted. Undo that, then save again."


class DocumentFigure(Protocol):
    """The figure of a document that a tab edits."""

    @property
    def title(self) -> str:
        """What the tab is called."""

    def update(self, figure: Figure) -> None:
        """Put the changed figure in the document; ``OSError`` if that fails."""

    def closed(self) -> None:
        """The tab was closed."""


def project_of_graph(tab: DocumentTab, graph_id: str) -> bytes:
    """The project file of the graph ``graph_id`` alone, with only what it needs."""
    from curvis.core.figure_project import figure_document
    from curvis.ole.figure import project_bytes

    engine = tab.engine
    reads: Callable[[str], tuple[str, ...]] = (
        engine.graph.reads if engine is not None else lambda _node: ()
    )
    return project_bytes(figure_document(tab.document, graph_id, reads, tab.global_constants))


def draw_figure(tab: DocumentTab, graph_id: str) -> Figure:
    """The project in ``tab`` and the picture of its graph ``graph_id``, both as they are now.

    Drawn here and not by the scheduler: the document waits for it when it is closing."""
    from curvis.charts.render_mpl.export import copy_graph
    from curvis.ole.figure import Figure, project_bytes

    deadline = QDeadlineTimer(SETTLE_MS)
    flags = QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
    while tab.is_computing and not deadline.hasExpired():
        QApplication.processEvents(flags, 20)
    spec = tab.document.graph(graph_id)
    picture = copy_graph(spec, tab._graph_data(spec), "svg")
    return Figure(project_bytes(tab.document), picture.png)


__all__ = (
    "COPIED",
    "NO_GRAPH_LEFT",
    "SAVED",
    "DocumentFigure",
    "draw_figure",
    "project_of_graph",
)
