"""The sample projects shown as tiles in the launcher and under the File menu (New from sample).

Each sample is built in code with the same defaults the Analyze dialog and the Plot
button use, so it always matches the current document model. Every call returns a new
document with new ids and a clean undo stack: a sample opens as a new, untitled copy.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from curvis.analysis.anchored import (
    AnchoredValue,
    Names,
    NumberStyle,
    ValueFormat,
    ValueRef,
    keyed,
)
from curvis.analysis.base import Analysis, get, load_builtin
from curvis.analysis.compare.anova_analysis import DUNNETT
from curvis.charts.builder import default_spec, new_comparisons, with_variant, with_y_axis
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import (
    VALUE_MARK,
    Annotation,
    AnnotationKind,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    LegendPosition,
    YAxis,
    default_annotation_style,
)
from curvis.core.document import Document
from curvis.data import Column, ColumnRole, ReplicateGroup, Table

GROUP_COMPARISON = "group_comparison"
DOSE_RESPONSE = "dose_response"
XY_REPLICATES = "xy_replicates"
PAIRED = "paired"
SURVIVAL = "survival"
FIGURE = "figure"


@dataclass(frozen=True)
class Sample:
    key: str
    name: str
    build: Callable[[], Document]


def _analysis(type_id: str, table: Table, **params: object) -> Analysis:
    load_builtin()
    analysis_type = get(type_id)
    defaults = analysis_type.default_params()
    return Analysis(
        type_id,
        table.id,
        analysis_type.default_inputs(table),
        replace(defaults, **params) if params else defaults,
    )


def _document(
    name: str,
    table: Table,
    analysis: Analysis,
    family: ChartFamily,
    error_bars: ErrorBars = ErrorBars.SD,
    *,
    variant: ChartVariant | None = None,
    comparisons: bool = False,
) -> Document:
    graph: ChartSpec = default_spec(table, family, [analysis], error_bars=error_bars)
    if variant is not None:
        graph = replace(graph, variant=variant)
    if comparisons:
        graph = replace(graph, comparisons=new_comparisons(graph, analysis.id))
    return Document(name=name, tables=[table], analyses=[analysis], graphs=[graph])


def group_comparison() -> Document:
    """Viability of cells treated with three drugs: one-way ANOVA with Dunnett against
    Control, drawn as bars with SD."""
    values = {
        "Control": [98.2, 101.5, 95.8, 103.1, 99.4, 97.0],
        "Drug A": [92.5, 88.1, 95.3, 90.8, 86.9, 93.4],
        "Drug B": [71.2, 76.8, 68.5, 74.9, 79.3, 70.1],
        "Drug C": [55.4, 61.2, 49.8, 58.7, 52.3, 63.0],
    }
    table = Table(
        "Viability",
        [Column.new(name, ColumnRole.Y, v, unit="%") for name, v in values.items()],
    )
    control = table.columns[0].id
    anova = _analysis("one_way_anova", table, posthoc=DUNNETT, control=control)
    return _document("Group comparison", table, anova, ChartFamily.BAR)


DOSES_UM = [0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
INHIBITION = [
    [3.2, 5.4, 8.0, 16.9, 40.1, 66.1, 86.7, 92.6, 96.8],
    [2.4, 4.1, 5.9, 12.4, 33.2, 66.9, 83.4, 90.4, 93.4],
    [5.6, 6.9, 10.5, 20.2, 48.9, 67.6, 86.3, 86.2, 90.0],
]


def dose_response() -> Document:
    """Inhibition by a compound at nine concentrations in triplicate, fitted with a
    Hill 4PL and drawn on a log X axis with the fitted curve."""
    group = ReplicateGroup("Compound")
    columns = [Column.new("Concentration", ColumnRole.X, DOSES_UM, unit="µM")]
    columns += [
        Column.new(f"Compound {i + 1}", ColumnRole.Y, v, unit="%", group_id=group.id)
        for i, v in enumerate(INHIBITION)
    ]
    table = Table("Inhibition", columns, [group])
    fit = _analysis("hill_4pl", table)
    return _document("Dose-response", table, fit, ChartFamily.XY, ErrorBars.SEM)


TIMES_MIN = [0, 5, 10, 15, 20, 25, 30]
ABSORBANCE = {
    "Control": [
        [0.254, 0.325, 0.339, 0.388, 0.461, 0.469, 0.559],
        [0.202, 0.305, 0.310, 0.397, 0.464, 0.532, 0.561],
        [0.196, 0.226, 0.353, 0.414, 0.440, 0.515, 0.542],
    ],
    "Treated": [
        [0.196, 0.385, 0.530, 0.711, 0.902, 1.062, 1.208],
        [0.232, 0.405, 0.560, 0.722, 0.894, 1.068, 1.195],
        [0.222, 0.353, 0.544, 0.708, 0.889, 1.085, 1.231],
    ],
}


def xy_replicates() -> Document:
    """Absorbance over time for two conditions in triplicate, with a straight line
    fitted to each; drawn as points with SEM."""
    columns = [Column.new("Time", ColumnRole.X, TIMES_MIN, unit="min")]
    groups = []
    for name, replicates in ABSORBANCE.items():
        group = ReplicateGroup(name)
        groups.append(group)
        columns += [
            Column.new(f"{name} {i + 1}", ColumnRole.Y, v, group_id=group.id)
            for i, v in enumerate(replicates)
        ]
    table = Table("Absorbance", columns, groups)
    linear = _analysis("linear_regression", table)
    return _document("XY with replicates", table, linear, ChartFamily.XY, ErrorBars.SEM)


HEART_RATE = {
    "Before": [72, 68, 80, 75, 66, 84, 70, 77, 79, 73],
    "After": [65, 66, 71, 74, 60, 76, 73, 73, 69, 68],
}


def paired() -> Document:
    """Resting heart rate of ten people before and after eight weeks of training: a
    Wilcoxon signed-rank test, drawn as a column scatter with its P value."""
    table = Table(
        "Heart rate",
        [Column.new(name, ColumnRole.Y, v, unit="bpm") for name, v in HEART_RATE.items()],
    )
    wilcoxon = _analysis("wilcoxon_signed_rank", table)
    return _document(
        "Paired comparison",
        table,
        wilcoxon,
        ChartFamily.BAR,
        variant=ChartVariant.COLUMN_SCATTER,
        comparisons=True,
    )


SURVIVAL_DAYS = {
    "Control": (
        [6, 8, 9, 11, 12, 13, 14, 15, 16, 18, 19, 21, 23, 26, 30],
        [1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0, 1, 1, 1, 0],
    ),
    "Treated": (
        [10, 14, 17, 19, 21, 22, 24, 26, 28, 30, 30, 30, 30, 30, 30],
        [1, 1, 1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0],
    ),
}


def survival() -> Document:
    """Survival of mice in two groups over 30 days, with censored animals: Kaplan-Meier
    curves compared with the log-rank test, whose P value the graph shows."""
    columns: list[Column] = []
    for name, (days, events) in SURVIVAL_DAYS.items():
        columns.append(Column.new(f"{name} days", ColumnRole.TIME, days, unit="days"))
        columns.append(Column.new(name, ColumnRole.EVENT, events))
    table = Table("Survival", columns)
    compare = _analysis("compare_survival", table)
    document = _document(
        "Survival comparison", table, compare, ChartFamily.SURVIVAL, comparisons=True
    )
    # The X axis is named after the first Time column ("Control days"); both are days.
    graph = document.graphs[0]
    document.graphs[0] = replace(graph, x_axis=replace(graph.x_axis, title="Days"))
    return document


TIMES_H = [0, 12, 24, 36, 48, 60, 72, 84, 96]
CULTURE = {
    # name: (unit, replicates)
    "Cell density": (
        "10⁶/mL",
        [
            [0.21, 0.34, 0.62, 1.08, 1.83, 2.71, 3.42, 3.77, 3.86],
            [0.19, 0.31, 0.55, 1.01, 1.69, 2.58, 3.29, 3.70, 3.81],
            [0.22, 0.38, 0.66, 1.19, 1.95, 2.86, 3.55, 3.92, 3.98],
        ],
    ),
    "Glucose": (
        "mM",
        [
            [25.1, 24.3, 22.9, 20.2, 16.1, 10.8, 6.2, 3.1, 1.4],
            [24.8, 24.4, 23.2, 20.8, 16.9, 11.7, 6.9, 3.6, 1.8],
            [25.3, 24.0, 22.4, 19.6, 15.2, 9.9, 5.4, 2.6, 1.1],
        ],
    ),
}

FIGURE_TEXT_PT = 8.0
"""The text size of every graph on the sample figure."""


def _culture() -> tuple[Table, ChartSpec]:
    """Cells growing in a culture and the glucose they use, in triplicate: a line graph with
    glucose on the right-hand Y axis."""
    columns = [Column.new("Time", ColumnRole.X, TIMES_H, unit="h")]
    groups = []
    for name, (unit, replicates) in CULTURE.items():
        group = ReplicateGroup(name)
        groups.append(group)
        columns += [
            Column.new(f"{name} {i + 1}", ColumnRole.Y, v, unit=unit, group_id=group.id)
            for i, v in enumerate(replicates)
        ]
    table = Table("Culture", columns, groups)
    graph = with_variant(default_spec(table, ChartFamily.XY), ChartVariant.LINE, table)
    graph = with_y_axis(graph, [groups[1].id], YAxis.RIGHT, table)
    # Room above the lines for the legend.
    return table, replace(
        graph,
        y_axis=replace(graph.y_axis, minimum=0.0, maximum=6.0),
        y2_axis=replace(graph.y2_axis, minimum=0.0, maximum=40.0),
    )


def _with_ec50(graph: ChartSpec, table: Table, fit: Analysis) -> ChartSpec:
    """``graph`` with a line at the EC50 of ``fit`` and a text that gives it. Both follow the
    result."""
    key = keyed(Names.of(table, fit))
    ref = ValueRef(fit.id, "Best-fit values", ("EC50",), key(table.replicate_groups[0].name))
    line, text = AnnotationKind.X_LINE, AnnotationKind.TEXT
    return replace(
        graph,
        annotations=(
            Annotation(
                line,
                1.0,
                0.0,
                style=default_annotation_style(line),
                links=(AnchoredValue(ref),),
            ),
            Annotation(
                text,
                0.012,
                92.0,
                text=f"EC50 = {VALUE_MARK} µM",
                inserted=(AnchoredValue(ref, ValueFormat(NumberStyle.SIGNIFICANT, 3)),),
            ),
        ),
    )


def figure() -> Document:
    """A figure for a paper, 180 mm wide: a layout with four lettered graphs of four tables.
    A dose-response curve with its EC50, bars with the comparisons of an ANOVA, a line graph
    with two Y axes and survival curves with their P value."""
    curve, bars, curves = dose_response(), group_comparison(), survival()
    culture, growth = _culture()
    inhibition, viability = curve.tables[0], bars.tables[0]
    fit, anova = curve.analyses[0], bars.analyses[0]
    dose = _with_ec50(curve.graphs[0], inhibition, fit)
    dose = replace(dose, y_axis=replace(dose.y_axis, title="Inhibition (%)"), show_legend=False)
    bar = bars.graphs[0]
    bar = replace(
        bar,
        x_axis=replace(bar.x_axis, title="Treatment"),
        y_axis=replace(bar.y_axis, title="Viability (%)"),
        comparisons=new_comparisons(bar, anova.id),
    )
    graphs = [
        # The panels have letters in place of titles, and one text size.
        replace(g, title="", text_size=FIGURE_TEXT_PT, legend_position=LegendPosition.INSIDE)
        for g in (dose, bar, growth, curves.graphs[0])
    ]
    places = ((0.0, 0.0), (92.0, 0.0), (0.0, 62.0), (92.0, 62.0))
    panels = [
        Panel(g.id, x, y, 88.0, 58.0, line_up="figure")
        for g, (x, y) in zip(graphs, places, strict=True)
    ]
    return Document(
        name="Multi-panel figure",
        tables=[inhibition, viability, culture, curves.tables[0]],
        analyses=[fit, anova, curves.analyses[0]],
        graphs=graphs,
        layouts=[LayoutSpec("Figure 1", panels=tuple(panels))],
    )


SAMPLES: tuple[Sample, ...] = (
    Sample(GROUP_COMPARISON, "Group comparison", group_comparison),
    Sample(DOSE_RESPONSE, "Dose-response", dose_response),
    Sample(XY_REPLICATES, "XY with replicates", xy_replicates),
    Sample(PAIRED, "Paired comparison", paired),
    Sample(SURVIVAL, "Survival comparison", survival),
    Sample(FIGURE, "Multi-panel figure", figure),
)


def sample(key: str) -> Sample:
    """The sample with ``key``; raises ``KeyError`` if there is none."""
    for s in SAMPLES:
        if s.key == key:
            return s
    raise KeyError(key)
