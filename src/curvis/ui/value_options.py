"""The options for what the values of a graph type show (SPEC.md, Plot window): percentages,
cumulative bins, every replicate and the mean of paired values. The Plot window and the
Format dialog have the same rows, from here.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QSignalBlocker, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QWidget

from curvis.charts.plot_types import has_option
from curvis.charts.spec import ChartSpec
from curvis.data import Table
from curvis.ui.dialogs import buddy_label

SHOW_AS = {
    "stacked_percent": ("Values", "100%"),
    "histogram_percent": ("Number of values", "Percent of values"),
    "survival_percent": ("Fraction (0 to 1)", "Percent (0 to 100)"),
}
"""*Show as* of the types that have it: the texts for off and on."""


class ValueOptions(QObject):
    """Rows of the form ``form`` for the options that a graph's type has; the others are
    hidden. ``show_as``, ``points``, ``cumulative`` and ``mean`` are the texts with the
    mnemonics that are free in the dialog, and ``indent`` puts the check boxes under the
    fields."""

    chosen = Signal(str, bool)
    """The user changed an option: its name (``curvis.charts.spec.VALUE_OPTIONS``)."""

    def __init__(
        self,
        form: QFormLayout,
        *,
        show_as: str,
        points: str,
        cumulative: str,
        mean: str,
        indent: bool,
        parent: QObject,
    ) -> None:
        super().__init__(parent)
        self._form = form
        self._percent = ""
        """The option that *Show as* sets now."""
        self.show_as = QComboBox()
        self.points = QComboBox()
        for combo in (self.show_as, self.points):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.points.addItems(["Mean", "Every replicate"])
        self.points.setToolTip(
            "Every replicate: a symbol for each value and no error bars; a line goes through "
            "the means"
        )
        self.cumulative = QCheckBox(cumulative)
        self.cumulative.setToolTip("Each bin also counts the values of the bins before it")
        self.show_mean = QCheckBox(mean)
        self.show_mean.setToolTip("The mean of the complete pairs, with error bars")
        form.addRow(buddy_label(show_as, self.show_as), self.show_as)
        form.addRow(buddy_label(points, self.points), self.points)
        for box in (self.cumulative, self.show_mean):
            if indent:
                form.addRow("", box)
            else:
                form.addRow(box)
        self.show_as.activated.connect(lambda i: self.chosen.emit(self._percent, i == 1))
        self.points.activated.connect(lambda i: self.chosen.emit("replicate_points", i == 1))
        self.cumulative.toggled.connect(lambda on: self.chosen.emit("cumulative", on))
        self.show_mean.toggled.connect(lambda on: self.chosen.emit("show_mean", on))

    @property
    def widgets(self) -> list[QWidget]:
        """In the order of the keyboard focus."""
        return [self.show_as, self.points, self.cumulative, self.show_mean]

    def load(self, spec: ChartSpec | None, table: Table) -> None:
        """Show the options ``spec`` has, as they are in it (None: none of them)."""

        def has(name: str) -> bool:
            return spec is not None and has_option(spec, name, table)

        percent = next((name for name in SHOW_AS if has(name)), "")
        if percent != self._percent:
            self._percent = percent
            with QSignalBlocker(self.show_as):
                self.show_as.clear()
                self.show_as.addItems(list(SHOW_AS.get(percent, ())))
        self._form.setRowVisible(self.show_as, bool(percent))
        self._form.setRowVisible(self.points, has("replicate_points"))
        self._form.setRowVisible(self.cumulative, has("cumulative"))
        self._form.setRowVisible(self.show_mean, has("show_mean"))
        if spec is None:
            return
        with QSignalBlocker(self.show_as):
            if percent:
                self.show_as.setCurrentIndex(int(getattr(spec, percent)))
        with QSignalBlocker(self.points):
            self.points.setCurrentIndex(int(spec.replicate_points))
        for box, on in ((self.cumulative, spec.cumulative), (self.show_mean, spec.show_mean)):
            with QSignalBlocker(box):
                box.setChecked(on)


__all__ = ("ValueOptions",)
