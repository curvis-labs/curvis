"""The normality tests analysis: Shapiro-Wilk, D'Agostino-Pearson omnibus K²,
Anderson-Darling and Kolmogorov-Smirnov (Lilliefors P value) for each ticked series
(all values of its replicate columns).

A test with too few values for a group, too many (Shapiro-Wilk above 5000), or a group
whose values are all equal, gives no result for that group, and the result says why.
Normality tests never run on their own; t tests and ordinary one-way ANOVA offer them
(:attr:`curvis.analysis.result.Result.check_normality`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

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
)
from curvis.analysis.compare.common import STAT_IMPORTS, group_values, name_list, significant
from curvis.analysis.compare.normality import (
    NormalityStats,
    Status,
    TestResult,
    normality,
)
from curvis.analysis.result import Cell, Kind, Result, ResultColumn, ResultTable
from curvis.data import Table

METHOD = "Normality tests"
ALPHA_TEXT = "0.05"


@dataclass(frozen=True)
class NormalityParams(Params):
    shapiro_wilk: bool = param(True, "&Shapiro-Wilk")
    dagostino_pearson: bool = param(True, "D'Agostino-&Pearson omnibus (K²)")
    anderson_darling: bool = param(True, "&Anderson-Darling")
    kolmogorov_smirnov: bool = param(True, "&Kolmogorov-Smirnov (Lilliefors P value)")


_FIELDS = ("shapiro_wilk", "dagostino_pearson", "anderson_darling", "kolmogorov_smirnov")
_STATISTICS = {
    "shapiro_wilk": "W",
    "dagostino_pearson": "K²",
    "anderson_darling": "A²",
    "kolmogorov_smirnov": "D",
}
_SHORT = {
    "shapiro_wilk": "Shapiro-Wilk",
    "dagostino_pearson": "D'Agostino-Pearson",
    "anderson_darling": "Anderson-Darling",
    "kolmogorov_smirnov": "Kolmogorov-Smirnov",
}
_TABLE_TITLES = {
    "shapiro_wilk": "Shapiro-Wilk normality test",
    "dagostino_pearson": "D'Agostino-Pearson omnibus normality test",
    "anderson_darling": "Anderson-Darling normality test",
    "kolmogorov_smirnov": "Kolmogorov-Smirnov normality test (Lilliefors P value)",
}


def chosen(params: NormalityParams) -> list[str]:
    """The ticked tests, in the order of the dialog."""
    return [name for name in _FIELDS if getattr(params, name)]


class NormalityTests(AnalysisType):
    id = "normality_tests"
    label = "&Normality tests"
    method = METHOD
    family = Family.COMPARE
    section = "Describe"
    about = About(
        "Shapiro-Wilk, D'Agostino-Pearson…",
        "Use when you want to see whether each group's values could come from a normal "
        "(Gaussian) distribution, as t tests and ANOVA assume. A normality test cannot "
        "prove that values are normal; a QQ plot shows how they depart.",
        Hypothesis(
            "The values come from a normal distribution.",
            "The values are independent.",
        ),
    )
    params_type = NormalityParams
    imports = STAT_IMPORTS

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        problem = super().check(table, inputs, params)
        if problem is not None:
            return problem
        assert isinstance(params, NormalityParams)
        if not chosen(params):
            return "Tick at least one normality test."
        return None

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        assert isinstance(params, NormalityParams)
        names = [c.name for c in self.selected(table, inputs)]
        tests = name_list([_SHORT[t] for t in chosen(params)])
        test_word = "test" if len(chosen(params)) == 1 else "tests"
        return f"The {tests} normality {test_word} of {name_list(names)}."

    @staticmethod
    def run(inputs: AnalysisInputs, params: NormalityParams) -> Result:
        if not inputs.series:
            raise AnalysisError("Tick at least one series, then run the analysis again.")
        tests = chosen(params)
        if not tests:
            raise AnalysisError("Tick at least one normality test, then run it again.")
        names = [s.name for s in inputs.series]
        stats = [normality(group_values(s)) for s in inputs.series]
        if not any(getattr(r, t).ran for r in stats for t in tests):
            raise AnalysisError(_none_ran(stats, names, tests))
        tables = tuple(_table(t, stats, names) for t in tests)
        return Result(
            METHOD,
            _summary(stats, names, tests),
            tuple(_warnings(stats, names, tests)),
            (),
            tables,
            notes=(
                "A normality test cannot show that values are normal: with few values it "
                "rarely rejects, and with many it rejects departures too small to matter for "
                "t tests and ANOVA. A QQ plot shows how the values depart.",
            ),
        )


def _passed(test: TestResult) -> Cell:
    if not test.ran:
        return None
    return "No" if significant(test.p_value) else "Yes"


def _table(test: str, stats: Sequence[NormalityStats], names: Sequence[str]) -> ResultTable:
    columns = (
        ResultColumn("Group", Kind.TEXT),
        ResultColumn("n", Kind.INTEGER),
        ResultColumn(_STATISTICS[test]),
        ResultColumn("P value", Kind.P_VALUE),
        ResultColumn(f"Passed (P ≥ {ALPHA_TEXT})?", Kind.TEXT),
    )
    rows: list[tuple[Cell, ...]] = []
    for name, r in zip(names, stats, strict=True):
        t: TestResult = getattr(r, test)
        rows.append((name, r.n, t.statistic, t.p_value, _passed(t)))
    return ResultTable(_TABLE_TITLES[test], columns, tuple(rows))


def _summary(stats: Sequence[NormalityStats], names: Sequence[str], tests: Sequence[str]) -> str:
    failing: list[str] = []
    for name, r in zip(names, stats, strict=True):
        ran = [t for t in tests if getattr(r, t).ran]
        failed = [_SHORT[t] for t in ran if _passed(getattr(r, t)) == "No"]
        if failed and len(ran) > 1 and len(failed) == len(ran):
            failing.append(f"{name} (every test)")
        elif failed:
            failing.append(f"{name} ({name_list(failed)})")
    if not failing:
        return (
            f"No group departs significantly from a normal distribution (every P ≥ {ALPHA_TEXT})."
        )
    verb = "departs" if len(failing) == 1 else "depart"
    return (
        f"{name_list(failing)} {verb} significantly from a normal distribution (P < {ALPHA_TEXT})."
    )


def _short(test: TestResult) -> str:
    """ "Shapiro-Wilk", "D'Agostino-Pearson", ..."""
    return test.name.split(" (")[0].removesuffix(" omnibus")


def _reason(test: TestResult, name: str, n: int) -> str:
    short = _short(test)
    if test.status is Status.TOO_FEW:
        return f"{short} needs at least {test.min_n} values; {name} has {n}."
    return f"{short} takes at most {test.max_n} values; {name} has {n}."


def _warnings(
    stats: Sequence[NormalityStats], names: Sequence[str], tests: Sequence[str]
) -> list[str]:
    out: list[str] = []
    for name, r in zip(names, stats, strict=True):
        if r.n == 0:
            out.append(f"{name} has no values.")
            continue
        results: list[TestResult] = [getattr(r, t) for t in tests]
        constant = any(t.status is Status.CONSTANT for t in results)
        if len(results) > 1 and all(t.status is Status.TOO_FEW for t in results):
            first = min(results, key=lambda t: t.min_n)
            out.append(
                f"{name} has only {r.n} {'value' if r.n == 1 else 'values'}, too few for "
                f"any of the tests ({_short(first)} needs at least {first.min_n})."
            )
            continue
        out += [
            _reason(t, name, r.n) for t in results if t.status in (Status.TOO_FEW, Status.TOO_MANY)
        ]
        if constant:
            out.append(
                f"All values in {name} are the same, so no normality test applies. Check "
                "that the data are entered correctly."
            )
    return out


def _none_ran(stats: Sequence[NormalityStats], names: Sequence[str], tests: Sequence[str]) -> str:
    if all(r.n == 0 for r in stats):
        return "The ticked series have no values. Enter data or tick others."
    reasons = _warnings(stats, names, tests)
    return " ".join(["No normality test could run.", *reasons])


register(NormalityTests())
