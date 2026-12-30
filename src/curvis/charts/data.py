"""Plot data: the numbers a graph draws, computed from a spec and its table.

:func:`gather` copies what a graph reads out of the document (main thread);
:func:`compute` turns it into :class:`ChartData` (a pure function, run by the
scheduler). The renderers only draw :class:`ChartData`; they compute nothing.

Statistics shown on graphs:

- XY: per row, the mean of a series' replicates with their SD, SEM or 95% CI
  (:func:`curvis.data.row_stats` and :func:`curvis.data.mean_ci`, validated against R in
  ``descriptive_stats``) or their range, or the median with the interquartile range
  (:func:`row_quartiles`, as :func:`box_stats`), or a single column's value with its
  Error column.
- Bar: the same of all of a series' values pooled (:func:`group_error_bar`). The ends
  of every type are validated end to end in ``error_bars``.
- Box: :func:`box_stats` — the quartiles by R's ``quantile(type = 6)`` (as GraphPad
  Prism) and whiskers from the minimum to the maximum (validated in ``box_stats``).
- Violin: the outline is a Gaussian kernel density with R's default bandwidth, trimmed
  at the data range or not (:func:`curvis.charts.stats.violin_density`, validated in
  ``violin_density``); the median and quartiles are the box plot's.
- Column scatter: every value, with the mean and its SD or SEM.
- Stacked bar: the means of a cluster stacked away from 0, positive ones up and negative
  ones down, with their error bars and values measured from where each part starts; or
  each bar as 100% (:func:`stack_parts`, validated in ``stacked_bar``).
- Before-after: every value; the values of a row are joined within a cluster, matched as
  the paired tests match them (:func:`~curvis.analysis.compare.samples.complete_mask`), and
  the mean is of the complete rows (validated in ``before_after``).
- Histogram: bins shared by the series, as R's ``hist()`` or as typed
  (:func:`curvis.charts.stats.histogram_bins`, validated in ``histogram_bins``); as
  numbers or percentages, each bin alone or cumulative (``relative_histogram``).
- QQ plot: each value against the value a normal distribution with the series' mean
  and SD predicts for its rank (:func:`curvis.charts.qq.qq_points`, validated in
  ``qq_plot``).
- Survival: Kaplan-Meier step curves of each Time + Event pair, their 95% confidence
  bands (log-log) and ticks at censored times, from
  :func:`curvis.analysis.survival.km.kaplan_meier` (validated in ``kaplan_meier``).
- Interaction: the cell means of the graph's two-way ANOVA with their SD or SEM, as the
  analysis reports them (validated in ``two_way_anova``). The levels of the first factor
  are at X = 0, 1, 2 …; each line is one level of the second factor (a category group).
- Heat map: the values of the table, the mean of each group or z-scores, or the
  coefficients of a correlation matrix (:mod:`curvis.charts.heat_map`, validated in
  ``heat_map``).

On a log axis the coordinates are log10 values; points at or below 0 cannot be drawn
there and are left out, with a note. The values for tooltips stay as typed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import numpy as np
import numpy.typing as npt

from curvis.analysis.anchored import LookedUp, look_up
from curvis.analysis.base import x_column_id
from curvis.analysis.compare.samples import complete_mask
from curvis.analysis.result import (
    DEFAULT_P_DISPLAY,
    CellMeans,
    CorrelationMatrix,
    CurveP,
    FittedCurve,
    PairP,
    PDisplay,
    Result,
    SeriesResiduals,
    p_phrase,
    stars,
)
from curvis.analysis.survival.km import KaplanMeier, kaplan_meier
from curvis.charts.heat_map import (
    HeatData,
    HeatInputs,
    compute_heat,
    matrix_heat,
    table_inputs,
)
from curvis.charts.spec import (
    COMPARISON_VARIANTS,
    GROUPABLE_VARIANTS,
    HORIZONTAL_VARIANTS,
    POINT_VARIANTS,
    SPREAD_ERROR_BARS,
    VALUE_OPTIONS,
    VALUES_VARIANTS,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorDirection,
    Grouping,
    PLabel,
    Scale,
    SeriesSpec,
    Symbol,
)
from curvis.charts.stats import ViolinDensity, histogram_bins, violin_density
from curvis.data import ReplicateStats, Table, mean_ci, name_key, row_stats, series, survival_pairs
from curvis.data.replicates import QUANTILE_FUZZ, row_quartiles

if TYPE_CHECKING:  # curvis.core imports the chart spec
    from curvis.core import Document

type FloatArray = npt.NDArray[np.float64]
type IntArray = npt.NDArray[np.int64]

_SYMMETRIC = frozenset({ErrorBars.SD, ErrorBars.SEM, ErrorBars.ERROR_COLUMN})
"""Error bars of one size both ways: drawn from the size itself, not from the ends."""


# --- inputs ----------------------------------------------------------------------------


@dataclass(frozen=True)
class SeriesInput:
    """One series' values, copied out of the table."""

    source: str
    name: str
    columns: tuple[FloatArray, ...]
    """One array per replicate column."""
    error: FloatArray | None = None
    """The Error column's values (for :attr:`ErrorBars.ERROR_COLUMN`)."""
    category: str | None = None
    """Name of the series' category group (grouped bar-family graphs), or None."""


@dataclass(frozen=True)
class CurveInput:
    curve: FittedCurve
    show_band: bool


@dataclass(frozen=True)
class ChartInputs:
    """Everything :func:`compute` reads: plain copies, safe off the main thread."""

    spec: ChartSpec
    x: FloatArray | None
    series: tuple[SeriesInput, ...]
    curves: tuple[CurveInput, ...] = ()
    missing: int = 0
    """Series in the spec that are no longer in the table."""
    notes: tuple[str, ...] = ()
    cells: CellMeans | None = None
    """Interaction graphs: the cells of the two-way ANOVA (None: it has no result)."""
    line_names: tuple[tuple[str, str], ...] = ()
    """Interaction graphs: (source, name) of each category group the spec draws."""
    pairs: tuple[PairP, ...] | None = None
    """Bar-family graphs with comparisons: the analysis' pairs (None: it has no result)."""
    curve_p: CurveP | None = None
    """Survival graphs with comparisons: the analysis' P value (None: it has no result or
    no test)."""
    p_display: PDisplay = DEFAULT_P_DISPLAY
    """How P values are shown (Settings), for brackets labelled with their P value."""
    residuals: tuple[SeriesResiduals, ...] | None = None
    """Residual plots: the fit's residuals (None: it has no result)."""
    anchored: LookedUp | None = None
    """The calculated values the annotations use."""
    heat: HeatInputs | None = None
    """Heat maps: the cells of the table."""
    matrix: CorrelationMatrix | None = None
    """Correlation matrices: that of the analysis (None: it has none)."""


_JOINED = frozenset(
    {
        ChartVariant.STACKED_BAR,
        ChartVariant.BEFORE_AFTER,
        ChartVariant.HEAT_MAP,
        ChartVariant.CORRELATION_MATRIX,
    }
)
"""Variants whose series are drawn relative to the others shown: hiding one changes the
data."""


def draws_replicates(spec: ChartSpec, style: SeriesSpec) -> bool:
    """Whether ``style``'s replicates are drawn as symbols instead of their mean. A series
    without symbols shows its line and error bars as ever."""
    return (
        spec.replicate_points and spec.variant in POINT_VARIANTS and style.symbol is not Symbol.NONE
    )


def data_key(spec: ChartSpec) -> object:
    """What decides the plot data of ``spec`` (curvis.charts.data reads these)."""
    return (
        spec.family,
        spec.variant,
        tuple(
            (s.source, s.error_bars, s.error_column, spec.y_axis_of(s).scale) for s in spec.series
        ),
        spec.x_axis.scale,
        spec.y_axis.scale,
        tuple((o.analysis_id, o.show_band) for o in spec.overlays),
        spec.analysis_id,
        spec.show_points,
        spec.violin_trim,
        spec.bins,
        spec.comparisons,
        # The series shown and their clusters decide what is stacked or joined.
        spec.grouping if spec.comparisons is not None or spec.variant in _JOINED else None,
        tuple(s.visible for s in spec.series) if spec.variant in _JOINED else None,
        tuple(draws_replicates(spec, s) for s in spec.series),
        tuple(getattr(spec, name) for name in VALUE_OPTIONS),
        (spec.heat_map.row_names, spec.heat_map.every_replicate, spec.heat_map.scaling),
        frozenset(spec.value_refs),
    )


def gather(
    table: Table,
    spec: ChartSpec,
    results: Mapping[str, Result],
    p_display: PDisplay = DEFAULT_P_DISPLAY,
    anchored: LookedUp | None = None,
) -> ChartInputs:
    """Copy what ``spec`` draws out of ``table``; ``results`` are the analysis results
    by id (for fit overlays, interaction graphs and comparisons) and ``anchored`` the
    calculated values its annotations use (:func:`anchored_values`). Series whose source is
    gone are counted, not drawn."""
    return replace(_gather(table, spec, results, p_display), anchored=anchored)


def anchored_values(
    document: Document,
    spec: ChartSpec,
    results: Mapping[str, Result],
    p_display: PDisplay = DEFAULT_P_DISPLAY,
) -> LookedUp | None:
    """The calculated values the annotations of ``spec`` use (None: they use none)."""
    refs = spec.value_refs
    return look_up(refs, results, document.names_in, p_display) if refs else None


def _gather(
    table: Table, spec: ChartSpec, results: Mapping[str, Result], p_display: PDisplay
) -> ChartInputs:
    if spec.family is ChartFamily.INTERACTION:
        return _gather_interaction(table, spec, results)
    if spec.variant is ChartVariant.RESIDUALS:
        return _gather_residuals(spec, results)
    if spec.variant is ChartVariant.CORRELATION_MATRIX:
        return _gather_matrix(spec, results)
    if spec.family is ChartFamily.HEAT_MAP:
        heat, gone = table_inputs(table, spec)
        return ChartInputs(spec, None, (), missing=gone, heat=heat)
    if spec.family is ChartFamily.SURVIVAL:
        return _gather_survival(table, spec, results, p_display)
    by_source = {s.group_id or s.column_ids[0]: s for s in series(table)}
    category_names = {c.id: c.name for c in table.category_groups}
    inputs: list[SeriesInput] = []
    missing = 0
    for style in spec.series:
        found = by_source.get(style.source)
        if found is None:
            missing += 1
            continue
        error = None
        if style.error_bars is ErrorBars.ERROR_COLUMN and style.error_column is not None:
            try:
                error = np.array(table.column(style.error_column).values, dtype=np.float64)
            except KeyError:
                error = None
        columns = tuple(
            np.array(table.column(c).values, dtype=np.float64) for c in found.column_ids
        )
        category = category_names.get(found.category_id or "")
        inputs.append(SeriesInput(style.source, found.name, columns, error, category))
    x = None
    if spec.family is ChartFamily.XY:
        x_id = x_column_id(table)
        if x_id is not None:
            x = np.array(table.column(x_id).values, dtype=np.float64)
    curves: list[CurveInput] = []
    notes: list[str] = []
    if spec.family is ChartFamily.XY:
        for overlay in spec.overlays:
            result = results.get(overlay.analysis_id)
            if result is None:
                continue
            curves.extend(CurveInput(c, overlay.show_band) for c in result.curves)
    pairs: tuple[PairP, ...] | None = None
    if spec.family is ChartFamily.BAR and spec.comparisons is not None:
        compared = results.get(spec.comparisons.analysis_id)
        pairs = compared.pairs if compared is not None else None
    return ChartInputs(
        spec,
        x,
        tuple(inputs),
        tuple(curves),
        missing,
        tuple(notes),
        pairs=pairs,
        p_display=p_display,
    )


def _gather_interaction(
    table: Table, spec: ChartSpec, results: Mapping[str, Result]
) -> ChartInputs:
    categories = {c.id: c.name for c in table.category_groups}
    names = tuple((s.source, categories[s.source]) for s in spec.series if s.source in categories)
    result = results.get(spec.analysis_id or "")
    cells = result.cells if result is not None else None
    notes = () if cells is not None else (NO_TWO_WAY_RESULT,)
    missing = len(spec.series) - len(names)
    return ChartInputs(spec, None, (), missing=missing, notes=notes, cells=cells, line_names=names)


def _gather_residuals(spec: ChartSpec, results: Mapping[str, Result]) -> ChartInputs:
    result = results.get(spec.analysis_id or "")
    if result is None:
        return ChartInputs(spec, None, (), notes=(NO_FIT_RESULT,))
    found = {r.series_id: r for r in result.residuals}
    if not result.residuals:
        return ChartInputs(spec, None, (), notes=(NO_RESIDUALS,), residuals=())
    missing = sum(1 for s in spec.series if s.source not in found)
    notes: tuple[str, ...] = ()
    return ChartInputs(spec, None, (), missing=missing, notes=notes, residuals=result.residuals)


def _gather_matrix(spec: ChartSpec, results: Mapping[str, Result]) -> ChartInputs:
    result = results.get(spec.analysis_id or "")
    if result is None:
        return ChartInputs(spec, None, (), notes=(NO_CORRELATION_RESULT,))
    if result.matrix is None:
        return ChartInputs(spec, None, (), notes=(NO_MATRIX,))
    missing = sum(1 for s in spec.series if s.source not in result.matrix.ids)
    return ChartInputs(spec, None, (), missing=missing, matrix=result.matrix)


def _gather_survival(
    table: Table,
    spec: ChartSpec,
    results: Mapping[str, Result],
    p_display: PDisplay = DEFAULT_P_DISPLAY,
) -> ChartInputs:
    """Survival graphs: each series is a Time + Event pair, as (time, event) columns;
    with comparisons, the P value of the analysis that compares the curves."""
    pairs = {p.source: p for p in survival_pairs(table)}
    inputs: list[SeriesInput] = []
    missing = 0
    for style in spec.series:
        pair = pairs.get(style.source)
        if pair is None:
            missing += 1
            continue
        columns = tuple(
            np.array(table.column(c).values, dtype=np.float64)
            for c in (pair.time_id, pair.event_id)
        )
        inputs.append(SeriesInput(style.source, pair.name, columns))
    curve_p = None
    if spec.comparisons is not None:
        compared = results.get(spec.comparisons.analysis_id)
        curve_p = compared.curve_p if compared is not None else None
    return ChartInputs(
        spec, None, tuple(inputs), missing=missing, curve_p=curve_p, p_display=p_display
    )


NO_FIT_RESULT = "The curve fit this graph draws has no results. Check it in the Results panel."
NO_RESIDUALS = "The curve fit this graph draws has no fitted curve, so no residuals."
NO_CORRELATION_RESULT = (
    "The correlation this graph draws has no results. Check it in the Results panel."
)
NO_MATRIX = "The correlation this graph draws has two variables. A matrix needs three or more."
NO_TWO_WAY_RESULT = (
    "The two-way ANOVA this graph draws has no results. Check it in the Results panel."
)
NO_CURVE_P = (
    "The comparison of survival curves this graph shows has no P value. Check it in the "
    "Results panel."
)
NO_COMPARISON_RESULT = (
    "The analysis whose comparisons this graph shows has no results. Check it in the Results panel."
)
COMPARISONS_NOT_DRAWN = (
    "Comparisons are drawn on bar, box, violin, column scatter and before-after graphs."
)
BETWEEN_CLUSTERS = "Comparisons between bars of different clusters are not drawn on grouped graphs."


# --- outputs ---------------------------------------------------------------------------


@dataclass(frozen=True)
class XYSeriesData:
    """The points of one XY series. ``px``/``py`` are plot coordinates (log10 on a log
    axis); ``err_low``/``err_high`` are distances below and above ``py`` in plot
    coordinates (NaN: no bar). The other arrays are the values as typed, per point."""

    source: str
    name: str
    px: FloatArray
    py: FloatArray
    err_low: FloatArray
    err_high: FloatArray
    rows: IntArray
    """Table row (0-based) of each point."""
    x: FloatArray
    y: FloatArray
    """The value of a single column, or the mean of the replicates."""
    error: FloatArray
    """SD, SEM or the Error column's value as typed (NaN when none)."""
    n: IntArray
    replicates: FloatArray
    """Shape (points, replicate columns): the replicate values of each row."""
    error_bars: ErrorBars
    low: FloatArray | None = None
    high: FloatArray | None = None
    """The ends of each point's error bar, both ways, in the units of the values (NaN
    where there is none). ``y`` is the mean, or the median for the IQR."""
    dots_x: FloatArray | None = None
    dots_y: FloatArray | None = None
    """Every replicate as a point, in plot coordinates (None: the points are the symbols)."""
    dot_points: IntArray | None = None
    """The point (index into ``px``) of each of these replicates, or -1 for a row whose mean
    a log axis cannot show."""


@dataclass(frozen=True)
class BoxStats:
    """Five-number summary of one group (NaN when n = 0)."""

    n: int
    min: float
    q1: float
    median: float
    q3: float
    max: float


@dataclass(frozen=True)
class CategoryData:
    """One bar or box: a series' values pooled over its replicate columns."""

    source: str
    name: str
    position: int
    mean: float
    error: float
    """SD or SEM of the values (NaN when none or n < 2)."""
    n: int
    box: BoxStats
    plot_box: BoxStats
    """``box`` in plot coordinates (log10 on a log Y axis)."""
    error_bars: ErrorBars
    err_low: float = 0.0
    err_high: float = 0.0
    """How far a bar's error bar reaches below and above its mean. Bars show it only
    away from zero (above a positive mean, below a negative one), as GraphPad Prism
    does by default; 0 where there is none."""
    category: str | None = None
    """Name of the series' category group, or None."""
    values: FloatArray = field(default_factory=lambda: np.empty(0))
    """The values drawn as symbols (individual values, column scatter), in plot
    coordinates, in table order; values a log axis cannot show are left out."""
    violin: ViolinDensity | None = None
    """Violins: the outline, in plot coordinates."""
    plot_mean: float = math.nan
    plot_low: float = math.nan
    plot_high: float = math.nan
    """Column scatter: the mean (the median for the IQR) and the ends of its error bar
    in the directions drawn, in plot coordinates (NaN where there is none or a log axis
    cannot show them)."""
    center: float = math.nan
    """The height of the bar: the mean, or the median for the IQR."""
    low: float = math.nan
    high: float = math.nan
    """The ends of the error bar, both ways, in the units of the values (NaN: none)."""
    part: StackPart | None = None
    """Stacked bars: where the part is (None: not drawn)."""
    row_values: FloatArray = field(default_factory=lambda: np.empty(0))
    """Before-after: the value of every row in plot coordinates, NaN where there is none or
    a log axis cannot show it."""
    joined_to: str | None = None
    """Before-after: the source of the series before it in its cluster, whose values are
    joined to these."""
    matched: int = 0
    """Before-after: the number of series in its cluster. ``mean``, ``error``, ``n`` and the
    ends of the error bar are of the rows with a value in all of them."""


@dataclass(frozen=True)
class StackPart:
    """Where a part of a stacked bar is, in the units of the axis."""

    start: float
    end: float
    error_end: float
    """Where its error bar ends (NaN: none)."""
    share: float
    """The part as a percentage of its bar (NaN: a bar without shares)."""


@dataclass(frozen=True)
class HistogramData:
    """Histograms: the bins (in the units of the values) and each series' counts."""

    breaks: FloatArray
    counts: tuple[tuple[str, IntArray], ...]
    """(source, counts per bin) of each series."""
    names: tuple[str, ...] = ()
    """The name of each series, in the order of ``counts``."""
    heights: tuple[FloatArray, ...] = ()
    """What is drawn of each bin, in the order of ``counts``: the count or the percentage,
    of the bin or cumulative."""
    percent: bool = False
    cumulative: bool = False


@dataclass(frozen=True)
class QQSeriesData:
    """QQ plots: one series' values in increasing order and the value a normal
    distribution with their mean and SD predicts for each."""

    source: str
    name: str
    actual: FloatArray
    predicted: FloatArray


@dataclass(frozen=True)
class CurveData:
    series_source: str
    name: str
    px: FloatArray
    py: FloatArray
    low: FloatArray
    high: FloatArray
    show_band: bool


@dataclass(frozen=True)
class SurvivalCurveData:
    """One Kaplan-Meier curve, in plot coordinates (log10 on a log axis).

    ``px``/``py`` trace the steps: from (0, 1), at each time a vertical drop to the new
    survival, then flat to the next time. ``low``/``high`` are the confidence band at
    the same ``px`` (NaN where there is none: after the curve reaches 0). The censor
    ticks are at ``censor_px``/``censor_py``.
    """

    source: str
    name: str
    px: FloatArray
    py: FloatArray
    low: FloatArray
    high: FloatArray
    censor_px: FloatArray
    censor_py: FloatArray
    n: int
    n_events: int
    median: float
    """Median survival in the units of the Time column (NaN: not reached)."""
    km: KaplanMeier
    """The estimate the curve draws, in the units of the Time column (for tooltips)."""
    ptime: FloatArray
    """``km.time`` in plot coordinates (−inf for time 0 on a log axis), to find the step
    under the pointer."""
    percent: bool = False
    """Drawn from 0 to 100% (``km`` stays from 0 to 1)."""


@dataclass(frozen=True)
class PairMark:
    """One comparison bracket to draw: between the series ``first`` and ``second``, with
    ``text`` above it (stars, "ns" or a P value)."""

    first: str
    second: str
    text: str
    p_value: float


@dataclass(frozen=True)
class ChartData:
    family: ChartFamily
    variant: ChartVariant
    xy: tuple[XYSeriesData, ...] = ()
    categories: tuple[CategoryData, ...] = ()
    curves: tuple[CurveData, ...] = ()
    notes: tuple[str, ...] = ()
    """Secondary sentences for the Graph panel (left-out points, missing series)."""
    levels: tuple[str, ...] = ()
    """Interaction graphs: the levels of the first factor, at X = 0, 1, 2 …"""
    survival: tuple[SurvivalCurveData, ...] = ()
    """Survival graphs: one Kaplan-Meier curve per Time + Event pair."""
    histogram: HistogramData | None = None
    qq: tuple[QQSeriesData, ...] = ()
    """QQ plots: the series with at least 2 values."""
    pairs: tuple[PairMark, ...] = ()
    """Bar-family graphs: the comparison brackets to draw, in the analysis' order."""
    p_text: str = ""
    """Survival graphs with comparisons: the P value text drawn in a corner of the plot,
    the test on one line and the P value under it ("Log-rank\nP = 0.012"), or "" for none."""
    heat: HeatData | None = None
    """Heat maps and correlation matrices: their cells (None: there are none)."""
    zero_line: bool = False
    """Residual plots: draw a line at Y = 0."""
    anchored: LookedUp | None = None
    """The calculated values the annotations use."""


# --- statistics ------------------------------------------------------------------------


def box_stats(values: npt.ArrayLike) -> BoxStats:
    """n, minimum, quartiles (R ``quantile`` type 6) and maximum, ignoring NaN.

    Follows R's ``quantile.default`` exactly: position j + h = (n + 1) p (with R's
    fuzz for h), clamped to the smallest and largest value, and the value
    (1 - h) x[j] + h x[j + 1] where the two neighbours differ.
    """
    x = np.asarray(values, dtype=np.float64).ravel()
    x = np.sort(x[~np.isnan(x)])
    n = len(x)
    if n == 0:
        nan = math.nan
        return BoxStats(0, nan, nan, nan, nan, nan)
    padded = np.concatenate([[x[0], x[0]], x, [x[-1], x[-1]]])
    quartiles: list[float] = []
    for p in (0.25, 0.5, 0.75):
        position = p * (n + 1)
        j = math.floor(position + QUANTILE_FUZZ)
        h = position - j
        if abs(h) < QUANTILE_FUZZ:
            h = 0.0
        # R (1-based, x padded with two copies at each end): x[j + 2] and x[j + 3].
        low, high = float(padded[j + 1]), float(padded[j + 2])
        if h == 1.0:
            value = high
        elif 0.0 < h < 1.0 and low != high:
            value = (1.0 - h) * low + h * high
        else:
            value = low
        quartiles.append(value)
    return BoxStats(n, float(x[0]), quartiles[0], quartiles[1], quartiles[2], float(x[-1]))


def pooled_stats(values: FloatArray) -> tuple[float, float, float, int]:
    """Mean, SD, SEM and n of ``values`` (NaN left out), with :func:`row_stats`."""
    present = values[~np.isnan(values)]
    if len(present) == 0:
        return math.nan, math.nan, math.nan, 0
    stats = row_stats([present[:, np.newaxis]])  # one column: summed in one pass
    return float(stats.mean[0]), float(stats.sd[0]), float(stats.sem[0]), int(stats.n[0])


def row_error_bars(
    columns: tuple[FloatArray, ...] | list[FloatArray],
    kind: ErrorBars,
    stats: ReplicateStats | None = None,
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Per row of the replicate ``columns``: the center (mean, or median for the IQR)
    and the two ends of an error bar of ``kind`` (NaN where there is none). ``stats``
    are the columns' :func:`row_stats`, if the caller has them."""
    if stats is None:
        stats = row_stats(columns)
    nan = np.full(len(stats.mean), np.nan)
    if kind is ErrorBars.IQR:
        q1, median, q3 = row_quartiles(np.vstack(columns))
        return median, q1, q3
    mean = stats.mean
    with np.errstate(invalid="ignore"):
        if kind is ErrorBars.SD:
            return mean, mean - stats.sd, mean + stats.sd
        if kind is ErrorBars.SEM:
            return mean, mean - stats.sem, mean + stats.sem
    if kind is ErrorBars.CI95:
        low, high = mean_ci(stats)
        return mean, low, high
    if kind is ErrorBars.RANGE:
        data = np.vstack(columns)
        empty = stats.n == 0
        filled = np.where(np.isnan(data), np.inf, data)
        low = filled.min(axis=0)
        high = np.where(np.isnan(data), -np.inf, data).max(axis=0)
        low[empty], high[empty] = np.nan, np.nan
        return mean, low, high
    return mean, nan, nan.copy()


def group_error_bar(values: FloatArray, kind: ErrorBars) -> tuple[float, float, float]:
    """The center (mean, or median for the IQR) and the two ends of an error bar of
    ``kind`` for all of ``values`` (NaN left out); the ends are NaN where there is none."""
    present = values[~np.isnan(values)]
    if len(present) == 0:
        return math.nan, math.nan, math.nan
    # One column of all the values (one "row"): row_stats sums it in one pass.
    center, low, high = row_error_bars([present[:, np.newaxis]], kind)
    return float(center[0]), float(low[0]), float(high[0])


def _hide(
    low: FloatArray, high: FloatArray, direction: ErrorDirection, center: FloatArray, bars: bool
) -> tuple[FloatArray, FloatArray]:
    """``low`` and ``high`` (how far an error bar reaches each way) with the sides that
    ``direction`` does not draw set to NaN. Auto draws bars away from zero (above a
    center of 0 or more, below a negative one) and anything else both ways."""
    low, high = low.copy(), high.copy()
    if direction is ErrorDirection.ABOVE:
        low[:] = np.nan
    elif direction is ErrorDirection.BELOW:
        high[:] = np.nan
    elif direction is ErrorDirection.AUTO and bars:
        negative = center < 0
        low[~negative] = np.nan
        high[negative] = np.nan
    return low, high


def _extents(
    center: FloatArray, low: FloatArray, high: FloatArray, scale: Scale
) -> tuple[FloatArray, FloatArray]:
    """How far an error bar from ``low`` to ``high`` reaches below and above ``center``,
    in plot coordinates (NaN where an end cannot be shown, or there is none)."""
    if scale is Scale.LOG:
        p_center, p_low, p_high = (
            _to_plot(np.where(v > 0, v, np.nan), scale) for v in (center, low, high)
        )
    else:
        p_center, p_low, p_high = center, low, high
    with np.errstate(invalid="ignore"):
        return np.maximum(p_center - p_low, 0.0), np.maximum(p_high - p_center, 0.0)


# --- compute ---------------------------------------------------------------------------


def _log_mask(values: FloatArray, scale: Scale) -> npt.NDArray[np.bool_]:
    """Where ``values`` can be drawn on an axis with ``scale``."""
    finite = np.isfinite(values)
    return finite & (values > 0) if scale is Scale.LOG else finite


def _to_plot(values: FloatArray, scale: Scale) -> FloatArray:
    if scale is Scale.LINEAR:
        return values
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.log10(values)


def compute(inputs: ChartInputs) -> ChartData:
    """The plot data of ``inputs.spec``. Pure; runs in the scheduler."""
    data = _compute(inputs)
    if inputs.anchored is None:
        return data
    annotations = inputs.spec.looked_up(inputs.anchored).annotations
    values = [v for a in annotations for v in (*a.inserted, *a.links) if v is not None]
    lost = sum(1 for v in values if not v.shown)
    notes = data.notes
    if lost:
        many = lost != 1
        notes = (
            *notes,
            f"{lost} calculated value{'s' if many else ''} in the annotations "
            f"{'are' if many else 'is'} not in the results now.",
        )
    return replace(data, anchored=inputs.anchored, notes=notes)


def _compute(inputs: ChartInputs) -> ChartData:
    spec = inputs.spec
    notes = list(inputs.notes)
    if inputs.missing:
        many = inputs.missing != 1
        notes.append(f"{inputs.missing} series {'are' if many else 'is'} no longer in the table.")
    if spec.family is ChartFamily.HEAT_MAP:
        heat: HeatData | None = None
        if inputs.matrix is not None:
            shown = [s.source for s in spec.series if s.visible]
            heat = matrix_heat(inputs.matrix, shown)
        elif inputs.heat is not None:
            heat, found = compute_heat(inputs.heat, spec.heat_map.scaling)
            notes += found
        return ChartData(spec.family, spec.variant, notes=tuple(notes), heat=heat)
    if spec.family is ChartFamily.INTERACTION:
        xy, dropped, levels = _interaction(inputs)
        if dropped:
            s = "s" if dropped != 1 else ""
            notes.append(f"{dropped} mean{s} at or below 0 cannot be shown on a log axis.")
        return ChartData(spec.family, spec.variant, xy=xy, notes=tuple(notes), levels=levels)
    if spec.family is ChartFamily.SURVIVAL:
        drawn, problems = _survival(inputs)
        p_text = ""
        if spec.comparisons is not None:
            if inputs.curve_p is None:
                notes.append(NO_CURVE_P)
            else:
                p = inputs.curve_p
                p_text = f"{p.test}\n{p_phrase(p.p_value, inputs.p_display)}"
        return ChartData(
            spec.family, spec.variant, notes=(*notes, *problems), survival=drawn, p_text=p_text
        )
    if spec.variant is ChartVariant.RESIDUALS:
        xy, dropped = _residual_points(inputs)
        if dropped:
            s = "s" if dropped != 1 else ""
            notes.append(f"{dropped} point{s} at or below 0 cannot be shown on a log X axis.")
        return ChartData(spec.family, spec.variant, xy=xy, notes=tuple(notes), zero_line=True)
    if spec.family is ChartFamily.XY:
        xy, dropped = _xy(inputs)
        curves = _curves(inputs)
        if dropped:
            s = "s" if dropped != 1 else ""
            notes.append(f"{dropped} point{s} at or below 0 cannot be shown on a log axis.")
        return ChartData(spec.family, spec.variant, xy=xy, curves=curves, notes=tuple(notes))
    if spec.variant is ChartVariant.HISTOGRAM:
        histogram, outside = _histogram(inputs)
        if outside:
            many = outside != 1
            notes.append(
                f"{outside} value{'s' if many else ''} below the start of the bins "
                f"{'are' if many else 'is'} left out."
            )
        _pair_marks(inputs, notes)  # says that a histogram draws no comparisons
        return ChartData(spec.family, spec.variant, notes=tuple(notes), histogram=histogram)
    if spec.variant is ChartVariant.QQ_PLOT:
        qq, few = _qq(inputs)
        if few:
            names = " and ".join(few) if len(few) <= 2 else ", ".join(few)
            verb = "has" if len(few) == 1 else "have"
            notes.append(f"{names} {verb} fewer than 2 values, so no QQ points.")
        _pair_marks(inputs, notes)  # says that a QQ plot draws no comparisons
        return ChartData(spec.family, spec.variant, notes=tuple(notes), qq=qq)
    if spec.variant is ChartVariant.STACKED_BAR:
        stacked, problems = _stacked(inputs)
        notes += problems
        _pair_marks(inputs, notes)  # says that a stacked bar draws no comparisons
        return ChartData(spec.family, spec.variant, categories=stacked, notes=tuple(notes))
    categories, dropped = _categories(inputs)
    if spec.variant is ChartVariant.BEFORE_AFTER:
        categories, problems = _joined(inputs, categories)
        notes += problems
    if dropped:
        s = "s" if dropped != 1 else ""
        notes.append(f"{dropped} value{s} at or below 0 cannot be shown on a log axis.")
    pairs = _pair_marks(inputs, notes)
    return ChartData(
        spec.family, spec.variant, categories=categories, notes=tuple(notes), pairs=pairs
    )


def comparisons_drawn(spec: ChartSpec) -> bool:
    """Whether ``spec``'s variant and grouping can draw comparison brackets."""
    if spec.variant is ChartVariant.KAPLAN_MEIER:
        return True
    return spec.variant in COMPARISON_VARIANTS


def pair_text(p: float, label: PLabel, display: PDisplay = DEFAULT_P_DISPLAY) -> str:
    """What a bracket shows: stars ("ns" when not significant), or "P = 0.012" /
    "P < 0.001" as the Settings show P values."""
    if label is PLabel.P_VALUE:
        return p_phrase(p, display)
    return stars(p) or "ns"


def _pair_marks(inputs: ChartInputs, notes: list[str]) -> tuple[PairMark, ...]:
    """The brackets of the graph's comparisons: the significant pairs, and the others
    when it shows "ns" too."""
    spec = inputs.spec
    comparisons = spec.comparisons
    if comparisons is None:
        return ()
    if not comparisons_drawn(spec):
        notes.append(COMPARISONS_NOT_DRAWN)
        return ()
    if inputs.pairs is None:
        notes.append(NO_COMPARISON_RESULT)
        return ()
    cluster = _clusters(inputs)
    out: list[PairMark] = []
    skipped = False
    for pair in inputs.pairs:
        if cluster is not None and (
            pair.first not in cluster
            or pair.second not in cluster
            or cluster[pair.first] != cluster[pair.second]
        ):
            skipped = True
            continue
        significant = bool(stars(pair.p_value))
        if not (significant or comparisons.show_ns) or math.isnan(pair.p_value):
            continue
        text = pair_text(pair.p_value, comparisons.label, inputs.p_display)
        out.append(PairMark(pair.first, pair.second, text, pair.p_value))
    if skipped:
        notes.append(BETWEEN_CLUSTERS)
    return tuple(out)


def _clusters(inputs: ChartInputs) -> dict[str, int] | None:
    """The cluster of each series of a grouped graph (None when not grouped): brackets
    are drawn only between the bars of one cluster."""
    from curvis.charts.grouping import Entry, grouped_layout

    spec = inputs.spec
    if spec.grouping is Grouping.NONE or spec.variant not in GROUPABLE_VARIANTS:
        return None
    entries = [Entry(s.source, s.name, s.category) for s in inputs.series]
    return {p.source: p.cluster for p in grouped_layout(entries, spec.grouping).places}


def _histogram(inputs: ChartInputs) -> tuple[HistogramData, int]:
    bins = inputs.spec.bins
    groups = [np.concatenate(s.columns) if s.columns else np.empty(0) for s in inputs.series]
    found = histogram_bins(groups, bins.mode, bins.count, bins.width, bins.start)
    counts = tuple((s.source, c) for s, c in zip(inputs.series, found.counts, strict=True))
    names = tuple(f"{s.name} · {s.category}" if s.category else s.name for s in inputs.series)
    percent, cumulative = inputs.spec.histogram_percent, inputs.spec.cumulative
    heights = tuple(bin_heights(c, percent=percent, cumulative=cumulative) for c in found.counts)
    data = HistogramData(found.breaks, counts, names, heights, percent, cumulative)
    return data, sum(found.n_outside)


def bin_heights(counts: npt.ArrayLike, *, percent: bool, cumulative: bool) -> FloatArray:
    """What a histogram draws of the ``counts`` of its bins: percentages are of all the
    values in the bins (0 when there are none), and a cumulative bin includes the bins
    before it."""
    c = np.asarray(counts, dtype=np.int64)
    total = int(c.sum())
    shown = np.cumsum(c) if cumulative else c
    if not percent:
        return np.asarray(shown, dtype=np.float64)
    if total == 0:
        return np.zeros(len(c), dtype=np.float64)
    return np.asarray(100.0 * shown / total, dtype=np.float64)


def _qq(inputs: ChartInputs) -> tuple[tuple[QQSeriesData, ...], list[str]]:
    from curvis.charts.qq import qq_points

    out: list[QQSeriesData] = []
    few: list[str] = []
    for s in inputs.series:
        name = f"{s.name} · {s.category}" if s.category else s.name
        values = np.concatenate(s.columns) if s.columns else np.empty(0)
        points = qq_points(values)
        if points.n < 2:
            few.append(name)
            continue
        out.append(QQSeriesData(s.source, name, points.sorted, points.predicted))
    return tuple(out), few


def _xy(inputs: ChartInputs) -> tuple[tuple[XYSeriesData, ...], int]:
    spec = inputs.spec
    x_scale = spec.x_axis.scale
    if inputs.x is None:
        return (), 0
    x_all = inputs.x
    out: list[XYSeriesData] = []
    dropped = 0
    for s in inputs.series:
        style = spec.series_for(s.source)
        assert style is not None
        y_scale = spec.y_axis_of(style).scale
        reps = np.column_stack(s.columns) if s.columns else np.empty((len(x_all), 0))
        kind = style.error_bars
        dots = len(s.columns) > 1 and draws_replicates(spec, style)
        if dots:
            kind = ErrorBars.NONE  # the replicates show the spread; the line joins the means
        if len(s.columns) == 1:
            y = s.columns[0]
            n = (~np.isnan(y)).astype(np.int64)
            if kind is ErrorBars.ERROR_COLUMN and s.error is not None:
                error = s.error
            else:
                error = np.full(len(y), np.nan)
            with np.errstate(invalid="ignore"):
                low_end, high_end = y - np.abs(error), y + np.abs(error)
        else:
            stats = row_stats(s.columns)
            n = stats.n
            if kind is ErrorBars.SD:
                error = stats.sd
            elif kind is ErrorBars.SEM:
                error = stats.sem
            else:
                error = np.full(len(stats.mean), np.nan)
            if kind in (ErrorBars.CI95, ErrorBars.RANGE, ErrorBars.IQR):
                y, low_end, high_end = row_error_bars(s.columns, kind, stats)
            else:
                y = stats.mean
                with np.errstate(invalid="ignore"):
                    low_end, high_end = y - error, y + error
        shown = np.isfinite(x_all) & np.isfinite(y)
        drawable = shown & _log_mask(x_all, x_scale) & _log_mask(y, y_scale)
        dropped += int(np.count_nonzero(shown & ~drawable))
        rows = np.flatnonzero(drawable).astype(np.int64)
        xs, ys, es = x_all[rows], y[rows], error[rows]
        lows, highs = low_end[rows], high_end[rows]
        py = _to_plot(ys, y_scale)
        if y_scale is Scale.LINEAR and kind in _SYMMETRIC:
            low = high = np.abs(es)  # exactly the SD, SEM or Error value
        else:
            low, high = _extents(ys, lows, highs, y_scale)
        low, high = _hide(low, high, style.error_style.direction, ys, bars=False)
        dots_x = dots_y = dot_points = None
        if dots:
            row_of, column_of = np.nonzero(np.isfinite(x_all)[:, np.newaxis] & np.isfinite(reps))
            dx, dy = x_all[row_of], reps[row_of, column_of]
            keep = _log_mask(dx, x_scale) & _log_mask(dy, y_scale)
            # The replicates that are left out, instead of the means.
            dropped += int(np.count_nonzero(~keep)) - int(np.count_nonzero(shown & ~drawable))
            point_of = np.full(len(x_all), -1, dtype=np.int64)
            point_of[rows] = np.arange(len(rows))
            dots_x, dots_y = _to_plot(dx[keep], x_scale), _to_plot(dy[keep], y_scale)
            dot_points = point_of[row_of[keep]]
        out.append(
            XYSeriesData(
                source=s.source,
                name=s.name,
                px=_to_plot(xs, x_scale),
                py=py,
                err_low=low,
                err_high=high,
                rows=rows,
                x=xs,
                y=ys,
                error=es,
                n=n[rows].astype(np.int64),
                replicates=reps[rows],
                error_bars=kind,
                low=lows,
                high=highs,
                dots_x=dots_x,
                dots_y=dots_y,
                dot_points=dot_points,
            )
        )
    return tuple(out), dropped


def _interaction(inputs: ChartInputs) -> tuple[tuple[XYSeriesData, ...], int, tuple[str, ...]]:
    spec, cells = inputs.spec, inputs.cells
    if cells is None:
        return (), 0, ()
    y_scale = spec.y_axis.scale
    columns = {name_key(name): j for j, name in enumerate(cells.levels_b)}
    a = len(cells.levels_a)
    out: list[XYSeriesData] = []
    dropped = 0
    for source, name in inputs.line_names:
        j = columns.get(name_key(name))
        style = spec.series_for(source)
        if j is None or style is None:
            continue
        y = np.array([cells.mean[i][j] for i in range(a)], dtype=np.float64)
        n = np.array([cells.n[i][j] for i in range(a)], dtype=np.int64)
        if style.error_bars is ErrorBars.SD:
            error = np.array([cells.sd[i][j] for i in range(a)], dtype=np.float64)
        elif style.error_bars is ErrorBars.SEM:
            error = np.array([cells.sem[i][j] for i in range(a)], dtype=np.float64)
        else:
            error = np.full(a, np.nan)
        shown = np.isfinite(y)
        drawable = shown & _log_mask(y, y_scale)
        dropped += int(np.count_nonzero(shown & ~drawable))
        rows = np.flatnonzero(drawable).astype(np.int64)
        ys, es = y[rows], error[rows]
        py = _to_plot(ys, y_scale)
        with np.errstate(invalid="ignore"):
            lows, highs = ys - np.abs(es), ys + np.abs(es)
        if y_scale is Scale.LINEAR:
            low = high = np.abs(es)
        else:
            low, high = _extents(ys, lows, highs, y_scale)
        low, high = _hide(low, high, style.error_style.direction, ys, bars=False)
        positions = rows.astype(np.float64)
        out.append(
            XYSeriesData(
                source=source,
                name=name,
                px=positions,
                py=py,
                err_low=low,
                err_high=high,
                rows=rows,
                x=positions,
                y=ys,
                error=es,
                n=n[rows],
                replicates=np.empty((len(rows), 0)),
                error_bars=style.error_bars,
                low=lows,
                high=highs,
            )
        )
    return tuple(out), dropped, cells.levels_a


def _residual_points(inputs: ChartInputs) -> tuple[tuple[XYSeriesData, ...], int]:
    """Each residual (weighted, for a weighted fit) as a point at its X: the Y axis is
    always linear."""
    spec = inputs.spec
    x_scale = spec.x_axis.scale
    found = {r.series_id: r for r in inputs.residuals or ()}
    out: list[XYSeriesData] = []
    dropped = 0
    for style in spec.series:
        r = found.get(style.source)
        if r is None:
            continue
        x = np.asarray(r.x, dtype=np.float64)
        y = np.asarray(r.weighted, dtype=np.float64)
        shown = np.isfinite(x) & np.isfinite(y)
        drawable = shown & _log_mask(x, x_scale)
        dropped += int(np.count_nonzero(shown & ~drawable))
        keep = np.flatnonzero(drawable)
        rows = np.asarray(r.rows, dtype=np.int64)[keep] if r.rows else keep.astype(np.int64)
        xs, ys = x[keep], y[keep]
        none = np.full(len(keep), np.nan)
        out.append(
            XYSeriesData(
                source=style.source,
                name=r.name,
                px=_to_plot(xs, x_scale),
                py=ys,
                err_low=none,
                err_high=none,
                rows=rows,
                x=xs,
                y=ys,
                error=none,
                n=np.ones(len(keep), dtype=np.int64),
                replicates=np.empty((len(keep), 0)),
                error_bars=ErrorBars.NONE,
            )
        )
    return tuple(out), dropped


def _steps(times: FloatArray, values: FloatArray) -> tuple[FloatArray, FloatArray]:
    """The corners of a step function that is 1 from 0 to the first time and drops to
    ``values[j]`` at ``times[j]``."""
    before = np.concatenate(([1.0], values[:-1]))
    x = np.concatenate(([0.0], np.repeat(times, 2)))
    y = np.concatenate(([1.0], np.column_stack((before, values)).ravel()))
    return x, y


def _survival(inputs: ChartInputs) -> tuple[tuple[SurvivalCurveData, ...], list[str]]:
    spec = inputs.spec
    x_scale, y_scale = spec.x_axis.scale, spec.y_axis.scale
    # The steps from 0 to 1, or to 100%.
    whole = 100.0 if spec.survival_percent else 1.0
    out: list[SurvivalCurveData] = []
    problems: list[str] = []
    for s in inputs.series:
        time, event = s.columns
        try:
            km = kaplan_meier(time, event)
        except ValueError as exc:
            problems.append(f"{s.name} is not drawn: {exc}")
            continue
        x, y = _steps(km.time, km.survival)
        _, low = _steps(km.time, km.lower)
        _, high = _steps(km.time, km.upper)
        y, low, high = whole * y, whole * low, whole * high
        keep = _log_mask(x, x_scale) & _log_mask(y, y_scale)
        if y_scale is Scale.LOG:
            low = np.where(low > 0, low, np.nan)
            high = np.where(high > 0, high, np.nan)
        censored = km.n_censor > 0
        cx, cy = km.time[censored], whole * km.survival[censored]
        ckeep = _log_mask(cx, x_scale) & _log_mask(cy, y_scale)
        out.append(
            SurvivalCurveData(
                source=s.source,
                name=s.name,
                px=_to_plot(x[keep], x_scale),
                py=_to_plot(y[keep], y_scale),
                low=_to_plot(low[keep], y_scale),
                high=_to_plot(high[keep], y_scale),
                censor_px=_to_plot(cx[ckeep], x_scale),
                censor_py=_to_plot(cy[ckeep], y_scale),
                n=km.n,
                n_events=km.n_events,
                median=km.median,
                km=km,
                ptime=_to_plot(km.time, x_scale),
                percent=spec.survival_percent,
            )
        )
    return tuple(out), problems


def _curves(inputs: ChartInputs) -> tuple[CurveData, ...]:
    spec = inputs.spec
    x_scale = spec.x_axis.scale
    out: list[CurveData] = []
    for item in inputs.curves:
        c = item.curve
        y_scale = spec.y_axis_of(spec.series_for(c.series_id)).scale
        x, y = np.asarray(c.x, dtype=np.float64), np.asarray(c.y, dtype=np.float64)
        low, high = np.asarray(c.lower, dtype=np.float64), np.asarray(c.upper, dtype=np.float64)
        keep = _log_mask(x, x_scale) & _log_mask(y, y_scale)
        if y_scale is Scale.LOG:
            low = np.where(low > 0, low, np.nan)
            high = np.where(high > 0, high, np.nan)
        out.append(
            CurveData(
                c.series_id,
                c.name,
                _to_plot(x[keep], x_scale),
                _to_plot(y[keep], y_scale),
                _to_plot(low[keep], y_scale),
                _to_plot(high[keep], y_scale),
                item.show_band,
            )
        )
    return tuple(out)


LOG_VALUE_VARIANTS = frozenset({ChartVariant.BOX, ChartVariant.VIOLIN, *VALUES_VARIANTS})
"""Bar-family variants whose value axis can be logarithmic (bars start at 0)."""


def _log10(value: float) -> float:
    return math.log10(value) if value > 0 else math.nan


def value_axis_scale(spec: ChartSpec) -> Scale:
    """The scale a bar-family graph draws its values with."""
    if spec.variant not in LOG_VALUE_VARIANTS:
        return Scale.LINEAR
    axis = spec.x_axis if spec.variant in HORIZONTAL_VARIANTS else spec.y_axis
    return axis.scale


def _categories(inputs: ChartInputs) -> tuple[tuple[CategoryData, ...], int]:
    spec = inputs.spec
    scale = value_axis_scale(spec)
    log = scale is Scale.LOG
    out: list[CategoryData] = []
    dropped = 0
    for position, s in enumerate(inputs.series):
        style = spec.series_for(s.source)
        assert style is not None
        values = np.concatenate(s.columns) if s.columns else np.empty(0)
        mean, sd, sem, n = pooled_stats(values)
        kind = style.error_bars
        error = {ErrorBars.SD: sd, ErrorBars.SEM: sem}.get(kind, math.nan)
        if kind in (ErrorBars.CI95, ErrorBars.RANGE, ErrorBars.IQR):
            center, low_end, high_end = group_error_bar(values, kind)
        else:
            center, low_end, high_end = mean, mean - abs(error), mean + abs(error)
        if kind is not ErrorBars.IQR:
            center = mean
        box = box_stats(values)
        finite = values[np.isfinite(values)]
        if log:
            shown = finite[finite > 0]
            dropped += len(finite) - len(shown)
            plot_values = np.log10(shown)
            plot_box = box_stats(plot_values)
        else:
            plot_values, plot_box = finite, box
        direction = style.error_style.direction
        # Bars (linear only): how far the error bar reaches each way, 0 where none.
        if kind in _SYMMETRIC:
            reach = (np.array([abs(error)]), np.array([abs(error)]))
        else:
            reach = _extents(
                np.array([center]), np.array([low_end]), np.array([high_end]), Scale.LINEAR
            )
        below, above = _hide(*reach, direction, np.array([center]), bars=True)
        err_low = float(below[0]) if math.isfinite(below[0]) and math.isfinite(center) else 0.0
        err_high = float(above[0]) if math.isfinite(above[0]) and math.isfinite(center) else 0.0
        violin = None
        if spec.variant is ChartVariant.VIOLIN:
            violin = violin_density(plot_values, trim=spec.violin_trim)
        # Column scatter: the center and the ends drawn, in plot coordinates.
        both = _extents(np.array([center]), np.array([low_end]), np.array([high_end]), scale)
        down, up = _hide(*both, direction, np.array([center]), bars=False)
        plot_ends = _to_plot(np.array([center, low_end, high_end]), scale)
        ends = (
            float(plot_ends[0]),
            float(plot_ends[1]) if math.isfinite(down[0]) else math.nan,
            float(plot_ends[2]) if math.isfinite(up[0]) else math.nan,
        )
        draw_points = spec.show_points or spec.variant in VALUES_VARIANTS
        out.append(
            CategoryData(
                s.source,
                s.name,
                position,
                mean,
                error,
                n,
                box,
                plot_box,
                kind,
                err_low,
                err_high,
                s.category,
                plot_values if draw_points else np.empty(0),
                violin,
                *ends,
                center=center,
                low=low_end,
                high=high_end,
            )
        )
    return tuple(out), dropped


# --- stacked bars and before-after ---------------------------------------------------------


def _shown_clusters(inputs: ChartInputs) -> list[tuple[str, list[int]]]:
    """The clusters of the series shown, each with its name and its series (indexes into
    ``inputs.series``) from the first place to the last. Not clustered: one, without a name."""
    from curvis.charts.grouping import Entry, grouped_layout

    spec = inputs.spec
    visible = {s.source for s in spec.series if s.visible}
    shown = [i for i, s in enumerate(inputs.series) if s.source in visible]
    if spec.grouping is Grouping.NONE:
        return [("", shown)]
    entries = [Entry(s.source, s.name, s.category) for s in (inputs.series[i] for i in shown)]
    found = grouped_layout(entries, spec.grouping)
    clusters: list[list[tuple[int, int]]] = [[] for _ in found.clusters]
    for i, place in zip(shown, found.places, strict=True):
        clusters[place.cluster].append((place.slot, i))
    return [
        (name, [i for _slot, i in sorted(members)])
        for name, members in zip(found.clusters, clusters, strict=True)
    ]


def stack_parts(means: npt.ArrayLike) -> tuple[FloatArray, FloatArray]:
    """Where the parts of a bar with ``means`` start and end: those of 0 or more stack up
    from 0 and negative ones down from it, in order. A part without a mean (NaN) has no
    place and takes no room."""
    m = np.asarray(means, dtype=np.float64)
    start, end = np.full(len(m), np.nan), np.full(len(m), np.nan)
    with np.errstate(invalid="ignore"):
        sides = (m >= 0, m < 0)
    for side in sides:
        ends = np.cumsum(m[side])
        end[side] = ends
        start[side] = np.concatenate([[0.0], ends[:-1]]) if len(ends) else ends
    return start, end


NEGATIVE_SHARE = "{} not drawn as 100%, because {} a negative mean."
ZERO_SHARE = "{} not drawn as 100%, because {} means of 0 only."


def _stacked(inputs: ChartInputs) -> tuple[tuple[CategoryData, ...], list[str]]:
    """The parts of each bar, and notes on the bars that have no shares."""
    spec = inputs.spec
    percent = spec.stacked_percent
    places: dict[int, tuple[float, float, float, float]] = {}
    pooled = [np.concatenate(s.columns) if s.columns else np.empty(0) for s in inputs.series]
    stats = [pooled_stats(v) for v in pooled]
    negative: list[str] = []
    zero: list[str] = []
    for name, members in _shown_clusters(inputs):
        means = np.array([stats[i][0] for i in members], dtype=np.float64)
        drawn = means[np.isfinite(means)]
        if len(drawn) == 0:
            continue
        total = float(drawn.sum())
        shares = np.full(len(means), np.nan)
        if np.any(drawn < 0):
            if percent:
                negative.append(name)
        elif total == 0:
            if percent:
                zero.append(name)
        else:
            shares = 100.0 * means / total
        start, end = stack_parts(shares if percent else means)
        scale = 100.0 / total if percent and total else 1.0
        for k, i in enumerate(members):
            if math.isfinite(end[k]):
                places[i] = (float(start[k]), float(end[k]), float(shares[k]), scale)
    out: list[CategoryData] = []
    for i, s in enumerate(inputs.series):
        style = spec.series_for(s.source)
        assert style is not None
        values = pooled[i]
        mean, sd, sem, n = stats[i]
        # A part is a mean: a range or quartiles (a graph can still name them) have no place.
        kind = style.error_bars if style.error_bars in SPREAD_ERROR_BARS else ErrorBars.NONE
        if percent:
            kind = ErrorBars.NONE  # the error of a share is not that of the mean over the total
        _center, low, high = group_error_bar(values, kind)
        part = None
        at = np.empty(0)
        if i in places:
            start_at, end_at, share, scale = places[i]
            # Away from 0, by as much as the error bar reaches from the mean.
            reach = (low - mean) if mean < 0 else (high - mean)
            part = StackPart(start_at, end_at, end_at + reach, share)
            if spec.show_points:
                at = start_at + scale * values[np.isfinite(values)]
        box = BoxStats(0, *(math.nan,) * 5)
        out.append(
            CategoryData(
                s.source,
                s.name,
                i,
                mean,
                {ErrorBars.SD: sd, ErrorBars.SEM: sem}.get(kind, math.nan),
                n,
                box,
                box,
                kind,
                category=s.category,
                values=at,
                center=mean,
                low=low,
                high=high,
                part=part,
            )
        )
    notes = [
        text.format(_names(names, "is", "are"), "it has" if len(names) == 1 else "they have")
        for text, names in ((NEGATIVE_SHARE, negative), (ZERO_SHARE, zero))
        if names
    ]
    return tuple(out), notes


def _names(names: list[str], one: str, many: str) -> str:
    if len(names) == 1:
        return f"{names[0]} {one}"
    return f"{', '.join(names[:-1])} and {names[-1]} {many}"


NOT_MATCHED = (
    "Values are joined only between series with the same number of columns, so that every "
    "value has a partner."
)


NOTHING_JOINED = "Each cluster has one series, so nothing is joined. Choose other clusters."


def _joined(
    inputs: ChartInputs, categories: tuple[CategoryData, ...]
) -> tuple[tuple[CategoryData, ...], list[str]]:
    """``categories`` with what joins them: the value of every row, the series before it in
    its cluster, and the mean and error bar of the complete rows (drawn when the graph shows
    the mean); and notes on the values that have no partner."""
    spec = inputs.spec
    scale = value_axis_scale(spec)
    out = {c.source: c for c in categories}
    alone = 0
    unequal = False
    clusters = _shown_clusters(inputs)
    for _name, members in clusters:
        found = [inputs.series[i] for i in members]
        rows = [np.concatenate(s.columns) if s.columns else np.empty(0) for s in found]
        matched = len({len(r) for r in rows}) == 1
        unequal |= not matched
        whole = complete_mask(*rows) if matched and rows else None
        partner = [np.zeros(len(r), dtype=np.bool_) for r in rows]
        if matched:
            for k in range(1, len(rows)):
                both = complete_mask(rows[k - 1], rows[k])
                partner[k - 1] |= both
                partner[k] |= both
            if len(rows) > 1:
                alone += sum(
                    int(np.count_nonzero(~np.isnan(r) & ~p))
                    for r, p in zip(rows, partner, strict=True)
                )
        for k, s in enumerate(found):
            style = spec.series_for(s.source)
            assert style is not None
            kept = rows[k][whole] if whole is not None else rows[k]
            mean, sd, sem, n = pooled_stats(kept)
            kind = style.error_bars
            center, low, high = group_error_bar(kept, kind)
            ends = (math.nan, math.nan, math.nan)
            if spec.show_mean:
                down, up = _hide(
                    *_extents(np.array([center]), np.array([low]), np.array([high]), scale),
                    style.error_style.direction,
                    np.array([center]),
                    bars=False,
                )
                at = _to_plot(np.array([center, low, high]), scale)
                ends = (
                    float(at[0]) if math.isfinite(at[0]) else math.nan,
                    float(at[1]) if math.isfinite(down[0]) else math.nan,
                    float(at[2]) if math.isfinite(up[0]) else math.nan,
                )
            shown = np.where(_log_mask(rows[k], scale), rows[k], np.nan)
            out[s.source] = replace(
                out[s.source],
                mean=mean,
                error={ErrorBars.SD: sd, ErrorBars.SEM: sem}.get(kind, math.nan),
                n=n,
                center=center,
                low=low,
                high=high,
                plot_mean=ends[0],
                plot_low=ends[1],
                plot_high=ends[2],
                row_values=_to_plot(shown, scale),
                joined_to=found[k - 1].source if matched and k else None,
                matched=len(found) if matched else 1,
            )
    notes = []
    if unequal:
        notes.append(NOT_MATCHED)
    elif len(clusters) > 1 and all(len(members) == 1 for _name, members in clusters):
        notes.append(NOTHING_JOINED)
    if alone:
        many = alone != 1
        text = (
            f"{alone} value{'s have' if many else ' has'} no partner in the same row, so no "
            f"line{'s' if many else ''}."
        )
        if spec.show_mean:
            text += " The means are of the complete rows."
        notes.append(text)
    return tuple(out[c.source] for c in categories), notes


__all__ = (
    "BoxStats",
    "CategoryData",
    "ChartData",
    "ChartInputs",
    "CurveData",
    "HistogramData",
    "XYSeriesData",
    "box_stats",
    "compute",
    "gather",
    "group_error_bar",
    "row_error_bars",
    "row_quartiles",
)
