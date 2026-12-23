"""Constants that take their value from the results (step 10.4c): what uses them follows, in
order and at full precision; circles are refused; a value that is gone is an error."""

# ruff: noqa: F811 (fixtures of another module)

import math
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from curvis.analysis.anchored import ValueRef, ref_at, sections
from curvis.analysis.base import Analysis, get
from curvis.analysis.descriptive import DescriptiveParams
from curvis.analysis.fit.user import UserEquation, equation_to_text
from curvis.analysis.fit.user_analysis import UserFitParams
from curvis.compute import Scheduler
from curvis.compute.analysis_engine import AnalysisEngine
from curvis.compute.calc_engine import CalcEngine
from curvis.compute.linked_constants import NoValueError
from curvis.core import (
    AddConstant,
    AddTable,
    Calculation,
    CommandError,
    Document,
    EditConstant,
    ProjectConstant,
    RemoveConstant,
    RemoveTable,
    RenameColumn,
    SetCellValue,
    add_analysis,
    add_calculation,
    constant_node,
    edit_analysis,
    remove_analysis,
)
from curvis.data import Column, Pairing, Table
from curvis.formula import resolve_constants
from curvis.io.project import load, save
from curvis.io.recovery import snapshot
from tests.unit.test_analysis_engine import Lab, scheduler  # noqa: F401


@pytest.fixture
def lab(scheduler: Scheduler) -> Iterator[Lab]:
    harness = Lab(scheduler)
    harness.doc.undo()  # without the group: a1, a2 and b on their own
    yield harness
    harness.engine.close()
    harness.calc.close()


def mean_ref(lab: Lab, analysis: Analysis, row: int = 0) -> ValueRef:
    """The link to the mean of a series in descriptive statistics."""
    names = lab.doc.names_in(analysis.id)
    assert names is not None
    result = lab.result(analysis)
    found = [
        ref_at(analysis.id, result, names, s, row, c)
        for s, section in enumerate(sections(result))
        for c in range(section.first, section.first + len(section.columns))
        if section.columns[c - section.first].label == "Mean"
    ]
    assert found and found[0] is not None
    return found[0]


def follow(lab: Lab, name: str, ref: ValueRef, unit: str = "") -> ProjectConstant:
    constant = ProjectConstant(name, 0.0, unit, link=ref)
    lab.doc.execute(AddConstant(constant))
    lab.settle()
    return constant


def calculate(lab: Lab, formula: str, source: str = "b") -> str:
    """Add a calculated column; its id."""
    lab.doc.execute(add_calculation(lab.doc, Calculation("T", formula, Pairing((source,)))))
    lab.settle()
    return lab.doc.calculations[-1].columns[0].column_id


def values(lab: Lab, column_id: str) -> list[float]:
    return [float(v) for v in lab.doc.table("T").column(column_id).values]


def test_a_chain_is_recalculated_in_order(lab: Lab) -> None:
    first = lab.add(("a1",))
    follow(lab, "m", mean_ref(lab, first))
    column = calculate(lab, "{A} * m")
    assert values(lab, column) == [20, 40, 60]  # the mean of 1, 2, 3 is 2
    second = lab.add((column,))
    follow(lab, "m2", mean_ref(lab, second))
    last = calculate(lab, "{A} + m2")
    assert values(lab, last) == [50, 60, 70]
    finished: list[str] = []
    lab.calc.recalculator.node_finished.connect(lambda node, _r: finished.append(node))
    lab.doc.execute(SetCellValue("T", "a1", 0, 4.0))  # the mean is now 3
    lab.settle()
    assert values(lab, column) == [30, 60, 90]
    assert values(lab, last) == [70, 80, 90]
    assert finished == [first.id, column, second.id, last]  # each once
    lab.doc.undo()
    lab.settle()
    assert values(lab, last) == [50, 60, 70]


def test_it_is_used_at_full_precision(lab: Lab) -> None:
    lab.doc.execute(SetCellValue("T", "a1", 0, math.pi))
    analysis = lab.add(("a1",))
    follow(lab, "m", mean_ref(lab, analysis))
    exact = float(np.mean(lab.doc.table("T").column("a1").values))
    linked = calculate(lab, "{A} * m + 1/m")
    lab.doc.execute(AddConstant(ProjectConstant("typed", exact)))
    typed = calculate(lab, "{A} * typed + 1/typed")
    assert values(lab, linked) == values(lab, typed)


def user_fit(equation: str, *names: str) -> Analysis:
    built = UserEquation("Line", equation)
    parsed = built.parse(names)
    settings = tuple(built.settings(parsed))
    return Analysis(
        "user_fit",
        "T",
        ("b",),
        UserFitParams(equation=equation_to_text(replace(built, parameters=settings))),
    )


def test_a_user_defined_fit_uses_it(lab: Lab) -> None:
    analysis = lab.add(("a1",))
    follow(lab, "m", mean_ref(lab, analysis))  # 2
    fit = user_fit("m*slope*X", "m")
    lab.doc.execute(add_analysis(lab.doc, fit))
    lab.settle()

    def slope() -> float:
        cells = [r for t in lab.result(fit).tables for r in t.rows if r[0] == "slope"]
        return float(cells[0][1])  # type: ignore[arg-type]

    assert slope() == pytest.approx(5, rel=1e-6)
    lab.doc.execute(SetCellValue("T", "a1", 0, 7.0))  # 4
    lab.settle()
    assert slope() == pytest.approx(2.5, rel=1e-6)
    lab.doc.execute(remove_analysis(lab.doc, analysis.id))
    lab.settle()
    assert "The constant 'm' has no value" in lab.engine.errors[fit.id]
    lab.doc.undo()
    lab.settle()
    assert slope() == pytest.approx(2.5, rel=1e-6)


def test_a_value_that_is_gone_is_an_error_and_never_an_old_number(lab: Lab) -> None:
    analysis = lab.add(("a1",))
    follow(lab, "m", mean_ref(lab, analysis))
    lab.calc.global_constants = lambda: [ProjectConstant("m", 99.0)]  # does not step in
    column = calculate(lab, "{A} * m")
    other = calculate(lab, "{A} + 1")

    def gone(reason: str) -> None:
        lab.settle()
        assert all(math.isnan(v) for v in values(lab, column))
        assert "The constant 'm' has no value" in lab.calc.errors[column]
        assert reason in lab.calc.errors[column]
        assert values(lab, other) == [11, 21, 31]
        lab.doc.undo()
        lab.settle()
        assert values(lab, column) == [20, 40, 60]
        assert column not in lab.calc.errors

    lab.doc.execute(remove_analysis(lab.doc, analysis.id))
    gone("was deleted")
    lab.doc.execute(edit_analysis(lab.doc, replace(analysis, inputs=("b",))))
    gone("not in the results")
    lab.doc.execute(edit_analysis(lab.doc, replace(analysis, inputs=("nothing",))))
    gone("has no results")
    # A formula written while there is no value says the same.
    lab.doc.execute(remove_analysis(lab.doc, analysis.id))
    late = calculate(lab, "{A} - m")
    assert "The constant 'm' has no value" in lab.calc.errors[late]


def test_closing_the_table_of_its_analysis(lab: Lab) -> None:
    other = Table("O", [Column.new("y", "Y", [4, 6], id="y")], id="O")
    lab.doc.execute(AddTable(other))
    analysis = Analysis("descriptive_statistics", "O", ("y",), DescriptiveParams())
    lab.doc.execute(add_analysis(lab.doc, analysis))
    lab.settle()
    follow(lab, "m", mean_ref(lab, analysis))
    column = calculate(lab, "{A} * m")
    assert values(lab, column) == [50, 100, 150]
    lab.doc.execute(RemoveTable("O"))
    lab.settle()
    assert "was deleted" in lab.calc.errors[column]
    lab.doc.undo()
    lab.settle()
    assert values(lab, column) == [50, 100, 150]


def test_renaming_the_column_keeps_the_link(lab: Lab) -> None:
    analysis = lab.add(("a1",))
    follow(lab, "m", mean_ref(lab, analysis))
    column = calculate(lab, "{A} * m")
    lab.doc.execute(RenameColumn("T", "a1", "Control"))
    lab.settle()
    assert values(lab, column) == [20, 40, 60]


def test_a_circle_is_told_beforehand(lab: Lab) -> None:
    analysis = lab.add(("a1",))
    follow(lab, "m", mean_ref(lab, analysis))
    column = calculate(lab, "{A} * m")
    on_it = lab.add((column,))
    problem = lab.calc.link_problem("m", on_it.id)
    assert problem == (
        "This value depends on the constant itself: m → b_calc → Descriptive statistics → m. "
        "Choose another value."
    )
    assert lab.calc.link_problem("other", on_it.id) is None
    fit = user_fit("k*X")
    lab.doc.execute(add_analysis(lab.doc, fit))
    lab.settle()
    assert "The equation of Line uses the name k." in (lab.calc.link_problem("k", fit.id) or "")


def test_a_circle_closed_later_is_an_error_until_it_is_opened(lab: Lab) -> None:
    analysis = lab.add(("a1",))
    constant = follow(lab, "m", mean_ref(lab, analysis))
    column = calculate(lab, "{A} * m")
    # The analysis now reads the column that is calculated with its own result.
    lab.doc.execute(edit_analysis(lab.doc, replace(analysis, inputs=("a1", column))))
    lab.settle()
    assert "depends on its own result" in lab.engine.errors[analysis.id]
    assert "The constant 'm' has no value" in lab.calc.errors[column]
    # Typing the number opens it, though the analysis itself did not change.
    lab.doc.execute(EditConstant(constant.id, "m", 3.0))
    lab.settle()
    assert values(lab, column) == [30, 60, 90]
    assert lab.means(analysis)[0] == 2
    lab.doc.undo()
    lab.settle()
    assert "depends on its own" in f"{lab.engine.errors} {lab.calc.errors}"
    assert all(math.isnan(v) for v in values(lab, column))
    lab.doc.undo()
    lab.settle()
    assert values(lab, column) == [20, 40, 60]
    assert not lab.engine.errors and not lab.calc.errors


def test_commands_check_the_link_and_undo(lab: Lab) -> None:
    analysis = lab.add(("a1",))
    ref = mean_ref(lab, analysis)
    with pytest.raises(CommandError, match="gone"):
        lab.doc.execute(AddConstant(ProjectConstant("m", 0.0, link=replace(ref, analysis_id="no"))))
    constant = follow(lab, "m", ref, "µM")
    column = calculate(lab, "{A} * m")
    lab.doc.execute(EditConstant(constant.id, "m", 5.0))
    lab.settle()
    assert values(lab, column) == [50, 100, 150]
    assert constant_node("m") not in lab.calc.graph
    lab.doc.execute(EditConstant(constant.id, "m", math.nan, "", ref))
    lab.settle()
    assert values(lab, column) == [20, 40, 60]
    lab.doc.execute(RemoveConstant(constant.id))
    lab.settle()
    assert "Unknown constant 'm'" in lab.calc.errors[column]
    lab.doc.undo()
    lab.settle()
    assert values(lab, column) == [20, 40, 60]
    # A constant whose value is gone can still be renamed.
    lab.doc.execute(remove_analysis(lab.doc, analysis.id))
    lab.doc.execute(EditConstant(constant.id, "middle", math.nan, "", ref))
    assert lab.doc.constants[0].name == "middle"


def test_the_document_keeps_no_number(lab: Lab, tmp_path: Path) -> None:
    analysis = lab.add(("a1",))
    constant = follow(lab, "m", mean_ref(lab, analysis), "µM")
    assert math.isnan(lab.doc.constants[0].value)
    assert math.isnan(resolve_constants((), lab.doc.constants)["m"])
    assert resolve_constants((), lab.doc.constants, {constant.id: 2.0})["m"] == 2
    assert snapshot(lab.doc).constants[0].link == constant.link
    save(lab.doc, tmp_path / "p.cvp")
    again = load(tmp_path / "p.cvp").constants[0]
    assert (again.name, again.unit, again.id, again.link) == ("m", "µM", constant.id, constant.link)
    assert math.isnan(again.value)


@pytest.mark.parametrize("deleted", [False, True])
def test_an_opened_project_is_calculated(
    lab: Lab,
    scheduler: Scheduler,
    tmp_path: Path,
    deleted: bool,
) -> None:
    analysis = lab.add(("a1",))
    follow(lab, "m", mean_ref(lab, analysis))
    column = calculate(lab, "{A} * m")
    if deleted:
        lab.doc.analyses.clear()  # as in a file whose analysis was lost
    save(lab.doc, tmp_path / "p.cvp")
    doc: Document = load(tmp_path / "p.cvp")
    calc = CalcEngine(doc, scheduler)
    seen: list[str] = []
    calc.values_changed.connect(lambda _t: seen.append(calc.errors.get(column, "")))
    engine = AnalysisEngine(doc, calc)
    try:
        while calc.busy or scheduler.busy:
            scheduler.wait_idle(50)
        scheduler.wait_idle()
        now = list(doc.table("T").column(column).values)
        if deleted:
            assert all(math.isnan(v) for v in now)
            assert "was deleted" in calc.errors[column]
        else:
            assert now == [20, 40, 60]
            assert seen == [""]  # calculated once, with no error before it
    finally:
        engine.close()
        calc.close()


def test_a_limit_that_comes_after_the_first_result(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Profile intervals can come in a second result: what uses one is calculated then."""
    monkeypatch.setattr("curvis.compute.analysis_engine.FIRST_RESULT_S", 0.0)
    x = [0, 1, 2, 3, 4, 6, 8, 10]
    y = [10.2, 7.1, 5.3, 3.4, 2.9, 1.2, 0.8, 0.1]
    lab.doc.execute(AddTable(Table("P", [
        Column.new("x", "X", x, id="px"), Column.new("y", "Y", y, id="py")
    ], id="P")))  # fmt: skip
    fit = Analysis("exp_decay", "P", ("py",), get("exp_decay").default_params())
    lab.doc.execute(add_analysis(lab.doc, fit))
    lab.settle()
    names = lab.doc.names_in(fit.id)
    result = lab.result(fit)
    assert names is not None
    refs = {
        (labels, column.label): ref_at(fit.id, result, names, s, r, section.first + c)
        for s, section in enumerate(sections(result))
        for r, labels in enumerate(section.rows)
        for c, column in enumerate(section.columns)
    }
    limits = [
        ref for (_l, label), ref in refs.items() if ref is not None and "95% CI" in label
    ] or [ref for (labels, _c), ref in refs.items() if ref is not None and "CI" in str(labels)]
    assert limits
    follow(lab, "low", limits[0])
    column = calculate(lab, "{A} * low")
    before = values(lab, column)
    assert not any(math.isnan(v) for v in before)
    lab.doc.execute(SetCellValue("P", "py", 0, 11.0))
    lab.settle()
    after = values(lab, column)
    assert not any(math.isnan(v) for v in after) and after != before
    low = lab.calc.linked.known()[lab.doc.constants[0].id]
    assert after == [10 * low, 20 * low, 30 * low]


def test_no_value_without_results(lab: Lab) -> None:
    analysis = lab.add(("a1",))
    constant = follow(lab, "m", mean_ref(lab, analysis))
    lab.calc.linked.results = {}
    with pytest.raises(NoValueError, match="has no results"):
        lab.calc.linked.values([constant_node(constant.name)])
    assert lab.calc.linked.known() == {}
