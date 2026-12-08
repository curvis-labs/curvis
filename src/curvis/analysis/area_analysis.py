"""The Area under the curve analysis (SPEC.md, Analyses; step 6.2).

For each ticked series of an XY table: the areas above and below a baseline, the net
area, the peaks, and for series with replicates the SE and 95% CI of the net area, from
:func:`curvis.analysis.area.area_under_curve`, which is validated against R
(``tests/validation/fixtures/area_under_curve``).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from curvis.analysis.area import (
    AreaError,
    AreaResult,
    BaselineMode,
    area_under_curve,
    replicate_net_areas,
)
from curvis.analysis.base import (
    About,
    AnalysisError,
    AnalysisInputs,
    AnalysisType,
    Family,
    Hypothesis,
    Params,
    param,
    register,
    rows_match_x,
    series_choices,
)
from curvis.analysis.descriptive import name_list
from curvis.analysis.result import (
    Cell,
    Kind,
    Result,
    ResultColumn,
    ResultTable,
    format_number,
)
from curvis.data import Table

METHOD = "Area under the curve (trapezoid rule)"


@dataclass(frozen=True)
class AreaParams(Params):
    baseline_mode: str = param(
        BaselineMode.VALUE.value,
        "&Baseline",
        choices=(
            (BaselineMode.VALUE.value, "A value"),
            (BaselineMode.FIRST_Y.value, "Y at the first X"),
        ),
    )
    baseline: float = param(
        0.0, "Baseline &value", enabled_when=("baseline_mode", BaselineMode.VALUE.value)
    )
    x_range: str = param("", "Only &X from", editor="x_range")
    """Written "low to high"; the dialog edits it as two number fields."""
    min_peak_percent: float = param(
        10.0,
        "Ignore peaks lower than (% of the Y span)",
        advanced=True,
        minimum=0.0,
        maximum=100.0,
    )
    peaks_below: bool = param(False, "Count regions below the baseline as &peaks", advanced=True)
    per_replicate: bool = param(True, "Also report the area of each &replicate", advanced=True)


def _range(params: AreaParams) -> tuple[float, float]:
    """The X range as (from, to), NaN for an open end."""
    from curvis.analysis.fit.analyses import FitParams, x_range

    xr = x_range(FitParams(params.x_range))
    low = math.nan if math.isinf(xr.low) else xr.low
    high = math.nan if math.isinf(xr.high) else xr.high
    return low, high


class AreaUnderCurve(AnalysisType):
    id = "area_under_curve"
    label = "&Area under the curve"
    method = METHOD
    family = Family.FIT
    section = "Area"
    about = About(
        "area, peaks",
        "Use when you want one number for a whole curve, such as exposure over time or "
        "the response of a glucose tolerance test.",
        Hypothesis(
            "",
            "Straight lines between the points; for the SE, independent values at each X.",
        ),
    )
    params_type = AreaParams
    uses_x = True

    def problem(self, table: Table) -> str | None:
        if not rows_match_x(table):
            return "Needs an X column with values."
        if not series_choices(table):
            return "Needs at least one Y column."
        return None

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        problem = super().check(table, inputs, params)
        if problem is not None:
            return problem
        assert isinstance(params, AreaParams)
        try:
            _range(params)
        except AnalysisError as exc:
            return str(exc)
        return None

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        assert isinstance(params, AreaParams)
        names = name_list([c.name for c in self.selected(table, inputs)])
        if params.baseline_mode == BaselineMode.FIRST_Y.value:
            base = "the Y at the first X"
        else:
            base = f"a baseline of {format_number(params.baseline)}"
        limited = " within the X range" if params.x_range.strip() else ""
        return (
            f"Area under the curve of {names} by the trapezoid rule, above and below "
            f"{base}{limited}, with its peaks."
        )

    @staticmethod
    def run(inputs: AnalysisInputs, params: Any) -> Result:
        assert isinstance(params, AreaParams)
        if inputs.x is None:
            raise AnalysisError("This table has no X column. Set a column's role to X.")
        if not inputs.series:
            raise AnalysisError("Tick at least one series, then run the analysis again.")
        x_from, x_to = _range(params)
        mode = BaselineMode(params.baseline_mode)
        found: list[tuple[str, AreaResult]] = []
        replicates: list[tuple[str, list[float]]] = []
        warnings: list[str] = []
        notes: list[str] = []
        for s in inputs.series:
            try:
                r = area_under_curve(
                    inputs.x,
                    s.columns,
                    baseline_mode=mode,
                    baseline=params.baseline,
                    x_from=x_from,
                    x_to=x_to,
                    min_peak_percent=params.min_peak_percent,
                    peaks_below=params.peaks_below,
                )
            except AreaError as exc:
                raise AnalysisError(f"{s.name}: {exc}") from None
            found.append((s.name, r))
            if len(s.columns) > 1:
                if math.isnan(r.se):
                    notes.append(
                        f"No SE for {s.name}: a point in the range has fewer than two values."
                    )
                if params.per_replicate:
                    areas = replicate_net_areas(
                        inputs.x,
                        s.columns,
                        baseline_mode=mode,
                        baseline=params.baseline,
                        x_from=x_from,
                        x_to=x_to,
                    )
                    replicates.append((s.name, areas))
            if r.crosses:
                warnings.append(
                    f"Part of {s.name} is below the baseline; the net area subtracts it."
                )
            if r.n_points < 3:
                notes.append(f"{s.name} has two points: its area is a single trapezoid.")
        if any(math.isfinite(r.se) for _n, r in found):
            notes.append("95% CI: net area ± 1.96 × SE (normal approximation, Bailer's method).")
        tables = [_area_table(found)]
        peaks = _peaks_table(found)
        if peaks.rows:
            tables.append(peaks)
        if replicates:
            tables.append(_replicate_table(replicates))
        return Result(
            method=METHOD,
            summary=_summary(found),
            warnings=tuple(warnings),
            tables=tuple(tables),
            notes=tuple(notes),
        )


def _summary(found: Sequence[tuple[str, AreaResult]]) -> str:
    name, first = found[0]
    span = f"from X = {format_number(first.x_start)} to {format_number(first.x_end)}"
    if len(found) == 1:
        return (
            f"The net area under {name} is {format_number(first.net_area)} relative to a "
            f"baseline of {format_number(first.baseline)}, {span}."
        )
    areas = ", ".join(f"{n} {format_number(r.net_area)}" for n, r in found)
    return f"Net areas under the curves: {areas}."


def _area_table(found: Sequence[tuple[str, AreaResult]]) -> ResultTable:
    columns = (
        ResultColumn("Series", Kind.TEXT),
        ResultColumn("Points", Kind.INTEGER),
        ResultColumn("Baseline"),
        ResultColumn("X from"),
        ResultColumn("X to"),
        ResultColumn("Area above"),
        ResultColumn("Area below"),
        ResultColumn("Net area"),
        ResultColumn("Total peak area"),
        ResultColumn("SE"),
        ResultColumn("Lower 95% CI"),
        ResultColumn("Upper 95% CI"),
    )
    rows: list[tuple[Cell, ...]] = [
        (
            name,
            r.n_points,
            r.baseline,
            r.x_start,
            r.x_end,
            r.area_above,
            r.area_below,
            r.net_area,
            r.total_peak_area,
            None if math.isnan(r.se) else r.se,
            None if math.isnan(r.se) else r.ci_lower,
            None if math.isnan(r.se) else r.ci_upper,
        )
        for name, r in found
    ]
    return ResultTable("Area", columns, tuple(rows))


def _peaks_table(found: Sequence[tuple[str, AreaResult]]) -> ResultTable:
    columns = (
        ResultColumn("Series", Kind.TEXT),
        ResultColumn("Peak", Kind.INTEGER),
        ResultColumn("Side", Kind.TEXT),
        ResultColumn("Start X"),
        ResultColumn("End X"),
        ResultColumn("X at peak"),
        ResultColumn("Y at peak"),
        ResultColumn("Area"),
        ResultColumn("% of peak area"),
    )
    rows: list[tuple[Cell, ...]] = []
    for name, r in found:
        for i, pk in enumerate(r.peaks, start=1):
            rows.append(
                (
                    name,
                    i,
                    "Above" if pk.sign > 0 else "Below",
                    pk.start,
                    pk.end,
                    pk.x,
                    pk.y,
                    pk.area,
                    pk.percent,
                )
            )
    return ResultTable("Peaks", columns, tuple(rows))


def _replicate_table(replicates: Sequence[tuple[str, list[float]]]) -> ResultTable:
    columns = (
        ResultColumn("Series", Kind.TEXT),
        ResultColumn("Replicate", Kind.INTEGER),
        ResultColumn("Net area"),
    )
    rows: list[tuple[Cell, ...]] = [
        (name, i, None if math.isnan(area) else area)
        for name, areas in replicates
        for i, area in enumerate(areas, start=1)
    ]
    return ResultTable("Area of each replicate", columns, tuple(rows))


register(AreaUnderCurve())
