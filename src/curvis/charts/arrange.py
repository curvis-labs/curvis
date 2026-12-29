"""How the panels of a layout are lettered, lined up, spaced, picked and snapped (SPEC.md,
Layouts).

Plain functions on :class:`~curvis.charts.layout.Panel`, in mm on the page, y down. The
layout page calls them while the user drags, and puts the result in a command.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from curvis.charts.annotations import Align, Box
from curvis.charts.images import fitted
from curvis.charts.layout import LayoutSpec, LetterStyle, Panel
from curvis.data.names import column_letters

GAP_MM = 4.0
"""The space snapping leaves between two panels side by side, and the one new panels get."""
SLACK_MM = 1e-6


def box_of(panel: Panel) -> Box:
    return Box(panel.x, panel.y, panel.right, panel.bottom)


def around(panels: Iterable[Panel]) -> Box:
    """The room ``panels`` take together. There must be at least one."""
    return Box.around([c for p in panels for c in ((p.x, p.y), (p.right, p.bottom))])


# --- letters -----------------------------------------------------------------------------


def reading_order(panels: Sequence[Panel]) -> list[Panel]:
    """``panels`` row by row from the top, each row from the left.

    A row is the highest panel left and those that start above its middle (or above that
    of the lowest of them, so a panel under another one starts a new row even when a tall
    one stands beside both)."""
    left = sorted(panels, key=lambda p: (p.y, p.x))
    ordered: list[Panel] = []
    while left:
        first = left[0]
        beside = [p for p in left if p.y < first.y + first.height / 2]
        limit = first.y + min(p.height for p in beside) / 2
        row = [p for p in beside if p.y < limit]
        ordered += sorted(row, key=lambda p: (p.x, p.y))
        taken = {p.id for p in row}
        left = [p for p in left if p.id not in taken]
    return ordered


def letters(layout: LayoutSpec) -> dict[str, str]:
    """The letter of each panel (by id) that has one, as it is written on the page."""
    if layout.letter_style is LetterStyle.NONE:
        return {}
    lettered = reading_order([p for p in layout.panels if p.lettered])
    return {p.id: layout.letter_style.written(column_letters(i)) for i, p in enumerate(lettered)}


# --- several panels ----------------------------------------------------------------------


class Direction(StrEnum):
    """Which way panels are distributed."""

    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


def touched(panels: Sequence[Panel], area: Box) -> tuple[Panel, ...]:
    """The panels the rectangle ``area`` touches."""
    return tuple(
        p
        for p in panels
        if p.x < area.right and p.right > area.left and p.y < area.bottom and p.bottom > area.top
    )


def moved(panels: Sequence[Panel], dx: float, dy: float) -> tuple[Panel, ...]:
    return tuple(replace(p, x=p.x + dx, y=p.y + dy) for p in panels)


def aligned(panels: Sequence[Panel], how: Align) -> tuple[Panel, ...]:
    """``panels`` lined up with each other, within the room they take together."""
    if not panels:
        return ()
    room = around(panels)
    result = []
    for p in panels:
        x = {
            Align.LEFT: room.left,
            Align.CENTER: room.center[0] - p.width / 2,
            Align.RIGHT: room.right - p.width,
        }.get(how, p.x)
        y = {
            Align.TOP: room.top,
            Align.MIDDLE: room.center[1] - p.height / 2,
            Align.BOTTOM: room.bottom - p.height,
        }.get(how, p.y)
        result.append(replace(p, x=x, y=y))
    return tuple(result)


def distributed(panels: Sequence[Panel], way: Direction) -> tuple[Panel, ...]:
    """``panels`` with equal gaps between them, in the order they are in now. The two at
    the ends of the room they take stay; fewer than three do not change. Panels too wide for
    the room overlap by the same amount."""
    if len(panels) < 3:
        return tuple(panels)
    room = around(panels)
    across = way is Direction.HORIZONTAL
    start = room.left if across else room.top
    space = room.width if across else room.height
    ordered = sorted(panels, key=lambda p: (p.x, p.right) if across else (p.y, p.bottom))
    taken = sum(p.width if across else p.height for p in ordered)
    gap = (space - taken) / (len(ordered) - 1)
    placed: dict[str, Panel] = {}
    for p in ordered:
        placed[p.id] = replace(p, x=start) if across else replace(p, y=start)
        start += (p.width if across else p.height) + gap
    return tuple(placed[p.id] for p in panels)


def free_place(layout: LayoutSpec, width: float, height: float) -> tuple[float, float]:
    """Where a new panel of this size goes: the first room free on the page, row by row,
    :data:`GAP_MM` from the panels before it or, if it only fits so, right against them.
    The middle of the page when there is no room."""
    # A row that only fits without a gap above it keeps the gaps beside its panels.
    for across, down in ((GAP_MM, GAP_MM), (GAP_MM, 0.0), (0.0, GAP_MM), (0.0, 0.0)):
        xs = sorted({0.0, *(p.right + across for p in layout.panels)})
        ys = sorted({0.0, *(p.bottom + down for p in layout.panels)})
        for y in ys:
            for x in xs:
                place = Box(x, y, x + width, y + height)
                if (
                    place.right <= layout.width + SLACK_MM
                    and place.bottom <= layout.height + SLACK_MM
                    and not touched(layout.panels, place)
                ):
                    return x, y
    return max(0.0, (layout.width - width) / 2), max(0.0, (layout.height - height) / 2)


# --- snapping ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """A panel as snapping sees it: its edges, and where the plot of its graph is (its axis
    lines), both on the page. ``plot`` is None while that is not known."""

    box: Box
    plot: Box | None = None

    def moved(self, dx: float, dy: float) -> Place:
        plot = None if self.plot is None else _shifted(self.plot, dx, dy)
        return Place(_shifted(self.box, dx, dy), plot)


@dataclass(frozen=True)
class Snap:
    """How far to move what is dragged so it lines up, and the lines it then lies on: the x
    of upright ones and the y of level ones, to show while dragging."""

    dx: float = 0.0
    dy: float = 0.0
    x_guides: tuple[float, ...] = ()
    y_guides: tuple[float, ...] = ()


type Handle = tuple[int, int]
"""Which edges of a panel a handle drags: -1 the left (top) one, 1 the right (bottom) one,
0 neither. All corners and sides but (0, 0)."""


def snap_move(
    moving: Place, others: Sequence[Place], page: tuple[float, float], reach: float
) -> Snap:
    """How ``moving``, which is dragged, snaps to the page and to ``others``: edges to edges,
    or :data:`GAP_MM` beside them, middles to middles, and axis lines to axis lines, when
    they are within ``reach``. The nearest in each direction counts."""
    dx, x_guides = _snap(_lines(moving, others, page[0], 0, (-1, 0, 1)), reach)
    dy, y_guides = _snap(_lines(moving, others, page[1], 1, (-1, 0, 1)), reach)
    return Snap(dx, dy, x_guides, y_guides)


def snap_letter(
    letter: tuple[float, float],
    panel: Panel,
    others: Iterable[tuple[float, float]],
    reach: float,
) -> Snap:
    """How the letter of ``panel``, whose upper left corner is dragged to ``letter`` on the
    page, snaps to the corner of its panel and in line with the ``others``."""
    corners = [(panel.x, panel.y), *others]
    dx, x_guides = _snap([(letter[0], x) for x, _y in corners], reach)
    dy, y_guides = _snap([(letter[1], y) for _x, y in corners], reach)
    return Snap(dx, dy, x_guides, y_guides)


def snap_resize(
    resized: Place,
    handle: Handle,
    others: Sequence[Place],
    page: tuple[float, float],
    reach: float,
    in_proportion: bool = False,
) -> Snap:
    """How far to move the edges ``handle`` drags so they line up, as :func:`snap_move`.
    What is resized ``in_proportion`` snaps in one direction only."""
    across, down = handle
    dx, x_guides = _snap(_lines(resized, others, page[0], 0, (across,)) if across else [], reach)
    dy, y_guides = _snap(_lines(resized, others, page[1], 1, (down,)) if down else [], reach)
    if in_proportion and x_guides and y_guides:  # it can only follow the nearer one
        if abs(dx) <= abs(dy):
            return Snap(dx=dx, x_guides=x_guides)
        return Snap(dy=dy, y_guides=y_guides)
    return Snap(dx, dy, x_guides, y_guides)


def resized(panel: Panel, handle: Handle, dx: float, dy: float) -> Panel:
    """``panel`` with one of its handles dragged by ``dx``, ``dy``. The opposite edges stay,
    and it does not get smaller than a panel can be. An image keeps its proportions: it
    follows the direction in which the handle goes farther."""
    x, width = _dragged(panel.x, panel.width, handle[0], dx, panel.min_side)
    y, height = _dragged(panel.y, panel.height, handle[1], dy, panel.min_side)
    if panel.image_id:
        aspect = panel.width / panel.height
        wide, high = width / panel.width, height / panel.height
        width, height = fitted(width if abs(wide - 1) >= abs(high - 1) else height * aspect, aspect)
        x = panel.right - width if handle[0] < 0 else panel.x
        y = panel.bottom - height if handle[1] < 0 else panel.y
    return replace(panel, x=x, y=y, width=width, height=height)


def _dragged(
    start: float, length: float, side: int, by: float, least: float
) -> tuple[float, float]:
    if side == 0:
        return start, length
    new = max(length + side * by, least)
    return (start + length - new if side < 0 else start), new


type _Line = tuple[float, float]
"""Where a line of what is dragged is, and where it could go."""


def _lines(
    moving: Place, others: Sequence[Place], page: float, axis: int, sides: Collection[int]
) -> list[_Line]:
    """What can line up in one direction (``axis`` 0: x, 1: y), for the edges (-1, 1) and
    the middle (0) in ``sides``."""
    lines: list[_Line] = []
    boxes = [_span(o.box, axis) for o in others]
    own = _span(moving.box, axis)
    for side in sides:
        at = own[side]
        lines += [(at, {-1: 0.0, 0: page / 2, 1: page}[side])]
        if side == 0:
            lines += [(at, box[0]) for box in boxes]
            continue
        for box in boxes:
            lines += [(at, box[side]), (at, box[-side] - side * GAP_MM), (at, box[-side])]
    if moving.plot is not None:
        plot = _span(moving.plot, axis)
        plots = [_span(o.plot, axis) for o in others if o.plot is not None]
        lines += [(plot[side], other[side]) for side in sides if side for other in plots]
    return lines


def _span(box: Box, axis: int) -> dict[int, float]:
    if axis == 0:
        return {-1: box.left, 0: box.center[0], 1: box.right}
    return {-1: box.top, 0: box.center[1], 1: box.bottom}


def _snap(lines: Sequence[_Line], reach: float) -> tuple[float, tuple[float, ...]]:
    near = [to - at for at, to in lines if abs(to - at) <= reach]
    if not near:
        return 0.0, ()
    by = min(near, key=abs)
    guides = {round(to, 6) for at, to in lines if abs(at + by - to) < SLACK_MM}
    return by, tuple(sorted(guides))


def _shifted(box: Box, dx: float, dy: float) -> Box:
    return Box(box.left + dx, box.top + dy, box.right + dx, box.bottom + dy)


# --- panels whose plots line up (curvis.charts.line_up) --------------------------------------

SIDES = ("left", "top", "right", "bottom")
SAME_EDGE_MM = 0.05
"""Panels whose edges are this close share them (they are typed in tenths of a millimetre)."""


def _edge(panel: Panel, side: str) -> float:
    return {"left": panel.x, "top": panel.y, "right": panel.right, "bottom": panel.bottom}[side]


def in_line(panels: Iterable[Panel], side: str) -> list[list[Panel]]:
    """The panels lined up with each other that share their edge at ``side``, two or more in
    each list."""
    groups: list[list[Panel]] = []
    for panel in sorted(panels, key=lambda p: (p.line_up, _edge(p, side))):
        first = groups[-1][0] if groups else None
        if (
            first is not None
            and first.line_up == panel.line_up
            and _edge(panel, side) - _edge(first, side) <= SAME_EDGE_MM
        ):
            groups[-1].append(panel)
        else:
            groups.append([panel])
    return [g for g in groups if len(g) > 1]


def can_line_up(panels: Iterable[Panel]) -> bool:
    """Whether the plots in ``panels`` have a side to line up: two of them share an edge."""
    return bool(beside([replace(p, line_up="") for p in panels if p.graph_id]))


def lined_up_together(layout: LayoutSpec, panel_ids: Iterable[str]) -> bool:
    """Whether the graphs in the panels ``panel_ids`` are lined up with each other, and with no
    others."""
    wanted = set(panel_ids)
    chosen = {p.id: p.line_up for p in layout.panels if p.id in wanted and p.graph_id}
    group = next(iter(chosen.values()), "")
    members = {p.id for p in layout.panels if p.graph_id and p.line_up == group}
    return bool(group) and len(chosen) > 1 and members == chosen.keys()


def beside(panels: Sequence[Panel]) -> tuple[Panel, ...]:
    """Those of ``panels`` that share an edge with another."""
    found = {p.id for side in SIDES for group in in_line(panels, side) for p in group}
    return tuple(p for p in panels if p.id in found)
