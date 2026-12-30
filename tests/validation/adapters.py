"""Adapters: run the Curvis function that a fixture's ``analysis`` names.

An adapter takes the fixture's decoded inputs and returns a mapping with the same
output names as the fixture's ``expected``. Register one per R fixture script.
"""

from collections.abc import Callable, Mapping
from typing import Any

import numpy.typing as npt

from curvis.data import (
    ReplicateStats,
    RowSpread,
    coefficient_of_variation,
    mean_ci,
    row_spread,
    row_stats,
)

type Adapter = Callable[[Mapping[str, Any]], Mapping[str, npt.ArrayLike]]

ADAPTERS: dict[str, Adapter] = {}

AWAITING_FIXTURES: frozenset[str] = frozenset()
"""Adapters whose R script is written and reviewed but whose fixtures have not been
generated with R 4.6.1 yet. Remove a name once its fixtures are committed."""


def adapter(analysis: str) -> Callable[[Adapter], Adapter]:
    def register(function: Adapter) -> Adapter:
        if analysis in ADAPTERS:
            raise ValueError(f"two adapters for {analysis!r}")
        ADAPTERS[analysis] = function
        return function

    return register


@adapter("descriptive_stats")
def descriptive_stats(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/descriptive_stats.R: per-row stats of replicate columns."""
    return _outputs(row_stats(inputs["replicates"]), row_spread(inputs["replicates"]))


def _outputs(stats: ReplicateStats, spread: RowSpread) -> Mapping[str, npt.ArrayLike]:
    """The outputs of descriptive_stats.R, from Curvis's statistics."""
    low, high = mean_ci(stats)
    return {
        "n": stats.n,
        "mean": stats.mean,
        "sd": stats.sd,
        "sem": stats.sem,
        "ci_lower": low,
        "ci_upper": high,
        "cv": coefficient_of_variation(stats),
        "min": spread.minimum,
        "q1": spread.q1,
        "median": spread.median,
        "q3": spread.q3,
        "max": spread.maximum,
        "range": spread.range,
        "iqr": spread.iqr,
    }


@adapter("column_stats")
def column_stats(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/descriptive_stats.R: stats of all values of each Y column."""
    import numpy as np

    from curvis.analysis.descriptive import column_spread, column_stats

    columns = [np.asarray(c, dtype=np.float64) for c in inputs["columns"]]
    return _outputs(column_stats(columns), column_spread(columns))


def run_column_analysis(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """The Descriptive statistics analysis on a column_stats fixture: each fixture
    column is a ticked Y column of its own. Reads the numbers back from the result."""
    import numpy as np

    from curvis.analysis.base import AnalysisError, AnalysisInputs, SeriesData
    from curvis.analysis.descriptive import DescriptiveParams, DescriptiveStatistics

    columns = [np.asarray(c, dtype=np.float64) for c in inputs["columns"]]
    series = tuple(SeriesData(f"c{i}", f"C{i}", (c,)) for i, c in enumerate(columns))
    data = AnalysisInputs("T", len(columns[0]), series)
    try:
        result = DescriptiveStatistics.run(data, DescriptiveParams(cv=True))
    except AnalysisError:  # no values at all: compare like column_stats does
        return column_stats(inputs)
    (table,) = result.tables
    return _read_back(table)


def _read_back(table: Any) -> Mapping[str, npt.ArrayLike]:
    import numpy as np

    by_name = {c.label: i for i, c in enumerate(table.columns)}

    def column(label: str) -> npt.NDArray[np.float64]:
        return np.array([row[by_name[label]] for row in table.rows], dtype=np.float64)

    return {
        "n": column("n"),
        "mean": column("Mean"),
        "sd": column("SD"),
        "sem": column("SEM"),
        "ci_lower": column("Lower 95% CI"),
        "ci_upper": column("Upper 95% CI"),
        "cv": column("CV (%)"),
        "min": column("Minimum"),
        "q1": column("Q1"),
        "median": column("Median"),
        "q3": column("Q3"),
        "max": column("Maximum"),
        "range": column("Range"),
        "iqr": column("IQR"),
    }


def run_descriptive_analysis(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """The Descriptive statistics analysis (curvis.analysis.descriptive) on a
    descriptive_stats fixture with two or more replicate columns: one series whose
    replicates are the fixture's columns, every row kept. Reads the numbers back from
    the result table. (A single column is summarised down the column, so the
    single_column case checks row_stats only; see column_stats.)"""
    import numpy as np

    from curvis.analysis.base import AnalysisInputs, SeriesData
    from curvis.analysis.descriptive import DescriptiveParams, DescriptiveStatistics

    columns = tuple(np.asarray(c, dtype=np.float64) for c in inputs["replicates"])
    data = AnalysisInputs("T", len(columns[0]), (SeriesData("s", "S", columns),))
    params = DescriptiveParams(confidence_interval=True, cv=True, skip_empty_rows=False)
    try:
        result = DescriptiveStatistics.run(data, params)
    except Exception as exc:  # e.g. no values at all: compare like row_stats does
        from curvis.analysis.base import AnalysisError

        if not isinstance(exc, AnalysisError):
            raise
        return descriptive_stats(inputs)
    (table,) = result.tables
    return _read_back(table)


@adapter("t_test")
def t_test(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/t_test.R: unpaired (Student, Welch) and paired t tests."""
    from curvis.analysis.compare.ttest import TTestKind
    from curvis.analysis.compare.ttest import t_test as run

    if inputs["paired"]:
        kind = TTestKind.PAIRED
    else:
        kind = TTestKind.WELCH if inputs["welch"] else TTestKind.STUDENT
    r = run(inputs["a"], inputs["b"], kind)
    counts = {"n_pairs": r.n_pairs} if inputs["paired"] else {"n_a": r.a.n, "n_b": r.b.n}
    values = {
        **counts,
        "mean_a": r.a.mean,
        "mean_b": r.b.mean,
        "difference": r.difference,
        "se": r.se,
        "t": r.t,
        "df": r.df,
        "p_value": r.p_value,
        "ci_lower": r.ci_lower,
        "ci_upper": r.ci_upper,
    }
    # t_test.R writes every output as a one-element array.
    return {name: [value] for name, value in values.items()}


def _anova(inputs: Mapping[str, Any]) -> Any:
    from curvis.analysis.compare.anova import one_way_anova

    return one_way_anova(inputs["groups"])


@adapter("one_way_anova")
def one_way_anova(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/one_way_anova.R: the ANOVA table."""
    a = _anova(inputs)
    return {
        "n": [s.n for s in a.samples],
        "mean": a.means,
        "df_between": a.df_between,
        "df_within": a.df_within,
        "ss_between": a.ss_between,
        "ss_within": a.ss_within,
        "ms_between": a.ms_between,
        "ms_within": a.ms_within,
        "f": a.f,
        "p_value": a.p_value,
    }


@adapter("tukey_hsd")
def tukey_hsd(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/one_way_anova.R: Tukey's HSD."""
    from curvis.analysis.compare.anova import tukey

    rows = tukey(_anova(inputs))
    return {
        "group_i": [c.i for c in rows],
        "group_j": [c.j for c in rows],
        "difference": [c.difference for c in rows],
        "q": [c.statistic for c in rows],
        "p_value": [c.p_value for c in rows],
        "ci_lower": [c.ci_lower for c in rows],
        "ci_upper": [c.ci_upper for c in rows],
    }


@adapter("dunnett")
def dunnett(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/one_way_anova.R: Dunnett's test against the control."""
    from curvis.analysis.compare.anova import dunnett as run

    rows = run(_anova(inputs), int(inputs["control"]))
    return {
        "group": [c.j for c in rows],
        "difference": [c.difference for c in rows],
        "se": [c.se for c in rows],
        "t": [c.statistic for c in rows],
        "p_value": [c.p_value for c in rows],
        "ci_lower": [c.ci_lower for c in rows],
        "ci_upper": [c.ci_upper for c in rows],
    }


@adapter("holm_pairwise")
def holm_pairwise(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/one_way_anova.R: pairwise t tests, Holm-corrected."""
    from curvis.analysis.compare.anova import holm_pairwise as run

    a = _anova(inputs)
    rows = run(a)
    return {
        "group_i": [c.i for c in rows],
        "group_j": [c.j for c in rows],
        "difference": [c.difference for c in rows],
        "se": [c.se for c in rows],
        "t": [c.statistic for c in rows],
        "df": a.df_within,
        "p_unadjusted": [c.p_unadjusted for c in rows],
        "p_value": [c.p_value for c in rows],
    }


def _rm(inputs: Mapping[str, Any]) -> Any:
    from curvis.analysis.compare.rm_anova import rm_anova

    return rm_anova(inputs["treatments"])


@adapter("rm_anova")
def rm_anova(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/rm_anova.R: the ANOVA table and Greenhouse-Geisser."""
    r = _rm(inputs)
    return {
        "n_subjects": r.n_subjects,
        "n_incomplete": r.n_incomplete,
        "mean": r.means,
        "df_treatment": r.df_treatment,
        "df_subjects": r.df_subjects,
        "df_error": r.df_error,
        "ss_treatment": r.ss_treatment,
        "ss_subjects": r.ss_subjects,
        "ss_error": r.ss_error,
        "ms_treatment": r.ms_treatment,
        "ms_subjects": r.ms_subjects,
        "ms_error": r.ms_error,
        "f": r.f,
        "p_value": r.p_value,
        "gg_epsilon": r.gg_epsilon,
        "gg_df_treatment": r.gg_df_treatment,
        "gg_df_error": r.gg_df_error,
        "gg_p_value": r.gg_p_value,
    }


def _comparisons(rows: Any, *, pair: bool = True) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    if pair:
        out["group_i"] = [c.i for c in rows]
        out["group_j"] = [c.j for c in rows]
    else:
        out["group"] = [c.j for c in rows]
    out["difference"] = [c.difference for c in rows]
    out["se"] = [c.se for c in rows]
    return out


@adapter("rm_tukey")
def rm_tukey(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/rm_anova.R: Tukey on the pooled RM error."""
    from curvis.analysis.compare.anova import tukey

    rows = tukey(_rm(inputs).pooled)
    return {
        **_comparisons(rows),
        "q": [c.statistic for c in rows],
        "p_value": [c.p_value for c in rows],
        "ci_lower": [c.ci_lower for c in rows],
        "ci_upper": [c.ci_upper for c in rows],
    }


@adapter("rm_dunnett")
def rm_dunnett(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/rm_anova.R: Dunnett against the control, pooled RM error."""
    from curvis.analysis.compare.anova import dunnett as run

    rows = run(_rm(inputs).pooled, int(inputs["control"]))
    return {
        **_comparisons(rows, pair=False),
        "t": [c.statistic for c in rows],
        "p_value": [c.p_value for c in rows],
        "ci_lower": [c.ci_lower for c in rows],
        "ci_upper": [c.ci_upper for c in rows],
    }


@adapter("rm_holm")
def rm_holm(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/rm_anova.R: pairwise t tests on the RM error, Holm-corrected."""
    from curvis.analysis.compare.anova import holm_pairwise as run

    r = _rm(inputs)
    rows = run(r.pooled)
    return {
        **_comparisons(rows),
        "t": [c.statistic for c in rows],
        "df": r.df_error,
        "p_unadjusted": [c.p_unadjusted for c in rows],
        "p_value": [c.p_value for c in rows],
    }


def _two_way(inputs: Mapping[str, Any]) -> Any:
    from curvis.analysis.compare.two_way_anova import two_way_anova

    return two_way_anova(inputs["cells"])


@adapter("two_way_anova")
def two_way_anova(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_anova.R: the Type III ANOVA table."""
    r = _two_way(inputs)
    out: dict[str, npt.ArrayLike] = {
        "n": r.n.ravel(),
        "cell_mean": r.cell_means.ravel(),
        "marginal_mean_a": r.marginal_means_a,
        "marginal_mean_b": r.marginal_means_b,
        "df_residual": r.df_residual,
        "ss_residual": r.ss_residual,
        "ms_residual": r.ms_residual,
    }
    for name, effect in (("a", r.a), ("b", r.b), ("interaction", r.interaction)):
        out[f"df_{name}"] = effect.df
        out[f"ss_{name}"] = effect.ss
        out[f"ms_{name}"] = effect.ms
        out[f"f_{name}"] = effect.f
        out[f"p_{name}"] = effect.p_value
    return out


def _two_way_tukey(inputs: Mapping[str, Any], factor: str) -> Mapping[str, npt.ArrayLike]:
    from curvis.analysis.compare.two_way_anova import tukey_marginal

    rows = tukey_marginal(_two_way(inputs), factor)
    return {
        **_comparisons(rows),
        "q": [c.statistic for c in rows],
        "p_value": [c.p_value for c in rows],
        "ci_lower": [c.ci_lower for c in rows],
        "ci_upper": [c.ci_upper for c in rows],
    }


@adapter("two_way_comparisons")
def two_way_comparisons(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_comparisons.R: comparisons of the cell means."""
    from curvis.analysis.compare.two_way_comparisons import two_way_comparisons as run

    r = run(
        _two_way(inputs),
        inputs["compare"],
        inputs["type"],
        inputs["correction"],
        int(inputs["control"]),
        bool(inputs["one_family"]),
    )
    return {
        "by": [c.by for c in r.rows],
        "group_i": [c.i for c in r.rows],
        "group_j": [c.j for c in r.rows],
        "comparisons": r.comparisons_per_family,
        "df": r.df,
        "difference": [c.difference for c in r.rows],
        "se": [c.se for c in r.rows],
        "t": [c.t for c in r.rows],
        "p_value": [c.p_value for c in r.rows],
        "ci_lower": [c.ci_lower for c in r.rows],
        "ci_upper": [c.ci_upper for c in r.rows],
    }


def _two_way_rm(inputs: Mapping[str, Any]) -> Any:
    from curvis.analysis.compare.two_way_rm_anova import two_way_rm_anova

    return two_way_rm_anova(inputs["cells"], inputs["repeated"])


@adapter("two_way_rm_anova")
def two_way_rm_anova(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_rm_anova.R: the ANOVA table and Greenhouse-Geisser."""
    r = _two_way_rm(inputs)
    out: dict[str, npt.ArrayLike] = {
        "n_subjects": list(r.n_subjects),
        "n_incomplete": r.n_incomplete,
        "cell_mean": r.cell_means.ravel(),
        "ss_subjects": r.ss_subjects,
        "df_subjects": r.df_subjects,
    }
    for name, e in (("a", r.a), ("b", r.b), ("interaction", r.interaction)):
        out[f"ss_{name}"] = e.ss
        out[f"df_{name}"] = e.df
        out[f"ms_{name}"] = e.ms
        out[f"f_{name}"] = e.f
        out[f"p_{name}"] = e.p_value
        out[f"ss_error_{name}"] = e.ss_error
        out[f"df_error_{name}"] = e.df_error
        out[f"ms_error_{name}"] = e.ms_error
        out[f"gg_epsilon_{name}"] = e.epsilon
        out[f"gg_p_{name}"] = e.gg_p_value
    return out


def _two_way_rm_tukey(inputs: Mapping[str, Any], factor: str) -> Mapping[str, npt.ArrayLike]:
    from curvis.analysis.compare.two_way_rm_anova import tukey_marginal_rm

    r = _two_way_rm(inputs)
    rows = tukey_marginal_rm(r, factor)
    return {
        **_comparisons(rows),
        "df": r.effect(factor).df_error,
        "q": [c.statistic for c in rows],
        "p_value": [c.p_value for c in rows],
        "ci_lower": [c.ci_lower for c in rows],
        "ci_upper": [c.ci_upper for c in rows],
    }


@adapter("two_way_rm_tukey_a")
def two_way_rm_tukey_a(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_rm_anova.R: Tukey on the marginal means of A."""
    return _two_way_rm_tukey(inputs, "a")


@adapter("two_way_rm_tukey_b")
def two_way_rm_tukey_b(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_rm_anova.R: Tukey on the marginal means of B."""
    return _two_way_rm_tukey(inputs, "b")


@adapter("two_way_rm_comparisons")
def two_way_rm_comparisons(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_rm_anova.R: comparisons of the cell means."""
    from curvis.analysis.compare.two_way_rm_anova import rm_comparisons

    r = rm_comparisons(
        _two_way_rm(inputs),
        inputs["compare"],
        inputs["type"],
        inputs["correction"],
        int(inputs["control"]),
        bool(inputs["one_family"]),
    )
    return {
        "by": [c.by for c in r.rows],
        "group_i": [c.i for c in r.rows],
        "group_j": [c.j for c in r.rows],
        "comparisons": r.comparisons_per_family,
        "df": [c.df for c in r.rows],
        "difference": [c.difference for c in r.rows],
        "se": [c.se for c in r.rows],
        "t": [c.t for c in r.rows],
        "p_value": [c.p_value for c in r.rows],
        "ci_lower": [c.ci_lower for c in r.rows],
        "ci_upper": [c.ci_upper for c in r.rows],
    }


@adapter("two_way_tukey_a")
def two_way_tukey_a(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_anova.R: Tukey on the marginal means of factor A."""
    return _two_way_tukey(inputs, "a")


@adapter("two_way_tukey_b")
def two_way_tukey_b(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/two_way_anova.R: Tukey on the marginal means of factor B."""
    return _two_way_tukey(inputs, "b")


@adapter("mann_whitney")
def mann_whitney(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/mann_whitney.R: Mann-Whitney U test."""
    from curvis.analysis.compare.mann_whitney import mann_whitney as run

    r = run(inputs["a"], inputs["b"])
    return {
        "n_a": r.a.n,
        "n_b": r.b.n,
        "u": r.u,
        "p_value": r.p_value,
        "exact": int(r.exact),
        "median_a": r.a.median,
        "median_b": r.b.median,
    }


def _kruskal(inputs: Mapping[str, Any]) -> Any:
    from curvis.analysis.compare.kruskal import kruskal_wallis

    return kruskal_wallis(inputs["groups"])


@adapter("kruskal_wallis")
def kruskal_wallis(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/kruskal_wallis.R: the Kruskal-Wallis test."""
    r = _kruskal(inputs)
    return {
        "n": [s.n for s in r.samples],
        "median": [s.median for s in r.samples],
        "mean_rank": r.mean_ranks,
        "h": r.h,
        "df": r.df,
        "p_value": r.p_value,
    }


@adapter("dunn_all_pairs")
def dunn_all_pairs(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/kruskal_wallis.R: Dunn's test of all pairs, Holm-adjusted."""
    from curvis.analysis.compare.kruskal import dunn

    rows = dunn(_kruskal(inputs))
    return {
        "group_i": [c.i for c in rows],
        "group_j": [c.j for c in rows],
        "mean_rank_diff": [c.mean_rank_diff for c in rows],
        "z": [c.z for c in rows],
        "p_unadjusted": [c.p_unadjusted for c in rows],
        "p_value": [c.p_value for c in rows],
    }


@adapter("dunn_control")
def dunn_control(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/kruskal_wallis.R: Dunn's test against the control, Holm over
    the k - 1 comparisons."""
    from curvis.analysis.compare.kruskal import dunn

    rows = dunn(_kruskal(inputs), int(inputs["control"]))
    return {
        "group": [c.j for c in rows],
        "mean_rank_diff": [c.mean_rank_diff for c in rows],
        "z": [c.z for c in rows],
        "p_unadjusted": [c.p_unadjusted for c in rows],
        "p_value": [c.p_value for c in rows],
    }


@adapter("wilcoxon_signed_rank")
def wilcoxon_signed_rank(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/wilcoxon_signed_rank.R: Wilcoxon matched-pairs signed rank
    test, median of differences, Hodges-Lehmann estimate and exact interval."""
    from curvis.analysis.compare.wilcoxon import wilcoxon_signed_rank as run

    r = run(inputs["a"], inputs["b"])
    return {
        "n_pairs": r.n_pairs,
        "n_zero": r.n_zero,
        "n_ranked": r.n_ranked,
        "sum_positive": r.sum_positive,
        "sum_negative": r.sum_negative,
        "p_value": r.p_value,
        "exact": int(r.exact),
        "median_difference": r.median_difference,
        "hl_estimate": r.hl_estimate,
        "ci_lower": r.ci_lower,
        "ci_upper": r.ci_upper,
        "ci_level": r.ci_level,
    }


def _friedman(inputs: Mapping[str, Any]) -> Any:
    from curvis.analysis.compare.friedman import friedman

    return friedman(inputs["treatments"])


@adapter("friedman")
def friedman(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/friedman.R: the Friedman test."""
    r = _friedman(inputs)
    return {
        "n": r.n_subjects,
        "n_incomplete": r.n_incomplete,
        "median": r.medians,
        "mean_rank": r.mean_ranks,
        "rank_sum": r.rank_sums,
        "q": r.q,
        "df": r.df,
        "p_value": r.p_value,
        "exact": 0,
    }


@adapter("friedman_dunn_all_pairs")
def friedman_dunn_all_pairs(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/friedman.R: Dunn's test of all pairs after Friedman."""
    from curvis.analysis.compare.friedman import dunn

    rows = dunn(_friedman(inputs))
    return {
        "group_i": [c.i for c in rows],
        "group_j": [c.j for c in rows],
        "mean_rank_diff": [c.mean_rank_diff for c in rows],
        "z": [c.z for c in rows],
        "p_unadjusted": [c.p_unadjusted for c in rows],
        "p_value": [c.p_value for c in rows],
    }


@adapter("friedman_dunn_control")
def friedman_dunn_control(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/friedman.R: Dunn's test against the control after Friedman,
    Holm over the k - 1 comparisons."""
    from curvis.analysis.compare.friedman import dunn

    rows = dunn(_friedman(inputs), int(inputs["control"]))
    return {
        "group": [c.j for c in rows],
        "mean_rank_diff": [c.mean_rank_diff for c in rows],
        "z": [c.z for c in rows],
        "p_unadjusted": [c.p_unadjusted for c in rows],
        "p_value": [c.p_value for c in rows],
    }


# --- curve fits ----------------------------------------------------------------------


def _x_range(inputs: Mapping[str, Any]) -> Any:
    from curvis.analysis.fit.points import XRange

    return XRange(float(inputs["x_min"]), float(inputs["x_max"]))


@adapter("linear_fit")
def linear_fit(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/linear_fit.R: lines and polynomials of degree 2-6."""
    from curvis.analysis.fit.linear import fit_polynomial
    from curvis.analysis.fit.points import fit_points

    points = fit_points(inputs["x"], inputs["y"], _x_range(inputs))
    f = fit_polynomial(points, int(inputs["degree"]))
    fit, low, high = f.band(inputs["at"])
    return {
        "fit_ok": [f.ok],
        "n": [f.n],
        "df": [f.df if f.ok else float("nan")],
        "coefficients": f.coefficients,
        "se": f.se,
        "ci_lower": f.ci_lower,
        "ci_upper": f.ci_upper,
        "r_squared": [f.r_squared],
        "sy_x": [f.sy_x],
        "band_fit": fit,
        "band_lower": low,
        "band_upper": high,
    }


@adapter("nist_linear")
def nist_linear(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/nist_strd.R: NIST StRD linear datasets, certified values."""
    from curvis.analysis.fit.linear import fit_polynomial
    from curvis.analysis.fit.points import Points

    f = fit_polynomial(Points(inputs["x"], inputs["y"]), int(inputs["degree"]))
    out: dict[str, npt.ArrayLike] = {"coefficients": f.coefficients, "r_squared": [f.r_squared]}
    # nist_strd.R leaves out the SDs of the exact fits, whose certified SDs are 0.
    if inputs["dataset"] not in NIST_EXACT_LINEAR:
        out["se"] = f.se
        out["sy_x"] = [f.sy_x]
    return out


NIST_EXACT_LINEAR = {"Wampler1", "Wampler2"}
NIST_ROUNDING_LEVEL = {"Lanczos1"}
"""NIST nonlinear datasets whose residuals (~1e-13) are at rounding level, so their SDs,
RSS and residual SD cannot be reproduced in double precision; nist_strd.R compares only
their parameters and df (approved by the project owner, step 2.4)."""


@adapter("dose_response")
def dose_response(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/dose_response.R: 4PL and 3PL (Bottom = 0). A fit that is
    not OK (too few points, not converged, ambiguous) reports no numbers, as R does."""
    import math

    import numpy as np

    from curvis.analysis.fit.dose_response import dose_response_points, fit_dose_response

    three = inputs["model"] == "3pl"
    points = dose_response_points(inputs["x"], inputs["y"], inputs["x_is_log"], _x_range(inputs))
    d = fit_dose_response(points, three_parameter=three, x_is_log=inputs["x_is_log"])
    f = d.fit
    names = (
        ("top", "log_ec50", "hill_slope") if three else ("bottom", "top", "log_ec50", "hill_slope")
    )
    nan = float("nan")
    out: dict[str, npt.ArrayLike] = {"fit_ok": [f.ok], "n": [f.n], "df": [f.df if f.ok else nan]}
    for name in names:
        i = f.names.index(name)
        ok = f.ok
        out[name] = [float(f.values[i]) if ok else nan]
        out[f"{name}_se"] = [float(f.se[i]) if ok else nan]
        out[f"{name}_ci_lower"] = [float(f.ci_lower[i]) if ok else nan]
        out[f"{name}_ci_upper"] = [float(f.ci_upper[i]) if ok else nan]
    low, high = d.ec50_ci
    out["ec50"] = [d.ec50 if f.ok else nan]
    out["ec50_ci_lower"] = [low if f.ok else nan]
    out["ec50_ci_upper"] = [high if f.ok else nan]
    out["r_squared"] = [f.r_squared if f.ok else nan]
    out["sy_x"] = [f.sy_x if f.ok else nan]
    fit, lower, upper = d.band(inputs["at"])
    if not f.ok:
        fit = lower = upper = np.full(len(inputs["at"]), math.nan)
    out["band_fit"], out["band_lower"], out["band_upper"] = fit, lower, upper
    return out


def _curve_spec(key: str) -> Any:
    from curvis.analysis.fit import kinetics
    from curvis.analysis.fit.binding import (
        COMPETITIVE_BINDING,
        ONE_SITE_BINDING,
        TWO_SITE_BINDING,
    )
    from curvis.analysis.fit.five_pl import FIVE_PL
    from curvis.analysis.fit.growth import GOMPERTZ_GROWTH
    from curvis.analysis.fit.multiphase import BELL_SHAPED, BIPHASIC
    from curvis.analysis.fit.shape import GAUSSIAN
    from curvis.analysis.fit.sigmoid import BOLTZMANN

    specs = (
        BIPHASIC, BELL_SHAPED, GAUSSIAN, FIVE_PL, BOLTZMANN, GOMPERTZ_GROWTH,
        ONE_SITE_BINDING, TWO_SITE_BINDING, COMPETITIVE_BINDING,
        kinetics.EXP_ASSOCIATION, kinetics.EXP_DECAY, kinetics.MICHAELIS_MENTEN,
        kinetics.TWO_PHASE_ASSOCIATION, kinetics.TWO_PHASE_DECAY,
        kinetics.SUBSTRATE_INHIBITION, kinetics.ALLOSTERIC_SIGMOIDAL,
    )  # fmt: skip
    return next(s for s in specs if s.key == key)


def _nonlinear_curve(key: str, inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/<key>.R with validation/r/R/nonlinear.R: the free
    parameters with SE and CI, the derived values that use only free parameters, R²,
    Sy.x and the band. A fit that is not OK reports no numbers, as R does."""
    import math

    import numpy as np

    from curvis.analysis.fit.nonlinear import curve_points, derived_value, fit_curve, uses_fixed

    spec = _curve_spec(key)
    if key == "competitive_binding":
        from curvis.analysis.fit.binding import competitive_binding

        spec = competitive_binding(float(inputs["radioligand"]), float(inputs["kd"]))
    fixed = {k: float(v) for k, v in inputs["fixed"].items()}
    x_is_log = bool(inputs.get("x_is_log", False))
    points = curve_points(spec, inputs["x"], inputs["y"], x_is_log, _x_range(inputs))
    f = fit_curve(spec, points, fixed)
    nan = math.nan
    ok = f.ok
    out: dict[str, npt.ArrayLike] = {"fit_ok": [ok], "n": [f.n], "df": [f.df if ok else nan]}
    for i, name in enumerate(f.names):
        if name in fixed:
            continue
        out[name] = [float(f.values[i]) if ok else nan]
        out[f"{name}_se"] = [float(f.se[i]) if ok else nan]
        out[f"{name}_ci_lower"] = [float(f.ci_lower[i]) if ok else nan]
        out[f"{name}_ci_upper"] = [float(f.ci_upper[i]) if ok else nan]
    for d in spec.derived:
        if uses_fixed(d, fixed):
            continue
        v = derived_value(f, d) if ok else None
        out[d.name] = [v.value if v else nan]
        if d.linear is not None:
            out[f"{d.name}_se"] = [v.se if v else nan]
        out[f"{d.name}_ci_lower"] = [v.ci_lower if v else nan]
        out[f"{d.name}_ci_upper"] = [v.ci_upper if v else nan]
    out["r_squared"] = [f.r_squared if ok else nan]
    out["sy_x"] = [f.sy_x if ok else nan]
    at = np.asarray(inputs["at"], dtype=np.float64)
    if spec.log_x and not x_is_log:
        from curvis.analysis.fit.dose_response import log_x

        at = log_x(at, False)
    fit, lower, upper = f.band(at)
    if not ok:
        fit = lower = upper = np.full(len(at), nan)
    out["band_fit"], out["band_lower"], out["band_upper"] = fit, lower, upper
    return out


for _key in ("biphasic", "bell_shaped", "exp_association", "exp_decay", "michaelis_menten",
             "gaussian", "five_pl", "boltzmann", "gompertz_growth", "one_site_binding",
             "two_site_binding", "competitive_binding", "two_phase_association",
             "two_phase_decay", "substrate_inhibition", "allosteric_sigmoidal"):  # fmt: skip
    adapter(_key)(lambda inputs, key=_key: _nonlinear_curve(key, inputs))


@adapter("nist_nls")
def nist_nls(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/nist_strd.R: NIST StRD nonlinear datasets from NIST's
    starting values, against the certified values. The numbers of an ambiguous fit are
    compared too (it converged; Curvis only declines to report them).

    From starting values 1 (far from the solution) a fit may fail, but it must then say
    so (not converged, or ambiguous): such a case is an expected failure (xfail), listed
    in the report.
    A fit that converges to the wrong values fails, from either start, as does any
    failure from starting values 2."""
    import pytest

    from curvis.analysis.fit.engine import fit_model
    from curvis.analysis.fit.points import Points
    from tests.validation.nist_models import NistModel

    start = inputs["start"]
    model = NistModel(inputs["dataset"], len(start))
    f = fit_model(model, Points(inputs["x"], inputs["y"]), start=start)
    out: dict[str, Any] = {"parameters": f.values, "df": f.df}
    # nist_strd.R leaves these out where the residuals are at rounding level.
    if inputs["dataset"] not in NIST_ROUNDING_LEVEL:
        out.update(se=f.se, rss=f.rss, sy_x=f.sy_x)
    if inputs["start_number"] == 1 and not f.ok and _differs_from_nist(inputs, out):
        pytest.xfail(f"{inputs['dataset']} from start 1: {f.status.value}: {f.message}")
    return out


def _differs_from_nist(inputs: Mapping[str, Any], out: Mapping[str, Any]) -> bool:
    from tests.validation.harness import FIXTURE_DIR, compare, load_fixture

    case = f"{inputs['dataset'].lower()}_start{inputs['start_number']}"
    return bool(compare(load_fixture(FIXTURE_DIR / "nist_nls" / f"{case}.json"), out))


@adapter("box_stats")
def box_stats(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/box_stats.R: five-number summary of each group (box plots)."""
    from curvis.charts.data import box_stats as five_numbers

    found = [five_numbers(group) for group in inputs["groups"]]
    return {
        "n": [b.n for b in found],
        "min": [b.min for b in found],
        "q1": [b.q1 for b in found],
        "median": [b.median for b in found],
        "q3": [b.q3 for b in found],
        "max": [b.max for b in found],
    }


@adapter("kaplan_meier")
def kaplan_meier(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/kaplan_meier.R: the Kaplan-Meier estimate (log-log CI)."""
    from curvis.analysis.survival.km import kaplan_meier as km

    r = km(inputs["time"], inputs["event"])
    return {
        "n": r.n,
        "n_events": r.n_events,
        "time": r.time,
        "n_risk": r.n_risk,
        "n_event": r.n_event,
        "n_censor": r.n_censor,
        "survival": r.survival,
        "std_err": r.std_err,
        "lower": r.lower,
        "upper": r.upper,
        "median": r.median,
        "median_lower": r.median_lower,
        "median_upper": r.median_upper,
        "risk_n": r.at_risk(inputs["risk_times"]),
    }


@adapter("violin_density")
def violin_density(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/violin_density.R: bandwidth, range and density of violins."""
    from curvis.charts.stats import CUT, GRID_POINTS
    from curvis.charts.stats import violin_density as density

    assert inputs["grid_points"] == GRID_POINTS and inputs["cut"] == CUT
    trimmed = [density(g, trim=True) for g in inputs["groups"]]
    full = [density(g, trim=False) for g in inputs["groups"]]
    return {
        "n": [d.n for d in trimmed],
        "bw": [d.bw for d in trimmed],
        "trimmed_low": [d.grid[0] for d in trimmed],
        "trimmed_high": [d.grid[-1] for d in trimmed],
        "full_low": [d.grid[0] for d in full],
        "full_high": [d.grid[-1] for d in full],
        "trimmed_density": [d.density for d in trimmed],
        "full_density": [d.density for d in full],
    }


@adapter("histogram_bins")
def histogram_bins(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/histogram_bins.R: shared bin edges and counts per group."""
    from curvis.charts.spec import BinMode
    from curvis.charts.stats import histogram_bins as bins

    found = bins(
        inputs["groups"],
        BinMode(inputs["bins"]),
        count=int(inputs.get("count", 10)),
        width=float(inputs.get("width", 1.0)),
        start=float(inputs.get("start", 0.0)),
    )
    return {"breaks": found.breaks, "counts": found.counts, "n_outside": found.n_outside}


_ERROR_BAR_OUTPUTS = (("sd", "SD"), ("sem", "SEM"), ("ci", "CI95"), ("range", "RANGE"))


@adapter("error_bars")
def error_bars(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/error_bars.R: the center and ends of every error bar type,
    through the graphs' own plot data (curvis.charts.data.compute): a bar graph of one
    series ("pooled") or an XY graph of one replicate group ("rows")."""
    import numpy as np

    from curvis.charts.builder import default_spec
    from curvis.charts.data import compute, gather
    from curvis.charts.spec import ChartFamily, ErrorBars
    from curvis.data import Column, ColumnRole, ReplicateGroup, Table

    columns = [np.asarray(c, dtype=np.float64) for c in inputs["replicates"]]
    pooled = inputs["mode"] == "pooled"
    group = ReplicateGroup("S")
    cells = [
        Column.new(f"S{i + 1}", ColumnRole.Y, c, group_id=group.id) for i, c in enumerate(columns)
    ]
    if not pooled:
        cells.insert(0, Column.new("X", ColumnRole.X, np.arange(len(columns[0]), dtype=float)))
    table = Table("T", cells, [group])
    family = ChartFamily.BAR if pooled else ChartFamily.XY
    n_rows = 1 if pooled else len(columns[0])

    def run(kind: ErrorBars) -> tuple[Any, ...]:
        spec = default_spec(table, family, error_bars=kind)
        data = compute(gather(table, spec, {}))
        if pooled:
            (c,) = data.categories
            return np.array([c.center]), np.array([c.low]), np.array([c.high]), np.array([c.n])
        (s,) = data.xy
        out = [np.full(n_rows, np.nan) for _ in range(3)]
        n = np.zeros(n_rows, dtype=np.int64)
        assert s.low is not None and s.high is not None
        for values, target in zip((s.y, s.low, s.high), out, strict=True):
            target[s.rows] = values
        n[s.rows] = s.n
        return (*out, n)

    mean, _l, _h, n = run(ErrorBars.SD)
    result: dict[str, npt.ArrayLike] = {"n": n, "mean": mean}
    for name, kind in _ERROR_BAR_OUTPUTS:
        _c, low, high, _n = run(ErrorBars[kind])
        result[f"{name}_low"], result[f"{name}_high"] = low, high
    median, low, high, _n = run(ErrorBars.IQR)
    result.update(median=median, iqr_low=low, iqr_high=high)
    return result


def _groups_table(groups: list[Any], category: bool = False) -> Any:
    """A table with one Y column per group, all in one category group for ``category``."""
    import numpy as np

    from curvis.data import CategoryGroup, Column, ColumnRole, Table

    longest = max(len(g) for g in groups)
    cells = []
    whole = CategoryGroup("All")
    for i, g in enumerate(groups):
        values = np.full(longest, np.nan)
        values[: len(g)] = g
        extra = {"category_id": whole.id} if category else {}
        cells.append(Column.new(f"G{i + 1}", ColumnRole.Y, values, **extra))
    return Table("T", cells, category_groups=[whole] if category else [])


@adapter("stacked_bar")
def stacked_bar(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/graph_shares.R: one stacked bar, through the plot data."""
    from dataclasses import replace

    import numpy as np

    from curvis.charts.builder import default_series, default_spec, with_value_options, with_variant
    from curvis.charts.data import ChartData, compute, gather
    from curvis.charts.spec import ChartFamily, ChartVariant, ErrorBars, Grouping

    table = _groups_table(inputs["parts"], category=True)
    bar = replace(default_spec(table, ChartFamily.BAR), grouping=Grouping.BY_CATEGORY)
    bar = replace(bar, series=default_series(table))  # also a part without values
    stacked = replace(with_variant(bar, ChartVariant.STACKED_BAR, table), show_points=True)

    def run(kind: ErrorBars, percent: bool = False) -> ChartData:
        series = tuple(replace(s, error_bars=kind) for s in stacked.series)
        spec = replace(stacked, series=series)
        return compute(gather(table, with_value_options(spec, table, stacked_percent=percent), {}))

    def ends(data: ChartData, name: str) -> list[float]:
        return [np.nan if c.part is None else getattr(c.part, name) for c in data.categories]

    def points(data: ChartData) -> npt.NDArray[np.float64]:
        # A part that is not drawn has no symbols: NaN for each of its values.
        return np.concatenate(
            [np.full(c.n, np.nan) if c.part is None else c.values for c in data.categories]
        )

    sd, share = run(ErrorBars.SD), run(ErrorBars.SD, percent=True)
    return {
        "n": [c.n for c in sd.categories],
        "start": ends(sd, "start"),
        "end": ends(sd, "end"),
        "sd_end": ends(sd, "error_end"),
        "sem_end": ends(run(ErrorBars.SEM), "error_end"),
        "ci_end": ends(run(ErrorBars.CI95), "error_end"),
        "points": points(sd),
        "share_start": ends(share, "start"),
        "share_end": ends(share, "end"),
        "share_points": points(share),
    }


@adapter("heat_map")
def heat_map(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/heat_map.R: the cells of a heat map and their z-scores per row and
    per column, through the graph's own plot data (curvis.charts.data.compute)."""
    from dataclasses import replace

    import numpy as np

    from curvis.charts.builder import default_spec
    from curvis.charts.data import compute, gather
    from curvis.charts.spec import ChartFamily, Scaling
    from curvis.data import Column, ColumnRole, ReplicateGroup, Table

    groups = [ReplicateGroup(f"G{i + 1}") for i in range(len(inputs["groups"]))]
    columns = [
        Column.new(f"{group.name} {k + 1}", ColumnRole.Y, values, group_id=group.id)
        for group, replicates in zip(groups, inputs["groups"], strict=True)
        for k, values in enumerate(replicates)
    ]
    # Empty rows at the end are no rows of a heat map: a name keeps them.
    names = [f"Row {i + 1}" for i in range(len(columns[0].values))]
    table = Table("T", [Column.new("Name", ColumnRole.TEXT, names), *columns], groups)
    spec = default_spec(table, ChartFamily.HEAT_MAP)
    # A new heat map leaves out empty series; here every group is a column.
    spec = replace(spec, series=tuple(replace(spec.series[0], source=g.id) for g in groups))

    def values(scaling: Scaling) -> npt.NDArray[np.float64]:
        scaled = replace(spec, heat_map=replace(spec.heat_map, scaling=scaling))
        heat = compute(gather(table, scaled, {})).heat
        assert heat is not None
        return heat.values.T  # the fixture has a list for each column

    return {
        "mean": values(Scaling.NONE),
        "row_z": values(Scaling.ROW),
        "column_z": values(Scaling.COLUMN),
    }


@adapter("relative_histogram")
def relative_histogram(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/graph_shares.R: what a histogram draws, through the plot data."""
    from dataclasses import replace

    from curvis.charts.builder import default_spec, with_value_options, with_variant
    from curvis.charts.data import compute, gather
    from curvis.charts.spec import BinMode, ChartFamily, ChartVariant, HistogramBins

    table = _groups_table(inputs["groups"])
    spec = with_variant(default_spec(table, ChartFamily.BAR), ChartVariant.HISTOGRAM, table)
    bins = HistogramBins(BinMode.WIDTH, width=float(inputs["width"]), start=float(inputs["start"]))
    spec = replace(spec, bins=bins)

    def heights(percent: bool, cumulative: bool) -> Any:
        shown = with_value_options(spec, table, histogram_percent=percent, cumulative=cumulative)
        found = compute(gather(table, shown, {})).histogram
        assert found is not None
        return found.heights

    return {
        "count": heights(False, False),
        "percent": heights(True, False),
        "cumulative_count": heights(False, True),
        "cumulative_percent": heights(True, True),
    }


@adapter("before_after")
def before_after(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/graph_shares.R: the pairs and the means of a before-after graph,
    through the plot data and the lines it draws."""
    from dataclasses import replace

    from curvis.charts.axes import axes_layout
    from curvis.charts.builder import default_spec, with_value_options, with_variant
    from curvis.charts.data import compute, gather
    from curvis.charts.marks import bar_marks
    from curvis.charts.spec import ChartFamily, ChartVariant, ErrorBars

    table = _groups_table(inputs["groups"])
    spec = with_variant(default_spec(table, ChartFamily.BAR), ChartVariant.BEFORE_AFTER, table)

    def run(kind: ErrorBars) -> Any:
        series = tuple(replace(s, error_bars=kind) for s in spec.series)
        return compute(gather(table, replace(spec, series=series), {})).categories

    drawn = bar_marks(spec, data := compute(gather(table, spec, {})), axes_layout(spec, data))
    joined = [0] * (len(inputs["groups"]) - 1)
    for lines in drawn.lines:
        for (x0, _y0), _end in lines.segments:
            joined[round(x0)] += 1
    # The means drawn are the ones the tooltip shows.
    shown = with_value_options(spec, table, show_mean=True)
    means = [c.plot_mean for c in compute(gather(table, shown, {})).categories]
    ci = run(ErrorBars.CI95)
    return {
        "n_complete": data.categories[0].n,
        "joined": joined,
        "mean": means,
        "sd": [c.error for c in run(ErrorBars.SD)],
        "sem": [c.error for c in run(ErrorBars.SEM)],
        "ci_low": [c.low for c in ci],
        "ci_high": [c.high for c in ci],
    }


# --- area under the curve ---------------------------------------------------------------


def _area_options(inputs: Mapping[str, Any]) -> dict[str, Any]:
    from curvis.analysis.area import BaselineMode

    return {
        "baseline_mode": BaselineMode(inputs["baseline_mode"]),
        "baseline": float(inputs["baseline"]),
        "x_from": float(inputs["x_from"]),
        "x_to": float(inputs["x_to"]),
    }


@adapter("area_under_curve")
def area_under_curve(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/area_under_curve.R: areas, peaks, SE and CI, and the net area
    of each replicate."""
    from curvis.analysis import area

    columns = list(inputs["replicates"])
    r = area.area_under_curve(
        inputs["x"],
        columns,
        min_peak_percent=float(inputs["min_peak_percent"]),
        peaks_below=bool(inputs["peaks_below"]),
        **_area_options(inputs),
    )
    return {
        "n_points": r.n_points,
        "baseline": r.baseline,
        "x_start": r.x_start,
        "x_end": r.x_end,
        "area_above": r.area_above,
        "area_below": r.area_below,
        "net_area": r.net_area,
        "total_peak_area": r.total_peak_area,
        "n_peaks": len(r.peaks),
        "peak_start": [p.start for p in r.peaks],
        "peak_end": [p.end for p in r.peaks],
        "peak_x": [p.x for p in r.peaks],
        "peak_y": [p.y for p in r.peaks],
        "peak_area": [p.area for p in r.peaks],
        "peak_percent": [p.percent for p in r.peaks],
        "peak_sign": [p.sign for p in r.peaks],
        "se": r.se,
        "ci_lower": r.ci_lower,
        "ci_upper": r.ci_upper,
        "replicate_net_area": area.replicate_net_areas(
            inputs["x"], columns, **_area_options(inputs)
        ),
    }


@adapter("normality")
def normality(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/normality.R: Shapiro-Wilk, D'Agostino-Pearson,
    Anderson-Darling and Kolmogorov-Smirnov (Lilliefors) normality tests."""
    from curvis.analysis.compare.normality import normality as run

    r = run(inputs["values"])
    sw, dp, ad, ks = r.tests
    return {
        "n": r.n,
        "sw_status": int(sw.status),
        "sw_w": sw.statistic,
        "sw_p": sw.p_value,
        "dp_status": int(dp.status),
        "dp_skew_z": r.dagostino_pearson.skew_z,
        "dp_kurt_z": r.dagostino_pearson.kurt_z,
        "dp_k2": dp.statistic,
        "dp_p": dp.p_value,
        "ad_status": int(ad.status),
        "ad_a": ad.statistic,
        "ad_p": ad.p_value,
        "ks_status": int(ks.status),
        "ks_d": ks.statistic,
        "ks_p": ks.p_value,
    }


@adapter("qq_plot")
def qq_plot(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/normality.R: the points and qqline of a normal QQ plot."""
    from curvis.charts.qq import qq_points

    r = qq_points(inputs["values"])
    return {
        "n": r.n,
        "sorted": r.sorted,
        "quantile": r.quantile,
        "predicted": r.predicted,
        "line_slope": r.line_slope,
        "line_intercept": r.line_intercept,
    }


def _correlation_outputs(r: Any) -> dict[str, Any]:
    pe, sp = r.pearson, r.spearman
    return {
        "n": r.n,
        "pearson_status": int(pe.status),
        "pearson_r": pe.r,
        "pearson_r2": pe.r2,
        "pearson_t": pe.t,
        "pearson_df": pe.df,
        "pearson_p": pe.p_value,
        "pearson_ci_lower": pe.ci_lower,
        "pearson_ci_upper": pe.ci_upper,
        "spearman_status": int(sp.status),
        "spearman_r": sp.r,
        "spearman_s": sp.s,
        "spearman_p": sp.p_value,
        "spearman_p_method": float("nan") if sp.p_method is None else int(sp.p_method),
        "spearman_ci_lower": sp.ci_lower,
        "spearman_ci_upper": sp.ci_upper,
    }


@adapter("correlation")
def correlation(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/correlation.R: Pearson and Spearman correlation of two variables."""
    from curvis.analysis.compare.correlation import correlation as run

    return _correlation_outputs(run(inputs["x"], inputs["y"]))


@adapter("correlation_matrix")
def correlation_matrix(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/correlation.R: every pair of a correlation matrix, pairwise or
    listwise."""
    from curvis.analysis.compare.correlation import correlation_matrix as run

    entries = run(inputs["columns"], listwise=bool(inputs["listwise"]))
    rows = [_correlation_outputs(e.stats) for e in entries]
    out: dict[str, npt.ArrayLike] = {
        "pair_i": [e.i for e in entries],
        "pair_j": [e.j for e in entries],
    }
    for key in rows[0]:
        out[key] = [row[key] for row in rows]
    return out


@adapter("survival_comparison")
def survival_comparison(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/survival_comparison.R: log-rank, Gehan-Breslow-Wilcoxon and
    trend tests, hazard ratios, ratio of medians and pairwise comparisons."""
    import math

    from curvis.analysis.survival.compare import Correction, Ratio, Weight, compare_survival

    result = compare_survival(inputs["time"], inputs["event"])
    a = result.all
    none = Ratio.none()
    two = a.two
    hr_mh = two.hr_mh if two else none
    hr_lr = two.hr_logrank if two else none
    mr = two.median_ratio if two else none
    pairs = [pc.comparison for pc in result.pairs]

    def pair_ratio(name: str, part: str) -> list[float]:
        return [getattr(getattr(c.two, name), part) if c.two else math.nan for c in pairs]

    out: dict[str, npt.ArrayLike] = {
        "n": list(a.n),
        "n_events": list(a.n_events),
        "median": list(a.median),
        "status": int(a.logrank.status),
        "logrank_observed": a.logrank.observed,
        "logrank_expected": a.logrank.expected,
        "logrank_chisq": a.logrank.chisq,
        "logrank_df": a.logrank.df,
        "logrank_p": a.logrank.p,
        "gehan_status": int(a.gehan.status),
        "gehan_chisq": a.gehan.chisq,
        "gehan_df": a.gehan.df,
        "gehan_p": a.gehan.p,
        "trend_chisq": a.trend_chisq,
        "trend_p": a.trend_p,
        "pair_i": [pc.i for pc in result.pairs],
        "pair_j": [pc.j for pc in result.pairs],
        "pair_status": [int(c.logrank.status) for c in pairs],
        "pair_logrank_chisq": [c.logrank.chisq for c in pairs],
        "pair_logrank_p": [c.logrank.p for c in pairs],
        "pair_logrank_p_holm": result.adjusted(Weight.LOGRANK, Correction.HOLM),
        "pair_logrank_p_bonferroni": result.adjusted(Weight.LOGRANK, Correction.BONFERRONI),
        "pair_gehan_chisq": [c.gehan.chisq for c in pairs],
        "pair_gehan_p": [c.gehan.p for c in pairs],
        "pair_gehan_p_holm": result.adjusted(Weight.GEHAN, Correction.HOLM),
        "pair_gehan_p_bonferroni": result.adjusted(Weight.GEHAN, Correction.BONFERRONI),
    }
    for prefix, ratio, name in (
        ("hr_mh", hr_mh, "hr_mh"),
        ("hr_logrank", hr_lr, "hr_logrank"),
        ("median_ratio", mr, "median_ratio"),
    ):
        out[prefix] = ratio.estimate
        out[f"{prefix}_lower"] = ratio.lower
        out[f"{prefix}_upper"] = ratio.upper
        out[f"pair_{prefix}"] = pair_ratio(name, "estimate")
        out[f"pair_{prefix}_lower"] = pair_ratio(name, "lower")
        out[f"pair_{prefix}_upper"] = pair_ratio(name, "upper")
    return out


# --- user-defined fits -----------------------------------------------------------------


def _user_equation(inputs: Mapping[str, Any]) -> Any:
    """The fixture's equation as a Curvis UserEquation."""
    import math
    from dataclasses import replace

    from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation

    fixed = {k: float(v) for k, v in inputs["fixed"].items()}
    settings = []
    for name in inputs["parameters"]:
        low, high = (float(v) for v in inputs["bounds"].get(name, [-math.inf, math.inf]))
        if name in fixed:
            settings.append(ParameterSetting(name, fixed=fixed[name], lower=low, upper=high))
            continue
        spec = inputs["initial"][name]
        if "rule" in spec:
            setting = ParameterSetting(name, rule=Rule(spec["rule"]), factor=float(spec["factor"]))
        else:
            setting = ParameterSetting(name, value=float(spec["value"]))
        settings.append(replace(setting, lower=low, upper=high))
    return UserEquation("fixture", inputs["equation"], tuple(settings))


@adapter("user_fit")
def user_fit(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/user_defined_fit.R: an equation typed as in Curvis, fitted from
    its initial values. NIST cases (with a "dataset") are compared with the certified
    values, as nist_nls (from NIST's far start a fit may fail, but must say so)."""
    import math

    import numpy as np

    from curvis.analysis.fit.points import fit_points
    from curvis.analysis.fit.user import fit_user_equation, initial_values

    equation = _user_equation(inputs)
    constants = {k: float(v) for k, v in inputs.get("constants", {}).items()}
    parsed = equation.parse(constants)
    assert parsed.parameters == tuple(inputs["parameters"]), parsed.parameters
    points = fit_points(inputs["x"], [np.asarray(c, dtype=np.float64) for c in inputs["y"]],
                        _x_range(inputs))  # fmt: skip
    f = fit_user_equation(equation, points, constants)
    if "dataset" in inputs:
        import pytest

        out: dict[str, Any] = {"parameters": f.values, "df": f.df}
        if inputs["dataset"] not in NIST_ROUNDING_LEVEL:
            out.update(se=f.se, rss=f.rss, sy_x=f.sy_x)
        # NIST's far start (start 1) may fail, but the fit must then say so.
        from tests.validation.harness import FIXTURE_DIR, compare, load_fixture

        far = load_fixture(
            FIXTURE_DIR / "user_fit" / f"nist_{inputs['dataset'].lower()}_start1.json"
        )
        from_far = far.inputs["initial"] == inputs["initial"]
        if from_far and not f.ok and compare(far, out):
            pytest.xfail(f"{inputs['dataset']} from start 1: {f.status.value}: {f.message}")
        return out
    nan = math.nan
    ok = f.ok
    out = {"fit_ok": [ok], "n": [f.n], "df": [f.df if ok else nan]}
    for i, name in enumerate(f.names):
        if not f.free[i]:
            continue
        out[name] = [float(f.values[i]) if ok else nan]
        out[f"{name}_se"] = [float(f.se[i]) if ok else nan]
        out[f"{name}_ci_lower"] = [float(f.ci_lower[i]) if ok else nan]
        out[f"{name}_ci_upper"] = [float(f.ci_upper[i]) if ok else nan]
    out["r_squared"] = [f.r_squared if ok else nan]
    out["sy_x"] = [f.sy_x if ok else nan]
    fit, lower, upper = f.band(np.asarray(inputs["at"], dtype=np.float64))
    if not ok:
        fit = lower = upper = np.full(len(inputs["at"]), nan)
    out["band_fit"], out["band_lower"], out["band_upper"] = fit, lower, upper
    out["initial_values"] = initial_values(equation.settings(parsed), points)
    return out


# --- shared parameters and comparing fits ----------------------------------------------


def _global_fitter(inputs: Mapping[str, Any]) -> tuple[Any, Any, list[Any], Any, Any]:
    """(fitter, model, points per series, the X values of `at` on the model's scale,
    derived values) for a global_fit fixture."""
    import numpy as np

    from curvis.analysis.fit.dose_response import LABELS, LOGISTIC, fit_dose_response, log_x
    from curvis.analysis.fit.engine import Constraints
    from curvis.analysis.fit.global_fit import automatic_starts, fit_global, polynomial_model
    from curvis.analysis.fit.linear import fit_polynomial
    from curvis.analysis.fit.nonlinear import curve_points, fit_curve
    from curvis.analysis.fit.points import fit_points

    kind = inputs["model"]
    fixed = {k: float(v) for k, v in inputs["fixed"].items()}
    xr = _x_range(inputs)
    x_is_log = bool(inputs.get("x_is_log", False))
    series = [[np.asarray(c, dtype=np.float64) for c in s] for s in inputs["y"]]
    labels = list(inputs["series"])
    at = np.asarray(inputs["at"], dtype=np.float64)
    if kind == "user":
        from curvis.analysis.fit.user import fit_user_global

        equation = _user_equation(inputs)
        constants = {k: float(v) for k, v in inputs.get("constants", {}).items()}
        points = [fit_points(inputs["x"], s, xr) for s in series]
        parsed = equation.parse(constants)
        model = None

        def fitter(shared: Any, extra: Any) -> Any:
            return fit_user_global(equation, points, shared, constants, extra_starts=extra,
                                   series_labels=labels)  # fmt: skip

        return fitter, (equation, parsed), points, at, ()
    if kind == "4pl":
        from curvis.analysis.fit.dose_response import dose_response_points

        model = LOGISTIC
        points = [dose_response_points(inputs["x"], s, x_is_log, xr) for s in series]
        at = log_x(at, x_is_log)
        flabels = LABELS

        def single(p: Any) -> Any:
            f = fit_dose_response(p, fixed=fixed).fit
            return f.values if f.converged else None

        derived = ("ec50",)
    elif kind == "exp_decay":
        spec = _curve_spec("exp_decay")
        model = spec.model
        points = [curve_points(spec, inputs["x"], s, False, xr) for s in series]
        flabels = spec.labels

        def single(p: Any) -> Any:
            f = fit_curve(spec, p, fixed)
            return f.values if f.converged else None

        derived = spec.derived
    else:
        degree = 1 if kind == "linear" else int(kind.rsplit("_", 1)[1])
        model = polynomial_model(degree)
        points = [fit_points(inputs["x"], s, xr) for s in series]
        flabels = {}

        def single(p: Any) -> Any:
            f = fit_polynomial(p, degree)
            return f.coefficients if f.ok else None

        derived = ()

    starts = automatic_starts(model, points, single)

    def fitter(shared: Any, extra: Any) -> Any:
        return fit_global(model, points, shared, Constraints(fixed), [*starts, *extra],
                          labels=flabels, series_labels=labels)  # fmt: skip

    return fitter, model, points, at, derived


def _global_outputs(g: Any, at: Any, derived: Any, pre: str) -> dict[str, Any]:
    import math

    import numpy as np

    from curvis.analysis.fit.nonlinear import derived_value

    nan = math.nan
    f = g.fit
    ok = f.ok
    count = len(g.series)
    out: dict[str, Any] = {
        "fit_ok": [ok],
        "n": [f.n],
        "n_series": [v.n for v in g.series],
        "df": [f.df if ok else nan],
        "rss": [f.rss if ok else nan],
    }
    base = g.model.base
    for j, name in enumerate(base.parameters):
        if name in g.model.fixed:
            continue
        for suffix, values in (("", "values"), ("_se", "se"), ("_ci_lower", "ci_lower"),
                               ("_ci_upper", "ci_upper")):  # fmt: skip
            out[name + suffix] = [float(getattr(v, values)[j]) if ok else nan for v in g.series]
    for d in derived:
        if d == "ec50":
            out["ec50"] = [10.0 ** v.value("log_ec50") if ok else nan for v in g.series]
            i = base.parameters.index("log_ec50")
            out["ec50_ci_lower"] = [10.0 ** float(v.ci_lower[i]) if ok else nan for v in g.series]
            out["ec50_ci_upper"] = [10.0 ** float(v.ci_upper[i]) if ok else nan for v in g.series]
            continue
        values = [derived_value(v, d) if ok else None for v in g.series]
        if any(ok and v is None for v in values):
            continue
        out[d.name] = [v.value if v else nan for v in values]
        if d.linear is not None:
            out[f"{d.name}_se"] = [v.se if v else nan for v in values]
        out[f"{d.name}_ci_lower"] = [v.ci_lower if v else nan for v in values]
        out[f"{d.name}_ci_upper"] = [v.ci_upper if v else nan for v in values]
    out["r_squared"] = [v.r_squared if ok else nan for v in g.series]
    out["sy_x"] = [f.sy_x if ok else nan]
    bands = [v.band(at) if ok else (np.full(len(at), nan),) * 3 for v in g.series]
    out["band_fit"] = [b[0] for b in bands]
    out["band_lower"] = [b[1] for b in bands]
    out["band_upper"] = [b[2] for b in bands]
    del count
    return {pre + k: v for k, v in out.items()}


@adapter("global_fit")
def global_fit(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/global_fit.R: several series fitted at once with shared
    parameters, and the F test and AICc comparing two nested fits."""
    import math

    from curvis.analysis.fit.global_fit import fit_and_compare

    fitter, model, points, at, derived = _global_fitter(inputs)
    shared = list(inputs["shared"])
    compare = inputs["compare"]
    fixed = set(inputs["fixed"])
    if inputs["model"] == "user":
        equation, parsed = model
        names = parsed.parameters
    else:
        names = model.parameters
    free = [p for p in names if p not in fixed]
    out: dict[str, Any] = {}
    if not compare:
        g = fitter(shared, ())
        out.update(_global_outputs(g, at, derived, ""))
        main = g
    else:
        null, alt, c = fit_and_compare(fitter, free, shared, compare)
        out.update(_global_outputs(null, at, derived, "null_"))
        out.update(_global_outputs(alt, at, derived, "alt_"))
        nan = math.nan
        has = null.ok and alt.ok

        def flag(v: Any) -> float:
            return nan if v is None else float(v)

        out.update(
            rss_null=[c.rss_null], df_null=[c.df_null if has else nan], rss_alt=[c.rss_alt],
            df_alt=[c.df_alt if has else nan], f=[c.f], dfn=[c.dfn if c.has_f else nan],
            dfd=[c.dfd if c.has_f else nan], p_value=[c.p_value],
            prefer_alt_f=[flag(c.prefer_alt_f)], aicc_null=[c.aicc_null],
            aicc_alt=[c.aicc_alt], aicc_difference=[c.aicc_difference],
            probability_alt=[c.probability_alt], prefer_alt_aicc=[flag(c.prefer_alt_aicc)],
        )  # fmt: skip
        main = alt
    if inputs["model"] == "user":
        from curvis.analysis.fit.user import global_initial_values

        equation, parsed = model
        out["initial_values"] = global_initial_values(
            equation.settings(parsed), points, main.model.shared
        )
    return out


# --- weighting and fit diagnostics -----------------------------------------------------

# Initial values a user would give the fixtures' user-defined equations (the R
# reference starts from the true values; both must reach the same minimum).
_USER_INITIAL = {
    "Bmax": ("y_max", 1.0),
    "nH": (None, 1.0),
    "Kd": ("x_mid", 1.0),
}


def _weighted_setup(inputs: Mapping[str, Any]) -> tuple[Any, list[Any], Any, Any, Any]:
    """(fitter with weights, point tables, the model, `at` on the model's scale, derived
    values) for a weighted_fit fixture."""
    import numpy as np

    from curvis.analysis.fit.dose_response import LABELS, LOGISTIC, fit_dose_response, log_x
    from curvis.analysis.fit.engine import Constraints
    from curvis.analysis.fit.global_fit import automatic_starts, fit_global, polynomial_model
    from curvis.analysis.fit.linear import fit_polynomial
    from curvis.analysis.fit.nonlinear import fit_curve
    from curvis.analysis.fit.weighting import Weighting, table_points, weighable

    kind = inputs["model"]
    fixed = {k: float(v) for k, v in inputs["fixed"].items()}
    xr = _x_range(inputs)
    x_is_log = bool(inputs.get("x_is_log", False))
    series = [[np.asarray(c, dtype=np.float64) for c in s] for s in inputs["y"]]
    errors = inputs.get("error")
    means = bool(inputs["means"])
    weighting = Weighting(inputs["weighting"])
    at = np.asarray(inputs["at"], dtype=np.float64)
    log = kind in ("4pl", "five_pl")
    tables = []
    left_out = []
    for i, s in enumerate(series):
        t = table_points(inputs["x"], s, xr, error=None if errors is None else errors[i],
                         means=means, log_x=log, x_is_log=x_is_log)  # fmt: skip
        t, dropped = weighable(weighting, t)
        tables.append(t)
        left_out.append(dropped)
    points = [t.points for t in tables]
    derived: Any = ()
    constraints = Constraints(fixed)
    if kind == "user":
        from dataclasses import replace

        from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation, fit_user_global

        settings = []
        for name in inputs["parameters"]:
            if name in fixed:
                settings.append(ParameterSetting(name, fixed=fixed[name]))
                continue
            rule, value = _USER_INITIAL[name]
            setting = (
                ParameterSetting(name, rule=Rule(rule), factor=value)
                if rule
                else ParameterSetting(name, value=value)
            )
            settings.append(replace(setting))
        equation = UserEquation("fixture", inputs["equation"], tuple(settings))

        def ufitter(shared: Any, weights: Any, starts: Any) -> Any:
            return fit_user_global(equation, points, shared, extra_starts=starts,
                                   weights=weights, only_extra=bool(starts))  # fmt: skip

        return ufitter, tables, None, at, left_out
    if kind == "4pl":
        model = LOGISTIC
        at = log_x(at, x_is_log)
        flabels = LABELS

        def single(p: Any) -> Any:
            f = fit_dose_response(p, fixed=fixed).fit
            return f.values if f.converged else None

        derived = ("ec50",)
    elif kind in ("exp_decay", "gaussian", "five_pl"):
        spec = _curve_spec(kind)
        if spec.log_x:
            at = log_x(at, x_is_log)
        model = spec.model
        flabels = spec.labels
        constraints = spec.constraints(fixed)

        def single(p: Any) -> Any:
            f = fit_curve(spec, p, fixed)
            return f.values if f.converged else None

        derived = spec.derived
    else:
        degree = 1 if kind == "linear" else int(kind.rsplit("_", 1)[1])
        model = polynomial_model(degree)
        flabels = {}

        def single(p: Any) -> Any:
            f = fit_polynomial(p, degree)
            return f.coefficients if f.ok else None

    starts = automatic_starts(model, points, single) if all(p.n for p in points) else []

    def fitter(shared: Any, weights: Any, extra: Any) -> Any:
        return fit_global(model, points, shared, constraints,
                          list(extra) if extra else starts, labels=flabels,
                          weights=weights)  # fmt: skip

    return fitter, tables, model, at, (derived, left_out)


def _points_and_fits(wf: Any, tables: Any) -> dict[str, Any]:
    import math

    import numpy as np

    ok = wf.fit.ok
    nan = math.nan
    pairs = list(zip(tables, wf.weights, wf.fit.series, strict=True))
    return {
        "point_x": [t.x_column for t in tables],
        "point_y": [t.points.y for t in tables],
        "weights": [w if ok else np.full(t.n, nan) for t, w, _ in pairs],
        "fitted": [v.predict(t.points.x) if ok else np.full(t.n, nan) for t, _, v in pairs],
    }


@adapter("fit_diagnostics")
def fit_diagnostics(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/weighted_fit.R: residuals, runs test, replicates test and
    normality tests of the weighted residuals, from R's points, weights and fitted
    values."""
    import numpy as np

    from curvis.analysis.fit.weighting import fit_diagnostics as run

    xs = [np.asarray(v, dtype=np.float64) for v in inputs["x"]]
    ys = [np.asarray(v, dtype=np.float64) for v in inputs["y"]]
    fitted = [np.asarray(v, dtype=np.float64) for v in inputs["fitted"]]
    weights = [np.asarray(v, dtype=np.float64) for v in inputs["weights"]]
    d = run(xs, ys, fitted, weights, int(inputs["fitted_values"]))
    out: dict[str, Any] = {
        "residuals": list(d.residuals),
        "weighted_residuals": list(d.weighted_residuals),
        "runs_n_above": [float(r.n_above) for r in d.runs],
        "runs_n_below": [float(r.n_below) for r in d.runs],
        "runs": [r.runs for r in d.runs],
        "runs_expected": [r.expected for r in d.runs],
        "runs_p": [r.p_value for r in d.runs],
    }
    lof = d.replicates
    out.update(sd_replicates=[lof.sd_replicates], df_replicates=[float(lof.df_replicates)],
               sd_lack_of_fit=[lof.sd_lack_of_fit], df_lack_of_fit=[float(lof.df_lack_of_fit)],
               lof_f=[lof.f], lof_p=[lof.p_value])  # fmt: skip
    sw, dp, ad, ks = d.normality.tests
    for key, stat, t in (("sw", "sw_w", sw), ("dp", "dp_k2", dp), ("ad", "ad_a", ad),
                         ("ks", "ks_d", ks)):  # fmt: skip
        out[f"{key}_status"] = [float(int(t.status))]
        out[stat] = [t.statistic]
        out[f"{key}_p"] = [t.p_value]
    return out


@adapter("weighted_fit")
def weighted_fit(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/weighted_fit.R: weighted fits (fixed weights, and 1/Y and
    1/Y² from the curve), residuals, the runs and replicates tests and the normality
    of the residuals."""
    import math

    from curvis.analysis.fit.global_fit import compare_fits, nested_shared
    from curvis.analysis.fit.weighting import Weighting, fit_weighted

    fitter, tables, model, at, extra = _weighted_setup(inputs)
    if model is None:
        derived, left_out = (), extra
    else:
        derived, left_out = extra
    weighting = Weighting(inputs["weighting"])
    shared = list(inputs["shared"])
    compare = inputs["compare"]
    fixed = set(inputs["fixed"])
    out: dict[str, Any] = {"left_out": left_out}

    def run(sh: Any) -> Any:
        return fit_weighted(lambda w, s: fitter(sh, w, s), weighting, tables)

    if not compare:
        wf = run(shared)
        out.update(_global_outputs(wf.fit, at, derived, ""))
        out.update(_points_and_fits(wf, tables))
        return out
    names = model.parameters if model is not None else list(inputs["parameters"])
    free = [p for p in names if p not in fixed]
    s0, s1 = nested_shared(free, shared, compare)
    alt, null = run(s1).fit, run(s0).fit
    c = compare_fits(null, alt)
    out.update(_global_outputs(null, at, derived, "null_"))
    out.update(_global_outputs(alt, at, derived, "alt_"))
    nan = math.nan
    has = null.ok and alt.ok

    def flag(v: Any) -> float:
        return nan if v is None else float(v)

    out.update(
        rss_null=[c.rss_null], df_null=[c.df_null if has else nan], rss_alt=[c.rss_alt],
        df_alt=[c.df_alt if has else nan], f=[c.f], dfn=[c.dfn if c.has_f else nan],
        dfd=[c.dfd if c.has_f else nan], p_value=[c.p_value],
        prefer_alt_f=[flag(c.prefer_alt_f)], aicc_null=[c.aicc_null],
        aicc_alt=[c.aicc_alt], aicc_difference=[c.aicc_difference],
        probability_alt=[c.probability_alt], prefer_alt_aicc=[flag(c.prefer_alt_aicc)],
    )  # fmt: skip
    return out


@adapter("interpolation")
def interpolation(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/interpolation.R: the X of the unknowns (rows with a Y and no X)
    read from the fitted curve of each series, with its 95% CI and status."""
    import numpy as np

    from curvis.analysis.fit.interpolate import Interpolator, unknown_rows
    from curvis.analysis.fit.weighting import Weighting, fit_weighted

    log = inputs["model"] in ("4pl", "five_pl")
    weighting = Weighting(inputs["weighting"])
    shared = list(inputs["shared"])
    errors = inputs.get("error")
    # Each series is fitted on its own unless they share parameters, as in the app.
    count = len(inputs["y"])
    tables, views = [], []
    for g in [range(count)] if shared else [[s] for s in range(count)]:
        part = {**inputs, "at": [], "y": [inputs["y"][s] for s in g]}
        if errors is not None:
            part["error"] = [errors[s] for s in g]
        fitter, own, _model, _at, _extra = _weighted_setup(part)
        fit = fit_weighted(lambda w, s, f=fitter: f(shared, w, s), weighting, own).fit
        tables += own
        views += fit.series
    keys = ("series", "row", "n", "y", "status", "x", "x_ci_lower", "x_ci_upper",
            "n_solutions", "solutions")  # fmt: skip
    out: dict[str, list[float]] = {k: [] for k in keys}
    for i, (columns, table, view) in enumerate(zip(inputs["y"], tables, views, strict=True)):
        read = Interpolator(
            view if view.ok else None, table, log, bool(inputs.get("x_is_log", False)),
            weighting, bool(inputs["means"]), bool(inputs["extrapolate"]),
        )  # fmt: skip
        error = None if errors is None else np.asarray(errors[i], dtype=np.float64)
        for u in unknown_rows(inputs["x"], columns, error):
            r = read(u)
            row = (i, u.row, u.n, u.y, int(r.status), r.x, r.lower, r.upper, len(r.solutions))
            for key, value in zip(keys, row, strict=False):
                out[key].append(float(value))
            out["solutions"] += r.solutions
    return {k: np.asarray(v, dtype=np.float64) for k, v in out.items()}


def _read_unknowns(
    inputs: Mapping[str, Any], x: Any, columns: Any, factors: Any
) -> dict[str, npt.ArrayLike]:
    """The unknowns of one series (rows without an X), in the well and in the sample."""
    import numpy as np

    from curvis.analysis.fit.interpolate import Interpolator, in_sample, unknown_rows
    from curvis.analysis.fit.weighting import Weighting, fit_weighted

    keys = ("unknown_row", "n", "y", "status", "x", "x_ci_lower", "x_ci_upper", "sample_x",
            "sample_ci_lower", "sample_ci_upper", "n_solutions", "solutions",
            "sample_solutions")  # fmt: skip
    out: dict[str, list[float]] = {k: [] for k in keys}
    unknowns = unknown_rows(x, columns) if len(x) else []
    if unknowns:
        x_is_log = bool(inputs["x_is_log"])
        weighting = Weighting(inputs["weighting"])
        part = {**inputs, "x": x, "y": [columns], "at": [], "fixed": {}, "x_min": -np.inf,
                "x_max": np.inf}  # fmt: skip
        fitter, tables, _model, _at, _extra = _weighted_setup(part)
        view = fit_weighted(lambda w, s: fitter([], w, s), weighting, tables).fit.series[0]
        read = Interpolator(
            view if view.ok else None, tables[0], inputs["model"] == "4pl", x_is_log, weighting,
            bool(inputs["means"]), bool(inputs["extrapolate"]),
        )  # fmt: skip
        for u in unknowns:
            r = read(u)
            s = in_sample(r, float(factors[u.row]), x_is_log)
            row = (u.row, u.n, u.y, int(r.status), r.x, r.lower, r.upper, s.x, s.lower, s.upper,
                   len(r.solutions))  # fmt: skip
            for key, value in zip(keys, row, strict=False):
                out[key].append(float(value))
            out["solutions"] += r.solutions
            out["sample_solutions"] += s.solutions
    return {k: np.asarray(v, dtype=np.float64) for k, v in out.items()}


@adapter("dilution")
def dilution(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/plate.R: unknowns of a typed table with dilution factors."""
    return _read_unknowns(inputs, inputs["x"], inputs["y"], inputs["dilution"])


@adapter("plate")
def plate(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/plate.R: the table of a plate, and its unknowns."""
    import math

    import numpy as np

    from curvis.data.plate import Plate, Well, WellRole, filled

    def cell(v: float) -> float | None:
        return None if math.isnan(v) else float(v)

    wells = tuple(
        Well(WellRole(r), str(n), cell(c), cell(d))
        for r, n, c, d in zip(inputs["role"], inputs["name"], inputs["concentration"],
                              inputs["dilution"], strict=True)
    )  # fmt: skip
    made = Plate(
        int(inputs["rows"]), int(inputs["columns"]), wells,
        tuple(cell(v) for v in inputs["reading"]),
        frozenset(i for i, out in enumerate(inputs["left_out"]) if out),
        subtract_blank=bool(inputs["subtract_blank"]),
    )  # fmt: skip
    table = filled(made)
    columns = {c.key: c for c in table.columns}
    readings = [c for c in table.columns if c.group == "reading"]

    def numbers(values: Any) -> Any:
        return np.array([np.nan if v is None else float(v) for v in values], dtype=np.float64)

    x, factors = numbers(columns["concentration"].values), numbers(columns["dilution"].values)
    values = [numbers(c.values) for c in readings]
    used = [
        numbers([None if w is None else r not in c.excluded for r, w in enumerate(c.wells)])
        for c in readings
    ]
    seen = [np.where(u == 1, v, np.nan) for u, v in zip(used, values, strict=True)]
    n = table.n_rows
    return {
        "blank_mean": [made.blank.mean],
        "blank_n": [made.blank.n],
        "table_rows": [n],
        "table_well": np.concatenate([numbers(c.wells) for c in readings]) if n else [],
        "table_x": x,
        "table_dilution": factors,
        "table_value": np.concatenate(values) if n else [],
        "table_used": np.concatenate(used) if n else [],
        **_read_unknowns(inputs, x, seen, factors),
    }


@adapter("profile_likelihood")
def profile_likelihood(inputs: Mapping[str, Any]) -> Mapping[str, npt.ArrayLike]:
    """validation/r/scripts/profile_likelihood.R: the profile-likelihood intervals of every
    free parameter (every value of a shared fit) and, for one series, of the derived
    values."""
    import math

    import numpy as np

    from curvis.analysis.fit.dose_response import LABELS, LOGISTIC, fit_dose_response
    from curvis.analysis.fit.engine import Constraints
    from curvis.analysis.fit.global_fit import automatic_starts, fit_global, polynomial_model
    from curvis.analysis.fit.linear import fit_polynomial
    from curvis.analysis.fit.nonlinear import Derived, derived_value, fit_curve, uses_fixed
    from curvis.analysis.fit.profile import Combination, profile_fits, profile_global
    from curvis.analysis.fit.weighting import Weighting, fit_weighted, table_points, weighable

    kind = inputs["model"]
    fixed = {k: float(v) for k, v in inputs["fixed"].items()}
    weighting = Weighting(inputs["weighting"])
    derived: tuple[Derived, ...] = ()
    labels: Mapping[str, str] = {}
    constraints = Constraints(fixed)
    own_starts: list[Any] | None = None
    log = no_negative_x = False
    if "equation" in inputs:
        from curvis.analysis.fit.user import UserModel
        from curvis.formula.equation import compile_equation

        model: Any = UserModel(compile_equation(inputs["equation"]))
        start = {k: float(v) for k, v in inputs["start"].items()}
        low = {k: float(v) for k, v in inputs["lower"].items()}
        high = {k: float(v) for k, v in inputs["upper"].items()}
        bounds = {k: (low.get(k, -math.inf), high.get(k, math.inf)) for k in {**low, **high}}
        constraints = Constraints(fixed, bounds)
        own_starts = [np.tile([start[p] for p in model.parameters], (len(inputs["y"]), 1))]
    elif kind == "hill_4pl":
        model, labels, log = LOGISTIC, LABELS, True
        derived = (Derived("ec50", "EC50", of="log_ec50", transform=lambda v: 10.0**v),)

        def single(p: Any) -> Any:
            f = fit_dose_response(p, fixed=fixed).fit
            return f.values if f.converged else None

    elif kind in ("line", "quadratic"):
        degree = 1 if kind == "line" else 2
        model = polynomial_model(degree)

        def single(p: Any) -> Any:
            f = fit_polynomial(p, degree)
            return f.coefficients if f.ok else None

    else:
        spec = _curve_spec(kind)
        if kind == "competitive_binding":
            from curvis.analysis.fit.binding import competitive_binding

            spec = competitive_binding(float(inputs["radioligand"]), float(inputs["kd"]))
        model, labels, log = spec.model, spec.labels, spec.log_x
        no_negative_x, derived = spec.no_negative_x, spec.derived
        constraints = spec.constraints(fixed)

        def single(p: Any) -> Any:
            f = fit_curve(spec, p, fixed)
            return f.values if f.converged else None

    tables = []
    for s in inputs["y"]:
        t = table_points(inputs["x"], s, _x_range(inputs), log_x=log, no_negative_x=no_negative_x)
        tables.append(weighable(weighting, t)[0])
    points = [t.points for t in tables]
    starts = own_starts or automatic_starts(model, points, single)

    def fit(weights: Any, extra: Any) -> Any:
        return fit_global(model, points, inputs["shared"], constraints,
                          list(extra) if extra else starts, labels=labels,
                          weights=weights)  # fmt: skip

    wf = fit_weighted(fit, weighting, tables)
    combinations = [Combination(d.name, d.linear) for d in derived if d.linear is not None]
    weights = wf.weights if weighting is not Weighting.NONE else None
    g = profile_global(wf.fit, points, weights, constraints.bounds, combinations)
    nan = math.nan
    ok = g.ok
    out: dict[str, Any] = {"fit_ok": [ok], "n": [g.fit.n], "df": [g.fit.df if ok else nan]}
    if not ok:
        return out
    for i, name in enumerate(g.model.parameters):
        if len(points) == 1 and name not in inputs["shared"]:
            name = name.removesuffix("_1")
        out[name] = [g.fit.values[i]]
        out[f"{name}_lower"] = [g.fit.ci_lower[i]]
        out[f"{name}_upper"] = [g.fit.ci_upper[i]]
    if len(points) > 1:
        return out
    # One series on its own, as the analyses fit it, has the same intervals.
    alone = profile_fits([wf.fit.series[0]], points, weights, constraints.bounds, combinations)[0]
    free = np.array(alone.free)
    np.testing.assert_allclose(alone.ci_lower[free], g.fit.ci_lower, rtol=1e-5, atol=1e-300)
    np.testing.assert_allclose(alone.ci_upper[free], g.fit.ci_upper, rtol=1e-5, atol=1e-300)
    for d in derived:
        if uses_fixed(d, fixed):
            continue
        v = derived_value(alone, d)
        assert v is not None
        out[d.name] = [v.value]
        out[f"{d.name}_lower"] = [v.ci_lower]
        out[f"{d.name}_upper"] = [v.ci_upper]
    return out
