"""Plates and the tables they fill (step 11.4). The numbers of whole plates are validated
against R in tests/validation (plate and dilution)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from curvis.data.plate import (
    PLATE_SIZES,
    Plate,
    Shape,
    Well,
    WellRole,
    filled,
    linked,
    moved_rows,
    unit_ratio,
    with_unit,
)
from curvis.data.plate_fill import (
    Block,
    GridError,
    SeriesOf,
    dilution_series,
    number_samples,
    parse_reading,
    pasted_readings,
    set_field,
)

STD, SMP, CTL, BLK = WellRole.STANDARD, WellRole.SAMPLE, WellRole.CONTROL, WellRole.BLANK


def standard(c: float | None) -> Well:
    return Well(STD, concentration=c)


def sample(name: str, c: float | None = None, d: float | None = 1.0) -> Well:
    return Well(SMP, name, c, d)


def control(name: str, c: float | None = None, d: float | None = 1.0) -> Well:
    return Well(CTL, name, c, d)


def make(wells: dict[str, Well], size: int = 24) -> Plate:
    """A plate with these wells; the reading of each is its number."""
    plate = Plate.of_size(size)
    at = {plate.well_name(i): i for i in range(plate.size)}
    plate = plate.with_wells({at[k]: w for k, w in wells.items()})
    return plate.with_readings({at[k]: float(at[k]) for k in wells})


# --- wells -----------------------------------------------------------------------------------


def test_wells_are_numbered_down_the_columns() -> None:
    plate = Plate.of_size(96)
    assert [plate.well_name(i) for i in (0, 1, 7, 8, 95)] == ["A1", "B1", "H1", "A2", "H12"]
    assert all(plate.index(*plate.position(i)) == i for i in range(96))
    assert Plate.of_size(384).well_name(383) == "P24"
    assert all(n == r * c for n, (r, c) in PLATE_SIZES.items())


def test_a_plate_must_fit_together() -> None:
    with pytest.raises(ValueError, match="no plate of"):
        Plate(3, 3)
    with pytest.raises(ValueError, match="cannot have"):
        Plate(8, 12, readings=(1.0,))
    with pytest.raises(ValueError, match="left out"):
        Plate(left_out=frozenset({96}))


def test_a_new_reading_is_not_left_out() -> None:
    plate = replace(make({"A1": sample("a"), "B1": sample("a")}), left_out=frozenset({0, 1}))
    assert plate.with_readings({0: 5.0}).left_out == {1}


# --- the table -------------------------------------------------------------------------------


def test_curve_table() -> None:
    plate = make(
        {
            "A1": control("QC", 200.0),
            "B1": sample("a", d=10.0),
            "C1": standard(5.0),
            "D1": sample("A", d=10.0),
            "A2": standard(5.0),
            "B2": Well(BLK),
            "C2": sample("a", d=20.0),
            "D2": sample(""),
        }
    )
    table = filled(plate)
    assert plate.shape is table.shape is Shape.CURVE
    by_name = {c.name: c.values for c in table.columns}
    assert by_name["Sample"] == ("Standard", "QC", "a", "a")
    assert by_name["Concentration"] == (5.0, None, None, None)  # a control stays an unknown
    assert by_name["Dilution factor"] == (None, 1.0, 10.0, 20.0)
    assert by_name["Replicate 1"] == (2.0, 0.0, 1.0, 6.0)
    assert by_name["Replicate 2"] == (4.0, None, 3.0, None)
    assert plate.problems == {7: "No name"}
    assert plate.replicates(1) == (1, 3)


def test_dose_table() -> None:
    plate = make(
        {
            "A1": sample("Drug", 10.0),
            "B1": sample("Drug", 1.0),
            "A2": sample("Drug", 10.0),
            "B2": sample("Other", 1.0),
            "A3": control("DMSO"),
        }
    )
    table = filled(plate)
    assert table.shape is Shape.DOSES
    assert [g.name for g in table.groups] == ["Drug", "Other", "DMSO"]
    assert {c.name: c.values for c in table.columns} == {
        "Concentration": (10.0, 1.0, None),
        "Drug 1": (0.0, 1.0, None),
        "Drug 2": (4.0, None, None),
        "Other 1": (None, 5.0, None),
        "DMSO 1": (None, None, 8.0),
    }


def test_group_table_tells_the_same_names_apart() -> None:
    wells = {"A1": sample("a"), "B1": control("A"), "C1": sample("b"), "D1": sample("b", d=2.0)}
    table = filled(make(wells))
    assert table.shape is Shape.GROUPS and table.groups == ()
    assert [c.name for c in table.columns] == ["a", "A (control)", "b (DF 1)", "b (DF 2)"]


@pytest.mark.parametrize("wells", [{}, {"A1": Well(BLK)}, {"A1": standard(None)}])
def test_a_plate_without_samples_has_no_rows(wells: dict[str, Well]) -> None:
    table = filled(make(wells))
    assert table.n_rows == 0 and len(table.columns) == 4


def test_blank() -> None:
    plate = make({"A1": Well(BLK), "B1": Well(BLK), "C1": Well(BLK), "D1": sample("a")})
    plate = replace(plate, subtract_blank=True, left_out=frozenset({0}))
    assert (plate.blank.mean, plate.blank.n) == (1.5, 2)
    assert filled(plate).columns[0].values == (1.5,)
    plate = replace(plate, left_out=frozenset({0, 1, 2}))
    assert plate.lacks_blank and filled(plate).columns[0].values == (None,)


def test_a_left_out_well_is_an_excluded_value() -> None:
    plate = replace(make({"A1": sample("a"), "B1": sample("a")}), left_out=frozenset({1}))
    (column,) = filled(plate).columns
    assert column.values == (0.0, 1.0) and column.excluded == {1}


# --- following changes -----------------------------------------------------------------------


def test_a_renamed_sample_keeps_its_column() -> None:
    before = linked(make({"A1": sample("a"), "B1": sample("b")}))
    ids = [before.links[c.key] for c in filled(before).columns]
    after = linked(before.with_wells({0: sample("z")}), before)
    assert [after.links[c.key] for c in filled(after).columns] == ids
    # one well of two is another sample, not a new name for the first
    split = linked(before.with_wells({1: sample("a")}))
    again = linked(split.with_wells({1: sample("c")}), split)
    assert again.links[filled(again).columns[0].key] == ids[0]
    assert again.links[filled(again).columns[1].key] not in ids


def test_a_sample_that_comes_back_has_its_column_again() -> None:
    before = linked(make({"A1": sample("a"), "B1": sample("b")}))
    gone = linked(before.with_wells({1: Well()}), before)
    back = linked(gone.with_wells({1: sample("b")}), gone)
    assert back.links == before.links


def test_rows_follow_their_sample() -> None:
    before = make({"A1": standard(1.0), "B1": sample("a"), "C1": sample("b")})
    # a standard more, b renamed, and a in another well
    after = make({"A1": standard(1.0), "D1": standard(2.0), "C1": sample("z"), "A2": sample("a")})
    assert moved_rows(filled(before), filled(after)) == [0, None, 2, 1]


# --- units -----------------------------------------------------------------------------------


def test_units() -> None:
    assert unit_ratio("ng/mL", "pg/mL") == 1000 and unit_ratio("nM", "pg/mL") is None
    plate = Plate(wells=(standard(0.1), *[Well()] * 95), unit="ng/mL")
    assert with_unit(plate, "pg/mL", convert=True).wells[0].concentration == 100.0
    assert with_unit(plate, "pg/mL", convert=False).wells[0].concentration == 0.1
    with pytest.raises(ValueError, match="cannot be converted"):
        with_unit(plate, "nM", convert=True)


# --- filling --------------------------------------------------------------------------------


def test_a_role_keeps_only_what_it_has() -> None:
    plate = Plate.of_size(6).with_wells({0: sample("a", 5.0, 10.0)})
    assert set_field(plate, [0], "role", "control")[0] == control("a", 5.0, 10.0)
    assert set_field(plate, [0], "role", "standard")[0] == standard(5.0)
    assert set_field(plate, [0], "role", "blank")[0] == Well(BLK)
    assert set_field(plate, [1], "role", "sample")[1] == sample("")
    assert set_field(plate, [0], "role", "sample") == {}  # nothing changes
    assert set_field(plate, [1], "name", "x") == {}  # an empty well has no name


def test_number_samples() -> None:
    plate = Plate.of_size(96)
    block = Block(0, 2, 2, 6)  # 3 rows, 5 columns
    found = number_samples(plate, block, "S", 5, 2)
    names = {plate.well_name(i): w.name for i, w in found.items()}
    assert len(names) == 12  # the last column has no room for a pair
    assert (names["A3"], names["A4"], names["B3"], names["A5"]) == ("S 5", "S 5", "S 6", "S 8")
    across = number_samples(plate, block, "S", 1, 3, replicates_across=False, samples_down=False)
    assert [across[plate.index(r, 2)].name for r in range(3)] == ["S 1"] * 3
    assert across[plate.index(0, 3)].name == "S 2"
    assert number_samples(plate, Block(0, 0, 0, 0), "S", 1, 2) == {}


def test_dilution_series() -> None:
    plate, block = Plate.of_size(96), Block(0, 0, 7, 1)
    found = dilution_series(plate, block, SeriesOf.STANDARD, 1000, 2, last_zero=True)
    assert len(found) == 16
    assert [found[i].concentration for i in (0, 1, 6, 7, 8)] == [1000, 500, 15.625, 0, 1000]
    found = dilution_series(plate, block, SeriesOf.DILUTED, 10, 2, name="a", down=False)
    assert found[0] == sample("a", d=10.0) and found[8] == sample("a", d=20.0)
    assert dilution_series(plate, block, SeriesOf.SAMPLE, 1000, 3, name="a")[1] == sample(
        "a", 333.33333
    )
    for start, fold in ((0, 2), (10, 1), (float("nan"), 2)):
        with pytest.raises(ValueError, match="above 0"):
            dilution_series(plate, block, SeriesOf.STANDARD, start, fold)


# --- pasting ---------------------------------------------------------------------------------


def grid(headings: bool, letters: bool, corner: str = "") -> str:
    lines = []
    if headings:
        lines.append("\t".join(([corner] if letters else []) + ["1", "2", "3"]))
    for r in range(2):
        first = ["AB"[r]] if letters else []
        lines.append("\t".join([*first, *(f"{r}.{c}" for c in range(3))]))
    return "\r\n".join(lines) + "\r\n"


@pytest.mark.parametrize("corner", ["", "<>"])
@pytest.mark.parametrize(("headings", "letters"), [(0, 0), (1, 0), (0, 1), (1, 1)])
def test_a_grid_with_or_without_its_headings(headings: int, letters: int, corner: str) -> None:
    plate = Plate.of_size(6)
    found = pasted_readings(plate, grid(bool(headings), bool(letters), corner), 0, 0)
    assert found.not_numbers == {}
    assert found.readings == {
        plate.index(r, c): float(f"{r}.{c}") for r in range(2) for c in range(3)
    }


def test_whole_numbers_are_not_taken_for_headings() -> None:
    assert len(pasted_readings(Plate.of_size(6), "1\t2\t3", 0, 0).readings) == 3
    assert len(pasted_readings(Plate.of_size(6), "1\n2", 0, 0).readings) == 2


def test_text_becomes_an_empty_well_and_is_reported() -> None:
    found = pasted_readings(Plate.of_size(6), "1,5\tOVRFLW\t", 1, 0)
    assert found.readings == {1: 1.5, 3: None} and found.not_numbers == {3: "OVRFLW"}


def test_a_grid_that_does_not_fit_is_refused() -> None:
    plate = Plate.of_size(6)
    with pytest.raises(GridError, match=r"1 × 3 readings do not fit from A2\. Select A1 first"):
        pasted_readings(plate, "1.5\t2\t3", 0, 1)
    with pytest.raises(GridError, match="too small"):
        pasted_readings(plate, "1\n5\n3", 0, 0)
    for text in ("", "\n", "\t\t"):
        with pytest.raises(GridError, match="paste"):
            pasted_readings(plate, text, 0, 0)


def test_parse_reading() -> None:
    assert [parse_reading(t) for t in (" 1.5 ", "1,5", "1e3", "nan", "inf", "x")] == [
        1.5, 1.5, 1000.0, None, None, None,
    ]  # fmt: skip
