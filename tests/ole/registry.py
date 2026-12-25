"""Registers a program for the figures, as packaging/windows/curvis.iss does."""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("only on Windows")

import contextlib
import winreg

from curvis.ole import CLSID, PROG_ID, USER_TYPE

KEY = rf"Software\Classes\CLSID\{CLSID}"
VALUES = {
    "": USER_TYPE,
    "ProgID": PROG_ID,
    "InprocHandler32": "ole32.dll",
    r"Verb\0": "&Open in Curvis,0,2",
    "MiscStatus": "0",
    r"AuxUserType\2": USER_TYPE,
}


def register(command: str) -> None:
    for name, value in {**VALUES, "LocalServer32": command}.items():
        winreg.SetValue(winreg.HKEY_CURRENT_USER, rf"{KEY}\{name}".rstrip("\\"), 1, value)


def unregister(key: str = KEY) -> None:
    with contextlib.suppress(FileNotFoundError):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            names = [winreg.EnumKey(handle, i) for i in range(winreg.QueryInfoKey(handle)[0])]
        for name in names:
            unregister(rf"{key}\{name}")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
