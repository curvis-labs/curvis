"""A layout for the image-diff tests, the page as :class:`LayoutView` paints it, and its
exports as pictures of the same size. The measure is that of tests/ui/image_diff.py."""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path
from time import monotonic

import numpy as np
from PIL import Image
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from curvis.charts.builder import default_spec, with_variant
from curvis.charts.data import ChartData, compute, gather
from curvis.charts.images import MM_PER_INCH, ImageFormat, ProjectImage
from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.render_mpl.layout_export import LayoutContent, copy_layout, export_layout
from curvis.charts.render_qt import layout_view
from curvis.charts.render_qt.image_pictures import ImagePictures
from curvis.charts.render_qt.layout_view import MARGIN_PX, LayoutView, Source
from curvis.charts.spec import (
    Anchor,
    Annotation,
    AnnotationKind,
    AnnotationStyle,
    ChartFamily,
    ChartSpec,
    ChartVariant,
)
from tests.ui.image_diff import SCALE, qimage_to_pil
from tests.unit.charts_tables import column_table, replicate_table

DPI = 96 * SCALE
FONT_IDS = ("dejavu_sans", "liberation_sans", "liberation_serif", "inter")


def four_graphs() -> dict[str, tuple[ChartSpec, ChartData]]:
    """Four graphs g0 to g3, each in a font and colours of its own."""
    found = {}
    kinds = (ChartVariant.SCATTER, ChartVariant.BAR, ChartVariant.LINE, ChartVariant.BOX)
    for i, variant in enumerate(kinds):
        xy = variant in (ChartVariant.SCATTER, ChartVariant.LINE)
        table = replicate_table() if xy else column_table()
        spec = default_spec(table, ChartFamily.XY if xy else ChartFamily.BAR)
        y_axis = replace(spec.y_axis, title=f"Response {i}")
        spec = with_variant(spec, variant, table)
        spec = replace(spec, id=f"g{i}", font=FONT_IDS[i], y_axis=y_axis)
        found[spec.id] = spec, compute(gather(table, spec, {}))
    return found


def gel(width: int = 600, height: int = 300) -> ProjectImage:
    """An image: red at the left, blue at the right, and a green bar along its top."""
    pixels = np.zeros((height, width, 3), np.uint8)
    pixels[:, : width // 3] = (200, 0, 0)
    pixels[:, width // 3 :] = (0, 0, 200)
    pixels[: height // 5] = (0, 140, 0)
    file = io.BytesIO()
    Image.fromarray(pixels).save(file, "PNG")
    return ProjectImage("Gel", ImageFormat.PNG, width, height, file.getvalue(), id="gel")


IMAGE_COLORS = [(200, 0, 0), (0, 0, 200), (0, 140, 0)]


def annotations() -> tuple[Annotation, ...]:
    k, page = AnnotationKind, Anchor.PAGE
    red, brown, violet = "#d00000", "#885500", "#7a00cc"
    return (
        Annotation(
            k.RECTANGLE, 0.02, 0.36, 0.48, 0.69, anchor=page,
            style=AnnotationStyle(color=brown, line_width=1.5),
        ),
        Annotation(
            k.ARROW, 0.6, 0.9, 0.8, 0.8, anchor=page,
            style=AnnotationStyle(color=violet, line_width=2.0),
        ),
        Annotation(
            k.TEXT, 0.55, 0.92, anchor=page, text="n = 4 per group",
            style=AnnotationStyle(color=red, text_size=11.0),
        ),
    )  # fmt: skip


def layout_content() -> LayoutContent:
    """Four graphs in four fonts, an image, letters and annotations."""
    graphs = four_graphs()
    places = ((0, 0), (90, 0), (0, 62), (90, 62))
    panels = [Panel(f"g{i}", x, y, 88, 58) for i, (x, y) in enumerate(places)]
    panels.append(Panel("", 10, 126, 70, 35, image_id="gel"))
    layout = LayoutSpec(
        "Figure 1", 180, 170, tuple(panels), font="liberation_sans", annotations=annotations()
    )
    return LayoutContent(layout, graphs, {"gel": gel()})


def screen(content: LayoutContent) -> Image.Image:
    """The page as it is painted on screen, at :data:`~tests.ui.image_diff.SCALE`."""
    layout = content.layout

    def source(graph_id: str) -> Source | None:
        found = content.graphs.get(graph_id)
        return Source(*found) if found is not None else None

    pictures = ImagePictures(content.images.__getitem__, None)
    view = LayoutView(source, lambda _i: None, pictures=pictures)
    most, layout_view.MAX_ZOOM = layout_view.MAX_ZOOM, 100.0  # closer than the app shows it
    try:
        zoom = DPI / MM_PER_INCH
        size = QSize(round(layout.width * zoom), round(layout.height * zoom))
        view.resize(size + QSize(2 * MARGIN_PX, 2 * MARGIN_PX))
        view.show_layout(layout)
        view.show_values(content.values)
        end = monotonic() + 20
        still_from = monotonic()
        while monotonic() < still_from + 0.3:  # a graph is drawn again until its layout is final
            redrawn = [view.image_of(p.id) for p in view.panels]
            QApplication.processEvents()
            images = [view.image_of(p.id) for p in view.panels]
            if not view.is_drawn or None in images or redrawn != images:
                still_from = monotonic()
            assert monotonic() < end, "the page was not drawn"
        # Not opaque: Windows would draw the text with colored edges (IMAGE_DIFF.md).
        image = QImage(view.size(), QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.white)
        view.render(image)
        return qimage_to_pil(image.copy(QRect(view.page_rect().topLeft().toPoint(), size)))
    finally:
        layout_view.MAX_ZOOM = most
        view.close_drawings()
        view.deleteLater()


def exported(content: LayoutContent, fmt: str, folder: Path) -> Image.Image:
    """The export as a picture of the size of :func:`screen`. Qt reads the drawings."""
    layout = content.layout
    size = QSize(*(round(v * DPI / MM_PER_INCH) for v in (layout.width, layout.height)))
    page = QImage(size, QImage.Format.Format_RGB32)
    page.fill(Qt.GlobalColor.white)
    if fmt == "svg":
        # As it is copied: with its text as shapes, so no font has to be installed.
        painter = QPainter(page)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        QSvgRenderer(copy_layout(content, "svg").vector).render(painter)
        painter.end()
        return qimage_to_pil(page)
    path = export_layout(content, str(folder / f"layout.{fmt}"), fmt, DPI)
    if fmt == "pdf":
        document = QPdfDocument()
        document.load(path)
        painter = QPainter(page)
        painter.drawImage(0, 0, document.render(0, size))
        painter.end()
        document.close()
        return qimage_to_pil(page)
    with Image.open(path) as image:
        return image.convert("RGB")
