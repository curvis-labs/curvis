"""Annotations on the Graph panel (step 10.3): adding, picking, moving, resizing, typing and
deleting them, with the mouse and from the keyboard, each as one undo step."""

from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QLabel, QMenu
from pytestqt.qtbot import QtBot

from curvis import ole
from curvis.charts.render_qt.annotation_editor import AnnotationEditor
from curvis.charts.render_qt.chart_view import ChartView
from curvis.charts.spec import (
    Anchor,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    ChartFamily,
    ChartSpec,
    LineStyle,
    TextAlign,
    YAxis,
)
from curvis.core import AddTable, edit_graph, set_annotation
from curvis.ui.annotation_tools import PLACE_HINTS, TEXT_HINT
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import ALIGN_ACTIONS, ANNOTATE_ACTIONS, MainWindow
from curvis.ui.value_editor import AxisValueEditor
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.unit.charts_tables import replicate_table

SHIFT = Qt.KeyboardModifier.ShiftModifier
NONE = Qt.KeyboardModifier.NoModifier

COPY = ["Copy graph", *(["Copy with data"] if ole.AVAILABLE else [])]
"""The end of a menu of the graph."""


@pytest.fixture
def tab(window: MainWindow, qtbot: QtBot) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    plot(tab, ChartFamily.XY)
    settle(qtbot, tab)
    return tab


def chart(tab: DocumentTab) -> ChartView:
    assert tab.graph_panel.chart is not None
    return tab.graph_panel.chart


def editor(tab: DocumentTab) -> AnnotationEditor:
    assert tab.graph_panel.annotations is not None
    return tab.graph_panel.annotations


def graph(tab: DocumentTab) -> ChartSpec:
    return tab.document.graphs[0]


def undo_text(tab: DocumentTab) -> str | None:
    return tab.document.undo_stack.undo_text


def at(tab: DocumentTab, x: float, y: float) -> QPointF:
    """A place in the chart, as shares of the plot from its top left corner."""
    rect = chart(tab).plot_rect()
    return QPointF(rect.left() + x * rect.width(), rect.top() + y * rect.height())


def on(tab: DocumentTab, x: float, y: float) -> QPointF:
    """Where the values ``x``, ``y`` are in the chart."""
    frame = chart(tab).page_frame()
    assert frame is not None
    return chart(tab).from_page(frame.to_page((x, y), Anchor.DATA))


def mouse(
    tab: DocumentTab,
    kind: QEvent.Type,
    position: QPointF,
    modifiers: Qt.KeyboardModifier = NONE,
) -> None:
    view = chart(tab).plot_widget
    local = position - QPointF(view.pos())
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    button = none if kind == QEvent.Type.MouseMove else left
    buttons = none if kind == QEvent.Type.MouseButtonRelease else left
    QApplication.sendEvent(
        view.viewport(),
        QMouseEvent(
            kind, local, QPointF(view.viewport().mapToGlobal(local)), button, buttons, modifiers
        ),
    )


def drag(
    tab: DocumentTab, start: QPointF, end: QPointF, modifiers: Qt.KeyboardModifier = NONE
) -> None:
    mouse(tab, QEvent.Type.MouseButtonPress, start)
    mouse(tab, QEvent.Type.MouseMove, (start + end) / 2, modifiers)
    mouse(tab, QEvent.Type.MouseMove, end, modifiers)
    mouse(tab, QEvent.Type.MouseButtonRelease, end, modifiers)


def click(tab: DocumentTab, position: QPointF) -> None:
    mouse(tab, QEvent.Type.MouseButtonPress, position)
    mouse(tab, QEvent.Type.MouseButtonRelease, position)


def key(tab: DocumentTab, code: Qt.Key, modifiers: Qt.KeyboardModifier = NONE) -> None:
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(chart(tab).plot_widget, QKeyEvent(kind, code, modifiers))


def add(tab: DocumentTab, *annotations: Annotation) -> None:
    for annotation in annotations:
        tab.document.execute(set_annotation(tab.document, graph(tab).id, annotation))


def arrow(**options: object) -> Annotation:
    return Annotation(AnnotationKind.ARROW, 20.0, 40.0, 60.0, 30.0, **options)  # type: ignore[arg-type]


# --- adding ------------------------------------------------------------------------------


def test_every_kind_can_be_added_from_the_menu_and_the_palette(
    window: MainWindow, tab: DocumentTab
) -> None:
    entries = {e.id for e in window.registry.entries()}
    assert set(ANNOTATE_ACTIONS) <= entries
    for action_id, (kind, _text) in ANNOTATE_ACTIONS.items():
        if kind.across is not None:
            continue  # their values are typed in a field, below
        window.registry.action(action_id).trigger()
        assert editor(tab).tool is kind
        editor(tab).cancel()
    assert graph(tab).annotations == ()


def test_the_actions_need_a_graph(window: MainWindow) -> None:
    window.new_document()
    for action_id in ("graph.annotate", *ANNOTATE_ACTIONS):
        action = window.registry.action(action_id)
        assert not action.isEnabled()
    tip = window.registry.action("graph.annotate").toolTip()
    assert "There is no graph to annotate" in tip


def test_drawing_an_arrow(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    hints: list[str] = []
    tab.message.connect(hints.append)
    window.registry.action("graph.annotate.arrow").trigger()
    assert hints[-1] == PLACE_HINTS[AnnotationKind.ARROW]
    drag(tab, on(tab, 20, 40), on(tab, 60, 30))
    [added] = graph(tab).annotations
    assert added.kind is AnnotationKind.ARROW
    assert added.anchor is Anchor.DATA  # the default
    assert added.points == (
        (pytest.approx(20, abs=0.5), pytest.approx(40, abs=0.5)),
        (pytest.approx(60, abs=0.5), pytest.approx(30, abs=0.5)),
    )
    assert undo_text(tab) == "Add arrow"
    assert editor(tab).tool is None and editor(tab).selected == added
    settle(qtbot, tab)
    assert editor(tab).selected == added
    tab.document.undo_stack.undo()
    settle(qtbot, tab)
    assert graph(tab).annotations == () and editor(tab).selected is None


def test_a_click_adds_one_of_a_default_size(tab: DocumentTab) -> None:
    tab.add_annotation(AnnotationKind.RECTANGLE)
    click(tab, at(tab, 0.5, 0.5))
    [added] = graph(tab).annotations
    assert added.x != added.x2 and added.y != added.y2


def test_enter_adds_it_in_the_middle_and_esc_cancels(tab: DocumentTab) -> None:
    tab.add_annotation(AnnotationKind.LINE)
    key(tab, Qt.Key.Key_Escape)
    assert editor(tab).tool is None and graph(tab).annotations == ()
    tab.add_annotation(AnnotationKind.LINE)
    key(tab, Qt.Key.Key_Return)
    [added] = graph(tab).annotations
    frame = chart(tab).page_frame()
    assert frame is not None
    (x, y), (x2, y2) = frame.points(added)
    assert ((x + x2) / 2, (y + y2) / 2) == pytest.approx(frame.plot.center, abs=1)


def test_one_drawn_outside_the_plot_is_anchored_to_the_page(tab: DocumentTab) -> None:
    tab.add_annotation(AnnotationKind.LINE)
    drag(tab, at(tab, 0.2, 1.1), at(tab, 0.6, 1.1))
    assert graph(tab).annotations[0].anchor is Anchor.PAGE


def test_shift_draws_a_level_line(tab: DocumentTab) -> None:
    tab.add_annotation(AnnotationKind.LINE)
    drag(tab, at(tab, 0.2, 0.5), at(tab, 0.7, 0.53), SHIFT)
    [line] = graph(tab).annotations
    assert line.y == line.y2 and line.x != line.x2


def test_typing_a_text(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.add_annotation(AnnotationKind.TEXT)
    click(tab, on(tab, 50, 40))
    field = tab.graph_panel.text_editor
    assert field is not None and graph(tab).annotations == ()  # nothing yet
    qtbot.keyClicks(field.edit, "Peak")
    field.commit()
    [text] = graph(tab).annotations
    assert text.text == "Peak"
    assert (text.x, text.y) == (pytest.approx(50, abs=0.5), pytest.approx(40, abs=0.5))
    assert undo_text(tab) == "Add text 'Peak'"
    settle(qtbot, tab)
    tab.graph_panel.edit_annotation(text.id)
    field = tab.graph_panel.text_editor
    assert field is not None and field.edit.text() == "Peak"
    field.edit.setText("Top")
    field.commit()
    assert graph(tab).annotations[0].text == "Top" and undo_text(tab) == "Edit text 'Top'"


def test_shift_enter_starts_a_new_line(tab: DocumentTab, qtbot: QtBot) -> None:
    shift = Qt.KeyboardModifier.ShiftModifier
    hints: list[str] = []
    tab.graph_panel.hint.connect(hints.append)
    tab.add_annotation(AnnotationKind.TEXT)
    click(tab, on(tab, 50, 40))
    field = tab.graph_panel.text_editor
    assert field is not None and hints[-1] == TEXT_HINT
    one_line = field.height()
    top = field.y()
    qtbot.keyClicks(field.edit, "Peak at")
    qtbot.keyClick(field.edit, Qt.Key.Key_Return, shift)
    qtbot.keyClicks(field.edit, "5 µM")
    assert not field.is_closed and field.height() > one_line and field.y() == top
    qtbot.keyClick(field.edit, Qt.Key.Key_Return)
    assert field.is_closed and hints[-1] == ""
    [text] = graph(tab).annotations
    assert text.text == "Peak at\n5 µM"
    assert undo_text(tab) == "Add text 'Peak at 5 µM'"
    settle(qtbot, tab)
    single = replace(text, text="Peak at")
    box, line = editor(tab).text_box(text), editor(tab).text_box(single)
    assert box.width == pytest.approx(line.width) and box.height > 2 * line.height
    # The second line is part of what a click picks.
    lower = chart(tab).from_page((box.left + 4, box.bottom - 3))
    editor(tab).select("")
    click(tab, lower)
    assert editor(tab).selected == text


def test_a_text_left_blank_is_not_added_or_goes(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.add_annotation(AnnotationKind.TEXT)
    click(tab, at(tab, 0.5, 0.5))
    assert tab.graph_panel.text_editor is not None
    tab.graph_panel.text_editor.commit()
    assert graph(tab).annotations == ()
    old = Annotation(AnnotationKind.TEXT, 50.0, 40.0, text="Peak")
    add(tab, old)
    settle(qtbot, tab)
    tab.graph_panel.edit_annotation(old.id)
    tab.graph_panel.text_editor.edit.setText("  ")
    tab.graph_panel.text_editor.commit()
    assert graph(tab).annotations == () and undo_text(tab) == "Delete text 'Peak'"


# --- changing ----------------------------------------------------------------------------


def test_dragging_moves_and_one_undo_puts_it_back(tab: DocumentTab, qtbot: QtBot) -> None:
    old = arrow()
    add(tab, old)
    settle(qtbot, tab)
    drag(tab, on(tab, 40, 35), on(tab, 50, 45))
    [moved] = graph(tab).annotations
    assert moved.points == (
        (pytest.approx(30, abs=1), pytest.approx(50, abs=1)),
        (pytest.approx(70, abs=1), pytest.approx(40, abs=1)),
    )
    assert undo_text(tab) == "Move arrow"
    # What is shown is already the new place, also before the graph is drawn again.
    shown = chart(tab).annotations.spec
    assert shown is not None and shown.annotations == (moved,)
    tab.document.undo_stack.undo()
    assert graph(tab).annotations == (old,)


def test_dragging_a_handle_resizes(tab: DocumentTab, qtbot: QtBot) -> None:
    add(tab, arrow())
    settle(qtbot, tab)
    click(tab, on(tab, 40, 35))
    assert undo_text(tab) == "Add arrow"  # a click changes nothing
    drag(tab, on(tab, 60, 30), on(tab, 80, 50))
    [changed] = graph(tab).annotations
    assert (changed.x, changed.y) == (20.0, 40.0)
    assert (changed.x2, changed.y2) == (pytest.approx(80, abs=1), pytest.approx(50, abs=1))
    assert undo_text(tab) == "Resize arrow"


def test_the_one_on_top_is_picked_and_the_inside_of_an_empty_rectangle_is_not(
    tab: DocumentTab, qtbot: QtBot
) -> None:
    box = Annotation(AnnotationKind.RECTANGLE, 10.0, 60.0, 90.0, 20.0)
    filled = Annotation(
        AnnotationKind.RECTANGLE, 30.0, 50.0, 70.0, 30.0, style=AnnotationStyle(fill="#ffcc00")
    )
    add(tab, box, filled)
    settle(qtbot, tab)
    view = editor(tab)
    assert view.at(on(tab, 50, 40)) == filled
    assert view.at(on(tab, 20, 25)) is None
    assert view.at(on(tab, 10, 40)) == box
    click(tab, on(tab, 50, 40))
    assert view.selected == filled
    click(tab, on(tab, 20, 25))
    assert view.selected is None


def test_the_keyboard_does_it_all(tab: DocumentTab, qtbot: QtBot) -> None:
    first, second = arrow(), Annotation(AnnotationKind.LINE, 10.0, 20.0, 90.0, 20.0)
    add(tab, first, second)
    settle(qtbot, tab)
    view = chart(tab).plot_widget
    view.setFocus(Qt.FocusReason.TabFocusReason)
    if not view.hasFocus():
        editor(tab).select(first.id)
    assert editor(tab).selected == first
    key(tab, Qt.Key.Key_Tab)
    assert editor(tab).selected == second
    count = len(tab.document.change_log)
    for _ in range(3):  # held down: presses, then one release
        QApplication.sendEvent(view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, SHIFT))
    QApplication.sendEvent(view, QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Up, SHIFT))
    assert len(tab.document.change_log) == count + 1 and undo_text(tab) == "Move line"
    moved = graph(tab).annotations[1]
    assert moved.y == moved.y2 > 20 and (moved.x, moved.x2) == (10.0, 90.0)
    override = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, NONE)
    override.ignore()
    QApplication.sendEvent(view, override)
    assert override.isAccepted()  # not "Clear cells" of the table
    key(tab, Qt.Key.Key_Delete)
    assert graph(tab).annotations == (first,) and undo_text(tab) == "Delete line"


def test_tab_leaves_the_graph_after_the_last(tab: DocumentTab, qtbot: QtBot) -> None:
    add(tab, arrow())
    settle(qtbot, tab)
    view = editor(tab)
    view.select(graph(tab).annotations[0].id)
    assert view._step(1) is False  # the focus goes on
    assert view.selected is None


def test_enter_and_a_double_click_open_the_options(
    tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curvis.ui.format_dialog import ANNOTATIONS, FormatDialog

    opened: list[tuple[int, str]] = []

    def look(_self: DocumentTab, dialog: FormatDialog) -> bool:
        chosen = dialog.annotations_page.selected
        opened.append((dialog.tabs.currentIndex(), chosen.id if chosen is not None else ""))
        return False

    monkeypatch.setattr(DocumentTab, "_exec_dialog", look)
    add(tab, Annotation(AnnotationKind.LINE, 10.0, 20.0, 90.0, 20.0), arrow())
    settle(qtbot, tab)
    second = graph(tab).annotations[1]
    editor(tab).select(second.id)
    key(tab, Qt.Key.Key_Return)
    mouse(tab, QEvent.Type.MouseButtonDblClick, on(tab, 40, 35))
    assert opened == [(ANNOTATIONS, second.id)] * 2


def test_the_menu_anchors_and_deletes(
    tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(tab, arrow())
    settle(qtbot, tab)
    panel = tab.graph_panel
    menus: list[list[str]] = []

    def pick(text: str) -> None:
        def run(menu: QMenu, _pos: object) -> None:
            actions = {a.text().replace("&", ""): a for a in menu.actions() if a.text()}
            menus.append(list(actions))
            actions[text].trigger()

        monkeypatch.setattr(panel, "_exec_menu", run)
        panel._show_chart_menu(on(tab, 40, 35).toPoint())

    before = chart(tab).page_frame()
    assert before is not None
    places = before.points(graph(tab).annotations[0])
    pick("Anchor to the page")
    [changed] = graph(tab).annotations
    assert changed.anchor is Anchor.PAGE and undo_text(tab) == "Anchor arrow to the page"
    for old, new in zip(places, before.points(changed), strict=True):
        assert new == pytest.approx(old, abs=0.1)  # it stays where it is
    settle(qtbot, tab)
    pick("Delete arrow")
    assert graph(tab).annotations == ()
    assert menus[0] == [
        "Format annotation…",
        "Anchor to the data",
        "Anchor to the page",
        "Align in the plot",
        "Delete arrow",
        *COPY,
    ]


def test_only_the_annotations_are_drawn_again(tab: DocumentTab, qtbot: QtBot) -> None:
    items = chart(tab)._xy_parts
    add(tab, arrow())
    settle(qtbot, tab)
    drawn = chart(tab).annotations.spec
    assert drawn is not None and len(drawn.annotations) == 1
    assert chart(tab)._xy_parts is items


def test_a_data_annotation_follows_the_axis_and_a_page_one_stays(
    tab: DocumentTab, qtbot: QtBot
) -> None:
    from dataclasses import replace

    from curvis.core import edit_graph

    on_data = arrow()
    on_page = Annotation(AnnotationKind.LINE, 0.4, 0.4, 0.6, 0.4, anchor=Anchor.PAGE)
    add(tab, on_data, on_page)
    settle(qtbot, tab)
    frame = chart(tab).page_frame()
    assert frame is not None
    before = [frame.points(a) for a in (on_data, on_page)]
    spec = graph(tab)
    wider = replace(spec, x_axis=replace(spec.x_axis, minimum=0.0, maximum=200.0))
    tab.document.execute(edit_graph(tab.document, wider, "Format graph"))
    settle(qtbot, tab)
    frame = chart(tab).page_frame()
    assert frame is not None
    assert frame.points(on_data)[1][0] < before[0][1][0] - 5
    assert frame.points(on_page) == before[1]


# --- the graph's own menu ----------------------------------------------------------------


def test_right_click_formats_what_is_under_the_pointer(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curvis.ui.format_dialog import AXES, GRAPH, SERIES, FormatDialog

    panel, view = tab.graph_panel, chart(tab)
    opened: list[tuple[int, int]] = []

    def look(dialog: FormatDialog) -> bool:
        opened.append((dialog.tabs.currentIndex(), dialog.axes_list.currentRow()))
        return False

    def run(menu: QMenu, _pos: object) -> None:
        texts.append([a.text().replace("&", "") for a in menu.actions() if a.text()])
        menu.actions()[0].trigger()

    texts: list[list[str]] = []
    monkeypatch.setattr(tab, "_exec_dialog", look)
    monkeypatch.setattr(panel, "_exec_menu", run)
    plot = view.plot_rect()
    title = view._from_scene(view.title.sceneBoundingRect().center())
    middle = plot.center()
    places = {
        "graph": middle,
        "title": title,
        "X axis": QPointF(middle.x(), plot.bottom() + 12),
        "Y axis": QPointF(plot.left() - 12, middle.y()),
    }
    for position in places.values():
        panel._show_chart_menu(position.toPoint())
    assert texts == [[f"Format {name}…", *COPY] for name in places]
    assert opened == [(SERIES, 0), (GRAPH, 0), (AXES, 0), (AXES, 1)]


@pytest.mark.parametrize("variant", ["bar", "horizontal_bar"])
def test_the_parts_of_a_bar_graph(window: MainWindow, qtbot: QtBot, variant: str) -> None:
    from curvis.charts.builder import with_variant
    from curvis.charts.data import compute, gather
    from curvis.charts.parts import ChartPart
    from curvis.charts.render_qt.chart_view import ChartView
    from curvis.charts.spec import ChartVariant
    from tests.ui.dialog_samples import graph_document

    doc, graph_id = graph_document("bar")
    spec = with_variant(doc.graph(graph_id), ChartVariant(variant), doc.table("t"))
    view = ChartView()
    qtbot.addWidget(view)
    view.resize(500, 400)
    assert view.part_at(QPointF(10, 10)) is ChartPart.GRAPH  # nothing drawn yet
    view.show()
    view.render_chart(spec, compute(gather(doc.table("t"), spec, {})))
    plot = view.plot_rect()
    below, left = QPointF(plot.center().x(), plot.bottom()), QPointF(plot.left(), plot.center().y())
    assert view.part_at(below + QPointF(0, 10)) is ChartPart.X_AXIS
    assert view.part_at(left - QPointF(10, 0)) is ChartPart.Y_AXIS
    assert view.part_at(below) is ChartPart.X_AXIS  # on the line itself
    assert view.part_at(plot.center()) is ChartPart.GRAPH


# --- several at once, and alignment ------------------------------------------------------

CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


def pick_with(tab: DocumentTab, position: QPointF, modifiers: Qt.KeyboardModifier) -> None:
    mouse(tab, QEvent.Type.MouseButtonPress, position, modifiers)
    mouse(tab, QEvent.Type.MouseButtonRelease, position, modifiers)


def three(tab: DocumentTab, qtbot: QtBot) -> tuple[Annotation, Annotation, Annotation]:
    first = arrow()
    second = Annotation(AnnotationKind.LINE, 30.0, 20.0, 70.0, 20.0)
    third = Annotation(AnnotationKind.TEXT, 50.0, 55.0, text="Peak")
    add(tab, first, second, third)
    settle(qtbot, tab)
    return first, second, third


@pytest.mark.parametrize("modifiers", [CTRL, SHIFT])
def test_ctrl_or_shift_click_selects_several(
    tab: DocumentTab, qtbot: QtBot, modifiers: Qt.KeyboardModifier
) -> None:
    first, second, third = three(tab, qtbot)
    view = editor(tab)
    click(tab, on(tab, 40, 35))
    pick_with(tab, on(tab, 40, 20), modifiers)
    assert view.selection == (first, second) and view.selected == second
    pick_with(tab, at(tab, 0.02, 0.5), modifiers)  # a miss keeps them
    assert view.selection == (first, second)
    pick_with(tab, on(tab, 40, 20), modifiers)
    assert view.selection == (first,)
    key(tab, Qt.Key.Key_A, CTRL)
    assert view.selection == (first, second, third) and view.selected == first
    click(tab, on(tab, 40, 20))  # a plain click takes one
    assert view.selection == (second,)
    key(tab, Qt.Key.Key_A, CTRL)
    key(tab, Qt.Key.Key_Escape)
    assert view.selection == () and view.selected is None


def test_several_move_and_go_in_one_step(tab: DocumentTab, qtbot: QtBot) -> None:
    first, second, third = three(tab, qtbot)
    click(tab, on(tab, 40, 35))
    pick_with(tab, on(tab, 40, 20), CTRL)
    drag(tab, on(tab, 40, 35), on(tab, 45, 35))
    one, two, text = graph(tab).annotations
    assert (one.x, two.x, text) == (pytest.approx(25, 0.1), pytest.approx(35, 0.1), third)
    assert undo_text(tab) == "Move 2 annotations"
    settle(qtbot, tab)
    key(tab, Qt.Key.Key_Down)
    assert undo_text(tab) == "Move 2 annotations" and graph(tab).annotations[0].y < one.y
    settle(qtbot, tab)
    assert len(editor(tab).selection) == 2
    key(tab, Qt.Key.Key_Delete)
    assert graph(tab).annotations == (third,) and undo_text(tab) == "Delete 2 annotations"
    assert first.id != second.id


def test_align_from_the_menu_and_the_palette(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    actions = {name: window.registry.action(name) for name in ALIGN_ACTIONS}
    assert not any(a.isEnabled() for a in actions.values())
    assert "Select an annotation" in actions["graph.align.left"].toolTip()
    first, _second, _third = three(tab, qtbot)
    click(tab, on(tab, 40, 35))
    pick_with(tab, on(tab, 40, 20), CTRL)
    qtbot.waitUntil(actions["graph.align.left"].isEnabled)
    actions["graph.align.left"].trigger()
    one, two, _text = graph(tab).annotations
    assert one == first and two.x == pytest.approx(20, abs=0.1)
    assert undo_text(tab) == "Align line"
    settle(qtbot, tab)

    def bottom(menu: QMenu, _pos: object) -> None:
        texts = [a.text().replace("&", "") for a in menu.actions() if a.text()]
        assert texts == ["Align with each other", "Delete 2 annotations", *COPY]
        align = next(a for a in menu.actions() if a.text() == "&Align with each other").menu()
        assert isinstance(align, QMenu)
        next(a for a in align.actions() if a.text() == "&Bottom").trigger()

    monkeypatch.setattr(tab.graph_panel, "_exec_menu", bottom)
    tab.graph_panel._show_chart_menu(on(tab, 40, 35).toPoint())  # on one of the two
    one, two, _text = graph(tab).annotations
    assert min(one.y, one.y2) == pytest.approx(two.y, abs=0.2) and two.y == 20


def test_text_alignment_keeps_the_text_in_place(tab: DocumentTab, qtbot: QtBot) -> None:
    text = Annotation(AnnotationKind.TEXT, 30.0, 50.0, text="Peak at\n5 µM")
    add(tab, text)
    settle(qtbot, tab)
    before = editor(tab).text_box(text)
    tab.graph_panel.align_text(text.id, TextAlign.CENTER)
    [new] = graph(tab).annotations
    assert new.align is TextAlign.CENTER and new.x > text.x
    assert undo_text(tab) == "Align text 'Peak at 5 µM'"
    settle(qtbot, tab)
    after = editor(tab).text_box(new)
    assert after.left == pytest.approx(before.left, abs=0.1)
    assert after.top == pytest.approx(before.top, abs=0.1)


# --- lines and bands across the plot (step 10.3b) -----------------------------------------


def value_editor(tab: DocumentTab) -> AxisValueEditor:
    assert tab.graph_panel.value_editor is not None
    return tab.graph_panel.value_editor


@pytest.mark.parametrize(
    ("action", "typed", "values", "name"),
    [
        ("x_line", ["20"], (20,), "line at X"),
        ("y_line", ["37,5"], (37.5,), "line at Y"),
        ("x_band", ["20", "40"], (20, 40), "band over X"),
        ("y_band", ["-1", "1e3"], (-1, 1000), "band over Y"),
    ],
)
def test_a_field_on_the_graph_asks_for_the_values(
    window: MainWindow,
    tab: DocumentTab,
    qtbot: QtBot,
    action: str,
    typed: list[str],
    values: tuple[float, ...],
    name: str,
) -> None:
    window.registry.action(f"graph.annotate.{action}").trigger()
    field = value_editor(tab)
    assert field.isVisible() and field.parent() is chart(tab)
    assert field.fields[0].selectedText() == field.fields[0].text()  # typing replaces it
    for i, text in enumerate(typed):
        if i:
            qtbot.keyClick(field.fields[i - 1], Qt.Key.Key_Tab)
        field.fields[i].selectAll()
        qtbot.keyClicks(field.fields[i], text)
    assert graph(tab).annotations == ()  # nothing yet, but the graph shows it
    shown = editor(tab).spec
    assert shown is not None and [a.values for a in shown.annotations] == [values]
    qtbot.keyClick(field.fields[-1], Qt.Key.Key_Return)
    [added] = graph(tab).annotations
    assert field.is_closed and added.values == values and undo_text(tab) == f"Add {name}"
    settle(qtbot, tab)
    assert editor(tab).selected == added


def test_esc_adds_nothing(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.add_annotation(AnnotationKind.X_LINE)
    qtbot.keyClick(value_editor(tab).fields[0], Qt.Key.Key_Escape)
    assert value_editor(tab).is_closed and graph(tab).annotations == ()
    shown = editor(tab).spec
    assert shown is not None and shown.annotations == ()


def test_values_that_cannot_be_used_are_not_kept(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.add_annotation(AnnotationKind.Y_BAND)
    field = value_editor(tab)
    first, second = field.fields
    first.setText("a")
    assert field.error.isHidden()  # not while typing
    field.commit()
    assert not field.is_closed and field.error.text() == "Enter a number."
    first.setText("5")
    second.setText("5")
    field.commit()
    assert not field.is_closed and field.error.text() == "A band needs two different values."
    first.setText("1e8")
    second.setText("1e9")
    assert field.error.isHidden() and "Not visible now" in field.note.text()
    field.commit()
    assert graph(tab).annotations[0].values == (1e8, 1e9)


def test_a_double_click_edits_the_value(tab: DocumentTab, qtbot: QtBot) -> None:
    line = Annotation(AnnotationKind.Y_LINE, 0, 40)
    add(tab, line)
    settle(qtbot, tab)
    mouse(tab, QEvent.Type.MouseButtonDblClick, on(tab, 30, 40))
    field = value_editor(tab)
    assert field.fields[0].text() == "40"
    field.fields[0].setText("25")
    field.commit()
    assert graph(tab).annotations == (replace(line, y=25.0),)
    assert undo_text(tab) == "Edit line at Y"


def test_dragging_a_line_snaps_to_the_ticks(tab: DocumentTab, qtbot: QtBot) -> None:
    line = Annotation(AnnotationKind.Y_LINE, 0, 40)
    add(tab, line)
    settle(qtbot, tab)
    drag(tab, on(tab, 30, 40), on(tab, 60, 20) + QPointF(0, -3))
    assert graph(tab).annotations[0].values == (20,)
    assert undo_text(tab) == "Move line at Y"
    settle(qtbot, tab)
    key(tab, Qt.Key.Key_Up)  # off the tick again, for a value between two
    assert 20 < graph(tab).annotations[0].y < 22
    tab.document.undo_stack.undo()
    tab.document.undo_stack.undo()
    assert graph(tab).annotations == (line,)


def test_resizing_a_band(tab: DocumentTab, qtbot: QtBot) -> None:
    layout = chart(tab).layout_
    assert layout is not None
    first, second, third = (t.value for t in layout.x.major[:3])
    near = QPointF(3, 0)
    style = AnnotationStyle(line_style=LineStyle.NONE)
    band = Annotation(AnnotationKind.X_BAND, first, 0, second, 0, style=style)
    add(tab, band)
    settle(qtbot, tab)
    editor(tab).select(band.id)
    assert chart(tab).bands.isVisible() and not chart(tab).annotations.isVisible()
    settle(qtbot, tab)
    frame = chart(tab).page_frame()
    assert frame is not None
    middle = chart(tab).from_page((frame.points(band)[1][0], frame.plot.center[1]))
    drag(tab, middle, on(tab, third, 30) + near)
    assert graph(tab).annotations[0].values == (first, third)
    assert undo_text(tab) == "Resize band over X"


def test_a_series_in_a_band_is_picked_before_the_band(
    tab: DocumentTab, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(tab, Annotation(AnnotationKind.Y_BAND, 0, -1e6, 0, 1e6))
    settle(qtbot, tab)
    empty = next(
        p
        for x in (0.05, 0.3, 0.5, 0.7, 0.95)
        for y in (0.05, 0.5, 0.95)
        if not chart(tab).series_at(p := at(tab, x, y))
    )
    series = chart(tab)._drawn.xy[0][0]
    point = on(tab, float(series.px[0]), float(series.py[0]))
    assert chart(tab).series_at(point)
    assert editor(tab).at(point) is None
    assert editor(tab).at(empty) == graph(tab).annotations[0]


def test_the_menu_of_a_line_has_no_anchor(tab: DocumentTab, qtbot: QtBot) -> None:
    add(tab, Annotation(AnnotationKind.X_LINE, 40, 0))
    settle(qtbot, tab)
    editor(tab).select(graph(tab).annotations[0].id)
    menu = tab.graph_panel.chart_menu()
    assert menu is not None
    texts = [a.text().replace("&", "") for a in menu.actions() if a.text()]
    assert texts[:3] == ["Edit value", "Format annotation…", "Delete line at X"]
    assert not any("Anchor" in text or "Align" in text for text in texts)


def on_two_axes(tab: DocumentTab, qtbot: QtBot, *, all_right: bool = False) -> None:
    """Put the last series (or all) of the graph on the right-hand Y axis, from 0 to 1000."""
    doc, spec = tab.document, graph(tab)
    last = len(spec.series) - 1
    series = tuple(
        replace(s, axis=YAxis.RIGHT) if all_right or i == last else s
        for i, s in enumerate(spec.series)
    )
    y2 = replace(spec.y2_axis, minimum=0.0, maximum=1000.0)
    doc.execute(edit_graph(doc, replace(spec, series=series, y2_axis=y2)))
    settle(qtbot, tab)


def choose_right(field: AxisValueEditor, qtbot: QtBot) -> None:
    """Open the list of Y axes with a click, and pick Right in it."""
    assert field.y_axis is not None
    qtbot.mouseClick(field.y_axis, Qt.MouseButton.LeftButton)
    assert field.y_axis.view().isVisible() and not field.is_closed
    qtbot.keyClick(field.y_axis.view(), Qt.Key.Key_Down)
    qtbot.keyClick(field.y_axis.view(), Qt.Key.Key_Return)
    qtbot.wait(200)  # the list is a window of its own: the field stays when it closes
    assert not field.is_closed and field.y_axis.currentData() == YAxis.RIGHT


def test_the_field_asks_for_the_y_axis_of_a_new_line(tab: DocumentTab, qtbot: QtBot) -> None:
    on_two_axes(tab, qtbot)
    tab.add_annotation(AnnotationKind.Y_LINE)
    field = value_editor(tab)
    assert field.y_axis is not None and field.y_axis.currentData() == YAxis.LEFT
    assert [field.y_axis.itemText(i) for i in range(2)] == ["Left Y", "Right Y"]
    assert "=" in [label.text() for label in field.findChildren(QLabel)]
    choose_right(field, qtbot)
    qtbot.keyClicks(field.fields[0], "300")  # the value is ready to be typed over
    shown = editor(tab).spec
    assert shown is not None and shown.annotations[0].axis is YAxis.RIGHT
    qtbot.keyClick(field.fields[0], Qt.Key.Key_Return)
    [line] = graph(tab).annotations
    assert (line.y, line.axis) == (300.0, YAxis.RIGHT)


def test_a_typed_value_stays_when_the_axis_is_chosen(tab: DocumentTab, qtbot: QtBot) -> None:
    on_two_axes(tab, qtbot)
    tab.add_annotation(AnnotationKind.Y_BAND)
    field = value_editor(tab)
    qtbot.keyClicks(field.fields[0], "20")
    qtbot.keyClick(field.fields[0], Qt.Key.Key_Tab)
    qtbot.keyClicks(field.fields[1], "40")
    qtbot.keyClick(field.fields[1], Qt.Key.Key_Tab)
    assert field.y_axis is not None and field.y_axis.hasFocus()
    qtbot.keyClick(field.y_axis, Qt.Key.Key_Down)
    qtbot.keyClick(field.fields[0], Qt.Key.Key_Return)
    [band] = graph(tab).annotations
    assert (band.values, band.axis) == ((20.0, 40.0), YAxis.RIGHT)


def test_an_old_line_stays_in_place_on_the_other_axis(tab: DocumentTab, qtbot: QtBot) -> None:
    on_two_axes(tab, qtbot)
    line = Annotation(AnnotationKind.Y_LINE, 0, 40)
    add(tab, line)
    settle(qtbot, tab)
    tab.graph_panel.edit_annotation(line.id)
    field = value_editor(tab)
    choose_right(field, qtbot)
    field.commit()
    [moved] = graph(tab).annotations
    frame = editor(tab).frame
    assert frame is not None and moved.axis is YAxis.RIGHT and moved.y != line.y
    before, after = frame.of(line).points(line), frame.of(moved).points(moved)
    assert after[0][1] == pytest.approx(before[0][1], abs=0.05)
    assert undo_text(tab) == "Edit line at Y"


def test_the_y_axis_is_asked_only_where_there_is_a_choice(tab: DocumentTab, qtbot: QtBot) -> None:
    tab.add_annotation(AnnotationKind.Y_LINE)
    assert value_editor(tab).y_axis is None
    value_editor(tab).cancel()
    on_two_axes(tab, qtbot, all_right=True)
    tab.add_annotation(AnnotationKind.X_LINE)
    assert value_editor(tab).y_axis is None
    value_editor(tab).cancel()
    tab.add_annotation(AnnotationKind.Y_LINE)
    chooser = value_editor(tab).y_axis
    assert chooser is not None and chooser.currentData() == YAxis.RIGHT


def test_a_click_elsewhere_keeps_the_axis_chosen(tab: DocumentTab, qtbot: QtBot) -> None:
    on_two_axes(tab, qtbot)
    tab.add_annotation(AnnotationKind.Y_BAND)
    field = value_editor(tab)
    choose_right(field, qtbot)
    tab.window().activateWindow()  # as a click in it does
    qtbot.waitUntil(field.fields[0].hasFocus)
    chart(tab).plot_widget.setFocus()
    assert field.is_closed and graph(tab).annotations[0].axis is YAxis.RIGHT
