"""The *Annotations* section of the Format dialog: the texts, arrows, lines and rectangles
of a graph in a list, and the options of the selected one (docs/DESIGN.md, section 12).

The page edits the dialog's chart spec and nothing else: it reads it with ``get_spec`` and
gives a changed one to ``apply``. Where a new annotation goes, and where one stays when
its anchor changes, comes from the preview (``frame``).
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.annotations import (
    PageFrame,
    anchored,
    is_shown,
    new_annotation,
    with_text_align,
)
from curvis.charts.axes import BAND_ALPHA
from curvis.charts.spec import (
    MAX_ANNOTATION_WIDTH,
    MAX_TEXT_SIZE,
    MIN_ANNOTATION_WIDTH,
    MIN_TEXT_SIZE,
    Anchor,
    Annotation,
    AnnotationKind,
    ChartSpec,
    LineStyle,
    TextAlign,
    annotation_problem,
)
from curvis.ui.dialogs import (
    FIELD_WIDTH,
    SPACING,
    buddy_label,
    error_label,
    form_layout,
    secondary_label,
)
from curvis.ui.title_field import TitleField

NEW_TEXT = "Text"
"""What a text added in the dialog says until the user types something else."""
AUTO = "Auto"
NO_FILL = "None"
OTHER_COLOR = "Other…"
ANCHOR_TIPS = {
    Anchor.DATA: "It stays with the values on the axes",
    Anchor.PAGE: "It stays in its place on the page",
}
ANCHOR_LABELS = {Anchor.DATA: "Data", Anchor.PAGE: "Page"}
PLACE_NOTES = {
    Anchor.DATA: "In the units of the axes. It moves with the data when the axes change.",
    Anchor.PAGE: "In percent of the page, from its top left corner. It stays put.",
}
CATEGORY_NOTE = "On an axis with names, the first is at 0, the next at 1."
NOT_SHOWN = "It is not visible now: the axes do not reach this place."
NOTHING = "Add a text, an arrow, a line or a rectangle, here or on the graph."
LINE_LABELS = {
    LineStyle.NONE: "None",
    LineStyle.SOLID: "— Solid",
    LineStyle.DASH: "– – Dashed",
    LineStyle.DOT: "··· Dotted",
}
LIST_ROWS = 3
"""The list is at least this many rows high."""


def _swatch(color: str) -> QIcon:
    pixmap = QPixmap(12, 12)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


def annotation_label(annotation: Annotation, annotations: Sequence[Annotation] = ()) -> str:
    """How the list shows an annotation: a text by what it says, the others with a number
    when there are more of the kind among ``annotations``."""
    if annotation.kind is AnnotationKind.TEXT:
        return f"Text: {' '.join(annotation.text.split())}"
    same = [a.id for a in annotations if a.kind is annotation.kind]
    number = f" {same.index(annotation.id) + 1}" if len(same) > 1 else ""
    return f"{annotation.kind.label}{number}"


class AnnotationsPage(QWidget):
    problem_changed = Signal(str)
    """Why what is typed cannot be used ("": it can)."""
    selection_changed = Signal(str)
    """The id of the annotation selected in the list ("": none)."""

    def __init__(
        self,
        get_spec: Callable[[], ChartSpec],
        apply: Callable[[ChartSpec], None],
        frame: Callable[[], PageFrame | None],
        ask_color: Callable[[QColor], str | None],
        text_width: Callable[[Annotation], float],
    ) -> None:
        super().__init__()
        self._spec, self._apply, self._frame, self._ask_color = get_spec, apply, frame, ask_color
        self._text_width = text_width
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._build_list(), 1)
        self.options = self._build_options()
        # Not Fixed: that is the height with the note on one line, and with a wide font it
        # wraps. The list takes what is left.
        self.options.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        layout.addWidget(self.options)
        self.load()

    # --- building ------------------------------------------------------------------------

    def _build_list(self) -> QGroupBox:
        box = QGroupBox("Annotations")
        layout = QVBoxLayout(box)
        self.list = QListWidget()
        self.list.setAccessibleName("Annotations")
        self.list.setToolTip("The last one is drawn on top")
        self.list.setMinimumHeight(LIST_ROWS * 24 + 2 * self.list.frameWidth())
        layout.addWidget(self.list, 1)
        buttons = QHBoxLayout()
        self.add_button = QPushButton("&Add…")
        self.add_menu = QMenu(self.add_button)
        for kind in AnnotationKind:
            self.add_menu.addAction(f"&{kind.label}", functools.partial(self.add, kind))
        self.add_button.setMenu(self.add_menu)
        self.remove_button = QPushButton("&Remove")
        self.up_button = QPushButton("Move &up")
        self.down_button = QPushButton("Move &down")
        for button in (self.add_button, self.remove_button, self.up_button, self.down_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.list.currentRowChanged.connect(lambda _r: self._load_options())
        self.remove_button.clicked.connect(self.remove)
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        self.down_button.clicked.connect(lambda: self.move_selected(1))
        for keys, by in (("Alt+Up", -1), ("Alt+Down", 1)):
            shortcut = QShortcut(QKeySequence(keys), self.list)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(lambda by=by: self.move_selected(by))
        return box

    def _build_options(self) -> QGroupBox:
        box = QGroupBox("Selected annotation")
        outer = QVBoxLayout(box)
        self.form = form = form_layout()
        self.text_field = TitleField("Annotation text", multiline=True)
        self.text_edit = self.text_field.edit
        form.addRow(buddy_label("&Text", self.text_edit), self.text_field)
        self.anchor = QComboBox()
        for anchor, label in ANCHOR_LABELS.items():
            self.anchor.addItem(label, anchor)
            self.anchor.setItemData(
                self.anchor.count() - 1, ANCHOR_TIPS[anchor], Qt.ItemDataRole.ToolTipRole
            )
        self.anchor.setToolTip("What it stays with when the axes or the size of the graph change")
        anchor_row = QHBoxLayout()
        anchor_row.addWidget(self.anchor)
        anchor_row.addStretch(1)
        form.addRow(buddy_label("A&nchored to", self.anchor), anchor_row)
        self.place: list[QLineEdit] = []
        row = QHBoxLayout()
        names = ("X", "Y", "X of the other end", "Y of the other end")
        self.to_label = QLabel("to")
        for i, name in enumerate(names):
            edit = QLineEdit()
            edit.setAccessibleName(name)
            edit.setToolTip(name)
            edit.setMaximumWidth(FIELD_WIDTH * 3 // 5)
            edit.textEdited.connect(lambda _t: self._on_place())
            if i == 2:
                row.addWidget(self.to_label)
            row.addWidget(edit)
            self.place.append(edit)
        row.setSpacing(SPACING // 2)
        row.addStretch(1)
        form.addRow(buddy_label("&Place (X, Y)", self.place[0]), row)
        self.color = QComboBox()
        color_row = QHBoxLayout()
        color_row.addWidget(self.color)
        color_row.addStretch(1)
        form.addRow(buddy_label("C&olor", self.color), color_row)
        self.line_style = QComboBox()
        self.line_width = QDoubleSpinBox()
        self.line_width.setRange(MIN_ANNOTATION_WIDTH, MAX_ANNOTATION_WIDTH)
        self.line_width.setSingleStep(0.25)
        self.line_width.setSuffix(" pt")
        self.line_width.setMaximumWidth(FIELD_WIDTH)
        self.line_row = QHBoxLayout()
        self.line_row.addWidget(self.line_style)
        self.line_row.addWidget(buddy_label("&Width", self.line_width))
        self.line_row.addWidget(self.line_width)
        self.line_row.addStretch(1)
        form.addRow(buddy_label("&Line", self.line_style), self.line_row)
        self.fill = QComboBox()
        self.fill_opacity = QDoubleSpinBox()
        self.fill_opacity.setRange(-1, 100)
        self.fill_opacity.setDecimals(0)
        self.fill_opacity.setSingleStep(1)
        self.fill_opacity.setSuffix("%")
        self.fill_opacity.setSpecialValueText(AUTO)
        self.fill_opacity.setMaximumWidth(FIELD_WIDTH)
        self.fill_opacity.setToolTip(f"Auto: {BAND_ALPHA * 100:g}%")
        self.fill_row = QHBoxLayout()
        self.fill_row.addWidget(self.fill)
        self.fill_row.addWidget(buddy_label("Opa&city", self.fill_opacity))
        self.fill_row.addWidget(self.fill_opacity)
        self.fill_row.addStretch(1)
        form.addRow(buddy_label("&Fill", self.fill), self.fill_row)
        self.text_size = QDoubleSpinBox()
        self.text_size.setRange(MIN_TEXT_SIZE - 0.5, MAX_TEXT_SIZE)
        self.text_size.setDecimals(1)
        self.text_size.setSingleStep(0.5)
        self.text_size.setSuffix(" pt")
        self.text_size.setSpecialValueText(AUTO)
        self.text_size.setMaximumWidth(FIELD_WIDTH)
        self.text_size.setToolTip("Auto: the chart text size")
        self.size_row = QHBoxLayout()
        self.size_row.addWidget(self.text_size)
        self.text_align = QComboBox()
        for side in TextAlign:
            self.text_align.addItem(side.label, side)
        self.text_align.setToolTip(
            "How the lines line up, and which side stays in place when the text changes"
        )
        self.size_row.addWidget(buddy_label("Al&ign", self.text_align))
        self.size_row.addWidget(self.text_align)
        self.size_row.addStretch(1)
        for options in (self.line_row, self.fill_row, self.size_row):
            options.setSpacing(SPACING)
        form.addRow(buddy_label("Text si&ze", self.text_size), self.size_row)
        outer.addLayout(form)
        self.error = error_label()
        self.error.setVisible(False)
        outer.addWidget(self.error)
        self.note = secondary_label()
        outer.addWidget(self.note)
        for combo in (self.anchor, self.color, self.line_style, self.fill, self.text_align):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.text_edit.textEdited.connect(lambda _t: self._on_text())
        self.anchor.activated.connect(lambda _i: self._on_anchor())
        self.text_align.activated.connect(lambda _i: self._on_align())
        self.color.activated.connect(lambda _i: self._on_color("color", self.color))
        self.fill.activated.connect(lambda _i: self._on_color("fill", self.fill))
        self.line_style.activated.connect(
            lambda _i: self._edit_style(line_style=LineStyle(self.line_style.currentData()))
        )
        self.line_width.valueChanged.connect(lambda v: self._edit_style(line_width=float(v)))
        self.fill_opacity.valueChanged.connect(
            lambda v: self._edit_style(fill_opacity=None if v < 0 else round(v / 100, 2))
        )
        self.text_size.valueChanged.connect(
            lambda v: self._edit_style(text_size=None if v < MIN_TEXT_SIZE else float(v))
        )
        return box

    def focus_order(self) -> list[QWidget]:
        return [
            self.list,
            self.add_button,
            self.remove_button,
            self.up_button,
            self.down_button,
            self.text_edit,
            self.anchor,
            *self.place,
            self.color,
            self.line_style,
            self.line_width,
            self.fill,
            self.fill_opacity,
            self.text_size,
            self.text_align,
        ]

    # --- loading -------------------------------------------------------------------------

    @property
    def selected(self) -> Annotation | None:
        row = self.list.currentRow()
        annotations = self._spec().annotations
        return annotations[row] if 0 <= row < len(annotations) else None

    def load(self, select: str = "") -> None:
        """Show the annotations of the spec, with the one with the id ``select`` selected
        (default: the one that was, else the first)."""
        annotations = self._spec().annotations
        item = self.list.currentItem()
        wanted = select or (str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else "")
        with QSignalBlocker(self.list):
            self.list.clear()
            for annotation in annotations:
                row = QListWidgetItem(annotation_label(annotation, annotations))
                row.setData(Qt.ItemDataRole.UserRole, annotation.id)
                self.list.addItem(row)
            ids = [a.id for a in annotations]
            self.list.setCurrentRow(
                ids.index(wanted) if wanted in ids else 0 if annotations else -1
            )
        self._load_options()

    def on_rendered(self) -> None:
        """Offer *Add* once the graph is drawn, so a new one has a place on its axes, and
        say whether the selected one shows."""
        self.add_button.setEnabled(self._frame() is not None)
        self._show_note()

    def _load_options(self) -> None:
        self._show_problem("")
        annotation = self.selected
        self.selection_changed.emit(annotation.id if annotation is not None else "")
        row, count = self.list.currentRow(), self.list.count()
        self.remove_button.setEnabled(annotation is not None)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < count - 1)
        for widget in self.focus_order()[5:]:
            widget.setEnabled(annotation is not None)
        kind = annotation.kind if annotation is not None else AnnotationKind.ARROW
        text, rectangle = kind is AnnotationKind.TEXT, kind is AnnotationKind.RECTANGLE
        self.form.setRowVisible(self.text_field, text)
        self.form.setRowVisible(self.size_row, text)
        self.form.setRowVisible(self.line_row, not text)
        self.form.setRowVisible(self.fill_row, rectangle)
        for other in (self.to_label, *self.place[2:]):
            other.setVisible(not text)
        if annotation is None:
            for edit in self.place:
                edit.clear()
            self.note.setText(NOTHING)
            return
        style = annotation.style
        with QSignalBlocker(self.text_edit):
            self.text_edit.set_title(annotation.text, annotation.spans)
        with QSignalBlocker(self.anchor):
            self.anchor.setCurrentIndex(self.anchor.findData(annotation.anchor))
        with QSignalBlocker(self.text_align):
            self.text_align.setCurrentIndex(self.text_align.findData(annotation.align))
        self._load_place(annotation)
        self._fill_colors(self.color, style.color, AUTO)
        self._fill_colors(self.fill, style.fill, NO_FILL)
        with QSignalBlocker(self.line_style):
            self.line_style.clear()
            for choice, label in LINE_LABELS.items():
                # A rectangle without a line needs a fill.
                if choice is not LineStyle.NONE or (rectangle and style.fill is not None):
                    self.line_style.addItem(label, choice)
            self.line_style.setCurrentIndex(self.line_style.findData(style.line_style))
        opacity = style.fill_opacity
        for spin, value in (
            (self.line_width, style.line_width),
            (self.fill_opacity, -1.0 if opacity is None else opacity * 100),
            (self.text_size, MIN_TEXT_SIZE - 0.5 if style.text_size is None else style.text_size),
        ):
            with QSignalBlocker(spin):
                spin.setValue(value)
        self.fill_opacity.setEnabled(style.fill is not None)
        self._show_note()

    def _load_place(self, annotation: Annotation) -> None:
        scale = 100.0 if annotation.anchor is Anchor.PAGE else 1.0
        values = [v * scale for point in annotation.points for v in point]
        for edit, value in zip(self.place, values, strict=False):
            with QSignalBlocker(edit):
                edit.setText(f"{value:.10g}")

    def _show_note(self) -> None:
        annotation, frame, spec = self.selected, self._frame(), self._spec()
        if annotation is None:
            return
        note = PLACE_NOTES[annotation.anchor]
        if annotation.anchor is Anchor.DATA and _has_categories(spec):
            note = f"{note} {CATEGORY_NOTE}"
        if frame is not None and not is_shown(spec, annotation, frame):
            note = f"{note} {NOT_SHOWN}"
        self.note.setText(note)

    def _fill_colors(self, combo: QComboBox, chosen: str | None, none: str) -> None:
        palette = self._spec().palette
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem(none, None)
            own = [chosen] if chosen is not None else []
            for color in dict.fromkeys([palette.ink, *palette.series, *own]):
                combo.addItem(_swatch(color), color, color)
            combo.addItem(OTHER_COLOR, OTHER_COLOR)
            combo.setCurrentIndex(combo.findData(chosen) if chosen is not None else 0)

    # --- editing -------------------------------------------------------------------------

    def _show_problem(self, problem: str) -> None:
        self.error.setText(problem)
        self.error.setVisible(bool(problem))
        self.problem_changed.emit(problem)

    def _set(self, annotation: Annotation) -> bool:
        problem = annotation_problem(annotation)
        if problem is not None:
            self._show_problem(f"{problem[0].upper()}{problem[1:]}.")
            return False
        self._show_problem("")
        self._apply(self._spec().with_annotation(annotation))
        item = self.list.currentItem()
        if item is not None:
            item.setText(annotation_label(annotation, self._spec().annotations))
        self._show_note()
        return True

    def _edit_style(self, **changes: Any) -> None:
        annotation = self.selected
        if annotation is not None:
            self._set(replace(annotation, style=replace(annotation.style, **changes)))

    def _on_text(self) -> None:
        annotation = self.selected
        if annotation is None:
            return
        text, spans = self.text_edit.title()
        if text.strip():
            self._set(replace(annotation, text=text, spans=spans))
        else:
            self._show_problem("Type a text, or remove the annotation.")

    def _on_place(self) -> None:
        annotation = self.selected
        if annotation is None:
            return
        edits = self.place[: 2 * len(annotation.points)]
        try:
            values = [float(edit.text().strip().replace(",", ".")) for edit in edits]
        except ValueError:
            self._show_problem("Enter a number for each place.")
            return
        if annotation.anchor is Anchor.PAGE:
            values = [v / 100 for v in values]
        x, y, x2, y2 = [*values, annotation.x2, annotation.y2][:4]
        self._set(replace(annotation, x=x, y=y, x2=x2, y2=y2))

    def _on_anchor(self) -> None:
        annotation, frame = self.selected, self._frame()
        if annotation is None or frame is None:
            self._load_options()
            return
        if self._set(anchored(annotation, frame, Anchor(self.anchor.currentData()))):
            self._load_options()

    def _on_align(self) -> None:
        annotation, frame = self.selected, self._frame()
        if annotation is None or frame is None:
            self._load_options()
            return
        align = TextAlign(self.text_align.currentData())
        width = self._text_width(annotation)
        if self._set(with_text_align(annotation, frame, align, width)):
            self._load_options()

    def _on_color(self, key: str, combo: QComboBox) -> None:
        annotation = self.selected
        if annotation is None:
            return
        value = combo.currentData()
        if value == OTHER_COLOR:
            old = getattr(annotation.style, key) or self._spec().palette.ink
            value = self._ask_color(QColor(old))
            if value is None:
                self._load_options()
                return
        changes: dict[str, Any] = {key: value}
        if key == "fill" and value is None and annotation.style.line_style is LineStyle.NONE:
            changes["line_style"] = LineStyle.SOLID  # else nothing of it is left
        self._edit_style(**changes)
        self._load_options()

    def add(self, kind: AnnotationKind) -> None:
        """Add an annotation in the middle of the plot, anchored to the data."""
        frame = self._frame()
        if frame is None:
            return
        text = NEW_TEXT if kind is AnnotationKind.TEXT else ""
        annotation = new_annotation(kind, frame, frame.plot.center, text=text)
        self._apply(self._spec().with_annotation(annotation))
        self.load(annotation.id)
        if kind is AnnotationKind.TEXT:
            self.text_edit.setFocus()
            self.text_edit.selectAll()

    def remove(self) -> None:
        annotation, row = self.selected, self.list.currentRow()
        if annotation is None:
            return
        spec = self._spec().without_annotation(annotation.id)
        self._apply(spec)
        left = spec.annotations
        self.load(left[min(row, len(left) - 1)].id if left else "")

    def move_selected(self, by: int) -> None:
        """Draw the selected annotation one place later (+1: more on top) or earlier."""
        spec, row = self._spec(), self.list.currentRow()
        order = list(spec.annotations)
        if not (0 <= row < len(order) and 0 <= row + by < len(order)):
            return
        order[row], order[row + by] = order[row + by], order[row]
        self._apply(replace(spec, annotations=tuple(order)))
        self.load(order[row + by].id)


def _has_categories(spec: ChartSpec) -> bool:
    from curvis.charts.style import X, number_axes

    return X not in number_axes(spec)


__all__ = ("AnnotationsPage", "annotation_label")
