"""Annotations of a graph: the definition, where they are on the page, and how they change
(step 10.3)."""

import json
import math
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curvis.charts.annotations import (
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
    moved,
    new_annotation,
    snapped,
    squared,
    text_box,
    with_handle,
)
from curvis.charts.axes import AxesLayout, AxisLayout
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
    spec_from_json,
    spec_to_json,
)
from curvis.charts.warp import Warp
from curvis.core import (
    AddTable,
    Document,
    add_graph,
    delete_annotation,
    set_annotation,
)
from curvis.core.commands import CommandError
from tests.unit.charts_tables import column_table

TEXT, ARROW, LINE, RECTANGLE = AnnotationKind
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
