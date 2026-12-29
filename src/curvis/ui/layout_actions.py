"""What the document tab does with layouts: showing, making, renaming and deleting them, and
the actions on the panels selected (SPEC.md, Layouts)."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from curvis.charts.annotations import Align
from curvis.charts.arrange import Direction, free_place
from curvis.charts.images import ProjectImage
from curvis.charts.layout import LayoutSpec, LetterStyle, PageSize, Panel
from curvis.charts.spec import AnnotationKind
from curvis.core import (
    Command,
    CommandError,
    Document,
    SetLayout,
    UndoEvent,
    add_layout,
    change_layout,
    import_images,
    line_up_plots,
    new_layout_name,
    remove_image,
    remove_layout,
    rename_layout,
)
from curvis.core.commands import CommandGroup
from curvis.data import new_id

if TYPE_CHECKING:
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QDialog, QVBoxLayout

    from curvis.charts.parts import ChartPart
    from curvis.compute.scheduler import Scheduler
    from curvis.ui.graph_panel import GraphPanel
    from curvis.ui.layout_page import LayoutPage
    from curvis.ui.table_tabs import TableTabs


IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.tif *.tiff *.svg);;All files (*)"


def on_layouts(document: Document, graph_ids: Collection[str]) -> list[str]:
    """The line of a warning that names the layouts that show any of ``graph_ids``, if any
    does."""
    names = [f"“{x.name}”" for x in document.layouts_with(graph_ids)]
    if not names:
        return []
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    what = "its panels" if len(graph_ids) == 1 else "their panels"
    return [f"{what.capitalize()} on the layout{'s' if len(names) > 1 else ''} {listed}"]


class LayoutActions:
    """The document tab's layouts (a mixin: it reads the tab's document and widgets)."""

    document: Document
    layout_page: LayoutPage | None
    _layout_id: str | None
    _layout_buttons: Mapping[str, QAction]
    _image_folder: Path | None
    _pending_images: dict[str, tuple[str, tuple[float, float] | None]]
    """The layout, and the place on it, that images being read are for."""

    # provided by DocumentTab
    if TYPE_CHECKING:
        message: Any
        state_changed: Any
        graph_engine: Any
        scheduler: Scheduler | None
        graph_panel: GraphPanel
        table_tabs: TableTabs
        _layout: QVBoxLayout

        def _execute(self, command: Command) -> bool: ...
        def _exec_dialog(self, dialog: QDialog) -> int: ...
        def _confirm(self, dialog: QDialog) -> bool: ...
        def _sync_tabs(self) -> None: ...
        def _show_panes(self) -> None: ...
        def select_table(self, table_id: str) -> None: ...
        def show_graph(self) -> None: ...
        def check_linked(self) -> None: ...
        def delete_copied_graph(self, graph_id: str) -> bool: ...
        def pick_original(self, graph_id: str) -> bool: ...
        def format_graph(
            self,
            graph_id: str | None = None,
            annotation: str = "",
            part: ChartPart | None = None,
            series: tuple[str, ...] = (),
        ) -> bool: ...

    # --- the layout shown ----------------------------------------------------------------

    @property
    def current_layout_id(self) -> str | None:
        """The layout shown, or None while a table is shown."""
        return self._layout_id

    @property
    def current_layout(self) -> LayoutSpec | None:
        return next((x for x in self.document.layouts if x.id == self._layout_id), None)

    def select_layout(self, layout_id: str) -> None:
        """Show the layout ``layout_id`` in place of the table."""
        if layout_id == self._layout_id:
            return
        self._layout_id = layout_id
        page = self._ensure_layout_page()
        self._show_panes()
        page.show_layout(layout_id)
        self._sync_tabs()
        self.state_changed.emit()

    def leave_layout(self) -> None:
        """Show the table again that was selected before."""
        if self._layout_id is None:
            return
        self._layout_id = None
        if self.layout_page is not None:
            self.layout_page.show_layout(None)
        self._show_panes()
        self._sync_tabs()
        self.state_changed.emit()

    def set_layout_actions(self, actions: Mapping[str, QAction]) -> None:
        """The registered actions the side panel of a layout shows as buttons."""
        self._layout_buttons = actions
        if self.layout_page is not None:
            self.layout_page.set_actions(actions)

    def _ensure_layout_page(self) -> LayoutPage:
        if self.layout_page is None:
            from PySide6.QtWidgets import QWidget

            from curvis.ui.layout_page import LayoutPage

            assert isinstance(self, QWidget)
            page = LayoutPage(self.document, self.graph_engine, self._execute, self, self.scheduler)
            page.message.connect(self.message)
            page.hint.connect(self.message)
            page.state_changed.connect(self.state_changed)
            page.annotation_format_requested.connect(self.format_layout_text)
            page.letter_format_requested.connect(lambda: self.format_layout_text())
            page.crop_requested.connect(lambda _panel_id: self.crop_image())
            page.delete_image_requested.connect(self.delete_image)
            page.delete_copy_requested.connect(self.delete_copied_graph)
            page.pick_original_requested.connect(self.pick_original)
            page.shown.connect(self.check_linked)
            page.files_dropped.connect(
                lambda paths, x, y: self.import_images([Path(p) for p in paths], (x, y))
            )
            page.format_requested.connect(
                lambda graph_id, part, series: self.format_graph(graph_id, part=part, series=series)
            )
            if self._layout_buttons:
                page.set_actions(self._layout_buttons)
            self._layout.insertWidget(0, page, 1)
            self.layout_page = page
        return self.layout_page

    def _follow_layouts(self, event: UndoEvent) -> None:
        """After a command: show a layout that was added or brought back, leave one that is
        gone, and show the changes of the one shown."""
        wanted = _layout_to_show(event)
        ids = {x.id for x in self.document.layouts}
        if wanted is not None and wanted in ids and wanted != self._layout_id:
            self.select_layout(wanted)
        elif self._layout_id is not None and self._layout_id not in ids:
            self.leave_layout()
        elif self._layout_id is not None and self.layout_page is not None:
            self.layout_page.refresh()

    # --- making and changing layouts -----------------------------------------------------

    def new_layout(self) -> bool:
        """Add an empty layout and show it (one undo step)."""
        return self._execute(add_layout(self.document, LayoutSpec(new_layout_name(self.document))))

    def rename_layout(self, layout_id: str | None = None) -> bool:
        """Edit the name of a layout (default: the one shown) in its tab."""
        layout_id = layout_id or self._layout_id
        if layout_id is None:
            return False

        def commit(text: str) -> bool:
            if " ".join(text.split()) == self.document.layout(layout_id).name:
                return True
            try:
                command = rename_layout(self.document, layout_id, text)
            except CommandError as exc:
                self.message.emit(f"{exc} The old name was kept.")
                return True
            self._execute(command)
            return True

        page = self.layout_page
        editor = self.table_tabs.edit_name(
            layout_id, commit, page.view if page is not None else None
        )
        return editor is not None

    def delete_layout(self, layout_id: str | None = None) -> bool:
        """Delete a layout (default: the one shown) after a warning; an empty one goes
        without asking. Its graphs stay."""
        from curvis.ui.close_table_dialog import DeleteDialog

        layout_id = layout_id or self._layout_id
        if layout_id is None:
            return False
        layout = self.document.layout(layout_id)
        if layout.panels or layout.annotations:
            dialog = DeleteDialog(
                "Delete layout",
                f"Deleting “{layout.name}” removes the page from the project. "
                "The graphs on it are kept.",
                "Delete layout",
                parent=self,  # type: ignore[arg-type]
            )
            if not self._confirm(dialog):
                return False
        return self._execute(remove_layout(self.document, layout_id))

    def set_page_size(self, size: PageSize) -> bool:
        """Give the layout shown one of the page sizes offered."""
        from curvis.ui.page_setup_dialog import page_for

        layout = self.current_layout
        return layout is not None and self._set_page(layout, page_for(layout, size))

    def page_setup(self) -> bool:
        """Ask for the size of the page of the layout shown."""
        from curvis.ui.page_setup_dialog import PageSetupDialog

        layout = self.current_layout
        if layout is None:
            return False
        dialog = PageSetupDialog(layout, self)  # type: ignore[arg-type]
        try:
            return bool(self._exec_dialog(dialog)) and self._set_page(layout, dialog.page)
        finally:
            dialog.deleteLater()

    def _set_page(self, layout: LayoutSpec, page: tuple[float, float]) -> bool:
        from curvis.ui.layout_page import off_page_note

        if page == (layout.width, layout.height):
            return False
        new = layout.with_page(*page)
        summary = f"Change the page size of '{layout.name}'"
        if not self._execute(change_layout(self.document, new, summary)):
            return False
        if note := off_page_note(new):
            self.message.emit(note)
        return True

    # --- letters and annotations ---------------------------------------------------------

    def set_letter_style(self, style: LetterStyle) -> bool:
        """Letter the panels of the layout shown another way."""
        layout = self.current_layout
        if layout is None or layout.letter_style is style:
            return False
        new = replace(layout, letter_style=style)
        summary = f"Change the letters of '{layout.name}'"
        return self._execute(change_layout(self.document, new, summary))

    # --- lining up the plots -------------------------------------------------------------

    def toggle_line_up(self) -> bool:
        """Line up the plots of the layout shown, or stop that."""
        layout = self.current_layout
        if layout is None:
            return False
        return self._execute(line_up_plots(self.document, layout.id, not layout.line_up))

    @property
    def _panels_to_line_up(self) -> tuple[Panel, ...]:
        """The panels selected that show a graph."""
        page = self.layout_page if self._layout_id is not None else None
        return tuple(p for p in page.selection if p.graph_id) if page is not None else ()

    @property
    def line_up_states(self) -> tuple[int, bool]:
        """How many graphs are selected, and whether all of them line up with others."""
        chosen = self._panels_to_line_up
        return len(chosen), bool(chosen) and all(p.line_up for p in chosen)

    def toggle_panels_line_up(self) -> bool:
        """Let the graphs selected line up with others, or leave them out if they all do."""
        page, chosen = self.layout_page, self._panels_to_line_up
        if page is None or not chosen:
            return False
        return page.set_lined_up([p.id for p in chosen], not self.line_up_states[1])

    # --- the letters of the panels -------------------------------------------------------

    @property
    def panels_lettered(self) -> bool:
        """Whether all the panels selected have a letter."""
        page = self.layout_page if self._layout_id is not None else None
        chosen = page.panels_for_letters if page is not None else ()
        return bool(chosen) and all(p.lettered for p in chosen)

    def toggle_letters(self) -> bool:
        """Give the panels selected a letter, or leave them out if they all have one."""
        page = self.layout_page
        if self._layout_id is None or page is None or not page.panels_for_letters:
            return False
        return page.set_lettered([p.id for p in page.panels_for_letters], not self.panels_lettered)

    @property
    def letter_states(self) -> tuple[int, bool, bool]:
        """How many panels the actions on letters are for, whether there is one letter to
        move, and whether any was moved."""
        page = self.layout_page if self._layout_id is not None else None
        if page is None:
            return 0, False, False
        chosen = page.panels_for_letters
        return len(chosen), bool(page.movable_letter), any(p.letter_moved for p in chosen)

    def move_letter(self) -> bool:
        """Select the letter of the panel selected, to move it with the arrow keys."""
        return self.layout_page is not None and self.layout_page.move_letter()

    def reset_letters(self) -> bool:
        """Put the letters of the panels selected back in their corners."""
        return self.layout_page is not None and self.layout_page.reset_letters()

    @property
    def selected_layout_annotations(self) -> int:
        """How many annotations are selected on the layout shown."""
        page = self.layout_page if self._layout_id is not None else None
        editor = page.annotations if page is not None else None
        return len(editor.selection) if editor is not None else 0

    def annotate_layout(self, kind: AnnotationKind) -> bool:
        """Let the user place a new annotation of ``kind`` on the layout shown."""
        if self._layout_id is None or self.layout_page is None:
            return False
        return self.layout_page.start_annotation(kind)

    def format_layout_text(self, annotation_id: str = "") -> bool:
        """Open the *Letters and annotations* dialog, on an annotation if one is given."""
        from curvis.ui.layout_text_dialog import LayoutTextDialog

        layout, page = self.current_layout, self.layout_page
        if layout is None or page is None:
            return False
        dialog = LayoutTextDialog(
            layout, page.source, page.value_source(), page, page.image_pictures()
        )
        if annotation_id:
            dialog.show_annotation(annotation_id)
        try:
            if not self._exec_dialog(dialog) or not dialog.changed:
                return False
            summary = f"Format the letters and annotations of '{layout.name}'"
            return self._execute(change_layout(self.document, dialog.layout_spec, summary))
        finally:
            dialog.deleteLater()

    # --- images --------------------------------------------------------------------------

    def _ask_image_files(self) -> list[Path]:
        """Ask for the files to import (tests replace this)."""
        from PySide6.QtWidgets import QFileDialog

        names, _ = QFileDialog.getOpenFileNames(
            self,  # type: ignore[arg-type]
            "Import image",
            str(self._image_folder or ""),
            IMAGE_FILTER,
        )
        return [Path(n) for n in names]

    def import_images(
        self, paths: Sequence[Path] | None = None, at: tuple[float, float] | None = None
    ) -> bool:
        """Read image files (default: ask for them) and put them on the layout shown, the
        first with its middle at ``at`` (mm) if that is given. They are read by the
        scheduler."""
        from curvis.compute import Job
        from curvis.io.images import IMPORTS

        if self._layout_id is None:
            return False
        paths = self._ask_image_files() if paths is None else list(paths)
        if not paths:
            return False
        self._image_folder = paths[0].parent
        job = Job(read_images, (tuple(paths),), imports=IMPORTS)
        if self.scheduler is None:
            self._add_images(job(), self._layout_id, at)
            return True
        node = f"import-image:{self.document.id}:{new_id()}"
        self._pending_images[node] = (self._layout_id, at)
        self.message.emit("Importing image…" if len(paths) == 1 else "Importing images…")
        self.scheduler.submit(node, job, delay_ms=0)
        return True

    def _add_images(self, read: ReadImages, layout_id: str, at: tuple[float, float] | None) -> None:
        """Put the images that were read in the project and on the layout they are for (only
        in the project if that was deleted in the meantime)."""
        from curvis.ui.layout_page import new_image_size

        layout = next((x for x in self.document.layouts if x.id == layout_id), None)
        panels: list[Panel] = []
        for image in read.images if layout is not None else ():
            assert layout is not None
            width, height = new_image_size(layout, image)
            if at is not None and not panels:
                x, y = at[0] - width / 2, at[1] - height / 2
            else:
                x, y = free_place(layout, width, height)
            panels.append(Panel("", x, y, width, height, image_id=image.id))
            layout = layout.with_panels(panels[-1:])
        done = False
        if read.images:
            command = import_images(self.document, read.images, layout_id, panels)
            done = self._execute(command)
        if done and panels and layout_id == self._layout_id and self.layout_page is not None:
            self.layout_page.view.select([p.id for p in panels])
        count = len(read.images)
        said = f"Imported {count} {'image' if count == 1 else 'images'}." if done else ""
        self.message.emit(" ".join(t for t in (said, *read.notes) if t))

    def _on_images_read(self, node: str, read: object) -> bool:
        """Whether ``node`` was a job of :meth:`import_images`."""
        found = self._pending_images.pop(node, None)
        if found is not None:
            self._add_images(cast("ReadImages", read), *found)
        return found is not None

    def crop_image(self) -> bool:
        """Ask which part of the image of the panel selected to show."""
        from curvis.ui.crop_dialog import CropDialog

        page = self.layout_page if self._layout_id is not None else None
        panel = page.selected_image_panel if page is not None else None
        if page is None or panel is None:
            return False
        dialog = CropDialog(panel, self.document.image(panel.image_id), self.scheduler, page)
        try:
            return (
                bool(self._exec_dialog(dialog))
                and dialog.changed
                and page.change_panels([dialog.panel], "Crop")
            )
        finally:
            dialog.deleteLater()

    @property
    def image_selected(self) -> bool:
        """Whether one panel with an image is selected on the layout shown."""
        page = self.layout_page if self._layout_id is not None else None
        return page is not None and page.selected_image_panel is not None

    def delete_image(self, image_id: str) -> bool:
        """Delete an image from the project, after a warning if layouts show it."""
        from curvis.ui.close_table_dialog import DeleteDialog

        image = self.document.image(image_id)
        names = [f"“{x.name}”" for x in self.document.layouts if image_id in x.image_ids]
        if names:
            what = "the layout" if len(names) == 1 else "the layouts"
            dialog = DeleteDialog(
                "Delete image",
                f"Deleting “{image.name}” removes the image from the project.",
                "Delete image",
                [f"Its panels on {what} {', '.join(names)}"],
                self,  # type: ignore[arg-type]
            )
            if not self._confirm(dialog):
                return False
        return self._execute(remove_image(self.document, image_id))

    # --- the panels selected -------------------------------------------------------------

    @property
    def layout_graph_id(self) -> str | None:
        """The graph of the one panel selected on the layout shown."""
        if self._layout_id is None or self.layout_page is None:
            return None
        return self.layout_page.selected_graph_id

    @property
    def copy_selected(self) -> bool:
        """Whether the graph of the one panel selected is from another project."""
        graph = next((g for g in self.document.graphs if g.id == self.layout_graph_id), None)
        return graph is not None and self.document.linked_of(graph.table_id) is not None

    @property
    def selected_panel_count(self) -> int:
        if self._layout_id is None or self.layout_page is None:
            return 0
        return len(self.layout_page.selection)

    def align_panels(self, how: Align) -> None:
        if self.layout_page is not None:
            self.layout_page.align(how)

    def distribute_panels(self, way: Direction) -> None:
        if self._layout_id is not None and self.layout_page is not None:
            self.layout_page.distribute(way)

    def remove_selected_panels(self) -> None:
        if self._layout_id is not None and self.layout_page is not None:
            self.layout_page.remove()

    def go_to_graph(self) -> bool:
        """Show the graph of the panel selected beside its table."""
        graph_id = self.layout_graph_id
        if graph_id is None or self.copy_selected:
            return False
        self.select_table(self.document.graph(graph_id).table_id)
        self.show_graph()
        self.graph_panel.set_current(graph_id)
        return True


@dataclass(frozen=True)
class ReadImages:
    """What came of reading image files: the images, and what to tell about the files."""

    images: tuple[ProjectImage, ...]
    notes: tuple[str, ...]


def read_images(paths: Sequence[Path]) -> ReadImages:
    """Read the files; one that cannot be used does not stop the others."""
    from curvis.io.images import ImageError, read_image

    images, notes = [], []
    for path in paths:
        try:
            image, note = read_image(path)
        except ImageError as e:
            notes.append(str(e))
        except OSError as e:
            notes.append(f"'{path.name}' cannot be read: {e.strerror or e}.")
        else:
            images.append(image)
            if note:
                notes.append(note if len(paths) == 1 else f"{image.name}: {note}")
    return ReadImages(tuple(images), tuple(notes))


def _layout_to_show(event: UndoEvent) -> str | None:
    """The layout a command adds, or that undo brings back."""
    command = event.command
    if command is None:
        return None
    commands = command.commands if isinstance(command, CommandGroup) else [command]
    for c in commands:
        if isinstance(c, SetLayout) and event.kind in (
            ("undo",) if c.remove else ("do", "redo") if c.adds else ()
        ):
            return c.layout.id
    return None
