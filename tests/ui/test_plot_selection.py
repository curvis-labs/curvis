"""Plot draws only the series of the whole columns selected in the table, or every
series when no whole column is selected."""

import pytest

from curvis.core import AddTable
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import MainWindow
from tests.unit.charts_tables import replicate_table, spread_table


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(spread_table(), 0))
    return tab


def sources(tab: DocumentTab) -> list[str]:
    (graph,) = tab.document.graphs
    return [s.source for s in graph.series]


def test_plot_draws_only_the_selected_columns(window: MainWindow, tab: DocumentTab) -> None:
    assert tab.table_view is not None
    columns = tab.document.tables[0].columns
    tab.table_view.select_columns(1, 2)  # Low and High, by their headers
    window.registry.action("graph.new.bar").trigger()
    assert sources(tab) == [columns[1].id, columns[2].id]


def test_a_cell_selection_plots_every_series(window: MainWindow, tab: DocumentTab) -> None:
    assert tab.table_view is not None
    columns = tab.document.tables[0].columns
    tab.table_view.select_block(0, 1, 3, 2)  # some cells, not whole columns
    assert tab.table_view.whole_selected_columns() == []
    window.registry.action("graph.new.bar").trigger()
    assert sources(tab) == [c.id for c in columns[:3]]


def test_without_a_selection_every_series_is_plotted(window: MainWindow) -> None:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    assert tab.table_view is not None
    tab.table_view.clearSelection()
    window.registry.action("graph.new.xy").trigger()
    table = tab.document.tables[0]
    assert sources(tab) == [g.id for g in table.replicate_groups]


def test_selecting_a_replicate_column_plots_its_group(window: MainWindow) -> None:
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    assert tab.table_view is not None
    tab.table_view.select_columns(5, 5)  # Drug 2
    window.registry.action("graph.new.xy").trigger()
    drug = tab.document.tables[0].replicate_groups[1]
    assert sources(tab) == [drug.id]
