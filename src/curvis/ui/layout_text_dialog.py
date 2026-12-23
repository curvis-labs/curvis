"""The *Letters and annotations* dialog of a layout: how its panels are lettered, the font of
what is written on the page, and its annotations (SPEC.md, Layouts; docs/DESIGN.md, section
14).

A workbench dialog. The page at the right shows every change; OK gives the whole layout
back (:attr:`LayoutTextDialog.layout_spec`), which the caller stores as one undo step.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.fonts import FONTS
from curvis.charts.layout import LayoutSpec, LetterStyle
from curvis.charts.page import page_spec, with_page_spec
from curvis.charts.render_qt.image_pictures import ImagePictures
from curvis.charts.render_qt.layout_view import LayoutView, Source
from curvis.charts.spec import MAX_TEXT_SIZE, MIN_TEXT_SIZE, ChartSpec
from curvis.ui.annotations_page import AnnotationsPage
from curvis.ui.dialogs import (
    FIELD_WIDTH,
    DialogSkeleton,
    buddy_label,
    choice_tabs,
    columns,
    form_layout,
    secondary_label,
    size_workbench,
)

if TYPE_CHECKING:
    from curvis.ui.value_picker import ValueSource

FONT_NOTE = "The graphs keep their own fonts and text sizes. Match style makes them the same."


class LayoutTextDialog(QDialog):
    """Changes the letters and the annotations of ``layout``. ``source`` gives what its
    panels draw and ``values`` the calculated values a text can show;
    ``pictures`` draws the images."""

    def __init__(
        self,
        layout: LayoutSpec,
        source: Callable[[str], Source | None],
        values: ValueSource,
        parent: QWidget | None = None,
        pictures: ImagePictures | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Letters and annotations")
        self.layout_spec = layout
        self._old = layout
        self._values = values
        values.parent = self
        self.skeleton = DialogSkeleton(self, "Apply")
        self.tabs = choice_tabs(self, "Section")
        self.tabs.addTab("Letters")
        self.tabs.addTab("Annotations")
        self.skeleton.body.addWidget(self.tabs)
        left, right = columns(self.skeleton.body)
        box = QGroupBox("Preview")
        inside = QVBoxLayout(box)
        self.preview = LayoutView(source, lambda _id: None, box, pictures=pictures, preview=True)
        inside.addWidget(self.preview)
        self._show()
        self.stack = QStackedWidget(self)
        self.stack.addWidget(self._build_letters())
        self.annotations_page = AnnotationsPage(
            self._spec,
            self._apply_spec,
            self.preview.page_frame,
            self._ask_color,
            self.preview.annotation_width,
            values,
            on_page=True,
        )
        self.annotations_page.on_rendered()
        self.stack.addWidget(self.annotations_page)
        left.addWidget(self.stack, 1)
        right.addWidget(box, 1)
        marker = self.preview.marker
        assert marker is not None
        self.marker = marker
        marker.picked.connect(self.annotations_page.load)
        self.annotations_page.selection_changed.connect(lambda _id: self._mark())
        self.annotations_page.problem_changed.connect(self._on_problem)
        self.tabs.currentChanged.connect(self._on_section)
        size_workbench(self)

    def _build_letters(self) -> QWidget:
        page = QWidget(self)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        letters = QGroupBox("Letters of the panels")
        form = form_layout()
        QVBoxLayout(letters).addLayout(form)
        self.style_box = QComboBox()
        for style in LetterStyle:
            self.style_box.addItem(style.label, style)
        self.style_box.setMaximumWidth(FIELD_WIDTH)
        form.addRow(buddy_label("&Letters", self.style_box), self.style_box)
        self.letter_size = self._size_field()
        form.addRow(buddy_label("&Size", self.letter_size), self.letter_size)
        look = QHBoxLayout()
        self.bold = QCheckBox("&Bold")
        self.italic = QCheckBox("&Italic")
        look.addWidget(self.bold)
        look.addWidget(self.italic)
        look.addStretch(1)
        form.addRow("", look)
        outer.addWidget(letters)
        text = QGroupBox("Text on the page")
        text_form = form_layout()
        self.font_box = QComboBox()
        for font in FONTS.values():
            name = f"{font.family} ({font.note})" if font.note else font.family
            self.font_box.addItem(name, font.id)
        self.font_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.font_box.setMinimumContentsLength(18)
        text_form.addRow(buddy_label("&Font", self.font_box), self.font_box)
        self.text_size = self._size_field()
        self.text_size.setToolTip("Of a text annotation without a size of its own")
        text_form.addRow(buddy_label("&Text size", self.text_size), self.text_size)
        inside = QVBoxLayout(text)
        inside.addLayout(text_form)
        inside.addWidget(secondary_label(FONT_NOTE))
        outer.addWidget(text)
        outer.addStretch(1)
        layout = self.layout_spec
        self.style_box.setCurrentIndex(list(LetterStyle).index(layout.letter_style))
        self.letter_size.setValue(layout.letter_text.size or MIN_TEXT_SIZE)
        self.bold.setChecked(layout.letter_text.bold)
        self.italic.setChecked(layout.letter_text.italic)
        self.font_box.setCurrentIndex(self.font_box.findData(layout.font))
        self.text_size.setValue(layout.text_size)
        self.style_box.currentIndexChanged.connect(lambda _i: self._on_letters())
        self.font_box.currentIndexChanged.connect(lambda _i: self._on_letters())
        for field in (self.letter_size, self.text_size):
            field.valueChanged.connect(lambda _v: self._on_letters())
        for check in (self.bold, self.italic):
            check.toggled.connect(lambda _on: self._on_letters())
        self._enable_letters()
        return page

    @staticmethod
    def _size_field() -> QDoubleSpinBox:
        field = QDoubleSpinBox()
        field.setRange(MIN_TEXT_SIZE, MAX_TEXT_SIZE)
        field.setDecimals(1)
        field.setSingleStep(0.5)
        field.setSuffix(" pt")
        field.setMaximumWidth(FIELD_WIDTH)
        return field

    # --- the layout ----------------------------------------------------------------------

    @property
    def changed(self) -> bool:
        return self.layout_spec != self._old

    def show_annotation(self, annotation_id: str) -> None:
        """Start on the annotation with this id ("": the first)."""
        self.tabs.setCurrentIndex(1)
        self.annotations_page.load(annotation_id)
        self.annotations_page.list.setFocus()

    def _spec(self) -> ChartSpec:
        spec = page_spec(self.layout_spec)
        refs = spec.value_refs
        return spec.looked_up(self._values.look_up(*refs)) if refs else spec

    def _apply_spec(self, spec: ChartSpec) -> None:
        self.layout_spec = with_page_spec(self.layout_spec, spec)
        self._show()
        self._mark()

    def _show(self) -> None:
        self.preview.show_layout(self.layout_spec)
        refs = self.layout_spec.value_refs
        self.preview.show_values(self._values.look_up(*refs) if refs else None)

    def _on_letters(self) -> None:
        look = replace(
            self.layout_spec.letter_text,
            size=self.letter_size.value(),
            bold=self.bold.isChecked(),
            italic=self.italic.isChecked(),
        )
        self.layout_spec = replace(
            self.layout_spec,
            letter_style=LetterStyle(self.style_box.currentData()),
            letter_text=look,
            font=str(self.font_box.currentData()),
            text_size=self.text_size.value(),
        )
        self._enable_letters()
        self._show()

    def _enable_letters(self) -> None:
        on = self.layout_spec.letter_style is not LetterStyle.NONE
        for widget in (self.letter_size, self.bold, self.italic):
            widget.setEnabled(on)

    # --- the annotations -----------------------------------------------------------------

    def _on_section(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if index == 1:
            with QSignalBlocker(self.annotations_page):
                self.annotations_page.load()
        self._mark()

    def _mark(self) -> None:
        """Mark the annotation selected in the list on the page."""
        self.marker.active = self.tabs.currentIndex() == 1
        found = self.annotations_page.selected if self.marker.active else None
        self.marker.select(found.id if found is not None else "")

    def _on_problem(self, problem: str) -> None:
        self.skeleton.set_problem(problem or None, shown_in=self.annotations_page.error)

    def _ask_color(self, start: QColor) -> str | None:
        """Ask for a colour (tests replace this)."""
        color = QColorDialog.getColor(start, self, "Annotation color")
        return color.name() if color.isValid() else None

    def done(self, result: int) -> None:
        self.preview.close_drawings()
        super().done(result)
