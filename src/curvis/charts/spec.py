"""The chart spec: what a graph shows and how it looks, as plain data.

A :class:`ChartSpec` is what the document stores for a graph (rule 2 of CLAUDE.md): its
source table, chart family and variant, the series it draws with their style, both
axes, title, aspect ratio, colour scheme, text size and the fitted curves laid over it.
It holds no pixels and no computed values. A graph keeps its own palette (a copy of
the colours, not a name) and font, so it looks the same on every computer and does not
change when the Settings change. The on-screen renderer
(:mod:`curvis.charts.render_qt`) and the export renderer (step 2.8) both draw from it,
and the Format dialog edits only the spec.

Specs are frozen; a change makes a new spec (``dataclasses.replace``), so a command can
undo it by putting the old one back. :func:`spec_to_json` and :func:`spec_from_json`
store a spec in a project file.

No Qt here: the document model imports this module.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from curvis.analysis.anchored import (
    AnchoredValue,
    LookedUp,
    ValueRef,
    format_problem,
    value_from_json,
    value_to_json,
)
from curvis.charts.color_scales import SCALES, VIRIDIS
from curvis.charts.colors import CURVIS, ColorScheme, palette_problem
from curvis.charts.fonts import DEFAULT_FONT, FONTS
from curvis.charts.richtext import (
    Run,
    Script,
    TextSpan,
    merge,
    plain_text,
    runs_of,
    spans_problem,
)
from curvis.data.ids import new_id

if TYPE_CHECKING:
    from curvis.charts.style import GraphStyle


class ChartFamily(StrEnum):
    """The chart families: what a graph draws of its table."""

    XY = "xy"
    BAR = "bar"
    SURVIVAL = "survival"
    INTERACTION = "interaction"
    HEAT_MAP = "heat_map"

    @property
    def label(self) -> str:
        return _FAMILY_LABELS[self]


_FAMILY_LABELS = {
    ChartFamily.XY: "XY",
    ChartFamily.BAR: "Bar",
    ChartFamily.SURVIVAL: "Survival",
    ChartFamily.INTERACTION: "Interaction",
    ChartFamily.HEAT_MAP: "Heat map",
}


class ChartVariant(StrEnum):
    """The variants of each family (SPEC.md, Graphs)."""

    SCATTER = "scatter"
    LINE = "line"
    BAR = "bar"
    HORIZONTAL_BAR = "horizontal_bar"
    BOX = "box"
    VIOLIN = "violin"
    COLUMN_SCATTER = "column_scatter"
    """Each value as a symbol, with the mean and its error bars (Bar family)."""
    STACKED_BAR = "stacked_bar"
    """The bars of each cluster on top of each other (Bar family; since 1.8)."""
    BEFORE_AFTER = "before_after"
    """Every value as a symbol, with the values of a row joined by lines (Bar family;
    since 1.8)."""
    HISTOGRAM = "histogram"
    QQ_PLOT = "qq_plot"
    """Each value against the value a normal distribution predicts for its rank (Bar
    family; since 1.5)."""
    KAPLAN_MEIER = "kaplan_meier"
    INTERACTION = "interaction"
    RESIDUALS = "residual_plot"
    """The residuals of a curve fit against X, with a line at 0 (XY family; since 1.6)."""
    HEAT_MAP = "heat_map"
    """The rows and columns of the table as coloured cells (since 1.8)."""
    CORRELATION_MATRIX = "correlation_matrix"
    """The matrix of a correlation analysis as coloured cells (Heat map family)."""

    @property
    def family(self) -> ChartFamily:
        return _VARIANT_FAMILY[self]

    @property
    def label(self) -> str:
        if self is ChartVariant.QQ_PLOT:
            return "QQ plot"
        if self is ChartVariant.RESIDUALS:
            return "Residual plot"
        if self is ChartVariant.BEFORE_AFTER:
            return "Before-after"
        return self.value.replace("_", " ").capitalize()


_VARIANT_FAMILY = {
    ChartVariant.SCATTER: ChartFamily.XY,
    ChartVariant.LINE: ChartFamily.XY,
    ChartVariant.BAR: ChartFamily.BAR,
    ChartVariant.HORIZONTAL_BAR: ChartFamily.BAR,
    ChartVariant.BOX: ChartFamily.BAR,
    ChartVariant.VIOLIN: ChartFamily.BAR,
    ChartVariant.COLUMN_SCATTER: ChartFamily.BAR,
    ChartVariant.STACKED_BAR: ChartFamily.BAR,
    ChartVariant.BEFORE_AFTER: ChartFamily.BAR,
    ChartVariant.HISTOGRAM: ChartFamily.BAR,
    ChartVariant.QQ_PLOT: ChartFamily.BAR,
    ChartVariant.KAPLAN_MEIER: ChartFamily.SURVIVAL,
    ChartVariant.INTERACTION: ChartFamily.INTERACTION,
    ChartVariant.RESIDUALS: ChartFamily.XY,
    ChartVariant.HEAT_MAP: ChartFamily.HEAT_MAP,
    ChartVariant.CORRELATION_MATRIX: ChartFamily.HEAT_MAP,
}


SECOND_AXIS_VARIANTS = frozenset({ChartVariant.SCATTER, ChartVariant.LINE})
"""Variants that can draw series on a second, right-hand Y axis."""
COMPARISON_VARIANTS = frozenset(
    {
        ChartVariant.BAR,
        ChartVariant.BOX,
        ChartVariant.VIOLIN,
        ChartVariant.COLUMN_SCATTER,
        ChartVariant.BEFORE_AFTER,
    }
)
"""Variants that draw comparison brackets (grouped: only within a cluster)."""
XY_VARIANTS = frozenset(
    {ChartVariant.SCATTER, ChartVariant.LINE, ChartVariant.INTERACTION, ChartVariant.RESIDUALS}
)
"""Variants drawn as points with error bars (an interaction graph draws its lines so)."""
ANALYSIS_VARIANTS = frozenset(
    {ChartVariant.INTERACTION, ChartVariant.RESIDUALS, ChartVariant.CORRELATION_MATRIX}
)
"""Variants that draw the results of an analysis (:attr:`ChartSpec.analysis_id`) rather
than the table's columns."""
POINT_VARIANTS = frozenset({ChartVariant.SCATTER, ChartVariant.LINE})
"""One kind of graph in two formats: only the line style of the series tells them apart
(:attr:`ChartSpec.shown_variant`)."""
GROUPABLE_VARIANTS = frozenset(
    {
        ChartVariant.BAR,
        ChartVariant.HORIZONTAL_BAR,
        ChartVariant.BOX,
        ChartVariant.VIOLIN,
        ChartVariant.COLUMN_SCATTER,
        ChartVariant.STACKED_BAR,
        ChartVariant.BEFORE_AFTER,
    }
)
"""Bar-family variants that can be grouped by category (SPEC.md, Graphs). A stacked bar
always is: a cluster is a bar."""
POINTS_VARIANTS = frozenset(
    {
        ChartVariant.BAR,
        ChartVariant.HORIZONTAL_BAR,
        ChartVariant.STACKED_BAR,
        ChartVariant.BOX,
        ChartVariant.VIOLIN,
    }
)
"""Variants that can show each value with a symbol (a column scatter and a before-after
graph always do)."""
ZERO_VARIANTS = frozenset({ChartVariant.BAR, ChartVariant.HORIZONTAL_BAR, ChartVariant.STACKED_BAR})
"""Variants whose bars start at 0, so that their value axis is linear."""
VALUES_VARIANTS = frozenset({ChartVariant.COLUMN_SCATTER, ChartVariant.BEFORE_AFTER})
"""Variants that always draw every value with a symbol."""
DISTRIBUTION_VARIANTS = frozenset({ChartVariant.HISTOGRAM, ChartVariant.QQ_PLOT})
"""Bar-family variants that draw each series' distribution on two number axes, with no
categories: no grouping, comparisons or log axes."""
HORIZONTAL_VARIANTS = frozenset({ChartVariant.HORIZONTAL_BAR})
"""Variants with the categories on the vertical axis and the values along the horizontal."""


class Grouping(StrEnum):
    """How a bar-family graph of a table with category groups is laid out.

    - ``BY_SERIES``: one cluster per series name (the first factor of two-way ANOVA, as
      on an interaction graph), one bar per category in it, coloured by category.
    - ``BY_CATEGORY``: one cluster per category, one bar per series in it, coloured by
      series name.
    """

    NONE = "none"
    BY_SERIES = "by_series"
    BY_CATEGORY = "by_category"


class BinMode(StrEnum):
    """How a histogram's bins are chosen (curvis.charts.stats.histogram_bins)."""

    AUTO = "auto"
    """R's hist(): pretty() breaks with Sturges' number of classes."""
    COUNT = "count"
    """Exactly ``count`` equal bins from the smallest to the largest value."""
    WIDTH = "width"
    """Bins ``width`` wide from ``start``."""


MAX_BINS = 500


@dataclass(frozen=True)
class HistogramBins:
    mode: BinMode = BinMode.AUTO
    count: int = 10
    width: float = 1.0
    start: float = 0.0


class Scaling(StrEnum):
    """What the colours of a heat map show of its cells (curvis.charts.heat_map)."""

    NONE = "none"
    """The values themselves."""
    ROW = "row"
    """z-scores within each row."""
    COLUMN = "column"
    """z-scores within each column."""


ROW_NUMBERS = ""
"""For :attr:`HeatMapSpec.row_names`: the row numbers of the table."""


@dataclass(frozen=True)
class HeatMapSpec:
    """The options of a heat map. Its colour range, and the title, ticks and number format
    of its colour bar, are those of :attr:`ChartSpec.y2_axis`."""

    row_names: str | None = None
    """The column that names the rows (its id), :data:`ROW_NUMBERS`, or None for Auto: the
    first Text column, else the X column, else row numbers."""
    every_replicate: bool = False
    """Each replicate is a column of the map (False: the mean of each group is)."""
    scaling: Scaling = Scaling.NONE
    color_scale: str = VIRIDIS.id
    """Id of the colour scale (curvis.charts.color_scales.SCALES)."""
    reverse_colors: bool = False
    middle: float = 0.0
    """Diverging scales: the value at their middle."""
    show_values: bool = False
    """Write the value of each cell in it."""

    @property
    def diverging(self) -> bool:
        return SCALES[self.color_scale].diverging


class ErrorBars(StrEnum):
    """What a series' error bars show."""

    NONE = "none"
    SD = "sd"
    SEM = "sem"
    CI95 = "ci95"
    """95% confidence interval of the mean (Student's t)."""
    RANGE = "range"
    """From the minimum to the maximum, around the mean."""
    IQR = "iqr"
    """From the first to the third quartile, around the median."""
    ERROR_COLUMN = "error_column"
    """Pre-computed values from the series' Error column."""

    @property
    def label(self) -> str:
        return _ERROR_LABELS[self]

    @property
    def menu_label(self) -> str:
        """The name in the Format dialog's Error bars menu."""
        return _ERROR_MENU_LABELS.get(self, self.label)

    @property
    def around_median(self) -> bool:
        """Drawn around the median (IQR); every other type around the mean."""
        return self is ErrorBars.IQR


_ERROR_LABELS = {
    ErrorBars.NONE: "None",
    ErrorBars.SD: "SD",
    ErrorBars.SEM: "SEM",
    ErrorBars.CI95: "95% CI",
    ErrorBars.RANGE: "Range",
    ErrorBars.IQR: "IQR",
    ErrorBars.ERROR_COLUMN: "Error",
}
_ERROR_MENU_LABELS = {
    ErrorBars.IQR: "Interquartile range",
    ErrorBars.ERROR_COLUMN: "Error column",
}

SPREAD_ERROR_BARS = frozenset({ErrorBars.SD, ErrorBars.SEM, ErrorBars.CI95})
"""Error bars that need at least two values (none for a group of one)."""


class ErrorDirection(StrEnum):
    """Which way error bars reach from the mean or median."""

    AUTO = "auto"
    """Bars: away from zero; points and column scatter: both ways."""
    BOTH = "both"
    ABOVE = "above"
    """Above (right of a horizontal bar)."""
    BELOW = "below"
    """Below (left of a horizontal bar)."""


class ErrorDisplay(StrEnum):
    """How an XY series' error bars are shown."""

    BARS = "bars"
    BAND = "band"
    """A shaded band from the lower to the upper end of each error bar, joined point to
    point."""

    @property
    def label(self) -> str:
        return {"bars": "Bars", "band": "Band"}[self.value]


@dataclass(frozen=True)
class ErrorBarStyle:
    """How a series' error bars are drawn. None means Auto: the look of the graph type
    (ink on bars and column scatter, the series colour on XY graphs)."""

    direction: ErrorDirection = ErrorDirection.AUTO
    line_width: float | None = None
    """Line width in points."""
    color: str | None = None
    """``#rrggbb``."""
    cap_width: float | None = None
    """Width of the caps in points (0: no caps)."""
    show_as: ErrorDisplay = ErrorDisplay.BARS
    """XY graphs: bars, or a band (other graph types always draw bars)."""
    opacity: float | None = None
    """Opacity of a band, from 0 to 1 (None: Auto, ``curvis.charts.axes.BAND_ALPHA``)."""


@dataclass(frozen=True)
class AreaFill:
    """XY graphs: the area between a series' line and a horizontal baseline, shaded.

    One colour, or two when ``below_color`` is set: ``color`` above the baseline and
    ``below_color`` below it, split where the line crosses it. A colour of None is Auto
    (the series colour); an opacity of None is Auto (``curvis.charts.axes.BAND_ALPHA``).
    """

    on: bool = False
    baseline: float = 0.0
    """In the units of the Y axis."""
    color: str | None = None
    """``#rrggbb``."""
    below_color: str | None = None
    """``#rrggbb``; None: one colour on both sides."""
    opacity: float | None = None
    """From 0 to 1."""
    below_opacity: float | None = None
    """From 0 to 1."""


class Symbol(StrEnum):
    CIRCLE = "circle"
    SQUARE = "square"
    TRIANGLE = "triangle"
    DIAMOND = "diamond"
    NONE = "none"


SYMBOL_CYCLE = (Symbol.CIRCLE, Symbol.SQUARE, Symbol.TRIANGLE, Symbol.DIAMOND)
"""Symbols given to new series, in turn."""


class LineStyle(StrEnum):
    SOLID = "solid"
    DASH = "dash"
    DOT = "dot"
    NONE = "none"


class Scale(StrEnum):
    LINEAR = "linear"
    LOG = "log"


class YAxis(StrEnum):
    """The Y axis a series of an XY graph is drawn on (SPEC.md, Graphs: second Y axis;
    since 1.7)."""

    LEFT = "y"
    """:attr:`ChartSpec.y_axis`."""
    RIGHT = "y2"
    """:attr:`ChartSpec.y2_axis`."""

    @property
    def label(self) -> str:
        return {"y": "Left", "y2": "Right"}[self.value]


class LabelAngle(StrEnum):
    """How the tick labels of an axis are turned. Auto turns them by 45° when they do
    not fit side by side (and by 90° when even that is too tight)."""

    AUTO = "auto"
    HORIZONTAL = "0"
    ANGLED = "45"
    VERTICAL = "90"

    @property
    def label(self) -> str:
        return _ANGLE_LABELS[self]


_ANGLE_LABELS = {
    LabelAngle.AUTO: "Auto",
    LabelAngle.HORIZONTAL: "Horizontal",
    LabelAngle.ANGLED: "Angled (45°)",
    LabelAngle.VERTICAL: "Vertical (90°)",
}


class NumberFormat(StrEnum):
    """How the tick labels of a number axis show their values."""

    AUTO = "auto"
    """As the table shows numbers: the decimals of the step (exponents when very large
    or small)."""
    DECIMALS = "decimals"
    """A fixed number of decimals."""
    SCIENTIFIC = "scientific"
    """1.5 × 10³."""
    POWERS = "powers"
    """Powers of ten (10⁻³), on a log axis."""

    @property
    def label(self) -> str:
        return _NUMBER_LABELS[self]


_NUMBER_LABELS = {
    NumberFormat.AUTO: "Auto",
    NumberFormat.DECIMALS: "Decimals",
    NumberFormat.SCIENTIFIC: "Scientific (1.5 × 10³)",
    NumberFormat.POWERS: "Powers of ten (10³)",
}


class Separator(StrEnum):
    """The thousands separator of tick labels (the decimal mark is a point)."""

    NONE = "none"
    COMMA = "comma"
    THIN_SPACE = "thin_space"

    @property
    def label(self) -> str:
        return {"none": "None", "comma": "Comma (12,500)", "thin_space": "Thin space (12 500)"}[
            self.value
        ]

    @property
    def text(self) -> str:
        return {"none": "", "comma": ",", "thin_space": "\u2009"}[self.value]


MAX_TICKS = 50
"""A typed major step may give at most this many ticks."""
MAX_DECIMALS = 6
MAX_MINOR_TICKS = 9
MAX_AFFIX = 20
"""Longest prefix or suffix of tick labels, in characters."""


class Gridlines(StrEnum):
    """Gridlines of a number axis, at its ticks."""

    NONE = "none"
    MAJOR = "major"
    MAJOR_MINOR = "major_minor"

    @property
    def label(self) -> str:
        return {"none": "None", "major": "Major", "major_minor": "Major and minor"}[self.value]


class Frame(StrEnum):
    """The lines around the plot."""

    OPEN = "open"
    """The left and bottom axis lines."""
    BOX = "box"
    """Also lines on the top and the right, without ticks or labels."""

    @property
    def label(self) -> str:
        return {"open": "Open", "box": "Box"}[self.value]


class TickDirection(StrEnum):
    """Which way the ticks point from the axis line."""

    OUT = "out"
    IN = "in"
    ACROSS = "across"

    @property
    def label(self) -> str:
        return {"out": "Out", "in": "In", "across": "Across"}[self.value]


class LegendPosition(StrEnum):
    """Where a graph's legend goes. Outside: right of the plot, or under it when the page
    is too narrow. Inside: in the corner of the plot that has no data in it, or outside
    when every corner has some (curvis.charts.legend)."""

    OUTSIDE = "outside"
    INSIDE = "inside"

    @property
    def label(self) -> str:
        return {"outside": "Outside the plot", "inside": "Inside the plot"}[self.value]


ASPECT_PRESETS: dict[str, tuple[float, float]] = {
    "tall": (4.0, 6.0),
    "wide": (9.0, 6.0),
    "square": (6.0, 6.0),
}
"""Page size presets: (width, height) in cm. "custom" uses :attr:`ChartSpec.custom_size`."""
CUSTOM_ASPECT = "custom"
ASPECT_LABELS = {"tall": "Tall", "wide": "Wide", "square": "Square", CUSTOM_ASPECT: "Custom"}
DEFAULT_ASPECT = "wide"
OLD_ASPECTS = {"4:3": "wide", "16:9": "wide", "3:2": "wide", "3:4": "tall", "1:1": "square"}
"""The ratios of project format 5 and the preset each became (format 6)."""
DEFAULT_TEXT_SIZE = 10.0
"""Chart text size in points."""
MIN_TEXT_SIZE, MAX_TEXT_SIZE = 4.0, 72.0
TITLE_SCALE = 1.2
"""The title is this many times the chart text size, unless it has a size of its own."""


@dataclass(frozen=True)
class TextStyle:
    """How one kind of text on a graph looks. ``size`` None is Auto: the chart text size
    (times :data:`TITLE_SCALE` for the title)."""

    size: float | None = None
    """In points."""
    bold: bool = False
    italic: bool = False


class TextElement(StrEnum):
    """The kinds of text on a graph that have a style of their own."""

    TITLE = "title"
    AXIS_TITLES = "axis_titles"
    TICK_LABELS = "tick_labels"
    LEGEND = "legend"

    @property
    def label(self) -> str:
        return _ELEMENT_LABELS[self]


_ELEMENT_LABELS = {
    TextElement.TITLE: "Title",
    TextElement.AXIS_TITLES: "Axis titles",
    TextElement.TICK_LABELS: "Tick labels",
    TextElement.LEGEND: "Legend",
}


@dataclass(frozen=True)
class TextStyles:
    """The style of each kind of text on a graph."""

    title: TextStyle = TextStyle()
    axis_titles: TextStyle = TextStyle()
    tick_labels: TextStyle = TextStyle()
    legend: TextStyle = TextStyle()

    def of(self, element: TextElement) -> TextStyle:
        style: TextStyle = getattr(self, element.value)
        return style

    def with_style(self, element: TextElement, style: TextStyle) -> TextStyles:
        return replace(self, **{element.value: style})


@dataclass(frozen=True)
class GraphDefaults:
    """What a new graph copies from the Settings ("New graphs")."""

    aspect_ratio: str = DEFAULT_ASPECT
    custom_size: tuple[float, float] | None = None
    palette: ColorScheme = CURVIS
    font: str = DEFAULT_FONT
    text_size: float = DEFAULT_TEXT_SIZE
    style: GraphStyle | None = None
    """A saved style new graphs take on top of these (None: none)."""


_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass(frozen=True)
class SeriesSpec:
    """One series of a graph and its style.

    ``source`` is the replicate group id, or the id of a Y column without a group (the
    same ids as an analysis' inputs). ``error_column`` is the Error column of an
    ungrouped Y column, used when ``error_bars`` is :attr:`ErrorBars.ERROR_COLUMN`.
    """

    source: str
    color: str
    symbol: Symbol = Symbol.CIRCLE
    size: float = 7.0
    """Symbol size in points."""
    line_style: LineStyle = LineStyle.SOLID
    line_width: float = 1.5
    """Line width in points."""
    error_bars: ErrorBars = ErrorBars.SD
    error_column: str | None = None
    error_style: ErrorBarStyle = ErrorBarStyle()
    fill: AreaFill = AreaFill()
    """XY graphs: the area between the line and a baseline."""
    visible: bool = True
    """False when the series is toggled off (legend click)."""
    in_legend: bool = True
    """Listed in the legend (when the graph shows one)."""
    axis: YAxis = YAxis.LEFT
    """XY graphs: the Y axis it is drawn on. Other graphs keep it, and draw the series on
    their one value axis."""


@dataclass(frozen=True)
class AxisSpec:
    """One axis. ``minimum`` / ``maximum`` None means automatic."""

    title: str = ""
    minimum: float | None = None
    maximum: float | None = None
    show_labels: bool = True
    """Show the tick labels (numbers or category names)."""
    scale: Scale = Scale.LINEAR
    label_angle: LabelAngle = LabelAngle.AUTO
    """How the tick labels are turned (the X axis; Y labels are always horizontal)."""
    title_spans: tuple[TextSpan, ...] = ()
    """The formatted parts of the title (curvis.charts.richtext)."""
    major_step: float | None = None
    """Number axes: the step between major ticks (None: Auto); on a log axis, the number
    of decades between them."""
    minor_ticks: int | None = None
    """Number axes: minor ticks between each two major ticks (None: Auto, none on a
    linear axis and 2-9 of each decade on a log axis; 0: none). A log axis takes None or 0."""
    number_format: NumberFormat = NumberFormat.AUTO
    decimals: int = 2
    """For :attr:`NumberFormat.DECIMALS`."""
    separator: Separator = Separator.NONE
    prefix: str = ""
    suffix: str = ""
    """Added before and after every tick label of a number axis."""
    gridlines: Gridlines = Gridlines.NONE
    """Number axes: lines across the plot at the ticks."""
    reversed: bool = False
    """Number axes: values run from high to low (right to left, top to bottom)."""
    break_from: float | None = None
    break_to: float | None = None
    """Linear number axes: the values from ``break_from`` to ``break_to`` are skipped
    (both None: no break)."""
    break_share: float | None = None
    """The share of the axis the part below the break gets (None: Auto, in proportion
    to the values each part shows)."""

    @property
    def has_break(self) -> bool:
        return self.break_from is not None and self.break_to is not None

    @property
    def title_runs(self) -> tuple[Run, ...]:
        return runs_of(self.title, self.title_spans)


@dataclass(frozen=True)
class FitOverlay:
    """The fitted curves of a curve-fit analysis, drawn over an XY graph."""

    analysis_id: str
    show_band: bool = False
    """Also draw the confidence band."""


class PLabel(StrEnum):
    """What a comparison bracket has above it."""

    STARS = "stars"
    """* P < 0.05, ** P < 0.01, *** P < 0.001 (and "ns" when shown)."""
    P_VALUE = "p_value"
    """The P value, as the Settings show P values."""

    @property
    def label(self) -> str:
        return {"stars": "Stars", "p_value": "P value"}[self.value]


@dataclass(frozen=True)
class Comparisons:
    """The comparisons of a group-comparison analysis (t-test, Mann-Whitney U, one-way
    ANOVA, Kruskal-Wallis), drawn as brackets between the groups of a bar-family graph."""

    analysis_id: str
    label: PLabel = PLabel.STARS
    show_ns: bool = False
    """Also draw the pairs that are not significant (P ≥ 0.05), marked "ns"."""


@dataclass(frozen=True)
class LegendLabel:
    """A name typed for an entry of the legend, shown instead of the entry's own name (of
    its column, group or category; since 1.7).

    ``sources`` are the series the entry stood for when it was typed: one, or on a grouped
    graph every series that shares the entry's colour. The label belongs to the entry that
    has the first of them still drawn, so it survives renaming, and deleting some of them.
    A grouped graph lists other things than the same graph not grouped, so a label counts
    only for the ``grouping`` it was typed for, and comes back with it
    (:mod:`curvis.charts.legend_labels`)."""

    sources: tuple[str, ...]
    text: str
    spans: tuple[TextSpan, ...] = ()
    """The formatted parts of the text (curvis.charts.richtext)."""
    grouping: Grouping = Grouping.NONE

    @property
    def runs(self) -> tuple[Run, ...]:
        return runs_of(self.text, self.spans)


class AnnotationKind(StrEnum):
    """What an annotation is (SPEC.md, Graphs: annotations; since 1.7)."""

    TEXT = "text"
    ARROW = "arrow"
    LINE = "line"
    RECTANGLE = "rectangle"
    X_LINE = "x-line"
    """A line across the whole plot at a value of the X axis (upright)."""
    Y_LINE = "y-line"
    """A line across the whole plot at a value of the Y axis (level)."""
    X_BAND = "x-band"
    """A band across the whole plot, from one value of the X axis to another."""
    Y_BAND = "y-band"

    @property
    def noun(self) -> str:
        """What a sentence calls it: "arrow", "line at Y"."""
        return {
            "x-line": "line at X",
            "y-line": "line at Y",
            "x-band": "band over X",
            "y-band": "band over Y",
        }.get(self.value, self.value)

    @property
    def label(self) -> str:
        return self.noun[0].upper() + self.noun[1:]

    @property
    def across(self) -> int | None:
        """Of a line or band across the whole plot, which coordinate places it: 0 (X) or
        1 (Y). None for the others, which have a place in both directions."""
        return {"x-line": 0, "x-band": 0, "y-line": 1, "y-band": 1}.get(self.value)

    @property
    def is_band(self) -> bool:
        return self in (AnnotationKind.X_BAND, AnnotationKind.Y_BAND)

    @property
    def turned(self) -> AnnotationKind:
        """The kind on a graph with its axes swapped."""
        k = AnnotationKind
        swapped = {k.X_LINE: k.Y_LINE, k.X_BAND: k.Y_BAND}
        return {**swapped, **{b: a for a, b in swapped.items()}}.get(self, self)


class Anchor(StrEnum):
    """What an annotation stays with when the axes or the size of its graph change."""

    DATA = "data"
    """Values on the axes: it moves with them, and shows only where the axes show them."""
    PAGE = "page"
    """A place on the page: it stays put."""

    @property
    def label(self) -> str:
        return {"data": "Data", "page": "Page"}[self.value]


class TextAlign(StrEnum):
    """Which side of a text annotation is at its place: the lines of the text line up there."""

    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"

    @property
    def label(self) -> str:
        return {"left": "Left", "center": "Centered", "right": "Right"}[self.value]

    @property
    def share(self) -> float:
        """How much of a line is left of the text's place, from 0 to 1."""
        return {"left": 0.0, "center": 0.5, "right": 1.0}[self.value]


DEFAULT_ANNOTATION_WIDTH = 1.0
"""Line width of a new annotation, in points."""
MIN_ANNOTATION_WIDTH, MAX_ANNOTATION_WIDTH = 0.25, 10.0


@dataclass(frozen=True)
class AnnotationStyle:
    """How an annotation looks. Each kind uses what applies to it."""

    color: str | None = None
    """Of the text or the line, ``#rrggbb`` (None: Auto, the ink of the graph)."""
    line_width: float = DEFAULT_ANNOTATION_WIDTH
    """In points."""
    line_style: LineStyle = LineStyle.SOLID
    """A rectangle can have no outline and a band no edges (:attr:`LineStyle.NONE`)."""
    fill: str | None = None
    """Rectangles and bands: the colour inside, ``#rrggbb`` (None: a rectangle is not
    filled, a band is light grey)."""
    fill_opacity: float | None = None
    """From 0 to 1 (None: Auto, ``curvis.charts.axes.BAND_ALPHA``)."""
    text_size: float | None = None
    """In points (None: Auto, the chart text size)."""


def default_annotation_style(kind: AnnotationKind) -> AnnotationStyle:
    """The look of a new annotation: a line across the plot is dashed, so it is not taken
    for an axis or data, and a band has no edges."""
    if kind.is_band:
        return AnnotationStyle(line_style=LineStyle.NONE)
    if kind.across is not None:
        return AnnotationStyle(line_style=LineStyle.DASH)
    return AnnotationStyle()


VALUE_MARK = "\ufffc"
"""The character that stands for an anchored value in the text of an annotation."""


@dataclass(frozen=True)
class Annotation:
    """A text, arrow, line or rectangle drawn over a graph, or a line or band across it.

    ``x``, ``y`` is the top of a text at the side it is aligned to (:attr:`align`), the
    start of an arrow or line, or one corner of a rectangle; ``x2``, ``y2`` is the tip of an
    arrow, the end of a line or the opposite corner of a rectangle (a text has none). They
    are in the units of the graph's axes with :attr:`Anchor.DATA` (a category axis has its
    first category at 0, the next at 1, …), or shares of the page from its top left corner
    with :attr:`Anchor.PAGE`. Where that is on the page: :mod:`curvis.charts.annotations`.

    A line or band across the plot uses one direction only (:attr:`AnnotationKind.across`):
    ``x`` (or ``y``) is the value of the line or of one edge of the band, ``x2`` (or
    ``y2``) that of the other edge. The rest stay 0, and it is always anchored to the
    data."""

    kind: AnnotationKind
    x: float
    y: float
    x2: float = 0.0
    y2: float = 0.0
    anchor: Anchor = Anchor.DATA
    text: str = ""
    spans: tuple[TextSpan, ...] = ()
    """The formatted parts of the text (curvis.charts.richtext)."""
    align: TextAlign = TextAlign.LEFT
    """Of a text. Not part of the style: matching it would move the text."""
    style: AnnotationStyle = AnnotationStyle()
    axis: YAxis = YAxis.LEFT
    """Lines and bands at Y values: the Y axis they follow (the left one on a graph without
    a right-hand axis)."""
    inserted: tuple[AnchoredValue, ...] = ()
    """The calculated values in the text, one for each :data:`VALUE_MARK` in it."""
    links: tuple[AnchoredValue | None, ...] = ()
    """Lines and bands across the plot: the calculated value each of :attr:`values` follows
    (None: a typed number), or empty when all are typed."""
    id: str = field(default_factory=new_id)

    @property
    def runs(self) -> tuple[Run, ...]:
        """The text as it is drawn: with what its anchored values show."""
        runs = runs_of(self.text, self.spans)
        if not self.inserted:
            return runs
        values = iter(self.inserted)
        filled: list[Run] = []
        for run in runs:
            first, *rest = run.text.split(VALUE_MARK)
            text = first + "".join(f"{next(values).text}{part}" for part in rest)
            filled.append(replace(run, text=text))
        return merge(filled)

    @property
    def shown_text(self) -> str:
        """:attr:`text` with what its anchored values show."""
        return plain_text(self.runs) if self.inserted else self.text

    @property
    def refs(self) -> tuple[ValueRef, ...]:
        """The calculated values it uses."""
        return tuple(v.ref for v in (*self.inserted, *self.links) if v is not None)

    @property
    def linked(self) -> bool:
        """True if a value that places it is calculated."""
        return any(link is not None for link in self.links)

    @property
    def lost(self) -> bool:
        """True if a value that places it is not available, so it has no place."""
        return any(link is not None and not link.shown for link in self.links)

    def link(self, index: int) -> AnchoredValue | None:
        """What the value ``index`` of :attr:`values` follows."""
        return self.links[index] if self.links else None

    def with_link(self, index: int, link: AnchoredValue | None) -> Annotation:
        """A copy whose value ``index`` follows ``link`` (None: it is a typed number)."""
        links = [self.link(i) for i in range(len(self.values))]
        links[index] = link
        return replace(self, links=tuple(links) if any(links) else ())

    def looked_up(self, found: LookedUp) -> Annotation:
        """A copy with the anchored values as they are now."""
        if not self.refs:
            return self
        inserted = tuple(found.update(v) for v in self.inserted)
        links = [None if v is None else found.update(v) for v in self.links]
        values = list(self.values)
        for i, link in enumerate(links):
            now = found.values.get(link.ref) if link is not None else None
            if link is None or now is None:
                continue
            if math.isfinite(now.value):
                values[i] = now.value
            else:
                links[i] = replace(link, shown="")  # an axis has no place for it
        return replace(self.with_values(values), inserted=inserted, links=tuple(links))

    @property
    def points(self) -> tuple[tuple[float, float], ...]:
        """The points that place it: one for a text or a line across the plot, two for the
        others."""
        if self.kind in (AnnotationKind.TEXT, AnnotationKind.X_LINE, AnnotationKind.Y_LINE):
            return ((self.x, self.y),)
        return ((self.x, self.y), (self.x2, self.y2))

    @property
    def values(self) -> tuple[float, ...]:
        """The numbers that place it: x and y of each point, or for a line or band across
        the plot the one that counts."""
        across = self.kind.across
        if across is not None:
            return tuple(point[across] for point in self.points)
        return tuple(v for point in self.points for v in point)

    def with_values(self, values: Sequence[float]) -> Annotation:
        """A copy placed by ``values``, as :attr:`values` lists them."""
        names = {None: ("x", "y", "x2", "y2"), 0: ("x", "x2"), 1: ("y", "y2")}
        count = len(self.values)
        if len(values) != count:
            raise ValueError(f"{count} values place this annotation, not {len(values)}")
        return replace(self, **dict(zip(names[self.kind.across], values, strict=False)))  # type: ignore[arg-type]


@dataclass(frozen=True)
class ChartSpec:
    """A graph as the document stores it."""

    table_id: str
    family: ChartFamily
    variant: ChartVariant
    series: tuple[SeriesSpec, ...] = ()
    name: str = ""
    """The graph's name in the Graph panel ("" until renamed: "Bar graph 2"). Unlike
    the title, it is not drawn on the graph."""
    x_axis: AxisSpec = AxisSpec()
    y_axis: AxisSpec = AxisSpec()
    y2_axis: AxisSpec = AxisSpec()
    """The second, right-hand Y axis: drawn when a series is on it (:attr:`has_right_axis`).
    Heat maps: the colour range, and the axis of the colour bar."""
    title: str = ""
    aspect_ratio: str = DEFAULT_ASPECT
    custom_size: tuple[float, float] | None = None
    """(width, height) in cm, for ``aspect_ratio == "custom"``."""
    palette: ColorScheme = CURVIS
    """The graph's own copy of its colours: page, ink and the colours new series get."""
    font: str = DEFAULT_FONT
    """Id of the chart font (curvis.charts.fonts.FONTS)."""
    text_size: float = DEFAULT_TEXT_SIZE
    overlays: tuple[FitOverlay, ...] = ()
    show_legend: bool = True
    legend_position: LegendPosition = LegendPosition.OUTSIDE
    """Where the legend goes (when the graph shows one)."""
    legend_labels: tuple[LegendLabel, ...] = ()
    """Names typed for entries of the legend."""
    analysis_id: str | None = None
    """The analysis the graph draws: the two-way ANOVA of an interaction graph (its series
    are the category groups of the table: one line per level of the second factor), or
    the curve fit of a residual plot (its series are the fit's series)."""
    show_bands: bool = True
    """Survival graphs: draw the 95% confidence band of each curve."""
    grouping: Grouping = Grouping.NONE
    """Bar-family graphs of category groups (:data:`GROUPABLE_VARIANTS`): their clusters."""
    show_points: bool = False
    """Bars (stacked ones too), boxes and violins: also draw each value as a symbol."""
    violin_trim: bool = True
    """Violins end at the smallest and largest value (False: 3 bandwidths further)."""
    bins: HistogramBins = HistogramBins()
    """Histograms: how the bins are chosen."""
    histogram_percent: bool = False
    """Histograms: each bin as a percentage of the series' values in the bins."""
    cumulative: bool = False
    """Histograms: each bin with all the bins below it."""
    stacked_percent: bool = False
    """Stacked bars: each bar as 100%."""
    show_mean: bool = False
    """Before-after graphs: also draw the mean of the complete rows, with error bars."""
    replicate_points: bool = False
    """Scatter and line graphs: every replicate as a symbol instead of the mean (a line
    still goes through the means)."""
    survival_percent: bool = False
    """Survival graphs: from 0 to 100% instead of 0 to 1."""
    heat_map: HeatMapSpec = HeatMapSpec()
    """Heat maps: their cells and colours."""
    comparisons: Comparisons | None = None
    """Bar-family graphs: the comparisons drawn as brackets between the groups. Survival
    graphs: the comparison of the curves whose P value is drawn in a corner (its label
    and "ns" do not apply)."""
    title_spans: tuple[TextSpan, ...] = ()
    """The formatted parts of the title (curvis.charts.richtext)."""
    text_styles: TextStyles = TextStyles()
    frame: Frame = Frame.OPEN
    tick_direction: TickDirection = TickDirection.OUT
    """The size, bold and italic of the title, axis titles, tick labels and legend."""
    axis_width: float | None = None
    """Width in points of the axis lines, the Box frame and the ticks (None: Auto,
    :data:`DEFAULT_AXIS_WIDTH_PT`)."""
    tick_length: float | None = None
    """Length in points of the major ticks (None: Auto, :data:`DEFAULT_TICK_LENGTH_PT`);
    minor ticks are :data:`MINOR_TICK_SHARE` of it."""
    annotations: tuple[Annotation, ...] = ()
    """Texts, arrows, lines and rectangles over the graph, the last on top."""
    id: str = field(default_factory=new_id)

    def __post_init__(self) -> None:
        problem = spec_problem(self)
        if problem is not None:
            raise ValueError(problem)

    @property
    def page_size_cm(self) -> tuple[float, float]:
        """(width, height) of the graph's page in cm: what an export measures."""
        if self.aspect_ratio == CUSTOM_ASPECT and self.custom_size is not None:
            return self.custom_size
        return ASPECT_PRESETS[self.aspect_ratio]

    @property
    def aspect(self) -> float:
        """Width divided by height."""
        width, height = self.page_size_cm
        return width / height

    @property
    def title_runs(self) -> tuple[Run, ...]:
        return runs_of(self.title, self.title_spans)

    @property
    def axis_width_pt(self) -> float:
        """The width of the axis lines, the frame and the ticks in points."""
        return DEFAULT_AXIS_WIDTH_PT if self.axis_width is None else self.axis_width

    @property
    def tick_length_pt(self) -> float:
        """The length of the major ticks in points."""
        return DEFAULT_TICK_LENGTH_PT if self.tick_length is None else self.tick_length

    @property
    def minor_tick_length_pt(self) -> float:
        return self.tick_length_pt * MINOR_TICK_SHARE

    def text_pt(self, element: TextElement) -> float:
        """The size of ``element``'s text in points (its own, or Auto's)."""
        size = self.text_styles.of(element).size
        if size is not None:
            return size
        return self.text_size * TITLE_SCALE if element is TextElement.TITLE else self.text_size

    @property
    def title_pt(self) -> float:
        return self.text_pt(TextElement.TITLE)

    @property
    def axis_title_pt(self) -> float:
        return self.text_pt(TextElement.AXIS_TITLES)

    @property
    def tick_pt(self) -> float:
        return self.text_pt(TextElement.TICK_LABELS)

    @property
    def legend_pt(self) -> float:
        return self.text_pt(TextElement.LEGEND)

    @property
    def shown_variant(self) -> ChartVariant:
        """The type to name the graph by. A scatter and a line graph differ only in the
        format of their series: it is a line graph while a series has a line."""
        if self.variant not in POINT_VARIANTS or not self.series:
            return self.variant
        lines = any(s.line_style is not LineStyle.NONE for s in self.series)
        return ChartVariant.LINE if lines else ChartVariant.SCATTER

    @property
    def has_right_axis(self) -> bool:
        """Whether the graph draws a second Y axis: an XY graph with a series on it, shown
        or hidden, or a heat map with its colour bar (its "legend")."""
        if self.family is ChartFamily.HEAT_MAP:
            return self.show_legend
        return self.variant in SECOND_AXIS_VARIANTS and any(
            s.axis is YAxis.RIGHT for s in self.series
        )

    def on_right(self, style: SeriesSpec) -> bool:
        """Whether the series ``style`` is drawn on the right-hand Y axis."""
        return self.variant in SECOND_AXIS_VARIANTS and style.axis is YAxis.RIGHT

    def y_axis_of(self, style: SeriesSpec | None) -> AxisSpec:
        """The Y axis the series ``style`` is drawn on."""
        return self.y2_axis if style is not None and self.on_right(style) else self.y_axis

    def series_for(self, source: str) -> SeriesSpec | None:
        return next((s for s in self.series if s.source == source), None)

    def annotation(self, annotation_id: str) -> Annotation | None:
        return next((a for a in self.annotations if a.id == annotation_id), None)

    def with_annotation(self, annotation: Annotation) -> ChartSpec:
        """A copy with ``annotation`` in place of the one with its id, or added on top."""
        if self.annotation(annotation.id) is None:
            return replace(self, annotations=(*self.annotations, annotation))
        return replace(
            self,
            annotations=tuple(annotation if a.id == annotation.id else a for a in self.annotations),
        )

    @property
    def value_refs(self) -> tuple[ValueRef, ...]:
        """The calculated values its annotations use, each once."""
        return tuple(dict.fromkeys(ref for a in self.annotations for ref in a.refs))

    def looked_up(self, found: LookedUp | None) -> ChartSpec:
        """A copy whose anchored values are as they are now."""
        if found is None or not self.value_refs:
            return self
        return replace(self, annotations=tuple(a.looked_up(found) for a in self.annotations))

    def without_annotation(self, annotation_id: str) -> ChartSpec:
        """A copy without the annotation ``annotation_id``."""
        return replace(
            self, annotations=tuple(a for a in self.annotations if a.id != annotation_id)
        )

    def with_series_visible(self, source: str, visible: bool) -> ChartSpec:
        """A copy with the series ``source`` shown or hidden; KeyError if it has none."""
        if self.series_for(source) is None:
            raise KeyError(source)
        series = tuple(
            replace(s, visible=visible) if s.source == source else s for s in self.series
        )
        return replace(self, series=series)

    def with_overlay(self, overlay: FitOverlay) -> ChartSpec:
        """A copy that also draws ``overlay`` (unchanged if it does already)."""
        if any(o.analysis_id == overlay.analysis_id for o in self.overlays):
            return self
        return replace(self, overlays=(*self.overlays, overlay))


def _fill_problem(fill: AreaFill, y_axis: AxisSpec) -> str | None:
    for color in (fill.color, fill.below_color):
        if color is not None and not _HEX_COLOR.match(color):
            return f"fill colour {color!r} is not #rrggbb"
    for opacity in (fill.opacity, fill.below_opacity):
        if opacity is not None and not (math.isfinite(opacity) and 0 <= opacity <= 1):
            return "fill opacity must be from 0 to 1"
    if not math.isfinite(fill.baseline):
        return "a fill baseline must be a number"
    if fill.on and y_axis.scale is Scale.LOG and fill.baseline <= 0:
        return "a fill baseline must be above 0 on a log Y axis"
    return None


def annotation_style_problem(kind: AnnotationKind, style: AnnotationStyle) -> str | None:
    """Why an annotation of ``kind`` cannot have ``style``, or None."""
    for color in (style.color, style.fill):
        if color is not None and not _HEX_COLOR.match(color):
            return f"annotation colour {color!r} is not #rrggbb"
    width = style.line_width
    if not (math.isfinite(width) and MIN_ANNOTATION_WIDTH <= width <= MAX_ANNOTATION_WIDTH):
        return (
            f"an annotation's line width is {MIN_ANNOTATION_WIDTH:g} to {MAX_ANNOTATION_WIDTH:g} pt"
        )
    opacity = style.fill_opacity
    if opacity is not None and not (math.isfinite(opacity) and 0 <= opacity <= 1):
        return "an annotation's fill opacity must be from 0 to 1"
    size = style.text_size
    if size is not None and not (math.isfinite(size) and MIN_TEXT_SIZE <= size <= MAX_TEXT_SIZE):
        return f"an annotation's text size is {MIN_TEXT_SIZE:g} to {MAX_TEXT_SIZE:g} pt"
    if style.line_style is not LineStyle.NONE or kind.is_band:
        return None
    if kind is not AnnotationKind.RECTANGLE:
        return "only a rectangle or a band can have no line"
    if style.fill is None:
        return "a rectangle needs a line or a fill"
    return None


def annotation_problem(annotation: Annotation) -> str | None:
    """Why ``annotation`` is not valid, or None."""
    if not all(math.isfinite(v) for point in annotation.points for v in point):
        return "an annotation's place must be numbers"
    if annotation.kind is AnnotationKind.TEXT and not annotation.text.strip():
        return "a text annotation needs a text"
    if annotation.kind.across is not None and annotation.anchor is not Anchor.DATA:
        return "a line or band across the plot is anchored to the data"
    # Calculated edges can become equal; the band then shows nothing until they differ.
    if annotation.kind.is_band and not annotation.linked and len(set(annotation.values)) < 2:
        return "a band needs two different values"
    if annotation.text.count(VALUE_MARK) != len(annotation.inserted):
        return "a text must have a place for each of its calculated values"
    if annotation.links and (
        annotation.kind.across is None or len(annotation.links) != len(annotation.values)
    ):
        return "only the values of a line or band across the plot can be calculated"
    for value in (*annotation.inserted, *annotation.links):
        problem = format_problem(value.format) if value is not None else None
        if problem is not None:
            return problem
    problem = spans_problem(annotation.text, annotation.spans)
    return problem or annotation_style_problem(annotation.kind, annotation.style)


def assigned_y_axis(style: SeriesSpec, left: AxisSpec, right: AxisSpec) -> AxisSpec:
    """Which of the Y axes ``left`` and ``right`` the series ``style`` is assigned to,
    whether or not the graph's type draws the right one."""
    return right if style.axis is YAxis.RIGHT else left


def fill_fits(style: SeriesSpec, left: AxisSpec, right: AxisSpec) -> bool:
    """Whether the series' fill can be drawn on its Y axis: a log one needs a baseline
    above 0."""
    axis = assigned_y_axis(style, left, right)
    return axis.scale is not Scale.LOG or not style.fill.on or style.fill.baseline > 0


def spec_problem(spec: ChartSpec) -> str | None:
    """Why ``spec`` is not a valid chart spec, or None."""
    if spec.variant.family is not spec.family:
        return f"variant {spec.variant} does not belong to family {spec.family}"
    if (spec.variant in ANALYSIS_VARIANTS) != (spec.analysis_id is not None):
        if spec.variant is ChartVariant.RESIDUALS:
            return "a residual plot names the curve fit it draws"
        if spec.family is ChartFamily.HEAT_MAP:
            return "a correlation matrix, and no other heat map, names the correlation it draws"
        return "an interaction graph, and only one, names the two-way ANOVA it draws"
    if spec.variant is ChartVariant.RESIDUALS and spec.y_axis.scale is not Scale.LINEAR:
        return "a residual plot's Y axis is linear"
    problem = _heat_map_problem(spec)
    if problem is not None:
        return problem
    if spec.variant is ChartVariant.STACKED_BAR and spec.grouping is Grouping.NONE:
        return "a stacked bar needs a cluster for each bar"
    sources = [s.source for s in spec.series]
    if len(set(sources)) != len(sources):
        return "a series is listed twice"
    for s in spec.series:
        if not _HEX_COLOR.match(s.color):
            return f"series colour {s.color!r} is not #rrggbb"
        if not (_positive(s.size) and _positive(s.line_width, zero=True)):
            return "symbol size and line width must be positive numbers"
        if s.error_bars is ErrorBars.ERROR_COLUMN and s.error_column is None:
            return "error bars from an Error column need the column"
        e = s.error_style
        if e.color is not None and not _HEX_COLOR.match(e.color):
            return f"error bar colour {e.color!r} is not #rrggbb"
        if e.line_width is not None and not _positive(e.line_width):
            return "error bar line width must be a positive number"
        if e.cap_width is not None and not _positive(e.cap_width, zero=True):
            return "error bar cap width must be 0 or more"
        if e.opacity is not None and not (math.isfinite(e.opacity) and 0 <= e.opacity <= 1):
            return "error band opacity must be from 0 to 1"
        # Of the axis it is assigned to, also on a graph type with one Y axis (which draws
        # no fills): the graph can become an XY graph again.
        problem = _fill_problem(s.fill, assigned_y_axis(s, spec.y_axis, spec.y2_axis))
        if problem is not None:
            return problem
    problem = spans_problem(spec.title, spec.title_spans)
    if problem is not None:
        return problem
    for label in spec.legend_labels:
        if not label.sources or not label.text.strip():
            return "a legend label needs a series and a text"
        problem = spans_problem(label.text, label.spans)
        if problem is not None:
            return problem
    if len({a.id for a in spec.annotations}) != len(spec.annotations):
        return "an annotation is listed twice"
    for annotation in spec.annotations:
        problem = annotation_problem(annotation)
        if problem is not None:
            return problem
    for axis in (spec.x_axis, spec.y_axis, spec.y2_axis):
        problem = spans_problem(axis.title, axis.title_spans) or axis_ticks_problem(axis)
        if problem is not None:
            return problem
        for limit in (axis.minimum, axis.maximum):
            if limit is not None and not math.isfinite(limit):
                return "axis limits must be finite"
        if axis.minimum is not None and axis.maximum is not None:
            if axis.minimum >= axis.maximum:
                return "an axis minimum must be below its maximum"
            if axis.scale is Scale.LOG and axis.minimum <= 0:
                return "a log axis must start above 0"
    if spec.aspect_ratio == CUSTOM_ASPECT:
        size = spec.custom_size
        if size is None or not (_positive(size[0]) and _positive(size[1])):
            return "a custom size needs a positive width and height"
    elif spec.aspect_ratio not in ASPECT_PRESETS:
        return f"unknown aspect ratio {spec.aspect_ratio!r}"
    if not (MIN_TEXT_SIZE <= spec.text_size <= MAX_TEXT_SIZE):
        return f"text size must be from {MIN_TEXT_SIZE:g} to {MAX_TEXT_SIZE:g} points"
    for element in TextElement:
        element_size = spec.text_styles.of(element).size
        if element_size is not None and not (MIN_TEXT_SIZE <= element_size <= MAX_TEXT_SIZE):
            return f"text size must be from {MIN_TEXT_SIZE:g} to {MAX_TEXT_SIZE:g} points"
    if spec.font not in FONTS:
        return f"unknown chart font {spec.font!r}"
    problem = palette_problem(spec.palette)
    if problem is not None:
        return problem
    bins = spec.bins
    if not 1 <= bins.count <= MAX_BINS:
        return f"a histogram has 1 to {MAX_BINS} bins"
    if not (_positive(bins.width) and math.isfinite(bins.start)):
        return "a bin width must be a positive number and its start a number"
    overlays = [o.analysis_id for o in spec.overlays]
    if len(set(overlays)) != len(overlays):
        return "a fit is overlaid twice"
    if spec.comparisons is not None and spec.family not in (ChartFamily.BAR, ChartFamily.SURVIVAL):
        return "only bar-family and survival graphs show comparisons"
    return axis_lines_problem(spec.axis_width, spec.tick_length)


def _heat_map_problem(spec: ChartSpec) -> str | None:
    heat = spec.heat_map
    if heat.color_scale not in SCALES:
        return f"unknown colour scale {heat.color_scale!r}"
    if not math.isfinite(heat.middle):
        return "the middle of a colour scale must be a number"
    if spec.family is not ChartFamily.HEAT_MAP:
        return None
    if spec.y2_axis.scale is not Scale.LINEAR or spec.y2_axis.has_break:
        return "a colour bar is linear, without a break"
    if spec.variant is ChartVariant.CORRELATION_MATRIX and heat.scaling is not Scaling.NONE:
        return "a correlation matrix shows its correlations, not z-scores"
    return None


DEFAULT_AXIS_WIDTH_PT = 0.75
MIN_AXIS_WIDTH_PT = 0.25
MAX_AXIS_WIDTH_PT = 5.0
DEFAULT_TICK_LENGTH_PT = 3.75
MAX_TICK_LENGTH_PT = 20.0
MINOR_TICK_SHARE = 2 / 3
"""Minor ticks are this share of the length of the major ones."""


def axis_lines_problem(width: float | None, tick_length: float | None) -> str | None:
    """Why an axis line width or tick length is not valid, or None (None is Auto)."""
    if width is not None and not (
        math.isfinite(width) and MIN_AXIS_WIDTH_PT <= width <= MAX_AXIS_WIDTH_PT
    ):
        return f"the axis line width is {MIN_AXIS_WIDTH_PT:g} to {MAX_AXIS_WIDTH_PT:g} pt"
    if tick_length is not None and not (
        math.isfinite(tick_length) and 0 <= tick_length <= MAX_TICK_LENGTH_PT
    ):
        return f"the tick length is 0 to {MAX_TICK_LENGTH_PT:g} pt"
    return None


def axis_ticks_problem(axis: AxisSpec) -> str | None:
    """Why the tick options of ``axis`` are not valid, or None (the number of ticks a
    step gives depends on the range: curvis.charts.axes checks it)."""
    step = axis.major_step
    if step is not None:
        if not _positive(step):
            return "a tick step must be a positive number"
        if axis.scale is Scale.LOG and step != int(step):
            return "a log axis has major ticks every whole number of decades"
    minor = axis.minor_ticks
    if minor is not None and not 0 <= minor <= MAX_MINOR_TICKS:
        return f"an axis has 0 to {MAX_MINOR_TICKS} minor ticks between major ones"
    if axis.scale is Scale.LOG and minor not in (None, 0):
        return "a log axis has its minor ticks on (Auto) or off"
    if axis.number_format is NumberFormat.POWERS and axis.scale is not Scale.LOG:
        return "powers of ten are for log axes"
    if not 0 <= axis.decimals <= MAX_DECIMALS:
        return f"tick labels have 0 to {MAX_DECIMALS} decimals"
    if len(axis.prefix) > MAX_AFFIX or len(axis.suffix) > MAX_AFFIX:
        return f"a prefix or suffix has at most {MAX_AFFIX} characters"
    return axis_break_problem(axis)


MIN_BREAK_SHARE = 0.1
MAX_BREAK_SHARE = 0.9


def axis_break_problem(axis: AxisSpec) -> str | None:
    """Why the break of ``axis`` is not valid, or None (whether it lies inside the axis
    range depends on the data: curvis.charts.axes leaves out a break that does not)."""
    if (axis.break_from is None) != (axis.break_to is None):
        return "a break needs both a from and a to value"
    if not axis.has_break:
        return None
    assert axis.break_from is not None and axis.break_to is not None
    if not (math.isfinite(axis.break_from) and math.isfinite(axis.break_to)):
        return "a break must be from one number to another"
    if axis.break_from >= axis.break_to:
        return "a break's from value must be below its to value"
    if axis.scale is Scale.LOG:
        return "a log axis cannot have a break"
    share = axis.break_share
    if share is not None and not MIN_BREAK_SHARE <= share <= MAX_BREAK_SHARE:
        return "the part below a break gets 10% to 90% of the axis"
    if axis.minimum is not None and axis.break_from <= axis.minimum:
        return "a break must be above the start of its axis"
    if axis.maximum is not None and axis.break_to >= axis.maximum:
        return "a break must be below the end of its axis"
    return None


def _positive(value: float, zero: bool = False) -> bool:
    return math.isfinite(value) and (value >= 0 if zero else value > 0)


# --- JSON --------------------------------------------------------------------------------


VALUE_OPTIONS = (
    "histogram_percent",
    "cumulative",
    "stacked_percent",
    "show_mean",
    "replicate_points",
    "survival_percent",
)
"""The options of step 11.2c (since format 39): what the values of a graph type show."""


def spec_to_json(spec: ChartSpec) -> dict[str, Any]:
    """The spec as a JSON object (for ``project.json``)."""
    return {
        "id": spec.id,
        "table_id": spec.table_id,
        "family": spec.family.value,
        "variant": spec.variant.value,
        "series": [_series_to_json(s) for s in spec.series],
        "x_axis": _axis_to_json(spec.x_axis),
        "y_axis": _axis_to_json(spec.y_axis),
        "y2_axis": _axis_to_json(spec.y2_axis),
        "name": spec.name,
        "title": spec.title,
        "title_spans": spans_to_json(spec.title_spans),
        "aspect_ratio": spec.aspect_ratio,
        "custom_size": None if spec.custom_size is None else list(spec.custom_size),
        "comparisons": _comparisons_to_json(spec.comparisons),
        "palette": palette_to_json(spec.palette),
        "font": spec.font,
        "text_size": spec.text_size,
        "text_styles": {e.value: _text_style_to_json(spec.text_styles.of(e)) for e in TextElement},
        "frame": spec.frame.value,
        "tick_direction": spec.tick_direction.value,
        "axis_width": spec.axis_width,
        "tick_length": spec.tick_length,
        "overlays": [
            {"analysis_id": o.analysis_id, "show_band": o.show_band} for o in spec.overlays
        ],
        "show_legend": spec.show_legend,
        "legend_position": spec.legend_position.value,
        "legend_labels": [
            {
                "sources": list(label.sources),
                "text": label.text,
                "spans": spans_to_json(label.spans),
                "grouping": label.grouping.value,
            }
            for label in spec.legend_labels
        ],
        "annotations": [annotation_to_json(a) for a in spec.annotations],
        "analysis_id": spec.analysis_id,
        "show_bands": spec.show_bands,
        "grouping": spec.grouping.value,
        "show_points": spec.show_points,
        "violin_trim": spec.violin_trim,
        **{name: getattr(spec, name) for name in VALUE_OPTIONS},
        "bins": {
            "mode": spec.bins.mode.value,
            "count": spec.bins.count,
            "width": spec.bins.width,
            "start": spec.bins.start,
        },
        "heat_map": heat_map_to_json(spec.heat_map),
    }


def heat_map_to_json(heat: HeatMapSpec) -> dict[str, Any]:
    return {
        "row_names": heat.row_names,
        "every_replicate": heat.every_replicate,
        "scaling": heat.scaling.value,
        "color_scale": heat.color_scale,
        "reverse_colors": heat.reverse_colors,
        "middle": heat.middle,
        "show_values": heat.show_values,
    }


def heat_map_from_json(data: Any) -> HeatMapSpec:
    obj = _obj(data, "heat_map")
    new = HeatMapSpec()
    return HeatMapSpec(
        row_names=_optional_str(obj.get("row_names"), "heat_map row_names"),
        every_replicate=_bool(obj.get("every_replicate", False), "heat_map every_replicate"),
        scaling=_enum(Scaling, obj.get("scaling", new.scaling), "heat_map scaling"),
        color_scale=_str(obj.get("color_scale", new.color_scale), "heat_map color_scale"),
        reverse_colors=_bool(obj.get("reverse_colors", False), "heat_map reverse_colors"),
        middle=_num(obj.get("middle", new.middle), "heat_map middle"),
        show_values=_bool(obj.get("show_values", False), "heat_map show_values"),
    )


def annotation_style_to_json(style: AnnotationStyle) -> dict[str, Any]:
    return {
        "color": style.color,
        "line_width": style.line_width,
        "line_style": style.line_style.value,
        "fill": style.fill,
        "fill_opacity": style.fill_opacity,
        "text_size": style.text_size,
    }


def annotation_style_from_json(data: Any) -> AnnotationStyle:
    obj = _obj(data, "annotation style")
    default = AnnotationStyle()
    return AnnotationStyle(
        color=_optional_str(obj.get("color"), "annotation color"),
        line_width=_num(obj.get("line_width", default.line_width), "annotation line_width"),
        line_style=_enum(
            LineStyle, obj.get("line_style", default.line_style), "annotation line_style"
        ),
        fill=_optional_str(obj.get("fill"), "annotation fill"),
        fill_opacity=_optional_num(obj.get("fill_opacity"), "annotation fill_opacity"),
        text_size=_optional_num(obj.get("text_size"), "annotation text_size"),
    )


def annotation_to_json(a: Annotation) -> dict[str, Any]:
    return {
        "id": a.id,
        "kind": a.kind.value,
        "anchor": a.anchor.value,
        "points": [list(p) for p in a.points]
        if a.kind.across is None
        else [[value] for value in a.values],
        "text": a.text,
        "spans": spans_to_json(a.spans),
        "align": a.align.value,
        "style": annotation_style_to_json(a.style),
        "axis": a.axis.value,
        "inserted": [value_to_json(v) for v in a.inserted],
        "links": [None if v is None else value_to_json(v) for v in a.links],
    }


def annotation_from_json(data: Any) -> Annotation:
    obj = _obj(data, "annotation")
    kind = _enum(AnnotationKind, obj.get("kind"), "annotation kind")
    points = [_list(p, "annotation point") for p in _list(obj.get("points"), "annotation points")]
    blank = Annotation(kind, 0.0, 0.0)
    size = 2 if kind.across is None else 1
    if len(points) != len(blank.points) or any(len(p) != size for p in points):
        raise ValueError(
            "a text annotation has one point [x, y] and the others two; a line across the "
            "plot has one point [value] and a band two"
        )
    placed = blank.with_values([_num(v, "annotation point") for p in points for v in p])
    return replace(
        placed,
        anchor=_enum(Anchor, obj.get("anchor", Anchor.DATA), "annotation anchor"),
        text=_str(obj.get("text", ""), "annotation text"),
        spans=spans_from_json(obj.get("spans", []), "annotation spans"),
        align=_enum(TextAlign, obj.get("align", TextAlign.LEFT), "annotation align"),
        style=annotation_style_from_json(obj.get("style", {})),
        axis=_enum(YAxis, obj.get("axis", YAxis.LEFT), "annotation axis"),
        inserted=tuple(value_from_json(v) for v in _list(obj.get("inserted", []), "inserted")),
        links=tuple(
            None if v is None else value_from_json(v)
            for v in _list(obj.get("links", []), "annotation links")
        ),
        id=_str(obj.get("id"), "annotation id"),
    )


def spans_to_json(spans: tuple[TextSpan, ...]) -> list[dict[str, Any]]:
    return [
        {
            "start": s.start,
            "end": s.end,
            "bold": s.bold,
            "italic": s.italic,
            "script": s.script.value,
        }
        for s in spans
    ]


def spans_from_json(data: Any, where: str) -> tuple[TextSpan, ...]:
    spans: list[TextSpan] = []
    for item in _list(data, where):
        obj = _obj(item, where)
        spans.append(
            TextSpan(
                _int(obj.get("start"), f"{where} start"),
                _int(obj.get("end"), f"{where} end"),
                _bool(obj.get("bold", False), f"{where} bold"),
                _bool(obj.get("italic", False), f"{where} italic"),
                _enum(Script, obj.get("script", Script.NORMAL), f"{where} script"),
            )
        )
    return tuple(spans)


def _text_style_to_json(style: TextStyle) -> dict[str, Any]:
    return {"size": style.size, "bold": style.bold, "italic": style.italic}


def _text_styles_from_json(data: Any) -> TextStyles:
    obj = _obj(data, "text_styles")
    styles = TextStyles()
    for element in TextElement:
        if element.value not in obj:
            continue
        item = _obj(obj[element.value], f"text_styles {element.value}")
        size = item.get("size")
        styles = styles.with_style(
            element,
            TextStyle(
                None if size is None else _num(size, f"{element.value} size"),
                _bool(item.get("bold", False), f"{element.value} bold"),
                _bool(item.get("italic", False), f"{element.value} italic"),
            ),
        )
    return styles


def palette_to_json(palette: ColorScheme) -> dict[str, Any]:
    return {
        "id": palette.id,
        "name": palette.name,
        "page": palette.page,
        "ink": palette.ink,
        "series": list(palette.series),
    }


def palette_from_json(data: Any) -> ColorScheme:
    """A palette from a JSON object. Raises ``ValueError`` saying what is wrong."""
    obj = _obj(data, "palette")
    palette = ColorScheme(
        _str(obj.get("id", "custom"), "palette id"),
        _str(obj.get("name", ""), "palette name"),
        page=_str(obj.get("page"), "palette page"),
        ink=_str(obj.get("ink"), "palette ink"),
        series=tuple(_str(c, "palette colour") for c in _list(obj.get("series"), "series")),
    )
    problem = palette_problem(palette)
    if problem is not None:
        raise ValueError(problem)
    return palette


def _series_to_json(s: SeriesSpec) -> dict[str, Any]:
    return {
        "source": s.source,
        "color": s.color,
        "symbol": s.symbol.value,
        "size": s.size,
        "line_style": s.line_style.value,
        "line_width": s.line_width,
        "error_bars": s.error_bars.value,
        "error_column": s.error_column,
        "error_style": {
            "direction": s.error_style.direction.value,
            "line_width": s.error_style.line_width,
            "color": s.error_style.color,
            "cap_width": s.error_style.cap_width,
            "show_as": s.error_style.show_as.value,
            "opacity": s.error_style.opacity,
        },
        "fill": {
            "on": s.fill.on,
            "baseline": s.fill.baseline,
            "color": s.fill.color,
            "below_color": s.fill.below_color,
            "opacity": s.fill.opacity,
            "below_opacity": s.fill.below_opacity,
        },
        "visible": s.visible,
        "in_legend": s.in_legend,
        "axis": s.axis.value,
    }


def _comparisons_to_json(comparisons: Comparisons | None) -> dict[str, Any] | None:
    if comparisons is None:
        return None
    return {
        "analysis_id": comparisons.analysis_id,
        "label": comparisons.label.value,
        "show_ns": comparisons.show_ns,
    }


def _comparisons_from_json(data: Any) -> Comparisons | None:
    if data is None:
        return None
    obj = _obj(data, "comparisons")
    return Comparisons(
        _str(obj.get("analysis_id"), "comparisons analysis_id"),
        _enum(PLabel, obj.get("label", PLabel.STARS), "comparisons label"),
        _bool(obj.get("show_ns", False), "comparisons show_ns"),
    )


def _axis_to_json(axis: AxisSpec) -> dict[str, Any]:
    return {
        "title": axis.title,
        "title_spans": spans_to_json(axis.title_spans),
        "minimum": axis.minimum,
        "maximum": axis.maximum,
        "show_labels": axis.show_labels,
        "scale": axis.scale.value,
        "label_angle": axis.label_angle.value,
        "major_step": axis.major_step,
        "minor_ticks": axis.minor_ticks,
        "number_format": axis.number_format.value,
        "decimals": axis.decimals,
        "separator": axis.separator.value,
        "prefix": axis.prefix,
        "suffix": axis.suffix,
        "gridlines": axis.gridlines.value,
        "reversed": axis.reversed,
        "break_from": axis.break_from,
        "break_to": axis.break_to,
        "break_share": axis.break_share,
    }


def spec_from_json(data: Any) -> ChartSpec:
    """A spec from a JSON object. Raises ``ValueError`` saying what is wrong.

    Missing style keys keep their defaults, so later versions can add keys; the id,
    table, family and variant are required.
    """
    obj = _obj(data, "graph")
    try:
        series = tuple(_series_from_json(s) for s in _list(obj.get("series", []), "series"))
        raw_size = obj.get("custom_size")
        custom_size: tuple[float, float] | None = None
        if raw_size is not None:
            size = _list(raw_size, "custom_size")
            if len(size) != 2:
                raise ValueError("custom_size must be [width, height]")
            custom_size = (_num(size[0], "custom_size"), _num(size[1], "custom_size"))
        family = _enum(ChartFamily, obj.get("family"), "family")
        return ChartSpec(
            id=_str(obj.get("id"), "id"),
            table_id=_str(obj.get("table_id"), "table_id"),
            family=family,
            variant=_enum(ChartVariant, obj.get("variant"), "variant"),
            series=series,
            name=_str(obj.get("name", ""), "name"),
            x_axis=_axis_from_json(obj.get("x_axis", {}), "x_axis"),
            y_axis=_axis_from_json(obj.get("y_axis", {}), "y_axis"),
            y2_axis=_axis_from_json(obj.get("y2_axis", {}), "y2_axis"),
            title=_str(obj.get("title", ""), "title"),
            title_spans=spans_from_json(obj.get("title_spans", []), "title_spans"),
            aspect_ratio=_str(obj.get("aspect_ratio", DEFAULT_ASPECT), "aspect_ratio"),
            custom_size=custom_size,
            palette=palette_from_json(obj["palette"]) if "palette" in obj else CURVIS,
            font=_str(obj.get("font", DEFAULT_FONT), "font"),
            text_size=_num(obj.get("text_size", DEFAULT_TEXT_SIZE), "text_size"),
            text_styles=_text_styles_from_json(obj.get("text_styles", {})),
            frame=_enum(Frame, obj.get("frame", Frame.OPEN), "frame"),
            tick_direction=_enum(
                TickDirection, obj.get("tick_direction", TickDirection.OUT), "tick_direction"
            ),
            axis_width=_optional_num(obj.get("axis_width"), "axis_width"),
            tick_length=_optional_num(obj.get("tick_length"), "tick_length"),
            overlays=tuple(
                FitOverlay(
                    _str(_obj(o, "overlay").get("analysis_id"), "overlay analysis_id"),
                    _bool(_obj(o, "overlay").get("show_band", False), "overlay show_band"),
                )
                for o in _list(obj.get("overlays", []), "overlays")
            ),
            show_legend=_bool(obj.get("show_legend", family is ChartFamily.XY), "show_legend"),
            legend_position=_enum(
                LegendPosition,
                obj.get("legend_position", LegendPosition.OUTSIDE),
                "legend_position",
            ),
            legend_labels=tuple(
                _legend_label_from_json(item)
                for item in _list(obj.get("legend_labels", []), "legend_labels")
            ),
            annotations=tuple(
                annotation_from_json(item)
                for item in _list(obj.get("annotations", []), "annotations")
            ),
            analysis_id=_optional_str(obj.get("analysis_id"), "analysis_id"),
            show_bands=_bool(obj.get("show_bands", True), "show_bands"),
            grouping=_enum(Grouping, obj.get("grouping", Grouping.NONE), "grouping"),
            show_points=_bool(obj.get("show_points", False), "show_points"),
            violin_trim=_bool(obj.get("violin_trim", True), "violin_trim"),
            bins=_bins_from_json(obj.get("bins", {})),
            heat_map=heat_map_from_json(obj.get("heat_map", {})),
            **{name: _bool(obj.get(name, False), name) for name in VALUE_OPTIONS},
            comparisons=_comparisons_from_json(obj.get("comparisons")),
        )
    except TypeError as exc:  # pragma: no cover - guarded by the checks above
        raise ValueError(str(exc)) from None


def _legend_label_from_json(data: Any) -> LegendLabel:
    obj = _obj(data, "legend label")
    return LegendLabel(
        sources=tuple(
            _str(s, "legend label source")
            for s in _list(obj.get("sources"), "legend label sources")
        ),
        text=_str(obj.get("text"), "legend label text"),
        spans=spans_from_json(obj.get("spans", []), "legend label spans"),
        grouping=_enum(Grouping, obj.get("grouping", Grouping.NONE), "legend label grouping"),
    )


def _bins_from_json(data: Any) -> HistogramBins:
    obj = _obj(data, "bins")
    default = HistogramBins()
    count = obj.get("count", default.count)
    if isinstance(count, bool) or not isinstance(count, int):
        raise ValueError("bins count must be a whole number")
    return HistogramBins(
        mode=_enum(BinMode, obj.get("mode", default.mode), "bins mode"),
        count=count,
        width=_num(obj.get("width", default.width), "bins width"),
        start=_num(obj.get("start", default.start), "bins start"),
    )


def _optional_str(value: Any, name: str) -> str | None:
    return None if value is None else _str(value, name)


def _optional_num(value: Any, name: str) -> float | None:
    return None if value is None else _num(value, name)


def _series_from_json(data: Any) -> SeriesSpec:
    obj = _obj(data, "series")
    default = SeriesSpec("", "#000000")
    error_column = obj.get("error_column")
    return SeriesSpec(
        source=_str(obj.get("source"), "series source"),
        color=_str(obj.get("color"), "series color"),
        symbol=_enum(Symbol, obj.get("symbol", default.symbol), "symbol"),
        size=_num(obj.get("size", default.size), "size"),
        line_style=_enum(LineStyle, obj.get("line_style", default.line_style), "line_style"),
        line_width=_num(obj.get("line_width", default.line_width), "line_width"),
        error_bars=_enum(ErrorBars, obj.get("error_bars", default.error_bars), "error_bars"),
        error_column=None if error_column is None else _str(error_column, "error_column"),
        error_style=_error_style_from_json(obj.get("error_style", {})),
        fill=_fill_from_json(obj.get("fill", {})),
        visible=_bool(obj.get("visible", True), "visible"),
        in_legend=_bool(obj.get("in_legend", True), "in_legend"),
        axis=_enum(YAxis, obj.get("axis", YAxis.LEFT), "axis"),
    )


def _error_style_from_json(data: Any) -> ErrorBarStyle:
    obj = _obj(data, "error_style")

    def optional_num(key: str) -> float | None:
        value = obj.get(key)
        return None if value is None else _num(value, f"error bar {key}")

    return ErrorBarStyle(
        direction=_enum(
            ErrorDirection, obj.get("direction", ErrorDirection.AUTO), "error bar direction"
        ),
        line_width=optional_num("line_width"),
        color=_optional_str(obj.get("color"), "error bar color"),
        cap_width=optional_num("cap_width"),
        show_as=_enum(ErrorDisplay, obj.get("show_as", ErrorDisplay.BARS), "error bars shown as"),
        opacity=optional_num("opacity"),
    )


def _fill_from_json(data: Any) -> AreaFill:
    obj = _obj(data, "fill")
    return AreaFill(
        on=_bool(obj.get("on", False), "fill on"),
        baseline=_num(obj.get("baseline", 0.0), "fill baseline"),
        color=_optional_str(obj.get("color"), "fill color"),
        below_color=_optional_str(obj.get("below_color"), "fill below_color"),
        opacity=_optional_num(obj.get("opacity"), "fill opacity"),
        below_opacity=_optional_num(obj.get("below_opacity"), "fill below_opacity"),
    )


def _axis_from_json(data: Any, where: str) -> AxisSpec:
    obj = _obj(data, where)

    def limit(key: str) -> float | None:
        value = obj.get(key)
        return None if value is None else _num(value, f"{where} {key}")

    return AxisSpec(
        title=_str(obj.get("title", ""), f"{where} title"),
        title_spans=spans_from_json(obj.get("title_spans", []), f"{where} title_spans"),
        minimum=limit("minimum"),
        maximum=limit("maximum"),
        show_labels=_bool(obj.get("show_labels", True), f"{where} show_labels"),
        scale=_enum(Scale, obj.get("scale", Scale.LINEAR), f"{where} scale"),
        label_angle=_enum(
            LabelAngle, obj.get("label_angle", LabelAngle.AUTO), f"{where} label_angle"
        ),
        major_step=limit("major_step"),
        minor_ticks=(
            None
            if obj.get("minor_ticks") is None
            else _int(obj.get("minor_ticks"), f"{where} minor_ticks")
        ),
        number_format=_enum(
            NumberFormat,
            obj.get("number_format", NumberFormat.AUTO),
            f"{where} number_format",
        ),
        decimals=_int(obj.get("decimals", 2), f"{where} decimals"),
        separator=_enum(Separator, obj.get("separator", Separator.NONE), f"{where} separator"),
        prefix=_str(obj.get("prefix", ""), f"{where} prefix"),
        suffix=_str(obj.get("suffix", ""), f"{where} suffix"),
        gridlines=_enum(Gridlines, obj.get("gridlines", Gridlines.NONE), f"{where} gridlines"),
        reversed=_bool(obj.get("reversed", False), f"{where} reversed"),
        break_from=limit("break_from"),
        break_to=limit("break_to"),
        break_share=limit("break_share"),
    )


def _obj(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be an object")
    return value


def _list(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{where} must be a list")
    return value


def _str(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{where} must be text")
    return value


def _bool(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{where} must be true or false")
    return value


def _int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{where} must be a whole number")
    return value


def _num(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{where} must be a number")
    return float(value)


def _enum[E: StrEnum](kind: type[E], value: Any, where: str) -> E:
    try:
        return kind(value)
    except ValueError:
        raise ValueError(f"{where} cannot be {value!r}") from None
