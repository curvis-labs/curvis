"""The Area under the curve analysis, run as the app runs it, against the same R
fixtures as the area functions (test_fixtures.py).

The fixture's X and replicate columns become a table's X column and one series; the
numbers are read back from the tables the Results panel shows. Empty cells compare as
NaN.
"""

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from curvis.analysis import base
from curvis.analysis.area_analysis import AreaParams
from curvis.analysis.base import AnalysisInputs, SeriesData
from curvis.analysis.result import Result, ResultTable
from tests.validation.harness import Fixture, compare, fixture_paths, format_report, load_fixture

AREA = [p for p in fixture_paths() if p.parent.name == "area_under_curve"]


def inputs_of(fixture: Fixture) -> AnalysisInputs:
    x = np.asarray(fixture.inputs["x"], dtype=np.float64)
    columns = tuple(np.asarray(c, dtype=np.float64) for c in fixture.inputs["replicates"])
    return AnalysisInputs("T", len(x), (SeriesData("s", "A", columns),), x, "X")


def params_of(fixture: Fixture) -> AreaParams:
    i = fixture.inputs
    low, high = float(i["x_from"]), float(i["x_to"])
    text = ""
    if not (math.isnan(low) and math.isnan(high)):
        text = f"{'' if math.isnan(low) else repr(low)} to {'' if math.isnan(high) else repr(high)}"
    return AreaParams(
        baseline_mode=i["baseline_mode"],
        baseline=float(i["baseline"]),
        x_range=text,
        min_peak_percent=float(i["min_peak_percent"]),
        peaks_below=bool(i["peaks_below"]),
        per_replicate=True,
    )


def table(result: Result, title: str) -> ResultTable | None:
    return next((t for t in result.tables if t.title == title), None)


def column(t: ResultTable | None, label: str) -> list[float]:
    if t is None:
        return []
    i = [c.label for c in t.columns].index(label)
    return [math.nan if row[i] is None else float(row[i]) for row in t.rows]  # type: ignore[arg-type]


def number(cell: Any) -> float:
    return math.nan if cell is None else float(cell)


@pytest.mark.parametrize("path", AREA, ids=lambda p: p.stem)
def test_area_analysis_matches_r(path: Path) -> None:
    fixture = load_fixture(path)
    result = base.get("area_under_curve").run(inputs_of(fixture), params_of(fixture))
    assert result.method == "Area under the curve (trapezoid rule)"
    area = table(result, "Area")
    assert area is not None and len(area.rows) == 1
    row = dict(zip([c.label for c in area.columns], area.rows[0], strict=True))
    peaks = table(result, "Peaks")
    side = [1.0 if s == "Above" else -1.0 for s in column_text(peaks, "Side")]
    got: dict[str, npt.ArrayLike] = {
        "n_points": number(row["Points"]),
        "baseline": number(row["Baseline"]),
        "x_start": number(row["X from"]),
        "x_end": number(row["X to"]),
        "area_above": number(row["Area above"]),
        "area_below": number(row["Area below"]),
        "net_area": number(row["Net area"]),
        "total_peak_area": number(row["Total peak area"]),
        "n_peaks": len(side),
        "peak_start": column(peaks, "Start X"),
        "peak_end": column(peaks, "End X"),
        "peak_x": column(peaks, "X at peak"),
        "peak_y": column(peaks, "Y at peak"),
        "peak_area": column(peaks, "Area"),
        "peak_percent": column(peaks, "% of peak area"),
        "peak_sign": side,
        "se": number(row["SE"]),
        "ci_lower": number(row["Lower 95% CI"]),
        "ci_upper": number(row["Upper 95% CI"]),
    }
    expected = dict(fixture.expected)
    replicates = table(result, "Area of each replicate")
    if len(fixture.inputs["replicates"]) > 1:
        got["replicate_net_area"] = column(replicates, "Net area")
    else:  # one column: the analysis shows no table of replicates
        assert replicates is None
        expected.pop("replicate_net_area")
    only = replace(fixture, expected=expected, kinds={k: fixture.kinds[k] for k in expected})
    mismatches = compare(only, got)
    if mismatches:
        pytest.fail(format_report(fixture, mismatches), pytrace=False)


def column_text(t: ResultTable | None, label: str) -> list[str]:
    if t is None:
        return []
    i = [c.label for c in t.columns].index(label)
    return [str(row[i]) for row in t.rows]
