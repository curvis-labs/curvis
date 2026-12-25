"""Puts a copied graph on the clipboard, as an image and as a drawing.

The program it is pasted in picks the form it prefers:

- **Windows and Linux**: a bitmap and an SVG under its media type, ``image/svg+xml``,
  which is also the name of the clipboard format on Windows.
- **macOS**: a PNG and a PDF under Apple's names for them. Qt gives every type it does not
  know a name of its own there (``com.trolltech.anymime.application--pdf``), which other
  programs do not read, so the PDF goes on the pasteboard through AppKit itself.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import sys
from typing import Any, Literal

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication, QImage

from curvis.charts.render_mpl.export import CopiedGraph

SVG_TYPE = "image/svg+xml"
PASTEBOARD_PNG = "public.png"
PASTEBOARD_PDF = "com.adobe.pdf"


def vector_format() -> Literal["svg", "pdf"]:
    """The kind of drawing that programs on this platform paste."""
    return "pdf" if sys.platform == "darwin" else "svg"


def set_clipboard(graph: CopiedGraph) -> None:
    """Replace what is on the clipboard with ``graph``."""
    if graph.vector_format == "pdf" and QGuiApplication.platformName() == "cocoa":
        set_pasteboard({PASTEBOARD_PDF: graph.vector, PASTEBOARD_PNG: graph.png})
        return
    QGuiApplication.clipboard().setMimeData(mime_data(graph))


def set_figure(project: bytes, picture: CopiedGraph, shown: str) -> None:
    """Put ``picture`` of the graph or layout ``shown`` on the clipboard as a figure that holds
    the project file ``project`` and opens in Curvis from the document it is pasted in
    (Windows only)."""
    if sys.platform != "win32":
        raise OSError("only possible on Windows")
    from curvis.ole.figure import Figure
    from curvis.ole.objects import copy_figure

    copy_figure(Figure(project, picture.png, picture.vector, shown))


def mime_data(graph: CopiedGraph) -> QMimeData:
    """``graph`` as Qt's clipboard takes it."""
    image = QImage.fromData(graph.png)  # keeps the resolution, so the size in cm
    # The page is opaque; some programs draw a bitmap with an alpha channel on black.
    image.convertTo(QImage.Format.Format_RGB32)
    mime = QMimeData()
    mime.setImageData(image)
    if graph.vector_format == "svg":
        mime.setData(SVG_TYPE, graph.vector)
    return mime


def set_pasteboard(items: dict[str, bytes], name: str | None = None) -> None:
    """Put ``items`` (uniform type identifier: data) on the macOS pasteboard, the
    preferred one first. ``name`` is a pasteboard other than the clipboard, for tests."""
    objc = ctypes.CDLL(ctypes.util.find_library("objc"))
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
    assert address is not None

    def send(
        receiver: int | None, selector: bytes, *args: tuple[Any, Any], result: Any = ctypes.c_void_p
    ) -> Any:
        """Call a method; ``args`` are (ctypes type, value) pairs."""
        types = [kind for kind, _value in args]
        call = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p, *types)(address)
        return call(receiver, objc.sel_registerName(selector), *[value for _kind, value in args])

    def cls(class_name: bytes) -> Any:
        return objc.objc_getClass(class_name)

    def string(text: str) -> Any:
        return send(
            cls(b"NSString"), b"stringWithUTF8String:", (ctypes.c_char_p, text.encode("utf-8"))
        )

    pool = send(cls(b"NSAutoreleasePool"), b"new")
    try:
        if name is None:
            board = send(cls(b"NSPasteboard"), b"generalPasteboard")
        else:
            board = send(
                cls(b"NSPasteboard"), b"pasteboardWithName:", (ctypes.c_void_p, string(name))
            )
        send(board, b"clearContents", result=ctypes.c_long)
        for uti, content in items.items():
            data = send(
                cls(b"NSData"),
                b"dataWithBytes:length:",
                (ctypes.c_char_p, content),
                (ctypes.c_ulong, len(content)),
            )
            stored = send(
                board,
                b"setData:forType:",
                (ctypes.c_void_p, data),
                (ctypes.c_void_p, string(uti)),
                result=ctypes.c_bool,
            )
            if not stored:
                raise OSError("the clipboard did not take it")
    finally:
        send(pool, b"drain", result=None)


__all__ = (
    "SVG_TYPE",
    "mime_data",
    "set_clipboard",
    "set_figure",
    "set_pasteboard",
    "vector_format",
)
