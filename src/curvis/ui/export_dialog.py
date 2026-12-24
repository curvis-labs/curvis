"""The Export graph and Export layout dialog: the file format for an image, the resolution, and
for TIFF, the colours.

A simple dialog (docs/DESIGN.md §1). The graph is exported at the size of its page
(Format graph, Graph tab); the dialog says what size that is, and for an image how
many pixels it makes. A layout is exported at the size of its page, and the dialog warns of
what would be missing or not sharp. Clicking *Export…* asks where to save the file.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import QComboBox, QDialog, QSpinBox, QWidget

from curvis.charts.layout import LayoutSpec
from curvis.charts.render_mpl.export import (
    DEFAULT_DPI,
    MAX_DPI,
    MIN_DPI,
    ExportFormat,
    TiffColors,
)
from curvis.charts.spec import ChartSpec
from curvis.ui.dialogs import (
    FIELD_WIDTH,
    DialogSkeleton,
    Severity,
    buddy_label,
    form_layout,
    secondary_label,
    size_simple,
)

FORMAT_HINTS = {
    ExportFormat.PNG: "An image for slides and documents.",
    ExportFormat.TIFF: "An image for journals: RGB, LZW compression, no transparency.",
    ExportFormat.SVG: "A drawing you can edit; its text needs the DejaVu Sans font.",
    ExportFormat.PDF: "A drawing for print and journals, with its font embedded.",
}
LAYOUT_HINTS = {
    ExportFormat.SVG: "A drawing you can edit; its text needs the fonts of the layout.",
    ExportFormat.PDF: "A drawing for print and journals, with its fonts embedded.",
}
"""What a layout says in place of :data:`FORMAT_HINTS`: its graphs can differ in font."""
TOO_LARGE = "The image would be too large. Choose a lower resolution."
CMYK_HINT = (
    "An image for print journals that ask for CMYK, made for coated paper (FOGRA39). "
    "Its colors look duller than in RGB."
)
COLOR_LABELS = {TiffColors.RGB: "RGB", TiffColors.CMYK: "CMYK · for print"}


class ExportDialog(QDialog):
    """Choose how to export ``spec``."""

    def __init__(
        self,
        spec: ChartSpec | LayoutSpec,
        *,
        fmt: ExportFormat = ExportFormat.PNG,
        dpi: int = DEFAULT_DPI,
        colors: TiffColors = TiffColors.RGB,
        warnings: Sequence[str] = (),
        parent: QWidget | None = None,
    ) -> None:
        """``warnings`` are what to know before exporting."""
        super().__init__(parent)
        self.spec = spec
        self.warnings = " ".join(warnings)
        is_layout = isinstance(spec, LayoutSpec)
        self.hints = {**FORMAT_HINTS, **(LAYOUT_HINTS if is_layout else {})}
        self.setWindowTitle("Export layout" if is_layout else "Export graph")
        self.skeleton = DialogSkeleton(self, "Export…")
        form = form_layout()
        self.format_combo = QComboBox()
        for choice in ExportFormat:
            self.format_combo.addItem(f"{choice.value.upper()} · {choice.label}", choice)
        form.addRow(buddy_label("&Format", self.format_combo), self.format_combo)
        self.dpi = QSpinBox()
        self.dpi.setRange(MIN_DPI, MAX_DPI)
        self.dpi.setSingleStep(50)
        self.dpi.setSuffix(" dpi")
        self.dpi.setMaximumWidth(FIELD_WIDTH)
        self.dpi.setValue(dpi)
        form.addRow(buddy_label("&Resolution", self.dpi), self.dpi)
        self.colors_combo = QComboBox()
        for value, label in COLOR_LABELS.items():
            self.colors_combo.addItem(label, value)
        self.colors_combo.setCurrentIndex(self.colors_combo.findData(colors))
        form.addRow(buddy_label("&Colors", self.colors_combo), self.colors_combo)
        self.skeleton.body.addLayout(form)
        self.hint = secondary_label()
        self.size_note = secondary_label()
        self.skeleton.body.addWidget(self.hint)
        self.skeleton.body.addWidget(self.size_note)
        self.skeleton.body.addStretch(1)
        self.format_combo.currentIndexChanged.connect(lambda _i: self._update())
        self.colors_combo.currentIndexChanged.connect(lambda _i: self._update())
        self.dpi.valueChanged.connect(lambda _v: self._update())
        self.format_combo.setCurrentIndex(self.format_combo.findData(fmt))
        self._update()
        size_simple(self)
        # The hints wrap: keep the height they need at the narrowest width.
        self.setMinimumHeight(self.sizeHint().height())
        self.format_combo.setFocus()

    @property
    def export_format(self) -> ExportFormat:
        return ExportFormat(self.format_combo.currentData())

    @property
    def colors(self) -> TiffColors:
        """The colours of the file: only a TIFF has a choice."""
        if self.export_format is not ExportFormat.TIFF:
            return TiffColors.RGB
        return TiffColors(self.colors_combo.currentData())

    def _update(self) -> None:
        fmt = self.export_format
        self.dpi.setEnabled(fmt.is_image)
        self.colors_combo.setEnabled(fmt is ExportFormat.TIFF)
        cmyk = self.colors is TiffColors.CMYK
        self.hint.setText(CMYK_HINT if cmyk else self.hints[fmt])
        if isinstance(self.spec, LayoutSpec):
            self._show_layout_size(self.spec)
        else:
            self._show_graph_size(self.spec)

    def _show_graph_size(self, spec: ChartSpec) -> None:
        width, height = spec.page_size_cm
        size = f"{width:g} × {height:g} cm"
        if self.export_format.is_image:
            from curvis.charts.axes import page_px

            size += _pixels(page_px(spec, self.dpi.value()))
        self.size_note.setText(f"The graph is exported at its size: {size}.")

    def _show_layout_size(self, layout: LayoutSpec) -> None:
        from curvis.charts.render_mpl.layout_export import is_too_large, page_pixels

        size = f"{layout.width:g} × {layout.height:g} mm"
        dpi, is_image = self.dpi.value(), self.export_format.is_image
        if is_image:
            size += _pixels(page_pixels(layout, dpi))
        self.size_note.setText(f"The layout is exported at the size of its page: {size}.")
        if is_image and is_too_large(layout, dpi):
            self.skeleton.set_problem(TOO_LARGE, Severity.ERROR)
        else:
            self.skeleton.set_problem(None)
            self.skeleton.set_status(self.warnings, Severity.WARNING)


def _pixels(size: tuple[int, int]) -> str:
    return f", {size[0]:,} × {size[1]:,} pixels"


__all__ = ("ExportDialog",)
