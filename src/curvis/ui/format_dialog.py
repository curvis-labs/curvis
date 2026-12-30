"""The Format dialog: change how a graph looks, with a live preview.

A workbench dialog (docs/DESIGN.md §1, mockup in docs/mockups/index.html, board 3):

- the sections as tabs: **Graph** (title, graph type, size, legend, and for bar-family graphs the
  clusters of category groups, individual values, violin ends and histogram bins),
  **Axes**, **Series** and **Colors and text** (color scheme, palette editor, chart
  font and text size) and **Annotations** (curvis.ui.annotations_page),
  each with one sentence on what it changes;
- the items to format on the left (the axes; the series, several at once, with Add…,
  Remove, Move up and Move down; the annotations, one at a time), their options on the
  right. Graph and Colors and text
  have nothing to pick, so their options take the left column;
- the **preview** on the right: the Graph panel's renderer drawing the edited spec.
  Options that change what is plotted (scales, error bars, series) recompute the plot
  data through the scheduler; the others redraw at once.

The dialog edits a copy of the graph's :class:`~curvis.charts.spec.ChartSpec` and
nothing else. The caller stores :attr:`FormatDialog.spec` with one
:func:`~curvis.core.edit_graph` command when the user clicks Apply; Cancel leaves the
graph as it was. A value that differs between the selected series shows "Mixed" and
stays as it is until it is changed.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import (
    QAbstractItemModel,
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QKeySequence, QMouseEvent, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.anchored import LookedUp
from curvis.analysis.base import Analysis, analysis_labels
from curvis.analysis.result import DEFAULT_P_DISPLAY, PDisplay, Result
from curvis.charts.annotations import PageFrame
from curvis.charts.axes import BAND_ALPHA, BOX_LINE_PT, ERROR_BAR_WIDTH_PT, tick_count
from curvis.charts.builder import (
    comparison_problem,
    correlation_spec,
    default_series_of,
    error_column_of,
    first_factor_name,
    graph_series_names,
    is_comparison,
    is_fit,
    legend_items,
    matrix_analyses,
    new_comparisons,
    two_way_analyses,
    with_fit,
    with_grouping,
    with_palette,
    with_scaling,
    with_value_options,
    with_y_axis,
)
from curvis.charts.colors import SCHEMES, ColorScheme
from curvis.charts.data import (
    ChartData,
    anchored_values,
    compute,
    data_key,
    draws_replicates,
    gather,
)
from curvis.charts.fonts import FONTS
from curvis.charts.legend_labels import LegendItem, label_runs, with_legend_label
from curvis.charts.parts import ChartPart
from curvis.charts.plot_types import (
    CHANGEABLE,
    STACKED_SPREADS,
    PlotType,
    plot_type,
    type_problem,
    with_plot_type,
)
from curvis.charts.richtext import TextSpan, spans_of
from curvis.charts.spec import (
    ASPECT_LABELS,
    ASPECT_PRESETS,
    CUSTOM_ASPECT,
    DEFAULT_AXIS_WIDTH_PT,
    DEFAULT_TICK_LENGTH_PT,
    DISTRIBUTION_VARIANTS,
    GROUPABLE_VARIANTS,
    HORIZONTAL_VARIANTS,
    MAX_AFFIX,
    MAX_AXIS_WIDTH_PT,
    MAX_BINS,
    MAX_BREAK_SHARE,
    MAX_DECIMALS,
    MAX_MINOR_TICKS,
    MAX_TEXT_SIZE,
    MAX_TICK_LENGTH_PT,
    MAX_TICKS,
    MIN_AXIS_WIDTH_PT,
    MIN_BREAK_SHARE,
    MIN_TEXT_SIZE,
    POINTS_VARIANTS,
    SECOND_AXIS_VARIANTS,
    VALUES_VARIANTS,
    ZERO_VARIANTS,
    AreaFill,
    AxisSpec,
    BinMode,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorBarStyle,
    ErrorDirection,
    ErrorDisplay,
    FitOverlay,
    Frame,
    Gridlines,
    Grouping,
    HistogramBins,
    LabelAngle,
    LegendPosition,
    LineStyle,
    NumberFormat,
    PLabel,
    Scale,
    Separator,
    SeriesSpec,
    Symbol,
    TextElement,
    TextStyle,
    TickDirection,
    YAxis,
    axis_lines_problem,
    fill_fits,
)
from curvis.core import MAX_GRAPH_NAME, Document, default_graph_names, graph_names
from curvis.data import Table
from curvis.data import series as _table_series
from curvis.ui.annotations_page import AnnotationsPage
from curvis.ui.dialogs import (
    FIELD_WIDTH,
    SPACING,
    DialogSkeleton,
    FittedStack,
    buddy_label,
    choice_tabs,
    columns,
    error_label,
    form_layout,
    secondary_label,
    set_tab_order,
    size_workbench,
)
from curvis.ui.heat_map_options import CellOptions, ColorScaleOptions
from curvis.ui.title_field import TitleField
from curvis.ui.toolbar_icons import toolbar_icon
from curvis.ui.value_options import ValueOptions
from curvis.ui.value_picker import ValueSource

if TYPE_CHECKING:
    from curvis.charts.render_qt.chart_view import ChartView
    from curvis.compute import Scheduler

GRAPH, AXES, SERIES, COLORS, ANNOTATIONS = range(5)
SECTIONS = ("Graph", "Axes", "Series", "Colors and text", "Annotations")
DESCRIPTIONS = (
    "The name, title, type, size and legend of the graph.",
    "Titles, ranges, labels and scales of the axes.",
    "Symbols, lines, colors, error bars, fitted curves and comparisons. Select several "
    "series to change them together.",
    "The colors, the font, and the size and style of the graph's text.",
    "Texts, arrows, lines, rectangles and bands on the graph.",
)
MIXED = "Mixed"
AUTO = "Auto"
OFF = "Off"
AUTO_SHARE = round(MIN_BREAK_SHARE * 100) - 1
"""The break share field's value that means Auto (shown as Auto)."""
SIZE_STEP = 0.5
"""Step of the text size fields, in points; one step below the smallest size is Auto."""
OTHER_COLOR = "Other…"
SYMBOL_LABELS = {
    Symbol.CIRCLE: "● Circle",
    Symbol.SQUARE: "■ Square",
    Symbol.TRIANGLE: "▲ Triangle",
    Symbol.DIAMOND: "◆ Diamond",
    Symbol.NONE: "None",
}
LINE_LABELS = {
    LineStyle.NONE: "None",
    LineStyle.SOLID: "— Solid",
    LineStyle.DASH: "– – Dashed",
    LineStyle.DOT: "··· Dotted",
}
HEAT_AXIS_NOTE = "The rows and columns of a heat map have names instead of numbers."
COLOR_BAR_NOTE = "The range sets which values get the first and the last color."
HEAT_SERIES_DESCRIPTION = "The columns of the heat map and their order."
CATEGORY_NOTE = "Bar graphs use only the color, error bars and legend of a series."
POINTS_NOTE = "The symbol and its size draw the individual values."
LABEL_TIP = (
    "The name in the legend. The column keeps its name; leave this blank to use it here again"
)
LEGEND_POSITION_TIP = (
    "Inside the plot puts the legend in a corner with no data in it; "
    "when every corner has data, it stays outside"
)
BOX_NOTE = "Box plots and violins use only the color and legend of a series."
HISTOGRAM_NOTE = "Histograms use only the color and legend of a series."
SCATTER_NOTE = "A column scatter uses the symbol, color, error bars and legend of a series."
STACKED_NOTE = "Stacked bars use the color, error bars and legend of a series."
STACKED_PERCENT_NOTE = "Stacked bars as 100% have no error bars."
BEFORE_AFTER_NOTE = "The lines go to the next series, in the line style and width of a series."
REPLICATES_NOTE = "Series that show every replicate have no error bars."
SURVIVAL_NOTE = "Survival curves are steps; Size sets the length of the ticks at censored times."
CATEGORY_AXIS_NOTE = "This axis shows the series by name."
COUNT_AXIS_NOTE = "This axis counts the values in each bin."
SHARE_AXIS_NOTE = "This axis shows the percentage of a series' values in each bin."
LEVEL_AXIS_NOTE = "The X axis of an interaction graph shows the levels of the first factor."
BAR_LOG_NOTE = "Bars start at 0, which a log axis cannot show."
HISTOGRAM_LOG_NOTE = "Histogram bins are equally wide, so this axis stays linear."
QQ_NOTE = "QQ plots use the symbol, color and legend of a series."
QQ_LOG_NOTE = "QQ plots compare values with a normal distribution, so this axis stays linear."
RESIDUAL_LOG_NOTE = "Residuals are above and below 0, so this axis stays linear."
Y_ANGLE_NOTE = "Y axis labels are always horizontal."
CATEGORY_TICKS_NOTE = "It has no gridlines, tick step or number options."
NONE = "None"
FIT_PREFIX = "fit:"
"""Item data of a fitted curve in the series list: the prefix and the analysis id."""
FIT_NOTE = "A fitted curve is drawn in the color of its series. Remove takes it off the graph."
COMPARISONS_KEY = "comparisons"
SURVIVAL_P_NOTE = (
    "The P value of the comparison is shown in an empty corner of the plot, as the "
    "Settings show P values. Remove takes it off the graph."
)
"""Item data of the comparison brackets in the series list."""
COMPARISONS_NOTE = (
    "Brackets join the groups the analysis compared. * P < 0.05, ** P < 0.01, "
    "*** P < 0.001. Remove takes them off the graph."
)
EVERY_SERIES_SHOWN = "Every series of the table is in the graph."
LAST_SERIES = "A graph needs at least one series."
PREVIEW_NODE = "format-preview"
SIZE_RANGE = (1.0, 50.0)
"""Smallest and largest custom page side, in cm."""
GRAPH_PALETTE = "graph"
"""Item data of the graph's own colors in the color scheme list."""
GROUPING_LABELS = {
    Grouping.NONE: "Not grouped",
    Grouping.BY_SERIES: "By series, colored by {factor}",
    Grouping.BY_CATEGORY: "By {factor}, colored by series",
}
STACK_LABELS = {
    Grouping.BY_SERIES: "By series, stacked by {factor}",
    Grouping.BY_CATEGORY: "By {factor}, stacked by series",
}


def grouping_labels(variant: ChartVariant, factor: str) -> dict[Grouping, str]:
    """The choices of *Clusters*. Each cluster of a stacked bar is a bar, so it has one."""
    labels = STACK_LABELS if variant is ChartVariant.STACKED_BAR else GROUPING_LABELS
    return {grouping: text.format(factor=factor) for grouping, text in labels.items()}


BIN_LABELS = {BinMode.AUTO: "Auto", BinMode.COUNT: "Number of bins", BinMode.WIDTH: "Bin width"}
GROUPING_NEEDS_CATEGORIES = "Put series in category groups to cluster them."

type Problem = str | None


COMBO_CHARACTERS = 14
"""Combo boxes whose items can be long (font notes, palette names) are this many
characters wide at least, not as wide as their longest item: the list shows every item
in full when it opens. Otherwise the widest section sets the dialog's minimum width."""


def _compact(combo: QComboBox) -> None:
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(COMBO_CHARACTERS)


def _swatch(color: str, size: int = 12) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


def _number(text: str) -> float | None:
    """The number typed in a range field, None when empty; ValueError otherwise."""
    text = text.strip().replace(",", ".")
    if not text or text.lower() == AUTO.lower():
        return None
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def _set_check(box: QCheckBox, on: bool, mixed: bool) -> None:
    """Tick ``box``, or show it partly ticked for a mixed selection."""
    with QSignalBlocker(box):
        box.setTristate(mixed)
        box.setCheckState(
            Qt.CheckState.PartiallyChecked
            if mixed
            else Qt.CheckState.Checked
            if on
            else Qt.CheckState.Unchecked
        )


def _fill_log_problem(series: Sequence[SeriesSpec], left: AxisSpec, right: AxisSpec) -> str | None:
    """Why the Y axes ``left`` and ``right`` cannot draw the fills of ``series``, or None."""
    if not all(fill_fits(s, left, right) for s in series):
        return "On a log Y axis the baseline must be above 0. Enter a baseline above 0."
    return None


def _format_limit(value: float | None) -> str:
    return "" if value is None else f"{value:.10g}"


FORMAT_HEIGHT = 680
FORMAT_MINIMUM_HEIGHT = 650
"""Height of the Format dialog by default and at least (it is as wide as any workbench)."""


class AxisChooser(QWidget):
    """The axes of a graph as a row of joined buttons, one checked (*X axis | Y axis*, and
    *Right Y axis* when the graph has one, :meth:`set_right_axis`, or the *Color bar* of a
    heat map, :meth:`set_color_bar`).

    A graph has only a few axes, so a list would waste the room the options need. The
    arrow keys move between the buttons, as in a group of radio buttons."""

    currentRowChanged = Signal(int)  # noqa: N815 (as QListWidget's, which it replaces)

    def __init__(self, names: Sequence[str]) -> None:
        super().__init__()
        self.setAccessibleName("Axis")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for row, name in enumerate(names):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setAccessibleName(name.replace("&", ""))
            button.setMinimumWidth(FIELD_WIDTH // 2 + SPACING * 4)
            self.group.addButton(button, row)
            layout.addWidget(button)
            self.buttons.append(button)
        self.buttons[0].setChecked(True)
        self.group.idToggled.connect(self._toggled)
        for keys, by in (("Left", -1), ("Right", 1), ("Up", -1), ("Down", 1)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda by=by: self._step(by))

    def _toggled(self, row: int, checked: bool) -> None:
        if checked:
            self.currentRowChanged.emit(row)

    def set_right_axis(self, on: bool) -> None:
        """Offer the right-hand Y axis or not; the left one is then named so."""
        self.buttons[1].setText("Left &Y axis" if on else "&Y axis")
        self.buttons[1].setAccessibleName("Left Y axis" if on else "Y axis")
        self.buttons[2].setVisible(on)

    def set_color_bar(self) -> None:
        """Offer the colour bar of a heat map in place of a right-hand Y axis."""
        self.set_right_axis(False)
        self.buttons[2].setText("Color bar")
        self.buttons[2].setAccessibleName("Color bar")
        self.buttons[2].setVisible(True)

    def _step(self, by: int) -> None:
        last = self.count() - (1 if self.buttons[-1].isHidden() else 0) - 1
        row = min(max(self.currentRow() + by, 0), last)
        self.setCurrentRow(row)
        self.buttons[row].setFocus()

    def count(self) -> int:
        return len(self.buttons)

    def currentRow(self) -> int:  # noqa: N802 (as QListWidget's)
        return self.group.checkedId()

    def setCurrentRow(self, row: int) -> None:  # noqa: N802 (as QListWidget's)
        self.buttons[row].setChecked(True)


class MixedSpinBox(QDoubleSpinBox):
    """A number field that can show "Mixed": its value is one step below the range."""

    def __init__(self, low: float, high: float, step: float, suffix: str = "") -> None:
        super().__init__()
        self._low = low
        self.setDecimals(2)
        self.setSingleStep(step)
        self.setRange(low - step, high)
        self.setSuffix(suffix)
        self.setSpecialValueText(MIXED)
        self.setMaximumWidth(FIELD_WIDTH)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)

    def set_mixed(self) -> None:
        self.setValue(self.minimum())

    @property
    def is_mixed(self) -> bool:
        return self.value() < self._low


EYE_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data of a series row: whether the series is shown (absent for rows without an eye)."""
EYE_SIZE = 20
EYE_MARGIN = 6


class SeriesListDelegate(QStyledItemDelegate):
    """Draws an eye at the right end of each series row: open while the series is shown
    on the graph, closed while it is hidden. Clicking it sends ``eye_clicked`` with the
    row's source, like clicking the series in the graph's legend."""

    eye_clicked = Signal(str)

    @staticmethod
    def eye_rect(row: QRect) -> QRect:
        return QRect(
            row.right() - EYE_MARGIN - EYE_SIZE + 1,
            row.top() + (row.height() - EYE_SIZE) // 2,
            EYE_SIZE,
            EYE_SIZE,
        )

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        shown = index.data(EYE_ROLE)
        if shown is None:
            super().paint(painter, option, index)
            return
        text_option = QStyleOptionViewItem(option)
        text_option.rect = option.rect.adjusted(0, 0, -(EYE_SIZE + 2 * EYE_MARGIN), 0)
        widget = option.widget
        style = widget.style() if widget is not None else QApplication.style()
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, widget)
        super().paint(painter, text_option, index)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        icon = toolbar_icon("series_shown" if shown else "series_hidden")
        mode = QIcon.Mode.Selected if selected else QIcon.Mode.Normal
        icon.paint(painter, self.eye_rect(option.rect), Qt.AlignmentFlag.AlignCenter, mode)

    def sizeHint(  # noqa: N802 (Qt API)
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        size = super().sizeHint(option, index)
        if index.data(EYE_ROLE) is not None:
            size.setWidth(size.width() + EYE_SIZE + 2 * EYE_MARGIN)
            size.setHeight(max(size.height(), EYE_SIZE + 4))
        return size

    def editorEvent(  # noqa: N802 (Qt API)
        self,
        event: QEvent,
        model: QAbstractItemModel,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        kinds = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick)
        if index.data(EYE_ROLE) is not None and isinstance(event, QMouseEvent):
            inside = self.eye_rect(option.rect).contains(event.position().toPoint())
            if inside and event.type() in kinds:
                return True  # the eye does not change the selection
            if inside and event.type() == QEvent.Type.MouseButtonRelease:
                self.eye_clicked.emit(str(index.data(Qt.ItemDataRole.UserRole)))
                return True
        return super().editorEvent(event, model, option, index)


class AutoSpinBox(QDoubleSpinBox):
    """A number field whose lowest value, one step below ``low``, is Auto (None), and
    that can show "Mixed" until a value is chosen."""

    def __init__(self, low: float, high: float, step: float, suffix: str = "") -> None:
        super().__init__()
        self.setDecimals(2)
        self.setSingleStep(step)
        self.setRange(low - step, high)
        self.setSuffix(suffix)
        self.setSpecialValueText(AUTO)
        self.setMaximumWidth(FIELD_WIDTH)
        self.is_mixed = False
        self.valueChanged.connect(self._chosen)

    def _chosen(self, _value: float) -> None:
        if self.is_mixed:
            self.is_mixed = False
            self.setSpecialValueText(AUTO)

    def set_mixed(self) -> None:
        with QSignalBlocker(self):
            self.is_mixed = True
            self.setSpecialValueText(MIXED)
            self.setValue(self.minimum())

    def set_auto_value(self, value: float | None) -> None:
        """Show ``value``, or Auto for None."""
        with QSignalBlocker(self):
            self.is_mixed = False
            self.setSpecialValueText(AUTO)
            self.setValue(self.minimum() if value is None else value)

    def auto_value(self) -> float | None:
        """The value, or None for Auto."""
        return None if self.value() <= self.minimum() else self.value()


DIRECTION_LABELS = {
    ErrorDirection.AUTO: "Auto",
    ErrorDirection.BOTH: "Both",
    ErrorDirection.ABOVE: "Above",
    ErrorDirection.BELOW: "Below",
}
HORIZONTAL_DIRECTION_LABELS = {
    **DIRECTION_LABELS,
    ErrorDirection.ABOVE: "Right",
    ErrorDirection.BELOW: "Left",
}


class MixedCombo(QComboBox):
    """A combo box of values that shows "Mixed" when the selection has several.

    The values are kept here, not as Qt item data, so enums and strings compare as
    Python values."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._values: list[object] = []

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        """At least the minimum. Qt keeps the minimum of the box while it was empty, which is
        wider than short choices need; a layout that goes by the hint alone then makes the
        box narrower than its minimum until it is laid out again."""
        return super().sizeHint().expandedTo(self.minimumSizeHint())

    def add_choice(self, text: str, value: object, icon: QIcon | None = None) -> None:
        self._values.append(value)
        if icon is None:
            self.addItem(text, len(self._values) - 1)
        else:
            self.addItem(icon, text, len(self._values) - 1)

    def clear_choices(self) -> None:
        self._values.clear()
        self.clear()

    def index_of(self, value: object) -> int:
        for row in range(self.count()):
            data = self.itemData(row)
            if isinstance(data, int) and data >= 0 and self._values[data] == value:
                return row
        return -1

    def set_value(self, value: object, *, mixed: bool = False) -> None:
        with QSignalBlocker(self):
            index = self.findData(-1)
            if index >= 0:
                self.removeItem(index)
            if mixed:
                self.insertItem(0, MIXED, -1)
                self.setCurrentIndex(0)
                return
            self.setCurrentIndex(max(self.index_of(value), 0))

    def value(self) -> object:
        data = self.currentData()
        return self._values[data] if isinstance(data, int) and data >= 0 else None


class SectionStack(QStackedWidget):
    """The options of the sections. Its height does not depend on its width: with a wrapped
    note on a page, Qt would take the preferred height of the page as the least one, and
    Windows makes a window as high as that."""

    def hasHeightForWidth(self) -> bool:  # noqa: N802 (Qt API)
        return False


class FormatDialog(QDialog):
    """Format the graph ``graph_id`` of ``document``.

    ``results`` are the analysis results by id (for fitted curves in the preview) and
    ``data`` the graph's current plot data, if the caller has it. With a ``scheduler``
    the preview's plot data is recomputed off the UI thread.
    """

    def __init__(
        self,
        document: Document,
        graph_id: str,
        *,
        scheduler: Scheduler | None = None,
        results: Mapping[str, Result] | None = None,
        data: ChartData | None = None,
        palettes: Sequence[ColorScheme] = (),
        parent: QWidget | None = None,
        p_display: PDisplay = DEFAULT_P_DISPLAY,
    ) -> None:
        super().__init__(parent)
        self._palettes = list(palettes)
        """The palettes the user saved in the Settings, offered next to the built-in ones."""
        self.document = document
        self._results: Mapping[str, Result] = results or {}
        self._p_display = p_display
        graph = document.graph(graph_id)
        # With its calculated values as they are now, not as they were when last stored.
        self.original: ChartSpec = graph.looked_up(self._anchored(graph))
        self.spec: ChartSpec = self.original
        self.table: Table = document.table(self.original.table_id)
        self._scheduler = scheduler
        self._data = data
        self._data_key = data_key(self.spec) if data is not None else None
        self._node = f"{PREVIEW_NODE}:{graph_id}"
        self._pending_key: object = None
        self._before_line_only: ChartSpec | None = None
        """The graph before it was made Line only, which gives its symbols back."""
        self._problems: dict[str, str] = {}
        self._names = self._series_names()
        self._labels = analysis_labels(document.analyses_of(self.table.id))
        self.setWindowTitle("Format graph")
        self._build()
        size_workbench(self)
        if scheduler is not None:
            scheduler.finished.connect(self._on_job_finished)
        self._load()
        # Every option is shown (DESIGN.md §12): the Format dialog is taller than the
        # other workbench dialogs.
        self.setMinimumHeight(FORMAT_MINIMUM_HEIGHT)
        self._fit_height()
        self.resize(self.width(), max(FORMAT_HEIGHT, self.minimumHeight()))
        self.set_section(GRAPH)
        self.title_edit.setFocus()
        self._refresh_preview()

    def _results_document(self) -> Document:
        """The document whose analyses the results are of."""
        return self.document

    def _anchored(self, spec: ChartSpec) -> LookedUp | None:
        return anchored_values(self._results_document(), spec, self._results, self._p_display)

    def _fit_height(self) -> None:
        """Never less high than the layout needs: fonts differ between systems (macOS needs
        a few pixels more), and the rows and notes shown depend on the graph and the tab."""
        need = self.minimumSizeHint().height()
        if need > self.minimumHeight():
            self.setMinimumHeight(need)

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:
            self._fit_height()
        return handled

    def _series_names(self) -> dict[str, str]:
        """The names of what the graph can draw, by source."""
        return graph_series_names(self.table, self.original)

    def _shows_eyes(self) -> bool:
        """Whether the series list has eyes (hiding a series is a legend click)."""
        return self.original.family in (ChartFamily.XY, ChartFamily.SURVIVAL)

    # --- building --------------------------------------------------------------------------

    def _build(self) -> None:
        self.skeleton = DialogSkeleton(self, "Apply")
        body = self.skeleton.body
        self.tabs = choice_tabs(self, "Format section")
        for name in SECTIONS:
            self.tabs.addTab(name)
        self.description = secondary_label(parent=self)
        body.addWidget(self.tabs)
        body.addWidget(self.description)
        # Every option of a section is on the left, in boxes, none of them collapsed; the
        # preview fills the right on every section, so it never moves (DESIGN.md §12).
        left, right = columns(body)
        self.left_stack = SectionStack()
        self.left_stack.addWidget(self._build_graph())
        self.left_stack.addWidget(self._build_axes_page())
        self.left_stack.addWidget(self._build_series_page())
        self.left_stack.addWidget(self._build_colors())
        preview = self._build_preview()
        self.annotations_page = AnnotationsPage(
            lambda: self.spec,
            self._apply,
            self._annotation_frame,
            self._ask_annotation_color,
            self.preview.annotation_width,
            ValueSource(
                self._results_document(), self.table.id, self._results, self._p_display, self
            ),
        )
        self.preview.rendered.connect(self.annotations_page.on_rendered)
        self.annotations_page.on_rendered()
        from curvis.charts.render_qt.annotation_editor import AnnotationMarker

        self.marker = AnnotationMarker(self.preview)
        self.marker.picked.connect(self.annotations_page.load)
        self.annotations_page.selection_changed.connect(self._mark_annotation)
        self.annotations_page.problem_changed.connect(self._on_annotation_problem)
        self.left_stack.addWidget(self.annotations_page)
        left.addWidget(self.left_stack, 1)
        right.addWidget(preview, 1)
        self.tabs.currentChanged.connect(self._on_section_changed)

    def _build_graph(self) -> QGroupBox:
        box = QGroupBox("Graph")
        outer = QVBoxLayout(box)
        form = form_layout()
        self.graph_form = form
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(MAX_GRAPH_NAME)
        self.name_edit.setPlaceholderText(self._default_name)
        self.name_edit.setToolTip("The graph's name in the Graph panel; not drawn on the graph")
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        self.title_field = TitleField("Title")
        self.title_edit = self.title_field.edit
        form.addRow(buddy_label("&Title", self.title_edit), self.title_field)
        self.type_combo = QComboBox()
        _compact(self.type_combo)
        self._fill_types()
        form.addRow(buddy_label("T&ype", self.type_combo), self.type_combo)
        row = QHBoxLayout()
        row.setSpacing(0)
        self.aspect_group = QButtonGroup(self)
        self.aspect_buttons: dict[str, QPushButton] = {}
        texts = {"tall": "Ta&ll", "wide": "&Wide", "square": "S&quare", CUSTOM_ASPECT: "&Custom"}
        for key in (*ASPECT_PRESETS, CUSTOM_ASPECT):
            button = QPushButton(texts[key])
            button.setCheckable(True)
            button.setAccessibleName(f"Size: {ASPECT_LABELS[key]}")
            if key in ASPECT_PRESETS:
                width, height = ASPECT_PRESETS[key]
                button.setToolTip(f"{width:g} × {height:g} cm")
            self.aspect_group.addButton(button)
            self.aspect_buttons[key] = button
            row.addWidget(button)
        row.addStretch(1)
        form.addRow(QLabel("Page"), row)
        size_row = QHBoxLayout()
        self.width_spin = QDoubleSpinBox()
        self.height_spin = QDoubleSpinBox()
        for spin, name in ((self.width_spin, "Width"), (self.height_spin, "Height")):
            spin.setRange(*SIZE_RANGE)
            spin.setDecimals(1)
            spin.setSingleStep(0.5)
            spin.setSuffix(" cm")
            spin.setMaximumWidth(FIELD_WIDTH)
            spin.setAccessibleName(f"{name} in cm")
        size_row.addWidget(self.width_spin)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_spin)
        size_row.addStretch(1)
        form.addRow(buddy_label("Si&ze", self.width_spin), size_row)
        self.show_legend = QCheckBox("Show le&gend")
        form.addRow("", self.show_legend)
        self.legend_position = QComboBox()
        _compact(self.legend_position)
        for position in LegendPosition:
            self.legend_position.addItem(position.label, position)
        self.legend_position.setToolTip(LEGEND_POSITION_TIP)
        self.legend_position_label = buddy_label("Legend &place", self.legend_position)
        form.addRow(self.legend_position_label, self.legend_position)
        self.show_bands = QCheckBox("Show confidence band&s")
        self.show_bands.setToolTip("The 95% confidence band of each survival curve")
        form.addRow("", self.show_bands)
        form.setRowVisible(self.show_bands, self.original.family is ChartFamily.SURVIVAL)
        # Interaction graphs and correlation matrices: which analysis of the table they draw.
        matrix = self.original.variant is ChartVariant.CORRELATION_MATRIX
        self.anova_combo = QComboBox()
        self.anova_combo.setAccessibleName("Correlation drawn" if matrix else "Two-way ANOVA drawn")
        found = matrix_analyses if matrix else two_way_analyses
        for analysis in found(self.table, self.document.analyses):
            self.anova_combo.addItem(self._labels[analysis.id], analysis.id)
        self.anova_label = buddy_label("&Analysis" if matrix else "A&NOVA", self.anova_combo)
        form.addRow(self.anova_label, self.anova_combo)
        interaction = self.original.family is ChartFamily.INTERACTION
        form.setRowVisible(self.anova_combo, interaction or matrix)
        self.cells = CellOptions(
            form,
            row_names="&Row names",
            columns="Col&umns",
            scaling="Scal&e values",
            values="Show the &values",
            indent=True,
            parent=self,
        )
        self.cells.chosen.connect(self._on_cell_option)
        self._build_bar_options(form)
        outer.addLayout(form)
        outer.addStretch(1)
        self.name_edit.textEdited.connect(self._on_name_edited)
        self.title_edit.textEdited.connect(lambda _t: self._on_title_edited())
        self.aspect_group.buttonClicked.connect(self._on_aspect_clicked)
        self.width_spin.valueChanged.connect(lambda _v: self._on_size_changed())
        self.height_spin.valueChanged.connect(lambda _v: self._on_size_changed())
        self.show_legend.toggled.connect(self._on_show_legend)
        self.legend_position.activated.connect(
            lambda _i: self._edit(
                legend_position=LegendPosition(self.legend_position.currentData())
            )
        )
        self.show_bands.toggled.connect(lambda on: self._edit(show_bands=on))
        self.anova_combo.currentIndexChanged.connect(lambda _i: self._on_anova_chosen())
        self.type_combo.activated.connect(lambda _i: self._on_type_chosen())
        return box

    def _fill_types(self) -> None:
        """The graph types this graph can be changed to; the others are listed disabled
        with the reason (as in the Plot window)."""
        from PySide6.QtGui import QStandardItemModel

        combo = self.type_combo
        shown = plot_type(self.original)
        if shown not in CHANGEABLE:
            combo.addItem(shown.label, shown)
            combo.setEnabled(False)
            combo.setToolTip(type_problem(self.table, PlotType.BAR, (), self.original) or "")
            return
        model = combo.model()
        assert isinstance(model, QStandardItemModel)
        for kind in CHANGEABLE:
            combo.addItem(kind.label, kind)
            problem = type_problem(self.table, kind, (), self.original)
            if problem:
                item = model.item(combo.count() - 1)
                item.setEnabled(False)
                item.setToolTip(f"{problem}.")

    def _on_type_chosen(self) -> None:
        kind = PlotType(self.type_combo.currentData())
        shown = plot_type(self.spec)
        if kind is shown:
            return
        if shown is not PlotType.LINE_ONLY:
            self._before_line_only = self.spec
        try:
            spec = with_plot_type(self.spec, kind, self.table, self._before_line_only)
        except ValueError as exc:
            self._problems["graph"] = str(exc)
            self._show_problem()
            return
        self._problems.pop("graph", None)
        self._apply(spec)
        self._load()
        self._on_section_changed(self.tabs.currentIndex())

    def _build_bar_options(self, form: Any) -> None:
        """The options of bar-family graphs, shown for the variants they apply to
        (:meth:`_show_variant_options`)."""
        factor = self.table.category_factor or "category"
        self.grouping = QComboBox()
        _compact(self.grouping)
        self._factor = factor
        self.grouping_label = buddy_label("Cl&usters", self.grouping)
        form.addRow(self.grouping_label, self.grouping)
        has_categories = any(s.category_id is not None for s in _table_series(self.table)) and bool(
            self.table.category_groups
        )
        self.grouping.setEnabled(has_categories)
        self.grouping.setToolTip("" if has_categories else GROUPING_NEEDS_CATEGORIES)
        self.show_points = QCheckBox("Show individual &values")
        self.show_points.setToolTip("Draw each value as a symbol over the bar, box or violin")
        form.addRow("", self.show_points)
        self.violin_trim = QCheckBox("Tri&m violins at the smallest and largest value")
        self.violin_trim.setToolTip(
            "Off: the outline reaches three bandwidths further, as R's density() does"
        )
        form.addRow("", self.violin_trim)
        self.values = ValueOptions(
            form,
            show_as="S&how as",
            points="P&oints",
            cumulative="Cum&ulative",
            mean="Show m&ean",
            indent=True,
            parent=self,
        )
        self.bin_mode = QComboBox()
        for mode, text in BIN_LABELS.items():
            self.bin_mode.addItem(text, mode)
        self.bin_mode.setToolTip("Auto chooses the bins as R's hist() does")
        self.bin_count = QSpinBox()
        self.bin_count.setRange(1, MAX_BINS)
        self.bin_count.setMaximumWidth(FIELD_WIDTH)
        self.bin_count.setAccessibleName("Number of bins")
        bins_row = QHBoxLayout()
        bins_row.addWidget(self.bin_mode)
        bins_row.addWidget(self.bin_count)
        bins_row.addStretch(1)
        self.bins_label = buddy_label("&Bins", self.bin_mode)
        form.addRow(self.bins_label, bins_row)
        self._bins_row = bins_row
        self.bin_width = QLineEdit()
        self.bin_start = QLineEdit()
        width_row = QHBoxLayout()
        for edit, name in ((self.bin_width, "Bin width"), (self.bin_start, "First bin starts at")):
            edit.setMaximumWidth(FIELD_WIDTH)
            edit.setAccessibleName(name)
        width_row.addWidget(self.bin_width)
        self.bin_start_label = buddy_label("sta&rting at", self.bin_start)
        width_row.addWidget(self.bin_start_label)
        width_row.addWidget(self.bin_start)
        width_row.addStretch(1)
        self.bin_width_label = buddy_label("Wi&dth", self.bin_width)
        form.addRow(self.bin_width_label, width_row)
        self._width_row = width_row
        self.grouping.activated.connect(lambda _i: self._on_grouping_chosen())
        self.show_points.toggled.connect(lambda on: self._edit(show_points=on))
        self.values.chosen.connect(self._on_value_option)
        self.violin_trim.toggled.connect(lambda on: self._edit(violin_trim=on))
        self.bin_mode.activated.connect(lambda _i: self._edit_bins())
        self.bin_count.valueChanged.connect(lambda _v: self._edit_bins())
        self.bin_width.textEdited.connect(lambda _t: self._edit_bins())
        self.bin_start.textEdited.connect(lambda _t: self._edit_bins())

    def _show_variant_options(self) -> None:
        """Show the Graph options that the graph's current type uses. Whole rows are
        hidden, so the ones not shown take no space."""
        variant = self.spec.variant
        form = self.graph_form
        form.setRowVisible(self.grouping, variant in GROUPABLE_VARIANTS)
        with QSignalBlocker(self.grouping):
            self.grouping.clear()
            for choice, text in grouping_labels(variant, self._factor).items():
                self.grouping.addItem(text, choice)
            self.grouping.setCurrentIndex(max(0, self.grouping.findData(self.spec.grouping)))
        self.values.load(self.spec, self.table)
        self.cells.load(self.spec, self.table)
        heat = self.spec.family is ChartFamily.HEAT_MAP
        self.show_legend.setText("Show color &bar" if heat else "Show le&gend")
        form.setRowVisible(self.legend_position, not heat)
        form.setRowVisible(self.show_points, variant in POINTS_VARIANTS)
        form.setRowVisible(self.violin_trim, variant is ChartVariant.VIOLIN)
        histogram = variant is ChartVariant.HISTOGRAM
        form.setRowVisible(self._bins_row, histogram)
        form.setRowVisible(self._width_row, histogram)

    def _on_value_option(self, name: str, on: bool) -> None:
        """The titles, ranges and series options that depend on it follow."""
        self._apply(with_value_options(self.spec, self.table, **{name: on}))
        self._load()
        self._on_section_changed(self.tabs.currentIndex())

    def _on_cell_option(self, name: str, value: Any) -> None:
        if name == "scaling":  # the colours and the colour bar follow
            spec = with_scaling(self.spec, value, self.table)
        else:
            spec = replace(self.spec, heat_map=replace(self.spec.heat_map, **{name: value}))
        self._apply(spec)
        self.color_scale.load(spec.heat_map)

    def _build_axes_page(self) -> QWidget:
        """The axis chooser, then the chosen axis' options and the graph's lines."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        chooser_row = QHBoxLayout()
        self.axes_list = AxisChooser(("&X axis", "&Y axis", "Right Y axis"))
        self.axes_list.set_right_axis(False)
        chooser_row.addWidget(QLabel("Axis"))
        chooser_row.addWidget(self.axes_list)
        chooser_row.addStretch(1)
        layout.addLayout(chooser_row)
        self.axes_list.currentRowChanged.connect(lambda _r: self._load_axis())
        title_box = QGroupBox("Title and scale")
        title_layout = QVBoxLayout(title_box)
        title_layout.addWidget(self._build_axis_options())
        layout.addWidget(title_box)
        ticks_box, lines_box = self._build_tick_options()
        layout.addWidget(ticks_box)
        layout.addWidget(lines_box)
        layout.addStretch(1)
        return page

    def _build_axis_options(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = form_layout()
        self.axis_title_field = TitleField("Axis title")
        self.axis_title = self.axis_title_field.edit
        form.addRow(buddy_label("&Title", self.axis_title), self.axis_title_field)
        range_row = QHBoxLayout()
        self.axis_from = QLineEdit()
        self.axis_to = QLineEdit()
        for edit, name in ((self.axis_from, "From"), (self.axis_to, "To")):
            edit.setPlaceholderText(AUTO)
            edit.setMaximumWidth(FIELD_WIDTH)
            edit.setAccessibleName(f"Range {name.lower()}")
        range_row.addWidget(self.axis_from)
        range_row.addWidget(buddy_label("t&o", self.axis_to))
        range_row.addWidget(self.axis_to)
        range_row.addStretch(1)
        form.addRow(buddy_label("&From", self.axis_from), range_row)
        self.axis_labels = QCheckBox("Show la&bels")
        self.label_angle = QComboBox()
        self.label_angle.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for angle in LabelAngle:
            self.label_angle.addItem(angle.label, angle.value)
        self.label_angle.setToolTip("Auto turns the labels when they do not fit side by side")
        labels_row = QHBoxLayout()
        labels_row.addWidget(self.axis_labels)
        labels_row.addSpacing(SPACING)
        labels_row.addWidget(buddy_label("Label a&ngle", self.label_angle))
        labels_row.addWidget(self.label_angle)
        labels_row.addStretch(1)
        form.addRow("", labels_row)
        scale_row = QHBoxLayout()
        self.linear = QRadioButton("L&inear")
        self.log = QRadioButton("Lo&g")
        self.scale_group = QButtonGroup(self)
        self.scale_group.addButton(self.linear)
        self.scale_group.addButton(self.log)
        scale_row.addWidget(self.linear)
        scale_row.addWidget(self.log)
        scale_row.addSpacing(SPACING)
        self.reverse = QCheckBox("Re&verse")
        self.reverse.setToolTip("Values run from high to low")
        scale_row.addWidget(self.reverse)
        scale_row.addStretch(1)
        form.addRow(QLabel("Scale"), scale_row)
        layout.addLayout(form)
        self.axis_note = secondary_label()
        layout.addWidget(self.axis_note)
        self.axis_title.textEdited.connect(lambda _t: self._edit_axis())
        self.axis_from.textEdited.connect(lambda _t: self._edit_axis())
        self.axis_to.textEdited.connect(lambda _t: self._edit_axis())
        self.axis_labels.toggled.connect(lambda _on: self._edit_axis())
        self.label_angle.activated.connect(lambda _i: self._edit_axis())
        self.linear.toggled.connect(lambda _on: self._edit_axis())
        self.reverse.toggled.connect(lambda _on: self._edit_axis())
        return page

    def _build_tick_options(self) -> tuple[QGroupBox, QGroupBox]:
        """Ticks, number format and break of the chosen number axis (SPEC.md, Graphs),
        and the frame and lines, which are the whole graph's."""
        ticks_box = QGroupBox("Ticks and numbers")
        lines_box = QGroupBox("Lines (all axes)")
        form = form_layout()
        step_row = QHBoxLayout()
        self.major_step = QLineEdit()
        self.major_step.setPlaceholderText(AUTO)
        self.major_step.setMaximumWidth(FIELD_WIDTH)
        self.step_unit = QLabel("decades")
        self.minor_ticks = QComboBox()
        self.minor_ticks.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.minor_ticks.setToolTip("Minor ticks between each two major ticks")
        # Related fields share a row, so the page fits the dialog without scrolling.
        step_row.addWidget(self.major_step)
        step_row.addWidget(self.step_unit)
        step_row.addSpacing(SPACING)
        step_row.addWidget(buddy_label("Minor ti&cks", self.minor_ticks))
        step_row.addWidget(self.minor_ticks)
        step_row.addStretch(1)
        step_box = QVBoxLayout()
        step_box.setSpacing(0)
        step_box.addLayout(step_row)
        self.step_error = error_label()
        self.step_error.setVisible(False)
        step_box.addWidget(self.step_error)
        form.addRow(buddy_label("&Major step", self.major_step), step_box)
        format_row = QHBoxLayout()
        self.number_format = QComboBox()
        self.number_format.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.decimals = QSpinBox()
        self.decimals.setRange(0, MAX_DECIMALS)
        self.decimals.setAccessibleName("Decimals")
        self.decimals.setToolTip("Decimals of each label")
        self.separator = QComboBox()
        self.separator.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for separator in Separator:
            self.separator.addItem(separator.label, separator.value)
        self.separator.setToolTip("Between each three digits, from 10 000 on")
        format_row.addWidget(self.number_format)
        format_row.addWidget(self.decimals)
        format_row.addStretch(1)
        form.addRow(buddy_label("N&umber format", self.number_format), format_row)
        affix_row = QHBoxLayout()
        self.prefix = QLineEdit()
        self.suffix = QLineEdit()
        for edit in (self.prefix, self.suffix):
            edit.setMaxLength(MAX_AFFIX)
            edit.setMaximumWidth(FIELD_WIDTH // 2)  # usually a unit or a sign
        self.suffix.setToolTip("Added after every label, such as % or h")
        affix_row.addWidget(self.prefix)
        affix_row.addWidget(buddy_label("&Suffix", self.suffix))
        affix_row.addWidget(self.suffix)
        affix_row.addSpacing(SPACING)
        affix_row.addWidget(buddy_label("Se&parator", self.separator))
        affix_row.addWidget(self.separator)
        affix_row.addStretch(1)
        form.addRow(buddy_label("Pr&efix", self.prefix), affix_row)
        self.gridlines = QComboBox()
        self.gridlines.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for grid in Gridlines:
            self.gridlines.addItem(grid.label, grid.value)
        self.gridlines.setToolTip("Lines across the plot at the ticks of this axis")
        grid_row = QHBoxLayout()
        grid_row.addWidget(self.gridlines)
        grid_row.addStretch(1)
        form.addRow(buddy_label("Gri&dlines", self.gridlines), grid_row)
        break_box = self._build_break_row()
        form.addRow(buddy_label("Brea&k", self.break_from), break_box)
        # The frame and the ticks' direction are the whole graph's.
        self.frame = QComboBox()
        self.tick_direction = QComboBox()
        for combo, choices in ((self.frame, Frame), (self.tick_direction, TickDirection)):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            for choice in choices:
                combo.addItem(choice.label, choice.value)
        self.frame.setToolTip("Box adds lines on the top and the right")
        self.tick_direction.setToolTip("Which way the ticks of all axes point")
        # One row for both, so the page fits the dialog's minimum height.
        graph_row = QHBoxLayout()
        graph_row.addWidget(self.frame)
        graph_row.addSpacing(SPACING)
        graph_row.addWidget(buddy_label("Tick di&rection", self.tick_direction))
        graph_row.addWidget(self.tick_direction)
        graph_row.addStretch(1)
        QVBoxLayout(ticks_box).addLayout(form)
        lines_form = form_layout()
        lines_form.addRow(buddy_label("Fr&ame", self.frame), graph_row)
        lines_row = self._build_lines_row()
        lines_form.addRow(buddy_label("Line &width", self.axis_width), lines_row)
        QVBoxLayout(lines_box).addLayout(lines_form)
        self._fill_tick_choices(log=False)
        self.major_step.textEdited.connect(lambda _t: self._edit_axis())
        self.minor_ticks.activated.connect(lambda _i: self._edit_axis())
        self.number_format.activated.connect(lambda _i: self._edit_axis())
        self.decimals.valueChanged.connect(lambda _v: self._edit_axis())
        self.separator.activated.connect(lambda _i: self._edit_axis())
        self.prefix.textEdited.connect(lambda _t: self._edit_axis())
        self.suffix.textEdited.connect(lambda _t: self._edit_axis())
        self.gridlines.activated.connect(lambda _i: self._edit_axis())
        self.break_from.textEdited.connect(lambda _t: self._edit_axis())
        self.break_to.textEdited.connect(lambda _t: self._edit_axis())
        self.break_share.valueChanged.connect(lambda _v: self._edit_axis())
        self.axis_width.textEdited.connect(lambda _t: self._edit_axis_lines())
        self.tick_length.textEdited.connect(lambda _t: self._edit_axis_lines())
        self.frame.activated.connect(
            lambda _i: self._edit(frame=Frame(str(self.frame.currentData())))
        )
        self.tick_direction.activated.connect(
            lambda _i: self._edit(
                tick_direction=TickDirection(str(self.tick_direction.currentData()))
            )
        )
        return ticks_box, lines_box

    def _build_lines_row(self) -> QVBoxLayout:
        """The width of the axis lines and the length of the ticks, both the whole
        graph's (empty: Auto), and the reason a value is refused under them."""
        row = QHBoxLayout()
        self.axis_width = QLineEdit()
        self.tick_length = QLineEdit()
        for edit in (self.axis_width, self.tick_length):
            edit.setPlaceholderText(AUTO)
            edit.setMaximumWidth(FIELD_WIDTH)
        self.axis_width.setToolTip(
            f"Axis lines, frame and ticks, {MIN_AXIS_WIDTH_PT:g} to {MAX_AXIS_WIDTH_PT:g} pt"
            f" (Auto: {DEFAULT_AXIS_WIDTH_PT:g} pt)"
        )
        self.tick_length.setToolTip(
            f"Major ticks, 0 to {MAX_TICK_LENGTH_PT:g} pt (Auto: {DEFAULT_TICK_LENGTH_PT:g} pt);"
            " minor ticks are two thirds as long"
        )
        row.addWidget(self.axis_width)
        row.addWidget(QLabel("pt"))
        row.addSpacing(SPACING)
        row.addWidget(buddy_label("Tick lengt&h", self.tick_length))
        row.addWidget(self.tick_length)
        row.addWidget(QLabel("pt"))
        row.addStretch(1)
        box = QVBoxLayout()
        box.setSpacing(0)
        box.addLayout(row)
        self.lines_error = error_label()
        self.lines_error.setVisible(False)
        box.addWidget(self.lines_error)
        return box

    def _edit_axis_lines(self) -> None:
        """Apply the typed line width and tick length, or show why they are refused."""
        try:
            width = _number(self.axis_width.text())
            length = _number(self.tick_length.text())
        except ValueError:
            problem: str | None = "Enter a number, or leave it empty for Auto."
        else:
            problem = axis_lines_problem(width, length)
            if problem is not None:
                problem = f"{problem.capitalize()}."
        self.lines_error.setText(problem or "")
        self.lines_error.setVisible(problem is not None)
        if problem is not None:
            self._problems["lines"] = problem
            self._show_problem()
            return
        self._problems.pop("lines", None)
        self._edit(axis_width=width, tick_length=length)

    def _build_break_row(self) -> QVBoxLayout:
        """From and to of the axis break (Off when both are empty), the lower part's
        share, and the reason a break is refused under them."""
        row = QHBoxLayout()
        self.break_from = QLineEdit()
        self.break_to = QLineEdit()
        for edit, name in ((self.break_from, "Break from"), (self.break_to, "Break to")):
            edit.setPlaceholderText(OFF)
            edit.setMaximumWidth(FIELD_WIDTH * 2 // 3)
            edit.setAccessibleName(name)
        self.break_from.setToolTip("Values from here to the To value are left out")
        self.break_to.setToolTip("The first value shown above the break")
        self.break_share = QSpinBox()
        # The value below the lowest share is Auto: in proportion to the values shown.
        self.break_share.setRange(AUTO_SHARE, round(MAX_BREAK_SHARE * 100))
        self.break_share.setSpecialValueText(AUTO)
        self.break_share.setSuffix("%")
        self.break_share.setToolTip(
            "How much of the axis the part below the break takes (Auto: in proportion)"
        )
        row.addWidget(self.break_from)
        row.addWidget(QLabel("to"))
        row.addWidget(self.break_to)
        row.addSpacing(SPACING)
        row.addWidget(buddy_label("&Lower part", self.break_share))
        row.addWidget(self.break_share)
        row.addStretch(1)
        box = QVBoxLayout()
        box.setSpacing(0)
        box.addLayout(row)
        self.break_error = error_label()
        self.break_error.setVisible(False)
        box.addWidget(self.break_error)
        return box

    def _fill_tick_choices(self, log: bool) -> None:
        """The minor tick and number format choices of a linear or a log axis."""
        with QSignalBlocker(self.minor_ticks):
            self.minor_ticks.clear()
            self.minor_ticks.addItem(AUTO, None)
            self.minor_ticks.addItem(NONE, 0)
            if not log:
                for n in range(1, MAX_MINOR_TICKS + 1):
                    self.minor_ticks.addItem(str(n), n)
        with QSignalBlocker(self.number_format):
            self.number_format.clear()
            for fmt in NumberFormat:
                if fmt is not NumberFormat.POWERS or log:
                    self.number_format.addItem(fmt.label, fmt.value)
        self._log_choices = log
        self.step_unit.setVisible(log)
        self.major_step.setToolTip(
            "Decades between major ticks" if log else "The step between major ticks"
        )

    def _load_ticks(self, axis: AxisSpec) -> None:
        log = axis.scale is Scale.LOG
        self._fill_tick_choices(log)
        step = axis.major_step
        with QSignalBlocker(self.major_step):
            self.major_step.setText("" if step is None else _format_limit(step))
        for combo, value in (
            (self.minor_ticks, axis.minor_ticks),
            (self.number_format, axis.number_format.value),
            (self.separator, axis.separator.value),
            (self.gridlines, axis.gridlines.value),
            (self.frame, self.spec.frame.value),
            (self.tick_direction, self.spec.tick_direction.value),
        ):
            with QSignalBlocker(combo):
                combo.setCurrentIndex(max(0, combo.findData(value)))
        with QSignalBlocker(self.decimals):
            self.decimals.setValue(axis.decimals)
        self.decimals.setEnabled(axis.number_format is NumberFormat.DECIMALS)
        for edit, text in ((self.prefix, axis.prefix), (self.suffix, axis.suffix)):
            with QSignalBlocker(edit):
                edit.setText(text)
        self._show_step_problem(None)
        for end, limit in ((self.break_from, axis.break_from), (self.break_to, axis.break_to)):
            with QSignalBlocker(end):
                end.setText(_format_limit(limit))
        with QSignalBlocker(self.break_share):
            share = axis.break_share
            self.break_share.setValue(AUTO_SHARE if share is None else round(share * 100))
        self.break_share.setEnabled(axis.has_break)
        self._show_break_problem(None)
        for edit, points in (
            (self.axis_width, self.spec.axis_width),
            (self.tick_length, self.spec.tick_length),
        ):
            with QSignalBlocker(edit):
                edit.setText(_format_limit(points))
        self.lines_error.setVisible(False)
        self._problems.pop("lines", None)

    def _show_step_problem(self, problem: str | None) -> None:
        self.step_error.setText(problem or "")
        self.step_error.setVisible(problem is not None)
        if problem is None:
            self._problems.pop("ticks", None)
        else:
            self._problems["ticks"] = problem

    def _show_break_problem(self, problem: str | None) -> None:
        self.break_error.setText(problem or "")
        self.break_error.setVisible(problem is not None)
        if problem is None:
            self._problems.pop("break", None)
        else:
            self._problems["break"] = problem

    def _break_options(
        self, key: str, minimum: float | None, maximum: float | None
    ) -> dict[str, Any] | None:
        """The break in the fields (None, None when both are empty: Off), or None if it
        is refused (the reason is shown under it)."""
        problem: str | None = None
        start = end = None
        try:
            start = _number(self.break_from.text())
            end = _number(self.break_to.text())
        except ValueError:
            problem = "Enter numbers for the break, or leave both empty for no break."
        if problem is None and (start is None) != (end is None):
            problem = "Enter both a From and a To value for the break."
        if problem is None and start is not None and end is not None:
            span = self._axis_range(key, minimum, maximum)
            if self.log.isChecked():
                problem = "A log axis cannot have a break. Clear the break or choose Linear."
            elif start >= end:
                problem = "Enter a break From value below its To value."
            elif span is not None and not span[0] < start < end < span[1]:
                low, high = (f"{v:.6g}" for v in span)
                problem = f"Enter a break inside the axis range, {low} to {high}."
        self._show_break_problem(problem)
        on = start is not None and end is not None
        self.break_share.setEnabled(on)
        if problem is not None:
            return None
        share = self.break_share.value()
        return {
            "break_from": start,
            "break_to": end,
            "break_share": None if share == AUTO_SHARE or not on else share / 100,
        }

    def _axis_range(
        self, key: str, minimum: float | None, maximum: float | None
    ) -> tuple[float, float] | None:
        """The range of the axis in plot coordinates (log10 on a log axis): the typed
        ends, else those the preview drew."""
        layout = self.preview.layout_
        if layout is None:
            return None
        drawn = {"x_axis": layout.x, "y_axis": layout.y, "y2_axis": layout.y2}[key]
        if drawn is None:  # the preview has not drawn the right-hand Y axis yet
            return None
        low, high = drawn.low, drawn.high
        log = self.log.isChecked()
        if minimum is not None:
            low = math.log10(minimum) if log else minimum
        if maximum is not None:
            high = math.log10(maximum) if log else maximum
        return (low, high) if low < high else None

    def _tick_options(
        self, key: str, minimum: float | None, maximum: float | None
    ) -> dict[str, Any] | None:
        """The tick and number options in the fields, or None if the step is refused
        (the reason is shown under it)."""
        log = self.log.isChecked()
        text = self.major_step.text().strip()
        step: float | None = None
        problem: str | None = None
        try:
            step = _number(text)
        except ValueError:
            problem = "Enter a number for the step, or leave it empty for Auto."
        if step is not None and problem is None:
            span = self._axis_range(key, minimum, maximum)
            if not (math.isfinite(step) and step > 0):
                problem = "Enter a step above 0."
            elif log and step != int(step):
                problem = "Enter a whole number of decades."
            elif span is not None and tick_count(*span, step) > MAX_TICKS:
                problem = f"This step gives more than {MAX_TICKS} ticks. Enter a larger step."
        self._show_step_problem(problem)
        if problem is not None:
            return None
        fmt = NumberFormat(str(self.number_format.currentData()))
        self.decimals.setEnabled(fmt is NumberFormat.DECIMALS)
        minor = self.minor_ticks.currentData()
        return {
            "major_step": step,
            "minor_ticks": None if minor is None else int(minor),
            "number_format": fmt,
            "decimals": self.decimals.value(),
            "separator": Separator(str(self.separator.currentData())),
            "prefix": self.prefix.text(),
            "suffix": self.suffix.text(),
            "gridlines": Gridlines(str(self.gridlines.currentData())),
            "reversed": self.reverse.isChecked(),
        }

    def _fit_ticks_to_scale(self, scale: Scale) -> None:
        """After a change of scale, drop the options the new scale has no use for (a
        step of 0.5 decades, 4 minor ticks, or powers of ten on a linear axis)."""
        log = scale is Scale.LOG
        if log == self._log_choices:
            return
        try:
            step = _number(self.major_step.text())
        except ValueError:
            step = None
        minor = self.minor_ticks.currentData()
        fmt = NumberFormat(str(self.number_format.currentData()))
        self._fill_tick_choices(log)
        if log and step is not None and step != int(step):
            with QSignalBlocker(self.major_step):
                self.major_step.setText("")
        if fmt is NumberFormat.POWERS and not log:
            fmt = NumberFormat.AUTO
        for combo, value in ((self.minor_ticks, minor), (self.number_format, fmt.value)):
            with QSignalBlocker(combo):
                combo.setCurrentIndex(max(0, combo.findData(value)))

    def _build_series_page(self) -> QWidget:
        """The series list (it takes the height left), then the options of the selected
        series, or of the comparisons."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._build_series_list(), 1)
        self.options = FittedStack()
        self.options.addWidget(self._build_series_options())
        self.options.addWidget(self._build_comparison_options())
        # The options keep their height; the list gives way, down to three rows (it
        # scrolls), and takes any height the dialog gains.
        self.options.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.options)
        return page

    def _build_series_list(self) -> QGroupBox:
        box = QGroupBox("Series")
        layout = QVBoxLayout(box)
        self.series_list = QListWidget()
        self.series_list.setAccessibleName("Series")
        self.series_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # hiding a series is a legend click on XY and survival graphs; the eyes in the
        # list do the same, also from the keyboard (Space)
        self.eyes = self._shows_eyes()
        self.series_delegate = SeriesListDelegate(self.series_list)
        self.series_delegate.eye_clicked.connect(lambda source: self.toggle_shown([source]))
        self.series_list.setItemDelegate(self.series_delegate)
        if self.eyes:
            self.series_list.setToolTip(
                "The eye shows or hides a series on the graph, like clicking it in the "
                "legend. Space does the same for the selected series."
            )
            space = QShortcut(QKeySequence(Qt.Key.Key_Space), self.series_list)
            space.setContext(Qt.ShortcutContext.WidgetShortcut)
            space.activated.connect(lambda: self.toggle_shown(self.selected_sources()))
        layout.addWidget(self.series_list, 1)
        self.series_list.setMinimumHeight(3 * (EYE_SIZE + 4) + 2 * self.series_list.frameWidth())
        self.selection_note = secondary_label()
        # One short line. A wrapping label would make the page's layout share its
        # height out evenly, squeezing the options instead of the list.
        self.selection_note.setWordWrap(False)
        layout.addWidget(self.selection_note)
        buttons = QHBoxLayout()
        self.add_button = QPushButton("&Add…")
        self.add_menu = QMenu(self.add_button)
        self.add_button.setMenu(self.add_menu)
        self.remove_button = QPushButton("&Remove")
        self.up_button = QPushButton("Move &up")
        self.down_button = QPushButton("Move &down")
        for button in (self.add_button, self.remove_button, self.up_button, self.down_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.series_list.itemSelectionChanged.connect(self._load_series_options)
        self.add_menu.aboutToShow.connect(self._fill_add_menu)
        self.remove_button.clicked.connect(self.remove_selected)
        self.up_button.clicked.connect(lambda: self.move_selected(-1))
        self.down_button.clicked.connect(lambda: self.move_selected(1))
        for keys, by in (("Alt+Up", -1), ("Alt+Down", 1)):
            shortcut = QShortcut(QKeySequence(keys), self.series_list)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(lambda by=by: self.move_selected(by))
        return box

    def _build_series_options(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        look_box = QGroupBox("Symbol and line")
        form = form_layout()
        self.in_legend = QCheckBox("Show in le&gend")
        # Only XY graphs have a second Y axis; it shares a row, so the page gets no higher.
        self.y_axis_side = MixedCombo()
        for side in YAxis:
            self.y_axis_side.add_choice(side.label, side)
        self.y_axis_side.setToolTip(
            "Right draws the series on a second Y axis, with its own title, range and scale"
        )
        self.y_axis_label = buddy_label("Y a&xis", self.y_axis_side)
        legend_row = QHBoxLayout()
        legend_row.addWidget(self.in_legend)
        legend_row.addSpacing(SPACING)
        legend_row.addWidget(self.y_axis_label)
        legend_row.addWidget(self.y_axis_side)
        legend_row.addStretch(1)
        form.addRow("", legend_row)
        self.label_field = TitleField("Legend label")
        self.label_edit = self.label_field.edit
        self.label_edit.setToolTip(LABEL_TIP)
        form.addRow(buddy_label("&Legend label", self.label_edit), self.label_field)
        symbol_row = QHBoxLayout()
        self.symbol = MixedCombo()
        for symbol, text in SYMBOL_LABELS.items():
            self.symbol.add_choice(text, symbol)
        self.symbol_size = MixedSpinBox(1.0, 30.0, 0.5, " pt")
        symbol_row.addWidget(self.symbol)
        symbol_row.addWidget(buddy_label("Si&ze", self.symbol_size))
        symbol_row.addWidget(self.symbol_size)
        symbol_row.addStretch(1)
        form.addRow(buddy_label("Sy&mbol", self.symbol), symbol_row)
        line_row = QHBoxLayout()
        self.line_style = MixedCombo()
        for style, text in LINE_LABELS.items():
            self.line_style.add_choice(text, style)
        self.line_width = MixedSpinBox(0.0, 10.0, 0.25, " pt")
        line_row.addWidget(self.line_style)
        line_row.addWidget(buddy_label("&Width", self.line_width))
        line_row.addWidget(self.line_width)
        line_row.addStretch(1)
        form.addRow(buddy_label("Line st&yle", self.line_style), line_row)
        self.color = MixedCombo()
        form.addRow(buddy_label("C&olor", self.color), self.color)
        QVBoxLayout(look_box).addLayout(form)
        layout.addWidget(look_box)
        # Always shown; off while the selected series have no error bars.
        self.error_section = QGroupBox("Error bars")
        error_form = form_layout()
        self.error_bars = MixedCombo()
        self.error_direction = MixedCombo()
        self.error_direction.setToolTip(
            "Auto: bars away from zero, points and column scatter both ways"
        )
        error_row = QHBoxLayout()
        error_row.addWidget(self.error_bars)
        error_row.addSpacing(SPACING)
        error_row.addWidget(buddy_label("Direc&tion", self.error_direction))
        error_row.addWidget(self.error_direction)
        error_row.addStretch(1)
        error_form.addRow(buddy_label("&Error bars", self.error_bars), error_row)
        self.error_show_as = MixedCombo()
        for display in ErrorDisplay:
            self.error_show_as.add_choice(display.label, display)
        self.error_show_as.setToolTip(
            "Band: a shaded area from the lower to the upper end of each error bar (XY graphs)"
        )
        show_row = QHBoxLayout()
        show_row.addWidget(self.error_show_as)
        show_row.addStretch(1)
        error_form.addRow(buddy_label("Show a&s", self.error_show_as), show_row)
        # Only XY graphs draw bands; other graphs keep the box as it was.
        error_form.setRowVisible(show_row, self.original.family is ChartFamily.XY)
        self.error_width = AutoSpinBox(0.25, 10.0, 0.25, " pt")
        self.error_width.setToolTip("Auto: as the graph type draws them")
        self.error_caps = AutoSpinBox(0.0, 30.0, 0.5, " pt")
        self.error_caps.setToolTip("Width of the caps; 0 draws none")
        look_row = QHBoxLayout()
        look_row.addWidget(self.error_width)
        look_row.addWidget(buddy_label("Ca&ps", self.error_caps))
        look_row.addWidget(self.error_caps)
        look_row.addStretch(1)
        error_form.addRow(buddy_label("Line w&idth", self.error_width), look_row)
        self.error_color = MixedCombo()
        error_form.addRow(buddy_label("&Color", self.error_color), self.error_color)
        QVBoxLayout(self.error_section).addLayout(error_form)
        layout.addWidget(self.error_section)
        layout.addWidget(self._build_fill_box())
        self.series_note = secondary_label()
        layout.addWidget(self.series_note)
        self.in_legend.clicked.connect(lambda on: self._edit_series(in_legend=bool(on)))
        self.y_axis_side.activated.connect(lambda _i: self._on_y_axis_chosen())
        self.label_edit.textEdited.connect(lambda _t: self._on_label_edited())
        self.symbol.activated.connect(lambda _i: self._edit_series(symbol=self.symbol.value()))
        self.symbol_size.valueChanged.connect(self._on_size_value)
        self.line_style.activated.connect(
            lambda _i: self._edit_series(line_style=self.line_style.value())
        )
        self.line_width.valueChanged.connect(self._on_width_value)
        self.color.activated.connect(self._on_color_chosen)
        self.error_bars.activated.connect(self._on_error_bars_chosen)
        self.error_direction.activated.connect(
            lambda _i: self._edit_error_style(direction=self.error_direction.value())
        )
        self.error_width.valueChanged.connect(self._on_error_width)
        self.error_caps.valueChanged.connect(
            lambda _v: self._edit_error_style(cap_width=self.error_caps.auto_value())
        )
        self.error_color.activated.connect(self._on_error_color_chosen)
        self.error_show_as.activated.connect(
            lambda _i: self._edit_error_style(show_as=self.error_show_as.value())
        )
        return page

    def _build_fill_box(self) -> QWidget:
        """The Fill box (XY graphs only): the area between the line and a baseline."""
        self.fill_section = QGroupBox("Fill")
        form = form_layout()
        self.fill_on = QCheckBox("Fill to a &baseline")
        self.fill_on.setToolTip("Shade the area between the line and a horizontal baseline")
        form.addRow("", self.fill_on)
        self.fill_baseline = QLineEdit()
        self.fill_baseline.setToolTip("The Y value of the baseline")
        self.fill_baseline.setMaximumWidth(FIELD_WIDTH)
        self.fill_baseline_label = buddy_label("Baseli&ne", self.fill_baseline)
        baseline_row = QHBoxLayout()
        baseline_row.addWidget(self.fill_baseline)
        baseline_row.addStretch(1)
        form.addRow(self.fill_baseline_label, baseline_row)
        self.fill_color = MixedCombo()
        self.fill_color.setToolTip("Choose Other… to set the opacity in the color picker")
        self.fill_color_label = buddy_label("&Fill color", self.fill_color)
        form.addRow(self.fill_color_label, self.fill_color)
        self.fill_below = QCheckBox("Ot&her color below")
        self.fill_below.setToolTip("Shade the area below the baseline in a second color")
        self.fill_below_color = MixedCombo()
        self.fill_below_color.setAccessibleName("Color below the baseline")
        below_row = QHBoxLayout()
        below_row.addWidget(self.fill_below)
        below_row.addWidget(self.fill_below_color)
        below_row.addStretch(1)
        form.addRow("", below_row)
        box = QVBoxLayout(self.fill_section)
        box.addLayout(form)
        self.fill_error = error_label()
        self.fill_error.setVisible(False)
        box.addWidget(self.fill_error)
        self.fill_section.setVisible(self.original.family is ChartFamily.XY)
        self.fill_on.clicked.connect(lambda on: self._edit_fill(on=bool(on)))
        self.fill_baseline.textEdited.connect(lambda _t: self._on_fill_baseline())
        self.fill_color.activated.connect(lambda _i: self._on_fill_color_chosen(below=False))
        self.fill_below.clicked.connect(self._on_fill_below)
        self.fill_below_color.activated.connect(lambda _i: self._on_fill_color_chosen(below=True))
        return self.fill_section

    def _fill_widgets(self) -> list[QWidget]:
        return [
            self.fill_baseline_label,
            self.fill_baseline,
            self.fill_color_label,
            self.fill_color,
            self.fill_below,
            self.fill_below_color,
        ]

    def _load_fill(self, styles: Sequence[SeriesSpec]) -> None:
        """Show the fill of the selected series."""
        self.fill_section.setVisible(self.spec.family is ChartFamily.XY)
        fills = [s.fill for s in styles]
        if not fills:
            self.fill_on.setEnabled(False)
            for widget in self._fill_widgets():
                widget.setEnabled(False)
            return
        self.fill_on.setEnabled(True)

        def common(get: Callable[[AreaFill], Any]) -> tuple[Any, bool]:
            values = {get(f) for f in fills}
            return next(iter(values)), len(values) > 1

        on, mixed_on = common(lambda f: f.on)
        _set_check(self.fill_on, on, mixed_on)
        if "fill" not in self._problems:
            baseline, mixed = common(lambda f: f.baseline)
            try:
                typed = _number(self.fill_baseline.text())
            except ValueError:
                typed = None
            if mixed or typed != baseline:  # keep the text as typed ("12." while typing)
                with QSignalBlocker(self.fill_baseline):
                    self.fill_baseline.setText("" if mixed else f"{baseline:.10g}")
            self.fill_baseline.setPlaceholderText(MIXED if mixed else "")
        two, mixed_two = common(lambda f: f.below_color is not None)
        _set_check(self.fill_below, two, mixed_two)
        self._fill_fill_colors(styles, below=False)
        self._fill_fill_colors(styles, below=True)
        filled = any(f.on for f in fills)
        for widget in self._fill_widgets():
            widget.setEnabled(filled)
        self.fill_below_color.setEnabled(filled and all(f.below_color for f in fills))

    def _fill_fill_colors(self, styles: Sequence[SeriesSpec], *, below: bool) -> None:
        """The choices of a fill colour combo, each with its opacity ("#1d3557, 40%")."""
        combo = self.fill_below_color if below else self.fill_color
        colors = {(s.fill.below_color if below else s.fill.color) for s in styles}
        opacities = {(s.fill.below_opacity if below else s.fill.opacity) for s in styles}
        opacity = next(iter(opacities))
        shown = BAND_ALPHA if opacity is None else opacity
        suffix = "" if len(opacities) > 1 else f", {round(shown * 100)}%"
        with QSignalBlocker(combo):
            combo.clear_choices()
            if not below:
                combo.add_choice(f"{AUTO} ({round(shown * 100)}%)" if suffix else AUTO, None)
            chosen = sorted(c for c in colors if c is not None)
            for color in dict.fromkeys([*self.spec.palette.series, *chosen]):
                combo.add_choice(f"{color}{suffix}", color, _swatch(color))
            combo.add_choice(OTHER_COLOR, OTHER_COLOR)
        combo.set_value(next(iter(colors)), mixed=len(colors) > 1)

    def _edit_fill(self, **changes: Any) -> None:
        """Change the fill of the selected series; a fill a log Y axis cannot draw is
        refused with the reason under the box."""
        if any(v is MIXED for v in changes.values()):
            return
        chosen = set(self.selected_sources())
        styles = tuple(
            replace(s, fill=replace(s.fill, **changes)) if s.source in chosen else s
            for s in self.spec.series
        )
        problem = _fill_log_problem(styles, self.spec.y_axis, self.spec.y2_axis)
        self._show_fill_problem(problem)
        if problem is None:
            self._apply(replace(self.spec, series=styles))
        else:
            self._show_problem()
        self._load_series_options()

    def _show_fill_problem(self, problem: str | None) -> None:
        self.fill_error.setText(problem or "")
        self.fill_error.setVisible(problem is not None)
        if problem is None:
            self._problems.pop("fill", None)
        else:
            self._problems["fill"] = problem

    def _on_fill_baseline(self) -> None:
        try:
            value = _number(self.fill_baseline.text())
        except ValueError:
            value = math.nan
        if value is None or not math.isfinite(value):
            self._show_fill_problem("Enter a number for the baseline.")
            self._show_problem()
            return
        self._edit_fill(baseline=value)

    def _on_fill_below(self, on: bool) -> None:
        if not on:
            self._edit_fill(below_color=None, below_opacity=None)
            return
        # Each series takes the palette colour after its own fill colour.
        chosen = set(self.selected_sources())
        palette = list(self.spec.palette.series)
        styles = []
        for s in self.spec.series:
            if s.source in chosen and s.fill.below_color is None:
                above = s.fill.color or s.color
                at = palette.index(above) if above in palette else -1
                after = [palette[(at + k) % len(palette)] for k in range(1, len(palette) + 1)]
                below = next((c for c in after if c != above), self.spec.palette.ink)
                s = replace(s, fill=replace(s.fill, below_color=below))
            styles.append(s)
        self._apply(replace(self.spec, series=tuple(styles)))
        self._load_series_options()

    def _on_fill_color_chosen(self, *, below: bool) -> None:
        combo = self.fill_below_color if below else self.fill_color
        if combo.currentData() == -1:
            return  # "Mixed"
        value = combo.value()
        key, alpha_key = ("below_color", "below_opacity") if below else ("color", "opacity")
        if value == OTHER_COLOR:
            styles = self._selected_styles()
            if not styles:
                return
            first = styles[0]
            color = (first.fill.below_color if below else first.fill.color) or first.color
            opacity = first.fill.below_opacity if below else first.fill.opacity
            start = QColor(color)
            start.setAlphaF(BAND_ALPHA if opacity is None else opacity)
            picked = self._ask_band_color(start)
            if picked is None:
                self._load_series_options()
                return
            self._edit_fill(**{key: picked[0], alpha_key: picked[1]})
            return
        self._edit_fill(**{key: value})

    def _build_comparison_options(self) -> QWidget:
        page = QGroupBox("Comparisons")
        layout = QVBoxLayout(page)
        form = form_layout()
        self.comparison_label = QComboBox()
        for choice in PLabel:
            self.comparison_label.addItem(choice.label, choice)
        self.comparison_text_label = buddy_label("Te&xt", self.comparison_label)
        form.addRow(self.comparison_text_label, self.comparison_label)
        self.show_ns = QCheckBox("Show &non-significant pairs (ns)")
        form.addRow("", self.show_ns)
        layout.addLayout(form)
        self.comparison_note = secondary_label(COMPARISONS_NOTE)
        layout.addWidget(self.comparison_note)
        self.comparison_label.activated.connect(lambda _i: self._edit_comparisons())
        self.show_ns.clicked.connect(lambda _on: self._edit_comparisons())
        return page

    def _edit_comparisons(self) -> None:
        comparisons = self.spec.comparisons
        if comparisons is None:
            return
        label = self.comparison_label.currentData()
        changed = replace(
            comparisons,
            label=PLabel(label) if label is not None else comparisons.label,
            show_ns=self.show_ns.isChecked(),
        )
        if changed != comparisons:
            self._apply(replace(self.spec, comparisons=changed))

    def _load_comparison_options(self) -> None:
        comparisons = self.spec.comparisons
        if comparisons is None:
            return
        with QSignalBlocker(self.comparison_label):
            self.comparison_label.setCurrentIndex(self.comparison_label.findData(comparisons.label))
        with QSignalBlocker(self.show_ns):
            self.show_ns.setChecked(comparisons.show_ns)
        survival = self.spec.family is ChartFamily.SURVIVAL
        for widget in (self.comparison_label, self.comparison_text_label, self.show_ns):
            widget.setVisible(not survival)
        problem = comparison_problem(self.spec)
        note = f"{problem}." if problem else SURVIVAL_P_NOTE if survival else COMPARISONS_NOTE
        self.comparison_note.setText(note)

    def _build_colors(self) -> QGroupBox:
        box = QGroupBox("Colors and text")
        outer = QVBoxLayout(box)
        form = form_layout()
        self.scheme_combo = QComboBox()
        _compact(self.scheme_combo)
        self.edit_colors = QPushButton("Edit c&olors…")
        self.edit_colors.setToolTip("Change the colors of this graph's palette")
        scheme_row = QHBoxLayout()
        scheme_row.addWidget(self.scheme_combo)
        scheme_row.addWidget(self.edit_colors)
        scheme_row.addStretch(1)
        form.addRow(buddy_label("Color sc&heme", self.scheme_combo), scheme_row)
        self.color_scale = ColorScaleOptions()
        self.color_scale.changed.connect(lambda heat: self._edit(heat_map=heat))
        self.color_scale.problem_changed.connect(self._on_color_problem)
        self._colors_form, self._scheme_row = form, scheme_row
        self.font_combo = QComboBox()
        _compact(self.font_combo)
        for font in FONTS.values():
            text = f"{font.family} ({font.note})" if font.note else font.family
            self.font_combo.addItem(text, font.id)
        form.addRow(buddy_label("Chart &font", self.font_combo), self.font_combo)
        self.text_size = QDoubleSpinBox()
        self.text_size.setRange(MIN_TEXT_SIZE, MAX_TEXT_SIZE)
        self.text_size.setDecimals(1)
        self.text_size.setSingleStep(0.5)
        self.text_size.setSuffix(" pt")
        self.text_size.setMaximumWidth(FIELD_WIDTH)
        size_label = buddy_label("Chart text si&ze", self.text_size)
        form.addRow(size_label, self.text_size)
        # Its fields are in line with those under it.
        self.color_scale.scale_label.setMinimumWidth(size_label.sizeHint().width())
        outer.addWidget(self.color_scale)
        outer.addLayout(form)
        outer.addWidget(self._build_text_styles())
        self.scheme_note = secondary_label(
            "A new color scheme recolors the series in turn. Your own palettes are "
            "made in Settings, New graphs."
        )
        outer.addWidget(self.scheme_note)
        outer.addStretch(1)
        self.scheme_combo.activated.connect(lambda _i: self._on_scheme_chosen())
        self.edit_colors.clicked.connect(self.edit_palette)
        self.font_combo.activated.connect(
            lambda _i: self._edit(font=str(self.font_combo.currentData()))
        )
        self.text_size.valueChanged.connect(lambda v: self._edit(text_size=float(v)))
        return box

    def _on_color_problem(self, problem: str) -> None:
        if problem:
            self._problems["colors"] = problem
        elif self._problems.pop("colors", None) is None:
            return
        self._show_problem()

    def _build_text_styles(self) -> QWidget:
        """The size, bold and italic of each kind of text (SPEC.md, Graphs: text styles)."""
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(4, 1)
        for column, header in enumerate(("Size", "Bold", "Italic"), start=1):
            grid.addWidget(secondary_label(header), 0, column)
        self.style_sizes: dict[TextElement, QDoubleSpinBox] = {}
        self.style_bold: dict[TextElement, QCheckBox] = {}
        self.style_italic: dict[TextElement, QCheckBox] = {}
        mnemonics = {
            TextElement.TITLE: "Ti&tle",
            TextElement.AXIS_TITLES: "&Axis titles",
            TextElement.TICK_LABELS: "Tic&k labels",
            TextElement.LEGEND: "&Legend",
        }
        for row, element in enumerate(TextElement, start=1):
            size = QDoubleSpinBox()
            size.setRange(MIN_TEXT_SIZE - SIZE_STEP, MAX_TEXT_SIZE)
            size.setDecimals(1)
            size.setSingleStep(SIZE_STEP)
            size.setSuffix(" pt")
            size.setSpecialValueText(AUTO)
            size.setMaximumWidth(FIELD_WIDTH)
            size.setToolTip(
                "Auto: 1.2 × the chart text size"
                if element is TextElement.TITLE
                else "Auto: the chart text size"
            )
            bold, italic = QCheckBox(), QCheckBox()
            bold.setAccessibleName(f"{element.label} bold")
            italic.setAccessibleName(f"{element.label} italic")
            label = buddy_label(mnemonics[element], size)
            grid.addWidget(label, row, 0)
            if element is TextElement.LEGEND:
                self._legend_style_row = (label, size, bold, italic)
            grid.addWidget(size, row, 1)
            grid.addWidget(bold, row, 2, Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(italic, row, 3, Qt.AlignmentFlag.AlignCenter)
            self.style_sizes[element] = size
            self.style_bold[element] = bold
            self.style_italic[element] = italic
            size.valueChanged.connect(lambda _v, e=element: self._edit_text_style(e))
            bold.toggled.connect(lambda _on, e=element: self._edit_text_style(e))
            italic.toggled.connect(lambda _on, e=element: self._edit_text_style(e))
        return page

    def _build_preview(self) -> QGroupBox:
        from curvis.charts.render_qt.chart_view import ChartView

        box = QGroupBox("Preview")
        layout = QVBoxLayout(box)
        self.preview: ChartView = ChartView()
        self.preview.setAccessibleName("Preview of the graph")
        self.preview.setMinimumHeight(100)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.preview, 1)
        return box

    # --- sections --------------------------------------------------------------------------

    def set_section(self, section: int) -> None:
        self.tabs.setCurrentIndex(section)
        self._on_section_changed(section)

    def _on_section_changed(self, section: int) -> None:
        heat = self.spec.family is ChartFamily.HEAT_MAP
        self.description.setText(
            HEAT_SERIES_DESCRIPTION if heat and section == SERIES else DESCRIPTIONS[section]
        )
        self.left_stack.setCurrentIndex(section)
        if section == AXES:
            self._load_axis()
        elif section == SERIES:
            self.options.setCurrentIndex(0)
            self._load_series_options()
        elif section == ANNOTATIONS:
            self.annotations_page.load()  # the palette or the axes may have changed
        self._mark_annotation()
        self._set_focus_order(section)

    def _mark_annotation(self, _id: str = "") -> None:
        """Show in the preview which annotation the options are for."""
        self.marker.active = self.tabs.currentIndex() == ANNOTATIONS
        found = self.annotations_page.selected if self.marker.active else None
        self.marker.select(found.id if found is not None else "")

    def show_part(self, part: ChartPart, series: Sequence[str] = ()) -> None:
        """Open on the options of what the user pointed at in the graph: the title, an axis,
        or the series, with those whose sources are in ``series`` selected."""
        if part is ChartPart.TITLE:
            self.set_section(GRAPH)
            self.title_edit.setFocus()
        elif part is ChartPart.GRAPH:
            self.set_section(SERIES)
            if any(s.source in series for s in self.spec.series):
                self.select_series(series)
                # The keyboard goes on from the one pointed at, and the list shows it.
                first = self.series_list.selectedItems()[0]
                self.series_list.setCurrentItem(first, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.series_list.setFocus()
        else:
            rows = {
                ChartPart.X_AXIS: 0,
                ChartPart.Y2_AXIS: 2 if self.spec.has_right_axis else 1,
                ChartPart.COLOR_BAR: 2,
            }
            self.axes_list.setCurrentRow(rows.get(part, 1))
            self.set_section(AXES)
            self.axis_title.setFocus()

    def show_annotation(self, annotation_id: str) -> None:
        """Open on the annotation with this id."""
        self.set_section(ANNOTATIONS)
        self.annotations_page.load(annotation_id)
        self.annotations_page.list.setFocus()

    def _annotation_frame(self) -> PageFrame | None:
        """Where the plot is on the preview's page. None until its data are there: the axes
        do not have their ranges yet, so a new annotation would get the wrong values."""
        return self.preview.page_frame() if self.preview_ready() else None

    def _on_annotation_problem(self, problem: str) -> None:
        if problem:
            self._problems["annotations"] = problem
        elif self._problems.pop("annotations", None) is None:
            return
        self._show_problem()

    def _ask_annotation_color(self, start: QColor) -> str | None:
        """Ask for the colour of an annotation (tests replace this)."""
        color = QColorDialog.getColor(start, self, "Annotation color")
        return color.name() if color.isValid() else None

    def _set_focus_order(self, section: int) -> None:
        widgets: list[QWidget] = [self.tabs]
        if section == GRAPH:
            widgets += [
                self.name_edit,
                self.title_edit,
                self.type_combo,
                *self.aspect_buttons.values(),
                self.width_spin,
                self.height_spin,
                self.show_legend,
                self.legend_position,
                self.show_bands,
                self.anova_combo,
                *self.cells.widgets,
                self.grouping,
                self.show_points,
                self.violin_trim,
                *self.values.widgets,
                self.bin_mode,
                self.bin_count,
                self.bin_width,
                self.bin_start,
            ]
        elif section == AXES:
            widgets += [
                *self.axes_list.buttons,
                self.axis_title,
                self.axis_from,
                self.axis_to,
                self.axis_labels,
                self.label_angle,
                self.linear,
                self.log,
                self.reverse,
                self.major_step,
                self.minor_ticks,
                self.number_format,
                self.decimals,
                self.separator,
                self.prefix,
                self.suffix,
                self.gridlines,
                self.break_from,
                self.break_to,
                self.break_share,
                self.frame,
                self.tick_direction,
                self.axis_width,
                self.tick_length,
            ]
        elif section == SERIES:
            widgets += [
                self.series_list,
                self.add_button,
                self.remove_button,
                self.up_button,
                self.down_button,
                self.in_legend,
                self.y_axis_side,
                self.label_edit,
                self.symbol,
                self.symbol_size,
                self.line_style,
                self.line_width,
                self.color,
                self.error_bars,
                self.error_direction,
                self.error_show_as,
                self.error_width,
                self.error_caps,
                self.error_color,
                self.comparison_label,
                self.show_ns,
            ]
        elif section == ANNOTATIONS:
            widgets += self.annotations_page.focus_order()
        else:
            widgets += self.color_scale.widgets
            widgets += [self.scheme_combo, self.edit_colors, self.font_combo, self.text_size]
            for element in TextElement:
                widgets += [
                    self.style_sizes[element],
                    self.style_bold[element],
                    self.style_italic[element],
                ]
        assert self.skeleton.ok_button is not None
        widgets.append(self.skeleton.ok_button)
        set_tab_order(widgets)

    # --- loading the spec into the fields ---------------------------------------------------

    def _load(self) -> None:
        spec = self.spec
        with QSignalBlocker(self.name_edit):
            if self.name_edit.text() != spec.name:
                self.name_edit.setText(spec.name)
        with QSignalBlocker(self.title_edit):
            self.title_edit.set_title(spec.title, spec.title_spans)
        self.aspect_buttons[spec.aspect_ratio].setChecked(True)
        width, height = spec.page_size_cm
        for spin, value in ((self.width_spin, width), (self.height_spin, height)):
            with QSignalBlocker(spin):
                spin.setValue(value)
            spin.setEnabled(spec.aspect_ratio == CUSTOM_ASPECT)
        with QSignalBlocker(self.show_legend):
            self.show_legend.setChecked(spec.show_legend)
        with QSignalBlocker(self.legend_position):
            self.legend_position.setCurrentIndex(
                max(0, self.legend_position.findData(spec.legend_position))
            )
        self.legend_position.setEnabled(spec.show_legend)
        self.legend_position_label.setEnabled(spec.show_legend)
        with QSignalBlocker(self.show_bands):
            self.show_bands.setChecked(spec.show_bands)
        with QSignalBlocker(self.anova_combo):
            self.anova_combo.setCurrentIndex(self.anova_combo.findData(spec.analysis_id))
        self._show_type()
        self._show_variant_options()
        self._fill_schemes()
        heat = spec.family is ChartFamily.HEAT_MAP
        self.color_scale.setVisible(heat)
        self.color_scale.load(spec.heat_map)
        # The palette's text and page colours stay the graph's own.
        self._colors_form.setRowVisible(self._scheme_row, not heat)
        self.scheme_note.setVisible(not heat)
        for widget in self._legend_style_row:
            widget.setVisible(not heat)
        self.options.setVisible(not heat)
        with QSignalBlocker(self.font_combo):
            self.font_combo.setCurrentIndex(max(0, self.font_combo.findData(spec.font)))
        with QSignalBlocker(self.show_points):
            self.show_points.setChecked(spec.show_points)
        with QSignalBlocker(self.violin_trim):
            self.violin_trim.setChecked(spec.violin_trim)
        bins = spec.bins
        with QSignalBlocker(self.bin_mode):
            self.bin_mode.setCurrentIndex(self.bin_mode.findData(bins.mode))
        with QSignalBlocker(self.bin_count):
            self.bin_count.setValue(bins.count)
        for edit, value in ((self.bin_width, bins.width), (self.bin_start, bins.start)):
            if _number(edit.text()) != value:
                with QSignalBlocker(edit):
                    edit.setText(f"{value:g}")
        self._update_bins_enabled()
        with QSignalBlocker(self.text_size):
            self.text_size.setValue(spec.text_size)
        self._load_text_styles()
        self._fill_series_list()

    def _load_text_styles(self) -> None:
        for element in TextElement:
            style = self.spec.text_styles.of(element)
            size = self.style_sizes[element]
            with QSignalBlocker(size):
                size.setValue(size.minimum() if style.size is None else style.size)
            for box, on in (
                (self.style_bold[element], style.bold),
                (self.style_italic[element], style.italic),
            ):
                with QSignalBlocker(box):
                    box.setChecked(on)

    def _current_axis(self) -> tuple[str, AxisSpec]:
        row = self.axes_list.currentRow()
        heat = self.spec.family is ChartFamily.HEAT_MAP
        if row == 2 and (self.spec.has_right_axis or heat):
            return "y2_axis", self.spec.y2_axis
        if row > 0:
            return "y_axis", self.spec.y_axis
        return "x_axis", self.spec.x_axis

    def _load_axis(self) -> None:
        right = self.spec.has_right_axis
        if self.spec.family is ChartFamily.HEAT_MAP:
            right = True  # the colour range counts without its bar, too
            self.axes_list.set_color_bar()
        else:
            self.axes_list.set_right_axis(right)
        if not right and self.axes_list.currentRow() == 2:
            with QSignalBlocker(self.axes_list):
                self.axes_list.setCurrentRow(1)
        key, axis = self._current_axis()
        with QSignalBlocker(self.axis_title):
            self.axis_title.set_title(axis.title, axis.title_spans)
        for edit, value in ((self.axis_from, axis.minimum), (self.axis_to, axis.maximum)):
            with QSignalBlocker(edit):
                edit.setText(_format_limit(value))
        with QSignalBlocker(self.axis_labels):
            self.axis_labels.setChecked(axis.show_labels)
        with QSignalBlocker(self.reverse):
            self.reverse.setChecked(axis.reversed)
        with QSignalBlocker(self.label_angle):
            self.label_angle.setCurrentIndex(
                max(0, self.label_angle.findData(axis.label_angle.value))
            )
        for button, checked in (
            (self.linear, axis.scale is Scale.LINEAR),
            (self.log, axis.scale is Scale.LOG),
        ):
            with QSignalBlocker(button):
                button.setChecked(checked)
        self._problems.pop("axis", None)
        self._load_ticks(axis)
        self._update_axis_enabled(key)
        self._show_problem()

    def _update_axis_enabled(self, key: str) -> None:
        variant = self.spec.variant
        heat = self.spec.family is ChartFamily.HEAT_MAP
        color_bar = heat and key == "y2_axis"
        levels_x = self.spec.family is ChartFamily.INTERACTION and key == "x_axis"
        histogram = variant is ChartVariant.HISTOGRAM
        qq = variant is ChartVariant.QQ_PLOT
        residual_y = variant is ChartVariant.RESIDUALS and key == "y_axis"
        category_key = "y_axis" if variant in HORIZONTAL_VARIANTS else "x_axis"
        categorical = (
            self.spec.family is ChartFamily.BAR
            and variant not in DISTRIBUTION_VARIANTS
            and key == category_key
        ) or levels_x
        categorical |= heat and not color_bar
        bars = variant in ZERO_VARIANTS and not categorical
        for widget in (self.axis_from, self.axis_to, self.linear, self.log):
            widget.setEnabled(not categorical)
        number_only: tuple[QWidget, ...] = (
            self.reverse,
            self.major_step,
            self.minor_ticks,
            self.number_format,
            self.separator,
            self.prefix,
            self.suffix,
            self.gridlines,
            self.break_from,
            self.break_to,
        )
        for field in number_only:
            field.setEnabled(not categorical)
        axis: AxisSpec = getattr(self.spec, key)
        self.break_share.setEnabled(not categorical and axis.has_break)
        if categorical:
            self.decimals.setEnabled(False)
        self.log.setEnabled(not (categorical or bars or histogram or qq or residual_y))
        if color_bar:
            unused = (self.log, self.reverse, self.gridlines, self.break_from, self.break_to)
            for field in unused:
                field.setEnabled(False)
        self.label_angle.setEnabled(key == "x_axis")
        axis_note = LEVEL_AXIS_NOTE if levels_x else CATEGORY_AXIS_NOTE
        if heat:
            first = COLOR_BAR_NOTE if color_bar else HEAT_AXIS_NOTE
        elif categorical:
            first = f"{axis_note} {CATEGORY_TICKS_NOTE}"
        elif bars:
            first = BAR_LOG_NOTE
        elif histogram:
            count = SHARE_AXIS_NOTE if self.spec.histogram_percent else COUNT_AXIS_NOTE
            first = f"{count} {HISTOGRAM_LOG_NOTE}" if key == "y_axis" else HISTOGRAM_LOG_NOTE
        elif qq:
            first = QQ_LOG_NOTE
        elif residual_y:
            first = RESIDUAL_LOG_NOTE
        else:
            first = ""
        notes = [first]
        if key != "x_axis" and not color_bar:
            notes.append(Y_ANGLE_NOTE)
        note = " ".join(n for n in notes if n)
        self.axis_note.setText(note)
        self.axis_note.setVisible(bool(note))

    def _fill_series_list(self, selected: Sequence[str] | None = None) -> None:
        keep = list(selected) if selected is not None else self.selected_sources()
        with QSignalBlocker(self.series_list):
            self.series_list.clear()
            for s in self.spec.series:
                name = self._names.get(s.source, s.source)
                heat = self.spec.family is ChartFamily.HEAT_MAP
                icon = QIcon() if heat else _swatch(s.color)
                item = QListWidgetItem(icon, name)
                item.setData(Qt.ItemDataRole.UserRole, s.source)
                if self.eyes:
                    item.setData(EYE_ROLE, s.visible)
                    shown = "shown on the graph" if s.visible else "hidden"
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{name}, {shown}")
                self.series_list.addItem(item)
                item.setSelected(s.source in keep)
            for overlay in self.spec.overlays:
                key = FIT_PREFIX + overlay.analysis_id
                item = QListWidgetItem(f"Fitted curve: {self._fit_name(overlay)}")
                item.setData(Qt.ItemDataRole.UserRole, key)
                self.series_list.addItem(item)
                item.setSelected(key in keep)
            if self.spec.comparisons is not None:
                name = self._analysis_name(self.spec.comparisons.analysis_id)
                item = QListWidgetItem(f"{self._comparisons_word()}: {name}")
                item.setData(Qt.ItemDataRole.UserRole, COMPARISONS_KEY)
                self.series_list.addItem(item)
                item.setSelected(COMPARISONS_KEY in keep)
            if not self.series_list.selectedItems() and self.series_list.count():
                self.series_list.item(0).setSelected(True)
                self.series_list.setCurrentRow(0)
        self._load_series_options()

    def toggle_shown(self, sources: Sequence[str]) -> None:
        """Hide the series ``sources`` if all of them are shown, else show them all: the
        same change as clicking them in the graph's legend."""
        styles = [s for s in self.spec.series if s.source in set(sources)]
        if not self.eyes or not styles:
            return
        show = not all(s.visible for s in styles)
        spec = self.spec
        for style in styles:
            spec = spec.with_series_visible(style.source, show)
        self._apply(spec)
        self._fill_series_list(self.selected_sources())

    def _fit_name(self, overlay: FitOverlay) -> str:
        return self._analysis_name(overlay.analysis_id)

    def _analysis_name(self, analysis_id: str) -> str:
        return self._labels.get(analysis_id, "analysis no longer in the project")

    def comparisons_selected(self) -> bool:
        """Whether the comparison brackets are selected in the series list."""
        return any(
            item.data(Qt.ItemDataRole.UserRole) == COMPARISONS_KEY
            for item in self.series_list.selectedItems()
        )

    def selected_fits(self) -> list[str]:
        """Analysis ids of the selected fitted curves, in the graph's order."""
        chosen = {item.data(Qt.ItemDataRole.UserRole) for item in self.series_list.selectedItems()}
        return [o.analysis_id for o in self.spec.overlays if FIT_PREFIX + o.analysis_id in chosen]

    def selected_sources(self) -> list[str]:
        """Sources of the selected series, in the graph's order."""
        chosen = {item.data(Qt.ItemDataRole.UserRole) for item in self.series_list.selectedItems()}
        return [s.source for s in self.spec.series if s.source in chosen]

    def select_series(self, sources: Sequence[str]) -> None:
        with QSignalBlocker(self.series_list):
            for i in range(self.series_list.count()):
                item = self.series_list.item(i)
                item.setSelected(item.data(Qt.ItemDataRole.UserRole) in sources)
        self._load_series_options()

    def _selected_styles(self) -> list[SeriesSpec]:
        chosen = set(self.selected_sources())
        return [s for s in self.spec.series if s.source in chosen]

    def _load_series_options(self) -> None:
        styles = self._selected_styles()
        n = len(styles)
        fits = len(self.selected_fits())
        compared = self.comparisons_selected()
        parts = [
            f"{n} series" if n else "",
            f"{fits} fitted curve{'s' if fits > 1 else ''}" if fits else "",
            "the comparisons" if compared else "",
        ]
        picked = " and ".join(p for p in parts if p)
        picked = picked[:1].upper() + picked[1:]
        self.selection_note.setText(f"{picked} selected." if picked else "No series selected.")
        if self.tabs.currentIndex() == SERIES:
            only_comparisons = compared and not n and not fits
            self.options.setCurrentIndex(1 if only_comparisons else 0)
            if only_comparisons:
                self._load_comparison_options()
        widgets: list[QWidget] = [
            self.in_legend,
            self.y_axis_side,
            self.symbol,
            self.symbol_size,
            self.line_style,
            self.line_width,
            self.color,
            self.error_bars,
            *self._error_style_widgets(),
        ]
        for widget in widgets:
            widget.setEnabled(n > 0)
        for widget in (self.y_axis_label, self.y_axis_side):
            widget.setVisible(self._offers_right_axis())
        self._load_label()
        self._update_series_buttons()
        if not styles:
            self._load_fill(styles)
            self.series_note.setText(FIT_NOTE if fits else "")
            self.series_note.setVisible(bool(fits))
            return

        def common(get: Callable[[SeriesSpec], Any]) -> tuple[Any, bool]:
            values = {get(s) for s in styles}
            return next(iter(values)), len(values) > 1

        legend, mixed = common(lambda s: s.in_legend)
        with QSignalBlocker(self.in_legend):
            self.in_legend.setTristate(mixed)
            self.in_legend.setCheckState(
                Qt.CheckState.PartiallyChecked
                if mixed
                else Qt.CheckState.Checked
                if legend
                else Qt.CheckState.Unchecked
            )
        value, mixed = common(lambda s: s.axis)
        self.y_axis_side.set_value(value, mixed=mixed)
        value, mixed = common(lambda s: s.symbol)
        self.symbol.set_value(value, mixed=mixed)
        value, mixed = common(lambda s: s.line_style)
        self.line_style.set_value(value, mixed=mixed)
        for spin, get in (
            (self.symbol_size, lambda s: s.size),
            (self.line_width, lambda s: s.line_width),
        ):
            value, mixed = common(get)
            with QSignalBlocker(spin):
                if mixed:
                    spin.set_mixed()
                else:
                    spin.setValue(value)
        self._fill_colors(styles)
        self._fill_error_bars(styles)
        self._fill_error_style(styles)
        self._load_fill(styles)
        variant = self.spec.variant
        category = self.spec.family is ChartFamily.BAR
        box = variant in (ChartVariant.BOX, ChartVariant.VIOLIN)
        histogram = variant is ChartVariant.HISTOGRAM
        qq = variant is ChartVariant.QQ_PLOT
        scatter = variant in VALUES_VARIANTS
        joined = variant is ChartVariant.BEFORE_AFTER
        stacked = variant is ChartVariant.STACKED_BAR
        replicates = any(
            draws_replicates(self.spec, s) and self._has_replicates(s.source) for s in styles
        )
        points = scatter or qq or (self.spec.show_points and variant in POINTS_VARIANTS)
        survival = self.spec.family is ChartFamily.SURVIVAL
        for widget in (self.symbol, self.symbol_size, self.line_style, self.line_width):
            widget.setEnabled(not category or joined)
        self.symbol.setEnabled((not category or points) and not survival)
        self.symbol_size.setEnabled(not category or points)
        has_errors = not box and not survival and not histogram and not qq
        has_errors &= not (stacked and self.spec.stacked_percent)
        has_errors &= not joined or self.spec.show_mean
        has_errors &= not replicates
        self.error_bars.setEnabled(has_errors)
        drawn = has_errors and any(s.error_bars is not ErrorBars.NONE for s in styles)
        for widget in self._error_style_widgets():
            widget.setEnabled(drawn)
        if stacked:
            self.error_direction.setEnabled(False)  # always away from 0
        self.error_show_as.setEnabled(drawn and self.spec.family is ChartFamily.XY)
        if self._shows_band(styles):
            # A band has no lines or caps.
            self.error_width.setEnabled(False)
            self.error_caps.setEnabled(False)
        if histogram:
            note = HISTOGRAM_NOTE
        elif qq:
            note = QQ_NOTE
        elif joined:
            note = BEFORE_AFTER_NOTE
        elif scatter:
            note = SCATTER_NOTE
        elif stacked:
            note = STACKED_PERCENT_NOTE if self.spec.stacked_percent else STACKED_NOTE
            if points:
                note = f"{note} {POINTS_NOTE}"
        elif replicates:
            note = REPLICATES_NOTE
        elif category:
            note = BOX_NOTE if box else CATEGORY_NOTE
            if points:
                note = f"{note} {POINTS_NOTE}"
        else:
            note = SURVIVAL_NOTE if survival else ""
        self.series_note.setText(note)
        self.series_note.setVisible(bool(note))

    def _selected_item(self) -> tuple[list[LegendItem], int] | None:
        """The entries of the legend, and the one all selected series belong to (on a grouped
        graph the series of a colour share one), or None."""
        chosen = set(self.selected_sources())
        items = legend_items(self.spec, self.table)
        found = [i for i, (sources, _name) in enumerate(items) if chosen & set(sources)]
        return (items, found[0]) if len(found) == 1 else None

    def _load_label(self) -> None:
        """Show the legend label of the selected series: the name in the table until another
        is typed. One entry at a time."""
        selected = self._selected_item()
        listed = any(s.in_legend for s in self._selected_styles())
        self.label_field.setEnabled(selected is not None and listed)
        text: str = ""
        spans: tuple[TextSpan, ...] = ()
        name = MIXED if self._selected_styles() else ""
        if selected is not None:
            items, index = selected
            text, spans = spans_of(label_runs(self.spec, items)[index])
            name = items[index][1]
        self.label_edit.setPlaceholderText(name)
        with QSignalBlocker(self.label_edit):
            self.label_edit.set_title(text, spans)

    def _on_label_edited(self) -> None:
        selected = self._selected_item()
        if selected is not None:
            # The field stays as typed: a blank one shows the name in the table as its
            # placeholder, and selecting the series again as its text.
            self._apply(with_legend_label(self.spec, *selected, *self.label_edit.title()))

    def _fill_colors(self, styles: Sequence[SeriesSpec]) -> None:
        colors = self.spec.palette.series
        current = {s.color for s in styles}
        with QSignalBlocker(self.color):
            self.color.clear_choices()
            for color in dict.fromkeys([*colors, *sorted(current)]):
                self.color.add_choice(color, color, _swatch(color))
            self.color.add_choice(OTHER_COLOR, OTHER_COLOR)
        self.color.set_value(next(iter(current)), mixed=len(current) > 1)

    def _error_style_widgets(self) -> list[QWidget]:
        return [
            self.error_show_as,
            self.error_direction,
            self.error_width,
            self.error_caps,
            self.error_color,
        ]

    def _fill_error_style(self, styles: Sequence[SeriesSpec]) -> None:
        horizontal = self.spec.variant in HORIZONTAL_VARIANTS
        labels = HORIZONTAL_DIRECTION_LABELS if horizontal else DIRECTION_LABELS
        looks = [s.error_style for s in styles]

        def common(get: Callable[[ErrorBarStyle], Any]) -> tuple[Any, bool]:
            values = {get(e) for e in looks}
            return next(iter(values)), len(values) > 1

        with QSignalBlocker(self.error_direction):
            self.error_direction.clear_choices()
            for direction, text in labels.items():
                self.error_direction.add_choice(text, direction)
        value, mixed = common(lambda e: e.direction)
        self.error_direction.set_value(value, mixed=mixed)
        value, mixed = common(lambda e: e.show_as)
        self.error_show_as.set_value(value, mixed=mixed)
        for spin, get in (
            (self.error_width, lambda e: e.line_width),
            (self.error_caps, lambda e: e.cap_width),
        ):
            value, mixed = common(get)
            if mixed:
                spin.set_mixed()
            else:
                spin.set_auto_value(value)
        current = {e.color for e in looks}
        opacity, mixed_opacity = common(lambda e: e.opacity)
        band = self._shows_band(styles)
        # A band's colour shows its opacity: "Auto (18%)", "#1d3557, 40%".
        shown = BAND_ALPHA if opacity is None else opacity
        suffix = f", {round(shown * 100)}%" if band and not mixed_opacity else ""
        with QSignalBlocker(self.error_color):
            self.error_color.clear_choices()
            self.error_color.add_choice(f"{AUTO} ({round(shown * 100)}%)" if suffix else AUTO, None)
            chosen = sorted(c for c in current if c is not None)
            for color in dict.fromkeys([*self.spec.palette.series, *chosen]):
                self.error_color.add_choice(f"{color}{suffix}", color, _swatch(color))
            self.error_color.add_choice(OTHER_COLOR, OTHER_COLOR)
        self.error_color.set_value(next(iter(current)), mixed=len(current) > 1)
        self.error_color.setToolTip(
            "Choose Other… to set the band's opacity in the color picker" if band else ""
        )

    def _shows_band(self, styles: Sequence[SeriesSpec]) -> bool:
        """True when every one of ``styles`` draws its error bars as a band."""
        return (
            self.spec.family is ChartFamily.XY
            and bool(styles)
            and all(s.error_style.show_as is ErrorDisplay.BAND for s in styles)
        )

    def _edit_error_style(self, **changes: Any) -> None:
        """Change the error bar style of the selected series."""
        if any(v is MIXED for v in changes.values()):
            return
        if "direction" in changes and not isinstance(changes["direction"], ErrorDirection):
            return  # "Mixed" chosen again
        chosen = set(self.selected_sources())
        styles = tuple(
            replace(s, error_style=replace(s.error_style, **changes)) if s.source in chosen else s
            for s in self.spec.series
        )
        self._apply(replace(self.spec, series=styles))
        self._load_series_options()

    def _on_error_width(self, _value: float) -> None:
        if self.error_width.is_mixed:
            return
        width = self.error_width.auto_value()
        styles = self._selected_styles()
        if width is not None and styles and all(s.error_style.line_width is None for s in styles):
            # Stepping up from Auto starts at the width Auto gave, not at the thinnest.
            width = self._auto_error_width()
            self.error_width.set_auto_value(width)
        self._edit_error_style(line_width=width)

    def _auto_error_width(self) -> float:
        return ERROR_BAR_WIDTH_PT if self.spec.family is ChartFamily.XY else BOX_LINE_PT

    def _on_error_color_chosen(self, _index: int) -> None:
        if self.error_color.currentData() == -1:
            return  # "Mixed"
        value = self.error_color.value()
        if value == OTHER_COLOR:
            styles = self._selected_styles()
            if self._shows_band(styles):
                first = styles[0]
                start = QColor(first.error_style.color or first.color)
                opacity = first.error_style.opacity
                start.setAlphaF(BAND_ALPHA if opacity is None else opacity)
                picked = self._ask_band_color(start)
                if picked is None:
                    self._fill_error_style(styles)
                    return
                color, alpha = picked
                self._edit_error_style(color=color, opacity=alpha)
                return
            start_color = styles[0].error_style.color if styles else None
            chosen = self._ask_color(QColor(start_color or self.spec.palette.ink))
            if chosen is None:
                self._fill_error_style(styles)
                return
            value = chosen
        self._edit_error_style(color=value)

    def _error_choices(self, styles: Sequence[SeriesSpec]) -> list[ErrorBars]:
        if self.spec.family is ChartFamily.INTERACTION:
            return [ErrorBars.NONE, ErrorBars.SD, ErrorBars.SEM]
        if self.spec.variant is ChartVariant.STACKED_BAR:
            return list(STACKED_SPREADS)
        choices = [
            ErrorBars.NONE,
            ErrorBars.SD,
            ErrorBars.SEM,
            ErrorBars.CI95,
            ErrorBars.RANGE,
            ErrorBars.IQR,
        ]
        if self.spec.family is ChartFamily.XY and all(
            self._error_column(s.source) is not None for s in styles
        ):
            choices.append(ErrorBars.ERROR_COLUMN)
        return choices

    def _has_replicates(self, source: str) -> bool:
        return any(g.id == source for g in self.table.replicate_groups)

    def _error_column(self, source: str) -> str | None:
        if not any(c.id == source for c in self.table.columns):
            return None
        column = error_column_of(self.table, source)
        return column.id if column is not None else None

    def _fill_error_bars(self, styles: Sequence[SeriesSpec]) -> None:
        with QSignalBlocker(self.error_bars):
            self.error_bars.clear_choices()
            for choice in self._error_choices(styles):
                self.error_bars.add_choice(choice.menu_label, choice)
        values = {s.error_bars for s in styles}
        self.error_bars.set_value(next(iter(values)), mixed=len(values) > 1)

    def _update_series_buttons(self) -> None:
        selected = self.selected_sources()
        order = [s.source for s in self.spec.series]
        missing = self._missing_sources()
        self.add_button.setEnabled(bool(missing))
        self.add_button.setToolTip("" if missing else EVERY_SERIES_SHOWN)
        fits = self.selected_fits()
        removable = (
            bool(fits)
            or self.comparisons_selected()
            or (bool(selected) and len(selected) < len(order))
        )
        self.remove_button.setEnabled(removable)
        self.remove_button.setToolTip("" if removable or not selected else LAST_SERIES)
        indexes = [order.index(s) for s in selected]
        self.up_button.setEnabled(bool(indexes) and min(indexes) > 0)
        self.down_button.setEnabled(bool(indexes) and max(indexes) < len(order) - 1)

    # --- editing -------------------------------------------------------------------------

    def _apply(self, spec: ChartSpec) -> None:
        self.spec = spec
        self._show_type()
        self._refresh_preview()
        self._show_problem()

    def _show_type(self) -> None:
        """The type of an XY graph follows the lines and symbols of its series."""
        with QSignalBlocker(self.type_combo):
            index = self.type_combo.findData(plot_type(self.spec))
            self.type_combo.setCurrentIndex(max(0, index))

    def _on_show_legend(self, on: bool) -> None:
        self.legend_position.setEnabled(on)
        self.legend_position_label.setEnabled(on)
        self._edit(show_legend=on)

    def _edit_text_style(self, element: TextElement) -> None:
        spin = self.style_sizes[element]
        old = self.spec.text_styles.of(element)
        size: float | None = None
        if spin.value() > spin.minimum():
            size = spin.value()
            if old.size is None:
                # Stepping up from Auto starts at the size Auto gave, not at the smallest.
                size = self.spec.text_pt(element)
                with QSignalBlocker(spin):
                    spin.setValue(size)
        style = TextStyle(
            size, self.style_bold[element].isChecked(), self.style_italic[element].isChecked()
        )
        self._edit(text_styles=self.spec.text_styles.with_style(element, style))

    def _on_title_edited(self) -> None:
        title, spans = self.title_edit.title()
        self._edit(title=title, title_spans=spans)

    def _edit(self, **changes: Any) -> None:
        try:
            spec = replace(self.spec, **changes)
        except ValueError as exc:
            self._problems["graph"] = f"{str(exc).capitalize()}."
            self._show_problem()
            return
        self._problems.pop("graph", None)
        self._apply(spec)

    @property
    def _default_name(self) -> str:
        graphs = self.document.graphs_of(self.original.table_id)
        return default_graph_names(graphs)[self.original.id]

    def _on_name_edited(self, text: str) -> None:
        """A blank name, or the default one, keeps the default; a name another graph of
        the table has is refused (OK stays off until it is changed)."""
        name = " ".join(text.split())
        if name == self._default_name:
            name = ""
        if name:
            key = name.casefold()
            names = graph_names(self.document, self.original.table_id)
            other = next(
                (n for g, n in names.items() if g != self.original.id and n.casefold() == key),
                None,
            )
            if other is not None:
                self._problems["name"] = f"There is already a graph called '{other}'."
                self._show_problem()
                return
        self._problems.pop("name", None)
        self._show_problem()
        if name != self.spec.name:
            self._apply(replace(self.spec, name=name))

    def _on_aspect_clicked(self, button: QPushButton) -> None:
        key = next(k for k, b in self.aspect_buttons.items() if b is button)
        custom = key == CUSTOM_ASPECT
        if custom:
            size = self.spec.page_size_cm
            self._edit(aspect_ratio=key, custom_size=size)
        else:
            self._edit(aspect_ratio=key, custom_size=None)
        self._load()

    def _on_size_changed(self) -> None:
        if self.spec.aspect_ratio != CUSTOM_ASPECT:
            return
        self._edit(custom_size=(self.width_spin.value(), self.height_spin.value()))

    def _edit_axis(self) -> None:
        key, axis = self._current_axis()
        try:
            minimum = _number(self.axis_from.text())
            maximum = _number(self.axis_to.text())
        except ValueError:
            self._problems["axis"] = "Enter a number for the range, or leave it empty for Auto."
            self._show_problem()
            return
        scale = Scale.LOG if self.log.isChecked() else Scale.LINEAR
        self._fit_ticks_to_scale(scale)
        ticks = self._tick_options(key, minimum, maximum)
        if ticks is None:
            self._show_problem()
            return
        axis_break = self._break_options(key, minimum, maximum)
        if axis_break is None:
            self._show_problem()
            return
        ticks.update(axis_break)
        problem: Problem = None
        if minimum is not None and maximum is not None and minimum >= maximum:
            problem = "Enter a From value below the To value."
        elif scale is Scale.LOG and minimum is not None and minimum <= 0:
            problem = "A log axis must start above 0. Enter a From value above 0."
        elif _fill_log_problem(
            self.spec.series,
            replace(AxisSpec(), scale=scale) if key == "y_axis" else self.spec.y_axis,
            replace(AxisSpec(), scale=scale) if key == "y2_axis" else self.spec.y2_axis,
        ):
            problem = (
                "A log Y axis needs each fill's baseline above 0. "
                "Change the baseline in Series, Fill."
            )
        if problem is not None:
            self._problems["axis"] = problem
            self._show_problem()
            return
        self._problems.pop("axis", None)
        title, title_spans = self.axis_title.title()
        new = replace(
            axis,
            title=title,
            title_spans=title_spans,
            minimum=minimum,
            maximum=maximum,
            show_labels=self.axis_labels.isChecked(),
            scale=scale,
            label_angle=LabelAngle(str(self.label_angle.currentData())),
            **ticks,
        )
        self._apply(self._with_axis(key, new))

    def _with_axis(self, key: str, axis: AxisSpec) -> ChartSpec:
        if key == "x_axis":
            return replace(self.spec, x_axis=axis)
        if key == "y2_axis":
            return replace(self.spec, y2_axis=axis)
        return replace(self.spec, y_axis=axis)

    def _offers_right_axis(self) -> bool:
        """Whether a series can go on a second, right-hand Y axis."""
        return self.spec.variant in SECOND_AXIS_VARIANTS

    def _on_y_axis_chosen(self) -> None:
        """Put the selected series on the left or the right Y axis; a fill its log axis
        cannot draw is refused with the reason under the Fill box."""
        side = self.y_axis_side.value()
        if not isinstance(side, YAxis):
            return  # "Mixed" chosen again: nothing changes
        problem: Problem = None
        try:
            spec = with_y_axis(self.spec, self.selected_sources(), side, self.table)
        except ValueError as exc:
            problem = str(exc)
        self._show_fill_problem(problem)
        if problem is None:
            self._apply(spec)
        else:
            self._show_problem()
        self._load_series_options()

    def _edit_series(self, **changes: Any) -> None:
        if any(v is None for v in changes.values()):
            return  # "Mixed" chosen again: nothing changes
        chosen = set(self.selected_sources())
        styles = tuple(replace(s, **changes) if s.source in chosen else s for s in self.spec.series)
        self._apply(replace(self.spec, series=styles))
        if "color" in changes:
            self._fill_series_list(list(chosen))
        else:
            self._load_series_options()

    def _on_size_value(self, value: float) -> None:
        if not self.symbol_size.is_mixed:
            self._edit_series(size=float(value))

    def _on_width_value(self, value: float) -> None:
        if not self.line_width.is_mixed:
            self._edit_series(line_width=float(value))

    def _on_color_chosen(self, _index: int) -> None:
        value = self.color.value()
        if value == OTHER_COLOR:
            styles = self._selected_styles()
            start = QColor(styles[0].color) if styles else QColor("#000000")
            chosen = self._ask_color(start)
            if chosen is None:
                self._fill_colors(styles)
                return
            value = chosen
        if value in (None, MIXED):
            return
        self._edit_series(color=str(value))

    def _ask_color(self, start: QColor) -> str | None:
        """Ask for a colour (tests replace this)."""
        color = QColorDialog.getColor(start, self, "Series color")
        return color.name() if color.isValid() else None

    def _ask_band_color(self, start: QColor) -> tuple[str, float] | None:
        """Ask for a band's colour and opacity (tests replace this)."""
        color = QColorDialog.getColor(
            start, self, "Band color", QColorDialog.ColorDialogOption.ShowAlphaChannel
        )
        if not color.isValid():
            return None
        return color.name(), round(color.alphaF(), 3)

    def _on_error_bars_chosen(self, _index: int) -> None:
        value = self.error_bars.value()
        if not isinstance(value, ErrorBars):
            return
        chosen = set(self.selected_sources())
        styles = []
        for s in self.spec.series:
            if s.source in chosen:
                column = self._error_column(s.source) if value is ErrorBars.ERROR_COLUMN else None
                s = replace(s, error_bars=value, error_column=column)
            styles.append(s)
        self._apply(replace(self.spec, series=tuple(styles)))
        self._load_series_options()

    # --- colors, font, bar-family options ---------------------------------------------------

    def _scheme_choices(self) -> list[ColorScheme]:
        """The built-in schemes and the user's palettes; first the graph's own colors when
        they are none of them."""
        found = [*SCHEMES.values(), *self._palettes]
        if not any(p.same_colors(self.spec.palette) for p in found):
            found.insert(0, self.spec.palette)
        return found

    def _fill_schemes(self) -> None:
        with QSignalBlocker(self.scheme_combo):
            self.scheme_combo.clear()
            current = 0
            for index, palette in enumerate(self._scheme_choices()):
                ours = not any(p.same_colors(palette) for p in (*SCHEMES.values(), *self._palettes))
                name = (
                    f"This graph's colors ({palette.name})"
                    if ours and palette.name
                    else ("This graph's colors" if ours else palette.name)
                )
                self.scheme_combo.addItem(_swatch(palette.series_color(0)), name, index)
                if palette.same_colors(self.spec.palette):
                    current = index if current == 0 else current
            self.scheme_combo.setCurrentIndex(current)

    def _on_scheme_chosen(self) -> None:
        index = self.scheme_combo.currentData()
        choices = self._scheme_choices()
        if not isinstance(index, int) or not 0 <= index < len(choices):
            return
        self._apply(with_palette(self.spec, choices[index]))
        self._fill_schemes()
        self._fill_series_list()

    def _ask_palette(self, palette: ColorScheme) -> ColorScheme | None:
        """Show the palette editor for this graph; the edited palette or None (tests
        replace it)."""
        from curvis.ui.palette_dialog import PaletteDialog

        dialog = PaletteDialog(palette, title="Edit colors", ok_text="Use", parent=self)
        try:
            return dialog.edited if dialog.exec() == QDialog.DialogCode.Accepted else None
        finally:
            dialog.deleteLater()

    def edit_palette(self) -> None:
        """Edit the colors of this graph's palette; its series are recolored in turn."""
        edited = self._ask_palette(self.spec.palette)
        if edited is None or edited == self.spec.palette:
            return
        self._apply(with_palette(self.spec, edited))
        self._fill_schemes()
        self._fill_series_list()

    def _on_grouping_chosen(self) -> None:
        grouping = Grouping(self.grouping.currentData())
        if grouping is self.spec.grouping:
            return
        self._apply(with_grouping(self.spec, grouping, self.table))
        self._fill_series_list()

    def _update_bins_enabled(self) -> None:
        mode = BinMode(self.bin_mode.currentData())
        self.bin_count.setEnabled(mode is BinMode.COUNT)
        for widget in (self.bin_width, self.bin_start):
            widget.setEnabled(mode is BinMode.WIDTH)

    def _edit_bins(self) -> None:
        self._update_bins_enabled()
        mode = BinMode(self.bin_mode.currentData())
        width, start = _number(self.bin_width.text()), _number(self.bin_start.text())
        if mode is BinMode.WIDTH and (width is None or width <= 0 or start is None):
            self._problems["bins"] = "Type a bin width above 0 and the start of the first bin."
            self._show_problem()
            return
        self._problems.pop("bins", None)
        old = self.spec.bins
        bins = HistogramBins(
            mode,
            self.bin_count.value(),
            width if width is not None and width > 0 else old.width,
            start if start is not None else old.start,
        )
        self._edit(bins=bins)
        self._fill_series_list()

    # --- series: add, remove, order ---------------------------------------------------------

    def _missing_sources(self) -> list[str]:
        """Series of the table, then curve fits of the table (as FIT_PREFIX + id), that
        the graph does not show."""
        shown = {s.source for s in self.spec.series}
        missing = [source for source in self._names if source not in shown]
        missing += [FIT_PREFIX + a.id for a in self._missing_fits()]
        return missing + [COMPARISONS_KEY + a.id for a in self._comparison_choices()]

    def _comparisons_word(self) -> str:
        """What the series list calls the comparisons: a survival graph shows a P value."""
        return "P value" if self.spec.family is ChartFamily.SURVIVAL else "Comparisons"

    def _comparison_choices(self) -> list[Analysis]:
        """The analyses of the table whose comparisons the graph can show and does not."""
        if comparison_problem(self.spec) is not None:
            return []
        shown = self.spec.comparisons.analysis_id if self.spec.comparisons else None
        return [
            a
            for a in self.document.analyses_of(self.table.id)
            if is_comparison(a, self.spec.family) and a.id != shown
        ]

    def _missing_fits(self) -> list[Analysis]:
        if self.spec.family is not ChartFamily.XY:
            return []
        shown = {o.analysis_id for o in self.spec.overlays}
        return [
            a for a in self.document.analyses_of(self.table.id) if is_fit(a) and a.id not in shown
        ]

    def _fill_add_menu(self) -> None:
        self.add_menu.clear()
        shown = {s.source for s in self.spec.series}
        for source in self._names:
            if source not in shown:
                action = self.add_menu.addAction(self._names[source])
                action.triggered.connect(lambda _c=False, source=source: self.add_series(source))
        fits = self._missing_fits()
        if fits and self.add_menu.actions():
            self.add_menu.addSeparator()
        for analysis in fits:
            action = self.add_menu.addAction(f"Fitted curve: {self._labels[analysis.id]}")
            action.triggered.connect(lambda _c=False, a=analysis: self.add_fit(a))
        comparisons = self._comparison_choices()
        if comparisons and self.add_menu.actions():
            self.add_menu.addSeparator()
        for analysis in comparisons:
            word = self._comparisons_word()
            action = self.add_menu.addAction(f"{word}: {self._labels[analysis.id]}")
            action.triggered.connect(lambda _c=False, a=analysis: self.add_comparisons(a))

    def add_comparisons(self, analysis: Analysis) -> None:
        """Show the comparisons of ``analysis`` as brackets (instead of the ones shown),
        keeping how they are labelled."""
        new = new_comparisons(self.spec, analysis.id)
        self._apply(replace(self.spec, comparisons=new))
        self._fill_series_list([COMPARISONS_KEY])

    def add_fit(self, analysis: Analysis) -> None:
        """Lay the fitted curves of ``analysis`` over the graph again."""
        self._apply(with_fit(self.spec, analysis))
        self._fill_series_list([FIT_PREFIX + analysis.id])

    def _on_anova_chosen(self) -> None:
        """Draw another two-way ANOVA of the table, or another correlation. The X axis title
        follows the first factor's name unless it was typed."""
        analysis_id = self.anova_combo.currentData()
        if not isinstance(analysis_id, str) or analysis_id == self.spec.analysis_id:
            return
        if self.spec.family is ChartFamily.HEAT_MAP:
            self._draw_correlation(analysis_id)
            return
        x_axis = self.spec.x_axis
        old, new = self._factor_name(self.spec.analysis_id), self._factor_name(analysis_id)
        if x_axis.title == old:
            x_axis = replace(x_axis, title=new)
        self._apply(replace(self.spec, analysis_id=analysis_id, x_axis=x_axis))
        self._load_axis()

    def _draw_correlation(self, analysis_id: str) -> None:
        """Another correlation has other variables: those drawn before that it has keep
        their order, and its others follow."""
        new = correlation_spec(self.table, self.document.analysis(analysis_id))
        has = {s.source for s in new.series}
        kept = tuple(s for s in self.spec.series if s.source in has)
        drawn = {s.source for s in kept}
        added = tuple(s for s in new.series if s.source not in drawn)
        self._apply(replace(self.spec, analysis_id=analysis_id, series=kept + added))
        self._fill_series_list()

    def _factor_name(self, analysis_id: str | None) -> str:
        try:
            return first_factor_name(self.document.analysis(analysis_id or ""))
        except KeyError:
            return ""

    def add_series(self, source: str) -> None:
        """Add the table's series ``source`` at the end, in the next colour and symbol."""
        defaults = {s.source: s for s in default_series_of(self.table, self.spec)}
        style = defaults[source]
        index = len(self.spec.series)
        style = replace(
            style,
            color=self.spec.palette.series_color(index),
            line_style=self.spec.series[-1].line_style if self.spec.series else style.line_style,
        )
        if self.spec.variant is ChartVariant.BEFORE_AFTER and self.spec.series:
            style = replace(style, line_width=self.spec.series[-1].line_width)
        if self.spec.family is ChartFamily.BAR and style.error_bars is ErrorBars.ERROR_COLUMN:
            style = replace(style, error_bars=ErrorBars.SD, error_column=None)
        self._apply(replace(self.spec, series=(*self.spec.series, style)))
        self._fill_series_list([source])

    def remove_selected(self) -> None:
        """Remove the selected series (a graph keeps at least one) and fitted curves."""
        chosen = set(self.selected_sources())
        fits = set(self.selected_fits())
        compared = self.comparisons_selected()
        kept = tuple(s for s in self.spec.series if s.source not in chosen)
        if not kept:
            if not fits and not compared:
                return
            kept, chosen = self.spec.series, set()
        if not chosen and not fits and not compared:
            return
        overlays = tuple(o for o in self.spec.overlays if o.analysis_id not in fits)
        comparisons = None if compared else self.spec.comparisons
        self._apply(replace(self.spec, series=kept, overlays=overlays, comparisons=comparisons))
        self._fill_series_list([kept[0].source])

    def move_selected(self, by: int) -> None:
        """Move the selected series one place up (-1) or down (+1)."""
        chosen = set(self.selected_sources())
        order = list(self.spec.series)
        if not chosen:
            return
        indexes = [i for i, s in enumerate(order) if s.source in chosen]
        if (by < 0 and indexes[0] == 0) or (by > 0 and indexes[-1] == len(order) - 1):
            return
        for i in indexes if by < 0 else reversed(indexes):
            order[i], order[i + by] = order[i + by], order[i]
        self._apply(replace(self.spec, series=tuple(order)))
        self._fill_series_list(list(chosen))

    # --- problems and preview ------------------------------------------------------------

    def _show_problem(self) -> None:
        key, problem = next(iter(self._problems.items()), (None, None))
        shown_in = {
            "ticks": self.step_error,
            "break": self.break_error,
            "lines": self.lines_error,
            "fill": self.fill_error,
            "colors": self.color_scale.error,
            "annotations": self.annotations_page.error,
        }.get(key or "")
        self.skeleton.set_problem(problem, shown_in=shown_in)

    def _preview_spec(self) -> ChartSpec:
        """The spec the preview draws."""
        return self.spec

    def _refresh_preview(self) -> None:
        """Redraw the preview; recompute the plot data first if the spec needs it."""
        spec = self._preview_spec()
        key = data_key(spec)
        if self._data is not None and key == self._data_key:
            self.preview.render_chart(spec, self._data)
            return
        inputs = gather(
            self.table.included(), spec, self._results, self._p_display, self._anchored(spec)
        )
        self._pending_key = key
        if self._scheduler is None:
            self._set_data(compute(inputs), key)
            return
        from curvis.compute import Job

        self.preview.render_chart(spec, self._data if self._data_key == key else None)
        self._scheduler.submit(self._node, Job(compute, (inputs,)), delay_ms=0)

    def _on_job_finished(self, node: str, result: object) -> None:
        if node != self._node or not isinstance(result, ChartData):
            return
        self._set_data(result, self._pending_key)

    def _set_data(self, data: ChartData, key: object) -> None:
        self._data, self._data_key = data, key
        spec = self._preview_spec()
        self.preview.render_chart(spec, data if key == data_key(spec) else None)

    @property
    def changed(self) -> bool:
        return self.spec != self.original

    def done(self, result: int) -> None:
        if self._scheduler is not None:
            self._scheduler.cancel(self._node)
            self._scheduler.finished.disconnect(self._on_job_finished)
        super().done(result)

    def preview_ready(self) -> bool:
        """True when the preview shows the current spec's plot data."""
        return self._data is not None and self._data_key == data_key(self._preview_spec())


__all__ = ("FormatDialog", "data_key")
