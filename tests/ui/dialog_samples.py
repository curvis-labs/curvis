"""Every dialog of the app, filled with typical data: for the design tests and screenshots.

Each sample builds one dialog. A dialog that reads in the background (Import) is shown
only after its first result, so the tests and screenshots see what the user sees.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtWidgets import QApplication, QComboBox, QDialog

from curvis.compute import Scheduler
from curvis.core import (
    AddConstant,
    AddTable,
    Calculation,
    CalculationKind,
    Document,
    add_graph,
)
from curvis.core import calculation_formulas as cf
from curvis.core.calculation_commands import add_calculation
from curvis.core.constants import ProjectConstant
from curvis.data import Column, ColumnRole, Pairing, Table
from curvis.settings import Settings
from curvis.ui.analyze_dialog import AnalyzeDialog
from curvis.ui.calculate_dialog import CalculateDialog
from curvis.ui.close_table_dialog import CloseTableDialog
from curvis.ui.constants_dialog import ConstantEditor, ConstantsDialog
from curvis.ui.import_dialog import ImportDialog
from curvis.ui.settings_dialog import SettingsDialog
from curvis.ui.table.bulk_rename import BulkRenameDialog

CSV = Path(__file__).parents[1] / "data" / "csv" / "plate_reader.csv"
EXCEL = Path(__file__).parents[1] / "data" / "excel" / "basic.xlsx"
PRISM = Path(__file__).parents[1] / "data" / "prism" / "2025-03-21 Analysis, LacY-GFP, ONPG.prism"


@dataclass
class Context:
    """What the dialogs need: settings and a scheduler for background reads."""

    settings: Settings
    scheduler: Scheduler


def sample_document() -> Document:
    """A dose-response table: Dose (X), three control and three drug replicates."""
    doses = [0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30]
    columns = [Column.new("Dose", ColumnRole.X, doses, id="dose")]
    for name, base in (("Control", 10.0), ("Drug", 50.0)):
        for i in range(1, 4):
            values = [base + i * 0.4 + d for d in range(len(doses))]
            columns.append(Column.new(f"{name} {i}", ColumnRole.Y, values, id=f"{name}{i}"))
    doc = Document()
    doc.execute(AddTable(Table("Data 1", columns, id="t")))
    doc.execute(AddConstant(ProjectConstant("k_on", 1.2e6, "1/(M·s)")))
    calculation = Calculation(
        table_id="t",
        formula=cf.generate(
            CalculationKind.NORMALIZE,
            {"range": cf.OWN_RANGE},
            Pairing(("Drug1",), (), False),
            doc.table("t"),
        )
        or "",
        pairing=Pairing(("Drug1",), (), False),
        kind=CalculationKind.NORMALIZE,
        params={"range": cf.OWN_RANGE},
        suffix=cf.DEFAULT_SUFFIXES[CalculationKind.NORMALIZE],
    )
    doc.execute(add_calculation(doc, calculation))
    doc.undo_stack.clear()
    return doc


def _calculate(ctx: Context) -> QDialog:
    doc = sample_document()
    return CalculateDialog(
        doc, "t", selected=["Drug1", "Drug2", "Drug3"], manage_constants=lambda: None
    )


def _calculate_paired(ctx: Context) -> QDialog:
    doc = sample_document()
    dialog = CalculateDialog(doc, "t", manage_constants=lambda: None)
    dialog.set_kind(CalculationKind.FOLD_CHANGE)
    dialog.set_paired(True)
    return dialog


def _calculate_custom(ctx: Context) -> QDialog:
    doc = sample_document()
    dialog = CalculateDialog(doc, "t", selected=["Drug1"], manage_constants=lambda: None)
    dialog.set_kind(CalculationKind.CUSTOM)
    dialog.set_formula("{A} / MAX([Control 1]) * ")
    return dialog


def grouped_document() -> Document:
    """The sample document with its replicates grouped as "Control" and "Drug"."""
    from curvis.core import GroupColumns

    doc = sample_document()
    doc.execute(GroupColumns("t", ["Control1", "Control2", "Control3"], "Control"))
    doc.execute(GroupColumns("t", ["Drug1", "Drug2", "Drug3"], "Drug"))
    doc.undo_stack.clear()
    return doc


TWO_WAY_CELLS = {
    ("Control", "Male"): ([5.1, 5.4, 4.9], [5.3, 5.0, 5.2]),
    ("Drug", "Male"): ([6.8, 7.1, 6.5], [7.3, 6.9, 7.0]),
    ("Control", "Female"): ([5.0, 5.6, 5.2], [4.8, 5.3, 5.1]),
    ("Drug", "Female"): ([5.6, 5.9, 5.3], [6.1, 5.8, 5.5]),
}


def add_two_way_layout(doc: Document, table_id: str) -> None:
    """Add to table ``table_id`` the layout of a two-way ANOVA: categories Male and
    Female (factor "Sex"), each holding replicate groups Control and Drug of two
    columns."""
    from curvis.core import AddColumn, GroupColumns, RenameCategoryFactor, SetCategory

    for (group, category), replicates in TWO_WAY_CELLS.items():
        ids = []
        for i, values in enumerate(replicates, 1):
            column = Column.new(f"{group} {category[0]}{i}", ColumnRole.Y, values)
            doc.execute(AddColumn(table_id, column))
            ids.append(column.id)
        group_id = f"{group}_{category}"
        doc.execute(GroupColumns(table_id, ids, group, group_id=group_id))
        doc.execute(SetCategory(table_id, [group_id], category))
    doc.execute(RenameCategoryFactor(table_id, "Sex"))


def two_way_document() -> Document:
    """A document whose table "t" is laid out for two-way ANOVA (add_two_way_layout)."""
    doc = Document()
    doc.execute(AddTable(Table("Data 1", [], id="t")))
    add_two_way_layout(doc, "t")
    doc.undo_stack.clear()
    return doc


def _analyze_two_way(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(two_way_document(), "t")
    dialog.set_analysis_type("two_way_anova")
    return dialog


def _analyze_repeated(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("one_way_anova")
    combo = dialog.forms["one_way_anova"].fields["design"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentIndex(combo.findData("repeated"))
    return dialog


def _analyze(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t", recent=["descriptive_statistics"])
    dialog.set_analysis_type("descriptive_statistics")
    return dialog


def _analyze_advanced(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("descriptive_statistics")
    form = dialog.forms["descriptive_statistics"]
    assert form.advanced is not None
    form.advanced.set_expanded(True)
    return dialog


def _analyze_nothing_ticked(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("descriptive_statistics")
    dialog.deselect_all_button.click()
    return dialog


def _analyze_t_test(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("t_test")
    return dialog


def _analyze_anova_dunnett(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("one_way_anova")
    combo = dialog.forms["one_way_anova"].fields["posthoc"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentIndex(combo.findData("dunnett"))
    return dialog


def _analyze_fit(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("hill_4pl")
    return dialog


def _analyze_fit_weighted(ctx: Context) -> QDialog:
    """A fit with its Weighting, Interpolate and Diagnostics sections open (steps 9.4 and
    9.5)."""
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("hill_4pl")
    form = dialog.forms["hill_4pl"]
    for section in form.sections.values():
        section.set_expanded(True)
    return dialog


def _analyze_linear(ctx: Context) -> QDialog:
    """A fit without a Fix table: its parameters, read only."""
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("polynomial_regression")
    return dialog


def _analyze_biphasic_fixed(ctx: Context) -> QDialog:
    """The longest equation and Fix table (seven parameters), two of them fixed."""
    dialog = AnalyzeDialog(grouped_document(), "t", recent=["hill_4pl", "linear_regression"])
    dialog.set_analysis_type("biphasic")
    form = dialog.forms["biphasic"]
    assert form.fixed is not None
    form.fixed.set_fixed("hill_slope_1", True)
    form.fixed.set_fixed("top", True)
    return dialog


def _analyze_competitive(ctx: Context) -> QDialog:
    """Two number fields of its own (for Ki), and the choice of interval under Advanced."""
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("competitive_binding")
    form = dialog.forms["competitive_binding"]
    form.fields["radioligand"].setText("0.5")  # type: ignore[attr-defined]
    form.fields["radioligand_kd"].setText("1.2")  # type: ignore[attr-defined]
    assert form.advanced is not None
    form.advanced.set_expanded(True)
    return dialog


def _analyze_bell(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("bell_shaped")
    return dialog


def _analyze_filtered_out(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("hill_4pl")
    dialog.filter_edit.setText("no such analysis")
    return dialog


def _analyze_repeated_spherical(ctx: Context) -> QDialog:
    dialog = AnalyzeDialog(grouped_document(), "t", recent=["t_test", "kruskal_wallis"])
    dialog.set_analysis_type("one_way_anova")
    combo = dialog.forms["one_way_anova"].fields["design"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentIndex(combo.findData("repeated_sphericity"))
    return dialog


def _import(ctx: Context) -> QDialog:
    dialog = ImportDialog(CSV, ctx.scheduler)
    dialog.header_row.setValue(3)
    return dialog


def _import_excel(ctx: Context) -> QDialog:
    return ImportDialog(EXCEL, ctx.scheduler)


def _import_prism(ctx: Context) -> QDialog:
    from curvis.ui.prism_import_dialog import PrismImportDialog

    return PrismImportDialog(PRISM, ctx.scheduler)


def _bulk_rename(ctx: Context) -> QDialog:
    dialog = BulkRenameDialog(sample_document().table("t"), ["Control1", "Control2", "Control3"])
    dialog.find_edit.setText("Control")
    dialog.replace_edit.setText("Vehicle")
    return dialog


def _bulk_rename_numbered(ctx: Context) -> QDialog:
    dialog = BulkRenameDialog(sample_document().table("t"), ["Drug1", "Drug2", "Drug3"])
    dialog.set_numbered(True)
    dialog.pattern_edit.setText("Treated #")
    return dialog


def _constants(ctx: Context) -> QDialog:
    return ConstantsDialog(sample_document(), ctx.settings)


def _constant_editor(ctx: Context) -> QDialog:
    return ConstantEditor("Edit constant", ProjectConstant("k_on", 1.2e6, "1/(M·s)"))


def _settings(ctx: Context) -> QDialog:
    return SettingsDialog(ctx.settings)


def _settings_tab(index: int) -> Callable[[Context], QDialog]:
    def make(ctx: Context) -> QDialog:
        dialog = SettingsDialog(ctx.settings)
        dialog.tabs.setCurrentIndex(index)
        return dialog

    return make


def _palette(_ctx: Context) -> QDialog:
    from curvis.charts.colors import CURVIS
    from curvis.ui.palette_dialog import PaletteDialog

    return PaletteDialog(CURVIS)


def _format_variant(variant_name: str, section: int = 0) -> Callable[[Context], QDialog]:
    """The Format dialog of a bar-family graph of category groups, as ``variant_name``."""

    def make(ctx: Context) -> QDialog:
        from curvis.charts.builder import default_spec, with_variant
        from curvis.charts.spec import ChartFamily, ChartVariant
        from curvis.core import add_graph
        from curvis.ui.format_dialog import FormatDialog
        from tests.unit.charts_tables import two_way_table

        table = two_way_table()
        doc = Document()
        doc.execute(AddTable(table))
        spec = with_variant(default_spec(table, ChartFamily.BAR), ChartVariant(variant_name), table)
        doc.execute(add_graph(doc, spec))
        dialog = FormatDialog(doc, spec.id, scheduler=ctx.scheduler)
        dialog.set_section(section)
        return dialog

    return make


def _close_table(_ctx: Context) -> QDialog:
    from curvis.analysis.base import Analysis
    from curvis.analysis.compare.ttest_analysis import TTestParams
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily

    doc = grouped_document()
    table = doc.tables[0]
    group_ids = tuple(g.id for g in table.replicate_groups[:2])
    analysis = Analysis("t_test", table.id, group_ids, TTestParams())
    graph = default_spec(table, ChartFamily.BAR)
    return CloseTableDialog(table.name, [analysis], [graph])


def _apply_chain(_ctx: Context) -> QDialog:
    """A table whose names differ: matches by place, something left out and not used."""
    from curvis.analysis.base import Analysis, get, load_builtin
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily
    from curvis.core import AddColumn, add_analysis
    from curvis.ui.apply_chain_dialog import ApplyChainDialog

    load_builtin()
    doc = grouped_document()
    table = doc.tables[0]
    for type_id in ("hill_4pl", "t_test"):
        kind = get(type_id)
        inputs = tuple(g.id for g in table.replicate_groups[:2])
        doc.execute(add_analysis(doc, Analysis(type_id, "t", inputs, kind.default_params())))
    doc.execute(add_graph(doc, default_spec(table, ChartFamily.XY)))
    standard = Column.new("Standard", ColumnRole.Y, [float(i) for i in range(8)], id="standard")
    doc.execute(AddColumn("t", standard))
    line = get("linear_regression")
    doc.execute(add_analysis(doc, Analysis(line.id, "t", ("standard",), line.default_params())))
    columns = [Column.new("Dose", ColumnRole.X, [1.0, 2.0])]
    columns += [Column.new(n, ColumnRole.Y, [1.0, 2.0]) for n in ("Control", "Compound 7")]
    columns.append(Column.new("Notes", ColumnRole.TEXT, ["a", "b"]))
    doc.execute(AddTable(Table("Plate 2", columns, id="plate2")))
    return ApplyChainDialog(doc, "t")


def _close_table_plain(_ctx: Context) -> QDialog:
    return CloseTableDialog("Viability")


def _page_setup(_ctx: Context) -> QDialog:
    """A page made smaller than its panels: the dialog warns."""
    from curvis.charts.layout import LayoutSpec, PageSize, Panel
    from curvis.ui.page_setup_dialog import PageSetupDialog

    panels = (Panel("a", 0, 0, 88, 58), Panel("b", 92, 0, 88, 58))
    dialog = PageSetupDialog(LayoutSpec("Figure 1", panels=panels))
    dialog.size_box.setCurrentIndex(list(PageSize).index(PageSize.SINGLE))
    return dialog


def _layout_text(section: int, kind: str = "text") -> Callable[[Context], QDialog]:
    """The letters and annotations of a layout: a section, with an annotation selected."""

    def make(_ctx: Context) -> QDialog:
        from curvis.charts.layout import LayoutSpec, Panel
        from curvis.charts.render_qt.layout_view import Source
        from curvis.charts.spec import Anchor, Annotation, AnnotationKind
        from curvis.ui.layout_text_dialog import LayoutTextDialog
        from curvis.ui.value_picker import ValueSource

        doc, graph_id = graph_document()
        page = Anchor.PAGE
        annotations = (
            Annotation(AnnotationKind.ARROW, 0.5, 0.8, 0.7, 0.7, anchor=page),
            Annotation(AnnotationKind.RECTANGLE, 0.1, 0.6, 0.4, 0.9, anchor=page),
            Annotation(AnnotationKind.TEXT, 0.5, 0.6, anchor=page, text="n = 4 per group"),
        )
        panels = (Panel(graph_id, 0, 0, 88, 58), Panel(graph_id, 92, 0, 88, 58))
        layout = LayoutSpec("Figure 1", panels=panels, annotations=annotations)
        dialog = LayoutTextDialog(
            layout, lambda i: Source(doc.graph(i), None), ValueSource(doc, None, {})
        )
        if section:
            dialog.show_annotation(next(a.id for a in annotations if a.kind.value == kind))
        return dialog

    return make


def _crop_image(vector: bool = False) -> Callable[[Context], QDialog]:
    """A gel (or a drawing), cropped already."""

    def make(_ctx: Context) -> QDialog:
        import io

        import numpy as np
        from PIL import Image

        from curvis.charts.images import FULL, Crop, ImageFormat, ProjectImage, cropped
        from curvis.charts.layout import Panel
        from curvis.ui.crop_dialog import CropDialog

        if vector:
            data = (
                b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">'
                b'<circle cx="150" cy="100" r="80" fill="#00a6a6"/></svg>'
            )
            image = ProjectImage("Scheme", ImageFormat.SVG, 300, 200, data)
        else:
            file = io.BytesIO()
            Image.fromarray(np.tile(np.arange(240, dtype=np.uint8), (160, 1))).save(file, "PNG")
            image = ProjectImage("Gel", ImageFormat.PNG, 240, 160, file.getvalue())
        panel = Panel("", 0, 0, 60, 40, image_id=image.id, crop=FULL)
        return CropDialog(cropped(panel, image, Crop(0.1, 0.25, 0.9, 0.75)), image)

    return make


def _add_from_project(state: str) -> Callable[[Context], QDialog]:
    """``state``: "" (no project picked), "read", or "ticked" with unsaved changes."""

    def make(ctx: Context) -> QDialog:
        import tempfile

        from curvis.charts.builder import default_spec
        from curvis.charts.spec import ChartFamily
        from curvis.compute.source_project import SourceProject
        from curvis.io.project import save
        from curvis.ui.add_from_project_dialog import AddFromProjectDialog, OtherProject

        projects = []
        if state:
            path = Path(tempfile.mkdtemp()) / "Kinetics of the second enzyme.cvp"
            other = sample_document()
            for family in (ChartFamily.XY, ChartFamily.BAR):
                other.execute(add_graph(other, default_spec(other.table("t"), family)))
            save(other, path)
            projects = [OtherProject(path, modified=state == "ticked")]
        dialog = AddFromProjectDialog(
            Document(), projects, lambda path: SourceProject(path, ctx.scheduler)
        )
        if dialog.source is not None and state == "ticked":
            source = dialog.source
            source.ready.connect(lambda: dialog.set_ticked(list(dialog._items)))
        return dialog

    return make


def _delete_analysis(_ctx: Context) -> QDialog:
    from curvis.ui.close_table_dialog import DeleteDialog

    return DeleteDialog(
        "Delete analysis",
        "Deleting “4PL dose-response” removes the analysis and its results from the project.",
        "Delete analysis",
        ["Its fitted curves on 2 graphs"],
    )


def _delete_graph(_ctx: Context) -> QDialog:
    from curvis.ui.close_table_dialog import DeleteDialog

    return DeleteDialog(
        "Delete graph",
        "Deleting “XY graph · Assay” removes the graph from the project.",
        "Delete graph",
    )


def graph_document(family_name: str = "xy") -> tuple[Document, str]:
    """The grouped sample document with one graph; returns it and the graph's id."""
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily
    from curvis.core import add_graph

    doc = grouped_document()
    # As the app does: calculated columns count as filled before their values arrive.
    calculated = {c.column_id for calc in doc.calculations for c in calc.columns}
    spec = default_spec(doc.table("t"), ChartFamily(family_name), calculated=calculated)
    doc.execute(add_graph(doc, spec))
    doc.undo_stack.clear()
    return doc, spec.id


def many_series_document(count: int = 8) -> Document:
    """A time course of ``count`` series with three replicates each."""
    from curvis.core import GroupColumns

    times = [0.0, 2.0, 4.0, 6.0, 8.0]
    columns = [Column.new("Time", ColumnRole.X, times, id="time", unit="h")]
    names = ["Control", *(f"{3 * i} nM" for i in range(1, count))]
    for i, name in enumerate(names):
        for k in range(3):
            values = [0.1 + t * (0.2 - 0.02 * i) * (1 + 0.05 * k) for t in times]
            columns.append(Column.new(f"{name} {k + 1}", ColumnRole.Y, values, id=f"{i}-{k}"))
    doc = Document()
    doc.execute(AddTable(Table("Dose series", columns, id="t")))
    for i, name in enumerate(names):
        doc.execute(GroupColumns("t", [f"{i}-{k}" for k in range(3)], name))
    doc.undo_stack.clear()
    return doc


def survival_document() -> Document:
    """Two groups with a time and an event column each."""
    groups = {
        "Placebo": ([6, 9, 11, 14, 15, 18, 21, 24], [1, 1, 1, 1, 0, 1, 1, 1]),
        "Treated": ([12, 19, 22, 27, 34, 38, 40, 40], [1, 1, 0, 1, 1, 0, 0, 0]),
    }
    columns = []
    for name, (times, events) in groups.items():
        columns.append(Column.new(name, ColumnRole.TIME, times, id=f"{name}-time", unit="days"))
        columns.append(Column.new(f"{name} event", ColumnRole.EVENT, events, id=f"{name}-event"))
    doc = Document()
    doc.execute(AddTable(Table("Mice", columns, id="t")))
    doc.undo_stack.clear()
    return doc


def _plot(
    make_document: Callable[[], Document], kind: str = "", ticked: int | None = None
) -> Callable[[Context], QDialog]:
    """The Plot window for a new graph, on the type ``kind`` with ``ticked`` series."""

    def make(ctx: Context) -> QDialog:
        from curvis.charts.plot_types import Plotter, PlotType
        from curvis.ui.plot_dialog import PlotDialog

        doc = make_document()
        results = {}
        for analysis in doc.analyses:
            data = analysis.analysis_type.gather(doc.table("t").included(), analysis)
            results[analysis.id] = analysis.analysis_type.run(data, analysis.params)
        plotter = Plotter(doc.table("t"), doc.analyses)
        dialog = PlotDialog(doc, plotter, scheduler=ctx.scheduler, results=results)
        if kind:
            dialog.types.choose(PlotType(kind))
            dialog.types.tiles[PlotType(kind)].setFocus()
        if ticked is not None:
            dialog.series.tick(dialog.series.ticked()[ticked:], False)
        return dialog

    return make


def _change_type(ctx: Context) -> QDialog:
    from curvis.charts.plot_types import Plotter
    from curvis.ui.plot_dialog import PlotDialog

    doc, graph_id = graph_document()
    plotter = Plotter(doc.table("t"), doc.analyses, current=doc.graph(graph_id))
    return PlotDialog(doc, plotter, scheduler=ctx.scheduler)


def _format(section: int) -> Callable[[Context], QDialog]:
    def make(ctx: Context) -> QDialog:
        from curvis.ui.format_dialog import FormatDialog

        doc, graph_id = graph_document()
        dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
        dialog.set_section(section)
        return dialog

    return make


def _format_axis_ticks(ctx: Context) -> QDialog:
    """The Axes section on a log axis (decades shown)."""
    from dataclasses import replace

    from curvis.charts.spec import NumberFormat, Scale
    from curvis.core import edit_graph
    from curvis.ui.format_dialog import AXES, FormatDialog

    doc, graph_id = graph_document()
    graph = doc.graph(graph_id)
    x_axis = replace(graph.x_axis, scale=Scale.LOG, number_format=NumberFormat.POWERS)
    doc.execute(edit_graph(doc, replace(graph, x_axis=x_axis)))
    dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
    dialog.set_section(AXES)
    return dialog


def _format_bar_series(ctx: Context) -> QDialog:
    from curvis.ui.format_dialog import SERIES, FormatDialog

    doc, graph_id = graph_document("bar")
    dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
    dialog.set_section(SERIES)
    dialog.select_series([s.source for s in dialog.spec.series])
    return dialog


def _format_error_band(ctx: Context) -> QDialog:
    """The Series section of an XY graph whose first series draws an SD band."""
    from dataclasses import replace

    from curvis.charts.spec import ErrorDisplay
    from curvis.core import edit_graph
    from curvis.ui.format_dialog import SERIES, FormatDialog

    doc, graph_id = graph_document()
    graph = doc.graph(graph_id)
    first = graph.series[0]
    banded = replace(first, error_style=replace(first.error_style, show_as=ErrorDisplay.BAND))
    doc.execute(edit_graph(doc, replace(graph, series=(banded, *graph.series[1:]))))
    dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
    dialog.set_section(SERIES)
    dialog.select_series([first.source])
    return dialog


def _linked_constants(state: str) -> Callable[[Context], QDialog]:
    """The Constants dialog and its editor with a constant from the results of a fit
    (``state``: "list", "editor" or "gone", without the results)."""

    def make(ctx: Context) -> QDialog:
        from curvis.compute.analysis_engine import analysis_job
        from curvis.samples import dose_response
        from curvis.ui.constants_dialog import ResultValues
        from curvis.ui.value_picker import ValuePicker, ValueSource

        doc = dose_response()
        table, analysis = doc.tables[0], doc.analyses[0]
        job = analysis_job(table, analysis)
        source = ValueSource(doc, table.id, {analysis.id: job.fn(*job.args)})
        picker = ValuePicker(source, for_text=False)
        model = picker.grids[0].model()
        labels = [str(model.index(r, 0).data()) for r in range(model.rowCount())]
        picker.pick_cell(0, labels.index("EC50"), 1)
        value = picker.value
        assert value is not None
        constant = ProjectConstant("EC50_ctrl", 0.0, "µM", link=value.ref)
        picker.deleteLater()
        doc.execute(AddConstant(ProjectConstant("k_on", 1.2e6, "1/(M·s)")))
        doc.execute(AddConstant(constant))
        if state == "gone":
            source.results = {}
        if state == "list":
            return ConstantsDialog(doc, ctx.settings, values=ResultValues(source))
        return ConstantEditor("Edit constant", constant, values=ResultValues(source))

    return make


def _pick_value(for_text: bool, style: str = "results") -> Callable[[Context], QDialog]:
    """Insert calculated value, with the results of a fit."""

    def make(ctx: Context) -> QDialog:
        from curvis.analysis.anchored import NumberStyle
        from curvis.compute.analysis_engine import analysis_job
        from curvis.samples import dose_response
        from curvis.ui.value_picker import ValuePicker, ValueSource

        doc = dose_response()
        table, analysis = doc.tables[0], doc.analyses[0]
        job = analysis_job(table, analysis)
        source = ValueSource(doc, table.id, {analysis.id: job.fn(*job.args)})
        dialog = ValuePicker(source, for_text=for_text)
        dialog.style_combo.setCurrentIndex(dialog.style_combo.findData(NumberStyle(style)))
        return dialog

    return make


def _format_annotations(kind_name: str, *, right: bool = False) -> Callable[[Context], QDialog]:
    """The Annotations section with one annotation of each kind, ``kind_name`` selected
    (``right``: on a graph with a right-hand Y axis)."""

    def make(ctx: Context) -> QDialog:
        from dataclasses import replace

        from curvis.charts.spec import (
            Annotation,
            AnnotationKind,
            AnnotationStyle,
            LineStyle,
            YAxis,
        )
        from curvis.core import edit_graph, set_annotation
        from curvis.ui.format_dialog import FormatDialog

        doc, graph_id = graph_document()
        if right:
            graph = doc.graph(graph_id)
            last = replace(graph.series[-1], axis=YAxis.RIGHT)
            graph = replace(graph, series=(*graph.series[:-1], last))
            doc.execute(edit_graph(doc, graph))
        shade = AnnotationStyle(fill="#e69f00", line_style=LineStyle.NONE)
        shown = ""
        dashed = AnnotationStyle(line_style=LineStyle.DASH)
        across = (
            Annotation(AnnotationKind.Y_LINE, 0.0, 30.0, style=dashed),
            Annotation(AnnotationKind.X_BAND, 1.0, 0.0, 2.0, 0.0, style=shade),
        )
        if AnnotationKind(kind_name) not in {a.kind for a in across}:
            across = ()
        for annotation in (
            Annotation(AnnotationKind.RECTANGLE, 5.0, 5.0, 15.0, 65.0, style=shade),
            Annotation(AnnotationKind.LINE, -100.0, 30.0, 100.0, 30.0),
            Annotation(AnnotationKind.ARROW, 20.0, 40.0, 11.0, 54.0),
            Annotation(AnnotationKind.TEXT, 16.0, 39.0, text="Plateau"),
            *across,
        ):
            doc.execute(set_annotation(doc, graph_id, annotation))
            if annotation.kind is AnnotationKind(kind_name):
                shown = annotation.id
        dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
        dialog.show_annotation(shown)
        return dialog

    return make


def _format_fill(ctx: Context) -> QDialog:
    """The Series section of an XY graph whose first series fills to a baseline in two
    colours."""
    from dataclasses import replace

    from curvis.charts.spec import AreaFill
    from curvis.core import edit_graph
    from curvis.ui.format_dialog import SERIES, FormatDialog

    doc, graph_id = graph_document()
    graph = doc.graph(graph_id)
    first = graph.series[0]
    filled = replace(first, fill=AreaFill(on=True, baseline=2.0, below_color="#d62728"))
    doc.execute(edit_graph(doc, replace(graph, series=(filled, *graph.series[1:]))))
    dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
    dialog.set_section(SERIES)
    dialog.select_series([first.source])
    return dialog


def _format_right_axis(section: int) -> Callable[[Context], QDialog]:
    """The Axes or Series section of an XY graph with a series on a right-hand Y axis."""

    def make(ctx: Context) -> QDialog:
        from curvis.charts.builder import with_y_axis
        from curvis.charts.spec import YAxis
        from curvis.core import edit_graph
        from curvis.ui.format_dialog import AXES, FormatDialog

        doc, graph_id = graph_document()
        graph = doc.graph(graph_id)
        last = graph.series[-1].source
        table = doc.table(graph.table_id)
        doc.execute(edit_graph(doc, with_y_axis(graph, [last], YAxis.RIGHT, table)))
        dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
        if section == AXES:
            dialog.axes_list.setCurrentRow(2)
        else:
            dialog.select_series([last])
        dialog.set_section(section)
        return dialog

    return make


def _format_interaction_series(ctx: Context) -> QDialog:
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily
    from curvis.core import add_analysis, add_graph
    from curvis.ui.format_dialog import SERIES, FormatDialog
    from tests.unit.charts_tables import two_way_analysis, two_way_table

    table = two_way_table()
    doc = Document()
    doc.execute(AddTable(table))
    analysis = two_way_analysis(table)
    doc.execute(add_analysis(doc, analysis))
    graph = default_spec(table, ChartFamily.INTERACTION, [analysis])
    doc.execute(add_graph(doc, graph))
    dialog = FormatDialog(doc, graph.id, scheduler=ctx.scheduler)
    dialog.set_section(SERIES)
    dialog.select_series([s.source for s in dialog.spec.series])
    return dialog


def heat_map_document(matrix: bool = False) -> tuple[Document, str]:
    """A table of genes × samples with a correlation, and a heat map of either."""
    from curvis.charts.builder import correlation_spec, default_spec
    from curvis.charts.spec import ChartFamily
    from curvis.core import add_analysis, add_graph
    from tests.unit.heat_map_cases import correlation_of, expression_table

    table = expression_table()
    doc = Document()
    doc.execute(AddTable(table))
    analysis = correlation_of(table)
    doc.execute(add_analysis(doc, analysis))
    heat_map = default_spec(table, ChartFamily.HEAT_MAP)
    spec = correlation_spec(table, analysis) if matrix else heat_map
    doc.execute(add_graph(doc, spec))
    doc.undo_stack.clear()
    return doc, spec.id


def _format_heat_map(section: int, matrix: bool = False) -> Callable[[Context], QDialog]:
    def make(ctx: Context) -> QDialog:
        from curvis.ui.format_dialog import AXES, FormatDialog

        doc, graph_id = heat_map_document(matrix)
        dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
        dialog.set_section(section)
        if section == AXES:
            dialog.axes_list.setCurrentRow(2)
        return dialog

    return make


def _edit_heat_map_style(ctx: Context) -> QDialog:
    from curvis.charts.style import extract_style
    from curvis.core import save_style
    from curvis.ui.format_dialog import COLORS
    from curvis.ui.style_dialogs import EditStyleDialog

    doc, graph_id = heat_map_document()
    doc.execute(save_style(doc, "Expression", extract_style(doc.graph(graph_id), {})))
    graphs = [(graph_id, "Heat map")]
    dialog = EditStyleDialog(doc, doc.styles[0], graphs, scheduler=ctx.scheduler)
    dialog.set_section(COLORS)
    return dialog


def _format_bad_range(ctx: Context) -> QDialog:
    from curvis.ui.format_dialog import AXES, FormatDialog

    doc, graph_id = graph_document()
    dialog = FormatDialog(doc, graph_id, scheduler=ctx.scheduler)
    dialog.set_section(AXES)
    dialog.axis_from.setText("10")
    dialog.axis_to.setText("1")
    dialog.axis_from.textEdited.emit("10")
    return dialog


def _export(_ctx: Context) -> QDialog:
    from curvis.ui.export_dialog import ExportDialog

    doc, graph_id = graph_document()
    return ExportDialog(doc.graph(graph_id))


def _export_layout(_ctx: Context) -> QDialog:
    """A page with a panel that is cut off: the dialog warns."""
    from curvis.charts.layout import LayoutSpec, Panel
    from curvis.ui.export_dialog import ExportDialog
    from curvis.ui.layout_page import cut_note

    panels = (Panel("a", 0, 0, 88, 58), Panel("b", 120, 0, 88, 58))
    layout = LayoutSpec("Figure 1", panels=panels)
    return ExportDialog(layout, warnings=[cut_note(layout)])


def _export_data(csv: bool = False, busy: bool = False) -> Callable[[Context], QDialog]:
    def make(_ctx: Context) -> QDialog:
        from curvis.ui.export_data_dialog import DataExportChoice, DataFormat, ExportDataDialog

        choice = DataExportChoice(DataFormat.CSV if csv else DataFormat.EXCEL, decimal_comma=csv)
        counts = {"n_tables": 3, "n_analyses": 2, "n_graphs": 0 if busy else 4}
        return ExportDataDialog(choice, shown_table="Viability", busy=lambda: busy, **counts)

    return make


CRASH_REPORT = """Curvis 0.1.0b1
Python 3.12.3 (CPython)
Qt 6.9.0 (PySide6 6.9.0)
Linux 6.8.0 (x86_64)
Time 2026-11-05 14:02:11 UTC

Traceback (most recent call last):
  File "~/curvis/src/curvis/ui/graph_panel.py", line 214, in _on_series_toggled
    self.toggle_requested.emit(self.current_id, source, visible)
ValueError: series 'Drug' is not in this graph
"""


def _about(_ctx: Context) -> QDialog:
    from curvis.ui.about_dialog import AboutDialog

    return AboutDialog(version="1.3.0")


def _crash(_ctx: Context) -> QDialog:
    from curvis.ui.crash_dialog import CrashDialog

    path = Path("~/.local/share/Curvis/Curvis/crash/curvis-crash-20261105-140211.log")
    return CrashDialog(CRASH_REPORT, path)


def _update(state: str) -> Callable[[Context], QDialog]:
    def make(_ctx: Context) -> QDialog:
        from curvis.ui.updates import UpdateDialog
        from curvis.update.install import Method, Target
        from curvis.update.releases import Asset, Release, Version

        release = Release(
            Version(1, 1, 0),
            "v1.1.0",
            "Curvis 1.1.0",
            "### New\n\n- **Excluding values.** Mark single values as excluded.\n",
            "https://github.com/curvis-labs/curvis/releases/tag/v1.1.0",
            False,
            (Asset("Curvis-1.1.0-setup.exe", "https://example.org/x", 125_000_000),),
        )
        dialog = UpdateDialog(Target(Method.RUN_INSTALLER, "windows", "AMD64"))
        if state == "up_to_date":
            dialog.show_up_to_date()
        elif state == "checking":
            dialog.show_checking()
        else:
            dialog.show_available(release)
            if state == "downloading":
                dialog.show_downloading(45_000_000, 125_000_000)
            elif state == "failed":
                dialog.show_problem(
                    "Could not reach GitHub. Check your internet connection and try again."
                )
        return dialog

    return make


def style_document() -> tuple[Document, str, str]:
    """The grouped sample document with an XY and a bar graph and a saved style; returns
    it, the bar graph's id and the style's id."""
    from curvis.charts.builder import default_spec, graph_series_names
    from curvis.charts.spec import ChartFamily
    from curvis.charts.style import extract_style
    from curvis.core import add_graph, save_style

    doc, xy_id = graph_document()
    calculated = {c.column_id for calc in doc.calculations for c in calc.columns}
    bar = default_spec(doc.table("t"), ChartFamily.BAR, calculated=calculated)
    doc.execute(add_graph(doc, bar))
    xy = doc.graph(xy_id)
    style = extract_style(xy, graph_series_names(doc.table("t"), xy))
    doc.execute(save_style(doc, "Lab figures", style))
    doc.undo_stack.clear()
    return doc, bar.id, doc.styles[0].id


def _match_style(pick_style: bool) -> Callable[[Context], QDialog]:
    def make(ctx: Context) -> QDialog:
        from curvis.ui.match_style_dialog import STYLE, MatchStyleDialog

        doc, bar_id, style_id = style_document()
        dialog = MatchStyleDialog(doc, bar_id, scheduler=ctx.scheduler)
        if pick_style:
            dialog.pick_source(STYLE, style_id)
        return dialog

    return make


def _match_nothing_ticked(ctx: Context) -> QDialog:
    from curvis.ui.match_style_dialog import MatchStyleDialog

    doc, bar_id, _ = style_document()
    dialog = MatchStyleDialog(doc, bar_id, scheduler=ctx.scheduler)
    dialog.set_ticked([])
    return dialog


def _save_style(replace: bool) -> Callable[[Context], QDialog]:
    def make(_ctx: Context) -> QDialog:
        from curvis.charts.style import StyleLocation
        from curvis.ui.style_dialogs import SaveStyleDialog

        taken = {StyleLocation.PROJECT: ["Lab figures"], StyleLocation.SETTINGS: []}
        name = "Lab figures" if replace else "Poster 2027"
        return SaveStyleDialog(name, taken, origin="From XY graph · Dose response.")

    return make


def _edit_style(section: int) -> Callable[[Context], QDialog]:
    def make(ctx: Context) -> QDialog:
        from curvis.core import graph_names
        from curvis.ui.style_dialogs import EditStyleDialog

        doc, _bar_id, style_id = style_document()
        names = graph_names(doc, "t")
        graphs = [(g.id, names[g.id]) for g in doc.graphs]
        dialog = EditStyleDialog(doc, doc.style(style_id), graphs, scheduler=ctx.scheduler)
        dialog.set_section(section)
        return dialog

    return make


def _pick_style(_ctx: Context) -> QDialog:
    from curvis.charts.style import StyleLocation
    from curvis.ui.style_dialogs import PickStyleDialog

    doc, _bar_id, style_id = style_document()
    return PickStyleDialog([(doc.style(style_id), StyleLocation.PROJECT)])


DECAY = "Y = Plateau + (Y0 - Plateau)*e^(-K*X)"


def _decay():  # type: ignore[no-untyped-def]
    from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation

    return UserEquation(
        "One-phase decay (mine)",
        DECAY,
        (
            ParameterSetting("Y0", rule=Rule.Y_AT_X_MIN),
            ParameterSetting("Plateau", "Baseline", rule=Rule.Y_MIN, lower=0.0),
            ParameterSetting("K", value=0.3, lower=0.0),
        ),
    )


def _analyze_user_fit(ctx: Context) -> QDialog:
    from curvis.core.equation_commands import save_equation
    from curvis.ui.equation_library import EquationLibrary

    doc = grouped_document()
    doc.execute(save_equation(doc, _decay()))
    ctx.settings.equations = [_decay().__class__("Line through origin", "Y = Slope*X")]
    library = EquationLibrary(
        doc, lambda: ctx.settings.equations, lambda e: setattr(ctx.settings, "equations", e)
    )
    dialog = AnalyzeDialog(doc, "t", equations=library)
    dialog.set_analysis_type("user_fit")
    return dialog


def _analyze_no_equations(ctx: Context) -> QDialog:
    """Fit a curve without saved equations: only the New equation button."""
    dialog = AnalyzeDialog(grouped_document(), "t")
    dialog.set_analysis_type("hill_4pl")
    return dialog


def _pick_equation(_ctx: Context) -> QDialog:
    from curvis.analysis.fit.user import UserEquation
    from curvis.ui.equation_dialogs import PickEquationDialog

    return PickEquationDialog(
        [_decay(), UserEquation("Line through origin", "Y = Slope*X")], "lab equations.cvfit"
    )


def _equation(equation: str | None, place_settings: bool = False) -> Callable[[Context], QDialog]:
    def make(ctx: Context) -> QDialog:
        from dataclasses import replace

        from curvis.ui.equation_dialogs import EquationDialog
        from curvis.ui.equation_library import Place

        saved = replace(_decay(), equation=equation) if equation is not None else None
        taken = {Place.PROJECT: ["One-phase decay (mine)"], Place.SETTINGS: []}
        return EquationDialog(
            saved,
            {"k_on": 1.2e6},
            taken,
            place=Place.SETTINGS if place_settings else Place.PROJECT,
        )

    return make


def _plate(name: str, option: str = "") -> Callable[[Context], QDialog]:
    """The dialogs of plates, on a plate with standards and samples."""

    def build(_ctx: Context) -> QDialog:
        from curvis.charts.style import StyleLocation
        from curvis.data.plate import Plate
        from curvis.data.plate_fill import Block, SeriesOf, dilution_series
        from curvis.ui.plate import dialogs as d

        block = Block(0, 0, 7, 3) if option != "one_well" else Block(0, 0, 0, 0)
        plate = Plate.of_size(96)
        series = dilution_series(plate, Block(0, 0, 7, 1), SeriesOf.STANDARD, 1000, 2)
        plate = plate.with_wells(series)
        kept = [
            d.KeptLayout(plate.layout("ELISA, duplicates"), StyleLocation.PROJECT),
            d.KeptLayout(Plate.of_size(384).layout("Screen"), StyleLocation.SETTINGS),
        ]
        if name == "number":
            return d.NumberSamplesDialog(plate, block)
        if name == "series":
            dialog = d.DilutionSeriesDialog(plate, block)
            if option not in ("", "one_well"):
                dialog.set_series(SeriesOf(option))
            return dialog
        if name == "new":
            new = d.NewPlateDialog("Plate 1", ["Data 1"], kept, lambda: None)
            if option == "layout":
                new.layout_combo.setCurrentIndex(1)
            return new
        if name == "save":
            taken = {StyleLocation.PROJECT: ["ELISA"], StyleLocation.SETTINGS: []}
            save_as = "ELISA" if option == "replace" else "Cytokines"
            return d.SavePlateLayoutDialog(save_as, taken)
        if name == "manage":
            shown = kept if not option else []
            return d.ManagePlateLayoutsDialog(lambda: shown, lambda _k: None, lambda _k: None)
        if name == "rename":
            return d.RenameDialog("ELISA", lambda _n: option or None)
        if name == "unit":
            return d.ChangeUnitDialog(plate, option)
        return d.OtherUnitDialog()

    return build


SAMPLES: dict[str, Callable[[Context], QDialog]] = {
    "plate_number_samples": _plate("number"),
    "plate_number_samples_one_well": _plate("number", "one_well"),
    "plate_dilution_series": _plate("series"),
    "plate_dilution_series_sample": _plate("series", "sample"),
    "plate_dilution_series_diluted": _plate("series", "diluted"),
    "plate_new": _plate("new"),
    "plate_new_layout": _plate("new", "layout"),
    "plate_save_layout": _plate("save"),
    "plate_save_layout_replace": _plate("save", "replace"),
    "plate_manage_layouts": _plate("manage"),
    "plate_manage_layouts_none": _plate("manage", "none"),
    "plate_rename_layout": _plate("rename"),
    "plate_rename_layout_taken": _plate("rename", "There is already a plate layout of that name."),
    "plate_change_unit": _plate("unit", "ng/mL"),
    "plate_change_unit_other_kind": _plate("unit", "nM"),
    "plate_other_unit": _plate("other"),
    "page_setup": _page_setup,
    "layout_letters": _layout_text(0),
    "crop_image": _crop_image(),
    "add_from_project_none": _add_from_project(""),
    "add_from_project": _add_from_project("read"),
    "add_from_project_ticked": _add_from_project("ticked"),
    "crop_drawing": _crop_image(vector=True),
    "layout_annotations_text": _layout_text(1),
    "layout_annotations_rectangle": _layout_text(1, "rectangle"),
    "analyze_user_fit": _analyze_user_fit,
    "analyze_no_equations": _analyze_no_equations,
    "pick_equation": _pick_equation,
    "equation_new": _equation(None),
    "equation_edit": _equation(DECAY),
    "equation_bad": _equation("Y = Plateau + (Y0 - Plateau)*e^(-K*)"),
    "equation_constants": _equation("Y = A*e^(-k_on*X/F) + c", place_settings=True),
    "match_style": _match_style(False),
    "match_style_saved": _match_style(True),
    "match_nothing_ticked": _match_nothing_ticked,
    "save_style": _save_style(False),
    "save_style_replace": _save_style(True),
    "pick_style": _pick_style,
    "format_edit_style": _edit_style(0),
    "format_edit_style_axes": _edit_style(1),
    "format_edit_style_series": _edit_style(2),
    "import": _import,
    "import_excel": _import_excel,
    "import_prism": _import_prism,
    "bulk_rename": _bulk_rename,
    "bulk_rename_numbered": _bulk_rename_numbered,
    "calculate": _calculate,
    "calculate_paired": _calculate_paired,
    "calculate_custom": _calculate_custom,
    "analyze": _analyze,
    "analyze_advanced": _analyze_advanced,
    "analyze_nothing_ticked": _analyze_nothing_ticked,
    "analyze_t_test": _analyze_t_test,
    "analyze_anova_dunnett": _analyze_anova_dunnett,
    "analyze_repeated": _analyze_repeated,
    "analyze_two_way": _analyze_two_way,
    "format_interaction_series": _format_interaction_series,
    "analyze_fit": _analyze_fit,
    "analyze_fit_weighted": _analyze_fit_weighted,
    "analyze_linear": _analyze_linear,
    "analyze_biphasic_fixed": _analyze_biphasic_fixed,
    "analyze_bell": _analyze_bell,
    "analyze_competitive": _analyze_competitive,
    "analyze_filtered_out": _analyze_filtered_out,
    "analyze_repeated_spherical": _analyze_repeated_spherical,
    "constants": _constants,
    "constant_editor": _constant_editor,
    "constants_linked": _linked_constants("list"),
    "constant_editor_linked": _linked_constants("editor"),
    "constant_editor_gone": _linked_constants("gone"),
    "settings": _settings,
    "settings_new_graphs": _settings_tab(1),
    "settings_results": _settings_tab(2),
    "palette": _palette,
    "close_table": _close_table,
    "close_table_plain": _close_table_plain,
    "apply_chain": _apply_chain,
    "delete_analysis": _delete_analysis,
    "delete_graph": _delete_graph,
    "plot": _plot(grouped_document),
    "plot_line_only": _plot(many_series_document, "line_only", 6),
    "plot_clusters": _plot(two_way_document, "bar"),
    "plot_survival": _plot(survival_document),
    "plot_stacked": _plot(two_way_document, "stacked_bar"),
    "plot_before_after": _plot(two_way_document, "before_after"),
    "plot_histogram": _plot(grouped_document, "histogram"),
    "plot_replicates": _plot(many_series_document, "points_line"),
    "plot_heat_map": _plot(lambda: heat_map_document()[0], "heat_map"),
    "plot_correlation_matrix": _plot(lambda: heat_map_document()[0], "correlation_matrix"),
    "format_heat_map": _format_heat_map(0),
    "format_heat_map_color_bar": _format_heat_map(1),
    "format_heat_map_columns": _format_heat_map(2),
    "format_heat_map_colors": _format_heat_map(3),
    "format_correlation_matrix": _format_heat_map(0, True),
    "format_correlation_matrix_colors": _format_heat_map(3, True),
    "format_edit_heat_map_style": _edit_heat_map_style,
    "plot_nothing_ticked": _plot(grouped_document, "", 0),
    "plot_change_type": _change_type,
    "format_graph": _format(0),
    "format_axes": _format(1),
    "format_axis_ticks": _format_axis_ticks,
    "format_series": _format(2),
    "format_colors": _format(3),
    "format_bar_series": _format_bar_series,
    "format_error_band": _format_error_band,
    "format_fill": _format_fill,
    "format_right_axis": _format_right_axis(1),
    "format_right_axis_series": _format_right_axis(2),
    "format_annotations_text": _format_annotations("text"),
    "format_annotations_arrow": _format_annotations("arrow"),
    "format_annotations_rectangle": _format_annotations("rectangle"),
    "format_annotations_line_at_y": _format_annotations("y-line"),
    "format_annotations_right_axis": _format_annotations("y-line", right=True),
    "format_annotations_band_over_x": _format_annotations("x-band"),
    "pick_value": _pick_value(True),
    "pick_value_decimals": _pick_value(True, "decimals"),
    "pick_value_line": _pick_value(False),
    "format_grouped_bar": _format_variant("bar"),
    "format_violin": _format_variant("violin"),
    "format_stacked": _format_variant("stacked_bar"),
    "format_stacked_series": _format_variant("stacked_bar", 2),
    "format_before_after": _format_variant("before_after"),
    "format_before_after_series": _format_variant("before_after", 2),
    "format_histogram": _format_variant("histogram"),
    "format_hbar_axes": _format_variant("horizontal_bar", 1),
    "format_column_scatter_series": _format_variant("column_scatter", 2),
    "format_bad_range": _format_bad_range,
    "export_graph": _export,
    "export_layout": _export_layout,
    "export_data": _export_data(),
    "export_data_csv": _export_data(csv=True),
    "export_data_waiting": _export_data(busy=True),
    "crash": _crash,
    "about": _about,
    "update_checking": _update("checking"),
    "update_up_to_date": _update("up_to_date"),
    "update_available": _update("available"),
    "update_downloading": _update("downloading"),
    "update_failed": _update("failed"),
}


def settle(dialog: QDialog, ctx: Context, app: QApplication) -> None:
    """Wait until background reads are done and the layout is final."""
    app.processEvents()
    ctx.scheduler.wait_idle()
    for _ in range(3):
        app.processEvents()
