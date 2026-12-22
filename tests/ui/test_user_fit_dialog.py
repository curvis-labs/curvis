"""User-defined fits in the Analyze dialog (step 9.2): the User-defined section with the
saved equations, New equation…, Edit…, rename, delete, export and import, and the
equation dialog itself."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from curvis.analysis.fit.user import (
    ParameterSetting,
    Rule,
    UserEquation,
    equation_from_text,
    read_fit_file,
)
from curvis.core import Document
from curvis.core.equation_commands import save_equation
from curvis.settings import Settings
from curvis.ui import equation_dialogs
from curvis.ui.analyze_dialog import AnalyzeDialog
from curvis.ui.equation_dialogs import EquationDialog
from curvis.ui.equation_library import EquationLibrary, Place
from tests.ui.dialog_samples import grouped_document

DECAY = UserEquation(
    "Decay",
    "Y = Plateau + (Y0 - Plateau)*e^(-K*X)",
    (
        ParameterSetting("Plateau", rule=Rule.Y_MIN),
        ParameterSetting("Y0", rule=Rule.Y_AT_X_MIN),
        ParameterSetting("K", value=0.3, lower=0.0),
    ),
)
LINE = UserEquation("Line", "Y = Slope*X")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))


@pytest.fixture
def doc() -> Document:
    document = grouped_document()
    document.execute(save_equation(document, DECAY))
    document.undo_stack.clear()
    return document


def library(doc: Document, settings: Settings) -> EquationLibrary:
    def store(equations: list[UserEquation]) -> None:
        settings.equations = equations

    return EquationLibrary(doc, lambda: settings.equations, store)


def open_dialog(qtbot: QtBot, doc: Document, settings: Settings, **kw: object) -> AnalyzeDialog:
    dialog = AnalyzeDialog(doc, "t", equations=library(doc, settings), **kw)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    dialog.set_analysis_type("user_fit")
    return dialog


def choose(dialog: AnalyzeDialog, name: str) -> None:
    item = next(
        i for i in dialog._analysis_items() if i.data(0, 0x0100) == "user_fit" and i.text(0) == name
    )
    dialog.analysis_list.setCurrentItem(item)


def answer(dialog: AnalyzeDialog, act: object) -> list[QDialog]:
    """Replace the dialogs ``dialog`` opens: ``act(sub)`` sets one up and returns whether
    it is accepted."""
    opened: list[QDialog] = []

    def run(sub: QDialog) -> int:
        opened.append(sub)
        return int(act(sub))  # type: ignore[operator]

    dialog.exec_dialog = run
    return opened


# --- the list ----------------------------------------------------------------------------


def test_saved_equations_are_listed_in_their_own_section(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    settings.equations = [LINE]
    dialog = open_dialog(qtbot, doc, settings)
    assert dialog.equation_rows() == [
        ("Decay", "this project"),
        ("Line", "all projects"),
    ]
    sections = [s.text(0) for s in dialog._sections()]
    assert sections[-1] == "User-defined"
    # The first saved equation is chosen, with its sketch and a sentence that names it.
    assert dialog.equation_key == f"project:{DECAY.id}"
    assert "Plateau" in dialog.equation.text()
    assert dialog.sketch.data is not None
    assert dialog.summary.text().startswith("Fits “Decay” to")
    assert dialog.ok_button.isEnabled()


def test_choosing_a_row_takes_a_copy_and_runs_it(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    settings.equations = [LINE]
    dialog = open_dialog(qtbot, doc, settings)
    choose(dialog, "Line")
    analysis = dialog.analysis()
    assert analysis.type == "user_fit"
    copy = equation_from_text(analysis.params.equation)  # type: ignore[attr-defined]
    assert copy == LINE
    assert analysis.title == "Line"


def test_the_filter_finds_equations_by_name(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    dialog = open_dialog(qtbot, doc, settings)
    dialog.filter_edit.setText("deca")
    shown = [i.text(0) for i in dialog._analysis_items() if not i.isHidden()]
    assert shown == ["Exponential decay", "Two-phase decay", "Decay"]


def test_without_saved_equations_there_is_only_the_new_button(
    qtbot: QtBot, settings: Settings
) -> None:
    doc = grouped_document()
    dialog = AnalyzeDialog(doc, "t", equations=library(doc, settings), recent=["user_fit"])
    qtbot.addWidget(dialog)
    assert "User-defined" not in [s.text(0) for s in dialog._sections()]
    assert dialog.analysis_type is not None and dialog.analysis_type.id != "user_fit"
    assert not dialog.new_equation_button.isHidden()
    assert dialog.edit_equation_button.isHidden()
    assert dialog.delete_equation_button.isHidden()


def test_edit_and_delete_show_only_for_a_user_defined_fit(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    dialog = open_dialog(qtbot, doc, settings)
    assert not dialog.edit_equation_button.isHidden()
    assert not dialog.delete_equation_button.isHidden()
    dialog.set_analysis_type("hill_4pl")
    assert dialog.edit_equation_button.isHidden()
    assert dialog.delete_equation_button.isHidden()
    assert not dialog.new_equation_button.isHidden()


def test_options_list_the_equation_parameters_with_their_starts(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    settings.equations = [LINE]
    dialog = open_dialog(qtbot, doc, settings)
    table = dialog.forms["user_fit"].parameter_table
    assert table is not None and not table.isHidden()
    assert table.rows() == [
        ["Plateau", "Smallest Y", "None"],
        ["Y0", "Y at smallest X", "None"],
        ["K", "0.3", "≥ 0"],
    ]
    choose(dialog, "Line")
    assert table.rows() == [["Slope", "1", "None"]]


def test_new_equation_shows_only_beside_curve_fits(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    from curvis.analysis.base import Family

    dialog = open_dialog(qtbot, doc, settings)
    others = [f for f in dialog.types if f is not Family.FIT]
    assert others
    for family in others:
        dialog.set_family(family)
        assert dialog.new_equation_button.isHidden(), family
        assert dialog.edit_equation_button.isHidden()
    dialog.set_family(Family.FIT)
    assert not dialog.new_equation_button.isHidden()


def test_constants_opens_the_constants_dialog_and_reads_the_equation_again(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    constants = {"Offset": 2.0}

    def manage() -> dict[str, float]:
        constants["Kd"] = 5.0
        return dict(constants)

    dialog = open_dialog(qtbot, doc, settings, constants=constants, manage_constants=manage)

    def act(sub: QDialog) -> bool:
        assert isinstance(sub, EquationDialog)
        assert not sub.constants_button.isHidden()
        sub.equation_edit.setPlainText("Y = Top*X/(Kd + X)")
        assert sub.parameter_names() == ("Top", "Kd")
        sub.constants_button.click()
        assert sub.parameter_names() == ("Top",)
        assert "Kd = 5" in sub.names.text()
        sub.name_edit.setText("Binding")
        return True

    answer(dialog, act)
    assert dialog.new_equation()
    assert dialog.constants["Kd"] == 5.0


def test_without_a_way_to_manage_constants_there_is_no_button(qtbot: QtBot) -> None:
    assert make_equation_dialog(qtbot).constants_button.isHidden()


def test_the_sketch_uses_the_rules_on_the_data(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    dialog = open_dialog(qtbot, doc, settings)
    data = dialog.sketch.data
    assert data is not None
    # Control replicates at the smallest dose are 10.4, 10.8 and 11.2: Y0 is their mean.
    assert data.y[0] == pytest.approx(10.8, rel=1e-3)
    assert data.x[0] == pytest.approx(0.01)
    assert data.x[-1] == pytest.approx(30.0)


# --- New, Edit, rename, delete -----------------------------------------------------------


def test_new_equation_is_saved_in_the_project_and_chosen(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    dialog = open_dialog(qtbot, doc, settings)

    def fill(sub: QDialog) -> bool:
        assert isinstance(sub, EquationDialog)
        sub.name_edit.setText("Hyperbola")
        sub.equation_edit.setPlainText("Y = Bmax*X/(Kd + X)")
        assert sub.parameter_names() == ("Bmax", "Kd")
        sub.select_parameter("Bmax")
        sub.parameter.rule_combo.setCurrentIndex(sub.parameter.rule_combo.findData("y_max"))
        sub.select_parameter("Kd")
        sub.parameter.value_edit.setText("2")
        sub.parameter.lower_edit.setText("0")
        assert sub.skeleton.ok_button is not None and sub.skeleton.ok_button.isEnabled()
        return True

    answer(dialog, fill)
    dialog.new_equation_button.click()
    saved = doc.equations[-1]
    assert saved.name == "Hyperbola"
    assert saved.parameters == (
        ParameterSetting("Bmax", rule=Rule.Y_MAX),
        ParameterSetting("Kd", value=2.0, lower=0.0),
    )
    assert dialog.equation_key == f"project:{saved.id}"
    assert dialog.analysis_list.currentItem().text(0) == "Hyperbola"  # type: ignore[union-attr]
    assert dialog.ok_button.isEnabled()
    doc.undo()
    assert doc.equations == [DECAY]


def test_edit_can_move_an_equation_to_all_projects(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    dialog = open_dialog(qtbot, doc, settings)

    def move(sub: QDialog) -> bool:
        assert isinstance(sub, EquationDialog)
        assert sub.windowTitle() == "Edit equation"
        sub.settings.setChecked(True)
        return True

    answer(dialog, move)
    assert dialog.edit_equation()
    assert doc.equations == []
    assert [e.name for e in settings.equations] == ["Decay"]
    assert dialog.equation_rows()[0] == ("Decay", "all projects")


def test_edit_renames_and_delete_removes(qtbot: QtBot, doc: Document, settings: Settings) -> None:
    dialog = open_dialog(qtbot, doc, settings)

    def rename(sub: QDialog) -> bool:
        assert isinstance(sub, EquationDialog)
        sub.name_edit.setText("My decay")
        return True

    answer(dialog, rename)
    dialog.edit_equation_button.click()
    assert doc.equations[0].name == "My decay"
    assert doc.equations[0].id == DECAY.id
    assert dialog.equation_rows() == [("My decay", "this project")]

    opened = answer(dialog, lambda _sub: True)
    dialog.delete_equation_button.click()
    assert opened[0].windowTitle() == "Delete equation"
    assert doc.equations == []
    # The last equation is gone: the list moves on to a built-in fit.
    assert "User-defined" not in [s.text(0) for s in dialog._sections()]
    assert dialog.analysis_type is not None and dialog.analysis_type.id != "user_fit"
    doc.undo()
    assert doc.equations[0].name == "My decay"


def test_a_name_in_use_cannot_be_given_by_editing(qtbot: QtBot) -> None:
    dialog = EquationDialog(DECAY, {}, {Place.PROJECT: ["Decay", "Line"]})
    qtbot.addWidget(dialog)
    dialog.name_edit.setText(" line ")
    assert dialog.skeleton.feedback.text() == "There is already an equation called “Line”."


# --- export and import -------------------------------------------------------------------


def test_export_and_import_a_cvfit_file(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "decay.cvfit"
    dialog = make_equation_dialog(qtbot, DECAY)
    monkeypatch.setattr(equation_dialogs, "ask_export_path", lambda *_a: path)
    assert dialog.export_equation()
    assert dialog.skeleton.feedback.text() == "Exported to decay.cvfit."
    assert read_fit_file(path.read_text("utf-8"))[0].parameters == DECAY.parameters

    new = make_equation_dialog(qtbot)
    monkeypatch.setattr(equation_dialogs, "ask_import_path", lambda *_a: path)
    assert new.import_equation()
    assert new.name == "Decay"
    assert new.parameter_names() == ("Plateau", "Y0", "K")
    imported = new.equation()
    assert imported.parameters == DECAY.parameters
    assert imported.id != DECAY.id
    assert new.skeleton.feedback.text().startswith("An equation called “Decay”")


def test_import_picks_one_of_several(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curvis.analysis.fit.user import fit_file_content
    from curvis.ui.equation_dialogs import PickEquationDialog

    path = tmp_path / "lab.cvfit"
    path.write_text(fit_file_content([DECAY, LINE]), "utf-8")
    dialog = make_equation_dialog(qtbot)
    monkeypatch.setattr(equation_dialogs, "ask_import_path", lambda *_a: path)

    def pick(sub: QDialog) -> int:
        assert isinstance(sub, PickEquationDialog)
        sub.list.setCurrentRow(1)
        return 1

    dialog.exec_dialog = pick
    assert dialog.import_equation()
    assert dialog.name == "Line"
    assert dialog.equation_edit.text() == "Y = Slope*X"


def test_a_bad_file_is_refused_with_a_reason(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "styles.cvfit"
    path.write_text('{"format": "curvis-style"}', "utf-8")
    dialog = make_equation_dialog(qtbot)
    monkeypatch.setattr(equation_dialogs, "ask_import_path", lambda *_a: path)
    assert not dialog.import_equation()
    assert dialog.skeleton.feedback.text() == (
        "'styles.cvfit' could not be imported. The file is not a Curvis equation file."
    )


# --- editing an analysis -----------------------------------------------------------------


def test_an_analysis_keeps_its_own_copy(qtbot: QtBot, doc: Document, settings: Settings) -> None:
    dialog = open_dialog(qtbot, doc, settings)
    analysis = dialog.analysis()
    # The saved equation changes afterwards: the analysis still has the old one.
    doc.execute(save_equation(doc, replace(DECAY, equation="Y = Plateau + Y0*e^(-K*X)")))
    edit = AnalyzeDialog(doc, "t", analysis=analysis, equations=library(doc, settings))
    qtbot.addWidget(edit)
    assert edit.equation_rows() == [
        ("Decay", "this project"),
        ("Decay", "this analysis"),
    ]
    assert edit.analysis().params == analysis.params
    panel = edit.equation_panel
    assert panel is not None
    assert panel.place.text() == "This analysis' own copy: it is not saved as an equation."
    edit.set_analysis_type("user_fit")
    assert not edit.edit_equation_button.isHidden()
    assert edit.delete_equation_button.isHidden()


def test_an_analysis_made_from_a_saved_equation_opens_on_it(
    qtbot: QtBot, doc: Document, settings: Settings
) -> None:
    analysis = open_dialog(qtbot, doc, settings).analysis()
    edit = AnalyzeDialog(doc, "t", analysis=analysis, equations=library(doc, settings))
    qtbot.addWidget(edit)
    assert edit.equation_key == f"project:{DECAY.id}"
    assert len(edit.equation_rows()) == 1


# --- the equation dialog -----------------------------------------------------------------


def make_equation_dialog(qtbot: QtBot, equation: UserEquation | None = None) -> EquationDialog:
    dialog = EquationDialog(equation, {"Offset": 2.0}, {Place.PROJECT: ["Decay"]})
    qtbot.addWidget(dialog)
    return dialog


@pytest.mark.parametrize(
    ("text", "message", "span"),
    [
        ("Y = a + b", "The equation does not use X: write how Y depends on X", (3, 9)),
        ("Y = a*X + [Dose]", "An equation cannot use columns", (10, 16)),
        ("Y = a*X +", "", None),
        ("Y = 2*X", "The equation has no parameter to fit", (3, 7)),
    ],
)
def test_a_problem_is_said_and_underlined(
    qtbot: QtBot, text: str, message: str, span: tuple[int, int] | None
) -> None:
    dialog = make_equation_dialog(qtbot)
    dialog.show()
    dialog.name_edit.setText("Mine")
    dialog.equation_edit.setPlainText(text)
    error = dialog.equation_error.text()
    assert "(at character" in error
    assert error.startswith(message)
    if span is not None:
        assert dialog.equation_edit.highlighter.error_span == span
    assert dialog.skeleton.ok_button is not None
    assert not dialog.skeleton.ok_button.isEnabled()
    assert dialog.skeleton.reason_shown()


def test_names_say_which_are_parameters_and_which_are_constants(qtbot: QtBot) -> None:
    dialog = make_equation_dialog(qtbot)
    dialog.equation_edit.setPlainText("A*e^(-X/c) + Offset + B")
    assert dialog.parameter_names() == ("A", "B")
    assert dialog.names.text() == (
        "Parameters: A, B. Constants: e = 2.71828, c = 2.99792e+08, Offset = 2."
    )


def test_settings_problems_and_replacing(qtbot: QtBot) -> None:
    dialog = make_equation_dialog(qtbot)
    ok = dialog.skeleton.ok_button
    assert ok is not None
    assert dialog.skeleton.feedback.text() == "Enter a name for the equation."
    dialog.name_edit.setText("decay")
    dialog.equation_edit.setPlainText("Y = a*X")
    assert ok.text() == "Replace"
    assert "Saving replaces it" in dialog.skeleton.feedback.text()
    dialog.name_edit.setText("New one")
    dialog.parameter.lower_edit.setText("5")
    assert dialog.skeleton.feedback.text() == "The initial value of a is outside its limits."
    dialog.parameter.fixed_check.setChecked(True)
    assert dialog.skeleton.feedback.text() == "Leave at least one parameter free to fit."
    dialog.equation_edit.setPlainText("Y = a*X + b")
    assert ok.isEnabled()
    equation = dialog.equation()
    assert equation.parameters[0] == ParameterSetting("a", value=1.0, fixed=1.0, lower=5.0)
    assert equation.parameters[1] == ParameterSetting("b")


def test_a_rule_reads_its_factor(qtbot: QtBot) -> None:
    dialog = make_equation_dialog(qtbot, DECAY)
    dialog.select_parameter("K")
    assert dialog.parameter.value_label.text() == "&Value"
    combo = dialog.parameter.rule_combo
    combo.setCurrentIndex(combo.findData("x_mid"))
    assert dialog.parameter.value_label.text() == "Ti&mes"
    dialog.parameter.value_edit.setText("0,5")
    setting = dialog.equation().parameters[2]
    assert setting.rule is Rule.X_MID
    assert setting.factor == 0.5
    assert dialog.table.item(2, 1).text() == "0.5 × middle X"  # type: ignore[union-attr]
    assert math.isinf(setting.upper)


def test_editing_keeps_the_id_and_its_own_name_is_not_a_clash(qtbot: QtBot) -> None:
    dialog = make_equation_dialog(qtbot, DECAY)
    assert dialog.skeleton.ok_button is not None
    assert dialog.skeleton.ok_button.text() == "Save"
    assert dialog.equation().id == DECAY.id
    assert dialog.equation() == DECAY


def test_the_equation_is_previewed_as_typeset(qtbot: QtBot) -> None:
    dialog = make_equation_dialog(qtbot)
    dialog.show()
    dialog.equation_edit.setPlainText("Y = A*X^2 - B_1")
    assert dialog.preview.text() == "Y = A&nbsp;·&nbsp;X<sup>2</sup> − B<sub>1</sub>"
    assert dialog.preview.isVisible()
    dialog.equation_edit.setPlainText("Y = A*X^")
    assert dialog.preview.text() == ""
    assert not dialog.preview.isVisible()


def test_lines_that_appear_while_typing_do_not_squeeze_the_parameters(
    qtbot: QtBot, qapp: object
) -> None:
    """A new dialog opens without the preview, error and names lines; when they appear
    the dialog grows, so the parameter table and its fields never overlap. A larger
    font (as on Windows) makes the lines taller."""
    from PySide6.QtWidgets import QApplication

    font = QApplication.font()
    bigger = QFont(font)
    bigger.setPointSizeF(font.pointSizeF() * 1.4)
    QApplication.setFont(bigger)
    try:
        check_no_overlap(qtbot, qapp)
    finally:
        QApplication.setFont(font)


def check_no_overlap(qtbot: QtBot, qapp: object) -> None:
    dialog = make_equation_dialog(qtbot)
    dialog.show()
    qtbot.waitExposed(dialog)
    for text in ("Y = K + X/(X - Fd) + ", "Y = K + X/(X - Fd) + A*e^(-X/c) + Offset*B_long_name"):
        dialog.equation_edit.setPlainText(text)
        for _ in range(3):
            qapp.processEvents()  # type: ignore[attr-defined]
        layout = dialog.layout()
        assert layout is not None
        assert dialog.height() >= layout.totalMinimumSize().height()
        table = dialog.table.geometry()
        editor = dialog.parameter.geometry()
        assert table.bottom() < editor.top()
        assert dialog.preview.geometry().bottom() < dialog.names.geometry().top() or not (
            dialog.names.isVisible()
        )
