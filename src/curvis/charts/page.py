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
from curvis.charts.axes import AxesLayout, AxisLayout
from curvis.charts.colors import CURVIS
from curvis.charts.fonts import chart_font_info
from curvis.charts.layout import LayoutSpec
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


__all__ = ("PT_PER_MM", "letter_lines", "page_frame", "page_spec", "with_page_spec")
