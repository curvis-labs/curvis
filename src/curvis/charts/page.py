"""What is drawn over the graphs of a layout: the letters of its panels and its annotations
(SPEC.md, Layouts).

The annotations of a layout are those of a graph, anchored to the page, so everything in
:mod:`curvis.charts.annotations` works on them, with two stand-ins: :func:`page_spec` is a
graph without data that holds them, with the font and the text size of the layout, and
:func:`page_frame` is its page. Places are in points there; those of a layout are in mm.

No Qt and no Matplotlib: the page on screen and the export draw what this module gives.
"""

from __future__ import annotations

from dataclasses import replace

from curvis.charts.annotations import Box, PageFrame, TextLine
from curvis.charts.arrange import letters
from curvis.charts.axes import AxesLayout, AxisLayout, LetterCorner
from curvis.charts.colors import CURVIS
from curvis.charts.fonts import chart_font_info
from curvis.charts.layout import LayoutSpec, LetterStyle
from curvis.charts.richtext import Run
from curvis.charts.spec import DEFAULT_TEXT_SIZE, ChartFamily, ChartSpec, ChartVariant

PT_PER_MM = 72 / 25.4


def page_spec(layout: LayoutSpec) -> ChartSpec:
    """The annotations of ``layout`` as those of a graph without data."""
    return ChartSpec(
        table_id="",
        family=ChartFamily.XY,
        variant=ChartVariant.SCATTER,
        font=layout.font,
        text_size=layout.text_size,
        annotations=layout.annotations,
        id=layout.id,
    )


def with_page_spec(layout: LayoutSpec, spec: ChartSpec) -> LayoutSpec:
    """``layout`` with the annotations of ``spec``, its :func:`page_spec` as it was changed."""
    return replace(layout, annotations=spec.annotations)


def page_frame(layout: LayoutSpec) -> PageFrame:
    """The page of ``layout``, in points."""
    width, height = layout.width * PT_PER_MM, layout.height * PT_PER_MM
    axis = AxisLayout(0.0, 1.0, ())  # never used: nothing is anchored to data
    return PageFrame((width, height), Box(0, 0, width, height), AxesLayout(axis, axis), blank=True)


def letter_lines(layout: LayoutSpec) -> list[TextLine]:
    """The letters of the panels: each with the top of its line in the upper left corner of
    its panel."""
    look = layout.letter_text
    size = DEFAULT_TEXT_SIZE if look.size is None else look.size
    down = chart_font_info(layout.font).ascent_em * size
    written = letters(layout)
    return [
        TextLine(
            (Run(written[panel.id], look.bold, look.italic),),
            panel.x * PT_PER_MM,
            panel.y * PT_PER_MM + down,
            size,
            CURVIS.ink,
        )
        for panel in layout.panels
        if panel.id in written
    ]


LETTER_GAP_PT = 2.0
"""Kept clear under and beside the letter of a panel."""


def letter_corners(layout: LayoutSpec) -> dict[str, LetterCorner]:
    """The corner of each panel (by id) that its letter covers, in points. The graph in the
    panel stays out of it. All letters of a layout are equally high here, so that panels side
    by side stay alike."""
    look = layout.letter_text
    size = DEFAULT_TEXT_SIZE if look.size is None else look.size
    font = chart_font_info(layout.font)
    # Capitals stand on the baseline; "(a)" and "g" reach below it.
    below = 0.0 if layout.letter_style is LetterStyle.UPPER else font.descent_em
    height = (font.ascent_em + below) * size + LETTER_GAP_PT
    return {
        panel_id: LetterCorner(_letter_width_em(text) * size + LETTER_GAP_PT, height)
        for panel_id, text in letters(layout).items()
    }


def _letter_width_em(text: str) -> float:
    """The width of ``text`` in ems, rather too much: a bold W is almost 1 em wide."""
    return sum(0.4 if c in "()" else 1.0 for c in text)


__all__ = (
    "LETTER_GAP_PT",
    "PT_PER_MM",
    "letter_corners",
    "letter_lines",
    "page_frame",
    "page_spec",
    "with_page_spec",
)
