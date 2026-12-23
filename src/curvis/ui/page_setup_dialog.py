"""The Page setup dialog: the size of the page of a layout (SPEC.md, Layouts).

A simple dialog (docs/DESIGN.md, section 1). A column page has a fixed width and any
height; A4 and Letter have both fixed. Nothing on the page moves: when panels would then
reach past it, the dialog says so before OK.
"""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QWidget

from curvis.charts.layout import MAX_PAGE_MM, MIN_PAGE_MM, LayoutSpec, PageSize
from curvis.ui.dialogs import SPACING, DialogSkeleton, Severity, size_simple

COLUMNS = (PageSize.SINGLE, PageSize.DOUBLE)


def page_label(size: PageSize) -> str:
    """ "Double column · 180 mm", "A4 · 210 × 297 mm", "Custom"."""
    width, height = size.size_mm
    if size is PageSize.CUSTOM:
        return size.label
    if size in COLUMNS:
        return f"{size.label} · {width:g} mm"
    return f"{size.label} · {width:g} × {height:g} mm"


def page_for(layout: LayoutSpec, size: PageSize) -> tuple[float, float]:
    """The width and height the page of ``layout`` gets with ``size``: from one column to
    the other, it keeps its height."""
    width, height = size.size_mm
    if size in COLUMNS and layout.page_size in COLUMNS:
        return width, layout.height
    return width, height


class PageSetupDialog(QDialog):
    """Asks for the size of the page of ``layout``."""

    def __init__(self, layout: LayoutSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Page setup")
        self.layout_spec = layout
        self.skeleton = DialogSkeleton(self, "Set page size")
        form = QFormLayout()
        form.setSpacing(SPACING)
        self.size_box = QComboBox(self)
        for size in PageSize:
            self.size_box.addItem(page_label(size), size)
        form.addRow("Page &size", self.size_box)
        self.width_field = self._field()
        form.addRow("&Width", self.width_field)
        self.height_field = self._field()
        form.addRow("&Height", self.height_field)
        self.skeleton.body.addLayout(form)
        self.width_field.setValue(layout.width)
        self.height_field.setValue(layout.height)
        self.size_box.setCurrentIndex(list(PageSize).index(layout.page_size))
        self.size_box.currentIndexChanged.connect(lambda _i: self._on_size())
        for field in (self.width_field, self.height_field):
            field.valueChanged.connect(lambda _value: self._update())
        self._update()
        size_simple(self)

    def _field(self) -> QDoubleSpinBox:
        field = QDoubleSpinBox(self)
        field.setRange(MIN_PAGE_MM, MAX_PAGE_MM)
        field.setDecimals(1)
        field.setSuffix(" mm")
        return field

    @property
    def page_size(self) -> PageSize:
        return list(PageSize)[self.size_box.currentIndex()]

    @property
    def page(self) -> tuple[float, float]:
        """The width and height chosen, in mm."""
        return self.width_field.value(), self.height_field.value()

    def _on_size(self) -> None:
        if self.page_size is not PageSize.CUSTOM:  # a custom page starts as the page is
            width, height = page_for(self.layout_spec, self.page_size)
            with QSignalBlocker(self.width_field), QSignalBlocker(self.height_field):
                self.width_field.setValue(width)
                self.height_field.setValue(height)
        self._update()

    def _update(self) -> None:
        size = self.page_size
        self.width_field.setEnabled(size is PageSize.CUSTOM)
        self.height_field.setEnabled(size is PageSize.CUSTOM or size in COLUMNS)
        n = len(self.layout_spec.with_page(*self.page).off_page)
        text = ""
        if n:
            what = "1 panel" if n == 1 else f"{n} panels"
            text = f"{what} will reach past the page. Nothing is moved."
        self.skeleton.set_status(text, Severity.WARNING if n else Severity.INFO)
