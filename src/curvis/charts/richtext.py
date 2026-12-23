"""Formatted text on graphs: superscript, subscript, bold and italic parts of a title.

A title is stored as its plain text and a tuple of :class:`TextSpan`, each marking a part
of it (by character offsets) as bold, italic, superscript or subscript. Text outside every
span is plain. Formatting never comes from codes typed in the text (SPEC.md, Graphs), so
"a_b" or "$5" is drawn as typed.

Both renderers lay formatted text out with the functions here, so it lands on the same
pixels on screen and in an export: :func:`wrap_runs` breaks it into lines no wider than
the plot, :func:`place_line` puts each part of a line at its place along it and above or
below its baseline, and :func:`line_extent` says how far a line reaches above and below
its baseline. The renderers only measure plain pieces of text with their own font engine
(both on the same font file) and draw them.

No Qt and no Matplotlib: the chart spec imports this module.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum

SCRIPT_SCALE = 0.7
"""A superscript or subscript is this many times the size of the text around it."""
SUPER_RISE_EM = 0.36
"""A superscript's baseline is this many ems (of the text around it) above the line's."""
SUB_DROP_EM = 0.16
"""A subscript's baseline is this many ems below the line's."""


class Script(StrEnum):
    NORMAL = "normal"
    SUPER = "super"
    SUB = "sub"


@dataclass(frozen=True)
class TextSpan:
    """Characters ``start`` to ``end`` (not included) of a text, formatted."""

    start: int
    end: int
    bold: bool = False
    italic: bool = False
    script: Script = Script.NORMAL

    @property
    def plain(self) -> bool:
        return not (self.bold or self.italic) and self.script is Script.NORMAL


@dataclass(frozen=True)
class Run:
    """A piece of text with one format."""

    text: str
    bold: bool = False
    italic: bool = False
    script: Script = Script.NORMAL

    def same_format(self, other: Run) -> bool:
        return (self.bold, self.italic, self.script) == (other.bold, other.italic, other.script)


@dataclass(frozen=True)
class Placed:
    """A run of a line, placed: ``x`` along the line and ``rise`` above its baseline (both
    in ems of the line's text size), drawn at ``scale`` times that size."""

    text: str
    bold: bool
    italic: bool
    scale: float
    x: float
    rise: float


type Measure = Callable[[str, bool, bool, float], float]
"""The width of a text, in ems of the line's text size, drawn bold or not, italic or not,
at a scale of that size."""


def spans_problem(text: str, spans: Sequence[TextSpan]) -> str | None:
    """Why ``spans`` cannot format ``text``, or None."""
    end = 0
    for span in spans:
        if not 0 <= span.start < span.end <= len(text):
            return "a formatted part must lie within its text"
        if span.start < end:
            return "formatted parts must be in order and not overlap"
        if span.plain:
            return "a formatted part must have a format"
        end = span.end
    return None


def runs_of(text: str, spans: Sequence[TextSpan] = ()) -> tuple[Run, ...]:
    """``text`` cut into runs of one format each (adjacent runs differ)."""
    runs: list[Run] = []
    at = 0
    for span in spans:
        if span.start > at:
            runs.append(Run(text[at : span.start]))
        runs.append(Run(text[span.start : span.end], span.bold, span.italic, span.script))
        at = span.end
    if at < len(text):
        runs.append(Run(text[at:]))
    return merge(runs)


def spans_of(runs: Sequence[Run]) -> tuple[str, tuple[TextSpan, ...]]:
    """The text and spans of ``runs`` (the inverse of :func:`runs_of`)."""
    spans: list[TextSpan] = []
    at = 0
    for run in merge(runs):
        end = at + len(run.text)
        if not Run("").same_format(run):
            spans.append(TextSpan(at, end, run.bold, run.italic, run.script))
        at = end
    return "".join(r.text for r in runs), tuple(spans)


def merge(runs: Sequence[Run]) -> tuple[Run, ...]:
    """``runs`` without empty ones, adjacent runs of the same format joined."""
    merged: list[Run] = []
    for run in runs:
        if not run.text:
            continue
        if merged and merged[-1].same_format(run):
            last = merged[-1]
            merged[-1] = Run(last.text + run.text, last.bold, last.italic, last.script)
        else:
            merged.append(run)
    return tuple(merged)


def is_formatted(runs: Sequence[Run]) -> bool:
    """True if some run has a format (the renderers draw plain text as before)."""
    return any(not Run("").same_format(r) for r in runs)


def plain_text(runs: Sequence[Run]) -> str:
    return "".join(r.text for r in runs)


def with_style(runs: Sequence[Run], bold: bool, italic: bool) -> tuple[Run, ...]:
    """``runs`` with every run also bold and/or italic (the text style of an element)."""
    if not (bold or italic):
        return tuple(runs)
    return merge([Run(r.text, r.bold or bold, r.italic or italic, r.script) for r in runs])


def slice_runs(runs: Sequence[Run], start: int, end: int) -> tuple[Run, ...]:
    """Characters ``start`` to ``end`` (not included) of ``runs``, with their formats."""
    sliced: list[Run] = []
    at = 0
    for run in runs:
        text = run.text[max(start - at, 0) : max(end - at, 0)]
        sliced.append(Run(text, run.bold, run.italic, run.script))
        at += len(run.text)
    return merge(sliced)


# --- lines -------------------------------------------------------------------------------


def _words(runs: Sequence[Run]) -> list[tuple[Run, ...]]:
    """The words of ``runs`` (split at white space, which a word never holds)."""
    words: list[list[Run]] = []
    current: list[Run] = []
    for run in runs:
        piece = ""
        for char in run.text:
            if char.isspace():
                if piece:
                    current.append(Run(piece, run.bold, run.italic, run.script))
                    piece = ""
                if current:
                    words.append(current)
                    current = []
            else:
                piece += char
        if piece:
            current.append(Run(piece, run.bold, run.italic, run.script))
    if current:
        words.append(current)
    return [merge(w) for w in words]


def _join(words: Sequence[tuple[Run, ...]]) -> tuple[Run, ...]:
    """``words`` on one line, a space between each two (in the format of the first's end,
    or plain where a superscript or subscript ends, so the space is full width)."""
    runs: list[Run] = []
    for i, word in enumerate(words):
        if i:
            last = runs[-1]
            space = Run(" ", last.bold, last.italic) if last.script is Script.NORMAL else Run(" ")
            runs.append(space)
        runs.extend(word)
    return merge(runs)


def runs_width(runs: Sequence[Run], measure: Measure) -> float:
    """The width of ``runs`` on one line, in ems."""
    return sum(measure(r.text, r.bold, r.italic, _scale(r)) for r in runs)


def _scale(run: Run) -> float:
    return 1.0 if run.script is Script.NORMAL else SCRIPT_SCALE


def _rise(run: Run) -> float:
    if run.script is Script.SUPER:
        return SUPER_RISE_EM
    if run.script is Script.SUB:
        return -SUB_DROP_EM
    return 0.0


ELLIPSIS = "…"


def _shorten(runs: tuple[Run, ...], width: float, measure: Measure) -> tuple[Run, ...]:
    """``runs`` whole if they fit in ``width`` ems, otherwise their longest beginning that
    fits with an ellipsis after it (as :func:`curvis.charts.axes.shorten_to_fit`)."""
    if runs_width(runs, measure) <= width:
        return runs
    flat = [(c, r) for r in runs for c in r.text]

    def beginning(n: int) -> tuple[Run, ...]:
        chars = flat[:n]
        while chars and chars[-1][0].isspace():
            chars.pop()
        pieces = [Run(c, r.bold, r.italic, r.script) for c, r in chars]
        last = pieces[-1] if pieces else Run("")
        pieces.append(Run(ELLIPSIS, last.bold, last.italic, last.script))
        return merge(pieces)

    low, high = 0, len(flat) - 1
    while low < high:
        middle = (low + high + 1) // 2
        if runs_width(beginning(middle), measure) <= width:
            low = middle
        else:
            high = middle - 1
    return beginning(low)


def wrap_runs(runs: Sequence[Run], width: float, measure: Measure) -> tuple[tuple[Run, ...], ...]:
    """``runs`` broken into lines no wider than ``width`` ems, between words, filling each
    line before starting the next (as :func:`curvis.charts.axes.wrap_to_fit`): a word
    wider than ``width`` gets a line of its own, shortened with an ellipsis."""
    words = _words(runs)
    if not words:
        return ()
    whole = _join(words)
    if runs_width(whole, measure) <= width:
        return (whole,)
    lines: list[tuple[Run, ...]] = []
    line: list[tuple[Run, ...]] = []
    for word in words:
        if not line or runs_width(_join([*line, word]), measure) <= width:
            line.append(word)
            continue
        lines.append(_join(line))
        line = [word]
    lines.append(_join(line))
    return tuple(_shorten(line, width, measure) for line in lines)


def one_line(runs: Sequence[Run]) -> tuple[Run, ...]:
    """``runs`` on one line, white space between words as one space (an axis title)."""
    return _join(_words(runs))


def typed_lines(runs: Sequence[Run]) -> tuple[tuple[Run, ...], ...]:
    """``runs`` broken where a line break was typed, each line as :func:`one_line`; a blank
    line is empty, and blank lines at the start and the end are left out."""
    lines: list[list[Run]] = [[]]
    for run in runs:
        first, *rest = run.text.split("\n")
        lines[-1].append(Run(first, run.bold, run.italic, run.script))
        lines.extend([Run(text, run.bold, run.italic, run.script)] for text in rest)
    placed = [one_line(line) for line in lines]
    shown = [i for i, line in enumerate(placed) if line]
    return tuple(placed[shown[0] : shown[-1] + 1]) if shown else ()


def place_line(runs: Sequence[Run], measure: Measure) -> tuple[tuple[Placed, ...], float]:
    """Each run of a line at its place, and the line's width (in ems)."""
    placed: list[Placed] = []
    x = 0.0
    for run in runs:
        scale = _scale(run)
        placed.append(Placed(run.text, run.bold, run.italic, scale, x, _rise(run)))
        x += measure(run.text, run.bold, run.italic, scale)
    return tuple(placed), x


def line_extent(runs: Sequence[Run], ascent_em: float, descent_em: float) -> tuple[float, float]:
    """How far a line of ``runs`` reaches above and below its baseline, in ems: the font's
    line (``ascent_em`` and ``descent_em``, as Matplotlib lays out a line of plain text),
    or further where a superscript or subscript reaches past it."""
    ascent, descent = ascent_em, descent_em
    for run in runs:
        scale = _scale(run)
        rise = _rise(run)
        ascent = max(ascent, rise + scale * ascent_em)
        descent = max(descent, -rise + scale * descent_em)
    return ascent, descent


__all__ = (
    "Placed",
    "Run",
    "Script",
    "TextSpan",
    "is_formatted",
    "line_extent",
    "one_line",
    "place_line",
    "plain_text",
    "runs_of",
    "slice_runs",
    "spans_of",
    "spans_problem",
    "typed_lines",
    "with_style",
    "wrap_runs",
)
