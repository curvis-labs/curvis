"""Export to CSV and Excel (SPEC.md, Export): exported tables import again with the same
values, every number of every analysis is in its sheet, and names, text and values that Excel
treats in its own way come through."""

from __future__ import annotations

import math
import re
import sys
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from curvis.analysis.base import Analysis, get
from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation, equation_to_text
from curvis.analysis.fit.user_analysis import UserFitParams
from curvis.analysis.result import Result, grids
from curvis.charts.builder import default_spec
from curvis.charts.data import compute, gather
from curvis.charts.spec import ChartFamily
from curvis.compute.analysis_engine import analysis_job
from curvis.core import Document, add_graph
from curvis.data import CategoryGroup, Column, ColumnRole, Table
from curvis.data.names import file_name
from curvis.io import export_excel
from curvis.io.excel import read_excel, read_sheet
from curvis.io.export_data import (
    AnalysisSheet,
    Columns,
    ExportData,
    ExportError,
    TableHead,
    analysis_sheet,
    csv_names,
    gather_export,
    table_head,
    write_csv_files,
)
from curvis.io.export_excel import EXCLUDED_NOTE, sheet_names, write_workbook
from curvis.io.importers import CsvData, CsvOptions, read_csv
from tests.validation.test_excluded_values import CASES, Case

FORMATS = ("csv", "csv-comma", "xlsx")


def values_of(table: Table) -> Columns:
    return tuple(c.values for c in table.columns)


def round_trip(table: Table, fmt: str, folder: Path) -> CsvData:
    """``table`` exported as ``fmt`` and imported again."""
    if fmt == "xlsx":
        path = folder / "table.xlsx"
        data = ExportData((table_head(table),))
        write_workbook(data, (values_of(table),), str(path))
        return read_excel(path)
    path = folder / "table.csv"
    comma = fmt == "csv-comma"
    write_csv_files((table_head(table),), (values_of(table),), (str(path),), comma)
    return read_csv(path, CsvOptions(delimiter=";" if comma else ",", decimal_comma=comma))


def number_column(name: str, values: list[float]) -> Column:
    return Column(name, ColumnRole.Y, np.array(values, dtype=np.float64))


def assert_same(table: Table, back: CsvData) -> None:
    assert [c.name for c in back.columns] == [c.name for c in table.columns]
    for ours, theirs in zip(table.columns, back.columns, strict=True):
        if ours.role is ColumnRole.TEXT:
            assert theirs.role is ColumnRole.TEXT
            assert theirs.values.tolist() == ours.values.tolist()
        else:
            np.testing.assert_array_equal(theirs.values, ours.values)  # NaN equals NaN


# --- tables ------------------------------------------------------------------------------

NUMBERS = st.floats(allow_nan=True, allow_infinity=True, width=64)
# Text as the import keeps it: trimmed, and not only a line break. Lone surrogates are not text.
TEXT = (
    st.text(st.characters(exclude_categories=("Cs", "Cc")), min_size=1, max_size=12)
    | st.sampled_from(
        ['say "hi"', "a,b", "a;b", "a\tb", "two\nlines", "=1+1", "+x", "@x", "µg/mL", "_x0041_"]
    )
).map(str.strip)
NAMES = TEXT.filter(bool)


@st.composite
def tables(draw: st.DrawFn) -> Table:
    n = draw(st.integers(1, 6))
    names = draw(st.lists(NAMES, min_size=1, max_size=4, unique_by=lambda s: s.casefold()))
    columns = []
    for name in names:
        if draw(st.booleans()):
            values = draw(st.lists(NUMBERS, min_size=n, max_size=n))
            columns.append(number_column(name, values))
        else:
            cells = draw(st.lists(st.none() | TEXT.filter(bool), min_size=n, max_size=n))
            # A Text column whose cells all read as numbers comes back as numbers (SPEC.md).
            cells[draw(st.integers(0, n - 1))] = "word"
            columns.append(Column(name, ColumnRole.TEXT, cells))  # type: ignore[arg-type]
    # Empty rows at the end are dropped by the import (SPEC.md).
    last = draw(st.integers(0, len(columns) - 1))
    column = columns[last]
    if column.role is ColumnRole.TEXT:
        columns[last] = Column(column.name, column.role, [*column.values[:-1], "word"])
    else:
        columns[last] = number_column(column.name, [*column.values[:-1].tolist(), 1.5])
    return Table("Data 1", columns)


@pytest.mark.parametrize("fmt", FORMATS)
@settings(max_examples=150, deadline=None, suppress_health_check=list(HealthCheck))
@given(table=tables())
def test_a_table_imports_again_with_the_same_values(
    fmt: str, table: Table, tmp_path_factory: pytest.TempPathFactory
) -> None:
    assert_same(table, round_trip(table, fmt, tmp_path_factory.mktemp("export")))


@pytest.mark.parametrize("fmt", FORMATS)
def test_every_digit_is_written(fmt: str, tmp_path: Path) -> None:
    rng = np.random.default_rng(1)
    values = [*(rng.normal(size=500) * 10.0 ** rng.integers(-12, 12, 500)), 5e-324, 1.7e308, 1e22]
    table = Table("Data 1", [number_column("Y", values)])
    assert_same(table, round_trip(table, fmt, tmp_path))


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_lone_column_keeps_its_empty_rows(fmt: str, tmp_path: Path) -> None:
    table = Table("Data 1", [number_column("Y", [math.nan, 1.5, math.nan, 2.5])])
    assert_same(table, round_trip(table, fmt, tmp_path))


def test_headers_are_full_names() -> None:
    table = Table(
        "Data 1",
        [Column("Control", ColumnRole.Y, np.ones(1), category_id=c) for c in ("m", "f")],
        category_groups=[CategoryGroup("Male", id="m"), CategoryGroup("Female", id="f")],
    )
    assert table_head(table).headers == ("Male: Control", "Female: Control")


def test_excluded_values(tmp_path: Path) -> None:
    column = Column.new("Y", ColumnRole.Y, [1.0, 2.0, 3.0], excluded=[1])
    table = Table("Data 1", [column])
    np.testing.assert_array_equal(
        round_trip(table, "csv", tmp_path).columns[0].values, [1, np.nan, 3]
    )
    np.testing.assert_array_equal(round_trip(table, "xlsx", tmp_path).columns[0].values, [1, 2, 3])
    with zipfile.ZipFile(tmp_path / "table.xlsx") as book:
        comments = book.read("xl/comments1.xml").decode()
        assert "<strike/>" in book.read("xl/styles.xml").decode()
    assert comments.count(EXCLUDED_NOTE) == 1
    assert 'ref="A3"' in comments
    assert column.values.tolist() == [1, 2, 3]


def test_text_never_becomes_a_formula_or_a_link(tmp_path: Path) -> None:
    cells = ["=SUM(A1:A2)", "{=1}", "https://curvis.org", "mailto:a@b.c"]
    table = Table("Data 1", [Column("=Name", ColumnRole.TEXT, cells)])
    assert_same(table, round_trip(table, "xlsx", tmp_path))
    with zipfile.ZipFile(tmp_path / "table.xlsx") as book:
        sheet = book.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet
    assert "hyperlink" not in sheet


def test_csv_opens_in_excel(tmp_path: Path) -> None:
    """A byte-order mark (Excel reads the file as UTF-8), and semicolons with decimal commas."""
    table = Table("Data 1", [number_column("µM", [1.5]), number_column("B", [2.0])])
    round_trip(table, "csv-comma", tmp_path)
    assert (tmp_path / "table.csv").read_bytes() == "\ufeffµM;B\n1,5;2,0\n".encode()


def test_what_a_sheet_cannot_hold_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = Table("Notes", [Column("Text", ColumnRole.TEXT, ["a", "b" * 32_768])])
    path = tmp_path / "book.xlsx"
    with pytest.raises(ExportError, match=r"row 2 of Text \(Notes\) is longer"):
        write_workbook(ExportData((table_head(long),)), (values_of(long),), str(path))
    monkeypatch.setattr(export_excel, "MAX_ROWS", 3)
    rows = Table("Long", [number_column("Y", [1, 2, 3])])
    with pytest.raises(ExportError, match="Long has 3 rows, and an Excel sheet holds 2"):
        write_workbook(ExportData((table_head(rows),)), (values_of(rows),), str(path))
    monkeypatch.setattr(export_excel, "MAX_ROWS", 4)
    monkeypatch.setattr(export_excel, "MAX_COLUMNS", 0)
    with pytest.raises(ExportError, match="1 columns, and an Excel sheet holds 0"):
        write_workbook(ExportData((table_head(rows),)), (values_of(rows),), str(path))
    assert not list(tmp_path.iterdir())


def test_all_csv_files_or_none(tmp_path: Path) -> None:
    table = Table("Data 1", [number_column("Y", [1.0])])
    old = tmp_path / "a.csv"
    old.write_text("old")
    heads, values = (table_head(table),) * 2, (values_of(table),) * 2
    with pytest.raises(OSError):
        write_csv_files(heads, values, (str(old), str(tmp_path / "missing" / "b.csv")))
    assert old.read_text() == "old"
    assert list(tmp_path.iterdir()) == [old]


# --- names -------------------------------------------------------------------------------


def test_sheet_names() -> None:
    assert sheet_names(["Dose/response", "a[1]:*?\\", "'quoted'", "", "History", "…"]) == [
        "Dose_response", "a_1_____", "quoted", "Sheet", "History (2)", "…",
    ]  # fmt: skip
    assert sheet_names(["Data", "DATA", "data"]) == ["Data", "DATA (2)", "data (3)"]
    long = "Compare survival curves · Tumour volume"
    assert sheet_names([long, long]) == [
        "Compare survival curves · Tumou",
        "Compare survival curves · T (2)",
    ]


@given(st.lists(st.text(st.characters(exclude_categories=("Cs",)), max_size=40), max_size=8))
def test_sheet_names_are_always_allowed(names: list[str]) -> None:
    found = sheet_names(names)
    assert len({n.casefold() for n in found}) == len(names)
    for name in found:
        assert 0 < len(name.encode("utf-16-le")) // 2 <= 31
        assert not re.search(r"[\[\]:*?/\\\x00-\x1f]", name)
        assert not name.startswith("'") and not name.endswith("'")


def test_csv_file_names() -> None:
    assert csv_names(["Data 1", "data 1", "a/b", "CON", " .", "v1.5"]) == [
        "Data 1.csv", "data 1 (2).csv", "a_b.csv", "CON_.csv", "Table.csv", "v1.5.csv",
    ]  # fmt: skip
    assert file_name("Conc", "x") == "Conc"


# --- results -----------------------------------------------------------------------------


LINE = UserEquation(
    "Line", "A*X + B", (ParameterSetting("A", rule=Rule.Y_MAX, factor=2), ParameterSetting("B"))
)


def run_case(case: Case, table: Table) -> tuple[Analysis, Result]:
    params = get(case.type_id).default_params()
    if case.type_id == "user_fit":
        params = UserFitParams(equation=equation_to_text(LINE))
    analysis = Analysis(case.type_id, table.id, case.inputs(table), params)
    result = analysis_job(table, analysis)()
    assert isinstance(result, Result)
    return analysis, result


def cells_of(path: Path, sheet: str | None = None) -> list[list[str | float]]:
    """The filled cells of each row of a sheet: numbers as numbers, the rest as text."""
    found = read_sheet(path, sheet)
    rows = zip(found.text.rows(), found.numbers.rows(), strict=True)
    return [
        [n if n is not None else t for t, n in zip(text, numbers, strict=True) if t is not None]
        for text, numbers in rows
    ]


@pytest.mark.parametrize("case", CASES, ids=[c.type_id for c in CASES])
def test_every_number_of_an_analysis_is_in_its_sheet(case: Case, tmp_path: Path) -> None:
    """The same numbers, in full and in the order of the Results panel."""
    table = case.table()
    analysis, result = run_case(case, table)
    path = tmp_path / "book.xlsx"
    sheet = analysis_sheet(analysis, "Analysis", table, result)
    assert sheet.data
    write_workbook(ExportData(analyses=(sheet,)), (), str(path))
    rows = cells_of(path)
    at = 0
    for grid in grids(result):
        for shown in grid.full:
            wanted = [as_cell(c) for c in shown if c]
            found = next((i for i in range(at, len(rows)) if rows[i] == wanted), None)
            assert found is not None or not wanted, (grid.title, wanted)
            at = at if found is None else found + 1


def as_cell(text: str) -> str | float:
    try:
        number = float(text)
    except ValueError:
        return text
    return number if math.isfinite(number) else text


def test_the_settings_of_every_analysis_are_readable() -> None:
    for case in CASES:
        table = case.table()
        analysis, _ = run_case(case, table)
        sheet = analysis_sheet(analysis, "Analysis", table, None, "No values.")
        for label, text in sheet.settings:
            assert label and text and "&" not in label, (case.type_id, label, text)
        assert sheet.error == "No values."


def test_settings_in_words() -> None:
    from curvis.analysis.compare.anova_analysis import AnovaParams
    from curvis.analysis.fit.analyses import Hill4Params
    from tests.unit.charts_tables import sigmoid_table

    table = sigmoid_table()
    ids = tuple(g.id for g in table.replicate_groups)

    def settings_of(type_id: str, params: object) -> dict[str, str]:
        analysis = Analysis(type_id, table.id, ids, params)  # type: ignore[arg-type]
        return dict(analysis_sheet(analysis, "A", table, None).settings)

    anova = settings_of("one_way_anova", AnovaParams(posthoc="dunnett"))
    assert anova["Control group"] == table.replicate_groups[0].name
    assert "Control group" not in settings_of("one_way_anova", AnovaParams())
    fit = settings_of(
        "hill_4pl",
        Hill4Params(fixed="top = 100", shared="hill_slope", compare="log_ec50", x_range="1 to 5"),
    )
    assert fit["Fixed parameters"] == "Top = 100"
    assert fit["Shared parameters"] == "Hill slope"
    assert fit["Compare fits"] == "Is LogEC50 different between the series?"
    assert fit["Comparison method"] == "Extra sum-of-squares F test"
    assert fit["X range"] == "1 to 5"
    assert "Comparison method" not in settings_of("hill_4pl", Hill4Params())
    user = settings_of("user_fit", UserFitParams(equation=equation_to_text(LINE)))
    assert user["Equation"] == "A*X + B"
    assert user["Parameter A"] == "Starts at: 2 × Largest Y"
    assert user["Parameter B"] == "Starts at 1"


def test_an_analysis_that_failed_shows_why(tmp_path: Path) -> None:
    sheet = AnalysisSheet("t test", "Data 1", error="Tick two groups.")
    path = tmp_path / "book.xlsx"
    write_workbook(ExportData(analyses=(sheet,)), (), str(path))
    assert ["Error", "Tick two groups."] in cells_of(path)


# --- a whole project -----------------------------------------------------------------------


def project() -> tuple[Document, Table]:
    from tests.unit.charts_tables import sigmoid_table

    table = sigmoid_table()
    doc = Document(name="Project", tables=[table])
    doc.execute(add_graph(doc, default_spec(table, ChartFamily.XY)))
    doc.execute(add_graph(doc, default_spec(table, ChartFamily.BAR)))
    return doc, table


def test_graphs_are_pictures_at_their_size(tmp_path: Path) -> None:
    from PIL import Image

    doc, table = project()
    broken = doc.graphs[1].id
    data = gather_export(
        doc,
        draw=lambda spec: compute(gather(table, spec, {})),
        graph_errors={broken: "No values."},
    )
    path = tmp_path / "book.xlsx"
    write_workbook(data, data.values, str(path))
    assert read_sheet(path, None).sheets == (table.name, "Graphs")
    assert any("No values." in str(c) for row in cells_of(path, "Graphs") for c in row)
    with zipfile.ZipFile(path) as book:
        pictures = [n for n in book.namelist() if n.startswith("xl/media/")]
        assert len(pictures) == 1
        with book.open(pictures[0]) as file, Image.open(file) as image:
            width, height = doc.graphs[0].page_size_cm
            assert image.width == pytest.approx(width / 2.54 * 300, abs=2)
            assert image.height == pytest.approx(height / 2.54 * 300, abs=2)
        drawing = book.read("xl/drawings/drawing1.xml").decode()
    extent = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"', drawing)
    assert extent is not None
    assert int(extent[1]) / 360_000 == pytest.approx(width, rel=0.01)  # EMU per cm


def test_parts_can_be_left_out() -> None:
    doc, table = project()
    assert gather_export(doc, tables=False) == ExportData()
    only = gather_export(doc)
    assert only.tables == (table_head(table),) and not only.graphs
    assert only.values[0][0] is table.columns[0].values


def test_a_second_table_is_named_with_its_analyses() -> None:
    sheets = tuple(AnalysisSheet("t test", t) for t in ("A", "B"))
    data = ExportData((TableHead("A", (), 0),), sheets)
    assert export_excel._wanted_names(data) == ["A", "t test · A", "t test · B"]
    one = replace(data, analyses=sheets[:1])
    assert export_excel._wanted_names(one) == ["A", "t test"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such permissions")
def test_others_can_read_the_file_as_any_new_file(tmp_path: Path) -> None:
    table = Table("T", [Column.new("Y", ColumnRole.Y, [1.0])])
    (tmp_path / "plain").touch()
    write_csv_files((table_head(table),), (values_of(table),), (str(tmp_path / "t.csv"),))
    assert (tmp_path / "t.csv").stat().st_mode == (tmp_path / "plain").stat().st_mode
