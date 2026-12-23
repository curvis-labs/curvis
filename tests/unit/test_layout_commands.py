"""Adding, changing and removing layouts; what happens to them when a graph or a table goes."""

from __future__ import annotations

from dataclasses import replace

import pytest

from curvis.charts.annotations import Align
from curvis.charts.arrange import Direction, aligned, distributed, moved
from curvis.charts.builder import default_spec
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import ChartFamily
from curvis.core import (
    Command,
    CommandError,
    Document,
    RemoveTable,
    add_graph,
    add_layout,
    add_panels,
    change_layout,
    new_layout_name,
    remove_graph,
    remove_layout,
    remove_panels,
    rename_layout,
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
