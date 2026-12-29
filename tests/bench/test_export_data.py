"""Benchmarks for the export of tables. Targets for 100,000 rows × 5 columns: CSV < 1 s and
Excel < 5 s (CLAUDE.md, ROADMAP step 11.1).

Each round writes one file with the function the scheduler runs in a worker process. The
library is imported before the rounds start. Random numbers with all their digits are the
slowest to write. Each CSV round writes a new file: replacing one makes some file systems write
it to the disk at once, and the round then times the disk of the runner.
"""

from itertools import count
from pathlib import Path
from typing import Any

import numpy as np

from curvis.data import Column, ColumnRole, Table
from curvis.io.export_data import ExportData, table_head, write_csv_files
from curvis.io.export_excel import write_workbook

CSV_TARGET_S = 1.0
EXCEL_TARGET_S = 5.0
ROWS, COLUMNS = 100_000, 5


def big_table() -> Table:
    values = np.random.default_rng(1).normal(50, 10, (COLUMNS, ROWS))
    return Table("Big", [Column.new(f"Y{i + 1}", ColumnRole.Y, v) for i, v in enumerate(values)])


def test_export_csv(benchmark: Any, tmp_path: Path) -> None:
    table = big_table()
    head, values = table_head(table), tuple(c.values for c in table.columns)
    numbers = count()

    def new_file() -> tuple[tuple[Any, ...], dict[str, Any]]:
        return ((head,), (values,), (str(tmp_path / f"big-{next(numbers)}.csv"),)), {}

    benchmark.pedantic(write_csv_files, setup=new_file, rounds=5, warmup_rounds=1)
    path = tmp_path / "big-0.csv"
    assert path.stat().st_size > ROWS * COLUMNS * 10
    assert benchmark.stats.stats.min < CSV_TARGET_S


def test_export_excel(benchmark: Any, tmp_path: Path) -> None:
    table = big_table()
    values = tuple(c.values for c in table.columns)
    path = tmp_path / "big.xlsx"
    data = ExportData((table_head(table),))
    benchmark.pedantic(write_workbook, args=(data, (values,), str(path)), rounds=3)
    assert path.stat().st_size > ROWS * COLUMNS
    assert benchmark.stats.stats.min < EXCEL_TARGET_S
