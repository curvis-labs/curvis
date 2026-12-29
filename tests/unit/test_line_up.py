"""The rules for lining up plots (SPEC.md, Layouts, Lined-up plots), without a renderer."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.arrange import can_line_up, in_line, lined_up_together
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.line_up import (
    MAX_ROUNDS,
    MOST_SHARE,
    PT_PER_MM,
    Estimates,
    LineUp,
    PlotRoom,
    fits,
    lined_up,
    taking_part,
)


def panel(name: str, x: float, y: float, w: float = 80.0, h: float = 50.0) -> Panel:
    return Panel(f"g{name}", x, y, w, h, line_up="one", id=name)


A, B = panel("a", 0, 0), panel("b", 90, 0)
C, D = panel("c", 0, 60), panel("d", 90, 60)
FOUR = (A, B, C, D)


def names(groups: list[list[Panel]]) -> list[set[str]]:
    return [{p.id for p in g} for g in groups]


def test_panels_share_an_edge_within_a_twentieth_of_a_millimetre() -> None:
    assert names(in_line(FOUR, "left")) == [{"a", "c"}, {"b", "d"}]
    assert names(in_line(FOUR, "top")) == [{"a", "b"}, {"c", "d"}]
    assert names(in_line((A, replace(C, x=0.04)), "left")) == [{"a", "c"}]
    assert in_line((A, replace(C, x=0.1)), "left") == []


def test_the_graph_that_needs_the_most_sets_the_room() -> None:
    needs = {
        "a": PlotRoom(40, 20, 5, 30),
        "b": PlotRoom(20, 10, 60, 35),
        "c": PlotRoom(30, 5, 9, 20),
        "d": PlotRoom(25, 8, 2, 50),
    }
    least, out = lined_up(FOUR, needs)
    assert out == frozenset()
    assert least == {
        "a": PlotRoom(40, 20, 9, 35),
        "b": PlotRoom(25, 20, 60, 35),
        "c": PlotRoom(40, 8, 9, 50),
        "d": PlotRoom(25, 8, 60, 50),
    }


def test_each_side_is_on_its_own() -> None:
    """One edge in line: the other sides of the plots stay as they are."""
    lower = panel("c", 0, 60, 60, 40)  # narrower
    least, _ = lined_up((A, lower), {"a": PlotRoom(40, 20, 5, 30), "c": PlotRoom(30, 5, 9, 20)})
    assert least == {"a": PlotRoom(left=40), "c": PlotRoom(left=40)}


def test_a_wide_panel_is_in_line_with_two_others() -> None:
    wide = panel("w", 0, 60, 170, 50)
    needs = {"a": PlotRoom(40, 9, 5, 9), "b": PlotRoom(20, 9, 30, 9), "w": PlotRoom(25, 9, 7, 9)}
    least, _ = lined_up((A, B, wide), needs)
    assert (least["w"].left, least["w"].right) == (40, 30)
    assert (least["a"].left, least["a"].right) == (40, 0)  # nothing ends where it does
    assert (least["b"].left, least["b"].right) == (0, 30)


def test_titles_start_on_one_line() -> None:
    """The room holds the longest tick labels and the legend under another title."""
    labels = PlotRoom(10, 0, 0, 40, bottom_title=30)
    legend = PlotRoom(10, 0, 0, 55, bottom_title=12)
    none = PlotRoom(10, 0, 0, 20)
    third = panel("e", 180, 0)
    least, _ = lined_up((A, B, third), {"a": labels, "b": legend, "e": none})
    assert [least[i].bottom for i in "abe"] == [55 + 30 - 12] * 3
    assert [least[i].bottom_title for i in "abe"] == [30, 30, None]


def test_who_takes_part() -> None:
    layout = LayoutSpec("F", panels=FOUR)
    assert taking_part(layout) == FOUR
    alone = tuple(replace(p, line_up="") for p in FOUR)
    assert taking_part(replace(layout, panels=alone)) == ()
    left_out = replace(layout, panels=(A, alone[1], C, D))
    assert [p.id for p in taking_part(left_out)] == ["a", "c", "d"]
    assert taking_part(replace(layout, panels=(A, panel("x", 95, 63, 70, 40)))) == ()


def test_each_set_of_graphs_is_on_its_own() -> None:
    """A with C, and B with D: A and B share edges but were not lined up with each other."""
    right = [replace(p, line_up="two") for p in (B, D)]
    panels = (A, right[0], C, right[1])
    assert names(in_line(panels, "left")) == [{"a", "c"}, {"b", "d"}]
    assert in_line(panels, "top") == []
    needs = {i: PlotRoom(10.0 * n, 10.0 * n, 5, 5) for n, i in enumerate("abcd", 1)}
    least, _ = lined_up(panels, needs)
    assert [least[i].left for i in "abcd"] == [30, 40, 30, 40]
    assert all(least[i].top == 0 for i in "abcd")


def test_which_graphs_can_be_lined_up() -> None:
    image = Panel("", 0, 60, 80, 50, id="i", image_id="gel")
    assert can_line_up((A, replace(C, line_up="")))  # whatever they were lined up with
    assert not can_line_up((A,)) and not can_line_up((A, image))
    assert not can_line_up((A, panel("x", 95, 63, 70, 40)))
    layout = LayoutSpec("F", panels=(A, B, replace(C, line_up=""), replace(D, line_up="two")))
    assert lined_up_together(layout, "ab")
    assert not lined_up_together(layout, "a")  # it takes two
    assert not lined_up_together(layout, "abc") and not lined_up_together(layout, "c")
    assert not lined_up_together(layout, "d")
    more = replace(layout, panels=(A, B, C))
    assert not lined_up_together(more, "ab")  # c is in their set, too
    assert not lined_up_together(layout, "")


def test_a_plot_keeps_a_quarter_of_its_panel() -> None:
    """A narrow panel in line with one that has a wide legend stays out, on both sides."""
    width = 30 * PT_PER_MM
    narrow = panel("n", 0, 60, 30, 50)
    needs = {"a": PlotRoom(0.7 * width, 10, 5, 10), "n": PlotRoom(20, 10, 0.2 * width, 10)}
    least, out = lined_up((A, narrow), needs)
    assert out == {("n", "left"), ("n", "right")}
    assert least["n"].left == least["a"].left == 0  # nothing is left to be in line with
    needs["a"] = replace(needs["a"], left=0.5 * width)
    least, out = lined_up((A, narrow), needs)
    assert not out and least["n"].left == pytest.approx(0.5 * width)


def test_the_others_stay_in_line_without_the_one_that_is_too_small() -> None:
    narrow = panel("n", 0, 120, 30, 50)
    needs = {"a": PlotRoom(70), "c": PlotRoom(40), "n": PlotRoom(20)}
    least, out = lined_up((A, C, narrow), needs)
    assert {i for i, _side in out} == {"n"}
    assert (least["a"].left, least["c"].left, least["n"].left) == (70, 70, 0)


rooms = st.floats(0, 200)
starts = st.none() | st.floats(0, 60)


@given(st.lists(st.builds(PlotRoom, rooms, rooms, rooms, rooms, starts, starts, starts),
                min_size=4, max_size=4))  # fmt: skip
def test_lined_up_plots_are_in_line_and_large_enough(found: list[PlotRoom]) -> None:
    needs = dict(zip("abcd", found, strict=True))
    least, out = lined_up(FOUR, needs)
    for side in ("left", "top", "right", "bottom"):
        for group in in_line([p for p in FOUR if (p.id, side) not in out], side):
            assert len({getattr(least[p.id], side) for p in group}) == 1
            assert all(
                getattr(least[p.id], side) >= getattr(needs[p.id], side) - 1e-9 for p in group
            )
    for p in FOUR:
        if not any(i == p.id for i, _side in out):
            asked = least[p.id]
            assert fits(p, asked) or not fits(p, needs[p.id])
        for one, other in (("left", "right"), ("top", "bottom")):
            room = getattr(least[p.id], one) + getattr(least[p.id], other)
            size = (p.width if one == "left" else p.height) * PT_PER_MM
            assert room <= MOST_SHARE * size * (1 + 1e-9)


def settle(line_up: LineUp, draw: Mapping[str, object]) -> int:
    """Line up A and B until nothing changes; returns the rounds."""
    needs = {i: f(line_up.of(i)) for i, f in draw.items()}  # type: ignore[operator]
    for count in range(1, 50):
        changed = line_up.update((A, B), needs)
        if not changed:
            return count
        needs |= {i: draw[i](line_up.of(i)) for i in changed}  # type: ignore[operator]
    raise AssertionError("it does not settle")


def test_only_graphs_whose_room_changes_are_drawn_again() -> None:
    line_up = LineUp()
    needs = {"a": PlotRoom(10, 30, 5, 20), "b": PlotRoom(10, 10, 5, 20)}
    assert line_up.update((A, B), needs) == {"b"}  # a leaves that room already
    assert line_up.update((A, B), needs) == set()
    line_up.start()
    smaller = needs | {"a": PlotRoom(10, 12, 5, 20)}
    assert line_up.update((A, B), smaller) == {"b"}  # a, drawn anew, leaves what it needs
    assert line_up.of("b").top == 12
    line_up.start()
    assert line_up.update((), {}) == {"b"}  # none is in line any more; a leaves its own room


def test_rounds_that_go_to_and_fro_come_to_an_end() -> None:
    """A graph that needs more room when it has less, and the other way round."""

    def contrary(least: PlotRoom) -> PlotRoom:
        return PlotRoom(top=40 if least.top < 30 else 20)

    line_up = LineUp()
    assert settle(line_up, {"a": contrary, "b": lambda _x: PlotRoom(top=25)}) <= MAX_ROUNDS + 1
    assert line_up.of("b").top == 40  # the larger room stays


def test_late_rounds_do_not_add_the_distance_of_a_title_again() -> None:
    """Rooms only grow in the late rounds, but no more than something needs."""
    line_up = LineUp()
    calls = 0

    def late(_least: PlotRoom) -> PlotRoom:
        nonlocal calls
        calls += 1
        return PlotRoom(top=5.0 + min(calls, 5), bottom=60, bottom_title=17)

    settle(line_up, {"a": late, "b": lambda _x: PlotRoom(top=1, bottom=20, bottom_title=18)})
    assert line_up.of("a").bottom == line_up.of("b").bottom == 61


def test_shares_are_the_same_whoever_asks_and_none_without_others() -> None:
    from tests.ui.lined_up_layout import graphs, lined_up_content

    panels, found = lined_up_content().layout.panels, graphs()
    estimates = Estimates()
    taken = estimates.shares_taken(panels, found)
    assert taken == estimates.shares_taken(panels, found)  # kept
    assert taken == Estimates().shares_taken(panels, found)
    assert taken["p2"][0] > 0.02 and taken["p0"][1] > 0.1  # labels of p0, slanted ones of p1
    assert estimates.shares_taken(panels[:1], found) == {"p0": (0.0, 0.0)}
