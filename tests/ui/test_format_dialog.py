"""The Format dialog, the Export dialog and the Graph panel's toolbar."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
from pytestqt.qtbot import QtBot

from curvis.charts.plot_types import PlotType
from curvis.charts.render_mpl.export import ExportFormat, TiffColors
from curvis.charts.richtext import Run, TextSpan
from curvis.charts.spec import (
    Anchor,
    AnnotationKind,
    ChartFamily,
    ChartVariant,
    ErrorBars,
    Frame,
    Gridlines,
    LabelAngle,
    LegendPosition,
    LineStyle,
    NumberFormat,
    Scale,
    Separator,
    Symbol,
    TextAlign,
    TickDirection,
    YAxis,
)
from curvis.compute import Scheduler
from curvis.core import AddTable
from curvis.settings import Settings
from curvis.ui.document_tab import DocumentTab
from curvis.ui.export_dialog import ExportDialog
from curvis.ui.format_dialog import (
    ANNOTATIONS,
    AXES,
    COLORS,
    EYE_ROLE,
    GRAPH,
    MIXED,
    SERIES,
    FormatDialog,
    MixedCombo,
    SeriesListDelegate,
)
from curvis.ui.main_window import MainWindow
from curvis.ui.toolbars import GRAPH_BUTTONS
from tests.ui.dialog_samples import Context, _format_variant, graph_document
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.ui.test_toolbars import native
from tests.unit.charts_tables import replicate_table


@pytest.fixture
def context(qapp: QApplication, tmp_path: Path) -> Iterator[Context]:
    store = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    ctx = Context(Settings(store), Scheduler(debounce_ms=0))
    yield ctx
    ctx.scheduler.shutdown()


def open_dialog(qtbot: QtBot, context: Context, family: str = "xy") -> tuple[FormatDialog, object]:
    doc, graph_id = graph_document(family)
    dialog = FormatDialog(doc, graph_id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)
    return dialog, doc


# --- Format dialog ------------------------------------------------------------------------


def test_opens_on_graph_with_the_title_focused(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    assert dialog.windowTitle() == "Format graph"
    assert dialog.tabs.currentIndex() == GRAPH
    assert dialog.focusWidget() is dialog.title_edit
    assert [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())] == [
        "Graph",
        "Axes",
        "Series",
        "Colors and text",
        "Annotations",
    ]
    assert dialog.aspect_buttons["wide"].isChecked()
    assert not dialog.width_spin.isEnabled()
    assert not dialog.changed


def test_graph_tab_title_size_and_legend(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    qtbot.keyClick(dialog.title_edit, Qt.Key.Key_End)
    qtbot.keyClicks(dialog.title_edit, " v2")
    assert dialog.spec.title == "Data 1 v2"
    dialog.aspect_buttons["tall"].click()
    assert dialog.spec.aspect_ratio == "tall" and dialog.width_spin.value() == 4.0
    dialog.aspect_buttons["custom"].click()
    assert dialog.width_spin.isEnabled()
    assert dialog.spec.custom_size == (4.0, 6.0)  # starts from the size shown
    dialog.width_spin.setValue(12.5)
    assert dialog.spec.page_size_cm == (12.5, 6.0)
    dialog.show_legend.click()
    assert dialog.spec.show_legend is False
    assert dialog.preview.spec == dialog.spec  # the preview follows at once


def test_line_style_none_removes_the_line_of_a_line_graph(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.type_combo.setCurrentIndex(dialog.type_combo.findData(PlotType.POINTS_LINE))
    dialog.type_combo.activated.emit(dialog.type_combo.currentIndex())
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)

    def pens() -> list[object]:
        parts = dialog.preview._xy_parts
        assert parts is not None
        return [item.opts["pen"] for item, _bars in parts.series]

    assert all(pen is not None for pen in pens())
    dialog.set_section(SERIES)
    dialog.select_series([s.source for s in dialog.spec.series])
    dialog.line_style.setCurrentIndex(dialog.line_style.index_of(LineStyle.NONE))
    dialog.line_style.activated.emit(dialog.line_style.currentIndex())
    assert all(pen is None for pen in pens())
    assert dialog.type_combo.currentData() == PlotType.SCATTER  # the type follows
    dialog.line_style.setCurrentIndex(dialog.line_style.index_of(LineStyle.DOT))
    dialog.line_style.activated.emit(dialog.line_style.currentIndex())
    assert dialog.type_combo.currentData() == PlotType.POINTS_LINE


def test_series_tab_legend_label(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    first, second = (s.source for s in dialog.spec.series[:2])
    dialog.select_series([first])
    name = dialog.label_edit.text()
    assert name and dialog.label_field.isEnabled() and not dialog.changed
    dialog.label_edit.selectAll()
    qtbot.keyClicks(dialog.label_edit, "E. coli ")
    dialog.label_edit.selectAll()
    qtbot.keyClick(dialog.label_edit, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    assert dialog.label_edit.text() == "E. coli "  # as typed
    (label,) = dialog.spec.legend_labels
    assert label.sources == (first,) and label.runs == (Run("E. coli", italic=True),)
    assert dialog.preview.legend_names()[0] == "E. coli"
    assert dialog.series_list.item(0).text() == name  # the list names the columns
    dialog.select_series([first, second])
    assert not dialog.label_field.isEnabled() and dialog.label_edit.text() == ""
    assert dialog.label_edit.placeholderText() == MIXED
    dialog.select_series([first])
    dialog.label_edit.selectAll()
    qtbot.keyClick(dialog.label_edit, Qt.Key.Key_Delete)
    assert dialog.label_edit.text() == "" and dialog.label_edit.placeholderText() == name
    assert dialog.spec.legend_labels == () and not dialog.changed
    dialog.in_legend.click()  # not in the legend: no label to edit
    assert not dialog.label_field.isEnabled()


def test_graph_tab_legend_place(qtbot: QtBot, context: Context) -> None:
    """The legend goes outside the plot unless the user puts it inside; the choice is
    off while the graph shows no legend."""
    dialog, _doc = open_dialog(qtbot, context)
    combo = dialog.legend_position
    assert combo.currentData() == LegendPosition.OUTSIDE and combo.isEnabled()
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Outside the plot",
        "Inside the plot",
    ]
    combo.setCurrentIndex(combo.findData(LegendPosition.INSIDE))
    combo.activated.emit(combo.currentIndex())
    assert dialog.spec.legend_position is LegendPosition.INSIDE
    assert dialog.preview.spec == dialog.spec
    dialog.show_legend.click()
    assert not combo.isEnabled() and not dialog.legend_position_label.isEnabled()
    dialog.show_legend.click()
    assert combo.isEnabled()
    assert dialog.spec.legend_position is LegendPosition.INSIDE


def test_graph_tab_name(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    assert dialog.name_edit.text() == "" and dialog.name_edit.placeholderText() == "XY graph"
    qtbot.keyClicks(dialog.name_edit, "  Dose   response ")
    assert dialog.spec.name == "Dose response" and dialog.skeleton.ok_button.isEnabled()
    dialog.name_edit.clear()
    qtbot.keyClicks(dialog.name_edit, "XY graph")  # the default name: stored as ""
    assert dialog.spec.name == ""


def test_graph_tab_name_taken_by_another_graph(qtbot: QtBot, context: Context) -> None:
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily
    from curvis.core import add_graph

    doc, graph_id = graph_document()
    doc.execute(add_graph(doc, default_spec(doc.table("t"), ChartFamily.XY)))
    dialog = FormatDialog(doc, graph_id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.keyClicks(dialog.name_edit, "xy GRAPH 2")
    assert not dialog.skeleton.ok_button.isEnabled()
    assert "already a graph called 'XY graph 2'" in dialog.skeleton.feedback.text()
    qtbot.keyClick(dialog.name_edit, Qt.Key.Key_Backspace)
    assert dialog.skeleton.ok_button.isEnabled() and dialog.spec.name == "xy GRAPH"


def test_axes_tab(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    assert dialog.axis_title.isVisible() and dialog.major_step.isVisible()  # nothing to open
    assert dialog.axis_width.isVisible()
    dialog.axis_title.setText("Dose (nM)")
    dialog.axis_title.textEdited.emit("Dose (nM)")
    dialog.log.click()
    assert dialog.spec.x_axis.title == "Dose (nM)" and dialog.spec.x_axis.scale is Scale.LOG
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)  # new plot data for the log axis
    dialog.axes_list.setCurrentRow(1)
    assert dialog.axis_title.text() == dialog.spec.y_axis.title
    dialog.axis_from.setText("0")
    dialog.axis_from.textEdited.emit("0")
    dialog.axis_to.setText("100")
    dialog.axis_to.textEdited.emit("100")
    assert (dialog.spec.y_axis.minimum, dialog.spec.y_axis.maximum) == (0.0, 100.0)
    dialog.axis_labels.click()
    assert dialog.spec.y_axis.show_labels is False


@pytest.mark.parametrize(
    ("low", "high", "log", "reason"),
    [
        ("10", "1", False, "Enter a From value below the To value."),
        ("abc", "", False, "Enter a number for the range, or leave it empty for Auto."),
        ("0", "", True, "A log axis must start above 0. Enter a From value above 0."),
    ],
)
def test_a_bad_range_disables_apply_and_says_why(
    qtbot: QtBot, context: Context, low: str, high: str, log: bool, reason: str
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    if log:
        dialog.log.click()
    dialog.axis_to.setText(high)
    dialog.axis_from.setText(low)
    dialog.axis_from.textEdited.emit(low)
    ok = dialog.skeleton.ok_button
    assert ok is not None and not ok.isEnabled()
    assert dialog.skeleton.feedback.text() == reason
    dialog.axis_from.setText("")
    dialog.axis_to.setText("")
    dialog.axis_from.textEdited.emit("")
    assert ok.isEnabled() and not dialog.skeleton.feedback.text()


def test_series_style_and_mixed_values(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    control, drug = (s.source for s in dialog.spec.series[:2])
    dialog.select_series([control, drug])
    assert dialog.selection_note.text() == "2 series selected."
    assert dialog.symbol.currentText() == MIXED  # circle and square
    assert dialog.symbol_size.value() == 7.0  # the same in both
    dialog.symbol.setCurrentIndex(dialog.symbol.index_of(Symbol.DIAMOND))
    dialog.symbol.activated.emit(dialog.symbol.currentIndex())
    assert {s.symbol for s in dialog.spec.series[:2]} == {Symbol.DIAMOND}
    dialog.symbol_size.setValue(9.0)
    dialog.line_style.setCurrentIndex(dialog.line_style.index_of(LineStyle.DASH))
    dialog.line_style.activated.emit(dialog.line_style.currentIndex())
    dialog.line_width.setValue(2.5)
    first, second = dialog.spec.series[:2]
    assert (first.size, first.line_style, first.line_width) == (9.0, LineStyle.DASH, 2.5)
    assert first == replace(second, source=first.source, color=first.color)
    dialog.select_series([control])
    dialog.error_bars.setCurrentIndex(dialog.error_bars.index_of(ErrorBars.SEM))
    dialog.error_bars.activated.emit(dialog.error_bars.currentIndex())
    assert dialog.spec.series[0].error_bars is ErrorBars.SEM
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)


def test_series_color_and_legend(qtbot: QtBot, context: Context, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    monkeypatch.setattr(dialog, "_ask_color", lambda start: "#123456")
    dialog.color.setCurrentIndex(dialog.color.index_of("Other…"))
    dialog.color.activated.emit(dialog.color.currentIndex())
    assert dialog.spec.series[0].color == "#123456"
    dialog.in_legend.click()
    assert dialog.spec.series[0].in_legend is False
    assert dialog.series_list.item(0).text() == "Control"


def eye_of(dialog: FormatDialog, row: int) -> QPoint:
    rect = dialog.series_list.visualItemRect(dialog.series_list.item(row))
    return SeriesListDelegate.eye_rect(rect).center()


def test_the_eye_in_the_series_list_hides_a_series_like_a_legend_click(
    qtbot: QtBot, context: Context
) -> None:
    """Each series row ends in an eye, open while the series is shown: clicking it makes
    the same change as clicking the series in the legend, without changing the selection."""
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    first, second = (s.source for s in dialog.spec.series[:2])
    dialog.select_series([first])
    items = dialog.series_list
    assert items.item(1).data(EYE_ROLE) is True
    qtbot.mouseClick(items.viewport(), Qt.MouseButton.LeftButton, pos=eye_of(dialog, 1))
    assert dialog.spec == dialog.original.with_series_visible(second, False)
    assert items.item(1).data(EYE_ROLE) is False
    assert dialog.selected_sources() == [first]  # the click did not select the row
    assert "hidden" in items.item(1).data(Qt.ItemDataRole.AccessibleTextRole)
    qtbot.mouseClick(items.viewport(), Qt.MouseButton.LeftButton, pos=eye_of(dialog, 1))
    assert dialog.spec == dialog.original


def test_space_shows_or_hides_the_selected_series(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    first, second = (s.source for s in dialog.spec.series[:2])
    dialog.select_series([first])
    dialog.series_list.setFocus()
    qtbot.keyClick(dialog.series_list, Qt.Key.Key_Space)
    assert not dialog.spec.series_for(first).visible  # type: ignore[union-attr]
    dialog.select_series([first, second])  # one hidden, one shown: Space shows both
    qtbot.keyClick(dialog.series_list, Qt.Key.Key_Space)
    assert all(s.visible for s in dialog.spec.series)
    qtbot.keyClick(dialog.series_list, Qt.Key.Key_Space)
    assert [s.visible for s in dialog.spec.series[:2]] == [False, False]


def test_only_graphs_with_a_clickable_legend_have_eyes(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    assert dialog.series_list.item(0).data(EYE_ROLE) is None
    dialog.toggle_shown([dialog.spec.series[0].source])
    assert dialog.spec == dialog.original


def test_add_remove_and_reorder_series(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    sources = [s.source for s in dialog.spec.series]
    dialog.select_series([sources[0]])
    dialog.remove_selected()
    assert [s.source for s in dialog.spec.series] == sources[1:]
    assert dialog.add_button.isEnabled()
    dialog.add_series(sources[0])
    assert [s.source for s in dialog.spec.series] == [*sources[1:], sources[0]]
    assert not dialog.add_button.isEnabled()
    assert dialog.add_button.toolTip() == "Every series of the table is in the graph."
    assert dialog.selected_sources() == [sources[0]]  # the added series is selected
    dialog.move_selected(-1)
    dialog.move_selected(-1)
    assert [s.source for s in dialog.spec.series] == sources
    assert not dialog.up_button.isEnabled()
    dialog.series_list.setFocus()
    qtbot.keyClick(dialog.series_list, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert [s.source for s in dialog.spec.series][1] == sources[0]
    dialog.select_series(sources)
    assert not dialog.remove_button.isEnabled()  # a graph keeps one series


def test_bar_graphs_disable_what_they_do_not_use(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    assert not dialog.symbol.isEnabled() and not dialog.line_width.isEnabled()
    assert dialog.error_bars.isEnabled() and dialog.color.isEnabled()
    assert "Bar graphs use only" in dialog.series_note.text()
    dialog.set_section(AXES)
    assert not dialog.axis_from.isEnabled()
    assert dialog.axis_note.text().startswith("This axis shows the series by name")
    dialog.axes_list.setCurrentRow(1)
    assert not dialog.log.isEnabled() and dialog.axis_from.isEnabled()


def test_survival_graphs_toggle_their_bands(qtbot: QtBot, context: Context) -> None:
    from curvis.charts.builder import default_spec
    from curvis.core import Document, add_graph
    from tests.unit.charts_tables import survival_table

    doc = Document()
    table = survival_table()
    doc.execute(AddTable(table))
    spec = default_spec(table, ChartFamily.SURVIVAL)
    doc.execute(add_graph(doc, spec))
    doc.undo_stack.clear()
    dialog = FormatDialog(doc, spec.id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)
    assert dialog.show_bands.isVisible() and dialog.show_bands.isChecked()
    dialog.show_bands.setChecked(False)
    assert dialog.spec.show_bands is False
    dialog.set_section(SERIES)
    assert not dialog.symbol.isEnabled() and not dialog.error_bars.isEnabled()
    assert dialog.symbol_size.isEnabled() and dialog.line_width.isEnabled()
    assert "censored times" in dialog.series_note.text()
    assert dialog.spec.show_bands is False  # applied as one step, like every Format change


def test_only_survival_graphs_offer_bands(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    assert not dialog.show_bands.isVisible()


def test_colors_and_text(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(COLORS)
    dialog.text_size.setValue(14)
    assert dialog.spec.text_size == 14.0
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    dialog.color.setCurrentIndex(dialog.color.index_of("#e69f00"))
    dialog.color.activated.emit(dialog.color.currentIndex())
    dialog.set_section(COLORS)
    dialog.scheme_combo.activated.emit(0)  # the scheme again: its colours in order
    assert dialog.spec.series[0].color == "#1d3557"


# --- in the window: one undo step per Apply ---------------------------------------------


@pytest.fixture
def tab(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    plot(tab, ChartFamily.XY)
    settle(qtbot, tab)
    return tab


def run_format(tab: DocumentTab, monkeypatch, change, accept: bool = True) -> None:  # type: ignore[no-untyped-def]
    def exec_dialog(dialog: QDialog) -> int:
        if isinstance(dialog, FormatDialog):
            change(dialog)
        return 1 if accept else 0

    monkeypatch.setattr(tab, "_exec_dialog", exec_dialog)


def test_apply_is_one_undo_step(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    before = tab.document.graphs[0]

    def change(dialog: FormatDialog) -> None:
        dialog.title_edit.setText("Kinetics")
        dialog.title_edit.textEdited.emit("Kinetics")
        dialog.show_legend.click()
        dialog.set_section(AXES)
        dialog.log.click()

    run_format(tab, monkeypatch, change)
    window.registry.action("graph.format").trigger()
    after = tab.document.graphs[0]
    assert (after.title, after.show_legend, after.x_axis.scale) == ("Kinetics", False, Scale.LOG)
    assert tab.document.undo_stack.undo_text == "Format graph"
    tab.document.undo()
    assert tab.document.graphs[0] == before
    settle(qtbot, tab)


def test_cancel_and_no_change_add_no_step(
    window: MainWindow, tab: DocumentTab, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    steps = tab.document.undo_stack.undo_text

    def change(dialog: FormatDialog) -> None:
        dialog.show_legend.click()

    run_format(tab, monkeypatch, change, accept=False)
    assert tab.format_graph() is False
    run_format(tab, monkeypatch, lambda dialog: None)
    assert tab.format_graph() is False
    assert tab.document.undo_stack.undo_text == steps


# --- the Graph panel's toolbar and Change graph type -------------------------------------


def test_graph_toolbar_buttons_are_registered_actions(window: MainWindow, tab: DocumentTab) -> None:
    actions = tab.graph_panel.toolbar.actions()
    assert [a.objectName() for a in actions] == [b.action_id for b in GRAPH_BUTTONS]
    for action in actions:
        assert window.registry.action(action.objectName()) is action
        # an XY graph cannot show comparisons, and a lone graph has nothing to match
        disabled = ("graph.comparisons", "graph.match_style")
        assert action.isEnabled() is (action.objectName() not in disabled)
    assert "bar, box, violin" in window.registry.action("graph.comparisons").toolTip()
    assert "Needs another graph" in window.registry.action("graph.match_style").toolTip()
    for action_id, name, keys in (
        ("graph.format", "Format graph", "Ctrl+Shift+F"),
        ("graph.copy", "Copy graph", "Ctrl+Shift+C"),
        ("graph.export", "Export graph", "Ctrl+Shift+X"),
    ):
        action = window.registry.action(action_id)
        assert action.shortcut() == QKeySequence(keys)
        assert action.toolTip() == f"{name} ({native(action)})"  # ⇧⌘F on macOS


def test_disabled_graph_buttons_say_why(window: MainWindow) -> None:
    tab = window.new_document()
    tab.show_graph()
    for action_id, reason in (
        ("graph.format", "There is no graph to format"),
        ("graph.copy", "There is no graph to copy"),
        ("graph.export", "There is no graph to export"),
        ("graph.type", "There is no graph to change"),
        ("graph.delete", "There is no graph to delete"),
    ):
        action = window.registry.action(action_id)
        assert not action.isEnabled() and action.toolTip() == reason


# --- export -----------------------------------------------------------------------------


def test_export_dialog(qtbot: QtBot) -> None:
    doc, graph_id = graph_document()
    dialog = ExportDialog(doc.graph(graph_id))
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "Export graph"
    assert dialog.export_format is ExportFormat.PNG and dialog.dpi.value() == 300
    assert "9 × 6 cm, 1,062 × 708 pixels" in dialog.size_note.text()
    dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(ExportFormat.TIFF))
    assert dialog.dpi.isEnabled() and "1,062 × 708 pixels" in dialog.size_note.text()
    assert dialog.colors_combo.isEnabled() and dialog.colors is TiffColors.RGB
    dialog.colors_combo.setCurrentIndex(dialog.colors_combo.findData(TiffColors.CMYK))
    assert dialog.colors is TiffColors.CMYK and "FOGRA39" in dialog.hint.text()
    dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(ExportFormat.PDF))
    assert not dialog.dpi.isEnabled() and not dialog.colors_combo.isEnabled()
    assert dialog.colors is TiffColors.RGB and "FOGRA39" not in dialog.hint.text()
    assert dialog.size_note.text() == "The graph is exported at its size: 9 × 6 cm."


@pytest.mark.parametrize("fmt", list(ExportFormat))
def test_export_writes_the_file_in_a_worker(
    window: MainWindow,
    tab: DocumentTab,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch,
    fmt: ExportFormat,
) -> None:  # type: ignore[no-untyped-def]
    target = tmp_path / f"graph.{fmt.value}"

    def exec_dialog(dialog: QDialog) -> int:
        assert isinstance(dialog, ExportDialog)
        dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(fmt))
        dialog.dpi.setValue(150)
        return 1

    messages: list[str] = []
    tab.message.connect(messages.append)
    monkeypatch.setattr(tab, "_exec_dialog", exec_dialog)
    monkeypatch.setattr(tab, "_ask_export_path", lambda spec, chosen: target)
    window.registry.action("graph.export").trigger()
    qtbot.waitUntil(lambda: f"Exported graph.{fmt.value}." in messages, timeout=30_000)
    assert target.stat().st_size > 1000
    assert messages[0] == f"Exporting graph.{fmt.value}…"
    assert tab._export_settings == (fmt.value, 150)  # offered next time


def test_a_cmyk_tiff_is_exported_and_offered_again(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    target = tmp_path / "graph.tiff"
    offered: list[TiffColors] = []

    def exec_dialog(dialog: QDialog) -> int:
        assert isinstance(dialog, ExportDialog)
        dialog.format_combo.setCurrentIndex(dialog.format_combo.findData(ExportFormat.TIFF))
        offered.append(dialog.colors)
        dialog.colors_combo.setCurrentIndex(dialog.colors_combo.findData(TiffColors.CMYK))
        return 1

    messages: list[str] = []
    tab.message.connect(messages.append)
    monkeypatch.setattr(tab, "_exec_dialog", exec_dialog)
    monkeypatch.setattr(tab, "_ask_export_path", lambda spec, chosen: target)
    window.registry.action("graph.export").trigger()
    qtbot.waitUntil(lambda: "Exported graph.tiff." in messages, timeout=30_000)
    with Image.open(target) as image:
        assert image.mode == "CMYK"
    monkeypatch.setattr(tab, "_ask_export_path", lambda spec, chosen: None)
    window.registry.action("graph.export").trigger()
    assert offered == [TiffColors.RGB, TiffColors.CMYK]


def test_a_failed_export_says_why(tab: DocumentTab, qtbot: QtBot, tmp_path: Path) -> None:
    messages: list[str] = []
    tab.message.connect(messages.append)
    target = tmp_path / "missing" / "graph.png"
    graph_id = tab.document.graphs[0].id
    tab.start_export(graph_id, target, ExportFormat.PNG, 300)
    qtbot.waitUntil(lambda: any(m.startswith("Could not export") for m in messages), timeout=30_000)
    assert not target.exists()


def test_label_angle_of_the_x_axis(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(AXES)
    assert dialog.label_angle.isEnabled()
    assert dialog.label_angle.currentText() == "Auto"
    dialog.label_angle.setCurrentIndex(dialog.label_angle.findData(LabelAngle.ANGLED.value))
    dialog.label_angle.activated.emit(dialog.label_angle.currentIndex())
    assert dialog.spec.x_axis.label_angle is LabelAngle.ANGLED
    assert dialog.preview.layout_ is not None and dialog.preview.layout_.x.label_angle == 45.0
    dialog.axes_list.setCurrentRow(1)
    assert not dialog.label_angle.isEnabled()
    assert "always horizontal" in dialog.axis_note.text()


def test_a_fitted_curve_can_be_removed(qtbot: QtBot, context: Context) -> None:
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.analyses import Hill4Params
    from curvis.charts.builder import with_fit
    from curvis.core import add_analysis, edit_graph

    doc, graph_id = graph_document("xy")
    table = doc.table("t")
    fit = Analysis("hill_4pl", "t", tuple(g.id for g in table.replicate_groups), Hill4Params())
    doc.execute(add_analysis(doc, fit))
    doc.execute(edit_graph(doc, with_fit(doc.graph(graph_id), fit)))
    dialog = FormatDialog(doc, graph_id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.set_section(SERIES)
    series = len(dialog.spec.series)
    item = dialog.series_list.item(series)
    assert item.text().startswith("Fitted curve: ")
    dialog.series_list.clearSelection()
    item.setSelected(True)
    assert dialog.selected_fits() == [fit.id]
    assert dialog.selection_note.text() == "1 fitted curve selected."
    assert dialog.remove_button.isEnabled()
    dialog.remove_button.click()
    assert dialog.spec.overlays == ()
    assert len(dialog.spec.series) == series
    assert dialog.series_list.count() == series


def test_a_removed_fit_can_be_added_back(qtbot: QtBot, context: Context) -> None:
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.analyses import Hill4Params
    from curvis.core import add_analysis

    doc, graph_id = graph_document("xy")
    table = doc.table("t")
    inputs = tuple(g.id for g in table.replicate_groups)
    first = Analysis("hill_4pl", "t", inputs, Hill4Params())
    second = Analysis("hill_4pl", "t", inputs, Hill4Params(), id="second")
    for fit in (first, second):
        doc.execute(add_analysis(doc, fit))
    dialog = FormatDialog(doc, graph_id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.set_section(SERIES)
    assert dialog.spec.overlays == ()
    assert dialog.add_button.isEnabled()
    dialog._fill_add_menu()
    texts = [a.text() for a in dialog.add_menu.actions() if not a.isSeparator()]
    assert texts[-2:] == [
        "Fitted curve: Hill 4PL (variable slope) 1",
        "Fitted curve: Hill 4PL (variable slope) 2",
    ]
    dialog.add_menu.actions()[-1].trigger()
    assert [o.analysis_id for o in dialog.spec.overlays] == ["second"]
    assert dialog.selected_fits() == ["second"]
    item = dialog.series_list.selectedItems()[0]
    assert item.text() == "Fitted curve: Hill 4PL (variable slope) 2"


def test_an_interaction_graph_can_draw_another_two_way_anova(
    qtbot: QtBot, context: Context
) -> None:
    from curvis.analysis.compare.two_way_analysis import TwoWayParams
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily
    from curvis.core import Document, add_analysis, add_graph
    from tests.unit.charts_tables import two_way_analysis, two_way_table

    table = two_way_table()
    doc = Document(tables=[table])
    first = two_way_analysis(table)
    second = replace(first, id="second", params=TwoWayParams("Treatment"))
    for analysis in (first, second):
        doc.execute(add_analysis(doc, analysis))
    graph = default_spec(table, ChartFamily.INTERACTION, [first])
    doc.execute(add_graph(doc, graph))
    dialog = FormatDialog(doc, graph.id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.show()
    combo = dialog.anova_combo
    assert combo.isVisible()
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Two-way ANOVA 1",
        "Two-way ANOVA 2",
    ]
    assert combo.currentData() == first.id
    combo.setCurrentIndex(1)
    assert dialog.spec.analysis_id == "second"
    assert dialog.spec.x_axis.title == "Treatment"  # follows the factor's name
    # A typed title stays.
    dialog.spec = replace(dialog.spec, x_axis=replace(dialog.spec.x_axis, title="Dose (mM)"))
    combo.setCurrentIndex(0)
    assert dialog.spec.analysis_id == first.id
    assert dialog.spec.x_axis.title == "Dose (mM)"


def test_other_graphs_have_no_anova_choice(qtbot: QtBot, context: Context) -> None:
    doc, graph_id = graph_document("xy")
    dialog = FormatDialog(doc, graph_id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog.anova_combo.isVisible() and not dialog.anova_label.isVisible()


def test_hidden_graph_options_take_no_space(qtbot: QtBot, context: Context) -> None:
    """Rows of options the graph type does not use are hidden whole, so the Graph
    section is no taller than the rows it shows."""
    dialog, _doc = open_dialog(qtbot, context, "bar")
    form = dialog.graph_form
    assert not form.isRowVisible(dialog.violin_trim)
    assert not form.isRowVisible(dialog.show_bands)
    assert not form.isRowVisible(dialog.anova_combo)
    assert not dialog.bin_mode.isVisible() and not dialog.bin_width.isVisible()
    shown = [r for r in range(form.rowCount()) if form.isRowVisible(r)]
    page = dialog.left_stack.widget(0)
    rows = sum(
        max(
            form.itemAt(r, role).sizeHint().height()
            for role in (form.ItemRole.LabelRole, form.ItemRole.FieldRole)
            if form.itemAt(r, role) is not None
        )
        for r in shown
    )
    slack = (len(shown) + 4) * form.verticalSpacing() + 3 * page.fontMetrics().height()
    assert page.minimumSizeHint().height() <= rows + slack


# --- formatted titles and text styles (step 5.1) -----------------------------------------


def _select(edit: object, start: int, end: int) -> None:
    from PySide6.QtGui import QTextCursor

    cursor = edit.textCursor()  # type: ignore[attr-defined]
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    edit.setTextCursor(cursor)  # type: ignore[attr-defined]


def test_title_parts_are_formatted_with_shortcuts_and_buttons(
    qtbot: QtBot, context: Context
) -> None:
    from curvis.charts.richtext import Script, TextSpan
    from curvis.ui.title_field import Format

    dialog, _doc = open_dialog(qtbot, context)
    edit = dialog.title_edit
    edit.selectAll()
    qtbot.keyClicks(edit, "IC50 of E. coli")
    assert dialog.spec.title == "IC50 of E. coli" and dialog.spec.title_spans == ()
    _select(edit, 2, 4)
    qtbot.keyClick(edit, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
    assert dialog.spec.title_spans == (TextSpan(2, 4, script=Script.SUB),)
    assert dialog.title_field.buttons[Format.SUB].isChecked()
    _select(edit, 8, 15)
    dialog.title_field.buttons[Format.ITALIC].click()
    assert dialog.spec.title_spans[-1] == TextSpan(8, 15, italic=True)
    qtbot.keyClick(edit, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)  # off again
    assert dialog.spec.title_spans == (TextSpan(2, 4, script=Script.SUB),)
    _select(edit, 0, 2)
    qtbot.keyClick(edit, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
    _select(edit, 5, 7)
    shift_ctrl = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    qtbot.keyClick(edit, Qt.Key.Key_Plus, shift_ctrl)
    assert dialog.spec.title_spans == (
        TextSpan(0, 2, bold=True),
        TextSpan(2, 4, script=Script.SUB),
        TextSpan(5, 7, script=Script.SUPER),
    )
    assert dialog.preview.title.rich_lines  # the preview draws it formatted
    # Codes are never formatting: typed "_" and "$" stay as typed.
    edit.selectAll()
    qtbot.keyClicks(edit, "a_b costs $5 to $10")
    assert dialog.spec.title == "a_b costs $5 to $10" and dialog.spec.title_spans == ()


def test_symbol_menu_inserts_at_the_cursor(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    edit = dialog.axis_title
    edit.selectAll()
    qtbot.keyClicks(edit, "Dose (M)")
    _select(edit, 6, 6)
    menu = dialog.axis_title_field.symbol_menu
    micro = next(a for a in menu.actions() if a.data() == "µ")
    micro.trigger()
    assert dialog.spec.x_axis.title == "Dose (µM)"
    greek = next(a.menu() for a in menu.actions() if a.menu() is not None)
    alpha = next(a for a in greek.actions() if a.text() == "\u03b1")  # alpha
    alpha.trigger()
    assert dialog.spec.x_axis.title == "Dose (µ\u03b1M)"


def test_lines_and_bands_are_placed_by_their_values(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page = dialog.annotations_page
    page.add(AnnotationKind.Y_LINE)
    x, _y, x2, _y2 = page.place
    assert page.place_label.text() == "&Place (Y)" and x.accessibleName() == "Y"
    assert [e.isHidden() for e in page.place] == [False, True, True, True]
    assert page.anchor.isHidden()
    x.setText("0")
    x.textEdited.emit("0")
    assert dialog.spec.annotations[0].values == (0,)
    assert page.list.item(0).text() == "Line: Y = 0"
    page.add(AnnotationKind.X_BAND)
    assert [e.isHidden() for e in page.place] == [False, True, False, True]
    for edit, value in ((x, "1"), (x2, "2")):
        edit.setText(value)
        edit.textEdited.emit(value)
    band = dialog.spec.annotations[1]
    assert band.values == (1, 2) and page.list.item(1).text() == "Band: X = 1 to 2"
    assert page.fill.currentText() == "Auto" and page.fill_opacity.isEnabled()
    x2.setText("1")
    x2.textEdited.emit("1")
    assert page.error.text() == "A band needs two different values."
    assert dialog.spec.annotations[1] == band


def test_an_annotation_text_can_have_several_lines(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page = dialog.annotations_page
    page.add(AnnotationKind.TEXT)
    edit = page.text_edit
    one_line = edit.sizeHint().height()
    edit.set_title("", ())
    edit.toggle("bold")
    qtbot.keyClicks(edit, "Peak")
    qtbot.keyClick(edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    qtbot.keyClicks(edit, "top")
    assert dialog.isVisible() and edit.sizeHint().height() > one_line
    [text] = dialog.spec.annotations
    assert text.text == "Peak\ntop"
    assert text.spans == (TextSpan(0, 4, bold=True), TextSpan(5, 8, bold=True))
    assert page.list.item(0).text() == "Text: Peak top"
    page.load(text.id)  # filled by the dialog, it has room for its lines too
    qtbot.waitUntil(lambda: edit.height() >= edit.sizeHint().height() > one_line)
    edit.selectAll()
    assert edit.has_format("bold")  # the line break has no format of its own
    edit.set_title(text.text, text.spans)
    assert edit.title() == (text.text, text.spans)
    mime = QMimeData()
    mime.setText("a  b\r\nc")
    edit.selectAll()
    edit.insertFromMimeData(mime)
    assert edit.text() == "a b\nc"
    title = dialog.title_edit  # a title stays on one line
    before = title.text()
    qtbot.keyClick(title, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert title.text() == before


def test_the_dialog_aligns_the_lines_of_a_text(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page = dialog.annotations_page
    page.add(AnnotationKind.TEXT)
    [before] = dialog.spec.annotations
    page.text_align.setCurrentIndex(page.text_align.findData(TextAlign.RIGHT))
    page.text_align.activated.emit(page.text_align.currentIndex())
    [after] = dialog.spec.annotations
    assert after.align is TextAlign.RIGHT and after.x > before.x
    assert float(page.place[0].text()) == pytest.approx(after.x)  # shows its new place


def test_enter_in_a_title_applies_and_paste_stays_on_one_line(
    qtbot: QtBot, context: Context
) -> None:

    dialog, _doc = open_dialog(qtbot, context)
    edit = dialog.title_edit
    edit.selectAll()
    data = QMimeData()
    data.setText("Two\nlines")
    edit.insertFromMimeData(data)
    assert dialog.spec.title == "Two lines"
    qtbot.keyClick(edit, Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_formatted_axis_titles_load_and_keep_their_parts(qtbot: QtBot, context: Context) -> None:
    from curvis.charts.richtext import Script, TextSpan

    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    edit = dialog.axis_title
    edit.selectAll()
    qtbot.keyClicks(edit, "10-3 M")
    _select(edit, 2, 4)
    qtbot.keyClick(
        edit,
        Qt.Key.Key_Plus,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    spans = (TextSpan(2, 4, script=Script.SUPER),)
    assert dialog.spec.x_axis.title_spans == spans
    dialog.axes_list.setCurrentRow(1)
    assert edit.title() == (dialog.spec.y_axis.title, ())
    dialog.axes_list.setCurrentRow(0)
    assert edit.title() == ("10-3 M", spans)
    dialog.log.click()  # another option keeps the title's parts
    assert dialog.spec.x_axis.title_spans == spans


def test_text_styles(qtbot: QtBot, context: Context) -> None:
    from curvis.charts.spec import TextElement, TextStyle

    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(COLORS)
    size = dialog.style_sizes[TextElement.TICK_LABELS]
    assert size.text() == "Auto"
    size.stepUp()  # from Auto: the size Auto gave
    assert dialog.spec.text_styles.tick_labels == TextStyle(10.0)
    size.stepUp()
    assert dialog.spec.tick_pt == 10.5
    dialog.style_bold[TextElement.TITLE].click()
    dialog.style_italic[TextElement.LEGEND].click()
    styles = dialog.spec.text_styles
    assert styles.title == TextStyle(None, bold=True)
    assert styles.legend == TextStyle(None, italic=True)
    dialog.text_size.setValue(12.0)  # Auto sizes follow the chart text size
    assert dialog.spec.title_pt == pytest.approx(14.4) and dialog.spec.tick_pt == 10.5
    size.setValue(size.minimum())  # back to Auto
    assert dialog.spec.text_styles.tick_labels.size is None
    assert dialog.preview.spec == dialog.spec


# --- ticks and numbers (step 5.2) ------------------------------------------------------


def _choose(combo: object, value: object) -> None:
    from PySide6.QtWidgets import QComboBox

    assert isinstance(combo, QComboBox)
    index = combo.findData(value)
    assert index >= 0, f"{value!r} is not offered"
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


def _type(edit: object, text: str) -> None:
    from PySide6.QtWidgets import QLineEdit

    assert isinstance(edit, QLineEdit)
    edit.setText(text)
    edit.textEdited.emit(text)


def test_tick_options_are_shown_and_start_on_auto(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    assert dialog.major_step.isVisible()
    assert dialog.major_step.text() == "" and dialog.major_step.placeholderText() == "Auto"
    assert dialog.minor_ticks.currentText() == "Auto"
    assert dialog.number_format.currentText() == "Auto"
    assert not dialog.decimals.isEnabled()


def test_a_typed_step_minor_ticks_and_number_format_are_applied(
    qtbot: QtBot, context: Context
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    _type(dialog.major_step, "20")
    _choose(dialog.minor_ticks, 1)
    _choose(dialog.number_format, NumberFormat.DECIMALS.value)
    assert dialog.decimals.isEnabled()
    dialog.decimals.setValue(1)
    _choose(dialog.separator, Separator.COMMA.value)
    _type(dialog.suffix, " %")
    y = dialog.spec.y_axis
    assert (y.major_step, y.minor_ticks, y.number_format, y.decimals) == (
        20.0,
        1,
        NumberFormat.DECIMALS,
        1,
    )
    assert y.separator is Separator.COMMA and y.suffix == " %"
    layout = dialog.preview.layout_
    assert layout is not None
    assert all(t.label.endswith(" %") and "." in t.label for t in layout.y.major)
    assert all(t.value % 20 == 0 for t in layout.y.major)
    # Back on the Y axis later, its options are shown again.
    dialog.axes_list.setCurrentRow(0)
    assert dialog.major_step.text() == ""
    dialog.axes_list.setCurrentRow(1)
    assert dialog.major_step.text() == "20" and dialog.suffix.text() == " %"


@pytest.mark.parametrize(
    ("step", "reason"),
    [
        ("0", "Enter a step above 0."),
        ("x", "Enter a number for the step, or leave it empty for Auto."),
        ("0.01", "This step gives more than 50 ticks. Enter a larger step."),
    ],
)
def test_a_bad_step_is_refused_under_the_field(
    qtbot: QtBot, context: Context, step: str, reason: str
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    before = dialog.spec.y_axis
    _type(dialog.major_step, step)
    ok = dialog.skeleton.ok_button
    assert ok is not None and not ok.isEnabled()
    assert dialog.step_error.text() == reason and dialog.step_error.isVisibleTo(dialog)
    assert not dialog.skeleton.feedback.text()  # said once, under the field
    assert dialog.spec.y_axis == before
    _type(dialog.major_step, "")
    assert ok.isEnabled() and not dialog.step_error.isVisibleTo(dialog)


def test_a_log_axis_offers_decades_and_powers_of_ten(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    dialog.linear.click()
    assert dialog.number_format.findData(NumberFormat.POWERS.value) < 0
    _type(dialog.major_step, "2.5")
    _choose(dialog.minor_ticks, 4)
    dialog.log.click()
    # A step of 2.5 decades and 4 minor ticks have no meaning on a log axis: back to Auto.
    x = dialog.spec.x_axis
    assert x.scale is Scale.LOG and x.major_step is None and x.minor_ticks is None
    assert dialog.minor_ticks.count() == 2  # Auto, None
    _type(dialog.major_step, "1.5")
    assert dialog.step_error.text() == "Enter a whole number of decades."
    _type(dialog.major_step, "2")
    _choose(dialog.number_format, NumberFormat.POWERS.value)
    _choose(dialog.minor_ticks, 0)
    x = dialog.spec.x_axis
    assert (x.major_step, x.minor_ticks, x.number_format) == (2.0, 0, NumberFormat.POWERS)
    layout = dialog.preview.layout_
    assert layout is not None and layout.x.minor == ()
    assert all(t.runs for t in layout.x.major)
    dialog.linear.click()  # powers of ten are for log axes
    assert dialog.spec.x_axis.number_format is NumberFormat.AUTO


def test_category_axes_have_no_tick_options(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(AXES)
    assert not dialog.major_step.isEnabled() and not dialog.gridlines.isEnabled()
    assert not dialog.reverse.isEnabled()
    assert dialog.frame.isEnabled() and dialog.tick_direction.isEnabled()  # the graph's
    assert dialog.axis_note.text().endswith("It has no gridlines, tick step or number options.")
    dialog.axes_list.setCurrentRow(1)
    assert dialog.major_step.isEnabled() and dialog.gridlines.isEnabled()


def test_error_bar_types_and_format(qtbot: QtBot, context: Context, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from curvis.charts.spec import ErrorDirection
    from curvis.ui.format_dialog import AUTO

    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    control = dialog.spec.series[0].source
    dialog.select_series([control])
    labels = [dialog.error_bars.itemText(i) for i in range(dialog.error_bars.count())]
    assert labels == ["None", "SD", "SEM", "95% CI", "Range", "Interquartile range"]
    dialog.error_bars.setCurrentIndex(dialog.error_bars.index_of(ErrorBars.IQR))
    dialog.error_bars.activated.emit(dialog.error_bars.currentIndex())
    assert dialog.spec.series[0].error_bars is ErrorBars.IQR
    assert dialog.error_section.isVisible()  # always shown
    assert dialog.error_direction.currentText() == "Auto"
    assert dialog.error_width.text() == AUTO and dialog.error_caps.text() == AUTO
    dialog.error_direction.setCurrentIndex(dialog.error_direction.index_of(ErrorDirection.BOTH))
    dialog.error_direction.activated.emit(dialog.error_direction.currentIndex())
    assert dialog.spec.series[0].error_style.direction is ErrorDirection.BOTH
    # Stepping up from Auto starts at the width Auto draws.
    dialog.error_width.stepUp()
    assert dialog.spec.series[0].error_style.line_width == 1.125
    dialog.error_width.setValue(dialog.error_width.minimum())
    assert dialog.spec.series[0].error_style.line_width is None
    dialog.error_caps.setValue(0.0)
    assert dialog.spec.series[0].error_style.cap_width == 0.0
    monkeypatch.setattr(dialog, "_ask_color", lambda start: "#654321")
    dialog.error_color.setCurrentIndex(dialog.error_color.index_of("Other…"))
    dialog.error_color.activated.emit(dialog.error_color.currentIndex())
    assert dialog.spec.series[0].error_style.color == "#654321"
    dialog.error_color.setCurrentIndex(dialog.error_color.index_of(None))
    dialog.error_color.activated.emit(dialog.error_color.currentIndex())
    assert dialog.spec.series[0].error_style.color is None
    # Two series with different settings show Mixed; the other series kept Auto.
    dialog.select_series([s.source for s in dialog.spec.series[:2]])
    assert dialog.error_direction.currentText() == MIXED
    assert dialog.error_caps.text() == MIXED
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)


def test_error_bar_format_is_off_without_error_bars(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    assert dialog.error_direction.isEnabled()
    dialog.error_bars.setCurrentIndex(dialog.error_bars.index_of(ErrorBars.NONE))
    dialog.error_bars.activated.emit(dialog.error_bars.currentIndex())
    assert not dialog.error_direction.isEnabled()


def test_horizontal_bars_say_right_and_left(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog._apply(replace(dialog.spec, variant=ChartVariant.HORIZONTAL_BAR))
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    texts = [dialog.error_direction.itemText(i) for i in range(dialog.error_direction.count())]
    assert texts == ["Auto", "Both", "Right", "Left"]


# --- axis extras (step 5.3) -----------------------------------------------------------


def test_gridlines_and_reverse_are_per_axis(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    _choose(dialog.gridlines, Gridlines.MAJOR_MINOR.value)
    dialog.reverse.click()
    y = dialog.spec.y_axis
    assert y.gridlines is Gridlines.MAJOR_MINOR and y.reversed
    assert dialog.spec.x_axis.gridlines is Gridlines.NONE and not dialog.spec.x_axis.reversed
    layout = dialog.preview.layout_
    assert layout is not None and layout.y.reversed and not layout.x.reversed
    assert dialog.preview.plot_item.vb.yInverted()
    dialog.axes_list.setCurrentRow(0)
    assert dialog.gridlines.currentText() == "None" and not dialog.reverse.isChecked()
    dialog.axes_list.setCurrentRow(1)
    assert dialog.reverse.isChecked()


def test_frame_and_tick_direction_are_the_graphs(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    assert dialog.frame.currentText() == "Open" and dialog.tick_direction.currentText() == "Out"
    _choose(dialog.frame, Frame.BOX.value)
    _choose(dialog.tick_direction, TickDirection.ACROSS.value)
    assert dialog.spec.frame is Frame.BOX
    assert dialog.spec.tick_direction is TickDirection.ACROSS
    dialog.axes_list.setCurrentRow(1)  # the same on the other axis
    assert dialog.frame.currentText() == "Box" and dialog.tick_direction.currentText() == "Across"


# --- axis breaks (step 5.4) -------------------------------------------------------------


def _type(edit: QLineEdit, text: str) -> None:
    edit.setText(text)
    edit.textEdited.emit(text)


def test_a_break_is_typed_on_the_y_axis(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    assert dialog.break_from.placeholderText() == "Off"
    assert not dialog.break_share.isEnabled()
    layout = dialog.preview.layout_
    assert layout is not None
    low, high = layout.y.low, layout.y.high
    start, end = low + 0.3 * (high - low), low + 0.5 * (high - low)
    _type(dialog.break_from, f"{start:g}")
    assert dialog.break_error.isVisibleTo(dialog) and "both" in dialog.break_error.text()
    assert not dialog.spec.y_axis.has_break
    _type(dialog.break_to, f"{end:g}")
    assert not dialog.break_error.isVisibleTo(dialog)
    y = dialog.spec.y_axis
    assert (y.break_from, y.break_to, y.break_share) == (
        float(f"{start:g}"),
        float(f"{end:g}"),
        None,
    )
    assert dialog.break_share.isEnabled() and dialog.break_share.text() == "Auto"
    assert dialog.preview.layout_ is not None and dialog.preview.layout_.y.warp is not None
    assert dialog.preview.break_lines.isVisible()
    dialog.break_share.setValue(30)
    assert dialog.spec.y_axis.break_share == pytest.approx(0.3)
    dialog.axes_list.setCurrentRow(0)  # the X axis has none
    assert dialog.break_from.text() == "" and not dialog.break_share.isEnabled()
    dialog.axes_list.setCurrentRow(1)
    assert dialog.break_from.text() == f"{start:g}" and dialog.break_share.value() == 30
    _type(dialog.break_from, "")
    _type(dialog.break_to, "")
    assert not dialog.spec.y_axis.has_break and dialog.spec.y_axis.break_share is None
    assert not dialog.preview.break_lines.isVisible()


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        ("x", "5", "Enter numbers for the break"),
        ("50", "40", "below its To value"),
        ("-1000", "-900", "inside the axis range"),
    ],
)
def test_a_wrong_break_is_refused_with_a_reason(
    qtbot: QtBot, context: Context, start: str, end: str, message: str
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    before = dialog.spec
    _type(dialog.break_from, start)
    _type(dialog.break_to, end)
    assert dialog.break_error.isVisibleTo(dialog) and message in dialog.break_error.text()
    assert dialog.spec == before
    assert not dialog.skeleton.ok_button.isEnabled()


def test_a_log_axis_refuses_a_break(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(0)
    dialog.log.click()
    _type(dialog.break_from, "1")
    _type(dialog.break_to, "2")
    assert "log axis cannot have a break" in dialog.break_error.text()
    assert not dialog.spec.x_axis.has_break


def test_category_axes_have_no_break(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(0)
    assert not dialog.break_from.isEnabled() and not dialog.break_to.isEnabled()
    dialog.axes_list.setCurrentRow(1)
    assert dialog.break_from.isEnabled()


# --- axis line width and tick length (step 5.5) ------------------------------------------


def test_axis_line_width_and_tick_length_are_the_graphs(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    assert dialog.axis_width.placeholderText() == "Auto" == dialog.tick_length.placeholderText()
    assert dialog.axis_width.text() == "" and dialog.tick_length.text() == ""
    _type(dialog.axis_width, "1.5")
    _type(dialog.tick_length, "6")
    assert (dialog.spec.axis_width, dialog.spec.tick_length) == (1.5, 6.0)
    assert not dialog.lines_error.isVisibleTo(dialog)
    dialog.axes_list.setCurrentRow(1)  # the same on the other axis
    assert dialog.axis_width.text() == "1.5" and dialog.tick_length.text() == "6"
    _type(dialog.tick_length, "0")  # no ticks
    assert dialog.spec.tick_length == 0.0
    _type(dialog.axis_width, "")
    _type(dialog.tick_length, "")
    assert (dialog.spec.axis_width, dialog.spec.tick_length) == (None, None)


def test_the_lines_are_the_graphs_on_both_axes(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    _type(dialog.axis_width, "2")
    dialog.axes_list.setCurrentRow(1)
    assert dialog.axis_width.text() == "2" and dialog.spec.axis_width == 2.0


@pytest.mark.parametrize(
    ("width", "length", "message"),
    [
        ("thick", "", "Enter a number"),
        ("0.1", "", "The axis line width is 0.25 to 5 pt."),
        ("6", "", "The axis line width is 0.25 to 5 pt."),
        ("", "-1", "The tick length is 0 to 20 pt."),
        ("", "25", "The tick length is 0 to 20 pt."),
    ],
)
def test_a_wrong_axis_line_width_or_tick_length_is_refused(
    qtbot: QtBot, context: Context, width: str, length: str, message: str
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    before = dialog.spec
    _type(dialog.axis_width, width)
    _type(dialog.tick_length, length)
    assert dialog.lines_error.isVisibleTo(dialog) and message in dialog.lines_error.text()
    assert dialog.spec == before
    assert not dialog.skeleton.ok_button.isEnabled()
    _type(dialog.axis_width, "")
    _type(dialog.tick_length, "")
    assert not dialog.lines_error.isVisibleTo(dialog)
    assert dialog.skeleton.ok_button.isEnabled()


# --- layout: every option shown, the preview in one place ---------------------------------


def test_the_axis_is_chosen_with_buttons(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(AXES)
    chooser = dialog.axes_list
    assert [b.text() for b in chooser.buttons] == ["&X axis", "&Y axis", "Right Y axis"]
    assert chooser.buttons[2].isHidden()  # no series is on a right-hand Y axis
    assert chooser.currentRow() == 0 and chooser.buttons[0].isChecked()
    chooser.buttons[1].click()
    assert chooser.currentRow() == 1 and not chooser.buttons[0].isChecked()
    dialog.axis_title.setText("Response")
    dialog.axis_title.textEdited.emit("Response")
    assert dialog.spec.y_axis.title == "Response"
    chooser.buttons[1].setFocus()
    qtbot.keyClick(chooser.buttons[1], Qt.Key.Key_Left)
    assert chooser.currentRow() == 0 and dialog.axis_title.text() != "Response"
    qtbot.keyClick(chooser.buttons[0], Qt.Key.Key_Right)
    assert chooser.currentRow() == 1 and dialog.axis_title.text() == "Response"
    qtbot.keyClick(chooser.buttons[1], Qt.Key.Key_Right)
    assert chooser.currentRow() == 1


@pytest.mark.parametrize("section", [GRAPH, AXES, SERIES, COLORS])
def test_the_preview_stays_in_one_place(qtbot: QtBot, context: Context, section: int) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(GRAPH)
    where = dialog.preview.mapTo(dialog, dialog.preview.rect().topLeft())
    size = dialog.preview.size()
    dialog.set_section(section)
    QApplication.processEvents()
    assert dialog.preview.mapTo(dialog, dialog.preview.rect().topLeft()) == where
    assert dialog.preview.size() == size


def test_error_bar_options_are_shown_and_off_without_error_bars(
    qtbot: QtBot, context: Context
) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    assert dialog.error_section.isVisible() and dialog.error_width.isVisible()
    dialog.error_bars.setCurrentIndex(dialog.error_bars.index_of(ErrorBars.NONE))
    dialog.error_bars.activated.emit(dialog.error_bars.currentIndex())
    assert dialog.error_section.isVisible() and not dialog.error_width.isEnabled()


def test_the_series_options_keep_their_height(qtbot: QtBot, context: Context) -> None:
    """The list gives way; the option fields are never squeezed below their size."""
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    QApplication.processEvents()
    for field in (dialog.symbol, dialog.symbol_size, dialog.error_bars, dialog.error_width):
        assert field.height() >= field.sizeHint().height()
    assert dialog.series_list.height() >= dialog.series_list.minimumHeight() > 0


# --- error bands (step 6.1) -------------------------------------------------------------


def test_error_bars_can_be_shown_as_a_band(qtbot: QtBot, context: Context, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from curvis.charts.spec import ErrorDisplay

    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    first = dialog.spec.series[0].source
    dialog.select_series([first])
    assert dialog.error_show_as.isEnabled() and dialog.error_show_as.currentText() == "Bars"
    assert dialog.error_width.isEnabled() and dialog.error_caps.isEnabled()
    dialog.error_show_as.setCurrentIndex(dialog.error_show_as.index_of(ErrorDisplay.BAND))
    dialog.error_show_as.activated.emit(dialog.error_show_as.currentIndex())
    style = dialog.spec.series[0].error_style
    assert style.show_as is ErrorDisplay.BAND and style.opacity is None
    # A band has no lines or caps; its colour shows the opacity.
    assert not dialog.error_width.isEnabled() and not dialog.error_caps.isEnabled()
    assert dialog.error_color.currentText() == "Auto (18%)"
    # Other… asks for a colour with its opacity.
    asked: list[tuple[str, float]] = []

    def ask(start: QColor) -> tuple[str, float]:
        asked.append((start.name(), round(start.alphaF(), 2)))
        return "#d62728", 0.4

    monkeypatch.setattr(dialog, "_ask_band_color", ask)
    dialog.error_color.setCurrentIndex(dialog.error_color.index_of("Other…"))
    dialog.error_color.activated.emit(dialog.error_color.currentIndex())
    assert asked == [(dialog.spec.series[0].color, 0.18)]
    style = dialog.spec.series[0].error_style
    assert (style.color, style.opacity) == ("#d62728", 0.4)
    assert dialog.error_color.currentText() == "#d62728, 40%"
    # A palette colour keeps the opacity.
    palette_color = dialog.spec.palette.series[1]
    dialog.error_color.setCurrentIndex(dialog.error_color.index_of(palette_color))
    dialog.error_color.activated.emit(dialog.error_color.currentIndex())
    style = dialog.spec.series[0].error_style
    assert (style.color, style.opacity) == (palette_color, 0.4)
    # With a series that draws bars: Mixed, and the line options are on again.
    dialog.select_series([s.source for s in dialog.spec.series[:2]])
    assert dialog.error_show_as.currentText() == MIXED
    assert dialog.error_width.isEnabled()
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)


def test_bar_graphs_have_no_error_bands(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    assert dialog.error_direction.isEnabled()
    assert not dialog.error_show_as.isEnabled() and not dialog.error_show_as.isVisible()


# --- fill to a baseline (step 6.3) ------------------------------------------------------


def test_a_series_can_fill_to_a_baseline_in_two_colors(  # type: ignore[no-untyped-def]
    qtbot: QtBot, context: Context, monkeypatch
) -> None:
    from curvis.charts.spec import AreaFill

    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    first = dialog.spec.series[0]
    dialog.select_series([first.source])
    assert dialog.fill_section.isVisible()
    assert dialog.fill_on.isEnabled() and not dialog.fill_on.isChecked()
    assert not dialog.fill_baseline.isEnabled() and not dialog.fill_color.isEnabled()
    dialog.fill_on.click()
    assert dialog.spec.series[0].fill == AreaFill(on=True)
    assert dialog.fill_baseline.isEnabled() and dialog.fill_baseline.text() == "0"
    assert dialog.fill_color.currentText() == "Auto (18%)"
    assert not dialog.fill_below_color.isEnabled()
    # A baseline that is not a number is refused under the box.
    dialog.fill_baseline.clear()
    qtbot.keyClicks(dialog.fill_baseline, "abc")
    assert dialog.fill_error.isVisible() and not dialog.skeleton.ok_button.isEnabled()
    assert dialog.spec.series[0].fill.baseline == 0
    dialog.fill_baseline.clear()
    qtbot.keyClicks(dialog.fill_baseline, "12.5")
    assert not dialog.fill_error.isVisible() and dialog.skeleton.ok_button.isEnabled()
    assert dialog.spec.series[0].fill.baseline == 12.5
    # A second colour below: the palette colour after the series colour.
    dialog.fill_below.click()
    fill = dialog.spec.series[0].fill
    palette = list(dialog.spec.palette.series)
    expected = palette[(palette.index(first.color) + 1) % len(palette)]
    assert fill.below_color == expected and fill.below_opacity is None
    assert dialog.fill_below_color.isEnabled()
    assert dialog.fill_below_color.currentText() == f"{expected}, 18%"
    # Other… sets a colour with its opacity.
    monkeypatch.setattr(dialog, "_ask_band_color", lambda _start: ("#123456", 0.5))
    dialog.fill_below_color.setCurrentIndex(dialog.fill_below_color.index_of("Other…"))
    dialog.fill_below_color.activated.emit(dialog.fill_below_color.currentIndex())
    fill = dialog.spec.series[0].fill
    assert (fill.below_color, fill.below_opacity) == ("#123456", 0.5)
    assert dialog.fill_below_color.currentText() == "#123456, 50%"
    # Back to one colour.
    dialog.fill_below.click()
    assert dialog.spec.series[0].fill.below_color is None
    # With a series without a fill: Mixed.
    dialog.select_series([s.source for s in dialog.spec.series[:2]])
    assert dialog.fill_on.checkState() == Qt.CheckState.PartiallyChecked
    assert dialog.fill_baseline.text() == "" and dialog.fill_baseline.placeholderText() == MIXED
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)


def test_a_log_y_axis_needs_a_fill_baseline_above_0(qtbot: QtBot, context: Context) -> None:
    from curvis.charts.spec import AreaFill, Scale

    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    dialog.fill_on.click()
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    dialog.log.setChecked(True)
    assert dialog.spec.y_axis.scale is Scale.LINEAR
    assert not dialog.skeleton.ok_button.isEnabled()
    assert "fill's baseline above 0" in dialog.skeleton.feedback.text()
    dialog.linear.setChecked(True)
    assert dialog.skeleton.ok_button.isEnabled()
    # With a baseline above 0, the log axis is fine; a baseline of 0 is then refused.
    dialog.set_section(SERIES)
    dialog.fill_baseline.clear()
    qtbot.keyClicks(dialog.fill_baseline, "1")
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    dialog.log.setChecked(True)
    assert dialog.spec.y_axis.scale is Scale.LOG and dialog.skeleton.ok_button.isEnabled()
    dialog.set_section(SERIES)
    dialog.fill_baseline.clear()
    qtbot.keyClicks(dialog.fill_baseline, "0")
    assert dialog.spec.series[0].fill == AreaFill(on=True, baseline=1.0)
    assert dialog.fill_error.isVisible() and "above 0" in dialog.fill_error.text()
    assert not dialog.skeleton.ok_button.isEnabled()
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)


def test_bar_graphs_have_no_fill(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context, "bar")
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[0].source])
    assert not dialog.fill_section.isVisible()


def test_a_combo_with_short_choices_asks_for_its_minimum_width(qtbot: QtBot) -> None:
    """Its hint was below its minimum, so a dialog's first layout cut it off (macOS CI)."""
    combo = MixedCombo()
    qtbot.addWidget(combo)
    combo.minimumSizeHint()  # Qt keeps this answer for the empty box when it is filled
    combo.add_choice("A", "a")
    assert combo.sizeHint().width() >= combo.minimumSizeHint().width()


# --- annotations --------------------------------------------------------------------------


def test_annotations_tab_adds_changes_and_removes(
    qtbot: QtBot, context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page = dialog.annotations_page
    assert not page.remove_button.isEnabled()
    for kind in AnnotationKind:
        page.add(kind)
    assert [a.kind for a in dialog.spec.annotations] == list(AnnotationKind)
    assert all(a.anchor is Anchor.DATA for a in dialog.spec.annotations)
    assert page.selected == dialog.spec.annotations[-1]

    _choose(page.fill, "#1d3557")
    page.fill_opacity.setValue(40)
    page.line_width.setValue(2.5)
    style = dialog.spec.annotations[-1].style
    assert (style.fill, style.fill_opacity, style.line_width) == ("#1d3557", 0.4, 2.5)

    page.list.setCurrentRow(0)
    page.text_edit.selectAll()
    page.text_edit.insertPlainText("Peak")
    assert dialog.spec.annotations[0].text == "Peak"
    assert page.list.item(0).text() == "Text: Peak"

    page.move_selected(1)
    assert [a.kind for a in dialog.spec.annotations][:2] == [
        AnnotationKind.ARROW,
        AnnotationKind.TEXT,
    ]
    page.remove()
    assert AnnotationKind.TEXT not in [a.kind for a in dialog.spec.annotations]
    assert dialog.changed


def test_the_preview_marks_the_selected_annotation(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page, marker = dialog.annotations_page, dialog.marker
    page.add(AnnotationKind.ARROW)
    assert page.list.item(0).text() == "Arrow"
    page.add(AnnotationKind.ARROW)
    assert [page.list.item(i).text() for i in range(2)] == ["Arrow 1", "Arrow 2"]
    first, second = dialog.spec.annotations
    assert marker.selected == second
    page.place[0].setText("20")
    page.place[0].textEdited.emit("20")
    assert page.list.item(1).text() == "Arrow 2"
    page.list.setCurrentRow(0)
    assert marker.selected == first

    # A click in the preview picks the other one.
    frame = dialog.preview.page_frame()
    assert frame is not None
    start = frame.points(dialog.spec.annotations[1])[0]
    view = dialog.preview.plot_widget
    position = dialog.preview.from_page(start) - QPointF(view.pos())
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=position.toPoint())
    assert page.list.currentRow() == 1 and marker.selected == dialog.spec.annotations[1]

    dialog.set_section(GRAPH)
    assert marker.selected is None  # only while the annotations are listed


def test_annotations_tab_switches_the_anchor_in_place(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page = dialog.annotations_page
    page.add(AnnotationKind.RECTANGLE)
    before = dialog.spec.annotations[0]
    _choose(page.anchor, Anchor.PAGE)
    on_page = dialog.spec.annotations[0]
    assert on_page.anchor is Anchor.PAGE
    assert all(0 <= v <= 1 for point in on_page.points for v in point)
    assert float(page.place[0].text()) == pytest.approx(100 * on_page.x)
    _choose(page.anchor, Anchor.DATA)
    after = dialog.spec.annotations[0]
    assert after.y == pytest.approx(before.y, rel=0.02)


def test_annotations_tab_refuses_a_place_that_is_no_number(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page = dialog.annotations_page
    page.add(AnnotationKind.LINE)
    kept = dialog.spec
    _type(page.place[0], "abc")
    assert dialog.spec == kept
    assert "number" in page.error.text()
    assert not dialog.skeleton.ok_button.isEnabled()
    _type(page.place[0], "2.5")
    assert dialog.spec.annotations[0].x == 2.5
    assert dialog.skeleton.ok_button.isEnabled()


def test_an_annotation_can_be_added_once_the_axes_are_known(qtbot: QtBot, context: Context) -> None:
    doc, graph_id = graph_document()
    dialog = FormatDialog(doc, graph_id, scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.set_section(ANNOTATIONS)
    dialog.show()
    page = dialog.annotations_page
    assert not dialog.preview_ready() and not page.add_button.isEnabled()
    page.add(AnnotationKind.LINE)
    assert dialog.spec.annotations == ()
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)
    assert page.add_button.isEnabled()
    page.add(AnnotationKind.LINE)
    assert 10 < dialog.spec.annotations[0].y < 60  # in the middle of the data


def test_annotation_options_keep_their_height_when_the_note_wraps(
    qtbot: QtBot, context: Context
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(ANNOTATIONS)
    page = dialog.annotations_page
    for kind in AnnotationKind:  # a wide system font wraps the note under the options
        page.add(kind)
        page.note.setText("A note that is too long for one line under the options. " * 3)
        lines = page.note.fontMetrics().height()
        qtbot.waitUntil(lambda lines=lines: page.note.height() > 2 * lines, timeout=1000)
        assert page.options.height() >= page.options.heightForWidth(page.options.width())
        assert page.place[0].height() >= page.place[0].minimumSizeHint().height()


# --- the second Y axis (step 10.4) ---------------------------------------------------------


def _pick(combo: MixedCombo, value: object) -> None:
    combo.setCurrentIndex(combo.index_of(value))
    combo.activated.emit(combo.currentIndex())


def _enter(edit: QLineEdit, text: str) -> None:
    edit.setText(text)
    edit.textEdited.emit(text)


def test_a_series_moves_to_the_right_axis_and_both_format_apart(
    qtbot: QtBot, context: Context
) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    last = dialog.spec.series[-1].source
    dialog.select_series([last])
    assert dialog.y_axis_side.isVisible() and dialog.y_axis_side.value() is YAxis.LEFT
    _pick(dialog.y_axis_side, YAxis.RIGHT)
    assert dialog.spec.has_right_axis and dialog.y_axis_side.value() is YAxis.RIGHT
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)
    dialog.set_section(AXES)
    chooser = dialog.axes_list
    assert chooser.buttons[1].text() == "Left &Y axis" and chooser.buttons[2].isVisible()
    left = dialog.spec.y_axis
    chooser.buttons[1].setFocus()
    chooser.setCurrentRow(1)
    qtbot.keyClick(chooser.buttons[1], Qt.Key.Key_Right)
    assert chooser.currentRow() == 2
    assert dialog.axis_title.text() == dialog.spec.y2_axis.title != ""
    _enter(dialog.axis_title, "Glucose")
    _enter(dialog.axis_from, "1")
    _enter(dialog.axis_to, "1000")
    dialog.log.click()
    _enter(dialog.suffix, " mg")
    right = dialog.spec.y2_axis
    assert (right.title, right.minimum, right.maximum) == ("Glucose", 1.0, 1000.0)
    assert right.scale is Scale.LOG and right.suffix == " mg"
    assert dialog.spec.y_axis == left
    chooser.setCurrentRow(1)
    _enter(dialog.axis_title, "OD")
    assert dialog.spec.y_axis.title == "OD" and dialog.spec.y2_axis == right


def test_the_right_axis_goes_with_its_last_series(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    last = dialog.spec.series[-1].source
    dialog.select_series([last])
    _pick(dialog.y_axis_side, YAxis.RIGHT)
    dialog.select_series([s.source for s in dialog.spec.series])
    assert dialog.y_axis_side.currentText() == MIXED
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(2)
    dialog.set_section(SERIES)
    dialog.select_series([last])
    dialog.remove_selected()
    dialog.set_section(AXES)
    assert dialog.axes_list.currentRow() == 1 and dialog.axes_list.buttons[2].isHidden()
    assert dialog.axes_list.buttons[1].text() == "&Y axis"
    assert dialog.axis_title.text() == dialog.spec.y_axis.title


def test_a_fill_a_log_right_axis_cannot_show_is_refused(qtbot: QtBot, context: Context) -> None:
    dialog, _doc = open_dialog(qtbot, context)
    first, last = dialog.spec.series[0].source, dialog.spec.series[-1].source
    dialog.set_section(SERIES)
    dialog.select_series([last])
    _pick(dialog.y_axis_side, YAxis.RIGHT)
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(2)
    dialog.log.click()
    dialog.set_section(SERIES)
    dialog.select_series([first])
    dialog._edit_fill(on=True)
    before = dialog.spec
    _pick(dialog.y_axis_side, YAxis.RIGHT)
    assert dialog.spec == before and dialog.y_axis_side.value() is YAxis.LEFT
    assert "right Y axis is a log axis" in dialog.fill_error.text()


@pytest.mark.parametrize("family", ["bar", "interaction"])
def test_other_graphs_offer_no_second_axis(qtbot: QtBot, context: Context, family: str) -> None:
    if family == "interaction":
        from tests.ui.dialog_samples import SAMPLES

        dialog = SAMPLES["format_interaction_series"](context)
        qtbot.addWidget(dialog)
        dialog.show()
        assert isinstance(dialog, FormatDialog)
    else:
        dialog, _doc = open_dialog(qtbot, context, family)
        dialog.set_section(SERIES)
    assert dialog.y_axis_side.isHidden()


def test_format_opens_on_the_right_axis_pointed_at(qtbot: QtBot, context: Context) -> None:
    from curvis.charts.parts import ChartPart

    dialog, _doc = open_dialog(qtbot, context)
    dialog.set_section(SERIES)
    dialog.select_series([dialog.spec.series[-1].source])
    _pick(dialog.y_axis_side, YAxis.RIGHT)
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)
    chart = dialog.preview
    axis = chart.plot_item.getAxis("right")
    at = chart.plot_widget.mapFromScene(axis.sceneBoundingRect().center())
    assert chart.part_at(QPointF(at + chart.plot_widget.pos())) is ChartPart.Y2_AXIS
    dialog.show_part(ChartPart.Y2_AXIS)
    assert dialog.axes_list.currentRow() == 2


def test_the_edit_style_dialog_edits_a_right_axis(qtbot: QtBot, context: Context) -> None:
    from curvis.charts.spec import AxisSpec
    from curvis.charts.style import SavedStyle, extract_style
    from curvis.ui.style_dialogs import EditStyleDialog

    doc, graph_id = graph_document()
    graph = doc.graph(graph_id)
    two = replace(
        graph,
        series=(*graph.series[:-1], replace(graph.series[-1], axis=YAxis.RIGHT)),
        y2_axis=AxisSpec(suffix=" mg"),
    )
    saved = SavedStyle("Two axes", extract_style(two, {}))
    dialog = EditStyleDialog(doc, saved, [(graph_id, "Graph")], scheduler=context.scheduler)
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog.changed
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(2)
    assert dialog.suffix.text() == " mg"
    _enter(dialog.suffix, " g")
    assert dialog.edited_style().y2_axis.suffix == " g"
    dialog.set_section(SERIES)
    assert dialog.y_axis_side.isHidden()


def test_a_line_at_y_can_follow_the_right_axis(qtbot: QtBot, context: Context) -> None:
    from tests.ui.dialog_samples import SAMPLES

    dialog = SAMPLES["format_annotations_right_axis"](context)
    qtbot.addWidget(dialog)
    dialog.show()
    assert isinstance(dialog, FormatDialog)
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)
    page = dialog.annotations_page
    line = page.selected
    assert line is not None and line.kind is AnnotationKind.Y_LINE
    assert page.y_axis.isVisible() and page.y_axis.currentData() == YAxis.LEFT
    page.y_axis.setCurrentIndex(page.y_axis.findData(YAxis.RIGHT))
    page.y_axis.activated.emit(page.y_axis.currentIndex())
    moved = page.selected
    assert moved is not None and moved.axis is YAxis.RIGHT and moved.y != line.y
    item = page.list.currentItem()
    assert item is not None and item.text().startswith("Line: right Y = ")


# --- stacked bars, before-after and the options for what values show --------------------------


def _open_two_way(qtbot: QtBot, context: Context, variant: ChartVariant) -> FormatDialog:
    dialog = _format_variant(variant.value)(context)
    assert isinstance(dialog, FormatDialog)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(dialog.preview_ready, timeout=5000)
    return dialog


@pytest.mark.parametrize("variant", ["bar", "horizontal_bar", "stacked_bar"])
def test_every_bar_graph_offers_individual_values(
    qtbot: QtBot, context: Context, variant: str
) -> None:
    dialog = _open_two_way(qtbot, context, ChartVariant(variant))
    assert dialog.show_points.isVisible()
    dialog.show_points.click()
    assert dialog.spec.show_points


def test_the_axis_and_the_series_follow_show_as(qtbot: QtBot, context: Context) -> None:
    dialog = _open_two_way(qtbot, context, ChartVariant.STACKED_BAR)
    dialog.values.show_as.setCurrentIndex(1)
    dialog.values.show_as.activated.emit(1)
    assert dialog.spec.stacked_percent
    dialog.set_section(AXES)
    dialog.axes_list.setCurrentRow(1)
    assert dialog.spec.y_axis.title == "Percent of total"
    assert dialog.axis_title.toPlainText() == "Percent of total"
    dialog.set_section(SERIES)
    assert not dialog.error_bars.isEnabled()


def test_before_after_lines_can_be_formatted(qtbot: QtBot, context: Context) -> None:
    dialog = _open_two_way(qtbot, context, ChartVariant.BEFORE_AFTER)
    dialog.set_section(SERIES)
    assert dialog.line_style.isEnabled() and not dialog.error_bars.isEnabled()
    dialog.set_section(GRAPH)
    dialog.values.show_mean.click()
    dialog.set_section(SERIES)
    assert dialog.spec.show_mean and dialog.error_bars.isEnabled()
