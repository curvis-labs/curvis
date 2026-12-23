"""Tests for the benchmark regression gate (tests/bench/compare.py)."""

import json
from pathlib import Path

import pytest

from tests.bench import compare

CAL = compare.CALIBRATION


def write_run(path: Path, mins: dict[str, float]) -> Path:
    """A minimal pytest-benchmark JSON file."""
    benchmarks = [
        {"name": n.split("::")[-1], "fullname": n, "stats": {"min": v, "median": v * 1.1}}
        for n, v in mins.items()
    ]
    path.write_text(json.dumps({"machine_info": {}, "benchmarks": benchmarks}))
    return path


def statuses(rows: list[compare.Row]) -> dict[str, str]:
    return {r.name: r.status for r in rows}


def test_within_threshold_passes() -> None:
    scale, rows = compare.compare({CAL: 1.0, "a": 1.0}, {CAL: 1.0, "a": 1.14})
    assert scale == 1.0
    assert statuses(rows) == {"a": "ok"}
    assert compare.failed(rows) == []


def test_more_than_15_percent_slower_fails() -> None:
    _, rows = compare.compare({CAL: 1.0, "a": 1.0, "b": 1.0}, {CAL: 1.0, "a": 1.16, "b": 0.5})
    assert statuses(rows) == {"a": "slower", "b": "ok"}
    assert [r.name for r in compare.failed(rows)] == ["a"]


def test_timings_are_scaled_by_the_calibration() -> None:
    baseline = {CAL: 1.0, "a": 1.0}
    slow_machine = {CAL: 2.0, "a": 2.2}  # 10% slower once machine speed is taken out
    scale, rows = compare.compare(baseline, slow_machine, normalize=True)
    assert scale == 2.0
    assert rows[0].ratio == pytest.approx(1.1)
    assert compare.failed(rows) == []
    _, raw = compare.compare(baseline, slow_machine)  # not scaled by default
    assert statuses(raw) == {"a": "slower"}


def test_missing_benchmark_fails_and_new_one_is_reported() -> None:
    _, rows = compare.compare({CAL: 1.0, "gone": 1.0}, {CAL: 1.0, "new": 1.0})
    assert statuses(rows) == {"gone": "missing", "new": "new"}
    assert [r.name for r in compare.failed(rows)] == ["gone"]


def test_custom_threshold() -> None:
    _, rows = compare.compare({"a": 1.0}, {"a": 1.25}, threshold=0.3)
    assert compare.failed(rows) == []


def write_runs(folder: Path, name: str, times: list[float]) -> list[str]:
    """One file per run of a single benchmark, as command-line arguments."""
    return [
        str(write_run(folder / f"{name}-{i}.json", {"t::a": t})) for i, t in enumerate(times, 1)
    ]


def test_load_takes_the_median_over_runs(tmp_path: Path) -> None:
    one = write_run(tmp_path / "1.json", {"a": 3.0, "b": 1.0})
    two = write_run(tmp_path / "2.json", {"a": 2.0, "b": 4.0})
    three = write_run(tmp_path / "3.json", {"a": 9.0, "b": 2.0})
    assert compare.load(one, two, three) == {"a": 3.0, "b": 2.0}
    assert compare.load(one, two) == {"a": 2.5, "b": 2.5}


# Minimum times in ms from CI runs in which the code measured had not changed: one
# unusually fast run of the base commit made this commit look 22% and 36% slower.
FALSE_FAILURES = {
    "test_read_100k_row_csv": (
        [169.99, 166.31, 134.12, 168.77, 165.14, 165.96],
        [165.76, 164.14, 166.48, 166.23, 166.68, 170.79],
    ),
    "test_100_light_job_round_trips": (
        [2.783, 2.799, 2.087, 2.949, 3.450, 2.901],
        [2.839, 2.828, 2.888, 3.237, 5.073, 2.849],
    ),
}


@pytest.mark.parametrize("runs", [3, 6])
@pytest.mark.parametrize("name", FALSE_FAILURES)
def test_one_unusually_fast_base_run_does_not_fail(tmp_path: Path, name: str, runs: int) -> None:
    base, head = FALSE_FAILURES[name]
    args = write_runs(tmp_path, "head", head[:runs])
    args += ["--baseline-runs", *write_runs(tmp_path, "base", base[:runs])]
    assert compare.main(args) == 0


@pytest.mark.parametrize("runs", [3, 6])
@pytest.mark.parametrize("name", FALSE_FAILURES)
def test_a_real_slowdown_still_fails_on_noisy_runs(tmp_path: Path, name: str, runs: int) -> None:
    base, head = FALSE_FAILURES[name]
    args = write_runs(tmp_path, "head", [t * 1.2 for t in head[:runs]])
    args += ["--baseline-runs", *write_runs(tmp_path, "base", base[:runs])]
    assert compare.main(args) == 1


def test_one_unusually_fast_run_does_not_hide_a_slowdown(tmp_path: Path) -> None:
    args = write_runs(tmp_path, "head", [1.3, 1.0, 1.3])
    args += ["--baseline-runs", *write_runs(tmp_path, "base", [1.0, 1.0, 1.0])]
    assert compare.main(args) == 1


def test_main_check_update_and_exit_codes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = tmp_path / "baseline.json"
    first = write_run(tmp_path / "1.json", {CAL: 0.01, "t::a": 0.002})
    second = write_run(tmp_path / "2.json", {CAL: 0.01, "t::a": 0.001})
    assert compare.main([str(first), str(second), "--update", "--baseline", str(baseline)]) == 0
    stored = json.loads(baseline.read_text())
    assert stored["runs"] == 2
    assert compare.load(baseline) == {CAL: 0.01, "t::a": 0.0015}

    same = write_run(tmp_path / "3.json", {CAL: 0.01, "t::a": 0.0016})
    assert compare.main([str(same), "--baseline", str(baseline)]) == 0
    assert "No benchmark is slower" in capsys.readouterr().out

    slower = write_run(tmp_path / "4.json", {CAL: 0.01, "t::a": 0.00195})
    assert compare.main([str(slower), "--baseline", str(baseline)]) == 1
    out = capsys.readouterr().out
    assert "+30.0%" in out and "slower" in out


def test_stored_baseline_covers_every_benchmark() -> None:
    """The stored record of absolute timings must list every benchmark in tests/bench."""
    names = set(compare.load(compare.BASELINE))
    bench_dir = Path(compare.__file__).parent
    for path in sorted(bench_dir.glob("test_*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("def test_"):
                test = line.removeprefix("def ").split("(")[0]
                assert f"tests/bench/{path.name}::{test}" in names, f"{test} not in baseline"


def test_main_with_base_commit_runs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The CI gate: this commit's runs against the base commit's runs, median of each."""
    base = [
        write_run(tmp_path / "base-1.json", {"t::a": 0.0012, "t::b": 0.002}),
        write_run(tmp_path / "base-2.json", {"t::a": 0.0010, "t::b": 0.003}),
        write_run(tmp_path / "base-3.json", {"t::a": 0.0010, "t::b": 0.002}),
    ]
    head = [
        write_run(tmp_path / "head-1.json", {"t::a": 0.0011, "t::b": 0.0021}),
        write_run(tmp_path / "head-2.json", {"t::a": 0.0019, "t::b": 0.0030}),
        write_run(tmp_path / "head-3.json", {"t::a": 0.0010, "t::b": 0.0021}),
    ]
    args = [*map(str, head), "--baseline-runs", *map(str, base)]
    assert compare.main(args) == 0  # a: +10%, b: +5%
    assert "not scaled" in capsys.readouterr().out

    slow = write_run(tmp_path / "head-4.json", {"t::a": 0.0011, "t::b": 0.0024})
    assert compare.main([str(slow), "--baseline-runs", *map(str, base)]) == 1  # b: +20%
