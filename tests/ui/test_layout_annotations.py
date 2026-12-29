"""The letters and the annotations of a layout (SPEC.md, Layouts; docs/DESIGN.md section 14):
on the page, in the menus, in their dialog, and calculated values in texts."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from curvis import ole
from curvis.analysis.anchored import AnchoredValue
from curvis.charts.layout import LayoutSpec, LetterStyle
from curvis.charts.page import PT_PER_MM
from curvis.charts.render_qt.annotation_editor import AnnotationEditor
from curvis.charts.render_qt.layout_view import LayoutView
from curvis.charts.spec import (
    VALUE_MARK,
    Anchor,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    ChartFamily,
)
from curvis.core import AddTable, SetCellValue, add_analysis
from curvis.io.project import load, save
from curvis.ui.close_table_dialog import CloseTableDialog, DeleteDialog
from curvis.ui.document_tab import DocumentTab
from curvis.ui.layout_text_dialog import LayoutTextDialog
from curvis.ui.main_window import (
    LETTER_IN_PLACE,
    NO_LETTERS,
    ONE_LETTER,
    ONLY_ON_GRAPHS,
    MainWindow,
)
from curvis.ui.value_picker import ValuePicker, ValueSource
from tests.ui.helpers import plot
from tests.ui.test_layout_page import (
    CTRL,
    LEFT,
    SHIFT,
    at,
    chosen,
    drag,
    drawn,
    figure,
    page_of,
    tab,
    undo_steps,
)
from tests.unit.charts_tables import linear_fit, replicate_table

__all__ = ("figure", "tab")  # fixtures


def layout_of(tab: DocumentTab) -> LayoutSpec:
    layout = tab.current_layout
    assert layout is not None
    return layout


def editor_of(tab: DocumentTab) -> AnnotationEditor:
    editor = page_of(tab).annotations
    assert editor is not None
    return editor


def note(kind: AnnotationKind, x: float, y: float, x2: float = 0, y2: float = 0) -> Annotation:
    """An annotation from ``x``, ``y`` to ``x2``, ``y2`` mm on the page of 180 × 120 mm."""
    text = "Note" if kind is AnnotationKind.TEXT else ""
    ends = (x2 / 180, y2 / 120) if text == "" else (0.0, 0.0)
    return Annotation(kind, x / 180, y / 120, *ends, anchor=Anchor.PAGE, text=text)


@pytest.fixture
def annotated(figure: DocumentTab) -> DocumentTab:
    """The figure with an arrow, a line and a text in the empty gap under the panels' rows."""
    page = page_of(figure)
    page.view.setFocus()
    for a in (
        note(AnnotationKind.ARROW, 20, 100, 50, 110),
        note(AnnotationKind.LINE, 100, 100, 140, 100),
        note(AnnotationKind.TEXT, 70, 100),
    ):
        assert page.change_annotations((a,), "Add")
    figure.document.undo_stack.clear()
    return figure


def kinds(tab: DocumentTab) -> list[AnnotationKind]:
    return [a.kind for a in editor_of(tab).selection]


def ink(image: QImage, x: int, y: int, size: int) -> int:
    """How many dark pixels a square of ``image`` has."""
    part = image.convertToFormat(QImage.Format.Format_Grayscale8).copy(x, y, size, size)
    data = np.frombuffer(part.constBits(), np.uint8).reshape(size, part.bytesPerLine())
    return int((data[:, :size] < 100).sum())


# --- letters -------------------------------------------------------------------------------


def test_letters_are_drawn_in_the_corners_and_can_be_changed(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab
) -> None:
    view = page_of(figure).view

    def corners() -> list[int]:
        image = view.grab().toImage()
        ratio = image.devicePixelRatio()
        places = [at(view, x, y) for x, y in ((0, 0), (90, 0), (0, 60), (90, 60))]
        size = round(4 * view.zoom * ratio)
        return [
            ink(image, round(p.x() * ratio) + 1, round(p.y() * ratio) + 1, size) for p in places
        ]

    with_letters = corners()
    window.registry.action("layout.letters.none").trigger()
    without = corners()
    assert all(a > b for a, b in zip(with_letters, without, strict=True))
    assert layout_of(figure).letter_style is LetterStyle.NONE
    assert window.registry.action("layout.letters.none").isChecked()
    figure.document.undo()
    assert corners() == with_letters
    assert window.registry.action("layout.letters.upper").isChecked()


def test_a_panel_can_be_left_out_of_the_letters(window: MainWindow, figure: DocumentTab) -> None:
    page, action = page_of(figure), window.registry.action("layout.letter_panels")
    assert not action.isEnabled()
    page.view.select([layout_of(figure).panels[1].id])
    assert action.isEnabled() and action.isChecked()
    action.trigger()
    assert [p.lettered for p in layout_of(figure).panels] == [True, False, True, True]
    assert not action.isChecked()
    page.view.select_all()  # not all of them have one: they get it
    assert not action.isChecked()
    action.trigger()
    assert all(p.lettered for p in layout_of(figure).panels) and action.isChecked()
    assert undo_steps(figure) == 2
    figure.set_letter_style(LetterStyle.NONE)
    assert not action.isEnabled() and action.toolTip() == NO_LETTERS


def letter_center(view: LayoutView, panel_id: str) -> QPoint:
    box = view.letter_box(panel_id)
    assert box is not None
    return at(view, *box.center)


def letter_place(tab: DocumentTab, i: int) -> tuple[float, float]:
    panel = layout_of(tab).panels[i]
    return panel.letter_x, panel.letter_y


def test_drag_a_letter_and_put_it_back(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab
) -> None:
    view, side = page_of(figure).view, page_of(figure).panel
    before = layout_of(figure).panels
    start = letter_center(view, before[1].id)
    shift = QPoint(round(30 * view.zoom), round(25 * view.zoom))
    drag(qtbot, view, start, start + shift)
    assert letter_place(figure, 1) == pytest.approx((30, 25), abs=0.3)
    after = layout_of(figure).panels
    assert replace(after[1], letter_x=0.0, letter_y=0.0) == before[1]  # the panel stays
    assert (after[0], *after[2:]) == (before[0], *before[2:])
    assert undo_steps(figure) == 1
    assert not view.selection and view.letter_panel == after[1]
    assert side.title.text().startswith("Letter of ") and "right-click" in side.hint.text()

    back = window.registry.action("layout.reset_letter")
    assert back.isEnabled() and back in page_of(figure).context_menu().actions()
    back.trigger()
    assert layout_of(figure).panels == before
    assert not back.isEnabled() and back.toolTip() == LETTER_IN_PLACE
    figure.document.undo()
    assert layout_of(figure).panels == after


def test_a_moved_letter_goes_with_its_panel(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    start = letter_center(view, view.panels[0].id)
    drag(qtbot, view, start, start + QPoint(100, 60))
    moved = letter_place(figure, 0)
    drag(qtbot, view, at(view, 60, 40), at(view, 72, 53))
    panel = layout_of(figure).panels[0]
    assert panel.x > 5 and letter_place(figure, 0) == moved


def test_a_dragged_letter_snaps_and_stays_on_the_page(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    start = letter_center(view, view.panels[1].id)
    drag(qtbot, view, start, start + QPoint(-80, 4))  # level with the letter beside it
    x, y = letter_place(figure, 1)
    assert x == pytest.approx(-80 / view.zoom, abs=0.01) and y == 0
    start = letter_center(view, view.panels[0].id)
    drag(qtbot, view, start, start - QPoint(60, 60))
    assert letter_place(figure, 0) == (0, 0) and undo_steps(figure) == 1
    drag(qtbot, view, start, QPoint(view.width() - 2, view.height() - 2))
    box = view.letter_box(view.panels[0].id)
    assert box is not None and (box.right, box.bottom) == pytest.approx((180, 120))


def test_esc_lets_go_of_a_dragged_letter(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    start = letter_center(view, view.panels[0].id)
    qtbot.mousePress(view, LEFT, pos=start)
    qtbot.mouseMove(view, start + QPoint(50, 50))
    assert view.panels[0].letter_moved
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    qtbot.mouseRelease(view, LEFT, pos=start + QPoint(50, 50))
    assert not view.panels[0].letter_moved and undo_steps(figure) == 0


def test_move_a_letter_with_the_keyboard(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab
) -> None:
    page, move = page_of(figure), window.registry.action("layout.move_letter")
    view = page.view
    assert not move.isEnabled() and move.toolTip() == ONE_LETTER
    view.select([view.panels[0].id])
    assert move.isEnabled() and move in page.context_menu().actions()
    move.trigger()
    assert view.letter_panel == view.panels[0] and not view.selection
    qtbot.keyPress(view, Qt.Key.Key_Right)
    qtbot.keyPress(view, Qt.Key.Key_Right)
    qtbot.keyPress(view, Qt.Key.Key_Down, SHIFT)
    qtbot.keyRelease(view, Qt.Key.Key_Down)
    assert letter_place(figure, 0) == (1, 5) and undo_steps(figure) == 1
    qtbot.keyClick(view, Qt.Key.Key_Up, SHIFT)
    qtbot.keyClick(view, Qt.Key.Key_Up)  # not past the edge of the page
    assert letter_place(figure, 0) == (1, 0)
    qtbot.keyClick(view, Qt.Key.Key_Delete)
    assert not layout_of(figure).panels[0].lettered and view.letter_panel is None
    figure.document.undo()
    assert view.select_letter(view.panels[0].id)
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert view.letter_panel is None
    view.select_letter(view.panels[0].id)
    figure.set_letter_style(LetterStyle.NONE)
    assert view.letter_panel is None and not move.isEnabled()


def test_a_letter_and_other_things_are_not_selected_together(
    qtbot: QtBot, annotated: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = page_of(annotated).view
    letter = letter_center(view, view.panels[0].id)
    qtbot.mouseClick(view, LEFT, pos=at(view, 120, 100))
    qtbot.mouseClick(view, LEFT, pos=letter)
    assert view.letter_panel is not None and not kinds(annotated)
    qtbot.mouseClick(view, LEFT, pos=at(view, 120, 100))
    assert view.letter_panel is None and kinds(annotated)
    qtbot.mouseClick(view, LEFT, pos=letter)
    qtbot.mouseClick(view, LEFT, pos=at(view, 30, 30))
    assert view.letter_panel is None and chosen(view) == {"g0"}
    qtbot.mouseClick(view, LEFT, CTRL, letter)  # it adds or takes out the panel
    assert view.letter_panel is None and not view.selection

    opened: list[QDialog] = []

    def reject(_tab: DocumentTab, dialog: QDialog) -> int:
        opened.append(dialog)
        return 0

    monkeypatch.setattr(DocumentTab, "_exec_dialog", reject)
    qtbot.mouseDClick(view, LEFT, pos=letter)
    assert len(opened) == 1 and isinstance(opened[0], LayoutTextDialog)


# --- adding --------------------------------------------------------------------------------


def test_draw_an_arrow_with_the_mouse(
    window: MainWindow, qtbot: QtBot, figure: DocumentTab
) -> None:
    view = page_of(figure).view
    view.select_all()
    window.registry.action("graph.annotate.arrow").trigger()
    assert not view.selection and editor_of(figure).tool is AnnotationKind.ARROW
    assert "Drag from the start" in window.statusBar().currentMessage()
    drag(qtbot, view, at(view, 10, 20), at(view, 40, 50))  # over a panel
    [arrow] = layout_of(figure).annotations
    assert arrow.kind is AnnotationKind.ARROW and arrow.anchor is Anchor.PAGE
    assert arrow.values == pytest.approx((10 / 180, 20 / 120, 40 / 180, 50 / 120), abs=0.01)
    assert kinds(figure) == [AnnotationKind.ARROW] and editor_of(figure).tool is None
    assert undo_steps(figure) == 1


def test_type_a_text_on_the_page(qtbot: QtBot, figure: DocumentTab) -> None:
    page = page_of(figure)
    assert figure.add_annotation(AnnotationKind.TEXT)
    qtbot.mouseClick(page.view, LEFT, pos=at(page.view, 60, 110))
    field = page.text_editor
    assert field is not None and not layout_of(figure).annotations
    qtbot.keyClicks(field.edit, "n = 4")
    qtbot.keyClick(field.edit, Qt.Key.Key_Return)
    [text] = layout_of(figure).annotations
    assert text.text == "n = 4" and undo_steps(figure) == 1
    page.edit_annotation(text.id)
    field = page.text_editor
    assert field is not None
    field.edit.clear()
    field.commit()
    assert not layout_of(figure).annotations  # a blank text is deleted


def test_enter_puts_it_in_the_middle_and_esc_cancels(qtbot: QtBot, figure: DocumentTab) -> None:
    view = page_of(figure).view
    figure.add_annotation(AnnotationKind.RECTANGLE)
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert editor_of(figure).tool is None and not layout_of(figure).annotations
    figure.add_annotation(AnnotationKind.RECTANGLE)
    qtbot.keyClick(view, Qt.Key.Key_Return)
    [box] = layout_of(figure).annotations
    assert ((box.x + box.x2) / 2, (box.y + box.y2) / 2) == pytest.approx((0.5, 0.5), abs=0.01)


def test_lines_at_axis_values_stay_on_graphs(window: MainWindow, figure: DocumentTab) -> None:
    action = window.registry.action("graph.annotate.y_line")
    assert not action.isEnabled() and action.toolTip() == ONLY_ON_GRAPHS
    assert not figure.add_annotation(AnnotationKind.Y_LINE)
    figure.select_table("T0")
    figure.show_graph()
    assert action.isEnabled()


# --- picking and changing ------------------------------------------------------------------


def test_panels_and_annotations_are_not_selected_together(
    qtbot: QtBot, annotated: DocumentTab
) -> None:
    view = page_of(annotated).view
    qtbot.mouseClick(view, LEFT, pos=at(view, 30, 30))
    assert chosen(view) == {"g0"}
    qtbot.mouseClick(view, LEFT, pos=at(view, 120, 100))
    assert kinds(annotated) == [AnnotationKind.LINE] and not view.selection
    assert page_of(annotated).panel.title.text() == "Line"
    qtbot.mouseClick(view, LEFT, CTRL, at(view, 35, 105))
    assert len(kinds(annotated)) == 2
    assert page_of(annotated).panel.title.text() == "2 annotations selected"
    qtbot.mouseClick(view, LEFT, SHIFT, at(view, 30, 30))
    assert chosen(view) == {"g0"} and not kinds(annotated)


def test_move_resize_and_delete_are_one_step_each(qtbot: QtBot, annotated: DocumentTab) -> None:
    view = page_of(annotated).view
    line = layout_of(annotated).annotations[1]
    drag(qtbot, view, at(view, 120, 100), at(view, 130, 110))
    moved = layout_of(annotated).annotations[1]
    assert (moved.x - line.x) * 180 == pytest.approx(10, abs=0.5)
    assert (moved.y - line.y) * 120 == pytest.approx(10, abs=0.5)
    drag(qtbot, view, at(view, 150, 110), at(view, 170, 90))  # its end
    longer = layout_of(annotated).annotations[1]
    assert longer.x == moved.x and longer.x2 * 180 == pytest.approx(170, abs=0.5)
    qtbot.keyPress(view, Qt.Key.Key_Left)
    qtbot.keyPress(view, Qt.Key.Key_Left)
    qtbot.keyRelease(view, Qt.Key.Key_Left)
    nudged = layout_of(annotated).annotations[1]
    assert (longer.x - nudged.x) * 180 * PT_PER_MM == pytest.approx(2, abs=0.2)
    qtbot.keyClick(view, Qt.Key.Key_Delete)
    assert len(layout_of(annotated).annotations) == 2
    assert undo_steps(annotated) == 4
    assert len(layout_of(annotated).panels) == 4  # no panel went with them


def test_tab_goes_from_the_panels_to_the_annotations(qtbot: QtBot, annotated: DocumentTab) -> None:
    view = page_of(annotated).view
    view.setFocus()
    view.select([layout_of(annotated).panels[2].id])
    qtbot.keyClick(view, Qt.Key.Key_Tab)
    assert chosen(view) == {"g3"}
    seen = []
    for _ in range(3):
        qtbot.keyClick(view, Qt.Key.Key_Tab)
        seen += kinds(annotated)
    assert seen == [AnnotationKind.ARROW, AnnotationKind.LINE, AnnotationKind.TEXT]
    assert not view.selection
    qtbot.keyClick(view, Qt.Key.Key_Backtab)
    qtbot.keyClick(view, Qt.Key.Key_Backtab)
    qtbot.keyClick(view, Qt.Key.Key_Backtab)
    assert chosen(view) == {"g3"} and not kinds(annotated)
    view.select([])
    editor_of(annotated).select(layout_of(annotated).annotations[0].id)
    qtbot.keyClick(view, Qt.Key.Key_A, CTRL)
    assert len(kinds(annotated)) == 3
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert not kinds(annotated)


def test_align_annotations_on_the_page_and_with_each_other(
    window: MainWindow, annotated: DocumentTab
) -> None:
    arrow, line, _text = layout_of(annotated).annotations
    action = window.registry.action("graph.align.left")
    assert not action.isEnabled()
    editor_of(annotated).select(line.id)
    assert action.isEnabled()
    action.trigger()
    assert layout_of(annotated).annotations[1].x == pytest.approx(0, abs=1e-3)
    annotated.document.undo()
    editor_of(annotated).select(line.id, arrow.id)
    action.trigger()
    assert layout_of(annotated).annotations[1].x == pytest.approx(arrow.x, abs=1e-3)


def test_the_menu_of_an_annotation(annotated: DocumentTab) -> None:
    page = page_of(annotated)
    editor_of(annotated).select(layout_of(annotated).annotations[2].id)
    texts = [a.text() for a in page.context_menu().actions() if not a.isSeparator()]
    assert texts == [
        "&Edit text",
        "&Format annotation…",
        "Align &text",
        "Align &in the page",
        "De&lete text",
        "Cop&y layout",
        *(["Copy &with data"] if ole.AVAILABLE else []),
        "E&xport layout…",
    ]


def test_annotations_are_saved_and_stay_when_the_page_changes(
    annotated: DocumentTab, tmp_path: Path
) -> None:
    path = tmp_path / "figure.cvp"
    save(annotated.document, path)
    assert load(path).layouts == annotated.document.layouts
    view = page_of(annotated).view
    before = at(view, 0, 0)
    assert isinstance(before, QPoint)
    text = layout_of(annotated).annotations[2]
    layout = layout_of(annotated)
    assert annotated._set_page(layout, (360.0, 120.0))
    changed = layout_of(annotated).annotations[2]
    assert changed.x * 360 == pytest.approx(text.x * 180)


# --- calculated values ---------------------------------------------------------------------


@pytest.fixture
def fitted(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    """A project with a fit, and a layout with a text that shows a number of it."""
    tab = window.new_document()
    table = replicate_table()
    tab.document.execute(AddTable(table, 0))
    tab.document.execute(add_analysis(tab.document, linear_fit(table)))
    plot(tab, ChartFamily.XY)
    fresh(qtbot, tab)
    tab.new_layout()
    page = page_of(tab)
    value = any_value(page.value_source())
    text = replace(note(AnnotationKind.TEXT, 20, 80), text=f"Slope {VALUE_MARK}", inserted=(value,))
    assert page.change_annotations((text,), "Add")
    return tab


def fresh(qtbot: QtBot, tab: DocumentTab) -> None:
    engine = tab.analysis_engine
    assert engine is not None
    qtbot.waitUntil(
        lambda: not any(engine.is_stale(a.id) for a in tab.document.analyses), timeout=10_000
    )
    qtbot.wait(20)


def any_value(source: ValueSource) -> AnchoredValue:
    dialog = ValuePicker(source)
    dialog.pick_cell(0, 1, 1)
    value = dialog.value
    dialog.deleteLater()
    assert value is not None
    return value


def said(tab: DocumentTab) -> str:
    """The text as the page draws it."""
    spec = page_of(tab).view.spec
    assert spec is not None
    return spec.annotations[0].shown_text


def test_a_text_follows_the_results(qtbot: QtBot, fitted: DocumentTab) -> None:
    before = said(fitted)
    assert before.startswith("Slope ") and before != "Slope "
    table = fitted.document.tables[0]
    for column in table.columns[1:]:
        fitted.document.execute(SetCellValue(table.id, column.id, 5, 90.0))
    qtbot.waitUntil(lambda: said(fitted) != before, timeout=10_000)
    fresh(qtbot, fitted)
    [text] = layout_of(fitted).annotations
    found = page_of(fitted).value_source().look_up(text.inserted[0].ref)
    assert said(fitted) == text.looked_up(found).shown_text


def test_deleting_the_analysis_names_the_layout_and_the_page_says_so(
    qtbot: QtBot, fitted: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[DeleteDialog] = []

    def confirm(dialog: DeleteDialog) -> bool:
        asked.append(dialog)
        return True

    monkeypatch.setattr(fitted, "_confirm", confirm)
    before = said(fitted)
    assert fitted.delete_analysis(fitted.document.analyses[0].id)
    line = "The calculated values it gives to annotations on the layout “Figure 1”"
    assert line in asked[0].items
    assert "1 calculated value in the texts is not in the results now." in (
        page_of(fitted).panel.note.text()
    )
    fitted.document.undo()
    fresh(qtbot, fitted)
    qtbot.waitUntil(lambda: said(fitted) == before, timeout=10_000)
    assert not page_of(fitted).panel.note.text()


def test_closing_the_table_names_the_layout(
    fitted: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[CloseTableDialog] = []

    def cancel(dialog: CloseTableDialog) -> int:
        asked.append(dialog)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(fitted, "_exec_dialog", cancel)
    fitted.new_table()
    fitted.close_table(fitted.document.tables[0].id)
    assert any("annotations on the layout “Figure 1”" in line for line in asked[0].items)


# --- the dialog ----------------------------------------------------------------------------


def in_dialog(
    tab: DocumentTab, monkeypatch: pytest.MonkeyPatch, act: object, result: int = 1
) -> None:
    def run(dialog: QDialog) -> int:
        assert isinstance(dialog, LayoutTextDialog) and callable(act)
        dialog.show()
        act(dialog)
        dialog.done(result)
        return result

    monkeypatch.setattr(tab, "_exec_dialog", run)


def test_the_dialog_changes_letters_and_font_in_one_step(
    figure: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    def act(dialog: LayoutTextDialog) -> None:
        dialog.style_box.setCurrentIndex(dialog.style_box.findData(LetterStyle.PARENTHESES))
        dialog.letter_size.setValue(10)
        dialog.bold.setChecked(False)
        dialog.font_box.setCurrentIndex(1)
        dialog.text_size.setValue(9)
        dialog.style_box.setCurrentIndex(dialog.style_box.findData(LetterStyle.NONE))
        assert not dialog.letter_size.isEnabled()
        dialog.style_box.setCurrentIndex(dialog.style_box.findData(LetterStyle.LOWER))

    in_dialog(figure, monkeypatch, act)
    assert figure.format_layout_text()
    layout = layout_of(figure)
    assert layout.letter_style is LetterStyle.LOWER and layout.text_size == 9
    assert (layout.letter_text.size, layout.letter_text.bold) == (10, False)
    assert layout.font != LayoutSpec("x").font and undo_steps(figure) == 1
    in_dialog(figure, monkeypatch, lambda _dialog: None)
    assert not figure.format_layout_text()  # nothing changed: no step
    assert undo_steps(figure) == 1


def test_the_dialog_changes_the_annotation_double_clicked(
    qtbot: QtBot, annotated: DocumentTab, monkeypatch: pytest.MonkeyPatch
) -> None:
    def act(dialog: LayoutTextDialog) -> None:
        page = dialog.annotations_page
        assert dialog.tabs.currentIndex() == 1 and page.selected is not None
        assert page.selected.kind is AnnotationKind.LINE
        assert not page.anchor.isVisible()
        kinds_offered = [a.text() for a in page.add_menu.actions() if not a.isSeparator()]
        assert kinds_offered == ["&Text", "&Arrow", "&Line", "&Rectangle"]
        page.line_width.setValue(3)
        page.add(AnnotationKind.RECTANGLE)
        marked = dialog.marker.selected
        assert marked is not None and marked.kind is AnnotationKind.RECTANGLE

    in_dialog(annotated, monkeypatch, act)
    view = page_of(annotated).view
    qtbot.mouseDClick(view, LEFT, pos=at(view, 120, 100))
    layout = layout_of(annotated)
    assert layout.annotations[1].style == AnnotationStyle(line_width=3)
    assert layout.annotations[-1].anchor is Anchor.PAGE and len(layout.annotations) == 4
    assert undo_steps(annotated) == 1


def test_the_preview_only_marks(qtbot: QtBot, annotated: DocumentTab) -> None:
    page = page_of(annotated)
    dialog = LayoutTextDialog(layout_of(annotated), page.source, page.value_source(), page)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.show_annotation(layout_of(annotated).annotations[0].id)
    preview = dialog.preview
    qtbot.waitUntil(lambda: preview.is_drawn, timeout=10_000)
    qtbot.mouseClick(preview, LEFT, pos=at(preview, 120, 100))
    selected = dialog.annotations_page.selected
    assert selected is not None and selected.kind is AnnotationKind.LINE
    drag(qtbot, preview, at(preview, 30, 30), at(preview, 60, 60))
    assert not preview.selection and not dialog.changed
    dialog.done(0)


def test_an_edit_does_not_draw_the_graphs_again(qtbot: QtBot, annotated: DocumentTab) -> None:
    view = drawn(qtbot, annotated, 4)
    before = view.redrawn
    drag(qtbot, view, at(view, 120, 100), at(view, 130, 110))
    qtbot.wait(50)
    assert view.redrawn == before
    assert isinstance(view.from_page((0, 0)), QPointF)
