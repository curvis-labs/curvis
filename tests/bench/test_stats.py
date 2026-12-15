"""Benchmarks for the group comparisons. Target: a t test or one-way ANOVA of 10,000
points in < 20 ms (CLAUDE.md).

Each runs the analysis as the app does (``AnalysisType.run``, which builds the Result).
The ANOVA target is for the ANOVA itself; the post-hoc tests, whose P values are
numerical integrals, are timed separately and gated only against slowdowns.
"""

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from curvis.analysis import base
from curvis.analysis.base import AnalysisInputs, SeriesData
from curvis.analysis.compare.anova import one_way_anova

TARGET_S = 0.020
N_POINTS = 10_000


def groups(k: int, n: int) -> AnalysisInputs:
    rng = np.random.default_rng(0)
    series = tuple(
        SeriesData(f"s{i}", f"Group {i}", (rng.normal(10 + 0.1 * i, 2, n),)) for i in range(k)
    )
    return AnalysisInputs("T", n, series)


@pytest.fixture(autouse=True)
def warm() -> None:
    """Import SciPy and build the result once, so the timings leave out start-up."""
    base.get("t_test").run(groups(2, 10), base.get("t_test").default_params())


def test_t_test_10k_points(benchmark: Any) -> None:
    kind = base.get("t_test")
    data = groups(2, N_POINTS // 2)
    result = benchmark(kind.run, data, kind.default_params())
    assert result.method == "Unpaired t test with Welch's correction"
    assert benchmark.stats.stats.mean < TARGET_S


def test_one_way_anova_10k_points(benchmark: Any) -> None:
    data = groups(4, N_POINTS // 4)
    columns = [s.columns[0] for s in data.series]
    anova = benchmark(one_way_anova, columns)
    assert anova.df_within == N_POINTS - 4
    assert benchmark.stats.stats.mean < TARGET_S


def run_with_posthoc(benchmark: Any, posthoc: str) -> None:
    kind = base.get("one_way_anova")
    data = groups(4, N_POINTS // 4)
    params = replace(kind.default_params(), posthoc=posthoc)
    result = benchmark.pedantic(kind.run, (data, params), rounds=5, iterations=1)
    assert len(result.tables[-1].rows) == (3 if posthoc == "dunnett" else 6)


def test_one_way_anova_with_tukey_10k_points(benchmark: Any) -> None:
    run_with_posthoc(benchmark, "tukey")


def test_one_way_anova_with_dunnett_10k_points(benchmark: Any) -> None:
    run_with_posthoc(benchmark, "dunnett")


def test_one_way_anova_with_holm_10k_points(benchmark: Any) -> None:
    run_with_posthoc(benchmark, "holm")


def test_mann_whitney_exact_49_by_49(benchmark: Any) -> None:
    """The largest exact case: counting rank sums of 49 of 98 tied ranks."""
    rng = np.random.default_rng(1)
    data = AnalysisInputs(
        "T",
        49,
        (
            SeriesData("a", "A", (np.round(rng.normal(5, 2, 49)),)),
            SeriesData("b", "B", (np.round(rng.normal(6, 2, 49)),)),
        ),
    )
    kind = base.get("mann_whitney")
    result = benchmark(kind.run, data, kind.default_params())
    assert result.notes[0].startswith("The P value is exact")


def test_repeated_measures_anova_10k_points(benchmark: Any) -> None:
    """2,500 subjects × 4 treatments, Greenhouse-Geisser correction (the default)."""
    from curvis.analysis.compare.rm_anova import rm_anova

    rng = np.random.default_rng(2)
    subject = rng.normal(0, 2, N_POINTS // 4)
    columns = [subject + 10 + 0.1 * j + rng.normal(0, 1, N_POINTS // 4) for j in range(4)]
    r = benchmark(rm_anova, columns)
    assert r.n_subjects == N_POINTS // 4
    assert benchmark.stats.stats.mean < TARGET_S


def test_two_way_anova_10k_points(benchmark: Any) -> None:
    """A 4 × 5 design of 500 values per cell, Type III sums of squares."""
    from curvis.analysis.compare.two_way_anova import two_way_anova

    rng = np.random.default_rng(3)
    cells = [[rng.normal(10 + i + 0.5 * j, 2, N_POINTS // 20) for j in range(5)] for i in range(4)]
    r = benchmark(two_way_anova, cells)
    assert r.df_residual == N_POINTS - 20
    assert benchmark.stats.stats.mean < TARGET_S


def test_two_way_anova_analysis_10k_points(benchmark: Any) -> None:
    """The whole analysis as the app runs it, with Tukey's test for both factors."""
    from curvis.analysis.compare.two_way_analysis import TwoWayParams

    rng = np.random.default_rng(4)
    series = tuple(
        SeriesData(f"s{i}{j}", f"A{i}", (rng.normal(10 + i + 0.5 * j, 2, N_POINTS // 20),), f"B{j}")
        for j in range(5)
        for i in range(4)
    )
    data = AnalysisInputs("T", N_POINTS // 20, series, category_factor="B")
    kind = base.get("two_way_anova")
    result = benchmark.pedantic(kind.run, (data, TwoWayParams()), rounds=5, iterations=1)
    assert sum(t.title.startswith("Tukey") for t in result.tables) == 2


def test_two_way_comparisons_analysis_10k_points(benchmark: Any) -> None:
    """The analysis with Tukey's test of the series within each category (4 x 5 cells)."""
    from curvis.analysis.compare.two_way_analysis import TwoWayParams

    rng = np.random.default_rng(5)
    series = tuple(
        SeriesData(f"s{i}{j}", f"A{i}", (rng.normal(10 + i + 0.5 * j, 2, N_POINTS // 20),), f"B{j}")
        for j in range(5)
        for i in range(4)
    )
    data = AnalysisInputs("T", N_POINTS // 20, series, category_factor="B")
    kind = base.get("two_way_anova")
    params = TwoWayParams(comparisons="within_b")
    result = benchmark.pedantic(kind.run, (data, params), rounds=5, iterations=1)
    assert len(result.tables[-1].rows) == 30  # 6 pairs in each of 5 categories


def test_two_way_rm_anova_analysis_10k_points(benchmark: Any) -> None:
    """Repeated-measures two-way ANOVA, series repeated: 4 series x 5 categories of 500
    subjects, with Tukey's test of the series within each category."""
    from curvis.analysis.compare.two_way_analysis import RM_SERIES, TwoWayParams

    rng = np.random.default_rng(6)
    n = N_POINTS // 20
    subjects = [rng.normal(0, 2, n) for _ in range(5)]
    series = tuple(
        SeriesData(
            f"s{i}{j}", f"A{i}", (subjects[j] + rng.normal(10 + i + 0.5 * j, 1, n),), f"B{j}"
        )
        for j in range(5)
        for i in range(4)
    )
    data = AnalysisInputs("T", n, series, category_factor="B")
    kind = base.get("two_way_anova")
    params = TwoWayParams(design=RM_SERIES, comparisons="within_b")
    result = benchmark.pedantic(kind.run, (data, params), rounds=5, iterations=1)
    assert len(result.tables[-1].rows) == 30


def test_two_way_rm_anova_10k_points(benchmark: Any) -> None:
    """The repeated-measures two-way ANOVA itself, series repeated: 4 series x 5
    categories of 500 subjects."""
    from curvis.analysis.compare.two_way_rm_anova import two_way_rm_anova

    rng = np.random.default_rng(7)
    n = N_POINTS // 20
    subjects = [rng.normal(0, 2, n) for _ in range(5)]
    cells = [[subjects[j] + rng.normal(10 + i + 0.5 * j, 1, n) for j in range(5)] for i in range(4)]
    r = benchmark(two_way_rm_anova, cells, "a")
    assert sum(r.n_subjects) == N_POINTS // 4
    assert benchmark.stats.stats.mean < TARGET_S


def run_kruskal(benchmark: Any, posthoc: str) -> None:
    kind = base.get("kruskal_wallis")
    kind.run(groups(4, 10), kind.default_params())  # import scikit-posthocs first
    data = groups(4, N_POINTS // 4)
    params = replace(kind.default_params(), posthoc=posthoc)
    result = benchmark(kind.run, data, params)
    assert len(result.tables[-1].rows) == (6 if posthoc == "all_pairs" else 3)
    assert benchmark.stats.stats.mean < TARGET_S


def test_kruskal_wallis_with_dunn_10k_points(benchmark: Any) -> None:
    """Kruskal-Wallis and Dunn's test of all pairs, 4 groups of 2,500."""
    run_kruskal(benchmark, "all_pairs")


def test_kruskal_wallis_with_dunn_vs_control_10k_points(benchmark: Any) -> None:
    run_kruskal(benchmark, "control")


def test_area_under_curve_10k_points(benchmark: Any) -> None:
    """Area under the curve of 10,000 X values with 3 replicates, a noisy curve that
    crosses its baseline hundreds of times (many regions and peaks), with the SE and the
    area of each replicate (step 6.2)."""
    rng = np.random.default_rng(0)
    x = np.linspace(0, 100, N_POINTS)
    columns = tuple(np.sin(x * 3) * 5 + rng.normal(0, 1, N_POINTS) for _ in range(3))
    data = AnalysisInputs("T", N_POINTS, (SeriesData("s", "S", columns),), x, "X")
    kind = base.get("area_under_curve")
    params = replace(kind.default_params(), peaks_below=True)
    result = benchmark(kind.run, data, params)
    assert result.method == "Area under the curve (trapezoid rule)"
    assert benchmark.stats.stats.mean < TARGET_S


def test_friedman_10k_points(benchmark: Any) -> None:
    """2,500 subjects by 4 treatments, with Dunn's test of every pair."""
    kind = base.get("friedman")
    data = groups(4, N_POINTS // 4)
    result = benchmark(kind.run, data, kind.default_params())
    assert result.method == "Friedman test"
    assert benchmark.stats.stats.mean < TARGET_S


def test_wilcoxon_exact_49_tied_pairs(benchmark: Any) -> None:
    """The largest exact P value, with tied differences, so the interval is the
    conditional scan over the segments between Walsh averages."""
    rng = np.random.default_rng(2)
    a = np.round(rng.normal(5, 2, 49), 1)
    data = AnalysisInputs(
        "T",
        49,
        (SeriesData("a", "A", (a,)), SeriesData("b", "B", (a + np.round(rng.normal(0.4, 1, 49)),))),
    )
    kind = base.get("wilcoxon_signed_rank")
    result = benchmark.pedantic(kind.run, (data, kind.default_params()), rounds=5, iterations=1)
    assert result.notes[0].startswith("The P value is exact")


def test_wilcoxon_10k_pairs(benchmark: Any) -> None:
    """10,000 pairs: normal P value, and the interval selects 3 of the 50 million
    Walsh averages without storing them."""
    rng = np.random.default_rng(3)
    a = rng.normal(5, 2, 10_000)
    data = AnalysisInputs(
        "T",
        10_000,
        (SeriesData("a", "A", (a,)), SeriesData("b", "B", (a + rng.normal(0.1, 1, 10_000),))),
    )
    kind = base.get("wilcoxon_signed_rank")
    result = benchmark.pedantic(kind.run, (data, kind.default_params()), rounds=5, iterations=1)
    assert result.notes[0].startswith("The P value uses the normal approximation")


def test_normality_tests_10k_points(benchmark: Any) -> None:
    """All four normality tests of 2 groups of 5,000 values (Shapiro-Wilk's limit)."""
    kind = base.get("normality_tests")
    data = groups(2, N_POINTS // 2)
    result = benchmark(kind.run, data, kind.default_params())
    assert result.method == "Normality tests"
    assert benchmark.stats.stats.mean < TARGET_S


def test_correlation_10k_points(benchmark: Any) -> None:
    """Pearson correlation of two columns of 10,000 values."""
    kind = base.get("correlation")
    data = groups(2, N_POINTS)
    result = benchmark(kind.run, data, kind.default_params())
    assert result.method == "Pearson correlation"
    assert benchmark.stats.stats.mean < TARGET_S


def test_spearman_correlation_10k_points(benchmark: Any) -> None:
    """Spearman correlation of two columns of 10,000 values (ranks, t approximation)."""
    from curvis.analysis.compare.correlation_analysis import CorrelationParams

    kind = base.get("correlation")
    data = groups(2, N_POINTS)
    result = benchmark(kind.run, data, CorrelationParams(method="spearman"))
    assert result.method == "Spearman correlation"
    assert benchmark.stats.stats.mean < TARGET_S
