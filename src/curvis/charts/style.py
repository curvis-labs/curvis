"""A graph's style, apart from its data links: extract it, apply it, store it.

*Match style* (SPEC.md, Graphs) makes graphs look like another graph or a saved style.
The chart spec is split here, with pure functions, into

- its **style** (:class:`GraphStyle`): the seven parts of *What to match* (:class:`StylePart`)
  and the style of each series in order, with the name of the series it came from; and
- its **data links**: everything else (the table, the graph type, the series drawn and
  whether they are shown or listed, Error columns, titles, the name, fitted curves, the
  analysis it draws or compares, histogram bins, grouping, the axis ranges, and the
  annotations: what they are, what they say and where they are).

:func:`extract_style` takes a spec's style; :func:`apply_style` puts a style on a spec
for the parts chosen, matching its series by name and then by position, and never
changes a data link. What does not apply to the spec is skipped and named in
:attr:`Matched.skipped`. Axis ranges are set apart, by :func:`with_ranges`.

A saved style (:class:`SavedStyle`) is a style with a name, kept in a project or in the
Settings; :func:`style_to_json` / :func:`style_from_json` store it (also in ``.cvstyle``
files, :func:`style_file_json` / :func:`style_from_file_json`).

No Qt here: the document model imports this module.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from enum import StrEnum
from typing import Any

from curvis.charts.color_scales import SCALES
from curvis.charts.colors import CURVIS, ColorScheme
from curvis.charts.fonts import DEFAULT_FONT
from curvis.charts.spec import (
    DEFAULT_ASPECT,
    DEFAULT_TEXT_SIZE,
    DISTRIBUTION_VARIANTS,
    HORIZONTAL_VARIANTS,
    MAX_TICKS,
    SYMBOL_CYCLE,
    ZERO_VARIANTS,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    AreaFill,
    AxisSpec,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    ErrorBars,
    ErrorBarStyle,
    ErrorDisplay,
    Frame,
    LabelAngle,
    LegendPosition,
    LineStyle,
    NumberFormat,
    PLabel,
    Scale,
    SeriesSpec,
    Symbol,
    TextElement,
    TextStyles,
    TickDirection,
    _axis_from_json,
    _axis_to_json,
    _bool,
    _enum,
    _list,
    _num,
    _obj,
    _optional_num,
    _optional_str,
    _series_from_json,
    _series_to_json,
    _str,
    _text_style_to_json,
    _text_styles_from_json,
    annotation_style_from_json,
    annotation_style_problem,
    annotation_style_to_json,
    axis_ticks_problem,
    fill_fits,
    palette_from_json,
    palette_to_json,
    spec_problem,
)
from curvis.data.ids import new_id


class StylePart(StrEnum):
    """The parts of *What to match*, in the dialog's order."""

    SIZE_AND_LEGEND = "size_and_legend"
    AXES = "axes"
    FONT = "font"
    COLORS = "colors"
    SERIES = "series"
    COMPARISONS = "comparisons"
    ANNOTATIONS = "annotations"

    @property
    def label(self) -> str:
        return _PART_LABELS[self]


_PART_LABELS = {
    StylePart.SIZE_AND_LEGEND: "Size and legend",
    StylePart.AXES: "Axes and ticks",
    StylePart.FONT: "Font and text sizes",
    StylePart.COLORS: "Colors",
    StylePart.SERIES: "Series styles",
    StylePart.COMPARISONS: "Comparison labels",
    StylePart.ANNOTATIONS: "Annotation styles",
}

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

ALL_PARTS: frozenset[StylePart] = frozenset(StylePart)


class RangeMode(StrEnum):
    """*Axis range* in the Match style dialog."""

    KEEP = "keep"
    """Keep each graph's own (the default)."""
    SOURCE = "source"
    """Same as the source graph (not offered for a saved style)."""
    FIT_ALL = "fit_all"
    """One typed range that shows the data of every ticked graph and the source."""

    @property
    def label(self) -> str:
        return {
            "keep": "Keep each graph's own",
            "source": "Same as the source",
            "fit_all": "One range that fits all the graphs",
        }[self.value]


class StyleLocation(StrEnum):
    """Where a saved style is kept."""

    PROJECT = "project"
    """In the ``.cvp`` file: it travels with the project."""
    SETTINGS = "settings"
    """In the Settings, like palettes: in all projects."""

    @property
    def label(self) -> str:
        return {"project": "This project", "settings": "All projects"}[self.value]


X, Y, Y2, COLOR = "x", "y", "y2", "color"
"""Axis roles. Y is the value axis (drawn across on a horizontal bar graph), Y2 the
right-hand Y axis of an XY graph with a series on it, COLOR the colour bar of a heat map
(``y2_axis`` of its spec)."""

AXIS_STYLE_FIELDS = (
    "scale",
    "major_step",
    "minor_ticks",
    "number_format",
    "decimals",
    "separator",
    "prefix",
    "suffix",
    "gridlines",
    "reversed",
    "break_from",
    "break_to",
    "break_share",
)
"""What *Axes and ticks* copies of each number axis (the X label angle is apart)."""


@dataclass(frozen=True)
class SeriesStyle:
    """The style of one series of a style, with the name of the series it came from."""

    name: str
    color: str
    symbol: Symbol = Symbol.CIRCLE
    size: float = 7.0
    line_style: LineStyle = LineStyle.SOLID
    line_width: float = 1.5
    error_bars: ErrorBars = ErrorBars.SD
    error_style: ErrorBarStyle = field(default_factory=ErrorBarStyle)
    fill: AreaFill = field(default_factory=AreaFill)


@dataclass(frozen=True)
class GraphStyle:
    """How a graph looks, without what it draws.

    ``x_axis``, ``y_axis`` and ``y2_axis`` are by role (:data:`X`, :data:`Y`,
    :data:`Y2`), and hold only the
    fields of :data:`AXIS_STYLE_FIELDS`; ``number_axes`` are the roles that were number
    axes on the graph the style came from (the others hold defaults).
    """

    variant: ChartVariant = ChartVariant.SCATTER
    """The type of the graph it came from (a sample graph for *Edit style*)."""
    aspect_ratio: str = DEFAULT_ASPECT
    custom_size: tuple[float, float] | None = None
    show_legend: bool = True
    legend_position: LegendPosition = LegendPosition.OUTSIDE
    number_axes: frozenset[str] = frozenset({X, Y})
    x_axis: AxisSpec = field(default_factory=AxisSpec)
    y_axis: AxisSpec = field(default_factory=AxisSpec)
    y2_axis: AxisSpec = field(default_factory=AxisSpec)
    color_axis: AxisSpec = field(default_factory=AxisSpec)
    """The colour bar of a heat map (:data:`COLOR`)."""
    color_scale: str | None = None
    """The colour scale of a heat map (None: it came from another graph)."""
    reverse_colors: bool = False
    x_label_angle: LabelAngle = LabelAngle.AUTO
    frame: Frame = Frame.OPEN
    tick_direction: TickDirection = TickDirection.OUT
    axis_width: float | None = None
    tick_length: float | None = None
    font: str = DEFAULT_FONT
    text_size: float = DEFAULT_TEXT_SIZE
    text_styles: TextStyles = field(default_factory=TextStyles)
    palette: ColorScheme = CURVIS
    series: tuple[SeriesStyle, ...] = ()
    p_label: PLabel = PLabel.STARS
    show_ns: bool = False
    has_comparisons: bool = False
    """Whether the graph it came from showed comparisons (and so has labels to give)."""
    annotations: tuple[tuple[AnnotationKind, AnnotationStyle], ...] = ()
    """The kind and the look of each annotation of the graph it came from, in order. Not
    what they say or where they are: those are that graph's own."""

    def axis(self, role: str) -> AxisSpec:
        return {X: self.x_axis, Y: self.y_axis, Y2: self.y2_axis, COLOR: self.color_axis}[role]

    @property
    def of_heat_map(self) -> bool:
        return self.variant.family is ChartFamily.HEAT_MAP


@dataclass(frozen=True)
class SavedStyle:
    """A style saved under a name (unique, ignoring case, where it is kept)."""

    name: str
    style: GraphStyle
    id: str = field(default_factory=new_id)


MAX_STYLE_NAME = 60
"""Longest saved-style name, in characters."""
MAX_STYLES = 100
"""Saved styles kept in one place at most."""


# --- axes by role ------------------------------------------------------------------------


def axis_key(spec: ChartSpec, role: str) -> str:
    """The spec field (``x_axis``, ``y_axis`` or ``y2_axis``) that draws the axis of
    ``role``."""
    if role in (Y2, COLOR):
        return "y2_axis"
    if spec.variant in HORIZONTAL_VARIANTS:
        return "x_axis" if role == Y else "y_axis"
    return "x_axis" if role == X else "y_axis"


def number_axes(spec: ChartSpec) -> frozenset[str]:
    """The roles of the number axes of ``spec``; category axes (the groups of a bar-family
    graph, the levels of an interaction graph) have no scale or ticks to match."""
    if spec.family is ChartFamily.HEAT_MAP:
        return frozenset({COLOR})
    if spec.variant in DISTRIBUTION_VARIANTS:
        return frozenset({X, Y})
    if spec.family in (ChartFamily.BAR, ChartFamily.INTERACTION):
        return frozenset({Y})
    if spec.has_right_axis:
        return frozenset({X, Y, Y2})
    return frozenset({X, Y})


def log_allowed(spec: ChartSpec, role: str) -> bool:
    """Whether the axis of ``role`` can be logarithmic (bars start at 0; histogram bins
    are equally wide)."""
    if role not in number_axes(spec):
        return False
    if spec.variant in DISTRIBUTION_VARIANTS or role == COLOR:
        return False
    if spec.variant is ChartVariant.RESIDUALS and role == Y:
        return False  # residuals are above and below 0
    return spec.variant not in ZERO_VARIANTS


def _axis_style(axis: AxisSpec) -> AxisSpec:
    """Only the style fields of ``axis``."""
    return replace(AxisSpec(), **{name: getattr(axis, name) for name in AXIS_STYLE_FIELDS})


def error_choices(spec: ChartSpec) -> tuple[ErrorBars, ...]:
    """The error-bar types a graph of ``spec``'s type offers (an Error column apart)."""
    if spec.family is ChartFamily.INTERACTION:
        return (ErrorBars.NONE, ErrorBars.SD, ErrorBars.SEM)
    if spec.variant is ChartVariant.STACKED_BAR:
        return (ErrorBars.NONE, ErrorBars.SD, ErrorBars.SEM, ErrorBars.CI95)
    return (
        ErrorBars.NONE,
        ErrorBars.SD,
        ErrorBars.SEM,
        ErrorBars.CI95,
        ErrorBars.RANGE,
        ErrorBars.IQR,
    )


# --- extract -----------------------------------------------------------------------------


def series_style(style: SeriesSpec, name: str) -> SeriesStyle:
    return SeriesStyle(
        name=name,
        color=style.color,
        symbol=style.symbol,
        size=style.size,
        line_style=style.line_style,
        line_width=style.line_width,
        error_bars=style.error_bars,
        error_style=style.error_style,
        fill=style.fill,
    )


def extract_style(spec: ChartSpec, names: Mapping[str, str]) -> GraphStyle:
    """The style of ``spec``; ``names`` are the names of its series by source (a series
    without one is named by its source)."""
    roles = number_axes(spec)
    axes = {
        role: _axis_style(getattr(spec, axis_key(spec, role))) if role in roles else AxisSpec()
        for role in (X, Y, Y2, COLOR)
    }
    heat = spec.heat_map if spec.family is ChartFamily.HEAT_MAP else None
    comparisons = spec.comparisons
    return GraphStyle(
        variant=spec.shown_variant,
        aspect_ratio=spec.aspect_ratio,
        custom_size=spec.custom_size,
        show_legend=spec.show_legend,
        legend_position=spec.legend_position,
        number_axes=roles,
        x_axis=axes[X],
        y_axis=axes[Y],
        y2_axis=axes[Y2],
        color_axis=axes[COLOR],
        color_scale=heat.color_scale if heat is not None else None,
        reverse_colors=heat is not None and heat.reverse_colors,
        x_label_angle=spec.x_axis.label_angle,
        frame=spec.frame,
        tick_direction=spec.tick_direction,
        axis_width=spec.axis_width,
        tick_length=spec.tick_length,
        font=spec.font,
        text_size=spec.text_size,
        text_styles=spec.text_styles,
        palette=spec.palette,
        # The series of a heat map have no style of their own.
        series=()
        if heat is not None
        else tuple(series_style(s, names.get(s.source, s.source)) for s in spec.series),
        p_label=comparisons.label if comparisons is not None else PLabel.STARS,
        show_ns=comparisons.show_ns if comparisons is not None else False,
        has_comparisons=comparisons is not None,
        annotations=tuple((a.kind, a.style) for a in spec.annotations),
    )


# --- series matching ---------------------------------------------------------------------


class MatchReason(StrEnum):
    """Why a series takes the style it takes."""

    NAME = "name"
    """The source has a series of the same name (ignoring case)."""
    POSITION = "position"
    """The series left over are matched in order."""
    PATTERN = "pattern"
    """The source has fewer series: the next in its pattern."""


@dataclass(frozen=True)
class SeriesMatch:
    """How one series of a graph is matched: to the source's series ``slot``, or (for
    :attr:`MatchReason.PATTERN`) to place ``slot`` of the source's pattern, past its
    last series."""

    source: str
    slot: int
    reason: MatchReason


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def match_series(
    sources: Sequence[str], names: Mapping[str, str], slots: Sequence[str]
) -> tuple[SeriesMatch, ...]:
    """Match the series ``sources`` (with ``names`` by source) to the style's series named
    ``slots``: by name first (ignoring case; each slot once, in order), then by position
    among the ones left; any more continue the pattern (slots ``len(slots)``, …)."""
    free = list(range(len(slots)))
    found: dict[str, tuple[int, MatchReason]] = {}
    for source in sources:
        key = _key(names.get(source, source))
        slot = next((i for i in free if _key(slots[i]) == key), None)
        if slot is not None:
            free.remove(slot)
            found[source] = (slot, MatchReason.NAME)
    extra = len(slots)
    for source in sources:
        if source in found:
            continue
        if free:
            found[source] = (free.pop(0), MatchReason.POSITION)
        else:
            found[source] = (extra, MatchReason.PATTERN)
            extra += 1
    return tuple(SeriesMatch(s, *found[s]) for s in sources)


def slot_style(style: GraphStyle, slot: int) -> SeriesStyle:
    """The style of the source's series ``slot``; past its last one, the next in its
    pattern: the palette's colour of that place, the next symbol (unless every series
    has the same one), and the rest of the series it cycles to."""
    series = style.series
    if slot < len(series):
        return series[slot]
    if not series:
        return SeriesStyle(name="", color=style.palette.series_color(slot), symbol=_cycle(slot))
    base = series[slot % len(series)]
    symbols = {s.symbol for s in series}
    if len(symbols) == 1:
        symbol = base.symbol
    else:
        last = series[-1].symbol
        start = SYMBOL_CYCLE.index(last) if last in SYMBOL_CYCLE else -1
        symbol = SYMBOL_CYCLE[(start + 1 + slot - len(series)) % len(SYMBOL_CYCLE)]
    return replace(base, name="", color=style.palette.series_color(slot), symbol=symbol)


def _cycle(index: int) -> Symbol:
    return SYMBOL_CYCLE[index % len(SYMBOL_CYCLE)]


# --- apply -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Matched:
    """A spec with a style applied, how its series were matched, and what was skipped
    (sentences for the feedback line, without the graph's name: "Error bands")."""

    spec: ChartSpec
    series: tuple[SeriesMatch, ...] = ()
    skipped: tuple[str, ...] = ()


SKIP_BANDS = "Error bands"
SKIP_FILLS = "Fills to a baseline"
SKIP_COMPARISONS = "Comparison labels"
SKIP_ANNOTATIONS = "Annotation styles"
SKIP_LOG = "A log scale"
SKIP_BREAK = "An axis break"
SKIP_STEP = "A tick step"
SKIP_RIGHT_AXIS = "A right Y axis"
SKIP_ERROR_TYPE = "An error-bar type"
SKIP_COLOR_SCALE = "A color scale"
SKIP_SERIES = "Series styles"

SKIP_REASONS = {
    SKIP_BANDS: "which has none",
    SKIP_FILLS: "which has none",
    SKIP_COMPARISONS: "which shows no comparisons",
    SKIP_ANNOTATIONS: "which has no annotations of that kind",
    SKIP_LOG: "which cannot show it",
    SKIP_BREAK: "outside its range",
    SKIP_RIGHT_AXIS: "which has none",
    SKIP_STEP: "which would get too many ticks",
    SKIP_ERROR_TYPE: "which does not offer it",
    SKIP_COLOR_SCALE: "which has none",
    SKIP_SERIES: "which has none",
}
"""How the feedback line ends each skipped part ("Error bands are skipped on Box graph
1, which has none.")."""


def apply_style(
    spec: ChartSpec,
    style: GraphStyle,
    parts: Collection[StylePart] = ALL_PARTS,
    names: Mapping[str, str] | None = None,
    *,
    drawn: Mapping[str, tuple[float, float]] | None = None,
    error_columns: Collection[str] | None = None,
) -> Matched:
    """``spec`` with ``style`` applied for ``parts``. Data links never change.

    ``names`` are the names of ``spec``'s series by source (for matching by name).
    ``drawn`` is the range each number axis shows, by role, in data units (to skip a
    break outside it or a tick step that gives too many ticks); unknown ranges skip
    nothing. ``error_columns`` are the sources of ``spec`` that have an Error column
    (None: those with one set).
    """
    names = names or {}
    skipped: list[str] = []
    changes: dict[str, Any] = {}
    chosen = set(parts)
    heat = spec.family is ChartFamily.HEAT_MAP
    # The legend, frame and series of a heat map are its colour bar, the outline of its cells
    # and its columns, so between it and another graph they are not matched.
    alike = heat == style.of_heat_map
    if StylePart.SIZE_AND_LEGEND in chosen:
        changes.update(
            aspect_ratio=style.aspect_ratio,
            custom_size=style.custom_size,
        )
        if alike:
            changes.update(show_legend=style.show_legend, legend_position=style.legend_position)
    if StylePart.FONT in chosen:
        changes.update(font=style.font, text_size=style.text_size, text_styles=style.text_styles)
    if StylePart.COLORS in chosen:
        changes["palette"] = style.palette
        if heat and style.color_scale is not None:
            changes["heat_map"] = replace(
                spec.heat_map,
                color_scale=style.color_scale,
                reverse_colors=style.reverse_colors,
            )
        elif not heat and style.color_scale is not None:
            skipped.append(SKIP_COLOR_SCALE)
    if StylePart.COMPARISONS in chosen:
        if spec.comparisons is None:
            if style.has_comparisons:
                skipped.append(SKIP_COMPARISONS)
        else:
            changes["comparisons"] = replace(
                spec.comparisons, label=style.p_label, show_ns=style.show_ns
            )
    if StylePart.ANNOTATIONS in chosen and style.annotations:
        styled = _styled_annotations(spec, style)
        if styled is None:
            skipped.append(SKIP_ANNOTATIONS)
        else:
            changes["annotations"] = styled
    matches = match_series([s.source for s in spec.series], names, [s.name for s in style.series])
    if not alike:
        if StylePart.SERIES in chosen and heat:
            skipped.append(SKIP_SERIES)
    elif not heat and chosen & {StylePart.COLORS, StylePart.SERIES}:
        series, notes = _styled_series(spec, style, chosen, matches, error_columns)
        changes["series"] = series
        skipped += notes
    new = replace(spec, **changes)
    if StylePart.AXES in chosen:
        new, notes = _styled_axes(new, style, drawn or {})
        skipped += notes
    if spec_problem(new) is not None:  # pragma: no cover - every part is checked above
        new = spec
    return Matched(new, matches, tuple(dict.fromkeys(skipped)))


def _styled_annotations(spec: ChartSpec, style: GraphStyle) -> tuple[Annotation, ...] | None:
    """The annotations of ``spec``, each looking like the source's of the same kind in the
    same place among them (more than the source has: like its last one); None if the
    source has none of their kinds."""
    looks: dict[AnnotationKind, list[AnnotationStyle]] = {}
    for kind, look in style.annotations:
        looks.setdefault(kind, []).append(look)
    seen: dict[AnnotationKind, int] = {}
    styled: list[Annotation] = []
    for annotation in spec.annotations:
        kind = annotation.kind
        at = seen.get(kind, 0)
        seen[kind] = at + 1
        found = looks.get(kind)
        if found is not None:
            annotation = replace(annotation, style=found[min(at, len(found) - 1)])
        styled.append(annotation)
    return tuple(styled) if any(kind in looks for kind in seen) else None


def _styled_series(
    spec: ChartSpec,
    style: GraphStyle,
    chosen: set[StylePart],
    matches: Sequence[SeriesMatch],
    error_columns: Collection[str] | None,
) -> tuple[tuple[SeriesSpec, ...], list[str]]:
    notes: list[str] = []
    xy = spec.family is ChartFamily.XY
    offered = error_choices(spec)
    styled: list[SeriesSpec] = []
    for s, match in zip(spec.series, matches, strict=True):
        look = slot_style(style, match.slot)
        changes: dict[str, Any] = {}
        if StylePart.COLORS in chosen:
            changes["color"] = look.color
        if StylePart.SERIES in chosen:
            changes.update(
                symbol=look.symbol,
                size=look.size,
                line_style=look.line_style,
                line_width=look.line_width,
            )
            has_column = (
                s.error_column is not None
                if error_columns is None
                else s.source in error_columns and s.error_column is not None
            )
            if look.error_bars is ErrorBars.ERROR_COLUMN:
                if xy and has_column:
                    changes["error_bars"] = ErrorBars.ERROR_COLUMN
                elif look.error_bars is not s.error_bars:
                    notes.append(SKIP_ERROR_TYPE)
            elif look.error_bars in offered:
                changes["error_bars"] = look.error_bars
            elif look.error_bars is not s.error_bars:
                notes.append(SKIP_ERROR_TYPE)
            error_style = look.error_style
            if error_style.show_as is ErrorDisplay.BAND and not xy:
                if s.error_style.show_as is not ErrorDisplay.BAND:
                    notes.append(SKIP_BANDS)
                error_style = replace(error_style, show_as=s.error_style.show_as)
            changes["error_style"] = error_style
            if look.fill.on and not xy:
                if look.fill != s.fill:
                    notes.append(SKIP_FILLS)
            else:
                changes["fill"] = look.fill
        styled.append(replace(s, **changes))
    result = tuple(styled)
    # A fill baseline at or below 0 cannot go on a log Y axis: keep the series' own.
    fixed = []
    for old, new in zip(spec.series, result, strict=True):
        if not fill_fits(new, spec.y_axis, spec.y2_axis):
            notes.append(SKIP_FILLS)
            new = replace(new, fill=old.fill)
        fixed.append(new)
    return tuple(fixed), notes


def _styled_axes(
    spec: ChartSpec, style: GraphStyle, drawn: Mapping[str, tuple[float, float]]
) -> tuple[ChartSpec, list[str]]:
    notes: list[str] = []
    changes: dict[str, Any] = dict(
        frame=style.frame
        if (spec.family is ChartFamily.HEAT_MAP) == style.of_heat_map
        else spec.frame,
        tick_direction=style.tick_direction,
        axis_width=style.axis_width,
        tick_length=style.tick_length,
    )
    axes: dict[str, Any] = {
        "x_axis": spec.x_axis,
        "y_axis": spec.y_axis,
        "y2_axis": spec.y2_axis,
    }
    # Which series are on the right-hand Y axis is the graph's own: a style with one gives
    # it to a graph that has one too, and one without leaves it as it is.
    if Y2 in style.number_axes - number_axes(spec):
        notes.append(SKIP_RIGHT_AXIS)
    for role in number_axes(spec) & style.number_axes:
        key = axis_key(spec, role)
        own = axes[key]
        axis, axis_notes = _styled_axis(spec, role, own, style.axis(role), drawn.get(role))
        if (
            key != "x_axis"
            and axis.scale is Scale.LOG
            and own.scale is not Scale.LOG
            and not all(
                fill_fits(
                    s,
                    axis if key == "y_axis" else axes["y_axis"],
                    axis if key == "y2_axis" else axes["y2_axis"],
                )
                for s in spec.series
            )
        ):
            axis = replace(axis, scale=own.scale, **_linear_ticks(axis, own))
            axis_notes.append(SKIP_LOG)
            if axis_ticks_problem(axis) is not None:
                axis = own
        axes[key] = axis
        notes += axis_notes
    axes["x_axis"] = replace(axes["x_axis"], label_angle=style.x_label_angle)
    return replace(spec, **changes, **axes), notes


def _linear_ticks(axis: AxisSpec, own: AxisSpec) -> dict[str, Any]:
    """Tick options a log axis' options become on a linear axis (the graph's own when they
    fit, else Auto)."""
    return {
        "major_step": own.major_step if own.scale is Scale.LINEAR else None,
        "minor_ticks": own.minor_ticks if own.scale is Scale.LINEAR else None,
        "number_format": (
            NumberFormat.AUTO if axis.number_format is NumberFormat.POWERS else axis.number_format
        ),
    }


def _styled_axis(
    spec: ChartSpec,
    role: str,
    own: AxisSpec,
    source: AxisSpec,
    drawn: tuple[float, float] | None,
) -> tuple[AxisSpec, list[str]]:
    """``own`` with the style of ``source``, skipping what does not fit it."""
    notes: list[str] = []
    axis = replace(own, **{name: getattr(source, name) for name in AXIS_STYLE_FIELDS})
    log = axis.scale is Scale.LOG
    if log and own.scale is not Scale.LOG:
        typed_low = own.minimum is not None and own.minimum <= 0
        if not log_allowed(spec, role) or typed_low:
            notes.append(SKIP_LOG)
            axis = replace(axis, scale=own.scale, **_linear_ticks(axis, own))
            log = False
    low, high = _range_of(axis, drawn)
    same_break = (axis.break_from, axis.break_to) == (own.break_from, own.break_to)
    if axis.has_break and not same_break:
        assert axis.break_from is not None and axis.break_to is not None
        inside = (
            low is None or high is None or low < axis.break_from < axis.break_to < high
        ) and not log
        if not inside:
            notes.append(SKIP_BREAK)
            keep = own if own.has_break and own.scale is Scale.LINEAR and not log else None
            axis = replace(
                axis,
                break_from=keep.break_from if keep else None,
                break_to=keep.break_to if keep else None,
                break_share=keep.break_share if keep else None,
            )
            if keep is not None and not _break_inside(axis, low, high):
                axis = replace(axis, break_from=None, break_to=None, break_share=None)
    new_step = (axis.major_step, axis.scale) != (own.major_step, own.scale)
    if axis.major_step is not None and new_step and low is not None and high is not None:
        from curvis.charts.axes import tick_count

        span = (math.log10(low), math.log10(high)) if log and low > 0 else (low, high)
        if (not log or low > 0) and tick_count(*span, axis.major_step) > MAX_TICKS:
            notes.append(SKIP_STEP)
            axis = replace(axis, major_step=None)
    if axis_ticks_problem(axis) is not None:
        return own, notes
    return axis, notes


def _break_inside(axis: AxisSpec, low: float | None, high: float | None) -> bool:
    if axis.break_from is None or axis.break_to is None or low is None or high is None:
        return True
    return low < axis.break_from < axis.break_to < high


def _range_of(
    axis: AxisSpec, drawn: tuple[float, float] | None
) -> tuple[float | None, float | None]:
    """The range ``axis`` shows in data units: its typed ends, else the drawn ones."""
    low = axis.minimum if axis.minimum is not None else (drawn[0] if drawn else None)
    high = axis.maximum if axis.maximum is not None else (drawn[1] if drawn else None)
    return low, high


# --- ranges ------------------------------------------------------------------------------


type Range = tuple[float | None, float | None]


def axis_ranges(spec: ChartSpec) -> dict[str, Range]:
    """The typed range (None: Auto) of each number axis of ``spec``, by role."""
    return {
        role: (
            getattr(spec, axis_key(spec, role)).minimum,
            getattr(spec, axis_key(spec, role)).maximum,
        )
        for role in number_axes(spec)
    }


def with_ranges(spec: ChartSpec, ranges: Mapping[str, Range]) -> tuple[ChartSpec, list[str]]:
    """``spec`` with the typed ``ranges`` (by role) on its number axes. A range a log axis
    cannot show (from 0 or below) is left out; a break outside the new range is dropped.
    Returns the spec and what was skipped."""
    notes: list[str] = []
    changes: dict[str, Any] = {}
    for role in number_axes(spec):
        if role not in ranges:
            continue
        key = axis_key(spec, role)
        axis: AxisSpec = getattr(spec, key)
        low, high = ranges[role]
        if axis.scale is Scale.LOG and low is not None and low <= 0:
            continue
        if low is not None and high is not None and not low < high:
            continue
        new = replace(axis, minimum=low, maximum=high)
        if new.has_break and not _break_inside(new, low, high):
            new = replace(new, break_from=None, break_to=None, break_share=None)
            notes.append(SKIP_BREAK)
        if axis_ticks_problem(new) is None:
            changes[key] = new
    return replace(spec, **changes), notes


def fit_all_range(
    ranges: Sequence[tuple[float, float]], *, log: bool
) -> tuple[float, float] | None:
    """The smallest range that holds each of ``ranges`` (each the range Auto gives one
    graph, in data units): the same on every graph."""
    found = [
        (low, high)
        for low, high in ranges
        if math.isfinite(low) and math.isfinite(high) and low < high and (not log or low > 0)
    ]
    if not found:
        return None
    return min(r[0] for r in found), max(r[1] for r in found)


# --- names -------------------------------------------------------------------------------


def style_name_problem(name: str, taken: Collection[str]) -> str | None:
    """Why ``name`` cannot name a saved style among ``taken`` (other names in the same
    place), or None. A clash is not a problem here: saving asks to replace it."""
    clean = " ".join(name.split())
    if not clean:
        return "Enter a name for the style."
    if len(clean) > MAX_STYLE_NAME:
        return f"A style name can have at most {MAX_STYLE_NAME} characters."
    return None


def find_style(styles: Sequence[SavedStyle], name: str) -> SavedStyle | None:
    """The style called ``name`` (ignoring case), or None."""
    key = _key(name)
    return next((s for s in styles if _key(s.name) == key), None)


# --- JSON --------------------------------------------------------------------------------


STYLE_FILE_FORMAT = "curvis-style"
STYLE_FILE_VERSION = 1
STYLE_FILE_SUFFIX = ".cvstyle"
STYLE_VERSION = 2
"""Version of a style's JSON (in project.json, the Settings and .cvstyle files).
Version 2: a line style of None is drawn as none on every graph."""


def _series_style_to_json(s: SeriesStyle) -> dict[str, Any]:
    data = _series_to_json(
        SeriesSpec(
            source=s.name,
            color=s.color,
            symbol=s.symbol,
            size=s.size,
            line_style=s.line_style,
            line_width=s.line_width,
            error_bars=s.error_bars,
            error_style=s.error_style,
            fill=s.fill,
        )
    )
    for key in ("source", "error_column", "visible", "in_legend", "axis"):
        del data[key]
    return {"name": s.name, **data}


def _series_style_from_json(data: Any) -> SeriesStyle:
    obj = dict(_obj(data, "style series"))
    name = _str(obj.pop("name", ""), "style series name")
    error_bars = obj.get("error_bars")
    obj["source"] = name or "series"
    if error_bars == ErrorBars.ERROR_COLUMN.value:
        obj["error_column"] = "error"  # only so the series is valid; never matched
    s = _series_from_json(obj)
    style = series_style(s, name)
    if not _HEX.match(style.color):
        raise ValueError(f"series colour {style.color!r} is not #rrggbb")
    return style


def style_to_json(style: GraphStyle) -> dict[str, Any]:
    return {
        "version": STYLE_VERSION,
        "variant": style.variant.value,
        "aspect_ratio": style.aspect_ratio,
        "custom_size": None if style.custom_size is None else list(style.custom_size),
        "show_legend": style.show_legend,
        "legend_position": style.legend_position.value,
        "number_axes": sorted(style.number_axes - {Y2, COLOR}),  # earlier versions know only x, y
        "x_axis": _axis_json(style.x_axis),
        "y_axis": _axis_json(style.y_axis),
        "y2_axis": _axis_json(style.y2_axis) if Y2 in style.number_axes else None,
        "color_axis": _axis_json(style.color_axis) if COLOR in style.number_axes else None,
        "color_scale": style.color_scale,
        "reverse_colors": style.reverse_colors,
        "x_label_angle": style.x_label_angle.value,
        "frame": style.frame.value,
        "tick_direction": style.tick_direction.value,
        "axis_width": style.axis_width,
        "tick_length": style.tick_length,
        "font": style.font,
        "text_size": style.text_size,
        "text_styles": {e.value: _text_style_to_json(style.text_styles.of(e)) for e in TextElement},
        "palette": palette_to_json(style.palette),
        "series": [_series_style_to_json(s) for s in style.series],
        "p_label": style.p_label.value,
        "show_ns": style.show_ns,
        "has_comparisons": style.has_comparisons,
        "annotations": [
            {"kind": kind.value, **annotation_style_to_json(look)}
            for kind, look in style.annotations
        ],
    }


def _axis_json(axis: AxisSpec) -> dict[str, Any]:
    data = _axis_to_json(axis)
    return {k: data[k] for k in AXIS_STYLE_FIELDS}


def style_from_json(data: Any) -> GraphStyle:
    """A style from a JSON object. Raises ``ValueError`` saying what is wrong. Missing
    keys keep their defaults, so later versions can add keys."""
    obj = _obj(data, "style")
    version = obj.get("version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version > STYLE_VERSION:
        raise ValueError("this style was saved by a newer version of Curvis")
    default = GraphStyle()
    raw_size = obj.get("custom_size")
    custom_size: tuple[float, float] | None = None
    if raw_size is not None:
        size = _list(raw_size, "custom_size")
        if len(size) != 2:
            raise ValueError("custom_size must be [width, height]")
        custom_size = (_num(size[0], "custom_size"), _num(size[1], "custom_size"))
    roles = frozenset(
        _str(r, "number axis") for r in _list(obj.get("number_axes", [X, Y]), "number_axes")
    )
    if not roles <= {X, Y}:
        raise ValueError("number_axes may hold only x and y")
    y2_axis = AxisSpec()
    if obj.get("y2_axis") is not None:
        roles |= {Y2}
        y2_axis = _axis_style(_axis_from_json(obj["y2_axis"], "y2_axis"))
    color_axis = AxisSpec()
    if obj.get("color_axis") is not None:
        roles |= {COLOR}
        color_axis = _axis_style(_axis_from_json(obj["color_axis"], "color_axis"))
    color_scale = _optional_str(obj.get("color_scale"), "color_scale")
    if color_scale is not None and color_scale not in SCALES:
        raise ValueError(f"unknown colour scale {color_scale!r}")
    variant = _enum(ChartVariant, obj.get("variant", default.variant), "variant")
    series = tuple(_series_style_from_json(s) for s in _list(obj.get("series", []), "series"))
    if version < 2 and variant in (ChartVariant.LINE, ChartVariant.INTERACTION):
        # These graphs drew a solid line for None until format 38.
        series = tuple(
            replace(s, line_style=LineStyle.SOLID) if s.line_style is LineStyle.NONE else s
            for s in series
        )
    style = GraphStyle(
        variant=variant,
        aspect_ratio=_str(obj.get("aspect_ratio", DEFAULT_ASPECT), "aspect_ratio"),
        custom_size=custom_size,
        show_legend=_bool(obj.get("show_legend", True), "show_legend"),
        legend_position=_enum(
            LegendPosition, obj.get("legend_position", LegendPosition.OUTSIDE), "legend_position"
        ),
        number_axes=roles,
        x_axis=_axis_style(_axis_from_json(obj.get("x_axis", {}), "x_axis")),
        y_axis=_axis_style(_axis_from_json(obj.get("y_axis", {}), "y_axis")),
        y2_axis=y2_axis,
        color_axis=color_axis,
        color_scale=color_scale,
        reverse_colors=_bool(obj.get("reverse_colors", False), "reverse_colors"),
        x_label_angle=_enum(LabelAngle, obj.get("x_label_angle", "auto"), "x_label_angle"),
        frame=_enum(Frame, obj.get("frame", Frame.OPEN), "frame"),
        tick_direction=_enum(
            TickDirection, obj.get("tick_direction", TickDirection.OUT), "tick_direction"
        ),
        axis_width=_optional_num(obj.get("axis_width"), "axis_width"),
        tick_length=_optional_num(obj.get("tick_length"), "tick_length"),
        font=_str(obj.get("font", DEFAULT_FONT), "font"),
        text_size=_num(obj.get("text_size", DEFAULT_TEXT_SIZE), "text_size"),
        text_styles=_text_styles_from_json(obj.get("text_styles", {})),
        palette=palette_from_json(obj["palette"]) if "palette" in obj else CURVIS,
        series=series,
        p_label=_enum(PLabel, obj.get("p_label", PLabel.STARS), "p_label"),
        show_ns=_bool(obj.get("show_ns", False), "show_ns"),
        has_comparisons=_bool(obj.get("has_comparisons", False), "has_comparisons"),
        annotations=tuple(
            (
                _enum(AnnotationKind, _obj(a, "annotation style").get("kind"), "annotation kind"),
                annotation_style_from_json(a),
            )
            for a in _list(obj.get("annotations", []), "annotations")
        ),
    )
    problem = style_problem(style)
    if problem is not None:
        raise ValueError(problem)
    return style


def style_problem(style: GraphStyle) -> str | None:
    """Why ``style`` is not valid, or None: the checks of a chart spec holding it."""
    for kind, look in style.annotations:
        problem = annotation_style_problem(kind, look)
        if problem is not None:
            return problem
    return spec_problem(_sample_spec(style))


def _sample_spec(style: GraphStyle) -> ChartSpec:
    """A spec with the style's values everywhere, to check them as a spec would."""
    series = tuple(
        SeriesSpec(
            source=f"slot{i}",
            color=s.color,
            symbol=s.symbol,
            size=s.size,
            line_style=s.line_style,
            line_width=s.line_width,
            error_bars=ErrorBars.SD if s.error_bars is ErrorBars.ERROR_COLUMN else s.error_bars,
            error_style=s.error_style,
            fill=replace(s.fill, on=False),
        )
        for i, s in enumerate(style.series)
    )
    return ChartSpec(
        table_id="",
        family=ChartFamily.XY,
        variant=ChartVariant.SCATTER,
        series=series,
        x_axis=replace(style.x_axis, label_angle=style.x_label_angle),
        y_axis=style.y_axis,
        y2_axis=style.y2_axis,
        aspect_ratio=style.aspect_ratio,
        custom_size=style.custom_size,
        palette=style.palette,
        font=style.font,
        text_size=style.text_size,
        text_styles=style.text_styles,
        frame=style.frame,
        tick_direction=style.tick_direction,
        axis_width=style.axis_width,
        tick_length=style.tick_length,
        id="style",
    )


def saved_style_to_json(saved: SavedStyle) -> dict[str, Any]:
    return {"id": saved.id, "name": saved.name, "style": style_to_json(saved.style)}


def saved_style_from_json(data: Any) -> SavedStyle:
    obj = _obj(data, "saved style")
    name = " ".join(_str(obj.get("name"), "style name").split())
    if not name:
        raise ValueError("a saved style needs a name")
    return SavedStyle(
        name=name[:MAX_STYLE_NAME],
        style=style_from_json(obj.get("style")),
        id=_str(obj.get("id", new_id()), "style id"),
    )


def style_file_json(saved: SavedStyle) -> dict[str, Any]:
    """The content of a ``.cvstyle`` file: the style and its name."""
    return {
        "format": STYLE_FILE_FORMAT,
        "version": STYLE_FILE_VERSION,
        "name": saved.name,
        "style": style_to_json(saved.style),
    }


def style_from_file_json(data: Any) -> SavedStyle:
    """The style in a ``.cvstyle`` file (with a new id). Raises ``ValueError``."""
    obj = _obj(data, "style file")
    if obj.get("format") != STYLE_FILE_FORMAT:
        raise ValueError("this is not a Curvis style file")
    version = obj.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError("this style file has no version")
    if version > STYLE_FILE_VERSION:
        raise ValueError("this style file was saved by a newer version of Curvis")
    name = " ".join(_str(obj.get("name", ""), "style name").split())[:MAX_STYLE_NAME]
    return SavedStyle(name=name or "Imported style", style=style_from_json(obj.get("style")))


def style_fields() -> tuple[str, ...]:
    """The fields of :class:`GraphStyle` (for tests)."""
    return tuple(f.name for f in fields(GraphStyle))
