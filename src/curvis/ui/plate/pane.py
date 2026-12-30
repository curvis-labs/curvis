"""The left side of a tab whose table has a plate: *Plate* or *Table*, and with the plate
the fields of the selected wells under it. The pane shows and asks; the tab changes the plate
(:mod:`curvis.ui.plate.actions`)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QLinearGradient, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from curvis.data.plate import MAX_WELL_NAME, Plate, WellRole
from curvis.data.plate_fill import parse_reading, set_field
from curvis.ui.dialogs import SPACING, FeedbackLine, Severity, buddy_label, secondary_label
from curvis.ui.plate.colors import plate_colors
from curvis.ui.plate.view import LETTERS, PlateView, value_text
from curvis.ui.plate.widgets import Choice, UnitCombo
from curvis.ui.table.format import number_text
from curvis.ui.theme import grid_line

SEVERAL = "Several"
FROM_PLATE_NOTE = "Tinted cells come from the plate. Change them there."
NO_BLANK = (
    "There is no blank to subtract, so the table has no readings. "
    "Mark a well as Blank, or turn this off."
)
BAD_FACTOR = "Type the dilution factor as a number above 0, such as 10."
BAD_CONCENTRATION = "Type the concentration as a number, such as 250."
ROLES = (
    (WellRole.STANDARD, "&Standard"),
    (WellRole.SAMPLE, "Sa&mple"),
    (WellRole.CONTROL, "C&ontrol"),
    (WellRole.BLANK, "Blan&k"),
    (WellRole.EMPTY, "Empt&y"),
)
LAYOUT, READINGS = "layout", "readings"
PLATE, TABLE = "plate", "table"
LISTED = 6


def problem_text(plate: Plate) -> str:
    """Which wells are not in the table, or an empty text."""
    wells = [plate.well_name(i) for i in plate.problems]
    if not wells:
        return ""
    names = ", ".join(wells[:LISTED]) + (" and others" if len(wells) > LISTED else "")
    if len(wells) == 1:
        return f"1 well is not in the table: {names}. Give it what is missing."
    return f"{len(wells)} wells are not in the table: {names}. Give them what is missing."


def factor(text: str) -> float | None:
    """The dilution factor in ``text``, or None when it is not a number above 0."""
    value = parse_reading(text)
    return value if value is not None and value > 0 else None


def concentration(text: str) -> float | None:
    """The concentration in ``text``, or None when it is not a number of 0 or more."""
    value = parse_reading(text)
    return value if value is not None and value >= 0 else None


class _Swatch(QWidget):
    """The colour of a role, or the scale of the readings."""

    def __init__(self, role: WellRole | None, view: PlateView) -> None:
        super().__init__(view.parentWidget())
        self._role, self._view = role, view
        self.setFixedSize(QSize(16, 16) if role is not None else QSize(110, 12))

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        colors = plate_colors(self.palette())
        box = self.rect().adjusted(0, 0, -1, -1)
        if self._role is None:
            scale = QLinearGradient(box.topLeft(), box.topRight())
            for k in range(9):
                scale.setColorAt(k / 8, colors.reading(k / 8))
            painter.fillRect(box, scale)
        else:
            painter.fillRect(box, colors.fills[self._role])
            painter.setPen(colors.text)
            font = self.font()
            font.setBold(True)
            if font.pointSizeF() > 0:
                font.setPointSizeF(font.pointSizeF() * 0.75)
            painter.setFont(font)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, LETTERS.get(self._role, ""))
        painter.setPen(grid_line(self.palette()))
        painter.drawRect(box)
        painter.end()


class PlatePane(QWidget):
    plate_changed = Signal(object, str)
    """The plate as the user wants it, and what changed (for Undo)."""
    unit_requested = Signal(str)
    """Another concentration unit was chosen; empty for *Other…*."""
    message = Signal(str)
    selection_changed = Signal()
    switched = Signal()
    """The plate or the table is shown instead of the other."""
    menu_requested = Signal(QPoint)

    def __init__(self, plate: Plate, table_view: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.table_view = table_view
        self._note = ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_bar())
        self.stack = QStackedWidget(self)
        outer.addWidget(self.stack, 1)
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.view = PlateView(plate, page)
        column.addWidget(self.view, 1000)
        column.addWidget(self._build_strip(page))
        column.addStretch(1)
        self.stack.addWidget(page)
        self.stack.addWidget(table_view)

        self.side.chosen.connect(lambda v: self.show_plate(v == PLATE))
        self.coloring.chosen.connect(self._on_coloring)
        self.subtract.clicked.connect(self._on_subtract)
        self.view.selection_changed.connect(self._on_selection)
        self.view.reading_typed.connect(self._on_reading)
        self.view.refused.connect(self.message)
        self.view.menu_requested.connect(self.menu_requested)
        self.set_plate(plate)
        self._show_side()

    # --- parts ---------------------------------------------------------------------------

    def _build_bar(self) -> QWidget:
        bar = QWidget(self)
        row = QHBoxLayout(bar)
        row.setContentsMargins(SPACING, 6, SPACING, 6)
        row.setSpacing(SPACING)
        self.side = Choice("Show the plate or its table", ((PLATE, "Plate"), (TABLE, "Table")))
        self.side.set_value(PLATE)
        self.show_label = QLabel("Show")
        self.coloring = Choice(
            "Show the layout or the readings", ((LAYOUT, "Layout"), (READINGS, "Readings"))
        )
        self.coloring.set_value(LAYOUT)
        self.subtract = QCheckBox("Subtract the mean &blank")
        self.from_plate = secondary_label(FROM_PLATE_NOTE)
        self.from_plate.setWordWrap(False)
        for widget in (self.side, self.show_label, self.coloring):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(self.subtract)
        row.addWidget(self.from_plate)
        return bar

    def _build_strip(self, parent: QWidget) -> QWidget:
        strip = QWidget(parent)
        column = QVBoxLayout(strip)
        column.setContentsMargins(SPACING, SPACING, SPACING, SPACING)
        column.setSpacing(SPACING)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.selected = QLabel(strip)
        font = self.selected.font()
        font.setBold(True)
        self.selected.setFont(font)
        self.count = secondary_label("", strip)
        top.addWidget(self.selected)
        top.addSpacing(SPACING)
        top.addWidget(self.count)
        top.addStretch(1)
        self._legend: list[QWidget] = []
        for role in (WellRole.STANDARD, WellRole.SAMPLE, WellRole.CONTROL, WellRole.BLANK):
            label = QLabel(role.label, strip)
            self._legend += [_Swatch(role, self.view), label]
        self.low, self.high = QLabel(strip), QLabel(strip)
        self._scale: list[QWidget] = [self.low, _Swatch(None, self.view), self.high]
        for widget in (*self._legend, *self._scale):
            top.addWidget(widget)
        column.addLayout(top)

        self.roles = Choice("Role of the selected wells", [(r.value, t) for r, t in ROLES])
        self.roles.chosen.connect(lambda v: self.set_role(WellRole(v)))
        column.addWidget(self.roles)

        fields = QHBoxLayout()
        fields.setSpacing(SPACING)
        self.name = QLineEdit(strip)
        self.name.setMaxLength(MAX_WELL_NAME)
        self.concentration = QLineEdit(strip)
        self.unit = UnitCombo(self.view.plate.unit, strip)
        self.unit.setAccessibleName("Concentration unit")
        self.dilution = QLineEdit(strip)
        self.dilution.setToolTip("10 is 1 part of sample in 10 parts in total")
        for text, field, width in (
            ("&Name", self.name, 160),
            ("&Concentration", self.concentration, 90),
            ("&Dilution factor", self.dilution, 80),
        ):
            field.setMinimumWidth(60)
            field.setMaximumWidth(width)
            fields.addWidget(buddy_label(text, field, strip))
            fields.addWidget(field, 1)
            if field is self.concentration:
                fields.addWidget(self.unit)
        fields.addStretch(1)
        column.addLayout(fields)
        self.name.editingFinished.connect(self._commit_name)
        self.concentration.editingFinished.connect(self._commit_concentration)
        self.dilution.editingFinished.connect(self._commit_dilution)
        for field in (self.name, self.concentration, self.dilution):
            field.returnPressed.connect(self.view.setFocus)
        self.unit.picked.connect(self.unit_requested)
        self.unit.other_requested.connect(lambda: self.unit_requested.emit(""))
        self.warning, self.pasted = FeedbackLine(strip), FeedbackLine(strip)
        column.addWidget(self.warning)
        column.addWidget(self.pasted)
        return strip

    # --- what is shown -------------------------------------------------------------------

    @property
    def plate(self) -> Plate:
        return self.view.plate

    @property
    def plate_shown(self) -> bool:
        return self.stack.currentIndex() == 0

    @property
    def wells(self) -> list[int]:
        """The selected wells."""
        return self.view.block.wells(self.plate)

    @property
    def main_widget(self) -> QWidget:
        """The plate or the table, whichever is shown: it takes the keyboard."""
        return self.view if self.plate_shown else self.table_view

    def show_plate(self, on: bool) -> None:
        if on == self.plate_shown:
            return
        self.view.close_editor()
        self.stack.setCurrentIndex(0 if on else 1)
        self.side.set_value(PLATE if on else TABLE)
        self._show_side()
        self.main_widget.setFocus()
        self.switched.emit()

    def _show_side(self) -> None:
        on = self.plate_shown
        for widget in (self.show_label, self.coloring, self.subtract):
            widget.setVisible(on)
        self.from_plate.setVisible(not on)

    def show_readings(self, on: bool) -> None:
        """Colour the wells by reading, or by role."""
        self.coloring.set_value(READINGS if on else LAYOUT)
        self.view.show_readings(on)
        self._show_legend()

    def _on_coloring(self, value: str) -> None:
        self.show_readings(value == READINGS)
        self.selection_changed.emit()  # the menu says what is shown

    def set_plate(self, plate: Plate) -> None:
        if plate is not self.plate and plate.readings != self.plate.readings:
            self._note = ""  # what was pasted before is of no use any more
        self.view.set_plate(plate)
        blank = plate.blank
        mean = f" ({value_text(blank.mean, 6)})" if blank.n else ""
        self.subtract.setText(f"Subtract the mean &blank{mean}")
        self.subtract.setChecked(plate.subtract_blank)
        self.unit.set_unit(plate.unit)
        self._show_legend()
        warning = NO_BLANK if plate.lacks_blank else problem_text(plate)
        self.warning.show_message(warning, Severity.WARNING)
        self.warning.setVisible(bool(warning))
        self._show_note()
        self._show_fields()

    def set_note(self, text: str) -> None:
        """What was wrong with the pasted readings, until the readings change again."""
        self._note = text
        self._show_note()

    def _show_note(self) -> None:
        self.pasted.show_message(self._note, Severity.WARNING)
        self.pasted.setVisible(bool(self._note))

    def _show_legend(self) -> None:
        span = self.view.reading_range()
        by_reading = self.view.by_reading
        for widget in self._legend:
            widget.setVisible(not by_reading)
        for widget in self._scale:
            widget.setVisible(by_reading and span is not None)
        if span is not None:
            self.low.setText(value_text(span[0], 6))
            self.high.setText(value_text(span[1], 6))
        standard = self._legend[1]
        assert isinstance(standard, QLabel)
        standard.setText(f"Standard ({self.plate.unit})")

    def _show_fields(self) -> None:
        plate, wells = self.plate, self.wells
        n = len(wells)
        self.selected.setText(self.view.block.label(plate))
        self.count.setText(f"{n} wells" if n > 1 else "")
        held = [plate.wells[i] for i in wells]
        roles = {w.role for w in held}
        self.roles.set_value(next(iter(roles)).value if len(roles) == 1 else "")
        named = [w for w in held if w.role.is_named]
        dosed = [w for w in held if w.role.is_named or w.role is WellRole.STANDARD]
        self._fill(self.name, [w.name for w in named], bool(named), "")
        concentrations = [_shown(w.concentration) for w in dosed]
        unknown = "Unknown" if WellRole.STANDARD not in roles else ""
        self._fill(self.concentration, concentrations, bool(dosed), unknown)
        self._fill(self.dilution, [_shown(w.dilution) for w in named], bool(named), "")

    @staticmethod
    def _fill(field: QLineEdit, texts: Sequence[str], enabled: bool, empty: str) -> None:
        mixed = len(set(texts)) > 1
        field.setText("" if mixed or not texts else texts[0])
        field.setModified(False)
        field.setPlaceholderText(SEVERAL if mixed else empty if enabled else "")
        field.setEnabled(enabled)

    def _on_selection(self) -> None:
        self._show_fields()
        self.selection_changed.emit()

    # --- changes -------------------------------------------------------------------------

    def _change(self, field: str, value: str | float | None, summary: str) -> None:
        changes = set_field(self.plate, self.wells, field, value)
        if changes:
            self.plate_changed.emit(self.plate.with_wells(changes), summary)
        self._show_fields()

    @property
    def _label(self) -> str:
        return self.view.block.label(self.plate)

    def set_role(self, role: WellRole) -> None:
        self._change("role", role.value, f"Set {self._label} to {role.label}")

    def _commit_name(self) -> None:
        if self.name.isModified():
            self.name.setModified(False)
            self._change("name", self.name.text(), f"Name {self._label}")

    def _commit_concentration(self) -> None:
        self._commit_number(
            self.concentration, "concentration", concentration(self.concentration.text())
        )

    def _commit_dilution(self) -> None:
        self._commit_number(self.dilution, "dilution", factor(self.dilution.text()))

    def _commit_number(self, field: QLineEdit, what: str, value: float | None) -> None:
        if not field.isModified():
            return
        field.setModified(False)
        if value is None and field.text().strip():
            self.message.emit(BAD_FACTOR if what == "dilution" else BAD_CONCENTRATION)
            self._show_fields()
            return
        name = "dilution factor" if what == "dilution" else what
        self._change(what, value, f"Change the {name} of {self._label}")

    def _on_reading(self, well: int, value: object) -> None:
        assert value is None or isinstance(value, float)
        name = self.plate.well_name(well)
        self.plate_changed.emit(self.plate.with_readings({well: value}), f"Edit reading {name}")

    def _on_subtract(self, on: bool) -> None:
        summary = "Subtract the mean blank" if on else "Do not subtract the mean blank"
        self.plate_changed.emit(replace(self.plate, subtract_blank=on), summary)


def _shown(value: float | None) -> str:
    return "" if value is None else number_text(value)
