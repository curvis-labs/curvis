"""The options of heat maps (SPEC.md, Heat maps): how the cells are made, in the Plot window
and the Format dialog, and their colours, in the Format dialog.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QObject, QSignalBlocker, QSize, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QWidget,
)

from curvis.charts.color_scales import SCALES, table
from curvis.charts.heat_map import row_name_column, row_name_columns
from curvis.charts.spec import (
    ROW_NUMBERS,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    HeatMapSpec,
    Scaling,
)
from curvis.data import Table, series
from curvis.ui.dialogs import FIELD_WIDTH, SPACING, buddy_label, error_label, form_layout

SCALING_LABELS = {
    Scaling.NONE: "None",
    Scaling.ROW: "Per row (z-scores)",
    Scaling.COLUMN: "Per column (z-scores)",
}
SCALE_ICON = QSize(48, 12)


def has_replicates(spec: ChartSpec, table: Table) -> bool:
    """Whether a series of ``spec`` is a group of several columns."""
    drawn = {s.source for s in spec.series}
    return any(s.group_id in drawn and len(s.column_ids) > 1 for s in series(table))


class CellOptions(QObject):
    """Rows of the form ``form`` for what the cells of a heat map show; hidden for other
    graphs. The texts carry the mnemonics that are free in the dialog, and ``indent`` puts
    the check box under the fields."""

    chosen = Signal(str, object)
    """The user changed an option: its name in :class:`HeatMapSpec`, and the value."""

    def __init__(
        self,
        form: QFormLayout,
        *,
        row_names: str,
        columns: str,
        scaling: str,
        values: str,
        indent: bool,
        parent: QObject,
    ) -> None:
        super().__init__(parent)
        self._form = form
        self.row_names = QComboBox()
        self.row_names.setToolTip("The column that names the rows: a Text column, or X")
        self.columns = QComboBox()
        self.columns.addItem("Mean of each group", False)
        self.columns.addItem("Every replicate", True)
        self.columns.setToolTip("Every replicate: each column of the table is a column of the map")
        self.scaling = QComboBox()
        for scaling_, text in SCALING_LABELS.items():
            self.scaling.addItem(text, scaling_)
        self.scaling.setToolTip(
            "z-score: how many standard deviations a value is above or below the mean of its "
            "row or column"
        )
        # They take the width there is, so that they do not set that of the window.
        for combo in (self.row_names, self.columns, self.scaling):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(10)
        self.show_values = QCheckBox(values)
        self.show_values.setToolTip("Write the value of each cell in it")
        form.addRow(buddy_label(row_names, self.row_names), self.row_names)
        form.addRow(buddy_label(columns, self.columns), self.columns)
        form.addRow(buddy_label(scaling, self.scaling), self.scaling)
        if indent:
            form.addRow("", self.show_values)
        else:
            form.addRow(self.show_values)
        self.row_names.activated.connect(
            lambda _i: self.chosen.emit("row_names", self.row_names.currentData())
        )
        self.columns.activated.connect(
            lambda _i: self.chosen.emit("every_replicate", self.columns.currentData())
        )
        self.scaling.activated.connect(
            lambda _i: self.chosen.emit("scaling", Scaling(self.scaling.currentData()))
        )
        self.show_values.toggled.connect(lambda on: self.chosen.emit("show_values", on))

    @property
    def widgets(self) -> list[QWidget]:
        """In the order of the keyboard focus."""
        return [self.row_names, self.columns, self.scaling, self.show_values]

    def load(self, spec: ChartSpec | None, table: Table) -> None:
        """Show the options ``spec`` has, as they are in it (None: none of them)."""
        heat = spec is not None and spec.family is ChartFamily.HEAT_MAP
        of_table = spec is not None and spec.variant is ChartVariant.HEAT_MAP
        grouped = spec is not None and of_table and has_replicates(spec, table)
        self._form.setRowVisible(self.row_names, of_table)
        self._form.setRowVisible(self.columns, grouped)
        self._form.setRowVisible(self.scaling, of_table)
        self._form.setRowVisible(self.show_values, heat)
        if spec is None or not heat:
            return
        look = spec.heat_map
        with QSignalBlocker(self.row_names):
            self.row_names.clear()
            for column in row_name_columns(table):
                self.row_names.addItem(column.name, column.id)
            self.row_names.addItem("Row numbers", ROW_NUMBERS)
            shown = row_name_column(table, spec)
            at = self.row_names.findData(shown.id if shown is not None else ROW_NUMBERS)
            self.row_names.setCurrentIndex(max(0, at))
        with QSignalBlocker(self.columns):
            self.columns.setCurrentIndex(int(look.every_replicate))
        with QSignalBlocker(self.scaling):
            self.scaling.setCurrentIndex(list(Scaling).index(look.scaling))
        with QSignalBlocker(self.show_values):
            self.show_values.setChecked(look.show_values)


def scale_icon(scale_id: str, reverse: bool = False) -> QIcon:
    """A strip with the colours of a scale, from low to high."""
    colors = table(scale_id, reverse)[None, :, :].copy()
    width = colors.shape[1]
    image = QImage(colors.data, width, 1, 3 * width, QImage.Format.Format_RGB888).copy()
    return QIcon(QPixmap.fromImage(image.scaled(SCALE_ICON)))


class ColorScaleOptions(QWidget):
    """The colour scale of a heat map, its direction and, if it is diverging, its middle."""

    changed = Signal(object)
    """The user changed an option: the new :class:`HeatMapSpec`."""
    problem_changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._heat = HeatMapSpec()
        form = form_layout()
        form.setContentsMargins(0, 0, 0, 0)
        self.setLayout(form)
        self._form = form
        self.scale = QComboBox()
        self.scale.setIconSize(SCALE_ICON)
        self.scale.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for scale in SCALES.values():
            kind = "two directions" if scale.diverging else "low to high"
            self.scale.addItem(scale_icon(scale.id), f"{scale.name} ({kind})", scale.id)
        self.scale.setToolTip(
            "Two directions: for values above and below a middle, such as z-scores"
        )
        self.reverse = QCheckBox("Re&verse")
        self.reverse.setToolTip("Give low values the colors of high ones")
        row = QHBoxLayout()
        row.addWidget(self.scale)
        row.addSpacing(SPACING)
        row.addWidget(self.reverse)
        row.addStretch(1)
        self.scale_label: QLabel = buddy_label("Color &scale", self.scale)
        form.addRow(self.scale_label, row)
        self.middle = QLineEdit()
        self.middle.setMaximumWidth(FIELD_WIDTH)
        self.middle.setToolTip("The value with the lightest color")
        self.middle_label: QLabel = buddy_label("&Middle", self.middle)
        form.addRow(self.middle_label, self.middle)
        self.error = error_label()
        self.error.setVisible(False)
        form.addRow("", self.error)
        self.scale.activated.connect(lambda _i: self._edit())
        self.reverse.toggled.connect(lambda _on: self._edit())
        self.middle.textEdited.connect(lambda _t: self._edit())

    @property
    def widgets(self) -> list[QWidget]:
        return [self.scale, self.reverse, self.middle]

    def load(self, heat: HeatMapSpec) -> None:
        self._heat = heat
        with QSignalBlocker(self.scale):
            self.scale.setCurrentIndex(max(0, self.scale.findData(heat.color_scale)))
        with QSignalBlocker(self.reverse):
            self.reverse.setChecked(heat.reverse_colors)
        with QSignalBlocker(self.middle):
            self.middle.setText(f"{heat.middle:.10g}")
        self._show(None)

    def _show(self, problem: str | None) -> None:
        self._form.setRowVisible(self.middle, self._heat.diverging)
        self.error.setText(problem or "")
        self._form.setRowVisible(self.error, problem is not None)
        self.problem_changed.emit(problem or "")

    def _edit(self) -> None:
        heat = replace(
            self._heat,
            color_scale=str(self.scale.currentData()),
            reverse_colors=self.reverse.isChecked(),
        )
        problem = None
        if heat.diverging:
            try:
                middle = float(self.middle.text().strip().replace(",", "."))
                if middle - middle != 0:
                    raise ValueError
                heat = replace(heat, middle=middle)
            except ValueError:
                problem = "Enter a number for the middle."
        self._heat = heat
        self._show(problem)
        if problem is None:
            self.changed.emit(heat)


__all__ = ("CellOptions", "ColorScaleOptions", "scale_icon")
