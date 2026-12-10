"""The Wilcoxon matched-pairs signed-rank test analysis: two ticked series with the same
number of columns, values paired by row, two-sided. The result states whether the P
value is exact or from the normal approximation, and the actual confidence of the exact
interval (at least 95%)."""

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
    register,
)
from curvis.analysis.compare.common import (
    GroupComparison,
    group_values,
    number,
    p_text,
    pair_ps,
    significant,
)
from curvis.analysis.compare.wilcoxon import EXACT_CI_LIMIT, EXACT_LIMIT, METHOD, WilcoxonStats
from curvis.analysis.compare.wilcoxon import wilcoxon_signed_rank as wilcoxon_test
from curvis.analysis.result import Kind, Result, Value
from curvis.data import Table


@dataclass(frozen=True)
class WilcoxonParams(Params):
    pass


class WilcoxonSignedRank(GroupComparison):
    id = "wilcoxon_signed_rank"
    label = "&Wilcoxon signed-rank test"
    method = METHOD
    section = "Two groups"
    about = About(
        "two matched groups, ranks",
        "Use when comparing two matched groups (before and after, or pairs matched by row) "
        "whose differences are skewed or have outliers. For roughly normal differences, the "
        "paired t test has more power.",
        Hypothesis(
            "The differences are distributed symmetrically around 0.",
            "The pairs are independent. No normal distribution needed.",
        ),
    )
    params_type = WilcoxonParams
    min_groups = 2
    max_groups = 2

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        problem = super().check(table, inputs, params)
        if problem is not None:
            return problem
        a, b = self.selected(table, inputs)
        if a.n_replicates != b.n_replicates:
            return "For a Wilcoxon test, tick two series with the same number of columns."
        return None

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        a, b = (c.name for c in self.selected(table, inputs))
        return (
            f"{METHOD} of {b} against {a}, paired by row: the median of the differences "
            f"{b} − {a}, and an exact P value below {EXACT_LIMIT} pairs."
        )

    @staticmethod
    def run(inputs: AnalysisInputs, params: WilcoxonParams) -> Result:
        if len(inputs.series) != 2:
            raise AnalysisError("Tick exactly 2 series, then run the analysis again.")
        first, second = inputs.series
        a, b = group_values(first), group_values(second)
        if len(a) != len(b):
            raise AnalysisError("For a Wilcoxon test both series need the same number of columns.")
        r = wilcoxon_test(a, b)
        names = (first.name, second.name)
        if r.n_pairs == 0:
            raise AnalysisError(
                "The Wilcoxon test needs at least 1 complete pair (a row with a value in "
                "both series)."
            )
        if not r.defined:
            raise AnalysisError(
                f"{names[0]} and {names[1]} are equal in every pair, so the Wilcoxon test "
                "cannot be computed."
            )
        return Result(
            METHOD,
            _summary(r, names),
            tuple(_warnings(r)),
            tuple(_values(r, names)),
            notes=tuple(_notes(r)),
            pairs=pair_ps(inputs.series, [(0, 1, r.p_value)]),
        )


def _unbounded(r: WilcoxonStats) -> bool:
    return math.isinf(r.ci_lower) and math.isinf(r.ci_upper)


def _ci_text(r: WilcoxonStats) -> str:
    if _unbounded(r):
        return "95% CI not bounded with so few pairs"
    return f"95% CI {number(r.ci_lower)} to {number(r.ci_upper)}"


def _percent(level: float) -> str:
    """ "96.88%"; "95%"."""
    return f"{100 * level:.4g}%"


def _summary(r: WilcoxonStats, names: tuple[str, str]) -> str:
    a, b = names
    test = f"{p_text(r.p_value)}, {_ci_text(r)}"
    if not significant(r.p_value):
        return f"{b} and {a} do not differ significantly in the same row ({test})."
    direction = "higher" if r.sum_positive > r.sum_negative else "lower"
    return (
        f"{b} tends to be {direction} than {a} in the same row (median difference "
        f"{number(r.median_difference)}); the difference is statistically significant ({test})."
    )


MIN_SIGNIFICANT = 6
"""With fewer differing pairs, the smallest two-sided P value (2 / 2^n) is above 0.05."""


def _warnings(r: WilcoxonStats) -> list[str]:
    if r.n_ranked < MIN_SIGNIFICANT:
        pairs = "pair differs" if r.n_ranked == 1 else "pairs differ"
        return [
            f"Only {r.n_ranked} {pairs}. With fewer than {MIN_SIGNIFICANT} the two-sided "
            "P value cannot be below 0.05, whatever the data."
        ]
    return []


def _notes(r: WilcoxonStats) -> list[str]:
    notes: list[str] = []
    if r.exact:
        notes.append(
            "The P value is exact" + (", computed for the tied values." if r.ties else ".")
        )
    else:
        notes.append(
            "The P value uses the normal approximation with continuity correction, because "
            f"{EXACT_LIMIT} or more pairs differ."
        )
    if r.n_zero:
        rows = "pair is" if r.n_zero == 1 else "pairs are"
        notes.append(
            f"{r.n_zero} {rows} equal in both series (difference 0); the test leaves them "
            "out (Wilcoxon's method). The median and confidence interval include them."
        )
    if r.n_pairs < EXACT_CI_LIMIT:
        notes.append(
            "The 95% confidence interval is that of the Hodges-Lehmann estimate (the median "
            "of the averages of all pairs of differences). It is exact, so its actual "
            f"confidence is {_percent(r.ci_level)}: at least 95%, as close as the data allow."
        )
    else:
        notes.append(
            "The 95% confidence interval is that of the Hodges-Lehmann estimate (the median "
            "of the averages of all pairs of differences), from the normal approximation "
            f"because there are {EXACT_CI_LIMIT} or more pairs."
        )
    if _unbounded(r):
        notes.append(
            "With 5 or fewer pairs no interval bounded on either side has 95% confidence, so "
            "the interval is unbounded."
        )
    return notes


def _values(r: WilcoxonStats, names: tuple[str, str]) -> list[Value]:
    a, b = names
    return [
        Value("P value", r.p_value, Kind.P_VALUE),
        Value("P value method", "Exact" if r.exact else "Normal approximation", Kind.TEXT),
        Value("Sum of positive ranks", r.sum_positive, Kind.LABEL),
        Value("Sum of negative ranks", r.sum_negative, Kind.LABEL),
        Value(f"Median of differences ({b} − {a})", r.median_difference),
        Value("Hodges-Lehmann estimate", r.hl_estimate),
        Value("Lower 95% CI", r.ci_lower),
        Value("Upper 95% CI", r.ci_upper),
        Value("Actual confidence level", _percent(r.ci_level), Kind.TEXT),
        Value("Number of pairs", r.n_pairs, Kind.INTEGER),
        Value("Pairs with difference 0", r.n_zero, Kind.INTEGER),
    ]


register(WilcoxonSignedRank())
