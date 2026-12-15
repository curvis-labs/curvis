"""Repeated-measures two-way ANOVA in the Analyze dialog and the Results panel: the
designs, how rows become subjects, the results and the checks before Run. The
statistics themselves are validated against R in tests/validation."""

from dataclasses import replace

import numpy as np
import pytest

from curvis.analysis import base
from curvis.analysis.base import Analysis, params_from_json
from curvis.analysis.compare.two_way_analysis import (
    ORDINARY,
    RM_BOTH,
    RM_CATEGORIES,
    RM_SERIES,
    TwoWayParams,
)
from curvis.analysis.compare.two_way_rm_anova import rm_comparisons, two_way_rm_anova
from curvis.analysis.result import Result, Value
from curvis.data import CategoryGroup, Column, ColumnRole, ReplicateGroup, Table

NAN = float("nan")

# Time (series) x Treatment (categories); rows are subjects. Each category's rows are
# its own subjects when the series are repeated.
DATA = {
    ("Day 0", "Control"): [5.1, 6.0, 4.8, 5.9, 5.5, 6.2],
    ("Day 1", "Control"): [5.4, 6.6, 5.0, 6.2, 5.9, 6.5],
    ("Day 2", "Control"): [5.6, 6.4, 5.3, 6.6, 6.1, 6.9],
    ("Day 0", "Drug"): [5.3, 5.8, 4.9, 6.1, 5.2, 6.0],
    ("Day 1", "Drug"): [6.8, 7.4, 6.1, 7.9, 6.7, 7.5],
    ("Day 2", "Drug"): [8.1, 8.9, 7.2, 9.4, 7.8, 8.8],
}
SERIES = ("Day 0", "Day 1", "Day 2")
CATEGORIES = ("Control", "Drug")


def rm_table(data: dict[tuple[str, str], list[float]] = DATA, width: int = 1) -> Table:
    cats = {name: CategoryGroup(name) for name in CATEGORIES}
    groups: list[ReplicateGroup] = []
    columns: list[Column] = []
    for (series_name, cat_name), values in data.items():
        cat = cats[cat_name]
        group = ReplicateGroup(series_name, cat.id, id=f"{series_name}_{cat_name}")
        groups.append(group)
        for k in range(width):
            columns.append(
                Column.new(f"{series_name} {cat_name} {k}", ColumnRole.Y, values, group_id=group.id)
            )
    table = Table("T", columns, groups, list(cats.values()))
    table.category_factor = "Treatment"
    table.check()
    return table


def cells(data: dict[tuple[str, str], list[float]] = DATA) -> list[list[list[float]]]:
    return [[data[(s, c)] for c in CATEGORIES] for s in SERIES]


def run_table(table: Table, **params: object) -> Result:
    kind = base.get("two_way_anova")
    analysis = Analysis(
        "two_way_anova",
        table.id,
        kind.default_inputs(table),
        replace(TwoWayParams(factor_name="Time"), **params),
    )
    return kind.run(kind.gather(table, analysis), analysis.params)


def value(result: Result, label: str) -> object:
    found: Value = next(v for v in result.values if v.label == label)
    return found.value


def test_old_projects_keep_the_ordinary_design() -> None:
    params = params_from_json(TwoWayParams, {"factor_name": "Time"})
    assert params.design == ORDINARY
    assert params.sphericity is False


def test_series_repeated_matches_the_statistics_with_greenhouse_geisser() -> None:
    result = run_table(rm_table(), design=RM_SERIES)
    stats = two_way_rm_anova(cells(), "a")
    assert result.method == (
        "Repeated-measures two-way ANOVA (Type III sums of squares, Greenhouse-Geisser correction)"
    )
    assert value(result, "P value, Time") == stats.a.gg_p_value
    assert value(result, "P value, Treatment") == stats.b.p_value
    assert value(result, "P value, Time × Treatment") == stats.interaction.gg_p_value
    assert value(result, "Number of subjects") == 12
    # Treatment is between subjects: no epsilon for it.
    labels = [v.label for v in result.values]
    assert "Greenhouse-Geisser epsilon, Time" in labels
    assert "Greenhouse-Geisser epsilon, Treatment" not in labels
    anova = result.tables[0]
    assert [r[0] for r in anova.rows] == [
        "Treatment",
        "Subjects (within Treatment)",
        "Time",
        "Time × Treatment",
        "Time × Subjects (within Treatment)",
    ]
    assert anova.rows[1][2] == 10 and anova.rows[4][2] == 20
    assert result.summary.startswith("Time is significant (F(")
    assert result.cells is not None and result.cells.n == ((6, 6), (6, 6), (6, 6))


def test_assume_sphericity_reports_the_uncorrected_p_values() -> None:
    result = run_table(rm_table(), design=RM_SERIES, sphericity=True)
    stats = two_way_rm_anova(cells(), "a")
    assert result.method == "Repeated-measures two-way ANOVA (Type III sums of squares)"
    assert value(result, "P value, Time") == stats.a.p_value
    assert "F(2, 20) = " in result.summary


def test_rows_differ_from_ordinary_anova() -> None:
    ordinary = run_table(rm_table())
    repeated = run_table(rm_table(), design=RM_SERIES)
    assert value(ordinary, "P value, Time") != value(repeated, "P value, Time")


def test_categories_and_both_repeated_build_their_own_tables() -> None:
    result = run_table(rm_table(), design=RM_CATEGORIES)
    stats = two_way_rm_anova(cells(), "b")
    assert value(result, "P value, Time") == stats.a.p_value  # between subjects
    assert [r[0] for r in result.tables[0].rows][:2] == ["Time", "Subjects (within Time)"]
    both = run_table(rm_table(), design=RM_BOTH)
    assert [r[0] for r in both.tables[0].rows] == [
        "Subjects",
        "Time",
        "Time × Subjects",
        "Treatment",
        "Treatment × Subjects",
        "Time × Treatment",
        "Time × Treatment × Subjects",
    ]
    assert value(both, "Number of subjects") == 6


def test_incomplete_subjects_are_left_out_with_a_warning() -> None:
    data = dict(DATA)
    data[("Day 1", "Drug")] = [6.8, NAN, 6.1, 7.9, 6.7, 7.5]
    result = run_table(rm_table(data), design=RM_SERIES)
    assert value(result, "Number of subjects") == 11
    assert any(w.startswith("1 subject was left out") for w in result.warnings)
    assert result.cells is not None and result.cells.n[0] == (6, 5)


def test_comparisons_within_each_category_use_the_pooled_error() -> None:
    result = run_table(rm_table(), design=RM_SERIES, comparisons="within_b")
    expected = rm_comparisons(two_way_rm_anova(cells(), "a"), "within_b")
    table = result.tables[-1]
    assert table.title == "Tukey's multiple comparisons test: Time within each Treatment"
    headings = [c.heading for c in table.columns]
    assert "DF" in headings
    p_col = headings.index("Adjusted P value")
    assert [r[p_col] for r in table.rows] == [c.p_value for c in expected.rows]
    assert result.pairs  # brackets on grouped graphs


def test_all_cells_default_to_sidak_with_repeated_measures() -> None:
    table = rm_table()
    kind = base.get("two_way_anova")
    params = replace(TwoWayParams(), design=RM_SERIES, comparisons="all_cells")
    assert "Šídák's multiple comparisons test of every cell" in kind.describe(
        table, kind.default_inputs(table), params
    )
    result = run_table(table, design=RM_SERIES, comparisons="all_cells")
    assert result.tables[-1].title.startswith("Šídák's multiple comparisons test")


def test_describe_names_the_design() -> None:
    table = rm_table()
    kind = base.get("two_way_anova")
    params = replace(TwoWayParams(), design=RM_BOTH)
    assert kind.describe(table, kind.default_inputs(table), params).startswith(
        "Repeated-measures two-way ANOVA with the Greenhouse-Geisser correction (Type III"
    )


def test_series_on_the_same_subjects_need_the_same_width() -> None:
    table = rm_table(width=2)
    kind = base.get("two_way_anova")
    # Drop one column of Day 1 in Control.
    drop = next(c for c in table.columns if c.name == "Day 1 Control 1")
    table.columns.remove(drop)
    table.check()
    params = replace(TwoWayParams(), design=RM_SERIES)
    assert kind.check(table, kind.default_inputs(table), params) == (
        "For repeated measures, the series measured on the same subjects need the same "
        "number of columns."
    )
    # Ordinary ANOVA does not care.
    assert kind.check(table, kind.default_inputs(table), TwoWayParams()) is None


def test_replicate_columns_are_matched_column_by_column() -> None:
    result = run_table(rm_table(width=2), design=RM_SERIES)
    assert value(result, "Number of subjects") == 24


def test_about_explains_the_layout_of_each_design() -> None:
    about = base.get("two_way_anova").about
    for design, words in (
        (RM_SERIES, "Each category holds its own subjects"),
        (RM_CATEGORIES, "Each series holds its own subjects"),
        (RM_BOTH, "Each row is one subject measured in every series"),
    ):
        hypothesis = about.hypothesis_for(replace(TwoWayParams(), design=design))
        assert hypothesis is not None and words in hypothesis.assumes


def test_additive_data_say_what_is_wrong() -> None:
    data = {k: [v + i for i, v in enumerate([1.0, 3.0, 2.0])] for k in DATA}
    with pytest.raises(base.AnalysisError, match="same amount in every cell"):
        run_table(rm_table(data), design=RM_BOTH)


def test_cell_sd_comes_from_the_complete_subjects() -> None:
    result = run_table(rm_table(), design=RM_SERIES)
    assert result.cells is not None
    assert result.cells.sd[2][1] == pytest.approx(np.std(DATA[("Day 2", "Drug")], ddof=1))
