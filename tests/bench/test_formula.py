"""Benchmarks for formulas. Target: recalculate a formula column of 100,000 rows in < 50 ms.

The formula mixes column functions, every operator and a constant; the column has 1%
missing values. Parsing and compiling happen once when a calculated column is created
or edited, and are timed separately (with the caches cleared).
"""

from typing import Any

import numpy as np
import pytest

from curvis.formula import compile_formula, parse, resolve_constants

RECALC_TARGET_S = 0.050
N_ROWS = 100_000
FORMULA = "([A] - MIN([A])) / (MAX([A]) - MIN([A])) * 100 + [B]^2 % 7 − MEAN([B]) × k_B ÷ 2"


@pytest.fixture(scope="module")
def columns() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(0)
    a = rng.normal(10, 2, N_ROWS)
    a[rng.random(N_ROWS) < 0.01] = np.nan
    return {"A": a, "B": rng.normal(size=N_ROWS)}


def test_recalculate_formula_100k_rows(benchmark: Any, columns: dict[str, np.ndarray]) -> None:
    compiled = compile_formula(FORMULA)
    constants = resolve_constants()
    result = benchmark(compiled, columns, constants, N_ROWS)
    assert result.shape == (N_ROWS,)
    assert np.isnan(result).sum() == np.isnan(columns["A"]).sum()
    assert benchmark.stats.stats.mean < RECALC_TARGET_S


MATH_FORMULA = (
    "IF([A] > MEAN([A]), LN([A]) + SQRT(ABS([B])), LOG10([A]) * EXP(-[B]^2)) >= 1"
    " + SIN([A]) * COS([B]) + TAN([B]) - ASIN([B] / 10) + ACOS([B] / 10) * ATAN([A])"
)


def test_recalculate_math_formula_100k_rows(benchmark: Any, columns: dict[str, np.ndarray]) -> None:
    """Math functions, IF and comparisons, on the same columns (same target)."""
    compiled = compile_formula(MATH_FORMULA)
    result = benchmark(compiled, columns, {}, N_ROWS)
    assert result.shape == (N_ROWS,)
    assert np.isnan(result).sum() == np.isnan(columns["A"]).sum()
    assert benchmark.stats.stats.mean < RECALC_TARGET_S


def test_parse_and_compile_formula(benchmark: Any) -> None:
    parse("1")  # the Lark parser is built once per session, on first use

    def parse_and_compile() -> None:
        parse.cache_clear()
        compile_formula.cache_clear()
        compile_formula(FORMULA)

    benchmark(parse_and_compile)


def test_recalculate_paired_calculation_100k_rows(benchmark: Any) -> None:
    """A paired calculated column: its role values (a mean of three columns) plus the formula."""
    from curvis.data import Column, Pairing, Table, role_values

    rng = np.random.default_rng(1)
    columns = [Column.new(f"a{i}", "Y", rng.normal(size=N_ROWS), id=f"a{i}") for i in range(3)]
    columns += [Column.new(f"b{i}", "Y", rng.normal(size=N_ROWS), id=f"b{i}") for i in range(3)]
    table = Table("T", columns)
    pairing = Pairing(("a0", "a1", "a2"), ("b0", "b1", "b2"), paired=True)
    compiled = compile_formula("({B} - {A:mean}) / {A:mean} * 100")
    constants = resolve_constants()

    def recalculate() -> np.ndarray:
        roles = role_values(table, pairing, 1, compiled.formula.roles)
        return compiled({}, constants, N_ROWS, roles)

    result = benchmark(recalculate)
    assert result.shape == (N_ROWS,)
    assert benchmark.stats.stats.mean < RECALC_TARGET_S


def test_recalculate_with_a_constant_from_the_results_100k_rows(benchmark: Any, qtbot: Any) -> None:
    """All of a recalculation on the way from a result to a column: look the constant up in
    the results of 20 series, take the inputs out of the document and compute."""
    from curvis.analysis.anchored import ref_at
    from curvis.analysis.base import Analysis, get
    from curvis.compute import Scheduler
    from curvis.compute.analysis_engine import analysis_job
    from curvis.compute.calc_engine import CalcEngine
    from curvis.core import Calculation, Document, ProjectConstant, add_calculation
    from curvis.data import Column, Pairing, Table

    rng = np.random.default_rng(2)
    small = Table("S", [Column.new(f"s{i}", "Y", rng.normal(5, 1, 12)) for i in range(20)])
    large = Table("L", [Column.new("A", "Y", rng.normal(size=N_ROWS), id="A")], id="L")
    doc = Document(tables=[small, large])
    kind = get("descriptive_statistics")
    inputs = tuple(c.id for c in small.columns)
    analysis = Analysis(kind.id, small.id, inputs, kind.default_params())
    doc.analyses.append(analysis)
    job = analysis_job(small, analysis)
    results = {analysis.id: job.fn(*job.args)}
    names = doc.names_in(analysis.id)
    assert names is not None
    link = ref_at(analysis.id, results[analysis.id], names, 0, 19, 2)
    assert link is not None
    doc.constants.append(ProjectConstant("m", 0.0, link=link))
    doc.execute(add_calculation(doc, Calculation("L", "{A} / m * 100", Pairing(("A",)))))
    node = doc.calculations[0].columns[0].column_id
    scheduler = Scheduler(max_processes=1)
    engine = CalcEngine(doc, scheduler)
    engine.linked.results = results

    def recalculate() -> np.ndarray:
        planned = engine._plan(node)
        assert planned is not None
        return planned.job.fn(*planned.job.args)  # type: ignore[no-any-return,union-attr]

    try:
        result = benchmark(recalculate)
    finally:
        engine.close()
        scheduler.shutdown()
    mean = results[analysis.id].tables[0].rows[19][2]
    np.testing.assert_array_equal(result, large.column("A").values / mean * 100)
    assert benchmark.stats.stats.mean < RECALC_TARGET_S
