"""Formatted titles in the export: a Matplotlib text drawn as runs of
:mod:`curvis.charts.richtext`.

Matplotlib draws a text in one font. A formatted title or axis title keeps its Matplotlib
``Text`` (so the layout engine places and measures it as before), with the class swapped
for :class:`RichText` by :func:`set_rich`:

- its text is the plain text of its lines, one per line;
- when Matplotlib measures a line (``matplotlib.text._get_text_metrics_with_cache``), it
  gets the line's width as its runs are placed (:func:`~curvis.charts.richtext.place_line`)
  and its extent above and below the baseline
  (:func:`~curvis.charts.richtext.line_extent`), so alignment, rotation and the
  constrained layout work on the formatted line;
- it draws each run where it is placed, in its own size, weight and style.

The Graph panel draws the same runs at the same places (``ChartTitle``, ``RichLabel``).

Matplotlib is imported inside the functions (CLAUDE.md rule 9).
"""

from __future__ import annotations

import functools
import math
import threading
from collections.abc import Sequence
from typing import Any

from curvis.charts.fonts import ChartFont
from curvis.charts.richtext import Run, line_extent, place_line, plain_text

_current = threading.local()
"""The rich text being laid out on this thread, if any."""


def em_px(text: Any) -> float:
    """Pixels per em of ``text``'s font size, at its figure's dpi."""
    size: float = text.get_fontproperties().get_size_in_points()
    dpi: float = text.get_figure(root=True).dpi
    return size * dpi / 72.0


def measure_with(renderer: Any, prop: Any, em: float) -> Any:
    """A :data:`~curvis.charts.richtext.Measure` in ems of ``prop``'s size (``em`` pixels),
    measuring with ``renderer`` (as Matplotlib measures a line of plain text)."""

    @functools.cache
    def measure(text: str, bold: bool, italic: bool, scale: float) -> float:
        if not text:
            return 0.0
        run = run_prop(prop, bold, italic, scale)
        width, _h, _d = renderer.get_text_width_height_descent(text, run, ismath=False)
        return float(width) / em

    return measure


def run_prop(prop: Any, bold: bool, italic: bool, scale: float) -> Any:
    run = prop.copy()
    run.set_size(prop.get_size_in_points() * scale)
    run.set_weight("bold" if bold else "normal")
    run.set_style("italic" if italic else "normal")
    return run


@functools.cache
def _install() -> None:
    """Let Matplotlib measure the lines of a :class:`RichText` as formatted (once)."""
    import matplotlib.text

    mtext: Any = matplotlib.text  # a private function, untyped
    original = mtext._get_text_metrics_with_cache

    def metrics(renderer: Any, text: str, fontprop: Any, ismath: Any, dpi: float) -> Any:
        rich = getattr(_current, "text", None)
        if rich is not None:
            found = rich.line_metrics(renderer, text)
            if found is not None:
                return found
        return original(renderer, text, fontprop, ismath, dpi)

    mtext._get_text_metrics_with_cache = metrics


@functools.cache
def _rich_class() -> type[Any]:
    from matplotlib.text import Text

    base: Any = Text  # Matplotlib's private attributes, untyped

    class RichText(base):  # type: ignore[misc]
        rich_lines: tuple[tuple[Run, ...], ...] = ()
        font: ChartFont | None = None
        plain_height = False

        def line_metrics(self, renderer: Any, line: str) -> tuple[float, float, float] | None:
            """(width, height, descent) in pixels of the line whose plain text is ``line``,
            or None if this text has no such line."""
            for runs in self.rich_lines:
                if plain_text(runs) == line:
                    return self._metrics(renderer, runs)
            return None

        def _metrics(self, renderer: Any, runs: Sequence[Run]) -> tuple[float, float, float]:
            assert self.font is not None
            em = em_px(self)
            _placed, width = place_line(runs, measure_with(renderer, self._fontproperties, em))
            if self.plain_height:
                # Matplotlib's height of a line of plain text without tall letters.
                _w, height, below = renderer.get_text_width_height_descent(
                    "lp", self._fontproperties, ismath=False
                )
                return width * em, height, below
            ascent, descent = line_extent(runs, self.font.ascent_em, self.font.descent_em)
            return width * em, (ascent + descent) * em, descent * em

        def _get_layout(self, renderer: Any) -> Any:
            before = getattr(_current, "text", None)
            _current.text = self
            try:
                return super()._get_layout(renderer)
            finally:
                _current.text = before

        def draw(self, renderer: Any) -> None:
            if renderer is not None:
                self._renderer = renderer
            if not self.get_visible() or not self.rich_lines:
                return
            import matplotlib.colors as mcolors

            renderer.open_group("text", self.get_gid())
            _bbox, info, _ = self._get_layout(renderer)
            posx, posy = self.get_transform().transform(
                (float(self.convert_xunits(self._x)), float(self.convert_yunits(self._y)))
            )
            _w, canvas_h = renderer.get_canvas_width_height()
            gc = renderer.new_gc()
            gc.set_foreground(mcolors.to_rgba(self.get_color()), isRGBA=True)
            gc.set_alpha(self.get_alpha())
            gc.set_antialiased(self._antialiased)
            self._set_gc_clip(gc)
            angle = self.get_rotation()
            cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            em = em_px(self)
            measure = measure_with(renderer, self._fontproperties, em)
            for runs, (_line, _wad, (x, y)) in zip(self.rich_lines, info, strict=True):
                placed, _width = place_line(runs, measure)
                for part in placed:
                    # An SVG viewer drops the spaces a text starts with: start after them.
                    shown = part.text.lstrip(" ")
                    if not shown:
                        continue
                    look = (part.bold, part.italic, part.scale)
                    spaces = measure(part.text, *look) - measure(shown, *look)
                    along, up = (part.x + spaces) * em, part.rise * em
                    px = posx + x + along * cos - up * sin
                    py = posy + y + along * sin + up * cos
                    if renderer.flipy():
                        py = canvas_h - py
                    prop = run_prop(self._fontproperties, part.bold, part.italic, part.scale)
                    renderer.draw_text(gc, px, py, shown, prop, angle, ismath=False)
            gc.restore()
            renderer.close_group("text")
            self.stale = False

    return RichText


def set_rich(
    text: Any, lines: Sequence[Sequence[Run]], font: ChartFont, *, plain_height: bool = False
) -> None:
    """Draw ``text`` (a Matplotlib ``Text``) as the formatted ``lines``. ``plain_height``:
    a line is as high as plain text whatever it holds (a legend's rows are evenly spaced,
    with room for a superscript between them)."""
    _install()
    if not isinstance(text, _rich_class()):
        text.__class__ = _rich_class()
    text.rich_lines = tuple(tuple(line) for line in lines)
    text.font = font
    text.plain_height = plain_height
    text.set_text("\n".join(plain_text(line) for line in text.rich_lines))


__all__ = ("measure_with", "set_rich")
