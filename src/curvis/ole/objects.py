"""The COM objects of a figure: the one on the clipboard, and the one a document talks to
while its figure is open in Curvis."""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("OLE is only on Windows")

import ctypes
import logging
import zlib
from collections.abc import Callable
from ctypes.wintypes import DWORD
from typing import Any, ClassVar, Protocol

from curvis.ole import CLSID, USER_TYPE, com
from curvis.ole.com import ComError, ComObject, Interface, Pointer
from curvis.ole.figure import Figure

log = logging.getLogger(__name__)

PROJECT_STREAM, PICTURE_STREAM = "CurvisProject", "CurvisPicture"
DRAWING_STREAM, SHOWN_STREAM = "CurvisDrawing", "CurvisShown"
"""Not in figures of the trial version. The drawing is compressed."""
CLOSE_WITHOUT_SAVING = 1  # OLECLOSE_NOSAVE
VERB_PRIMARY, VERB_SHOW, VERB_OPEN, VERB_HIDE = 0, -1, -2, -3
DATADIR_GET = 1

EMBED_SOURCE = com.user32.RegisterClipboardFormatW("Embed Source")
OBJECT_DESCRIPTOR = com.user32.RegisterClipboardFormatW("Object Descriptor")

_TYMED = {
    EMBED_SOURCE: com.TYMED_ISTORAGE,
    OBJECT_DESCRIPTOR: com.TYMED_HGLOBAL,
    com.CF_ENHMETAFILE: com.TYMED_ENHMF,
    com.CF_METAFILEPICT: com.TYMED_MFPICT,
    com.CF_DIB: com.TYMED_HGLOBAL,
}
"""The formats a figure comes in, the preferred one first, and what each is handed over in."""


def write_figure(storage: Pointer, figure: Figure) -> None:
    """Put ``figure`` in the storage a document has for it."""
    clsid = com.GUID.of(CLSID)
    com.check(com.ole32.WriteClassStg(storage.address, ctypes.byref(clsid)), "WriteClassStg")
    code = com.ole32.WriteFmtUserTypeStg(storage.address, EMBED_SOURCE, USER_TYPE)
    com.check(code, "WriteFmtUserTypeStg")
    com.write_stream(storage, PROJECT_STREAM, figure.project)
    com.write_stream(storage, PICTURE_STREAM, figure.png)
    com.write_stream(storage, DRAWING_STREAM, zlib.compress(figure.metafile))
    com.write_stream(storage, SHOWN_STREAM, figure.shown.encode("utf-8"))


def read_figure(storage: Pointer) -> Figure:
    drawing = com.read_stream(storage, DRAWING_STREAM, missing=b"")
    return Figure(
        com.read_stream(storage, PROJECT_STREAM),
        com.read_stream(storage, PICTURE_STREAM),
        zlib.decompress(drawing) if drawing else b"",
        com.read_stream(storage, SHOWN_STREAM, missing=b"").decode("utf-8"),
    )


def object_descriptor(figure: Figure) -> bytes:
    """What Paste special says about the figure."""
    start = ctypes.sizeof(com.OBJECTDESCRIPTOR)
    name, source = (f"{text}\0".encode("utf-16-le") for text in (USER_TYPE, "Curvis"))
    head = com.OBJECTDESCRIPTOR(
        start + len(name) + len(source),
        com.GUID.of(CLSID),
        com.DVASPECT_CONTENT,
        com.SIZEL(*figure.size),
        com.SIZEL(0, 0),
        0,
        start,
        start + len(name),
    )
    return bytes(head) + name + source


class FigureData(ComObject):
    """A figure as data (IDataObject): to embed, or as a plain picture."""

    interfaces: ClassVar[tuple[Interface, ...]] = (com.IDATAOBJECT,)

    def __init__(self, figure: Figure | None = None) -> None:
        super().__init__()
        self.figure = figure

    def _content(self) -> Figure:
        if self.figure is None:
            raise ComError(com.E_UNEXPECTED, "Reading an empty figure")
        return self.figure

    def QueryGetData(self, wanted: Any) -> int:  # noqa: N802 (COM's names)
        asked = wanted.contents
        tymed = _TYMED.get(asked.cfFormat)
        if tymed is None:
            return com.DV_E_FORMATETC
        if asked.dwAspect != com.DVASPECT_CONTENT:
            return com.DV_E_DVASPECT
        return com.S_OK if asked.tymed & tymed else com.DV_E_TYMED

    def GetData(self, wanted: Any, medium: Any) -> int:  # noqa: N802
        problem = self.QueryGetData(wanted)
        if problem:
            return problem
        figure, kind = self._content(), wanted.contents.cfFormat
        if kind == EMBED_SOURCE:
            storage = com.memory_storage()
            write_figure(storage, figure)
            storage.call(1)  # AddRef: the medium has a reference of its own
            handle = storage.address
        elif kind == com.CF_ENHMETAFILE:
            handle = com.enhanced_metafile(figure.metafile)
        elif kind == com.CF_METAFILEPICT:
            handle = com.metafile_picture(figure.metafile, figure.size)
        elif kind == com.CF_DIB:
            handle = com.global_memory(figure.bitmap.dib)
        else:
            handle = com.global_memory(object_descriptor(figure))
        out = medium.contents
        out.tymed, out.u.handle, out.pUnkForRelease = _TYMED[kind], handle, None
        return com.S_OK

    def GetDataHere(self, wanted: Any, medium: Any) -> int:  # noqa: N802
        out = medium.contents
        if wanted.contents.cfFormat != EMBED_SOURCE:
            return com.DV_E_FORMATETC
        if out.tymed != com.TYMED_ISTORAGE or not out.u.pointer:
            return com.DV_E_TYMED
        write_figure(Pointer(out.u.pointer, "IStorage", add_ref=True), self._content())
        return com.S_OK

    def GetCanonicalFormatEtc(self, _wanted: Any, out: Any) -> int:  # noqa: N802
        out.contents.ptd = None
        return com.DATA_S_SAMEFORMATETC

    def SetData(self, _format: Any, _medium: Any, _release: int) -> int:  # noqa: N802
        return com.E_NOTIMPL

    def EnumFormatEtc(self, direction: int, out: Any) -> int:  # noqa: N802
        if direction != DATADIR_GET:
            return com.E_NOTIMPL
        formats = (com.FORMATETC * len(_TYMED))(
            *(
                com.FORMATETC(f, None, com.DVASPECT_CONTENT, -1, tymed)
                for f, tymed in _TYMED.items()
            )
        )
        return int(com.shell32.SHCreateStdEnumFmtEtc(len(formats), formats, out))

    def DAdvise(self, _format: Any, _flags: int, _sink: int, _out: Any) -> int:  # noqa: N802
        return com.OLE_E_ADVISENOTSUPPORTED

    def DUnadvise(self, _connection: int) -> int:  # noqa: N802
        return com.OLE_E_ADVISENOTSUPPORTED

    def EnumDAdvise(self, _out: Any) -> int:  # noqa: N802
        return com.OLE_E_ADVISENOTSUPPORTED


class Editor(Protocol):
    """Curvis, as the object of a figure sees it."""

    def show_figure(self, figure: EmbeddedObject) -> bool:
        """Open the figure in a tab, or bring its tab to the front. False if it cannot be
        opened; the user is told why."""

    def close_figure(self, figure: EmbeddedObject, save: bool) -> None:
        """The document closes the figure: save its changes if ``save``, and close its tab."""

    def forget_figure(self, figure: EmbeddedObject) -> None:
        """The document has let go of the figure."""


class EmbeddedObject(FigureData):
    """A figure of a document that is being used: the document has it loaded, and shown or
    edited in Curvis (IOleObject, IPersistStorage and IDataObject)."""

    interfaces: ClassVar[tuple[Interface, ...]] = (
        com.IOLEOBJECT,
        com.IDATAOBJECT,
        com.IPERSISTSTORAGE,
    )

    def __init__(self, editor: Editor) -> None:
        super().__init__()
        self.editor = editor
        self.document_name = ""
        self._dirty = False
        self._shown = False
        self._site: Pointer | None = None
        self._ole_advise = _holder(com.ole32.CreateOleAdviseHolder)
        self._data_advise = _holder(com.ole32.CreateDataAdviseHolder)

    def on_released(self) -> None:
        self._site = None
        self.editor.forget_figure(self)

    # --- what Curvis does ----------------------------------------------------------------

    def update(self, figure: Figure) -> None:
        """Put the changed ``figure`` and its picture in the document."""
        self.figure = figure
        self._dirty = True
        self._tell_data_changed()
        if self._site is not None:
            com.check(self._site.call(3), "Saving the figure in the document")  # SaveObject
        self._ole_advise.call(7)  # SendOnSave

    def closed(self) -> None:
        """The figure is no longer open in Curvis: let the document know."""
        self.add_ref()  # until the end of this method
        try:
            if self._shown and self._site is not None:
                self._site.call(7, (ctypes.c_int, 0))  # OnShowWindow
            self._shown = False
            self._ole_advise.call(8)  # SendOnClose
        finally:
            self.release()

    def disconnect(self) -> None:
        """Let go of a document that did not let go itself. Not during a call from it: the
        call would fail."""
        self.add_ref()
        try:
            com.ole32.CoDisconnectObject(self.address(), 0)
        finally:
            self.release()

    def _tell_data_changed(self) -> None:
        data = self.address(1)  # IDataObject
        self._data_advise.call(6, (ctypes.c_void_p, data), (DWORD, 0), (DWORD, 0))

    # --- IOleObject ----------------------------------------------------------------------

    def SetClientSite(self, site: int | None) -> None:  # noqa: N802
        self._site = Pointer(site, "IOleClientSite", add_ref=True) if site else None

    def GetClientSite(self, out: Any) -> None:  # noqa: N802
        if self._site is not None:
            self._site.call(1)  # AddRef
        out[0] = self._site.address if self._site is not None else None

    def SetHostNames(self, _app: str | None, document: str | None) -> None:  # noqa: N802
        self.document_name = document or ""

    def Close(self, option: int) -> None:  # noqa: N802
        self.add_ref()
        try:
            self.editor.close_figure(self, option != CLOSE_WITHOUT_SAVING)
        finally:
            self.release()

    def SetMoniker(self, _which: int, _moniker: int) -> None:  # noqa: N802
        return None

    def GetMoniker(self, _assign: int, _which: int, out: Any) -> int:  # noqa: N802
        out[0] = None
        return com.E_NOTIMPL

    def InitFromData(self, _data: int, _creation: int, _reserved: int) -> int:  # noqa: N802
        return com.E_NOTIMPL

    def GetClipboardData(self, _reserved: int, out: Any) -> int:  # noqa: N802
        out[0] = None
        return com.E_NOTIMPL

    def DoVerb(  # noqa: N802
        self, verb: int, _message: Any, site: int | None, _index: int, _parent: Any, _rect: Any
    ) -> int:
        if verb == VERB_HIDE:
            return com.S_OK
        if verb < VERB_HIDE:  # editing inside the document's window
            return com.E_NOTIMPL
        if not self.editor.show_figure(self):
            return com.S_OK
        active = Pointer(site, "IOleClientSite", add_ref=True) if site else self._site
        if active is not None:
            active.call(6)  # ShowObject
            active.call(7, (ctypes.c_int, 1))  # OnShowWindow: hatches the picture
        self._shown = True
        return com.S_OK if verb <= VERB_PRIMARY else com.OLEOBJ_S_INVALIDVERB

    def EnumVerbs(self, _out: Any) -> int:  # noqa: N802
        return com.OLE_S_USEREG

    def Update(self) -> None:  # noqa: N802
        return None

    def IsUpToDate(self) -> None:  # noqa: N802
        return None

    def GetUserClassID(self, out: Any) -> None:  # noqa: N802
        out[0] = com.GUID.of(CLSID)

    def GetUserType(self, _form: int, out: Any) -> None:  # noqa: N802
        out[0] = com.task_string(USER_TYPE)

    def SetExtent(self, _aspect: int, _size: Any) -> int:  # noqa: N802
        return com.E_FAIL  # the size is that of the page; the document scales the picture

    def GetExtent(self, aspect: int, out: Any) -> int:  # noqa: N802
        if aspect != com.DVASPECT_CONTENT:
            return com.DV_E_DVASPECT
        out[0] = com.SIZEL(*self._content().size)
        return com.S_OK

    def Advise(self, sink: int, out: Any) -> int:  # noqa: N802
        return self._ole_advise.call(3, (ctypes.c_void_p, sink), (com._DW, out))

    def Unadvise(self, connection: int) -> int:  # noqa: N802
        return self._ole_advise.call(4, (DWORD, connection))

    def EnumAdvise(self, out: Any) -> int:  # noqa: N802
        return self._ole_advise.call(5, (com._P, out))

    def GetMiscStatus(self, _aspect: int, _out: Any) -> int:  # noqa: N802
        return com.OLE_S_USEREG

    def SetColorScheme(self, _palette: Any) -> int:  # noqa: N802
        return com.E_NOTIMPL

    # --- IDataObject: a document keeps its picture up to date with these --------------------

    def DAdvise(self, wanted: Any, flags: int, sink: int, out: Any) -> int:  # noqa: N802
        return self._data_advise.call(
            3,
            (ctypes.c_void_p, self.address(1)),
            (com._FE, wanted),
            (DWORD, flags),
            (ctypes.c_void_p, sink),
            (com._DW, out),
        )

    def DUnadvise(self, connection: int) -> int:  # noqa: N802
        return self._data_advise.call(4, (DWORD, connection))

    def EnumDAdvise(self, out: Any) -> int:  # noqa: N802
        return self._data_advise.call(5, (com._P, out))

    # --- IPersistStorage -----------------------------------------------------------------
    # The figure is in memory, so the storage is only used within Load and Save.

    def GetClassID(self, out: Any) -> None:  # noqa: N802
        out[0] = com.GUID.of(CLSID)

    def IsDirty(self) -> int:  # noqa: N802
        return com.S_OK if self._dirty else com.S_FALSE

    def InitNew(self, _storage: int) -> int:  # noqa: N802
        return com.E_NOTIMPL  # figures are made by copying, not from Insert object

    def Load(self, storage: int) -> None:  # noqa: N802
        self.figure = read_figure(Pointer(storage, "IStorage", add_ref=True))
        self._dirty = False

    def Save(self, storage: int | None, _same: int) -> None:  # noqa: N802
        write_figure(Pointer(storage, "IStorage", add_ref=True), self._content())

    def SaveCompleted(self, _storage: int | None) -> None:  # noqa: N802
        self._dirty = False

    def HandsOffStorage(self) -> None:  # noqa: N802
        return None


def _holder(create: Callable[..., int]) -> Pointer:
    out = ctypes.c_void_p()
    com.check(create(ctypes.byref(out)), "Creating an advise holder")
    return Pointer(out.value, "advise holder")


def copy_figure(figure: Figure) -> None:
    """Put ``figure`` on the clipboard, to stay there when Curvis is closed."""
    com.check(com.ole32.OleInitialize(None), "OleInitialize")
    data = FigureData(figure)
    data.add_ref()
    try:
        com.check(com.ole32.OleSetClipboard(data.address()), "OleSetClipboard")
        com.check(com.ole32.OleFlushClipboard(), "OleFlushClipboard")
    finally:
        data.release()
