"""Annotations of a graph: the definition, where they are on the page, and how they change
(step 10.3)."""

import json
import math
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.annotations import (
    Align,
    Box,
    Outline,
    PageFrame,
    TextLine,
    anchored,
    draw_one,
    drawing,
    handles,
    is_hit,
    is_shown,
    lined_up,
    moved,
    new_across,
    new_annotation,
    snap_point,
    snap_shift,
    snapped,
    squared,
    text_box,
    with_handle,
    with_text_align,
)
from curvis.charts.axes import BAND_ALPHA, AxesLayout, AxisLayout, Tick
from curvis.charts.builder import default_spec, with_variant
from curvis.charts.richtext import Script, TextSpan
from curvis.charts.spec import (
    Anchor,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    ChartFamily,
    ChartSpec,
    ChartVariant,
    LineStyle,
    SeriesSpec,
    TextAlign,
    spec_from_json,
    spec_to_json,
)
from curvis.charts.warp import Warp
from curvis.core import (
    AddTable,
    Document,
    add_graph,
    delete_annotation,
    delete_annotations,
    set_annotation,
    set_annotations,
)
from curvis.core.commands import CommandError
from tests.unit.charts_tables import column_table

TEXT, ARROW, LINE, RECTANGLE, X_LINE, Y_LINE, X_BAND, Y_BAND = AnnotationKind
PLOT = Box(50, 20, 250, 120)
LINEAR = AxisLayout(0.0, 10.0, ())
PERCENT = AxisLayout(0.0, 100.0, ())
LOG = AxisLayout(-3.0, 2.0, (), log=True)
WARP = Warp.of(0.0, 100.0, 20.0, 80.0, None)
AXES = {
    "linear": LINEAR,
    "reversed": replace(LINEAR, reversed=True),
    "log": LOG,
    "log reversed": replace(LOG, reversed=True),
    "broken": replace(PERCENT, warp=WARP),
    "broken reversed": replace(PERCENT, warp=WARP, reversed=True),
}


def frame(x: AxisLayout = LINEAR, y: AxisLayout = PERCENT) -> PageFrame:
    return PageFrame((300.0, 150.0), PLOT, AxesLayout(x, y))


def spec(*annotations: Annotation) -> ChartSpec:
    return ChartSpec(
        table_id="t",
        family=ChartFamily.XY,
        variant=ChartVariant.SCATTER,
        series=(SeriesSpec("s", "#112233"),),
        annotations=annotations,
    )


# --- definition --------------------------------------------------------------------------


def test_a_new_annotation_is_anchored_to_the_data_by_default() -> None:
    assert Annotation(ARROW, 1, 2, 3, 4).anchor is Anchor.DATA


def test_json_round_trip_keeps_everything() -> None:
    styled = AnnotationStyle("#112233", 2.5, LineStyle.DASH, "#445566", 0.4, 14.0)
    graph = spec(
        Annotation(TEXT, 1, 2, text="IC50", spans=(TextSpan(2, 4, script=Script.SUB),)),
        Annotation(ARROW, 0.1, 0.2, 0.3, 0.4, anchor=Anchor.PAGE, style=styled),
        Annotation(RECTANGLE, 1, 2, 3, 4, style=replace(styled, line_style=LineStyle.NONE)),
        Annotation(LINE, -1e-9, 2e12, 3, 4),
        Annotation(X_LINE, 0, 0, style=styled),
        Annotation(Y_LINE, 0, -2.5),
        Annotation(X_BAND, 1, 0, 2, 0, style=replace(styled, line_style=LineStyle.NONE)),
        Annotation(Y_BAND, 0, 1e3, 0, 1e6),
    )
    assert spec_from_json(json.loads(json.dumps(spec_to_json(graph)))) == graph


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"kind": "circle"}, "annotation kind cannot be 'circle'"),
        ({"anchor": "legend"}, "annotation anchor cannot be 'legend'"),
        ({"points": [[1, 2]]}, "one point"),
        ({"points": [[1, 2], [3]]}, "one point"),
        ({"points": [[1, 2], ["a", 3]]}, "must be a number"),
        ({"style": {"color": "red"}}, "'red' is not #rrggbb"),
        ({"style": {"line_width": 0}}, "0.25 to 10 pt"),
        ({"style": {"fill_opacity": 2}}, "from 0 to 1"),
        ({"style": {"text_size": 1}}, "text size"),
        ({"style": {"line_style": "none"}}, "line"),
        ({"kind": "text", "points": [[1, 2]], "text": " "}, "needs a text"),
        ({"kind": "x-line", "points": [[1, 2]]}, "one point"),
        ({"kind": "x-line", "points": [[1]], "anchor": "page"}, "anchored to the data"),
        ({"kind": "y-line", "points": [[1]], "style": {"line_style": "none"}}, "can have no line"),
        ({"kind": "y-band", "points": [[1]]}, "a band two"),
        ({"kind": "y-band", "points": [[1], [1.0]]}, "two different values"),
    ],
)
def test_json_refuses_a_bad_annotation(change: dict[str, object], message: str) -> None:
    data = spec_to_json(spec(Annotation(ARROW, 1, 2, 3, 4)))
    data["annotations"][0].update(change)
    with pytest.raises(ValueError, match=message):
        spec_from_json(data)


def test_a_graph_refuses_the_same_annotation_twice() -> None:
    arrow = Annotation(ARROW, 1, 2, 3, 4)
    data = spec_to_json(spec(arrow))
    data["annotations"] *= 2
    with pytest.raises(ValueError, match="listed twice"):
        spec_from_json(data)


# --- places ------------------------------------------------------------------------------


def test_places_on_the_page() -> None:
    f = frame()
    assert f.to_page((0, 0), Anchor.DATA) == (50, 120)
    assert f.to_page((10, 100), Anchor.DATA) == (250, 20)
    assert f.to_page((0.5, 0.1), Anchor.PAGE) == (150, 15)
    assert frame(replace(LINEAR, reversed=True)).to_page((0, 0), Anchor.DATA) == (250, 120)
    x, _y = frame(LOG).to_page((0.1, 0), Anchor.DATA)
    assert x == pytest.approx(50 + 200 * 2 / 5)


@pytest.mark.parametrize("name", AXES)
@given(across=st.floats(0, 1))
def test_a_place_in_the_plot_comes_back(name: str, across: float) -> None:
    f = frame(AXES[name])
    at = (PLOT.left + across * PLOT.width, 60.0)
    value = f.from_page(at, Anchor.DATA)
    again = f.to_page(value, Anchor.DATA)
    if AXES[name].warp is not None and not any(p.contains(at) for p in f.parts):
        # In the gap: it goes to the nearer side.
        assert min(abs(again[0] - x) for p in f.parts for x in (p.left, p.right)) < 0.3
    else:
        assert math.dist(at, again) < 0.3  # points


def test_values_an_axis_has_no_place_for() -> None:
    f = frame(LOG)
    x, _y = f.to_page((0, 50), Anchor.DATA)
    assert x < -1000 and math.isfinite(x)
    assert not f.shows((-1, 50))
    broken = frame(y=replace(PERCENT, warp=WARP))
    assert not broken.shows((5, 50))
    assert broken.shows((5, 10)) and broken.shows((5, 90))
    assert len(broken.parts) == 2


# --- drawing -----------------------------------------------------------------------------


def test_a_text_on_data_shows_only_while_its_place_does() -> None:
    inside, outside = Annotation(TEXT, 5, 50, text="a"), Annotation(TEXT, 11, 50, text="a")
    assert [type(d) for d in draw_one(spec(), inside, frame())] == [TextLine]
    assert draw_one(spec(), outside, frame()) == []
    assert is_shown(spec(), inside, frame()) and not is_shown(spec(), outside, frame())


def test_the_last_annotation_is_drawn_on_top() -> None:
    first = Annotation(LINE, 1, 1, 2, 2, style=AnnotationStyle("#ff0000"))
    last = Annotation(LINE, 1, 1, 2, 2, style=AnnotationStyle("#0000ff"))
    drawn = drawing(spec(first, last), frame())
    assert [d.color for d in drawn] == ["#ff0000", "#0000ff"]


def test_shapes_on_data_are_cut_at_the_plot_and_those_on_the_page_are_not() -> None:
    on_data = Annotation(RECTANGLE, -5, -5, 50, 500)
    (shape,) = draw_one(spec(), on_data, frame())
    assert isinstance(shape, Outline) and shape.clip == (PLOT,)
    on_page = Annotation(RECTANGLE, 0.1, 0.1, 0.9, 0.9, anchor=Anchor.PAGE)
    (shape,) = draw_one(spec(), on_page, frame())
    assert isinstance(shape, Outline) and shape.clip is None


def test_a_line_to_a_far_place_is_cut_near_the_page() -> None:
    (line,) = draw_one(spec(), Annotation(LINE, -1e12, 50, 1e12, 50), frame())
    assert isinstance(line, Outline)
    assert all(-301 <= x <= 601 for x, _y in line.points)


def test_an_arrow_has_its_tip_at_its_second_point() -> None:
    line, head = draw_one(spec(), Annotation(ARROW, 1, 10, 9, 90), frame())
    assert isinstance(line, Outline) and isinstance(head, Outline)
    tip = frame().to_page((9, 90), Anchor.DATA)
    assert head.points[0] == pytest.approx(tip)
    assert math.dist(line.points[1], tip) > 1  # the line stops inside the head
    assert draw_one(spec(), Annotation(ARROW, 1, 1, 1, 1), frame()) == []  # no length


# --- picking and changing ----------------------------------------------------------------


def test_what_is_hit() -> None:
    f, graph = frame(), spec()
    line = Annotation(LINE, 0, 50, 10, 50)  # at y = 70 on the page
    assert is_hit(graph, line, f, (150, 73), 4)
    assert not is_hit(graph, line, f, (150, 80), 4)
    empty = Annotation(RECTANGLE, 2, 20, 8, 80)
    middle = f.to_page((5, 50), Anchor.DATA)
    assert not is_hit(graph, empty, f, middle, 4)
    assert is_hit(graph, empty, f, middle, 4, inside=True)
    assert is_hit(graph, empty, f, f.to_page((2, 50), Anchor.DATA), 4)
    filled = replace(empty, style=AnnotationStyle(fill="#ff0000"))
    assert is_hit(graph, filled, f, middle, 4)
    text = Annotation(TEXT, 5, 50, text="Peak")
    box = text_box(graph, text, f, 30)
    assert is_hit(graph, text, f, box.center, 4, width=30)
    assert not is_hit(graph, text, f, (box.right + 10, box.top), 4, width=30)


def test_a_text_on_several_lines() -> None:
    f, graph = frame(), spec()
    text = Annotation(TEXT, 5, 50, text="Peak\n\nat 5")
    first, last = draw_one(graph, text, f)  # the blank line draws nothing
    assert isinstance(first, TextLine) and isinstance(last, TextLine)
    assert first.x == last.x
    [alone] = draw_one(graph, replace(text, text="Peak"), f)
    assert alone == first
    box, line = (text_box(graph, replace(text, text=t), f, 30) for t in ("a\n\nb", "a"))
    step = (last.y - first.y) / 2
    assert step > line.height  # the lines are spaced
    assert box.height == pytest.approx(line.height + 2 * step)


def test_moving_keeps_the_coordinate_that_does_not_change() -> None:
    line = Annotation(LINE, 1.23456789, 50, 9.87654321, 50)
    down = moved(line, frame(), 0, 10)
    assert (down.x, down.x2) == (1.23456789, 9.87654321)
    assert (down.y, down.y2) == (40, 40)
    assert moved(line, frame(), 0, 0) == line


def test_handles_resize() -> None:
    f = frame()
    line = Annotation(LINE, 2, 50, 8, 50)
    assert len(handles(line, f)) == 2
    assert handles(Annotation(TEXT, 1, 1, text="a"), f) == ()
    end = with_handle(line, f, 1, f.to_page((9, 80), Anchor.DATA))
    assert (end.x, end.y, end.x2, end.y2) == (2, 50, 9, 80)
    level = with_handle(line, f, 1, (240, 73), straight=True)
    assert level.y2 == 50
    box = Annotation(RECTANGLE, 2, 20, 8, 80)
    for i, (x, y) in enumerate(handles(box, f)):
        changed = with_handle(box, f, i, (x + 1, y + 1))
        assert handles(changed, f)[i] == pytest.approx((x + 1, y + 1), abs=0.1)
        assert handles(changed, f)[(i + 2) % 4] == handles(box, f)[(i + 2) % 4]


def test_snapping() -> None:
    assert snapped((0, 0), (10, 1)) == pytest.approx((10, 0))
    x, y = snapped((0, 0), (10, 9))
    assert x == pytest.approx(y)
    assert squared((0, 0), (10, -4)) == (10, -10)


def test_changing_the_anchor_keeps_the_place() -> None:
    f = frame(LOG)
    arrow = Annotation(ARROW, 0.01, 20, 1, 60)
    on_page = anchored(arrow, f, Anchor.PAGE)
    assert on_page.anchor is Anchor.PAGE
    for a, b in zip(f.points(arrow), f.points(on_page), strict=True):
        assert math.dist(a, b) < 0.1
    back = anchored(on_page, f, Anchor.DATA)
    for a, b in zip(f.points(arrow), f.points(back), strict=True):
        assert math.dist(a, b) < 0.2
    assert anchored(arrow, f, Anchor.DATA) is arrow


def test_anchoring_one_outside_the_plot_to_the_data_brings_it_in() -> None:
    letter = Annotation(TEXT, 0.01, 0.01, anchor=Anchor.PAGE, text="A")
    on_data = anchored(letter, frame(), Anchor.DATA)
    assert is_shown(spec(), on_data, frame())


@pytest.mark.parametrize("kind", AnnotationKind)
@pytest.mark.parametrize("start", [(51, 21), (249, 119), (150, 70)])
def test_a_new_one_of_default_size_is_all_in_the_plot(
    kind: AnnotationKind, start: tuple[float, float]
) -> None:
    f = frame()
    new = new_annotation(kind, f, start, text="a" if kind is TEXT else "")
    assert new.anchor is Anchor.DATA
    assert all(PLOT.contains(p, slack=0.5) for p in f.points(new))


def test_a_new_one_outside_the_plot_is_anchored_to_the_page() -> None:
    assert new_annotation(TEXT, frame(), (5, 5), text="A").anchor is Anchor.PAGE


# --- in the document ---------------------------------------------------------------------


def test_bars_turned_on_their_side_take_their_annotations_along() -> None:
    table = column_table()
    on_data = Annotation(ARROW, 1, 50, 2, 80)
    on_page = replace(on_data, anchor=Anchor.PAGE, id="page")
    graph = replace(default_spec(table, ChartFamily.BAR), annotations=(on_data, on_page))
    turned = with_variant(graph, ChartVariant.HORIZONTAL_BAR, table)
    assert turned.annotations == (replace(on_data, x=50, y=1, x2=80, y2=2), on_page)
    assert with_variant(turned, ChartVariant.BAR, table).annotations == graph.annotations
    assert with_variant(graph, ChartVariant.BOX, table).annotations == graph.annotations


def test_commands_are_named_and_undone() -> None:
    doc, table = Document(), column_table()
    doc.execute(AddTable(table))
    graph = default_spec(table, ChartFamily.BAR)
    doc.execute(add_graph(doc, graph))
    text = Annotation(TEXT, 1, 50, text="A peak much longer than any summary wants to quote")
    names = []
    for command in (
        lambda: set_annotation(doc, graph.id, text),
        lambda: set_annotation(doc, graph.id, replace(text, x=2), "Move"),
        lambda: set_annotation(doc, graph.id, replace(text, anchor=Anchor.PAGE)),
        lambda: delete_annotation(doc, graph.id, text.id),
    ):
        doc.execute(command())
        names.append(doc.undo_stack.undo_text)
    assert [n.split(" ")[0] for n in names if n] == ["Add", "Move", "Anchor", "Delete"]
    assert names[2] is not None and names[2].endswith("to the page")
    assert names[0] is not None and "…" in names[0]
    assert doc.graph(graph.id).annotations == ()
    doc.undo()
    assert doc.graph(graph.id).annotation(text.id) is not None
    for _ in range(3):
        doc.undo()
    assert doc.graph(graph.id) == graph


def test_commands_refuse_what_is_not_there_or_not_valid() -> None:
    doc, table = Document(), column_table()
    doc.execute(AddTable(table))
    graph = default_spec(table, ChartFamily.BAR)
    doc.execute(add_graph(doc, graph))
    arrow = Annotation(ARROW, 1, 2, 3, 4)
    with pytest.raises(CommandError, match="no such graph"):
        set_annotation(doc, "?", arrow)
    with pytest.raises(CommandError, match="no such annotation"):
        delete_annotation(doc, graph.id, arrow.id)
    with pytest.raises(CommandError, match="must be numbers"):
        set_annotation(doc, graph.id, replace(arrow, x=math.nan))
    doc.execute(set_annotation(doc, graph.id, arrow))
    with pytest.raises(CommandError, match="not changed"):
        set_annotation(doc, graph.id, arrow)


# --- alignment ---------------------------------------------------------------------------


def width(_annotation: Annotation) -> float:
    return 30.0


def test_text_lines_align_at_their_place() -> None:
    f, graph = frame(), spec()
    text = Annotation(TEXT, 5, 50, text="Peak\nat 5")
    room = text_box(graph, text, f, 30)
    for align, share in ((TextAlign.CENTER, 0.5), (TextAlign.RIGHT, 1.0)):
        new = with_text_align(text, f, align, 30)
        box = text_box(graph, new, f, 30)
        assert (box.left, box.top) == (pytest.approx(room.left, abs=0.05), room.top)
        lines = draw_one(graph, new, f)
        assert [line.align for line in lines if isinstance(line, TextLine)] == [align] * 2
        x, _y = f.points(new)[0]
        assert x == pytest.approx(room.left + share * 30, abs=0.05)
        back = with_text_align(new, f, TextAlign.LEFT, 30)
        assert back.x == pytest.approx(text.x, abs=0.01)
        saved = replace(graph, annotations=(new,))
        assert spec_from_json(json.loads(json.dumps(spec_to_json(saved)))) == saved


@pytest.mark.parametrize("how", Align)
def test_annotations_line_up_with_each_other(how: Align) -> None:
    f, graph = frame(), spec()
    items = (
        Annotation(TEXT, 2, 90, text="Peak"),
        Annotation(ARROW, 4, 70, 7, 40),
        Annotation(RECTANGLE, 0.3, 0.8, 0.5, 0.9, anchor=Anchor.PAGE),
    )

    def side(annotation: Annotation) -> float:
        text = annotation.kind is TEXT
        points = f.points(annotation)
        box = text_box(graph, annotation, f, 30) if text else Box.around(points)
        return {
            Align.LEFT: box.left,
            Align.CENTER: box.center[0],
            Align.RIGHT: box.right,
            Align.TOP: box.top,
            Align.MIDDLE: box.center[1],
            Align.BOTTOM: box.bottom,
        }[how]

    before = [side(a) for a in items]
    after = lined_up(graph, items, f, how, width)
    sides = [side(a) for a in after]
    assert sides == pytest.approx([sides[0]] * 3, abs=0.1)
    if how in (Align.LEFT, Align.TOP):
        assert sides[0] == pytest.approx(min(before), abs=0.1)
    elif how in (Align.RIGHT, Align.BOTTOM):
        assert sides[0] == pytest.approx(max(before), abs=0.1)
    for old, new in zip(items, after, strict=True):  # the other direction is untouched
        across = how in (Align.LEFT, Align.CENTER, Align.RIGHT)
        index = 1 if across else 0
        assert [p[index] for p in f.points(new)] == pytest.approx(
            [p[index] for p in f.points(old)], abs=0.05
        )


def test_a_single_annotation_lines_up_in_the_plot_or_the_page() -> None:
    f, graph = frame(), spec()
    [text] = lined_up(graph, [Annotation(TEXT, 2, 90, text="n = 6")], f, Align.RIGHT, width)
    assert text_box(graph, text, f, 30).right == pytest.approx(f.plot.right, abs=0.05)
    panel = Annotation(TEXT, 0.5, 0.5, text="A", anchor=Anchor.PAGE)
    [text] = lined_up(graph, [panel], f, Align.LEFT, width)
    assert (text.x, text.y) == (0, 0.5)


def test_lining_up_with_a_line_across_the_plot_and_one_beside_it() -> None:
    f, graph = frame(), spec()
    across = Annotation(LINE, -1e4, 50, 1e4, 50)
    text = Annotation(TEXT, 5, 90, text="Peak")
    line, moved_text = lined_up(graph, [across, text], f, Align.LEFT, width)
    assert line == across  # as long as the plot
    assert f.points(moved_text)[0][0] == pytest.approx(f.plot.left, abs=0.05)
    beside = Annotation(TEXT, 0.02, 0.5, text="A", anchor=Anchor.PAGE)
    _panel, moved_text = lined_up(graph, [beside, text], f, Align.LEFT, width)
    assert moved_text.anchor is Anchor.PAGE  # the axes have no place there
    assert moved_text.x == pytest.approx(0.02) and is_shown(graph, moved_text, f)
    hidden = Annotation(TEXT, 50, 50, text="off the axis")
    assert lined_up(graph, [hidden], f, Align.LEFT, width) == (hidden,)


def test_several_annotations_change_in_one_step() -> None:
    doc = Document()
    table = column_table()
    doc.execute(AddTable(table, 0))
    graph = default_spec(table, ChartFamily.BAR)
    doc.execute(add_graph(doc, graph))
    items = (Annotation(ARROW, 1, 2, 3, 4), Annotation(TEXT, 1, 2, text="Peak"))
    doc.execute(set_annotations(doc, graph.id, items, "Add"))
    assert doc.undo_stack.undo_text == "Add 2 annotations"
    with pytest.raises(CommandError, match="annotations have not changed"):
        set_annotations(doc, graph.id, items)
    changed = replace(items[0], x=2)
    doc.execute(set_annotations(doc, graph.id, (changed, items[1]), "Align"))
    assert doc.undo_stack.undo_text == "Align arrow"  # the text was in place already
    doc.execute(delete_annotations(doc, graph.id, [a.id for a in items]))
    assert doc.graph(graph.id).annotations == ()
    assert doc.undo_stack.undo_text == "Delete 2 annotations"
    doc.undo_stack.undo()
    assert doc.graph(graph.id).annotations == (changed, items[1])


# --- lines and bands across the plot (step 10.3b) -----------------------------------------

TICKED = replace(LINEAR, low=-5.0, high=5.0, major=tuple(Tick(v, str(v)) for v in (-5, 0, 5)))


def ends(annotation: Annotation, on: PageFrame) -> list[tuple[tuple[float, float], ...]]:
    """The points of what is drawn for ``annotation``."""
    return [
        tuple(tuple(round(v, 6) for v in p) for p in shape.points)  # type: ignore[misc]
        for shape in draw_one(spec(annotation), annotation, on)
        if isinstance(shape, Outline)
    ]


def test_a_line_goes_across_the_whole_plot() -> None:
    assert ends(Annotation(X_LINE, 5, 0), frame()) == [((150, 20), (150, 120))]
    assert ends(Annotation(Y_LINE, 0, 25), frame()) == [((50, 95), (250, 95))]
    # On the edge of the plot it is drawn in full, not cut in half.
    [edge] = draw_one(spec(), Annotation(Y_LINE, 0, 0), frame())
    assert isinstance(edge, Outline) and edge.clip is None and edge.points[0][1] == 120


@pytest.mark.parametrize(
    ("axis", "value"), [("linear", -1.0), ("linear", 10.1), ("log", 0.0), ("broken", 50.0)]
)
def test_a_line_shows_only_where_the_axis_does(axis: str, value: float) -> None:
    line = Annotation(X_LINE, value, 0)
    assert ends(line, frame(AXES[axis])) == []
    assert not is_shown(spec(line), line, frame(AXES[axis]))


def test_a_band_is_cut_at_the_plot_and_at_a_break() -> None:
    plain = AnnotationStyle(line_style=LineStyle.NONE)
    band = Annotation(X_BAND, 8, 0, 1e9, 0, style=plain)
    assert ends(band, frame()) == [((210, 20), (250, 20), (250, 120), (210, 120))]
    assert ends(replace(band, x=11), frame()) == []
    broken = AXES["broken"]
    across = Annotation(Y_BAND, 0, 10, 0, 90, style=plain)
    lower, upper = ends(across, frame(y=broken))
    gap_start, gap_end = WARP.gap  # in percent of a plot 100 pt high
    pieces = sorted((lower, upper), key=lambda points: points[0][1])
    assert max(p[1] for p in pieces[0]) == pytest.approx(120 - gap_end)
    assert min(p[1] for p in pieces[1]) == pytest.approx(120 - gap_start)
    assert ends(Annotation(Y_BAND, 0, 30, 0, 70, style=plain), frame(y=broken)) == []  # all skipped
    # A line in the other direction has a piece in each part.
    assert len(ends(Annotation(X_LINE, 5, 0), frame(y=broken))) == 2


def test_bands_are_drawn_behind_and_the_rest_over_the_data() -> None:
    plain = AnnotationStyle(line_style=LineStyle.NONE)
    graph = spec(Annotation(X_BAND, 1, 0, 2, 0, style=plain), Annotation(Y_LINE, 0, 50))
    [band] = drawing(graph, frame(), behind=True)
    [line] = drawing(graph, frame())
    assert isinstance(band, Outline) and band.closed and band.fill == "#000000"  # light grey
    assert band.fill_alpha == BAND_ALPHA
    assert isinstance(line, Outline) and not line.closed and line.color == "#000000"
    dark = replace(graph, palette=replace(graph.palette, page="#101010", ink="#eeeeee"))
    [line] = drawing(dark, frame())
    assert isinstance(line, Outline) and line.color == "#eeeeee"  # black would not show


def test_the_edges_of_a_band_can_have_lines() -> None:
    edged = Annotation(Y_BAND, 0, 50, 0, 200, style=AnnotationStyle(line_style=LineStyle.DOT))
    drawn = draw_one(spec(), edged, frame())
    assert len(drawn) == 2  # the fill and the edge the axis shows
    assert isinstance(drawn[1], Outline) and drawn[1].points == ((50, 70), (250, 70))


def test_moving_changes_the_one_value_and_stays_in_the_plot() -> None:
    line = Annotation(X_LINE, 5, 0)
    assert moved(line, frame(), 20, 30).points == ((6, 0),)
    assert moved(line, frame(), 0, 30) == line
    assert moved(line, frame(), 1e4, 0).x == 10
    band = Annotation(Y_BAND, 0, 10, 0, 30)
    assert moved(band, frame(), 5, -20).values == (30, 50)
    assert is_shown(spec(), moved(band, frame(), 0, 1e4), frame())
    assert anchored(band, frame(), Anchor.PAGE) is band


def test_the_handles_move_a_line_and_the_edges_of_a_band() -> None:
    line, band = Annotation(Y_LINE, 0, 50), Annotation(X_BAND, 2, 0, 4, 0)
    assert handles(line, frame()) == ((50, 70), (250, 70))
    assert with_handle(line, frame(), 1, (0, 45)).values == (75,)
    assert handles(band, frame()) == ((90, 70), (130, 70))
    assert with_handle(band, frame(), 1, (170, 0)).values == (2, 6)
    assert with_handle(band, frame(), 0, (170, 0)).values == (6, 4)  # past the other one
    assert with_handle(band, frame(), 0, (130, 0)) == band  # on it: nothing would be left


def test_snapping_to_the_ticks() -> None:
    on = frame(TICKED)
    assert snap_point(spec(), X_LINE, on, (153, 60), 5) == (150, 60)
    assert snap_point(spec(), X_LINE, on, (157, 60), 5) == (157, 60)
    assert snap_point(spec(), LINE, on, (153, 60), 5) == (153, 60)
    band = Annotation(X_BAND, 1, 0, 3, 0)  # at 170 and 210
    assert snap_shift(spec(), band, on, -17, 4, 5) == (-20, 4)  # its left edge on 0
    assert snap_shift(spec(), band, on, 37, 4, 5) == (40, 4)  # its right edge on 5
    assert snap_shift(spec(), band, frame(), 37, 4, 5) == (37, 4)  # no ticks


def test_bands_snap_halfway_between_the_names_of_a_category_axis() -> None:
    table = column_table()
    graph = default_spec(table, ChartFamily.BAR)
    names = AxisLayout(-0.5, 3.5, tuple(Tick(float(i), "abcd"[i]) for i in range(4)))
    on = frame(names)
    assert snap_point(graph, X_BAND, on, (102, 60), 5)[0] == pytest.approx(100)  # 0.5
    assert snap_point(graph, Y_BAND, on, (102, 60), 5) == (102, 60)


def test_a_new_line_without_a_place_is_at_0_if_it_can_be() -> None:
    line = new_across(spec(), X_LINE, frame(TICKED))
    assert line.values == (0,) and line.style.line_style is LineStyle.DASH
    # At the end of an axis it would be hidden under the axis line.
    assert new_across(spec(), Y_LINE, frame()).values == (50,)
    assert new_across(spec(), X_LINE, frame(LOG)).x > 0


@pytest.mark.parametrize("name", AXES)
@pytest.mark.parametrize("kind", [X_BAND, Y_BAND])
def test_a_new_band_goes_up_and_shows(kind: AnnotationKind, name: str) -> None:
    on = frame(AXES[name], AXES[name])
    band = new_across(spec(), kind, on)
    assert band.values[0] < band.values[1]
    assert band.style.line_style is LineStyle.NONE
    assert is_shown(spec(), band, on)


def test_a_new_line_outside_the_plot_is_brought_in() -> None:
    line = new_annotation(X_LINE, frame(), (10, 10))
    assert line.anchor is Anchor.DATA and line.values == (0,)
    drawn = new_annotation(X_BAND, frame(), (90, 30), (90, 90))  # no width: a default one
    assert drawn.values == (2, 5)


def test_lines_and_bands_turn_with_the_bars() -> None:
    table = column_table()
    upright = replace(
        default_spec(table, ChartFamily.BAR),
        annotations=(Annotation(Y_LINE, 0, 5), Annotation(X_BAND, 0.5, 0, 1.5, 0)),
    )
    lying = with_variant(upright, ChartVariant.HORIZONTAL_BAR, table)
    assert [(a.kind, a.values) for a in lying.annotations] == [
        (X_LINE, (5,)),
        (Y_BAND, (0.5, 1.5)),
    ]
    back = with_variant(lying, ChartVariant.BAR, table)
    assert back.annotations == upright.annotations


def test_lining_up_never_puts_a_line_on_the_page() -> None:
    line, other = Annotation(X_LINE, 5, 0), Annotation(ARROW, 1, 10, 3, 90)
    for how in Align:
        after, _other = lined_up(spec(line, other), (line, other), frame(), how, width)
        assert after.anchor is Anchor.DATA and is_shown(spec(), after, frame())
