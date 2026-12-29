"""Lining up the plots of a layout (SPEC.md, Layouts, Lined-up plots).

Graphs whose panels share an edge have that side of their plots in line. Each renderer
measures how much room a graph needs on each side of its plot (a :class:`PlotRoom`),
:func:`lined_up` says how much each has to leave at least so that they are in line, and the
renderer draws them again with that. More room on one side can take more on another (a title
that breaks into another line), so :class:`LineUp` goes round until nothing changes.

Which tick labels fit a plot that gets smaller is not told from what was measured, which
differs a little between the renderers, but from :meth:`Estimates.shares_taken`, an estimate
that is the same for both.

Plain functions on plain data, no Qt and no Matplotlib. Rooms are in points.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from curvis.charts.axes import MIN_PLOT_SHARE, PAGE_PAD_PT
from curvis.charts.data import ChartData
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.legend import (
    LegendName,
    graph_layout,
    legend_margin,
    legend_names,
    plot_margins,
)
from curvis.charts.spec import ChartSpec

PT_PER_MM = 72 / 25.4
SAME_EDGE_MM = 0.05
"""Panels whose edges are this close share them (they are typed in tenths of a millimetre)."""
SAME_ROOM_PT = 0.05
"""Rooms that differ by less are the same (0.02 mm)."""
MOST_SHARE = 1.0 - MIN_PLOT_SHARE
"""The rooms left and right of a plot take at most this share of the width of its panel, and
those over and under it of the height: the plot keeps the rest."""
ESTIMATE_SLACK = 0.1
"""Estimated rooms can be this much too large: a plot that is only just too small by them can
still be in line, and its tick labels have to fit."""
FREE_ROUNDS, MAX_ROUNDS = 3, 8
"""Rooms can get smaller again in the first rounds and only larger in those after them, so
that they cannot go to and fro."""

type Graph = tuple[ChartSpec, ChartData | None]


@dataclass(frozen=True)
class PlotRoom:
    """The room between the plot of a graph and the edges of its panel, in points. For what a
    graph has to leave at least, 0 and None ask for nothing."""

    left: float = 0.0
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0
    left_title: float | None = None
    """How far from the plot the title of this axis starts (None: it has none)."""
    right_title: float | None = None
    bottom_title: float | None = None

    def is_near(self, other: PlotRoom, slack: float = SAME_ROOM_PT) -> bool:
        pairs = [(getattr(self, name), getattr(other, name)) for name in _FIELDS]
        return all(abs((a or 0.0) - (b or 0.0)) <= slack for a, b in pairs)


NO_ROOM = PlotRoom()
_TITLES = {"left": "left_title", "right": "right_title", "bottom": "bottom_title"}
_SIDES = ("left", "top", "right", "bottom")
_FIELDS = (*_SIDES, *_TITLES.values())
_OPPOSITE = (("left", "right"), ("top", "bottom"))


def _edge(panel: Panel, side: str) -> float:
    return {"left": panel.x, "top": panel.y, "right": panel.right, "bottom": panel.bottom}[side]


def in_line(panels: Iterable[Panel], side: str) -> list[list[Panel]]:
    """The panels that share their edge at ``side``, two or more in each list."""
    groups: list[list[Panel]] = []
    for panel in sorted(panels, key=lambda p: _edge(p, side)):
        if groups and _edge(panel, side) - _edge(groups[-1][0], side) <= SAME_EDGE_MM:
            groups[-1].append(panel)
        else:
            groups.append([panel])
    return [g for g in groups if len(g) > 1]


def taking_part(layout: LayoutSpec) -> tuple[Panel, ...]:
    """The panels of ``layout`` whose plots line up with those of others."""
    if not layout.line_up:
        return ()
    panels = [p for p in layout.panels if p.graph_id and p.line_up]
    beside = {p.id for side in _SIDES for group in in_line(panels, side) for p in group}
    return tuple(p for p in panels if p.id in beside)


def fits(panel: Panel, room: PlotRoom) -> bool:
    """Whether a plot with ``room`` round it keeps enough of ``panel``."""
    width, height = panel.width * PT_PER_MM, panel.height * PT_PER_MM
    return (
        room.left + room.right <= MOST_SHARE * width
        and room.top + room.bottom <= MOST_SHARE * height
    )


def lined_up(
    panels: Sequence[Panel], needs: Mapping[str, PlotRoom], most: float = MOST_SHARE
) -> tuple[dict[str, PlotRoom], frozenset[tuple[str, str]]]:
    """How much room the graph in each of ``panels`` (by id) leaves at least so that their
    plots are in line, from what each needs. Panels without needs are left out.

    A plot whose rooms would take more than ``most`` of its panel stays out of line on
    the two sides concerned; those are the second result, as (panel id, side)."""
    known = [p for p in panels if p.id in needs]
    out: set[tuple[str, str]] = set()
    while True:
        least = _least(known, needs, out)
        worst, squeezed = most, None
        for panel in known:
            for across, (one, other) in zip((True, False), _OPPOSITE, strict=True):
                if (panel.id, one) in out:
                    continue
                own, asked = needs[panel.id], least[panel.id]
                room = sum(max(getattr(own, s), getattr(asked, s)) for s in (one, other))
                share = room / ((panel.width if across else panel.height) * PT_PER_MM)
                if share > worst and (getattr(asked, one) or getattr(asked, other)):
                    worst, squeezed = share, {(panel.id, one), (panel.id, other)}
        if squeezed is None:
            return least, frozenset(out)
        out |= squeezed


def _least(
    panels: Sequence[Panel], needs: Mapping[str, PlotRoom], out: set[tuple[str, str]]
) -> dict[str, PlotRoom]:
    found: dict[str, dict[str, float]] = {p.id: {} for p in panels}
    for side in _SIDES:
        title = _TITLES.get(side)
        for group in in_line([p for p in panels if (p.id, side) not in out], side):
            own = [needs[p.id] for p in group]
            rooms = [getattr(n, side) for n in own]
            starts = [getattr(n, title) if title else None for n in own]
            start = max((s for s in starts if s is not None), default=None)
            if start is not None:  # a title that starts further out takes its room along
                rooms = [
                    r if s is None else r + start - s for r, s in zip(rooms, starts, strict=True)
                ]
            for panel, own_start in zip(group, starts, strict=True):
                found[panel.id][side] = max(rooms)
                if title and own_start is not None and start is not None:
                    found[panel.id][title] = start
    return {i: replace(NO_ROOM, **sides) for i, sides in found.items()}


@dataclass
class LineUp:
    """The rooms of the graphs on a layout while they are being lined up."""

    least: dict[str, PlotRoom] = field(default_factory=dict)
    """What each graph (by the id of its panel) has to leave at least."""
    _round: int = 0

    def start(self) -> None:
        """Something has changed: the rooms may get smaller again."""
        self._round = 0

    def of(self, panel_id: str) -> PlotRoom:
        return self.least.get(panel_id, NO_ROOM)

    def update(self, panels: Sequence[Panel], needs: Mapping[str, PlotRoom]) -> set[str]:
        """Line up ``panels`` with what their graphs need now. Returns the panels whose graph
        has to leave other room than it did; none when all are in line."""
        if self._round >= MAX_ROUNDS:
            return set()
        self._round += 1
        if self._round > FREE_ROUNDS:
            needs = {i: _with_least(n, self.of(i)) for i, n in needs.items()}
        new, _out = lined_up(panels, needs)
        # The graph that needs the most leaves its room already, whatever it was asked for.
        changed = {
            i for i in new.keys() | self.least.keys()
            if not _with_least(needs.get(i, NO_ROOM), new.get(i, NO_ROOM)).is_near(
                _with_least(needs.get(i, NO_ROOM), self.of(i))
            )
        }  # fmt: skip
        # A difference too small to draw a graph again must not add up over time.
        self.least = {
            i: room if i in changed else self.of(i) for i, room in new.items() if room != NO_ROOM
        }
        return changed


def _with_least(need: PlotRoom, least: PlotRoom) -> PlotRoom:
    """``need``, but no less than ``least`` on any side. A title goes along with its side:
    otherwise the distance that it is moved by would be added in every round."""
    values = {s: max(getattr(need, s), getattr(least, s)) for s in _SIDES}
    for title in _TITLES.values():
        own, asked = getattr(need, title), getattr(least, title)
        if own is not None and asked is not None:
            values[title] = max(own, asked)
    return replace(need, **values)


def fitted_ends(
    needed: tuple[float, float],
    least: tuple[float, float],
    shrink: Callable[[float, float], tuple[float, float]],
) -> tuple[tuple[float, float], tuple[float, float]]:
    """The room over and under a plot that shrinks for a long Y axis title.

    ``needed`` is what the graph needs there without that, ``least`` what it has to leave, and
    ``shrink`` says how much more the title takes over and under a plot with the rooms given
    to it. Returns what the graph needs with the title, and the room it leaves."""
    top, bottom = (max(n, x) for n, x in zip(needed, least, strict=True))
    more = shrink(top, bottom)
    need = needed[0] + shrink(needed[0], bottom)[0], needed[1] + shrink(top, needed[1])[1]
    return need, (top + more[0], bottom + more[1])


# --- what the plots give up, for their tick labels -----------------------------------------


def panel_spec(spec: ChartSpec, panel: Panel) -> ChartSpec:
    """``spec`` on a page of the size of ``panel``."""
    return replace(spec, aspect_ratio="custom", custom_size=(panel.width / 10, panel.height / 10))


def estimated_room(
    spec: ChartSpec,
    data: ChartData | None,
    names: Sequence[LegendName],
    taken: tuple[float, float] = (0.0, 0.0),
) -> PlotRoom:
    """Roughly the room that ``spec`` needs round its plot, from its texts."""
    layout, legend = graph_layout(spec, data, names, taken)
    left, top, right, bottom = plot_margins(spec, layout)
    title = 1.2 * spec.axis_title_pt + PAGE_PAD_PT
    beside, below = legend_margin(legend, spec)
    return PlotRoom(
        left,
        top,
        right + beside,
        bottom + below,
        left - title if spec.y_axis.title else None,
        right - title if spec.has_right_axis and spec.y2_axis.title else None,
        bottom - title if spec.x_axis.title else None,
    )


class Estimates:
    """Estimated rooms, kept until a graph or the size of its panel changes."""

    def __init__(self) -> None:
        self._kept: dict[str, tuple[Graph, tuple[float, float], dict[object, PlotRoom]]] = {}

    def shares_taken(
        self, panels: Sequence[Panel], graphs: Mapping[str, Graph]
    ) -> dict[str, tuple[float, float]]:
        """The shares of its width and height that the plot in each of ``panels`` (by id)
        gives up to line up with the others. ``graphs`` are by graph id."""
        panels = [p for p in panels if p.graph_id in graphs]
        self._kept = {p.id: self._kept[p.id] for p in panels if p.id in self._kept}
        taken = {p.id: (0.0, 0.0) for p in panels}
        for _ in range(2):  # fewer or slanted labels change the rooms once more
            own = {p.id: self._room(p, graphs[p.graph_id], taken[p.id]) for p in panels}
            least, _out = lined_up(panels, own, MOST_SHARE + ESTIMATE_SLACK)
            taken = {p.id: _shares(p, own[p.id], least[p.id]) for p in panels}
        return taken

    def _room(self, panel: Panel, graph: Graph, taken: tuple[float, float]) -> PlotRoom:
        size = panel.width, panel.height
        kept = self._kept.get(panel.id)
        if (
            kept is None
            or kept[1] != size
            or kept[0][1] is not graph[1]
            or (kept[0][0] is not graph[0] and kept[0][0] != graph[0])
        ):
            kept = self._kept[panel.id] = (graph, size, {})
        rooms = kept[2]
        if taken not in rooms:
            spec = panel_spec(graph[0], panel)
            names = legend_names(spec, graph[1], hidden=False)
            rooms[taken] = estimated_room(spec, graph[1], names, taken)
        return rooms[taken]


def _shares(panel: Panel, own: PlotRoom, least: PlotRoom) -> tuple[float, float]:
    """What the plot gives up at most: it keeps the share that a plot in line has."""
    found = []
    for (one, other), size in zip(_OPPOSITE, (panel.width, panel.height), strict=True):
        points = size * PT_PER_MM
        needed = (getattr(own, one) + getattr(own, other)) / points
        more = sum(max(0.0, getattr(least, s) - getattr(own, s)) for s in (one, other)) / points
        found.append(max(0.0, min(more, MOST_SHARE - needed)))
    return found[0], found[1]


__all__ = (
    "NO_ROOM",
    "PT_PER_MM",
    "Estimates",
    "LineUp",
    "PlotRoom",
    "estimated_room",
    "fits",
    "fitted_ends",
    "in_line",
    "lined_up",
    "panel_spec",
    "taking_part",
)
