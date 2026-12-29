"""Adding, changing and removing layouts; what happens to them when a graph or a table goes."""

from __future__ import annotations

from dataclasses import replace

import pytest

from curvis.analysis.anchored import AnchoredValue, ValueRef
from curvis.charts.annotations import Align
from curvis.charts.arrange import Direction, aligned, distributed, moved
from curvis.charts.builder import default_spec
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import VALUE_MARK, Anchor, Annotation, AnnotationKind, ChartFamily
from curvis.core import (
    Command,
    CommandError,
    Document,
    RemoveTable,
    add_graph,
    add_layout,
    add_panels,
    change_layout,
    delete_layout_annotations,
    layouts_anchored_on,
    letter_panels,
    line_up_panels,
    new_layout_name,
    remove_graph,
    remove_layout,
    remove_panels,
    rename_layout,
    reset_letters,
    set_layout_annotations,
    set_panels,
)
from tests.unit.charts_tables import replicate_table


def document(tables: int = 2) -> Document:
    """``tables`` tables with an XY and a bar graph each, and a layout with all of them."""
    doc = Document(tables=[replicate_table() for _ in range(tables)])
    for table in doc.tables:
        for family in (ChartFamily.XY, ChartFamily.BAR):
            doc.execute(add_graph(doc, default_spec(table, family)))
    panels = [Panel(g.id, 10.0 * i, 0.0, 20.0, 20.0) for i, g in enumerate(doc.graphs)]
    doc.execute(add_layout(doc, LayoutSpec("Figure 1", panels=tuple(panels))))
    return doc


def check_undo(doc: Document, command: Command) -> None:
    """Running ``command``, undoing and redoing it gives the document before and after."""
    before = (list(doc.graphs), list(doc.layouts))
    doc.execute(command)
    after = (list(doc.graphs), list(doc.layouts))
    assert after != before
    doc.undo()
    assert (doc.graphs, doc.layouts) == before
    doc.redo()
    assert (doc.graphs, doc.layouts) == after


def test_add_rename_and_remove() -> None:
    doc = document()
    assert new_layout_name(doc) == "Figure 2"
    second = LayoutSpec("  Figure   2 ")
    check_undo(doc, add_layout(doc, second))
    assert [x.name for x in doc.layouts] == ["Figure 1", "Figure 2"]
    check_undo(doc, rename_layout(doc, second.id, "Supplement"))
    assert doc.change_log.entries[-1].summary == "Redo: Rename layout 'Figure 2' to 'Supplement'"
    first = doc.layouts[0]
    graphs = list(doc.graphs)
    check_undo(doc, remove_layout(doc, first.id))
    assert [x.name for x in doc.layouts] == ["Supplement"]
    assert doc.graphs == graphs  # deleting a layout never deletes graphs
    doc.undo()
    assert doc.layouts[0] == first  # back in its place


def test_names_are_checked() -> None:
    doc = document()
    layout = doc.layouts[0]
    with pytest.raises(CommandError, match="already a layout called 'Figure 1'"):
        add_layout(doc, LayoutSpec("figure 1"))
    with pytest.raises(CommandError, match="needs a name"):
        rename_layout(doc, layout.id, "  ")
    with pytest.raises(CommandError, match="at most 80"):
        rename_layout(doc, layout.id, "x" * 81)
    with pytest.raises(CommandError, match="already has this name"):
        rename_layout(doc, layout.id, "Figure 1")
    doc.execute(rename_layout(doc, layout.id, "FIGURE 1"))  # only the case
    assert doc.layouts[0].name == "FIGURE 1"


def test_add_and_remove_panels() -> None:
    doc = document()
    layout, graph = doc.layouts[0], doc.graphs[0]
    again = Panel(graph.id, 0.0, 50.0, 90.0, 60.0)  # a graph can be on a page twice
    check_undo(doc, add_panels(doc, layout.id, [again]))
    assert doc.change_log.entries[-1].summary == "Redo: Add 'XY graph' to 'Figure 1'"
    assert doc.layouts[0].panels[-1] == again
    with pytest.raises(CommandError, match="already on the layout"):
        add_panels(doc, layout.id, [again])
    doomed = [p.id for p in layout.panels[:2]]
    check_undo(doc, remove_panels(doc, layout.id, doomed))
    assert doc.change_log.entries[-1].summary == "Redo: Remove 2 panels from 'Figure 1'"
    assert doc.layouts[0].panels == (*layout.panels[2:], again)
    with pytest.raises(CommandError, match="no such panel"):
        remove_panels(doc, layout.id, doomed)
    with pytest.raises(CommandError):
        doc.execute(add_panels(doc, layout.id, [Panel("gone", 0, 0, 50, 50)]))


def test_a_change_of_several_panels_is_one_undo_step() -> None:
    doc = document()
    layout = doc.layouts[0]
    three = layout.panels[:3]
    for panels, verb in (
        (moved(three, 5.0, -2.0), "Move"),
        (aligned(moved(three, 0.0, 0.0), Align.RIGHT), "Align"),
        (distributed((*three[:2], replace(three[2], x=90.0)), Direction.HORIZONTAL), "Distribute"),
    ):
        check_undo(doc, set_panels(doc, layout.id, panels, verb))
        assert doc.change_log.entries[-1].summary == f"Redo: {verb} 3 panels on 'Figure 1'"
        assert doc.layouts[0].panels == (*panels, layout.panels[3])
        doc.undo()
        assert doc.layouts[0] == layout
    with pytest.raises(CommandError, match="Nothing has changed"):
        set_panels(doc, layout.id, three)
    with pytest.raises(CommandError, match="A panel is 10 to"):
        set_panels(doc, layout.id, [replace(three[0], width=1.0)])


def test_change_the_page() -> None:
    doc = document()
    layout = doc.layouts[0]
    check_undo(doc, change_layout(doc, layout.with_page(85.0, 120.0), "Change page size"))
    assert doc.layouts[0].width == 85.0 and doc.layouts[0].panels == layout.panels
    with pytest.raises(CommandError, match="has not changed"):
        change_layout(doc, doc.layouts[0], "Change page size")
    with pytest.raises(CommandError, match="no such layout"):
        change_layout(doc, LayoutSpec("Other"), "Change page size")


def test_deleting_a_graph_takes_it_off_the_layouts() -> None:
    doc = document()
    graph, layout = doc.graphs[1], doc.layouts[0]
    assert doc.layouts_with({graph.id}) == [layout]
    check_undo(doc, remove_graph(doc, graph.id))
    assert graph.id not in doc.layouts[0].graph_ids and len(doc.layouts[0].panels) == 3
    assert doc.layouts_with({graph.id}) == []
    doc.undo()
    assert doc.layouts == [layout]


def test_deleting_a_table_takes_its_graphs_off_the_layouts() -> None:
    doc = document()
    table, layout = doc.tables[0], doc.layouts[0]
    check_undo(doc, RemoveTable(table.id))
    assert doc.layouts[0].graph_ids == tuple(g.id for g in doc.graphs)
    assert len(doc.layouts[0].panels) == 2
    doc.undo()
    assert doc.layouts == [layout]


# --- letters and annotations -------------------------------------------------------------


def text_on(layout: LayoutSpec) -> Annotation:
    return Annotation(AnnotationKind.TEXT, 0.1, 0.1, anchor=Anchor.PAGE, text="Note")


def test_annotations_are_added_changed_and_deleted() -> None:
    doc = document()
    layout = doc.layouts[0]
    note = text_on(layout)
    arrow = Annotation(AnnotationKind.ARROW, 0.1, 0.1, 0.4, 0.4, anchor=Anchor.PAGE)
    add = set_layout_annotations(doc, layout.id, (note,), "Add")
    assert add.summary == "Add text 'Note' on 'Figure 1'"
    check_undo(doc, add)
    check_undo(doc, set_layout_annotations(doc, layout.id, (arrow,), "Add"))
    moved_both = [replace(a, x=0.2) for a in doc.layouts[0].annotations]
    move = set_layout_annotations(doc, layout.id, moved_both, "Move")
    assert move.summary == "Move 2 annotations on 'Figure 1'"
    check_undo(doc, move)
    delete = delete_layout_annotations(doc, layout.id, (note.id,))
    assert delete.summary == "Delete text 'Note' from 'Figure 1'"
    check_undo(doc, delete)
    assert [a.id for a in doc.layouts[0].annotations] == [arrow.id]
    with pytest.raises(CommandError):
        delete_layout_annotations(doc, layout.id, (note.id,))
    with pytest.raises(CommandError, match="anchored to the page"):
        set_layout_annotations(doc, layout.id, (replace(arrow, anchor=Anchor.DATA),))


def test_panels_are_left_out_of_the_letters() -> None:
    doc = document()
    layout = doc.layouts[0]
    ids = [p.id for p in layout.panels[:2]]
    command = letter_panels(doc, layout.id, ids, False)
    assert command.summary == "Leave out the letter of 2 panels on 'Figure 1'"
    check_undo(doc, command)
    assert [p.lettered for p in doc.layouts[0].panels] == [False, False, True, True]
    with pytest.raises(CommandError):
        letter_panels(doc, layout.id, ids, False)


def test_plots_of_graphs_are_lined_up_with_each_other() -> None:
    doc = document()
    layout = doc.layouts[0]
    a, b, c, d = (p.id for p in layout.panels)

    def groups() -> list[set[str]]:
        by = [(p.line_up, p.id) for p in doc.layouts[0].panels if p.line_up]
        return [{i for g, i in by if g == group} for group in sorted({g for g, _i in by})]

    assert groups() == []  # nothing is lined up until it is asked for
    first = line_up_panels(doc, layout.id, (a, b), True)
    assert first.summary == "Line up the plots of 2 panels on 'Figure 1'"
    check_undo(doc, first)
    assert groups() == [{a, b}]
    check_undo(doc, line_up_panels(doc, layout.id, (c, d), True))
    assert len(groups()) == 2 and {c, d} in groups()  # each pair on its own
    check_undo(doc, line_up_panels(doc, layout.id, (a, b, c), True))
    assert groups() == [{a, b, c}]  # d is left alone
    with pytest.raises(CommandError):
        line_up_panels(doc, layout.id, (a, b, c), True)
    stop = line_up_panels(doc, layout.id, (a,), False)
    assert stop.summary.startswith("Stop lining up '")
    check_undo(doc, stop)
    assert groups() == [{b, c}]
    check_undo(doc, line_up_panels(doc, layout.id, (b,), False))
    assert doc.layouts[0] == layout
    with pytest.raises(CommandError):
        line_up_panels(doc, layout.id, (a, b), False)
    with pytest.raises(CommandError, match="Two or more"):
        line_up_panels(doc, layout.id, (a,), True)


def test_a_moved_letter_goes_with_its_panel_and_back() -> None:
    doc = document()
    layout = doc.layouts[0]
    first, second = layout.panels[:2]
    away = replace(first, letter_x=-3.0, letter_y=1.5)
    move = set_panels(doc, layout.id, (away,), "Move the letter of")
    assert move.summary.startswith("Move the letter of '")
    check_undo(doc, move)
    check_undo(doc, set_panels(doc, layout.id, (replace(away, x=20.0),), "Move"))
    panel = doc.layouts[0].panels[0]
    assert panel.x == 20 and (panel.letter_x, panel.letter_y) == (-3, 1.5)
    back = reset_letters(doc, layout.id, (first.id, second.id))
    assert back.summary.startswith("Put back the letter of '")
    check_undo(doc, back)
    assert doc.layouts[0].panels == (replace(first, x=20.0), *layout.panels[1:])
    with pytest.raises(CommandError):
        reset_letters(doc, layout.id, (first.id,))


def test_layouts_that_use_values_of_an_analysis() -> None:
    doc = document()
    layout = doc.layouts[0]
    value = AnchoredValue(ValueRef("fit", None, ("Km",)))
    note = replace(text_on(layout), text=VALUE_MARK, inserted=(value,))
    doc.execute(set_layout_annotations(doc, layout.id, (note,)))
    assert [x.id for x in layouts_anchored_on(doc, {"fit"})] == [layout.id]
    assert layouts_anchored_on(doc, {"other"}) == []
