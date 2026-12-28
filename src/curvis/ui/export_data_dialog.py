"""The *Export data* dialog: an Excel workbook or CSV files (SPEC.md, Export).

A simple dialog (docs/DESIGN.md §1). *Format* decides which options are shown: for a workbook
what goes in it, for CSV which tables and how numbers are written. While something is still
being calculated, *Export…* waits for it, since the files would hold old numbers. Clicking
*Export…* asks where to save the files.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QVBoxLayout, QWidget

from curvis.ui.dialogs import (
    SPACING,
    DialogSkeleton,
    FittedStack,
    Severity,
    buddy_label,
    form_layout,
    secondary_label,
    size_simple,
)

WAITING = "Results are still being calculated. Export is ready when they are done."
NOTHING_TICKED = "Tick what to export."
EXCEL_HINT = "A workbook with a sheet for each table and each analysis, and one with the graphs."
CSV_HINT = "One text file for each table, without results and graphs. Excluded values are empty."


class DataFormat(StrEnum):
    EXCEL = "xlsx"
    CSV = "csv"

    @property
    def label(self) -> str:
        return {"xlsx": "Excel workbook", "csv": "CSV files"}[self.value]


@dataclass(frozen=True)
class DataExportChoice:
    """What the dialog was left with. It opens with the last one of its project."""

    format: DataFormat = DataFormat.EXCEL
    tables: bool = True
    results: bool = True
    graphs: bool = True
    all_tables: bool = True
    decimal_comma: bool = False


class ExportDataDialog(QDialog):
    """Choose what to export of a project; :attr:`choice` is the answer."""

    def __init__(
        self,
        choice: DataExportChoice,
        *,
        shown_table: str,
        n_tables: int = 1,
        n_analyses: int = 0,
        n_graphs: int = 0,
        sheet_problem: str = "",
        busy: Callable[[], bool] = lambda: False,
        parent: QWidget | None = None,
    ) -> None:
        """``shown_table`` is the name of the table shown, and ``sheet_problem`` why a table
        does not fit in an Excel sheet."""
        super().__init__(parent)
        self._start = choice
        self._busy = busy
        self._sheet_problem = sheet_problem
        self.setWindowTitle("Export data")
        self.setObjectName("exportDataDialog")
        self.skeleton = DialogSkeleton(self, "Export…")
        self.format_combo = QComboBox()
        for fmt in DataFormat:
            self.format_combo.addItem(f"{fmt.label} (.{fmt.value})", fmt)
        form = form_layout()
        form.addRow(buddy_label("&Format", self.format_combo), self.format_combo)
        self.skeleton.body.addLayout(form)

        self.tables = self._part("&Tables", choice.tables, n_tables)
        self.results = self._part("&Results of analyses", choice.results, n_analyses)
        self.graphs = self._part("&Graphs, as pictures", choice.graphs, n_graphs)
        excel = QWidget()
        excel_layout = QVBoxLayout(excel)
        excel_layout.setContentsMargins(0, 0, 0, 0)
        excel_layout.setSpacing(SPACING)
        excel_layout.addWidget(secondary_label(EXCEL_HINT))
        for box in (self.tables, self.results, self.graphs):
            excel_layout.addWidget(box)
        excel_layout.addStretch(1)

        self.which = QComboBox()
        self.which.addItem("All tables", True)
        self.which.addItem("Only the table shown", False)
        self.which.setItemData(1, shown_table, Qt.ItemDataRole.ToolTipRole)
        self.which.setCurrentIndex(0 if choice.all_tables else 1)
        self.which.setEnabled(n_tables > 1)
        self.numbers = QComboBox()
        self.numbers.addItem("1.5 · commas between columns", False)
        self.numbers.addItem("1,5 · semicolons between columns", True)
        self.numbers.setCurrentIndex(int(choice.decimal_comma))
        csv = QWidget()
        csv_layout = QVBoxLayout(csv)
        csv_layout.setContentsMargins(0, 0, 0, 0)
        csv_layout.setSpacing(SPACING)
        csv_layout.addWidget(secondary_label(CSV_HINT))
        csv_form: QFormLayout = form_layout()
        csv_form.addRow(buddy_label("&Tables", self.which), self.which)
        csv_form.addRow(buddy_label("&Numbers", self.numbers), self.numbers)
        csv_layout.addLayout(csv_form)
        csv_layout.addStretch(1)

        self.pages = FittedStack()
        self.pages.addWidget(excel)
        self.pages.addWidget(csv)
        self.skeleton.body.addWidget(self.pages)
        self.skeleton.body.addStretch(1)
        self.format_combo.currentIndexChanged.connect(lambda _i: self._on_format())
        for box in (self.tables, self.results, self.graphs):
            box.toggled.connect(lambda _on: self.refresh())
        self.format_combo.setCurrentIndex(self.format_combo.findData(choice.format))
        self._on_format()
        size_simple(self)
        self.format_combo.setFocus()

    @staticmethod
    def _part(text: str, on: bool, count: int) -> QCheckBox:
        """A check box for a part of the project, off while there is nothing of it."""
        box = QCheckBox(text)
        box.setChecked(on and count > 0)
        box.setEnabled(count > 0)
        return box

    @property
    def format(self) -> DataFormat:
        return DataFormat(self.format_combo.currentData())

    @property
    def choice(self) -> DataExportChoice:
        """What is chosen. A part the project has nothing of keeps the choice it had."""

        def on(box: QCheckBox, before: bool) -> bool:
            return box.isChecked() if box.isEnabled() else before

        return DataExportChoice(
            self.format,
            on(self.tables, self._start.tables),
            on(self.results, self._start.results),
            on(self.graphs, self._start.graphs),
            bool(self.which.currentData()),
            bool(self.numbers.currentData()),
        )

    def _on_format(self) -> None:
        self.pages.setCurrentIndex(0 if self.format is DataFormat.EXCEL else 1)
        self.refresh()

    def refresh(self) -> None:
        """Enable *Export…*, or say why it is not."""
        excel = self.format is DataFormat.EXCEL
        parts = (self.tables, self.results, self.graphs)
        if excel and not any(box.isChecked() for box in parts):
            self.skeleton.set_problem(NOTHING_TICKED)
        elif excel and self.tables.isChecked() and self._sheet_problem:
            self.skeleton.set_problem(self._sheet_problem, Severity.ERROR)
        elif self._busy():
            self.skeleton.set_problem(WAITING)
        else:
            self.skeleton.set_problem(None)


__all__ = ("DataExportChoice", "DataFormat", "ExportDataDialog")
