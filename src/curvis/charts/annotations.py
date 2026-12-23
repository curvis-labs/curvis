"""Where the annotations of a graph are on its page, what to draw for them, and how they
change when the user moves them (SPEC.md, Graphs: annotations).

Everything here is in **points on the page**, from its top left corner, y down. A
:class:`PageFrame` says how big the page is and where the plot is on it; with the graph's
:class:`~curvis.charts.axes.AxesLayout` it turns the coordinates of an annotation into a
place on the page (:meth:`PageFrame.to_page`) and back (:meth:`PageFrame.from_page`), on
number, log, reversed, broken and category axes alike.

Both renderers draw what :func:`drawing` gives them: filled and stroked outlines and lines
of text. An annotation anchored to the data is part of the plot: its shape is cut off at
the plot's edges and at the gap of a broken axis, and its text shows while its corner is
in the plot. One anchored to the page can be anywhere on it.

A line or band **across** the plot (:attr:`~curvis.charts.spec.AnnotationKind.across`) has a
place in one direction only and takes the whole plot in the other. Bands are drawn behind
the data, everything else over it: the renderers ask for the two apart.

No Qt and no Matplotlib, and nothing depends on the size of the text, which only a font
engine knows: the caller gives the width of a text where one is needed (:func:`text_box`).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from curvis.charts.axes import BAND_ALPHA, AxesLayout, AxisLayout
from curvis.charts.colors import ColorScheme
from curvis.charts.fonts import chart_font_info
from curvis.charts.richtext import Run, line_extent, typed_lines
from curvis.charts.spec import (
    Anchor,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    ChartSpec,
    LineStyle,
    TextAlign,
    YAxis,
    annotation_problem,
    default_annotation_style,
)

type Point = tuple[float, float]

DASHES = {LineStyle.DASH: (4.0, 2.0), LineStyle.DOT: (1.0, 2.0)}
"""Dash patterns in line widths, as the lines of a graph."""
HEAD_LENGTH_PT, HEAD_LENGTH_WIDTHS = 4.0, 3.0
"""An arrow head is this long, plus this many times the line's width."""
HEAD_HALF_WIDTH = 0.4
"""Half the width of an arrow head, as a share of its length."""
FAR = 1e4
"""How many times the length of an axis a place can be from its start: far off the page."""
DEFAULT_SIZE_PT = (60.0, 40.0)
"""How far a new line, arrow, rectangle or band reaches when it is placed with a click."""
MIN_BAND_PT = 2.0
"""A band drawn narrower than this gets the default size, and one that is moved keeps this
much in the plot."""


@dataclass(frozen=True)
class Box:
    """A rectangle on the page, in points (y down)."""

    left: float
    top: float
    right: float
    bottom: float

    @staticmethod
    def around(points: Sequence[Point]) -> Box:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return Box(min(xs), min(ys), max(xs), max(ys))

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def center(self) -> Point:
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2

    def grown(self, by: float) -> Box:
        return Box(self.left - by, self.top - by, self.right + by, self.bottom + by)

    def contains(self, point: Point, slack: float = 1e-6) -> bool:
        x, y = point
        return (
            self.left - slack <= x <= self.right + slack
            and self.top - slack <= y <= self.bottom + slack
        )


@dataclass(frozen=True)
class Outline:
    """Straight lines from point to point, filled and/or stroked."""

    points: tuple[Point, ...]
    closed: bool = False
    fill: str | None = None
    fill_alpha: float = 1.0
    color: str | None = None
    """Of the stroke (None: not stroked)."""
    width: float = 0.0
    style: LineStyle = LineStyle.SOLID
    clip: tuple[Box, ...] | None = None
    """It shows only inside these boxes, which do not overlap (None: everywhere)."""


@dataclass(frozen=True)
class TextLine:
    """A line of text at ``x`` (its left end, middle or right end, as ``align`` says), with
    its baseline at ``y``."""

    runs: tuple[Run, ...]
    x: float
    y: float
    size: float
    """In points."""
    color: str
    align: TextAlign = TextAlign.LEFT


type Drawn = Outline | TextLine


@dataclass(frozen=True)
class PageFrame:
    """The page of a graph, where its plot is on it, and what its axes show."""

    page: Point
    """Width and height."""
    plot: Box
    axes: AxesLayout
    blank: bool = False
    """A page without axes (a layout): everything on it is anchored to the page."""

    def of(self, annotation: Annotation) -> PageFrame:
        """The frame ``annotation`` sees: with the right-hand Y axis as its Y axis, for a
        line or band at Y values that follows that one."""
        y2 = self.axes.y2
        if y2 is None or annotation.axis is YAxis.LEFT or annotation.kind.across != 1:
            return self
        return replace(self, axes=replace(self.axes, y=y2, y2=None, right=frozenset()))

    # --- places --------------------------------------------------------------------------

    def to_page(self, point: Point, anchor: Anchor) -> Point:
        """Where ``point`` of an annotation is on the page. A value an axis has no place
        for goes to the nearest one it has: 0 and below on a log axis are far off its low
        end, and a value skipped by an axis break is at the nearer side of the gap."""
        x, y = point
        if anchor is Anchor.PAGE:
            return x * self.page[0], y * self.page[1]
        across, up = _share(self.axes.x, x), _share(self.axes.y, y)
        return (
            self.plot.left + across * self.plot.width,
            self.plot.bottom - up * self.plot.height,
        )

    def from_page(self, point: Point, anchor: Anchor) -> Point:
        """The coordinates of a place on the page: the inverse of :meth:`to_page`, rounded
        to about a thousandth of the axis (a value people can read)."""
        x, y = point
        if anchor is Anchor.PAGE:
            return round(x / self.page[0], 4), round(y / self.page[1], 4)
        across = (x - self.plot.left) / self.plot.width
        up = (self.plot.bottom - y) / self.plot.height
        return _value(self.axes.x, across), _value(self.axes.y, up)

    def points(self, annotation: Annotation) -> tuple[Point, ...]:
        """The points that place ``annotation``, on the page: for a line across the plot its
        two ends, for a band two opposite corners."""
        own = self.of(annotation)
        placed = tuple(own.to_page(p, annotation.anchor) for p in annotation.points)
        across = annotation.kind.across
        if across is None:
            return placed
        first, last = placed[0], placed[-1]
        if across == 0:
            return (first[0], self.plot.top), (last[0], self.plot.bottom)
        return (self.plot.left, first[1]), (self.plot.right, last[1])

    def shows(self, point: Point) -> bool:
        """True if ``point``, in data coordinates, has a place in the plot."""
        return all(
            _has_place(axis, v) for axis, v in zip((self.axes.x, self.axes.y), point, strict=True)
        ) and self.plot.contains(self.to_page(point, Anchor.DATA), slack=0.01)

    @property
    def parts(self) -> tuple[Box, ...]:
        """The plot without the gaps of its broken axes."""
        plot = self.plot
        xs = [
            (plot.left + a * plot.width, plot.left + b * plot.width) for a, b in _parts(self.axes.x)
        ]
        ys = [
            (plot.bottom - b * plot.height, plot.bottom - a * plot.height)
            for a, b in _parts(self.axes.y)
        ]
        return tuple(Box(left, top, right, bottom) for left, right in xs for top, bottom in ys)


def _share(axis: AxisLayout, value: float) -> float:
    """How far along the axis ``value`` is: 0 at its left or lower end, 1 at the other."""
    if axis.log:
        value = math.log10(value) if value > 0 else -math.inf
    if axis.warp is not None and math.isfinite(value):
        value = float(axis.warp.clamped(value))
    share = (value - axis.low) / (axis.high - axis.low)
    share = min(max(share, -FAR), FAR)
    return 1 - share if axis.reversed else share


def _value(axis: AxisLayout, share: float) -> float:
    if axis.reversed:
        share = 1 - share
    shown = axis.low + share * (axis.high - axis.low)
    warp = axis.warp
    if warp is not None:
        gap_start, gap_end = warp.gap
        if shown < (gap_start + gap_end) / 2:
            shown = min(shown, gap_start)
            part = (shown - warp.low) / (gap_start - warp.low)
            shown = warp.low + part * (warp.start - warp.low)
        else:
            shown = max(shown, gap_end)
            part = (shown - gap_end) / (warp.high - gap_end)
            shown = warp.end + part * (warp.high - warp.end)
    if axis.log:
        return float(f"{10 ** min(max(shown, -300.0), 300.0):.4g}")
    span = axis.high - axis.low
    return round(shown, 3 - math.floor(math.log10(span))) + 0.0  # + 0.0: no "-0"


def _has_place(axis: AxisLayout, value: float) -> bool:
    if axis.log:
        if value <= 0:
            return False
        value = math.log10(value)
    return axis.warp is None or axis.warp.shows(value)


def _parts(axis: AxisLayout) -> list[tuple[float, float]]:
    """The parts of the axis between its gaps, as shares of it from its left or lower end."""
    if axis.warp is None:
        return [(0.0, 1.0)]
    start, end = ((v - axis.low) / (axis.high - axis.low) for v in axis.warp.gap)
    if axis.reversed:
        start, end = 1 - end, 1 - start
    return [(0.0, start), (end, 1.0)]


# --- drawing -----------------------------------------------------------------------------


def text_lines(annotation: Annotation) -> tuple[tuple[Run, ...], ...]:
    """The lines of the text of an annotation as they are drawn."""
    return typed_lines(annotation.runs)


def _baselines(
    spec: ChartSpec, lines: Sequence[tuple[Run, ...]], size: float
) -> tuple[list[float], float]:
    """How far under the top of a text the baseline of each line is, and how high the text
    is, in points: the lines are spaced as those of a title."""
    font = chart_font_info(spec.font)
    baselines: list[float] = []
    bottom = 0.0
    for line in lines:
        above, below = line_extent(line, font.ascent_em, font.descent_em)
        if baselines:
            bottom += font.line_gap_em * size
        baselines.append(bottom + above * size)
        bottom += (above + below) * size
    return baselines, bottom


def text_size(spec: ChartSpec, style: AnnotationStyle) -> float:
    return spec.text_size if style.text_size is None else style.text_size


def drawing(spec: ChartSpec, frame: PageFrame, *, behind: bool = False) -> list[Drawn]:
    """What to draw for the annotations of ``spec``, in order (the last on top): those over
    the data, or the bands ``behind`` it."""
    drawn: list[Drawn] = []
    for annotation in spec.annotations:
        if annotation.kind.is_band is behind:
            drawn.extend(draw_one(spec, annotation, frame))
    return drawn


def across_color(palette: ColorScheme) -> str:
    """Auto for a line or band across the plot: black, or the ink of the graph on a dark
    page, where black would not show. A band's opacity makes it a light grey."""
    red, green, blue = (int(palette.page[i : i + 2], 16) for i in (1, 3, 5))
    light = 0.299 * red + 0.587 * green + 0.114 * blue >= 128
    return "#000000" if light else palette.ink


def _draw_across(spec: ChartSpec, annotation: Annotation, frame: PageFrame) -> list[Drawn]:
    """What to draw for a line or band across the plot: one piece in each part of a broken
    axis, so nothing has to be cut off, and a line on the edge of the plot keeps its
    width."""
    across = annotation.kind.across
    assert across is not None
    if annotation.lost:
        return []  # a calculated value it follows is gone: an old place would mislead
    frame = frame.of(annotation)
    style = annotation.style
    auto = across_color(spec.palette)
    color = style.color or auto
    axis = (frame.axes.x, frame.axes.y)[across]
    places = [p[across] for p in frame.points(annotation)][: len(annotation.values)]
    drawn: list[Drawn] = []
    if annotation.kind.is_band:
        low, high = min(places), max(places)
        for part in frame.parts:
            if across == 0:
                box = replace(part, left=max(part.left, low), right=min(part.right, high))
            else:
                box = replace(part, top=max(part.top, low), bottom=min(part.bottom, high))
            if box.width <= 0 or box.height <= 0:
                continue
            corners = (
                (box.left, box.top),
                (box.right, box.top),
                (box.right, box.bottom),
                (box.left, box.bottom),
            )
            alpha = BAND_ALPHA if style.fill_opacity is None else style.fill_opacity
            fill = style.fill or auto
            drawn.append(Outline(corners, closed=True, fill=fill, fill_alpha=alpha))
    if style.line_style is LineStyle.NONE:
        return drawn
    start, end = _ends(frame, across)
    pieces = sorted({(b.top, b.bottom) if across == 0 else (b.left, b.right) for b in frame.parts})
    for value, place in zip(annotation.values, places, strict=True):
        if not (_has_place(axis, value) and start - 0.01 <= place <= end + 0.01):
            continue
        for a, b in pieces:
            ends = ((place, a), (place, b)) if across == 0 else ((a, place), (b, place))
            drawn.append(Outline(ends, color=color, width=style.line_width, style=style.line_style))
    return drawn


def draw_one(spec: ChartSpec, annotation: Annotation, frame: PageFrame) -> list[Drawn]:
    """What to draw for one annotation (nothing while it is outside what the axes show)."""
    if annotation.kind.across is not None:
        return _draw_across(spec, annotation, frame)
    style = annotation.style
    color = style.color or spec.palette.ink
    on_data = annotation.anchor is Anchor.DATA
    points = frame.points(annotation)
    if annotation.kind is AnnotationKind.TEXT:
        if on_data and not frame.shows((annotation.x, annotation.y)):
            return []
        lines, size = text_lines(annotation), text_size(spec, style)
        baselines, _height = _baselines(spec, lines, size)
        (x, y), *_ = points
        return [
            TextLine(line, x, y + baseline, size, color, annotation.align)
            for line, baseline in zip(lines, baselines, strict=True)
            if line
        ]
    clip = frame.parts if on_data else None
    # What is far outside is cut off before it is drawn: a dashed line to a place a
    # thousand pages away has a million dashes.
    room = Box(0, 0, *frame.page).grown(max(frame.page))
    if annotation.kind is AnnotationKind.RECTANGLE:
        box = Box.around(points)
        left, right = (min(max(v, room.left), room.right) for v in (box.left, box.right))
        top, bottom = (min(max(v, room.top), room.bottom) for v in (box.top, box.bottom))
        corners = ((left, top), (right, top), (right, bottom), (left, bottom))
        stroked = style.line_style is not LineStyle.NONE
        return [
            Outline(
                corners,
                closed=True,
                fill=style.fill,
                fill_alpha=BAND_ALPHA if style.fill_opacity is None else style.fill_opacity,
                color=color if stroked else None,
                width=style.line_width if stroked else 0.0,
                style=style.line_style if stroked else LineStyle.SOLID,
                clip=clip,
            )
        ]
    segment = _cut(points[0], points[1], room)
    if segment is None or segment[0] == segment[1]:
        return []
    start, end = segment
    head: list[Drawn] = []
    if annotation.kind is AnnotationKind.ARROW and end == points[1]:
        end, corners3 = _head(start, end, style.line_width)
        head = [Outline(corners3, closed=True, fill=color, clip=clip)]
    line = Outline(
        (start, end), color=color, width=style.line_width, style=style.line_style, clip=clip
    )
    return [line, *head]


def _head(start: Point, tip: Point, width: float) -> tuple[Point, tuple[Point, Point, Point]]:
    """Where the line of an arrow ends (inside its head) and the corners of the head, which
    is never longer than the arrow."""
    length = math.dist(start, tip)
    ux, uy = (tip[0] - start[0]) / length, (tip[1] - start[1]) / length
    reach = min(HEAD_LENGTH_PT + HEAD_LENGTH_WIDTHS * width, length)
    half = HEAD_HALF_WIDTH * reach
    bx, by = tip[0] - reach * ux, tip[1] - reach * uy
    end = (tip[0] - 0.9 * reach * ux, tip[1] - 0.9 * reach * uy)
    return end, (tip, (bx - half * uy, by + half * ux), (bx + half * uy, by - half * ux))


def _cut(a: Point, b: Point, box: Box) -> tuple[Point, Point] | None:
    """The part of the line from ``a`` to ``b`` inside ``box`` (Liang-Barsky), or None."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for delta, room in (
        (-dx, a[0] - box.left),
        (dx, box.right - a[0]),
        (-dy, a[1] - box.top),
        (dy, box.bottom - a[1]),
    ):
        if delta == 0:
            if room < 0:
                return None
            continue
        t = room / delta
        if delta < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
    if t0 > t1:
        return None
    start = a if t0 == 0 else (a[0] + t0 * dx, a[1] + t0 * dy)
    end = b if t1 == 1 else (a[0] + t1 * dx, a[1] + t1 * dy)
    return start, end


def text_box(spec: ChartSpec, annotation: Annotation, frame: PageFrame, width: float) -> Box:
    """The room a text annotation takes on the page; ``width`` is that of its widest
    line."""
    size = text_size(spec, annotation.style)
    _lines, height = _baselines(spec, text_lines(annotation), size)
    (x, y), *_ = frame.points(annotation)
    left = x - annotation.align.share * width
    return Box(left, y, left + width, y + height)


def is_shown(spec: ChartSpec, annotation: Annotation, frame: PageFrame) -> bool:
    """False if nothing of ``annotation`` is on the page: anchored to data the axes do not
    show, or off the page."""
    drawn = draw_one(spec, annotation, frame)
    if annotation.kind.across is not None:
        return bool(drawn)
    for shape in drawn:
        if isinstance(shape, TextLine):
            return Box(0, 0, *frame.page).contains((shape.x, shape.y))
        for box in shape.clip or (Box(0, 0, *frame.page),):
            if shape.closed:
                around = Box.around(shape.points)
                if (
                    around.left <= box.right
                    and around.right >= box.left
                    and around.top <= box.bottom
                    and around.bottom >= box.top
                ):
                    return True
            elif _cut(shape.points[0], shape.points[1], box) is not None:
                return True
    return False


# --- lining up ---------------------------------------------------------------------------


class Align(StrEnum):
    """How annotations are lined up."""

    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"
    TOP = "top"
    MIDDLE = "middle"
    BOTTOM = "bottom"


def _seen(
    spec: ChartSpec, annotation: Annotation, frame: PageFrame, width: Callable[[Annotation], float]
) -> Box:
    """The room ``annotation`` takes, without what is cut off: a line drawn right across the
    plot is as long as the plot, however far it goes on."""
    if annotation.kind is AnnotationKind.TEXT:
        return text_box(spec, annotation, frame, width(annotation))
    box = Box.around(frame.points(annotation))
    room = frame.plot if annotation.anchor is Anchor.DATA else Box(0, 0, *frame.page)
    left, right = (min(max(v, room.left), room.right) for v in (box.left, box.right))
    top, bottom = (min(max(v, room.top), room.bottom) for v in (box.top, box.bottom))
    return Box(left, top, right, bottom)


def lined_up(
    spec: ChartSpec,
    annotations: Sequence[Annotation],
    frame: PageFrame,
    how: Align,
    width: Callable[[Annotation], float],
) -> tuple[Annotation, ...]:
    """``annotations`` moved to line up with each other, within the room they take together;
    a single one within the plot, or the page if it is anchored to that. Those that show
    nothing stay where they are. ``width`` gives the width of the text of an annotation."""
    shown = [a for a in annotations if is_shown(spec, a, frame)]
    boxes = {a.id: _seen(spec, a, frame, width) for a in shown}
    if len(shown) == 1:
        on_page = shown[0].anchor is Anchor.PAGE
        room = Box(0, 0, *frame.page) if on_page else frame.plot
    elif shown:
        corners = [p for b in boxes.values() for p in ((b.left, b.top), (b.right, b.bottom))]
        room = Box.around(corners)
    result: list[Annotation] = []
    for annotation in annotations:
        box = boxes.get(annotation.id)
        if box is None:
            result.append(annotation)
            continue
        dx = {
            Align.LEFT: room.left - box.left,
            Align.CENTER: room.center[0] - box.center[0],
            Align.RIGHT: room.right - box.right,
        }.get(how, 0.0)
        dy = {
            Align.TOP: room.top - box.top,
            Align.MIDDLE: room.center[1] - box.center[1],
            Align.BOTTOM: room.bottom - box.bottom,
        }.get(how, 0.0)
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            result.append(annotation)
            continue
        new = moved(annotation, frame, dx, dy)
        if annotation.kind.across is None and not is_shown(spec, new, frame):
            # The data has no place there (beside the plot, say): the page has.
            points = [(x + dx, y + dy) for x, y in frame.points(annotation)]
            new = at_points(replace(annotation, anchor=Anchor.PAGE), frame, points)
        result.append(new)
    return tuple(result)


def with_text_align(
    annotation: Annotation, frame: PageFrame, align: TextAlign, width: float
) -> Annotation:
    """A text with its lines aligned to another side, in the same room on the page (its
    widest line stays where it is). ``width`` is that of its text."""
    dx = (align.share - annotation.align.share) * width
    return replace(moved(annotation, frame, dx, 0.0), align=align)


# --- picking and changing ----------------------------------------------------------------


def handles(annotation: Annotation, frame: PageFrame) -> tuple[Point, ...]:
    """The points the user can drag to change its size: both ends of a line or arrow, the
    four corners of a rectangle; none for a text. A line across the plot has one at each end,
    which move it, and a band one in the middle of each edge."""
    points = frame.points(annotation)
    if annotation.kind.is_band:
        (x, y), (x2, y2) = points
        if annotation.kind.across == 0:
            return (x, (y + y2) / 2), (x2, (y + y2) / 2)
        return ((x + x2) / 2, y), ((x + x2) / 2, y2)
    if annotation.kind is AnnotationKind.TEXT:
        return ()
    if annotation.kind is AnnotationKind.RECTANGLE:
        (x, y), (x2, y2) = points
        return (x, y), (x2, y), (x2, y2), (x, y2)
    return points


def is_hit(
    spec: ChartSpec,
    annotation: Annotation,
    frame: PageFrame,
    at: Point,
    reach: float,
    *,
    width: float = 0.0,
    inside: bool = False,
) -> bool:
    """True if ``at`` is on ``annotation``, or within ``reach`` points of it. ``width`` is
    the width of its text. A rectangle without a fill is hit on its outline only, so what
    is inside it stays within reach (``inside``: anywhere in it, once it is selected)."""
    if not is_shown(spec, annotation, frame):
        return False
    if annotation.kind is AnnotationKind.TEXT:
        return text_box(spec, annotation, frame, width).contains(at, slack=reach / 2)
    if annotation.anchor is Anchor.DATA and not frame.plot.contains(at, slack=reach):
        return False  # cut off there
    points = frame.points(annotation)
    reach += annotation.style.line_width / 2
    if annotation.kind is AnnotationKind.RECTANGLE or annotation.kind.is_band:
        box = Box.around(points)
        if not box.contains(at, slack=reach):
            return False
        if inside or annotation.kind.is_band or annotation.style.fill is not None:
            return True
        return min(box.width, box.height) <= 2 * reach or not box.grown(-reach).contains(at)
    return _distance(at, points[0], points[1]) <= reach


def _distance(p: Point, a: Point, b: Point) -> float:
    """From ``p`` to the line from ``a`` to ``b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length
    t = min(max(t, 0.0), 1.0)
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _placed(annotation: Annotation, frame: PageFrame, points: Sequence[Point]) -> Annotation:
    """``annotation`` at ``points`` of the page. A coordinate that stays where it was keeps
    its value to the last digit, and one that follows a calculated value stays."""
    frame = frame.of(annotation)
    values = [
        was if annotation.link(i) is not None or abs(page - new) < 1e-9 else moved
        for i, was, page, new, moved in zip(
            range(len(annotation.values)),
            annotation.values,
            _placing(annotation, frame.points(annotation)),
            _placing(annotation, points),
            _placing(annotation, [frame.from_page(p, annotation.anchor) for p in points]),
            strict=True,
        )
    ]
    return annotation.with_values(values)


def _placing(annotation: Annotation, points: Sequence[Point]) -> list[float]:
    """The coordinates of ``points`` that count for ``annotation``, as its ``values``."""
    across = annotation.kind.across
    counted = points[: len(annotation.points)]
    if across is None:
        return [v for p in counted for v in p]
    return [p[across] for p in counted]


def moved(annotation: Annotation, frame: PageFrame, dx: float, dy: float) -> Annotation:
    """``annotation`` moved over the page by ``dx``, ``dy`` points. A line or band across the
    plot stays in it, and one that follows a calculated value stays where it is."""
    if annotation.linked:
        return annotation
    across = annotation.kind.across
    if across is not None:
        places = _placing(annotation, frame.points(annotation))
        start, end = _ends(frame, across)
        keep = MIN_BAND_PT if annotation.kind.is_band else 0.0
        by = (dx, dy)[across]
        by = min(max(by, start + keep - max(places)), end - keep - min(places))
        dx, dy = (by, 0.0) if across == 0 else (0.0, by)
    return _placed(annotation, frame, [(x + dx, y + dy) for x, y in frame.points(annotation)])


def with_handle(
    annotation: Annotation, frame: PageFrame, handle: int, at: Point, *, straight: bool = False
) -> Annotation:
    """``annotation`` with one of its :func:`handles` dragged to ``at``. ``straight``: a
    line or arrow at a multiple of 45°, a rectangle with equal sides."""
    if annotation.kind.across is not None:
        points = list(frame.points(annotation))
        points[handle if annotation.kind.is_band else 0] = _inside(frame, at)
        placed = _placed(annotation, frame, points)
        # An edge on top of the other would leave nothing of a band.
        return annotation if annotation_problem(placed) is not None else placed
    (x, y), (x2, y2) = frame.points(annotation)
    if annotation.kind is not AnnotationKind.RECTANGLE:
        fixed = (x2, y2) if handle == 0 else (x, y)
        if straight:
            at = snapped(fixed, at)
        return _placed(annotation, frame, [at, fixed] if handle == 0 else [fixed, at])
    on_first_x, on_first_y = handle in (0, 3), handle in (0, 1)
    fixed = (x2 if on_first_x else x, y2 if on_first_y else y)
    if straight:
        at = squared(fixed, at)
    first = (at[0] if on_first_x else x, at[1] if on_first_y else y)
    second = (x2 if on_first_x else at[0], y2 if on_first_y else at[1])
    return _placed(annotation, frame, [first, second])


def snapped(start: Point, end: Point) -> Point:
    """``end`` moved so the line from ``start`` is level, upright or at 45°."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    angle = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
    along = dx * math.cos(angle) + dy * math.sin(angle)
    x = start[0] if abs(math.cos(angle)) < 1e-9 else start[0] + along * math.cos(angle)
    y = start[1] if abs(math.sin(angle)) < 1e-9 else start[1] + along * math.sin(angle)
    return x, y


def squared(start: Point, end: Point) -> Point:
    """``end`` moved so the rectangle from ``start`` has equal sides."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    side = max(abs(dx), abs(dy))
    return start[0] + math.copysign(side, dx), start[1] + math.copysign(side, dy)


def anchored(annotation: Annotation, frame: PageFrame, anchor: Anchor) -> Annotation:
    """``annotation`` with ``anchor``, where it is on the page now. If the other anchor
    could not show it there (outside the plot, or off the page) it is moved to where it
    can be seen."""
    if anchor is annotation.anchor or annotation.kind.across is not None:
        return annotation
    points = list(frame.points(annotation))
    room = frame.plot if anchor is Anchor.DATA else Box(0, 0, *frame.page)
    box = Box.around(points)
    if box.width > room.width or box.height > room.height:
        # Too long for it: its own ends, brought in.
        points = [
            (min(max(x, room.left), room.right), min(max(y, room.top), room.bottom))
            for x, y in points
        ]
    else:
        dx = max(room.left - box.left, 0.0) + min(room.right - box.right, 0.0)
        dy = max(room.top - box.top, 0.0) + min(room.bottom - box.bottom, 0.0)
        points = [(x + dx, y + dy) for x, y in points]
    return at_points(replace(annotation, anchor=anchor), frame, points)


def at_points(annotation: Annotation, frame: PageFrame, points: Sequence[Point]) -> Annotation:
    """``annotation`` at ``points`` of the page, whatever its coordinates were."""
    frame = frame.of(annotation)
    values = [frame.from_page(p, annotation.anchor) for p in points]
    return annotation.with_values(_placing(annotation, values))


# --- lines and bands across the plot -----------------------------------------------------


def _ends(frame: PageFrame, across: int) -> tuple[float, float]:
    """Where the plot starts and ends on the page in one direction."""
    plot = frame.plot
    return (plot.left, plot.right) if across == 0 else (plot.top, plot.bottom)


def _inside(frame: PageFrame, at: Point) -> Point:
    """The place in the plot nearest to ``at``."""
    plot = frame.plot
    return min(max(at[0], plot.left), plot.right), min(max(at[1], plot.top), plot.bottom)


def _stops(spec: ChartSpec, frame: PageFrame, across: int) -> list[float]:
    """The places on the page a line or the edge of a band snaps to: the ticks of the axis,
    and halfway between the names of a category axis (so a band can go round one)."""
    axis = (frame.axes.x, frame.axes.y)[across]
    ticks = [t.value for t in axis.major]
    if across == (1 if frame.axes.horizontal else 0) and _has_names(spec):
        shown = sorted(ticks)
        ticks += [(a + b) / 2 for a, b in itertools.pairwise(shown)]
    start, end = _ends(frame, across)
    places: list[float] = []
    for value in (*ticks, *axis.minor):
        share = (value - axis.low) / (axis.high - axis.low)
        if axis.reversed:
            share = 1 - share
        place = start + share * (end - start) if across == 0 else end - share * (end - start)
        if start - 0.01 <= place <= end + 0.01:
            places.append(place)
    return places


def _has_names(spec: ChartSpec) -> bool:
    """True if one of the axes is a category axis."""
    from curvis.charts.style import X, number_axes

    return X not in number_axes(spec)


def _first_axis(frame: PageFrame, kind: AnnotationKind) -> YAxis:
    """The Y axis a new annotation follows: the left one, unless every series is on the
    right one and only that has values."""
    bare = frame.axes.y2 is not None and not frame.axes.y.major
    return YAxis.RIGHT if kind.across == 1 and bare else YAxis.LEFT


def on_axis(annotation: Annotation, frame: PageFrame, axis: YAxis) -> Annotation:
    """A line or band at Y values that follows ``axis`` instead, where it is on the page
    now. What follows a calculated value keeps that value."""
    if axis is annotation.axis:
        return annotation
    placed = at_points(replace(annotation, axis=axis), frame, frame.points(annotation))
    values = [
        was if annotation.link(i) is not None else new
        for i, (was, new) in enumerate(zip(annotation.values, placed.values, strict=True))
    ]
    return placed.with_values(values)


def snap_shift(
    spec: ChartSpec, annotation: Annotation, frame: PageFrame, dx: float, dy: float, reach: float
) -> Point:
    """``dx``, ``dy`` changed so that a line or an edge of a band moved by it ends up on a
    tick within ``reach`` points, if there is one."""
    across = annotation.kind.across
    if across is None:
        return dx, dy
    frame = frame.of(annotation)
    by = (dx, dy)[across]
    stops = _stops(spec, frame, across)
    places = _placing(annotation, frame.points(annotation))
    away = min((s - (p + by) for p in places for s in stops), key=abs, default=math.inf)
    if abs(away) <= reach:
        by += away
    return (by, dy) if across == 0 else (dx, by)


def snap_point(
    spec: ChartSpec, kind: AnnotationKind, frame: PageFrame, at: Point, reach: float
) -> Point:
    """``at`` on the nearest tick within ``reach`` points, for a line or an edge of a band
    across the plot; other kinds do not snap."""
    across = kind.across
    if across is None:
        return at
    place = at[across]
    near = min(_stops(spec, frame, across), key=lambda s: abs(s - place), default=math.inf)
    if abs(near - place) > reach:
        return at
    return (near, at[1]) if across == 0 else (at[0], near)


def new_across(
    spec: ChartSpec, kind: AnnotationKind, frame: PageFrame, axis_side: YAxis | None = None
) -> Annotation:
    """A new line or band across the plot without a place given: a line at 0 where that is
    inside the plot, else at the tick nearest to its middle; a band round the middle, from
    tick to tick where they are far enough apart. ``axis_side`` is the Y axis it follows, if
    it is at a Y value."""
    across = kind.across
    assert across is not None
    axis_side = axis_side or _first_axis(frame, kind)
    whole, frame = frame, frame.of(Annotation(kind, 0.0, 0.0, axis=axis_side))
    start, end = _ends(frame, across)
    center = frame.plot.center
    if not kind.is_band:
        axis = (frame.axes.x, frame.axes.y)[across]
        zero = frame.to_page((0.0, 0.0), Anchor.DATA)
        if _has_place(axis, 0.0) and start + 1 < zero[across] < end - 1:
            return new_annotation(kind, whole, center, axis=axis_side).with_values([0.0])
        stop = snap_point(spec, kind, frame, center, (end - start) / 4)
        return new_annotation(kind, whole, stop, axis=axis_side)
    half = DEFAULT_SIZE_PT[across] / 2
    edges = [
        (center[0] + by, center[1]) if across == 0 else (center[0], center[1] + by)
        for by in (-half, half)
    ]
    if (frame.axes.x.reversed, not frame.axes.y.reversed)[across]:
        edges.reverse()  # the lower value first, as people write it
    first, last = (snap_point(spec, kind, frame, edge, half) for edge in edges)
    if abs(first[across] - last[across]) < MIN_BAND_PT:
        first, last = edges
    return new_annotation(kind, whole, first, last, axis=axis_side)


def new_annotation(
    kind: AnnotationKind,
    frame: PageFrame,
    start: Point,
    end: Point | None = None,
    *,
    text: str = "",
    style: AnnotationStyle | None = None,
    axis: YAxis | None = None,
) -> Annotation:
    """A new annotation from ``start`` to ``end`` on the page (None: of a default size). It
    is anchored to the data; one that starts outside the plot, or on a page without axes, is
    anchored to the page, as the data has no place there. A line or band across the plot is
    always on the data."""
    if kind.across is not None:
        start = _inside(frame, start)
        end = None if end is None else _inside(frame, end)
        if end is None or abs(end[kind.across] - start[kind.across]) < MIN_BAND_PT:
            size = DEFAULT_SIZE_PT[kind.across]
            _low, high = _ends(frame, kind.across)
            by = size if start[kind.across] + size <= high else -size
            end = (start[0] + by, start[1]) if kind.across == 0 else (start[0], start[1] + by)
            end = _inside(frame, end)
        blank = Annotation(
            kind,
            0.0,
            0.0,
            style=style or default_annotation_style(kind),
            axis=axis or _first_axis(frame, kind),
        )
        return at_points(blank, frame, [start, end])
    on_plot = not frame.blank and frame.plot.contains(start)
    anchor = Anchor.DATA if on_plot else Anchor.PAGE
    blank = Annotation(kind, 0.0, 0.0, anchor=anchor, text=text, style=style or AnnotationStyle())
    if kind is AnnotationKind.TEXT:
        return at_points(blank, frame, [start])
    if end is None:
        width, height = DEFAULT_SIZE_PT
        room = frame.plot if anchor is Anchor.DATA else Box(0, 0, *frame.page)
        # Towards the side with more room, so it is all visible.
        right = start[0] + width <= room.right or start[0] - width < room.left
        up = kind is not AnnotationKind.RECTANGLE and kind is not AnnotationKind.LINE
        height = 0.0 if kind is AnnotationKind.LINE else height
        down = start[1] + height <= room.bottom or start[1] - height < room.top
        if up:
            down = start[1] - height < room.top
        end = (
            start[0] + (width if right else -width),
            start[1] + (height if down else -height),
        )
    return at_points(blank, frame, [start, end])


__all__ = (
    "DASHES",
    "Align",
    "Box",
    "Drawn",
    "Outline",
    "PageFrame",
    "TextLine",
    "across_color",
    "anchored",
    "at_points",
    "draw_one",
    "drawing",
    "handles",
    "is_hit",
    "is_shown",
    "lined_up",
    "moved",
    "new_across",
    "new_annotation",
    "on_axis",
    "snap_point",
    "snap_shift",
    "snapped",
    "squared",
    "text_box",
    "text_lines",
    "text_size",
    "with_handle",
    "with_text_align",
)
