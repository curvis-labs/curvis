"""The layout spec, and how its panels are lettered, lined up, spaced and snapped."""

from __future__ import annotations

import itertools
import json
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.annotations import Align, Box
from curvis.charts.arrange import (
    GAP_MM,
    Direction,
    Place,
    Snap,
    aligned,
    around,
    distributed,
    free_place,
    letters,
    resized,
    snap_letter,
    snap_move,
    snap_resize,
    touched,
)
from curvis.charts.layout import (
    MIN_PANEL_MM,
    LayoutSpec,
    LetterStyle,
    PageSize,
    Panel,
    layout_from_json,
    layout_to_json,
)
from curvis.charts.spec import Anchor, Annotation, AnnotationKind, TextStyle


def panel(x: float, y: float, width: float = 40.0, height: float = 30.0, name: str = "") -> Panel:
    return Panel("graph", x, y, width, height, id=name or f"{x},{y}")


def lettering(*panels: Panel, style: LetterStyle = LetterStyle.UPPER) -> dict[str, str]:
    return letters(LayoutSpec("F", panels=panels, letter_style=style))


panels_drawn = st.lists(
    st.tuples(st.floats(-50, 300), st.floats(-50, 300), st.floats(10, 200), st.floats(10, 200)),
    min_size=1,
    max_size=8,
).map(lambda boxes: [Panel("g", *box, id=str(i)) for i, box in enumerate(boxes)])


# --- the spec ----------------------------------------------------------------------------


def test_page_sizes() -> None:
    for size in (PageSize.SINGLE, PageSize.DOUBLE, PageSize.A4, PageSize.LETTER):
        assert LayoutSpec("F", *size.size_mm).page_size is size
    assert LayoutSpec("F").page_size is PageSize.DOUBLE
    assert LayoutSpec("F", 85.0, 200.0).page_size is PageSize.SINGLE  # any height
    assert LayoutSpec("F", 210.0, 200.0).page_size is PageSize.CUSTOM


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": " "}, "needs a name"),
        ({"width": 5.0}, "a page is"),
        ({"height": float("nan")}, "a page is"),
        ({"panels": (panel(0, 0, 5.0),)}, "a panel is"),
        ({"panels": (panel(float("inf"), 0),)}, "too far"),
        ({"panels": (panel(0, 0), panel(0, 0))}, "listed twice"),
        ({"font": "comic"}, "font"),
        ({"letter_text": TextStyle()}, "text size"),
        ({"annotations": (Annotation(AnnotationKind.LINE, 0, 0, 1, 1),)}, "to the page"),
        ({"annotations": (Annotation(AnnotationKind.X_LINE, 0, 0),)}, "to the page"),
        ({"annotations": (Annotation(AnnotationKind.TEXT, 0, 0, anchor=Anchor.PAGE),)}, "text"),
    ],
)
def test_what_is_not_a_layout_is_refused(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        LayoutSpec(**{"name": "F", **changes})  # type: ignore[arg-type]


def test_json_round_trip() -> None:
    note = Annotation(AnnotationKind.RECTANGLE, 0.1, 0.2, 0.3, 0.4, anchor=Anchor.PAGE)
    layout = LayoutSpec(
        "F", 85.0, 100.0, (panel(1.5, 2), replace(panel(9, 9), lettered=False)), annotations=(note,)
    )
    assert layout_from_json(json.loads(json.dumps(layout_to_json(layout)))) == layout


def test_another_page_size_leaves_everything_where_it_is() -> None:
    line = Annotation(AnnotationKind.LINE, 0.25, 0.5, 0.5, 1.0, anchor=Anchor.PAGE)
    layout = LayoutSpec("F", 180.0, 120.0, (panel(100, 0, 60),), annotations=(line,))
    small = layout.with_page(90.0, 60.0)
    assert small.panels == layout.panels
    [moved_line] = small.annotations
    assert (moved_line.x * 90, moved_line.y * 60) == (45.0, 60.0)
    assert (moved_line.x2 * 90, moved_line.y2 * 60) == (90.0, 120.0)
    assert small.off_page == layout.panels and layout.off_page == ()


# --- letters -----------------------------------------------------------------------------


def test_letters_go_along_the_rows() -> None:
    grid = [panel(50, 32, name="d"), panel(0, 30, name="c"), panel(50, 0), panel(0, 3)]
    assert lettering(*grid) == {"0,3": "A", "50,0": "B", "c": "C", "d": "D"}


def test_a_tall_panel_beside_two_others() -> None:
    top, low = panel(0, 0, name="top"), panel(0, 34, name="low")
    tall = panel(50, 0, height=64, name="tall")
    assert lettering(low, tall, top) == {"top": "A", "tall": "B", "low": "C"}
    left = [
        panel(0, 0, height=64, name="tall"),
        panel(50, 0, name="top"),
        panel(50, 31, name="low"),
    ]
    assert lettering(*left) == {"tall": "A", "top": "B", "low": "C"}


def test_letter_styles_and_a_panel_left_out() -> None:
    row = [panel(0, 0), replace(panel(50, 0), lettered=False), panel(100, 0)]
    assert lettering(*row) == {"0,0": "A", "100,0": "B"}
    assert list(lettering(*row, style=LetterStyle.LOWER).values()) == ["a", "b"]
    assert list(lettering(*row, style=LetterStyle.PARENTHESES).values()) == ["(a)", "(b)"]
    assert lettering(*row, style=LetterStyle.NONE) == {}
    many = lettering(*(panel(0, 40 * i, name=str(i)) for i in range(28)))
    assert many["25"] == "Z" and many["27"] == "AB"


@given(panels_drawn)
def test_every_panel_gets_its_own_letter(panels: list[Panel]) -> None:
    found = lettering(*panels)
    assert set(found) == {p.id for p in panels}
    assert len(set(found.values())) == len(panels)


# --- several panels ----------------------------------------------------------------------


def test_align() -> None:
    panels = (panel(0, 0, 40, 30), panel(20, 50, 60, 20))
    assert [p.x for p in aligned(panels, Align.LEFT)] == [0, 0]
    assert [p.x for p in aligned(panels, Align.CENTER)] == [20, 10]
    assert [p.x for p in aligned(panels, Align.RIGHT)] == [40, 20]
    assert [p.y for p in aligned(panels, Align.TOP)] == [0, 0]
    assert [p.y for p in aligned(panels, Align.MIDDLE)] == [20, 25]
    assert [p.y for p in aligned(panels, Align.BOTTOM)] == [40, 50]
    assert [p.y for p in aligned(panels, Align.LEFT)] == [0, 50]


def test_distribute() -> None:
    panels = (panel(100, 0, 20), panel(0, 5, 10), panel(12, 9, 30))
    across = distributed(panels, Direction.HORIZONTAL)
    assert [p.x for p in across] == [100, 0, 40]  # gaps of 30, in the order they are in
    assert [p.y for p in across] == [0, 5, 9]
    assert distributed(panels[:2], Direction.HORIZONTAL) == panels[:2]
    down = distributed((panel(0, 0), panel(0, 31), panel(0, 90)), Direction.VERTICAL)
    assert [p.y for p in down] == [0, 45, 90]


@given(panels_drawn, st.sampled_from(Direction))
def test_distributing_makes_equal_gaps(panels: list[Panel], way: Direction) -> None:
    result = distributed(panels, way)
    assert [(p.id, p.width, p.height) for p in result] == [
        (p.id, p.width, p.height) for p in panels
    ]
    if len(panels) < 3:
        return
    across = way is Direction.HORIZONTAL
    was = sorted(panels, key=lambda p: (p.x, p.right) if across else (p.y, p.bottom))
    ordered = [next(r for r in result if r.id == p.id) for p in was]
    gaps = [b.x - a.right if across else b.y - a.bottom for a, b in itertools.pairwise(ordered)]
    assert max(gaps) - min(gaps) < 1e-6


def test_a_selection_rectangle_picks_what_it_touches() -> None:
    panels = (panel(0, 0), panel(50, 0), panel(0, 40))
    assert touched(panels, Box(35, 10, 55, 20)) == panels[:2]
    assert touched(panels, Box(41, 0, 49, 100)) == ()
    assert touched(panels, Box(-5, -5, 200, 200)) == panels
    assert touched(panels, Box(10, 10, 10.5, 10.5)) == panels[:1]  # inside one


def test_new_panels_go_where_there_is_room() -> None:
    layout = LayoutSpec("F")
    for want in ((0, 0), (90 + GAP_MM, 0), (0, 50 + GAP_MM), (90 + GAP_MM, 50 + GAP_MM)):
        width = 90 if want[0] == 0 else 86
        place = free_place(layout, width, 50)
        assert place == want
        layout = layout.with_panels([panel(*place, width, 50)])
    assert free_place(layout, 90, 50) == (45, 35)  # full: the middle
    tight = LayoutSpec("F", panels=(panel(0, 0, 180, 58),))
    assert free_place(tight, 88, 60) == (0, 58)  # no room for the gap
    # The gap beside is kept where only the one above has no room.
    tight = LayoutSpec("F", panels=(panel(0, 0, 180, 58), panel(0, 58, 88, 60)))
    assert free_place(tight, 88, 60) == (92, 58)


# --- snapping and resizing ---------------------------------------------------------------


PAGE = (180.0, 120.0)


def place(x: float, y: float, width: float = 40.0, height: float = 30.0) -> Place:
    return Place(Box(x, y, x + width, y + height))


def test_snap_to_the_page_and_other_panels() -> None:
    snap = snap_move(place(1, 119 - 30), [], PAGE, 2)
    assert (snap.dx, snap.dy) == (-1, 1)
    assert (snap.x_guides, snap.y_guides) == ((0.0,), (120.0,))
    other = place(0, 0)
    beside = snap_move(place(45, 0.5), [other], PAGE, 2)
    assert (beside.dx, beside.dy) == (GAP_MM - 5, -0.5)
    assert snap_move(place(60, 45), [other], PAGE, 2) == snap_move(place(60, 45), [], PAGE, 2)
    middle = snap_move(place(71, 46), [], PAGE, 2)
    assert (middle.dx, middle.dy) == (-1, -1) and middle.x_guides == (90.0,)


def test_a_letter_snaps_to_its_corner_and_to_other_letters() -> None:
    own = panel(50, 40)
    back = snap_letter((51, 39), own, [(0, 0)], 2)
    assert (back.dx, back.dy) == (-1, 1)
    assert (back.x_guides, back.y_guides) == ((50.0,), (40.0,))
    beside = snap_letter((45, 1), own, [(0, 0), (100, 0)], 2)  # level with the others
    assert (beside.dx, beside.dy) == (0, -1) and beside.x_guides == ()
    assert snap_letter((45, 30), own, [(0, 0)], 2) == Snap()


def test_axis_lines_snap_to_axis_lines() -> None:
    """Two plots line up although the tick labels beside them are not as wide."""
    other = Place(Box(0, 0, 80, 50), Box(15, 5, 75, 40))
    moving = Place(Box(6, 60, 86, 110), Box(16, 65, 81, 100))
    snap = snap_move(moving, [other], PAGE, 2)
    assert snap.dx == -1 and snap.x_guides == (15.0,)
    # An axis line does not snap to the edge of a panel.
    edge = Place(Box(30, 60, 110, 110), Box(80.5, 65, 100, 100))
    assert snap_move(edge, [Place(other.box)], PAGE, 1).dx == 0


def test_snapping_while_resizing_moves_only_the_dragged_edges() -> None:
    other = place(0, 0, 90, 50)
    snap = snap_resize(place(0, 54, 89, 40), (1, 0), [other], PAGE, 2)
    assert (snap.dx, snap.dy) == (1, 0) and snap.x_guides == (90.0,)
    assert snap_resize(place(1, 54, 60, 40), (1, 1), [], PAGE, 2).dx == 0


@given(panels_drawn, st.floats(0, 5))
def test_a_snap_is_never_farther_than_its_reach(panels: list[Panel], reach: float) -> None:
    first, *others = [place(p.x, p.y, p.width, p.height) for p in panels]
    snap = snap_move(first, others, PAGE, reach)
    assert abs(snap.dx) <= reach and abs(snap.dy) <= reach
    if snap.x_guides:
        box = first.moved(snap.dx, snap.dy).box
        edges = (box.left, box.center[0], box.right)
        assert all(min(abs(e - g) for e in edges) < 1e-4 for g in snap.x_guides)


def test_resize() -> None:
    start = panel(20, 20)
    assert resized(start, (1, 1), 5, -5) == replace(start, width=45, height=25)
    assert resized(start, (-1, 0), 5, 99) == replace(start, x=25, width=35)
    small = resized(start, (-1, -1), 100, 100)  # the other corner stays
    assert (small.right, small.bottom) == (start.right, start.bottom)
    assert small.width == small.height == MIN_PANEL_MM
    assert around([start, small]) == Box(20, 20, 60, 50)
