"""Plates in project files, recovery copies, copies of tables and the Settings (step 11.4)."""

from __future__ import annotations

import json
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings

from curvis.analysis.base import Analysis
from curvis.analysis.fit.analyses import FitParams, Hill4Params
from curvis.core import (
    AddColumn,
    AddTable,
    Document,
    SetPlate,
    add_analysis,
    duplicate_table,
    plate_table,
    save_plate_layout,
)
from curvis.core.chain_match import match_tables
from curvis.core.chains import plan_chain
from curvis.core.copying import copied_table
from curvis.data import Column, ColumnRole, Table
from curvis.data.plate import (
    Plate,
    Well,
    WellRole,
    filled_ids,
    plate_from_json,
    plate_layout_from_json,
    plate_to_json,
)
from curvis.io.project import CorruptProjectError, load, save
from curvis.io.recovery import snapshot
from curvis.settings.store import Settings


def elisa() -> Plate:
    wells = {i: Well(WellRole.STANDARD, concentration=1000 / 2**i) for i in range(6)}
    wells |= {i + 8: Well(WellRole.STANDARD, concentration=1000 / 2**i) for i in range(6)}
    wells |= {6: Well(WellRole.BLANK), 14: Well(WellRole.BLANK)}
    wells |= {i: Well(WellRole.SAMPLE, "Serum 1", None, 10.0) for i in (16, 24)}
    wells |= {i: Well(WellRole.CONTROL, "QC", 200.0, 1.0) for i in (17, 25)}
    readings = {i: 2.0 / (1 + (150 * 2 ** (i % 8) / 1000)) + 0.05 for i in wells if i < 16}
    readings |= {16: 1.1, 24: 1.15, 17: 1.2, 25: 1.21}
    plate = Plate(subtract_blank=True).with_wells(wells).with_readings(readings)
    return replace(plate, left_out=frozenset({3}))


def document() -> Document:
    doc = Document(name="P")
    table = plate_table("ELISA", elisa())
    doc.execute(AddTable(table))
    notes = Column.new("Note", ColumnRole.TEXT, ["x"] * table.n_rows)
    doc.execute(AddColumn(table.id, notes))
    plate = table.plate
    assert plate is not None
    params = Hill4Params(interpolate=True, dilution=plate.links["dilution"])
    reading = plate.links["group:reading"]
    doc.execute(add_analysis(doc, Analysis("hill_4pl", table.id, (reading,), params, id="fit")))
    doc.execute(save_plate_layout(doc, plate.layout("My ELISA")))
    return doc


def test_save_and_open(tmp_path: Path) -> None:
    doc = document()
    save(doc, tmp_path / "a.cvp")
    opened = load(tmp_path / "a.cvp")
    assert opened.tables == doc.tables and opened.tables[0].plate == doc.tables[0].plate
    assert opened.plate_layouts == doc.plate_layouts
    assert opened.analyses == doc.analyses
    # the plate still works: the same columns after a change
    table = opened.tables[0]
    assert table.plate is not None
    ids = [c.id for c in table.columns]
    opened.execute(SetPlate(table.id, table.plate.with_readings({0: 3.0}), "x"))
    assert [c.id for c in table.columns] == ids


def test_a_table_without_a_plate_says_nothing_of_it(tmp_path: Path) -> None:
    save(Document(tables=[Table.blank()]), tmp_path / "a.cvp")
    with zipfile.ZipFile(tmp_path / "a.cvp") as zf:
        assert "plate" not in json.loads(zf.read("project.json"))["document"]["tables"][0]


def _broken(path: Path, change: Any) -> None:
    with zipfile.ZipFile(path) as zf:
        files = {n: zf.read(n) for n in zf.namelist()}
    data = json.loads(files["project.json"])
    change(data["document"])
    files["project.json"] = json.dumps(data).encode()
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["tables"][0]["plate"]["wells"].pop(),
        lambda d: d["tables"][0]["plate"].update(rows=7),
        lambda d: d["tables"][0]["plate"].update(readings=["x"] * 96),
        lambda d: d["tables"][0]["plate"].update(left_out=[96]),
        lambda d: d["tables"][0]["plate"].update(links={}),
        lambda d: d["tables"][0]["plate"].update(wells=[["dog", "", None, None]] * 96),
        lambda d: d["plate_layouts"][0].update(name=" "),
    ],
)
def test_a_damaged_plate_is_reported(tmp_path: Path, change: Any) -> None:
    path = tmp_path / "a.cvp"
    save(document(), path)
    _broken(path, change)
    with pytest.raises(CorruptProjectError):
        load(path)


def test_json_round_trip() -> None:
    plate = document().tables[0].plate
    assert plate is not None
    assert plate_from_json(json.loads(json.dumps(plate_to_json(plate)))) == plate
    for bad in (None, [], {}, {"rows": True}):
        with pytest.raises(ValueError, match=r"."):
            plate_layout_from_json(bad)


def test_the_recovery_copy_has_the_plate() -> None:
    doc = document()
    copy = snapshot(doc)
    assert copy.tables[0].plate == doc.tables[0].plate
    assert copy.plate_layouts == doc.plate_layouts and copy.plate_layouts is not doc.plate_layouts


# --- copies ----------------------------------------------------------------------------------


@pytest.mark.parametrize("with_data", [True, False])
def test_duplicate(with_data: bool) -> None:
    doc = document()
    doc.execute(duplicate_table(doc, doc.tables[0].id, with_data=with_data))
    old, new = doc.tables
    new.check()
    assert old.plate is not None and new.plate is not None
    assert new.plate.wells == old.plate.wells and new.plate.subtract_blank
    assert filled_ids(new.plate) == [c.id for c in new.plate_columns]
    assert not set(new.plate.links.values()) & set(old.plate.links.values())
    assert new.n_rows == old.n_rows
    if with_data:
        assert new.plate.readings == old.plate.readings
    else:
        assert set(new.plate.readings) == {None} and not new.plate.left_out
        assert set(new.columns[-1].values) == {None}
        assert list(new.columns[0].values) == list(old.columns[0].values)
    params = doc.analyses_of(new.id)[0].params
    assert isinstance(params, FitParams) and params.dilution == new.plate.links["dilution"]


def test_a_copy_in_another_project_is_an_ordinary_table() -> None:
    table = document().tables[0]
    copy = copied_table(table, {})
    copy.check()
    assert copy.plate is None and copy.n_rows == table.n_rows


def test_the_analyses_go_to_another_plate() -> None:
    doc = document()
    source = doc.tables[0]
    other = plate_table("Plate 2", elisa().without_readings())
    doc.execute(AddTable(other))
    matches = match_tables(source, other)
    planned = plan_chain(doc, source.id, other.id, matches)
    assert planned.command is not None and not planned.left_out
    doc.execute(planned.command)
    assert other.plate is not None
    params = doc.analyses_of(other.id)[0].params
    assert isinstance(params, FitParams) and params.dilution == other.plate.links["dilution"]


# --- settings --------------------------------------------------------------------------------


def test_layouts_for_all_projects(tmp_path: Path) -> None:
    store = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    app = Settings(store)
    assert app.plate_layouts == []
    layout = elisa().layout("Mine")
    app.plate_layouts = [layout]
    assert Settings(store).plate_layouts == [layout]
    store.setValue(Settings.PLATE_LAYOUTS, json.dumps([{"name": "x"}, 3]))
    assert app.plate_layouts == []
    store.setValue(Settings.PLATE_LAYOUTS, "not json")
    assert app.plate_layouts == []
