"""The QQ plot graph type (step 8.3): titles, data, axes and marks."""

from dataclasses import replace

import numpy as np
import pytest

from curvis.charts.axes import axes_layout
from curvis.charts.builder import comparison_problem, default_spec, with_variant
from curvis.charts.data import compute, gather
from curvis.charts.marks import bar_marks
from curvis.charts.spec import ChartFamily, ChartVariant, Symbol
from curvis.charts.style import log_allowed, number_axes
from curvis.charts.tooltips import describe_qq
from curvis.data import Column, Table
from tests.unit.charts_tables import spread_table


def _qq(table: Table | None = None):  # type: ignore[no-untyped-def]
    table = table or spread_table()
    spec = with_variant(default_spec(table, ChartFamily.BAR), ChartVariant.QQ_PLOT, table)
    return spec, compute(gather(table, spec, {}))


def test_a_qq_plot_puts_actual_values_on_x_and_predicted_on_y() -> None:
    spec, data = _qq()
    assert spec.variant.label == "QQ plot"
    assert (spec.x_axis.title, spec.y_axis.title) == ("Actual (mM)", "Predicted (mM)")
    assert spec.show_legend
    assert [q.name for q in data.qq] == ["Control", "Low", "High"]
    for q in data.qq:
        assert np.all(np.diff(q.actual) >= 0)
        assert np.mean(q.predicted) == pytest.approx(np.mean(q.actual))


def test_both_axes_are_numbers_and_stay_linear() -> None:
    spec, _data = _qq()
    assert number_axes(spec) == frozenset({"x", "y"})
    assert not log_allowed(spec, "x") and not log_allowed(spec, "y")
    assert comparison_problem(spec) is not None


def test_the_axes_share_a_range_and_the_identity_line_crosses_it() -> None:
    spec, data = _qq()
    layout = axes_layout(spec, data)
    assert (layout.x.low, layout.x.high) == (layout.y.low, layout.y.high)
    marks = bar_marks(spec, data, layout)
    assert len(marks.points) == 3
    ((start, end),) = marks.over[0].segments
    assert start == (layout.x.low, layout.x.low) and end == (layout.x.high, layout.x.high)
    assert len(marks.hits) == sum(len(q.actual) for q in data.qq)
    assert [e.name for e in marks.legend] == ["Control", "Low", "High"]


def test_hidden_series_and_their_symbols() -> None:
    spec, data = _qq()
    first, *rest = spec.series
    series = (replace(first, symbol=Symbol.NONE), *(replace(s, visible=False) for s in rest))
    marks = bar_marks(replace(spec, series=series), data, axes_layout(spec, data))
    assert [p.symbol for p in marks.points] == [Symbol.CIRCLE]


def test_series_with_fewer_than_two_values_are_noted() -> None:
    table = Table(
        "T",
        [
            Column.new("A", "Y", [1.0, 2.5, 3.0, 4.2], id="a"),
            Column.new("B", "Y", [2.0, np.nan, np.nan, np.nan], id="b"),
        ],
    )
    _spec, data = _qq(table)
    assert [q.name for q in data.qq] == ["A"]
    assert data.notes == ("B has fewer than 2 values, so no QQ points.",)


def test_the_tooltip_gives_the_value_and_its_prediction() -> None:
    _spec, data = _qq()
    text = describe_qq(data.qq[0], 0)
    assert text.splitlines()[0] == "Control"
    assert text.splitlines()[1].startswith("Actual: ")
    assert text.splitlines()[2].startswith("Predicted: ")
