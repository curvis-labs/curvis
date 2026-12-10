"""The Friedman test analysis: three or more ticked series with the same number of
columns, matched by row (each row a subject), followed by Dunn's test of every pair or
of each treatment against a control, Holm-adjusted."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from curvis.analysis.base import (
    About,
    AnalysisError,
    AnalysisInputs,
    Hypothesis,
    Params,
    input_param,
    param,
    register,
)
from curvis.analysis.compare.common import (
    FEW_VALUES,
    GroupComparison,
    group_values,
    name_list,
    number,
    p_text,
    pair_ps,
    significant,
)
from curvis.analysis.compare.friedman import DUNN, METHOD, FriedmanStats, dunn, friedman
from curvis.analysis.compare.kruskal import DunnComparison
from curvis.analysis.compare.kruskal_analysis import ALL_PAIRS, CONTROL, POSTHOC_CHOICES
from curvis.analysis.compare.rm_anova import complete_rows
from curvis.analysis.result import Cell, Kind, Result, ResultColumn, ResultTable, Value
from curvis.data import Table


@dataclass(frozen=True)
class FriedmanParams(Params):
    posthoc: str = param(ALL_PAIRS, "&Post-hoc test", choices=POSTHOC_CHOICES)
    control: str = param("", "&Control group", from_inputs=True, enabled_when=("posthoc", CONTROL))


class Friedman(GroupComparison):
    id = "friedman"
    label = "&Friedman test"
    method = METHOD
    section = "Three or more groups"
    about = About(
        "matched groups, ranks, post-hoc tests",
        "Use when comparing three or more matched groups (repeated measures, each row a "
        "subject) whose values are skewed or have outliers. For roughly normal data, "
        "repeated-measures one-way ANOVA has more power.",
        Hypothesis(
            "Within each subject, every ranking of the groups is equally likely.",
            "The subjects are independent. No normal distribution needed.",
        ),
    )
    params_type = FriedmanParams
    min_groups = 3

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        problem = super().check(table, inputs, params)
        if problem is not None:
            return problem
        if len({c.n_replicates for c in self.selected(table, inputs)}) > 1:
            return "For a Friedman test, tick series with the same number of columns."
        return None

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        assert isinstance(params, FriedmanParams)
        chosen = self.selected(table, inputs)
        start = (
            f"{METHOD} of {name_list([c.name for c in chosen])}, matched by row, followed by {DUNN}"
        )
        if params.posthoc == CONTROL:
            control = input_param(params, "control", [c.id for c in chosen])
            control_name = next((c.name for c in chosen if c.id == control), "")
            return f"{start} of each group against {control_name}, Holm-adjusted."
        return f"{start} of every pair, Holm-adjusted."

    @staticmethod
    def run(inputs: AnalysisInputs, params: FriedmanParams) -> Result:
        if len(inputs.series) < 3:
            raise AnalysisError("Tick at least 3 series, then run the analysis again.")
        groups = [group_values(s) for s in inputs.series]
        names = [s.name for s in inputs.series]
        if len({len(g) for g in groups}) > 1:
            raise AnalysisError(
                "For a Friedman test every series needs the same number of columns."
            )
        complete, _ = complete_rows(groups)
        if len(complete) < 2:
            raise AnalysisError(
                "The Friedman test needs at least 2 rows with a value in every series "
                f"(there {'is' if len(complete) == 1 else 'are'} {len(complete)})."
            )
        fr = friedman(groups)
        if not fr.defined:
            raise AnalysisError(
                "Every row has the same value in all series, so the Friedman test cannot "
                "be computed."
            )
        control: int | None = None
        if params.posthoc == CONTROL:
            ids = [s.id for s in inputs.series]
            control_id = input_param(params, "control", ids)
            control = ids.index(control_id) if control_id in ids else 0
        comparisons = dunn(fr, control)
        hits = sum(significant(c.p_value) for c in comparisons)
        verdict = (
            "differ significantly" if significant(fr.p_value) else "do not differ significantly"
        )
        test = f"Q({fr.df}) = {number(fr.q)}, {p_text(fr.p_value)}"
        verb = "is" if hits == 1 else "are"
        summary = (
            f"The groups {verdict} across the {fr.n_subjects} matched rows ({test}); {hits} "
            f"of {len(comparisons)} comparisons {verb} significant in {DUNN}."
        )
        family = "every pair" if control is None else f"each group against {names[control]}"
        notes = [
            "The Friedman P value uses the chi-square approximation.",
            f"Dunn's P values are adjusted with Holm's method for the {len(comparisons)} "
            f"comparisons of {family}.",
        ]
        if fr.ties:
            notes.append(
                "Values tied within a row get their average rank; Q is corrected for them."
            )
        warnings: list[str] = []
        if fr.n_incomplete:
            rows = "row was" if fr.n_incomplete == 1 else "rows were"
            warnings.append(
                f"{fr.n_incomplete} {rows} left out because of missing values: the Friedman "
                f"test needs a value in every series. The analysis uses the {fr.n_subjects} "
                "complete rows."
            )
        if fr.n_subjects < FEW_VALUES:
            warnings.append(
                f"Only {fr.n_subjects} complete rows. With fewer than {FEW_VALUES} subjects "
                "the test has little power."
            )
        values = (
            Value("P value", fr.p_value, Kind.P_VALUE),
            Value("Friedman Q", fr.q),
            Value("DF", fr.df, Kind.INTEGER),
            Value("Number of subjects (rows)", fr.n_subjects, Kind.INTEGER),
        )
        tables = (_groups_table(fr, names), _dunn_table(comparisons, names))
        pairs = pair_ps(inputs.series, [(c.i, c.j, c.p_value) for c in comparisons])
        return Result(
            METHOD, summary, tuple(warnings), values, tables, notes=tuple(notes), pairs=pairs
        )


def _groups_table(fr: FriedmanStats, names: Sequence[str]) -> ResultTable:
    columns = (
        ResultColumn("Group", Kind.TEXT),
        ResultColumn("Median"),
        ResultColumn("Rank sum"),
        ResultColumn("Mean rank"),
    )
    rows = tuple(
        (name, float(m), float(s), float(r))
        for name, m, s, r in zip(names, fr.medians, fr.rank_sums, fr.mean_ranks, strict=True)
    )
    return ResultTable("Groups", columns, rows)


def _dunn_table(comparisons: Sequence[DunnComparison], names: Sequence[str]) -> ResultTable:
    columns = (
        ResultColumn("Comparison", Kind.TEXT),
        ResultColumn("Mean rank difference"),
        ResultColumn("z"),
        ResultColumn("Unadjusted P value"),
        ResultColumn("Adjusted P value", Kind.P_VALUE),
    )
    rows: tuple[tuple[Cell, ...], ...] = tuple(
        (f"{names[c.j]} − {names[c.i]}", c.mean_rank_diff, c.z, c.p_unadjusted, c.p_value)
        for c in comparisons
    )
    return ResultTable(DUNN, columns, rows)


register(Friedman())
