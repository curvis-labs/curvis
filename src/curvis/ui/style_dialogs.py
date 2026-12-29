"""Dialogs for saved styles (Match style, docs/DESIGN.md section 13).

- :class:`SaveStyleDialog`: *Name*, and *Keep in* this project or all projects. A name
  used in that place asks to replace it (OK reads *Replace*).
- :class:`EditStyleDialog`: the Format dialog (section 12) for a saved style, titled
  "Edit style · <name>", without the options a style does not hold, with *Preview with*
  above the preview, *Export…* at the left of the button row and *Save* as OK. Its
  *Series* tab lists the style's series in order and ends with a dim row "Further
  series continue the pattern".
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from curvis.analysis.result import DEFAULT_P_DISPLAY, PDisplay, Result
from curvis.charts.builder import graph_series_names
from curvis.charts.colors import ColorScheme
from curvis.charts.spec import (
    ChartFamily,
    ChartSpec,
    ErrorBars,
    SeriesSpec,
    YAxis,
    fill_fits,
)
from curvis.charts.style import (
    ALL_PARTS,
    MAX_STYLE_NAME,
    STYLE_FILE_SUFFIX,
    Y2,
    GraphStyle,
    SavedStyle,
    SeriesStyle,
    StyleLocation,
    apply_style,
    extract_style,
    find_style,
    number_axes,
    slot_style,
    style_file_json,
)
from curvis.compute import Scheduler
from curvis.core import Document
from curvis.ui.dialogs import (
    DialogSkeleton,
    Severity,
    buddy_label,
    form_layout,
    secondary_label,
    size_simple,
)
from curvis.ui.format_dialog import ANNOTATIONS, FormatDialog

STYLE_FILTER = f"Curvis styles (*{STYLE_FILE_SUFFIX})"
PATTERN_NOTE = "Further series continue the pattern"
SLOT = "slot:"
"""Sources of the style's series in the Edit style dialog."""
ERROR_SLOT = "error-column"
SERIES_SECTION = 2
SERIES_DESCRIPTION = (
    "Symbols, lines and error bars of each series. Series are matched by name first, "
    "then by position."
)


def write_style_file(saved: SavedStyle, path: Path) -> None:
    """Write ``saved`` to a ``.cvstyle`` file."""
    text = json.dumps(style_file_json(saved), indent=2, ensure_ascii=False)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.replace(path)


def ask_export_path(parent: QWidget, saved: SavedStyle, folder: Path | None = None) -> Path | None:
    start = (folder or Path.home()) / f"{saved.name}{STYLE_FILE_SUFFIX}"
    path, _ = QFileDialog.getSaveFileName(parent, "Export style", str(start), STYLE_FILTER)
    if not path:
        return None
    chosen = Path(path)
    return chosen if chosen.suffix else chosen.with_suffix(STYLE_FILE_SUFFIX)


def ask_import_path(parent: QWidget, folder: Path | None = None) -> Path | None:
    path, _ = QFileDialog.getOpenFileName(
        parent, "Import style", str(folder or Path.home()), STYLE_FILTER
    )
    return Path(path) if path else None


# --- Save style --------------------------------------------------------------------------


class SaveStyleDialog(QDialog):
    """Name a style and choose where it is kept.

    ``taken`` gives the names already used in each place. ``origin`` is a secondary line
    ("From XY graph 1 · Dose response.").
    """

    def __init__(
        self,
        name: str,
        taken: Mapping[StyleLocation, Sequence[str]],
        *,
        origin: str = "",
        location: StyleLocation = StyleLocation.PROJECT,
        title: str = "Save style",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self._taken = taken
        self.skeleton = DialogSkeleton(self, "Save")
        form = form_layout()
        self.name_edit = QLineEdit(name)
        self.name_edit.setMaxLength(MAX_STYLE_NAME)
        form.addRow(buddy_label("&Name", self.name_edit), self.name_edit)
        places = QVBoxLayout()
        self.project = QRadioButton("&This project")
        self.project.setToolTip("Saved in the project file, so it travels with the project")
        self.settings = QRadioButton("&All projects (Settings)")
        self.settings.setToolTip("Kept in the Settings, like palettes")
        group = QButtonGroup(self)
        for button in (self.project, self.settings):
            group.addButton(button)
            places.addWidget(button)
        (self.project if location is StyleLocation.PROJECT else self.settings).setChecked(True)
        form.addRow(QLabel("Keep in"), places)
        self.skeleton.body.addLayout(form)
        if origin:
            self.origin = secondary_label(origin)
            self.skeleton.body.addWidget(self.origin)
        self.name_edit.textChanged.connect(lambda _t: self._check())
        group.buttonToggled.connect(lambda *_: self._check())
        self._check()
        size_simple(self)
        self.name_edit.selectAll()
        self.name_edit.setFocus()

    @property
    def name(self) -> str:
        return " ".join(self.name_edit.text().split())

    @property
    def location(self) -> StyleLocation:
        return StyleLocation.PROJECT if self.project.isChecked() else StyleLocation.SETTINGS

    @property
    def replaces(self) -> bool:
        """Whether a style of that name is kept there already (saving replaces it)."""
        key = self.name.casefold()
        return any(" ".join(n.split()).casefold() == key for n in self._taken[self.location])

    def _check(self) -> None:
        ok = self.skeleton.ok_button
        assert ok is not None
        if not self.name:
            self.skeleton.set_problem("Enter a name for the style.")
            ok.setText("Save")
            return
        self.skeleton.set_problem(None)
        if self.replaces:
            place = "this project" if self.location is StyleLocation.PROJECT else "the Settings"
            self.skeleton.set_status(
                f"A style called “{self.name}” is kept in {place}. Saving replaces it.",
                Severity.WARNING,
            )
            ok.setText("Replace")
        else:
            self.skeleton.feedback.clear()
            ok.setText("Save")


# --- Edit style --------------------------------------------------------------------------


def _slot_spec(look: SeriesStyle, index: int, legend: bool = True) -> SeriesSpec:
    error = look.error_bars
    return SeriesSpec(
        source=f"{SLOT}{index}",
        color=look.color,
        symbol=look.symbol,
        size=look.size,
        line_style=look.line_style,
        line_width=look.line_width,
        error_bars=error,
        error_column=ERROR_SLOT if error is ErrorBars.ERROR_COLUMN else None,
        error_style=look.error_style,
        fill=look.fill,
        in_legend=legend,
    )


def style_spec(graph: ChartSpec, names: Mapping[str, str], style: GraphStyle) -> ChartSpec:
    """``graph`` with ``style`` on it, and the style's series in place of the graph's
    (what the Edit style dialog edits)."""
    shown = apply_style(graph, style, ALL_PARTS, names).spec
    if shown.family is ChartFamily.HEAT_MAP:
        return shown  # its series have no style
    series = style.series or (slot_style(style, 0),)
    slots = tuple(_slot_spec(s, i) for i, s in enumerate(series))
    y2_axis = shown.y2_axis
    if Y2 in style.number_axes:
        # A series on the right-hand Y axis, so that the dialog offers its options: the last
        # one, and any whose fill the left one cannot draw.
        y2_axis = style.y2_axis
        right = [replace(s, axis=YAxis.RIGHT) for s in slots]
        can = [i for i, s in enumerate(right) if fill_fits(s, shown.y_axis, y2_axis)]
        must = {i for i, s in enumerate(slots) if not fill_fits(s, shown.y_axis, y2_axis)}
        chosen = must | set(can[-1:])
        slots = tuple(right[i] if i in chosen else s for i, s in enumerate(slots))
    return replace(shown, series=slots, overlays=(), y2_axis=y2_axis)


class EditStyleDialog(FormatDialog):
    """Edit the look a saved style holds, drawn on a graph of the project.

    ``graphs`` are the graphs *Preview with* offers (id, name); with none, a sample
    graph is drawn (``sample``: a document with one graph). ``preview`` is the graph
    shown first. :meth:`edited_style` is the edited style.
    """

    def __init__(
        self,
        document: Document,
        saved: SavedStyle,
        graphs: Sequence[tuple[str, str]],
        *,
        preview: str | None = None,
        sample: Callable[[GraphStyle], Document] | None = None,
        scheduler: Scheduler | None = None,
        results: Mapping[str, Result] | None = None,
        palettes: Sequence[ColorScheme] = (),
        p_display: PDisplay = DEFAULT_P_DISPLAY,
        export: Callable[[SavedStyle], object] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self.saved = saved
        self._base = saved.style
        """What the dialog keeps of the style that the graph drawn cannot show (an X axis
        on a bar graph, comparison labels without comparisons)."""
        # The legend, frame and series of a heat map are other things than those of the
        # other graphs, so its style is shown on heat maps only.
        heat = saved.style.of_heat_map
        graphs = [
            (g, name)
            for g, name in graphs
            if (document.graph(g).family is ChartFamily.HEAT_MAP) == heat
        ]
        self._choices = graphs
        self._export = export
        if self._choices:
            self._source_doc = document
            ids = [g for g, _ in graphs]
            graph_id = preview if preview is not None and preview in ids else ids[0]
        else:
            assert sample is not None, "a sample graph is needed when there is no graph"
            self._source_doc = sample(saved.style)
            graph_id = self._source_doc.graphs[0].id
        self._slot_names = [s.name for s in saved.style.series] or [""]
        self._preview_graph = self._source_doc.graph(graph_id)
        scratch = self._scratch(self._preview_graph)
        self._updating = False
        super().__init__(
            scratch,
            self._preview_graph.id,
            scheduler=scheduler,
            results=results,
            palettes=palettes,
            parent=parent,
            p_display=p_display,
        )
        self.setWindowTitle(f"Edit style · {saved.name}")
        ok = self.skeleton.ok_button
        assert ok is not None
        ok.setText("Save")
        self._hide_graph_options()
        self.set_section(0)
        self.font_combo.setFocus()

    # --- the graph drawn -----------------------------------------------------------------

    def _results_document(self) -> Document:
        return self._source_doc

    def _scratch(self, graph: ChartSpec) -> Document:
        """A document holding ``graph`` with the style's series in place of its own (the
        Format dialog edits that; nothing is changed in the project)."""
        source = self._source_doc
        names = graph_series_names(source.table(graph.table_id), graph)
        spec = style_spec(graph, names, self._current_style() if self._has_spec() else self._base)
        return Document(
            name=source.name,
            tables=list(source.tables),
            analyses=list(source.analyses),
            graphs=[spec],
        )

    def _has_spec(self) -> bool:
        return hasattr(self, "spec")

    def _series_names(self) -> dict[str, str]:
        return {f"{SLOT}{i}": name or f"Series {i + 1}" for i, name in enumerate(self._slot_names)}

    def _shows_eyes(self) -> bool:
        return False

    def _offers_right_axis(self) -> bool:
        return False  # which series are on it is each graph's own

    def _preview_spec(self) -> ChartSpec:
        graph = self._preview_graph
        names = graph_series_names(self._source_doc.table(graph.table_id), graph)
        return apply_style(graph, self._current_style(), ALL_PARTS, names).spec

    def _current_style(self) -> GraphStyle:
        """The style as edited so far."""
        spec = self.spec
        heat = spec.family is ChartFamily.HEAT_MAP  # its series are not the style's
        names = {} if heat else {s.source: self._slot_names[i] for i, s in enumerate(spec.series)}
        found = extract_style(spec, names)
        base = self._base
        roles = number_axes(spec)
        x_axis = found.x_axis if "x" in roles else base.x_axis
        y_axis = found.y_axis if "y" in roles else base.y_axis
        y2_axis = found.y2_axis if Y2 in roles else base.y2_axis
        shows = spec.comparisons is not None
        return replace(
            found,
            variant=base.variant,
            number_axes=base.number_axes | roles,
            x_axis=x_axis,
            y_axis=y_axis,
            y2_axis=y2_axis,
            series=() if heat else found.series,
            p_label=found.p_label if shows else base.p_label,
            show_ns=found.show_ns if shows else base.show_ns,
            has_comparisons=base.has_comparisons or shows,
            annotations=base.annotations,
        )

    def edited_style(self) -> GraphStyle:
        """The edited style."""
        return self._current_style()

    @property
    def changed(self) -> bool:
        return self.edited_style() != self.saved.style

    # --- building ------------------------------------------------------------------------

    def _build(self) -> None:
        super()._build()
        self.preview_with = QComboBox()
        self.preview_with.setAccessibleName("Preview with")
        if self._choices:
            for graph_id, name in self._choices:
                self.preview_with.addItem(name, graph_id)
            self.preview_with.setCurrentIndex(
                max(0, self.preview_with.findData(self._preview_graph.id))
            )
        else:
            self.preview_with.addItem("A sample graph", self._preview_graph.id)
            self.preview_with.setEnabled(False)
            self.preview_with.setToolTip("The project has no graph yet")
        row = QHBoxLayout()
        row.addWidget(buddy_label("Preview with", self.preview_with))
        row.addWidget(self.preview_with, 1)
        box = self.preview.parentWidget()
        assert box is not None
        box_layout = box.layout()
        assert isinstance(box_layout, QVBoxLayout)
        box_layout.insertLayout(0, row)
        self.note = secondary_label(
            "Saving changes this style only. Graphs that matched it before keep their look."
        )
        self.note.setWordWrap(True)
        box_layout.addWidget(self.note)
        self.export_button = QPushButton("Export…")
        self.export_button.setToolTip(f"Save the style to a {STYLE_FILE_SUFFIX} file to share")
        self.export_button.setEnabled(self._export is not None)
        self.skeleton.add_secondary(self.export_button)
        self.export_button.clicked.connect(self._on_export)
        self.preview_with.activated.connect(lambda _i: self._on_preview_chosen())
        # The style's series: added and removed here, not from the table.
        self.add_button.setMenu(None)  # type: ignore[arg-type]  # Qt takes None
        self.add_button.setText("&Add series")
        self.add_button.clicked.connect(self.add_slot)
        self.series_list.itemChanged.connect(self._on_slot_renamed)

    def _hide_graph_options(self) -> None:
        """Leave out what a style does not hold: names, titles, the graph type and its
        data options, axis titles and ranges, legend entries."""
        rows: list[QWidget] = [
            self.name_edit,
            self.title_field,
            self.type_combo,
            self.anova_combo,
            self.show_bands,
            self.grouping,
            self.show_points,
            self.violin_trim,
            *self.values.widgets,
            *self.cells.widgets,
            self.bins_label,
            self.bin_width_label,
            self.axis_title_field,
            self.label_field,
        ]
        for form in self.findChildren(QFormLayout):
            for widget in rows:
                if form.indexOf(widget) >= 0:
                    form.setRowVisible(widget, False)
            for i in range(form.rowCount()):
                label = form.itemAt(i, QFormLayout.ItemRole.LabelRole)
                shown = label.widget() if label is not None else None
                if isinstance(shown, QLabel) and shown.buddy() is self.axis_from:
                    form.setRowVisible(i, False)
        # The annotations of the graph drawn are not the style's. It keeps the looks it has.
        self.tabs.setTabVisible(ANNOTATIONS, False)
        self.tabs.setTabVisible(SERIES_SECTION, not self._base.of_heat_map)
        for hidden in (self.axis_labels, self.in_legend):
            hidden.setVisible(False)

    def _on_section_changed(self, section: int) -> None:
        super()._on_section_changed(section)
        if section == SERIES_SECTION:
            self.description.setText(SERIES_DESCRIPTION)

    def _show_variant_options(self) -> None:
        super()._show_variant_options()
        if hasattr(self, "preview_with"):
            self._hide_graph_options()

    # --- series --------------------------------------------------------------------------

    def _fill_series_list(self, selected: Sequence[str] | None = None) -> None:
        super()._fill_series_list(selected)
        with QSignalBlocker(self.series_list):
            for i in range(self.series_list.count()):
                item = self.series_list.item(i)
                source = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(source, str) and source.startswith(SLOT):
                    index = int(source[len(SLOT) :])
                    item.setText(self._slot_names[index] or f"Series {index + 1}")
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip("The name of the series it came from. Double-click to rename.")
            note = QListWidgetItem(PATTERN_NOTE)
            note.setFlags(Qt.ItemFlag.NoItemFlags)
            self.series_list.addItem(note)

    def _on_slot_renamed(self, item: QListWidgetItem) -> None:
        source = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(source, str) or not source.startswith(SLOT):
            return
        index = int(source[len(SLOT) :])
        name = " ".join(item.text().split())
        self._slot_names[index] = name
        self._names = self._series_names()
        self._refresh_preview()

    def _error_choices(self, styles: Sequence[SeriesSpec]) -> list[ErrorBars]:
        choices = super()._error_choices(styles)
        choices = [c for c in choices if c is not ErrorBars.ERROR_COLUMN]
        if styles and all(s.error_bars is ErrorBars.ERROR_COLUMN for s in styles):
            choices.append(ErrorBars.ERROR_COLUMN)
        return choices

    def _missing_sources(self) -> list[str]:
        return ["new"]  # a series can always be added

    def _fill_add_menu(self) -> None:
        return

    def add_slot(self) -> None:
        """Add a series at the end of the style, the next in its pattern."""
        style = self._current_style()
        index = len(self.spec.series)
        look = slot_style(style, index)
        self._slot_names.append("")
        self._names = self._series_names()
        spec = replace(self.spec, series=(*self.spec.series, _slot_spec(look, index)))
        self._apply(spec)
        self._fill_series_list([f"{SLOT}{index}"])

    def remove_selected(self) -> None:
        chosen = set(self.selected_sources())
        keep = [i for i, s in enumerate(self.spec.series) if s.source not in chosen]
        if not keep or not chosen:
            return
        self._renumber([self.spec.series[i] for i in keep], [self._slot_names[i] for i in keep])
        self._fill_series_list([f"{SLOT}0"])

    def move_selected(self, by: int) -> None:
        chosen = set(self.selected_sources())
        order = list(range(len(self.spec.series)))
        if not chosen:
            return
        picked = [i for i in order if self.spec.series[i].source in chosen]
        if (by < 0 and min(picked) == 0) or (by > 0 and max(picked) == len(order) - 1):
            return
        sequence = sorted(picked, reverse=by > 0)
        for i in sequence:
            order[i], order[i + by] = order[i + by], order[i]
        self._renumber([self.spec.series[i] for i in order], [self._slot_names[i] for i in order])
        moved = [f"{SLOT}{order.index(i)}" for i in picked]
        self._fill_series_list(moved)

    def _renumber(self, series: Sequence[SeriesSpec], names: Sequence[str]) -> None:
        self._slot_names = list(names)
        self._names = self._series_names()
        renamed = tuple(replace(s, source=f"{SLOT}{i}") for i, s in enumerate(series))
        self._apply(replace(self.spec, series=renamed))

    def _update_series_buttons(self) -> None:
        super()._update_series_buttons()
        self.add_button.setEnabled(True)
        self.add_button.setToolTip("Add a series to the style, the next in its pattern")

    # --- preview with --------------------------------------------------------------------

    def _on_preview_chosen(self) -> None:
        graph_id = self.preview_with.currentData()
        if not isinstance(graph_id, str) or graph_id == self._preview_graph.id:
            return
        style = self._current_style()
        self._base = style
        graph = self._source_doc.graph(graph_id)
        names = graph_series_names(self._source_doc.table(graph.table_id), graph)
        spec = style_spec(graph, names, style)
        self._slot_names = [s.name for s in style.series] or [""]
        self._preview_graph = graph
        self.original = spec
        self.table = self._source_doc.table(graph.table_id)
        self.spec = spec
        self._data = None
        self._data_key = None
        self._names = self._series_names()
        self._load()
        self._hide_graph_options()
        self._load_axis()
        self._refresh_preview()
        self._show_problem()

    def _on_export(self) -> None:
        if self._export is not None:
            self._export(replace(self.saved, style=self.edited_style()))


__all__ = (
    "EditStyleDialog",
    "PickStyleDialog",
    "SaveStyleDialog",
    "ask_export_path",
    "ask_import_path",
    "style_spec",
    "unique_name",
    "write_style_file",
)


def unique_name(name: str, taken: Sequence[str]) -> str:
    """``name``, or ``name 2``, ``name 3`` … when a style is called that already."""
    styles = [SavedStyle(n, GraphStyle()) for n in taken]
    if find_style(styles, name) is None:
        return name
    n = 2
    while find_style(styles, f"{name} {n}") is not None:
        n += 1
    return f"{name} {n}"


class PickStyleDialog(QDialog):
    """Pick a saved style (Graph menu, Edit style…): each with where it is kept."""

    def __init__(
        self,
        styles: Sequence[tuple[SavedStyle, StyleLocation]],
        *,
        title: str = "Edit style",
        ok_text: str = "Edit…",
        parent: QWidget | None = None,
    ) -> None:
        from PySide6.QtWidgets import QListWidget

        super().__init__(parent)
        self.setWindowTitle(title)
        self._styles = list(styles)
        self.skeleton = DialogSkeleton(self, ok_text)
        self.list = QListWidget()
        for saved, where in self._styles:
            item = QListWidgetItem(f"{saved.name}  ({where.label})")
            self.list.addItem(item)
        label = buddy_label("&Saved styles", self.list)
        self.skeleton.body.addWidget(label)
        self.skeleton.body.addWidget(self.list, 1)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        if self._styles:
            self.list.setCurrentRow(0)
        self.list.currentRowChanged.connect(lambda _r: self._check())
        self._check()
        size_simple(self)

    def _check(self) -> None:
        self.skeleton.set_problem(None if self.picked() is not None else "Pick a style.")

    def picked(self) -> tuple[SavedStyle, StyleLocation] | None:
        row = self.list.currentRow()
        return self._styles[row] if 0 <= row < len(self._styles) else None
