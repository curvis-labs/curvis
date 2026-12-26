"""Draws a metafile of Curvis as pixels, for tests on any system. It knows only the records
that Curvis writes, and fails on any other."""

from __future__ import annotations

import struct
from typing import Any

import numpy as np
import numpy.typing as npt
from PIL import Image

STOCK = 0x80000000


def records(data: bytes) -> list[tuple[int, bytes]]:
    """The records of the metafile ``data``: number and contents."""
    at, found = 0, []
    while at < len(data):
        kind, size = struct.unpack_from("<II", data, at)
        assert size % 4 == 0 and size >= 8 and at + size <= len(data)
        found.append((kind, data[at + 8 : at + size]))
        at += size
    assert found[0][0] == 1 and found[-1][0] == 14
    signature, _version, size, count = struct.unpack_from("<4sIII", data, 40)
    assert (signature, size, count) == (b" EMF", len(data), len(found))
    return found


def play(data: bytes, dpi: float) -> npt.NDArray[np.uint8]:
    """The metafile ``data`` as an RGB image at ``dpi``."""
    from matplotlib.backends.backend_agg import RendererAgg
    from matplotlib.path import Path
    from matplotlib.transforms import Affine2D, Bbox, TransformedPath

    right, bottom = struct.unpack_from("<2i", data, 16)
    units = struct.unpack_from("<i", data, 72)[0] / 10
    scale = dpi / units
    width, height = round((right + 1) * scale), round((bottom + 1) * scale)
    agg: Any = RendererAgg(width, height, dpi)
    page = np.asarray(agg.buffer_rgba())
    to_pixels = Affine2D().scale(scale, -scale).translate(0, height)

    tool: tuple[Any, ...] | None = None
    selected = False
    clip: list[Any] | None = None
    points: list[tuple[int, int]] = []
    codes: list[int] = []

    def draw(face: Any, line: Any) -> None:
        gc = agg.new_gc()
        gc.set_snap(False)
        if clip is not None:
            left, top, over, below = clip[0]
            gc.set_clip_rectangle(Bbox([[left, below], [over, top]]).transformed(to_pixels))
            if clip[1] is not None:
                gc.set_clip_path(TransformedPath(clip[1], to_pixels))
        gc.set_linewidth(0)
        if line is not None:
            style, thick, color = line
            gc.set_linewidth(thick / units * 72)
            gc.set_foreground(color)
            gc.set_capstyle({0: "round", 0x100: "projecting", 0x200: "butt"}[style & 0xF00])
            gc.set_joinstyle({0: "round", 0x1000: "bevel", 0x2000: "miter"}[style & 0xF000])
        agg.draw_path(gc, Path(points, codes), to_pixels, face)
        gc.restore()

    for kind, body in records(data)[1:-1]:
        if kind in (19, 21):  # fill mode, stretch mode
            continue
        if kind == 33:
            assert clip is None
            clip = [None, None]
        elif kind == 34:
            assert clip is not None and not selected
            clip = None
        elif kind == 30:
            assert clip is not None
            clip[0] = struct.unpack("<4i", body)
        elif kind == 67:
            assert clip is not None
            clip[1] = Path(points, codes)
        elif kind == 39:
            _n, _style, color, _hatch = struct.unpack("<4I", body)
            tool = ("brush", _rgb(color))
        elif kind == 95:
            fields = struct.unpack("<11I", body)
            tool = ("pen", (fields[5], fields[6], _rgb(fields[8])))
        elif kind == 37:
            selected = struct.unpack("<I", body)[0] < STOCK
            assert not selected or tool is not None
        elif kind == 40:
            assert not selected
            tool = None
        elif kind == 59:
            points, codes = [], []
        elif kind == 60:
            pass
        elif kind == 27:
            points.append(struct.unpack("<2i", body))
            codes.append(1)
        elif kind == 61:
            points.append(points[-1])
            codes.append(79)
        elif kind in (5, 6):
            count = struct.unpack_from("<I", body, 16)[0]
            run = np.frombuffer(body, "<i4", count * 2, 20).reshape(-1, 2)
            points += [tuple(p) for p in run.tolist()]
            codes += [4 if kind == 5 else 2] * count
        elif kind == 62:
            assert selected and tool is not None and tool[0] == "brush"
            draw(tool[1], None)
        elif kind == 64:
            assert selected and tool is not None and tool[0] == "pen"
            draw(None, tool[1])
        elif kind == 81:
            left, top, _sx, _sy, across, down = struct.unpack_from("<6i", body, 16)
            wide, high = struct.unpack_from("<2i", body, 64)
            stride = (across * 3 + 3) // 4 * 4
            rows = np.frombuffer(body, np.uint8, stride * down, 112).reshape(down, stride)
            pixels = rows[::-1, : across * 3].reshape(down, across, 3)[..., ::-1]
            x0, y0 = round(left * scale), round(top * scale)
            x1, y1 = round((left + wide) * scale), round((top + high) * scale)
            image = Image.fromarray(np.ascontiguousarray(pixels)).resize(
                (max(1, x1 - x0), max(1, y1 - y0))
            )
            under = Image.fromarray(page.copy())
            under.paste(image, (x0, y0))
            page[:] = np.asarray(under)
        else:
            raise AssertionError(f"unknown record {kind}")
    assert clip is None and tool is None
    return page[..., :3].copy()


def _rgb(color: int) -> tuple[float, float, float]:
    return (color & 255) / 255, (color >> 8 & 255) / 255, (color >> 16 & 255) / 255
