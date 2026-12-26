"""Plays the part of Word: a document that holds one figure, through Windows' own functions
(OleCreateFromData, OleLoad, OleSave and the default handler). Windows only."""

from __future__ import annotations

import ctypes
import struct
import sys
from ctypes import byref, c_void_p
from ctypes.wintypes import DWORD, LPCWSTR
from pathlib import Path
from typing import Any

if sys.platform != "win32":
    raise ImportError("only on Windows")

from curvis.ole import com
from curvis.ole.com import ComObject, Interface, Pointer
from curvis.ole.figure import Figure

OLERENDER_DRAW = 1
STGM = 0x12  # read and write, share exclusive
OLECLOSE_SAVEIFDIRTY, OLECLOSE_NOSAVE = 0, 1

_P, ole32 = com._P, com.ole32
com._declare(ole32, "OleGetClipboard", ctypes.c_long, _P)
com._declare(
    ole32,
    "OleCreateFromData",
    ctypes.c_long,
    *(c_void_p, com._G, DWORD, com._FE, c_void_p, c_void_p, _P),
)
com._declare(ole32, "OleLoad", ctypes.c_long, c_void_p, com._G, c_void_p, _P)
com._declare(ole32, "OleSave", ctypes.c_long, c_void_p, c_void_p, ctypes.c_int)
com._declare(ole32, "OleIsRunning", ctypes.c_int, c_void_p)
com._declare(ole32, "OleSetContainedObject", ctypes.c_long, c_void_p, ctypes.c_int)
com._declare(ole32, "StgCreateDocfile", ctypes.c_long, LPCWSTR, DWORD, DWORD, _P)
com._declare(
    ole32,
    "StgOpenStorage",
    ctypes.c_long,
    *(LPCWSTR, c_void_p, DWORD, c_void_p, DWORD, _P),
)
com._declare(com.gdi32, "GetEnhMetaFileBits", ctypes.c_uint, com.HANDLE, ctypes.c_uint, c_void_p)
com._declare(com.gdi32, "GetMetaFileBitsEx", ctypes.c_uint, com.HANDLE, ctypes.c_uint, c_void_p)

com._declare(ole32, "OleDraw", ctypes.c_long, c_void_p, DWORD, com.HANDLE, c_void_p)
com._declare(com.gdi32, "CreateCompatibleDC", com.HANDLE, com.HANDLE)
com._declare(com.gdi32, "DeleteDC", ctypes.c_int, com.HANDLE)
com._declare(com.gdi32, "SelectObject", com.HANDLE, com.HANDLE, com.HANDLE)
com._declare(com.gdi32, "DeleteObject", ctypes.c_int, com.HANDLE)
com._declare(
    com.gdi32,
    "CreateDIBSection",
    com.HANDLE,
    *(com.HANDLE, ctypes.c_char_p, ctypes.c_uint, _P, com.HANDLE, DWORD),
)

ICLIENTSITE = Interface(
    [com.IID_IOLECLIENTSITE],
    [
        ("SaveObject", ()),
        ("GetMoniker", (DWORD, DWORD, _P)),
        ("GetContainer", (_P,)),
        ("ShowObject", ()),
        ("OnShowWindow", (ctypes.c_int,)),
        ("RequestNewObjectLayout", ()),
    ],
)


class Site(ComObject):
    """What the document is for its figure (IOleClientSite)."""

    interfaces = (ICLIENTSITE,)

    def __init__(self, document: WordDocument) -> None:
        super().__init__()
        self.document = document
        self.events: list[str] = []

    def SaveObject(self) -> None:  # noqa: N802
        self.events.append("save")
        self.document.save()

    def GetMoniker(self, _assign: int, _which: int, out: Any) -> int:  # noqa: N802
        out[0] = None
        return com.E_NOTIMPL

    def GetContainer(self, out: Any) -> int:  # noqa: N802
        out[0] = None
        return com.E_NOINTERFACE

    def ShowObject(self) -> None:  # noqa: N802
        self.events.append("show")

    def OnShowWindow(self, shown: int) -> None:  # noqa: N802
        self.events.append("opened" if shown else "closed")

    def RequestNewObjectLayout(self) -> int:  # noqa: N802
        return com.E_NOTIMPL


def _out(code: int, out: c_void_p, what: str) -> Pointer:
    com.check(code, what)
    return Pointer(out.value, what)


class WordDocument:
    """A file on disk with one figure."""

    def __init__(self, path: Path, storage: Pointer) -> None:
        self.path = path
        self.storage: Pointer | None = storage
        self.site = Site(self)
        self.site.add_ref()
        self.object: Pointer | None = None

    @classmethod
    def paste(cls, path: Path) -> WordDocument:
        """A new document with the figure on the clipboard."""
        out, data = c_void_p(), c_void_p()
        mode = com.STGM_CREATE_EXCLUSIVE
        document = cls(
            path, _out(ole32.StgCreateDocfile(str(path), mode, 0, byref(out)), out, "new")
        )
        source = _out(ole32.OleGetClipboard(byref(data)), data, "OleGetClipboard")
        made = c_void_p()
        iid = com.GUID.of(com.IID_IOLEOBJECT)
        assert document.storage is not None
        code = ole32.OleCreateFromData(
            source.address,
            byref(iid),
            OLERENDER_DRAW,
            None,
            document.site.address(),
            document.storage.address,
            byref(made),
        )
        document._use(_out(code, made, "OleCreateFromData"))
        document.save()
        return document

    @classmethod
    def open(cls, path: Path) -> WordDocument:
        out, made = c_void_p(), c_void_p()
        code = ole32.StgOpenStorage(str(path), None, STGM, None, 0, byref(out))
        document = cls(path, _out(code, out, "StgOpenStorage"))
        assert document.storage is not None
        iid = com.GUID.of(com.IID_IOLEOBJECT)
        code = ole32.OleLoad(
            document.storage.address, byref(iid), document.site.address(), byref(made)
        )
        document._use(_out(code, made, "OleLoad"))
        return document

    def _use(self, object_: Pointer) -> None:
        self.object = object_
        com.check(ole32.OleSetContainedObject(object_.address, True), "OleSetContainedObject")
        object_.call(5, (LPCWSTR, "Word"), (LPCWSTR, "Report.docx"))  # SetHostNames

    @property
    def is_running(self) -> bool:
        assert self.object is not None
        return bool(ole32.OleIsRunning(self.object.address))

    def double_click(self) -> int:
        assert self.object is not None
        return com.check(
            self.object.call(
                11,
                (com.LONG, 0),
                (c_void_p, None),
                (c_void_p, self.site.address()),
                (com.LONG, 0),
                (com.HANDLE, None),
                (c_void_p, None),
            ),
            "DoVerb",
        )

    def save(self) -> None:
        assert self.object is not None and self.storage is not None
        persist = self.object.query(com.IID_IPERSISTSTORAGE)
        code = ole32.OleSave(persist.address, self.storage.address, True)
        com.check(code, "OleSave")
        com.check(persist.call(8, (c_void_p, None)), "SaveCompleted")
        com.check(self.storage.call(9, (DWORD, 0)), "Commit")

    def picture(self) -> bytes:
        """The picture that the document draws."""
        assert self.object is not None
        data = self.object.query(com.IID_IDATAOBJECT)
        problems = []
        for kind, tymed in (
            (com.CF_ENHMETAFILE, com.TYMED_ENHMF),
            (com.CF_METAFILEPICT, com.TYMED_MFPICT),
        ):
            wanted = com.FORMATETC(kind, None, com.DVASPECT_CONTENT, -1, tymed)
            medium = com.STGMEDIUM()
            code = data.call(3, (com._FE, byref(wanted)), (com._SM, byref(medium)))
            if code < 0:
                problems.append(com.ComError(code, f"GetData {kind}"))
                continue
            try:
                return _bits(kind, medium.u.handle)
            finally:
                ole32.ReleaseStgMedium(byref(medium))
        raise problems[0]

    def draw(self, width: int, height: int) -> bytes:
        """What the document looks like where the figure is: rows from the top, each pixel
        blue, green, red and an unused byte."""
        assert self.object is not None
        info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = c_void_p()
        dc = com.gdi32.CreateCompatibleDC(None)
        section = com.gdi32.CreateDIBSection(dc, info, 0, byref(bits), None, 0)
        old = com.gdi32.SelectObject(dc, section)
        try:
            area = (com.LONG * 4)(0, 0, width, height)
            code = ole32.OleDraw(self.object.address, com.DVASPECT_CONTENT, dc, area)
            com.check(code, "OleDraw")
            com.gdi32.GdiFlush()
            return ctypes.string_at(bits, width * height * 4)
        finally:
            com.gdi32.SelectObject(dc, old)
            com.gdi32.DeleteObject(section)
            com.gdi32.DeleteDC(dc)

    def close(self, *, save: bool = True) -> None:
        """Close the document, and the figure if it is open in Curvis."""
        assert self.object is not None
        option = OLECLOSE_SAVEIFDIRTY if save else OLECLOSE_NOSAVE
        com.check(self.object.call(6, (DWORD, option)), "Close")
        self.object.call(3, (c_void_p, None))  # SetClientSite
        self.object.release()
        self.object = None
        assert self.storage is not None
        self.storage.release()
        self.storage = None
        self.site.release()


def _bits(kind: int, handle: int) -> bytes:
    if kind == com.CF_ENHMETAFILE:
        read = com.gdi32.GetEnhMetaFileBits
    else:
        read = com.gdi32.GetMetaFileBitsEx
        picture = ctypes.cast(
            com.kernel32.GlobalLock(handle), ctypes.POINTER(com.METAFILEPICT)
        ).contents
        metafile = picture.hMF
        com.kernel32.GlobalUnlock(handle)
        handle = metafile
    size = read(handle, 0, None)
    buffer = ctypes.create_string_buffer(size)
    read(handle, size, buffer)
    return buffer.raw


def stored_figure(path: Path) -> Figure:
    """The figure in the file of a closed document."""
    from curvis.ole.objects import read_figure

    out = c_void_p()
    code = ole32.StgOpenStorage(str(path), None, STGM, None, 0, byref(out))
    return read_figure(_out(code, out, "StgOpenStorage"))
