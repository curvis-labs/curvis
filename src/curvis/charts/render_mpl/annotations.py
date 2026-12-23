"""The annotations of a graph in the export: one Matplotlib artist over the whole figure,
and one behind the data for the bands.

It draws what :mod:`curvis.charts.annotations` says, as the Graph panel does
(``render_qt.annotations``). Where the plot is on the page is only known once the layout
engine has run, so the places are worked out when the figure is drawn.

Matplotlib is imported inside the functions (CLAUDE.md rule 9).
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

from curvis.charts.annotations import (
    DASHES,
    Box,
    Outline,
    PageFrame,
    TextLine,
    drawing,
)
from curvis.charts.axes import AxesLayout
from curvis.charts.fonts import chart_font_info
from curvis.charts.richtext import is_formatted, plain_text
from curvis.charts.spec import ChartSpec

if TYPE_CHECKING:
    from matplotlib.axes import Axes


@functools.cache
def _artist_class() -> type[Any]:
    from matplotlib.artist import Artist

    class Annotations(Artist):
        def __init__(
            self, ax: Axes, spec: ChartSpec, layout: AxesLayout, *, behind: bool = False
        ) -> None:
            super().__init__()
            self.ax, self.spec, self.layout, self.behind = ax, spec, layout, behind
            self.set_zorder(0.1 if behind else 1000)  # 0.1: under the gridlines
            self.set_in_layout(False)  # over the graph: no room of its own

        def page_frame(self) -> PageFrame:
            fig: Any = self.ax.figure
            pt = 72 / fig.dpi
            width, height = fig.bbox.width * pt, fig.bbox.height * pt
            box = self.ax.bbox
            plot = Box(box.x0 * pt, height - box.y1 * pt, box.x1 * pt, height - box.y0 * pt)
            return PageFrame((width, height), plot, self.layout)

        def draw(self, renderer: Any) -> None:
            if not self.get_visible():
                return
            frame = self.page_frame()
            for shape in drawing(self.spec, frame, behind=self.behind):
                if isinstance(shape, TextLine):
                    self._text(renderer, shape, frame)
                else:
                    self._outline(renderer, shape, frame)
            self.stale = False

        def _px(self, x: float, y: float, frame: PageFrame) -> tuple[float, float]:
            scale = self.ax.figure.dpi / 72
            return x * scale, (frame.page[1] - y) * scale

        def _outline(self, renderer: Any, shape: Outline, frame: PageFrame) -> None:
            from matplotlib.colors import to_rgba
            from matplotlib.patches import PathPatch
            from matplotlib.path import Path
            from matplotlib.transforms import Bbox, IdentityTransform

            points = [self._px(x, y, frame) for x, y in shape.points]
            path = Path([*points, points[0]] if shape.closed else points, closed=shape.closed)
            for clip in shape.clip or (None,):
                patch = PathPatch(
                    path,
                    facecolor="none"
                    if shape.fill is None
                    else to_rgba(shape.fill, shape.fill_alpha),
                    edgecolor="none" if shape.color is None else shape.color,
                    linewidth=shape.width,
                    linestyle=(0, DASHES[shape.style]) if shape.style in DASHES else "-",
                    capstyle="butt",
                    joinstyle="miter",
                    transform=IdentityTransform(),
                )
                patch.set_figure(self.ax.figure)
                if clip is not None:
                    x0, y0 = self._px(clip.left, clip.bottom, frame)
                    x1, y1 = self._px(clip.right, clip.top, frame)
                    patch.set_clip_box(Bbox([[x0, y0], [x1, y1]]))
                patch.draw(renderer)

        def _text(self, renderer: Any, line: TextLine, frame: PageFrame) -> None:
            from matplotlib.text import Text
            from matplotlib.transforms import IdentityTransform

            first = line.runs[0] if line.runs else None
            # One font for the whole text: as Matplotlib draws any other.
            whole = first if len(line.runs) == 1 and first and first.script == "normal" else None
            text = Text(
                *self._px(line.x, line.y, frame),
                plain_text(line.runs),
                color=line.color,
                fontsize=line.size,
                fontweight="bold" if whole is not None and whole.bold else "normal",
                fontstyle="italic" if whole is not None and whole.italic else "normal",
                verticalalignment="baseline",
                horizontalalignment=line.align.value,
                transform=IdentityTransform(),
            )
            text.set_figure(self.ax.figure)
            if whole is None and is_formatted(line.runs):
                from curvis.charts.render_mpl.rich import set_rich

                set_rich(text, [line.runs], chart_font_info(self.spec.font))
            text.draw(renderer)

    return Annotations


def add_annotations(ax: Axes, spec: ChartSpec, layout: AxesLayout) -> None:
    """Draw the annotations of ``spec`` over the figure of ``ax``, and its bands behind the
    data."""
    if any(a.kind.is_band for a in spec.annotations):
        ax.add_artist(_artist_class()(ax, spec, layout, behind=True))
    if any(not a.kind.is_band for a in spec.annotations):
        figure: Any = ax.figure
        figure.add_artist(_artist_class()(ax, spec, layout))


__all__ = ("add_annotations",)
