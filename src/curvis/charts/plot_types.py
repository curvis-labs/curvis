"""The graph types of the Plot window (SPEC.md, Plot window), and the graph each makes.

A :class:`PlotType` is what the user picks. Most are a
:class:`~curvis.charts.spec.ChartVariant`; *Scatter*, *Points and line* and *Line only* are
three formats of one XY graph, told apart by the symbols and lines of its series
(:func:`plot_type`), so nothing about them is stored.

:class:`Plotter` makes the graph from a :class:`Choice`: a new one of a table, or an
existing one changed. The Plot window shows its choices and draws the result; it knows
nothing about specs. :func:`with_plot_type` alone changes the type, for the Format dialog
too, so both give the same graph.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from curvis.analysis.base import Analysis
from curvis.charts.builder import (
    NEEDS_MATRIX,
    NEEDS_TWO_WAY,
    arrangement_problem,
    correlation_spec,
    default_series,
    default_series_of,
    default_spec,
    error_column_of,
    family_problem,
    graph_series_names,
    is_fit,
    matching_problem,
    matrix_analyses,
    residual_spec,
    selected_pairs,
    selected_series,
    series_source,
    two_way_analyses,
    variant_problem,
    with_grouping,
    with_scaling,
    with_value_options,
    with_values,
    with_variant,
)
from curvis.charts.data import draws_replicates
from curvis.charts.spec import (
    ANALYSIS_VARIANTS,
    GROUPABLE_VARIANTS,
    POINT_VARIANTS,
    POINTS_VARIANTS,
    SYMBOL_CYCLE,
    VALUE_OPTIONS,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorDisplay,
    GraphDefaults,
    Grouping,
    LineStyle,
    Scaling,
    SeriesSpec,
    Symbol,
)
from curvis.data import ColumnRole, Table, series, survival_pairs
from curvis.data.ids import new_id

NEEDS_FIT = "Needs a curve fit"
NEW_GRAPHS_ONLY = "Make a new graph with Plot"
NOTHING_TO_PLOT = "This table has nothing to plot yet. Give a column the role Y."
NO_ERROR_BARS = "Needs replicates or an Error column"
NO_CLUSTERS = "Put series in category groups to cluster them"


class PlotType(StrEnum):
    """The graph types, in the order the Plot window shows them."""

    SCATTER = "scatter"
    POINTS_LINE = "points_line"
    LINE_ONLY = "line_only"
    BAR = "bar"
    HORIZONTAL_BAR = "horizontal_bar"
    STACKED_BAR = "stacked_bar"
    COLUMN_SCATTER = "column_scatter"
    BEFORE_AFTER = "before_after"
    BOX = "box"
    VIOLIN = "violin"
    HISTOGRAM = "histogram"
    QQ_PLOT = "qq_plot"
    HEAT_MAP = "heat_map"
    KAPLAN_MEIER = "kaplan_meier"
    INTERACTION = "interaction"
    RESIDUALS = "residual_plot"
    CORRELATION_MATRIX = "correlation_matrix"

    @property
    def variant(self) -> ChartVariant:
        if self in (PlotType.POINTS_LINE, PlotType.LINE_ONLY):
            return ChartVariant.LINE
        return ChartVariant(self.value)

    @property
    def label(self) -> str:
        return _LABELS.get(self) or self.variant.label

    @property
    def about(self) -> str:
        """One sentence on what it shows."""
        return _ABOUT[self]


_LABELS = {
    PlotType.POINTS_LINE: "Points and line",
    PlotType.LINE_ONLY: "Line only",
    PlotType.KAPLAN_MEIER: "Kaplan-Meier",
}
_ABOUT = {
    PlotType.SCATTER: "Y against X, with a symbol for each point.",
    PlotType.POINTS_LINE: "Y against X, with the points joined by a line.",
    PlotType.LINE_ONLY: "Only the line, for dense data. Error bars become a shaded band.",
    PlotType.BAR: "A bar for each group, up to its mean.",
    PlotType.HORIZONTAL_BAR: "Bars on their side, which leaves room for long names.",
    PlotType.STACKED_BAR: "The means of a cluster on top of each other, or as 100%.",
    PlotType.COLUMN_SCATTER: "Every value as a symbol, with the mean and error bars.",
    PlotType.BEFORE_AFTER: "Paired values (same row), joined by lines.",
    PlotType.BOX: "Median, quartiles and range of each group.",
    PlotType.VIOLIN: "The shape of the distribution of each group.",
    PlotType.HISTOGRAM: "How many values fall in each range.",
    PlotType.QQ_PLOT: "Shows whether the values follow a normal distribution.",
    PlotType.HEAT_MAP: "The rows and columns of the table as colored cells.",
    PlotType.KAPLAN_MEIER: "The share of subjects without an event over time.",
    PlotType.INTERACTION: "The means of a two-way ANOVA, with a line per category.",
    PlotType.RESIDUALS: "How far each point is from its fitted curve.",
    PlotType.CORRELATION_MATRIX: "The correlation of every pair of variables as colored cells.",
}

SECTIONS: tuple[tuple[str, tuple[PlotType, ...]], ...] = (
    ("X and Y", (PlotType.SCATTER, PlotType.POINTS_LINE, PlotType.LINE_ONLY)),
    (
        "Groups",
        (
            PlotType.BAR,
            PlotType.HORIZONTAL_BAR,
            PlotType.STACKED_BAR,
            PlotType.COLUMN_SCATTER,
            PlotType.BEFORE_AFTER,
            PlotType.BOX,
            PlotType.VIOLIN,
        ),
    ),
    ("Distribution", (PlotType.HISTOGRAM, PlotType.QQ_PLOT)),
    ("Whole table", (PlotType.HEAT_MAP,)),
    ("Survival", (PlotType.KAPLAN_MEIER,)),
    (
        "Results of an analysis",
        (PlotType.INTERACTION, PlotType.RESIDUALS, PlotType.CORRELATION_MATRIX),
    ),
)
XY_TYPES = (PlotType.SCATTER, PlotType.POINTS_LINE, PlotType.LINE_ONLY)
KEEP_THEIR_TYPE = (
    PlotType.HEAT_MAP,
    PlotType.KAPLAN_MEIER,
    PlotType.INTERACTION,
    PlotType.RESIDUALS,
    PlotType.CORRELATION_MATRIX,
)
CHANGEABLE = tuple(t for t in PlotType if t not in KEEP_THEIR_TYPE)
"""The types a graph can be changed to."""
SPREADS = (
    ErrorBars.NONE,
    ErrorBars.SD,
    ErrorBars.SEM,
    ErrorBars.CI95,
    ErrorBars.RANGE,
    ErrorBars.IQR,
)
STACKED_SPREADS = (ErrorBars.NONE, ErrorBars.SD, ErrorBars.SEM, ErrorBars.CI95)
"""The parts of a stacked bar are means, so it has the error bars of a mean."""


def plot_type(spec: ChartSpec) -> PlotType:
    """The type to name the graph by. The three XY types follow the format of the series:
    a line graph while a series has a line, and Line only when none has symbols too."""
    if spec.variant not in POINT_VARIANTS:
        return PlotType(spec.variant.value)
    if spec.shown_variant is ChartVariant.SCATTER:
        return PlotType.SCATTER
    symbols = not spec.series or any(s.symbol is not Symbol.NONE for s in spec.series)
    return PlotType.POINTS_LINE if symbols else PlotType.LINE_ONLY


def type_problem(
    table: Table,
    kind: PlotType,
    analyses: Sequence[Analysis] = (),
    current: ChartSpec | None = None,
) -> str | None:
    """Why ``table`` cannot be drawn as ``kind``, or the graph ``current`` of it not be
    changed to it (no full stop), or None."""
    if current is not None:
        if kind is plot_type(current):
            return None
        problem = variant_problem(table, ChartVariant.BAR, current)
        if current.variant not in {t.variant for t in CHANGEABLE}:
            return problem
        if kind not in CHANGEABLE:
            return NEW_GRAPHS_ONLY
        return variant_problem(table, kind.variant, current)
    if kind is PlotType.RESIDUALS:
        return None if fits_of(table, analyses) else NEEDS_FIT
    if kind is PlotType.CORRELATION_MATRIX:
        return None if matrix_analyses(table, analyses) else NEEDS_MATRIX
    problem = family_problem(table, kind.variant.family, analyses)
    return problem or arrangement_problem(table, kind.variant)


def fits_of(table: Table, analyses: Sequence[Analysis]) -> list[Analysis]:
    """The curve fits of ``table``, oldest first."""
    return [a for a in analyses if a.table_id == table.id and is_fit(a)]


def with_plot_type(
    spec: ChartSpec, kind: PlotType, table: Table, before: ChartSpec | None = None
) -> ChartSpec:
    """``spec`` drawn as ``kind``, keeping the rest of its formatting (see
    :func:`~curvis.charts.builder.with_variant`).

    *Line only* takes the symbols away and draws the error bars as a band. Leaving it gives
    both back: as they are in ``before`` (the graph before it was Line only) for the series
    it has, else the default symbols and bars.

    Raises ``ValueError`` when the graph cannot be changed to it."""
    was = plot_type(spec)
    if kind is was:
        return spec
    if was is PlotType.LINE_ONLY:
        spec = _with_symbols(spec, before)
    changed = with_variant(spec, kind.variant, table)
    if kind is PlotType.POINTS_LINE:
        # A scatter whose symbols were taken away shows them again.
        if all(s.symbol is Symbol.NONE for s in changed.series):
            changed = _with_symbols(changed, before)
    elif kind is PlotType.LINE_ONLY:
        lines = tuple(
            replace(
                s,
                symbol=Symbol.NONE,
                error_style=replace(s.error_style, show_as=ErrorDisplay.BAND),
            )
            for s in changed.series
        )
        changed = replace(changed, series=lines)
    return changed


def _with_symbols(spec: ChartSpec, before: ChartSpec | None) -> ChartSpec:
    styled = []
    for i, s in enumerate(spec.series):
        old = before.series_for(s.source) if before is not None else None
        symbol = old.symbol if old is not None else Symbol.NONE
        if symbol is Symbol.NONE:
            symbol = SYMBOL_CYCLE[i % len(SYMBOL_CYCLE)]
        show_as = old.error_style.show_as if old is not None else ErrorDisplay.BARS
        styled.append(
            replace(s, symbol=symbol, error_style=replace(s.error_style, show_as=show_as))
        )
    return replace(spec, series=tuple(styled))


# --- error bars ----------------------------------------------------------------------------


def error_choices(spec: ChartSpec, table: Table) -> tuple[ErrorBars, ...] | None:
    """The error bars that ``spec`` can show for all its series at once: none when its
    values have no spread, None when its type has no error bars."""
    if spec.family is ChartFamily.INTERACTION:
        return (ErrorBars.NONE, ErrorBars.SD, ErrorBars.SEM)
    if spec.variant in (ChartVariant.BAR, ChartVariant.HORIZONTAL_BAR, ChartVariant.COLUMN_SCATTER):
        return SPREADS
    if spec.variant is ChartVariant.STACKED_BAR:
        return None if spec.stacked_percent else STACKED_SPREADS
    if spec.variant is ChartVariant.BEFORE_AFTER:
        return SPREADS if spec.show_mean else None
    if spec.variant not in POINT_VARIANTS:
        return None
    if any(_shows_spread(s, spec, table) for s in spec.series):
        return SPREADS
    if any(_error_column(s, table) for s in spec.series):
        return (ErrorBars.NONE, ErrorBars.ERROR_COLUMN)
    return ()


def error_bars_of(spec: ChartSpec, table: Table) -> ErrorBars | None:
    """The error bars that the series of ``spec`` share (None: they differ). On an XY graph
    the series with replicates decide; the others have an Error column or nothing."""
    chosen = spec.series
    if spec.variant in POINT_VARIANTS:
        replicated = tuple(s for s in chosen if _shows_spread(s, spec, table))
        chosen = replicated or tuple(s for s in chosen if _error_column(s, table))
    kinds = {s.error_bars for s in chosen}
    return kinds.pop() if len(kinds) == 1 else None


def with_error_bars(spec: ChartSpec, bars: ErrorBars, table: Table) -> ChartSpec:
    """``spec`` with the error bars ``bars`` on every series. On an XY graph a series
    without replicates shows its Error column, if it has one, unless ``bars`` is None."""
    styled = []
    for s in spec.series:
        if (
            spec.variant in POINT_VARIANTS
            and draws_replicates(spec, s)
            and _has_replicates(s, table)
        ):
            pass  # no error bars while its replicates are drawn; it keeps its own
        elif spec.variant not in POINT_VARIANTS or _has_replicates(s, table):
            s = replace(s, error_bars=bars, error_column=None)
        elif column := _error_column(s, table):
            shown = ErrorBars.NONE if bars is ErrorBars.NONE else ErrorBars.ERROR_COLUMN
            s = replace(s, error_bars=shown, error_column=column)
        styled.append(s)
    return replace(spec, series=tuple(styled))


def _has_replicates(style: SeriesSpec, table: Table) -> bool:
    return any(g.id == style.source for g in table.replicate_groups)


def _shows_spread(style: SeriesSpec, spec: ChartSpec, table: Table) -> bool:
    """Whether the XY series ``style`` can have error bars of its replicates."""
    return _has_replicates(style, table) and not draws_replicates(spec, style)


def has_option(spec: ChartSpec, name: str, table: Table) -> bool:
    """Whether the option ``name`` (of :data:`~curvis.charts.spec.VALUE_OPTIONS`) changes
    what a graph like ``spec`` shows."""
    if name == "replicate_points":
        return (
            spec.variant in POINT_VARIANTS
            and plot_type(spec) is not PlotType.LINE_ONLY
            and any(_has_replicates(s, table) for s in spec.series)
        )
    return spec.variant is _OPTION_VARIANTS[name]


_OPTION_VARIANTS = {
    "histogram_percent": ChartVariant.HISTOGRAM,
    "cumulative": ChartVariant.HISTOGRAM,
    "stacked_percent": ChartVariant.STACKED_BAR,
    "show_mean": ChartVariant.BEFORE_AFTER,
    "survival_percent": ChartVariant.KAPLAN_MEIER,
}


def _error_column(style: SeriesSpec, table: Table) -> str | None:
    if not any(c.id == style.source for c in table.columns):
        return None
    found = error_column_of(table, style.source)
    return found.id if found is not None else None


def can_cluster(spec: ChartSpec, table: Table) -> bool:
    """Whether a series of ``spec`` is in a category group of ``table``."""
    drawn = {s.source for s in spec.series}
    return any(s.category_id is not None and series_source(s) in drawn for s in series(table))


# --- making the graph ------------------------------------------------------------------------


@dataclass(frozen=True)
class Choice:
    """What the user picked. None keeps what the graph has by itself (for a new graph the
    defaults), so options the user did not touch never change it."""

    kind: PlotType
    sources: tuple[str, ...]
    """The series, Time + Event pairs or category groups to draw."""
    analysis_id: str | None = None
    """The two-way ANOVA of an interaction graph, the curve fit of a residual plot, or the
    correlation of a matrix."""
    error_bars: ErrorBars | None = None
    show_points: bool | None = None
    grouping: Grouping | None = None
    show_bands: bool | None = None
    replicate_points: bool | None = None
    show_mean: bool | None = None
    stacked_percent: bool | None = None
    histogram_percent: bool | None = None
    cumulative: bool | None = None
    survival_percent: bool | None = None
    row_names: str | None = None
    """Heat maps: a column's id, or :data:`~curvis.charts.spec.ROW_NUMBERS`."""
    every_replicate: bool | None = None
    scaling: Scaling | None = None
    show_values: bool | None = None


class Plotter:
    """Makes the graph of a :class:`Choice` from ``table``: a new one, or ``current``
    changed.

    ``analyses`` are the document's analyses, ``defaults`` the Settings' "New graphs",
    ``calculated`` the ids of calculated columns (which count as filled) and ``selected``
    those of the whole columns selected in the table.
    """

    def __init__(
        self,
        table: Table,
        analyses: Sequence[Analysis] = (),
        *,
        defaults: GraphDefaults | None = None,
        calculated: Collection[str] = (),
        selected: Collection[str] = (),
        current: ChartSpec | None = None,
    ) -> None:
        self.table = table
        self.analyses = tuple(analyses)
        self.defaults = defaults if defaults is not None else GraphDefaults()
        self.calculated = calculated
        self.selected = selected
        self.current = current
        self._id = current.id if current is not None else new_id()

    def problem(self, kind: PlotType) -> str | None:
        return type_problem(self.table, kind, self.analyses, self.current)

    def opening_type(self) -> PlotType | None:
        """The type chosen at the start: the graph's own, or for a new graph the one that
        suits the table. None when the table has nothing to plot."""
        if self.current is not None:
            return plot_type(self.current)
        order = [PlotType.KAPLAN_MEIER, PlotType.SCATTER, PlotType.BAR]
        if self._selected_a_series():
            order = [*order[1:], order[0]]
        for kind in order:
            if self.problem(kind) is None:
                # A default style can give the points of a new graph a line.
                return plot_type(self._new(kind, self.start(kind), None))
        return None

    def _selected_a_series(self) -> bool:
        """Whether the columns selected are of Y series and not of Time + Event pairs."""
        roles = {c.role for c in self.table.columns if c.id in self.selected}
        return ColumnRole.Y in roles and not roles & {ColumnRole.TIME, ColumnRole.EVENT}

    def analyses_for(self, kind: PlotType) -> list[Analysis]:
        """The analyses whose results ``kind`` can show, oldest first."""
        if kind is PlotType.INTERACTION:
            return two_way_analyses(self.table, self.analyses)
        if kind is PlotType.CORRELATION_MATRIX:
            return matrix_analyses(self.table, self.analyses)
        return fits_of(self.table, self.analyses) if kind is PlotType.RESIDUALS else []

    def start_analysis(self, kind: PlotType) -> str | None:
        """The analysis shown at the start: the graph's own, or the newest."""
        if self.current is not None:
            return self.current.analysis_id
        found = self.analyses_for(kind)
        return found[-1].id if found else None

    def names(self, kind: PlotType, analysis_id: str | None = None) -> dict[str, str]:
        """What ``kind`` can draw, by source, in the order of the table. Series without
        values are left out, unless they are drawn at the start."""
        table = self.table
        if kind is PlotType.INTERACTION:
            return {c.id: c.name for c in table.category_groups}
        if kind is PlotType.KAPLAN_MEIER:
            return {p.source: p.name for p in survival_pairs(table)}
        categories = {c.id: c.name for c in table.category_groups}
        everything = {
            # Replicate groups of two categories often share a name: "Control (Male)".
            series_source(s): f"{s.name} ({categories[s.category_id]})"
            if s.category_id in categories
            else s.name
            for s in series(table)
        }
        if kind is PlotType.CORRELATION_MATRIX:
            found = self._analysis(kind, analysis_id)
            if found is not None:
                variables = found.analysis_type.selected(table, found.inputs)
                return {c.id: everything.get(c.id, c.name) for c in variables}
            if self.current is None:
                return {}
            known = graph_series_names(table, self.current)
            return {k: name for k, name in known.items() if k in self.start(kind)}
        if kind is PlotType.RESIDUALS:
            fit = self._analysis(kind, analysis_id)
            if fit is None:  # deleted; its residual plot can still be opened
                drawn = self.start(kind) if self.current is not None else ()
                return {k: name for k, name in everything.items() if k in drawn}
            fitted = {c.id for c in fit.analysis_type.selected(table, fit.inputs)}
            return {k: name for k, name in everything.items() if k in fitted}
        filled = {series_source(s) for s in with_values(table, series(table), self.calculated)}
        filled |= set(self.start(kind))
        return {k: name for k, name in everything.items() if k in filled}

    def start(self, kind: PlotType, analysis_id: str | None = None) -> tuple[str, ...]:
        """The sources drawn at the start: the graph's own, or for a new graph those of the
        columns selected in the table (all of them when none is)."""
        table = self.table
        if self.current is not None:
            known = graph_series_names(table, self.current)
            return tuple(s.source for s in self.current.series if s.source in known)
        if kind.variant in ANALYSIS_VARIANTS:
            return tuple(self.names(kind, analysis_id))
        if kind is PlotType.KAPLAN_MEIER:
            return tuple(p.source for p in selected_pairs(survival_pairs(table), self.selected))
        found = selected_series(series(table), self.selected)
        return tuple(series_source(s) for s in with_values(table, found, self.calculated))

    def spec(self, choice: Choice) -> ChartSpec:
        """The graph of ``choice``. Raises ``ValueError`` with the reason when the table
        cannot be drawn so, or nothing is picked."""
        if not choice.sources:
            raise ValueError("Pick a series to plot.")
        if self.current is None:
            spec = self._new(choice.kind, choice.sources, choice.analysis_id)
        else:
            spec = self._with_sources(self.current, choice.sources)
            if choice.analysis_id not in (None, spec.analysis_id):
                spec = self._with_analysis(spec, choice)
        if plot_type(spec) is not choice.kind:
            spec = with_plot_type(spec, choice.kind, self.table)
        spec = self._with_options(spec, choice)
        problem = matching_problem(spec, self.table)
        if problem is not None and spec != self.current:
            raise ValueError(f"{problem}.")
        return spec

    def _with_options(self, spec: ChartSpec, choice: Choice) -> ChartSpec:
        table = self.table
        chosen = {name: getattr(choice, name) for name in VALUE_OPTIONS}
        options = {
            name: on
            for name, on in chosen.items()
            if on is not None and has_option(spec, name, table)
        }
        spec = with_value_options(spec, table, **options)
        bars = choice.error_bars
        if bars is not None and bars in (error_choices(spec, table) or ()):
            spec = with_error_bars(spec, bars, table)
        if choice.show_points is not None and spec.variant in POINTS_VARIANTS:
            spec = replace(spec, show_points=choice.show_points)
        if (
            choice.grouping is not None
            and spec.variant in GROUPABLE_VARIANTS
            and choice.grouping is not spec.grouping
            and not (choice.grouping is Grouping.NONE and spec.variant is ChartVariant.STACKED_BAR)
            and can_cluster(spec, table)
        ):
            spec = with_grouping(spec, choice.grouping, table)
        if choice.show_bands is not None and spec.family is ChartFamily.SURVIVAL:
            spec = replace(spec, show_bands=choice.show_bands)
        if spec.family is ChartFamily.HEAT_MAP:
            spec = self._with_cells(spec, choice)
        return spec

    def _with_cells(self, spec: ChartSpec, choice: Choice) -> ChartSpec:
        """The options of a heat map; a correlation matrix has only its values."""
        if spec.variant is ChartVariant.HEAT_MAP:
            if choice.scaling is not None:
                spec = with_scaling(spec, choice.scaling, self.table)
            heat = spec.heat_map
            if choice.row_names is not None:
                heat = replace(heat, row_names=choice.row_names)
            if choice.every_replicate is not None:
                heat = replace(heat, every_replicate=choice.every_replicate)
            spec = replace(spec, heat_map=heat)
        if choice.show_values is not None:
            spec = replace(spec, heat_map=replace(spec.heat_map, show_values=choice.show_values))
        return spec

    def _analysis(self, kind: PlotType, analysis_id: str | None) -> Analysis | None:
        found = self.analyses_for(kind)
        chosen = [a for a in found if a.id == analysis_id] or found[-1:]
        return chosen[0] if chosen else None

    def _new(self, kind: PlotType, sources: Sequence[str], analysis_id: str | None) -> ChartSpec:
        """A new graph with the defaults, before its type and options are set."""
        problem = type_problem(self.table, kind, self.analyses)
        if problem is not None:
            raise ValueError(f"{problem}.")
        if kind in (PlotType.RESIDUALS, PlotType.CORRELATION_MATRIX):
            analysis = self._analysis(kind, analysis_id)
            assert analysis is not None
            make = residual_spec if kind is PlotType.RESIDUALS else correlation_spec
            spec = make(self.table, analysis, self.defaults)
            drawn = tuple(s for s in spec.series if s.source in sources)
            return replace(spec, series=drawn, id=self._id)
        analyses = self.analyses
        if kind is PlotType.INTERACTION:
            anova = self._analysis(kind, analysis_id)
            assert anova is not None
            analyses = (anova,)
        spec = default_spec(
            self.table,
            kind.variant.family,
            analyses,
            defaults=self.defaults,
            calculated=self.calculated,
            sources=sources,
        )
        if self.defaults.style is not None:
            from curvis.charts.style import ALL_PARTS, apply_style

            names = graph_series_names(self.table, spec)
            spec = apply_style(spec, self.defaults.style, ALL_PARTS, names).spec
        return replace(spec, id=self._id)

    def _with_sources(self, spec: ChartSpec, sources: Collection[str]) -> ChartSpec:
        """``spec`` with the series ``sources``: those it has keep their place and style,
        new ones follow. A series whose columns are gone stays, as it does elsewhere."""
        known = graph_series_names(self.table, spec)
        kept = tuple(s for s in spec.series if s.source in sources or s.source not in known)
        have = {s.source for s in spec.series}
        new = [
            s for s in self._default_series(spec) if s.source in sources and s.source not in have
        ]
        if not new and len(kept) == len(spec.series):
            return spec
        shown = plot_type(spec)
        styled = tuple(self._like(s, spec, shown, len(kept) + i) for i, s in enumerate(new))
        changed = replace(spec, series=kept + styled)
        if new and spec.grouping is not Grouping.NONE and spec.variant in GROUPABLE_VARIANTS:
            changed = with_grouping(changed, spec.grouping, self.table)
        return changed

    def _default_series(self, spec: ChartSpec) -> tuple[SeriesSpec, ...]:
        if spec.variant is ChartVariant.RESIDUALS:
            return tuple(
                replace(s, line_style=LineStyle.NONE, error_bars=ErrorBars.NONE, error_column=None)
                for s in default_series(self.table, palette=spec.palette)
            )
        return default_series_of(self.table, spec)

    def _like(self, new: SeriesSpec, spec: ChartSpec, shown: PlotType, place: int) -> SeriesSpec:
        """The series ``new`` in the format that the series of ``spec`` have."""
        colors = {s.color for s in spec.series}
        if new.color in colors:
            free = [c for c in spec.palette.series if c not in colors]
            new = replace(new, color=free[0] if free else spec.palette.series_color(place))
        if not spec.series:
            return new
        first = spec.series[0]
        lines = shown in XY_TYPES or shown is PlotType.BEFORE_AFTER
        if lines or spec.family is ChartFamily.INTERACTION:
            new = replace(new, line_style=first.line_style, line_width=first.line_width)
        if shown is PlotType.LINE_ONLY:
            new = replace(new, symbol=Symbol.NONE)
        bars = error_bars_of(spec, self.table)
        only = replace(spec, series=(replace(new, size=first.size, error_style=first.error_style),))
        if bars is not None and bars in (error_choices(only, self.table) or ()):
            only = with_error_bars(only, bars, self.table)
        return only.series[0]

    def _with_analysis(self, spec: ChartSpec, choice: Choice) -> ChartSpec:
        """``spec`` drawing another analysis, with that one's automatic titles."""
        anova = self._analysis(choice.kind, choice.analysis_id)
        if anova is None:
            matrix = choice.kind is PlotType.CORRELATION_MATRIX
            raise ValueError(f"{NEEDS_MATRIX if matrix else NEEDS_TWO_WAY}.")
        fresh = Plotter(self.table, self.analyses, defaults=self.defaults)
        old = fresh._new(choice.kind, choice.sources, spec.analysis_id)
        new = fresh._new(choice.kind, choice.sources, anova.id)
        changed = replace(spec, analysis_id=anova.id)
        if spec.title == old.title:
            changed = replace(changed, title=new.title, title_spans=())
        for name in ("x_axis", "y_axis"):
            axis = getattr(spec, name)
            if axis.title == getattr(old, name).title:
                title = getattr(new, name).title
                changed = replace(changed, **{name: replace(axis, title=title, title_spans=())})
        return changed
