"""Interpolating unknowns and the 5PL through the app's analyses (step 9.5): which rows are
unknowns, what the results say about each, and writing the X to the table. The numbers are
validated against R in tests/validation (five_pl and interpolation)."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from curvis.analysis.anchored import Names, ValueRef, find
from curvis.analysis.base import Analysis, AnalysisInputs, SeriesData, get
from curvis.analysis.fit.analyses import (
    FivePLParams,
    GaussianParams,
    Hill4Params,
    LinearParams,
)
from curvis.analysis.fit.interpolate import crossings, unknown_rows
from curvis.analysis.fit.options import (
    DILUTION_NOTE,
    NO_FACTORS_WARNING,
    NO_UNKNOWNS_WARNING,
    OWN_SD_NOTE,
    WIDER_NOTE,
)
from curvis.analysis.result import InterpolatedSeries, Result
from curvis.core import CommandError, Document, write_interpolated
from curvis.data import Column, ColumnRole, Table

NAN = math.nan
STANDARDS = np.array([1.0, 2, 3, 4, 5, 6])
NOISE = np.array([0.02, -0.03, 0.01, 0.03, -0.02, -0.01])


def linear(
    unknowns: list[float],
    params: LinearParams | None = None,
    *,
    names: tuple[str, ...] = ("A",),
    x_excluded: tuple[int, ...] = (),
) -> Result:
    """Y = 2 X + 1 on X 1 to 6, with a row for each of ``unknowns``."""
    x = np.concatenate([STANDARDS, np.full(len(unknowns), NAN)])
    y = np.concatenate([2 * STANDARDS + 1 + NOISE, unknowns])
    series = tuple(SeriesData(n, n, (y + 0.1 * i,)) for i, n in enumerate(names))
    data = AnalysisInputs("T", len(x), series, x, "X", x_excluded=x_excluded)
    return get("linear_regression").run(data, params or LinearParams(interpolate=True))


def rows(result: Result) -> list[tuple[object, ...]]:
    return list(next(t for t in result.tables if t.title == "Interpolated unknowns").rows)


# --- which rows are unknowns ---------------------------------------------------------------


def test_unknowns_are_rows_with_y_and_no_x() -> None:
    x = [1.0, NAN, NAN, NAN, 5.0]
    a = [1.0, 2.0, NAN, NAN, NAN]
    b = [1.0, 4.0, 3.0, NAN, 7.0]
    found = unknown_rows(x, [a, b])
    assert [(u.row, u.y, u.n) for u in found] == [(1, 3.0, 2), (2, 3.0, 1)]
    assert found[0].sd == pytest.approx(math.sqrt(2)) and math.isnan(found[1].sd)


def test_an_excluded_x_is_not_an_unknown() -> None:
    result = linear([5.0, 7.0], x_excluded=(6,))
    assert [r[1] for r in rows(result)] == [8]


def test_off_by_default_and_unknowns_do_not_change_the_fit() -> None:
    off = linear([5.0, 7.0], LinearParams())
    assert off.interpolated == ()
    assert all(t.title != "Interpolated unknowns" for t in off.tables)
    on = linear([5.0, 7.0])
    assert on.tables[0].rows == off.tables[0].rows


def test_no_unknowns_says_how_to_add_them() -> None:
    result = linear([])
    assert NO_UNKNOWNS_WARNING in result.warnings and result.interpolated == ()


# --- what the results say -------------------------------------------------------------------


def test_linear_x_interval_and_remarks() -> None:
    result = linear([7.0, 1.5, 20.0])
    inside, below, above = rows(result)
    assert inside[:4] == ("A", 7, 7.0, 1) and inside[-1] == ""
    x, low, high = inside[4], inside[5], inside[6]
    assert isinstance(x, float) and isinstance(low, float) and isinstance(high, float)
    assert low < x < high and x == pytest.approx(3, abs=0.03)
    assert math.isnan(below[4]) and below[-1] == "Below the lowest standard"  # type: ignore[arg-type]
    assert math.isnan(above[4]) and above[-1] == "Above the highest standard"  # type: ignore[arg-type]
    assert WIDER_NOTE in result.notes
    assert "1 of 3 unknowns" in result.summary


def test_extrapolating_gives_x_but_never_a_negative_one() -> None:
    result = linear([1.5, -2.0], LinearParams(interpolate=True, extrapolate=True))
    near, negative = rows(result)
    assert near[4] == pytest.approx(0.25, abs=0.05)
    assert near[-1] == "Extrapolated below the lowest standard"
    assert math.isnan(negative[4])  # type: ignore[arg-type]
    assert negative[-1] == "Below the lowest standard: X would be negative"


def test_without_intervals_there_are_no_ci_columns() -> None:
    result = linear([7.0], LinearParams(interpolate=True, interpolation_ci=False))
    table = next(t for t in result.tables if t.title == "Interpolated unknowns")
    assert "Lower 95% CI" not in [c.label for c in table.columns]
    assert WIDER_NOTE not in result.notes


def test_a_curve_that_turns_lists_every_x_and_chooses_none() -> None:
    x = np.append(np.arange(1.0, 10), NAN)
    y = 100 * np.exp(-0.5 * ((x - 5) / 1.5) ** 2) + np.append(0.1 * (-1.0) ** np.arange(9), 0)
    y[-1] = 60.0
    data = AnalysisInputs("T", len(x), (SeriesData("A", "A", (y,)),), x, "X")
    result = get("gaussian").run(data, GaussianParams(interpolate=True))
    (row,) = rows(result)
    assert math.isnan(row[4])  # type: ignore[arg-type]
    assert str(row[-1]).startswith("More than one X: 3.4")
    assert "No X could be given" in result.summary


def test_a_solution_on_a_grid_point_counts_once() -> None:
    at = np.linspace(0, 4, 5)
    assert crossings(lambda v: v - 2, at, at - 2) == [2.0]


def test_own_sd_note_only_for_sd_weights() -> None:
    x = np.append(STANDARDS, NAN)
    base = np.append(2 * STANDARDS + 1 + NOISE, 7.0)
    columns = tuple(base + d for d in (-0.05, 0.0, 0.07))
    data = AnalysisInputs("T", 7, (SeriesData("A", "A", columns),), x, "X")
    kind = get("linear_regression")
    params = LinearParams(interpolate=True, weighting="1/sd2")
    assert OWN_SD_NOTE in kind.run(data, params).notes
    assert OWN_SD_NOTE not in kind.run(data, replace(params, weighting="none")).notes


# --- 5PL ------------------------------------------------------------------------------------


def dose(unknowns: tuple[float, ...] = ()) -> AnalysisInputs:
    x = 10.0 ** np.linspace(0, 4, 12)
    rng = np.random.default_rng(1)
    y = 0.1 + 3 / (1 + 10 ** ((1.5 - np.log10(x)) * 1.2)) ** 2.5
    columns = tuple(np.concatenate([y + rng.normal(0, 0.004, len(x)), unknowns]) for _ in range(3))
    x = np.concatenate([x, np.full(len(unknowns), NAN)])
    return AnalysisInputs("T", len(x), (SeriesData("A", "A", columns),), x, "Conc")


def test_5pl_fits_an_asymmetric_curve_and_interpolates() -> None:
    result = get("five_pl").run(dose(unknowns=(1.5, 5.0)), FivePLParams(interpolate=True))
    values = {str(r[0]): r[1] for r in result.tables[0].rows}
    assert values["Fit"] == "OK"
    s = next(v for k, v in values.items() if k.startswith("S"))
    assert s == pytest.approx(2.5, rel=0.3)
    inside, never = rows(result)
    y = 0.1 + 3 / (1 + 10 ** ((1.5 - np.log10(float(inside[4]))) * 1.2)) ** 2.5  # type: ignore[arg-type]
    assert y == pytest.approx(1.5, abs=0.02)
    assert never[-1] == "The curve does not reach this Y"


def test_5pl_comparison_keeps_both_fits_with_other_tables() -> None:
    """The other model's best-fit table is shown also when tables follow the first."""
    one = dose(unknowns=(1.5,))
    two = SeriesData("B", "B", tuple(c * 1.02 for c in one.series[0].columns))
    data = replace(one, series=(*one.series, two))
    params = Hill4Params(compare="log_ec50", interpolate=True, runs_test=True)
    result = get("hill_4pl").run(data, params)
    fits = [t.title for t in result.tables if t.title.startswith("Best-fit")]
    assert len(fits) == 2
    assert [t.title for t in result.tables].count("Interpolated unknowns") == 1


# --- writing to the table -------------------------------------------------------------------


def document() -> Document:
    columns = [
        Column.new("Conc", ColumnRole.X, [1, 2, NAN, NAN], unit="nM"),
        Column.new("OD", ColumnRole.Y, [1, 2, 1.5, 9]),
    ]
    return Document(tables=[Table("ELISA", columns)])


def test_write_adds_plain_columns_and_undo_removes_them() -> None:
    doc = document()
    table = doc.tables[0]
    found = [InterpolatedSeries("a", "OD", (2, 3), (1.5, NAN))]
    doc.execute(write_interpolated(doc, table.id, found))
    new = table.columns[-1]
    assert (new.name, new.role, new.unit) == ("Interpolated X", ColumnRole.X, "nM")
    np.testing.assert_array_equal(new.values, [NAN, NAN, 1.5, NAN])
    doc.execute(write_interpolated(doc, table.id, found))
    assert table.columns[-1].name == "Interpolated X (2)"
    doc.undo_stack.undo()
    doc.undo_stack.undo()
    assert [c.name for c in table.columns] == ["Conc", "OD"]


def test_write_names_each_of_several_series_and_skips_empty_ones() -> None:
    doc = document()
    table = doc.tables[0]
    found = [
        InterpolatedSeries("a", "A", (2,), (1.5,)),
        InterpolatedSeries("b", "B", (2,), (1.6,)),
        InterpolatedSeries("c", "C", (3,), (NAN,)),
    ]
    doc.execute(write_interpolated(doc, table.id, found))
    names = [c.name for c in table.columns[2:]]
    assert names == ["Interpolated X (A)", "Interpolated X (B)"]
    with pytest.raises(CommandError, match="no interpolated X"):
        write_interpolated(doc, table.id, found[2:])


# --- dilution factors ------------------------------------------------------------------------


def diluted_table() -> Table:
    x = [*STANDARDS, NAN, NAN, NAN, NAN]
    y = [*(2 * STANDARDS + 1 + NOISE), 5.0, 7.0, 9.0, 17.0]
    names = ["Std"] * 6 + ["a", "b", "c", "d"]
    factors = [NAN] * 6 + [10.0, NAN, 0.0, 4.0]
    return Table(
        "T",
        [
            Column.new("Name", ColumnRole.TEXT, names, id="name"),
            Column.new("X", ColumnRole.X, x, id="x"),
            Column.new("DF", ColumnRole.X, factors, id="df"),
            Column.new("Y", ColumnRole.Y, y, id="y"),
        ],
        id="t",
    )


def run_on(table: Table, params: LinearParams) -> Result:
    kind = get("linear_regression")
    analysis = Analysis(kind.id, table.id, ("y",), params)
    return kind.run(kind.gather(table, analysis), params)


def test_multiplied_by_the_dilution_factor() -> None:
    result = run_on(diluted_table(), LinearParams(interpolate=True, dilution="df"))
    table = next(t for t in result.tables if t.title == "Interpolated unknowns")
    assert [c.label for c in table.columns] == [
        "Series", "Row", "Sample", "Y", "n", "X in the well", "Dilution factor",
        "X in the sample", "Lower 95% CI in the sample", "Upper 95% CI in the sample", "Remark",
    ]  # fmt: skip
    a, b, c, d = table.rows
    assert a[2] == "a" and a[7] == pytest.approx(10 * a[5]) and a[8] < a[7] < a[9]  # type: ignore
    assert math.isnan(b[7]) and b[10] == "No dilution factor"  # type: ignore[arg-type]
    assert c[10] == "The dilution factor must be a number above 0"
    assert d[10] == "Above the highest standard"  # judged in the well
    assert DILUTION_NOTE in result.notes
    (found,) = result.interpolated
    assert found.in_sample and found.x[0] == a[7] and math.isnan(found.x[1])


def test_without_a_dilution_column_only_the_names_are_added() -> None:
    result = run_on(diluted_table(), LinearParams(interpolate=True))
    row = rows(result)[1]
    assert row[2] == "b" and row[5] == pytest.approx(3.0, abs=0.02)
    assert not result.interpolated[0].in_sample


def test_a_dilution_column_that_is_gone_gives_a_warning() -> None:
    result = run_on(diluted_table(), LinearParams(interpolate=True, dilution="gone"))
    assert NO_FACTORS_WARNING in result.warnings
    assert all(math.isnan(x) for x in result.interpolated[0].x)


def test_a_fit_reads_the_names_and_factors_only_to_interpolate() -> None:
    kind, table = get("linear_regression"), diluted_table()
    on = LinearParams(interpolate=True, dilution="df")
    assert set(kind.reads(table, Analysis(kind.id, "t", ("y",), on))) == {"x", "y", "name", "df"}
    off = replace(on, interpolate=False)
    assert set(kind.reads(table, Analysis(kind.id, "t", ("y",), off))) == {"x", "y"}


def test_written_values_are_those_in_the_sample() -> None:
    table = diluted_table()
    doc = Document()
    doc.tables.append(table)
    result = run_on(table, LinearParams(interpolate=True, dilution="df"))
    doc.execute(write_interpolated(doc, "t", result.interpolated))
    written = doc.table("t").columns[-1]
    assert written.name == "Interpolated X in the sample"
    assert written.values[6] == result.interpolated[0].x[0]


def test_a_link_from_before_the_sample_names_still_finds_its_value() -> None:
    table = diluted_table()
    result = run_on(table, LinearParams(interpolate=True))
    names = Names()
    old = ValueRef("a", "Interpolated unknowns", ("Y", "8"), "Interpolated X")
    found = find(old, result, names)
    assert found is not None and found.value == rows(result)[1][5]
