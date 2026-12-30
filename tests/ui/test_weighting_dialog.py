"""Weighting and diagnostics in the Analyze dialog and the residual plot in the window
(step 9.4): Weighting and Fit the mean of each row in Advanced, the tests in a closed
Diagnostics section, fits saved with them opening unchanged, and Plot residuals."""

from __future__ import annotations

import dataclasses

import pytest
from PySide6.QtWidgets import QCheckBox, QComboBox
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import WEIGHTING_CHOICES, Hill4Params
from curvis.charts.builder import NOT_A_FIT
from curvis.charts.spec import ChartVariant
from curvis.core import AddTable, add_analysis
from curvis.ui.analyze_dialog import AnalyzeDialog, ParamsForm
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import MainWindow
from tests.ui.dialog_samples import grouped_document
from tests.ui.test_graph_panel import chart_of
from tests.ui.test_interaction_graph import settle_all
from tests.unit.charts_tables import dose_response_table

INTERPOLATE = ("interpolate", "interpolation_ci", "extrapolate", "dilution")
TESTS = ("runs_test", "replicates_test", "residual_normality")


@pytest.fixture
def dialog(qtbot: QtBot) -> AnalyzeDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    qtbot.addWidget(dialog)
    dialog.set_analysis_type("hill_4pl")
    return dialog


def form(dialog: AnalyzeDialog) -> ParamsForm:
    return dialog.forms["hill_4pl"]


def test_one_click_is_unweighted_with_no_diagnostics(dialog: AnalyzeDialog) -> None:
    params = dialog.params()
    assert isinstance(params, Hill4Params)
    assert (params.weighting, params.means) == ("none", False)
    assert not any(getattr(params, t) for t in TESTS)


def test_weighting_and_means_are_a_closed_section(dialog: AnalyzeDialog) -> None:
    hill = form(dialog)
    section = hill.weighting
    assert section is not None and not section.expanded
    assert section.toggle.text().replace("&", "") == "Weighting"
    combo = hill.fields["weighting"]
    assert isinstance(combo, QComboBox)
    assert [combo.itemData(i) for i in range(combo.count())] == [v for v, _ in WEIGHTING_CHOICES]
    assert combo.itemText(2) == "1/Y² (relative weighting)"
    combo.setCurrentIndex(combo.findData("1/sd2"))
    means = hill.fields["means"]
    assert isinstance(means, QCheckBox)
    means.setChecked(True)
    params = dialog.params()
    assert (params.weighting, params.means) == ("1/sd2", True)  # type: ignore[attr-defined]


def test_sections_come_last_in_order(dialog: AnalyzeDialog) -> None:
    hill = form(dialog)
    weighting, diagnostics = hill.weighting, hill.diagnostics
    assert weighting is not None and diagnostics is not None
    assert not diagnostics.expanded
    assert diagnostics.toggle.text().replace("&", "") == "Diagnostics"
    order = hill.focus_order()
    assert hill.advanced is not None
    assert order[-14:] == [
        weighting.toggle,
        hill.fields["weighting"],
        hill.fields["means"],
        hill.sections["interpolate"].toggle,
        *[hill.fields[p] for p in INTERPOLATE],
        diagnostics.toggle,
        *[hill.fields[t] for t in TESTS],
        hill.advanced.toggle,
        hill.fields["intervals"],
    ]
    dialog.show()
    assert hill.compare is not None
    y = [s.mapTo(hill, s.rect().topLeft()).y() for s in (hill.compare, weighting, diagnostics)]
    assert y == sorted(y)
    box = hill.fields["runs_test"]
    assert isinstance(box, QCheckBox)
    box.setChecked(True)
    assert dialog.params().runs_test  # type: ignore[attr-defined]


def test_saved_options_open_unchanged_with_diagnostics_open(qtbot: QtBot) -> None:
    doc = grouped_document()
    first = AnalyzeDialog(doc, "t")
    qtbot.addWidget(first)
    first.set_analysis_type("hill_4pl")
    params = dataclasses.replace(Hill4Params(), weighting="1/y2", means=True, replicates_test=True)
    stored = Analysis("hill_4pl", "t", first.checked_inputs(), params)
    dialog = AnalyzeDialog(doc, "t", analysis=stored)
    qtbot.addWidget(dialog)
    hill = form(dialog)
    assert hill.weighting is not None and hill.weighting.expanded
    assert hill.diagnostics is not None and hill.diagnostics.expanded
    assert dialog.analysis() == stored


# --- the window -------------------------------------------------------------------------


def t_test(tab: DocumentTab) -> Analysis:
    from curvis.analysis.base import get

    table = tab.document.tables[0]
    inputs = tuple(g.id for g in table.replicate_groups)
    return Analysis("t_test", table.id, inputs, get("t_test").default_params())


@pytest.fixture
def tab(window: MainWindow) -> DocumentTab:
    tab = window.new_document()
    tab.document.execute(AddTable(dose_response_table(), 0))
    return tab


def test_plot_residuals_of_the_fit_shown(
    window: MainWindow, tab: DocumentTab, qtbot: QtBot
) -> None:
    action = window.registry.action("analyze.residuals")
    table = tab.document.tables[0]
    tab.document.execute(add_analysis(tab.document, t_test(tab)))
    qtbot.waitUntil(lambda: tab.current_analysis_id is not None, timeout=5_000)
    window._update_state()
    assert not action.isEnabled()

    inputs = tuple(g.id for g in table.replicate_groups)
    params = Hill4Params(weighting="1/y2")
    fit = Analysis("hill_4pl", table.id, inputs, params)
    tab.document.execute(add_analysis(tab.document, fit))
    tab.results_panel.set_current(fit.id)
    qtbot.waitUntil(lambda: tab.current_analysis_id == fit.id, timeout=5_000)
    window._update_state()
    assert action.isEnabled()

    action.trigger()
    settle_all(qtbot, tab)
    (graph,) = tab.document.graphs
    assert graph.variant is ChartVariant.RESIDUALS and graph.analysis_id == fit.id
    chart = chart_of(tab)
    assert chart.legend_names() == ["Control", "Drug"]
    assert [len(series.px) for series, _item in chart._drawn.xy] == [27, 27]


def test_plot_residuals_needs_a_fit(tab: DocumentTab) -> None:
    messages: list[str] = []
    tab.message.connect(messages.append)
    other = t_test(tab)
    tab.document.execute(add_analysis(tab.document, other))
    assert not tab.plot_residuals(other.id)
    assert messages == [f"{NOT_A_FIT}."]
