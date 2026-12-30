"""The main toolbar and the table toolbar (SPEC.md; docs/DESIGN.md, section 7; mockup
``docs/mockups/toolbars.html``).

- Both sit in one row under the menu bar, fixed in place. The main toolbar always
  shows; the table toolbar shows while a table is shown, the plate toolbar while a plate
  is, and the layout toolbar while a layout is.
- Every button is a registered action (the same ``QAction`` as the menu item and the
  command palette entry); this module only places them.
- Main toolbar: icons only, the tooltip gives the name and shortcut. Table toolbar:
  icon with the menu text beside it (without "&" and "…").
- A disabled button's tooltip says why (:func:`set_tooltips`).
- Buttons that do not fit move into Qt's overflow menu (»), in order.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMainWindow, QToolBar, QToolButton

from curvis import ole
from curvis.ui.actions import ActionRegistry, RegisteredAction
from curvis.ui.theme import TOOL_BUTTON_HEIGHT as BUTTON_HEIGHT
from curvis.ui.toolbar_icons import ICON_SIZE, toolbar_icon

__all__ = [
    "BUTTON_HEIGHT",
    "build_layout_toolbar",
    "build_main_toolbar",
    "build_plate_toolbar",
    "build_table_toolbar",
    "graph_panel_actions",
    "layout_actions",
    "results_panel_actions",
    "set_tooltips",
]


@dataclass(frozen=True)
class Button:
    action_id: str
    icon: str
    name: str = ""
    """Tooltip name, when it differs from the menu text (e.g. "Save project")."""


SEPARATOR = None

MAIN_BUTTONS: tuple[Button | None, ...] = (
    Button("file.new", "new_project", "New project"),
    Button("file.open", "open_project", "Open project"),
    Button("file.save", "save_project", "Save project"),
    SEPARATOR,
    Button("edit.undo", "undo", "Undo"),
    Button("edit.redo", "redo", "Redo"),
)
TABLE_BUTTONS: tuple[Button | None, ...] = (
    Button("file.import", "import_data"),
    SEPARATOR,
    Button("table.add_column", "add_column"),
    Button("table.group", "group_as_replicates"),
    Button("table.set_category", "set_category"),
    Button("table.calculate", "calculate"),
    SEPARATOR,
    Button("graph.plot", "plot"),
    Button("analyze.analyze", "analyze"),
)
PLATE_BUTTONS: tuple[Button | None, ...] = (
    Button("plate.number_samples", "number_samples"),
    Button("plate.dilution_series", "dilution_series"),
    Button("plate.leave_out", "leave_out"),
    SEPARATOR,
    Button("plate.layouts", "plate_layouts"),
    SEPARATOR,
    Button("graph.plot", "plot"),
    Button("analyze.analyze", "analyze"),
)
"""The plate toolbar, in place of the table toolbar while a plate is shown."""
LAYOUT_BUTTONS: tuple[Button | None, ...] = (
    Button("layout.page", "page_setup"),
    SEPARATOR,
    Button("layout.letters", "letters", "Letters"),
    Button("layout.annotate", "annotate", "Annotate"),
    SEPARATOR,
    Button("graph.match_style", "match_style", "Match style"),
    SEPARATOR,
    Button("layout.copy", "copy_graph", "Copy layout"),
    Button("layout.export", "export_graph", "Export layout"),
)
"""The layout toolbar, in place of the table toolbar while a layout is shown."""
LAYOUT_PANEL_BUTTONS: tuple[Button, ...] = (
    Button("graph.align.left", "align_left"),
    Button("graph.align.center", "align_center"),
    Button("graph.align.right", "align_right"),
    Button("graph.align.top", "align_top"),
    Button("graph.align.middle", "align_middle"),
    Button("graph.align.bottom", "align_bottom"),
    Button("layout.distribute.horizontal", "distribute_horizontally"),
    Button("layout.distribute.vertical", "distribute_vertically"),
    Button("layout.go_to_graph", "go_to_graph"),
    Button("layout.remove_panels", "remove_panel"),
    Button("layout.letter_panels", "letters", "Letter"),
    Button("layout.line_up", "line_up_plots"),
    Button("layout.add_from_project", "add_from_project"),
    Button("layout.import_image", "import_image"),
    Button("layout.crop_image", "crop", "Crop image"),
)
"""The buttons in the side panel of a layout (with *Format graph*)."""
GRAPH_BUTTONS: tuple[Button, ...] = (
    Button("graph.type", "graph_type", "Change graph type"),
    Button("graph.comparisons", "comparisons", "Show comparisons"),
    Button("graph.annotate", "annotate", "Annotate graph"),
    Button("graph.format", "format_graph", "Format graph"),
    Button("graph.match_style", "match_style", "Match style"),
    Button("graph.delete", "delete_graph", "Delete graph"),
    Button("graph.copy", "copy_graph", "Copy graph"),
    Button("graph.export", "export_graph", "Export graph"),
)
"""The Graph panel's toolbar (docs/mockups/graph-panel.html)."""
RESULTS_BUTTONS: tuple[Button, ...] = (
    Button("analyze.edit", "edit_analysis", "Edit analysis"),
    Button("analyze.residuals", "chart_residuals", "Plot residuals"),
    Button("analyze.write_interpolated", "add_column", "Write interpolated X to the table"),
    Button("analyze.delete", "delete_graph", "Delete analysis"),
)
"""The Results panel's toolbar: icon-only, like the Graph panel's."""


def button_name(entry: RegisteredAction, button: Button | None = None) -> str:
    """The name a toolbar shows for an action: the menu text without "&" and "…"."""
    if button is not None and button.name:
        return button.name
    return entry.text.rstrip(".…").strip()


def _make_toolbar(window: QMainWindow, title: str, name: str) -> QToolBar:
    toolbar = QToolBar(title, window)
    toolbar.setObjectName(name)
    toolbar.setMovable(False)
    toolbar.setFloatable(False)
    toolbar.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
    toolbar.toggleViewAction().setVisible(False)
    toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
    return toolbar


def _fill(
    toolbar: QToolBar,
    registry: ActionRegistry,
    buttons: tuple[Button | None, ...],
    style: Qt.ToolButtonStyle,
) -> None:
    toolbar.setToolButtonStyle(style)
    entries = {e.id: e for e in registry.entries()}
    for button in buttons:
        if button is None:
            toolbar.addSeparator()
            continue
        entry = entries[button.action_id]
        action = entry.action
        action.setIcon(toolbar_icon(button.icon))
        action.setIconText(button_name(entry, button))
        toolbar.addAction(action)
        # Toolbar buttons take no focus (not in the Tab order), and CurvisStyle makes
        # them BUTTON_HEIGHT high; one with a menu opens it at once.
        if action.menu() is not None:
            widget = toolbar.widgetForAction(action)
            if isinstance(widget, QToolButton):
                widget.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)


def build_main_toolbar(window: QMainWindow, registry: ActionRegistry) -> QToolBar:
    """Add the main toolbar to ``window`` (it always shows)."""
    main = _make_toolbar(window, "Main toolbar", "mainToolbar")
    _fill(main, registry, MAIN_BUTTONS, Qt.ToolButtonStyle.ToolButtonIconOnly)
    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, main)
    return main


def build_table_toolbar(window: QMainWindow, registry: ActionRegistry) -> QToolBar:
    """Add the table toolbar to ``window``, in the main toolbar's row."""
    table = _make_toolbar(window, "Table toolbar", "tableToolbar")
    _fill(table, registry, TABLE_BUTTONS, Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, table)
    return table


def build_layout_toolbar(window: QMainWindow, registry: ActionRegistry) -> QToolBar:
    """Add the layout toolbar to ``window``, in the main toolbar's row."""
    toolbar = _make_toolbar(window, "Layout toolbar", "layoutToolbar")
    _fill(toolbar, registry, LAYOUT_BUTTONS, Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
    return toolbar


def build_plate_toolbar(window: QMainWindow, registry: ActionRegistry) -> QToolBar:
    """Add the plate toolbar to ``window``, in the main toolbar's row."""
    toolbar = _make_toolbar(window, "Plate toolbar", "plateToolbar")
    _fill(toolbar, registry, PLATE_BUTTONS, Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    window.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
    return toolbar


def layout_actions(registry: ActionRegistry) -> dict[str, QAction]:
    """The actions a layout shows in its side panel and menus, by id, with their icons."""
    for button in LAYOUT_PANEL_BUTTONS:
        registry.action(button.action_id).setIcon(toolbar_icon(button.icon))
    ids = [b.action_id for b in LAYOUT_PANEL_BUTTONS]
    ids += ["graph.format", "graph.match_style", "layout.page_setup", "layout.text"]
    ids += ["layout.copy", "layout.export", "layout.update_linked"]
    ids += ["layout.move_letter", "layout.reset_letter"]
    if ole.AVAILABLE:
        ids.append("layout.copy_with_data")
    registry.action("layout.update_linked").setIconText("Update")
    return {action_id: registry.action(action_id) for action_id in ids}


def graph_panel_actions(registry: ActionRegistry) -> list[QAction]:
    """The Graph panel toolbar's actions, with their icons."""
    return _panel_actions(registry, GRAPH_BUTTONS)


def results_panel_actions(registry: ActionRegistry) -> list[QAction]:
    """The Results panel toolbar's actions, with their icons."""
    return _panel_actions(registry, RESULTS_BUTTONS)


def _panel_actions(registry: ActionRegistry, buttons: tuple[Button, ...]) -> list[QAction]:
    actions = []
    for button in buttons:
        action = registry.action(button.action_id)
        action.setIcon(toolbar_icon(button.icon))
        action.setIconText(button.name)
        actions.append(action)
    return actions


def toolbar_buttons() -> dict[str, Button]:
    """Every toolbar button by action id."""
    buttons = (
        *MAIN_BUTTONS,
        *TABLE_BUTTONS,
        *PLATE_BUTTONS,
        *LAYOUT_BUTTONS,
        *LAYOUT_PANEL_BUTTONS,
        *GRAPH_BUTTONS,
        *RESULTS_BUTTONS,
    )
    return {b.action_id: b for b in buttons if b is not None}


def set_tooltips(registry: ActionRegistry, reasons: Mapping[str, str]) -> None:
    """Give each toolbar action its tooltip: why it is disabled (``reasons``), or its
    name and shortcut ("Save project (Ctrl+S)"). Unchanged tooltips are left alone,
    since setting one makes the action's toolbar button lay itself out again."""
    buttons = toolbar_buttons()
    for entry in registry.entries():
        button = buttons.get(entry.id)
        if button is None:
            continue
        action = entry.action
        if not action.isEnabled():
            tip = reasons.get(entry.id, "")
        else:
            name = button_name(entry, button)
            tip = f"{name} ({entry.shortcut})" if entry.shortcut else name
        if action.toolTip() != tip:
            action.setToolTip(tip)
