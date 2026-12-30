"""The dialogs of a plate: *Number samples*, *Dilution series*, *New plate*, *Save plate
layout*, *Manage plate layouts* and the concentration unit."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from curvis.charts.style import StyleLocation
from curvis.core.plate_commands import MAX_LAYOUT_NAME, layout_name_problem
from curvis.data.names import name_key
from curvis.data.plate import (
    DEFAULT_UNIT,
    MAX_WELL_NAME,
    PLATE_SIZES,
    Plate,
    PlateLayout,
    Well,
    converted,
    unit_ratio,
)
from curvis.data.plate_fill import Block, SeriesOf, dilution_series, number_samples
from curvis.ui.dialogs import (
    FIELD_WIDTH,
    INDENT,
    SECTION_SPACING,
    SPACING,
    DialogSkeleton,
    EmptyState,
    Severity,
    buddy_label,
    form_layout,
    secondary_label,
    size_simple,
)
from curvis.ui.plate.pane import BAD_FACTOR, concentration, factor
from curvis.ui.plate.widgets import Choice, Preview, UnitCombo, ask_with
from curvis.ui.table.format import number_text

SELECT_FIRST = "Select the wells on the plate first, then open this."
ENTER_NAME = "Enter a name."
MAX_UNIT = 20
PLACES = {StyleLocation.PROJECT: "This project", StyleLocation.SETTINGS: "All projects"}


@dataclass(frozen=True)
class KeptLayout:
    """A saved plate layout and where it is kept."""

    layout: PlateLayout
    place: StyleLocation

    @property
    def detail(self) -> str:
        return f"{len(self.layout.wells)} wells · {PLACES[self.place]}"


def _bold(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


def next_number(plate: Plate, block: Block, name: str) -> int:
    """The first free number for "``name`` 1", "``name`` 2", … outside the block."""
    inside = set(block.wells(plate))
    pattern = re.compile(re.escape(name.strip()) + r" (\d{1,6})", re.IGNORECASE)
    found = [
        int(m.group(1))
        for i, w in enumerate(plate.wells)
        if i not in inside and (m := pattern.fullmatch(w.name))
    ]
    return max(found, default=0) + 1


class _FillDialog(QDialog):
    """Fields at the left, the selected wells as they will be at the right."""

    def __init__(self, title: str, plate: Plate, block: Block, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.plate, self.block = plate, block
        self.changes: dict[int, Well] = {}
        self.skeleton = DialogSkeleton(self, "Fill")
        row = QHBoxLayout()
        row.setSpacing(SECTION_SPACING)
        self.left = QVBoxLayout()
        self.left.setSpacing(SPACING)
        row.addLayout(self.left)
        right = QVBoxLayout()
        right.setSpacing(SPACING)
        right.addWidget(_bold(f"Preview, {block.label(plate)}"))
        self.preview = Preview(plate, block)
        right.addWidget(self.preview, 1)
        row.addLayout(right, 1)
        self.skeleton.body.addLayout(row, 1)

    def _show(self, changes: dict[int, Well], problem: str | None, status: str = "") -> None:
        self.changes = changes
        self.preview.set_changes(changes)
        self.skeleton.set_problem(problem)
        if problem is None:
            self.skeleton.set_status(status)


class NumberSamplesDialog(_FillDialog):
    def __init__(self, plate: Plate, block: Block, parent: QWidget | None = None) -> None:
        super().__init__("Number samples", plate, block, parent)
        self.name_edit = QLineEdit("Sample")
        self.name_edit.setMaxLength(MAX_WELL_NAME - 8)
        self.first = QSpinBox()
        self.first.setRange(0, 999_999)
        self.first.setValue(next_number(plate, block, "Sample"))
        self.replicates = QSpinBox()
        self.replicates.setRange(1, max(block.width, block.height, 2))
        across = block.width > 1 or block.height == 1
        self.replicates.setValue(2 if block.n > 1 else 1)
        self.lie = Choice("Replicates lie", (("across", "&Across"), ("down", "D&own")))
        self.lie.set_value("across" if across else "down")
        self.go = Choice("Samples go", (("down", "Do&wn"), ("across", "A&cross")))
        self.go.set_value("down")
        self.dilution = QLineEdit("1")
        for field in (self.name_edit, self.first, self.replicates, self.dilution):
            field.setFixedWidth(FIELD_WIDTH)
        form = form_layout()
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        form.addRow(buddy_label("&First number", self.first), self.first)
        form.addRow(buddy_label("&Replicates", self.replicates), self.replicates)
        form.addRow(QLabel("Replicates lie"), self.lie)
        form.addRow(QLabel("Samples go"), self.go)
        form.addRow(buddy_label("&Dilution factor", self.dilution), self.dilution)
        self.left.addLayout(form)
        self.left.addStretch(1)
        self.name_edit.textChanged.connect(self._update)
        self.dilution.textChanged.connect(self._update)
        self.first.valueChanged.connect(self._update)
        self.replicates.valueChanged.connect(self._update)
        self.lie.chosen.connect(self._update)
        self.go.chosen.connect(self._update)
        self._update()
        size_simple(self)
        self.name_edit.selectAll()
        self.name_edit.setFocus()

    def _update(self, _value: object = None) -> None:
        name, dilution = self.name_edit.text().strip(), factor(self.dilution.text())
        if self.block.n == 1:
            self._show({}, SELECT_FIRST)
            return
        if not name:
            self._show({}, ENTER_NAME)
            return
        if dilution is None:
            self._show({}, BAD_FACTOR)
            return
        first, each = self.first.value(), self.replicates.value()
        changes = number_samples(
            self.plate,
            self.block,
            name,
            first,
            each,
            replicates_across=self.lie.value == "across",
            samples_down=self.go.value == "down",
            dilution=dilution,
        )
        if not changes:
            self._show({}, "The replicates do not fit in the selected wells.")
            return
        n = len(changes) // each
        status = f"{name} {first}" + (f" to {name} {first + n - 1}" if n > 1 else "")
        status += f", {each} replicates each." if each > 1 else ", without replicates."
        left = self.block.n - len(changes)
        if left:
            status += f" {left} well{'s stay as they are' if left > 1 else ' stays as it is'}."
        self._show(changes, None, status)


_SERIES = {
    SeriesOf.STANDARD: ("St&andard", "The standard curve of the plate."),
    SeriesOf.SAMPLE: (
        "Sa&mple",
        "One sample at falling concentrations (dose-response).",
    ),
    SeriesOf.DILUTED: ("Dil&uted sample", "One unknown sample, each step diluted further."),
}
_START = {SeriesOf.STANDARD: "1000", SeriesOf.SAMPLE: "1000", SeriesOf.DILUTED: "10"}


class DilutionSeriesDialog(_FillDialog):
    def __init__(self, plate: Plate, block: Block, parent: QWidget | None = None) -> None:
        super().__init__("Dilution series", plate, block, parent)
        self.of = Choice("What is diluted", [(k.value, v[0]) for k, v in _SERIES.items()])
        self.of.set_value(SeriesOf.STANDARD.value)
        self.about = secondary_label()
        self.about.setWordWrap(True)
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(MAX_WELL_NAME)
        self.start = QLineEdit(_START[SeriesOf.STANDARD])
        self.fold = QLineEdit("2")
        self.unit = QLabel(plate.unit)
        self.go = Choice("Steps go", (("down", "D&own"), ("across", "A&cross")))
        self.go.set_value("down" if block.height > 1 else "across")
        self.last_zero = QCheckBox("Last step is &0")
        self.last_zero.setChecked(True)
        for field in (self.name_edit, self.start):
            field.setFixedWidth(FIELD_WIDTH)
        self.fold.setFixedWidth(60)
        form = form_layout()
        self.start_label = buddy_label("&Top concentration", self.start)
        # The longest text it gets, so that the dialog does not change its width.
        self.start_label.setMinimumWidth(
            self.start_label.fontMetrics().horizontalAdvance("First dilution factor") + 4
        )
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        form.addRow(self.start_label, self._beside(self.start, self.unit))
        form.addRow(
            buddy_label("Dilute each &step", self.fold), self._beside(self.fold, QLabel("-fold"))
        )
        form.addRow(QLabel("Steps go"), self.go)
        self.left.addWidget(self.of)
        self.left.addWidget(self.about)
        self.left.addLayout(form)
        self.left.addWidget(self.last_zero)
        self.left.addStretch(1)
        self.of.chosen.connect(self._on_of)
        for edit in (self.name_edit, self.start, self.fold):
            edit.textChanged.connect(self._update)
        self.go.chosen.connect(self._update)
        self.last_zero.toggled.connect(self._update)
        self._on_of()
        size_simple(self)
        self.start.selectAll()
        self.start.setFocus()

    @staticmethod
    def _beside(field: QWidget, label: QLabel) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACING)
        row.addWidget(field)
        row.addWidget(label)
        row.addStretch(1)
        return row

    @property
    def series(self) -> SeriesOf:
        return SeriesOf(self.of.value)

    def set_series(self, of: SeriesOf) -> None:
        self.of.set_value(of.value)
        self._on_of()

    def _on_of(self, _value: object = None) -> None:
        of = self.series
        diluted = of is SeriesOf.DILUTED
        self.about.setText(_SERIES[of][1])
        self.start_label.setText("Firs&t dilution factor" if diluted else "&Top concentration")
        self.unit.setText("" if diluted else self.plate.unit)
        with QSignalBlocker(self.start), QSignalBlocker(self.last_zero):
            if not self.start.isModified():
                self.start.setText(_START[of])
            self.last_zero.setChecked(of is SeriesOf.STANDARD)
        self.last_zero.setEnabled(not diluted)
        self.name_edit.setEnabled(of is not SeriesOf.STANDARD)
        self._update()

    def _update(self, _value: object = None) -> None:
        of, down = self.series, self.go.value == "down"
        start, fold = concentration(self.start.text()), factor(self.fold.text())
        steps = self.block.height if down else self.block.width
        problem = None
        if self.block.n == 1:
            problem = SELECT_FIRST
        elif of is not SeriesOf.STANDARD and not self.name_edit.text().strip():
            problem = ENTER_NAME
        elif not start or fold is None or fold <= 1:
            top = "first dilution factor" if of is SeriesOf.DILUTED else "top value"
            problem = f"Enter a {top} above 0 and a dilution of more than 1-fold."
        elif steps == 1:
            way = "down" if down else "across"
            problem = f"The selected wells have only one step {way}."
        if problem is not None or not start or fold is None:
            self._show({}, problem)
            return
        changes = dilution_series(
            self.plate,
            self.block,
            of,
            start,
            fold,
            name=self.name_edit.text(),
            down=down,
            last_zero=self.last_zero.isChecked() and self.last_zero.isEnabled(),
        )
        each = self.block.n // steps
        with_replicates = f" with {each} replicates each" if each > 1 else ""
        self._show(changes, None, f"{steps} steps{with_replicates}.")


class NewPlateDialog(QDialog):
    """Size, name, unit and, optionally, a saved plate layout."""

    def __init__(
        self,
        name: str,
        taken: Sequence[str],
        layouts: Sequence[KeptLayout],
        ask_unit: Callable[[], str | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("New plate")
        self._taken = {name_key(t) for t in taken}
        self._layouts = layouts
        self.skeleton = DialogSkeleton(self, "Create")
        body = self.skeleton.body
        body.addWidget(_bold("Wells"))
        sizes = QHBoxLayout()
        sizes.setSpacing(SPACING)
        self._group = QButtonGroup(self)
        self.sizes: dict[int, QPushButton] = {}
        for wells in PLATE_SIZES:
            button = QPushButton(str(wells))
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setMinimumHeight(32)
            button.setAccessibleName(f"{wells} wells")
            self._group.addButton(button, wells)
            self.sizes[wells] = button
            sizes.addWidget(button, 1)
        self.sizes[96].setChecked(True)
        body.addLayout(sizes)
        self.name_edit = QLineEdit(name)
        self.unit = UnitCombo(DEFAULT_UNIT)
        self.unit.setMinimumWidth(FIELD_WIDTH)
        self.layout_combo = QComboBox()
        form = form_layout()
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        form.addRow(buddy_label("&Concentration unit", self.unit), self.unit)
        form.addRow(buddy_label("Plate &layout", self.layout_combo), self.layout_combo)
        body.addLayout(form)
        ask_with(self.unit, ask_unit)
        self._group.idClicked.connect(lambda _id: self._fill_layouts())
        self.layout_combo.currentIndexChanged.connect(self._on_layout)
        self.name_edit.textChanged.connect(self._check)
        self._fill_layouts()
        self._check()
        size_simple(self)
        self.sizes[96].setFocus()

    @property
    def wells(self) -> int:
        return self._group.checkedId()

    @property
    def name(self) -> str:
        return self.name_edit.text().strip()

    @property
    def chosen_layout(self) -> PlateLayout | None:
        data = self.layout_combo.currentData()
        return data if isinstance(data, PlateLayout) else None

    @property
    def plate(self) -> Plate:
        plate = Plate.of_size(self.wells, self.unit.unit)
        layout = self.chosen_layout
        return plate if layout is None else plate.with_layout(layout)

    def _fill_layouts(self) -> None:
        combo = self.layout_combo
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem("None")
            for kept in self._layouts:
                if len(kept.layout.wells) == self.wells:
                    combo.addItem(f"{kept.layout.name} · {PLACES[kept.place]}", kept.layout)
        combo.setEnabled(combo.count() > 1)
        combo.setToolTip("" if combo.count() > 1 else "No plate layout is saved for this size")
        self._on_layout()

    def _on_layout(self, _index: int = 0) -> None:
        layout = self.chosen_layout
        self.unit.setEnabled(layout is None)
        self.unit.setToolTip("" if layout is None else "The unit comes from the plate layout")
        if layout is not None:
            self.unit.set_unit(layout.unit)

    def _check(self, _text: str = "") -> None:
        if not self.name:
            self.skeleton.set_problem(ENTER_NAME)
        elif name_key(self.name) in self._taken:
            self.skeleton.set_problem(f"“{self.name}” is already used in this project.")
        else:
            self.skeleton.set_problem(None)
            self.skeleton.set_status("Paste the readings on the plate afterwards.")


class SavePlateLayoutDialog(QDialog):
    def __init__(
        self,
        name: str,
        taken: Mapping[StyleLocation, Sequence[str]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Save plate layout")
        self._taken = taken
        self.skeleton = DialogSkeleton(self, "Save")
        self.name_edit = QLineEdit(name)
        self.name_edit.setMaxLength(MAX_LAYOUT_NAME)
        self.project = QRadioButton("This &project")
        self.project.setChecked(True)
        self.settings = QRadioButton("&All projects")
        places = QVBoxLayout()
        places.setSpacing(SPACING)
        group = QButtonGroup(self)
        for button in (self.project, self.settings):
            group.addButton(button)
            places.addWidget(button)
        form = form_layout()
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        form.addRow(QLabel("Keep in"), places)
        self.skeleton.body.addLayout(form)
        hint = secondary_label(
            "Keeps the roles, names, concentrations and dilution factors, not the readings."
        )
        hint.setWordWrap(True)
        self.skeleton.body.addWidget(hint)
        self.name_edit.textChanged.connect(self._check)
        group.buttonToggled.connect(lambda *_: self._check())
        self._check()
        size_simple(self)
        self.name_edit.selectAll()
        self.name_edit.setFocus()

    @property
    def name(self) -> str:
        return " ".join(self.name_edit.text().split())

    @property
    def place(self) -> StyleLocation:
        return StyleLocation.PROJECT if self.project.isChecked() else StyleLocation.SETTINGS

    def _check(self, _text: str = "") -> None:
        ok = self.skeleton.ok_button
        assert ok is not None
        problem = layout_name_problem(self.name)
        self.skeleton.set_problem(problem)
        replaces = name_key(self.name) in {name_key(n) for n in self._taken[self.place]}
        ok.setText("Replace" if replaces and problem is None else "Save")
        if replaces and problem is None:
            self.skeleton.set_status(
                f"There is already a plate layout called “{self.name}”. Saving replaces it.",
                Severity.WARNING,
            )


class RenameDialog(QDialog):
    """A new name for a plate layout. ``problem`` says why a name cannot be used."""

    def __init__(
        self, name: str, problem: Callable[[str], str | None], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Rename plate layout")
        self._problem = problem
        self.skeleton = DialogSkeleton(self, "Rename")
        self.name_edit = QLineEdit(name)
        self.name_edit.setMaxLength(MAX_LAYOUT_NAME)
        form = form_layout()
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        self.skeleton.body.addLayout(form)
        self.name_edit.textChanged.connect(self._check)
        self._check()
        size_simple(self)
        self.name_edit.selectAll()
        self.name_edit.setFocus()

    @property
    def name(self) -> str:
        return " ".join(self.name_edit.text().split())

    def _check(self, _text: str = "") -> None:
        self.skeleton.set_problem(self._problem(self.name))


class ManagePlateLayoutsDialog(QDialog):
    """The saved plate layouts, to rename or delete. ``rename`` and ``delete`` do it."""

    def __init__(
        self,
        layouts: Callable[[], Sequence[KeptLayout]],
        rename: Callable[[KeptLayout], object],
        delete: Callable[[KeptLayout], object],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Manage plate layouts")
        self._layouts, self._rename, self._delete = layouts, rename, delete
        self._shown: list[KeptLayout] = []
        self.skeleton = DialogSkeleton(self, close_only=True)
        self.list = QListWidget()
        self.list.setAccessibleName("Plate layouts")
        self.empty = EmptyState(self.list, "There are no saved plate layouts yet.")
        self.skeleton.body.addWidget(self.list, 1)
        buttons = QHBoxLayout()
        buttons.setSpacing(SPACING)
        self.rename_button = QPushButton("&Rename…")
        self.delete_button = QPushButton("&Delete")
        for button in (self.rename_button, self.delete_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        buttons.addStretch(1)
        self.skeleton.body.addLayout(buttons)
        self.rename_button.clicked.connect(lambda: self._do(self._rename))
        self.delete_button.clicked.connect(lambda: self._do(self._delete))
        self.list.itemActivated.connect(lambda _item: self._do(self._rename))
        self.list.currentRowChanged.connect(self._check)
        self.refresh()
        size_simple(self)
        self.list.setFocus()

    def refresh(self) -> None:
        row = max(self.list.currentRow(), 0)
        self._shown = list(self._layouts())
        self.list.clear()
        self.list.addItems([f"{k.layout.name} · {k.detail}" for k in self._shown])
        self.list.setCurrentRow(min(row, len(self._shown) - 1))
        self._check()

    def _check(self, _row: int = 0) -> None:
        for button in (self.rename_button, self.delete_button):
            button.setEnabled(self.list.currentRow() >= 0)

    def _do(self, what: Callable[[KeptLayout], object]) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._shown):
            what(self._shown[row])
            self.refresh()


class ChangeUnitDialog(QDialog):
    """The plate has concentrations: convert the numbers, or change only the unit."""

    def __init__(self, plate: Plate, unit: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        old = plate.unit
        self.setWindowTitle(f"Change unit to {unit}")
        self.skeleton = DialogSkeleton(self, "Change")
        body = self.skeleton.body
        body.addWidget(QLabel(f"The plate already has concentrations in {old}."))
        ratio = unit_ratio(old, unit)
        example = max((w.concentration or 0.0 for w in plate.wells), default=0.0) or 1.0
        became = f"{number_text(example)} {old} becomes"
        self.convert = QRadioButton("&Convert the numbers")
        self.keep = QRadioButton("&Keep the numbers, change only the unit")
        if ratio is None:
            converts = f"{old} cannot be converted to {unit}."
        else:
            converts = f"{became} {number_text(converted(example, ratio))} {unit}"
        self.convert.setEnabled(ratio is not None)
        (self.keep if ratio is None else self.convert).setChecked(True)
        keeps = f"{became} {number_text(example)} {unit}"
        for button, text in ((self.convert, converts), (self.keep, keeps)):
            body.addWidget(button)
            row = QHBoxLayout()
            row.addSpacing(INDENT)
            row.addWidget(secondary_label(text), 1)
            body.addLayout(row)
        size_simple(self)
        (self.keep if ratio is None else self.convert).setFocus(Qt.FocusReason.OtherFocusReason)


class OtherUnitDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Other concentration unit")
        self.skeleton = DialogSkeleton(self, "Use unit")
        self.unit_edit = QLineEdit()
        self.unit_edit.setMaxLength(MAX_UNIT)
        self.unit_edit.setPlaceholderText("ng/well")
        form = form_layout()
        form.addRow(buddy_label("&Unit", self.unit_edit), self.unit_edit)
        self.skeleton.body.addLayout(form)
        self.unit_edit.textChanged.connect(self._check)
        self._check()
        size_simple(self)
        self.unit_edit.setFocus()

    @property
    def unit(self) -> str:
        return self.unit_edit.text().strip()

    def _check(self, _text: str = "") -> None:
        self.skeleton.set_problem(None if self.unit else "Enter a unit.")
