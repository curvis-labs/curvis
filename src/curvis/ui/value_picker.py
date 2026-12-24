"""Picking a calculated value (SPEC.md, Graphs: anchored values).

:class:`ValueSource` is what a field needs to offer them: the analyses of the project with
their results. Its :meth:`~ValueSource.pick` opens :class:`ValuePicker`, which shows the
results of one analysis as the Results panel does; the user clicks a number. For a text the
dialog also asks how to write the number.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from PySide6.QtCore import QModelIndex, QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.anchored import (
    AS_IN_RESULTS,
    MAX_DIGITS,
    AnchoredValue,
    Found,
    LookedUp,
    Names,
    NumberStyle,
    ValueFormat,
    ValueRef,
    find,
    label_of,
    look_up,
    place_of,
    ref_at,
    written,
)
from curvis.analysis.base import analysis_labels
from curvis.analysis.result import DEFAULT_P_DISPLAY, Kind, PDisplay, Result, grids
from curvis.charts.spec import Annotation
from curvis.core import Document
from curvis.ui.dialogs import (
    SPACING,
    DialogSkeleton,
    buddy_label,
    form_layout,
    secondary_label,
    size_simple,
)
from curvis.ui.results_panel import ResultGrid
from curvis.ui.toolbar_icons import toolbar_icon

VALUE_KEYS = "Ctrl+Shift+V"
NO_RESULTS = "This analysis has no results now."
NOTHING_PICKED = "Click a number in the results."
NOT_ON_AXIS = "This value is infinite, so it has no place on an axis."
NONE_YET = "Analyze the data first: there are no calculated values yet"
RESULTS_SIZE = (460, 260)
"""Smallest width and height of the results, in pixels."""


class ValuePicker(QDialog):
    """Pick a number in the results of an analysis. ``for_text``: it goes in a text, so the
    dialog asks how to write it; else it stands for a number, which has to be finite
    (``infinite`` says why). ``start`` is the value shown first."""

    def __init__(
        self,
        source: ValueSource,
        *,
        for_text: bool = True,
        infinite: str = NOT_ON_AXIS,
        start: AnchoredValue | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Insert calculated value")
        self._source, self._for_text, self._infinite = source, for_text, infinite
        self._ref: ValueRef | None = None
        self.grids: list[ResultGrid] = []
        """The result tables of the analysis chosen, in order."""
        self._columns: list[list[int]] = []
        self.skeleton = DialogSkeleton(self, "Insert")
        self.analysis = QComboBox()
        for analysis_id, label in source.analyses():
            self.analysis.addItem(label, analysis_id)
        top = QHBoxLayout()
        top.addWidget(buddy_label("&Analysis", self.analysis))
        top.addWidget(self.analysis, 1)
        self.skeleton.body.addLayout(top)
        self.scroll_area = QScrollArea()
        self.scroll_area.setAccessibleName("Results")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.StyledPanel)
        self.scroll_area.setMinimumSize(*RESULTS_SIZE)
        self.scroll_area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.skeleton.body.addWidget(self.scroll_area, 1)
        self.style_combo = QComboBox()
        for style in NumberStyle:
            self.style_combo.addItem(style.label, style)
        self.digits = QSpinBox()
        self.digits.setRange(1, MAX_DIGITS)
        self.digits.setAccessibleName("Number of digits")
        self.preview = secondary_label()
        self.preview.setWordWrap(False)
        if for_text:
            form = form_layout()
            row = QHBoxLayout()
            row.setSpacing(SPACING)
            row.addWidget(self.style_combo)
            row.addWidget(self.digits)
            row.addStretch(1)
            form.addRow(buddy_label("&Show as", self.style_combo), row)
            form.addRow("In the text", self.preview)
            self.skeleton.body.addLayout(form)
        else:
            self.skeleton.body.addWidget(self.preview)
            for unused in (self.style_combo, self.digits):
                unused.setParent(self)
                unused.hide()
        form_now = start.format if start is not None else AS_IN_RESULTS
        self.style_combo.setCurrentIndex(self.style_combo.findData(form_now.style))
        self.digits.setValue(form_now.digits)
        if start is not None:
            self.analysis.setCurrentIndex(max(0, self.analysis.findData(start.ref.analysis_id)))
        self.analysis.currentIndexChanged.connect(lambda _i: self._show_results())
        self.style_combo.currentIndexChanged.connect(lambda _i: self._update())
        self.digits.valueChanged.connect(lambda _v: self._update())
        self._show_results(start.ref if start is not None else None)
        size_simple(self)
        if self.grids:
            (self._picked_grid() or self.grids[0]).setFocus()

    # --- the results ---------------------------------------------------------------------

    @property
    def analysis_id(self) -> str:
        return str(self.analysis.currentData() or "")

    def _picked_grid(self) -> ResultGrid | None:
        return next((g for g in self.grids if g.selectionModel().hasSelection()), None)

    def _show_results(self, start: ValueRef | None = None) -> None:
        """Show the results of the analysis chosen, with the number ``start`` means picked
        (else the first one)."""
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setSpacing(SPACING // 2)
        self.grids = []
        result = self._source.results.get(self.analysis_id)
        self._columns = _grid_columns(result) if result is not None else []
        if result is None:
            layout.addWidget(secondary_label(NO_RESULTS))
        else:
            for i, section in enumerate(grids(result, self._source.p_display)):
                if i:
                    layout.addSpacing(SPACING)
                heading = QLabel(section.title or result.method)
                font = heading.font()
                font.setBold(True)
                heading.setFont(font)
                layout.addWidget(heading)
                grid = ResultGrid(section)
                grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
                grid.setTabKeyNavigation(False)  # Tab goes on to the next table
                grid.selectionModel().selectionChanged.connect(
                    lambda _new, _old, grid=grid: self._on_selected(grid)
                )
                grid.doubleClicked.connect(self._on_double_click)
                layout.addWidget(grid)
                self.grids.append(grid)
        layout.addStretch(1)
        self.scroll_area.setWidget(content)  # deletes the old one
        self._ref = None
        place = self._place(start, result) or self._first(result)
        if place is None:
            self._update()
        else:
            self.pick_cell(*place)

    def _place(self, ref: ValueRef | None, result: Result | None) -> tuple[int, int, int] | None:
        if ref is None or result is None or ref.analysis_id != self.analysis_id:
            return None
        return place_of(ref, result, self._names())

    def _first(self, result: Result | None) -> tuple[int, int, int] | None:
        if result is None:
            return None
        for section, grid in enumerate(self.grids):
            model = grid.model()
            for row in range(model.rowCount()):
                for column in range(len(self._columns[section])):
                    if self._ref_at(result, section, row, column) is not None:
                        return section, row, column
        return None

    def _names(self) -> Names:
        return self._source.document.names_in(self.analysis_id) or Names()

    def _ref_at(self, result: Result, section: int, row: int, column: int) -> ValueRef | None:
        return ref_at(self.analysis_id, result, self._names(), section, row, column)

    def pick_cell(self, section: int, row: int, column: int) -> None:
        """Select a cell; ``column`` counts the columns without the stars."""
        grid = self.grids[section]
        index = grid.model().index(row, self._columns[section][column])
        grid.setCurrentIndex(index)
        grid.scrollTo(index)

    def _on_selected(self, grid: ResultGrid) -> None:
        chosen = grid.selectionModel().selectedIndexes()
        if not chosen:
            return
        for other in self.grids:
            if other is not grid:
                with QSignalBlocker(other.selectionModel()):
                    other.clearSelection()
                other.viewport().update()
        result = self._source.results.get(self.analysis_id)
        columns = self._columns[self.grids.index(grid)]
        index = chosen[0]
        self._ref = None
        if result is not None and index.column() in columns:
            column = columns.index(index.column())
            self._ref = self._ref_at(result, self.grids.index(grid), index.row(), column)
        self._update()

    def _on_double_click(self, _index: QModelIndex) -> None:
        ok = self.skeleton.ok_button
        if ok is not None and ok.isEnabled():
            self.accept()

    # --- the value -----------------------------------------------------------------------

    @property
    def format(self) -> ValueFormat:
        style = NumberStyle(self.style_combo.currentData())
        return (
            AS_IN_RESULTS
            if style is NumberStyle.RESULTS
            else ValueFormat(style, self.digits.value())
        )

    @property
    def value(self) -> AnchoredValue | None:
        """The value picked, as it is now."""
        found = self._found()
        if self._ref is None or found is None:
            return None
        form = self.format if self._for_text else AS_IN_RESULTS
        return AnchoredValue(self._ref, form, written(found, form, self._source.p_display))

    def _found(self) -> Found | None:
        result = self._source.results.get(self.analysis_id)
        if self._ref is None or result is None:
            return None
        return find(self._ref, result, self._names())

    def _update(self) -> None:
        style = NumberStyle(self.style_combo.currentData())
        self.digits.setMinimum(0 if style is NumberStyle.DECIMALS else 1)
        self.digits.setEnabled(style is not NumberStyle.RESULTS)
        found, value = self._found(), self.value
        problem = None
        if value is None or found is None:
            no_result = self.analysis_id not in self._source.results
            problem = NO_RESULTS if no_result else NOTHING_PICKED
            self.preview.setText("")
        elif not self._for_text and not math.isfinite(found.value):
            problem = self._infinite
            self.preview.setText("")
        else:
            label = self._source.label(value.ref)
            self.preview.setText(value.text if self._for_text else f"{label}: {value.text}")
        self.skeleton.set_problem(problem)


def _grid_columns(result: Result) -> list[list[int]]:
    """For each result table, where its grid shows its columns: a column of stars follows
    each P value there."""
    places = [[0, 1]] if result.values else []
    for table in result.tables:
        at, columns = 0, []
        for column in table.columns:
            columns.append(at)
            at += 2 if column.kind is Kind.P_VALUE else 1
        places.append(columns)
    return places


@dataclass
class ValueSource:
    """The calculated values that fields for the table ``table_id`` can use."""

    document: Document
    table_id: str | None
    results: Mapping[str, Result]
    """By analysis id."""
    p_display: PDisplay = DEFAULT_P_DISPLAY
    parent: QWidget | None = None
    """What the dialog is shown over."""
    run: Callable[[ValuePicker], bool] = lambda dialog: bool(dialog.exec())
    """Shows the dialog; True if the user inserts (tests replace this)."""

    def analyses(self) -> list[tuple[str, str]]:
        """(id, label) of every analysis of the project, those of the table first."""
        tables = sorted(self.document.all_tables, key=lambda t: t.id != self.table_id)
        found: list[tuple[str, str]] = []
        for table in tables:
            labels = analysis_labels(self.document.analyses_of(table.id))
            found += [
                (i, f"{label} · {self.document.table_label(table.id)}")
                for i, label in labels.items()
            ]
        return found

    @property
    def available(self) -> bool:
        return bool(self.document.analyses)

    def pick(
        self,
        start: AnchoredValue | None = None,
        *,
        for_text: bool,
        infinite: str = NOT_ON_AXIS,
        parent: QWidget | None = None,
    ) -> AnchoredValue | None:
        """Ask for a value (None: cancelled)."""
        dialog = ValuePicker(
            self, for_text=for_text, infinite=infinite, start=start, parent=parent or self.parent
        )
        try:
            return dialog.value if self.run(dialog) else None
        finally:
            dialog.deleteLater()

    def ref_in_grid(self, analysis_id: str, section: int, row: int, column: int) -> ValueRef | None:
        """The link to a cell of the results as they are shown (None: it holds no number)."""
        result, names = self.results.get(analysis_id), self.document.names_in(analysis_id)
        if result is None or names is None:
            return None
        columns = _grid_columns(result)[section]
        if column not in columns:  # the stars of a P value
            return None
        return ref_at(analysis_id, result, names, section, row, columns.index(column))

    def look_up(self, *refs: ValueRef) -> LookedUp:
        return look_up(refs, self.results, self.document.names_in, self.p_display)

    def label(self, ref: ValueRef) -> str:
        """What a value is called: "Km (Control)"."""
        names = self.document.names_in(ref.analysis_id)
        return label_of(ref, names) if names is not None else "a deleted analysis"

    def place(self, ref: ValueRef) -> str:
        """Where a value comes from: "Km (Control) · Michaelis-Menten · Data 1"."""
        analysis = dict(self.analyses()).get(ref.analysis_id)
        label = self.label(ref)
        return f"{label} · {analysis}" if analysis else f"{label[0].upper()}{label[1:]}"

    def follows(self, annotation: Annotation) -> str:
        """What a line or band follows: "Follows Km (Control)." ("": only typed numbers)."""
        labels = [self.label(link.ref) for link in annotation.links if link is not None]
        return f"Follows {' and '.join(dict.fromkeys(labels))}." if labels else ""


def value_button(name: str, tip: str, source: ValueSource) -> QToolButton:
    """The button that opens the dialog, beside a field called ``name``."""
    button = QToolButton()
    button.setIcon(toolbar_icon("insert_value"))
    button.setAccessibleName(f"{tip} ({name.lower()})")
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the cursor stays in the field
    button.setEnabled(source.available)
    button.setToolTip(f"{tip} ({VALUE_KEYS})" if source.available else NONE_YET)
    return button


def value_shortcut(edit: QLineEdit, button: QToolButton) -> None:
    """Click ``button`` with :data:`VALUE_KEYS` in ``edit``."""
    shortcut = QShortcut(QKeySequence(VALUE_KEYS), edit)
    shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
    shortcut.activated.connect(button.click)


INSERT_TIP = "Insert a calculated value"
FOLLOW_TIP = "Follow a calculated value"

__all__ = (
    "FOLLOW_TIP",
    "INSERT_TIP",
    "VALUE_KEYS",
    "ValuePicker",
    "ValueSource",
    "value_button",
    "value_shortcut",
)
