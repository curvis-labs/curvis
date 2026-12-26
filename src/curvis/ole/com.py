"""Just enough COM for an embedded object, in ``ctypes``: calling interfaces, implementing
them in Python, and the Windows functions and structures that go with them.

Everything runs on the main thread, where Qt has started OLE and receives the messages that
calls from other programs come in as.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("COM is only on Windows")

import ctypes
import logging
from collections.abc import Callable, Sequence
from ctypes import POINTER, Structure, Union, byref, c_long, c_ulong, c_void_p
from ctypes.wintypes import DWORD, HANDLE, LONG, LPCWSTR, LPVOID, WORD
from typing import Any, ClassVar

log = logging.getLogger(__name__)


def _signed(code: int) -> int:
    return code - (1 << 32) if code & 0x80000000 else code


S_OK, S_FALSE = 0, 1
E_NOTIMPL = _signed(0x80004001)
E_NOINTERFACE = _signed(0x80004002)
E_POINTER = _signed(0x80004003)
E_FAIL = _signed(0x80004005)
E_UNEXPECTED = _signed(0x8000FFFF)
OLE_E_ADVISENOTSUPPORTED = _signed(0x80040003)
DV_E_FORMATETC = _signed(0x80040064)
DV_E_TYMED = _signed(0x80040069)
DV_E_DVASPECT = _signed(0x8004006B)
CLASS_E_NOAGGREGATION = _signed(0x80040110)
OLEOBJ_S_INVALIDVERB = 0x00040180
OLE_S_USEREG = 0x00040000
DATA_S_SAMEFORMATETC = 0x00040130


class ComError(OSError):
    """A COM call failed."""

    def __init__(self, code: int, what: str) -> None:
        super().__init__(f"{what} failed (0x{code & 0xFFFFFFFF:08X})")
        self.code = _signed(code & 0xFFFFFFFF)


def check(code: int, what: str) -> int:
    if code < 0:
        raise ComError(code, what)
    return code


class GUID(Structure):
    _fields_ = (("a", DWORD), ("b", WORD), ("c", WORD), ("d", ctypes.c_ubyte * 8))

    @classmethod
    def of(cls, text: str) -> GUID:
        guid = cls()
        check(ole32.CLSIDFromString(text, byref(guid)), "CLSIDFromString")
        return guid

    @property
    def key(self) -> bytes:
        return bytes(self)


class FORMATETC(Structure):
    _fields_ = (
        ("cfFormat", WORD),
        ("ptd", c_void_p),
        ("dwAspect", DWORD),
        ("lindex", LONG),
        ("tymed", DWORD),
    )


class _Medium(Union):
    _fields_ = (("handle", c_void_p), ("pointer", c_void_p))


class STGMEDIUM(Structure):
    _fields_ = (("tymed", DWORD), ("u", _Medium), ("pUnkForRelease", c_void_p))


class SIZEL(Structure):
    _fields_ = (("cx", LONG), ("cy", LONG))


class OBJECTDESCRIPTOR(Structure):
    _fields_ = (
        ("cbSize", DWORD),
        ("clsid", GUID),
        ("dwDrawAspect", DWORD),
        ("sizel", SIZEL),
        ("pointl", SIZEL),
        ("dwStatus", DWORD),
        ("dwFullUserTypeName", DWORD),
        ("dwSrcOfCopy", DWORD),
    )


class METAFILEPICT(Structure):
    _fields_ = (("mm", LONG), ("xExt", LONG), ("yExt", LONG), ("hMF", HANDLE))


DVASPECT_CONTENT = 1
TYMED_HGLOBAL, TYMED_ISTORAGE, TYMED_MFPICT, TYMED_ENHMF = 1, 8, 32, 64
CF_METAFILEPICT, CF_DIB, CF_ENHMETAFILE = 3, 8, 14
MM_ANISOTROPIC = 8
GMEM_MOVEABLE = 2
STGM_CREATE_EXCLUSIVE = 0x1000 | 0x10 | 0x2  # create, share exclusive, read and write
STGM_READ_EXCLUSIVE = 0x10
STG_E_FILENOTFOUND = 0x80030002
CLSCTX_LOCAL_SERVER = 4
REGCLS_MULTIPLEUSE = 1

ole32 = ctypes.WinDLL("ole32")
user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")
shell32 = ctypes.WinDLL("shell32")


def _declare(library: Any, name: str, result: Any, *args: Any) -> None:
    function = getattr(library, name)
    function.restype, function.argtypes = result, args


_P, _DW = POINTER(c_void_p), POINTER(DWORD)
_declare(ole32, "CLSIDFromString", c_long, LPCWSTR, POINTER(GUID))
_declare(ole32, "OleInitialize", c_long, c_void_p)
_declare(ole32, "OleSetClipboard", c_long, c_void_p)
_declare(ole32, "OleFlushClipboard", c_long)
_declare(ole32, "CoRegisterClassObject", c_long, POINTER(GUID), c_void_p, DWORD, DWORD, _DW)
_declare(ole32, "CoRevokeClassObject", c_long, DWORD)
_declare(ole32, "CoDisconnectObject", c_long, c_void_p, DWORD)
_declare(ole32, "CoTaskMemAlloc", c_void_p, ctypes.c_size_t)
_declare(ole32, "CreateOleAdviseHolder", c_long, _P)
_declare(ole32, "CreateDataAdviseHolder", c_long, _P)
_declare(ole32, "CreateILockBytesOnHGlobal", c_long, HANDLE, ctypes.c_int, _P)
_declare(ole32, "StgCreateDocfileOnILockBytes", c_long, c_void_p, DWORD, DWORD, _P)
_declare(ole32, "WriteClassStg", c_long, c_void_p, POINTER(GUID))
_declare(ole32, "WriteFmtUserTypeStg", c_long, c_void_p, WORD, LPCWSTR)
_declare(ole32, "ReleaseStgMedium", None, POINTER(STGMEDIUM))
_declare(shell32, "SHCreateStdEnumFmtEtc", c_long, ctypes.c_uint, POINTER(FORMATETC), _P)
_declare(user32, "RegisterClipboardFormatW", ctypes.c_uint, LPCWSTR)
_declare(user32, "GetDC", HANDLE, HANDLE)
_declare(user32, "ReleaseDC", ctypes.c_int, HANDLE, HANDLE)
_declare(user32, "SetForegroundWindow", ctypes.c_int, HANDLE)
_declare(gdi32, "SetEnhMetaFileBits", HANDLE, ctypes.c_uint, ctypes.c_char_p)
_declare(gdi32, "DeleteEnhMetaFile", ctypes.c_int, HANDLE)
_declare(
    gdi32,
    "GetWinMetaFileBits",
    ctypes.c_uint,
    HANDLE,
    ctypes.c_uint,
    c_void_p,
    ctypes.c_int,
    HANDLE,
)
_declare(gdi32, "SetMetaFileBitsEx", HANDLE, ctypes.c_uint, c_void_p)
_declare(kernel32, "GlobalAlloc", HANDLE, ctypes.c_uint, ctypes.c_size_t)
_declare(kernel32, "GlobalLock", c_void_p, HANDLE)
_declare(kernel32, "GlobalUnlock", ctypes.c_int, HANDLE)

IID_IUNKNOWN = "{00000000-0000-0000-C000-000000000046}"
IID_ICLASSFACTORY = "{00000001-0000-0000-C000-000000000046}"
IID_IPERSIST = "{0000010C-0000-0000-C000-000000000046}"
IID_IPERSISTSTORAGE = "{0000010A-0000-0000-C000-000000000046}"
IID_IDATAOBJECT = "{0000010E-0000-0000-C000-000000000046}"
IID_IADVISESINK = "{0000010F-0000-0000-C000-000000000046}"
IID_IOLEOBJECT = "{00000112-0000-0000-C000-000000000046}"
IID_IOLECLIENTSITE = "{00000118-0000-0000-C000-000000000046}"


# --- calling ---------------------------------------------------------------------------


class Pointer:
    """An interface of another object. It counts as one reference, given back by
    :meth:`release` or when this is garbage collected."""

    def __init__(self, address: int | None, what: str, *, add_ref: bool = False) -> None:
        self.address = address or 0
        if not address:
            raise ComError(E_POINTER, what)
        self.what = what
        if add_ref:
            self._raw(1, c_ulong)

    def _raw(self, index: int, result: Any, *args: tuple[Any, Any]) -> Any:
        table = ctypes.cast(self.address, POINTER(POINTER(c_void_p))).contents
        prototype = ctypes.WINFUNCTYPE(result, c_void_p, *(kind for kind, _ in args))
        address = table[index]
        assert address is not None
        return prototype(address)(self.address, *(value for _, value in args))

    def call(self, index: int, *args: tuple[Any, Any]) -> int:
        """Call the method at ``index`` of the interface with (type, value) pairs; its result."""
        return int(self._raw(index, c_long, *args))

    def query(self, iid: str) -> Pointer:
        found = c_void_p()
        code = self.call(0, (POINTER(GUID), byref(GUID.of(iid))), (_P, byref(found)))
        check(code, f"QueryInterface of {self.what}")
        return Pointer(found.value, self.what)

    def release(self) -> None:
        if self.address:
            try:
                self._raw(2, c_ulong)
            finally:
                self.address = 0

    def __del__(self) -> None:
        if not sys.is_finalizing():
            self.release()


# --- implementing ----------------------------------------------------------------------

type Method = tuple[str, Sequence[Any]]


class Interface:
    """An interface that Python classes implement: its id and its methods, in order, after
    those of IUnknown. Each method gives an HRESULT."""

    def __init__(self, iids: Sequence[str], methods: Sequence[Method]) -> None:
        self.iids = iids
        self.methods = methods


_FE, _SM, _G = POINTER(FORMATETC), POINTER(STGMEDIUM), POINTER(GUID)
_BOOL, _INT = ctypes.c_int, ctypes.c_int

ICLASSFACTORY = Interface(
    [IID_ICLASSFACTORY],
    [("CreateInstance", (c_void_p, _G, _P)), ("LockServer", (_BOOL,))],
)
IPERSISTSTORAGE = Interface(
    [IID_IPERSISTSTORAGE, IID_IPERSIST],
    [
        ("GetClassID", (_G,)),
        ("IsDirty", ()),
        ("InitNew", (c_void_p,)),
        ("Load", (c_void_p,)),
        ("Save", (c_void_p, _BOOL)),
        ("SaveCompleted", (c_void_p,)),
        ("HandsOffStorage", ()),
    ],
)
IDATAOBJECT = Interface(
    [IID_IDATAOBJECT],
    [
        ("GetData", (_FE, _SM)),
        ("GetDataHere", (_FE, _SM)),
        ("QueryGetData", (_FE,)),
        ("GetCanonicalFormatEtc", (_FE, _FE)),
        ("SetData", (_FE, _SM, _BOOL)),
        ("EnumFormatEtc", (DWORD, _P)),
        ("DAdvise", (_FE, DWORD, c_void_p, _DW)),
        ("DUnadvise", (DWORD,)),
        ("EnumDAdvise", (_P,)),
    ],
)
IOLEOBJECT = Interface(
    [IID_IOLEOBJECT],
    [
        ("SetClientSite", (c_void_p,)),
        ("GetClientSite", (_P,)),
        ("SetHostNames", (LPCWSTR, LPCWSTR)),
        ("Close", (DWORD,)),
        ("SetMoniker", (DWORD, c_void_p)),
        ("GetMoniker", (DWORD, DWORD, _P)),
        ("InitFromData", (c_void_p, _BOOL, DWORD)),
        ("GetClipboardData", (DWORD, _P)),
        ("DoVerb", (LONG, LPVOID, c_void_p, LONG, HANDLE, LPVOID)),
        ("EnumVerbs", (_P,)),
        ("Update", ()),
        ("IsUpToDate", ()),
        ("GetUserClassID", (_G,)),
        ("GetUserType", (DWORD, _P)),
        ("SetExtent", (DWORD, POINTER(SIZEL))),
        ("GetExtent", (DWORD, POINTER(SIZEL))),
        ("Advise", (c_void_p, _DW)),
        ("Unadvise", (DWORD,)),
        ("EnumAdvise", (_P,)),
        ("GetMiscStatus", (DWORD, _DW)),
        ("SetColorScheme", (LPVOID,)),
    ],
)


class _Face(Structure):
    """What an interface pointer points to."""

    _fields_ = (("table", c_void_p),)


class ComObject:
    """A COM object written in Python. A subclass lists its interfaces, the first of which is
    its identity, and has a method for each of theirs, which gets the arguments and returns an
    HRESULT (None: S_OK). An exception in one is logged and becomes ``E_FAIL``.

    The object is kept alive while it has references. Take one with :meth:`add_ref` before its
    address is given to Windows: an address without a reference is not known here."""

    interfaces: ClassVar[Sequence[Interface]] = ()
    _alive: ClassVar[dict[int, ComObject]] = {}
    """Every object with references, by the address of each of its interfaces."""
    _tables: ClassVar[dict[type, list[tuple[Any, list[Any]]]]] = {}

    def __init__(self) -> None:
        self._references = 0
        self._faces = [_Face(ctypes.addressof(table)) for table, _ in self._vtables()]
        self._by_iid: dict[bytes, int] = {GUID.of(IID_IUNKNOWN).key: self.address(0)}
        for i, interface in enumerate(self.interfaces):
            for iid in interface.iids:
                self._by_iid[GUID.of(iid).key] = self.address(i)

    def address(self, index: int = 0) -> int:
        """The pointer to the interface ``index`` (no reference is added)."""
        return ctypes.addressof(self._faces[index])

    @classmethod
    def _vtables(cls) -> list[tuple[Any, list[Any]]]:
        """The method table of each interface, with the callbacks it points to."""
        found = ComObject._tables.get(cls)
        if found is None:
            found = ComObject._tables[cls] = [_vtable(i) for i in cls.interfaces]
        return found

    # --- IUnknown ----------------------------------------------------------------------

    def add_ref(self) -> int:
        if self._references == 0:
            for i in range(len(self._faces)):
                ComObject._alive[self.address(i)] = self
        self._references += 1
        return self._references

    def release(self) -> int:
        self._references -= 1
        if self._references == 0:
            for i in range(len(self._faces)):
                ComObject._alive.pop(self.address(i), None)
            self.on_released()
        return self._references

    def query(self, iid: bytes) -> int | None:
        """The address of an interface, with a reference; None if there is none such."""
        address = self._by_iid.get(iid)
        if address is not None:
            self.add_ref()
        return address

    def on_released(self) -> None:
        """The last reference is gone."""


def _vtable(interface: Interface) -> tuple[Any, list[Any]]:
    def query_interface(this: int, iid: Any, out: Any) -> int:
        if not out:
            return E_POINTER
        found = ComObject._alive[this].query(iid.contents.key)
        out[0] = found
        return S_OK if found else E_NOINTERFACE

    callbacks: list[Any] = [
        ctypes.WINFUNCTYPE(c_long, c_void_p, _G, _P)(query_interface),
        ctypes.WINFUNCTYPE(c_ulong, c_void_p)(lambda this: ComObject._alive[this].add_ref()),
        ctypes.WINFUNCTYPE(c_ulong, c_void_p)(lambda this: ComObject._alive[this].release()),
    ]
    for name, kinds in interface.methods:
        callbacks.append(ctypes.WINFUNCTYPE(c_long, c_void_p, *kinds)(_method(name)))
    table = (c_void_p * len(callbacks))(*(ctypes.cast(c, c_void_p).value for c in callbacks))
    return table, callbacks


def _method(name: str) -> Callable[..., int]:
    def call(this: int, *args: Any) -> int:
        try:
            result = getattr(ComObject._alive[this], name)(*args)
            log.debug("%s -> %s", name, result)
        except ComError as exc:
            log.debug("%s: %s", name, exc)
            return exc.code
        except Exception:
            log.exception("%s failed", name)
            return E_FAIL
        return S_OK if result is None else int(result)

    return call


# --- memory, storages and pictures -----------------------------------------------------


def global_memory(data: bytes) -> int:
    """A movable block of memory with ``data``; whoever gets it frees it."""
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise MemoryError
    target = kernel32.GlobalLock(handle)
    ctypes.memmove(target, data, len(data))
    kernel32.GlobalUnlock(handle)
    return int(handle)


def memory_storage() -> Pointer:
    """A new, empty storage in memory."""
    lock, storage = c_void_p(), c_void_p()
    check(ole32.CreateILockBytesOnHGlobal(None, True, byref(lock)), "CreateILockBytesOnHGlobal")
    bytes_ = Pointer(lock.value, "ILockBytes")
    code = ole32.StgCreateDocfileOnILockBytes(
        bytes_.address, STGM_CREATE_EXCLUSIVE, 0, byref(storage)
    )
    check(code, "StgCreateDocfileOnILockBytes")
    return Pointer(storage.value, "IStorage")


def write_stream(storage: Pointer, name: str, data: bytes) -> None:
    """Put ``data`` in the stream ``name`` of ``storage``, in place of what was in it."""
    out = c_void_p()
    code = storage.call(
        3, (LPCWSTR, name), (DWORD, STGM_CREATE_EXCLUSIVE), (DWORD, 0), (DWORD, 0), (_P, byref(out))
    )
    check(code, f"Creating the stream {name}")
    stream = Pointer(out.value, "IStream")
    written = c_ulong()
    code = stream.call(
        4, (ctypes.c_char_p, data), (c_ulong, len(data)), (POINTER(c_ulong), byref(written))
    )
    check(code, f"Writing the stream {name}")
    if written.value != len(data):
        raise ComError(E_FAIL, f"Writing the stream {name}")


def read_stream(storage: Pointer, name: str, *, missing: bytes | None = None) -> bytes:
    """The contents of the stream ``name`` of ``storage``; ``missing``, if given, when there is
    none."""
    out = c_void_p()
    code = storage.call(
        4,
        (LPCWSTR, name),
        (c_void_p, None),
        (DWORD, STGM_READ_EXCLUSIVE),
        (DWORD, 0),
        (_P, byref(out)),
    )
    if code & 0xFFFFFFFF == STG_E_FILENOTFOUND and missing is not None:
        return missing
    check(code, f"Opening the stream {name}")
    stream = Pointer(out.value, "IStream")
    buffer = ctypes.create_string_buffer(1 << 20)
    parts: list[bytes] = []
    while True:
        got = c_ulong()
        code = stream.call(
            3,
            (c_void_p, ctypes.addressof(buffer)),
            (c_ulong, len(buffer)),
            (POINTER(c_ulong), byref(got)),
        )
        check(code, f"Reading the stream {name}")
        if not got.value:
            return b"".join(parts)
        parts.append(ctypes.string_at(buffer, got.value))


def enhanced_metafile(data: bytes) -> int:
    """A handle to the EMF ``data``; whoever gets it deletes it."""
    handle = gdi32.SetEnhMetaFileBits(len(data), data)
    if not handle:
        raise ComError(E_FAIL, "SetEnhMetaFileBits")
    return int(handle)


def metafile_picture(data: bytes, size: tuple[int, int]) -> int:
    """The EMF ``data`` as an old-style metafile picture (CF_METAFILEPICT)."""
    source = enhanced_metafile(data)
    screen = user32.GetDC(None)
    try:
        length = gdi32.GetWinMetaFileBits(source, 0, None, MM_ANISOTROPIC, screen)
        buffer = ctypes.create_string_buffer(length or 1)
        address = ctypes.addressof(buffer)
        if not length or not gdi32.GetWinMetaFileBits(
            source, length, address, MM_ANISOTROPIC, screen
        ):
            raise ComError(E_FAIL, "GetWinMetaFileBits")
    finally:
        user32.ReleaseDC(None, screen)
        gdi32.DeleteEnhMetaFile(source)
    metafile = gdi32.SetMetaFileBitsEx(length, address)
    if not metafile:
        raise ComError(E_FAIL, "SetMetaFileBitsEx")
    return global_memory(bytes(METAFILEPICT(MM_ANISOTROPIC, *size, metafile)))


def task_string(text: str) -> int:
    """``text`` in memory that the caller of a method frees."""
    data = text.encode("utf-16-le") + b"\0\0"
    address = ole32.CoTaskMemAlloc(len(data))
    if not address:
        raise MemoryError
    ctypes.memmove(address, data, len(data))
    return int(address)
