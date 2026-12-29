"""Helpers shared by UI tests."""

from curvis.charts.plot_types import Choice, PlotType
from curvis.charts.spec import ChartFamily
from curvis.core import AddTable, edit_graph
from curvis.data import Column, ColumnRole, Table
from curvis.ui.document_tab import DocumentTab


def add_table(tab: DocumentTab, name: str = "Data 2") -> AddTable:
    """Change the tab's document through a command, as the UI will."""
    command = AddTable(Table(name=name, columns=[Column.new("A", ColumnRole.Y, [1.0, 2.0, 3.0])]))
    tab.document.execute(command)
    return command


def plot(tab: DocumentTab, kind: PlotType | ChartFamily) -> bool:
    """Make the graph that OK alone makes in the Plot window on the type ``kind`` (for a
    chart family, on its first type)."""
    if isinstance(kind, ChartFamily):
        kind = FIRST_TYPES[kind]
    plotter = tab.plotter()
    assert plotter is not None
    return tab.add_graph(plotter.spec(Choice(kind, plotter.start(kind))))


FIRST_TYPES = {
    ChartFamily.XY: PlotType.SCATTER,
    ChartFamily.BAR: PlotType.BAR,
    ChartFamily.SURVIVAL: PlotType.KAPLAN_MEIER,
    ChartFamily.INTERACTION: PlotType.INTERACTION,
}


def change_type(tab: DocumentTab, kind: PlotType) -> None:
    """Change the graph shown to ``kind``, as the Plot window does."""
    graph_id = tab.current_graph_id
    plotter = tab.plotter(graph_id)
    assert plotter is not None
    spec = plotter.spec(Choice(kind, plotter.start(kind)))
    tab.document.execute(edit_graph(tab.document, spec, "Change graph type"))
