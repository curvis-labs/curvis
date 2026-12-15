"""The two-way ANOVA analysis: two named factors from the table's category groups,
with interaction, and Tukey's test for each significant main effect.

Layout: the levels of the second factor are the category groups (named by the table's
``category_factor``); the levels of the first factor are the series inside them,
matched across categories by name (case-insensitive). Each cell is one series in one
category, with all values of its replicate columns. Series outside a category are not
used.

Repeated measures (since 1.5): each row is one subject, matched value by value (series
with several replicate columns are matched column by column, as in repeated-measures
one-way ANOVA). With the series repeated, each category holds its own subjects, measured
in every series; with the categories repeated, each series holds its own subjects,
measured in every category; with both repeated, a row is one subject in every cell.
A subject with a missing value is left out. See
:mod:`curvis.analysis.compare.two_way_rm_anova`.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from curvis.analysis.base import (
    About,
    Analysis,
    AnalysisError,
    AnalysisInputs,
    Hypothesis,
    InputChoice,
    Params,
    SeriesData,
    input_param,
    param,
    register,
)
from curvis.analysis.compare.anova import Comparison
from curvis.analysis.compare.common import (
    FEW_VALUES,
    GroupComparison,
    group_values,
    name_list,
    number,
    p_text,
    significant,
)
from curvis.analysis.compare.samples import Sample, sample
from curvis.analysis.compare.two_way_anova import (
    Effect,
    TwoWayStats,
    tukey_marginal,
    two_way_anova,
)
from curvis.analysis.compare.two_way_comparisons import (
    METHOD_NAMES,
    CellComparisons,
    Compare,
    ComparisonType,
    Correction,
    allowed,
    two_way_comparisons,
)
from curvis.analysis.compare.two_way_rm_anova import (
    Repeated,
    RMEffect,
    TwoWayRMStats,
    rm_comparisons,
    tukey_marginal_rm,
    two_way_rm_anova,
)
from curvis.analysis.result import (
    Cell,
    CellMeans,
    Kind,
    PairP,
    Result,
    ResultColumn,
    ResultTable,
    Value,
)
from curvis.data import Table, name_key, series

METHOD = "Two-way ANOVA"
RM_METHOD = "Repeated-measures two-way ANOVA"
GG = "Greenhouse-Geisser correction"
TUKEY = "Tukey's multiple comparisons test"
SS_TYPE = "Type III sums of squares"
DEFAULT_FACTOR = "Group"

ORDINARY = "ordinary"
RM_SERIES = "rm_series"
RM_CATEGORIES = "rm_categories"
RM_BOTH = "rm_both"
DESIGN_CHOICES = (
    (ORDINARY, "Ordinary: different subjects in every cell"),
    (RM_SERIES, "Series repeated: each row of a category is one subject"),
    (RM_CATEGORIES, "Categories repeated: each row of a series is one subject"),
    (RM_BOTH, "Both repeated: each row is one subject in every cell"),
)
REPEATED_OF: dict[str, Repeated] = {RM_SERIES: "a", RM_CATEGORIES: "b", RM_BOTH: "both"}
LOW_EPSILON = 0.75
"""Below this Greenhouse-Geisser epsilon, sphericity looks violated."""

MAIN_EFFECTS = "main"
COMPARE_CHOICES = (
    (MAIN_EFFECTS, "Main effects only (Tukey for each significant factor)"),
    ("within_b", "Series within each category"),
    ("within_a", "Categories within each series"),
    ("all_cells", "Every cell with every other cell"),
)
PAIRS = "pairs"
CONTROL = "control"
COMPARE_WITH_CHOICES = ((PAIRS, "Every other one"), (CONTROL, "A control"))
AUTO = "auto"
CORRECTION_CHOICES = (
    (AUTO, "Tukey for pairs, Dunnett for a control"),
    ("sidak", "Šídák"),
    ("bonferroni", "Bonferroni"),
)


@dataclass(frozen=True)
class TwoWayParams(Params):
    factor_name: str = param(DEFAULT_FACTOR, "Name of the first &factor", advanced=True)
    design: str = param(ORDINARY, "De&sign", choices=DESIGN_CHOICES)
    comparisons: str = param(MAIN_EFFECTS, "&Multiple comparisons", choices=COMPARE_CHOICES)
    compare_with: str = param(PAIRS, "Compare each &with", choices=COMPARE_WITH_CHOICES)
    control: str = param(
        "",
        "&Control (series and category)",
        from_inputs=True,
        enabled_when=("compare_with", CONTROL),
    )
    correction: str = param(AUTO, "C&orrection", advanced=True, choices=CORRECTION_CHOICES)
    one_family: bool = param(
        False, "One famil&y for all categories or series (Šídák or Bonferroni)", advanced=True
    )
    sphericity: bool = param(
        False, "Assume s&phericity (repeated measures, no Greenhouse-Geisser)", advanced=True
    )


@dataclass(frozen=True)
class Layout:
    """How ticked series form the cells of a two-way design."""

    levels_a: tuple[str, ...]
    """Series names, in order of first appearance."""
    levels_b: tuple[str, ...]
    """Category names, in table order."""
    cells: tuple[tuple[int, ...], ...]
    """cells[i][j]: index of the series of level i in category j."""


def layout(entries: Sequence[tuple[str, str]]) -> Layout | str:
    """The two-way layout of (series name, category name) pairs, or why there is none
    (one short sentence)."""
    levels_a: list[str] = []
    levels_b: list[str] = []
    keys_a: dict[str, int] = {}
    keys_b: dict[str, int] = {}
    found: dict[tuple[int, int], int] = {}
    for index, (name, category) in enumerate(entries):
        ka, kb = name_key(name), name_key(category)
        if ka not in keys_a:
            keys_a[ka] = len(levels_a)
            levels_a.append(name)
        if kb not in keys_b:
            keys_b[kb] = len(levels_b)
            levels_b.append(category)
        cell = (keys_a[ka], keys_b[kb])
        if cell in found:
            return f"{category} has two series named {name}. Rename one of them."
        found[cell] = index
    if len(levels_b) < 2:
        return "Tick series in at least 2 category groups."
    if len(levels_a) < 2:
        return "Tick at least 2 series in each category group."
    for i, a in enumerate(levels_a):
        for j, b in enumerate(levels_b):
            if (i, j) not in found:
                return f"{b} has no series named {a}. Each category needs the same series."
    cells = tuple(tuple(found[(i, j)] for j in range(len(levels_b))) for i in range(len(levels_a)))
    return Layout(tuple(levels_a), tuple(levels_b), cells)


class TwoWayAnova(GroupComparison):
    id = "two_way_anova"
    label = "T&wo-way ANOVA"
    method = METHOD
    section = "Three or more groups"
    about = About(
        "two factors, interaction",
        "Use when the groups differ in two ways at once, such as treatment and sex, and you "
        "want to know if the factors interact.",
        Hypothesis(
            "Three hypotheses: neither factor changes the mean, and the effect of one factor "
            "does not depend on the other (no interaction).",
            "Values are independent and roughly normal in every combination of the factors, "
            "with similar SDs.",
        ),
        option="design",
        by_option={
            ORDINARY: Hypothesis(
                "Three hypotheses: neither factor changes the mean, and the effect of one "
                "factor does not depend on the other (no interaction).",
                "Values are independent and roughly normal in every combination of the "
                "factors, with similar SDs.",
            ),
            RM_SERIES: Hypothesis(
                "Three hypotheses: neither factor changes the mean, and the effect of one "
                "factor does not depend on the other (no interaction).",
                "Each category holds its own subjects, one per row, and each row is measured "
                "in every series (for example time points as series). Values are roughly "
                "normal. The correction allows for unequal variances of the differences.",
            ),
            RM_CATEGORIES: Hypothesis(
                "Three hypotheses: neither factor changes the mean, and the effect of one "
                "factor does not depend on the other (no interaction).",
                "Each series holds its own subjects, one per row, and each row is measured "
                "in every category (for example time points as categories). Values are "
                "roughly normal. The correction allows for unequal variances of the "
                "differences.",
            ),
            RM_BOTH: Hypothesis(
                "Three hypotheses: neither factor changes the mean, and the effect of one "
                "factor does not depend on the other (no interaction).",
                "Each row is one subject measured in every series of every category. Values "
                "are roughly normal. The correction allows for unequal variances of the "
                "differences.",
            ),
        },
    )
    params_type = TwoWayParams
    min_groups = 4

    def candidates(self, table: Table) -> list[InputChoice]:
        names = {c.id: c.name for c in table.category_groups}
        out: list[InputChoice] = []
        for s in series(table):
            if s.category_id is None:
                continue
            n = sum(int(np.count_nonzero(~np.isnan(table.column(c).values))) for c in s.column_ids)
            label = f"{s.name} ({names[s.category_id]})"
            out.append(InputChoice(s.group_id or s.column_ids[0], label, n, s.column_ids))
        return out

    def _entries(self, table: Table, inputs: Sequence[str]) -> list[tuple[str, str]]:
        names = {c.id: c.name for c in table.category_groups}
        wanted = set(inputs)
        return [
            (s.name, names[s.category_id])
            for s in series(table)
            if s.category_id is not None and (s.group_id or s.column_ids[0]) in wanted
        ]

    def problem(self, table: Table) -> str | None:
        found = layout(self._entries(table, [c.id for c in self.candidates(table)]))
        if isinstance(found, str):
            return (
                "Needs at least 2 category groups that each hold the same 2 or more series "
                "(use Set category)."
            )
        return None

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        found = layout(self._entries(table, inputs))
        if isinstance(found, str):
            return found
        assert isinstance(params, TwoWayParams)
        if params.design != ORDINARY:
            wanted = set(inputs)
            # The layout numbers the ticked series in table order, as candidates lists them.
            ticked = [c for c in self.candidates(table) if c.id in wanted]
            for group in _subject_groups(found, params.design):
                widths = {ticked[index].n_replicates for index in group}
                if len(widths) > 1:
                    return (
                        "For repeated measures, the series measured on the same subjects "
                        "need the same number of columns."
                    )
        return _options_problem(params)

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        assert isinstance(params, TwoWayParams)
        found = layout(self._entries(table, inputs))
        factor_a = _factor_name(params)
        if isinstance(found, str):
            return f"{METHOD} of {factor_a} and {table.category_factor}."
        method = METHOD
        if params.design != ORDINARY:
            method = RM_METHOD + ("" if params.sphericity else f" with the {GG}")
        return (
            f"{method} ({SS_TYPE}) of {factor_a} ({name_list(found.levels_a)}) and "
            f"{table.category_factor} ({name_list(found.levels_b)}) with their interaction, "
            f"followed by {_followed_by(params, factor_a, table.category_factor)}."
        )

    def gather(self, table: Table, analysis: Analysis) -> AnalysisInputs:
        data = super().gather(table, analysis)
        names = {c.id: c.name for c in table.category_groups}
        # The series' own name (the dialog lists it with its category) and its category.
        own = {
            s.group_id or s.column_ids[0]: (s.name, names.get(s.category_id or "", ""))
            for s in series(table)
        }
        tagged = []
        for s in data.series:
            name, category = own[s.id]
            tagged.append(SeriesData(s.id, name, s.columns, category))
        return AnalysisInputs(
            data.table_name, data.n_rows, tuple(tagged), data.x, data.x_name, table.category_factor
        )

    @staticmethod
    def run(inputs: AnalysisInputs, params: TwoWayParams) -> Result:
        entries = [(s.name, s.category) for s in inputs.series]
        if any(not c for _n, c in entries):
            raise AnalysisError("Every ticked series must be in a category group.")
        found = layout(entries)
        if isinstance(found, str):
            raise AnalysisError(found)
        factor_a = _factor_name(params)
        factor_b = inputs.category_factor or "Category"
        cells = [[group_values(inputs.series[index]) for index in row] for row in found.cells]
        if params.design != ORDINARY:
            return _run_repeated(inputs, params, found, cells, factor_a, factor_b)
        for i, row in enumerate(cells):
            for j, cell in enumerate(row):
                if not (cell == cell).any():
                    raise AnalysisError(
                        f"{found.levels_a[i]} in {found.levels_b[j]} has no values. "
                        "Enter data or untick it."
                    )
        n_cells = len(found.levels_a) * len(found.levels_b)
        if sum(int(np.count_nonzero(v == v)) for row in cells for v in row) <= n_cells:
            raise AnalysisError(
                "Each cell has only one value, so there is no variation within cells to "
                "test against. Add replicates."
            )
        stats = two_way_anova(cells)
        if not stats.defined:
            raise AnalysisError(
                "The values do not vary within any cell, so the ANOVA cannot be computed."
            )
        interaction = f"{factor_a} × {factor_b}"
        effects = ((factor_a, stats.a), (factor_b, stats.b), (interaction, stats.interaction))
        posthoc: list[ResultTable] = []
        for factor, effect, key, levels in (
            (factor_a, stats.a, "a", found.levels_a),
            (factor_b, stats.b, "b", found.levels_b),
        ):
            if significant(effect.p_value):
                posthoc.append(_tukey_table(factor, tukey_marginal(stats, key), levels))
        summary = _summary(effects, stats.df_residual, len(posthoc))
        pairs: tuple[PairP, ...] = ()
        if params.comparisons != MAIN_EFFECTS:
            problem = _options_problem(params)
            if problem is not None:
                raise AnalysisError(problem)
            compare, type_, correction = _options(params)
            control = -1
            if type_ == CONTROL:
                ids = [s.id for s in inputs.series]
                control_id = input_param(params, "control", ids)
                index = ids.index(control_id) if control_id in ids else 0
                ci, cj = next(
                    (i, j)
                    for i, row in enumerate(found.cells)
                    for j, x in enumerate(row)
                    if x == index
                )
                control = {"within_b": ci, "within_a": cj}.get(
                    compare, ci * len(found.levels_b) + cj
                )
            found_cmp = two_way_comparisons(
                stats, compare, type_, correction, control, params.one_family
            )
            posthoc.append(_comparisons_table(found_cmp, found, factor_a, factor_b))
            by_factor = factor_b if compare == "within_b" else factor_a
            summary += " " + _comparisons_summary(found_cmp, by_factor)
            if compare != "all_cells":
                pairs = _pairs(found_cmp, found, inputs.series)
        warnings = _warnings(stats, found, factor_a, factor_b, interaction)
        values = (
            Value(f"P value, {factor_a}", stats.a.p_value, Kind.P_VALUE),
            Value(f"P value, {factor_b}", stats.b.p_value, Kind.P_VALUE),
            Value(f"P value, {interaction}", stats.interaction.p_value, Kind.P_VALUE),
            Value("DF residual", stats.df_residual, Kind.INTEGER),
        )
        tables = (
            _anova_table(effects, stats),
            _cells_table(stats, found, factor_a, factor_b),
            *posthoc,
        )
        return Result(
            f"{METHOD} ({SS_TYPE})",
            summary,
            tuple(warnings),
            values,
            tables,
            cells=_cell_means(stats, found, factor_a, factor_b),
            pairs=pairs,
        )


def _factor_name(params: TwoWayParams) -> str:
    return params.factor_name.strip() or DEFAULT_FACTOR


def _effect_text(effect: Effect, df_residual: int) -> str:
    return f"F({effect.df}, {df_residual}) = {number(effect.f)}, {p_text(effect.p_value)}"


def _verdict(effect: Effect) -> str:
    return "is significant" if significant(effect.p_value) else "is not significant"


def _summary(effects: Sequence[tuple[str, Effect]], df_residual: int, posthoc: int) -> str:
    """ "Group is significant (…); Sex is not significant (…); the interaction is not
    significant (…)." plus a note on the Tukey tests shown."""
    (a_name, a), (b_name, b), (_ab_name, ab) = effects
    text = (
        f"{a_name} {_verdict(a)} ({_effect_text(a, df_residual)}); "
        f"{b_name} {_verdict(b)} ({_effect_text(b, df_residual)}); "
        f"the interaction {_verdict(ab)} ({_effect_text(ab, df_residual)})."
    )
    if posthoc:
        text += f" {TUKEY} compares the levels of each significant factor."
    return text


def _warnings(
    stats: TwoWayStats, found: Layout, factor_a: str, factor_b: str, interaction: str
) -> list[str]:
    out: list[str] = []
    if significant(stats.interaction.p_value) and (
        significant(stats.a.p_value) or significant(stats.b.p_value)
    ):
        out.append(
            f"The interaction is significant: the effect of {factor_a} depends on "
            f"{factor_b}. Read the main effects and their comparisons with care, and look "
            "at the interaction plot."
        )
    for i, row in enumerate(stats.cells):
        for j, s in enumerate(row):
            name = f"{found.levels_a[i]} in {found.levels_b[j]}"
            if s.n < FEW_VALUES:
                values = "value" if s.n == 1 else "values"
                out.append(
                    f"{name} has only {s.n} {values}. With fewer than {FEW_VALUES} values per "
                    "cell the test has little power and its assumptions cannot be checked."
                )
            elif s.ss == 0:
                out.append(
                    f"All values in {name} are the same (SD = 0). Check that the data are "
                    "entered correctly; the test assumes the values vary."
                )
    return out


def _anova_table(effects: Sequence[tuple[str, Effect]], stats: TwoWayStats) -> ResultTable:
    columns = (
        ResultColumn("Source", Kind.TEXT),
        ResultColumn("SS"),
        ResultColumn("DF", Kind.INTEGER),
        ResultColumn("MS"),
        ResultColumn("F"),
        ResultColumn("P value", Kind.P_VALUE),
    )
    rows: list[tuple[Cell, ...]] = [(name, e.ss, e.df, e.ms, e.f, e.p_value) for name, e in effects]
    rows.append(("Residual", stats.ss_residual, stats.df_residual, stats.ms_residual, None, None))
    return ResultTable(f"ANOVA table ({SS_TYPE})", columns, tuple(rows))


def _sem(s: Sample) -> float:
    return s.sd / math.sqrt(s.n) if s.n >= 2 else math.nan


def _cells_table(stats: TwoWayStats, found: Layout, factor_a: str, factor_b: str) -> ResultTable:
    columns = (
        ResultColumn(factor_a, Kind.TEXT),
        ResultColumn(factor_b, Kind.TEXT),
        ResultColumn("n", Kind.INTEGER),
        ResultColumn("Mean"),
        ResultColumn("SD"),
    )
    rows = tuple(
        (found.levels_a[i], found.levels_b[j], s.n, s.mean, s.sd)
        for i, row in enumerate(stats.cells)
        for j, s in enumerate(row)
    )
    return ResultTable("Cells", columns, rows)


def _tukey_table(
    factor: str, comparisons: Sequence[Comparison], levels: Sequence[str]
) -> ResultTable:
    columns = (
        ResultColumn("Comparison", Kind.TEXT),
        ResultColumn("Mean difference"),
        ResultColumn("Lower 95% CI"),
        ResultColumn("Upper 95% CI"),
        ResultColumn("q"),
        ResultColumn("Adjusted P value", Kind.P_VALUE),
    )
    rows = tuple(
        (
            f"{levels[c.j]} − {levels[c.i]}",
            c.difference,
            c.ci_lower,
            c.ci_upper,
            c.statistic,
            c.p_value,
        )
        for c in comparisons
    )
    return ResultTable(f"{TUKEY}: {factor}", columns, rows)


def _cell_means(stats: TwoWayStats, found: Layout, factor_a: str, factor_b: str) -> CellMeans:
    return CellMeans(
        factor_a,
        factor_b,
        found.levels_a,
        found.levels_b,
        tuple(tuple(s.n for s in row) for row in stats.cells),
        tuple(tuple(s.mean for s in row) for row in stats.cells),
        tuple(tuple(s.sd for s in row) for row in stats.cells),
        tuple(tuple(_sem(s) for s in row) for row in stats.cells),
    )


def _options(params: TwoWayParams) -> tuple[Compare, ComparisonType, Correction]:
    compare: Compare = params.comparisons  # type: ignore[assignment]
    type_: ComparisonType = "control" if params.compare_with == CONTROL else "pairs"
    if params.correction == AUTO and params.design != ORDINARY and compare == "all_cells":
        # All cells mix error terms after repeated measures: Šídák by default.
        correction: Correction = "sidak"
    elif params.correction == AUTO:
        correction = "dunnett" if type_ == CONTROL else "tukey"
    else:
        correction = params.correction  # type: ignore[assignment]
    return compare, type_, correction


def _options_problem(params: TwoWayParams) -> str | None:
    """Why the comparison options do not go together, or None."""
    if params.comparisons == MAIN_EFFECTS:
        return None
    compare, type_, correction = _options(params)
    return allowed(type_, correction, compare, params.one_family, params.design != ORDINARY)


def _followed_by(params: TwoWayParams, factor_a: str, factor_b: str) -> str:
    if params.comparisons == MAIN_EFFECTS or _options_problem(params) is not None:
        return f"{TUKEY} for each significant factor"
    compare, type_, correction = _options(params)
    what = {
        "within_b": f"{factor_a} within each level of {factor_b}",
        "within_a": f"{factor_b} within each level of {factor_a}",
        "all_cells": "every cell",
    }[compare]
    against = "against a control" if type_ == CONTROL else "in pairs"
    return f"{METHOD_NAMES[correction]} of {what} {against}"


def _level_name(found: Layout, compare: Compare, index: int) -> str:
    if compare == "within_b":
        return found.levels_a[index]
    if compare == "within_a":
        return found.levels_b[index]
    b = len(found.levels_b)
    return f"{found.levels_a[index // b]}: {found.levels_b[index % b]}"


def _by_name(found: Layout, compare: Compare, by: int) -> str:
    if compare == "within_b":
        return found.levels_b[by]
    if compare == "within_a":
        return found.levels_a[by]
    return ""


def _comparisons_table(
    result: CellComparisons,
    found: Layout,
    factor_a: str,
    factor_b: str,
    *,
    with_df: bool = False,
) -> ResultTable:
    compare = result.compare
    by_heading = {"within_b": factor_b, "within_a": factor_a}.get(compare)
    columns = (
        *((ResultColumn(by_heading, Kind.TEXT),) if by_heading else ()),
        ResultColumn("Comparison", Kind.TEXT),
        ResultColumn("Mean difference"),
        ResultColumn("Lower 95% CI"),
        ResultColumn("Upper 95% CI"),
        ResultColumn("t"),
        *((ResultColumn("DF"),) if with_df else ()),
        ResultColumn("Adjusted P value", Kind.P_VALUE),
    )
    rows = tuple(
        (
            *((_by_name(found, compare, c.by),) if by_heading else ()),
            f"{_level_name(found, compare, c.j)} − {_level_name(found, compare, c.i)}",
            c.difference,
            c.ci_lower,
            c.ci_upper,
            c.t,
            *((c.df,) if with_df else ()),
            c.p_value,
        )
        for c in result.rows
    )
    what = {
        "within_b": f"{factor_a} within each {factor_b}",
        "within_a": f"{factor_b} within each {factor_a}",
        "all_cells": "all cells",
    }[compare]
    return ResultTable(f"{result.method}: {what}", columns, rows)


def _comparisons_summary(result: CellComparisons, by_factor: str) -> str:
    """ "2 of 4 comparisons are significant (Šídák's multiple comparisons test, one
    family of 4)." """
    hits = sum(1 for c in result.rows if significant(c.p_value))
    total = len(result.rows)
    verb = "is" if total == 1 or hits == 1 else "are"
    m = result.comparisons_per_family
    if result.compare == "all_cells":
        family = ""
    elif result.one_family:
        family = f", one family of {m}"
    elif m == 1:
        family = f", one comparison for each {by_factor}, so not adjusted"
    else:
        family = f", a family of {m} for each {by_factor}"
    word = "comparison" if total == 1 else "comparisons"
    return f"{hits} of {total} {word} {verb} significant ({result.method}{family})."


def _pairs(
    result: CellComparisons, found: Layout, series: Sequence[SeriesData]
) -> tuple[PairP, ...]:
    """The comparisons as pairs of series (each cell is one series), for brackets."""

    def cell(by: int, level: int) -> int:
        if result.compare == "within_b":
            return found.cells[level][by]
        return found.cells[by][level]

    return tuple(
        PairP(series[cell(c.by, c.i)].id, series[cell(c.by, c.j)].id, c.p_value)
        for c in result.rows
    )


# --- Repeated measures --------------------------------------------------------------


def _subject_groups(found: Layout, design: str) -> list[list[int]]:
    """Indices (into the layout's series) of the series measured on the same subjects."""
    a, b = len(found.levels_a), len(found.levels_b)
    if design == RM_SERIES:
        return [[found.cells[i][j] for i in range(a)] for j in range(b)]
    if design == RM_CATEGORIES:
        return [list(found.cells[i]) for i in range(a)]
    return [[index for row in found.cells for index in row]]


def _subjects_word(design: str, factor_a: str, factor_b: str) -> str:
    if design == RM_SERIES:
        return f"each {factor_b}"
    if design == RM_CATEGORIES:
        return f"each {factor_a}"
    return "the table"


def _run_repeated(
    inputs: AnalysisInputs,
    params: TwoWayParams,
    found: Layout,
    cells: list[list[np.ndarray]],
    factor_a: str,
    factor_b: str,
) -> Result:
    repeated = REPEATED_OF[params.design]
    for group in _subject_groups(found, params.design):
        if len({len(inputs.series[index].columns) for index in group}) > 1:
            raise AnalysisError(
                "For repeated measures, the series measured on the same subjects need the "
                "same number of columns."
            )
    try:
        stats = two_way_rm_anova(cells, repeated)
    except ValueError:
        where = _subjects_word(params.design, factor_a, factor_b)
        raise AnalysisError(
            f"Repeated measures needs complete rows (a value in every matched series) in "
            f"{where}, and more subjects than groups. Enter data or choose another design."
        ) from None
    effects_all = (stats.a, stats.b, stats.interaction)
    if not any(e.defined for e in effects_all):
        raise AnalysisError(
            "Each subject differs from the others by the same amount in every cell, so "
            "nothing is left to test against."
        )
    corrected = not params.sphericity
    interaction = f"{factor_a} × {factor_b}"
    named = ((factor_a, stats.a), (factor_b, stats.b), (interaction, stats.interaction))

    def shown_p(e: RMEffect) -> float:
        return e.gg_p_value if corrected else e.p_value

    posthoc: list[ResultTable] = []
    for factor, effect, key, levels in (
        (factor_a, stats.a, "a", found.levels_a),
        (factor_b, stats.b, "b", found.levels_b),
    ):
        if significant(shown_p(effect)):
            posthoc.append(_tukey_table(factor, tukey_marginal_rm(stats, key), levels))
    parts = [
        f"{name} {_rm_verdict(e, corrected)} ({_rm_effect_text(e, corrected)})"
        for name, e in named[:2]
    ]
    summary = (
        f"{parts[0]}; {parts[1]}; the interaction "
        f"{_rm_verdict(stats.interaction, corrected)} "
        f"({_rm_effect_text(stats.interaction, corrected)})."
    )
    if posthoc:
        summary += f" {TUKEY} compares the levels of each significant factor."
    pairs: tuple[PairP, ...] = ()
    if params.comparisons != MAIN_EFFECTS:
        problem = _options_problem(params)
        if problem is not None:
            raise AnalysisError(problem)
        compare, type_, correction = _options(params)
        control = _control_index(inputs, params, found, compare, type_)
        found_cmp = rm_comparisons(stats, compare, type_, correction, control, params.one_family)
        posthoc.append(_comparisons_table(found_cmp, found, factor_a, factor_b, with_df=True))
        by_factor = factor_b if compare == "within_b" else factor_a
        summary += " " + _comparisons_summary(found_cmp, by_factor)
        if compare != "all_cells":
            pairs = _pairs(found_cmp, found, inputs.series)
    warnings = _rm_warnings(stats, params, factor_a, factor_b, interaction, shown_p)
    values: list[Value] = []
    for name, e in named:
        values.append(Value(f"P value, {name}", shown_p(e), Kind.P_VALUE))
    for key, (name, e) in zip(("a", "b", "interaction"), named, strict=True):
        if key == "interaction" or not stats.between(key):
            values.append(Value(f"Greenhouse-Geisser epsilon, {name}", e.epsilon))
    values.append(Value("Number of subjects", sum(stats.n_subjects), Kind.INTEGER))
    method = f"{RM_METHOD} ({SS_TYPE}, {GG})" if corrected else f"{RM_METHOD} ({SS_TYPE})"
    tables = (
        _rm_anova_table(stats, named),
        _rm_cells_table(stats, found, factor_a, factor_b),
        *posthoc,
    )
    return Result(
        method,
        summary,
        tuple(warnings),
        tuple(values),
        tables,
        cells=_rm_cell_means(stats, found, factor_a, factor_b),
        pairs=pairs,
    )


def _control_index(
    inputs: AnalysisInputs,
    params: TwoWayParams,
    found: Layout,
    compare: Compare,
    type_: ComparisonType,
) -> int:
    if type_ != CONTROL:
        return -1
    ids = [s.id for s in inputs.series]
    control_id = input_param(params, "control", ids)
    index = ids.index(control_id) if control_id in ids else 0
    ci, cj = next(
        (i, j) for i, row in enumerate(found.cells) for j, x in enumerate(row) if x == index
    )
    return {"within_b": ci, "within_a": cj}.get(compare, ci * len(found.levels_b) + cj)


def _df_text(df: float) -> str:
    return str(int(df)) if float(df).is_integer() else number(df)


def _rm_effect_text(e: RMEffect, corrected: bool) -> str:
    if not e.defined:
        return "no variation left to test against"
    if corrected and e.epsilon != 1:
        df1, df2, p = e.epsilon * e.df, e.epsilon * e.df_error, e.gg_p_value
    else:
        df1, df2, p = e.df, e.df_error, e.p_value
    return f"F({_df_text(df1)}, {_df_text(df2)}) = {number(e.f)}, {p_text(p)}"


def _rm_verdict(e: RMEffect, corrected: bool) -> str:
    if not e.defined:
        return "cannot be tested"
    p = e.gg_p_value if corrected else e.p_value
    return "is significant" if significant(p) else "is not significant"


def _rm_warnings(
    stats: TwoWayRMStats,
    params: TwoWayParams,
    factor_a: str,
    factor_b: str,
    interaction: str,
    shown_p: Callable[[RMEffect], float],
) -> list[str]:
    out: list[str] = []
    if stats.n_incomplete:
        subjects = "subject was" if stats.n_incomplete == 1 else "subjects were"
        out.append(
            f"{stats.n_incomplete} {subjects} left out because of missing values: repeated "
            f"measures needs a value in every matched series. The analysis uses the "
            f"{sum(stats.n_subjects)} complete subjects."
        )
    fewest = min(stats.n_subjects)
    if fewest < FEW_VALUES:
        out.append(
            f"Only {fewest} complete subjects in a group. With fewer than {FEW_VALUES} "
            "subjects the test has little power and its assumptions cannot be checked."
        )
    if significant(shown_p(stats.interaction)) and (
        significant(shown_p(stats.a)) or significant(shown_p(stats.b))
    ):
        out.append(
            f"The interaction is significant: the effect of {factor_a} depends on "
            f"{factor_b}. Read the main effects and their comparisons with care, and look "
            "at the interaction plot."
        )
    low = [
        name
        for name, e in ((factor_a, stats.a), (factor_b, stats.b), (interaction, stats.interaction))
        if e.defined and e.epsilon < LOW_EPSILON
    ]
    if low:
        if params.sphericity:
            out.append(
                f"Greenhouse-Geisser epsilon is below {number(LOW_EPSILON)} for "
                f"{name_list(low)}, so the variances of the differences look unequal "
                "(sphericity is violated) and the P values may be too small. Turn off "
                "Assume sphericity."
            )
        elif params.comparisons != MAIN_EFFECTS:
            out.append(
                f"Greenhouse-Geisser epsilon is below {number(LOW_EPSILON)} for "
                f"{name_list(low)}. The correction applies to the ANOVA table only; the "
                "multiple comparisons assume sphericity, so read their P values with care."
            )
    return out


def _rm_anova_table(stats: TwoWayRMStats, named: Sequence[tuple[str, RMEffect]]) -> ResultTable:
    columns = (
        ResultColumn("Source", Kind.TEXT),
        ResultColumn("SS"),
        ResultColumn("DF", Kind.INTEGER),
        ResultColumn("MS"),
        ResultColumn("F"),
        ResultColumn("P value", Kind.P_VALUE),
        ResultColumn("GG epsilon"),
        ResultColumn("P value (GG)", Kind.P_VALUE),
    )
    (name_a, ea), (name_b, eb), (name_ab, eab) = named
    rows: list[tuple[Cell, ...]] = []

    def effect_row(name: str, e: RMEffect, between: bool) -> tuple[Cell, ...]:
        eps: Cell = None if between else e.epsilon
        gg: Cell = None if between else e.gg_p_value
        return (name, e.ss, e.df, e.ms, e.f, e.p_value, eps, gg)

    def error_row(name: str, e: RMEffect) -> tuple[Cell, ...]:
        return (name, e.ss_error, e.df_error, e.ms_error, None, None, None, None)

    if stats.repeated == "both":
        empty: tuple[Cell, ...] = (None,) * 5
        rows.append(("Subjects", stats.ss_subjects, stats.df_subjects, *empty))
        rows.append(effect_row(name_a, ea, False))
        rows.append(error_row(f"{name_a} × Subjects", ea))
        rows.append(effect_row(name_b, eb, False))
        rows.append(error_row(f"{name_b} × Subjects", eb))
        rows.append(effect_row(name_ab, eab, False))
        rows.append(error_row(f"{name_ab} × Subjects", eab))
    else:
        g_name, g = (name_b, eb) if stats.repeated == "a" else (name_a, ea)
        w_name, w = (name_a, ea) if stats.repeated == "a" else (name_b, eb)
        rows.append(effect_row(g_name, g, True))
        rows.append(error_row(f"Subjects (within {g_name})", g))
        rows.append(effect_row(w_name, w, False))
        rows.append(effect_row(name_ab, eab, False))
        rows.append(error_row(f"{w_name} × Subjects (within {g_name})", w))
    return ResultTable(f"ANOVA table ({SS_TYPE})", columns, tuple(rows))


def _rm_cell_stats(stats: TwoWayRMStats) -> list[list[tuple[int, float, float]]]:
    """(n, mean, SD) of each cell, from the complete subjects."""
    a, b = stats.levels_a, stats.levels_b
    out: list[list[tuple[int, float, float]]] = []
    for i in range(a):
        row = []
        for j in range(b):
            if stats.repeated == "a":
                values = stats.groups[j][:, i]
            elif stats.repeated == "b":
                values = stats.groups[i][:, j]
            else:
                values = stats.groups[0][:, i * b + j]
            s = sample(values)
            row.append((s.n, float(stats.cell_means[i, j]), s.sd))
        out.append(row)
    return out


def _rm_cells_table(
    stats: TwoWayRMStats, found: Layout, factor_a: str, factor_b: str
) -> ResultTable:
    columns = (
        ResultColumn(factor_a, Kind.TEXT),
        ResultColumn(factor_b, Kind.TEXT),
        ResultColumn("n", Kind.INTEGER),
        ResultColumn("Mean"),
        ResultColumn("SD"),
    )
    cs = _rm_cell_stats(stats)
    rows = tuple(
        (found.levels_a[i], found.levels_b[j], *cs[i][j])
        for i in range(stats.levels_a)
        for j in range(stats.levels_b)
    )
    return ResultTable("Cells (complete subjects)", columns, rows)


def _rm_cell_means(stats: TwoWayRMStats, found: Layout, factor_a: str, factor_b: str) -> CellMeans:
    cs = _rm_cell_stats(stats)
    return CellMeans(
        factor_a,
        factor_b,
        found.levels_a,
        found.levels_b,
        tuple(tuple(c[0] for c in row) for row in cs),
        tuple(tuple(c[1] for c in row) for row in cs),
        tuple(tuple(c[2] for c in row) for row in cs),
        tuple(tuple(c[2] / math.sqrt(c[0]) if c[0] >= 2 else math.nan for c in row) for row in cs),
    )


register(TwoWayAnova())
