"""The Export graph save dialog suggests "table name_graph name" as the file name, with
characters a file name cannot hold replaced, and the extension of the chosen format."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog, QWidget
from pytestqt.qtbot import QtBot

from curvis.charts.render_mpl.export import ExportFormat
from curvis.charts.spec import ChartFamily, ChartSpec
from curvis.core import AddTable, rename_graph
from curvis.data import Table
from curvis.ui.document_tab import DocumentTab, export_file_name
from curvis.ui.main_window import MainWindow
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.unit.charts_tables import column_table


def _tab_with_table(window: MainWindow, table: Table) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(table, 0))
    return tab


def _new_graph(window: MainWindow, tab: DocumentTab, family: str, qtbot: QtBot) -> ChartSpec:
    plot(tab, ChartFamily(family))
    settle(qtbot, tab)
    return tab.document.graphs[-1]


def _suggested(
    tab: DocumentTab, spec: ChartSpec, fmt: ExportFormat, monkeypatch: pytest.MonkeyPatch
) -> str:
    """The path the save dialog is opened with."""
    seen: list[str] = []

    def ask(parent: QWidget, caption: str, start: str, filters: str) -> tuple[str, str]:
        seen.append(start)
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(ask))
    assert tab._ask_export_path(spec, fmt) is None
    (start,) = seen
    return start


def test_default_name_is_table_then_default_graph_name(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tab = _tab_with_table(window, column_table())
    first = _new_graph(window, tab, "bar", qtbot)
    second = _new_graph(window, tab, "bar", qtbot)
    tab._export_folder = tmp_path
    assert export_file_name(tab.document, first) == "Groups_Bar graph"
    assert _suggested(tab, second, ExportFormat.PNG, monkeypatch) == str(
        tmp_path / "Groups_Bar graph 2.png"
    )


def test_default_name_uses_the_graphs_own_name_and_the_chosen_format(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tab = _tab_with_table(window, column_table())
    graph = _new_graph(window, tab, "bar", qtbot)
    tab.document.execute(rename_graph(tab.document, graph.id, "Figure 3"))
    graph = tab.document.graph(graph.id)
    tab._export_folder = tmp_path
    for fmt in ExportFormat:
        assert _suggested(tab, graph, fmt, monkeypatch) == str(
            tmp_path / f"Groups_Figure 3.{fmt.value}"
        )


def test_default_name_ignores_the_graph_title(window: MainWindow, qtbot: QtBot) -> None:
    from dataclasses import replace

    from curvis.core import graph_name

    tab = _tab_with_table(window, column_table())
    graph = _new_graph(window, tab, "bar", qtbot)
    titled = replace(graph, title="Tumour volume")
    assert export_file_name(tab.document, titled) == f"Groups_{graph_name(tab.document, graph.id)}"


def test_default_name_replaces_characters_a_file_name_cannot_hold(
    window: MainWindow, qtbot: QtBot
) -> None:
    table = column_table()
    table.name = 'Day 1/2: "dose"'
    tab = _tab_with_table(window, table)
    graph = _new_graph(window, tab, "bar", qtbot)
    tab.document.execute(rename_graph(tab.document, graph.id, "A<B>|C?*\\D."))
    name = export_file_name(tab.document, tab.document.graph(graph.id))
    assert name == "Day 1_2_ _dose__A_B__C___D"
    assert not set(name) & set('<>:"/\\|?*')
