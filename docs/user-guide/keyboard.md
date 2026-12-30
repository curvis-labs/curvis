# Keyboard and accessibility

Everything in Curvis works from the keyboard. Every command is in the menus, and most
have a shortcut. On a Mac, use Cmd where this page says Ctrl.

## The command palette

**Ctrl+K** opens the command palette: type a few letters of what you want to do
("export", "group", "next pane") and press Enter. It lists every command of the menus and
toolbars, with its shortcut.

## Moving around the main window

| Keys | Does |
| --- | --- |
| F6 / Shift+F6 | Move to the next / previous pane: the table, the Results or Graph panel, and the table tabs |
| Arrow keys, Page Up, Page Down | Move in the table |
| Tab / Shift+Tab | In the table: the next / previous cell (Tab in the last column adds a column). In a panel or dialog: the next / previous control |
| Ctrl+Page Down / Ctrl+Page Up | Next / previous table |
| Typing | Starts editing the current cell; Enter, Tab or an arrow key keeps the value and moves on |
| Enter / Shift+Enter | Move down / up |
| F2 | Edit the text of the current cell in place (the arrow keys then move the text cursor) |
| Delete, Backspace | Clear the selected cells |
| Esc | Leave a cell or a header name without changing it; close a dialog |

Tab moves between cells inside the table, so F6 is the way from the table to the
panel next to it and back. **View › Next pane** and **Previous pane** do the same.

## Shortcuts

| Shortcut | Command |
| --- | --- |
| Ctrl+N | New project |
| Ctrl+O | Open project |
| Ctrl+S / Ctrl+Shift+S | Save / Save as |
| Ctrl+W | Close project |
| Ctrl+Shift+N | New table |
| Ctrl+Shift+I | Import data |
| Ctrl+Z / Ctrl+Y | Undo / Redo |
| Ctrl+C / Ctrl+V | Copy / Paste |
| Delete | Clear cells |
| Ctrl+E | Exclude the selected values, or include them again; on a plate: leave out the selected wells, or use them again |
| Ctrl+Shift+P | On a plate: switch between the plate and its table |
| Ctrl+Shift+= | Insert a column right of the selection |
| Ctrl+- | In the table: delete the selected columns |
| Ctrl+= / Ctrl+- / Ctrl+0 | On a graph or layout: zoom in / zoom out / fit |
| Ctrl+G / Ctrl+Shift+G | Group as replicates / Ungroup |
| Alt+Shift+Left / Right | Move the column or group left / right |
| Ctrl+Shift+R | Bulk rename |
| Ctrl+Shift+K | Calculate |
| Ctrl+Shift+E | Edit calculation |
| Ctrl+Shift+A | Analyze |
| Ctrl+Shift+M | Rename graph |
| Ctrl+Shift+F | Format graph |
| Ctrl+Shift+C | Copy graph, or copy the layout shown |
| Ctrl+Shift+X | Export graph |
| Ctrl+Shift+L | Match style |
| Ctrl+Shift+V | Insert a calculated value (while you type an annotation, or the value of a project constant) |
| Ctrl+, | Settings |
| Ctrl+K | Command palette |
| F6 / Shift+F6 | Next / previous pane |

## On a plate

| Keys | Does |
| --- | --- |
| Arrow keys / with Shift | Move to the next well / select more wells |
| Ctrl+A | Select all wells |
| Typing, or F2 | Edit the reading; Enter then goes down, Tab right |
| Delete | Clear the readings of the selected wells |
| Tab | Go to the roles and fields under the plate |

## On a layout

| Keys | Does |
| --- | --- |
| Tab | Select the next panel, then the annotations |
| Arrow keys / with Shift | Move what is selected by 1 mm / 10 mm |
| Enter | Format the graph, or crop the image |
| Delete | Remove the panel from the page |
| Ctrl+A / Esc | Select all panels / none |
| F6 | Go between the page and the side panel |

## In dialogs

- Tab follows the reading order: the tabs across the top, the left column, the right
  column, then the buttons.
- Ctrl+Tab and Ctrl+Shift+Tab move between the tabs across the top of a dialog.
- An underlined letter in a label (Alt+letter on Windows and Linux) jumps to its field.
- Enter runs the main button (Run, Apply, Import), Esc cancels, and Space ticks the check
  box or list item that has the focus.

## Screen readers and contrast

Every control has a name that screen readers read out, the table included ("Table" and
its name). Both themes give text at least 4.5 : 1 contrast with its background, and
outlines, focus marks and the selection at least 3 : 1. **Settings › General › Theme**
switches between light and dark, or follows the system.
