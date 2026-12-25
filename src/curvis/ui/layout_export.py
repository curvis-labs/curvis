"""What the document tab does to export the layout shown and to copy it to the clipboard
(SPEC.md, Layouts). Both are drawn in a worker process; the status bar says when they are done.

The SVG images of a page are drawn before that, on a thread of the app (see
:mod:`curvis.charts.render_mpl.layout_export`): a job of their own, whose node is the one of the
export with :data:`PICTURES` in front.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog

    from curvis.charts.data import ChartData
    from curvis.charts.layout import LayoutSpec
    from curvis.charts.render_mpl.export import CopiedGraph, ExportFormat, TiffColors
    from curvis.charts.render_mpl.layout_export import LayoutContent
    from curvis.charts.spec import ChartSpec
    from curvis.compute.jobs import Job
    from curvis.compute.scheduler import Scheduler
    from curvis.core import Document
    from curvis.ui.layout_page import LayoutPage

PICTURES = "pictures:"

type MakeJob = Callable[[LayoutContent], Job]


class LayoutExportActions:
    """Export and copy the layout shown (a mixin: it reads the tab's document and engines)."""

    layout_page: LayoutPage | None
    _waiting_for_pictures: dict[str, MakeJob]
    """The job to run once the SVG images of a page are drawn, by its node."""
    _copied: str
    """What is being copied: "graph" or "layout"."""
    _figure_project: tuple[bytes, str] | None

    # provided by DocumentTab
    if TYPE_CHECKING:
        document: Document
        message: Any
        graph_engine: Any
        scheduler: Scheduler | None
        _copy_node: str
        _pending_exports: dict[str, Path]
        _export_settings: tuple[str, int] | None
        _export_defaults: Callable[[], tuple[str, int]]
        _export_colors: str
        _export_folder: Path | None

        @property
        def current_layout(self) -> LayoutSpec | None: ...
        def _exec_dialog(self, dialog: QDialog) -> int: ...
        def _graph_data(self, spec: ChartSpec) -> ChartData: ...
        def _ask_export_path(
            self, spec: ChartSpec | LayoutSpec, fmt: ExportFormat
        ) -> Path | None: ...
        def _put_on_clipboard(self, graph: CopiedGraph) -> bool: ...
        def _take_project(self, what: str, figure_id: str) -> bool: ...
        def _ensure_layout_page(self) -> LayoutPage: ...

    def export_layout(self) -> bool:
        """Ask for a format and a file, then export the layout shown."""
        from curvis.charts.render_mpl.export import ExportFormat, TiffColors
        from curvis.ui.export_dialog import ExportDialog

        layout = self.current_layout
        if layout is None:
            return False
        fmt, dpi = self._export_settings or self._export_defaults()
        dialog = ExportDialog(
            layout,
            fmt=ExportFormat(fmt),
            dpi=dpi,
            colors=TiffColors(self._export_colors),
            warnings=self._export_warnings(layout),
            parent=self,  # type: ignore[arg-type]
        )
        try:
            if not self._exec_dialog(dialog):
                return False
            chosen, dpi, colors = dialog.export_format, dialog.dpi.value(), dialog.colors
            self._export_colors = dialog.colors_combo.currentData()
        finally:
            dialog.deleteLater()
        self._export_settings = (chosen.value, dpi)
        path = self._ask_export_path(layout, chosen)
        if path is None:
            return False
        self._export_folder = path.parent
        return self.start_layout_export(path, chosen, dpi, colors)

    def start_layout_export(
        self, path: Path, fmt: ExportFormat, dpi: int, colors: TiffColors | str = "rgb"
    ) -> bool:
        """Write the layout shown to ``path``."""
        from curvis.charts.render_mpl.layout_export import IMAGE_DPI, export_layout
        from curvis.compute.jobs import Job

        content = self._layout_content()
        if content is None:
            return False

        def make(ready: LayoutContent) -> Job:
            return Job(export_layout, (ready, str(path), fmt.value, dpi, str(colors)))

        if self.scheduler is None:
            try:
                make(content)()
            except (OSError, ValueError) as exc:
                self.message.emit(f"Could not export {path.name}: {exc}")
                return False
            self.message.emit(f"Exported {path.name}.")
            return True
        node = f"export:{path}"
        self._pending_exports[node] = path
        self.message.emit(f"Exporting {path.name}…")
        self._draw_layout(node, content, make, dpi if fmt.is_image else IMAGE_DPI, not fmt.is_image)
        return True

    def copy_layout(self) -> bool:
        """Put the layout shown on the clipboard, as an image and a drawing."""
        from curvis.charts.render_mpl.layout_export import copy_layout
        from curvis.ui.graph_clipboard import vector_format

        self._copied = "layout"
        self._figure_project = None
        return self._copy_page(copy_layout, vector_format())

    def copy_layout_with_data(self) -> bool:
        """Put the layout shown on the clipboard with its data, so that it opens in Curvis
        from a Word or PowerPoint document (Windows only)."""
        from curvis.charts.render_mpl.emf import copy_layout

        layout = self.current_layout
        if layout is None or not self._take_project("layout", layout.id):
            return False
        return self._copy_page(copy_layout)

    def _copy_page(self, draw: Callable[..., CopiedGraph], *args: object) -> bool:
        """Put the layout shown on the clipboard as ``draw`` draws it."""
        from curvis.charts.render_mpl.export import COPY_DPI
        from curvis.compute.jobs import Job

        content = self._layout_content()
        if content is None:
            return False

        def make(ready: LayoutContent) -> Job:
            return Job(draw, (ready, *args))

        if self.scheduler is None:
            return self._put_on_clipboard(make(content)())
        self.message.emit("Copying the layout…")
        # The node of a copied graph too: only the last one copied counts.
        self._draw_layout(self._copy_node, content, make, COPY_DPI, True)
        return True

    def _draw_layout(
        self, node: str, content: LayoutContent, make: MakeJob, dpi: float, vector: bool
    ) -> None:
        """Submit the job ``make`` gives for ``content`` as ``node``, after one that draws the
        SVG images on it if it has any."""
        from curvis.charts.render_mpl.layout_export import with_svg_pictures
        from curvis.compute.jobs import Job
        from curvis.io.images import IMPORTS

        assert self.scheduler is not None
        self._forget_pictures(node)
        if not content.has_svg:
            self.scheduler.submit(node, make(content), weight="heavy", delay_ms=0)
            return
        self.scheduler.cancel(node)  # an older one must not come out in the meantime
        self._waiting_for_pictures[PICTURES + node] = make
        job = Job(with_svg_pictures, (content, dpi), {"vector": vector}, imports=IMPORTS)
        self.scheduler.submit(PICTURES + node, job, delay_ms=0)

    def _forget_pictures(self, node: str) -> None:
        """Stop drawing the SVG images of an older export or copy as ``node``."""
        if self._waiting_for_pictures.pop(PICTURES + node, None) and self.scheduler is not None:
            self.scheduler.cancel(PICTURES + node)

    def _on_pictures_ready(self, node: str, content: object) -> bool:
        """Whether ``node`` drew the SVG images of a page; then the page itself is drawn."""
        make = self._waiting_for_pictures.pop(node, None)
        if make is not None and self.scheduler is not None:
            job = make(cast("LayoutContent", content))
            self.scheduler.submit(node.removeprefix(PICTURES), job, weight="heavy", delay_ms=0)
        return make is not None

    def _failed_drawing(self, node: str) -> str:
        """The node of the export or copy that failed when ``node`` did."""
        if self._waiting_for_pictures.pop(node, None) is None:
            return node
        return node.removeprefix(PICTURES)

    # --- what is exported ----------------------------------------------------------------

    def _undrawn(self, layout: LayoutSpec) -> set[str]:
        """The graphs on ``layout`` that cannot be drawn now."""
        engine = self.graph_engine
        return set(layout.graph_ids) & set(engine.errors) if engine is not None else set()

    def _export_warnings(self, layout: LayoutSpec) -> list[str]:
        """What would be missing or not sharp in an export of ``layout``."""
        from curvis.ui.layout_page import blurred_note, cut_note

        undrawn = len(self._undrawn(layout))
        notes = [
            "1 graph cannot be drawn now and is left out."
            if undrawn == 1
            else f"{undrawn} graphs cannot be drawn now and are left out."
            if undrawn
            else "",
            cut_note(layout),
            blurred_note(layout, {i.id: i for i in self.document.images}),
        ]
        return [n for n in notes if n]

    def _layout_content(self) -> LayoutContent | None:
        """The layout shown with its graphs, images and calculated values as they are now."""
        layout = self.current_layout
        return self._content_of(layout) if layout is not None else None

    def _content_of(self, layout: LayoutSpec) -> LayoutContent:
        """``layout`` with its graphs, images and calculated values as they are now."""
        from curvis.charts.render_mpl.layout_export import LayoutContent

        undrawn = self._undrawn(layout)
        graphs = {}
        for graph_id in layout.graph_ids:
            spec = self.document.graph(graph_id)
            graphs[graph_id] = (spec, None if graph_id in undrawn else self._graph_data(spec))
        images = {i: self.document.image(i) for i in layout.image_ids}
        refs = layout.value_refs
        values = self._ensure_layout_page().value_source().look_up(*refs) if refs else None
        return LayoutContent(layout, graphs, images, values)
