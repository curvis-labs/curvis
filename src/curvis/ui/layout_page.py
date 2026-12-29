"""A layout as it fills the project tab: the page and, beside it, the side panel
(docs/DESIGN.md, section 14).

It follows the document: the page shows the layout as it is after every command, and draws
a graph again when the graph engine has new plot data for it. What the user does on the
page or in the panel becomes a command here. Made when the first layout is shown, so that a
project without layouts opens as fast as before.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QShowEvent
from PySide6.QtWidgets import QMenu, QSplitter, QVBoxLayout, QWidget

from curvis.analysis.result import DEFAULT_P_DISPLAY
from curvis.charts.annotations import Align
from curvis.charts.arrange import Direction, aligned, distributed, free_place
from curvis.charts.images import GOOD_DPI, MM_PER_INCH, ProjectImage, aspect_of, fitted, resolution
from curvis.charts.layout import MIN_PANEL_MM, LayoutSpec, LetterStyle, Panel
from curvis.charts.render_qt.image_pictures import ImagePictures
from curvis.charts.render_qt.layout_view import LayoutView, Source
from curvis.charts.spec import Annotation, AnnotationKind
from curvis.core import (
    Command,
    CommandError,
    Document,
    add_panels,
    delete_layout_annotations,
    letter_panels,
    line_up_panels,
    panel_name,
    remove_panels,
    reset_letters,
    set_layout_annotations,
    set_panels,
)
from curvis.ui.annotation_tools import PLACE_HINTS, AnnotationTools
from curvis.ui.annotations_page import annotation_label
from curvis.ui.layout_panel import ALIGN_IDS, DISTRIBUTE_IDS, LayoutPanel
from curvis.ui.page_zoom import PageZoom
from curvis.ui.value_picker import ValueSource

if TYPE_CHECKING:
    from curvis.compute.graph_engine import GraphEngine
    from curvis.compute.scheduler import Scheduler

PANEL_WIDTH = 290
"""Starting width of the side panel."""
NEW_PANEL_MM = 88.0
"""A new panel is at most this wide: two fit beside each other on a double column."""
SMALL_IMAGE_MM = 30.0
"""An image with few pixels is still put on the page this wide."""


def off_page_note(layout: LayoutSpec) -> str:
    """What to say when panels reach past the page, or ""."""
    n = len(layout.off_page)
    if not n:
        return ""
    what = "1 panel reaches" if n == 1 else f"{n} panels reach"
    return f"{what} past the page. Move or resize {'it' if n == 1 else 'them'}."


COPY_IDS = ("layout.copy", "layout.copy_with_data", "layout.export")
"""The end of a menu. *Copy with data* is there on Windows only."""


def cut_note(layout: LayoutSpec) -> str:
    """What to say before exporting a page that panels reach past, or ""."""
    n = len(layout.off_page)
    if not n:
        return ""
    what = "1 panel reaches past the page and is" if n == 1 else f"{n} panels reach past the page"
    return f"{what} cut off." if n == 1 else f"{what} and are cut off."


def blurred_note(layout: LayoutSpec, images: Mapping[str, ProjectImage]) -> str:
    """What to say before exporting images with less than 300 dpi, or ""."""
    found = [resolution(images[p.image_id], p) for p in layout.panels if p.image_id in images]
    n = sum(1 for dpi in found if dpi is not None and round(dpi) < GOOD_DPI)
    if not n:
        return ""
    return f"{'1 image has' if n == 1 else f'{n} images have'} less than {GOOD_DPI:g} dpi."


def lost_note(lost: int) -> str:
    """What to say when ``lost`` calculated values have no number now, or ""."""
    if not lost:
        return ""
    what = "1 calculated value" if lost == 1 else f"{lost} calculated values"
    return f"{what} in the texts {'is' if lost == 1 else 'are'} not in the results now."


def new_panel_size(layout: LayoutSpec, aspect: float) -> tuple[float, float]:
    """The size in mm of a new panel for a graph with this ``aspect`` (width by height)."""
    width = min(NEW_PANEL_MM, layout.width)
    height = width / aspect
    if height > layout.height:
        width, height = layout.height * aspect, layout.height
    return max(width, MIN_PANEL_MM), max(height, MIN_PANEL_MM)


def new_image_size(layout: LayoutSpec, image: ProjectImage) -> tuple[float, float]:
    """The size in mm of a new panel for the whole of ``image``: as a new graph, but no
    larger than it is sharp at 300 dpi, unless it would then be hard to see."""
    aspect = aspect_of(image)
    width = min(NEW_PANEL_MM, layout.width)
    if not image.format.is_vector:
        width = min(width, max(image.width / GOOD_DPI * MM_PER_INCH, SMALL_IMAGE_MM))
    return fitted(min(width, layout.height * aspect), aspect)


class LayoutPage(AnnotationTools, QWidget):
    """The page and the side panel of the layout shown."""

    message = Signal(str)
    state_changed = Signal()
    """Other panels, or another letter, are selected."""
    format_requested = Signal(str, object, object)
    """(graph id, ChartPart or None, sources of the series pointed at)"""
    files_dropped = Signal(object, float, float)
    """(paths, x, y): image files were dropped on the page, in mm."""
    crop_requested = Signal(str)
    """(panel id)"""
    delete_image_requested = Signal(str)
    """(image id)"""
    delete_copy_requested = Signal(str)
    """(id of a graph from another project)"""
    pick_original_requested = Signal(str)
    """(id of a graph from another project)"""
    shown = Signal()
    """The page came into view."""
    annotation_changed = Signal(object, str)
    """(annotations, how: "Move", "Resize", "Change")"""
    annotation_deleted = Signal(object)
    """(ids)"""
    annotation_format_requested = Signal(str)
    """(annotation id)"""
    letter_format_requested = Signal()
    hint = Signal(str)
    """Something to say in the status bar."""

    def __init__(
        self,
        document: Document,
        engine: GraphEngine | None,
        execute: Callable[[Command], bool],
        parent: QWidget | None = None,
        scheduler: Scheduler | None = None,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.engine = engine
        self.scheduler = scheduler
        self._execute = execute
        self._layout_id: str | None = None
        self._actions: Mapping[str, QAction] = {}
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        self.view = LayoutView(self.source, self._new_size, pictures=self.image_pictures())
        self.zoom = PageZoom(self.view, self.splitter)
        self.view.reached.connect(self.zoom.reveal)
        self.zoom.zoomed.connect(self._follow_text)
        self.annotations = self.view.annotations
        self.text_editor = None
        self.panel = LayoutPanel(document, self.source, self.splitter, self.image_pictures())
        self.panel.setMinimumWidth(250)
        self.splitter.addWidget(self.zoom)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([max(400, self.width()), PANEL_WIDTH])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splitter)
        self.view.selection_changed.connect(self._on_selection)
        self.view.changed.connect(self.change_panels)
        self.view.remove_requested.connect(self.remove)
        self.view.dropped.connect(self.add_graph_at)
        self.view.files_dropped.connect(self.files_dropped)
        self.view.crop_requested.connect(self.crop_requested)
        self.view.format_requested.connect(self.format_requested)
        self.view.letter_format_requested.connect(self.letter_format_requested)
        self.view.letter_removed.connect(lambda i: self.set_lettered((i,), False))
        self.view.menu_requested.connect(self._show_menu)
        self.panel.add_requested.connect(self.add_graph)
        self.panel.delete_image_requested.connect(self.delete_image_requested)
        self.panel.delete_copy_requested.connect(self.delete_copy_requested)
        self.panel.pick_original_requested.connect(self.pick_original_requested)
        self.panel.changed.connect(self.change_panels)
        self.annotation_changed.connect(self.change_annotations)
        self.annotation_deleted.connect(self.delete_annotations)
        editor = self.annotations
        assert editor is not None
        editor.added.connect(lambda a: self.annotation_changed.emit((a,), "Add"))
        editor.changed.connect(self.annotation_changed)
        editor.deleted.connect(self.annotation_deleted)
        editor.text_placed.connect(self._type_text)
        editor.edit_requested.connect(self.edit_annotation)
        editor.tool_changed.connect(self._on_tool_changed)
        editor.selection_changed.connect(self._on_selection)
        if engine is not None:
            engine.state_changed.connect(self._on_graph_state)
            if engine.analysis_engine is not None:
                engine.analysis_engine.state_changed.connect(self._on_analysis_state)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt API)
        super().showEvent(event)
        self.shown.emit()

    def _reveal_field(self, field: QWidget) -> None:
        """Scroll to a field that was opened over the page."""
        self.zoom.reveal(QRectF(field.geometry()))

    def image_pictures(self) -> ImagePictures:
        """What draws the images of the project for one widget."""
        return ImagePictures(self.find_image, self.scheduler, self)

    def find_image(self, image_id: str) -> ProjectImage | None:
        return next((i for i in self.document.images if i.id == image_id), None)

    def set_actions(self, actions: Mapping[str, QAction]) -> None:
        self._actions = actions
        self.panel.set_actions(actions)

    # --- what is shown -------------------------------------------------------------------

    @property
    def layout_spec(self) -> LayoutSpec | None:
        """The layout shown, as it is in the document."""
        return next((x for x in self.document.layouts if x.id == self._layout_id), None)

    def show_layout(self, layout_id: str | None) -> None:
        self._layout_id = layout_id
        self.refresh()
        if layout_id is not None:
            self.zoom.show_page(layout_id)
        if layout_id is None and self.document.images:
            from curvis.io.images import forget

            forget()  # decoded images take much memory

    def refresh(self) -> None:
        """Show the layout and the graphs as they are in the document now."""
        layout = self.layout_spec
        self.view.show_layout(layout)
        if layout is None:
            return
        self.refresh_values()
        self.view.setAccessibleName(f"Layout {layout.name}")
        self.panel.set_used({*layout.graph_ids, *layout.image_ids})
        self._on_selection()

    def refresh_values(self) -> None:
        """Show the calculated values in the annotations as they are now, and say what is
        wrong on the page."""
        layout = self.layout_spec
        if layout is None:
            return
        refs, found = layout.value_refs, None
        if refs:
            found = self.value_source().look_up(*refs)
        if refs or self.view.has_values:
            self.view.show_values(found)
        spec = self.view.spec
        shown = [v for a in spec.annotations for v in a.inserted] if spec is not None else []
        lost = sum(1 for v in shown if not v.shown)
        self.panel.show_note(" ".join(t for t in (off_page_note(layout), lost_note(lost)) if t))

    def close_page(self) -> None:
        """Let go of the graphs drawn (the tab is closing)."""
        if self.engine is not None:
            self.engine.state_changed.disconnect(self._on_graph_state)
            if self.engine.analysis_engine is not None:
                self.engine.analysis_engine.state_changed.disconnect(self._on_analysis_state)
            self.engine = None
        self.view.close_drawings()
        self.panel.pictures.close()

    def source(self, graph_id: str) -> Source | None:
        try:
            spec = self.document.graph(graph_id)
        except KeyError:
            return None
        if self.engine is None:
            return Source(spec, None)
        waiting = self.engine.is_stale(graph_id)
        problem = self.engine.errors.get(graph_id, "")
        return Source(spec, self.engine.data.get(graph_id), problem, waiting)

    def _new_size(self, graph_id: str) -> tuple[float, float] | None:
        """The size of a new panel for a graph or an image."""
        layout = self.layout_spec
        image = self.find_image(graph_id)
        if image is not None:
            return new_image_size(layout, image) if layout is not None else None
        try:
            graph = self.document.graph(graph_id)
        except KeyError:
            return None
        return new_panel_size(layout, graph.aspect) if layout is not None else None

    def _on_graph_state(self, graph_id: str) -> None:
        if self._layout_id is not None and self.isVisible():
            self.view.refresh(graph_id)
            self.panel.refresh_pictures()

    def _on_analysis_state(self, analysis_id: str) -> None:
        """An analysis has another result: show its values, once it is up to date."""
        layout, engine = self.layout_spec, self.engine
        if layout is None or engine is None or engine.is_stale(analysis_id):
            return
        if any(ref.analysis_id == analysis_id for ref in layout.value_refs):
            self.refresh_values()

    # --- the selection -------------------------------------------------------------------

    @property
    def selection(self) -> tuple[Panel, ...]:
        return self.view.selection

    @property
    def selected_graph_id(self) -> str | None:
        """The graph of the one panel selected (None: it shows an image)."""
        chosen = self.selection
        return (chosen[0].graph_id or None) if len(chosen) == 1 else None

    @property
    def selected_image_panel(self) -> Panel | None:
        """The one panel selected, if it shows an image."""
        chosen = self.selection
        return chosen[0] if len(chosen) == 1 and chosen[0].image_id else None

    @property
    def panels_for_letters(self) -> tuple[Panel, ...]:
        """The panels that actions on letters are for: those selected, or the one whose letter
        is selected."""
        letter = self.view.letter_panel
        return self.selection or ((letter,) if letter is not None else ())

    @property
    def movable_letter(self) -> str:
        """The one panel selected, if it has a letter to move, or ""."""
        layout, chosen = self.layout_spec, self.panels_for_letters
        if layout is None or layout.letter_style is LetterStyle.NONE or len(chosen) != 1:
            return ""
        return chosen[0].id if chosen[0].lettered else ""

    def _on_selection(self) -> None:
        chosen = self.selection
        name = ""
        if len(chosen) == 1:
            try:
                name = panel_name(self.document, chosen[0])
            except KeyError:
                return  # it is being removed
        image = self.find_image(chosen[0].image_id) if len(chosen) == 1 else None
        self.panel.show_selection(chosen, name, image)
        annotations = self.annotations.selection if self.annotations is not None else ()
        if annotations:  # its editor says what is selected
            self.panel.show_annotations([annotation_label(a) for a in annotations])
            self.state_changed.emit()
            return
        lettered = self.view.letter_panel
        if lettered is not None:
            try:
                name = panel_name(self.document, lettered)
            except KeyError:
                return
            self.panel.show_letter(name, lettered.letter_moved)
            self.view.setAccessibleDescription(f"Letter of {name}")
            self.state_changed.emit()
            return
        text = name or (f"{len(chosen)} panels selected" if chosen else "")
        self.view.setAccessibleDescription(text)
        self.state_changed.emit()

    # --- commands ------------------------------------------------------------------------

    def _run(self, make: Callable[[str], Command]) -> bool:
        """Run the command ``make`` gives for the layout shown. A refused one says why, and
        the page shows the layout as it still is."""
        if self._layout_id is None:
            return False
        try:
            command = make(self._layout_id)
        except CommandError as exc:
            self.message.emit(str(exc))
            self.refresh()
            return False
        done = self._execute(command)
        if not done:
            self.refresh()
        return done

    def add_graph(self, graph_id: str) -> bool:
        """Put a graph or an image in the first free place of the page."""
        layout, size = self.layout_spec, self._new_size(graph_id)
        if layout is None or size is None:
            return False
        return self.add_graph_at(graph_id, *free_place(layout, *size))

    def add_graph_at(self, graph_id: str, x: float, y: float) -> bool:
        """Put a graph or an image on the page with its corner at ``x``, ``y`` mm, and select
        it."""
        size = self._new_size(graph_id)
        if size is None:
            return False
        if self.find_image(graph_id) is not None:
            panel = Panel("", x, y, *size, image_id=graph_id)
        else:
            panel = Panel(graph_id, x, y, *size)
        done = self._run(lambda layout_id: add_panels(self.document, layout_id, [panel]))
        if done:
            self.view.select([panel.id])
        return done

    def change_panels(self, panels: Sequence[Panel], verb: str) -> bool:
        return self._run(lambda layout_id: set_panels(self.document, layout_id, panels, verb))

    def remove(self, panel_ids: Sequence[str] | None = None) -> bool:
        """Take panels (default: those selected) off the page; their graphs stay."""
        ids = tuple(p.id for p in self.selection) if panel_ids is None else tuple(panel_ids)
        if not ids:
            return False
        return self._run(lambda layout_id: remove_panels(self.document, layout_id, ids))

    def set_lettered(self, panel_ids: Sequence[str], lettered: bool) -> bool:
        """Give panels a letter, or leave them out."""
        return self._run(lambda i: letter_panels(self.document, i, panel_ids, lettered))

    def set_lined_up(self, panel_ids: Sequence[str], on: bool) -> bool:
        """Line up the plots of panels with each other, or leave them out."""
        return self._run(lambda i: line_up_panels(self.document, i, panel_ids, on))

    def move_letter(self) -> bool:
        """Select the letter of the panel selected, to move it with the arrow keys."""
        if not self.view.select_letter(self.movable_letter):
            return False
        self.view.setFocus(Qt.FocusReason.OtherFocusReason)
        return True

    def reset_letters(self) -> bool:
        """Put the letters of the panels selected back in their corners."""
        ids = [p.id for p in self.panels_for_letters]
        return self._run(lambda i: reset_letters(self.document, i, ids))

    def align(self, how: Align) -> bool:
        """Line up the selected panels with each other, or the selected annotations (a single
        one on the page)."""
        if self.annotations is not None and self.annotations.selection:
            self.align_annotations(how)
            return True
        chosen = self.selection
        new = aligned(chosen, how)
        return len(chosen) > 1 and new != chosen and self.change_panels(new, "Align")

    def distribute(self, way: Direction) -> bool:
        """Make the gaps between the selected panels equal."""
        chosen = self.selection
        new = distributed(chosen, way)
        return len(chosen) > 2 and new != chosen and self.change_panels(new, "Distribute")

    # --- annotations ---------------------------------------------------------------------

    @property
    def _host(self) -> LayoutView:
        return self.view

    def value_source(self) -> ValueSource:
        """The calculated values a text can show."""
        engine = self.engine
        analyses = engine.analysis_engine if engine is not None else None
        results = analyses.results if analyses is not None else {}
        display = engine.p_display if engine is not None else DEFAULT_P_DISPLAY
        return ValueSource(self.document, None, results, display, self)

    def start_annotation(self, kind: AnnotationKind) -> bool:
        """Let the user place a new annotation of ``kind`` on the page."""
        if self._layout_id is None or self.annotations is None or kind.across is not None:
            return False
        self.view.select([])
        self.annotations.start(kind)
        self.hint.emit(PLACE_HINTS[kind])
        return True

    def edit_annotation(self, annotation_id: str) -> None:
        """Type the text of a text in place; the others open the dialog."""
        spec = self.view.spec
        annotation = spec.annotation(annotation_id) if spec is not None else None
        if annotation is None:
            return
        if annotation.kind is AnnotationKind.TEXT:
            self._type_text(annotation)
        else:
            self.annotation_format_requested.emit(annotation_id)

    def change_annotations(self, annotations: Sequence[Annotation], verb: str) -> bool:
        return self._run(
            lambda layout_id: set_layout_annotations(self.document, layout_id, annotations, verb)
        )

    def delete_annotations(self, annotation_ids: Sequence[str]) -> bool:
        return self._run(
            lambda layout_id: delete_layout_annotations(self.document, layout_id, annotation_ids)
        )

    def _on_tool_changed(self) -> None:
        if self.annotations is not None and self.annotations.tool is None:
            self.hint.emit("")  # placed or cancelled

    # --- the menu ------------------------------------------------------------------------

    def context_menu(self) -> QMenu:
        """What can be done with the selected panels, or with the page."""
        menu, a = QMenu(self), self._actions
        menu.setToolTipsVisible(True)
        annotation = self.annotations.selected if self.annotations is not None else None
        if annotation is not None:
            self._fill_annotation_menu(menu, annotation)
            menu.addActions([a[i] for i in COPY_IDS if i in a])
            return menu
        if self.view.letter_panel is not None:
            menu.addActions([a[i] for i in ("layout.reset_letter", "layout.letter_panels")])
            menu.addSeparator()
            menu.addAction(a["layout.text"])
            menu.addSeparator()
            menu.addActions([a[i] for i in COPY_IDS if i in a])
            return menu
        chosen = self.selection
        if self.selected_image_panel is not None:
            menu.addAction(a["layout.crop_image"])
        elif len(chosen) == 1:
            menu.addActions([a["graph.format"], a["layout.go_to_graph"]])
        elif chosen:
            align = menu.addMenu("&Align")
            align.addActions([a[i] for i in ALIGN_IDS])
            align.addSeparator()
            align.addAction(a["layout.line_up"])
            distribute = menu.addMenu("&Distribute")
            distribute.addActions([a[i] for i in DISTRIBUTE_IDS])
        else:
            menu.addAction(a["layout.page_setup"])
            menu.addAction(a["layout.text"])
            menu.addAction(a["layout.add_from_project"])
            menu.addAction(a["layout.import_image"])
        if self.selected_image_panel is None:
            menu.addAction(a["graph.match_style"])
        if chosen:
            menu.addAction(a["layout.letter_panels"])
            if len(chosen) == 1:
                menu.addAction(a["layout.move_letter"])
            if any(p.letter_moved for p in chosen):
                menu.addAction(a["layout.reset_letter"])
            menu.addSeparator()
            menu.addAction(a["layout.remove_panels"])
        menu.addSeparator()
        menu.addActions([a[i] for i in COPY_IDS if i in a])
        return menu

    def _show_menu(self, at: QPoint) -> None:
        if self._actions:
            self._exec_menu(self.context_menu(), at)

    def _exec_menu(self, menu: QMenu, at: QPoint) -> None:
        """Show ``menu`` (tests replace this)."""
        menu.exec(at)
