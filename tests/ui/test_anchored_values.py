"""Calculated values in annotations (step 10.4b): picking one for a text, a line or a band,
on the graph and in the Format dialog, and seeing it follow the results."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from curvis.analysis.anchored import (
    AnchoredValue,
    NumberStyle,
    ValueFormat,
    ValueRef,
    ref_at,
    sections,
)
from curvis.analysis.base import Analysis, get
from curvis.analysis.result import Kind, PDisplay, Result
from curvis.charts.spec import VALUE_MARK, Annotation, AnnotationKind, ChartFamily, ChartSpec
from curvis.core import (
    AddTable,
    BulkRename,
    SetCellValue,
    add_analysis,
    set_annotation,
)
from curvis.ui.document_tab import DocumentTab
from curvis.ui.format_dialog import FormatDialog
from curvis.ui.main_window import MainWindow
from curvis.ui.title_field import TitleEdit
from curvis.ui.value_picker import (
    NO_RESULTS,
    NOT_ON_AXIS,
    NOTHING_PICKED,
    ValuePicker,
    ValueSource,
)
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.unit.charts_tables import linear_fit, replicate_table


@pytest.fixture
def tab(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    tab = window.new_document()
    table = replicate_table()
    tab.document.execute(AddTable(table, 0))
    tab.document.execute(add_analysis(tab.document, linear_fit(table)))
    plot(tab, ChartFamily.XY)
    done(qtbot, tab)
    return tab


def done(qtbot: QtBot, tab: DocumentTab) -> None:
    engine = tab.analysis_engine
    assert engine is not None
    qtbot.waitUntil(
        lambda: not any(engine.is_stale(a.id) for a in tab.document.analyses), timeout=10_000
    )
    settle(qtbot, tab)


def graph(tab: DocumentTab) -> ChartSpec:
    return tab.document.graphs[0]


def shown(tab: DocumentTab) -> ChartSpec:
    """The graph as it is drawn."""
    chart = tab.graph_panel.chart
    assert chart is not None and chart.spec is not None
    return chart.spec


def source(tab: DocumentTab) -> ValueSource:
    made = tab.graph_panel.value_source()
    assert made is not None
    return made


def result(tab: DocumentTab) -> Result:
    assert tab.analysis_engine is not None
    return tab.analysis_engine.results[tab.document.analyses[0].id]


def answer(
    monkeypatch: pytest.MonkeyPatch, act: Callable[[ValuePicker], object] = lambda _d: None
) -> list[ValuePicker]:
    """Make the dialog do ``act`` and then Insert."""
    asked: list[ValuePicker] = []

    def run(dialog: ValuePicker) -> int:
        asked.append(dialog)
        dialog.show()
        act(dialog)
        QApplication.processEvents()
        return 1

    monkeypatch.setattr(ValuePicker, "exec", run)
    return asked


def any_value(tab: DocumentTab, section: int = 0, row: int = 1, column: int = 1) -> AnchoredValue:
    dialog = ValuePicker(source(tab))
    dialog.pick_cell(section, row, column)
    value = dialog.value
    dialog.deleteLater()
    assert value is not None
    return value


def number(tab: DocumentTab, value: AnchoredValue) -> float:
    found = source(tab).look_up(value.ref).values[value.ref]
    assert found is not None
    return found.value


def edit_data(tab: DocumentTab, qtbot: QtBot) -> None:
    table = tab.document.tables[0]
    for column in table.columns[1:]:
        tab.document.execute(SetCellValue(table.id, column.id, 5, 90.0))
    done(qtbot, tab)


# --- the dialog --------------------------------------------------------------------------


def test_one_click_inserts_the_first_number(tab: DocumentTab, qtbot: QtBot) -> None:
    dialog = ValuePicker(source(tab))
    qtbot.addWidget(dialog)
    ok = dialog.skeleton.ok_button
    assert ok is not None and ok.isEnabled() and ok.text() == "Insert"
    assert dialog.value is not None and dialog.preview.text() == dialog.value.shown
    assert len(dialog.grids) == len(result(tab).tables) + bool(result(tab).values)


def test_the_number_format(tab: DocumentTab, qtbot: QtBot) -> None:
    dialog = ValuePicker(source(tab))
    qtbot.addWidget(dialog)
    assert not dialog.digits.isEnabled()
    dialog.style_combo.setCurrentIndex(dialog.style_combo.findData(NumberStyle.DECIMALS))
    dialog.digits.setValue(1)
    assert dialog.digits.isEnabled()
    value = dialog.value
    assert value is not None and value.format == ValueFormat(NumberStyle.DECIMALS, 1)
    assert dialog.preview.text() == f"{number(tab, value):.1f}"
    # Opened on this value again, it shows it with its format.
    again = ValuePicker(source(tab), start=value)
    qtbot.addWidget(again)
    assert again.value == value and again.preview.text() == value.shown


def test_a_name_cannot_be_inserted_and_one_table_has_the_choice(
    tab: DocumentTab, qtbot: QtBot
) -> None:
    dialog = ValuePicker(source(tab))
    qtbot.addWidget(dialog)
    ok = dialog.skeleton.ok_button
    assert ok is not None
    dialog.pick_cell(0, 0, 0)  # the name of the row
    assert not ok.isEnabled() and dialog.skeleton.feedback.text() == NOTHING_PICKED
    if len(dialog.grids) > 1:
        dialog.pick_cell(1, 0, 1)
        assert not dialog.grids[0].selectionModel().hasSelection()
    dialog.pick_cell(0, 1, 1)
    assert ok.isEnabled()


def test_the_cell_beside_the_stars_is_the_one_clicked(tab: DocumentTab, qtbot: QtBot) -> None:
    """The grid has a column of stars after each P value; the result has not."""
    from curvis.analysis.result import ResultColumn, ResultTable

    made = source(tab)
    columns = (
        ResultColumn("Name", Kind.TEXT),
        ResultColumn("P value", Kind.P_VALUE),
        ResultColumn("Mean"),
    )
    analysis = tab.document.analyses[0].id
    table = ResultTable("T", columns, (("a", 0.01, 7.0),))
    made = replace(made, results={analysis: Result("m", "s", tables=(table,))})
    dialog = ValuePicker(made)
    qtbot.addWidget(dialog)
    grid = dialog.grids[0]
    grid.setCurrentIndex(grid.model().index(0, 3))
    assert dialog.value is not None and dialog.value.shown == "7.000"
    grid.setCurrentIndex(grid.model().index(0, 2))  # the stars
    assert dialog.value is None
    dialog.pick_cell(0, 0, 1)
    assert dialog.value is not None and dialog.value.shown == "P = 0.0100"


def test_an_infinite_value_has_no_place_on_an_axis(tab: DocumentTab, qtbot: QtBot) -> None:
    import math

    from curvis.analysis.result import Value

    analysis = tab.document.analyses[0].id
    endless = {analysis: Result("m", "s", values=(Value("Km", math.inf),))}
    made = replace(source(tab), results=endless)
    dialog = ValuePicker(made, for_text=False)
    qtbot.addWidget(dialog)
    assert dialog.skeleton.feedback.text() == NOT_ON_AXIS
    text = ValuePicker(made)
    qtbot.addWidget(text)
    assert text.preview.text() == "∞"


def test_an_analysis_without_results_says_so(tab: DocumentTab, qtbot: QtBot) -> None:
    dialog = ValuePicker(replace(source(tab), results={}))
    qtbot.addWidget(dialog)
    assert dialog.value is None and dialog.skeleton.feedback.text() == NO_RESULTS


# --- in a text ---------------------------------------------------------------------------


def text_annotation(tab: DocumentTab, value: AnchoredValue) -> Annotation:
    return Annotation(
        AnnotationKind.TEXT, 1.0, 30.0, text=f"Slope = {VALUE_MARK} µM", inserted=(value,)
    )


def test_type_a_text_with_a_value_on_the_graph(
    tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = answer(monkeypatch)
    panel = tab.graph_panel
    panel._type_text(Annotation(AnnotationKind.TEXT, 1.0, 30.0))
    field = panel.text_editor
    assert field is not None and field.field.value_button is not None
    QTest.keyClicks(field.edit, "Slope = ")
    QTest.keyClick(
        field.edit,
        Qt.Key.Key_V,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    assert len(asked) == 1 and not field.is_closed
    QTest.keyClicks(field.edit, " µM")
    QTest.keyClick(field.edit, Qt.Key.Key_Return)
    (made,) = graph(tab).annotations
    assert made.text == f"Slope = {VALUE_MARK} µM" and len(made.inserted) == 1
    done(qtbot, tab)
    (drawn,) = shown(tab).annotations
    assert drawn.shown_text == f"Slope = {made.inserted[0].shown} µM"
    before = drawn.shown_text
    edit_data(tab, qtbot)
    (drawn,) = shown(tab).annotations
    assert drawn.shown_text != before and "?" not in drawn.shown_text
    for _ in tab.document.tables[0].columns[1:]:
        tab.document.undo()
    done(qtbot, tab)
    assert shown(tab).annotations[0].shown_text == before


def field_with(value: AnchoredValue, qtbot: QtBot) -> TitleEdit:
    edit = TitleEdit()
    qtbot.addWidget(edit)
    edit.takes_values = True
    edit.set_title(f"a {VALUE_MARK} b", (), (value,))
    return edit


VALUE = AnchoredValue(ValueRef("a", None, ("Km",)), shown="12.3")


def test_a_value_is_one_unit_in_the_text(qtbot: QtBot) -> None:
    edit = field_with(VALUE, qtbot)
    edit.show()
    assert edit.values() == (VALUE,)
    cursor = edit.textCursor()
    cursor.setPosition(2)
    cursor.setPosition(3, QTextCursor.MoveMode.KeepAnchor)
    edit.setTextCursor(cursor)
    assert edit.selected_value() == VALUE
    edit.toggle("bold")
    text, spans = edit.title()
    assert text == f"a {VALUE_MARK} b" and [(s.start, s.bold) for s in spans] == [(2, True)]
    assert edit.values() == (VALUE,)
    other = replace(VALUE, ref=ValueRef("a", None, ("Vmax",)))
    edit.insert_value(other)
    assert edit.values() == (other,) and edit.title()[1] == spans  # still bold
    QTest.keyClick(edit, Qt.Key.Key_Backspace)
    assert edit.values() == () and edit.title()[0] == "a  b"
    edit.undo()
    assert edit.values() == (other,)


def test_two_values_side_by_side(qtbot: QtBot) -> None:
    edit = field_with(VALUE, qtbot)
    other = replace(VALUE, ref=ValueRef("a", None, ("Vmax",)))
    edit.set_title(VALUE_MARK * 2, (), (VALUE, other))
    assert edit.values() == (VALUE, other)


def test_copy_a_text_with_a_value(qtbot: QtBot) -> None:
    edit = field_with(VALUE, qtbot)
    edit.selectAll()
    data = edit.createMimeDataFromSelection()
    assert data.text() == "a 12.3 b"
    edit.insertFromMimeData(data)
    assert edit.title()[0] == f"a {VALUE_MARK} b" and edit.values() == (VALUE,)
    title = TitleEdit()  # a title of the graph has no calculated values
    qtbot.addWidget(title)
    title.insertFromMimeData(data)
    assert title.text() == "a 12.3 b"
    stray = QMimeData()
    stray.setText(f"x{VALUE_MARK}y")
    title.setText("")
    title.insertFromMimeData(stray)
    assert title.text() == "xy"


# --- a line and a band --------------------------------------------------------------------


def test_a_line_follows_a_value(
    tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer(monkeypatch)
    panel = tab.graph_panel
    panel.start_annotation(AnnotationKind.Y_LINE)
    field = panel.value_editor
    assert field is not None
    field.value_buttons[0].click()
    assert not field.is_closed and field.annotation.linked
    assert field.note.text().startswith("Follows ")
    QTest.keyClick(field.fields[0], Qt.Key.Key_Return)
    (line,) = graph(tab).annotations
    link = line.link(0)
    assert link is not None and line.values == (number(tab, link),)
    done(qtbot, tab)
    edit_data(tab, qtbot)
    (drawn,) = shown(tab).annotations
    assert drawn.values == (number(tab, link),) != line.values
    # Selected, the status bar says what it follows; it cannot be dragged away.
    said: list[str] = []
    panel.hint.connect(said.append)
    assert panel.annotations is not None
    panel.annotations.select("")
    panel.annotations.select(line.id)
    assert said and said[-1].startswith("Follows ")


def test_typing_over_a_link_makes_an_ordinary_line(tab: DocumentTab, qtbot: QtBot) -> None:
    line = Annotation(AnnotationKind.Y_LINE, 0.0, 20.0).with_link(0, any_value(tab))
    tab.document.execute(set_annotation(tab.document, graph(tab).id, line))
    done(qtbot, tab)
    panel = tab.graph_panel
    panel.edit_annotation(line.id)
    field = panel.value_editor
    assert field is not None and "Follows" in field.note.text()
    field.fields[0].selectAll()
    QTest.keyClicks(field.fields[0], "25")
    assert "Follows" not in field.note.text()
    QTest.keyClick(field.fields[0], Qt.Key.Key_Return)
    (now,) = graph(tab).annotations
    assert now.values == (25.0,) and not now.linked


def test_opening_and_keeping_a_link_changes_nothing(tab: DocumentTab, qtbot: QtBot) -> None:
    line = Annotation(AnnotationKind.Y_LINE, 0.0, 20.0).with_link(0, any_value(tab))
    line = line.looked_up(source(tab).look_up(*line.refs))
    tab.document.execute(set_annotation(tab.document, graph(tab).id, line))
    done(qtbot, tab)
    steps = tab.document.undo_stack.undo_text
    tab.graph_panel.edit_annotation(line.id)
    field = tab.graph_panel.value_editor
    assert field is not None
    QTest.keyClick(field.fields[0], Qt.Key.Key_Return)
    assert graph(tab).annotations == (line,)  # all digits, not the ones the field shows
    assert tab.document.undo_stack.undo_text == steps


def test_deleting_the_analysis_leaves_a_question_mark(
    tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = any_value(tab)
    text = text_annotation(tab, value)
    line = Annotation(AnnotationKind.Y_LINE, 0.0, 20.0).with_link(0, value)
    for annotation in (text, line):
        tab.document.execute(set_annotation(tab.document, graph(tab).id, annotation))
    done(qtbot, tab)
    before = shown(tab).annotations[0].shown_text
    asked: list[list[str]] = []

    def confirm(dialog: object) -> bool:
        asked.append(list(getattr(dialog, "items", [])))
        return True

    monkeypatch.setattr(tab, "_confirm", confirm)
    assert tab.delete_analysis(tab.document.analyses[0].id)
    assert any("calculated values it gives to annotations on a graph" in t for t in asked[0])
    settle(qtbot, tab)
    drawn = shown(tab).annotations
    assert drawn[0].shown_text == "Slope = ? µM" and drawn[1].lost
    assert "calculated values" in tab.graph_panel.notes.text()
    tab.document.undo()
    done(qtbot, tab)
    qtbot.waitUntil(lambda: shown(tab).annotations[0].shown_text == before, timeout=5000)
    assert not shown(tab).annotations[1].lost


def test_renaming_keeps_the_link(tab: DocumentTab, qtbot: QtBot) -> None:
    value = any_value(tab)
    tab.document.execute(set_annotation(tab.document, graph(tab).id, text_annotation(tab, value)))
    done(qtbot, tab)
    before = shown(tab).annotations[0].shown_text
    table = tab.document.tables[0]
    tab.document.execute(BulkRename(table.id, groups={table.replicate_groups[0].id: "Vehicle"}))
    done(qtbot, tab)
    assert shown(tab).annotations[0].shown_text == before
    assert "Vehicle" in source(tab).label(value.ref)


def test_the_p_value_setting_reaches_the_text(tab: DocumentTab, qtbot: QtBot) -> None:
    table = tab.document.tables[0]
    groups = tuple(g.id for g in table.replicate_groups)
    kind = get("one_way_anova")
    anova = Analysis(kind.id, table.id, groups, kind.default_params())
    tab.document.execute(add_analysis(tab.document, anova))
    done(qtbot, tab)
    made = source(tab)
    names = tab.document.names_in(anova.id)
    assert names is not None
    outcome = made.results[anova.id]
    place = next(
        (s, r, c + section.first)
        for s, section in enumerate(sections(outcome))
        for r in range(len(section.cells))
        for c in range(len(section.columns))
        if (found := section.found(r, c)) is not None
        and found.kind is Kind.P_VALUE
        and found.value < 1e-5
    )
    ref = ref_at(anova.id, outcome, names, *place)
    assert ref is not None
    text = text_annotation(tab, AnchoredValue(ref))
    tab.document.execute(set_annotation(tab.document, graph(tab).id, text))
    done(qtbot, tab)
    assert "P < 0.001" in shown(tab).annotations[0].shown_text
    tab.set_p_display(PDisplay.EXACT)
    done(qtbot, tab)
    qtbot.waitUntil(lambda: "<" not in shown(tab).annotations[0].shown_text, timeout=5000)


# --- the Format dialog -------------------------------------------------------------------


@pytest.fixture
def dialog(tab: DocumentTab, qtbot: QtBot) -> FormatDialog:
    assert tab.analysis_engine is not None
    for annotation in (
        Annotation(AnnotationKind.TEXT, 1.0, 30.0, text="Slope "),
        Annotation(AnnotationKind.Y_BAND, 0.0, 20.0, 0.0, 30.0),
    ):
        tab.document.execute(set_annotation(tab.document, graph(tab).id, annotation))
    made = FormatDialog(tab.document, graph(tab).id, results=tab.analysis_engine.results)
    qtbot.addWidget(made)
    return made


def test_insert_in_the_format_dialog(dialog: FormatDialog, monkeypatch: pytest.MonkeyPatch) -> None:
    answer(monkeypatch)
    page = dialog.annotations_page
    text, band = dialog.spec.annotations
    dialog.show_annotation(text.id)
    assert page.text_field.value_button is not None
    page.text_edit.moveCursor(QTextCursor.MoveOperation.End)
    page.text_field.value_button.click()
    now = dialog.spec.annotations[0]
    assert len(now.inserted) == 1
    assert page.list.item(0).text() == f"Text: Slope {now.inserted[0].shown}"
    dialog.show_annotation(band.id)
    assert [b.isVisibleTo(dialog) for b in page.value_buttons] == [True, True]
    page.value_buttons[1].click()
    now = dialog.spec.annotations[1]
    assert now.link(0) is None and now.link(1) is not None
    assert page.note.text().startswith("Follows ")
    # Typing the other edge keeps the link; typing this one ends it.
    page.place[0].clear()
    QTest.keyClicks(page.place[0], "5")
    assert dialog.spec.annotations[1].values[0] == 5.0
    assert dialog.spec.annotations[1].link(1) is not None
    page.place[2].clear()
    QTest.keyClicks(page.place[2], "50")
    assert dialog.spec.annotations[1].values == (5.0, 50.0)
    assert not dialog.spec.annotations[1].linked


def test_other_kinds_have_no_value_button(dialog: FormatDialog) -> None:
    page = dialog.annotations_page
    page.add(AnnotationKind.ARROW)
    assert not any(b.isVisibleTo(dialog) for b in page.value_buttons)


def test_opening_the_format_dialog_is_no_change(tab: DocumentTab, qtbot: QtBot) -> None:
    line = Annotation(AnnotationKind.Y_LINE, 0.0, 20.0).with_link(0, any_value(tab))
    tab.document.execute(set_annotation(tab.document, graph(tab).id, line))
    done(qtbot, tab)
    edit_data(tab, qtbot)
    assert tab.analysis_engine is not None
    made = FormatDialog(tab.document, graph(tab).id, results=tab.analysis_engine.results)
    qtbot.addWidget(made)
    assert not made.changed
    assert made.spec.annotations[0].values == shown(tab).annotations[0].values
