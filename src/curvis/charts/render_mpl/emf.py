"""A graph or layout as an enhanced metafile (EMF): the sharp picture that a figure has in a
Word or PowerPoint document.

A Matplotlib renderer collects what is drawn (:class:`_Page`), and :meth:`_Page.metafile`
writes it: lines, areas and letters as shapes, photos as pixels. Letters are shapes, so the
figure looks right without the graph's font.

EMF has no transparent colours (EMF+ has, but Word does not save it to PDF reliably). Where
something transparent is drawn, the metafile gets a small image of what the page looks like
there at that moment, at up to :data:`IMAGE_DPI`; what is drawn later is again drawn as shapes
on top. So the picture never looks different from the export.
"""

from __future__ import annotations

import io
import math
import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import numpy.typing as npt

from curvis.charts.images import MM_PER_INCH
from curvis.charts.render_mpl.export import COPY_DPI, CopiedGraph, ExportFormat, _save
from curvis.charts.render_mpl.figure import chart_rc, make_figure
from curvis.charts.render_mpl.layout_export import (
    LayoutContent,
    _figures,
    _own_size,
    _picture,
    _save_png,
    copy_dpi,
    draw_pixels,
)
from curvis.ole.emf import SMOOTH_PICTURES, bitmap, metafile, picture_record, record

if TYPE_CHECKING:
    from matplotlib.figure import Figure

    from curvis.charts.data import ChartData
    from curvis.charts.spec import ChartSpec

UNITS_PER_INCH = 2400
"""How fine the coordinates are; less for a page of more than :data:`MOST_UNITS`."""
MOST_UNITS = 32_000
"""Of a page: the older kind of metafile Windows makes of this one has 16-bit coordinates."""
IMAGE_DPI = 600
"""The most that an image of a transparent area has."""
PHOTO_DPI = COPY_DPI
"""The most that a photo on a layout has, as in a copied drawing."""
IMAGE_PIXELS = 40_000_000
"""The most that an image of the whole page would have."""
MOST_BYTES = 32_000_000
"""A picture with more shapes than this becomes one image."""

type Rect = tuple[float, float, float, float]
"""Left, top, right and bottom in units."""
type RGBA = tuple[float, float, float, float]
type Floats = npt.NDArray[np.float64]

_BEZIER_TO, _LINE_TO = 5, 6
_FILL_MODE, _SAVE, _RESTORE, _CLIP_RECT = 19, 33, 34, 30
_MOVE, _BEGIN, _END, _CLOSE = 27, 59, 60, 61
_FILL, _STROKE, _CLIP_PATH = 62, 64, 67
_SELECT, _BRUSH, _DELETE, _PEN = 37, 39, 40, 95
_WINDING, _AND, _GEOMETRIC = 2, 1, 0x10000
_NO_BRUSH, _NO_PEN = 0x80000005, 0x80000008
_CAPS = {"round": 0, "projecting": 0x100, "butt": 0x200}
_JOINS = {"round": 0, "bevel": 0x1000, "miter": 0x2000}
_OBJECT = 1
"""The number of the one pen or brush in use."""


@dataclass(frozen=True)
class _Shape:
    """A path in units, filled or drawn as a line."""

    points: Floats
    codes: npt.NDArray[np.uint8]
    color: RGBA
    clip: Rect
    clip_path: tuple[Floats, npt.NDArray[np.uint8]] | None = None
    width: float = 0.0
    """Of the line, in units; 0: the path is filled."""
    cap: str = "butt"
    join: str = "round"

    @property
    def is_clear(self) -> bool:
        return self.color[3] < 1

    @property
    def box(self) -> Rect:
        """What it covers, at the most."""
        reach = self.width * 2  # sharp corners stick out
        low, high = self.points.min(axis=0) - reach, self.points.max(axis=0) + reach
        return _common((low[0], low[1], high[0], high[1]), self.clip)


@dataclass(frozen=True)
class _Image:
    """Pixels (red, green, blue, alpha; the top row first) in a rectangle."""

    pixels: npt.NDArray[np.uint8]
    box: Rect

    @property
    def is_clear(self) -> bool:
        return bool((self.pixels[..., 3] < 255).any())


def _common(a: Rect, b: Rect) -> Rect:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def _is_empty(box: Rect) -> bool:
    return box[0] >= box[2] or box[1] >= box[3]


def _holds(outer: Rect, inner: Rect) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and outer[2] >= inner[2]
        and outer[3] >= inner[3]
    )


class _Page:
    """What is drawn on a page of ``width`` × ``height`` inches, from the bottom up."""

    def __init__(self, width: float, height: float) -> None:
        self.dpi = min(UNITS_PER_INCH, math.floor(MOST_UNITS / max(width, height)))
        self.width = max(1, round(width * self.dpi))
        self.height = max(1, round(height * self.dpi))
        self.items: list[_Shape | _Image] = []

    @property
    def whole(self) -> Rect:
        return 0.0, 0.0, float(self.width), float(self.height)

    def add(self, item: _Shape | _Image) -> None:
        if not _is_empty(_common(item.box, self.whole)):
            self.items.append(item)

    def draw(self, figure: Figure, box: Rect | None = None) -> None:
        """Draw ``figure`` in ``box`` (default: the page), which has its size."""
        figure.set_dpi(self.dpi)
        figure.draw(_renderer_class()(self, box or self.whole))

    # --- the metafile --------------------------------------------------------------------

    def metafile(self) -> bytes:
        records = [SMOOTH_PICTURES, record(_FILL_MODE, struct.pack("<I", _WINDING))]
        size = 0
        clip: tuple[Rect, Any] | None = None
        images = self._images_of_clear_items()
        for i, item in enumerate(self.items):
            wanted: tuple[Rect, Any] | None = None
            if i in images:
                made = images[i]
            elif item.is_clear:
                continue  # covered by a later image
            elif isinstance(item, _Image):
                made, wanted = _photo(item, self.dpi), (self.whole, None)
            else:
                made, wanted = _shape(item), (item.clip, item.clip_path)
            # Each shape leaves no pen or brush selected, so the clip can change in between.
            if clip is not None and (wanted is None or not _same_clip(clip, wanted)):
                records.append(record(_RESTORE, struct.pack("<i", -1)))
                clip = None
            if wanted is not None and clip is None:
                records += _clip(*wanted)
                clip = wanted
            records.append(made)
            size += len(made) if isinstance(item, _Shape) and i not in images else 0
            if size > MOST_BYTES:
                return self.as_image()
        if clip is not None:
            records.append(record(_RESTORE, struct.pack("<i", -1)))
        return metafile(records, self.width, self.height, self.dpi, handles=_OBJECT + 1)

    def as_image(self) -> bytes:
        """The page as a metafile of one image."""
        pixels = _Pixels(self)
        for item in self.items:
            pixels.draw(item)
        made = pixels.cut(self.whole)
        assert made is not None
        return metafile([SMOOTH_PICTURES, made], self.width, self.height, self.dpi)

    def _images_of_clear_items(self) -> dict[int, bytes]:
        """For each transparent item, by its place: the page there once it is drawn. Not for
        one that a later image covers."""
        clear = [i for i, item in enumerate(self.items) if item.is_clear]
        kept: list[int] = []
        for i in reversed(clear):
            if not any(_holds(self.items[j].box, self.items[i].box) for j in kept):
                kept.append(i)
        if not kept:
            return {}
        found: dict[int, bytes] = {}
        pixels = _Pixels(self)
        wanted = set(kept)
        for i, item in enumerate(self.items[: kept[0] + 1]):
            pixels.draw(item)
            if i in wanted:
                made = pixels.cut(item.box)
                if made is not None:
                    found[i] = made
        return found


class _Pixels:
    """The page drawn as pixels, as far as it is drawn."""

    def __init__(self, page: _Page) -> None:
        from matplotlib.backends import backend_agg

        agg: Any = backend_agg  # untyped
        inches = page.width * page.height / page.dpi**2
        self.dpi = min(float(IMAGE_DPI), math.sqrt(IMAGE_PIXELS / inches))
        self.units = page.dpi
        self.scale = self.dpi / page.dpi
        self.width = max(1, math.ceil(page.width * self.scale))
        self.height = max(1, math.ceil(page.height * self.scale))
        self.renderer = agg.RendererAgg(self.width, self.height, self.dpi)
        self.pixels = np.asarray(self.renderer.buffer_rgba())  # its own memory
        self.pixels[:] = 255

    def draw(self, item: _Shape | _Image) -> None:
        if isinstance(item, _Image):
            self._draw_image(item)
            return
        from matplotlib.path import Path
        from matplotlib.transforms import Affine2D, Bbox, TransformedPath

        to_pixels = Affine2D().scale(self.scale, -self.scale).translate(0, self.height)
        gc = self.renderer.new_gc()
        left, top, right, bottom = item.clip
        gc.set_clip_rectangle(Bbox([[left, bottom], [right, top]]).transformed(to_pixels))
        if item.clip_path is not None:
            gc.set_clip_path(TransformedPath(Path(*item.clip_path), to_pixels))
        gc.set_snap(False)
        face = None
        if item.width:
            gc.set_linewidth(item.width / self.units * 72)
            gc.set_foreground(item.color, isRGBA=True)
            gc.set_capstyle(item.cap)
            gc.set_joinstyle(item.join)
        else:
            gc.set_linewidth(0)
            face = item.color
        self.renderer.draw_path(gc, Path(item.points, item.codes), to_pixels, face)
        gc.restore()

    def _box(self, box: Rect) -> tuple[int, int, int, int]:
        """The whole pixels that ``box`` touches."""
        left, top, right, bottom = (v * self.scale for v in box)
        return (
            max(0, math.floor(left)),
            max(0, math.floor(top)),
            min(self.width, math.ceil(right)),
            min(self.height, math.ceil(bottom)),
        )

    def _draw_image(self, item: _Image) -> None:
        from PIL import Image

        left, top, right, bottom = (round(v * self.scale) for v in item.box)
        size = max(1, right - left), max(1, bottom - top)
        drawn = Image.fromarray(np.ascontiguousarray(item.pixels)).resize(size)
        page = Image.fromarray(self.pixels.copy())
        page.alpha_composite(
            drawn.crop((max(0, -left), max(0, -top), *size)), (max(0, left), max(0, top))
        )
        self.pixels[:] = np.asarray(page)

    def cut(self, box: Rect) -> bytes | None:
        """The part of the page in ``box`` as a record, or None if it is beside the page."""
        left, top, right, bottom = self._box(box)
        if left >= right or top >= bottom:
            return None
        x0, y0, x1, y1 = (round(v / self.scale) for v in (left, top, right, bottom))
        part = bitmap(self.pixels[top:bottom, left:right, :3], self.dpi)
        return picture_record(part, (x0, y0, x1 - x0, y1 - y0))


# --- records -------------------------------------------------------------------------------


def _photo(item: _Image, units: float) -> bytes:
    left, top, right, bottom = (round(v) for v in item.box)
    width = item.pixels.shape[1]
    dpi = width / max(1, right - left) * units
    part = bitmap(item.pixels[..., :3], dpi)
    return picture_record(part, (left, top, max(1, right - left), max(1, bottom - top)))


def _same_clip(a: Any, b: Any) -> bool:
    return a[0] == b[0] and a[1] is None and b[1] is None


def _clip(box: Rect, path: tuple[Floats, npt.NDArray[np.uint8]] | None) -> list[bytes]:
    """Draw only in ``box`` and ``path`` until the clip is restored."""
    whole = math.floor(box[0]), math.floor(box[1]), math.ceil(box[2]) + 1, math.ceil(box[3]) + 1
    records = [record(_SAVE), record(_CLIP_RECT, struct.pack("<4i", *whole))]
    if path is not None:
        records += [_path(*path), record(_CLIP_PATH, struct.pack("<I", _AND))]
    return records


def _shape(shape: _Shape) -> bytes:
    red, green, blue = (round(255 * v) for v in shape.color[:3])
    color = red | green << 8 | blue << 16
    if shape.width:
        style = _GEOMETRIC | _CAPS[shape.cap] | _JOINS[shape.join]
        width = max(1, round(shape.width))
        tool = record(_PEN, struct.pack("<11I", _OBJECT, 0, 0, 0, 0, style, width, 0, color, 0, 0))
        none, draw = _NO_PEN, _STROKE
    else:
        tool = record(_BRUSH, struct.pack("<4I", _OBJECT, 0, color, 0))
        none, draw = _NO_BRUSH, _FILL
    box = [round(v) for v in shape.box]
    return b"".join(
        (
            tool,
            record(_SELECT, struct.pack("<I", _OBJECT)),
            _path(shape.points, shape.codes),
            record(draw, struct.pack("<4i", *box)),
            record(_SELECT, struct.pack("<I", none)),
            record(_DELETE, struct.pack("<I", _OBJECT)),
        )
    )


def _path(points: Floats, codes: npt.NDArray[np.uint8]) -> bytes:
    """The path as records, from the start of a path to its end. ``codes`` are Matplotlib's:
    1 move, 2 line, 3 and 4 curves, 79 close."""
    at = np.clip(np.rint(points), -(2**26), 2**26).astype("<i4")
    records = [record(_BEGIN)]
    count = len(codes)
    i = 0
    while i < count:
        code = codes[i]
        if code == 1:
            records.append(record(_MOVE, at[i].tobytes()))
            i += 1
        elif code == 79:
            records.append(record(_CLOSE))
            i += 1
        else:
            end = i
            while end < count and codes[end] == code:
                end += 1
            run = at[i:end]
            if code == 3:
                run = _cubic(points, i, end)
            records.append(_through(_LINE_TO if code == 2 else _BEZIER_TO, run))
            i = end
    records.append(record(_END))
    return b"".join(records)


def _cubic(points: Floats, start: int, end: int) -> npt.NDArray[np.int32]:
    """The curves with one control point from ``start`` to ``end`` as ones with two."""
    control, stop = points[start:end:2], points[start + 1 : end : 2]
    begin = np.vstack([points[start - 1 : start], stop[:-1]])
    curves = np.empty((len(control) * 3, 2))
    curves[0::3] = begin + (control - begin) * 2 / 3
    curves[1::3] = stop + (control - stop) * 2 / 3
    curves[2::3] = stop
    return np.rint(curves).astype("<i4")


def _through(kind: int, points: npt.NDArray[np.int32]) -> bytes:
    low, high = points.min(axis=0), points.max(axis=0)
    head = struct.pack("<4iI", low[0], low[1], high[0], high[1], len(points))
    return record(kind, head + points.tobytes())


# --- drawing -------------------------------------------------------------------------------


def _dashed(
    points: Floats, codes: npt.NDArray[np.uint8], offset: float, pattern: Sequence[float]
) -> tuple[Floats, npt.NDArray[np.uint8]]:
    """The dashes of a path of straight lines, as a path. Written out, so that every program
    draws them alike."""
    period = float(sum(pattern))
    edges = np.concatenate([[0.0], np.cumsum(pattern)])
    parts: list[Floats] = []
    starts = np.flatnonzero(codes == 1)
    for first, last in zip(starts, [*starts[1:], len(codes)], strict=True):
        line = points[first:last].copy()
        line[codes[first:last] == 79] = line[0]
        steps = np.hypot(*np.diff(line, axis=0).T)
        keep = np.concatenate([[True], steps > 0])
        line, along = line[keep], np.concatenate([[0.0], np.cumsum(steps[steps > 0])])
        if len(line) < 2:
            continue
        repeats = np.arange(math.floor(offset / period), (offset + along[-1]) / period + 1)
        for repeat in repeats * period - offset:
            for a, b in zip(edges[:-1:2], edges[1::2], strict=True):
                start, stop = max(0.0, repeat + a), min(float(along[-1]), repeat + b)
                if start > stop or start >= along[-1]:
                    continue
                stop = max(stop, start + 1)  # a dot: Windows draws no line of length 0
                between = line[(along > start) & (along < stop)]
                ends = [
                    [np.interp(v, along, line[:, 0]), np.interp(v, along, line[:, 1])]
                    for v in (start, stop)
                ]
                parts.append(np.vstack([ends[0], between, ends[1]]))
    if not parts:
        return np.empty((0, 2)), np.empty(0, dtype=np.uint8)
    made = [np.array([1, *[2] * (len(p) - 1)], dtype=np.uint8) for p in parts]
    return np.vstack(parts), np.concatenate(made)


_class: type[Any] | None = None


def _renderer_class() -> type[Any]:
    """The renderer (made once: Matplotlib is imported when it is needed)."""
    global _class
    if _class is None:
        _class = _make_renderer_class()
    return _class


def _make_renderer_class() -> type[Any]:
    from matplotlib import backend_bases
    from matplotlib.transforms import Affine2D

    base: Any = backend_bases.RendererBase

    class Renderer(base):  # type: ignore[misc]
        """Puts what a figure draws on a :class:`_Page`. Markers, collections and texts come
        as paths (Matplotlib's own fallback)."""

        def __init__(self, page: _Page, box: Rect) -> None:
            super().__init__()
            self.page, self.box = page, box
            self.to_page = Affine2D().scale(1, -1).translate(box[0], box[3])

        def get_canvas_width_height(self) -> tuple[float, float]:
            return self.box[2] - self.box[0], self.box[3] - self.box[1]

        def points_to_pixels(self, points: Any) -> Any:
            return points * self.page.dpi / 72

        def flipy(self) -> bool:
            return False

        def get_text_width_height_descent(
            self, s: str, prop: Any, ismath: Any
        ) -> tuple[float, float, float]:
            found = self._text2path.get_text_width_height_descent(s, prop, ismath)
            return cast(tuple[float, float, float], tuple(self.points_to_pixels(v) for v in found))

        def draw_path(self, gc: Any, path: Any, transform: Any, rgbFace: Any = None) -> None:  # noqa: N803
            transform = transform + self.to_page
            clip, clip_path = self._clip(gc)
            if _is_empty(clip):
                return
            shape = _Shape(np.empty((0, 2)), np.empty(0, np.uint8), (0, 0, 0, 1), clip, clip_path)
            if rgbFace is not None:
                forced = gc.get_forced_alpha() or len(rgbFace) == 3
                alpha = gc.get_alpha() if forced else rgbFace[3]
                self._add(shape, path, transform, (*rgbFace[:3], alpha))
            width = self.points_to_pixels(gc.get_linewidth())
            if width <= 0:
                return
            line = replace(shape, width=width, cap=gc.get_capstyle(), join=gc.get_joinstyle())
            offset, pattern = gc.get_dashes()
            dashes = None
            if pattern is not None and sum(pattern) > 0:
                dashes = self.points_to_pixels(offset), [self.points_to_pixels(v) for v in pattern]
            self._add(line, path, transform, gc.get_rgb(), dashes)

        def _add(
            self, shape: _Shape, path: Any, transform: Any, color: Any, dashes: Any = None
        ) -> None:
            if color[3] <= 0:
                return
            clip = None
            if shape.width:  # far points of a line do not have to be written
                reach = shape.width * 2
                left, top, right, bottom = shape.clip
                clip = left - reach, top - reach, right + reach, bottom + reach
            cleaned = path.cleaned(
                transform=transform, remove_nans=True, clip=clip, simplify=False,
                curves=dashes is None,
            )  # fmt: skip
            keep = cleaned.codes != 0  # the end
            points, codes = cleaned.vertices[keep], cleaned.codes[keep]
            if dashes is not None and len(points):
                points, codes = _dashed(points, codes, *dashes)
            if len(points):
                points = np.array(points)
                closes = np.flatnonzero(codes == 79)
                points[closes] = points[closes - 1]  # they have no place of their own
                self.page.add(replace(shape, points=points, codes=codes, color=tuple(color)))

        def _clip(self, gc: Any) -> tuple[Rect, Any]:
            clip = _common(self.page.whole, self.box)
            area = gc.get_clip_rectangle()
            if area is not None:
                x0, x1 = sorted((area.x0, area.x1))
                y0, y1 = sorted((area.y0, area.y1))
                left, bottom = self.box[0], self.box[3]
                clip = _common(clip, (left + x0, bottom - y1, left + x1, bottom - y0))
            path, transform = gc.get_clip_path()
            if path is None:
                return clip, None
            shape = path.cleaned(transform=transform + self.to_page, curves=True)
            keep = shape.codes != 0
            return clip, (shape.vertices[keep], shape.codes[keep])

        def draw_image(self, gc: Any, x: float, y: float, im: Any, transform: Any = None) -> None:
            raise NotImplementedError("a graph has no images")

    return Renderer


def _canvas(page: _Page) -> Callable[[Figure], object]:
    """Gives a figure a canvas that measures its texts as they are drawn."""
    from matplotlib.backend_bases import FigureCanvasBase

    base: Any = FigureCanvasBase

    class Canvas(base):  # type: ignore[misc]
        def get_renderer(self) -> Any:
            return _renderer_class()(page, page.whole)

    return Canvas


def graph_metafile(spec: ChartSpec, data: ChartData | None) -> bytes:
    """``spec`` drawing ``data`` as an EMF of its size."""
    import matplotlib

    with matplotlib.rc_context(cast(Any, chart_rc(spec))):
        figure = make_figure(spec, data)
        width, height = figure.get_size_inches()
        page = _Page(width, height)
        _canvas(page)(figure)
        page.draw(figure)
    return page.metafile()


def layout_metafile(content: LayoutContent) -> bytes:
    """The page of ``content`` as an EMF of its size."""
    layout = content.layout
    page = _Page(layout.width / MM_PER_INCH, layout.height / MM_PER_INCH)
    scale = page.dpi / MM_PER_INCH
    for panel, figure in _figures(content, _canvas(page), {}, page.dpi):
        if panel is None:
            assert figure is not None
            page.draw(figure)
            continue
        box = (
            panel.x * scale,
            panel.y * scale,
            panel.right * scale,
            panel.bottom * scale,
        )
        if figure is not None:
            page.draw(figure, box)
        else:
            size = _own_size(content.images[panel.image_id], panel, PHOTO_DPI)
            page.add(_Image(_picture(content, panel, *size), box))
    return page.metafile()


def copy_graph(spec: ChartSpec, data: ChartData | None) -> CopiedGraph:
    """``spec`` drawing ``data`` for a document: a PNG at :data:`COPY_DPI` and an EMF."""
    import matplotlib

    png = io.BytesIO()
    with matplotlib.rc_context(cast(Any, chart_rc(spec))):
        _save(make_figure(spec, data), png, ExportFormat.PNG, COPY_DPI)
    return CopiedGraph(png.getvalue(), graph_metafile(spec, data), "emf")


def copy_layout(content: LayoutContent) -> CopiedGraph:
    """The page of ``content`` for a document: a PNG and an EMF."""
    dpi = copy_dpi(content.layout)
    png = io.BytesIO()
    _save_png(draw_pixels(content, dpi), png, dpi)
    return CopiedGraph(png.getvalue(), layout_metafile(content), "emf")


__all__ = ("copy_graph", "copy_layout", "graph_metafile", "layout_metafile")
