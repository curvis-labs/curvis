"""The layout spec: a page with several graphs, for a figure, as plain data (SPEC.md,
Layouts).

A :class:`LayoutSpec` is what the document stores for a layout: the size of its page, the
graphs on it (:class:`Panel`), how the panels are lettered and the annotations over them.
A panel names its graph and holds its place and size on the page; it holds no copy of the
graph, so a layout always shows the graphs as they are. A graph is drawn at the size of
its panel, not at its own size, so its text and lines keep theirs.

Places and sizes are in **millimetres** from the top left corner of the page, y down.
Annotations are the ones of a graph, anchored to the page
(:attr:`~curvis.charts.spec.Anchor.PAGE`): their places are shares of it.

Like chart specs, layouts are frozen: a change makes a new one. How panels are lettered,
lined up and snapped is in :mod:`curvis.charts.arrange`. No Qt here: the document model
imports this module.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from curvis.analysis.anchored import ValueRef
from curvis.charts.fonts import DEFAULT_FONT, FONTS
from curvis.charts.images import (
    FULL,
    MIN_IMAGE_MM,
    Crop,
    crop_from_json,
    crop_problem,
    crop_to_json,
)
from curvis.charts.spec import (
    DEFAULT_TEXT_SIZE,
    MAX_TEXT_SIZE,
    MIN_TEXT_SIZE,
    Anchor,
    Annotation,
    TextStyle,
    _bool,
    _enum,
    _list,
    _num,
    _obj,
    _str,
    annotation_from_json,
    annotation_problem,
    annotation_to_json,
)
from curvis.data.ids import new_id

MIN_PAGE_MM, MAX_PAGE_MM = 20.0, 1200.0
"""The shortest and the longest side of a page (A0 is 1189 mm high)."""
MIN_PANEL_MM = 10.0
"""The shortest side of a panel."""
FAR_MM = 10 * MAX_PAGE_MM
"""How far from the corner of the page a panel can be."""
DEFAULT_LETTER_TEXT = TextStyle(12.0, bold=True)
"""How the letter of a panel looks until it is changed: 12 pt, bold."""


class PageSize(StrEnum):
    """The page sizes offered. A column page has the width of a column of a journal and
    any height."""

    SINGLE = "single"
    DOUBLE = "double"
    A4 = "a4"
    LETTER = "letter"
    CUSTOM = "custom"

    @property
    def label(self) -> str:
        return _PAGE_LABELS[self]

    @property
    def size_mm(self) -> tuple[float, float]:
        """Width and height a new page of this size has."""
        return _PAGE_SIZES[self]


_PAGE_LABELS = {
    PageSize.SINGLE: "Single column",
    PageSize.DOUBLE: "Double column",
    PageSize.A4: "A4",
    PageSize.LETTER: "Letter",
    PageSize.CUSTOM: "Custom",
}
_PAGE_SIZES = {
    PageSize.SINGLE: (85.0, 120.0),
    PageSize.DOUBLE: (180.0, 120.0),
    PageSize.A4: (210.0, 297.0),
    PageSize.LETTER: (215.9, 279.4),
    PageSize.CUSTOM: (180.0, 120.0),
}


class LetterStyle(StrEnum):
    """How the panels are lettered."""

    UPPER = "upper"
    LOWER = "lower"
    PARENTHESES = "parentheses"
    NONE = "none"

    @property
    def label(self) -> str:
        return {"upper": "A", "lower": "a", "parentheses": "(a)", "none": "None"}[self.value]

    def written(self, letter: str) -> str:
        """``letter`` (a capital) as this style writes it."""
        if self is LetterStyle.NONE:
            return ""
        if self is LetterStyle.UPPER:
            return letter
        return letter.lower() if self is LetterStyle.LOWER else f"({letter.lower()})"


@dataclass(frozen=True)
class Panel:
    """A graph or an image on a layout, with its place and size on the page in mm."""

    graph_id: str
    """"" for an image."""
    x: float
    y: float
    width: float
    height: float
    lettered: bool = True
    """False leaves it out of the letters: the next panel gets the letter it would have."""
    image_id: str = ""
    """The image it shows in place of a graph."""
    crop: Crop = FULL
    """The part of the image that is shown. The panel has its proportions."""
    letter_x: float = 0.0
    """How far the letter was moved from the upper left corner of the panel, in mm. It goes
    where the panel goes."""
    letter_y: float = 0.0
    line_up: bool = True
    """False leaves its plot where it would be without the others, also when the layout
    lines plots up (:attr:`LayoutSpec.line_up`). Nothing for an image."""
    id: str = field(default_factory=new_id)

    @property
    def letter_moved(self) -> bool:
        """Whether the letter was moved out of its corner."""
        return (self.letter_x, self.letter_y) != (0.0, 0.0)

    @property
    def min_side(self) -> float:
        """The shortest a side can be, in mm."""
        return MIN_IMAGE_MM if self.image_id else MIN_PANEL_MM

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height


@dataclass(frozen=True)
class LayoutSpec:
    """A layout as the document stores it."""

    name: str
    width: float = 180.0
    """Of the page, in mm."""
    height: float = 120.0
    panels: tuple[Panel, ...] = ()
    """The last one is on top."""
    letter_style: LetterStyle = LetterStyle.UPPER
    letter_text: TextStyle = DEFAULT_LETTER_TEXT
    font: str = DEFAULT_FONT
    """Id of the font of the letters and the annotations. Graphs keep their own."""
    text_size: float = DEFAULT_TEXT_SIZE
    """Of a text annotation without a size of its own, in points."""
    annotations: tuple[Annotation, ...] = ()
    """Anchored to the page, drawn over the panels, the last on top."""
    line_up: bool = True
    """Graphs whose panels share an edge have that side of their plots in line
    (:mod:`curvis.charts.line_up`)."""
    id: str = field(default_factory=new_id)

    def __post_init__(self) -> None:
        problem = layout_problem(self)
        if problem is not None:
            raise ValueError(problem)

    @property
    def page_size(self) -> PageSize:
        """Which of the sizes offered the page has: a column page may have any height."""
        for size in (PageSize.A4, PageSize.LETTER):
            if (self.width, self.height) == size.size_mm:
                return size
        for size in (PageSize.SINGLE, PageSize.DOUBLE):
            if self.width == size.size_mm[0]:
                return size
        return PageSize.CUSTOM

    @property
    def graph_ids(self) -> tuple[str, ...]:
        """The graphs on the page, each once."""
        return tuple(dict.fromkeys(p.graph_id for p in self.panels if p.graph_id))

    @property
    def image_ids(self) -> tuple[str, ...]:
        """The images on the page, each once."""
        return tuple(dict.fromkeys(p.image_id for p in self.panels if p.image_id))

    @property
    def value_refs(self) -> tuple[ValueRef, ...]:
        """The calculated values its annotations use, each once."""
        return tuple(dict.fromkeys(ref for a in self.annotations for ref in a.refs))

    def panel(self, panel_id: str) -> Panel | None:
        return next((p for p in self.panels if p.id == panel_id), None)

    def with_panels(self, panels: Sequence[Panel]) -> LayoutSpec:
        """A copy with each of ``panels`` in place of the one with its id, or added."""
        new = {p.id: p for p in panels}
        kept = [new.pop(p.id, p) for p in self.panels]
        return replace(self, panels=(*kept, *new.values()))

    def without_panels(self, panel_ids: Collection[str]) -> LayoutSpec:
        return replace(self, panels=tuple(p for p in self.panels if p.id not in panel_ids))

    def without_graphs(self, graph_ids: Collection[str]) -> LayoutSpec:
        """A copy without the panels of ``graph_ids`` (itself if it has none)."""
        kept = tuple(p for p in self.panels if p.graph_id not in graph_ids)
        return self if len(kept) == len(self.panels) else replace(self, panels=kept)

    def without_images(self, image_ids: Collection[str]) -> LayoutSpec:
        """A copy without the panels of ``image_ids`` (itself if it has none)."""
        kept = tuple(p for p in self.panels if p.image_id not in image_ids)
        return self if len(kept) == len(self.panels) else replace(self, panels=kept)

    def with_page(self, width: float, height: float) -> LayoutSpec:
        """A copy with another page size. Panels and annotations stay where they are, in mm
        from the top left corner."""
        across, down = self.width / width, self.height / height
        annotations = tuple(
            replace(a, x=a.x * across, y=a.y * down, x2=a.x2 * across, y2=a.y2 * down)
            for a in self.annotations
        )
        return replace(self, width=width, height=height, annotations=annotations)

    @property
    def off_page(self) -> tuple[Panel, ...]:
        """The panels that reach past the page."""
        slack = 0.01
        return tuple(
            p
            for p in self.panels
            if p.x < -slack
            or p.y < -slack
            or p.right > self.width + slack
            or p.bottom > self.height + slack
        )


def page_problem(width: float, height: float) -> str | None:
    """Why a page cannot have this size (in mm), or None."""
    if not all(math.isfinite(v) and MIN_PAGE_MM <= v <= MAX_PAGE_MM for v in (width, height)):
        return f"a page is {MIN_PAGE_MM:g} to {MAX_PAGE_MM:g} mm wide and high"
    return None


def panel_problem(panel: Panel) -> str | None:
    """Why ``panel`` is not valid, or None."""
    if not all(math.isfinite(v) and abs(v) <= FAR_MM for v in (panel.x, panel.y)):
        return "a panel is too far from the page"
    if not all(math.isfinite(v) and abs(v) <= FAR_MM for v in (panel.letter_x, panel.letter_y)):
        return "a letter is too far from its panel"
    if bool(panel.graph_id) == bool(panel.image_id):
        return "a panel shows a graph or an image"
    least, slack = panel.min_side, 1e-6
    if not all(least - slack <= v <= MAX_PAGE_MM + slack for v in (panel.width, panel.height)):
        return f"a panel is {least:g} to {MAX_PAGE_MM:g} mm wide and high"
    return crop_problem(panel.crop)


def layout_problem(layout: LayoutSpec) -> str | None:
    """Why ``layout`` is not a valid layout, or None."""
    if not layout.name.strip():
        return "a layout needs a name"
    problem = page_problem(layout.width, layout.height)
    if problem is not None:
        return problem
    if len({p.id for p in layout.panels}) != len(layout.panels):
        return "a panel is listed twice"
    for panel in layout.panels:
        problem = panel_problem(panel)
        if problem is not None:
            return problem
    if layout.font not in FONTS:
        return f"unknown chart font {layout.font!r}"
    for size in (layout.text_size, layout.letter_text.size):
        if size is None or not MIN_TEXT_SIZE <= size <= MAX_TEXT_SIZE:
            return f"text size must be from {MIN_TEXT_SIZE:g} to {MAX_TEXT_SIZE:g} points"
    if len({a.id for a in layout.annotations}) != len(layout.annotations):
        return "an annotation is listed twice"
    for annotation in layout.annotations:
        if annotation.kind.across is not None or annotation.anchor is not Anchor.PAGE:
            return "an annotation on a layout is anchored to the page"
        problem = annotation_problem(annotation)
        if problem is not None:
            return problem
    return None


# --- JSON --------------------------------------------------------------------------------


def layout_to_json(layout: LayoutSpec) -> dict[str, Any]:
    text = layout.letter_text
    return {
        "id": layout.id,
        "name": layout.name,
        "width": layout.width,
        "height": layout.height,
        "panels": [
            {
                "id": p.id,
                "graph_id": p.graph_id,
                "image_id": p.image_id,
                "crop": crop_to_json(p.crop),
                "x": p.x,
                "y": p.y,
                "width": p.width,
                "height": p.height,
                "lettered": p.lettered,
                "letter_x": p.letter_x,
                "letter_y": p.letter_y,
                "line_up": p.line_up,
            }
            for p in layout.panels
        ],
        "letter_style": layout.letter_style.value,
        "letter_text": {"size": text.size, "bold": text.bold, "italic": text.italic},
        "font": layout.font,
        "text_size": layout.text_size,
        "annotations": [annotation_to_json(a) for a in layout.annotations],
        "line_up": layout.line_up,
    }


def layout_from_json(data: Any) -> LayoutSpec:
    """The layout :func:`layout_to_json` stored. Raises ``ValueError`` if it is not valid."""
    obj = _obj(data, "layout")
    text = _obj(obj.get("letter_text"), "letter_text")
    return LayoutSpec(
        name=_str(obj.get("name"), "layout name"),
        width=_num(obj.get("width"), "page width"),
        height=_num(obj.get("height"), "page height"),
        panels=tuple(_panel_from_json(p) for p in _list(obj.get("panels"), "panels")),
        letter_style=_enum(LetterStyle, obj.get("letter_style"), "letter_style"),
        letter_text=TextStyle(
            _num(text.get("size"), "letter size"),
            _bool(text.get("bold"), "letter bold"),
            _bool(text.get("italic"), "letter italic"),
        ),
        font=_str(obj.get("font"), "layout font"),
        text_size=_num(obj.get("text_size"), "layout text_size"),
        annotations=tuple(
            annotation_from_json(a) for a in _list(obj.get("annotations"), "annotations")
        ),
        line_up=_bool(obj.get("line_up"), "layout line_up"),
        id=_str(obj.get("id"), "layout id"),
    )


def _panel_from_json(data: Any) -> Panel:
    obj = _obj(data, "panel")
    return Panel(
        graph_id=_str(obj.get("graph_id"), "panel graph_id"),
        x=_num(obj.get("x"), "panel x"),
        y=_num(obj.get("y"), "panel y"),
        width=_num(obj.get("width"), "panel width"),
        height=_num(obj.get("height"), "panel height"),
        lettered=_bool(obj.get("lettered"), "panel lettered"),
        image_id=_str(obj.get("image_id"), "panel image_id"),
        crop=crop_from_json(obj.get("crop")),
        letter_x=_num(obj.get("letter_x"), "panel letter_x"),
        letter_y=_num(obj.get("letter_y"), "panel letter_y"),
        line_up=_bool(obj.get("line_up"), "panel line_up"),
        id=_str(obj.get("id"), "panel id"),
    )
