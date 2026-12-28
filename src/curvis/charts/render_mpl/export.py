"""Export a graph as PNG, TIFF, SVG or PDF at the size of its page, or for the clipboard.

- **PNG** at the resolution asked for (dots per inch, stored in the file).
- **TIFF** with the same pixels as the PNG, as journals ask for it: 8-bit RGB without
  transparency, LZW compression, one page. Or in CMYK for print, converted with the
  profile of coated paper that the file then carries (``charts/print_profiles``).
- **PDF** with the graph's font embedded (TrueType), so it prints the same everywhere.
- **SVG** with the text kept as text in the graph's font, so it stays editable; it looks
  right where that font is installed. Liberation Sans and Serif name Arial and Times New
  Roman after them, which have the same letter widths.

:func:`export_graph` and :func:`copy_graph` are module-level functions of picklable
arguments, so the scheduler can run them in a worker process (CLAUDE.md rule 5). A file is
written to a temporary name next to the target and then renamed, so a failed export never
leaves half a file.

Layouts are exported by :mod:`curvis.charts.render_mpl.layout_export`, with the formats and
the writing of files of this module.
"""

from __future__ import annotations

import contextlib
import io
import os
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np
import numpy.typing as npt

from curvis.charts.data import ChartData
from curvis.charts.render_mpl.figure import chart_rc, make_figure
from curvis.charts.spec import ChartSpec

DEFAULT_DPI = 300
MIN_DPI, MAX_DPI = 72, 1200
COPY_DPI = 300
"""Resolution of the image of a copied graph."""

_TIFF_SOFTWARE = 305
"""The TIFF tag that names the program that wrote the file."""
CMYK_PROFILE = Path(__file__).parents[1] / "print_profiles" / "FOGRA39L_coated.icc"


class ExportFormat(StrEnum):
    PNG = "png"
    TIFF = "tiff"
    SVG = "svg"
    PDF = "pdf"

    @property
    def label(self) -> str:
        return {
            "png": "PNG image",
            "tiff": "TIFF image",
            "svg": "SVG drawing",
            "pdf": "PDF document",
        }[self.value]

    @property
    def is_image(self) -> bool:
        """Made of pixels, so it has a resolution."""
        return self in (ExportFormat.PNG, ExportFormat.TIFF)

    @property
    def suffixes(self) -> tuple[str, ...]:
        """The file name extensions of the format, the usual one first."""
        return (".tiff", ".tif") if self is ExportFormat.TIFF else (f".{self.value}",)


class TiffColors(StrEnum):
    """The colours a TIFF is made of."""

    RGB = "rgb"
    CMYK = "cmyk"


@dataclass(frozen=True)
class CopiedGraph:
    """A graph or layout drawn for the clipboard."""

    png: bytes
    vector: bytes
    vector_format: Literal["svg", "pdf", "emf"]


def export_graph(
    spec: ChartSpec,
    data: ChartData | None,
    path: str,
    fmt: ExportFormat | str,
    dpi: float = DEFAULT_DPI,
    colors: TiffColors | str = TiffColors.RGB,
) -> str:
    """Write ``spec`` drawing ``data`` to ``path``; returns the path written. ``colors``
    is for TIFF only."""
    import matplotlib

    fmt, colors = ExportFormat(fmt), TiffColors(colors)
    check_dpi(dpi)
    with matplotlib.rc_context(cast(Any, chart_rc(spec))):
        fig = make_figure(spec, data)
        with replacing(path) as temporary:
            if fmt is ExportFormat.TIFF:
                _save_tiff(fig, temporary, dpi, colors)
            else:
                _save(fig, temporary, fmt, dpi)
    return path


def check_dpi(dpi: float) -> None:
    if not MIN_DPI <= dpi <= MAX_DPI:
        raise ValueError(f"Choose a resolution from {MIN_DPI} to {MAX_DPI} dpi.")


@contextlib.contextmanager
def replacing(path: str) -> Iterator[str]:
    """A temporary file next to ``path`` to write to. It takes the place of ``path`` at the
    end, or is deleted if something goes wrong."""
    target = Path(path)
    temporary = str(target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp"))
    # 0o666 applies the user's umask; tempfile's 0o600 would keep others in a shared folder
    # from reading the file.
    os.close(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666))
    try:
        yield temporary
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def copy_graph(
    spec: ChartSpec,
    data: ChartData | None,
    vector_format: Literal["svg", "pdf"],
    dpi: float = COPY_DPI,
) -> CopiedGraph:
    """``spec`` drawing ``data`` for the clipboard: a PNG at ``dpi`` and a drawing.

    The text of a copied SVG is drawn as shapes: the program it is pasted in need not
    have the graph's font. A PDF has its font embedded."""
    import matplotlib

    png, vector = io.BytesIO(), io.BytesIO()
    with matplotlib.rc_context(cast(Any, {**chart_rc(spec), "svg.fonttype": "path"})):
        _save(make_figure(spec, data), png, ExportFormat.PNG, dpi)
        # A new figure: saving at another resolution must not depend on the first save.
        _save(make_figure(spec, data), vector, ExportFormat(vector_format), dpi)
    return CopiedGraph(png.getvalue(), vector.getvalue(), vector_format)


METADATA: dict[ExportFormat, dict[str, Any]] = {
    ExportFormat.PNG: {"Software": "Curvis"},
    ExportFormat.SVG: {"Creator": "Curvis", "Date": None},
    ExportFormat.PDF: {"Creator": "Curvis", "Producer": "Curvis", "CreationDate": None},
}
"""What a file says about itself: no date, so the same graph gives the same file."""


def _save(fig: Any, target: str | io.BytesIO, fmt: ExportFormat, dpi: float) -> None:
    fig.savefig(
        target, format=fmt.value, dpi=dpi, facecolor=fig.get_facecolor(), metadata=METADATA[fmt]
    )


def _save_tiff(fig: Any, target: str, dpi: float, colors: TiffColors) -> None:
    """Matplotlib's own TIFF has an alpha channel, which journals refuse."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from PIL import Image  # Matplotlib needs Pillow, so it is always there

    fig.set_dpi(dpi)
    canvas: Any = FigureCanvasAgg(fig)
    canvas.draw()
    # The page is opaque, so the alpha channel can go without changing a pixel.
    save_tiff(Image.fromarray(np.asarray(canvas.buffer_rgba())).convert("RGB"), target, dpi, colors)


def save_tiff(image: Any, target: str, dpi: float, colors: TiffColors) -> None:
    """Write an RGB ``image`` as journals ask for it, in ``colors``."""
    extra: dict[str, Any] = {}
    if colors is TiffColors.CMYK:
        image = _to_cmyk(image)
        extra = {"icc_profile": CMYK_PROFILE.read_bytes()}
    image.save(
        target,
        format="TIFF",
        compression="tiff_lzw",
        dpi=(dpi, dpi),
        tiffinfo={_TIFF_SOFTWARE: "Curvis"},
        **extra,
    )


def _to_cmyk(image: Any) -> Any:
    """The sRGB ``image`` in the inks of :data:`CMYK_PROFILE`: colours the paper can show
    stay as they are, the others become the nearest it can, and black the darkest."""
    from PIL import ImageCms

    transform = ImageCms.buildTransform(
        ImageCms.createProfile("sRGB"),
        ImageCms.getOpenProfile(io.BytesIO(CMYK_PROFILE.read_bytes())),
        "RGB",
        "CMYK",
        ImageCms.Intent.RELATIVE_COLORIMETRIC,
        ImageCms.Flags.BLACKPOINTCOMPENSATION,
    )
    return ImageCms.applyTransform(image, transform)


def render_image(
    spec: ChartSpec, data: ChartData | None, dpi: float
) -> tuple[npt.NDArray[np.uint8], tuple[float, float, float, float]]:
    """The graph as an RGBA array at ``dpi`` and its plot area (left, top, width, height)
    in pixels from the top left. For the image-diff tests and screenshots."""
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    with matplotlib.rc_context(cast(Any, chart_rc(spec))):
        fig = make_figure(spec, data)
        fig.set_dpi(dpi)
        canvas: Any = FigureCanvasAgg(fig)
        canvas.draw()
        image = np.asarray(canvas.buffer_rgba()).copy()
        box = fig.axes[0].get_window_extent()
        height = image.shape[0]
    return image, (float(box.x0), float(height - box.y1), float(box.width), float(box.height))


__all__ = (
    "COPY_DPI",
    "DEFAULT_DPI",
    "CopiedGraph",
    "ExportFormat",
    "TiffColors",
    "copy_graph",
    "export_graph",
    "render_image",
)
