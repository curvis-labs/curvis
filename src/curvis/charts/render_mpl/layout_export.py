"""Export a layout as PNG, TIFF, SVG or PDF at the size of its page, or for the clipboard
(SPEC.md, Layouts).

Each graph is drawn by :func:`~curvis.charts.render_mpl.figure.make_figure` at the size of its
panel and with its own font, as an exported graph is, so nothing is scaled and text keeps its
size in points. Then:

- **PNG and TIFF**: the pixels of the panels are put on one page.
- **PDF and SVG**: all panels are drawn into one file by one Matplotlib renderer, each moved to
  its place and cut off at its edges.

The letters and the annotations are drawn over the panels, from :mod:`curvis.charts.page`, as
on screen. Images are pixels in every format. In a drawing they keep their own, up to
:data:`IMAGE_DPI` at their size on the page, so a large photo does not make a huge file.

:func:`export_layout` and :func:`copy_layout` are module-level functions of picklable arguments,
for a worker process. Qt draws the text of an imported SVG only in the app's own process, so
:func:`with_svg_pictures` is called there first (on a thread) when a page has one.
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, cast

import numpy as np

from curvis.analysis.anchored import LookedUp
from curvis.charts.arrange import box_of
from curvis.charts.axes import LetterCorner
from curvis.charts.colors import CURVIS
from curvis.charts.data import ChartData
from curvis.charts.images import MM_PER_INCH, ProjectImage
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.line_up import Estimates, LineUp, taking_part
from curvis.charts.page import PT_PER_MM, letter_corners, page_spec
from curvis.charts.render_mpl.annotations import add_page_annotations
from curvis.charts.render_mpl.export import (
    COPY_DPI,
    DEFAULT_DPI,
    METADATA,
    CopiedGraph,
    ExportFormat,
    TiffColors,
    check_dpi,
    replacing,
    save_tiff,
)
from curvis.charts.render_mpl.figure import RC_PARAMS, chart_rc, make_figure, make_room
from curvis.charts.spec import ChartSpec

if TYPE_CHECKING:
    from matplotlib.figure import Figure

    from curvis.io.images import Pixels

MAX_PIXELS = 150_000_000
"""Of a PNG or TIFF: A4 at 1200 dpi and A0 at 300 dpi are below it."""
COPY_PIXELS = 60_000_000
"""Of the image of a copied layout: Qt reads none that takes more than 256 MB."""
IMAGE_DPI = 600
"""The most an image has in a PDF or SVG."""


@dataclass(frozen=True)
class LayoutContent:
    """A layout with all that is drawn on it."""

    layout: LayoutSpec
    graphs: Mapping[str, tuple[ChartSpec, ChartData | None]] = field(default_factory=dict)
    """By id: each graph and its plot data (None: it cannot be drawn, its panel stays empty)."""
    images: Mapping[str, ProjectImage] = field(default_factory=dict)
    values: LookedUp | None = None
    """The calculated values in the annotations."""
    pictures: Mapping[str, Pixels] = field(default_factory=dict)
    """The pixels of panels with an SVG, by panel id (:func:`with_svg_pictures`)."""

    @property
    def has_svg(self) -> bool:
        """Whether an SVG is on the page."""
        return any(self.images[i].format.is_vector for i in self.layout.image_ids)


def page_pixels(layout: LayoutSpec, dpi: float) -> tuple[int, int]:
    """The width and height of the page in pixels."""
    scale = dpi / MM_PER_INCH
    return max(1, round(layout.width * scale)), max(1, round(layout.height * scale))


def is_too_large(layout: LayoutSpec, dpi: float) -> bool:
    """Whether an image of the page at ``dpi`` has more than :data:`MAX_PIXELS`."""
    width, height = page_pixels(layout, dpi)
    return width * height > MAX_PIXELS


def copy_dpi(layout: LayoutSpec) -> float:
    """The resolution of the image of a copied layout: :data:`COPY_DPI`, or less for a page so
    large that it would have more than :data:`COPY_PIXELS`."""
    inches = layout.width * layout.height / MM_PER_INCH**2
    return min(float(COPY_DPI), math.floor(math.sqrt(COPY_PIXELS / inches)))


def export_layout(
    content: LayoutContent,
    path: str,
    fmt: ExportFormat | str,
    dpi: float = DEFAULT_DPI,
    colors: TiffColors | str = TiffColors.RGB,
) -> str:
    """Write the page of ``content`` to ``path``; returns the path written. ``colors`` is for
    TIFF only."""
    fmt, colors = ExportFormat(fmt), TiffColors(colors)
    check_dpi(dpi)
    if fmt.is_image and is_too_large(content.layout, dpi):
        raise ValueError("The image would be too large. Choose a lower resolution.")
    with replacing(path) as temporary:
        if fmt is ExportFormat.TIFF:
            save_tiff(draw_pixels(content, dpi), temporary, dpi, colors)
        elif fmt is ExportFormat.PNG:
            _save_png(draw_pixels(content, dpi), temporary, dpi)
        elif fmt is ExportFormat.PDF:
            _draw_pdf(content, temporary, IMAGE_DPI)
        else:
            with open(temporary, "w", encoding="utf-8") as file:
                _draw_svg(content, file, IMAGE_DPI)
    return path


def copy_layout(content: LayoutContent, vector_format: Literal["svg", "pdf"]) -> CopiedGraph:
    """The page of ``content`` for the clipboard, as :func:`~curvis.charts.render_mpl.export.
    copy_graph` does it: an image and a drawing. The text of an SVG is drawn as shapes."""
    dpi = copy_dpi(content.layout)
    png, vector = io.BytesIO(), io.BytesIO()
    _save_png(draw_pixels(content, dpi), png, dpi)
    if vector_format == "pdf":
        _draw_pdf(content, vector, COPY_DPI)
    else:
        text = io.StringIO()
        _draw_svg(content, text, COPY_DPI, {"svg.fonttype": "path"})
        vector.write(text.getvalue().encode("utf-8"))
    return CopiedGraph(png.getvalue(), vector.getvalue(), vector_format)


def with_svg_pictures(content: LayoutContent, dpi: float, *, vector: bool) -> LayoutContent:
    """``content`` with the pixels of its SVG images, for an image at ``dpi`` or, if ``vector``,
    for a drawing whose images have at most ``dpi``."""
    from curvis.io.images import picture

    pictures = {}
    for panel in content.layout.panels:
        image = content.images.get(panel.image_id)
        if image is None or not image.format.is_vector:
            continue
        if vector:
            size = _own_size(image, panel, dpi)
        else:
            left, top, right, bottom = _pixel_box(panel, dpi)
            size = right - left, bottom - top
        pictures[panel.id] = picture(image, panel.crop, *size)
    return replace(content, pictures=pictures)


# --- the panels --------------------------------------------------------------------------


def _graphs(content: LayoutContent, panel: Panel) -> tuple[ChartSpec, ChartData] | None:
    """The graph of ``panel`` and what it draws, or None for one that stays empty."""
    found = content.graphs.get(panel.graph_id)
    if found is None or found[1] is None:
        return None
    return found[0], found[1]


@dataclass(frozen=True)
class _Place:
    """What a graph is drawn for: the size of its page in mm, the corner its letter covers, and
    the shares of the page its plot gives up to line up with others."""

    width: float
    height: float
    corner: LetterCorner | None
    taken: tuple[float, float]


def _panel_figure(spec: ChartSpec, data: ChartData, place: _Place) -> Figure:
    """The graph on a page of its own (inside its ``chart_rc``)."""
    size = (place.width / 10, place.height / 10)
    spec = replace(spec, aspect_ratio="custom", custom_size=size)
    return make_figure(spec, data, place.corner, place.taken)


type _Draw = Callable[[Panel, ChartSpec, ChartData, _Place], Figure]
"""Makes the figure of a panel, on the canvas it will be drawn on."""


def _panel_figures(
    content: LayoutContent, rc: Mapping[str, Any], draw: _Draw
) -> Callable[[Panel], Figure | None]:
    """The figure of each panel (None: it stays empty), laid out so that the plots line up.
    Each is made when it is asked for, but those in line are made together."""
    import matplotlib

    layout = content.layout
    corners = letter_corners(layout)
    graphs = {p.graph_id: found for p in layout.panels if (found := _graphs(content, p))}
    beside = [p for p in taking_part(layout) if p.graph_id in graphs]
    taken = Estimates().shares_taken(beside, graphs)

    def settings(panel: Panel) -> Any:
        own = {**chart_rc(graphs[panel.graph_id][0]), **rc}
        return matplotlib.rc_context(cast(Any, own))

    def figure(panel: Panel) -> Figure:
        place = _Place(
            panel.width, panel.height, corners.get(panel.id), taken.get(panel.id, (0.0, 0.0))
        )
        with settings(panel):
            return draw(panel, *graphs[panel.graph_id], place)

    made = {p.id: figure(p) for p in beside} if len(beside) > 1 else {}
    panels, needs = {p.id: p for p in beside}, {}
    line_up, changed = LineUp(), set(made)
    while changed:
        for panel_id in changed:
            with settings(panels[panel_id]):
                needs[panel_id] = make_room(made[panel_id], line_up.of(panel_id))
        changed = line_up.update(beside, needs)

    def of(panel: Panel) -> Figure | None:
        if panel.graph_id not in graphs:
            return None
        return made.pop(panel.id, None) or figure(panel)

    return of


def _picture(content: LayoutContent, panel: Panel, width: int, height: int) -> Pixels:
    """The pixels of the image of ``panel``: red, green, blue, alpha."""
    from curvis.io.images import ImageError, picture

    image = content.images[panel.image_id]
    ready = content.pictures.get(panel.id)
    if ready is not None and ready.shape[:2] == (height, width):
        return ready
    try:
        return picture(image, panel.crop, width, height)
    except ImageError as e:
        raise ValueError(f"The image “{image.name}” cannot be read. {e}") from None


def _own_size(image: ProjectImage, panel: Panel, dpi: float) -> tuple[int, int]:
    """The pixels an image has in a drawing: its own, but no more than ``dpi`` at the size of
    its panel. An SVG has those of ``dpi``."""
    from curvis.io.images import MAX_PIXELS as MOST
    from curvis.io.images import shown_pixels

    width, height = (max(1, round(v / MM_PER_INCH * dpi)) for v in (panel.width, panel.height))
    if not image.format.is_vector:
        own = shown_pixels(image, panel.crop)
        if own[0] <= width:
            return own
    shrink = min(1.0, math.sqrt(MOST / (width * height)))
    return max(1, int(width * shrink)), max(1, int(height * shrink))


def _overlay(content: LayoutContent) -> tuple[Figure, dict[str, Any]]:
    """The letters and annotations on a page that is otherwise clear, and the settings to draw
    it with."""
    from matplotlib.figure import Figure

    layout = content.layout
    spec = page_spec(layout)
    if content.values is not None:
        spec = spec.looked_up(content.values)
    figure = Figure(figsize=(layout.width / MM_PER_INCH, layout.height / MM_PER_INCH))
    figure.patch.set_visible(False)
    add_page_annotations(figure, layout, spec)
    return figure, chart_rc(spec)


# --- pixels ------------------------------------------------------------------------------


def _pixel_box(panel: Panel, dpi: float) -> tuple[int, int, int, int]:
    """Left, top, right and bottom of ``panel`` in whole pixels of the page."""
    scale = dpi / MM_PER_INCH
    box = box_of(panel)
    left, top = round(box.left * scale), round(box.top * scale)
    return (
        left,
        top,
        max(left + 1, round(box.right * scale)),
        max(top + 1, round(box.bottom * scale)),
    )


def draw_pixels(content: LayoutContent, dpi: float) -> Any:
    """The page as an RGB image (Pillow) at ``dpi``."""
    import matplotlib
    from matplotlib.backends import backend_agg
    from matplotlib.colors import to_rgb
    from PIL import Image

    width, height = page_pixels(content.layout, dpi)
    agg: Any = backend_agg  # untyped
    renderer = agg.RendererAgg(width, height, dpi)
    page = np.asarray(renderer.buffer_rgba())  # its own memory: the panels go under the letters

    def pixel_figure(panel: Panel, spec: ChartSpec, data: ChartData, place: _Place) -> Figure:
        left, top, right, bottom = _pixel_box(panel, dpi)
        # The size of whole pixels. The hair keeps Matplotlib from cutting one off.
        across, down = ((v + 0.01) / dpi * MM_PER_INCH for v in (right - left, bottom - top))
        figure = _panel_figure(spec, data, replace(place, width=across, height=down))
        figure.set_dpi(dpi)
        agg.FigureCanvasAgg(figure)
        return figure

    figure_of = _panel_figures(content, {}, pixel_figure)
    page[:] = [*(round(255 * v) for v in to_rgb(CURVIS.page)), 255]
    for panel in content.layout.panels:
        left, top, right, bottom = _pixel_box(panel, dpi)
        x0, y0, x1, y1 = max(left, 0), max(top, 0), min(right, width), min(bottom, height)
        if x0 >= x1 or y0 >= y1:
            continue  # beside the page
        if panel.image_id:
            pixels = _picture(content, panel, right - left, bottom - top)
        else:
            graph = figure_of(panel)
            if graph is None:
                continue
            with matplotlib.rc_context(cast(Any, chart_rc(content.graphs[panel.graph_id][0]))):
                canvas: Any = graph.canvas
                canvas.draw()
                pixels = np.asarray(canvas.buffer_rgba())
        part, under = pixels[y0 - top : y1 - top, x0 - left : x1 - left], page[y0:y1, x0:x1]
        if (part[..., 3] == 255).all():
            under[:] = part
        else:
            over = Image.fromarray(np.ascontiguousarray(part))
            under[:] = Image.alpha_composite(Image.fromarray(under.copy()), over)
    figure, rc = _overlay(content)
    with matplotlib.rc_context(cast(Any, rc)):
        figure.set_dpi(dpi)
        figure.draw(renderer)
    return Image.fromarray(page).convert("RGB")


def _save_png(image: Any, target: str | io.BytesIO, dpi: float) -> None:
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    for key, value in METADATA[ExportFormat.PNG].items():
        info.add_text(key, value)
    image.save(target, format="PNG", dpi=(dpi, dpi), pnginfo=info)


# --- drawings ----------------------------------------------------------------------------


def _figures(
    content: LayoutContent,
    canvas: Callable[[Figure], object],
    rc: Mapping[str, Any],
    dpi: float = 72,
) -> Iterator[tuple[Panel | None, Figure | None]]:
    """What a drawing is made of, from the bottom up: the clear page, each panel (no figure: an
    image) and the letters and annotations (no panel). Each is given while its settings are on,
    so draw it before asking for the next. ``dpi`` is what it will be drawn at."""
    import matplotlib
    from matplotlib.figure import Figure

    layout = content.layout
    size = (layout.width / MM_PER_INCH, layout.height / MM_PER_INCH)
    page = Figure(figsize=size, facecolor=CURVIS.page)
    page.set_dpi(dpi)
    yield None, page

    def draw(_panel: Panel, spec: ChartSpec, data: ChartData, place: _Place) -> Figure:
        figure = _panel_figure(spec, data, place)
        canvas(figure)  # it measures text as the renderer draws it
        figure.set_dpi(dpi)
        return figure

    figure_of = _panel_figures(content, rc, draw)
    for panel in layout.panels:
        if panel.image_id:
            yield panel, None
            continue
        graph = figure_of(panel)
        if graph is None:
            continue
        spec = content.graphs[panel.graph_id][0]
        with matplotlib.rc_context(cast(Any, {**chart_rc(spec), **rc})):
            yield panel, graph
    figure, own = _overlay(content)
    with matplotlib.rc_context(cast(Any, {**own, **rc})):
        figure.set_dpi(dpi)
        yield None, figure


def _draw_pdf(content: LayoutContent, target: str | io.BytesIO, image_dpi: float) -> None:
    import matplotlib
    from matplotlib.backends import backend_pdf
    from matplotlib.transforms import Affine2D

    pdf: Any = backend_pdf  # its operators are untyped
    op = pdf.Op
    layout = content.layout
    width, height = layout.width * PT_PER_MM, layout.height * PT_PER_MM
    with matplotlib.rc_context(cast(Any, RC_PARAMS)):  # the fonts are written at the end
        file = pdf.PdfFile(target, metadata=METADATA[ExportFormat.PDF])
        try:
            file.newPage(width / 72, height / 72)
            for panel, figure in _figures(content, pdf.FigureCanvasPdf, {}):
                # A renderer remembers the state it left the page in, so each has its own.
                renderer = pdf.RendererPdf(file, 72, height, width)
                file.output(op.gsave)
                if panel is not None:
                    x, y = panel.x * PT_PER_MM, height - panel.bottom * PT_PER_MM
                    w, h = panel.width * PT_PER_MM, panel.height * PT_PER_MM
                    file.output(x, y, w, h, op.rectangle, op.clip, op.endpath)
                    file.output(1, 0, 0, 1, x, y, op.concat_matrix)
                    if figure is None:
                        size = _own_size(content.images[panel.image_id], panel, image_dpi)
                        pixels = _picture(content, panel, *size)
                        gc = renderer.new_gc()
                        # Matplotlib's images have their first row at the bottom.
                        renderer.draw_image(gc, 0, 0, pixels[::-1], Affine2D().scale(w, h))
                if figure is not None:
                    figure.draw(renderer)
                renderer.finalize()
                file.output(op.grestore)
            file.finalize()
        finally:
            file.close()


def _draw_svg(
    content: LayoutContent,
    target: Any,
    image_dpi: float,
    rc: Mapping[str, Any] | None = None,
) -> None:
    import matplotlib
    from matplotlib.backends import backend_svg

    svg: Any = backend_svg
    layout = content.layout
    width, height = layout.width * PT_PER_MM, layout.height * PT_PER_MM
    settings = {**RC_PARAMS, **(rc or {})}
    with matplotlib.rc_context(cast(Any, settings)):
        renderer = svg.RendererSVG(width, height, target, metadata=METADATA[ExportFormat.SVG])
        writer = renderer.writer
        numbers = {panel.id: i for i, panel in enumerate(layout.panels, 1)}
        for panel, figure in _figures(content, svg.FigureCanvasSVG, rc or {}):
            if panel is None:
                assert figure is not None
                figure.draw(renderer)
                continue
            x, y, w, h = (
                f"{v * PT_PER_MM:.6f}" for v in (panel.x, panel.y, panel.width, panel.height)
            )
            clip = f"panel_{numbers[panel.id]}_clip"
            writer.start("defs")  # a reader without clip paths would draw it otherwise
            writer.start("clipPath", id=clip)
            writer.element("rect", x=x, y=y, width=w, height=h)
            writer.end("clipPath")
            writer.end("defs")
            writer.start("g", {"id": f"panel_{numbers[panel.id]}", "clip-path": f"url(#{clip})"})
            if figure is None:
                size = _own_size(content.images[panel.image_id], panel, image_dpi)
                href = _data_url(_picture(content, panel, *size))
                place = {"x": x, "y": y, "width": w, "height": h}
                writer.element(
                    "image", attrib={"xlink:href": href, "preserveAspectRatio": "none", **place}
                )
            else:
                # The renderer measures from the bottom of the page: the panel is drawn there.
                down = panel.bottom * PT_PER_MM - height
                writer.start("g", transform=f"translate({x} {down:.6f})")
                figure.draw(renderer)
                writer.end("g")
            writer.end("g")
        renderer.finalize()


def _data_url(pixels: Pixels) -> str:
    """``pixels`` as a PNG inside the drawing."""
    import base64

    from PIL import Image

    image = Image.fromarray(np.ascontiguousarray(pixels))
    if (pixels[..., 3] == 255).all():
        image = image.convert("RGB")
    file = io.BytesIO()
    image.save(file, format="PNG")
    return "data:image/png;base64," + base64.b64encode(file.getvalue()).decode("ascii")


__all__ = (
    "MAX_PIXELS",
    "LayoutContent",
    "copy_dpi",
    "copy_layout",
    "draw_pixels",
    "export_layout",
    "is_too_large",
    "page_pixels",
    "with_svg_pictures",
)
