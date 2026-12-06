"""Tests for the application entry point: files opened by the OS."""

from pathlib import Path

import pytest
from PySide6.QtGui import QFileOpenEvent
from PySide6.QtWidgets import QApplication

from curvis.app import FileOpenRouter, project_paths, show_main_window
from curvis.ui.main_window import MainWindow


def test_project_paths_from_command_line() -> None:
    args = ["a.cvp", "-flag", "notes.txt", "B.CVP"]
    assert project_paths(args) == [Path("a.cvp"), Path("B.CVP")]


def test_file_open_events_reach_the_window(
    qapp: QApplication, window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """macOS sends a QFileOpenEvent when a .cvp file is double-clicked in the Finder."""
    opened: list[Path] = []
    monkeypatch.setattr(window, "open_path", opened.append)
    router = FileOpenRouter()
    qapp.installEventFilter(router)
    try:
        QApplication.sendEvent(qapp, QFileOpenEvent(str(tmp_path / "early.cvp")))
        assert opened == []  # no window yet: queued
        router.set_window(window)
        assert opened == [tmp_path / "early.cvp"]
        QApplication.sendEvent(qapp, QFileOpenEvent(str(tmp_path / "late.cvp")))
        assert opened == [tmp_path / "early.cvp", tmp_path / "late.cvp"]
    finally:
        qapp.removeEventFilter(router)


def test_main_window_starts_maximised(qapp: QApplication, window: MainWindow) -> None:
    show_main_window(window)
    qapp.processEvents()
    assert window.isMaximized()
    assert window.isVisible()
    window.showNormal()
    qapp.processEvents()
    assert not window.isMaximized()
    # Un-maximised, the window has its normal size of 1200 × 800. On a smaller screen
    # (the Windows CI runner is 1024 × 768) the system fits the window to the screen.
    available = window.screen().availableGeometry()
    if available.width() >= 1200 and available.height() >= 800:
        assert (window.width(), window.height()) == (1200, 800)
    else:
        assert window.width() <= 1200
        assert window.height() <= 800
