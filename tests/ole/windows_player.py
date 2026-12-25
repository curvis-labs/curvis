"""Windows draws a metafile, as Word lets it do. Windows only."""

from __future__ import annotations

import ctypes
import struct
import sys
from ctypes import byref, c_void_p

if sys.platform != "win32":
    raise ImportError("only on Windows")

import numpy as np
import numpy.typing as npt
from PIL import Image

import tests.ole.container  # noqa: F401 (declares the functions of Windows used here)
from curvis.ole import com
from curvis.ole.emf import metafile_size

com._declare(com.gdi32, "PlayEnhMetaFile", ctypes.c_int, com.HANDLE, com.HANDLE, c_void_p)
FINER = 4
"""Windows does not smooth edges, so it draws this much larger."""


def play(data: bytes, dpi: float) -> npt.NDArray[np.uint8]:
    """The metafile ``data`` as an RGB image at ``dpi``."""
    size = [max(1, round(v / 2540 * dpi)) for v in metafile_size(data)]
    width, height = (v * FINER for v in size)
    info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = c_void_p()
    handle = com.enhanced_metafile(data)
    dc = com.gdi32.CreateCompatibleDC(None)
    section = com.gdi32.CreateDIBSection(dc, info, 0, byref(bits), None, 0)
    old = com.gdi32.SelectObject(dc, section)
    try:
        assert com.gdi32.PlayEnhMetaFile(dc, handle, (com.LONG * 4)(0, 0, width, height))
        com.gdi32.GdiFlush()
        drawn = ctypes.string_at(bits, width * height * 4)
    finally:
        com.gdi32.SelectObject(dc, old)
        com.gdi32.DeleteObject(section)
        com.gdi32.DeleteDC(dc)
        com.gdi32.DeleteEnhMetaFile(handle)
    image = Image.frombuffer("RGB", (width, height), drawn, "raw", "BGRX", 0, 1)
    return np.asarray(image.resize((size[0], size[1]), Image.Resampling.BOX))
