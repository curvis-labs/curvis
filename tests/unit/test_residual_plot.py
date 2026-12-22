"""The residual plot (step 9.4): a graph that draws a curve fit's residuals (weighted,
for a weighted fit) against X, with a line at 0, in both renderers."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import Hill4Params
from curvis.analysis.result import Result
from curvis.charts.axes import axes_layout
from curvis.charts.builder import (
    NOT_A_FIT,
    RESIDUALS_ONLY,
    WEIGHTED_RESIDUAL_Y_TITLE,
    default_spec,
    residual_problem,
    residual_spec,
    variant_problem,
)
from curvis.charts.data import NO_FIT_RESULT, NO_RESIDUALS, compute, gather
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Scale,
    spec_from_json,
    spec_problem,
    spec_to_json,
)
from curvis.charts.style import log_allowed
from curvis.compute.graph_engine import graph_reads
from curvis.core import Document, remove_analysis
from curvis.data import Table
from tests.unit.charts_tables import dose_response_table, two_way_analysis


def fit(table: Table, weighting: str = "none") -> Analysis:
    inputs = tuple(g.id for g in table.replicate_groups)
    return Analysis("hill_4pl", table.id, inputs, Hill4Params(weighting=weighting))


def run(table: Table, analysis: Analysis) -> Result:
    kind = analysis.analysis_type
    return kind.run(kind.gather(table, analysis), analysis.params)


def setup(weighting: str = "none") -> tuple[Table, Analysis, ChartSpec, Result]:
    table = dose_response_table()
    analysis = fit(table, weighting)
    return table, analysis, residual_spec(table, analysis), run(table, analysis)


def test_only_curve_fits_have_residual_plots() -> None:
    table = dose_response_table()
    assert residual_problem(fit(table)) is None
    assert residual_problem(two_way_analysis(table)) == NOT_A_FIT
    assert residual_problem(None) == NOT_A_FIT
    with pytest.raises(ValueError, match=NOT_A_FIT):
        residual_spec(table, two_way_analysis(table))


def test_residual_spec() -> None:
    table, analysis, spec, _ = setup()
    assert (spec.family, spec.variant) == (ChartFamily.XY, ChartVariant.RESIDUALS)
    assert spec.analysis_id == analysis.id
    assert spec.x_axis.title == "Dose (M)" and spec.x_axis.scale is Scale.LOG  # concentrations
    assert spec.y_axis.title == "Residual"
    assert [s.source for s in spec.series] == [g.id for g in table.replicate_groups]
    # the same colours as the series have on a new XY graph
    xy = default_spec(table, ChartFamily.XY)
    assert [s.color for s in spec.series] == [s.color for s in xy.series]
    assert residual_spec(table, fit(table, "1/y2")).y_axis.title == WEIGHTED_RESIDUAL_Y_TITLE


def test_spec_rules_and_json() -> None:
    _, _, spec, _ = setup()
    assert spec_problem(spec) is None
    assert spec_from_json(spec_to_json(spec)) == spec
    with pytest.raises(ValueError, match="names the curve fit"):
        replace(spec, analysis_id=None)
    with pytest.raises(ValueError, match="a residual plot's Y axis is linear"):
        replace(spec, y_axis=replace(spec.y_axis, scale=Scale.LOG))
    assert not log_allowed(spec, "y") and log_allowed(spec, "x")


def test_a_residual_plot_keeps_its_type() -> None:
    table, _, spec, _ = setup()
    assert variant_problem(table, ChartVariant.SCATTER, spec) == RESIDUALS_ONLY


def test_points_are_the_residuals() -> None:
    table, analysis, spec, result = setup()
    data = compute(gather(table, spec, {analysis.id: result}))
    assert data.zero_line and data.notes == ()
    by_id = {r.series_id: r for r in result.residuals}
    for series in data.xy:
        r = by_id[series.source]
        assert len(series.px) == 27  # 9 doses x 3 replicates
        assert np.allclose(series.px, np.log10(r.x))  # log X axis
        assert np.allclose(series.py, r.residual)
        assert np.allclose(np.array(r.y) - np.array(r.fitted), r.residual)
        assert set(series.rows.tolist()) == set(range(9))


def test_weighted_points_are_the_weighted_residuals() -> None:
    table, analysis, spec, result = setup("1/y2")
    data = compute(gather(table, spec, {analysis.id: result}))
    r = {r.series_id: r for r in result.residuals}[data.xy[0].source]
    assert r.weighted_fit
    assert np.allclose(data.xy[0].py, np.array(r.residual) / np.abs(r.fitted))


def test_y_axis_includes_zero() -> None:
    table, analysis, spec, result = setup()
    shifted = replace(
        result,
        residuals=tuple(
            replace(r, weighted=tuple(v + 10 for v in r.weighted)) for r in result.residuals
        ),
    )
    data = compute(gather(table, spec, {analysis.id: shifted}))
    layout = axes_layout(spec, data)
    assert min(layout.y.low, layout.y.high) <= 0


def test_without_a_result_or_a_fit_the_graph_says_so() -> None:
    table, analysis, spec, result = setup()
    assert compute(gather(table, spec, {})).notes == (NO_FIT_RESULT,)
    empty = replace(result, residuals=())
    assert compute(gather(table, spec, {analysis.id: empty})).notes == (NO_RESIDUALS,)


def test_graph_reads_its_fit() -> None:
    table, analysis, spec, _ = setup()
    assert analysis.id in graph_reads(table, spec)


def test_deleting_the_fit_deletes_its_residual_plots() -> None:
    table, analysis, spec, _ = setup()
    doc = Document(tables=[table], analyses=[analysis], graphs=[spec])
    command = remove_analysis(doc, analysis.id)
    doc.execute(command)
    assert doc.analyses == [] and doc.graphs == []
    doc.undo_stack.undo()
    assert doc.graphs == [spec]


def test_export_draws_the_points_and_the_zero_line(tmp_path: object) -> None:
    import matplotlib

    from curvis.charts.render_mpl.figure import RC_PARAMS, make_figure

    table, analysis, spec, result = setup()
    data = compute(gather(table, spec, {analysis.id: result}))
    with matplotlib.rc_context(RC_PARAMS):
        fig = make_figure(spec, data)
        ax = fig.axes[0]
        zero = [ln for ln in ax.get_lines() if list(ln.get_ydata()) == [0, 0]]
        assert len(zero) == 1
        points = [ln for ln in ax.get_lines() if len(ln.get_xdata()) == 27]
        assert len(points) == 2
        assert all(ln.get_linestyle() == "None" for ln in points)
