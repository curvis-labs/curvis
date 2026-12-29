"""Match style and saved styles, for the document tab.

:class:`StyleActions` is mixed into :class:`curvis.ui.document_tab.DocumentTab`. It
opens the Match style dialog and runs the saved-style actions (save, edit, import,
export, rename and delete) for styles kept in the project (undoable commands) and in the
Settings (``styles`` / ``set_styles``, like palettes).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from curvis.charts.style import (
    GraphStyle,
    SavedStyle,
    StyleLocation,
    find_style,
    style_from_file_json,
)
from curvis.core import CommandError, Document

if TYPE_CHECKING:
    from PySide6.QtWidgets import QDialog, QWidget

    from curvis.ui.match_style_dialog import MatchStyleDialog

NO_STYLES = "There is no saved style yet. Save one in the Match style dialog."


def sample_document(style: GraphStyle) -> Document:
    """A sample graph of the family the style came from, for *Edit style* in a project
    without graphs."""
    from curvis.charts.builder import variant_problem, with_variant
    from curvis.charts.spec import ChartFamily
    from curvis.samples import group_comparison, xy_replicates

    family = style.variant.family
    if family is ChartFamily.HEAT_MAP:
        from curvis.charts.builder import default_spec

        doc = group_comparison()
        doc.graphs[:] = [default_spec(doc.tables[0], family)]
        return doc
    doc = group_comparison() if family is ChartFamily.BAR else xy_replicates()
    graph = doc.graphs[0]
    table = doc.tables[0]
    if family is ChartFamily.BAR and variant_problem(table, style.variant, graph) is None:
        doc.graphs[0] = with_variant(graph, style.variant, table)
    return doc


class StyleActions:
    """The document tab's Match style actions (a mixin: it reads the tab's document,
    engines, scheduler and settings callables)."""

    document: Document
    _styles: Callable[[], list[SavedStyle]]
    _set_styles: Callable[[list[SavedStyle]], None] | None
    _last_match_source: str | None
    _style_folder: Path | None

    # provided by DocumentTab
    if TYPE_CHECKING:
        message: Any
        scheduler: Any
        graph_engine: Any
        analysis_engine: Any
        _p_display: Any
        _palettes: Callable[[], Sequence[Any]]

        @property
        def current_graph_id(self) -> str | None: ...
        @property
        def current_layout(self) -> Any: ...

        def _exec_dialog(self, dialog: QDialog) -> int: ...

    def _widget(self) -> QWidget:
        from PySide6.QtWidgets import QWidget

        assert isinstance(self, QWidget)
        return self

    # --- where styles are kept -----------------------------------------------------------

    def saved_styles(self) -> list[tuple[SavedStyle, StyleLocation]]:
        """Every saved style: those in all projects, then the project's."""
        found = [(s, StyleLocation.SETTINGS) for s in self._styles()]
        return found + [(s, StyleLocation.PROJECT) for s in self.document.styles]

    def _taken(self) -> dict[StyleLocation, list[str]]:
        return {
            StyleLocation.PROJECT: [s.name for s in self.document.styles],
            StyleLocation.SETTINGS: [s.name for s in self._styles()],
        }

    def store_style(
        self, name: str, style: GraphStyle, where: StyleLocation, *, imported: bool = False
    ) -> SavedStyle | None:
        """Keep ``style`` as ``name`` in ``where``, replacing a style of that name."""
        if where is StyleLocation.PROJECT:
            from curvis.core import add_style, save_style

            try:
                if imported:
                    command = add_style(self.document, SavedStyle(name, style))
                else:
                    command = save_style(self.document, name, style)
                self.document.execute(command)
            except CommandError as exc:
                self.message.emit(str(exc))
                return None
            return find_style(self.document.styles, name)
        if self._set_styles is None:
            return None
        styles = self._styles()
        old = find_style(styles, name)
        if old is not None:
            saved = replace(old, name=name, style=style)
            styles = [saved if s.id == old.id else s for s in styles]
        else:
            saved = SavedStyle(name, style)
            styles.append(saved)
        self._set_styles(styles)
        return saved

    # --- actions -------------------------------------------------------------------------

    def save_style_as(self, style: GraphStyle, name: str, origin: str = "") -> SavedStyle | None:
        """Ask for a name and a place, then keep ``style`` there."""
        from curvis.ui.style_dialogs import SaveStyleDialog

        dialog = SaveStyleDialog(
            name,
            self._taken(),
            origin=f"From {origin}." if origin else "",
            parent=self._widget(),
        )
        try:
            if not self._exec_dialog(dialog):
                return None
            return self.store_style(dialog.name, style, dialog.location)
        finally:
            dialog.deleteLater()

    def edit_saved_style(self, saved: SavedStyle, where: StyleLocation) -> SavedStyle | None:
        """Open ``saved`` in the Format dialog; Save stores the change (one undo step for
        a project style). Graphs that matched it earlier keep their look."""
        from curvis.core import edit_style, graph_names
        from curvis.ui.style_dialogs import EditStyleDialog

        graphs: list[tuple[str, str]] = []
        for table in self.document.all_tables:
            names = graph_names(self.document, table.id)
            graphs += [
                (g.id, f"{names[g.id]} · {self.document.table_label(table.id)}")
                for g in self.document.graphs_of(table.id)
            ]
        engine = self.analysis_engine
        dialog = EditStyleDialog(
            self.document,
            saved,
            graphs,
            preview=self.current_graph_id,
            sample=sample_document,
            scheduler=self.scheduler,
            results=engine.results if engine is not None else {},
            palettes=self._palettes(),
            p_display=self._p_display,
            export=self.export_style,
            parent=self._widget(),
        )
        try:
            if not self._exec_dialog(dialog) or not dialog.changed:
                return None
            style = dialog.edited_style()
        finally:
            dialog.deleteLater()
        edited = replace(saved, style=style)
        if where is StyleLocation.PROJECT:
            try:
                self.document.execute(edit_style(self.document, saved.id, style))
            except CommandError as exc:
                self.message.emit(str(exc))
                return None
        elif self._set_styles is not None:
            self._set_styles([edited if s.id == saved.id else s for s in self._styles()])
        return edited

    def edit_style(self) -> bool:
        """Graph menu, *Edit style…*: pick a saved style, then edit it."""
        from curvis.ui.style_dialogs import PickStyleDialog

        styles = self.saved_styles()
        if not styles:
            self.message.emit(NO_STYLES)
            return False
        picked = styles[0] if len(styles) == 1 else None
        if picked is None:
            dialog = PickStyleDialog(styles, parent=self._widget())
            try:
                if not self._exec_dialog(dialog):
                    return False
                picked = dialog.picked()
            finally:
                dialog.deleteLater()
        if picked is None:
            return False
        return self.edit_saved_style(*picked) is not None

    def import_style(self) -> tuple[SavedStyle, StyleLocation] | None:
        """Open a ``.cvstyle`` file and ask where to keep it."""
        from curvis.ui import style_dialogs
        from curvis.ui.style_dialogs import SaveStyleDialog

        path = style_dialogs.ask_import_path(self._widget(), self._style_folder)
        if path is None:
            return None
        self._style_folder = path.parent
        try:
            found = style_from_file_json(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            self.message.emit(f"'{path.name}' could not be imported: {exc}.")
            return None
        dialog = SaveStyleDialog(
            found.name,
            self._taken(),
            origin=f"From {path.name}.",
            title="Import style",
            parent=self._widget(),
        )
        try:
            if not self._exec_dialog(dialog):
                return None
            name, where = dialog.name, dialog.location
        finally:
            dialog.deleteLater()
        saved = self.store_style(name, found.style, where, imported=True)
        if saved is None:
            return None
        self.message.emit(f"Imported style '{saved.name}'.")
        return saved, where

    def import_style_action(self) -> bool:
        return self.import_style() is not None

    def export_style(self, saved: SavedStyle) -> bool:
        """Write ``saved`` to a ``.cvstyle`` file to share."""
        from curvis.ui import style_dialogs

        path = style_dialogs.ask_export_path(self._widget(), saved, self._style_folder)
        if path is None:
            return False
        self._style_folder = path.parent
        try:
            style_dialogs.write_style_file(saved, path)
        except OSError as exc:
            self.message.emit(f"The style could not be exported: {exc.strerror or exc}.")
            return False
        self.message.emit(f"Exported style '{saved.name}' to {path.name}.")
        return True

    def confirm_delete_style(self, saved: SavedStyle, where: StyleLocation) -> bool:
        from curvis.ui.close_table_dialog import DeleteDialog

        dialog = DeleteDialog(
            "Delete style",
            f"Deleting “{saved.name}” removes the style. Graphs that matched it keep their look.",
            "Delete style",
            parent=self._widget(),
        )
        if where is StyleLocation.SETTINGS:
            dialog.undo_hint.setText("It is kept in the Settings, so Undo cannot bring it back.")
        try:
            return bool(self._exec_dialog(dialog))
        finally:
            dialog.deleteLater()

    def match_style_dialog(self, graph_id: str | None = None) -> MatchStyleDialog:
        from curvis.ui.match_style_dialog import MatchStyleDialog

        engine = self.graph_engine
        results = self.analysis_engine.results if self.analysis_engine is not None else {}
        return MatchStyleDialog(
            self.document,
            graph_id or self.current_graph_id,
            latest=engine.data if engine is not None else {},
            results=results,
            p_display=self._p_display,
            scheduler=self.scheduler,
            settings_styles=self._styles,
            set_settings_styles=self._set_styles,
            last_source=self._last_match_source,
            save_style=self.save_style_as,
            edit=self.edit_saved_style,
            import_style=self.import_style,
            export=self.export_style,
            delete=self.confirm_delete_style,
            parent=self._widget(),
        )

    def match_style(self, graph_id: str | None = None) -> bool:
        """Open the Match style dialog; *Match* changes the ticked graphs in one undo
        step."""
        from curvis.core import match_graphs

        if not self.document.graphs:
            return False
        layout = self.current_layout
        dialog = self.match_style_dialog(graph_id)
        if layout is not None and graph_id is None:
            dialog.set_ticked(layout.graph_ids)  # the graphs of the layout shown
        try:
            if not self._exec_dialog(dialog) or dialog.plan is None:
                return False
            source = dialog.source()
            self._last_match_source = source[1] if source is not None else None
            try:
                self.document.execute(
                    match_graphs(self.document, dialog.plan.specs, dialog.source_label())
                )
            except CommandError as exc:
                self.message.emit(str(exc))
                return False
            return True
        finally:
            dialog.deleteLater()
