"""The Analyze dialog: pick an analysis, its data and its options, then run it.

A workbench dialog (docs/DESIGN.md, section 11; mockup in docs/mockups/analyze-dialog.html):

- the families as tabs, only those the table supports, opening on the one that best
  fits the data (:func:`curvis.analysis.base.opening_family`);
- on the left the data (the series to analyze, with their number of values) and under it
  the options of the chosen analysis, with a collapsed Advanced section;
- on the right the analyses of the family that the table supports, as one list grouped in
  the sections of the analysis types with the recently used ones on top and a filter
  field, and *About this analysis*: the equation and a sketch of the model (fits) or the
  null hypothesis and assumptions (tests), the sentence that says what will run, and when
  to use it.

All the text comes from the analysis types (:attr:`AnalysisType.about`,
:attr:`CurveFit.equation`); the dialog only lays it out. The dialog builds an
:class:`~curvis.analysis.base.Analysis`; the caller stores it with
:func:`~curvis.core.add_analysis` or :func:`~curvis.core.edit_analysis`.
"""

from __future__ import annotations

import dataclasses
import html
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.base import (
    Analysis,
    AnalysisError,
    AnalysisType,
    Family,
    Params,
    available_families,
    check_param,
    opening_family,
    param_fields,
    rows_match_x,
    runnable,
)
from curvis.core import Document
from curvis.data import ColumnRole, Table, full_names
from curvis.ui.analyze_options import EquationPanel, FixedTable, ParameterTable, XRangeEditor
from curvis.ui.dialogs import (
    ANALYZE_MINIMUM,
    FIELD_WIDTH,
    SECTION_SPACING,
    CollapsibleSection,
    DialogSkeleton,
    EmptyState,
    FittedStack,
    Severity,
    buddy_label,
    choice_tabs,
    form_layout,
    secondary_label,
    set_tab_order,
    size_workbench,
)
from curvis.ui.sketch_view import SketchView

if TYPE_CHECKING:
    from curvis.analysis.fit.user import UserEquation
    from curvis.ui.equation_library import EquationLibrary, Saved

_ID = Qt.ItemDataRole.UserRole
_KEY = Qt.ItemDataRole.UserRole + 1
"""The saved equation a row of the User-defined section stands for."""
USER_FIT = "user_fit"
NEW_EQUATION = "new"
"""The key of the row *New equation…*."""
ANALYSIS_COPY = "analysis"
"""The key of the row of an edited analysis' own equation that is saved nowhere."""
_N_COLUMN = 1
RECENT = "Recent"
RECENT_MAX = 3
COMBO_CHARACTERS = 14
"""Characters an option's drop-down list shows at least; its popup shows them all."""
LIST_ROWS = 6
"""The analysis list is about this many rows high, then scrolls."""


def _curve_fit(kind: AnalysisType) -> Any:
    """``kind`` if it is a curve fit (which has an equation and a sketch), else None."""
    from curvis.analysis.fit.analyses import CurveFit

    return kind if isinstance(kind, CurveFit) else None


def _children(item: QTreeWidgetItem) -> list[QTreeWidgetItem]:
    children = (item.child(i) for i in range(item.childCount()))
    return [c for c in children if c is not None]


SECTIONS = {
    "weighting": "&Weighting",
    "interpolate": "&Interpolate",
    "diagnostics": "Dia&gnostics",
}
"""The collapsed sections of a curve fit's options (ParamInfo.section), in order, under
its parameters: their titles."""


class ParamsForm(QWidget):
    """The options of one analysis type: a form generated from its parameters dataclass.

    Parameters marked ``advanced`` go in a collapsed Advanced section at the bottom. A
    parameter picked ``from_inputs`` is a list of the ticked series
    (:meth:`set_inputs`), and one with ``enabled_when`` is enabled only while the other
    parameter has the given value. A parameter with an ``editor`` gets its own widget: the
    X range of a fit two number fields (last in the main form), its fixed and shared
    parameters a table, and its comparison a collapsed *Compare* section under it.
    """

    changed = Signal()

    def __init__(self, analysis_type: AnalysisType, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.analysis_type = analysis_type
        self.fields: dict[str, QWidget] = {}
        self.labels: dict[str, QLabel] = {}
        self.infos = {f.name: info for f, info in param_fields(analysis_type.params_type)}
        self._wanted: dict[str, str] = {}  # value of each from_inputs field, kept while unticked
        self.x_range: XRangeEditor | None = None
        self.fixed: FixedTable | None = None
        self.equation: EquationPanel | None = None
        self.compare: CollapsibleSection | None = None
        self.sections: dict[str, CollapsibleSection] = {}
        """The collapsed sections of their own (ParamInfo.section), by name."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        main = form_layout()
        layout.addLayout(main)
        self.advanced: CollapsibleSection | None = None
        advanced_form = form_layout()
        compare_form = form_layout()
        section_forms = {name: form_layout() for name in SECTIONS}
        defaults = analysis_type.default_params()
        for f, info in param_fields(analysis_type.params_type):
            if info.editor == "shared":
                continue  # a column of the parameter table, made below
            if info.editor == "compare":
                combo = QComboBox()
                combo.setObjectName(f"param_{f.name}")
                combo.setSizeAdjustPolicy(
                    QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
                )
                combo.setMinimumContentsLength(COMBO_CHARACTERS)
                combo.currentIndexChanged.connect(self._on_compare_chosen)
                combo.currentIndexChanged.connect(self.changed)
                self.fields[f.name] = combo
                label = buddy_label(info.label, combo)
                self.labels[f.name] = label
                compare_form.addRow(label, combo)
                continue
            if info.editor == "x_range":
                self.x_range = XRangeEditor(info.label)
                self.x_range.changed.connect(self.changed)
                self.fields[f.name] = self.x_range
                continue
            if info.editor == "equation":
                self.equation = EquationPanel()
                self.equation.changed.connect(self.changed)
                self.fields[f.name] = self.equation
                main.addRow(self.equation)
                continue
            if info.editor == "fixed":
                self.fixed = self._fixed_table(defaults)
                self.fields[f.name] = self.fixed
                if info.advanced:
                    advanced_form.addRow(self.fixed)
                continue
            widget = self._field_widget(f, info.label, info.choices, info.minimum, info.maximum)
            if info.from_inputs:
                assert isinstance(widget, QComboBox)
                widget.currentIndexChanged.connect(lambda _i, n=f.name: self._remember(n))
            self.fields[f.name] = widget
            form = advanced_form if info.advanced else main
            if f.name == "compare_method":
                form = compare_form
            if info.section:
                form = section_forms[info.section]
            if isinstance(widget, QCheckBox):
                form.addRow(widget)
            else:
                label = buddy_label(info.label, widget)
                self.labels[f.name] = label
                form.addRow(label, widget)
        if self.x_range is not None:
            main.addRow(self.x_range)  # directly under the log check box (DESIGN.md)
        if self.fixed is not None and not self.infos["fixed"].advanced:
            main.addRow(self.fixed)  # the parameters last, under everything about X
        self._main = main
        self.parameter_table: ParameterTable | None = None
        if _curve_fit(analysis_type) is not None and self.fixed is None:
            # A fit without a Fix table lists its parameters, read only.
            columns: tuple[str, ...] = ("Parameter",)
            if analysis_type.id == USER_FIT:
                columns = ("Parameter", "Initial value", "Limits")
            self.parameter_table = ParameterTable(columns, share="shared" in self.infos)
            self.parameter_table.setObjectName("parameter_table")
            self.parameter_table.changed.connect(self.changed)
            main.addRow(self.parameter_table)
            self.changed.connect(self.show_parameters)
        if "shared" in self.infos:
            table = self.fixed or self.parameter_table
            assert table is not None
            self.fields["shared"] = table
        if "compare" in self.infos:
            self.compare = CollapsibleSection("Co&mpare fits", parent=self)
            self.compare.setObjectName("compare_section")
            self.compare.content_layout.addLayout(compare_form)
            main.addRow(self.compare)  # under the parameters it compares
            self.changed.connect(self._fill_compare)
        self._compare_wanted = ""  # the stored comparison, kept while not listed
        for f, _info in param_fields(analysis_type.params_type):
            self._set(f.name, getattr(defaults, f.name))
        self.changed.connect(self._update_enabled)
        self._fill_compare()
        self._update_enabled()
        self.show_parameters()
        for name, title in SECTIONS.items():
            if not section_forms[name].rowCount():
                continue
            section = CollapsibleSection(title, parent=self)
            section.setObjectName(f"{name}_section")
            section.content_layout.addLayout(section_forms[name])
            layout.addWidget(section)
            self.sections[name] = section
        self._expand_sections(defaults)
        if advanced_form.rowCount():
            self.advanced = CollapsibleSection(parent=self)
            self.advanced.content_layout.addLayout(advanced_form)
            layout.addWidget(self.advanced)
        if not main.rowCount() and self.advanced is None:
            main.addRow(secondary_label("This analysis has no options."))

    @property
    def weighting(self) -> CollapsibleSection | None:
        return self.sections.get("weighting")

    @property
    def diagnostics(self) -> CollapsibleSection | None:
        return self.sections.get("diagnostics")

    def _expand_sections(self, params: Params) -> None:
        """Open each section whose fields in ``params`` differ from their defaults (a
        saved fit that weights its points, or runs a test, opens with it shown)."""
        defaults = self.analysis_type.default_params()
        for name, section in self.sections.items():
            changed = any(
                getattr(params, f.name) != getattr(defaults, f.name)
                for f, info in param_fields(self.analysis_type.params_type)
                if info.section == name
            )
            if changed:
                section.set_expanded(True)

    def _fixed_table(self, defaults: Params) -> FixedTable:
        fit = _curve_fit(self.analysis_type)
        table = FixedTable()
        table.setObjectName("param_fixed")
        if fit is not None:
            sketch = fit.sketch_for(defaults)
            table.set_parameters(fit.parameters(defaults), sketch.values if sketch else {})
        table.changed.connect(self.changed)
        return table

    def _field_widget(
        self,
        f: dataclasses.Field[Any],
        label: str,
        choices: Sequence[tuple[str, str]],
        minimum: float | None,
        maximum: float | None,
    ) -> QWidget:
        default = f.default
        widget: QWidget
        if self.infos[f.name].from_inputs or self.infos[f.name].editor == "column":
            combo = QComboBox()
            combo.currentIndexChanged.connect(self.changed)
            widget = combo
        elif isinstance(default, bool):
            check = QCheckBox(label)
            check.toggled.connect(self.changed)
            widget = check
        elif choices:
            combo = QComboBox()
            for value, text in choices:
                combo.addItem(text, value)
            combo.currentIndexChanged.connect(self.changed)
            widget = combo
        elif isinstance(default, int):
            spin = QSpinBox()
            spin.setRange(int(minimum if minimum is not None else -(10**9)), int(maximum or 10**9))
            spin.setMaximumWidth(FIELD_WIDTH)
            spin.valueChanged.connect(self.changed)
            widget = spin
        elif isinstance(default, float):
            double = QDoubleSpinBox()
            double.setDecimals(4)
            double.setRange(
                minimum if minimum is not None else -1e12, maximum if maximum is not None else 1e12
            )
            double.setMaximumWidth(FIELD_WIDTH)
            double.valueChanged.connect(self.changed)
            widget = double
        else:
            edit = QLineEdit()
            if self.infos[f.name].editor == "number":
                edit.setMaximumWidth(FIELD_WIDTH)
            edit.textChanged.connect(self.changed)
            widget = edit
        if isinstance(widget, QComboBox):
            # Long choices must not widen the left column: the combo shows what fits.
            widget.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            widget.setMinimumContentsLength(COMBO_CHARACTERS)
        widget.setObjectName(f"param_{f.name}")
        return widget

    def set_inputs(self, choices: Sequence[tuple[str, str]]) -> None:
        """The ticked series as (id, name), for the parameters picked from the inputs.
        Each keeps its value while that series is ticked, else shows the first one."""
        for name, info in self.infos.items():
            if not info.from_inputs:
                continue
            combo = self.fields[name]
            assert isinstance(combo, QComboBox)
            current = [combo.itemData(i) for i in range(combo.count())]
            if current == [value for value, _text in choices]:
                continue
            with QSignalBlocker(combo):
                combo.clear()
                for value, text in choices:
                    combo.addItem(text, value)
                combo.setCurrentIndex(max(0, combo.findData(self._wanted.get(name, ""))))

    def set_columns(self, columns: Sequence[tuple[str, str]]) -> None:
        """The columns as (id, name) for the parameters that pick one, after "None". Each
        keeps its value; a column that is gone shows as none."""
        for name, info in self.infos.items():
            if info.editor != "column":
                continue
            combo = self.fields[name]
            assert isinstance(combo, QComboBox)
            value = combo.currentData() or ""
            with QSignalBlocker(combo):
                combo.clear()
                for item, text in [("", "None"), *columns]:
                    combo.addItem(text, item)
                combo.setCurrentIndex(max(0, combo.findData(value)))

    def choose_column(self, name: str, column_id: str) -> None:
        """Choose a column for a parameter that picks one (none if it is not listed)."""
        self._set(name, column_id)

    def set_point_count(self, count: tuple[int, int] | None) -> None:
        if self.x_range is not None:
            self.x_range.set_count(count)

    def _remember(self, name: str) -> None:
        combo = self.fields[name]
        assert isinstance(combo, QComboBox)
        if combo.count():
            self._wanted[name] = combo.currentData()

    def _update_enabled(self) -> None:
        if "compare_method" in self.fields:
            on = bool(self._get("compare"))
            self.fields["compare_method"].setEnabled(on)
            self.labels["compare_method"].setEnabled(on)
        for name, info in self.infos.items():
            if info.enabled_when is None:
                continue
            other, value = info.enabled_when
            enabled = self._get(other) == value
            self.fields[name].setEnabled(enabled)
            if name in self.labels:
                self.labels[name].setEnabled(enabled)

    def _set(self, name: str, value: Any) -> None:
        widget = self.fields[name]
        if self.infos[name].from_inputs:
            self._wanted[name] = str(value)
        with QSignalBlocker(widget):
            if name == "shared":
                assert isinstance(widget, FixedTable | ParameterTable)
                widget.set_shared_text(str(value))
            elif name == "compare":
                self._compare_wanted = str(value)
                self._fill_compare()
                if value and self.compare is not None:
                    self.compare.set_expanded(True)
            elif isinstance(widget, XRangeEditor | EquationPanel):
                widget.set_text(str(value))
            elif isinstance(widget, FixedTable):
                widget.set_text(str(value), self._fixed_values(str(value)))
            elif isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
            elif isinstance(widget, QComboBox):
                widget.setCurrentIndex(max(0, widget.findData(value)))
            elif isinstance(widget, QSpinBox | QDoubleSpinBox):
                widget.setValue(value)
            elif isinstance(widget, QLineEdit):
                widget.setText(str(value))

    def _fixed_values(self, text: str) -> dict[str, float] | None:
        """The values of a ``fixed`` text, read by the analysis' own parser (None if it
        cannot be read)."""
        fit = _curve_fit(self.analysis_type)
        if fit is None:
            return None
        params: Any = self.analysis_type.default_params()
        try:
            return dict(fit.fixed_values(dataclasses.replace(params, fixed=text)))
        except AnalysisError:
            return None

    def _get(self, name: str) -> Any:
        widget = self.fields[name]
        if name == "shared":
            assert isinstance(widget, FixedTable | ParameterTable)
            return widget.shared_text()
        if isinstance(widget, XRangeEditor | FixedTable | EquationPanel):
            return widget.text()
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, QComboBox):
            data = widget.currentData()
            return "" if data is None else data
        if isinstance(widget, QSpinBox | QDoubleSpinBox):
            return widget.value()
        assert isinstance(widget, QLineEdit)
        return widget.text()

    def compare_choices(self) -> list[tuple[str, str]]:
        """The questions of *Compare fits*, as (stored value, text): none, whether each
        parameter that can be shared differs between the series, and whether one curve
        fits them all."""
        from curvis.analysis.fit.global_fit import ALL_PARAMETERS, ONE_CURVE_QUESTION, question

        choices = [("", "None")]
        fit = _curve_fit(self.analysis_type)
        if fit is not None:
            try:
                pairs = fit.shareable(self._current_params())
            except (ValueError, AnalysisError):
                pairs = []
            choices += [(n, question(label)) for n, label in pairs]
        choices.append((ALL_PARAMETERS, ONE_CURVE_QUESTION))
        return choices

    def _current_params(self) -> Params:
        """The parameters as set, for listing the model's parameters (the comparison
        and sharing as stored, so a half-set form can still be read)."""
        values = {}
        for f, info in param_fields(self.analysis_type.params_type):
            if f.name == "compare":
                values[f.name] = self._compare_wanted
            else:
                values[f.name] = check_param(f, info, self._get(f.name))
        return self.analysis_type.params_type(**values)

    def _fill_compare(self) -> None:
        combo = self.fields.get("compare")
        if not isinstance(combo, QComboBox):
            return
        choices = self.compare_choices()
        wanted = self._compare_wanted
        if wanted and wanted not in [v for v, _t in choices]:
            choices.insert(1, (wanted, f"Is {wanted} different between the series?"))
        shown = [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())]
        with QSignalBlocker(combo):
            if shown != choices:
                combo.clear()
                for value, text in choices:
                    combo.addItem(text, value)
            combo.setCurrentIndex(max(0, combo.findData(wanted)))

    def _on_compare_chosen(self) -> None:
        combo = self.fields["compare"]
        assert isinstance(combo, QComboBox)
        data = combo.currentData()
        self._compare_wanted = "" if data is None else str(data)

    def set_params(self, params: Params) -> None:
        for f, _info in param_fields(self.analysis_type.params_type):
            self._set(f.name, getattr(params, f.name))
        self._fill_compare()
        self._update_enabled()
        self.show_parameters()
        self._expand_sections(params)

    def parameter_rows(self) -> list[list[str]]:
        """The rows of *Parameters*: each parameter the fit reports; for a user-defined
        fit with its initial value and limits."""
        fit = _curve_fit(self.analysis_type)
        if fit is None:
            return []
        try:
            params = self.params()
        except (ValueError, AnalysisError):
            return []
        return [row for _name, row in self._parameter_rows(params)]

    def _parameter_rows(self, params: Params) -> list[tuple[str, list[str]]]:
        """The rows of *Parameters*, each with the parameter's name."""
        fit = _curve_fit(self.analysis_type)
        assert fit is not None
        if self.analysis_type.id == USER_FIT:
            from curvis.ui.equation_dialogs import initial_text, limits_text

            return [
                (s.name, [s.shown, initial_text(s), limits_text(s)]) for s in fit.settings(params)
            ]
        return [(name, [label]) for name, label in fit.shareable(params)]

    def show_parameters(self) -> None:
        if self.parameter_table is None:
            return
        try:
            named = self._parameter_rows(self.params())
        except (ValueError, AnalysisError):
            named = []
        with QSignalBlocker(self.parameter_table):
            self.parameter_table.set_rows([r for _n, r in named], [n for n, _r in named])
        self._main.setRowVisible(self.parameter_table, bool(named))

    def params(self) -> Params:
        values = {
            f.name: check_param(f, info, self._get(f.name))
            for f, info in param_fields(self.analysis_type.params_type)
        }
        return self.analysis_type.params_type(**values)

    def focus_order(self) -> list[QWidget]:
        widgets: list[QWidget] = []
        fields = param_fields(self.analysis_type.params_type)
        for f, info in sorted(fields, key=lambda field: field[1].advanced):  # Advanced last
            if info.advanced and self.advanced is not None and self.advanced.toggle not in widgets:
                widgets.append(self.advanced.toggle)
            if f.name == "x_range" and self.x_range is not None:
                continue  # after the other options of the main form
            if f.name == "fixed" and self.fixed is not None and not info.advanced:
                continue  # last in the main form
            if f.name == "equation" and self.equation is not None:
                widgets += self.equation.focus_order()
                continue
            if f.name in ("shared", "compare", "compare_method"):
                continue  # the parameter table, and the Compare section after it
            if info.section:
                continue  # its own section, before Advanced
            widgets.append(self.fields[f.name])
        if self.x_range is not None:
            position = widgets.index(self.advanced.toggle) if self.advanced else len(widgets)
            widgets[position:position] = self.x_range.focus_order()
        if self.fixed is not None and not self.infos["fixed"].advanced:
            position = widgets.index(self.advanced.toggle) if self.advanced else len(widgets)
            widgets.insert(position, self.fixed)
        if self.parameter_table is not None and self.parameter_table.share:
            position = widgets.index(self.advanced.toggle) if self.advanced else len(widgets)
            widgets.insert(position, self.parameter_table)
        if self.compare is not None:
            position = widgets.index(self.advanced.toggle) if self.advanced else len(widgets)
            widgets[position:position] = [
                self.compare.toggle,
                self.fields["compare"],
                self.fields["compare_method"],
            ]
        for name, section in self.sections.items():
            position = widgets.index(self.advanced.toggle) if self.advanced else len(widgets)
            inside = [
                self.fields[f.name]
                for f, info in param_fields(self.analysis_type.params_type)
                if info.section == name
            ]
            widgets[position:position] = [section.toggle, *inside]
        return widgets


class _AboutContent(QWidget):
    """The inside of *About this analysis*. It asks the scroll area for the height its
    text needs with the sketch at its smallest, so it scrolls only when even that
    doesn't fit; any room left over goes to the sketch."""

    def heightForWidth(self, width: int) -> int:  # noqa: N802 (Qt API)
        layout = self.layout()
        if layout is None:
            return super().heightForWidth(width)
        margins = layout.contentsMargins()
        inner = width - margins.left() - margins.right()
        heights = []
        for i in range(layout.count()):
            item = layout.itemAt(i)
            widget = item.widget() if item is not None else None
            if widget is None or widget.isHidden():
                continue
            if widget.hasHeightForWidth():
                heights.append(widget.heightForWidth(inner))
            else:
                heights.append(max(widget.minimumHeight(), widget.minimumSizeHint().height()))
        spacing = layout.spacing() * max(len(heights) - 1, 0)
        return sum(heights) + spacing + margins.top() + margins.bottom()


class AnalysisList(QTreeWidget):
    """The analyses of a family, in sections; about :data:`LIST_ROWS` rows high."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setIndentation(12)
        self.setUniformRowHeights(True)
        self.setAccessibleName("Analyses")
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)

    def _row_height(self) -> int:
        return max(self.fontMetrics().height() + 6, 18)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        hint = super().sizeHint()
        hint.setHeight(int((LIST_ROWS + 0.5) * self._row_height()) + 2 * self.frameWidth())
        return hint

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        hint = super().minimumSizeHint()
        hint.setHeight(3 * self._row_height() + 2 * self.frameWidth())
        return hint


class AnalyzeDialog(QDialog):
    """Choose and set up an analysis of the table ``table_id``.

    With ``analysis`` the dialog edits that analysis and opens as it was stored.
    ``recent`` are the ids of recently used analysis types, newest first. ``equations``
    are the saved equations of user-defined fits (default: the project's only), and
    ``constants`` the project's and global constants by name (default: the project's).
    ``manage_constants`` opens the Constants dialog and returns the constants afterwards.
    """

    def __init__(
        self,
        document: Document,
        table_id: str,
        *,
        analysis: Analysis | None = None,
        recent: Sequence[str] = (),
        equations: EquationLibrary | None = None,
        constants: Mapping[str, float] | None = None,
        manage_constants: Callable[[], Mapping[str, float]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        from curvis.formula.constants import resolve_constants
        from curvis.ui.equation_library import EquationLibrary

        self.document = document
        self.library = equations if equations is not None else EquationLibrary(document)
        self.constants = dict(
            constants if constants is not None else resolve_constants((), document.constants)
        )
        self.manage_constants = manage_constants
        self.exec_dialog: Callable[[QDialog], int] = lambda dialog: dialog.exec()
        """Runs the dialogs this one opens (tests replace it)."""
        self._equation_key = ""
        """The row of the User-defined section that is chosen."""
        self._copy = ""
        """An edited analysis' own equation (JSON) when it is saved nowhere."""
        self._notice = ""
        self.table: Table = document.table(table_id)
        self.editing = analysis
        self.recent = list(recent)
        self._checked: set[str] = set()
        self._started: set[str] = set()  # analysis types whose inputs were filled in
        self._type_id: str | None = None
        self._shown_family: Family | None = None
        self.types: dict[Family, list[AnalysisType]] = {}
        for family in available_families(self.table):
            self.types[family] = runnable(self.table, family)
        if analysis is not None:
            kind = analysis.analysis_type
            family_types = self.types.setdefault(kind.family, [])
            if kind not in family_types:
                family_types.append(kind)
        self.setWindowTitle("Edit analysis" if analysis else "Analyze")
        self._build()
        size_workbench(self, ANALYZE_MINIMUM)
        self._connect_equation_panel()
        if analysis is not None:
            self._load(analysis)
        else:
            self._start()

    # --- building ----------------------------------------------------------------------

    def _build(self) -> None:
        self.skeleton = DialogSkeleton(self, "Update" if self.editing else "Run")
        assert self.skeleton.ok_button is not None
        self.ok_button = self.skeleton.ok_button
        body = self.skeleton.body

        self.family_tabs = choice_tabs(self, "Analysis family")
        for family in Family:
            if family in self.types:
                index = self.family_tabs.addTab(family.label)
                self.family_tabs.setTabData(index, family.value)
                self.family_tabs.setTabToolTip(index, family.description)
        self.family_description = secondary_label(parent=self)
        body.addWidget(self.family_tabs)
        body.addWidget(self.family_description)

        # A grid, so that Options starts level with About this analysis and is never
        # taller: the top row is as high as the Analysis box, and the bottom row takes
        # the rest. Options that need more room scroll inside their parameter table.
        grid = QGridLayout()
        grid.setHorizontalSpacing(SECTION_SPACING)
        grid.setVerticalSpacing(SECTION_SPACING)
        body.addLayout(grid, 1)
        data = self._build_data()
        data.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        grid.addWidget(data, 0, 0)
        grid.addWidget(self._build_analyses(), 0, 1)
        grid.addWidget(self._build_options(), 1, 0)
        grid.addWidget(self._build_about(), 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(1, 1)

        self.family_tabs.currentChanged.connect(lambda _i: self._on_family_changed())

    def _build_data(self) -> QGroupBox:
        box = QGroupBox("Data")
        layout = QVBoxLayout(box)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Series", "n"])
        self.tree.setAccessibleName("Data to analyze")
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setMinimumHeight(100)
        self.empty = EmptyState(self.tree, "This table has no Y columns to analyze.")
        layout.addWidget(self.tree, 1)
        buttons = QHBoxLayout()
        self.select_all_button = QPushButton("Select a&ll")
        self.deselect_all_button = QPushButton("&Deselect all")
        self.select_all_button.clicked.connect(lambda: self._check_all(True))
        self.deselect_all_button.clicked.connect(lambda: self._check_all(False))
        buttons.addWidget(self.select_all_button)
        buttons.addWidget(self.deselect_all_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.tree.itemChanged.connect(self._on_item_changed)
        return box

    def _build_analyses(self) -> QGroupBox:
        self.analyses_box = QGroupBox("A&nalysis")
        self.analyses_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self.analyses_box)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Type to filter…")
        self.filter_edit.setAccessibleName("Filter analyses")
        self.filter_edit.installEventFilter(self)
        self.analysis_list = AnalysisList()
        self.no_match = secondary_label("", self.analysis_list.viewport())
        self.no_match.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_match.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.no_match.hide()
        row = QHBoxLayout()
        row.setSpacing(2)
        row.addWidget(self.filter_edit, 1)
        self.new_equation_button = self._icon_button("new_equation", "New equation…")
        self.edit_equation_button = self._icon_button("edit_analysis", "Edit equation…")
        self.delete_equation_button = self._icon_button("delete_graph", "Delete equation…")
        for button in (
            self.new_equation_button,
            self.edit_equation_button,
            self.delete_equation_button,
        ):
            row.addWidget(button)
        self.new_equation_button.clicked.connect(self.new_equation)
        self.edit_equation_button.clicked.connect(self.edit_equation)
        self.delete_equation_button.clicked.connect(self.delete_equation)
        layout.addLayout(row)
        layout.addWidget(self.analysis_list)
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.analysis_list.currentItemChanged.connect(self._on_current_item_changed)
        self.analysis_list.itemDoubleClicked.connect(lambda item, _col: self._on_double_click(item))
        return self.analyses_box

    def _icon_button(self, icon: str, name: str) -> QToolButton:
        """An icon-only button with ``name`` as its tooltip and accessible name."""
        from curvis.ui.toolbar_icons import ICON_SIZE, button_icon

        button = QToolButton(self)
        button.setIcon(button_icon(icon))
        button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        button.setToolTip(name.removesuffix("…"))
        button.setAccessibleName(name)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return button

    def _build_options(self) -> QGroupBox:
        self.options_box = QGroupBox("Options")
        layout = QVBoxLayout(self.options_box)
        self.options = FittedStack()
        self.forms: dict[str, ParamsForm] = {}
        for kinds in self.types.values():
            for kind in kinds:
                form = ParamsForm(kind)
                self._offer_columns(form)
                form.changed.connect(self._update)
                if form.advanced is not None:
                    form.advanced.toggled.connect(lambda _shown: self.options.updateGeometry())
                self.forms[kind.id] = form
                self.options.addWidget(form)
        # A parameter table that doesn't fit scrolls first (it shrinks to two rows); other
        # options that don't fit scroll here, since the box is never taller than About.
        self.options_scroll = QScrollArea()
        self.options_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.options_scroll.setWidgetResizable(True)
        self.options_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.options_scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setAutoFillBackground(False)
        inner = QVBoxLayout(content)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(self.options)
        inner.addStretch(1)
        self.options_scroll.setWidget(content)
        layout.addWidget(self.options_scroll)
        return self.options_box

    def _build_about(self) -> QGroupBox:
        box = QGroupBox("About this analysis")
        # The text scrolls when it doesn't fit: long equations and wide fonts (macOS)
        # need more height than the right column has at the minimum size.
        self.about_scroll = QScrollArea()
        self.about_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.about_scroll.setWidgetResizable(True)
        self.about_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.about_scroll.setAccessibleName("About this analysis")
        self.about_scroll.viewport().setAutoFillBackground(False)
        content = _AboutContent()
        self.about_scroll.setWidget(content)
        QVBoxLayout(box).addWidget(self.about_scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        selectable = Qt.TextInteractionFlag.TextSelectableByMouse

        def label(secondary: bool = False) -> QLabel:
            widget = secondary_label() if secondary else QLabel()
            widget.setWordWrap(True)
            widget.setTextInteractionFlags(selectable)
            widget.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            return widget

        self.equation = label()
        self.equation.setTextFormat(Qt.TextFormat.RichText)
        self.equation.setAccessibleName("Equation")
        font = QFont(self.equation.font())
        font.setPointSizeF(font.pointSizeF() + 1)
        self.equation.setFont(font)
        self.equation_note = label(secondary=True)
        self.hypothesis = label()
        self.hypothesis.setTextFormat(Qt.TextFormat.RichText)
        self.assumptions = label()
        self.assumptions.setTextFormat(Qt.TextFormat.RichText)
        self.sketch = SketchView()
        self.summary = label()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.use_when = label(secondary=True)
        for widget in (
            self.equation,
            self.equation_note,
            self.hypothesis,
            self.assumptions,
            self.sketch,
            self.summary,
            self.use_when,
        ):
            layout.addWidget(widget)
        layout.addStretch(1)
        return box

    # --- state -------------------------------------------------------------------------

    @property
    def family(self) -> Family | None:
        data = self.family_tabs.tabData(self.family_tabs.currentIndex())
        return Family(data) if data else None

    def _kind(self, type_id: str) -> AnalysisType:
        return next(k for kinds in self.types.values() for k in kinds if k.id == type_id)

    @property
    def analysis_type(self) -> AnalysisType | None:
        return self._kind(self._type_id) if self._type_id is not None else None

    def set_family(self, family: Family) -> None:
        for i in range(self.family_tabs.count()):
            if self.family_tabs.tabData(i) == family.value:
                self.family_tabs.setCurrentIndex(i)
                return
        raise ValueError(f"The family {family.label} is not available for this table.")

    def set_analysis_type(self, type_id: str) -> None:
        kind = self._kind(type_id)
        self.set_family(kind.family)
        self._fill_list(kind.family)
        item = self._items_of(type_id)[0]
        self.analysis_list.setCurrentItem(item)
        if self._type_id != type_id:  # the item was current already
            self._choose(type_id)

    def listed_types(self) -> list[str]:
        """The ids of the analyses in the list's sections (not Recent), in order."""
        return [i.data(0, _ID) for i in self._analysis_items() if not self._in_recent(i)]

    def recent_types(self) -> list[str]:
        """The ids in the Recent section, newest first."""
        return [i.data(0, _ID) for i in self._analysis_items() if self._in_recent(i)]

    def visible_types(self) -> list[str]:
        """The ids of the rows the filter leaves, in list order."""
        return [i.data(0, _ID) for i in self._analysis_items() if not i.isHidden()]

    def _checkable_items(self) -> list[QTreeWidgetItem]:
        items = (self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()))
        return [i for i in items if i is not None and i.flags() & Qt.ItemFlag.ItemIsUserCheckable]

    def checked_inputs(self) -> tuple[str, ...]:
        """The ticked inputs, in table order."""
        checked = Qt.CheckState.Checked
        return tuple(i.data(0, _ID) for i in self._checkable_items() if i.checkState(0) == checked)

    def set_checked(self, ids: Sequence[str]) -> None:
        wanted = set(ids)
        with QSignalBlocker(self.tree):
            for item in self._checkable_items():
                checked = item.data(0, _ID) in wanted
                item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._checked = set(self.checked_inputs())
        self._update()

    def _offer_columns(self, form: ParamsForm) -> None:
        """List the table's columns for the dilution factors. On a table that a plate fills
        its own column is chosen."""
        if "dilution" not in form.fields:
            return
        from curvis.analysis.fit.analyses import dilution_columns

        names = full_names(self.table)
        by_id = dict(zip((c.id for c in self.table.columns), names, strict=True))
        form.set_columns([(c.id, by_id[c.id]) for c in dilution_columns(self.table)])
        if self.table.plate is not None:
            form.choose_column("dilution", self.table.plate.links.get("dilution", ""))

    def params(self) -> Params | None:
        kind = self.analysis_type
        return self.forms[kind.id].params() if kind is not None else None

    def analysis(self) -> Analysis:
        """The analysis as set up in the dialog (the edited one keeps its id)."""
        kind = self.analysis_type
        params = self.params()
        assert kind is not None and params is not None
        if self.editing is not None:
            return dataclasses.replace(
                self.editing,
                type=kind.id,
                inputs=self.checked_inputs(),
                params=params,
            )
        return Analysis(kind.id, self.table.id, self.checked_inputs(), params)

    # --- the analysis list ---------------------------------------------------------------

    def _sections(self) -> list[QTreeWidgetItem]:
        items = (
            self.analysis_list.topLevelItem(i)
            for i in range(self.analysis_list.topLevelItemCount())
        )
        return [i for i in items if i is not None]

    def _analysis_items(self) -> list[QTreeWidgetItem]:
        found: list[QTreeWidgetItem] = []
        for section in self._sections():
            found += _children(section)
        return found

    def _items_of(self, type_id: str) -> list[QTreeWidgetItem]:
        """The rows of ``type_id``; for a user-defined fit the chosen equation's first."""
        items = [i for i in self._analysis_items() if i.data(0, _ID) == type_id]
        if type_id == USER_FIT:
            items.sort(key=lambda i: i.data(0, _KEY) != self._equation_key)
        return items

    @staticmethod
    def _in_recent(item: QTreeWidgetItem) -> bool:
        parent = item.parent()
        return parent is not None and parent.data(0, _ID) == RECENT

    def _fill_list(self, family: Family) -> None:
        if self._shown_family is family:
            return
        self._shown_family = family
        kinds = self.types.get(family, [])
        self._show_new_equation()
        quiet = self.palette().color(QPalette.ColorRole.PlaceholderText)
        with QSignalBlocker(self.analysis_list), QSignalBlocker(self.filter_edit):
            self.filter_edit.clear()
            self.analysis_list.clear()
            recent = [k for t in self.recent for k in kinds if k.id == t and t != USER_FIT]
            recent = recent[:RECENT_MAX]
            sections: dict[str, list[AnalysisType]] = {}
            if recent:
                sections[RECENT] = recent
            for kind in kinds:
                if kind.id == USER_FIT and not self._equation_rows():
                    continue  # no saved equation yet: the New equation button makes one
                sections.setdefault(kind.section or family.label, []).append(kind)
            for title, members in sections.items():
                header = QTreeWidgetItem([title])
                header.setData(0, _ID, RECENT if title == RECENT and members is recent else "")
                header.setFlags(Qt.ItemFlag.ItemIsEnabled)  # children of a disabled item are too
                font = QFont(self.analysis_list.font())
                font.setBold(True)
                font.setPointSizeF(max(font.pointSizeF() - 1, 7))
                header.setFont(0, font)
                header.setForeground(0, quiet)
                header.setFirstColumnSpanned(True)
                self.analysis_list.addTopLevelItem(header)
                for kind in members:
                    rows = (
                        self._equation_rows()
                        if kind.id == USER_FIT
                        else [(kind.name, kind.about.reports, "")]
                    )
                    for name, note, key in rows:
                        item = QTreeWidgetItem([name, note])
                        item.setData(0, _ID, kind.id)
                        item.setData(0, _KEY, key)
                        item.setTextAlignment(
                            1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                        )
                        item.setForeground(1, quiet)
                        item.setToolTip(0, kind.about.use_when)
                        header.addChild(item)
            self.analysis_list.expandAll()
        self.no_match.hide()

    def _apply_filter(self, text: str) -> None:
        needle = " ".join(text.lower().split())
        for section in self._sections():
            recent = section.data(0, _ID) == RECENT
            shown = 0
            for item in _children(section):
                kind = self._kind(item.data(0, _ID))
                haystack = f"{item.text(0)} {kind.name} {kind.about.reports}".lower()
                hide = bool(needle) and (recent or needle not in haystack)
                item.setHidden(hide)
                shown += not hide
            section.setHidden(shown == 0)
        visible = [i for i in self._analysis_items() if not i.isHidden()]
        current = self.analysis_list.currentItem()
        if visible and (current is None or current.isHidden()):
            chosen = [i for i in visible if i.data(0, _ID) == self._type_id]
            self.analysis_list.setCurrentItem(chosen[0] if chosen else visible[0])
        self.no_match.setVisible(not visible)
        if not visible:
            self.no_match.setText(f"No analysis matches “{text.strip()}”.")
            self.no_match.setGeometry(self.analysis_list.viewport().rect())

    def _move_in_list(self, step: int) -> None:
        visible = [i for i in self._analysis_items() if not i.isHidden()]
        if not visible:
            return
        current = self.analysis_list.currentItem()
        index = visible.index(current) if current in visible else (-1 if step > 0 else 0)
        self.analysis_list.setCurrentItem(visible[max(0, min(len(visible) - 1, index + step))])

    def _on_current_item_changed(
        self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None
    ) -> None:
        if current is None:
            return
        type_id = current.data(0, _ID)
        if current.parent() is None or not type_id:
            # A section header: move on to the analysis next to it, the way the user went.
            items = [i for i in self._analysis_items() if not i.isHidden()]
            if not items:
                return
            below = [i for i in items if self._list_index(i) > self._list_index(current)]
            above = [i for i in items if self._list_index(i) < self._list_index(current)]
            going_up = previous is not None and self._list_index(previous) > self._list_index(
                current
            )
            target = (
                (above[-1] if above else below[0])
                if going_up
                else (below[0] if below else above[-1])
            )
            self.analysis_list.setCurrentItem(target)
            return
        if type_id == USER_FIT and current.data(0, _KEY) != self._equation_key:
            self._select_equation(current.data(0, _KEY))
            if type_id == self._type_id:
                self._update()
        if type_id != self._type_id:
            self._choose(type_id)

    def _list_index(self, item: QTreeWidgetItem) -> int:
        order = []
        for section in self._sections():
            order.append(section)
            order += _children(section)
        return order.index(item)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched is self.filter_edit and event.type() == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                self._move_in_list(1 if event.key() == Qt.Key.Key_Down else -1)
                return True
        return super().eventFilter(watched, event)

    def _run_if_ready(self) -> None:
        if self.ok_button.isEnabled():
            self.accept()

    def _on_double_click(self, _item: QTreeWidgetItem) -> None:
        self._run_if_ready()

    # --- starting ----------------------------------------------------------------------

    def _start(self) -> None:
        if USER_FIT in self.forms:
            entries = self.library.entries()
            self._select_equation(entries[0].key if entries else NEW_EQUATION)
        family = opening_family(self.table)
        if family is None:
            self._on_family_changed()
            self._set_focus_order()
            return
        with QSignalBlocker(self.family_tabs):
            self.set_family(family)
        self._on_family_changed()
        self._set_focus_order()

    def _load(self, analysis: Analysis) -> None:
        kind = analysis.analysis_type
        if kind.id == USER_FIT:
            self._load_equation(str(getattr(analysis.params, "equation", "")))
        with QSignalBlocker(self.family_tabs):
            self.set_family(kind.family)
        self._fill_list(kind.family)
        self._started.add(kind.id)
        self.forms[kind.id].set_params(analysis.params)
        if kind.id == USER_FIT:
            self._show_equation_state()
        self._checked = set(analysis.inputs)
        with QSignalBlocker(self.analysis_list):
            self.analysis_list.setCurrentItem(self._items_of(kind.id)[0])
        self._choose(kind.id)
        self._fill_tree(kind)
        self.set_checked(analysis.inputs)
        self._set_focus_order()

    def _set_focus_order(self) -> None:
        widgets: list[QWidget] = [
            self.family_tabs,
            self.tree,
            self.select_all_button,
            self.deselect_all_button,
        ]
        for form in self.forms.values():
            widgets += form.focus_order()
        widgets += [self.filter_edit, self.analysis_list]
        set_tab_order(widgets)
        self.tree.setFocus()

    def _default_type(self, family: Family) -> AnalysisType | None:
        kinds = [k for k in self.types.get(family, []) if k.id != USER_FIT or self._equation_rows()]
        for type_id in self.recent:
            for kind in kinds:
                if kind.id == type_id and kind.can_run(self.table):
                    return kind
        return kinds[0] if kinds else None

    # --- reacting ----------------------------------------------------------------------

    def _on_family_changed(self) -> None:
        family = self.family
        self.family_description.setText(family.description if family else "")
        if family is None:
            self.skeleton.set_problem("This table has no data that Curvis can analyze yet.")
            self._show_about(None, None)
            return
        self._fill_list(family)
        current = self.analysis_type
        if current is not None and current.family is family:
            items = self._items_of(current.id)
            if items and self.analysis_list.currentItem() not in items:
                with QSignalBlocker(self.analysis_list):
                    self.analysis_list.setCurrentItem(items[0])
            return
        kind = self._default_type(family)
        if kind is not None:
            self.analysis_list.setCurrentItem(self._items_of(kind.id)[0])

    def _choose(self, type_id: str) -> None:
        """Make ``type_id`` the chosen analysis: its options, its data, its About."""
        self._type_id = type_id
        kind = self._kind(type_id)
        self._show_equation_state()
        self.options.setCurrentWidget(self.forms[kind.id])
        self._fill_tree(kind)
        if kind.id not in self._started and self.editing is None:
            # A new analysis starts from its own default inputs when nothing is ticked or
            # the ticked series do not suit it (e.g. three ticked for a t test).
            ticked = [c.id for c in kind.selected(self.table, sorted(self._checked))]
            params = self.forms[kind.id].params()
            if not ticked or kind.check(self.table, ticked, params) is not None:
                calculated = {
                    c.column_id for calc in self.document.calculations for c in calc.columns
                }
                self._checked = set(kind.default_inputs(self.table, calculated))
        self._started.add(kind.id)
        self.set_checked(sorted(self._checked))

    def _fill_tree(self, kind: AnalysisType) -> None:
        candidates = kind.candidates(self.table)
        used = {c for choice in candidates for c in choice.column_ids}
        by_x = rows_match_x(self.table)
        header = self.tree.headerItem()
        if header is not None:
            tip = "Number of replicates" if by_x else "Number of values"
            header.setToolTip(_N_COLUMN, tip)
        with QSignalBlocker(self.tree):
            self.tree.clear()
            for choice in candidates:
                item = QTreeWidgetItem([choice.name, str(choice.n(by_x))])
                item.setData(0, _ID, choice.id)
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(0, Qt.CheckState.Unchecked)
                item.setTextAlignment(_N_COLUMN, Qt.AlignmentFlag.AlignRight)
                self.tree.addTopLevelItem(item)
            for column in self.table.columns:
                if column.id in used or column.role is ColumnRole.TEXT:
                    continue
                item = QTreeWidgetItem([f"{column.name} ({column.role.value})", "–"])
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setTextAlignment(_N_COLUMN, Qt.AlignmentFlag.AlignRight)
                self.tree.addTopLevelItem(item)
        self.tree.resizeColumnToContents(0)
        self.empty.update()

    def _on_item_changed(self, _item: QTreeWidgetItem, _column: int) -> None:
        self._checked = set(self.checked_inputs())
        self._update()

    def _check_all(self, checked: bool) -> None:
        ids = [item.data(0, _ID) for item in self._checkable_items()]
        self.set_checked(ids if checked else [])

    def _update(self) -> None:
        kind = self.analysis_type
        if kind is None:
            if self.family is not None:
                self.skeleton.set_problem("Choose an analysis.")
            self._show_about(None, None)
            return
        inputs = self.checked_inputs()
        form = self.forms[kind.id]
        form.set_inputs([(c.id, c.name) for c in kind.selected(self.table, inputs)])
        try:
            params = form.params()
        except ValueError as exc:
            self.skeleton.set_problem(f"{str(exc).capitalize()}.")
            return
        problem = kind.problem(self.table) or kind.check(self.table, inputs, params)
        fit = _curve_fit(kind)
        if fit is not None:
            form.set_point_count(fit.point_count(self.table, inputs, params))
        self._show_about(kind, params)
        self.summary.setText(kind.describe(self.table, inputs, params) if not problem else "")
        self.summary.setVisible(bool(self.summary.text()))
        self.skeleton.set_problem(problem)
        if problem is None and self._notice:
            self.skeleton.set_status(self._notice)

    # --- About this analysis -----------------------------------------------------------

    def _show_about(self, kind: AnalysisType | None, params: Params | None) -> None:
        fit = _curve_fit(kind) if kind is not None else None
        if fit is not None and params is not None:
            from curvis.formula.display import render_equation

            text = fit.equation_for(params)
            self.equation.setText(render_equation(text) if text else "")
            self.equation_note.setText(fit.equation_note)
            if kind is not None and kind.id == USER_FIT:
                points = fit.sketch_points(self.table, self.checked_inputs(), params)
                x, y = points if points is not None else (None, None)
                self.sketch.set_sketch(fit.sketch_data_with(params, x, y, self.constants))
            else:
                self.sketch.set_sketch(fit.sketch_data(params))
        else:
            self.equation.setText("")
            self.equation_note.setText("")
            self.sketch.set_sketch(None)
        hypothesis = kind.about.hypothesis_for(params) if kind and params else None
        self.hypothesis.setText(
            self._keyed("Null hypothesis", hypothesis.null if hypothesis else "")
        )
        self.assumptions.setText(self._keyed("Assumes", hypothesis.assumes if hypothesis else ""))
        self.use_when.setText(kind.about.use_when if kind else "")
        if kind is None:
            self.summary.setText("")
        for label in (
            self.equation,
            self.equation_note,
            self.hypothesis,
            self.assumptions,
            self.use_when,
        ):
            label.setVisible(bool(label.text()))

    def _keyed(self, key: str, text: str) -> str:
        """``key: text`` with the key in the PlaceholderText colour (rich text)."""
        if not text:
            return ""
        colour = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        return f'<span style="color:{colour}">{key}:</span> {html.escape(text)}'

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt API)
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "summary"):
            self._shown_family = None  # the list's quiet text takes the new palette
            if self.family is not None:
                self._fill_list(self.family)
                items = self._items_of(self._type_id) if self._type_id else []
                if items:
                    with QSignalBlocker(self.analysis_list):
                        self.analysis_list.setCurrentItem(items[0])
            self._update()

    # --- saved equations (user-defined fits) -------------------------------------------

    @property
    def equation_panel(self) -> EquationPanel | None:
        form = self.forms.get(USER_FIT)
        return form.equation if form is not None else None

    @property
    def equation_key(self) -> str:
        return self._equation_key

    def equation_rows(self) -> list[tuple[str, str]]:
        """(name, place) of the rows of the User-defined section, in order."""
        return [(name, note) for name, note, _key in self._equation_rows()]

    def _equation_rows(self) -> list[tuple[str, str, str]]:
        rows = [(s.equation.name, s.place.label, s.key) for s in self.library.entries()]
        if self._copy:
            from curvis.analysis.fit.user import equation_from_text

            try:
                name = equation_from_text(self._copy).name
            except ValueError:
                name = "Equation"
            rows.append((name or "Equation", "this analysis", ANALYSIS_COPY))
        return rows

    def _connect_equation_panel(self) -> None:
        """The equation buttons apply only where user-defined fits can be made."""
        self._show_new_equation()
        self._show_equation_state()

    def _show_new_equation(self) -> None:
        """*New equation* only beside the list that holds user-defined fits."""
        family = self._shown_family
        kinds = self.types.get(family, []) if family is not None else []
        shown = USER_FIT in self.forms and any(k.id == USER_FIT for k in kinds)
        self.new_equation_button.setVisible(shown)

    def _load_equation(self, text: str) -> None:
        """Choose the saved equation an edited analysis was made with, if it is saved
        unchanged; else its own copy."""
        from curvis.analysis.fit.user import equation_from_text

        try:
            copy = equation_from_text(text)
        except ValueError:
            self._equation_key = NEW_EQUATION
            return
        for saved in self.library.entries():
            if saved.equation == copy:
                self._equation_key = saved.key
                return
        self._copy = text
        self._equation_key = ANALYSIS_COPY

    def _saved(self) -> Saved | None:
        return self.library.find(self._equation_key)

    def current_equation(self) -> UserEquation | None:
        from curvis.analysis.fit.user_analysis import user_equation

        panel = self.equation_panel
        if panel is None:
            return None
        form = self.forms[USER_FIT]
        return user_equation(form.params())

    def _select_equation(self, key: str) -> None:
        """Make the row ``key`` the chosen equation: the form takes a copy of it."""
        from curvis.analysis.fit.user import equation_to_text

        panel = self.equation_panel
        if panel is None:
            return
        self._equation_key = key
        self._notice = ""
        saved = self._saved()
        if saved is not None:
            text = equation_to_text(saved.equation)
        elif key == ANALYSIS_COPY:
            text = self._copy
        else:
            text = ""
        panel.set_text(text)
        self.forms[USER_FIT].show_parameters()
        self._show_equation_state()

    def _show_equation_state(self) -> None:
        """Where the chosen equation is kept; Edit and Delete for a chosen equation."""
        panel = self.equation_panel
        if panel is None:
            self.edit_equation_button.hide()
            self.delete_equation_button.hide()
            return
        saved = self._saved()
        if saved is not None:
            where = f"Kept in {saved.place.label}."
        elif self._equation_key == ANALYSIS_COPY:
            where = "This analysis' own copy: it is not saved as an equation."
        else:
            where = ""
        panel.set_place(where)
        chosen = self._type_id == USER_FIT
        self.edit_equation_button.setVisible(chosen and bool(panel.text()))
        self.delete_equation_button.setVisible(chosen and saved is not None)

    def _refresh_list(self, key: str) -> None:
        """Show the User-defined section again and choose the row ``key``."""
        family = self.family
        self._select_equation(key)
        if family is None:
            return
        self._shown_family = None
        self._fill_list(family)
        items = self._items_of(USER_FIT)
        if not items:  # the last saved equation was deleted
            kind = self._default_type(family)
            if kind is not None:
                self._type_id = None
                self.analysis_list.setCurrentItem(self._items_of(kind.id)[0])
            return
        with QSignalBlocker(self.analysis_list):
            self.analysis_list.setCurrentItem(items[0])
        if self._type_id != USER_FIT:
            self._choose(USER_FIT)
        self._update()

    def _taken(self) -> dict[Any, list[str]]:
        from curvis.ui.equation_library import Place

        return {place: self.library.names(place) for place in Place}

    def _fail(self, text: str) -> None:
        self._notice = ""
        self._update()
        self.skeleton.set_status(text, Severity.ERROR)

    def new_equation(self) -> bool:
        """*New equation…*: type an equation and save it."""
        return self._open_equation(None)

    def edit_equation(self) -> bool:
        """*Edit…*: change the chosen equation (its copy, for an analysis' own)."""
        equation = self.current_equation()
        if equation is None:
            return self.new_equation()
        return self._open_equation(equation)

    def _open_equation(self, equation: UserEquation | None) -> bool:
        from curvis.core.commands import CommandError
        from curvis.ui.equation_dialogs import EquationDialog
        from curvis.ui.equation_library import Place

        saved = self._saved()
        dialog = EquationDialog(
            equation,
            self.constants,
            self._taken(),
            place=saved.place if saved is not None and equation is not None else Place.PROJECT,
            settings_allowed=self.library.has_settings,
            folder=self.library.folder,
            manage_constants=self.manage_constants,
            parent=self,
        )
        dialog.exec_dialog = self.exec_dialog
        try:
            accepted = self.exec_dialog(dialog)
            self.library.folder = dialog.folder
            if dialog.managed_constants is not None:
                self.constants = dict(dialog.managed_constants)
            if not accepted:
                return False
            edited, place = dialog.equation(), dialog.place
        finally:
            dialog.deleteLater()
        try:
            stored = self.library.save(edited, place)
            if saved is not None and equation is not None and place is not saved.place:
                self.library.delete(saved)  # moved to the other place
        except CommandError as exc:
            self._fail(str(exc))
            return False
        if self._equation_key == ANALYSIS_COPY and equation is not None:
            self._copy = ""
        self._refresh_list(stored.key)
        return True

    def delete_equation(self) -> bool:
        from curvis.core.commands import CommandError
        from curvis.ui.close_table_dialog import DeleteDialog
        from curvis.ui.equation_library import Place

        saved = self._saved()
        if saved is None:
            return False
        dialog = DeleteDialog(
            "Delete equation",
            f"Deleting “{saved.equation.name}” removes the saved equation. Fits made with "
            "it keep their own copy.",
            "Delete equation",
            parent=self,
        )
        if saved.place is Place.SETTINGS:
            dialog.undo_hint.setText("It is kept in the Settings, so Undo cannot bring it back.")
        try:
            if not self.exec_dialog(dialog):
                return False
        finally:
            dialog.deleteLater()
        try:
            self.library.delete(saved)
        except CommandError as exc:
            self._fail(str(exc))
            return False
        entries = self.library.entries()
        self._refresh_list(entries[0].key if entries else NEW_EQUATION)
        return True
