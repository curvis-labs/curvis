"""What the document tab does to export the project's tables, results and graphs to an Excel
workbook or CSV files (SPEC.md, Export). The files are written in a worker process; the status
bar says when they are done.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from curvis.data.names import file_name

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog

    from curvis.charts.data import ChartData
    from curvis.charts.spec import ChartSpec
    from curvis.compute.jobs import Job
    from curvis.compute.scheduler import Scheduler
    from curvis.core import Document
    from curvis.data import Table
    from curvis.ui.export_data_dialog import DataExportChoice

MAY_BE_OPEN = "it cannot be replaced. Close it if it is open in Excel, then export again."


class DataExportActions:
    """*Export data* (a mixin: it reads the tab's document and engines)."""

    _data_exports: dict[str, str]
    """What the running exports write, by their node, as the status bar names it."""
    _data_choice: DataExportChoice | None
    """What was chosen in this tab's last export."""

    # provided by DocumentTab
    if TYPE_CHECKING:
        document: Document
        message: Any
        engine: Any
        analysis_engine: Any
        graph_engine: Any
        scheduler: Scheduler | None
        _p_display: Any
        _export_folder: Path | None
        _decimal_comma: Callable[[], bool]

        @property
        def title(self) -> str: ...
        @property
        def current_table(self) -> Table | None: ...
        def _exec_dialog(self, dialog: QDialog) -> int: ...
        def _graph_data(self, spec: ChartSpec) -> ChartData: ...

    def export_data(self) -> bool:
        """Ask what to export and where to, then export it."""
        from curvis.ui.export_data_dialog import DataExportChoice, DataFormat, ExportDataDialog

        start = self._data_choice or DataExportChoice(decimal_comma=self._decimal_comma())
        tables = self.document.tables
        ids = {t.id for t in tables}
        shown = self.current_table or tables[0]
        engine = self.engine
        dialog = ExportDataDialog(
            start,
            shown_table=shown.name,
            n_tables=len(tables),
            n_analyses=sum(a.table_id in ids for a in self.document.analyses),
            n_graphs=sum(g.table_id in ids for g in self.document.graphs),
            sheet_problem=self._sheet_problem(),
            busy=lambda: engine is not None and engine.busy,
            parent=self,  # type: ignore[arg-type]
        )
        if engine is not None:
            engine.recalculator.settled.connect(dialog.refresh)
        try:
            if not self._exec_dialog(dialog):
                return False
            choice = dialog.choice
        finally:
            if engine is not None:
                engine.recalculator.settled.disconnect(dialog.refresh)
            dialog.deleteLater()
        self._data_choice = choice
        if choice.format is DataFormat.EXCEL:
            path = self._ask_data_path(file_name(self.title, "Curvis"), "Excel workbook", ".xlsx")
            return path is not None and self.start_excel_export(path, choice)
        chosen = tables if choice.all_tables else [shown]
        paths = self._ask_csv_paths(chosen)
        return bool(paths) and self.start_csv_export(chosen, paths, choice.decimal_comma)

    def _sheet_problem(self) -> str:
        """Why a table of the project does not fit in an Excel sheet, or ""."""
        from curvis.io.export_data import table_head
        from curvis.io.export_excel import size_problem

        problems = (size_problem(table_head(t)) for t in self.document.tables)
        return next((p for p in problems if p), "")

    # --- writing -------------------------------------------------------------------------

    def start_excel_export(self, path: Path, choice: DataExportChoice) -> bool:
        """Write the parts of the project in ``choice`` to the workbook ``path``."""
        from dataclasses import replace

        from curvis.compute.jobs import Job
        from curvis.io.export_data import gather_export
        from curvis.io.export_excel import write_workbook

        analyses, graphs = self.analysis_engine, self.graph_engine
        data = gather_export(
            self.document,
            tables=choice.tables,
            results=(analyses.results if analyses is not None else {}) if choice.results else None,
            errors=analyses.errors if analyses is not None else None,
            draw=self._graph_data if choice.graphs else None,
            graph_errors=graphs.errors if graphs is not None else None,
        )
        # The values apart: the scheduler finds arrays in tuples, not in dataclasses.
        args = (replace(data, values=()), data.values, str(path), self._p_display)
        return self._write_data([path], Job(write_workbook, args), path.name)

    def start_csv_export(
        self, tables: Sequence[Table], paths: Sequence[Path], decimal_comma: bool = False
    ) -> bool:
        """Write each of ``tables`` to its own file."""
        from curvis.compute.jobs import Job
        from curvis.io.export_data import table_head, write_csv_files

        heads = tuple(table_head(t) for t in tables)
        values = tuple(tuple(c.values for c in t.columns) for t in tables)
        args = (heads, values, tuple(str(p) for p in paths), decimal_comma)
        count = f"{len(paths)} tables to {paths[0].parent.name}"
        what = paths[0].name if len(paths) == 1 else count
        return self._write_data(paths, Job(write_csv_files, args), what)

    def _write_data(self, paths: Sequence[Path], job: Job, what: str) -> bool:
        self._export_folder = paths[0].parent
        if self.scheduler is None:
            try:
                job()
            except (OSError, ValueError) as exc:
                self._data_export_failed(what, str(exc), type(exc).__name__)
                return False
            self.message.emit(f"Exported {what}.")
            return True
        node = f"export-data:{id(self)}:{paths[0]}"
        self._data_exports[node] = what
        self.message.emit(f"Exporting {what}…")
        self.scheduler.submit(node, job, weight="heavy", delay_ms=0)
        return True

    def _on_data_exported(self, node: str) -> bool:
        """Whether ``node`` was an export of data, which is now done."""
        what = self._data_exports.pop(node, None)
        if what is not None:
            self.message.emit(f"Exported {what}.")
        return what is not None

    def _on_data_export_failed(self, node: str, error: object) -> bool:
        what = self._data_exports.pop(node, None)
        if what is not None:
            reason = getattr(error, "message", str(error))
            self._data_export_failed(what, reason, getattr(error, "error_type", ""))
        return what is not None

    def _data_export_failed(self, what: str, reason: str, error_type: str) -> None:
        # Excel on Windows locks the workbook it shows.
        reason = MAY_BE_OPEN if error_type == PermissionError.__name__ else reason
        self.message.emit(f"Could not export {what}: {reason}")

    # --- where to ------------------------------------------------------------------------

    def _ask_data_path(self, name: str, kind: str, suffix: str) -> Path | None:
        """Ask for one file; ``name`` is suggested."""
        from PySide6.QtWidgets import QFileDialog

        start = str((self._export_folder or Path.home()) / f"{name}{suffix}")
        chosen, _filter = QFileDialog.getSaveFileName(
            self,  # type: ignore[arg-type]
            "Export data",
            start,
            f"{kind} (*{suffix})",
        )
        if not chosen:
            return None
        path = Path(chosen)
        if path.suffix.lower() == suffix:
            return path
        path = path.with_name(path.name + suffix)  # not the file the save dialog asked about
        return path if self._confirm_replacing([path]) else None

    def _ask_csv_paths(self, tables: Sequence[Table]) -> list[Path]:
        """Ask for a file for one table, or a folder for several. Empty: cancelled."""
        from PySide6.QtWidgets import QFileDialog

        from curvis.io.export_data import csv_names

        names = csv_names(t.name for t in tables)
        if len(tables) == 1:
            path = self._ask_data_path(names[0].removesuffix(".csv"), "CSV file", ".csv")
            return [path] if path is not None else []
        folder = QFileDialog.getExistingDirectory(
            self,  # type: ignore[arg-type]
            "Export tables to a folder",
            str(self._export_folder or Path.home()),
        )
        if not folder:
            return []
        paths = [Path(folder) / name for name in names]
        return paths if self._confirm_replacing(paths) else []

    def _confirm_replacing(self, paths: Sequence[Path]) -> bool:
        """Ask before files that exist are replaced."""
        existing = [p.name for p in paths if p.exists()]
        if not existing:
            return True
        from PySide6.QtWidgets import QMessageBox

        shown = ", ".join(existing[:5]) + (" …" if len(existing) > 5 else "")
        count = "This file is" if len(existing) == 1 else f"{len(existing)} files are"
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self,  # type: ignore[arg-type]
            "Replace files",
            f"{count} already in {paths[0].parent.name}: {shown}. Replace?",
            buttons.Yes | buttons.No,
            buttons.No,
        )
        return answer == buttons.Yes
