"""The Compare survival curves analysis: log-rank and Gehan-Breslow-Wilcoxon tests of two
or more ticked Time + Event pairs; for two, hazard ratios and the ratio of medians; for
three or more, the log-rank test for trend and every pair compared."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from curvis.analysis.base import (
    About,
    AnalysisError,
    AnalysisInputs,
    Hypothesis,
    Params,
    param,
    register,
)
from curvis.analysis.compare.common import name_list, number, p_text, significant
from curvis.analysis.result import Cell, CurveP, Kind, Result, ResultColumn, ResultTable, Value
from curvis.analysis.survival.compare import (
    GEHAN,
    HR_LOGRANK,
    HR_MH,
    LOGRANK,
    TREND,
    Comparison,
    Correction,
    CurveTest,
    GroupError,
    Ratio,
    Status,
    SurvivalComparison,
    Weight,
    compare_survival,
)
from curvis.analysis.survival.kaplan_meier import NOT_REACHED, KaplanMeierAnalysis
from curvis.data import Table

TEST_CHOICES = (
    (Weight.LOGRANK.value, "Log-rank (Mantel-Cox)"),
    (Weight.GEHAN.value, "Gehan-Breslow-Wilcoxon (more weight to early events)"),
)
CORRECTION_CHOICES = (
    (Correction.HOLM.value, "Holm"),
    (Correction.BONFERRONI.value, "Bonferroni"),
    (Correction.NONE.value, "None"),
)
CORRECTION_NAMES = {
    Correction.HOLM: "Holm's method",
    Correction.BONFERRONI: "Bonferroni's method",
}
NO_TEST = (
    "There is no test: the groups have no events, or every event happens when everyone "
    "still at risk has it, so the curves cannot be compared."
)
SHORT_NAMES = {Weight.LOGRANK: "Log-rank", Weight.GEHAN: "Gehan-Breslow-Wilcoxon"}
"""The test's name in the P value text on a survival graph."""
FEW_EVENTS = 5
HR_DISAGREE = 1.5
"""The Mantel-Haenszel and log-rank hazard ratios are flagged when one is more than this
many times the other."""


@dataclass(frozen=True)
class CompareSurvivalParams(Params):
    test: str = param(Weight.LOGRANK.value, "&Test", choices=TEST_CHOICES)
    correction: str = param(
        Correction.HOLM.value,
        "&Correct P values of pairs (3 or more curves)",
        advanced=True,
        choices=CORRECTION_CHOICES,
    )


def test_name(weight: Weight) -> str:
    return LOGRANK if weight is Weight.LOGRANK else GEHAN


def _weight(params: CompareSurvivalParams) -> Weight:
    return Weight.GEHAN if params.test == Weight.GEHAN.value else Weight.LOGRANK


def _correction(params: CompareSurvivalParams) -> Correction:
    try:
        return Correction(params.correction)
    except ValueError:
        return Correction.HOLM


def _pick(c: Comparison, weight: Weight) -> CurveTest:
    return c.logrank if weight is Weight.LOGRANK else c.gehan


class CompareSurvivalCurves(KaplanMeierAnalysis):
    id = "compare_survival"
    label = "&Compare survival curves"
    method = LOGRANK
    section = "Survival"
    about = About(
        "log-rank, hazard ratio",
        "Use when you want to know whether two or more survival curves differ. Log-rank "
        "weighs all times alike; Gehan-Breslow-Wilcoxon gives early events more weight. "
        "With three or more curves every pair is compared too.",
        Hypothesis(
            "The groups have the same survival curve.",
            "Censoring is unrelated to the outcome. The hazard ratio assumes proportional "
            "hazards (curves that do not cross).",
        ),
    )
    params_type = CompareSurvivalParams  # type: ignore[assignment]
    imports = ("scipy.special",)

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        if len(self.selected(table, inputs)) < 2:
            return "Tick at least 2 Time + Event pairs to compare."
        return None

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        assert isinstance(params, CompareSurvivalParams)
        names = [c.name for c in self.selected(table, inputs)]
        start = f"{test_name(_weight(params))} of {name_list(names)}"
        if len(names) == 2:
            return f"{start}, with hazard ratios and the ratio of median survival times."
        correction = _correction(params)
        adjusted = (
            "not adjusted"
            if correction is Correction.NONE
            else f"adjusted with {CORRECTION_NAMES[correction]}"
        )
        return f"{start}, the {TREND} and every pair compared, P values {adjusted}."

    @staticmethod
    def run(inputs: AnalysisInputs, params: CompareSurvivalParams) -> Result:  # type: ignore[override]
        if len(inputs.series) < 2:
            raise AnalysisError("Tick at least 2 Time + Event pairs, then run it again.")
        names = [s.name for s in inputs.series]
        try:
            result = compare_survival(
                [s.columns[0] for s in inputs.series], [s.columns[1] for s in inputs.series]
            )
        except GroupError as exc:
            raise AnalysisError(f"{names[exc.group]}: {exc}") from None
        weight = _weight(params)
        correction = _correction(params)
        return _result(result, names, weight, correction, inputs.time_unit)


# --- results ---------------------------------------------------------------------------


def _result(
    result: SurvivalComparison,
    names: list[str],
    weight: Weight,
    correction: Correction,
    unit: str,
) -> Result:
    a = result.all
    test = _pick(a, weight)
    method = test_name(weight)
    other_weight = Weight.GEHAN if weight is Weight.LOGRANK else Weight.LOGRANK
    other = _pick(a, other_weight)
    warnings: list[str] = []
    notes: list[str] = []
    values: list[Value] = []
    tables: list[ResultTable] = [_groups_table(a, names, unit)]

    if test.status is Status.RAN:
        values += [
            Value("P value", test.p, Kind.P_VALUE),
            Value("Chi-square", test.chisq),
            Value("DF", test.df, Kind.INTEGER),
        ]
        tables.append(_tests_table(a))
    else:
        warnings.append(NO_TEST)

    stat = ""
    if test.status is Status.RAN:
        stat = f"χ²({int(test.df)}) = {number(test.chisq)}, {p_text(test.p)}"
    if test.status is not Status.RAN:
        summary = f"The survival curves of {name_list(names)} cannot be compared: no test."
    elif a.k == 2:
        verdict = (
            "differs significantly" if significant(test.p) else "does not differ significantly"
        )
        summary = f"Survival of {names[0]} and {names[1]} {verdict} ({stat})"
        assert a.two is not None
        if a.two.hr_mh.defined:
            hr = a.two.hr_mh
            summary += (
                f"; the hazard ratio {names[0]}/{names[1]} is {number(hr.estimate)} "
                f"(Mantel-Haenszel, 95% CI {number(hr.lower)} to {number(hr.upper)})"
            )
        summary += "."
    else:
        verdict = "differ significantly" if significant(test.p) else "do not differ significantly"
        summary = f"The survival curves of {name_list(names)} {verdict} ({stat})"
        adjusted = result.adjusted(weight, correction)
        tested = [p for p in adjusted if not math.isnan(p)]
        hits = sum(significant(p) for p in tested)
        verb = "differs" if hits == 1 else "differ"
        summary += f"; {hits} of {len(tested)} pairs {verb} significantly."

    if a.k == 2 and a.two is not None:
        tables.append(_ratios_table(a, names))
        mh, lr = a.two.hr_mh, a.two.hr_logrank
        if mh.defined and lr.defined:
            big, small = max(mh.estimate, lr.estimate), min(mh.estimate, lr.estimate)
            big_r = max(1 / mh.estimate, 1 / lr.estimate)
            small_r = min(1 / mh.estimate, 1 / lr.estimate)
            if big / small > HR_DISAGREE or big_r / small_r > HR_DISAGREE:
                warnings.append(
                    f"The two hazard ratios differ a lot ({number(mh.estimate)} by "
                    f"Mantel-Haenszel, {number(lr.estimate)} by log-rank). This happens "
                    "with a large effect or when the hazards are not proportional; read "
                    "them with care."
                )
        if mh.defined and not lr.defined:
            notes.append("The log-rank hazard ratio needs events in both groups.")
        notes.append(
            "The 95% CI of the ratio of median survival times assumes exponential survival. "
            "There is no ratio when a median is not reached."
        )
    if a.k >= 3:
        if a.logrank.status is Status.RAN and not math.isnan(a.trend_chisq):
            notes.append(
                f"The {TREND} scores the groups 1, 2, 3 … in the order they are ticked. Use it "
                "only if that order means something and the steps are even."
            )
        tables.append(_pairs_table(result, names, weight, correction))
        if correction is Correction.NONE:
            notes.append("P values of pairs are not adjusted for multiple comparisons.")
        else:
            notes.append(
                f"P values of pairs are adjusted with {CORRECTION_NAMES[correction]} over the "
                "pairs that have a test. Each pair is compared on its own subjects."
            )
    for name, n in zip(names, a.n_events, strict=True):
        if 0 < n < FEW_EVENTS:
            warnings.append(f"{name} has only {n} event{'s' if n > 1 else ''}.")
    if test.status is Status.RAN and other.status is Status.RAN:
        notes.append(
            f"{test_name(other_weight)}: {p_text(other.p)}. Both tests use the "
            "hypergeometric variance, as R's survdiff."
        )
    notes.append("Subjects with a missing time or event are left out.")
    curve_p = None
    if test.status is Status.RAN:
        curve_p = CurveP(SHORT_NAMES[weight], test.p)
    return Result(
        method,
        summary,
        tuple(warnings),
        tuple(values),
        tuple(tables),
        notes=tuple(notes),
        curve_p=curve_p,
    )


def _time_cell(value: float) -> Cell:
    return NOT_REACHED if math.isnan(value) else value


def _groups_table(a: Comparison, names: Sequence[str], unit: str) -> ResultTable:
    columns = (
        ResultColumn("Group", Kind.TEXT),
        ResultColumn("n", Kind.INTEGER),
        ResultColumn("Events (observed)", Kind.INTEGER),
        ResultColumn("Expected events"),
        ResultColumn("Median survival", Kind.LABEL, unit),
    )
    rows = tuple(
        (name, n, d, float(e), _time_cell(m))
        for name, n, d, e, m in zip(
            names, a.n, a.n_events, a.logrank.expected, a.median, strict=True
        )
    )
    return ResultTable("Groups", columns, rows)


def _tests_table(a: Comparison) -> ResultTable:
    columns = (
        ResultColumn("Test", Kind.TEXT),
        ResultColumn("Chi-square"),
        ResultColumn("DF", Kind.INTEGER),
        ResultColumn("P value", Kind.P_VALUE),
    )
    rows: list[tuple[Cell, ...]] = []
    for name, t in ((LOGRANK, a.logrank), (GEHAN, a.gehan)):
        if t.status is Status.RAN:
            rows.append((name, t.chisq, int(t.df), t.p))
    if not math.isnan(a.trend_chisq):
        rows.append((TREND, a.trend_chisq, 1, a.trend_p))
    return ResultTable("Tests", columns, tuple(rows))


def _ratios_table(a: Comparison, names: Sequence[str]) -> ResultTable:
    assert a.two is not None
    first, second = names
    columns = (
        ResultColumn("Ratio", Kind.TEXT),
        ResultColumn("Estimate"),
        ResultColumn("95% CI, lower"),
        ResultColumn("95% CI, upper"),
    )
    rows: list[tuple[Cell, ...]] = []
    for method, ratio in ((HR_MH, a.two.hr_mh), (HR_LOGRANK, a.two.hr_logrank)):
        if not ratio.defined:
            continue
        rows.append(
            (f"Hazard ratio {first}/{second} ({method})", ratio.estimate, ratio.lower, ratio.upper)
        )
        back = ratio.reciprocal()
        rows.append(
            (f"Hazard ratio {second}/{first} ({method})", back.estimate, back.lower, back.upper)
        )
    mr = a.two.median_ratio
    if mr.defined:
        rows.append((f"Ratio of median survival {first}/{second}", mr.estimate, mr.lower, mr.upper))
        back = mr.reciprocal()
        rows.append(
            (f"Ratio of median survival {second}/{first}", back.estimate, back.lower, back.upper)
        )
    return ResultTable("Hazard ratio and ratio of medians", columns, tuple(rows))


def _pairs_table(
    result: SurvivalComparison, names: Sequence[str], weight: Weight, correction: Correction
) -> ResultTable:
    adjusted = result.adjusted(weight, correction)
    p_columns: tuple[ResultColumn, ...]
    if correction is Correction.NONE:
        p_columns = (ResultColumn("P value", Kind.P_VALUE),)
    else:
        p_columns = (
            ResultColumn("Unadjusted P value"),
            ResultColumn("Adjusted P value", Kind.P_VALUE),
        )
    columns = (
        ResultColumn("Comparison", Kind.TEXT),
        ResultColumn("Chi-square"),
        *p_columns,
        ResultColumn("Hazard ratio (Mantel-Haenszel)"),
        ResultColumn("95% CI, lower"),
        ResultColumn("95% CI, upper"),
    )
    rows: list[tuple[Cell, ...]] = []
    for pc, p_adj in zip(result.pairs, adjusted, strict=True):
        c = pc.comparison
        t = _pick(c, weight)
        label = f"{names[pc.i]} vs. {names[pc.j]}"
        hr = c.two.hr_mh if c.two is not None else Ratio.none()
        if t.status is not Status.RAN:
            p_cells: tuple[Cell, ...] = (
                ("No test",) if correction is Correction.NONE else ("No test", "No test")
            )
            rows.append((label, math.nan, *p_cells, hr.estimate, hr.lower, hr.upper))
            continue
        p_cells = (t.p,) if correction is Correction.NONE else (t.p, p_adj)
        rows.append((label, t.chisq, *p_cells, hr.estimate, hr.lower, hr.upper))
    return ResultTable(f"Pairs ({test_name(weight)})", columns, tuple(rows))


register(CompareSurvivalCurves())
