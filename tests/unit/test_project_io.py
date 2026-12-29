"""Tests for the .cvp project format: round trips, errors, migrations and crash safety."""

import dataclasses
import json
import math
import os
import subprocess
import sys
import textwrap
import zipfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from curvis.analysis.base import Analysis
from curvis.charts.spec import LabelAngle, LegendPosition
from curvis.core import ChangeLogEntry, Document, JsonValue, ProjectConstant, RenameTable
from curvis.data import CategoryGroup, Column, ColumnRole, ReplicateGroup, Table, normalized_order
from curvis.io import project
from curvis.io.project import (
    PROJECT_JSON,
    SCHEMA_VERSION,
    CorruptProjectError,
    NewerVersionError,
    ProjectFileError,
    load,
    save,
)

from .test_model_hypothesis import draw_command, try_execute

# --- strategies --------------------------------------------------------------------------

TEXT = st.text(max_size=8)
IDS = st.text(alphabet="0123456789abcdef", min_size=1, max_size=8)
FLOATS = st.floats(allow_nan=True, allow_infinity=True) | st.sampled_from(
    [0.0, -0.0, math.nan, -math.nan, math.inf, -math.inf, 5e-324]
)
JSON_VALUES: st.SearchStrategy[JsonValue] = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | TEXT,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(TEXT, inner, max_size=3),
    max_leaves=8,
)
# Real UTC offsets are whole minutes.
TIMESTAMPS = st.datetimes(
    timezones=st.builds(
        lambda minutes: timezone(timedelta(minutes=minutes)), st.integers(-23 * 60, 23 * 60)
    )
)


@st.composite
def project_columns(draw: st.DrawFn, n_rows: int, group_ids: list[str]) -> Column:
    role = draw(st.sampled_from(list(ColumnRole)))
    values: Any
    if role.is_numeric:
        values = np.array(draw(st.lists(FLOATS, min_size=n_rows, max_size=n_rows)))
    else:
        values = draw(st.lists(st.none() | TEXT, min_size=n_rows, max_size=n_rows))
    group_id = draw(st.none() | st.sampled_from(group_ids)) if group_ids else None
    excluded = draw(st.sets(st.integers(0, n_rows - 1))) if role.is_numeric and n_rows else set()
    return Column.new(
        draw(TEXT), role, values, unit=draw(TEXT), group_id=group_id, excluded=excluded
    )


@st.composite
def project_tables(draw: st.DrawFn) -> Table:
    categories = [CategoryGroup(draw(TEXT)) for _ in range(draw(st.integers(0, 2)))]
    category_ids = [c.id for c in categories]
    groups = [
        ReplicateGroup(draw(TEXT), draw(st.none() | st.sampled_from(category_ids)))
        if category_ids
        else ReplicateGroup(draw(TEXT))
        for _ in range(draw(st.integers(0, 2)))
    ]
    n_rows = draw(st.integers(0, 6))
    n_cols = draw(st.integers(0, 4))
    columns = [draw(project_columns(n_rows, [g.id for g in groups])) for _ in range(n_cols)]
    # Names are unique ignoring case (as commands guarantee); ids come from new_id().
    for i, column in enumerate(columns):
        column.name = f"{column.name}#{i}"
        if column.role is not ColumnRole.Y:
            column.group_id = None
        elif column.group_id is None and categories:
            column.category_id = draw(st.none() | st.sampled_from([c.id for c in categories]))
    for i, group in enumerate(groups):
        group.name = f"{group.name}#{i}"
    for i, category in enumerate(categories):
        category.name = f"{category.name}#{i}"
    # Groups hold only Y columns, none is empty, and each is contiguous (as commands
    # guarantee).
    used = {c.group_id for c in columns}
    groups = [g for g in groups if g.id in used]
    used_categories = {g.category_id for g in groups}
    used_categories |= {c.category_id for c in columns if c.group_id is None}
    categories = [c for c in categories if c.id in used_categories]
    table = Table(draw(TEXT), columns, groups, categories, category_factor=draw(TEXT) + "F")
    table.columns = normalized_order(table)
    return table


@st.composite
def project_documents(draw: st.DrawFn) -> Document:
    doc = Document(
        name=draw(TEXT),
        tables=draw(st.lists(project_tables(), min_size=1, max_size=3)),
        constants=[
            ProjectConstant(draw(TEXT), draw(st.floats(allow_nan=False, allow_infinity=False)))
            for _ in range(draw(st.integers(0, 3)))
        ],
        settings=draw(st.dictionaries(TEXT, JSON_VALUES, max_size=4)),
    )
    for _ in range(draw(st.integers(0, 4))):
        doc.change_log.append(ChangeLogEntry(draw(TIMESTAMPS), draw(TEXT), draw(TEXT)))
    return doc


def assert_identical(a: Document, b: Document) -> None:
    """Equal, and numeric arrays bit-identical (so -0.0 and NaN payloads survive)."""
    assert a == b
    for ta, tb in zip(a.tables, b.tables, strict=True):
        for ca, cb in zip(ta.columns, tb.columns, strict=True):
            assert not cb.values.flags.writeable
            if ca.role.is_numeric:
                assert np.array_equal(ca.values.view(np.uint64), cb.values.view(np.uint64))
    for la, lb in zip(a.change_log, b.change_log, strict=True):
        assert la.timestamp.utcoffset() == lb.timestamp.utcoffset()


TMP_SETTINGS = settings(suppress_health_check=[HealthCheck.function_scoped_fixture])


# --- round trips ---------------------------------------------------------------------------


@TMP_SETTINGS
@given(doc=project_documents())
def test_round_trip(tmp_path: Path, doc: Document) -> None:
    path = tmp_path / "p.cvp"
    save(doc, path)
    assert_identical(doc, load(path))


@TMP_SETTINGS
@given(doc=project_documents(), data=st.data())
def test_round_trip_after_random_commands(
    tmp_path: Path, doc: Document, data: st.DataObject
) -> None:
    for _ in range(data.draw(st.integers(1, 10))):
        try_execute(doc, draw_command(data, doc))
    path = tmp_path / "p.cvp"
    save(doc, path)
    assert_identical(doc, load(path))


@TMP_SETTINGS
@given(doc=project_documents())
def test_save_is_deterministic(tmp_path: Path, doc: Document) -> None:
    save(doc, tmp_path / "a.cvp")
    save(doc, tmp_path / "b.cvp")
    assert (tmp_path / "a.cvp").read_bytes() == (tmp_path / "b.cvp").read_bytes()


def test_special_values_are_kept_exactly(tmp_path: Path) -> None:
    values = np.array([0.0, -0.0, np.nan, np.inf, -np.inf, 5e-324, 1.7976931348623157e308])
    doc = Document(
        tables=[
            Table(
                "T",
                [
                    Column.new("x", "X", values),
                    Column.new("label", "Text", ["", None, "µM", "a\nb", "日本", "", None]),
                ],
            )
        ]
    )
    save(doc, tmp_path / "p.cvp")
    loaded = load(tmp_path / "p.cvp")
    assert_identical(doc, loaded)
    assert loaded.tables[0].columns[1].values.tolist() == ["", None, "µM", "a\nb", "日本", "", None]
    assert math.copysign(1.0, loaded.tables[0].columns[0].values[1]) == -1.0


def test_empty_document_and_table_without_columns(tmp_path: Path) -> None:
    doc = Document(tables=[Table("Empty")])
    save(doc, tmp_path / "p.cvp")
    assert_identical(doc, load(tmp_path / "p.cvp"))


def test_undo_stack_is_not_saved_but_change_log_is(tmp_path: Path) -> None:
    doc = Document(tables=[Table("A")])
    doc.execute(RenameTable(doc.tables[0].id, "B"))
    save(doc, tmp_path / "p.cvp")
    loaded = load(tmp_path / "p.cvp")
    assert not loaded.undo_stack.can_undo
    assert [e.summary for e in loaded.change_log] == [e.summary for e in doc.change_log]


def test_save_overwrites_and_keeps_file_mode(tmp_path: Path) -> None:
    path = tmp_path / "p.cvp"
    save(Document(name="one"), path)
    if os.name != "nt":
        path.chmod(0o640)
    save(Document(name="two"), path)
    assert load(path).name == "two"
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o640
    assert [p.name for p in tmp_path.iterdir()] == ["p.cvp"]


def test_project_json_layout(tmp_path: Path) -> None:
    table = Table("T", [Column.new("x", "X", [1, 2])])
    save(Document(name="D", tables=[table]), tmp_path / "p.cvp")
    with zipfile.ZipFile(tmp_path / "p.cvp") as zf:
        assert zf.namelist() == ["project.json", "tables/0.arrow"]
        data = json.loads(zf.read("project.json"))
    assert data["format"] == "curvis-project"
    assert data["schema_version"] == SCHEMA_VERSION == 40
    assert set(data["document"]) == {
        "id",
        "name",
        "tables",
        "constants",
        "calculations",
        "analyses",
        "graphs",
        "layouts",
        "images",
        "linked",
        "styles",
        "equations",
        "settings",
    }
    assert data["change_log"] == []


# --- errors ------------------------------------------------------------------------------


def write_zip(path: Path, members: dict[str, bytes | str]) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in members.items():
            zf.writestr(name, content)


def saved_members(tmp_path: Path) -> dict[str, bytes | str]:
    table = Table("T", [Column.new("x", "X", [1, 2, 3]), Column.new("t", "Text", ["a", None, "c"])])
    save(Document(tables=[table]), tmp_path / "good.cvp")
    with zipfile.ZipFile(tmp_path / "good.cvp") as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def edit_json(members: dict[str, bytes | str], change: Any) -> dict[str, bytes | str]:
    data = json.loads(members["project.json"])
    change(data)
    return {**members, "project.json": json.dumps(data)}


def test_missing_file_raises_os_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load(tmp_path / "nope.cvp")


@pytest.mark.parametrize(
    "content",
    [b"", b"not a zip at all", b"PK\x03\x04garbage"],
    ids=["empty", "text", "bad-zip-header"],
)
def test_not_a_zip(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "p.cvp"
    path.write_bytes(content)
    with pytest.raises(CorruptProjectError, match=r"p\.cvp"):
        load(path)


def test_truncated_file(tmp_path: Path) -> None:
    table = Table("T", [Column.new("x", "X", np.arange(10_000.0))])
    path = tmp_path / "p.cvp"
    save(Document(tables=[table]), path)
    data = path.read_bytes()
    for cut in (len(data) // 3, len(data) // 2, len(data) - 10):
        path.write_bytes(data[:cut])
        with pytest.raises(CorruptProjectError):
            load(path)


def test_flipped_bytes_in_table_data(tmp_path: Path) -> None:
    table = Table("T", [Column.new("x", "X", np.arange(1000.0))])
    path = tmp_path / "p.cvp"
    save(Document(tables=[table]), path)
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(CorruptProjectError):  # zip CRC check catches it
        load(path)


def _set(path: tuple[str | int, ...], value: Any) -> Any:
    def change(data: Any) -> None:
        for key in path[:-1]:
            data = data[key]
        data[path[-1]] = value

    return change


def _delete(path: tuple[str | int, ...]) -> Any:
    def change(data: Any) -> None:
        for key in path[:-1]:
            data = data[key]
        del data[path[-1]]

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_set(("format",), "something-else"), "not a Curvis project"),
        (_delete(("format",)), "not a Curvis project"),
        (_set(("schema_version",), "1"), "schema_version"),
        (_set(("schema_version",), True), "schema_version"),
        (_set(("schema_version",), 0), "schema_version"),
        (_delete(("document",)), "document"),
        (_set(("document", "tables"), {}), "tables"),
        (_set(("document", "tables", 0, "n_rows"), 4), "should have 4 rows"),
        (_set(("document", "tables", 0, "columns", 0, "role"), "Z"), "unknown role 'Z'"),
        (_set(("document", "tables", 0, "columns", 0, "role"), "Text"), "expected string"),
        (_set(("document", "tables", 0, "columns", 0, "id"), "zzz"), "do not match"),
        (_set(("document", "tables", 0, "columns", 1, "name"), "X"), "already a column called"),
        (_set(("document", "tables", 0, "file"), "tables/9.arrow"), "is missing"),
        (_set(("document", "constants"), [{"id": "a", "name": "k", "value": "1", "unit": ""}]),
         "not a number"),
        (_set(("document", "settings"), []), "settings"),
        (_set(("change_log",), [{"timestamp": "2024-01-01T00:00:00",
                                 "command_type": "X", "summary": ""}]), "timezone"),
        (_set(("change_log",), [{"timestamp": "yesterday", "command_type": "X",
                                 "summary": ""}]), "yesterday"),
    ],
)  # fmt: skip
def test_invalid_project_json(tmp_path: Path, change: Any, message: str) -> None:
    path = tmp_path / "p.cvp"
    write_zip(path, edit_json(saved_members(tmp_path), change))
    with pytest.raises(CorruptProjectError, match=message):
        load(path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("{not json", "not valid JSON"),
        ("[]", "not an object"),
        ('{"format": "curvis-project", "schema_version": NaN}', "NaN"),
        (b"\xff\xfe", "damaged"),
    ],
)
def test_unreadable_project_json(tmp_path: Path, text: str | bytes, message: str) -> None:
    path = tmp_path / "p.cvp"
    write_zip(path, {**saved_members(tmp_path), "project.json": text})
    with pytest.raises(CorruptProjectError, match=message):
        load(path)


def test_missing_project_json(tmp_path: Path) -> None:
    members = saved_members(tmp_path)
    del members["project.json"]
    path = tmp_path / "p.cvp"
    write_zip(path, members)
    with pytest.raises(CorruptProjectError, match=r"project\.json is missing"):
        load(path)


def test_garbage_arrow_file(tmp_path: Path) -> None:
    path = tmp_path / "p.cvp"
    write_zip(path, {**saved_members(tmp_path), "tables/0.arrow": b"not arrow"})
    with pytest.raises(CorruptProjectError, match=r"p\.cvp"):
        load(path)


def test_newer_version(tmp_path: Path) -> None:
    path = tmp_path / "p.cvp"
    write_zip(path, edit_json(saved_members(tmp_path), _set(("schema_version",), 99)))
    with pytest.raises(NewerVersionError, match="newer version of Curvis") as info:
        load(path)
    assert info.value.version == 99
    assert isinstance(info.value, ProjectFileError)


# --- migrations ----------------------------------------------------------------------------


def test_migrations_cover_every_older_version() -> None:
    assert SCHEMA_VERSION == 40
    assert sorted(project.MIGRATIONS) == list(range(1, SCHEMA_VERSION))


def test_format_37_line_graphs_keep_their_lines() -> None:
    """They drew a solid line for the line style None, which now means no line."""

    def styles(variant: str) -> list[str]:
        series = [{"line_style": "none"}, {"line_style": "dash"}]
        data = {"document": {"graphs": [{"variant": variant, "series": series}]}}
        (graph,) = project.MIGRATIONS[37](data)["document"]["graphs"]
        return [s["line_style"] for s in graph["series"]]

    assert styles("line") == styles("interaction") == ["solid", "dash"]
    assert styles("scatter") == ["none", "dash"]


def test_format_38_column_scatters_are_not_clustered() -> None:
    """They kept the clusters they had as a bar graph without drawing them."""

    def grouping(variant: str) -> str:
        data = {"document": {"graphs": [{"variant": variant, "grouping": "by_series"}]}}
        (graph,) = project.MIGRATIONS[38](data)["document"]["graphs"]
        return graph["grouping"]

    assert grouping("column_scatter") == "none"
    assert grouping("bar") == grouping("violin") == "by_series"


def test_adding_a_migration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """How a format change is shipped: bump SCHEMA_VERSION and register a migration.

    Here format 2 renames the document key "name" to "title" and the loader for format 2
    reads "title". A version 1 file must still open.
    """
    path = tmp_path / "old.cvp"
    monkeypatch.setattr(project, "SCHEMA_VERSION", 1)
    save(Document(name="Kinetics"), path)  # written as version 1

    monkeypatch.setattr(project, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(project, "MIGRATIONS", {})

    @project.register_migration(1)
    def rename_name_to_title(data: dict[str, Any]) -> dict[str, Any]:
        data["document"]["title"] = data["document"].pop("name")
        return data

    seen: list[dict[str, Any]] = []
    build = project._build_document

    def build_v2(zf: zipfile.ZipFile, data: dict[str, Any]) -> Document:
        seen.append(data)
        data["document"]["name"] = data["document"].pop("title")  # the "new" loader
        return build(zf, data)

    monkeypatch.setattr(project, "_build_document", build_v2)

    assert load(path).name == "Kinetics"
    assert seen[0]["schema_version"] == 2
    with pytest.raises(ValueError, match="already registered"):
        project.register_migration(1)(rename_name_to_title)


def test_version_1_files_get_the_default_category_factor(tmp_path: Path) -> None:
    """Format 2 added the name of each table's second factor."""
    path = tmp_path / "v1.cvp"
    table = Table("T", [Column.new("A", ColumnRole.Y, [1.0])], category_factor="Sex")
    save(Document(tables=[table]), path)
    with zipfile.ZipFile(path) as zf:
        files = {name: zf.read(name) for name in zf.namelist()}
    data = json.loads(files[PROJECT_JSON])
    data["schema_version"] = 1
    del data["document"]["tables"][0]["category_factor"]
    files[PROJECT_JSON] = json.dumps(data).encode()
    with zipfile.ZipFile(path, "w") as zf:
        for name, raw in files.items():
            zf.writestr(name, raw)
    assert load(path).tables[0].category_factor == "Category"


def test_missing_migration_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "old.cvp"
    save(Document(), path)
    current = SCHEMA_VERSION
    monkeypatch.setattr(project, "SCHEMA_VERSION", current + 1)
    monkeypatch.setattr(project, "MIGRATIONS", {v: lambda data: data for v in range(1, current)})
    with pytest.raises(ProjectFileError, match=f"from format {current}"):
        load(path)


# --- crash safety --------------------------------------------------------------------------


def big_document(name: str) -> Document:
    columns = [Column.new(f"C{i}", "Y", np.random.default_rng(i).random(50_000)) for i in range(8)]
    return Document(name=name, tables=[Table("T", columns), Table("U", [columns[0]])])


def test_failure_during_save_keeps_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "p.cvp"
    original = big_document("original")
    save(original, path)
    before = path.read_bytes()

    calls = 0
    write_table = project._write_table

    def failing_write_table(zf: zipfile.ZipFile, name: str, table: Table) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk full")
        write_table(zf, name, table)

    monkeypatch.setattr(project, "_write_table", failing_write_table)
    with pytest.raises(OSError, match="disk full"):
        save(big_document("changed"), path)

    assert path.read_bytes() == before
    assert_identical(load(path), original)
    assert [p.name for p in tmp_path.iterdir()] == ["p.cvp"]


def test_failure_during_rename_keeps_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "p.cvp"
    save(Document(name="original"), path)

    def failing_replace(src: Any, dst: Any) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr(project.os, "replace", failing_replace)
    with pytest.raises(PermissionError):
        save(Document(name="changed"), path)
    assert load(path).name == "original"
    assert [p.name for p in tmp_path.iterdir()] == ["p.cvp"]


CRASH_SCRIPT = textwrap.dedent(
    """
    import os, sys
    import numpy as np
    from curvis.core import Document
    from curvis.data import Column, Table
    from curvis.io import project

    write_table = project._write_table

    def crash_mid_table(zf, name, table):
        # Write part of the table data, then die without any cleanup (like a power cut
        # or a killed process).
        with zf.open(name + ".partial", "w") as out:
            out.write(b"\\0" * 1_000_000)
        os._exit(3)

    project._write_table = crash_mid_table
    columns = [Column.new(f"C{i}", "Y", np.arange(100_000.0)) for i in range(4)]
    project.save(Document(name="changed", tables=[Table("T", columns)]), sys.argv[1])
    """
)


def test_process_killed_mid_save_keeps_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "p.cvp"
    original = big_document("original")
    save(original, path)
    before = path.read_bytes()

    result = subprocess.run(
        [sys.executable, "-c", CRASH_SCRIPT, str(path)], capture_output=True, timeout=120
    )
    assert result.returncode == 3, result.stderr.decode()

    assert path.read_bytes() == before
    assert_identical(load(path), original)
    # The crashed save leaves only its hidden temp file behind, never a damaged project.
    leftovers = [p.name for p in tmp_path.iterdir() if p.name != "p.cvp"]
    assert all(name.startswith(".p.cvp.") and name.endswith(".tmp") for name in leftovers)


def test_constants_must_be_finite() -> None:
    with pytest.raises(ValueError, match="finite"):
        ProjectConstant("k", math.inf)


def test_timestamps_keep_their_offset(tmp_path: Path) -> None:
    doc = Document(tables=[Table("T")])
    stamp = datetime(2024, 5, 6, 7, 8, 9, 123456, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    doc.change_log.append(ChangeLogEntry(stamp, "AddTable", "Add table 'A'"))
    doc.change_log.append(ChangeLogEntry(datetime(2024, 1, 1, tzinfo=UTC), "X", "y"))
    save(doc, tmp_path / "p.cvp")
    assert_identical(doc, load(tmp_path / "p.cvp"))


def test_settings_that_are_not_json_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="JSON"):
        save(Document(settings={"limit": math.inf}), tmp_path / "p.cvp")
    assert list(tmp_path.iterdir()) == []


# --- analyses ------------------------------------------------------------------------------


def _analysis_document() -> tuple[Document, Analysis]:
    from curvis.analysis.descriptive import DescriptiveParams

    table = Table("T", [Column.new("a", "Y", [1.0, 2.0], id="a")], id="T")
    analysis = Analysis(
        "descriptive_statistics", "T", ("a",), DescriptiveParams(confidence_interval=False)
    )
    return Document(tables=[table], analyses=[analysis]), analysis


def test_analyses_are_saved_with_their_inputs_and_parameters(tmp_path: Path) -> None:
    document, analysis = _analysis_document()
    save(document, tmp_path / "a.cvp")
    loaded = load(tmp_path / "a.cvp")
    assert loaded.analyses == [analysis]
    with zipfile.ZipFile(tmp_path / "a.cvp") as zf:
        stored = json.loads(zf.read(PROJECT_JSON))["document"]["analyses"][0]
    assert stored["params"] == {
        "confidence_interval": False,
        "quartiles": True,
        "min_max": True,
        "cv": False,
        "skip_empty_rows": True,
    }
    assert "result" not in stored  # results are derived, not saved


def _rewrite(path: Path, change: Any) -> None:
    with zipfile.ZipFile(path) as zf:
        files = {name: zf.read(name) for name in zf.namelist()}
    data = json.loads(files[PROJECT_JSON])
    change(data)
    files[PROJECT_JSON] = json.dumps(data).encode()
    with zipfile.ZipFile(path, "w") as zf:
        for name, raw in files.items():
            zf.writestr(name, raw)


def test_version_3_files_have_no_analyses(tmp_path: Path) -> None:
    """Format 4 added analyses."""
    path = tmp_path / "v3.cvp"
    save(Document(tables=[Table("T", [Column.new("a", "Y", [1.0])])]), path)

    def to_v3(data: dict[str, Any]) -> None:
        data["schema_version"] = 3
        del data["document"]["analyses"]

    _rewrite(path, to_v3)
    assert load(path).analyses == []


def test_version_4_files_have_no_graphs(tmp_path: Path) -> None:
    """Format 5 added graphs."""
    path = tmp_path / "v4.cvp"
    save(Document(tables=[Table("T", [Column.new("a", "Y", [1.0])])]), path)

    def to_v4(data: dict[str, Any]) -> None:
        data["schema_version"] = 4
        del data["document"]["graphs"]

    _rewrite(path, to_v4)
    assert load(path).graphs == []


def _graph_document() -> Document:
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily

    table = Table("T", [Column.new("x", "X", [1.0, 2.0]), Column.new("a", "Y", [3.0, 4.0])])
    hidden = default_spec(table, ChartFamily.XY).with_series_visible(table.columns[1].id, False)
    return Document(tables=[table], graphs=[hidden, default_spec(table, ChartFamily.BAR)])


def test_graphs_round_trip(tmp_path: Path) -> None:
    document = _graph_document()
    save(document, tmp_path / "g.cvp")
    assert load(tmp_path / "g.cvp").graphs == document.graphs


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda g: g.update(table_id="gone"), "table that does not exist"),
        (lambda g: g.update(family="pie"), "family cannot be 'pie'"),
        (lambda g: g.update(series="a"), "series must be a list"),
    ],
)
def test_bad_graphs_are_rejected(tmp_path: Path, change: Any, message: str) -> None:
    path = tmp_path / "g.cvp"
    save(_graph_document(), path)
    _rewrite(path, lambda data: change(data["document"]["graphs"][0]))
    with pytest.raises(ProjectFileError, match=message):
        load(path)


def test_duplicate_graph_ids_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "g.cvp"
    save(_graph_document(), path)

    def duplicate(data: dict[str, Any]) -> None:
        graphs = data["document"]["graphs"]
        graphs[1]["id"] = graphs[0]["id"]

    _rewrite(path, duplicate)
    with pytest.raises(ProjectFileError, match="graph ids"):
        load(path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda a: a.update(type="no_such_analysis"), "unknown type"),
        (lambda a: a.update(table_id="gone"), "table that does not exist"),
        (lambda a: a["params"].update(confidence_interval="yes"), "true or false"),
        (lambda a: a.update(inputs="a"), "inputs"),
    ],
)
def test_damaged_analyses_are_reported(tmp_path: Path, change: Any, message: str) -> None:
    document, _analysis = _analysis_document()
    path = tmp_path / "bad.cvp"
    save(document, path)
    _rewrite(path, lambda data: change(data["document"]["analyses"][0]))
    with pytest.raises(CorruptProjectError, match=message):
        load(path)


def test_version_5_graphs_get_page_presets_and_legends(tmp_path: Path) -> None:
    """Format 6 replaced the aspect ratios by Tall, Wide and Square pages and stores
    whether a graph shows its legend."""
    path = tmp_path / "v5.cvp"
    save(_graph_document(), path)
    ratios = ["4:3", "3:4"]

    def to_v5(data: dict[str, Any]) -> None:
        data["schema_version"] = 5
        for graph, ratio in zip(data["document"]["graphs"], ratios, strict=True):
            graph["aspect_ratio"] = ratio
            del graph["show_legend"]
            for series in graph["series"]:
                del series["in_legend"]

    _rewrite(path, to_v5)
    xy, bar = load(path).graphs
    assert (xy.aspect_ratio, bar.aspect_ratio) == ("wide", "tall")
    assert (xy.show_legend, bar.show_legend) == (True, False)
    assert all(s.in_legend for s in xy.series)


def test_version_6_axes_get_auto_label_angles(tmp_path: Path) -> None:
    """Format 7 stores how each axis turns its tick labels; older graphs get Auto."""
    path = tmp_path / "v6.cvp"
    save(_graph_document(), path)

    def to_v6(data: dict[str, Any]) -> None:
        data["schema_version"] = 6
        for graph in data["document"]["graphs"]:
            for key in ("x_axis", "y_axis"):
                del graph[key]["label_angle"]

    _rewrite(path, to_v6)
    for graph in load(path).graphs:
        assert graph.x_axis.label_angle is LabelAngle.AUTO
        assert graph.y_axis.label_angle is LabelAngle.AUTO


def test_graph_names_round_trip(tmp_path: Path) -> None:
    document = _graph_document()
    document.graphs[1] = dataclasses.replace(document.graphs[1], name="Tumour volume")
    save(document, tmp_path / "g.cvp")
    assert [g.name for g in load(tmp_path / "g.cvp").graphs] == ["", "Tumour volume"]


def test_version_10_graphs_keep_their_default_names(tmp_path: Path) -> None:
    """Format 11 stores a graph's own name; older graphs have none."""
    path = tmp_path / "v10.cvp"
    save(_graph_document(), path)

    def to_v10(data: dict[str, Any]) -> None:
        data["schema_version"] = 10
        for graph in data["document"]["graphs"]:
            del graph["name"]

    _rewrite(path, to_v10)
    assert [g.name for g in load(path).graphs] == ["", ""]


def test_version_11_graphs_keep_their_legends_outside(tmp_path: Path) -> None:
    """Format 12 stores where the legend goes; older graphs have it outside the plot."""
    path = tmp_path / "v11.cvp"
    document = _graph_document()
    document.graphs[0] = dataclasses.replace(
        document.graphs[0], legend_position=LegendPosition.INSIDE
    )
    save(document, path)
    assert load(path).graphs[0].legend_position is LegendPosition.INSIDE

    def to_v11(data: dict[str, Any]) -> None:
        data["schema_version"] = 11
        for graph in data["document"]["graphs"]:
            del graph["legend_position"]

    _rewrite(path, to_v11)
    assert {g.legend_position for g in load(path).graphs} == {LegendPosition.OUTSIDE}


def test_version_12_graphs_have_plain_titles_and_auto_text(tmp_path: Path) -> None:
    """Format 13 stores formatted parts of the titles and a style for each kind of text;
    older graphs have plain titles and every size on Auto."""
    from curvis.charts.richtext import Script, TextSpan
    from curvis.charts.spec import TextStyle, TextStyles

    path = tmp_path / "v12.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    document.graphs[0] = dataclasses.replace(
        graph,
        title="IC50",
        title_spans=(TextSpan(2, 4, script=Script.SUB),),
        x_axis=dataclasses.replace(
            graph.x_axis, title="E. coli", title_spans=(TextSpan(0, 7, italic=True),)
        ),
        text_styles=TextStyles(tick_labels=TextStyle(8.0, bold=True)),
    )
    save(document, path)
    assert load(path).graphs[0] == document.graphs[0]

    def to_v12(data: dict[str, Any]) -> None:
        data["schema_version"] = 12
        for graph in data["document"]["graphs"]:
            del graph["title_spans"], graph["text_styles"]
            for key in ("x_axis", "y_axis"):
                del graph[key]["title_spans"]

    _rewrite(path, to_v12)
    loaded = load(path).graphs
    assert all(g.title_spans == () and g.text_styles == TextStyles() for g in loaded)
    assert all(g.x_axis.title_spans == () == g.y_axis.title_spans for g in loaded)


def test_version_17_graphs_have_auto_axis_lines(tmp_path: Path) -> None:
    """Format 18 stores the axis line width and tick length of each graph; older graphs
    have Auto for both."""
    path = tmp_path / "v17.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    document.graphs[0] = dataclasses.replace(graph, axis_width=2.0, tick_length=0.0)
    save(document, path)
    assert load(path).graphs[0] == document.graphs[0]

    def to_v17(data: dict[str, Any]) -> None:
        data["schema_version"] = 17
        for graph in data["document"]["graphs"]:
            del graph["axis_width"], graph["tick_length"]

    _rewrite(path, to_v17)
    for loaded in load(path).graphs:
        assert (loaded.axis_width, loaded.tick_length) == (None, None)


def test_version_16_axes_have_no_break(tmp_path: Path) -> None:
    """Format 17 stores the break of each axis; older axes have none."""
    path = tmp_path / "v16.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    y = dataclasses.replace(graph.y_axis, break_from=20.0, break_to=40.0, break_share=0.3)
    document.graphs[0] = dataclasses.replace(graph, y_axis=y)
    save(document, path)
    assert load(path).graphs[0] == document.graphs[0]

    def to_v16(data: dict[str, Any]) -> None:
        data["schema_version"] = 16
        for graph in data["document"]["graphs"]:
            for key in ("x_axis", "y_axis"):
                for name in ("break_from", "break_to", "break_share"):
                    del graph[key][name]

    _rewrite(path, to_v16)
    for loaded in load(path).graphs:
        for axis in (loaded.x_axis, loaded.y_axis):
            assert not axis.has_break and axis.break_share is None


def test_version_15_graphs_have_no_gridlines_and_an_open_frame(tmp_path: Path) -> None:
    """Format 16 stores the gridlines and reversal of each axis and the frame and tick
    direction of each graph; older graphs have none, not reversed, open and out."""
    from curvis.charts.spec import Frame, Gridlines, TickDirection

    path = tmp_path / "v15.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    document.graphs[0] = dataclasses.replace(
        graph,
        x_axis=dataclasses.replace(graph.x_axis, gridlines=Gridlines.MAJOR, reversed=True),
        frame=Frame.BOX,
        tick_direction=TickDirection.ACROSS,
    )
    save(document, path)
    assert load(path).graphs[0] == document.graphs[0]

    def to_v15(data: dict[str, Any]) -> None:
        data["schema_version"] = 15
        for graph in data["document"]["graphs"]:
            del graph["frame"], graph["tick_direction"]
            for key in ("x_axis", "y_axis"):
                del graph[key]["gridlines"], graph[key]["reversed"]

    _rewrite(path, to_v15)
    for loaded in load(path).graphs:
        assert (loaded.frame, loaded.tick_direction) == (Frame.OPEN, TickDirection.OUT)
        for axis in (loaded.x_axis, loaded.y_axis):
            assert axis.gridlines is Gridlines.NONE and not axis.reversed


def test_version_13_axes_have_auto_ticks_and_numbers(tmp_path: Path) -> None:
    """Format 14 stores the tick and number options of each axis; older axes have every
    option on Auto, and no separator, prefix or suffix."""
    from curvis.charts.spec import AxisSpec, NumberFormat, Separator

    path = tmp_path / "v13.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    document.graphs[0] = dataclasses.replace(
        graph,
        y_axis=dataclasses.replace(
            graph.y_axis,
            major_step=25.0,
            minor_ticks=4,
            number_format=NumberFormat.DECIMALS,
            decimals=1,
            separator=Separator.THIN_SPACE,
            prefix="$",
            suffix=" %",
        ),
    )
    save(document, path)
    assert load(path).graphs[0] == document.graphs[0]

    keys = ("major_step", "minor_ticks", "number_format", "decimals", "separator")

    def to_v13(data: dict[str, Any]) -> None:
        data["schema_version"] = 13
        for graph in data["document"]["graphs"]:
            for axis in ("x_axis", "y_axis"):
                for key in (*keys, "prefix", "suffix"):
                    del graph[axis][key]

    _rewrite(path, to_v13)
    auto = AxisSpec()
    for loaded in load(path).graphs:
        for axis in (loaded.x_axis, loaded.y_axis):
            assert all(getattr(axis, k) == getattr(auto, k) for k in (*keys, "prefix", "suffix"))


def test_version_7_graphs_draw_no_analysis(tmp_path: Path) -> None:
    """Format 8 lets an interaction graph name the two-way ANOVA it draws."""
    path = tmp_path / "v7.cvp"
    save(_graph_document(), path)

    def to_v7(data: dict[str, Any]) -> None:
        data["schema_version"] = 7
        for graph in data["document"]["graphs"]:
            del graph["analysis_id"]

    _rewrite(path, to_v7)
    assert [g.analysis_id for g in load(path).graphs] == [None, None]


def test_interaction_graphs_round_trip(tmp_path: Path) -> None:
    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily
    from tests.unit.charts_tables import two_way_analysis, two_way_table

    table = two_way_table()
    analysis = two_way_analysis(table)
    graph = default_spec(table, ChartFamily.INTERACTION, [analysis])
    path = tmp_path / "interaction.cvp"
    save(Document(tables=[table], analyses=[analysis], graphs=[graph]), path)
    loaded = load(path)
    assert loaded.graphs == [graph]
    assert loaded.graphs[0].analysis_id == analysis.id


def test_format_8_graphs_draw_survival_bands(tmp_path: Path) -> None:
    path = tmp_path / "v8.cvp"
    save(_graph_document(), path)

    def to_v8(data: dict[str, Any]) -> None:
        data["schema_version"] = 8
        for graph in data["document"]["graphs"]:
            del graph["show_bands"]

    _rewrite(path, to_v8)
    assert [g.show_bands for g in load(path).graphs] == [True, True]


def test_survival_graphs_round_trip(tmp_path: Path) -> None:
    from dataclasses import replace

    from curvis.charts.builder import default_spec
    from curvis.charts.spec import ChartFamily

    table = Table(
        "S",
        [
            Column.new("Days", ColumnRole.TIME, [1, 2, 3], unit="d"),
            Column.new("A", ColumnRole.EVENT, [1, 0, 1]),
        ],
    )
    graph = replace(default_spec(table, ChartFamily.SURVIVAL), show_bands=False)
    path = tmp_path / "survival.cvp"
    save(Document(tables=[table], graphs=[graph]), path)
    assert load(path).graphs == [graph]


def test_format_9_graphs_keep_their_colors_and_font(tmp_path: Path) -> None:
    """Format 9 named a colour scheme; format 10 keeps a copy of its colours."""
    from curvis.charts.colors import CURVIS
    from curvis.charts.fonts import DEFAULT_FONT
    from curvis.charts.spec import Grouping, HistogramBins

    path = tmp_path / "v9.cvp"
    save(_graph_document(), path)

    def to_v9(data: dict[str, Any]) -> None:
        data["schema_version"] = 9
        for graph in data["document"]["graphs"]:
            for key in ("palette", "font", "grouping", "show_points", "violin_trim", "bins"):
                del graph[key]
            graph["color_scheme"] = "curvis"

    _rewrite(path, to_v9)
    for graph in load(path).graphs:
        assert graph.palette == CURVIS and graph.font == DEFAULT_FONT
        assert graph.grouping is Grouping.NONE and not graph.show_points
        assert graph.violin_trim and graph.bins == HistogramBins()


def test_graph_style_round_trips(tmp_path: Path) -> None:
    from dataclasses import replace

    from curvis.charts.colors import ColorScheme
    from curvis.charts.spec import BinMode, Grouping, HistogramBins

    document = _graph_document()
    mine = ColorScheme("custom", "Lab", "#fafafa", "#101010", ("#123456", "#abcdef"))
    styled = replace(
        document.graphs[0],
        palette=mine,
        font="liberation_serif",
        grouping=Grouping.BY_CATEGORY,
        show_points=True,
        violin_trim=False,
        bins=HistogramBins(BinMode.WIDTH, 7, 0.25, -1.5),
    )
    document.graphs[0] = styled
    path = tmp_path / "styled.cvp"
    save(document, path)
    assert load(path).graphs[0] == styled


# --- full names (step 3.6): no format change -----------------------------------------------


def _categorised(tmp_path: Path, outside_name: str) -> Path:
    """A project with "Control" in category Male and a column ``outside_name`` outside it,
    written as an older Curvis would (the name is set in project.json)."""
    male = CategoryGroup("Male", id="male")
    table = Table(
        "T",
        [
            Column.new("Control", "Y", [1, 2], id="mc", category_id="male"),
            Column.new("other", "Y", [3, 4], id="o"),
        ],
        category_groups=[male],
    )
    save(Document(tables=[table]), tmp_path / "good.cvp")
    with zipfile.ZipFile(tmp_path / "good.cvp") as zf:
        members: dict[str, bytes | str] = {name: zf.read(name) for name in zf.namelist()}
    path = tmp_path / "old.cvp"
    write_zip(path, edit_json(members, _set(("document", "tables", 0, "columns", 1, "name"),
                                            outside_name)))  # fmt: skip
    return path


def test_same_short_name_in_two_categories_round_trips(tmp_path: Path) -> None:
    table = Table(
        "T",
        [
            Column.new("Control", "Y", [1, 2], category_id="m"),
            Column.new("Control", "Y", [3, 4], category_id="f"),
        ],
        category_groups=[CategoryGroup("Male", id="m"), CategoryGroup("Female", id="f")],
    )
    path = tmp_path / "p.cvp"
    save(Document(tables=[table]), path)
    loaded = load(path)
    assert loaded.tables == [table]
    with zipfile.ZipFile(path) as zf:
        assert json.loads(zf.read("project.json"))["schema_version"] == SCHEMA_VERSION


def test_an_older_project_with_clashing_full_names_opens(tmp_path: Path) -> None:
    from curvis.core import fix_name_clashes

    doc = load(_categorised(tmp_path, "Male: Control"))
    (table,) = doc.tables
    assert [c.name for c in table.columns] == ["Control", "Male: Control"]
    notes = fix_name_clashes(doc)
    assert len(notes) == 1
    assert table.column("o").name == "Male: Control (2)"
    assert not doc.undo_stack.is_clean
    table.check()
    doc.undo()
    assert table.column("o").name == "Male: Control"


def test_equal_plain_names_are_still_damage(tmp_path: Path) -> None:
    table = Table("T", [Column.new("A", "Y", [1]), Column.new("B", "Y", [2])])
    save(Document(tables=[table]), tmp_path / "two.cvp")
    with zipfile.ZipFile(tmp_path / "two.cvp") as zf:
        members: dict[str, bytes | str] = {name: zf.read(name) for name in zf.namelist()}
    path = tmp_path / "bad.cvp"
    write_zip(path, edit_json(members, _set(("document", "tables", 0, "columns", 1, "name"), "a")))
    with pytest.raises(CorruptProjectError, match="already a column called"):
        load(path)


def test_version_18_series_show_error_bars_as_bars(tmp_path: Path) -> None:
    """Format 19 stores how each series shows its error bars and the band's opacity;
    older series draw bars, with Auto opacity."""
    from curvis.charts.spec import ErrorDisplay

    path = tmp_path / "v18.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    banded = dataclasses.replace(
        graph.series[0],
        error_style=dataclasses.replace(
            graph.series[0].error_style, show_as=ErrorDisplay.BAND, opacity=0.3
        ),
    )
    document.graphs[0] = dataclasses.replace(graph, series=(banded, *graph.series[1:]))
    save(document, path)
    assert load(path).graphs[0] == document.graphs[0]

    def to_v18(data: dict[str, Any]) -> None:
        data["schema_version"] = 18
        for graph in data["document"]["graphs"]:
            for series in graph["series"]:
                del series["error_style"]["show_as"], series["error_style"]["opacity"]

    _rewrite(path, to_v18)
    for loaded in load(path).graphs:
        for series in loaded.series:
            assert series.error_style.show_as is ErrorDisplay.BARS
            assert series.error_style.opacity is None


def test_version_19_series_have_no_fill(tmp_path: Path) -> None:
    """Format 20 stores each series' fill to a baseline; older series have none."""
    from curvis.charts.spec import AreaFill

    path = tmp_path / "v19.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    filled = dataclasses.replace(
        graph.series[0], fill=AreaFill(True, 1.5, "#112233", "#445566", 0.3, 0.6)
    )
    document.graphs[0] = dataclasses.replace(graph, series=(filled, *graph.series[1:]))
    save(document, path)
    assert load(path).graphs[0] == document.graphs[0]

    def to_v19(data: dict[str, Any]) -> None:
        data["schema_version"] = 19
        for graph in data["document"]["graphs"]:
            for series in graph["series"]:
                del series["fill"]

    _rewrite(path, to_v19)
    for loaded in load(path).graphs:
        for series in loaded.series:
            assert series.fill == AreaFill()


def test_saved_styles_round_trip_and_version_20_has_none(tmp_path: Path) -> None:
    """Format 21 stores the project's saved styles (Match style); older projects have
    none and open unchanged."""
    from curvis.charts.style import SavedStyle, extract_style

    path = tmp_path / "v20.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    document.styles = [SavedStyle("Lab figures", extract_style(graph, {}))]
    save(document, path)
    loaded = load(path)
    assert loaded.styles == document.styles
    assert loaded.graphs == document.graphs

    def to_v20(data: dict[str, Any]) -> None:
        data["schema_version"] = 20
        del data["document"]["styles"]

    _rewrite(path, to_v20)
    old = load(path)
    assert old.styles == []
    assert old.graphs == document.graphs


def test_a_damaged_style_is_refused(tmp_path: Path) -> None:
    from curvis.charts.style import SavedStyle, extract_style

    path = tmp_path / "bad.cvp"
    document = _graph_document()
    document.styles = [SavedStyle("Lab", extract_style(document.graphs[0], {}))]
    save(document, path)

    def damage(data: dict[str, Any]) -> None:
        data["document"]["styles"][0]["style"]["text_size"] = "big"

    _rewrite(path, damage)
    with pytest.raises(CorruptProjectError, match="style 1"):
        load(path)


def test_saved_equations_round_trip_and_version_22_has_none(tmp_path: Path) -> None:
    """Format 23 stores the project's saved equations (user-defined fits); older
    projects have none and open unchanged."""
    import math

    from curvis.analysis.fit.user import ParameterSetting, Rule, UserEquation

    path = tmp_path / "v22.cvp"
    document = _graph_document()
    document.equations = [
        UserEquation(
            "Decay",
            "Y = Plateau + (Y0 - Plateau)*e^(-K*X)",
            (
                ParameterSetting("Y0", rule=Rule.Y_MAX, factor=1.1),
                ParameterSetting("Plateau", "Baseline", value=10.0, lower=0.0),
                ParameterSetting("K", fixed=0.3, upper=math.inf),
            ),
        )
    ]
    save(document, path)
    loaded = load(path)
    assert loaded.equations == document.equations
    assert loaded.graphs == document.graphs

    def to_v22(data: dict[str, Any]) -> None:
        data["schema_version"] = 22
        del data["document"]["equations"]

    _rewrite(path, to_v22)
    old = load(path)
    assert old.equations == []
    assert old.graphs == document.graphs


def test_a_damaged_equation_is_refused(tmp_path: Path) -> None:
    from curvis.analysis.fit.user import UserEquation

    path = tmp_path / "bad.cvp"
    document = _graph_document()
    document.equations = [UserEquation("Line", "Y = a + b*X")]
    save(document, path)

    def damage(data: dict[str, Any]) -> None:
        data["document"]["equations"][0]["parameters"] = [{"name": "a", "rule": "middle"}]

    _rewrite(path, damage)
    with pytest.raises(CorruptProjectError, match="equation 1"):
        load(path)


def test_shared_parameters_round_trip_and_version_23_has_none(tmp_path: Path) -> None:
    """Format 24 stores a curve fit's shared parameters and comparison; a format-23 fit
    opens with nothing shared and no comparison."""
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.analyses import DecayParams

    path = tmp_path / "v23.cvp"
    document = _graph_document()
    table = document.tables[0]
    params = DecayParams(shared="plateau", compare="k", compare_method="aicc")
    analysis = Analysis("exp_decay", table.id, (), params)
    document.analyses.append(analysis)
    save(document, path)
    assert load(path).analyses[-1].params == params

    def to_v23(data: dict[str, Any]) -> None:
        data["schema_version"] = 23
        for a in data["document"]["analyses"]:
            for key in ("shared", "compare", "compare_method"):
                a["params"].pop(key, None)

    _rewrite(path, to_v23)
    assert load(path).analyses[-1].params == DecayParams()


def test_weighting_round_trips_and_version_24_is_unweighted(tmp_path: Path) -> None:
    """Format 25 stores a curve fit's weighting, row means and diagnostics; a format-24
    fit opens unweighted, every replicate a point, with no diagnostics."""
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.analyses import DecayParams

    path = tmp_path / "v24.cvp"
    document = _graph_document()
    table = document.tables[0]
    params = DecayParams(
        weighting="1/y2", means=True, runs_test=True, replicates_test=True,
        residual_normality=True,
    )  # fmt: skip
    document.analyses.append(Analysis("exp_decay", table.id, (), params))
    save(document, path)
    assert load(path).analyses[-1].params == params

    def to_v24(data: dict[str, Any]) -> None:
        data["schema_version"] = 24
        for a in data["document"]["analyses"]:
            for key in ("weighting", "means", "runs_test", "replicates_test",
                        "residual_normality"):  # fmt: skip
                a["params"].pop(key, None)

    _rewrite(path, to_v24)
    assert load(path).analyses[-1].params == DecayParams()


def test_interpolation_round_trips_and_version_25_has_none(tmp_path: Path) -> None:
    """Format 26 stores a curve fit's interpolation options; a format-25 fit opens with
    interpolation off."""
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.analyses import FivePLParams, Hill4Params

    path = tmp_path / "v25.cvp"
    document = _graph_document()
    table = document.tables[0]
    on = Hill4Params(interpolate=True, interpolation_ci=False, extrapolate=True)
    document.analyses.append(Analysis("five_pl", table.id, (), FivePLParams(interpolate=True)))
    document.analyses.append(Analysis("hill_4pl", table.id, (), on))
    save(document, path)
    loaded = load(path).analyses
    assert loaded[-2].params == FivePLParams(interpolate=True)
    assert loaded[-1].params == on

    def to_v25(data: dict[str, Any]) -> None:
        data["schema_version"] = 25
        analyses = data["document"]["analyses"]
        del analyses[-2]  # format 25 has no 5PL
        for a in analyses:
            for key in ("interpolate", "interpolation_ci", "extrapolate"):
                a["params"].pop(key, None)

    _rewrite(path, to_v25)
    assert load(path).analyses[-1].params == Hill4Params()


def test_intervals_round_trip_and_version_26_fits_stay_symmetric(tmp_path: Path) -> None:
    """Format 27 stores how a curve fit makes its confidence intervals; the fits of an
    older file keep the symmetric ones they had, and other analyses are left alone."""
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.analyses import FivePLParams, Hill4Params, LinearParams
    from curvis.analysis.fit.model_analyses import CompetitiveParams

    path = tmp_path / "v26.cvp"
    document = _graph_document()
    table = document.tables[0]
    binding = CompetitiveParams(radioligand="2", radioligand_kd="0.5", fixed="Bottom = 0")
    saved = [
        Analysis("competitive_binding", table.id, (), binding),
        Analysis("linear_regression", table.id, (), LinearParams()),
        Analysis("five_pl", table.id, (), FivePLParams(intervals="symmetric")),
        Analysis("hill_4pl", table.id, (), Hill4Params()),
    ]
    document.analyses.extend(saved)
    save(document, path)
    assert [a.params for a in load(path).analyses[-4:]] == [a.params for a in saved]
    assert Hill4Params().intervals == "profile"

    def to_v26(data: dict[str, Any]) -> None:
        data["schema_version"] = 26
        analyses = data["document"]["analyses"]
        del analyses[-4]  # format 26 has no competitive binding
        for a in analyses:
            a["params"].pop("intervals", None)

    _rewrite(path, to_v26)
    assert [a.params for a in load(path).analyses[-3:]] == [
        LinearParams(),
        FivePLParams(intervals="symmetric"),
        Hill4Params(intervals="symmetric"),
    ]


def test_layouts_round_trip_and_version_33_has_none(tmp_path: Path) -> None:
    """Format 34 stores layouts; older projects have none and open unchanged."""
    from curvis.charts.layout import LayoutSpec, LetterStyle, Panel
    from curvis.charts.spec import Anchor, Annotation, AnnotationKind, TextStyle

    path = tmp_path / "v33.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    document.layouts = [
        LayoutSpec(
            "Figure 1",
            width=85.0,
            height=97.5,
            panels=(
                Panel(graph.id, 0.0, 1.25, 80.0, 40.0),
                Panel(graph.id, 0.0, 45.0, 80.0, 40.0, lettered=False),
            ),
            letter_style=LetterStyle.PARENTHESES,
            letter_text=TextStyle(9.0, italic=True),
            font="liberation_sans",
            text_size=7.0,
            annotations=(
                Annotation(AnnotationKind.TEXT, 0.1, 0.2, anchor=Anchor.PAGE, text="n = 3"),
                Annotation(AnnotationKind.ARROW, 0.1, 0.2, 0.5, 0.5, anchor=Anchor.PAGE),
            ),
        ),
        LayoutSpec("Empty"),
    ]
    save(document, path)
    assert load(path).layouts == document.layouts

    def to_v33(data: dict[str, Any]) -> None:
        data["schema_version"] = 33
        del data["document"]["layouts"]

    _rewrite(path, to_v33)
    old = load(path)
    assert old.layouts == []
    assert old.graphs == document.graphs


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda x: x["panels"][0].update(graph_id="gone"), "graph that does not exist"),
        (lambda x: x["panels"][0].update(width="wide"), "panel width"),
        (lambda x: x.update(height=0), "a page is"),
        (lambda x: x.pop("panels"), "panels must be a list"),
    ],
)
def test_a_damaged_layout_is_refused(tmp_path: Path, change: Any, message: str) -> None:
    from curvis.charts.layout import LayoutSpec, Panel

    path = tmp_path / "bad.cvp"
    document = _graph_document()
    document.layouts = [LayoutSpec("F", panels=(Panel(document.graphs[0].id, 0, 0, 80, 60),))]
    save(document, path)
    _rewrite(path, lambda data: change(data["document"]["layouts"][0]))
    with pytest.raises(CorruptProjectError, match=f"layout 1.*{message}"):
        load(path)


def test_images_round_trip_unchanged_and_version_34_has_none(tmp_path: Path) -> None:
    """Format 35 stores images as the files they were, and the part a panel shows."""
    from curvis.charts.images import Crop, ImageFormat, ProjectImage
    from curvis.charts.layout import LayoutSpec, Panel

    path = tmp_path / "v34.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    file = bytes(range(256)) * 3
    image = ProjectImage("Gel 1", ImageFormat.TIFF, 640.0, 480.0, file)
    scheme = ProjectImage("Scheme", ImageFormat.SVG, 12.5, 7.25, b"<svg/>")
    document.images = [image, scheme]
    crop = Crop(0.1, 0.25, 0.9, 1.0)
    panels = (
        Panel(graph.id, 0, 0, 80, 40),
        Panel("", 0, 50, 60, 4.5, image_id=image.id, crop=crop),
    )
    document.layouts = [LayoutSpec("Figure 1", panels=panels)]
    save(document, path)
    loaded = load(path)
    assert loaded.images == document.images and loaded.layouts == document.layouts
    with zipfile.ZipFile(path) as zf:
        assert zf.read("images/0.tiff") == file

    def without_file(data: dict[str, Any]) -> None:
        data["document"]["images"][0]["file"] = "images/9.tiff"

    def without_image(data: dict[str, Any]) -> None:
        del data["document"]["images"][0]

    for change, message in (
        (without_file, "the file of image 1"),
        (without_image, "an image that does not exist"),
    ):
        damaged = tmp_path / "damaged.cvp"
        save(document, damaged)
        _rewrite(damaged, change)
        with pytest.raises(CorruptProjectError, match=message):
            load(damaged)

    document.images = []
    document.layouts = [dataclasses.replace(document.layouts[0], panels=panels[:1])]
    save(document, path)

    def to_v34(data: dict[str, Any]) -> None:
        data["schema_version"] = 34
        del data["document"]["images"]
        for panel in data["document"]["layouts"][0]["panels"]:
            del panel["image_id"], panel["crop"]

    _rewrite(path, to_v34)
    old = load(path)
    assert old.images == [] and old.layouts == document.layouts


def test_other_projects_round_trip_and_version_35_has_none(tmp_path: Path) -> None:
    """Format 36 stores the projects that graphs were copied from, with the copied tables."""
    from curvis.core import LinkedProject

    path = tmp_path / "v35.cvp"
    document = _graph_document()
    graph = document.graphs[0]
    copied = dataclasses.replace(document.tables[0], id="copied")
    project = LinkedProject(
        "Kinetics",
        "/data/Kinetics.cvp",
        (1_700_000_000_123_456_789, 4_096),
        (copied,),
        {"fit": {"k_on": 1.2e6}},
        {document.tables[0].id: "copied", graph.id: "copy"},
    )
    document.linked = [project]
    document.graphs.append(dataclasses.replace(graph, id="copy", table_id="copied"))
    save(document, path)
    loaded = load(path)
    [again] = loaded.linked
    for field in ("id", "name", "path", "stamp", "constants", "ids"):
        assert getattr(again, field) == getattr(project, field)
    np.testing.assert_array_equal(again.tables[0].columns[0].values, copied.columns[0].values)
    assert loaded.graphs == document.graphs
    assert [t.id for t in loaded.tables] == [t.id for t in document.tables]

    def damage(key: str, value: Any) -> Any:
        return lambda data: data["document"]["linked"][0].update({key: value})

    for change, message in (
        (damage("stamp", [1]), "other project 1 stamp"),
        (damage("constants", {"fit": {"k_on": "x"}}), "constant 'k_on' is not a number"),
        (damage("tables", []), "graph 3"),
    ):
        damaged = tmp_path / "damaged.cvp"
        save(document, damaged)
        _rewrite(damaged, change)
        with pytest.raises(CorruptProjectError, match=message):
            load(damaged)

    document.linked = []
    del document.graphs[-1]
    save(document, path)

    def to_v35(data: dict[str, Any]) -> None:
        data["schema_version"] = 35
        del data["document"]["linked"]

    _rewrite(path, to_v35)
    old = load(path)
    assert old.linked == [] and old.graphs == document.graphs


def test_moved_letters_round_trip_and_version_36_has_none(tmp_path: Path) -> None:
    """Format 37 stores how far the letter of a panel was moved from its corner."""
    from curvis.charts.layout import LayoutSpec, Panel

    path = tmp_path / "v36.cvp"
    document = _graph_document()
    panel = Panel(document.graphs[0].id, 10.0, 5.0, 80.0, 40.0, letter_x=-4.5, letter_y=2.25)
    document.layouts = [LayoutSpec("Figure 1", panels=(panel,))]
    save(document, path)
    assert load(path).layouts == document.layouts

    def far(data: dict[str, Any]) -> None:
        data["document"]["layouts"][0]["panels"][0]["letter_x"] = 1e9

    damaged = tmp_path / "damaged.cvp"
    save(document, damaged)
    _rewrite(damaged, far)
    with pytest.raises(CorruptProjectError, match="too far from its panel"):
        load(damaged)

    def to_v36(data: dict[str, Any]) -> None:
        data["schema_version"] = 36
        for key in ("letter_x", "letter_y"):
            del data["document"]["layouts"][0]["panels"][0][key]

    _rewrite(path, to_v36)
    [layout] = load(path).layouts
    assert layout.panels == (dataclasses.replace(panel, letter_x=0.0, letter_y=0.0),)


def test_lined_up_plots_round_trip_and_version_39_has_none(tmp_path: Path) -> None:
    """Format 40 stores whether the plots of a layout line up. Older layouts look as they did."""
    from curvis.charts.layout import LayoutSpec, Panel

    path = tmp_path / "v39.cvp"
    document = _graph_document()
    graph_id = document.graphs[0].id
    panels = (
        Panel(graph_id, 10.0, 5.0, 80.0, 40.0, line_up=False),
        Panel(graph_id, 95.0, 5.0, 80.0, 40.0),
    )
    document.layouts = [LayoutSpec("Figure 1", panels=panels), LayoutSpec("F 2", line_up=False)]
    save(document, path)
    assert load(path).layouts == document.layouts

    def to_v39(data: dict[str, Any]) -> None:
        data["schema_version"] = 39
        for layout in data["document"]["layouts"]:
            del layout["line_up"]
            for panel in layout["panels"]:
                del panel["line_up"]

    _rewrite(path, to_v39)
    first, second = load(path).layouts
    assert not first.line_up and not second.line_up
    # Switched on, it lines up all of them.
    assert first.panels == tuple(dataclasses.replace(p, line_up=True) for p in panels)
