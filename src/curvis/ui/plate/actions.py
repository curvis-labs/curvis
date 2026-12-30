"""What the document tab does with plates (SPEC.md, Plate layouts).

:class:`PlateActions` is mixed into :class:`curvis.ui.document_tab.DocumentTab`. Every change
is one :class:`~curvis.core.SetPlate` command, so the plate and its table are undone together.
Plate layouts are kept in the project (undoable) or in the Settings, like styles.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from curvis.charts.style import StyleLocation
from curvis.core import AddTable, Command, CommandError, Document, SetPlate, plate_table
from curvis.data.plate import Plate, PlateLayout, WellRole

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog, QMenu, QWidget

    from curvis.ui.plate.dialogs import KeptLayout
    from curvis.ui.plate.pane import PlatePane

NO_PLATE = "Show a plate first"
NOTHING_LEFT_OUT = "The selected wells have no readings to leave out."
NOTHING_TO_USE = "None of the selected wells is left out."
MAX_NOTED = 4


def new_plate_name(document: Document) -> str:
    """ "Plate 1", "Plate 2", … (the first free one)."""
    from curvis.data.names import name_key

    taken = {name_key(t.name) for t in document.tables}
    n = 1
    while name_key(f"Plate {n}") in taken:
        n += 1
    return f"Plate {n}"


def pasted_note(plate: Plate, not_numbers: dict[int, str]) -> str:
    """Which pasted readings are not numbers, or an empty text."""
    if not not_numbers:
        return ""
    shown = [f"{plate.well_name(i)} “{t[:12]}”" for i, t in not_numbers.items()][:MAX_NOTED]
    more = len(not_numbers) - len(shown)
    return f"Not a number, left empty: {', '.join(shown)}{f' and {more} more' if more else ''}."


class PlateActions:
    document: Document
    plate_pane: PlatePane | None
    _plate_layouts: Callable[[], list[PlateLayout]]
    """The plate layouts kept in all projects (the Settings)."""
    _set_plate_layouts: Callable[[list[PlateLayout]], None] | None

    # provided by DocumentTab
    if TYPE_CHECKING:
        message: Any
        state_changed: Any
        _table_id: str | None

        @property
        def current_layout_id(self) -> str | None: ...
        def _exec_dialog(self, dialog: QDialog) -> int: ...
        def _execute(self, command: Command) -> bool: ...
        def _widget(self) -> QWidget: ...

    def _ask(self, dialog: QDialog) -> bool:
        from PySide6.QtWidgets import QDialog

        return self._exec_dialog(dialog) == QDialog.DialogCode.Accepted

    # --- the plate shown -------------------------------------------------------------------

    @property
    def shown_plate(self) -> PlatePane | None:
        """The pane of the plate while the plate itself is shown, not its table or a layout."""
        pane = self.plate_pane
        if pane is None or self.current_layout_id is not None or not pane.plate_shown:
            return None
        return pane

    @property
    def has_plate(self) -> bool:
        """Whether the table shown has a plate."""
        return self.plate_pane is not None and self.current_layout_id is None

    def _connect_plate(self, pane: PlatePane) -> None:
        view = pane.view
        pane.message.connect(self.message)
        pane.plate_changed.connect(self.set_plate)
        pane.unit_requested.connect(self.change_unit)
        pane.selection_changed.connect(self.state_changed)
        pane.switched.connect(self.state_changed)
        pane.menu_requested.connect(lambda pos: self.well_menu().exec(pos))
        view.clear_requested.connect(self.clear_readings)
        view.copy_requested.connect(self.copy_readings)
        view.paste_requested.connect(self.paste_readings)

    def _sync_plate(self) -> None:
        """Show the plate as it is in the document (after any command, undo or redo)."""
        if self.plate_pane is not None and self._table_id is not None:
            plate = self.document.table(self._table_id).plate
            if plate is not None and plate is not self.plate_pane.plate:
                self.plate_pane.set_plate(plate)

    def set_plate(self, plate: Plate, summary: str) -> bool:
        """Change the plate and its table, as one undo step."""
        if self._table_id is None:
            return False
        command = SetPlate(self._table_id, plate, summary)
        if not self._execute(command):
            self._sync_plate()
            return False
        if command.dropped:
            n = command.dropped
            values = "1 value that you typed" if n == 1 else f"{n} values that you typed"
            self.message.emit(f"{values} in the table went with their rows. Undo brings them back.")
        return True

    def switch_plate(self) -> None:
        """Show the table instead of its plate, or the plate instead of the table."""
        if self.has_plate and self.plate_pane is not None:
            self.plate_pane.show_plate(not self.plate_pane.plate_shown)

    def switch_coloring(self) -> None:
        """Colour the wells by reading instead of by role, or back."""
        if (pane := self.shown_plate) is not None:
            pane.show_readings(not pane.view.by_reading)
            self.state_changed.emit()

    # --- new plate -------------------------------------------------------------------------

    def kept_layouts(self) -> list[KeptLayout]:
        """The plate layouts of the project, then those of all projects."""
        from curvis.ui.plate.dialogs import KeptLayout

        found = [KeptLayout(x, StyleLocation.PROJECT) for x in self.document.plate_layouts]
        return found + [KeptLayout(x, StyleLocation.SETTINGS) for x in self._plate_layouts()]

    def new_plate(self) -> bool:
        """Ask for the size, and add the plate and its table after the selected table."""
        from curvis.ui.plate.dialogs import NewPlateDialog

        dialog = NewPlateDialog(
            new_plate_name(self.document),
            [t.name for t in self.document.tables],
            self.kept_layouts(),
            self.ask_unit,
            self._widget(),
        )
        try:
            if not self._ask(dialog):
                return False
            table = plate_table(dialog.name, dialog.plate)
        finally:
            dialog.deleteLater()
        tables = self.document.tables
        at = (
            len(tables) if self._table_id is None else self.document.table_index(self._table_id) + 1
        )
        if not self._execute(AddTable(table, at)):
            return False
        if self.plate_pane is not None:
            self.plate_pane.view.setFocus()
        return True

    # --- the selected wells --------------------------------------------------------------------

    def set_well_role(self, role: WellRole) -> None:
        if (pane := self.shown_plate) is not None:
            pane.set_role(role)

    def number_samples(self) -> bool:
        from curvis.ui.plate.dialogs import NumberSamplesDialog

        pane = self.shown_plate
        if pane is None:
            return False
        dialog = NumberSamplesDialog(pane.plate, pane.view.block, self._widget())
        return self._fill_wells(dialog, "Number samples")

    def dilution_series(self) -> bool:
        from curvis.ui.plate.dialogs import DilutionSeriesDialog

        pane = self.shown_plate
        if pane is None:
            return False
        dialog = DilutionSeriesDialog(pane.plate, pane.view.block, self._widget())
        return self._fill_wells(dialog, "Dilution series")

    def _fill_wells(self, dialog: Any, what: str) -> bool:
        try:
            if not self._ask(dialog):
                return False
            plate, changes = dialog.plate, dialog.changes
            label = dialog.block.label(plate)
        finally:
            dialog.deleteLater()
        return bool(changes) and self.set_plate(plate.with_wells(changes), f"{what} in {label}")

    def clear_readings(self) -> bool:
        """Delete the readings of the selected wells; what is in the wells stays."""
        pane = self.shown_plate
        if pane is None:
            return False
        plate = pane.plate
        wells = [i for i in pane.wells if plate.readings[i] is not None]
        if not wells:
            return False
        summary = f"Clear readings in {pane.view.block.label(plate)}"
        return self.set_plate(plate.with_readings(dict.fromkeys(wells)), summary)

    def leave_out_wells(self) -> bool:
        """Leave the selected readings out, or use them again when all are left out."""
        pane = self.shown_plate
        if pane is None:
            return False
        plate = pane.plate
        wells = {i for i in pane.wells if plate.readings[i] is not None}
        if not wells:
            self.message.emit(NOTHING_LEFT_OUT)
            return False
        if wells <= plate.left_out:
            return self.use_wells()
        summary = f"Leave out {pane.view.block.label(plate)}"
        return self.set_plate(replace(plate, left_out=plate.left_out | wells), summary)

    def use_wells(self) -> bool:
        """Use the selected readings that were left out again."""
        pane = self.shown_plate
        if pane is None:
            return False
        plate = pane.plate
        if not plate.left_out & set(pane.wells):
            self.message.emit(NOTHING_TO_USE)
            return False
        summary = f"Use {pane.view.block.label(plate)} again"
        return self.set_plate(replace(plate, left_out=plate.left_out - set(pane.wells)), summary)

    def subtract_blank(self) -> None:
        """Subtract the mean blank, or stop doing so."""
        if (pane := self.shown_plate) is not None:
            pane.subtract.click()

    def copy_readings(self) -> None:
        """Copy the readings of the selected wells as a grid."""
        from PySide6.QtGui import QGuiApplication

        from curvis.ui.table.format import number_text

        if (pane := self.shown_plate) is None:
            return
        plate, block = pane.plate, pane.view.block
        rows = [
            [plate.readings[plate.index(r, c)] for c in range(block.left, block.right + 1)]
            for r in range(block.top, block.bottom + 1)
        ]
        lines = ["\t".join("" if y is None else number_text(y) for y in row) for row in rows]
        QGuiApplication.clipboard().setText("\n".join(lines))

    def paste_readings(self, text: str | None = None) -> bool:
        """Paste a grid of readings (default: from the clipboard) at the selected wells."""
        from PySide6.QtGui import QGuiApplication

        from curvis.data.plate_fill import GridError, pasted_readings

        if (pane := self.shown_plate) is None:
            return False
        if text is None:
            text = QGuiApplication.clipboard().text()
        plate, block = pane.plate, pane.view.block
        try:
            pasted = pasted_readings(plate, text, block.top, block.left)
        except GridError as exc:
            self.message.emit(str(exc))
            return False
        if not self.set_plate(plate.with_readings(pasted.readings), "Paste readings"):
            return False
        places = [plate.position(i) for i in pasted.readings]
        pane.view.select((block.top, block.left), max(places))
        pane.set_note(pasted_note(plate, pasted.not_numbers))
        return True

    # --- concentration unit -----------------------------------------------------------------

    def ask_unit(self) -> str | None:
        from curvis.ui.plate.dialogs import OtherUnitDialog

        dialog = OtherUnitDialog(self._widget())
        try:
            return dialog.unit if self._ask(dialog) else None
        finally:
            dialog.deleteLater()

    def change_unit(self, unit: str) -> bool:
        """Give the plate the concentration unit ``unit`` (empty: ask for it). When it has
        concentrations, ask whether to convert them."""
        from curvis.data.plate import with_unit
        from curvis.ui.plate.dialogs import ChangeUnitDialog

        pane = self.shown_plate
        new = unit or self.ask_unit()
        if pane is None or not new or new == pane.plate.unit:
            return False
        plate, convert = pane.plate, False
        if any(w.concentration for w in plate.wells):
            dialog = ChangeUnitDialog(plate, new, self._widget())
            try:
                if not self._ask(dialog):
                    return False
                convert = dialog.convert.isChecked()
            finally:
                dialog.deleteLater()
        return self.set_plate(with_unit(plate, new, convert=convert), f"Change unit to {new}")

    # --- saved plate layouts --------------------------------------------------------------------

    def save_plate_layout(self) -> bool:
        from curvis.core.plate_commands import find_layout, save_layout
        from curvis.ui.plate.dialogs import SavePlateLayoutDialog

        pane = self.shown_plate
        if pane is None or self._table_id is None:
            return False
        taken = {
            StyleLocation.PROJECT: [x.name for x in self.document.plate_layouts],
            StyleLocation.SETTINGS: [x.name for x in self._plate_layouts()],
        }
        name = self.document.table(self._table_id).name
        dialog = SavePlateLayoutDialog(name, taken, self._widget())
        try:
            if not self._ask(dialog):
                return False
            layout, place = pane.plate.layout(dialog.name), dialog.place
        finally:
            dialog.deleteLater()
        if place is StyleLocation.PROJECT:
            try:
                done = self._execute(save_layout(self.document, layout))
            except CommandError as exc:
                self.message.emit(str(exc))
                return False
        else:
            layouts = self._plate_layouts()
            old = find_layout(layouts, layout.name)
            if old is None:
                layouts.append(layout)
            else:
                new = replace(layout, id=old.id)
                layouts = [new if x.id == old.id else x for x in layouts]
            done = self._keep_layouts(layouts)
        if done:
            self.message.emit(f"Saved the plate layout “{layout.name}”.")
        return done

    def _keep_layouts(self, layouts: list[PlateLayout]) -> bool:
        if self._set_plate_layouts is None:
            return False
        self._set_plate_layouts(layouts)
        return True

    def apply_plate_layout(self, layout: PlateLayout) -> bool:
        """Put a saved layout on the plate; its readings stay."""
        pane = self.shown_plate
        if pane is None or len(layout.wells) != pane.plate.size:
            return False
        plate = pane.plate.with_layout(layout)
        return self.set_plate(plate, f"Apply plate layout '{layout.name}'")

    def fill_plate_layouts_menu(self, menu: QMenu) -> None:
        """The saved plate layouts, those for another plate size disabled."""
        kept = self.kept_layouts()
        pane = self.shown_plate
        menu.addSection("Apply to this plate").setEnabled(False)
        if not kept:
            menu.addAction("No saved plate layouts").setEnabled(False)
        for item in kept:
            text = item.layout.name.replace("&", "&&")
            action = menu.addAction(
                f"{text}\t{item.detail}",
                functools.partial(self.apply_plate_layout, item.layout),
            )
            fits = pane is not None and pane.plate.size == len(item.layout.wells)
            action.setEnabled(fits)
            if pane is not None and not fits:
                action.setToolTip(f"This plate has {pane.plate.size} wells")

    def manage_plate_layouts(self) -> None:
        """List the saved plate layouts, to rename or delete them."""
        from curvis.ui.plate.dialogs import ManagePlateLayoutsDialog

        dialog = ManagePlateLayoutsDialog(
            self.kept_layouts, self.rename_plate_layout, self.delete_plate_layout, self._widget()
        )
        try:
            self._exec_dialog(dialog)
        finally:
            dialog.deleteLater()

    def rename_plate_layout(self, kept: KeptLayout) -> bool:
        from curvis.core import rename_plate_layout
        from curvis.core.plate_commands import find_layout, layout_name_problem
        from curvis.ui.plate.dialogs import RenameDialog

        in_project = kept.place is StyleLocation.PROJECT
        layouts = self.document.plate_layouts if in_project else self._plate_layouts()

        def problem(name: str) -> str | None:
            other = find_layout([x for x in layouts if x.id != kept.layout.id], name)
            if other is not None:
                return f"There is already a plate layout called “{other.name}”."
            return layout_name_problem(name)

        dialog = RenameDialog(kept.layout.name, problem, self._widget())
        try:
            if not self._ask(dialog):
                return False
            name = dialog.name
        finally:
            dialog.deleteLater()
        if name == kept.layout.name:
            return False
        if in_project:
            return self._execute(rename_plate_layout(self.document, kept.layout.id, name))
        renamed = replace(kept.layout, name=name)
        return self._keep_layouts([renamed if x.id == renamed.id else x for x in layouts])

    def delete_plate_layout(self, kept: KeptLayout) -> bool:
        """Delete a saved plate layout after asking; plates that used it stay as they are."""
        from curvis.core import remove_plate_layout
        from curvis.ui.close_table_dialog import DeleteDialog

        in_project = kept.place is StyleLocation.PROJECT
        dialog = DeleteDialog(
            "Delete plate layout",
            f"Deleting “{kept.layout.name}” removes the plate layout. "
            "Plates that used it stay as they are.",
            "Delete plate layout",
            parent=self._widget(),
        )
        if not in_project:
            dialog.undo_hint.setText("It is kept in the Settings, so Undo cannot bring it back.")
        try:
            if not self._ask(dialog):
                return False
        finally:
            dialog.deleteLater()
        if in_project:
            return self._execute(remove_plate_layout(self.document, kept.layout.id))
        return self._keep_layouts([x for x in self._plate_layouts() if x.id != kept.layout.id])

    # --- context menu -----------------------------------------------------------------------------

    def well_menu(self) -> QMenu:
        """The menu of the selected wells."""
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self._widget())
        pane = self.shown_plate
        if pane is None:
            return menu
        for role in WellRole:
            if role is not WellRole.EMPTY:
                menu.addAction(role.label, functools.partial(self.set_well_role, role))
        menu.addAction("Empty", lambda: self.set_well_role(WellRole.EMPTY))
        menu.addSeparator()
        menu.addAction("&Number samples…", self.number_samples)
        menu.addAction("&Dilution series…", self.dilution_series)
        menu.addSeparator()
        menu.addAction("&Copy readings", self.copy_readings)
        menu.addAction("&Paste readings", self.paste_readings)
        menu.addAction("C&lear readings", self.clear_readings)
        menu.addSeparator()
        plate, wells = pane.plate, set(pane.wells)
        can = any(plate.readings[i] is not None and i not in plate.left_out for i in wells)
        menu.addAction("Leave &out", self.leave_out_wells).setEnabled(can)
        menu.addAction("Use &again", self.use_wells).setEnabled(bool(wells & plate.left_out))
        return menu
