"""The area under the curve in the Analyze dialog and the Results panel: one click on XY
data gives the net area, its SE and CI, and the baseline value can only be typed while
the baseline is "A value"."""

import pytest
from PySide6.QtWidgets import QComboBox, QLabel
from pytestqt.qtbot import QtBot

from curvis.analysis.area_analysis import AreaParams
from curvis.core import AddColumn, Document, GroupColumns, RemoveColumn, SetCellBlock
from curvis.data import Column
from curvis.ui.analyze_dialog import AnalyzeDialog
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import MainWindow
from tests.ui.test_analyze import run_dialog, settle

AREA = "area_under_curve"


def area_tab(window: MainWindow) -> DocumentTab:
    """X = 0..4, two replicates grouped as "Drug": means 1, 3, 2, 4, 2."""
    doc_tab = window.new_document()
    doc: Document = doc_tab.document
    table = doc.tables[0]
    doc.execute(RemoveColumn(table.id, table.columns[1].id))
    doc.execute(AddColumn(table.id, Column.new("Drug1", "Y", [0, 2, 1, 3, 1], id="d1")))
    doc.execute(AddColumn(table.id, Column.new("Drug2", "Y", [2, 4, 3, 5, 3], id="d2")))
    doc.execute(GroupColumns(table.id, ["d1", "d2"], "Drug", group_id="g"))
    doc.execute(SetCellBlock(table.id, 0, 0, [[str(x)] for x in range(5)]))
    return doc_tab


def rows(doc_tab: DocumentTab, index: int = 0) -> dict[str, tuple[str, ...]]:
    grid = doc_tab.results_panel.grids[index].grid
    return {h: tuple(row[i] for row in grid.shown) for i, h in enumerate(grid.header)}


def test_one_click_gives_the_net_area_with_its_ci(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, window: MainWindow
) -> None:
    doc_tab = area_tab(window)
    run_dialog(monkeypatch, analysis=AREA)
    doc_tab.analyze()
    settle(qtbot, doc_tab)
    panel = doc_tab.results_panel
    assert panel.combo.currentText().startswith("Area under the curve")
    assert panel.grids[0].grid.title == "Area"
    r = rows(doc_tab)
    # trapezoids of the means 1, 3, 2, 4, 2 with unit steps: 2 + 2.5 + 3 + 3 = 10.5
    assert r["Net area"] == ("10.50",)
    assert float(r["Lower 95% CI"][0]) < 10.5 < float(r["Upper 95% CI"][0])
    assert r["Points"] == ("5",)
    assert panel.content is not None
    reading = panel.content.findChild(QLabel, "reading")
    assert reading is not None and reading.text().startswith("The net area under Drug is")


def test_the_baseline_value_is_only_typed_for_a_value(qtbot: QtBot, window: MainWindow) -> None:
    doc_tab = area_tab(window)
    dialog = AnalyzeDialog(doc_tab.document, doc_tab.document.tables[0].id)
    qtbot.addWidget(dialog)
    dialog.set_analysis_type(AREA)
    assert dialog.ok_button.isEnabled()
    assert dialog.params() == AreaParams()
    form = dialog.forms[AREA]
    assert form.fields["baseline"].isEnabled()
    mode = form.fields["baseline_mode"]
    assert isinstance(mode, QComboBox)
    mode.setCurrentIndex(mode.findData("first_y"))
    assert not form.fields["baseline"].isEnabled()
    assert dialog.ok_button.isEnabled()
    assert dialog.params() == AreaParams(baseline_mode="first_y")
