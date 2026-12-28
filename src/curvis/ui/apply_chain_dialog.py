"""The Apply to another table dialog: puts the calculated columns, analyses and graphs of a
table on another table of the project (SPEC.md, Reusing a table; docs/DESIGN.md, section 8).

The columns of the two tables are matched first (:mod:`curvis.core.chain_match`). Each match
can be changed; what will be added, and what is left out and why, is shown under the list and
follows every change. The document is not touched: the owner runs :attr:`command`.
"""

from __future__ import annotations

from collections.abc import Collection
from functools import partial

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QIcon, QPalette, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QHeaderView,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from curvis.core import Command, CommandError, Document, How, Item, Match, PlannedChain
from curvis.core.chain_match import match_tables, table_items
from curvis.core.chains import plan_chain
from curvis.data import Table
from curvis.ui.dialogs import (
    DialogSkeleton,
    Severity,
    buddy_label,
    form_layout,
    size_workbench,
)

NO_MATCH = "No match"
CHECK = "check"
"""Beside a match that was made by place."""
NOTHING = "Nothing can be added with these matches."


def _count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def summary(plan: PlannedChain) -> str:
    """ "3 calculated columns, 1 analysis and 2 graphs"."""
    parts = [
        _count(len(names), *words)
        for names, words in (
            (plan.calculated, ("calculated column",)),
            (plan.analyses, ("analysis", "analyses")),
            (plan.graphs, ("graph",)),
            (plan.constants, ("constant",)),
        )
        if names
    ]
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


class MatchBox(QComboBox):
    """A choice in the list, which scrolls under the mouse: the wheel does not change it."""

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 (Qt API)
        event.ignore()


class ApplyChainDialog(QDialog):
    """Asks for the table that gets the chain of ``table_id``, and how its columns match."""

    def __init__(
        self,
        document: Document,
        table_id: str,
        reserved: Collection[str] = (),
        parent: QWidget | None = None,
    ) -> None:
        """``reserved``: names a new constant must not take (see ``plan_chain``)."""
        super().__init__(parent)
        self.document = document
        self.source = document.table(table_id)
        self._reserved = reserved
        self._calculated = {o.column_id for c in document.calculations for o in c.columns}
        self.matches: list[Match] = []
        self.plan: PlannedChain | None = None
        self.boxes: list[QComboBox] = []
        """The choice of each match, in the order of :attr:`matches`."""
        self._choices: dict[str, Item] = {}
        self.setWindowTitle(f"Apply “{self.source.name}” to another table")
        self.skeleton = DialogSkeleton(self, "Apply")

        self.table_box = QComboBox(self)
        for table in document.tables:
            if table.id != table_id:
                self.table_box.addItem(table.name, table.id)
        form = form_layout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(buddy_label("Apply &to", self.table_box, self), self.table_box)
        self.skeleton.body.addLayout(form)

        self.list = QTableWidget(0, 3, self)
        self.list.setObjectName("columnMatches")
        self.list.setAccessibleName("Matched columns")
        self.list.verticalHeader().hide()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Tab goes from choice to choice
        self.list.setShowGrid(False)
        header = self.list.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column in range(3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.skeleton.body.addWidget(self.list, 3)

        self.outcome = QTreeWidget(self)
        self.outcome.setObjectName("chainOutcome")
        self.outcome.setAccessibleName("What is added and left out")
        self.outcome.setHeaderHidden(True)
        self.outcome.setColumnCount(2)
        self.outcome.setRootIsDecorated(False)
        self.outcome.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.outcome.setWordWrap(True)
        self.skeleton.body.addWidget(self.outcome, 2)

        self.table_box.setCurrentIndex(self._best())
        self.table_box.currentIndexChanged.connect(lambda _i: self._on_table())
        size_workbench(self)
        self._on_table()
        self.table_box.setFocus()

    # --- the table -----------------------------------------------------------------------

    def _best(self) -> int:
        """The table with the most columns of the same name; of several, the first one after
        the table whose chain it is."""
        tables = [t for t in self.document.tables if t.id != self.source.id]
        place = self.document.table_index(self.source.id)

        def fit(index: int) -> tuple[int, bool, int]:
            matches = match_tables(self.source, tables[index], self._calculated)
            named = sum(m.how is How.NAME for m in matches)
            return named, index >= place, -index

        return max(range(len(tables)), key=fit, default=-1)

    @property
    def target(self) -> Table | None:
        table_id = self.table_box.currentData()
        return self.document.table(table_id) if table_id else None

    def set_target(self, table_id: str) -> None:
        self.table_box.setCurrentIndex(self.table_box.findData(table_id))

    def _on_table(self) -> None:
        target = self.target
        self.matches = (
            match_tables(self.source, target, self._calculated) if target is not None else []
        )
        self._fill()
        self._update()

    # --- the matches ---------------------------------------------------------------------

    def _fill(self) -> None:
        target = self.target
        name = target.name if target is not None else ""
        self.list.setHorizontalHeaderLabels([self.source.name, name, "How it was matched"])
        self.list.setRowCount(0)
        self.boxes = []
        items = table_items(target, self._calculated) if target is not None else []
        self._choices = {i.id: i for i in items}
        self.list.setRowCount(len(self.matches))
        for row, match in enumerate(self.matches):
            n = len(match.item.column_ids)
            replicates = f" ({n} replicates)" if n > 1 and match.item.kind.value == "Y" else ""
            label = f"{match.item.name}{replicates} · {match.item.kind.value}"
            self.list.setItem(row, 0, QTableWidgetItem(label))
            box = MatchBox(self.list)
            box.setAccessibleName(f"Match of {match.item.name}")
            box.addItem(NO_MATCH, "")
            for item in items:
                if item.kind is match.item.kind:
                    box.addItem(item.name, item.id)
            box.activated.connect(partial(self._on_choice, row))
            self.list.setCellWidget(row, 1, box)
            self.list.setItem(row, 2, QTableWidgetItem())
            self.boxes.append(box)
            self._show_match(row)
        if self.boxes:
            height = max(b.sizeHint().height() for b in self.boxes)
            for row in range(len(self.boxes)):
                self.list.setRowHeight(row, height)

    def _show_match(self, row: int) -> None:
        match = self.matches[row]
        box, how = self.boxes[row], self.list.item(row, 2)
        with QSignalBlocker(box):
            box.setCurrentIndex(max(0, box.findData(match.target.id if match.target else "")))
        assert how is not None
        by_place = match.how is How.PLACE
        how.setText(f"{match.how.value}: {CHECK}" if by_place else match.how.value)
        warning = self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning)
        how.setIcon(warning if by_place or match.target is None else QIcon())

    def _on_choice(self, row: int, index: int) -> None:
        item_id = self.boxes[row].itemData(index)
        self.choose(row, item_id or None)

    def choose(self, row: int, item_id: str | None) -> None:
        """Match the column in ``row`` to ``item_id``. If another one had it, the two are
        swapped, so nothing is ever matched twice."""
        match = self.matches[row]
        old = match.target
        new = self._choices[item_id] if item_id is not None else None
        if new is not None:
            for other, theirs in enumerate(self.matches):
                if other != row and theirs.target is not None and theirs.target.id == new.id:
                    how = How.CHOSEN if old is not None else How.NONE
                    self.matches[other] = Match(theirs.item, old, how)
                    self._show_match(other)
        how = How.CHOSEN if new is not None else How.NONE
        self.matches[row] = Match(match.item, new, how)
        self._show_match(row)
        self._update()

    # --- what comes of it ----------------------------------------------------------------

    @property
    def command(self) -> Command | None:
        return self.plan.command if self.plan is not None else None

    def _update(self) -> None:
        self.outcome.clear()
        self.plan = None
        target = self.target
        if target is None:
            self.skeleton.set_problem("Pick a table.")
            return
        try:
            plan = plan_chain(
                self.document, self.source.id, target.id, self.matches, self._reserved
            )
        except CommandError as exc:
            self.skeleton.set_problem(str(exc), Severity.ERROR)
            return
        self.plan = plan
        self._show_plan(plan, target)
        if plan.command is None:
            self.skeleton.set_problem(NOTHING, Severity.WARNING)
            return
        self.skeleton.set_problem(None)
        text = f"{summary(plan)} will be added to “{target.name}”."
        text = text[0].upper() + text[1:]
        by_place = sum(m.how is How.PLACE for m in self.matches)
        if plan.left_out:
            text += f" {len(plan.left_out)} left out."
        if by_place:
            found = "match" if by_place == 1 else f"{by_place} matches"
            text += f" Check the {found} made by place."
        warn = bool(plan.left_out or by_place)
        self.skeleton.set_status(text, Severity.WARNING if warn else Severity.INFO)

    def _show_plan(self, plan: PlannedChain, target: Table) -> None:
        added = [
            *((name, "Calculated column") for name in plan.calculated),
            *((name, "Analysis") for name in plan.analyses),
            *((name, "Graph") for name in plan.graphs),
            *((name, "Constant, with its value from the new analysis") for name in plan.constants),
        ]
        self._section("Added", added)
        self._section("Left out", [(x.name, x.reason) for x in plan.left_out])
        self._section(f"Not used in “{target.name}”", [(name, "") for name in plan.unused])
        self.outcome.expandAll()
        self.outcome.resizeColumnToContents(0)
        self.outcome.setColumnWidth(0, min(self.outcome.columnWidth(0) + 16, 360))

    def _section(self, title: str, rows: list[tuple[str, str]]) -> None:
        if not rows:
            return
        section = QTreeWidgetItem(self.outcome, [title])
        section.setFirstColumnSpanned(True)
        font = section.font(0)
        font.setBold(True)
        section.setFont(0, font)
        dim = self.palette().brush(QPalette.ColorRole.PlaceholderText)
        for name, about in rows:
            item = QTreeWidgetItem(section, [name, about])
            item.setToolTip(0, name)
            item.setToolTip(1, about)
            item.setForeground(1, dim)
