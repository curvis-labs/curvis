"""Interpolating unknowns in the window (step 9.5): the Interpolate section, the results and
Write interpolated X to the table."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtWidgets import QCheckBox
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import Hill4Params, LinearParams
from curvis.core import AddTable, add_analysis
from curvis.data import Column, ColumnRole, Table
from curvis.ui.analyze_dialog import AnalyzeDialog
from curvis.ui.document_tab import NOT_INTERPOLATED, DocumentTab
from curvis.ui.main_window import MainWindow
from tests.ui.dialog_samples import grouped_document
from tests.ui.test_interaction_graph import settle_all


def test_section_is_closed_and_its_options_wait_for_the_first(qtbot: QtBot) -> None:
    dialog = AnalyzeDialog(grouped_document(), "t")
    qtbot.addWidget(dialog)
    dialog.set_analysis_type("hill_4pl")
    form = dialog.forms["hill_4pl"]
    assert not form.sections["interpolate"].expanded
    on, ci, extrapolate = (
        form.fields[p] for p in ("interpolate", "interpolation_ci", "extrapolate")
    )
    assert isinstance(on, QCheckBox)
    assert not on.isChecked() and not ci.isEnabled() and not extrapolate.isEnabled()
    on.setChecked(True)
    assert ci.isEnabled() and extrapolate.isEnabled()
    params = dialog.params()
    assert isinstance(params, Hill4Params)
    assert (params.interpolate, params.interpolation_ci, params.extrapolate) == (True, True, False)


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    tab = window.new_document()
    x = [1.0, 2, 3, 4, 5, 6, np.nan, np.nan]
    y = [3.02, 4.97, 7.01, 9.03, 10.98, 12.99, 8.0, 30.0]
    columns = [Column.new("Conc", ColumnRole.X, x), Column.new("OD", ColumnRole.Y, y)]
    tab.document.execute(AddTable(Table("ELISA", columns), 0))
    return tab


def fit(tab: DocumentTab, qtbot: QtBot, params: LinearParams) -> Analysis:
    table = tab.document.tables[0]
    analysis = Analysis("linear_regression", table.id, (table.columns[1].id,), params)
    tab.document.execute(add_analysis(tab.document, analysis))
    tab.results_panel.set_current(analysis.id)
    settle_all(qtbot, tab)
    return analysis


def test_write_to_the_table_and_undo(window: MainWindow, tab: DocumentTab, qtbot: QtBot) -> None:
    action = window.registry.action("analyze.write_interpolated")
    analysis = fit(tab, qtbot, LinearParams(interpolate=True))
    window._update_state()
    assert action.isEnabled()
    action.trigger()
    table = tab.document.tables[0]
    assert [c.name for c in table.columns] == ["Conc", "OD", "Interpolated X"]
    values = table.columns[-1].values
    assert values[6] == pytest.approx(3.5, abs=0.02)
    assert np.isnan(np.delete(values, 6)).all()
    settle_all(qtbot, tab)
    assert tab.analysis_engine is not None  # the new column does not disturb the fit
    assert tab.analysis_engine.results[analysis.id].interpolated[0].x[0] == values[6]
    tab.document.undo_stack.undo()
    assert [c.name for c in table.columns] == ["Conc", "OD"]


def test_write_needs_a_fit_that_interpolates(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    messages: list[str] = []
    tab.message.connect(messages.append)
    fit(tab, qtbot, LinearParams())
    window._update_state()
    assert not window.registry.action("analyze.write_interpolated").isEnabled()
    assert not tab.write_interpolated()
    assert messages == [f"{NOT_INTERPOLATED}."]
