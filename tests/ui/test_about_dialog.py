"""*About Curvis* in the Help menu shows the version."""

from __future__ import annotations

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from curvis import __version__
from curvis.ui.about_dialog import TITLE, AboutDialog
from curvis.ui.main_window import MainWindow


def test_dialog_shows_the_version(qtbot: QtBot) -> None:
    dialog = AboutDialog()
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == TITLE
    assert dialog.name.text() == "Curvis"
    assert dialog.version.text() == f"Version {__version__}"


def test_help_menu_ends_with_about(window: MainWindow) -> None:
    action = window.registry.action("help.about")
    assert action.text() == "&About Curvis"
    assert action.menuRole() == QAction.MenuRole.AboutRole
    help_menu = window.menuBar().actions()[-1].menu()
    assert help_menu is not None
    assert help_menu.actions()[-1] is action


def test_about_opens_the_dialog(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[str] = []

    def fake_exec(self: QDialog) -> int:
        shown.append(self.windowTitle())
        return 0

    monkeypatch.setattr(AboutDialog, "exec", fake_exec)
    window.registry.action("help.about").trigger()
    assert shown == [TITLE]


def test_about_is_in_the_command_palette(window: MainWindow) -> None:
    assert "help.about" in [e.id for e in window.registry.entries()]
