"""Dialogs for saved equations (user-defined curve fits).

- :class:`EquationDialog`: *Name*, the *Equation* (a problem is underlined and said in
  one sentence under the field; while it can be read, it is shown typeset under the
  field, as *About this analysis* shows it), which names are parameters and which are constants,
  each parameter's settings (display name, initial value as a number or a rule times a
  factor, fixed, limits) and *Keep in* this project or all projects. *Save* is OK.
  *Import…* fills it in from a ``.cvfit`` file and *Export…* writes it to one.
- :class:`PickEquationDialog`: picks one equation of a ``.cvfit`` file that holds
  several.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeyEvent, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.fit.user import (
    MAX_EQUATION_NAME,
    ParameterSetting,
    Rule,
    UserEquation,
    clean_name,
    equation_name_problem,
)
from curvis.formula import BUILTIN_VALUES, FormulaError
from curvis.formula.display import render_equation
from curvis.formula.equation import EXAMPLE, Equation, parse_equation
from curvis.ui.dialogs import (
    FIELD_WIDTH,
    DialogSkeleton,
    Severity,
    buddy_label,
    error_label,
    form_layout,
    secondary_label,
    size_simple,
)
from curvis.ui.equation_library import FIT_FILTER, Place

NUMBER = "A number"
"""The first choice of *Initial value*: the value typed."""
DIALOG_WIDTH = 520
"""The equation dialog opens this wide, for long equations and parameter names."""
TABLE_ROWS = 4
"""The parameter table is about this many rows high, then scrolls."""


def format_number(value: float) -> str:
    """``value`` as typed back into a field: short, exact enough to read back."""
    if math.isinf(value):
        return ""
    return f"{value:.10g}"


def read_number(text: str) -> float | None:
    """The number in ``text`` (a decimal comma is read too), or None."""
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None


def ask_export_path(parent: QWidget, name: str, folder: Path | None = None) -> Path | None:
    start = (folder or Path.home()) / f"{name}.cvfit"
    path, _ = QFileDialog.getSaveFileName(parent, "Export equation", str(start), FIT_FILTER)
    if not path:
        return None
    chosen = Path(path)
    return chosen if chosen.suffix else chosen.with_suffix(".cvfit")


def ask_import_path(parent: QWidget, folder: Path | None = None) -> Path | None:
    path, _ = QFileDialog.getOpenFileName(
        parent, "Import equations", str(folder or Path.home()), FIT_FILTER
    )
    return Path(path) if path else None


class EquationEdit(QPlainTextEdit):
    """The equation field: one paragraph that wraps; Enter does not add a line (it
    presses the default button), Tab moves on."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from curvis.ui.calculate_dialog import FormulaHighlighter

        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.highlighter = FormulaHighlighter(self.document(), self)
        lines = 3
        margins = self.contentsMargins()
        height = lines * self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin()
        self.setFixedHeight(int(height) + margins.top() + margins.bottom())

    def text(self) -> str:
        return " ".join(self.toPlainText().splitlines())

    def set_error(self, span: tuple[int, int] | None) -> None:
        if self.highlighter.error_span != span:
            self.highlighter.error_span = span
            self.highlighter.rehighlight()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.ignore()
            return
        super().keyPressEvent(event)


class ParameterEditor(QWidget):
    """The settings of one parameter: display name, initial value (a number or a rule
    times a factor), fixed, and limits."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = ""
        form = form_layout()
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("Same as in the equation")
        self.rule_combo = QComboBox()
        self.rule_combo.addItem(NUMBER, "")
        for rule in Rule:
            self.rule_combo.addItem(rule.label, rule.value)
        self.value_edit = QLineEdit()
        self.value_edit.setMaximumWidth(FIELD_WIDTH)
        self.value_label = buddy_label("&Value", self.value_edit)
        self.fixed_check = QCheckBox("Fi&xed at this value (not fitted)")
        self.lower_edit = QLineEdit()
        self.upper_edit = QLineEdit()
        for edit in (self.lower_edit, self.upper_edit):
            edit.setMaximumWidth(FIELD_WIDTH)
            edit.setPlaceholderText("None")
        form.addRow(buddy_label("Shown a&s", self.label_edit), self.label_edit)
        form.addRow(buddy_label("&Initial value", self.rule_combo), self.rule_combo)
        form.addRow(self.value_label, self.value_edit)
        form.addRow(self.fixed_check)
        form.addRow(buddy_label("&Lower limit", self.lower_edit), self.lower_edit)
        form.addRow(buddy_label("U&pper limit", self.upper_edit), self.upper_edit)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        for edit in (self.label_edit, self.value_edit, self.lower_edit, self.upper_edit):
            edit.textChanged.connect(self._on_changed)
        self.rule_combo.currentIndexChanged.connect(self._on_changed)
        self.fixed_check.toggled.connect(self._on_changed)
        self._update_enabled()

    def set_setting(self, setting: ParameterSetting) -> None:
        self._name = setting.name
        widgets = (
            self.label_edit,
            self.rule_combo,
            self.value_edit,
            self.fixed_check,
            self.lower_edit,
            self.upper_edit,
        )
        blockers = [QSignalBlocker(w) for w in widgets]
        self.label_edit.setText(setting.label)
        fixed = setting.fixed is not None
        rule = setting.rule.value if setting.rule is not None and not fixed else ""
        self.rule_combo.setCurrentIndex(max(0, self.rule_combo.findData(rule)))
        if fixed:
            assert setting.fixed is not None
            value = setting.fixed
        elif setting.rule is not None:
            value = setting.factor
        else:
            value = setting.value
        self.value_edit.setText(format_number(value))
        self.fixed_check.setChecked(fixed)
        self.lower_edit.setText(format_number(setting.lower))
        self.upper_edit.setText(format_number(setting.upper))
        del blockers
        self._update_enabled()

    def _limit(self, edit: QLineEdit, default: float) -> float:
        text = edit.text().strip()
        if not text:
            return default
        number = read_number(text)
        return math.nan if number is None else number

    def setting(self) -> ParameterSetting:
        """The settings shown; a number that cannot be read is NaN (a problem)."""
        value = read_number(self.value_edit.text())
        number = math.nan if value is None else value
        fixed = self.fixed_check.isChecked()
        rule_value = self.rule_combo.currentData()
        rule = Rule(rule_value) if rule_value and not fixed else None
        return ParameterSetting(
            self._name,
            self.label_edit.text().strip(),
            value=number if rule is None else 1.0,
            rule=rule,
            factor=number if rule is not None else 1.0,
            fixed=number if fixed else None,
            lower=self._limit(self.lower_edit, -math.inf),
            upper=self._limit(self.upper_edit, math.inf),
        )

    def _update_enabled(self) -> None:
        fixed = self.fixed_check.isChecked()
        self.rule_combo.setEnabled(not fixed)
        for edit in (self.lower_edit, self.upper_edit):
            edit.setEnabled(not fixed)
        rule = bool(self.rule_combo.currentData()) and not fixed
        self.value_label.setText("Ti&mes" if rule else "&Value")
        self.value_edit.setAccessibleName("Factor" if rule else "Value")

    def _on_changed(self) -> None:
        self._update_enabled()
        self.changed.emit()


def limits_text(s: ParameterSetting) -> str:
    if s.fixed is not None:
        return ""
    low, high = s.lower, s.upper
    if math.isinf(low) and math.isinf(high):
        return "None"
    if math.isinf(high):
        return f"≥ {format_number(low)}"
    if math.isinf(low):
        return f"≤ {format_number(high)}"
    return f"{format_number(low)} to {format_number(high)}"


def _in_sentence(label: str) -> str:
    """A rule's label inside a sentence: "Smallest Y" reads "smallest Y"; X and Y stay."""
    first = label.split(" ", 1)[0]
    return label if first in ("X", "Y") else label[0].lower() + label[1:]


def initial_text(s: ParameterSetting, *, in_sentence: bool = False) -> str:
    """The initial value of ``s`` as the parameter table shows it, or lower case inside a
    sentence."""
    if s.fixed is not None:
        return f"{'fixed' if in_sentence else 'Fixed'} at {format_number(s.fixed)}"
    if s.rule is not None:
        label = s.rule.label
        if s.factor != 1:
            return f"{format_number(s.factor)} × {_in_sentence(label)}"
        return _in_sentence(label) if in_sentence else label
    return format_number(s.value)


class EquationDialog(QDialog):
    """Type or change an equation and its parameters, and choose where it is kept.

    ``constants`` are the project's and global constants by name (built-in ones are
    added). ``manage_constants`` opens the Constants dialog and returns the constants as
    they are afterwards; without it there is no *Constants…* button. ``taken`` gives the
    names already used in each place; a name used there asks to replace it (OK reads
    *Replace*), unless it is the equation being edited.
    """

    def __init__(
        self,
        equation: UserEquation | None,
        constants: Mapping[str, float],
        taken: Mapping[Place, Sequence[str]],
        *,
        place: Place = Place.PROJECT,
        settings_allowed: bool = True,
        folder: Path | None = None,
        manage_constants: Callable[[], Mapping[str, float]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._manage_constants = manage_constants
        self.managed_constants: dict[str, float] | None = None
        """The constants as the Constants dialog left them, once it was opened."""
        self.setWindowTitle("Edit equation" if equation is not None else "New equation")
        self.folder = folder
        """The folder *Import…* and *Export…* open in (the last one used)."""
        self.exec_dialog: Callable[[QDialog], int] = lambda dialog: dialog.exec()
        """Runs the dialogs this one opens (tests replace it)."""
        self._original = equation
        self._constants = {**constants, **BUILTIN_VALUES}
        self._taken = taken
        self._place = place
        self._settings: dict[str, ParameterSetting] = (
            {s.name: s for s in equation.parameters} if equation is not None else {}
        )
        self._parsed: Equation | None = None
        self._current = ""
        self.skeleton = DialogSkeleton(self, "Save")
        body = self.skeleton.body

        form = form_layout()
        self.name_edit = QLineEdit(equation.name if equation is not None else "")
        self.name_edit.setMaxLength(MAX_EQUATION_NAME)
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        self.equation_edit = EquationEdit()
        self.equation_edit.setPlaceholderText(f"For example {EXAMPLE}")
        if equation is not None:
            self.equation_edit.setPlainText(equation.equation)
        self.equation_label = buddy_label("&Equation", self.equation_edit)
        form.addRow(self.equation_label, self.equation_edit)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        self.preview.setWordWrap(True)
        self.preview.setAccessibleName("Preview of the equation")
        font = self.preview.font()
        font.setPointSizeF(font.pointSizeF() + 1)
        self.preview.setFont(font)
        form.addRow("", self.preview)
        self.equation_error = error_label()
        self.equation_error.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow("", self.equation_error)
        self.names = secondary_label()
        self.names.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow("", self.names)
        body.addLayout(form)

        box = QGroupBox("Parameters")
        box_layout = QVBoxLayout(box)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Parameter", "Initial value", "Limits"])
        self.table.setAccessibleName("Parameters")
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        row_height = self.table.verticalHeader().defaultSectionSize()
        self.table.setMinimumHeight(header.sizeHint().height() + TABLE_ROWS * row_height + 4)
        self.parameter = ParameterEditor()
        box_layout.addWidget(self.table)
        box_layout.addWidget(self.parameter)
        body.addWidget(box, 1)

        self.project = QRadioButton("&This project")
        self.project.setToolTip("Saved in the project file, so it travels with the project")
        self.settings = QRadioButton("All pro&jects (Settings)")
        self.settings.setToolTip("Kept in the Settings, like saved styles")
        self.settings.setEnabled(settings_allowed)
        group = QButtonGroup(self)
        places = QVBoxLayout()
        for button in (self.project, self.settings):
            group.addButton(button)
            places.addWidget(button)
        chosen = self.settings if place is Place.SETTINGS and settings_allowed else self.project
        chosen.setChecked(True)
        keep = form_layout()
        keep.addRow(QLabel("Keep in"), places)
        body.addLayout(keep)
        self.import_button = QPushButton("Imp&ort…")
        self.import_button.setToolTip("Fill in an equation from a .cvfit file")
        self.export_button = QPushButton("Expo&rt…")
        self.export_button.setToolTip("Save this equation to a .cvfit file to share it")
        self.skeleton.add_secondary(self.import_button)
        self.skeleton.add_secondary(self.export_button)
        self.constants_button = QPushButton("&Constants…")
        self.constants_button.setToolTip("Add or change the constants an equation can use")
        self.constants_button.setVisible(manage_constants is not None)
        self.skeleton.add_secondary(self.constants_button)
        self.constants_button.clicked.connect(self.manage_constants)
        self.import_button.clicked.connect(self.import_equation)
        self.export_button.clicked.connect(self.export_equation)

        self.name_edit.textChanged.connect(lambda _t: self._check())
        self.equation_edit.textChanged.connect(self._on_equation_changed)
        self.table.currentCellChanged.connect(lambda row, *_: self._show_parameter(row))
        self.parameter.changed.connect(self._on_parameter_changed)
        group.buttonToggled.connect(lambda *_: self._check())
        self._on_equation_changed()
        size_simple(self)
        self.resize(max(self.width(), DIALOG_WIDTH), self.height())
        self._fit_height()
        (self.equation_edit if equation is not None else self.name_edit).setFocus()

    # --- state ---------------------------------------------------------------------------

    @property
    def name(self) -> str:
        return clean_name(self.name_edit.text())

    @property
    def place(self) -> Place:
        return Place.PROJECT if self.project.isChecked() else Place.SETTINGS

    def parameter_names(self) -> tuple[str, ...]:
        return self._parsed.parameters if self._parsed is not None else ()

    def setting(self, name: str) -> ParameterSetting:
        return self._settings.get(name) or ParameterSetting(name)

    def select_parameter(self, name: str) -> None:
        self.table.setCurrentCell(self.parameter_names().index(name), 0)

    def equation(self) -> UserEquation:
        """The equation as set up, with one setting per parameter."""
        settings = tuple(self.setting(p) for p in self.parameter_names())
        text = self.equation_edit.text().strip()
        if self._original is not None:
            return replace(self._original, name=self.name, equation=text, parameters=settings)
        return UserEquation(self.name, text, settings)

    @property
    def _in_place(self) -> bool:
        """Whether the equation being edited stays where it is kept."""
        return self._original is not None and self.place is self._place

    def _clash(self) -> str | None:
        """The name of another equation kept in the chosen place with this name."""
        key = self.name.casefold()
        names = list(self._taken.get(self.place, ()))
        if self._in_place and self._original is not None:
            own = clean_name(self._original.name).casefold()
            names = [n for n in names if clean_name(n).casefold() != own]
        return next((n for n in names if clean_name(n).casefold() == key), None)

    @property
    def replaces(self) -> bool:
        """Whether saving replaces another equation kept there under that name."""
        return not self._in_place and self._clash() is not None

    def manage_constants(self) -> None:
        """*Constants…*: open the Constants dialog, then read the equation again, since a
        name may have become a constant or a parameter."""
        if self._manage_constants is None:
            return
        self.managed_constants = dict(self._manage_constants())
        self._constants = {**self.managed_constants, **BUILTIN_VALUES}
        self._on_equation_changed()

    # --- import and export ---------------------------------------------------------------

    def set_equation(self, equation: UserEquation) -> None:
        """Fill in the name, the equation and its parameters' settings."""
        self._settings = {s.name: s for s in equation.parameters}
        self.name_edit.setText(equation.name)
        self.equation_edit.setPlainText(equation.equation)

    def import_equation(self) -> bool:
        """*Import…*: fill in an equation from a ``.cvfit`` file (one picked from the
        file's list when it holds several). Saving keeps it as usual."""
        from curvis.analysis.fit.user import read_fit_file

        path = ask_import_path(self, self.folder)
        if path is None:
            return False
        self.folder = path.parent
        try:
            found = read_fit_file(path.read_text(encoding="utf-8"))
        except OSError as exc:
            self.skeleton.set_status(
                f"'{path.name}' could not be read: {exc.strerror or exc}.", Severity.ERROR
            )
            return False
        except ValueError as exc:
            self.skeleton.set_status(f"'{path.name}' could not be imported. {exc}", Severity.ERROR)
            return False
        chosen = found[0]
        if len(found) > 1:
            picker = PickEquationDialog(found, path.name, parent=self)
            try:
                if not self.exec_dialog(picker):
                    return False
                chosen = picker.picked()
            finally:
                picker.deleteLater()
        self.set_equation(chosen)
        if not self.skeleton.feedback.text():
            self.skeleton.set_status(f"Filled in from {path.name}.")
        return True

    def export_equation(self) -> bool:
        """*Export…*: write the equation as it is now to a ``.cvfit`` file."""
        from curvis.ui.equation_library import EquationLibrary

        if self._parsed is None:
            self.skeleton.set_status("Type an equation that can be read first.", Severity.ERROR)
            return False
        equation = self.equation()
        path = ask_export_path(self, equation.name or "Equation", self.folder)
        if path is None:
            return False
        self.folder = path.parent
        try:
            EquationLibrary.export_file([equation], path)
        except OSError as exc:
            self.skeleton.set_status(
                f"The equation could not be exported: {exc.strerror or exc}.", Severity.ERROR
            )
            return False
        self.skeleton.set_status(f"Exported to {path.name}.")
        return True

    # --- reacting ------------------------------------------------------------------------

    def _on_equation_changed(self) -> None:
        text = self.equation_edit.text()
        try:
            parsed = parse_equation(text, list(self._constants))
        except FormulaError as exc:
            self._parsed = None
            self.preview.setText("")
            self.equation_edit.set_error((exc.start, exc.end) if text.strip() else None)
            self.equation_error.setText(f"{exc}." if text.strip() else "")
            self.names.setText("")
        else:
            self._parsed = parsed
            self.preview.setText(render_equation(parsed.display))
            self.equation_edit.set_error(None)
            self.equation_error.setText("")
            self.names.setText(self._names_text(parsed))
        self.preview.setVisible(bool(self.preview.text()))
        self.equation_error.setVisible(bool(self.equation_error.text()))
        self.export_button.setEnabled(self._parsed is not None)
        self.names.setVisible(bool(self.names.text()))
        self._fill_table()
        self._check()
        self._fit_height()

    def _fit_height(self) -> None:
        """Keep room for every line: the preview, the error and the names come and go
        as the equation is typed, and wrap at the dialog's width."""
        layout = self.layout()
        if layout is None:
            return
        layout.activate()
        if layout.hasHeightForWidth():
            needed = layout.totalHeightForWidth(self.width())
        else:
            needed = layout.totalMinimumSize().height()
        needed = max(needed, layout.totalMinimumSize().height())
        if self.minimumHeight() != needed:
            self.setMinimumHeight(needed)
        if self.height() < needed:
            self.resize(self.width(), needed)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._fit_height()

    def _names_text(self, parsed: Equation) -> str:
        parts = [f"Parameters: {', '.join(parsed.parameters)}"]
        if parsed.constants:
            values = ", ".join(f"{c} = {self._constants[c]:.6g}" for c in parsed.constants)
            parts.append(f"Constants: {values}")
        return ". ".join(parts) + "."

    def _fill_table(self) -> None:
        names = self.parameter_names()
        current = self.table.currentRow()
        shown = (
            self.table.item(current, 0).data(Qt.ItemDataRole.UserRole)  # type: ignore[union-attr]
            if 0 <= current < self.table.rowCount()
            else None
        )
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(names))
            for row, name in enumerate(names):
                self._set_row(row, self.setting(name))
        self.parameter.setEnabled(bool(names))
        if names:
            row = names.index(shown) if shown in names else 0
            self.table.setCurrentCell(row, 0)
            self._show_parameter(row)
        else:
            self.parameter.set_setting(ParameterSetting(""))

    def _set_row(self, row: int, s: ParameterSetting) -> None:
        name = s.name if not s.label.strip() else f"{s.name} ({s.label.strip()})"
        for column, text in enumerate((name, initial_text(s), limits_text(s))):
            item = QTableWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, s.name)
            self.table.setItem(row, column, item)

    def _show_parameter(self, row: int) -> None:
        names = self.parameter_names()
        if 0 <= row < len(names):
            self._current = names[row]
            self.parameter.set_setting(self.setting(names[row]))

    def _on_parameter_changed(self) -> None:
        if not self._current:
            return
        setting = self.parameter.setting()
        self._settings[self._current] = setting
        names = self.parameter_names()
        if self._current in names:
            self._set_row(names.index(self._current), setting)
        self._check()

    def _check(self) -> None:
        ok = self.skeleton.ok_button
        assert ok is not None
        ok.setText("Save")
        problem = equation_name_problem(self.name)
        if problem is not None:
            self.skeleton.set_problem(problem)
            return
        if self._parsed is None:
            if not self.equation_edit.text().strip():
                self.skeleton.set_problem(f"Type the equation, for example {EXAMPLE}.")
            else:
                self.skeleton.set_problem(self.equation_error.text(), shown_in=self.equation_error)
            return
        for name in self._parsed.parameters:
            problem = self.setting(name).problem()
            if problem is not None:
                self.skeleton.set_problem(problem)
                return
        if all(self.setting(n).fixed is not None for n in self._parsed.parameters):
            self.skeleton.set_problem("Leave at least one parameter free to fit.")
            return
        clash = self._clash()
        if self._in_place and clash is not None:
            self.skeleton.set_problem(f"There is already an equation called “{clash}”.")
            return
        self.skeleton.set_problem(None)
        if self.replaces:
            self.skeleton.set_status(
                f"An equation called “{self.name}” is kept in {self.place.label}. "
                "Saving replaces it.",
                Severity.WARNING,
            )
            ok.setText("Replace")


class PickEquationDialog(QDialog):
    """Pick one of the equations of a ``.cvfit`` file."""

    def __init__(
        self, equations: Sequence[UserEquation], file_name: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import equation")
        self._equations = list(equations)
        self.skeleton = DialogSkeleton(self, "Import")
        self.list = QListWidget()
        self.list.setAccessibleName("Equations in the file")
        for equation in self._equations:
            item = QListWidgetItem(equation.name)
            item.setToolTip(equation.equation)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        label = buddy_label(f"&Equations in {file_name}", self.list)
        self.skeleton.body.addWidget(label)
        self.skeleton.body.addWidget(self.list, 1)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        size_simple(self)
        self.list.setFocus()

    def picked(self) -> UserEquation:
        return self._equations[max(0, self.list.currentRow())]
