"""The warnings shown before a table, a graph or an analysis is deleted (docs/DESIGN.md
section 8).

Closing a table deletes it from the project, with its analyses and graphs. The dialog
says so, lists what goes with it and that Undo brings it back. Its buttons are
*Delete table* and *Cancel*; Cancel has the default focus, so Enter does not delete
by accident.
"""

from __future__ import annotations

import html
from collections import Counter
from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QStyle, QVBoxLayout, QWidget

from curvis.analysis.base import Analysis
from curvis.charts.spec import ChartSpec
from curvis.ui.dialogs import SPACING, DialogSkeleton, secondary_label, size_simple

WARNING_ICON_SIZE = 32
LEAD_MAX_WIDTH = 460
"""The first line stays on one line up to this width; a longer table name wraps."""


def _listed(n: int, one: str, many: str, names: Sequence[str]) -> str:
    counts = Counter(names)
    kinds = ", ".join(name if k == 1 else f"{k} × {name}" for name, k in counts.items())
    return f"{n} {one if n == 1 else many} ({kinds})"


def _analysis_name(analysis: Analysis) -> str:
    try:
        return analysis.title
    except KeyError:
        return analysis.type


def _graph_name(graph: ChartSpec) -> str:
    return graph.family.label


def belongings(analyses: Sequence[Analysis], graphs: Sequence[ChartSpec]) -> list[str]:
    """Lines such as "1 analysis (Unpaired t test)" and "2 graphs (XY, Bar)"."""
    lines = []
    if analyses:
        names = [_analysis_name(a) for a in analyses]
        lines.append(_listed(len(analyses), "analysis", "analyses", names))
    if graphs:
        lines.append(_listed(len(graphs), "graph", "graphs", [_graph_name(g) for g in graphs]))
    return lines


def values_lost(
    graphs: int, constants: Sequence[str] = (), layouts: Sequence[str] = ()
) -> list[str]:
    """The lines that say that annotations on ``graphs`` graphs and on ``layouts``, and
    ``constants``, lose calculated values."""
    lines = []
    if graphs:
        where = "a graph" if graphs == 1 else f"{graphs} graphs"
        lines.append(f"The calculated values it gives to annotations on {where}")
    if layouts:
        names = ", ".join(f"“{name}”" for name in layouts)
        what = "layout" if len(layouts) == 1 else "layouts"
        lines.append(f"The calculated values it gives to annotations on the {what} {names}")
    if constants:
        what = "value of the constant" if len(constants) == 1 else "values of the constants"
        lines.append(f"The {what} {', '.join(constants)}")
    return lines


class DeleteDialog(QDialog):
    """Asks before something is deleted (docs/DESIGN.md section 8): a warning icon,
    ``lead`` (what is deleted), the ``items`` that go with it, and that Undo brings it
    back. The buttons are ``delete_text`` and *Cancel*; Cancel has the default focus."""

    def __init__(
        self,
        title: str,
        lead: str,
        delete_text: str,
        items: Sequence[str] = (),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.skeleton = DialogSkeleton(self, delete_text)
        row = QHBoxLayout()
        row.setSpacing(2 * SPACING)
        icon = QLabel(self)
        icon.setObjectName("warningIcon")
        pixmap = self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning)
        icon.setPixmap(pixmap.pixmap(WARNING_ICON_SIZE, WARNING_ICON_SIZE))
        icon.setAccessibleName("Warning")
        row.addWidget(icon, 0)
        text = QVBoxLayout()
        text.setSpacing(SPACING)
        self.lead = QLabel(lead, self)
        self.lead.setTextFormat(Qt.TextFormat.PlainText)
        self.lead.setWordWrap(True)
        width = self.lead.fontMetrics().horizontalAdvance(self.lead.text()) + 2
        self.lead.setMinimumWidth(min(width, LEAD_MAX_WIDTH))
        text.addWidget(self.lead)
        self.items = list(items)
        if self.items:
            listed = "".join(f"<li>{html.escape(line)}</li>" for line in self.items)
            self.also = QLabel(
                f"This also deletes what belongs to it:<ul style='margin: 0'>{listed}</ul>", self
            )
            self.also.setWordWrap(True)
            text.addWidget(self.also)
        self.undo_hint = secondary_label("You can bring it back with Undo (Ctrl+Z).", self)
        self.undo_hint.setWordWrap(True)
        text.addWidget(self.undo_hint)
        text.addStretch(1)
        row.addLayout(text, 1)
        self.skeleton.body.addLayout(row)
        ok = self.skeleton.ok_button
        assert ok is not None
        ok.setAutoDefault(False)
        ok.setDefault(False)
        self.cancel_button = self.skeleton.buttons.button(
            self.skeleton.buttons.StandardButton.Cancel
        )
        self.cancel_button.setDefault(True)
        self.cancel_button.setFocus()
        size_simple(self)

    @property
    def delete_button(self) -> QWidget:
        ok = self.skeleton.ok_button
        assert ok is not None
        return ok


class CloseTableDialog(DeleteDialog):
    """Asks whether to delete the table ``name`` with its ``analyses`` and ``graphs``.
    ``annotated`` graphs of other tables use values of the analyses in annotations, and
    ``constants`` take their value from them; ``layouts`` are lines about the panels of its
    graphs, and ``annotated_layouts`` names layouts whose annotations use the analyses."""

    def __init__(
        self,
        name: str,
        analyses: Sequence[Analysis] = (),
        graphs: Sequence[ChartSpec] = (),
        parent: QWidget | None = None,
        *,
        annotated: int = 0,
        constants: Sequence[str] = (),
        layouts: Sequence[str] = (),
        annotated_layouts: Sequence[str] = (),
    ) -> None:
        super().__init__(
            "Close table",
            f"Closing “{name}” deletes the table from the project.",
            "Delete table",
            [
                *belongings(analyses, graphs),
                *layouts,
                *values_lost(annotated, constants, annotated_layouts),
            ],
            parent,
        )
