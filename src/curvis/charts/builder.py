"""Default chart specs: a sensible graph of a table in one click (the Plot menu).

- **XY**: every series against the table's X column. A replicate group is one series
  with mean ± SD error bars; a Y column without a group uses the Error column directly
  to its right, if there is one, and has no error bars otherwise. Curve fits of the
  table are laid over it, and the X axis is logarithmic when a dose-response fit uses
  concentrations.
- **Bar**: one bar per series, the mean of all its values with SD error bars.
- **Heat map**: a column of cells for each series, coloured by the values. A correlation
  matrix (:func:`correlation_spec`) draws the variables of a correlation. Both keep their
  type.
- **Interaction**: the cell means of the table's latest two-way ANOVA, with the levels
  of the first factor on the X axis and one line per level of the second factor (the
  category groups), with SD error bars. An interaction graph keeps its type.

New XY graphs show a legend; bar graphs name their bars on the X axis and show one only
when the table has category groups, which a new bar graph is grouped by (one cluster per
series name, coloured by category). :func:`with_variant` changes the type of a graph,
keeping its series and their style; :func:`with_grouping` and :func:`with_palette`
change its clusters and colours.

A new graph copies its page size, palette, font and text size from
:class:`GraphDefaults` (the Settings' "New graphs"), so later changes to the Settings
never change it.

:func:`family_problem` says why a table cannot be drawn in a family; the Plot window
shows it next to the types that are not available.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace

import numpy as np

from curvis.analysis.base import Analysis, Family, rows_match_x, x_column_id
from curvis.charts.axes import is_grouped
from curvis.charts.color_scales import BLUE_RED, VIRIDIS
from curvis.charts.colors import CURVIS, ColorScheme, recolored
from curvis.charts.grouping import Entry, grouped_layout
from curvis.charts.legend_labels import LegendItem
from curvis.charts.spec import (
    DISTRIBUTION_VARIANTS,
    GROUPABLE_VARIANTS,
    HORIZONTAL_VARIANTS,
    SPREAD_ERROR_BARS,
    SYMBOL_CYCLE,
    Anchor,
    Annotation,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    Comparisons,
    ErrorBars,
    FitOverlay,
    Frame,
    GraphDefaults,
    Grouping,
    HeatMapSpec,
    LabelAngle,
    LineStyle,
    PLabel,
    Scale,
    Scaling,
    SeriesSpec,
    Symbol,
    YAxis,
    fill_fits,
)
from curvis.data import Column, ColumnRole, Series, SurvivalPair, Table, series, survival_pairs

DEFAULT_ERROR_BARS = ErrorBars.SD
"""Error bars of replicate groups in a new graph (confirmed for step 2.5)."""

NEEDS_X = "Needs an X column with values"
NEEDS_Y = "Needs a Y column"
NEEDS_SURVIVAL = "Needs a Time + Event pair"
NEEDS_TWO_WAY = "Needs a two-way ANOVA"
NEEDS_MATRIX = "Needs a correlation of three or more variables"

DOSE_RESPONSE_TYPES = (
    "hill_4pl",
    "hill_3pl",
    "five_pl",
    "biphasic",
    "bell_shaped",
    "competitive_binding",
)


TWO_WAY = "two_way_anova"
CORRELATION = "correlation"
INTERACTION_ONLY = "An interaction graph keeps its type"
RESIDUALS_ONLY = "A residual plot keeps its type"
SURVIVAL_ONLY = "A survival graph keeps its type"
HEAT_MAP_ONLY = "A heat map keeps its type"
MATRIX_ONLY = "A correlation matrix keeps its type"
CORRELATION_TITLE = "Correlation coefficient"
Z_SCORE_TITLE = "z-score"
SURVIVAL_Y_TITLE = "Survival probability"
HISTOGRAM_Y_TITLE = "Number of values"
SURVIVAL_PERCENT_TITLE = "Percent survival"
HISTOGRAM_PERCENT_TITLE = "Percent of values"
STACKED_PERCENT_TITLE = "Percent of total"
NEEDS_CATEGORIES = "Needs series in category groups"
NEEDS_MATCHED = "Needs two series with the same number of columns"
ROW_LINE_PT = 0.75
"""Width of the lines of a new before-after graph, in points."""
QQ_X_TITLE = "Actual"
QQ_Y_TITLE = "Predicted"


def two_way_analyses(table: Table, analyses: Sequence[Analysis]) -> list[Analysis]:
    """The two-way ANOVAs of ``table`` among ``analyses``, oldest first."""
    return [a for a in analyses if a.table_id == table.id and a.type == TWO_WAY]


def matrix_analyses(table: Table, analyses: Sequence[Analysis]) -> list[Analysis]:
    """The correlations of ``table`` with three or more variables, oldest first."""
    return [
        a
        for a in analyses
        if a.table_id == table.id
        and a.type == CORRELATION
        and len(a.analysis_type.selected(table, a.inputs)) > 2
    ]


def first_factor_name(analysis: Analysis) -> str:
    """The name of the first factor of a two-way ANOVA, as its results show it."""
    from curvis.analysis.compare.two_way_analysis import DEFAULT_FACTOR

    return str(getattr(analysis.params, "factor_name", "")).strip() or DEFAULT_FACTOR


def family_problem(
    table: Table, family: ChartFamily, analyses: Sequence[Analysis] = ()
) -> str | None:
    """Why ``table`` cannot be drawn as a ``family`` graph (no full stop), or None.
    ``analyses`` are the document's analyses (an interaction graph draws a two-way
    ANOVA)."""
    if family is ChartFamily.XY:
        if not rows_match_x(table):
            return NEEDS_X
        return None if series(table) else NEEDS_Y
    if family in (ChartFamily.BAR, ChartFamily.HEAT_MAP):
        return None if series(table) else NEEDS_Y
    if family is ChartFamily.SURVIVAL:
        return None if survival_pairs(table) else NEEDS_SURVIVAL
    return None if two_way_analyses(table, analyses) else NEEDS_TWO_WAY


def error_column_of(table: Table, column_id: str) -> Column | None:
    """The Error column of the ungrouped Y column ``column_id``: the column directly to
    its right, if that is an Error column. None otherwise."""
    index = table.column_index(column_id)
    column = table.columns[index]
    if column.role is not ColumnRole.Y or column.group_id is not None:
        return None
    if index + 1 < len(table.columns):
        right = table.columns[index + 1]
        if right.role is ColumnRole.ERROR:
            return right
    return None


def series_source(s: Series) -> str:
    """The id a spec uses for a series: its group id, or its single column's id."""
    return s.group_id or s.column_ids[0]


def default_series(
    table: Table,
    *,
    palette: ColorScheme = CURVIS,
    error_bars: ErrorBars = DEFAULT_ERROR_BARS,
    line: bool = False,
    skip_empty: bool = False,
    calculated: Collection[str] = (),
    selected: Collection[str] = (),
    sources: Collection[str] | None = None,
) -> tuple[SeriesSpec, ...]:
    """A styled :class:`SeriesSpec` for each series of ``table``, left to right.

    With ``skip_empty``, series without values (e.g. the empty columns of a new table)
    are left out, unless every series is empty. ``calculated`` are the ids of calculated
    columns, which count as filled before their values arrive. ``selected`` (column ids)
    keeps only the series with a selected column, see :func:`selected_series`; ``sources``
    draws exactly those series instead.
    """
    colors = palette
    specs: list[SeriesSpec] = []
    found = selected_series(series(table), selected)
    if sources is not None:
        found = [s for s in series(table) if series_source(s) in sources]
    elif skip_empty:
        found = with_values(table, found, calculated)
    for i, s in enumerate(found):
        if s.group_id is not None:
            bars, error_column = error_bars, None
        else:
            error = error_column_of(table, s.column_ids[0])
            bars = ErrorBars.ERROR_COLUMN if error is not None else ErrorBars.NONE
            error_column = error.id if error is not None else None
        specs.append(
            SeriesSpec(
                source=series_source(s),
                color=colors.series_color(i),
                symbol=SYMBOL_CYCLE[i % len(SYMBOL_CYCLE)],
                line_style=LineStyle.SOLID if line else LineStyle.NONE,
                error_bars=bars,
                error_column=error_column,
            )
        )
    return tuple(specs)


def selected_series(found: Sequence[Series], selected: Collection[str]) -> list[Series]:
    """The series of ``found`` with a column among ``selected`` (the ids of the whole
    columns selected in the table); all of them if none has one."""
    ids = set(selected)
    chosen = [s for s in found if ids.intersection(s.column_ids)]
    return chosen or list(found)


def selected_pairs(pairs: Sequence[SurvivalPair], selected: Collection[str]) -> list[SurvivalPair]:
    """The Time + Event pairs of ``pairs`` with a column among ``selected``; all of them
    if none has one."""
    ids = set(selected)
    chosen = [p for p in pairs if p.time_id in ids or p.event_id in ids]
    return chosen or list(pairs)


def with_values(
    table: Table, found: Sequence[Series], calculated: Collection[str] = ()
) -> list[Series]:
    """The series of ``found`` that hold at least one value or read a calculated column;
    all of them if none does."""
    filled = [
        s
        for s in found
        if any(
            c in calculated or bool(np.any(~np.isnan(table.column(c).values))) for c in s.column_ids
        )
    ]
    return filled or list(found)


def interaction_series(
    table: Table,
    *,
    palette: ColorScheme = CURVIS,
    error_bars: ErrorBars = DEFAULT_ERROR_BARS,
) -> tuple[SeriesSpec, ...]:
    """A styled line for each category group of ``table`` (a level of the second
    factor of a two-way ANOVA), left to right."""
    colors = palette
    return tuple(
        SeriesSpec(
            source=c.id,
            color=colors.series_color(i),
            symbol=SYMBOL_CYCLE[i % len(SYMBOL_CYCLE)],
            line_style=LineStyle.SOLID,
            error_bars=error_bars,
        )
        for i, c in enumerate(table.category_groups)
    )


def survival_series(
    table: Table,
    *,
    palette: ColorScheme = CURVIS,
    selected: Collection[str] = (),
    sources: Collection[str] | None = None,
) -> tuple[SeriesSpec, ...]:
    """A styled step curve for each Time + Event pair of ``table``, left to right. The
    symbol is unused: censored subjects are marked with ticks. ``selected`` (column ids)
    keeps only the pairs with a selected column, see :func:`selected_pairs`; ``sources``
    draws exactly those pairs instead."""
    colors = palette
    pairs = selected_pairs(survival_pairs(table), selected)
    if sources is not None:
        pairs = [p for p in survival_pairs(table) if p.source in sources]
    return tuple(
        SeriesSpec(
            source=pair.source,
            color=colors.series_color(i),
            symbol=Symbol.NONE,
            line_style=LineStyle.SOLID,
            error_bars=ErrorBars.NONE,
        )
        for i, pair in enumerate(pairs)
    )


def graph_series_names(table: Table, spec: ChartSpec) -> dict[str, str]:
    """What ``spec`` can draw from ``table``, by source: its category groups for an
    interaction graph, its Time + Event pairs for a survival graph, its series
    otherwise (with its X column for a correlation matrix)."""
    if spec.family is ChartFamily.INTERACTION:
        return {c.id: c.name for c in table.category_groups}
    if spec.family is ChartFamily.SURVIVAL:
        return {p.source: p.name for p in survival_pairs(table)}
    names = {series_source(s): s.name for s in series(table)}
    if spec.variant is ChartVariant.CORRELATION_MATRIX:
        x_id = x_column_id(table)
        if x_id is not None:
            return {x_id: table.column(x_id).name, **names}
    return names


def cell_series(sources: Sequence[str], palette: ColorScheme) -> tuple[SeriesSpec, ...]:
    """The series ``sources`` of a heat map. Its cells have the colours of its scale, so
    their styles are not drawn."""
    return tuple(
        SeriesSpec(
            source=source,
            color=palette.series_color(i),
            line_style=LineStyle.NONE,
            error_bars=ErrorBars.NONE,
        )
        for i, source in enumerate(sources)
    )


def correlation_spec(
    table: Table, analysis: Analysis, defaults: GraphDefaults | None = None
) -> ChartSpec:
    """The matrix of the correlation ``analysis`` of ``table`` as a heat map, from -1 to 1.

    Raises ``ValueError`` if it has no matrix."""
    if not matrix_analyses(table, [analysis]):
        raise ValueError(f"{NEEDS_MATRIX}.")
    d = defaults if defaults is not None else GraphDefaults()
    variables = [c.id for c in analysis.analysis_type.selected(table, analysis.inputs)]
    return ChartSpec(
        table_id=table.id,
        family=ChartFamily.HEAT_MAP,
        variant=ChartVariant.CORRELATION_MATRIX,
        series=cell_series(variables, d.palette),
        y2_axis=AxisSpec(title=CORRELATION_TITLE),
        title=table.name,
        aspect_ratio=d.aspect_ratio,
        custom_size=d.custom_size,
        palette=d.palette,
        font=d.font,
        text_size=d.text_size,
        show_legend=True,
        frame=Frame.BOX,
        heat_map=HeatMapSpec(color_scale=BLUE_RED.id),
        analysis_id=analysis.id,
    )


def with_scaling(spec: ChartSpec, scaling: Scaling, table: Table) -> ChartSpec:
    """``spec`` (a heat map) with the cells scaled so. Values and z-scores have other units,
    so between them the typed range of the colours is dropped, and the title of the colour
    bar and the colour scale change with them while they are those of a new graph."""
    heat = spec.heat_map
    if scaling is heat.scaling:
        return spec
    changed = replace(spec, heat_map=replace(heat, scaling=scaling))
    was, now = heat.scaling is not Scaling.NONE, scaling is not Scaling.NONE
    if was == now:
        return changed
    drawn = {s.source for s in spec.series}
    unit = _shared_unit(table, [s for s in series(table) if series_source(s) in drawn])
    old, new = (Z_SCORE_TITLE, unit) if was else (unit, Z_SCORE_TITLE)
    axis = replace(spec.y2_axis, minimum=None, maximum=None, major_step=None)
    if axis.title in ("", old):
        axis = replace(axis, title=new, title_spans=())
    first, then = (BLUE_RED, VIRIDIS) if was else (VIRIDIS, BLUE_RED)
    heat = replace(changed.heat_map, middle=0.0)
    if heat.color_scale == first.id:
        heat = replace(heat, color_scale=then.id)
    return replace(changed, y2_axis=axis, heat_map=heat)


RESIDUAL_Y_TITLE = "Residual"
WEIGHTED_RESIDUAL_Y_TITLE = "Weighted residual"
NOT_A_FIT = "Residual plots are for curve fits"


def residual_problem(analysis: Analysis | None) -> str | None:
    """Why ``analysis`` has no residual plot (no full stop), or None."""
    if analysis is None or not is_fit(analysis):
        return NOT_A_FIT
    return None


def residual_series(
    table: Table, analysis: Analysis, *, palette: ColorScheme = CURVIS
) -> tuple[SeriesSpec, ...]:
    """A styled set of symbols for each series of the fit ``analysis``, in the colours
    and symbols the series have on a new XY graph of ``table``."""
    fitted = {c.id for c in analysis.analysis_type.selected(table, analysis.inputs)}
    out = []
    for i, s in enumerate(series(table)):
        source = series_source(s)
        if source not in fitted:
            continue
        out.append(
            SeriesSpec(
                source=source,
                color=palette.series_color(i),
                symbol=SYMBOL_CYCLE[i % len(SYMBOL_CYCLE)],
                line_style=LineStyle.NONE,
                error_bars=ErrorBars.NONE,
            )
        )
    return tuple(out)


def residual_spec(
    table: Table, analysis: Analysis, defaults: GraphDefaults | None = None
) -> ChartSpec:
    """A residual plot of the curve fit ``analysis`` of ``table``: each point's residual
    (weighted, for a weighted fit) against X, with a line at 0.

    Raises ``ValueError`` with :func:`residual_problem`'s reason if it is not a fit."""
    problem = residual_problem(analysis)
    if problem is not None:
        raise ValueError(f"{problem}.")
    d = defaults if defaults is not None else GraphDefaults()
    x_id = x_column_id(table)
    weighted = getattr(analysis.params, "weighting", "none") != "none"
    return ChartSpec(
        table_id=table.id,
        family=ChartFamily.XY,
        variant=ChartVariant.RESIDUALS,
        series=residual_series(table, analysis, palette=d.palette),
        x_axis=AxisSpec(
            title=column_title(table.column(x_id)) if x_id is not None else "X",
            scale=Scale.LOG if fits_on_log_x(analysis) else Scale.LINEAR,
        ),
        y_axis=AxisSpec(title=WEIGHTED_RESIDUAL_Y_TITLE if weighted else RESIDUAL_Y_TITLE),
        title=f"Residuals of {analysis.title}",
        aspect_ratio=d.aspect_ratio,
        custom_size=d.custom_size,
        palette=d.palette,
        font=d.font,
        text_size=d.text_size,
        show_legend=True,
        analysis_id=analysis.id,
    )


def default_series_of(table: Table, spec: ChartSpec) -> tuple[SeriesSpec, ...]:
    """The default style of everything ``spec`` can draw from ``table``, in the graph's
    palette."""
    if spec.family is ChartFamily.INTERACTION:
        return interaction_series(table, palette=spec.palette)
    if spec.family is ChartFamily.SURVIVAL:
        return survival_series(table, palette=spec.palette)
    if spec.family is ChartFamily.HEAT_MAP:
        return cell_series(tuple(graph_series_names(table, spec)), spec.palette)
    return default_series(table, palette=spec.palette)


def is_fit(analysis: Analysis) -> bool:
    try:
        return analysis.analysis_type.family is Family.FIT
    except KeyError:
        return False


COMPARISON_TYPES = (
    "t_test",
    "mann_whitney",
    "wilcoxon_signed_rank",
    "one_way_anova",
    "kruskal_wallis",
    "friedman",
    "two_way_anova",
)
"""Analyses whose comparisons a bar-family graph can show as brackets."""
SURVIVAL_COMPARISON_TYPES = ("compare_survival",)
"""Analyses whose P value a survival graph can show."""


def is_comparison(analysis: Analysis, family: ChartFamily = ChartFamily.BAR) -> bool:
    """True for an analysis whose comparisons a graph of ``family`` can show (SPEC.md,
    Graphs): brackets on bar-family graphs, the P value on survival graphs."""
    if family is ChartFamily.SURVIVAL:
        return analysis.type in SURVIVAL_COMPARISON_TYPES
    return analysis.type in COMPARISON_TYPES


def new_comparisons(spec: ChartSpec, analysis_id: str) -> Comparisons:
    """The comparisons of ``analysis_id`` for ``spec``, keeping how the ones it shows are
    labelled. A survival graph shows a P value, never stars."""
    old = spec.comparisons
    if old is not None:
        return replace(old, analysis_id=analysis_id)
    if spec.family is ChartFamily.SURVIVAL:
        return Comparisons(analysis_id, label=PLabel.P_VALUE)
    return Comparisons(analysis_id)


def comparison_problem(spec: ChartSpec) -> str | None:
    """Why ``spec`` cannot show comparisons, or None."""
    from curvis.charts.data import comparisons_drawn

    if comparisons_drawn(spec):
        return None
    if spec.family is not ChartFamily.BAR or spec.variant in DISTRIBUTION_VARIANTS:
        return "Comparisons are shown on bar, box, violin, column scatter and before-after graphs"
    if spec.variant is ChartVariant.HORIZONTAL_BAR:
        return "Comparisons are shown on upright bars, not horizontal ones"
    return "Comparisons are shown on bar, box, violin, column scatter and before-after graphs"


def fits_on_log_x(analysis: Analysis) -> bool:
    """True for a dose-response fit whose X values are concentrations: its curve is
    spaced for, and only reads well on, a log X axis."""
    return analysis.type in DOSE_RESPONSE_TYPES and not getattr(analysis.params, "x_is_log", True)


def default_spec(
    table: Table,
    family: ChartFamily,
    analyses: Sequence[Analysis] = (),
    *,
    error_bars: ErrorBars = DEFAULT_ERROR_BARS,
    defaults: GraphDefaults | None = None,
    calculated: Collection[str] = (),
    selected: Collection[str] = (),
    sources: Collection[str] | None = None,
) -> ChartSpec:
    """A new graph of ``table`` in ``family``. ``analyses`` are the document's analyses;
    the curve fits of this table among them are overlaid on an XY graph. ``defaults``
    (the Settings' "New graphs") give its size, palette, font and text size.
    ``selected`` are the ids of the whole columns selected in the table: only the series
    (or Time + Event pairs) with a selected column are drawn, or all of them when none
    has one. An interaction graph draws the two-way ANOVA and ignores it. ``sources`` (the
    Plot window's choice) draws exactly those series, pairs or category groups instead.

    Raises ``ValueError`` with :func:`family_problem`'s reason if the table cannot be
    drawn in that family.
    """
    problem = family_problem(table, family, analyses)
    if problem is not None:
        raise ValueError(f"{problem}.")
    d = defaults if defaults is not None else GraphDefaults()
    palette = d.palette
    # Series without values (e.g. a new table's empty columns) are left out.
    found = with_values(table, selected_series(series(table), selected), calculated)
    if sources is not None:
        found = [s for s in series(table) if series_source(s) in sources]
    if family is ChartFamily.INTERACTION:
        analysis = two_way_analyses(table, analyses)[-1]
        factor = first_factor_name(analysis)
        return ChartSpec(
            table_id=table.id,
            family=family,
            variant=ChartVariant.INTERACTION,
            series=tuple(
                s
                for s in interaction_series(table, palette=palette, error_bars=error_bars)
                if sources is None or s.source in sources
            ),
            x_axis=AxisSpec(title=factor),
            y_axis=AxisSpec(title=_shared_unit(table, found)),
            title=table.name,
            aspect_ratio=d.aspect_ratio,
            custom_size=d.custom_size,
            palette=d.palette,
            font=d.font,
            text_size=d.text_size,
            show_legend=True,
            analysis_id=analysis.id,
        )
    if family is ChartFamily.HEAT_MAP:
        return ChartSpec(
            table_id=table.id,
            family=family,
            variant=ChartVariant.HEAT_MAP,
            series=cell_series([series_source(s) for s in found], palette),
            y2_axis=AxisSpec(title=_shared_unit(table, found)),
            title=table.name,
            aspect_ratio=d.aspect_ratio,
            custom_size=d.custom_size,
            palette=d.palette,
            font=d.font,
            text_size=d.text_size,
            show_legend=True,
            frame=Frame.BOX,
        )
    if family is ChartFamily.SURVIVAL:
        pairs = selected_pairs(survival_pairs(table), selected)
        if sources is not None:
            pairs = [p for p in pairs if p.source in sources] or pairs
        return ChartSpec(
            table_id=table.id,
            family=family,
            variant=ChartVariant.KAPLAN_MEIER,
            series=survival_series(table, palette=palette, selected=selected, sources=sources),
            x_axis=AxisSpec(title=column_title(table.column(pairs[0].time_id))),
            y_axis=AxisSpec(title=SURVIVAL_Y_TITLE),
            title=table.name,
            aspect_ratio=d.aspect_ratio,
            custom_size=d.custom_size,
            palette=d.palette,
            font=d.font,
            text_size=d.text_size,
            show_legend=True,
        )
    if family is ChartFamily.XY:
        x_id = x_column_id(table)
        assert x_id is not None
        fits = [a for a in analyses if a.table_id == table.id and is_fit(a)]
        log_x = any(fits_on_log_x(a) for a in fits)
        y_title = found[0].name if len(found) == 1 else ""
        return ChartSpec(
            table_id=table.id,
            family=family,
            variant=ChartVariant.SCATTER,
            series=default_series(
                table,
                palette=palette,
                error_bars=error_bars,
                skip_empty=True,
                calculated=calculated,
                selected=selected,
                sources=sources,
            ),
            x_axis=AxisSpec(
                title=column_title(table.column(x_id)),
                scale=Scale.LOG if log_x else Scale.LINEAR,
            ),
            y_axis=AxisSpec(title=y_title),
            title=table.name,
            aspect_ratio=d.aspect_ratio,
            custom_size=d.custom_size,
            palette=d.palette,
            font=d.font,
            text_size=d.text_size,
            overlays=tuple(FitOverlay(a.id) for a in fits),
            show_legend=True,
        )
    bar = ChartSpec(
        table_id=table.id,
        family=family,
        variant=ChartVariant.BAR,
        series=tuple(
            replace(s, error_bars=error_bars, error_column=None)
            for s in default_series(
                table,
                palette=palette,
                error_bars=error_bars,
                skip_empty=True,
                calculated=calculated,
                selected=selected,
                sources=sources,
            )
        ),
        y_axis=AxisSpec(title=_shared_unit(table, found)),
        title=table.name,
        aspect_ratio=d.aspect_ratio,
        custom_size=d.custom_size,
        palette=d.palette,
        font=d.font,
        text_size=d.text_size,
        show_legend=bool(table.category_groups),
    )
    if any(s.category_id is not None for s in found):
        bar = with_grouping(bar, Grouping.BY_SERIES, table)
    return bar


GRAPH_TYPES = (
    ChartVariant.SCATTER,
    ChartVariant.LINE,
    ChartVariant.BAR,
    ChartVariant.HORIZONTAL_BAR,
    ChartVariant.STACKED_BAR,
    ChartVariant.BOX,
    ChartVariant.VIOLIN,
    ChartVariant.COLUMN_SCATTER,
    ChartVariant.BEFORE_AFTER,
    ChartVariant.HISTOGRAM,
    ChartVariant.QQ_PLOT,
)
"""The types a graph can be changed to (Change graph type)."""


def variant_problem(
    table: Table, variant: ChartVariant, current: ChartSpec | None = None
) -> str | None:
    """Why a graph of ``table`` (``current``, if given) cannot be changed to
    ``variant`` (no full stop), or None."""
    if current is not None and current.family is ChartFamily.INTERACTION:
        return INTERACTION_ONLY
    if current is not None and current.variant is ChartVariant.RESIDUALS:
        return RESIDUALS_ONLY
    if current is not None and current.family is ChartFamily.SURVIVAL:
        return SURVIVAL_ONLY
    if current is not None and current.family is ChartFamily.HEAT_MAP:
        matrix = current.variant is ChartVariant.CORRELATION_MATRIX
        return MATRIX_ONLY if matrix else HEAT_MAP_ONLY
    if variant not in GRAPH_TYPES:
        return "This chart type cannot be drawn yet"
    return family_problem(table, variant.family) or arrangement_problem(table, variant)


def arrangement_problem(table: Table, variant: ChartVariant) -> str | None:
    """Why the series of ``table`` cannot be stacked or joined (no full stop), or None (also
    for the other variants)."""
    found = series(table)
    if variant is ChartVariant.STACKED_BAR and all(s.category_id is None for s in found):
        return NEEDS_CATEGORIES
    if variant is ChartVariant.BEFORE_AFTER:
        counts = [len(s.column_ids) for s in found]
        if len(set(counts)) == len(counts):
            return NEEDS_MATCHED
    return None


def _turned(annotation: Annotation) -> Annotation:
    """``annotation`` on the graph with its axes swapped (bars turned on their side)."""
    a = annotation
    if a.anchor is Anchor.PAGE:
        return a
    return replace(a, kind=a.kind.turned, x=a.y, y=a.x, x2=a.y2, y2=a.x2)


def with_variant(spec: ChartSpec, variant: ChartVariant, table: Table) -> ChartSpec:
    """``spec`` drawn as ``variant``, keeping its series, their style, the title, size,
    text and legend. Moving to the bar family turns Error-column bars into SD and makes
    the X axis the categories; moving to XY puts the table's X column on the X axis and
    uses the Error column of a Y column that has one. Fit overlays are kept, so they come
    back when the graph is XY again.

    Scatter and line are the same graph with another format: choosing one sets the line
    style (and shows the symbols) of the series, which can then be changed freely.

    Annotations anchored to the data keep their values, so they turn with bars that are
    turned on their side.

    Raises ``ValueError`` with :func:`variant_problem`'s reason.
    """
    problem = variant_problem(table, variant, spec)
    if problem is not None:
        raise ValueError(f"{problem}.")
    if (spec.variant in HORIZONTAL_VARIANTS) != (variant in HORIZONTAL_VARIANTS):
        spec = replace(spec, annotations=tuple(_turned(a) for a in spec.annotations))
    family = variant.family
    if spec.family is ChartFamily.BAR and family is ChartFamily.BAR:
        if variant is spec.variant:
            return spec
        spec = _unstacked(spec, table)
        category, value = _bar_axes(spec)
        if variant is ChartVariant.STACKED_BAR:
            value = _auto_range(value)  # a typed range is that of the bars side by side
            changed = _stacked(spec)
        else:
            changed = replace(spec, variant=variant)
        changed = _with_row_lines(changed, spec.variant)
        if variant in DISTRIBUTION_VARIANTS and spec.variant not in DISTRIBUTION_VARIANTS:
            # Overlaid series need their names: a legend when there are several.
            changed = replace(changed, show_legend=len(spec.series) > 1)
        changed = _recolor_for(changed, spec, table)
        return _with_bar_axes(changed, category, value, table)
    if spec.family is ChartFamily.BAR:
        # Back to the upright layout first, so the X axis is the categories' again.
        spec = _unstacked(spec, table)
        category, value = _bar_axes(spec)
        was = spec.variant
        spec = replace(spec, variant=ChartVariant.BAR, x_axis=category, y_axis=value)
        spec = _with_row_lines(spec, was)
    if family is spec.family:
        return _with_points(replace(spec, variant=variant))
    if family is ChartFamily.BAR:
        series = tuple(
            replace(s, error_bars=ErrorBars.SD, error_column=None)
            if s.error_bars is ErrorBars.ERROR_COLUMN
            else s
            for s in spec.series
        )
        bar = replace(spec, family=family, variant=ChartVariant.BAR, series=series)
        if variant in (ChartVariant.STACKED_BAR, ChartVariant.BEFORE_AFTER):
            bar = _with_bar_axes(bar, AxisSpec(), spec.y_axis, table)
            return with_variant(bar, variant, table)
        return _with_bar_axes(replace(bar, variant=variant), AxisSpec(), spec.y_axis, table)
    x_id = x_column_id(table)
    assert x_id is not None
    styled: list[SeriesSpec] = []
    for s in spec.series:
        error = None
        if any(c.id == s.source for c in table.columns):
            error = error_column_of(table, s.source)
        if error is not None:
            s = replace(s, error_bars=ErrorBars.ERROR_COLUMN, error_column=error.id)
        styled.append(s)
    x_axis = AxisSpec(title=column_title(table.column(x_id)))
    return _with_points(
        replace(spec, family=family, variant=variant, series=tuple(styled), x_axis=x_axis)
    )


def _auto_range(axis: AxisSpec) -> AxisSpec:
    """``axis`` without a typed range, step or break: its values have another scale."""
    return replace(
        axis,
        minimum=None,
        maximum=None,
        major_step=None,
        break_from=None,
        break_to=None,
        break_share=None,
    )


def _stacked(spec: ChartSpec) -> ChartSpec:
    """The bar-family graph ``spec`` as stacked bars of its clusters (one per series name when
    it has none). Its parts are means, so other error bars than theirs become SD."""
    grouping = Grouping.BY_SERIES if spec.grouping is Grouping.NONE else spec.grouping
    styled = tuple(
        s
        if s.error_bars is ErrorBars.NONE or s.error_bars in SPREAD_ERROR_BARS
        else replace(s, error_bars=ErrorBars.SD, error_column=None)
        for s in spec.series
    )
    return replace(spec, variant=ChartVariant.STACKED_BAR, grouping=grouping, series=styled)


def _unstacked(spec: ChartSpec, table: Table) -> ChartSpec:
    """``spec`` ready for another type: a stacked bar shows values again, on an automatic
    range."""
    if spec.variant is not ChartVariant.STACKED_BAR:
        return spec
    spec = with_value_options(spec, table, stacked_percent=False)
    return replace(spec, y_axis=_auto_range(spec.y_axis))


def _with_row_lines(spec: ChartSpec, before: ChartVariant) -> ChartSpec:
    """The thin lines of a graph that becomes a before-after graph, and the default ones
    again for a graph that was one (unless their width was chosen)."""
    now = spec.variant is ChartVariant.BEFORE_AFTER
    if now == (before is ChartVariant.BEFORE_AFTER):
        return spec
    if now:
        styled = tuple(
            replace(s, line_style=LineStyle.SOLID, line_width=ROW_LINE_PT) for s in spec.series
        )
    else:
        normal = SeriesSpec("", "#000000")
        styled = tuple(
            replace(s, line_width=normal.line_width, line_style=LineStyle.NONE)
            if s.line_width == ROW_LINE_PT
            else s
            for s in spec.series
        )
    return replace(spec, series=styled)


def matching_problem(spec: ChartSpec, table: Table) -> str | None:
    """Why the values of the before-after graph ``spec`` cannot all be joined: series of one
    cluster with other numbers of columns."""
    if spec.variant is not ChartVariant.BEFORE_AFTER:
        return None
    columns = {series_source(s): len(s.column_ids) for s in series(table)}
    entries = [
        e
        for e, s in zip(group_entries(spec, table), spec.series, strict=True)
        if s.visible and e.source in columns
    ]
    if spec.grouping is Grouping.NONE:
        clusters = {0: {columns[e.source] for e in entries}}
    else:
        clusters = {}
        for place in grouped_layout(entries, spec.grouping).places:
            clusters.setdefault(place.cluster, set()).add(columns[place.source])
    if any(len(counts) > 1 for counts in clusters.values()):
        return "Pick series with the same number of columns, so that every value has a partner"
    return None


# --- what the values show ------------------------------------------------------------------


def _value_title(spec: ChartSpec, table: Table) -> str:
    """The automatic title of the axis that an option of ``spec`` gives another meaning."""
    if spec.variant is ChartVariant.KAPLAN_MEIER:
        return SURVIVAL_PERCENT_TITLE if spec.survival_percent else SURVIVAL_Y_TITLE
    if spec.variant is ChartVariant.HISTOGRAM:
        title = HISTOGRAM_PERCENT_TITLE if spec.histogram_percent else HISTOGRAM_Y_TITLE
        return f"Cumulative {title[0].lower()}{title[1:]}" if spec.cumulative else title
    if spec.variant is ChartVariant.STACKED_BAR and spec.stacked_percent:
        return STACKED_PERCENT_TITLE
    return _shared_unit(table, series(table))


def with_value_options(spec: ChartSpec, table: Table, **options: bool) -> ChartSpec:
    """``spec`` with ``options`` (:data:`~curvis.charts.spec.VALUE_OPTIONS`), and with what
    depends on them:

    - an automatic title of the Y axis says what it shows now; a typed one is kept;
    - survival keeps a typed range, step and break, and annotations on the data, in the new
      unit; for a histogram or a stacked bar, where counts and percentages do not go over
      into each other, a typed range, step and break become Auto."""
    changed = replace(spec, **options)  # type: ignore[arg-type]
    if changed == spec:
        return spec
    old, new = _value_title(spec, table), _value_title(changed, table)
    axis = spec.y_axis
    if new != old and axis.title in {old, ""}:
        axis = replace(axis, title=new, title_spans=())
    if spec.variant is ChartVariant.KAPLAN_MEIER:
        if changed.survival_percent != spec.survival_percent:
            return _survival_scaled(replace(changed, y_axis=axis), spec.survival_percent)
    elif new != old or changed.stacked_percent != spec.stacked_percent:
        axis = _auto_range(axis)
    return replace(changed, y_axis=axis)


def _survival_scaled(spec: ChartSpec, was_percent: bool) -> ChartSpec:
    """``spec`` with what is typed in survival from 0 to 1 as percentages, or back."""

    def scaled(value: float | None) -> float | None:
        if value is None:
            return None
        # 12 digits: 0.07 is 7%, not 7.000000000000001%.
        return float(f"{value / 100 if was_percent else value * 100:.12g}")

    axis = spec.y_axis
    axis = replace(
        axis,
        minimum=scaled(axis.minimum),
        maximum=scaled(axis.maximum),
        # The step of a log axis is a number of decades.
        major_step=axis.major_step if axis.scale is Scale.LOG else scaled(axis.major_step),
        break_from=scaled(axis.break_from),
        break_to=scaled(axis.break_to),
    )
    moved = tuple(
        a if a.anchor is Anchor.PAGE else replace(a, y=scaled(a.y) or 0.0, y2=scaled(a.y2) or 0.0)
        for a in spec.annotations
    )
    return replace(spec, y_axis=axis, annotations=moved)


def _with_points(spec: ChartSpec) -> ChartSpec:
    """The series of an XY graph formatted as its variant says: symbols alone for a
    scatter, and a line through the points for a line graph. A line that is there keeps
    its style."""
    if spec.variant is ChartVariant.SCATTER:
        series = tuple(
            replace(
                s,
                line_style=LineStyle.NONE,
                symbol=SYMBOL_CYCLE[i % len(SYMBOL_CYCLE)] if s.symbol is Symbol.NONE else s.symbol,
            )
            for i, s in enumerate(spec.series)
        )
    elif spec.variant is ChartVariant.LINE:
        series = tuple(
            replace(s, line_style=LineStyle.SOLID) if s.line_style is LineStyle.NONE else s
            for s in spec.series
        )
    else:
        return spec
    return replace(spec, series=series)


def y_axis_title(spec: ChartSpec, axis: YAxis, table: Table) -> str:
    """The title of the Y axis ``axis`` made from the series of ``spec`` on it: a single
    series' name with its unit, else the unit they share; blank without either."""
    on = {s.source for s in spec.series if s.axis is axis}
    found = [s for s in series(table) if series_source(s) in on]
    unit = _shared_unit(table, found)
    if len(found) == 1:
        return f"{found[0].name} ({unit})" if unit else found[0].name
    return unit


def with_y_axis(spec: ChartSpec, sources: Collection[str], axis: YAxis, table: Table) -> ChartSpec:
    """``spec`` with the series ``sources`` on the Y axis ``axis``.

    The titles of the Y axes follow the series on them (:func:`y_axis_title`) while they
    are blank or still such a title; a typed one is kept. A left axis named after its
    single series (as a new graph's is) counts as such a title too.

    Raises ``ValueError`` when a series fills to a baseline its new, log axis cannot
    show."""
    moved = tuple(replace(s, axis=axis) if s.source in sources else s for s in spec.series)
    if moved == spec.series:
        return spec
    for s in moved:
        if not fill_fits(s, spec.y_axis, spec.y2_axis):
            raise ValueError(
                f"The {axis.label.lower()} Y axis is a log axis, which cannot show a fill to "
                f"{s.fill.baseline:g}. Enter a baseline above 0 first."
            )
    changed = replace(spec, series=moved)
    names = graph_series_names(table, spec)

    def titled(old: AxisSpec, side: YAxis) -> AxisSpec:
        automatic = {"", y_axis_title(spec, side, table)}
        on = [s.source for s in spec.series if s.axis is side]
        if len(on) == 1:
            automatic.add(names.get(on[0], ""))
        title = y_axis_title(changed, side, table)
        if old.title not in automatic or title == old.title:
            return old
        return replace(old, title=title, title_spans=())

    return replace(
        changed,
        y_axis=titled(spec.y_axis, YAxis.LEFT),
        y2_axis=titled(spec.y2_axis, YAxis.RIGHT),
    )


def with_fit(spec: ChartSpec, analysis: Analysis) -> ChartSpec:
    """``spec`` with the fitted curves of ``analysis`` laid over it. A linear X axis that
    the user has not limited becomes logarithmic for a dose-response fit on
    concentrations."""
    new = spec.with_overlay(FitOverlay(analysis.id))
    axis = new.x_axis
    if (
        fits_on_log_x(analysis)
        and axis.scale is Scale.LINEAR
        and axis.minimum is None
        and axis.maximum is None
    ):
        new = replace(new, x_axis=replace(axis, scale=Scale.LOG))
    return new


def _recolor_for(changed: ChartSpec, before: ChartSpec, table: Table) -> ChartSpec:
    """Colours that suit ``changed``'s variant when it is grouped and ``before``'s was
    not, or the other way round: a grouped graph colours by category (or series name),
    one that cannot be grouped (histogram, QQ plot) gives each series its own.
    The grouping is kept, so it comes back with a type that can be grouped."""
    if changed.grouping is Grouping.NONE:
        return changed
    if changed.grouping is not before.grouping:
        return with_grouping(changed, changed.grouping, table)
    was = before.variant in GROUPABLE_VARIANTS
    now = changed.variant in GROUPABLE_VARIANTS
    if was == now:
        return changed
    if now:
        return with_grouping(changed, changed.grouping, table)
    return replace(with_grouping(changed, Grouping.NONE, table), grouping=changed.grouping)


def _bar_axes(spec: ChartSpec) -> tuple[AxisSpec, AxisSpec]:
    """(category axis, value axis) of a bar-family graph, whichever way it is drawn.
    A histogram's value axis is its X axis; it has no category axis."""
    if spec.variant in HORIZONTAL_VARIANTS:
        return spec.y_axis, spec.x_axis
    if spec.variant in DISTRIBUTION_VARIANTS:
        return AxisSpec(), spec.x_axis
    return spec.x_axis, spec.y_axis


def _with_bar_axes(spec: ChartSpec, category: AxisSpec, value: AxisSpec, table: Table) -> ChartSpec:
    """``spec`` with the category and value axes put where its variant draws them."""
    if spec.variant in HORIZONTAL_VARIANTS:
        return replace(spec, x_axis=value, y_axis=replace(category, label_angle=LabelAngle.AUTO))
    if spec.variant is ChartVariant.HISTOGRAM:
        if not value.title:
            value = replace(value, title=_shared_unit(table, series(table)))
        return replace(spec, x_axis=value, y_axis=AxisSpec(title=_value_title(spec, table)))
    if spec.variant is ChartVariant.QQ_PLOT:
        # Actual values on X, as GraphPad Prism; the predicted values share their units.
        unit = _shared_unit(table, series(table))
        x_title = f"{QQ_X_TITLE} ({unit})" if unit else QQ_X_TITLE
        y_title = f"{QQ_Y_TITLE} ({unit})" if unit else QQ_Y_TITLE
        return replace(
            spec,
            x_axis=replace(value, title=x_title, scale=Scale.LINEAR),
            y_axis=AxisSpec(title=y_title),
        )
    return replace(spec, x_axis=category, y_axis=value)


def with_grouping(spec: ChartSpec, grouping: Grouping, table: Table) -> ChartSpec:
    """``spec`` laid out with ``grouping``, its series recoloured to match: grouped, the
    series of one colour (a category, or a series name) share the palette's colour of
    that place; not grouped, each series takes the palette's colours in turn."""
    if grouping is Grouping.NONE:
        colors = [spec.palette.series_color(i) for i in range(len(spec.series))]
    else:
        colors = [
            spec.palette.series_color(i)
            for i in grouped_color_indexes(group_entries(spec, table), grouping)
        ]
    styled = tuple(replace(s, color=c) for s, c in zip(spec.series, colors, strict=True))
    return replace(spec, grouping=grouping, series=styled)


def group_entries(spec: ChartSpec, table: Table) -> list[Entry]:
    """The series of ``spec`` as :mod:`curvis.charts.grouping` sees them."""
    categories = {c.id: c.name for c in table.category_groups}
    found = {series_source(s): s for s in series(table)}
    entries = []
    for s in spec.series:
        known = found.get(s.source)
        name = known.name if known is not None else ""
        category = categories.get(known.category_id or "") if known is not None else None
        entries.append(Entry(s.source, name, category))
    return entries


def legend_items(spec: ChartSpec, table: Table) -> list[LegendItem]:
    """The entries the legend of ``spec`` can list, from ``table``: one per series, or per
    colour of a grouped graph."""
    if is_grouped(spec):
        found = grouped_layout(group_entries(spec, table), spec.grouping)
        return [(found.sources(key), name) for key, name in found.legend()]
    names = graph_series_names(table, spec)
    return [((s.source,), names.get(s.source, "")) for s in spec.series]


def grouped_color_indexes(entries: Sequence[Entry], grouping: Grouping) -> list[int]:
    """The palette index of each entry's colour in a graph grouped by ``grouping``."""
    found = grouped_layout(entries, grouping)
    keys = [key for key, _name in found.legend()]
    return [keys.index(p.color_key) for p in found.places]


def with_palette(spec: ChartSpec, palette: ColorScheme) -> ChartSpec:
    """``spec`` in ``palette``: the page, ink and series colours change; series that
    shared a colour share the new one."""
    colors = recolored([s.color for s in spec.series], palette)
    styled = tuple(replace(s, color=c) for s, c in zip(spec.series, colors, strict=True))
    return replace(spec, palette=palette, series=styled)


def column_title(column: Column) -> str:
    """An axis title for a column: its name, with the unit in brackets if it has one."""
    return f"{column.name} ({column.unit})" if column.unit else column.name


def _shared_unit(table: Table, found: Sequence[Series]) -> str:
    units = {table.column(c).unit for s in found for c in s.column_ids}
    return units.pop() if len(units) == 1 else ""
