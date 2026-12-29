# Projects and settings

## Projects

A project keeps its tables, calculated columns, analyses, graphs, [layouts](layouts.md) and
its own constants together in one `.cvp` file. Each open project is a tab in the main window.

- **File › New project** (Ctrl+N), **Open…** (Ctrl+O), **Save** (Ctrl+S), **Save as…**
  (Ctrl+Shift+S) and **Close project** (Ctrl+W).
- **File › New from sample** opens a sample project as a new copy, so you can change it
  freely; **Save** asks where to keep it.
- Projects saved by older versions of Curvis open as they were, and are saved in the
  current format. An older version of Curvis cannot open a project saved by a newer one: if
  you share projects, update Curvis on every computer.

## Tables in a project

A project holds one or more tables, shown as tabs along the bottom of the project's tab,
like the sheets of a spreadsheet. The Results and Graph panels show the analyses and graphs
of the selected table, and Import data and the table toolbar act on it.
When you switch back to a table, it shows the graph and the analysis you last looked at,
with the same cells selected and scrolled to the same place (until the project is closed).

- **New table** (File menu, the button with a table and a plus after the last tab, or
  Ctrl+Shift+N) adds a blank table after the selected one.
- Double-click a table tab to rename it (or **File › Rename table**); drag it to reorder
  (or **View › Move table left / right**).
- **Next table** (Ctrl+Page Down) and **Previous table** (Ctrl+Page Up) move between
  tables.
- **File › Close table…** deletes the selected table with its calculated columns,
  analyses and graphs, after a warning that lists them. Undo brings it back. A project
  always keeps at least one table.

## Repeating an experiment

You set up the calculated columns, analyses and graphs once and use them again for the next
plate. The three ways to do so are in the **File** menu and when you right-click a table's
tab. Each is one undo step.

- **Duplicate table** adds a copy of the table with everything on it.
- **Duplicate table without data** adds the same table with empty columns. Type, paste or
  import the new data, and the results and graphs fill in.
- **Apply to another table…** puts the calculated columns, analyses and graphs of the
  selected table on a table you already have.

![Matching the columns of two tables](images/apply-chain.png)

Pick the table under **Apply to**. The list shows which column goes with which: first the ones
with the same name, then the others by role and place. Those are marked, so check them. Pick
another column if a match is wrong, or **No match**. Below the list you see what will be added,
and what is left out and why. An analysis that needs a column without a match is left out, and
never run on fewer groups. The number of replicates may differ.

A copy is independent: changing the original later does not change it. If a constant takes its
value from a copied analysis, the copy gets a constant of its own, such as `Km_2`.

## Toolbars

The main toolbar has New project, Open project, Save project, Undo and Redo. The table
toolbar has Import data, Add column, Group as replicates, Set category, Calculate, Plot
and Analyze. Every button is also in the menus and in the command palette (Ctrl+K).

## The launcher

When Curvis starts, and whenever no project is open, it shows the launcher.

![The launcher with recent projects](images/launcher.png)

- Tiles to start from: a blank project and the sample projects (Group comparison,
  Dose-response, XY with replicates, Paired comparison, Survival comparison and
  Multi-panel figure), each with a small picture of its graph or figure.
- **Open project…** to pick a file.
- The recent projects, with their folder and when they were last used ("2 days ago").
  Click one to open it. Right-click it to remove it from the list (the file is kept). A
  file that is gone is shown as "File not found".

## Undo, redo and the change log

**Edit › Undo** (Ctrl+Z) and **Redo** (Ctrl+Y) go back and forth through the last 50
changes of a project. The project also keeps a log of every change, saved in its file.

## Autosave and recovery

Every few minutes (3 by default), each open project with unsaved changes, including one
never saved, is written as a recovery copy to Curvis's own data folder. A recovery copy
never replaces your project file, and it is deleted when you save, close or discard the
project.

If Curvis did not close normally, the launcher lists the recovered projects with their
name and the time of the copy, above the recent projects. **Open** a recovered project to
continue: it opens with unsaved changes, and **Save** writes to its original file, after
a warning if that file was changed since the copy was made. Its undo history starts
empty; its change log is kept. **Discard** deletes the copy. Copies are kept until you
open or discard them. A copy that cannot be read is listed as "Cannot be recovered".

## Settings

**Edit › Settings…** (Ctrl+,; on a Mac, **Curvis › Settings…**) has three tabs.

![Settings](images/settings.png)

**General**

- **Theme**: light, dark, or follow the system.
- **Decimal places** shown in calculated columns.
- **Decimal mark for import**: point or comma, used when auto-detect cannot tell.
- **Recent projects**: *Clear recent projects…* asks first and keeps the files.
- **Autosave a recovery copy every** 1 to 30 minutes (3 by default). Autosave is always on.
- **Crash log**: keep a local log when Curvis crashes (off by default; nothing is sent).
- **Check for updates when Curvis starts** (on by default): Curvis asks GitHub whether a
  newer version is out. Nothing about you or your projects is sent.

**New graphs**: the default color palette for new columns and series (with **New…**,
**Edit…** and **Delete** for palettes of your own), the default size (one of the Format
dialog's sizes, or your own width and height), the chart font and the chart text size.

**Results and export**

- **P values**: shown as "P < 0.001" (the default), "P < 0.0001", or exact (such as
  2.3 × 10⁻⁷). This changes only the display: results keep full precision, and the
  significance stars do not change.
- **Export format** and **Image resolution** (PNG and TIFF): the defaults of the Export dialog.

**Reset to defaults…** asks first and restores every setting above. Recent projects, global
constants and recovery copies are kept.

Settings only give starting values. Only the theme and how numbers and P values are shown
follow the current settings; graphs keep the style they were made with.

## Updates

When a newer version of Curvis is out, a bar at the top of the window says so. Click
**Install and restart**: Curvis downloads the new version, checks it, asks you to save
unsaved projects, installs it over the old one and starts again. You never need to
uninstall first, and your settings and projects are kept. **What's new** shows the
release notes, and **Skip this version** stops the bar for that version.

**Help › Check for updates…** checks at any time. To stop the check at start-up, untick
**Check for updates when Curvis starts** in Settings.

- **Windows**: the installer shows its progress. If Curvis was installed for all users,
  Windows asks for administrator rights.
- **macOS**: if Curvis cannot replace itself (for example, it is not in a folder you can
  change), it opens the new `.dmg`; drag Curvis to Applications as before.
- **Linux**: the `.deb` asks for your password. The AppImage replaces itself.

Curvis 1.0.0 cannot update itself yet: install the next version over it once, by
running its installer (Windows), dragging it to Applications (macOS) or with
`sudo apt install ./curvis_<version>_amd64.deb`. There is no need to uninstall 1.0.0.
