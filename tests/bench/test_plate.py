"""Benchmark for plates. Target: editing a well of a 384-well plate updates the plate and its
table in less than 50 ms (step 11.4)."""

from dataclasses import replace
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from curvis.core import AddTable, SetPlate, plate_table
from curvis.data.plate import Plate, Well, WellRole
from curvis.data.plate_fill import Block, SeriesOf, dilution_series, number_samples
from curvis.settings import Settings
from curvis.ui.main_window import MainWindow, SaveChoice

TARGET_S = 0.050


def full_plate() -> Plate:
    """Standards in pairs, 176 samples in pairs and blanks: every well read."""
    plate = Plate.of_size(384)
    wells = dilution_series(plate, Block(0, 0, 14, 1), SeriesOf.STANDARD, 1000, 2)
    wells |= {15: Well(WellRole.BLANK), 31: Well(WellRole.BLANK)}
    wells |= number_samples(plate, Block(0, 2, 15, 23), "Sample", dilution=10)
    plate = plate.with_wells(wells).with_readings({i: 0.1 + i / 200 for i in range(384)})
    return replace(plate, subtract_blank=True)


def test_edit_a_well_of_384(
    benchmark: Any, qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One new reading: the command, the table filled again, the window and the wells drawn."""
    monkeypatch.setattr(MainWindow, "_ask_save", lambda self, tab: SaveChoice.DISCARD)
    store = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MainWindow(settings=Settings(store))
    qtbot.addWidget(window)
    window.resize(1360, 800)
    window.new_document()
    tab = window.current_tab
    assert tab is not None
    table = plate_table("Plate 1", full_plate())
    tab.document.execute(AddTable(table))
    window.show()
    qtbot.waitExposed(window)
    pane = tab.plate_pane
    assert pane is not None
    values = count(1)

    def edit() -> None:
        assert table.plate is not None
        # A blank, so every value of the table changes with it.
        plate = table.plate.with_readings({15: 0.1 + next(values) / 1000})
        tab.document.execute(SetPlate(table.id, plate, "Type a reading"))
        pane.view.viewport().repaint()
        QApplication.processEvents()

    benchmark.pedantic(edit, rounds=30, warmup_rounds=3)
    assert pane.plate == table.plate
    assert benchmark.stats.stats.min < TARGET_S
    if window._scheduler is not None:
        window._scheduler.shutdown()
