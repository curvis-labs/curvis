"""The sample projects: each builds a fresh document whose analysis runs cleanly and
whose graph shows it, and survives a save and open unchanged."""

from pathlib import Path

import pytest

from curvis import samples
from curvis.analysis.anchored import Names, find
from curvis.analysis.base import Analysis
from curvis.charts.arrange import letters
from curvis.charts.spec import ChartFamily, ChartVariant, ErrorBars, PLabel, Scale
from curvis.core.document import Document
from curvis.io import project
from curvis.ui.launcher import SAMPLE_NAMES, SAMPLE_PICTURES

KEYS = [s.key for s in samples.SAMPLES]


def run(document: Document, index: int = 0) -> object:
    analysis: Analysis = document.analyses[index]
    analysis_type = analysis.analysis_type
    table = document.table(analysis.table_id)
    return type(analysis_type).run(analysis_type.gather(table, analysis), analysis.params)


def test_launcher_names_match_the_samples() -> None:
    """The launcher keeps its own copy of the names so start-up does not import
    curvis.samples."""
    assert {s.key: s.name for s in samples.SAMPLES} == SAMPLE_NAMES
    assert set(SAMPLE_PICTURES) == set(KEYS)


@pytest.mark.parametrize("key", KEYS)
def test_sample_is_a_new_untitled_copy(key: str) -> None:
    sample = samples.sample(key)
    first, second = sample.build(), sample.build()
    assert first.name == sample.name
    assert first.undo_stack.is_clean
    assert not first.undo_stack.can_undo
    if key != samples.FIGURE:
        assert len(first.tables) == len(first.analyses) == len(first.graphs) == 1
    assert first.id != second.id
    for table, other in zip(first.tables, second.tables, strict=True):
        assert table.id != other.id
        table.check()


@pytest.mark.parametrize("key", KEYS)
def test_analysis_runs_without_warnings(key: str) -> None:
    document = samples.sample(key).build()
    for index in range(len(document.analyses)):
        assert run(document, index).warnings == ()  # type: ignore[attr-defined]


def test_group_comparison_is_anova_with_dunnett_against_control() -> None:
    document = samples.group_comparison()
    result = run(document)
    assert result.method == "Ordinary one-way ANOVA"  # type: ignore[attr-defined]
    assert "Dunnett's multiple comparisons test" in result.summary  # type: ignore[attr-defined]
    table = document.tables[0]
    assert document.analyses[0].params.control == table.column_by_name("Control").id  # type: ignore[attr-defined, union-attr]
    graph = document.graphs[0]
    assert graph.family is ChartFamily.BAR
    assert {s.error_bars for s in graph.series} == {ErrorBars.SD}


def test_dose_response_is_a_4pl_on_a_log_axis_with_the_curve() -> None:
    document = samples.dose_response()
    result = run(document)
    assert "EC50" in result.summary  # type: ignore[attr-defined]
    graph = document.graphs[0]
    assert graph.family is ChartFamily.XY
    assert graph.x_axis.scale is Scale.LOG
    assert [o.analysis_id for o in graph.overlays] == [document.analyses[0].id]
    assert {s.error_bars for s in graph.series} == {ErrorBars.SEM}


def test_xy_with_replicates_fits_a_line_to_each_series() -> None:
    document = samples.xy_replicates()
    assert len(document.analyses[0].inputs) == 2
    graph = document.graphs[0]
    assert len(graph.series) == 2
    assert [o.analysis_id for o in graph.overlays] == [document.analyses[0].id]


@pytest.mark.parametrize("key", KEYS)
def test_sample_saves_and_opens_unchanged(key: str, tmp_path: Path) -> None:
    document = samples.sample(key).build()
    path = tmp_path / "sample.cvp"
    project.save(document, path)
    loaded = project.load(path)
    assert loaded.analyses == document.analyses
    assert loaded.graphs == document.graphs
    assert loaded.layouts == document.layouts
    assert [[c.name for c in t.columns] for t in loaded.tables] == [
        [c.name for c in t.columns] for t in document.tables
    ]


def test_unknown_sample() -> None:
    with pytest.raises(KeyError):
        samples.sample("nothing")


def test_paired_comparison_is_a_wilcoxon_test_with_its_bracket() -> None:
    document = samples.paired()
    result = run(document)
    assert result.method == "Wilcoxon matched-pairs signed rank test"  # type: ignore[attr-defined]
    assert "statistically significant" in result.summary  # type: ignore[attr-defined]
    graph = document.graphs[0]
    assert graph.family is ChartFamily.BAR
    assert graph.variant is ChartVariant.COLUMN_SCATTER
    assert graph.comparisons is not None
    assert graph.comparisons.analysis_id == document.analyses[0].id


def test_survival_comparison_is_a_log_rank_test_shown_on_the_curves() -> None:
    document = samples.survival()
    assert len(document.analyses[0].inputs) == 2
    result = run(document)
    assert result.method == "Log-rank (Mantel-Cox) test"  # type: ignore[attr-defined]
    assert "differs significantly" in result.summary  # type: ignore[attr-defined]
    graph = document.graphs[0]
    assert graph.family is ChartFamily.SURVIVAL
    assert len(graph.series) == 2
    assert graph.comparisons is not None
    assert graph.comparisons.analysis_id == document.analyses[0].id
    assert graph.comparisons.label is PLabel.P_VALUE
    assert graph.x_axis.title == "Days"


def test_multi_panel_figure_has_four_lettered_graphs_of_four_tables() -> None:
    document = samples.figure()
    (layout,) = document.layouts
    assert list(letters(layout).values()) == ["A", "B", "C", "D"]
    assert set(layout.graph_ids) == {g.id for g in document.graphs}
    assert {g.table_id for g in document.graphs} == {t.id for t in document.tables}
    assert len(document.tables) == 4
    assert {g.text_size for g in document.graphs} == {samples.FIGURE_TEXT_PT}
    assert all(p.right <= layout.width and p.bottom <= layout.height for p in layout.panels)
    assert [g.has_right_axis for g in document.graphs] == [False, False, True, False]


def test_multi_panel_figure_shows_the_ec50_of_its_fit() -> None:
    """The line and the text follow a number that is in the results."""
    document = samples.figure()
    fit = document.analyses[0]
    result = run(document)
    names = Names.of(document.table(fit.table_id), fit)
    line, text = document.graphs[0].annotations
    assert line.refs == text.refs
    found = find(line.refs[0], result, names)  # type: ignore[arg-type]
    assert found is not None
    assert found.value == pytest.approx(1.3866, abs=1e-4)
