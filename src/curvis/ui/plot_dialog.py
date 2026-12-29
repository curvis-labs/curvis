"""The Plot window: choose a graph of a table, or change the type of one (SPEC.md, Plot
window; docs/DESIGN.md, section 15).

A workbench dialog: the graph types with a picture of each on the left; the preview and the
few options that matter for the chosen type (which series, error bars, clusters, individual
values) on the right. The rest is set in the Format dialog.

:class:`~curvis.charts.plot_types.Plotter` makes the graph; this window only holds what the
user picked. The caller stores :attr:`PlotDialog.spec` with one command when the user clicks
OK. An option the user did not touch is not in the choice, so OK alone makes the default
graph, or leaves the graph as it is.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.base import analysis_labels
from curvis.analysis.result import DEFAULT_P_DISPLAY, PDisplay, Result
from curvis.charts.data import ChartData, anchored_values, compute, data_key, gather
from curvis.charts.plot_types import (
    NO_ERROR_BARS,
    NOTHING_TO_PLOT,
    Choice,
    Plotter,
    PlotType,
    can_cluster,
    error_bars_of,
    error_choices,
)
from curvis.charts.spec import GROUPABLE_VARIANTS, POINTS_VARIANTS, ChartFamily, ChartSpec
from curvis.core import Document
from curvis.ui.dialogs import (
    PLOT_MINIMUM,
    SECTION_SPACING,
    SPACING,
    DialogSkeleton,
    Severity,
    buddy_label,
    form_layout,
    secondary_label,
    set_tab_order,
    size_workbench,
)
from curvis.ui.format_dialog import MixedCombo, grouping_labels
from curvis.ui.heat_map_options import CellOptions
from curvis.ui.plot_widgets import SeriesPicker, TypeGrid
from curvis.ui.value_options import ValueOptions

if TYPE_CHECKING:
    from curvis.compute import Scheduler

PREVIEW_NODE = "plot-preview"


class PlotDialog(QDialog):
    """Choose the graph that ``plotter`` makes of a table of ``document``.

    ``results`` are the analysis results by id (for fitted curves, interaction graphs,
    residual plots and correlation matrices in the preview). With a ``scheduler`` the
    preview's plot data is calculated off the UI thread.
    """

    def __init__(
        self,
        document: Document,
        plotter: Plotter,
        *,
        scheduler: Scheduler | None = None,
        results: Mapping[str, Result] | None = None,
        parent: QWidget | None = None,
        p_display: PDisplay = DEFAULT_P_DISPLAY,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.plotter = plotter
        self.spec: ChartSpec | None = None
        """The graph of what is chosen (None: nothing can be drawn)."""
        self._results: Mapping[str, Result] = results or {}
        self._p_display = p_display
        self._scheduler = scheduler
        self._data: ChartData | None = None
        self._data_key: object = None
        self._pending_key: object = None
        self._ticked: dict[str, bool] = {}
        """What the user left ticked, for every series listed so far: types that draw the
        same series share it."""
        self._options: dict[str, Any] = {}
        """The options the user changed, by their name in :class:`Choice`."""
        self._analysis_id: dict[PlotType, str | None] = {}
        changing = plotter.current is not None
        self.setWindowTitle(
            "Change graph type" if changing else f"Plot {plotter.table.name}".rstrip()
        )
        self._build("Change" if changing else "Plot")
        size_workbench(self, PLOT_MINIMUM)
        if scheduler is not None:
            scheduler.finished.connect(self._on_job_finished)
        self.types.set_problems({k: plotter.problem(k) for k in PlotType})
        kind = plotter.opening_type()
        self.types.set_kind(kind)
        self._show_kind()
        focus = self.types.tiles[kind] if kind is not None else self.types
        focus.setFocus()

    # --- building ----------------------------------------------------------------------------

    def _build(self, ok_text: str) -> None:
        from curvis.charts.render_qt.chart_view import ChartView

        self.skeleton = DialogSkeleton(self, ok_text)
        row = QHBoxLayout()
        row.setSpacing(SECTION_SPACING)
        self.skeleton.body.addLayout(row, 1)
        types_box = QGroupBox("Graph t&ype")
        self.types = TypeGrid()
        QVBoxLayout(types_box).addWidget(self.types)
        row.addWidget(types_box)
        right = QVBoxLayout()
        right.setSpacing(SECTION_SPACING)
        row.addLayout(right, 1)
        preview_box = QGroupBox("Preview")
        self.preview: ChartView = ChartView()
        self.preview.setAccessibleName("Preview of the graph")
        self.preview.setMinimumHeight(100)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview_stack = QStackedWidget()
        self.preview_stack.addWidget(self.preview)
        self.preview_stack.addWidget(QWidget())  # blank, when nothing can be drawn
        QVBoxLayout(preview_box).addWidget(self.preview_stack)
        right.addWidget(preview_box, 1)
        right.addWidget(self._build_options())
        self.types.chosen.connect(lambda _kind: self._show_kind())
        self.series.changed.connect(self._on_series_changed)
        self.analysis.activated.connect(lambda _i: self._on_analysis_chosen())
        self.error_bars.activated.connect(
            lambda _i: self._choose("error_bars", self.error_bars.value())
        )
        self.clusters.activated.connect(lambda _i: self._choose("grouping", self.clusters.value()))
        self.show_points.toggled.connect(lambda on: self._choose("show_points", on))
        self.values.chosen.connect(self._choose)
        self.cells.chosen.connect(self._choose)
        self.show_bands.toggled.connect(lambda on: self._choose("show_bands", on))
        set_tab_order(
            [
                *self.types.tiles.values(),
                self.preview,
                self.series,
                self.analysis,
                *self.values.widgets,
                *self.cells.widgets,
                self.error_bars,
                self.clusters,
                self.show_points,
                self.show_bands,
                self.skeleton.buttons,
            ]
        )

    def _build_options(self) -> QGroupBox:
        box = QGroupBox("Options")
        layout = QVBoxLayout(box)
        layout.setSpacing(SPACING)
        self.about = secondary_label()
        layout.addWidget(self.about)
        self.form = form = form_layout()
        self.series = SeriesPicker()
        form.addRow(buddy_label("&Series", self.series), self.series)
        self.analysis = QComboBox()
        self._compact(self.analysis)
        self.analysis_label = buddy_label("&Analysis", self.analysis)
        form.addRow(self.analysis_label, self.analysis)
        self.values = ValueOptions(
            form,
            show_as="Sho&w as",
            points="P&oints",
            cumulative="C&umulative",
            mean="Show &mean",
            indent=False,
            parent=self,
        )
        self.cells = CellOptions(
            form,
            row_names="&Row names",
            columns="Co&lumns",
            scaling="S&cale values",
            values="Show the &values",
            indent=False,
            parent=self,
        )
        self.error_bars = MixedCombo()
        self._compact(self.error_bars)
        self.error_label = buddy_label("&Error bars", self.error_bars)
        form.addRow(self.error_label, self.error_bars)
        self.clusters = MixedCombo()
        self._compact(self.clusters)
        factor = self.plotter.table.category_factor or "category"
        self._factor = factor
        form.addRow(buddy_label("&Clusters", self.clusters), self.clusters)
        self.show_points = QCheckBox("Show individual &values")
        self.show_points.setToolTip("Draw each value as a symbol over the bar, box or violin")
        form.addRow(self.show_points)
        self.show_bands = QCheckBox("Show confidence &bands")
        self.show_bands.setToolTip("The 95% confidence band of each survival curve")
        form.addRow(self.show_bands)
        layout.addLayout(form)
        return box

    @staticmethod
    def _compact(combo: QComboBox) -> None:
        """Long names do not set the width of the window."""
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)

    # --- choosing ----------------------------------------------------------------------------

    @property
    def kind(self) -> PlotType | None:
        return self.types.kind()

    def _show_kind(self) -> None:
        """Show the options of the chosen type."""
        kind = self.kind
        if kind is None:
            self.about.setText("")
            self._update()
            return
        self.about.setText(kind.about)
        if kind not in self._analysis_id:
            self._analysis_id[kind] = self.plotter.start_analysis(kind)
        found = self.plotter.analyses_for(kind)
        labels = analysis_labels(self.document.analyses_of(self.plotter.table.id))
        with QSignalBlocker(self.analysis):
            self.analysis.clear()
            for analysis in found:
                self.analysis.addItem(labels[analysis.id], analysis.id)
            self.analysis.setCurrentIndex(self.analysis.findData(self._analysis_id[kind]))
        self.analysis_label.setText("Curve &fit" if kind is PlotType.RESIDUALS else "&Analysis")
        self.form.setRowVisible(self.analysis, len(found) > 1)
        self._fill_series(kind)
        self._update()

    def _fill_series(self, kind: PlotType) -> None:
        names = self.plotter.names(kind, self._analysis_id[kind])
        start = self.plotter.start(kind, self._analysis_id[kind])
        for source in names:
            self._ticked.setdefault(source, source in start)
        self.series.set_series(names, [s for s in names if self._ticked[s]])

    def _on_series_changed(self) -> None:
        ticked = self.series.ticked()
        kind = self.kind
        if kind is not None:
            for source in self.plotter.names(kind, self._analysis_id[kind]):
                self._ticked[source] = source in ticked
        self._update()

    def _on_analysis_chosen(self) -> None:
        kind = self.kind
        if kind is not None:
            self._analysis_id[kind] = self.analysis.currentData()
            self._fill_series(kind)
            self._update()

    def _choose(self, option: str, value: object) -> None:
        if value is None:
            return  # "Mixed" chosen again
        self._options[option] = value
        self._update()

    def choice(self) -> Choice | None:
        """What is chosen now."""
        kind = self.kind
        if kind is None:
            return None
        return Choice(kind, self.series.ticked(), self._analysis_id[kind], **self._options)

    def _update(self) -> None:
        """Make the graph of what is chosen; show it and its options."""
        choice = self.choice()
        problem = NOTHING_TO_PLOT
        self.spec = None
        if choice is not None:
            try:
                self.spec = self.plotter.spec(choice)
            except ValueError as exc:
                problem = str(exc)
        if self.spec is None:
            self.skeleton.set_problem(problem, Severity.WARNING)
            self._show_options(None)
            self.series.set_colors({})
            self._show_nothing()
            return
        self.skeleton.set_problem(None)
        # The columns of a heat map have no colour of their own.
        heat = self.spec.family is ChartFamily.HEAT_MAP
        self.series.set_colors({} if heat else {s.source: s.color for s in self.spec.series})
        self._show_options(self.spec)
        self._refresh_preview()

    def _show_options(self, spec: ChartSpec | None) -> None:
        """The options that ``spec``'s type has, as they are in it."""
        form = self.form
        form.setRowVisible(self.series, self.kind is not None)
        if spec is None:
            if self.kind is None:
                for row in (self.analysis, self.error_bars, self.clusters):
                    form.setRowVisible(row, False)
                form.setRowVisible(self.show_points, False)
                form.setRowVisible(self.show_bands, False)
                self.values.load(None, self.plotter.table)
                self.cells.load(None, self.plotter.table)
            return  # nothing is ticked: the options stay as they were
        table = self.plotter.table
        choices = error_choices(spec, table)
        form.setRowVisible(self.error_bars, choices is not None)
        if choices is not None:
            band = self.kind is PlotType.LINE_ONLY
            self.error_label.setText("&Error band" if band else "&Error bars")
            with QSignalBlocker(self.error_bars):
                self.error_bars.clear_choices()
                for bars in choices:
                    self.error_bars.add_choice(bars.menu_label, bars)
                if not choices:
                    self.error_bars.add_choice("None", None)
            shown = error_bars_of(spec, table)
            if choices:
                self.error_bars.set_value(shown, mixed=shown not in choices)
            self.error_bars.setEnabled(bool(choices))
            self.error_bars.setToolTip("" if choices else f"{NO_ERROR_BARS}.")
        clustered = spec.variant in GROUPABLE_VARIANTS and can_cluster(spec, table)
        form.setRowVisible(self.clusters, clustered)
        with QSignalBlocker(self.clusters):
            self.clusters.clear_choices()
            for grouping, text in grouping_labels(spec.variant, self._factor).items():
                self.clusters.add_choice(text, grouping)
        self.clusters.set_value(spec.grouping)
        self.values.load(spec, table)
        self.cells.load(spec, table)
        form.setRowVisible(self.show_points, spec.variant in POINTS_VARIANTS)
        form.setRowVisible(self.show_bands, spec.family is ChartFamily.SURVIVAL)
        for box, on in ((self.show_points, spec.show_points), (self.show_bands, spec.show_bands)):
            with QSignalBlocker(box):
                box.setChecked(on)

    # --- preview -----------------------------------------------------------------------------

    def _show_nothing(self) -> None:
        if self._scheduler is not None:
            self._scheduler.cancel(self._node)
        self._data = self._data_key = self._pending_key = None
        self.preview_stack.setCurrentIndex(1)

    @property
    def _node(self) -> str:
        """Its own for each window, so that it never draws the data of another one."""
        return f"{PREVIEW_NODE}:{id(self)}"

    def _refresh_preview(self) -> None:
        """Redraw the preview; calculate the plot data first if the graph needs other data.
        Until it is there, the preview keeps the graph it shows."""
        spec = self.spec
        assert spec is not None
        self.preview_stack.setCurrentIndex(0)
        key = data_key(spec)
        if self._data is not None and key == self._data_key:
            self.preview.render_chart(spec, self._data)
            return
        table = self.plotter.table.included()
        anchored = anchored_values(self.document, spec, self._results, self._p_display)
        inputs = gather(table, spec, self._results, self._p_display, anchored)
        self._pending_key = key
        if self._scheduler is None:
            self._set_data(compute(inputs))
            return
        from curvis.compute import Job

        self._scheduler.submit(self._node, Job(compute, (inputs,)), delay_ms=0)

    def _on_job_finished(self, node: str, result: object) -> None:
        if node == self._node and isinstance(result, ChartData):
            self._set_data(result)

    def _set_data(self, data: ChartData) -> None:
        self._data, self._data_key = data, self._pending_key
        if self.spec is not None and data_key(self.spec) == self._data_key:
            self.preview.render_chart(self.spec, data)

    def preview_ready(self) -> bool:
        """True when the preview shows the graph that is chosen."""
        return self.spec is not None and self._data_key == data_key(self.spec)

    # --- result ------------------------------------------------------------------------------

    @property
    def changed(self) -> bool:
        """Whether OK makes a new graph, or changes the one shown."""
        return self.spec is not None and self.spec != self.plotter.current

    def done(self, result: int) -> None:
        if self._scheduler is not None:
            self._scheduler.cancel(self._node)
            self._scheduler.finished.disconnect(self._on_job_finished)
        super().done(result)


__all__ = ("PlotDialog",)
