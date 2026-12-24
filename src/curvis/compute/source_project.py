"""Another project, opened in the background to copy graphs from it (SPEC.md, Layouts).

:class:`SourceProject` reads the file and computes it as a tab does, with engines of its own:
calculated columns, constants that follow a result, analyses and graphs. What is copied is so
always up to date, even when the file was saved while something was still being calculated.
The file is only read.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal

from curvis.analysis.base import Analysis
from curvis.analysis.result import DEFAULT_P_DISPLAY, PDisplay
from curvis.compute.jobs import Job, JobError
from curvis.core import Document, LinkedProject, PlannedCopy, constant_node, plan_copy

if TYPE_CHECKING:
    from curvis.compute.analysis_engine import AnalysisEngine
    from curvis.compute.calc_engine import CalcEngine
    from curvis.compute.graph_engine import GraphEngine
    from curvis.compute.scheduler import Scheduler
    from curvis.core import ProjectConstant
    from curvis.core.linked_projects import Stamp

_numbers = itertools.count(1)


def stamp_of(path: Path) -> Stamp:
    """The modification time and size of a file; ``OSError`` if it is not there."""
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def read_project(path: str) -> tuple[Document, Stamp]:
    """Scheduler job: read a project file, and the stamp it had before."""
    from curvis.io.project import load

    stamp = stamp_of(Path(path))
    return load(path), stamp


class SourceProject(QObject):
    """The project at ``path``, being read and computed."""

    loaded = Signal()
    """The file was read: :attr:`document` and the engines are there."""
    ready = Signal()
    """Everything is computed: :meth:`plan` can copy from it."""
    failed = Signal(str)
    """(why the file cannot be read)"""

    def __init__(
        self,
        path: Path,
        scheduler: Scheduler,
        global_constants: Callable[[], Sequence[ProjectConstant]] = list,
        p_display: PDisplay = DEFAULT_P_DISPLAY,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.path = path
        self.document: Document | None = None
        self.stamp: Stamp = (0, 0)
        self.is_ready = False
        self.calc_engine: CalcEngine | None = None
        self.analysis_engine: AnalysisEngine | None = None
        self.graph_engine: GraphEngine | None = None
        self._scheduler: Scheduler | None = scheduler
        self._global_constants = global_constants
        self._p_display = p_display
        self._node = f"source-project:{next(_numbers)}"
        scheduler.finished.connect(self._on_finished)
        scheduler.failed.connect(self._on_failed)
        job = Job(read_project, (str(path),), imports=("pyarrow", "curvis.io.project"))
        scheduler.submit(self._node, job, delay_ms=0)

    @property
    def name(self) -> str:
        return self.path.stem

    def close(self) -> None:
        """Stop reading and computing."""
        if self._scheduler is None:
            return
        self._scheduler.finished.disconnect(self._on_finished)
        self._scheduler.failed.disconnect(self._on_failed)
        self._scheduler.cancel(self._node)
        self._scheduler = None
        for engine in (self.graph_engine, self.analysis_engine, self.calc_engine):
            if engine is not None:
                engine.close()

    def _on_finished(self, node: str, result: object) -> None:
        if node != self._node or self._scheduler is None:
            return
        from curvis.compute.analysis_engine import AnalysisEngine
        from curvis.compute.calc_engine import CalcEngine
        from curvis.compute.graph_engine import GraphEngine
        from curvis.core import fix_name_clashes

        assert isinstance(result, tuple)
        document, self.stamp = result
        assert isinstance(document, Document)
        self.document = document
        fix_name_clashes(document)
        calc = CalcEngine(document, self._scheduler, self._global_constants, self)
        analyses = AnalysisEngine(document, calc, self)
        graphs = GraphEngine(document, calc, analyses, self)
        graphs.p_display = self._p_display
        self.calc_engine, self.analysis_engine, self.graph_engine = calc, analyses, graphs
        self.loaded.emit()
        if self._scheduler is None:  # closed by who listens
            return
        calc.recalculator.settled.connect(self._on_settled)
        self._on_settled()

    def _on_failed(self, node: str, error: JobError) -> None:
        if node == self._node:
            self.failed.emit(error.message)

    def _on_settled(self) -> None:
        calc = self.calc_engine
        if self.is_ready or calc is None or calc.busy:
            return
        self.is_ready = True
        self.ready.emit()

    # --- copying -------------------------------------------------------------------------

    def constants_of(self, analysis: Analysis) -> dict[str, float]:
        """The values of the constants that ``analysis`` reads, by name. One without a value
        is left out: the analysis then fails in the copy as it does here."""
        document, calc = self.document, self.calc_engine
        assert document is not None and calc is not None
        table = document.table(analysis.table_id)
        linked = document.linked_of(table.id)
        if linked is not None:  # this project had copied it from a third one
            return dict(linked.constants.get(analysis.id, {}))
        if not analysis.analysis_type.uses_constants:
            return {}
        start = constant_node("")
        names = {
            r.removeprefix(start)
            for r in analysis.analysis_type.reads(table, analysis)
            if r.startswith(start)
        }
        values = calc.constant_values()
        return {n: values[n] for n in sorted(names) if math.isfinite(values.get(n, math.nan))}

    def plan(
        self, document: Document, add: Sequence[str] = (), project: LinkedProject | None = None
    ) -> PlannedCopy:
        """What copying the graphs ``add`` into ``document`` puts there, with those copied
        before (``project``) brought up to date."""
        assert self.document is not None and self.is_ready
        return plan_copy(
            document,
            self.document,
            self.constants_of,
            name=self.name,
            path=str(self.path),
            stamp=self.stamp,
            add=add,
            project=project,
        )
