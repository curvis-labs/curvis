"""The option editors of the Analyze dialog that replace a syntax with fields.

- :class:`XRangeEditor`: "Fit only X from [ ] to [ ]" with the count of points used. It
  reads and writes the ``x_range`` text of a fit ("low to high", either end may be left
  out), so the stored parameters do not change.
- :class:`FixedTable`: one row per model parameter with a *Fix* and a *Share* check box
  and a value. It reads and writes the ``fixed`` text ("Top = 100, Hill slope = 1") and
  the ``shared`` text ("top, ec50"). The columns are a list (:data:`FIXED_COLUMNS`), so
  more (an initial value, bounds) can be added later.
- :class:`ParameterTable`: the parameters of a fit without *Fix*, read only, with a
  *Share* check box when the fit can share them.

All keep the stored text exactly as it was until the user changes a field, so opening
and saving an analysis made before these editors changes nothing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from PySide6.QtCore import QEvent, QRegularExpression, QSize, Qt, Signal
from PySide6.QtGui import QPalette, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvis.ui.dialogs import SPACING, buddy_label, secondary_label

NUMBER_WIDTH = 72
"""Width of a number field on the X range line."""
RANGE_SEPARATOR = re.compile(r"\s*(?:\bto\b|…|\.\.|;)\s*", re.IGNORECASE)
"""As :data:`curvis.analysis.fit.analyses.RANGE_SEPARATOR`."""
_NUMBER = QRegularExpression(r"[0-9eE+\-−.\s]*")


def number_field(name: str) -> QLineEdit:
    """A field for one number, such as 1e-9; empty means "no value"."""
    edit = QLineEdit()
    edit.setAccessibleName(name)
    edit.setAlignment(Qt.AlignmentFlag.AlignRight)
    edit.setValidator(QRegularExpressionValidator(_NUMBER, edit))
    edit.setFixedWidth(NUMBER_WIDTH)
    return edit


def value_text(value: float) -> str:
    """A number as a field shows it: 100, 0.5, 1e-09."""
    return f"{value:.15g}"


class XRangeEditor(QWidget):
    """Fit only X from [low] to [high], then "30 of 35 points"."""

    changed = Signal()

    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.low = number_field("Fit only X from")
        self.high = number_field("Fit only X to")
        self.low.setPlaceholderText("all")
        self.high.setPlaceholderText("all")
        self.label = buddy_label(label, self.low)
        self.count = secondary_label()
        self.count.setWordWrap(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING)
        layout.addWidget(self.label)
        layout.addWidget(self.low)
        layout.addWidget(QLabel("to"))
        layout.addWidget(self.high)
        layout.addWidget(self.count)
        layout.addStretch(1)
        self._text = ""
        self._edited = False
        for edit in (self.low, self.high):
            edit.textEdited.connect(self._on_edited)

    def _on_edited(self) -> None:
        self._edited = True
        self.changed.emit()

    def set_text(self, text: str) -> None:
        """Show a stored ``x_range``; :meth:`text` returns it unchanged until an edit."""
        self._text = text
        self._edited = False
        stripped = text.strip()
        parts = RANGE_SEPARATOR.split(stripped) if stripped else ["", ""]
        low, high = (parts[0], parts[1]) if len(parts) == 2 else (stripped, "")
        self.low.setText(low)
        self.high.setText(high)

    def text(self) -> str:
        if not self._edited:
            return self._text
        low, high = self.low.text().strip(), self.high.text().strip()
        if not low and not high:
            return ""
        return f"{low} to {high}".strip()

    def set_count(self, count: tuple[int, int] | None) -> None:
        """Show (points used, points with values), or nothing for None."""
        if count is None:
            self.count.setText("")
            return
        used, total = count
        self.count.setText(f"{used} of {total} points" if used != total else f"all {total} points")

    def focus_order(self) -> list[QWidget]:
        return [self.low, self.high]


FIX, SHARE, PARAMETER, VALUE = 0, 1, 2, 3
FIXED_COLUMNS = ("Fix", "Share", "Parameter", "Value")
"""The columns of :class:`FixedTable`, in order; later steps may add more."""


SHARE_TIP = "One value for all series, fitted to every point together."


def split_shared(text: str) -> list[str]:
    """The names of a ``shared`` text ("top, ec50")."""
    return [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]


def share_item(label: str) -> QTableWidgetItem:
    """An unticked *Share* check box for the parameter shown as ``label``."""
    item = QTableWidgetItem()
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
    item.setCheckState(Qt.CheckState.Unchecked)
    item.setToolTip(SHARE_TIP)
    item.setData(Qt.ItemDataRole.AccessibleTextRole, f"Share {label}")
    return item


class FixedTable(QTableWidget):
    """The model's parameters, each with a *Fix* and a *Share* check box and a value.

    Ticking *Fix* fills in the value last typed for it, else its example value; the last
    free parameter cannot be ticked, so something is always fitted. A fixed parameter has
    its value for every series, so its *Share* box is unticked and cannot be ticked.
    """

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(FIXED_COLUMNS), parent)
        self.setAccessibleName("Fix parameters")
        self.setHorizontalHeaderLabels(list(FIXED_COLUMNS))
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        header = self.horizontalHeader()
        header.setSectionResizeMode(FIX, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(SHARE, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(PARAMETER, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(VALUE, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(VALUE, 110)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.names: list[str] = []
        self.labels: dict[str, str] = {}
        self.examples: dict[str, float] = {}
        self._typed: dict[str, str] = {}  # the value of each parameter, kept while unticked
        self._text = ""
        self._edited = False
        self._shared_text = ""
        self._shared_edited = False
        self._filling = False
        self.itemChanged.connect(self._on_item_changed)

    # --- set up ------------------------------------------------------------------------

    def set_parameters(
        self, parameters: Sequence[tuple[str, str]], examples: Mapping[str, float]
    ) -> None:
        """The rows: (name, display name) of each parameter, and its example value."""
        self.names = [name for name, _label in parameters]
        self.labels = dict(parameters)
        self.examples = dict(examples)
        self._filling = True
        self.setRowCount(len(self.names))
        for row, name in enumerate(self.names):
            fix = QTableWidgetItem()
            fix.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            fix.setCheckState(Qt.CheckState.Unchecked)
            fix.setData(Qt.ItemDataRole.AccessibleTextRole, f"Fix {self.labels[name]}")
            label = QTableWidgetItem(self.labels[name])
            label.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.setItem(row, FIX, fix)
            self.setItem(row, SHARE, share_item(self.labels[name]))
            self.setItem(row, PARAMETER, label)
            self.setItem(row, VALUE, QTableWidgetItem())
            self._show_value(row)
        self._filling = False
        self._update_free()
        self.updateGeometry()

    def set_text(self, text: str, fixed: Mapping[str, float] | None) -> None:
        """Show a stored ``fixed`` text with its values (None when it cannot be read: the
        rows stay unticked, and :meth:`text` returns ``text`` until an edit)."""
        self._text = text
        self._edited = False
        self._filling = True
        values = fixed or {}
        for row, name in enumerate(self.names):
            if name in values:
                self._typed[name] = value_text(values[name])
            fix = self.item(row, FIX)
            assert fix is not None
            fix.setCheckState(Qt.CheckState.Checked if name in values else Qt.CheckState.Unchecked)
            self._show_value(row)
        self._filling = False
        self._update_free()

    def set_shared_text(self, text: str) -> None:
        """Show a stored ``shared`` text (:meth:`shared_text` returns it until an edit)."""
        self._shared_text = text
        self._shared_edited = False
        shared = set(split_shared(text))
        self._filling = True
        for row, name in enumerate(self.names):
            item = self.item(row, SHARE)
            assert item is not None
            on = name in shared and not self.is_fixed(name)
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._filling = False
        self._update_free()

    # --- reading -----------------------------------------------------------------------

    def is_fixed(self, name: str) -> bool:
        item = self.item(self.names.index(name), FIX)
        return item is not None and item.checkState() == Qt.CheckState.Checked

    def set_fixed(self, name: str, fixed: bool) -> None:
        """Tick or untick *Fix* for ``name``, as a click would."""
        item = self.item(self.names.index(name), FIX)
        assert item is not None
        if fixed and not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return  # the last free parameter
        item.setCheckState(Qt.CheckState.Checked if fixed else Qt.CheckState.Unchecked)

    def is_shared(self, name: str) -> bool:
        item = self.item(self.names.index(name), SHARE)
        return item is not None and item.checkState() == Qt.CheckState.Checked

    def set_shared(self, name: str, shared: bool) -> None:
        """Tick or untick *Share* for ``name``, as a click would."""
        item = self.item(self.names.index(name), SHARE)
        assert item is not None
        if shared and not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return  # a fixed parameter
        item.setCheckState(Qt.CheckState.Checked if shared else Qt.CheckState.Unchecked)

    def shared_text(self) -> str:
        """The ``shared`` text: "top, ec50" (the stored text until an edit)."""
        if not self._shared_edited:
            return self._shared_text
        return ", ".join(n for n in self.names if self.is_shared(n))

    def set_value(self, name: str, text: str) -> None:
        """Type ``text`` as the value of ``name`` (which must be fixed)."""
        item = self.item(self.names.index(name), VALUE)
        assert item is not None
        item.setText(text)

    def value(self, name: str) -> str:
        return self._typed.get(name, "") if self.is_fixed(name) else ""

    def text(self) -> str:
        """The ``fixed`` text: "Top = 100, Hill slope = 1" (the stored text until an edit)."""
        if not self._edited:
            return self._text
        pairs = [
            f"{self.labels[n]} = {self._typed.get(n, '')}" for n in self.names if self.is_fixed(n)
        ]
        return ", ".join(pairs)

    # --- reacting ----------------------------------------------------------------------

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling:
            return
        row, column = item.row(), item.column()
        name = self.names[row]
        if column == SHARE:
            self._shared_edited = True
            self.changed.emit()
            return
        if column == FIX:
            if item.checkState() == Qt.CheckState.Checked and name not in self._typed:
                self._typed[name] = value_text(self.examples.get(name, 0.0))
            fixed = item.checkState() == Qt.CheckState.Checked
            if fixed and self.is_shared(name):
                self._shared_edited = True
            self._filling = True
            self._show_value(row)
            self._filling = False
            self._update_free()
        elif column == VALUE:
            if not self.is_fixed(name):
                return
            self._typed[name] = item.text().strip()
        self._edited = True
        self.changed.emit()

    def _show_value(self, row: int) -> None:
        name = self.names[row]
        item = self.item(row, VALUE)
        assert item is not None
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self.is_fixed(name):
            item.setText(self._typed.get(name, ""))
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEditable
            )
            item.setData(Qt.ItemDataRole.ForegroundRole, None)
        else:
            item.setText("fitted")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setForeground(self.palette().brush(QPalette.ColorRole.PlaceholderText))
        item.setData(Qt.ItemDataRole.AccessibleTextRole, f"Value of {self.labels[name]}")

    def _update_free(self) -> None:
        """The last free parameter's *Fix* box cannot be ticked, nor a fixed parameter's
        *Share* box."""
        free = [n for n in self.names if not self.is_fixed(n)]
        checkable = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
        self._filling = True
        for row, name in enumerate(self.names):
            item = self.item(row, FIX)
            assert item is not None
            last = free == [name]
            item.setFlags(Qt.ItemFlag.ItemIsEnabled if last else checkable)
            item.setToolTip("At least one parameter must be fitted." if last else "")
            share = self.item(row, SHARE)
            if share is None:
                continue
            if name in free:
                share.setFlags(checkable)
                share.setToolTip(SHARE_TIP)
            else:
                share.setCheckState(Qt.CheckState.Unchecked)
                share.setFlags(Qt.ItemFlag.NoItemFlags)
                share.setToolTip("A fixed parameter has its value for every series.")
        self._filling = False

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt API)
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self._filling = True
            for row in range(self.rowCount()):
                self._show_value(row)
            self._filling = False

    # --- size --------------------------------------------------------------------------

    def _height_for(self, rows: int) -> int:
        frame = 2 * self.frameWidth()
        header = self.horizontalHeader().sizeHint().height()
        row = self.verticalHeader().defaultSectionSize()
        return frame + header + rows * row

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        hint = super().sizeHint()
        hint.setHeight(self._height_for(max(len(self.names), 1)))
        return hint

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        hint = super().minimumSizeHint()
        hint.setHeight(self._height_for(min(len(self.names), 2)))
        return hint


class ParameterTable(QTableWidget):
    """The parameters of a fit that has no *Fix* table, read only: a row per parameter,
    under ``columns`` (the parameter first). With ``share`` a *Share* check box comes
    first, which reads and writes the ``shared`` text as :class:`FixedTable` does."""

    changed = Signal()

    def __init__(
        self, columns: Sequence[str], share: bool = False, parent: QWidget | None = None
    ) -> None:
        self.share = share
        headers = ("Share", *columns) if share else tuple(columns)
        super().__init__(0, len(headers), parent)
        self.setAccessibleName("Parameters")
        self.setHorizontalHeaderLabels(list(headers))
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        header = self.horizontalHeader()
        for column in range(len(headers)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        if share:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.names: list[str] = []
        self._shared: set[str] = set()  # kept while a parameter is not listed
        self._shared_text = ""
        self._shared_edited = False
        self._filling = False
        self.itemChanged.connect(self._on_item_changed)

    @property
    def _first(self) -> int:
        """The column of the parameter's name."""
        return 1 if self.share else 0

    def set_rows(self, rows: Sequence[Sequence[str]], names: Sequence[str] = ()) -> None:
        """The rows, and with *Share* the name of the parameter of each."""
        self._filling = True
        self.names = list(names)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            if self.share:
                item = share_item(row[0] if row else "")
                name = self.names[r] if r < len(self.names) else ""
                if name in self._shared:
                    item.setCheckState(Qt.CheckState.Checked)
                self.setItem(r, 0, item)
            for c, text in enumerate(row):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.setItem(r, self._first + c, item)
        self._filling = False
        self.updateGeometry()

    def rows(self) -> list[list[str]]:
        return [
            [self.item(r, c).text() for c in range(self._first, self.columnCount())]  # type: ignore[union-attr]
            for r in range(self.rowCount())
        ]

    def set_shared_text(self, text: str) -> None:
        """Show a stored ``shared`` text (:meth:`shared_text` returns it until an edit)."""
        self._shared_text = text
        self._shared_edited = False
        self._shared = set(split_shared(text))
        if not self.share:
            return
        self._filling = True
        for r, name in enumerate(self.names):
            item = self.item(r, 0)
            if item is not None:
                on = name in self._shared
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._filling = False

    def is_shared(self, name: str) -> bool:
        return name in self._shared and name in self.names

    def set_shared(self, name: str, shared: bool) -> None:
        """Tick or untick *Share* for ``name``, as a click would."""
        item = self.item(self.names.index(name), 0)
        assert item is not None and self.share
        item.setCheckState(Qt.CheckState.Checked if shared else Qt.CheckState.Unchecked)

    def shared_text(self) -> str:
        """The ``shared`` text: "b0, b1" (the stored text until an edit)."""
        if not self._shared_edited:
            return self._shared_text
        return ", ".join(n for n in self.names if n in self._shared)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or not self.share or item.column() != 0:
            return
        name = self.names[item.row()]
        if item.checkState() == Qt.CheckState.Checked:
            self._shared.add(name)
        else:
            self._shared.discard(name)
        self._shared_edited = True
        self.changed.emit()

    def _height_for(self, rows: int) -> int:
        frame = 2 * self.frameWidth()
        header = self.horizontalHeader().sizeHint().height()
        return frame + header + rows * self.verticalHeader().defaultSectionSize()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        hint = super().sizeHint()
        hint.setHeight(self._height_for(max(self.rowCount(), 1)))
        return hint

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        hint = super().minimumSizeHint()
        hint.setHeight(self._height_for(min(self.rowCount(), 2)))
        return hint


class EquationPanel(QWidget):
    """The equation of a user-defined fit: where the chosen equation is kept. It holds
    the equation as JSON (the analysis' own copy); the equations are added, edited and
    deleted with the buttons next to the Analyze dialog's filter field."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = ""
        self.place = secondary_label()
        self.place.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.place)
        self.set_place("")

    def text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        """Show the equation ``text`` (JSON); :meth:`text` returns it."""
        self._text = text

    def set_place(self, text: str) -> None:
        self.place.setText(text)
        self.place.setVisible(bool(text))

    def focus_order(self) -> list[QWidget]:
        return []
