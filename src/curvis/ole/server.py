"""Curvis as Windows starts it for a figure in a document (``Curvis.exe -Embedding``).

The window stays hidden until the document asks to show a figure. Each figure gets a tab.
Curvis quits when its window is closed, or when the documents have let go of every figure
without showing one.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("OLE is only on Windows")

import ctypes
import logging
from collections.abc import Callable
from ctypes.wintypes import DWORD
from pathlib import PureWindowsPath
from typing import Any, ClassVar

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from curvis.io.project import ProjectFileError
from curvis.ole import CLSID, com
from curvis.ole.com import ComObject, Interface
from curvis.ole.figure import Figure, cannot_open, read_project
from curvis.ole.objects import EmbeddedObject
from curvis.ui.document_tab import DocumentTab
from curvis.ui.main_window import MainWindow

log = logging.getLogger(__name__)

UNUSED_MS = 60_000
"""Curvis quits if no document has asked for a figure by then."""
LET_GO_MS = 3000
"""How long a document has to let go of a figure that was closed. It may still be in the call
that closed it, which fails if Curvis quits at once."""


class FigureFactory(ComObject):
    """Makes the object of each figure a document loads."""

    interfaces: ClassVar[tuple[Interface, ...]] = (com.ICLASSFACTORY,)

    def __init__(self, server: FigureServer) -> None:
        super().__init__()
        self.server = server

    def CreateInstance(self, outer: int | None, iid: Any, out: Any) -> int:  # noqa: N802
        out[0] = None
        if outer:
            return com.CLASS_E_NOAGGREGATION
        made = self.server.new_object()
        made.add_ref()
        out[0] = made.query(iid.contents.key)
        made.release()
        return com.S_OK if out[0] else com.E_NOINTERFACE

    def LockServer(self, lock: int) -> None:  # noqa: N802
        self.server.lock(1 if lock else -1)


class TabFigure:
    """The figure that a tab edits (:class:`curvis.ui.embedded.DocumentFigure`)."""

    def __init__(self, server: FigureServer, object_: EmbeddedObject) -> None:
        self._server = server
        self._object = object_

    @property
    def title(self) -> str:
        name = PureWindowsPath(self._object.document_name).name
        return f"Figure in {name}" if name else "Figure in a document"

    def update(self, figure: Figure) -> None:
        self._object.update(figure)

    def closed(self) -> None:
        self._server.tab_closed(self._object)


class FigureServer(QObject):
    """Gives the figures of documents to ``window`` (the ``Editor`` of their objects)."""

    def __init__(self, window: MainWindow, show: Callable[[], None]) -> None:
        super().__init__(window)
        self._window = window
        self._show = show
        self._objects: set[EmbeddedObject] = set()
        self._tabs: dict[EmbeddedObject, DocumentTab] = {}
        self._locks = 0
        self._factory = FigureFactory(self)
        self._factory.add_ref()  # ours: Windows only finds objects that have a reference
        self._registration = DWORD()

    def start(self) -> None:
        """Tell Windows that this process has the figures; ``OSError`` if it refuses."""
        com.check(com.ole32.OleInitialize(None), "OleInitialize")
        code = com.ole32.CoRegisterClassObject(
            ctypes.byref(com.GUID.of(CLSID)),
            self._factory.address(),
            com.CLSCTX_LOCAL_SERVER,
            com.REGCLS_MULTIPLEUSE,
            ctypes.byref(self._registration),
        )
        com.check(code, "CoRegisterClassObject")
        app = QApplication.instance()
        assert app is not None
        app.aboutToQuit.connect(self.stop)
        QTimer.singleShot(UNUSED_MS, self._quit_if_unused)

    def stop(self) -> None:
        if self._registration.value:
            com.ole32.CoRevokeClassObject(self._registration)
            self._registration = DWORD()

    # --- the objects ---------------------------------------------------------------------

    def new_object(self) -> EmbeddedObject:
        made = EmbeddedObject(self)
        self._objects.add(made)
        return made

    def lock(self, change: int) -> None:
        self._locks += change
        self._quit_soon()

    def show_figure(self, figure: EmbeddedObject) -> bool:
        tab = self._tabs.get(figure)
        if tab is None:
            assert figure.figure is not None
            try:
                document = read_project(figure.figure.project)
            except ProjectFileError as exc:
                log.warning("a figure cannot be opened: %s", exc)
                # Not during the call of the document, which waits for it.
                message = cannot_open(exc)
                QTimer.singleShot(0, lambda: self._cannot_open(figure, message))
                return False
            shown = figure.figure.shown
            tab = self._window.open_figure(document, TabFigure(self, figure), shown)
            self._tabs[figure] = tab
        self._window.tabs.setCurrentWidget(tab)
        if not self._window.isVisible():
            self._show()
        state = self._window.windowState()
        self._window.setWindowState(state & ~Qt.WindowState.WindowMinimized)
        self._window.raise_()
        self._window.activateWindow()
        com.user32.SetForegroundWindow(int(self._window.winId()))
        return True

    def _cannot_open(self, figure: EmbeddedObject, message: str) -> None:
        self._locks += 1  # Curvis stays until the message is read
        try:
            box = QMessageBox(QMessageBox.Icon.Warning, "Curvis", message)
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
            box.exec()
        finally:
            self._locks -= 1
        if figure in self._objects and figure not in self._tabs:
            figure.closed()
            QTimer.singleShot(LET_GO_MS, lambda: self._let_go(figure))
        self._quit_soon()

    def close_figure(self, figure: EmbeddedObject, save: bool) -> None:
        tab = self._tabs.get(figure)
        if tab is None:
            figure.closed()
            return
        if save and tab.is_modified:
            self._window.save_tab(tab)
        tab.document.undo_stack.set_clean()  # so that it closes without asking
        self._window.close_tab(tab)

    def tab_closed(self, figure: EmbeddedObject) -> None:
        self._tabs.pop(figure, None)
        figure.closed()
        QTimer.singleShot(LET_GO_MS, lambda: self._let_go(figure))
        QTimer.singleShot(0, self._hide_empty_window)

    def forget_figure(self, figure: EmbeddedObject) -> None:
        self._objects.discard(figure)
        self._quit_soon()

    # --- quitting ------------------------------------------------------------------------

    def _hide_empty_window(self) -> None:
        """The user goes back to the document; Curvis quits once that has let go."""
        if not self._window.document_tabs():
            self._window.hide()
            self._quit_if_unused()

    def _let_go(self, figure: EmbeddedObject) -> None:
        if figure in self._objects and figure not in self._tabs:
            figure.disconnect()

    def _quit_soon(self) -> None:
        QTimer.singleShot(0, self._quit_if_unused)

    def _quit_if_unused(self) -> None:
        if not (self._objects or self._locks or self._window.isVisible()):
            self.stop()
            self._window.close()
            QApplication.quit()


__all__ = ("FigureServer",)
