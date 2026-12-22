"""Sharing parameters and comparing fits in the Analyze dialog (step 9.3): the *Share*
column of the parameter table, the collapsed *Compare fits* section, and fits saved with
them opening unchanged."""

from __future__ import annotations

import dataclasses

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox
from pytestqt.qtbot import QtBot

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import Hill4Params, LinearParams
from curvis.analysis.fit.global_results import NEEDS_SERIES
from curvis.ui.analyze_dialog import AnalyzeDialog, ParamsForm
from curvis.ui.analyze_options import SHARE, FixedTable, ParameterTable
from tests.ui.dialog_samples import grouped_document


@pytest.fixture
def dialog(qtbot: QtBot) -> AnalyzeDialog:
    dialog = AnalyzeDialog(grouped_document(), "t")
    qtbot.addWidget(dialog)
    dialog.set_analysis_type("hill_4pl")
    return dialog


def form(dialog: AnalyzeDialog, type_id: str = "hill_4pl") -> ParamsForm:
    return dialog.forms[type_id]


def fixed(dialog: AnalyzeDialog) -> FixedTable:
    table = form(dialog).fixed
    assert table is not None
    return table


def compare_combo(dialog: AnalyzeDialog, type_id: str = "hill_4pl") -> QComboBox:
    combo = form(dialog, type_id).fields["compare"]
    assert isinstance(combo, QComboBox)
    return combo


def choose(combo: QComboBox, value: str) -> None:
    index = combo.findData(value)
    assert index >= 0, value
    combo.setCurrentIndex(index)


# --- Share ---------------------------------------------------------------------------------


def test_the_fix_table_has_a_share_box_per_parameter(dialog: AnalyzeDialog) -> None:
    table = fixed(dialog)
    assert table.horizontalHeaderItem(SHARE).text() == "Share"  # type: ignore[union-attr]
    assert not any(table.is_shared(n) for n in table.names)
    table.set_shared("hill_slope", True)
    table.set_shared("top", True)
    params = dialog.params()
    assert isinstance(params, Hill4Params)
    assert params.shared == "top, hill_slope"  # in the model's order


def test_a_fixed_parameter_cannot_be_shared(dialog: AnalyzeDialog) -> None:
    table = fixed(dialog)
    table.set_shared("top", True)
    table.set_fixed("top", True)
    assert not table.is_shared("top")
    item = table.item(table.names.index("top"), SHARE)
    assert item is not None and not item.flags() & Qt.ItemFlag.ItemIsUserCheckable
    table.set_shared("top", True)  # refused, as a click would be
    assert not table.is_shared("top")
    assert dialog.params().shared == ""  # type: ignore[attr-defined]
    table.set_fixed("top", False)
    table.set_shared("top", True)
    assert dialog.params().shared == "top"  # type: ignore[attr-defined]


def test_fits_without_fix_have_a_share_column(dialog: AnalyzeDialog) -> None:
    dialog.set_analysis_type("linear_regression")
    table = form(dialog, "linear_regression").parameter_table
    assert isinstance(table, ParameterTable) and table.share
    assert table.horizontalHeaderItem(0).text() == "Share"  # type: ignore[union-attr]
    assert table.rows() == [["Y-intercept"], ["Slope"]]
    table.set_shared("b1", True)
    params = dialog.params()
    assert isinstance(params, LinearParams) and params.shared == "b1"


def test_a_polynomial_keeps_what_is_shared_when_its_degree_changes(
    dialog: AnalyzeDialog,
) -> None:
    dialog.set_analysis_type("polynomial_regression")
    poly = form(dialog, "polynomial_regression")
    table = poly.parameter_table
    assert table is not None
    poly.fields["degree"].setValue(3)  # type: ignore[attr-defined]
    assert table.names == ["b0", "b1", "b2", "b3"]
    combo = compare_combo(dialog, "polynomial_regression")
    assert "b3" in [combo.itemData(i) for i in range(combo.count())]
    table.set_shared("b3", True)
    poly.fields["degree"].setValue(2)  # type: ignore[attr-defined]
    assert table.names == ["b0", "b1", "b2"]
    assert "b3" not in [combo.itemData(i) for i in range(combo.count())]
    assert dialog.params().shared == ""  # type: ignore[attr-defined]
    poly.fields["degree"].setValue(3)  # type: ignore[attr-defined]
    assert table.is_shared("b3")
    assert dialog.params().shared == "b3"  # type: ignore[attr-defined]


def test_sharing_needs_two_series(dialog: AnalyzeDialog) -> None:
    inputs = dialog.checked_inputs()
    assert len(inputs) >= 2
    fixed(dialog).set_shared("top", True)
    assert dialog.ok_button.isEnabled()
    dialog.set_checked(inputs[:1])
    assert not dialog.ok_button.isEnabled()
    assert dialog.skeleton.feedback.text() == NEEDS_SERIES
    dialog.set_checked(inputs)
    assert dialog.ok_button.isEnabled()


# --- Compare ----------------------------------------------------------------------------


def test_compare_is_a_closed_section_under_the_parameters(dialog: AnalyzeDialog) -> None:
    hill = form(dialog)
    assert hill.compare is not None and not hill.compare.expanded
    dialog.show()
    table = fixed(dialog)
    assert (
        hill.compare.mapTo(hill, hill.compare.rect().topLeft()).y()
        > table.mapTo(hill, table.rect().topLeft()).y()
    )
    order = hill.focus_order()
    start = order.index(table)
    assert order[start : start + 4] == [
        table,
        hill.compare.toggle,
        hill.fields["compare"],
        hill.fields["compare_method"],
    ]  # then Diagnostics and Advanced (step 9.4)


def test_compare_asks_about_each_parameter_or_one_curve(dialog: AnalyzeDialog) -> None:
    combo = compare_combo(dialog)
    texts = [combo.itemText(i) for i in range(combo.count())]
    assert texts == [
        "None",
        "Is Bottom different between the series?",
        "Is Top different between the series?",
        "Is LogEC50 different between the series?",
        "Is Hill slope different between the series?",
        "Does one curve fit all the series?",
    ]
    method = form(dialog).fields["compare_method"]
    assert not method.isEnabled()  # nothing to compare yet
    choose(combo, "log_ec50")
    assert method.isEnabled()
    params = dialog.params()
    assert isinstance(params, Hill4Params)
    assert (params.compare, params.compare_method) == ("log_ec50", "f_test")
    choose(method, "aicc")  # type: ignore[arg-type]
    choose(combo, "all")
    params = dialog.params()
    assert (params.compare, params.compare_method) == ("all", "aicc")  # type: ignore[attr-defined]


def test_comparing_a_fixed_parameter_is_explained(dialog: AnalyzeDialog) -> None:
    fixed(dialog).set_fixed("top", True)
    choose(compare_combo(dialog), "top")
    assert not dialog.ok_button.isEnabled()
    assert "Top is fixed" in dialog.skeleton.feedback.text()


def test_a_saved_comparison_opens_unchanged_with_compare_open(qtbot: QtBot) -> None:
    doc = grouped_document()
    first = AnalyzeDialog(doc, "t")
    qtbot.addWidget(first)
    first.set_analysis_type("hill_4pl")
    inputs = first.checked_inputs()
    params = dataclasses.replace(
        Hill4Params(), shared="bottom, top", compare="log_ec50", compare_method="aicc"
    )
    stored = Analysis("hill_4pl", "t", inputs, params)
    dialog = AnalyzeDialog(doc, "t", analysis=stored)
    qtbot.addWidget(dialog)
    hill = form(dialog)
    assert hill.compare is not None and hill.compare.expanded
    assert compare_combo(dialog).currentData() == "log_ec50"
    table = fixed(dialog)
    assert [n for n in table.names if table.is_shared(n)] == ["bottom", "top"]
    assert dialog.ok_button.isEnabled()
    assert dialog.analysis() == stored  # nothing rewritten until a field changes


def test_a_user_defined_fit_can_share(qtbot: QtBot) -> None:
    from curvis.analysis.fit.user import UserEquation, equation_to_text
    from curvis.analysis.fit.user_analysis import UserFitParams

    doc = grouped_document()
    first = AnalyzeDialog(doc, "t")
    qtbot.addWidget(first)
    first.set_analysis_type("hill_4pl")
    equation = equation_to_text(UserEquation("Decay", "Y = A*exp(-k*X) + C"))
    params = UserFitParams(equation=equation, shared="C", compare="k")
    stored = Analysis("user_fit", "t", first.checked_inputs(), params)
    dialog = AnalyzeDialog(doc, "t", analysis=stored)
    qtbot.addWidget(dialog)
    table = form(dialog, "user_fit").parameter_table
    assert table is not None and table.share
    assert table.names == ["A", "k", "C"] and table.is_shared("C")
    assert compare_combo(dialog, "user_fit").currentData() == "k"
    assert dialog.analysis() == stored
