"""Saving, renaming, editing, deleting and importing a project's equations."""

import pytest

from curvis.analysis.fit.user import MAX_EQUATIONS, ParameterSetting, UserEquation
from curvis.core.commands import CommandError
from curvis.core.document import Document
from curvis.core.equation_commands import (
    add_equations,
    remove_equation,
    rename_equation,
    save_equation,
)

LINE = UserEquation("Line", "Y = a + b*X")


def test_save_rename_edit_and_delete_are_undoable_and_logged() -> None:
    doc = Document()
    doc.execute(save_equation(doc, UserEquation("  Straight   line ", "Y = a + b*X")))
    assert [e.name for e in doc.equations] == ["Straight line"]
    saved = doc.equations[0]

    doc.execute(rename_equation(doc, saved.id, "Line"))
    edited = UserEquation("Line", "Y = a + b*X^2", (ParameterSetting("a", value=2.0),), saved.id)
    doc.execute(save_equation(doc, edited))
    assert doc.equations == [edited]
    doc.execute(remove_equation(doc, saved.id))
    assert doc.equations == []

    assert [e.summary for e in doc.change_log] == [
        "Save equation 'Straight line'",
        "Rename equation 'Straight line' to 'Line'",
        "Edit equation 'Line'",
        "Delete equation 'Line'",
    ]
    doc.undo()
    assert doc.equations == [edited]
    doc.undo()
    assert doc.equations[0].equation == "Y = a + b*X"
    doc.undo()
    doc.undo()
    assert doc.equations == []
    doc.redo()
    assert doc.equations[0].name == "Straight line"


def test_saving_under_a_taken_name_replaces_that_equation() -> None:
    doc = Document()
    doc.execute(save_equation(doc, LINE))
    doc.execute(save_equation(doc, UserEquation("line", "Y = a*X")))
    assert len(doc.equations) == 1
    assert doc.equations[0].id == LINE.id
    assert doc.equations[0].equation == "Y = a*X"
    assert doc.change_log.entries[-1].summary == "Replace equation 'line'"


def test_names_are_checked() -> None:
    doc = Document()
    with pytest.raises(CommandError, match="Enter a name"):
        save_equation(doc, UserEquation("  ", "Y = a*X"))
    with pytest.raises(CommandError, match="at most 60"):
        save_equation(doc, UserEquation("x" * 61, "Y = a*X"))
    doc.execute(save_equation(doc, LINE))
    other = UserEquation("Other", "Y = a*X")
    doc.execute(save_equation(doc, other))
    with pytest.raises(CommandError, match="already an equation called 'Line'"):
        rename_equation(doc, other.id, "LINE")
    with pytest.raises(CommandError, match="already an equation called 'Line'"):
        save_equation(doc, UserEquation("line", "Y = a*X", id=other.id))
    with pytest.raises(CommandError, match="no such equation"):
        remove_equation(doc, "missing")


def test_import_adds_all_in_one_step_and_replaces_by_name() -> None:
    doc = Document()
    doc.execute(save_equation(doc, LINE))
    doc.execute(
        add_equations(
            doc, [UserEquation("LINE", "Y = a*X"), UserEquation("Decay", "Y = a*e^(-k*X)")]
        )
    )
    assert [e.name for e in doc.equations] == ["LINE", "Decay"]
    assert doc.equations[0].id == LINE.id
    assert doc.change_log.entries[-1].summary == "Import 2 equations"
    doc.undo()
    assert doc.equations == [LINE]


def test_a_project_keeps_at_most_100_equations() -> None:
    doc = Document()
    doc.equations = [UserEquation(f"E{i}", "Y = a*X") for i in range(MAX_EQUATIONS)]
    with pytest.raises(CommandError, match="at most 100"):
        doc.execute(save_equation(doc, UserEquation("One more", "Y = a*X")))
    with pytest.raises(CommandError, match="at most 100"):
        add_equations(doc, [UserEquation("One more", "Y = a*X")])
    assert len(doc.equations) == MAX_EQUATIONS
