"""Shared pytest configuration."""

import os
from collections.abc import Iterator
from typing import Any

import pytest
from hypothesis import settings
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot
from shiboken6 import Shiboken

# Run Qt without a display unless the caller chose a platform.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Hypothesis profiles. Use HYPOTHESIS_PROFILE=thorough for a long bug hunt.
settings.register_profile("default", max_examples=150, deadline=None)
settings.register_profile("thorough", max_examples=3000, deadline=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


@pytest.fixture
def qtbot(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> Iterator[QtBot]:
    """pytest-qt's ``qtbot``, which also deletes the widgets given to ``addWidget``.

    pytest-qt keeps only weak references and calls ``deleteLater``, which does nothing
    until an event loop runs. Until then a test's widget can be Python garbage, and a
    collection frees its wrappers in any order: when a chart's graphics item goes before
    its view, Qt destroys the scene from inside the item's destructor and crashes. Here
    the widgets are held until the test is over and then deleted, view first. (The app
    deletes its views with ``deleteLater`` inside its event loop.)
    """
    held: list[QWidget] = []
    add_widget = qtbot.addWidget

    def keep(widget: QWidget, **options: Any) -> None:
        held.append(widget)
        add_widget(widget, **options)

    monkeypatch.setattr(qtbot, "addWidget", keep)
    yield qtbot
    for widget in held:
        if Shiboken.isValid(widget):
            Shiboken.delete(widget)
