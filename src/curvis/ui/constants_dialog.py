"""The Constants dialog: add, edit and delete project and global constants.

Project constants are saved in the project and changed through undoable commands.
Global constants are saved in the settings and available in every project; a project
constant with the same name wins. Built-in constants are listed for reference.

A project constant can take its value from the results of an analysis (SPEC.md, Constants).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.anchored import UNAVAILABLE, AnchoredValue, ValueRef
from curvis.core import AddConstant, CommandError, Document, EditConstant, RemoveConstant
from curvis.core.constants import ProjectConstant
from curvis.formula import BUILTIN_CONSTANTS, constant_name_problem
from curvis.settings import Settings
from curvis.ui.dialogs import (
    SPACING,
    DialogSkeleton,
    EmptyState,
    Severity,
    buddy_label,
    form_layout,
    secondary_label,
    size_simple,
)
from curvis.ui.value_picker import ValueSource, value_button, value_shortcut

_ID = Qt.ItemDataRole.UserRole
NO_VALUE = "No value"
MAX_SUGGESTIONS = 100
TAKE_TIP = "Take the value from the results"
INFINITE = "This value is infinite, so it cannot be a constant."
UNCERTAINTY = "Its uncertainty is not carried into what is calculated with it."


class Scope(StrEnum):
    PROJECT = "project"
    GLOBAL = "global"


@dataclass
class ResultValues:
    """What a project constant can take its value from."""

    source: ValueSource
    problem: Callable[[str, str], str | None] = lambda _name, _analysis_id: None
    """Why the constant of a name cannot follow a result of an analysis (by id)."""

    def number(self, ref: ValueRef) -> float | None:
        """The number ``ref`` means now (None: there is none)."""
        found = self.source.look_up(ref).values[ref]
        return found.value if found is not None and math.isfinite(found.value) else None

    def suggested(self, ref: ValueRef) -> ProjectConstant:
        """A new constant that follows ``ref``, with a name that can be used: "Km_Control"."""
        words = re.sub(r"\W+", "_", self.source.label(ref)).strip("_") or "value"
        base = words if words[0].isalpha() else f"v_{words.lstrip('_')}"
        taken = {c.name for c in self.source.document.constants}
        name, n = base, 2
        while name in taken or constant_name_problem(name) or self.problem(name, ref.analysis_id):
            if n > MAX_SUGGESTIONS:  # it is a circle whatever the name; the dialog says so
                break
            name, n = f"{base}_{n}", n + 1
        return ProjectConstant(name, math.nan, link=ref)

    def shown(self, ref: ValueRef, missing: str) -> str:
        number = self.number(ref)
        return missing if number is None else f"{number:.6g}"


class ConstantEditor(QDialog):
    """Ask for a constant's name, value and unit. With ``values`` it can take its value from
    the results; typing a number ends that. ``new``: ``constant`` is a suggestion for one
    to add."""

    def __init__(
        self,
        title: str,
        constant: ProjectConstant | None = None,
        parent: QWidget | None = None,
        values: ResultValues | None = None,
        *,
        new: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.skeleton = DialogSkeleton(self, "Save" if constant and not new else "Add")
        self.name = QLineEdit(constant.name if constant else "")
        self.link = constant.link if constant else None
        """The result it takes its value from (None: the number typed)."""
        self._first_link, self._values = (None if new else self.link), values
        self.value = QLineEdit(repr(constant.value) if constant and not self.link else "")
        self.unit = QLineEdit(constant.unit if constant else "")
        self.unit.setPlaceholderText("Optional, e.g. 1/s")
        form = form_layout()
        form.addRow("&Name", self.name)
        self.value_button: QToolButton | None = None
        if values is None:
            form.addRow("&Value", self.value)
        else:
            self.value_button = value_button("Value", TAKE_TIP, values.source)
            self.value_button.clicked.connect(self.pick_value)
            value_shortcut(self.value, self.value_button)
            row = QHBoxLayout()
            row.setSpacing(SPACING // 2)
            row.addWidget(self.value, 1)
            row.addWidget(self.value_button)
            form.addRow(buddy_label("&Value", self.value), row)
        form.addRow("&Unit", self.unit)
        self.skeleton.body.addLayout(form)
        self.note = secondary_label()
        """Where the value comes from."""
        self.skeleton.body.addWidget(self.note)
        self.skeleton.body.addStretch(1)
        assert self.skeleton.ok_button is not None
        self.ok = self.skeleton.ok_button
        for edit in (self.name, self.value):
            edit.textChanged.connect(self._validate)
        self.value.textEdited.connect(lambda _text: self._set_link(None))
        self._set_link(self.link)
        if new:
            self.name.selectAll()

    def pick_value(self) -> None:
        """Ask which calculated value the constant takes."""
        assert self._values is not None
        start = AnchoredValue(self.link) if self.link is not None else None
        value = self._values.source.pick(start, for_text=False, infinite=INFINITE, parent=self)
        if value is not None:
            self._set_link(value.ref)
        self.value.setFocus()

    def _set_link(self, link: ValueRef | None) -> None:
        self.link = link
        if link is not None and self._values is not None:
            with QSignalBlocker(self.value):
                self.value.setText(self._values.shown(link, UNAVAILABLE))
            label = self._values.source.label(link)
            gone = self._values.number(link) is None
            how = "which the results do not have now" if gone else "at full precision"
            self.note.setText(f"Follows {label}, {how}. {UNCERTAINTY}")
        self.note.setVisible(link is not None)
        self._validate()
        size_simple(self)

    def constant(self) -> ProjectConstant:
        """What was entered."""
        value = self.number()
        return ProjectConstant(
            self.name.text().strip(),
            math.nan if value is None else value,
            self.unit.text().strip(),
            link=self.link,
        )

    def number(self) -> float | None:
        try:
            value = float(self.value.text().strip().replace(",", "."))
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    def _validate(self) -> None:
        name = self.name.text().strip()
        problem = constant_name_problem(name) if name else "Enter a name."
        if problem is None and self.link is not None:
            if self._values is not None and self.link != self._first_link:
                problem = self._values.problem(name, self.link.analysis_id)
        elif problem is None and self.number() is None:
            problem = "Enter a number for the value."
        self.skeleton.set_problem(problem)

    @property
    def problem(self) -> str:
        """Why Add or Save is disabled, or ""."""
        return self.skeleton.feedback.text()


class ConstantsDialog(QDialog):
    """Manage the constants of ``document`` (may be None) and the global ones in ``settings``.
    ``values`` are the results that project constants can take their value from."""

    def __init__(
        self,
        document: Document | None,
        settings: Settings,
        parent: QWidget | None = None,
        values: ResultValues | None = None,
    ) -> None:
        super().__init__(parent)
        self.values = values
        self.document = document
        self.settings = settings
        self.setWindowTitle("Constants")
        self.skeleton = DialogSkeleton(self, close_only=True)
        body = self.skeleton.body
        intro = QLabel(
            "Use constants in formulas by name, e.g. [Rate] * k_on. A project constant "
            "overrides a global one with the same name."
        )
        intro.setWordWrap(True)
        body.addWidget(intro)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setAccessibleName("Kind of constants")
        body.addWidget(self.tabs, 1)
        self.tables: dict[Scope, QTableWidget] = {}
        if document is not None:
            self.tabs.addTab(self._scope_page(Scope.PROJECT), "&Project")
        self.tabs.addTab(self._scope_page(Scope.GLOBAL), "&Global")
        self.tabs.addTab(self._builtin_page(), "&Built-in")
        self.error = self.skeleton.feedback  # why the last change was refused
        self.setMinimumSize(460, 340)
        self.resize(560, 420)
        self.refresh()

    # --- pages -----------------------------------------------------------------------------

    def _scope_page(self, scope: Scope) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(SPACING, SPACING, SPACING, SPACING)
        layout.setSpacing(SPACING)
        table = _constants_table("From" if scope is Scope.PROJECT else "")
        table.setAccessibleName(f"{scope.value.capitalize()} constants")
        table.itemDoubleClicked.connect(lambda *_: self._edit_selected(scope))
        self.tables[scope] = table
        layout.addWidget(table, 1)
        EmptyState(table, f"No {scope.value} constants yet. Click Add to make one.")
        buttons = QHBoxLayout()
        add = QPushButton("&Add…")
        edit = QPushButton("&Edit…")
        delete = QPushButton("&Delete")
        add.clicked.connect(lambda: self._add(scope))
        edit.clicked.connect(lambda: self._edit_selected(scope))
        delete.clicked.connect(lambda: self._delete_selected(scope))
        for button in (add, edit, delete):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        if scope is Scope.GLOBAL:
            layout.addWidget(
                secondary_label("Global constants are saved on this computer, for every project.")
            )
        return page

    def _builtin_page(self) -> QWidget:
        table = _constants_table("Description")
        table.setAccessibleName("Built-in constants")
        table.setRowCount(len(BUILTIN_CONSTANTS))
        for row, constant in enumerate(BUILTIN_CONSTANTS):
            values = (constant.name, f"{constant.value:.10g}", constant.unit, constant.description)
            for col, text in enumerate(values):
                table.setItem(row, col, QTableWidgetItem(text))
        table.resizeColumnsToContents()
        return table

    # --- reading ---------------------------------------------------------------------------

    def constants(self, scope: Scope) -> list[ProjectConstant]:
        if scope is Scope.PROJECT:
            return list(self.document.constants) if self.document is not None else []
        return self.settings.global_constants

    def refresh(self) -> None:
        for scope, table in self.tables.items():
            constants = self.constants(scope)
            table.setRowCount(len(constants))
            for row, constant in enumerate(constants):
                value, tip, place = self._value_texts(constant)
                texts = (constant.name, value, constant.unit, place)
                for col, text in enumerate(texts[: table.columnCount()]):
                    item = QTableWidgetItem(text)
                    item.setData(_ID, constant.id)
                    item.setToolTip(tip if col == 1 else place if col == 3 else "")
                    table.setItem(row, col, item)
            table.resizeColumnsToContents()

    def _value_texts(self, constant: ProjectConstant) -> tuple[str, str, str]:
        """The value of a constant, its tooltip and where it comes from."""
        if constant.link is None:
            return repr(constant.value), "", ""
        if self.values is None:
            return NO_VALUE, "", ""
        number = self.values.number(constant.link)
        tip = "The results do not have this value now." if number is None else repr(number)
        text = self.values.shown(constant.link, NO_VALUE)
        return text, tip, self.values.source.place(constant.link)

    # --- changing (public, so tests can call them directly) ----------------------------------

    def add(
        self, scope: Scope, name: str, value: float, unit: str = "", link: ValueRef | None = None
    ) -> bool:
        return self._apply(scope, None, ProjectConstant(name, value, unit, link=link))

    def edit(
        self,
        scope: Scope,
        constant_id: str,
        name: str,
        value: float,
        unit: str = "",
        link: ValueRef | None = None,
    ) -> bool:
        constant = ProjectConstant(name, value, unit, constant_id, link)
        return self._apply(scope, constant_id, constant)

    def delete(self, scope: Scope, constant_id: str) -> bool:
        if scope is Scope.PROJECT:
            assert self.document is not None
            return self._run(RemoveConstant(constant_id))
        self.settings.global_constants = [
            c for c in self.settings.global_constants if c.id != constant_id
        ]
        self.refresh()
        return True

    def _apply(self, scope: Scope, constant_id: str | None, constant: ProjectConstant) -> bool:
        if scope is Scope.PROJECT:
            assert self.document is not None
            if constant_id is None:
                return self._run(AddConstant(constant))
            return self._run(
                EditConstant(
                    constant_id, constant.name, constant.value, constant.unit, constant.link
                )
            )
        problem = constant_name_problem(constant.name)
        others = [c for c in self.settings.global_constants if c.id != constant_id]
        if problem is None and any(c.name == constant.name for c in others):
            problem = f"There is already a global constant called '{constant.name}'."
        if problem is not None:
            self.error.show_message(problem, Severity.ERROR)
            return False
        constants = self.settings.global_constants
        if constant_id is None:
            constants.append(constant)
        else:
            constants = [constant if c.id == constant_id else c for c in constants]
        self.settings.global_constants = constants
        self.error.clear()
        self.refresh()
        return True

    def _run(self, command: AddConstant | EditConstant | RemoveConstant) -> bool:
        assert self.document is not None
        try:
            self.document.execute(command)
        except CommandError as exc:
            self.error.show_message(str(exc), Severity.ERROR)
            return False
        self.error.clear()
        self.refresh()
        return True

    # --- buttons ---------------------------------------------------------------------------

    def _selected_id(self, scope: Scope) -> str | None:
        table = self.tables[scope]
        item = table.item(table.currentRow(), 0) if table.currentRow() >= 0 else None
        return None if item is None else str(item.data(_ID))

    def _add(self, scope: Scope) -> None:
        answer = self._ask(scope, "Add constant", None)
        if answer is not None:
            self._apply(scope, None, answer)

    def _edit_selected(self, scope: Scope) -> None:
        constant_id = self._selected_id(scope)
        if constant_id is None:
            return
        current = next(c for c in self.constants(scope) if c.id == constant_id)
        answer = self._ask(scope, "Edit constant", current)
        if answer is not None:
            self._apply(scope, constant_id, answer)

    def _delete_selected(self, scope: Scope) -> None:
        constant_id = self._selected_id(scope)
        if constant_id is not None:
            self.delete(scope, constant_id)

    def _ask(
        self, scope: Scope, title: str, constant: ProjectConstant | None
    ) -> ProjectConstant | None:
        values = self.values if scope is Scope.PROJECT else None
        editor = ConstantEditor(title, constant, self, values)
        try:
            accepted = editor.exec() == QDialog.DialogCode.Accepted
            return editor.constant() if accepted else None
        finally:
            editor.deleteLater()


def _constants_table(last: str = "") -> QTableWidget:
    headers = ["Name", "Value", "Unit"] + ([last] if last else [])
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    return table
