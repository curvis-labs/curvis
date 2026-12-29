"""What the Graph panel and a layout have in common for the annotations they show: their
menu, typing a text in place, and lining up (SPEC.md, Graphs: annotations; Layouts).

A mixin for a widget with an :class:`~curvis.charts.render_qt.annotation_editor.
AnnotationEditor`. It changes nothing in the document: it says what the user did with the
signals of the widget.
"""

from __future__ import annotations

import functools
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import QRect, QRectF
from PySide6.QtWidgets import QMenu, QWidget

from curvis.charts.annotations import Align, anchored, with_text_align
from curvis.charts.richtext import TextSpan
from curvis.charts.spec import Anchor, Annotation, AnnotationKind, TextAlign
from curvis.ui.title_field import InlineTitleEditor

if TYPE_CHECKING:
    from curvis.charts.render_qt.annotation_editor import AnnotationEditor, AnnotationHost
    from curvis.ui.value_picker import ValueSource

PLACE_HINTS = {
    AnnotationKind.TEXT: "Click where the text goes. Esc cancels.",
    AnnotationKind.ARROW: "Drag from the start of the arrow to its tip. Esc cancels.",
    AnnotationKind.LINE: "Drag from one end of the line to the other. Esc cancels.",
    AnnotationKind.RECTANGLE: "Drag from one corner of the rectangle to the other. Esc cancels.",
}
"""What the status bar says while a new annotation waits for its place."""

ALIGN_LABELS = {
    Align.LEFT: "&Left",
    Align.CENTER: "&Center",
    Align.RIGHT: "&Right",
    Align.TOP: "&Top",
    Align.MIDDLE: "&Middle",
    Align.BOTTOM: "&Bottom",
}

TEXT_HINT = "Enter keeps the text. Shift+Enter starts a new line. Esc cancels."
"""What the status bar says while a text annotation is typed."""


class AnnotationTools:
    """The annotations of ``self.annotations``, shown by ``self._host``."""

    annotations: AnnotationEditor | None
    text_editor: InlineTitleEditor | None
    _typed: Annotation
    """The text being typed in :attr:`text_editor`."""

    # provided by the widget
    if TYPE_CHECKING:
        annotation_changed: Any
        annotation_deleted: Any
        annotation_format_requested: Any
        hint: Any

        @property
        def _host(self) -> AnnotationHost | None: ...
        def edit_annotation(self, annotation_id: str) -> None: ...
        def value_source(self) -> ValueSource | None: ...
        def _reveal_field(self, field: QWidget) -> None: ...

    # --- the menu ------------------------------------------------------------------------

    def _fill_annotation_menu(self, menu: QMenu, annotation: Annotation) -> None:
        assert self.annotations is not None
        selection = self.annotations.selection
        if len(selection) > 1:
            self._add_align_menu(menu, "&Align with each other")
            menu.addSeparator()
            ids = tuple(a.id for a in selection)
            menu.addAction(
                f"De&lete {len(ids)} annotations", lambda: self.annotation_deleted.emit(ids)
            )
            menu.addSeparator()
            return
        if annotation.kind is AnnotationKind.TEXT:
            menu.addAction("&Edit text", lambda: self.edit_annotation(annotation.id))
        elif annotation.kind.across is not None:
            what = "&Edit values" if annotation.kind.is_band else "&Edit value"
            menu.addAction(what, lambda: self.edit_annotation(annotation.id))
        menu.addAction(
            "&Format annotation…", lambda: self.annotation_format_requested.emit(annotation.id)
        )
        menu.addSeparator()
        if annotation.kind.across is None:
            self._add_place_menu(menu, annotation)
        menu.addAction(
            f"De&lete {annotation.kind.noun}",
            lambda: self.annotation_deleted.emit((annotation.id,)),
        )
        menu.addSeparator()

    def _add_place_menu(self, menu: QMenu, annotation: Annotation) -> None:
        """What an annotation is anchored to and lined up with (a line or band across the
        plot has no choice)."""
        frame = self._host.page_frame() if self._host is not None else None
        choices = (
            ()
            if frame is None or frame.blank
            else (
                (Anchor.DATA, "Anchor to the &data"),
                (Anchor.PAGE, "Anchor to the &page"),
            )
        )
        for anchor, text in choices:
            item = menu.addAction(
                text, functools.partial(self.anchor_annotation, annotation.id, anchor)
            )
            item.setCheckable(True)
            item.setChecked(annotation.anchor is anchor)
        menu.addSeparator()
        if annotation.kind is AnnotationKind.TEXT:
            lines = menu.addMenu("Align &text")
            for side in TextAlign:
                item = lines.addAction(
                    f"&{side.label}", functools.partial(self.align_text, annotation.id, side)
                )
                item.setCheckable(True)
                item.setChecked(annotation.align is side)
        on_page = annotation.anchor is Anchor.PAGE
        self._add_align_menu(menu, f"Align &in the {'page' if on_page else 'plot'}")
        menu.addSeparator()

    def _add_align_menu(self, menu: QMenu, title: str) -> None:
        align = menu.addMenu(title)
        for how, text in ALIGN_LABELS.items():
            if how is Align.TOP:
                align.addSeparator()
            align.addAction(text, functools.partial(self.align_annotations, how))

    def align_annotations(self, how: Align) -> None:
        """Line up the selected annotations with each other, or a single one in the plot or
        the page (what it is anchored to)."""
        if self.annotations is not None:
            self.annotations.align(how)

    def align_text(self, annotation_id: str, align: TextAlign) -> None:
        """Align the lines of a text annotation to another side, where it is now."""
        spec = self._host.spec if self._host is not None else None
        frame = self._host.page_frame() if self._host is not None else None
        annotation = spec.annotation(annotation_id) if spec is not None else None
        if self._host is None or annotation is None or frame is None or annotation.align is align:
            return
        width = self._host.annotation_width(annotation)
        changed = with_text_align(annotation, frame, align, width)
        self.annotation_changed.emit((changed,), "Align")

    def anchor_annotation(self, annotation_id: str, anchor: Anchor) -> None:
        """Anchor an annotation to the data or the page, where it is now."""
        spec = self._host.spec if self._host is not None else None
        frame = self._host.page_frame() if self._host is not None else None
        annotation = spec.annotation(annotation_id) if spec is not None else None
        if annotation is None or frame is None or annotation.anchor is anchor:
            return
        self.annotation_changed.emit((anchored(annotation, frame, anchor),), "Change")

    def _text_place(self, annotation: Annotation) -> QRect:
        """Where a text is, in the widget that shows it."""
        assert self._host is not None and self.annotations is not None
        box = self.annotations.text_box(annotation)
        return QRectF(
            self._host.from_page((box.left, box.top)), self._host.from_page((box.right, box.bottom))
        ).toRect()

    def _follow_text(self) -> None:
        """Keep the field of the text being typed over its place."""
        field, editor = self.text_editor, self.annotations
        if field is None or field.is_closed or editor is None or editor.frame is None:
            return
        at = self._text_place(self._typed)
        if at != field.at:
            field.place(at)

    def _type_text(self, annotation: Annotation) -> None:
        """Type the text of ``annotation`` where it is. Left blank, a new one is not added,
        and one that was there is deleted."""
        host, editor = self._host, self.annotations
        if host is None or editor is None or editor.frame is None:
            return
        old = (annotation.text, annotation.spans)

        def commit(text: str, spans: tuple[TextSpan, ...], _step: int) -> None:
            values = field.edit.values()
            if (text, spans, values) == (*old, annotation.inserted):
                return
            if text.strip():
                changed = replace(annotation, text=text, spans=spans, inserted=values)
                self.annotation_changed.emit((changed,), "Edit")
                editor.select(annotation.id)
            elif old[0]:
                self.annotation_deleted.emit((annotation.id,))

        at = self._text_place(annotation)
        field = InlineTitleEditor(
            cast(QWidget, host),
            at,
            "Annotation text",
            commit,
            restore_focus=host.annotation_canvas,
            multiline=True,
            values=self.value_source(),
        )
        self.text_editor = field
        self._typed = annotation
        field.closed.connect(lambda: self.hint.emit(""))
        field.open(*old, "Type a text", annotation.inserted)
        self._reveal_field(field)
        self.hint.emit(TEXT_HINT)
