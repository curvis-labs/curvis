# Curvis — UI design guidelines

Short rules for dialogs and panels. The shared code for them is `src/curvis/ui/dialogs.py`;
use it instead of building margins, button rows or collapsible sections by hand.
Mockups for dialogs still to be built are in `docs/mockups/`.

## 1. Dialog layout

### The workbench dialog (reference: Calculate)

Use it when the user picks **one of several kinds** of thing *and* chooses **inputs** *and*
sets **options** whose **result** they want to see before clicking OK (Calculate, Analyze,
Format, Import).

```
┌ Title ───────────────────────────────────────────────────────────────┐
│ [Kind 1] [Kind 2] [Kind 3] [Kind 4]                ← choices as tabs  │
│ One sentence on what the selected kind does.       ← secondary text   │
│ ┌ Inputs ──────────────┐ ┌ Options ───────────────────────────────┐ │
│ │ what to work on      │ │ options of the selected kind (stacked) │ │
│ │ (columns, file …)    │ │ ▸ Advanced         ← collapsed section │ │
│ │                      │ ├ Result ────────────────────────────────┤ │
│ │                      │ │ formula, preview, live graph …         │ │
│ └──────────────────────┘ └────────────────────────────────────────┘ │
│ ⚠ Feedback line: why OK is disabled, or a warning                    │
│ Secondary settings (suffix, placement)          [Calculate] [Cancel] │
└──────────────────────────────────────────────────────────────────────┘
```

- **Choices** are a tab bar across the top, left-aligned, not stretched. The first tab is the
  most used kind, or the one that best fits the data. A one-line description of the selected
  kind sits under the tabs.
- **Inputs** go in the left column; **options** and **result** go in the right column. Both
  columns get equal stretch, unless one holds a wide list or preview, which then gets 3 : 2
  (Import's preview, Bulk rename's list of names). Options sit at the top of the right column at the height of their
  current page. The result takes the rest of the height. When a kind has nothing to pick
  (Format › Graph), its options move into the left column and the result stays on the right.
  Analyze also puts its options in the left column, under the data, and the list of analyses
  and *About this analysis* on the right (section 11).
- **Secondary settings** (naming, placement, “append at the end”) go at the left of the button
  row. They never go in the main columns.
- **Advanced options** go in a collapsed `Advanced` section at the bottom of the options panel
  they extend (in Import, the options on the left). It is closed by default and stays closed
  every time the dialog opens. The common case never needs it. Use
  `CollapsibleSection`. The Format dialog is the exception: it shows every option (section 12).
  So are curve fits in the Analyze dialog: their parameter table (*Fix* and a value, or read
  only for fits that cannot fix parameters) is always shown in the options.

### The simple dialog

Use one column (a form, then the feedback line, then the buttons) when there is **no kind to
choose and no result to preview**, and at most about eight fields: Settings, the constant
editor, Export, Export data. A **list manager** (Constants) is one column too: scope tabs on top, a list,
then a row of *Add… / Edit… / Delete* buttons under the list, and *Close*.

**Export data**: *Format* on top decides what is under it: check boxes for a workbook, *Tables* and
*Numbers* for CSV. A check box for a part the project has nothing of is disabled and not ticked.
*Export…* is disabled, with the reason in the feedback line, while results are being calculated,
when nothing is ticked, and when a table does not fit in an Excel sheet.

Do not use group boxes in a simple dialog. A form needs no frame.

## 2. Spacing and sizes

All values are in device-independent pixels and live in `curvis.ui.dialogs` as constants.

| Constant | Value | Use |
| --- | --- | --- |
| `MARGIN` | 12 | Dialog content margin, all sides |
| `SPACING` | 8 | Between related controls; form rows; inside a group box |
| `SECTION_SPACING` | 16 | Between the two columns, and between sections stacked vertically |
| `INDENT` | 20 | Fields that belong to the radio button or check box above them |
| `FIELD_WIDTH` | 120 | Short number and text fields (values, suffixes) |

Inner layouts (pages, rows) have zero margins; only the dialog has a margin.

| Dialog | Default size | Minimum size |
| --- | --- | --- |
| Workbench (Calculate, Analyze, Import, Plot) | 900 × 640 | 820 × 540 (Analyze: 820 × 560, Plot: 820 × 580) |
| Format (every option shown, section 12) | 900 × 680 | 820 × 650, or what its layout needs with the system's fonts |
| Bulk rename | 720 × 520 | 600 × 420 |
| Constants | 560 × 420 | 460 × 340 |
| Simple dialog (Settings, constant editor) | its size hint | its size hint, at least 360 wide |

At the default and the minimum size **nothing overlaps and nothing is cut off**. The tests
in `tests/ui/test_dialog_design.py` check this for every dialog.

**Resizing.** Extra width is shared equally between the two columns. Extra height goes to the
one widget that holds a list, a table, a preview or a graph (stretch 1). Everything else keeps
its preferred height. A **stacked panel takes the height of the page shown, not the height of
its tallest page**: use `FittedStack`. Long labels word-wrap; they never set the dialog's width.

## 3. Colour

The themes use the colours of the app icon: navy #1D3557, teal #00A6A6, emerald #20C997,
slate #667085 and off-white #F4F6F8. Use **palette roles only**, never hex values in widget
code. `curvis.ui.theme` sets every role in both themes. Each text/background pair reaches
at least **4.5 : 1**, and `tests/ui/test_theme.py` checks it.

| Use | Role | Light | Dark |
| --- | --- | --- | --- |
| Dialog and window background | `Window` | #F4F6F8 off-white | #152840 deep navy |
| Fields, lists, tables | `Base` | #FFFFFF | #0F1F33 |
| Normal text | `WindowText` / `Text` | #1D3557 navy | #F4F6F8 off-white |
| Secondary text: kind descriptions, hints, dimmed preview rows, empty states | `PlaceholderText` | #667085 slate | #9AA8BC light slate |
| Selection | `Highlight` / `HighlightedText` | #007A7A dark teal / white | #00A6A6 teal / #0F1F33 |
| References in formulas (`[column]`, `{A}`) | `Link` | #007A7A | #00A6A6 |
| Calculated-column background | `AlternateBase` | #E0F2F1 teal tint | #1C3A4A teal tint |
| Accent: fills only, used sparingly (focus, “done”) | `Accent` | #20C997 emerald | #20C997 |
| **Errors**: the error line, an invalid field's message | `BrightText` | #B3261E | #FF8080 |
| Outlines of fields, lists, check boxes, radio buttons | `control_border()`: `Text` mixed 60 % into `Base`, ≥ 3 : 1 | #77869A | #98A0A9 |
| A checked toggle button (*Not paired* / *Paired*) | `Highlight`, filled at 25 % | | |
| Table grid lines | `grid_line()`: `Text` mixed 22 % into `Base`, ≥ 1.3 : 1 on `Base` and `AlternateBase` | | |
| Tab close button | a thin × in `PlaceholderText`; `Text` on a soft square when hovered | | |
| Selected table tab | `selected_tab_fill()`: `Highlight` 25 % over `Base`, with a 3 px `Highlight` bar along its bottom edge | | |

- The icon's teal is too light for text on white (3.0 : 1), so the light theme uses a darker
  teal. Emerald is never used for text in the light theme.
- Red is the only colour not taken from the icon; nothing in the icon can say “error”.
- Fusion draws outlines a shade darker than the window, which vanishes on a dark window, so
  `CurvisStyle` (in `theme.py`) draws them with `control_border()` instead, the table grid
  with `grid_line()`, and the tab close button as a thin cross instead of Fusion's bitmap.
- **Warnings** are not coloured. They show the standard warning icon in front of normal text.
  **Errors** use the error icon and `BrightText`. Colour is never the only signal, because
  icons and words carry the meaning too.
- **Role badges** (X, Y, Error, Time, Event in the column header) are text on the header's
  second line, in the header's own text colour. A calculated column adds its mark (ƒ) and,
  when its calculation fails, the error mark (⚠). They do not use colour.
- Do not dim text by disabling the label. A disabled label means “not available”. Secondary
  text uses `PlaceholderText` through `secondary_label()`.
- **Chart colours are not theme colours.** Series colours come from the chart's colour scheme
  (step 3.5), so an exported graph looks the same whatever theme the app uses.

## 4. Wording

- **Sentence case** everywhere: titles, tabs, labels, buttons (“Bulk rename”, “Column suffix”).
- **Window titles** name the task: “Calculate”, “Edit calculation”, “Import data”, “Bulk rename”,
  “Constants”, “Settings”.
- **The OK button is a verb for what it does**: *Calculate*, *Update* (when editing), *Import*,
  *Rename*, *Run* (Analyze), *Apply* (Format), *Save* (Settings), *Add* / *Save* (constant
  editor). Cancel stays *Cancel*. A dialog whose changes take effect immediately has only *Close*.
- **Button order follows the platform**, as `QDialogButtonBox` does (OK–Cancel on Windows and
  KDE, Cancel–OK on macOS and GNOME). Never order the buttons by hand.
- A button or menu item that opens another dialog ends in “…” (*Manage constants…*, *Add…*).
- Form labels have **no trailing colon**. A radio button or check box that leads into a field on
  the same line may end in one (“Subtract a value:”).
- **Mnemonics** (`&`): every label of a field, every check box, radio button and push button
  has one, except the dialog's own buttons (OK, Cancel, Close have Enter and Esc). Widgets
  visible at the same time must not share a letter. Pick the first letter if free, then a
  strong consonant. Choice tabs need none (Ctrl+Tab moves between them), and in a crowded
  dialog a button that acts on a selection may go without one when no letter is free
  (Calculate's *Set role A* / *Set role B*). The Plot window's types need none either (section 15). A group box may carry one; it moves the focus to
  its first field (Calculate's *Fo&rmula*). Connecting words (“to” in *Rows 2 to Last*) are
  plain text; the fields after them have an accessible name. The tests fail on a clash or a
  missing mnemonic.
- Messages are one short sentence that says **what to do**: “Enter a column suffix.”, not
  “Invalid suffix”.

## 5. Feedback

- **The feedback line** sits just above the button row and spans the dialog. It shows, in order of
  priority: an error (icon + `BrightText`), a warning (icon), or a status sentence (“3 names will
  change.”). When there is nothing to say it is empty but keeps its height, so the layout does
  not jump.
- **A disabled OK always shows why.** The reason is either in the feedback line or directly under
  the one field that causes it (like the formula error under the formula). It is never in both
  places and never missing. `DialogSkeleton.set_problem()` does both: it sets the text and
  enables or disables OK.
- **Field errors** go directly under the field and mark the place (a wavy underline in a formula).
- **Work in progress** (reading a file, running an analysis) shows a status sentence (“Reading the
  file…”). OK stays disabled until there is a result.
- **Results panel**: each result starts with its plain-language reading (one sentence, normal
  text). Assumption warnings follow, each with the warning icon. Then come the numbers. An
  analysis that cannot run shows the error and what to change instead of numbers. A stale result
  stays visible with a “Recalculating…” badge. A value that takes longer than the rest reads
  “calculating…” in its cell. New numbers leave the table at the rows it was scrolled to.
- **Empty states**: an empty list or table shows one centred `PlaceholderText` sentence that says
  what belongs there and how to add it (“No global constants yet. Click Add to make one.”).
  It never shows just a blank box. Use `EmptyState`.

## 6. Keyboard

- **Tab order is reading order**: choice tabs → left column (top to bottom) → right column
  (top to bottom, Advanced at the end of its options panel) → secondary settings → buttons. `set_tab_order()` sets it from a list.
- **First focus** goes to the field the user most likely changes first: the list of columns in
  Calculate, the Find box in Bulk rename, the delimiter in Import.
- **Choice tabs**: Ctrl+Tab and Ctrl+Shift+Tab move to the next and previous tab (`choice_tabs()`
  sets this up). Arrow keys work when the tab bar has focus.
- **Enter** runs the OK button, except in multi-line editors. **Esc** cancels. **Space** toggles the
  focused check box or tree item.
- **Lists in dialogs**: Enter or a double-click runs the list's main action (insert, edit).
- **Every dialog has an action** in `ActionRegistry` with a category, so it appears in the
  menus and the command palette (Ctrl+K). Shortcuts in use:

  | Shortcut | Action |
  | --- | --- |
  | Ctrl+K | Command palette |
  | Ctrl+, | Settings |
  | Ctrl+Shift+I | Import data |
  | Ctrl+Shift+N | New table |
  | Ctrl+Shift+R | Bulk rename |
  | Ctrl+E | Exclude the selected values, or include them again when all are excluded; on a plate: leave out the selected wells, or use them again |
  | Ctrl+Shift+P | On a plate: switch between the plate and its table |
  | Ctrl+Page Down / Ctrl+Page Up | Next / previous table |
  | F6 / Shift+F6 | Next / previous pane: the table, the Results or Graph panel, the table tabs |
  | Ctrl+Shift+K | Calculate |
  | Ctrl+Shift+E | Edit calculation |
  | Ctrl+Shift+A | Analyze |
  | Ctrl+Shift+F | Format graph |
  | Ctrl+Shift+C | Copy graph |
  | Ctrl+Shift+X | Export graph |
  | Ctrl+Shift+M | Rename graph |
  | Ctrl+Shift+L | Match style |
  | Ctrl+= / Ctrl+- / Ctrl+0 | Zoom in / out / to fit, while a layout is shown or the graph is active. In the table Ctrl+- deletes the selected columns |
  | — | Export data, Edit legend labels, Add text, arrow, line or rectangle, Include values, Rename column, Constants, Edit analysis, Delete analysis, Make constant from result, Rename table, Move table left / right, Close table, Change graph type, Show comparisons, Delete graph, the samples under File › New from sample (menu and palette only) |

  A new shortcut must not clash with these or with platform standard keys.
- **Accessible names**: every control has a buddy label, visible text or `setAccessibleName`.
  The tests check this for every dialog.

## 7. Toolbars

Mockup: `docs/mockups/toolbars.html`.

- **Two toolbars in one row** under the menu bar: the **main toolbar** (New project, Open
  project, Save project, Undo, Redo), then the **table toolbar** (Import data, Add column,
  Group as replicates, Set category, Calculate, Plot, Analyze). The table toolbar shows while a
  table is shown, and the layout toolbar (section 14) in its place while a layout is; the main toolbar always shows. They are fixed in place (not movable or
  floating).
- **Every button is a registered action** (`ActionRegistry`): the same `QAction` as the menu
  item and the command palette entry. No action exists only in a toolbar.
- **Labels.** Main toolbar: icons only. Their meaning is universal, and the tooltip gives the
  name and shortcut (“Save project (Ctrl+S)”). Table toolbar: icon with the text beside it,
  because these are Curvis's own tasks and need words. The text is the menu text without the
  ellipsis and mnemonic (“Group as replicates”).
- **Plot** opens the Plot window (section 15).
- **Disabled buttons** use the disabled text colour. Their tooltip says why (“Nothing to
  undo”, “Select columns to group”), like a disabled OK button.
- **Narrow windows.** The toolbars keep one row. Buttons that do not fit move into the overflow
  menu (») at the end, in the same order; text never wraps.
- **Icons**: 20 × 20 line icons on a 20 px grid, round caps and joins, no fills. Files:
  `src/curvis/ui/icons/toolbar/` (its README lists them). Two tones, each mapped to a
  palette role when the theme changes, so one file serves both themes:
  - the **object** (folder, page, table, axes) in navy, 1.5 px → `ButtonText`;
  - the **action** (plus, open lid, arrow, folded corner, data in a chart) in teal, 1.5 px →
    `Link` (#007A7A light, #00A6A6 dark; the icon's own teal is too light on a light window).

  No third tone: thin detail such as table grid lines blurs at 20 px, so it is left out
  (`new_table` has two lines each way, to tell it from `new_layout`).

  Two tones never meet at a joint. An action part is a closed shape with a gap around it
  (the save label, the bars) or a separate stroke (the import arrow). Where it shares an edge
  with the outline, it draws that edge alone (the import fold's diagonal). A project is a
  folder (New project: folder with a plus; Open project: folder with its lid lifted). A table
  tool's icon matches the mark used in the table where there is one (Calculate uses the ƒ of
  calculated columns). Disabled icons use the disabled text colour for both tones, and an
  icon on a highlighted menu row uses `HighlightedText` for both.
- **States**: hover shows a soft square (`Text` at 14 %), pressed at 25 %, and a menu that is
  open stays pressed, the same as the tab close button. Buttons are 28 px high, with 4 px
  between buttons and a separator between groups (file | undo/redo, and the table toolbar's
  data | columns | results groups).
- **Keyboard.** The toolbars are not in the Tab order, because every button has a shortcut or
  menu entry. The tooltips name the shortcut.
- **Graph panel toolbar.** Mockup: `docs/mockups/graph-panel.html`. Eight icon-only
  buttons at the right of the Graph panel's header, after the graph list: *Change graph
  type*, *Show comparisons*, *Annotate graph* (since 1.7), *Format graph…*, *Match style…* (section 13), *Delete graph*,
  *Copy graph* (since 1.7), *Export graph…*. Same buttons, states and icon
  rules as the main toolbar (28 px, 4 px apart, two tones, tooltip with name and shortcut,
  disabled with the reason: “There is no graph to format”). *Change graph type* opens
  the Plot window (section 15) for the graph shown. *Show comparisons* opens a
  menu of the table's t-tests, Mann-Whitney U tests, one-way ANOVAs and Kruskal-Wallis
  tests, the one shown checked, and *Hide comparisons*; it is disabled with the reason on
  graphs that cannot show brackets. Double-clicking the title, an axis or the graph opens
  what a right-click there offers to format (below). Double-clicking a name in the legend edits it in place, in a title field with its format
  buttons over the name (Enter keeps it, Esc cancels, Tab goes to the next name); *Edit
  legend labels* in the Graph menu and the command palette opens the first.
  Right-clicking it offers *Format title…*, *Format X axis…*, *Format Y axis…* or *Format
  graph…* for what is under the pointer, which open the dialog on Graph, on that axis or on
  Series with the series under the pointer selected (8 px reach), *Copy graph* and, on Windows,
  *Copy with data*. All
  buttons are equally wide; one that opens a menu has a small corner mark (4.5 px, `PlaceholderText`) at its lower right.
- **Zoom** (since 1.8). Mockup: `docs/mockups/zoom.html`. Under the graph, at the right: a
  slider (150 px, a 14 px knob in `Highlight`, a thin mark at 100% in the middle, where it
  catches), then the percentage with a small ▾. Its menu has *Fit*, *100%* and *200%*, the
  present one checked. Both are in the Tab order; clicking them leaves the focus on the graph.
  The page scrolls when it is larger than its space, and the pointer is an open hand while
  Space is held. While the zoom changes the last picture is stretched, and it is drawn sharp
  after 120 ms. The page of a layout has the same (section 14).
- **Annotations on the graph.** *Annotate graph* opens a menu of Text, Arrow, Line and
  Rectangle. Choosing one turns the pointer into a cross, and the status bar says what to do
  (drag, click, Enter or Esc); the tool is used once. A text is typed in a title field with
  its format buttons over its place; Shift+Enter starts a new line, which the status bar and
  the field's tooltip say, and the field grows with it to 5 lines. The selected annotation has handles (8 px squares in
  `Highlight` on `Base`) at its ends or corners, a text a thin outline; they are never
  exported. Keys: arrows move it 1 pt (Shift: 10 pt), Tab selects the next and then leaves
  the graph, Enter opens its text or options, Delete deletes it, Esc deselects.
  Right-clicking it offers *Edit text*, *Format annotation…*, *Anchor to the data*, *Anchor
  to the page* (the present one checked), *Align text* (texts; the present side checked),
  *Align in the plot* (or *in the page*) and *Delete annotation*. Ctrl- or Shift-click
  selects several, each with a thin dashed box and no handles; their menu has *Align with
  each other* and *Delete N annotations*.
  The menu also has, after a separator, *Add line at X*, *Add line at Y*, *Add band
  over X* and *Add band over Y*, which open a small field on the graph with one value (*X =*)
  or two (*X from … to …*; Tab goes between them). A note or an error goes under it. Dragged, they snap to ticks within 6 px. A line across the plot has a
  handle at each end, a band one in the middle of each edge; their menu starts with *Edit value* and
  has no anchor and no alignment.
- **Calculated values in annotations** (since 1.7). The last button of a text's field, and one
  after each value of a line or band, opens *Insert calculated value*: a simple dialog with
  *Analysis* (`Michaelis-Menten · Data 1`, those of the graph's table first), its result tables
  as in the Results panel in a scroll area, one number picked in all of them (the first to
  start with; a double-click inserts), and for a text *Show as* with a number of digits and how
  it will read. OK is *Insert*, and is off with a reason while the cell picked holds no number.
  In the field a value has a light `Highlight` tint, and its tooltip names it (*Km (Control)*).
  A line or band says under its field, and in the status bar while selected, what it follows.
  Without an analysis in the project the buttons are off, and their tooltip says to analyze first.
- **Constants from the results** (since 1.7). The constant editor has the same button beside
  *Value*, for project constants. While the constant follows a result, a line under the fields
  names it and says that its uncertainty is not carried along; typing a number ends that. The
  project tab of Constants has a column *From* (`Km (Control) · Michaelis-Menten · Data 1`),
  shows 6 digits (all of them in the tooltip), and *No value* when the result is gone.
  Right-clicking a result table offers *Copy* and *Make constant from result…*, which opens the
  editor with a name to change (`Km_Control`), selected; it is off unless one number is selected.
  Right-clicking the graph list offers *Rename graph*, which edits the name in place over
  the list (Enter keeps it, Esc cancels), as table tabs do.

## 8. Table tabs

Mockup: `docs/mockups/table-tabs.html`.

- **Where.** A project's tables are tabs along the bottom of the project tab, under the table
  and the side panel, like spreadsheet sheets. The selected tab joins the table above it. The
  project tabs stay at the top; the two rows never sit next to each other.
- **The side panel follows the selected table.** Results and Graph show that table's analyses
  and graphs. Import data and every table-toolbar action act on the selected table, and their
  status messages name it (“Imported 96 rows and 4 columns from plate.csv into Viability.”).
- **Switching back is where you left.** Each table keeps the graph and the analysis last shown
  for it, its selected cells and its scroll position while the project is open; selecting its
  tab again restores them. A graph or analysis deleted since falls back to the first one. Not
  saved in the `.cvp` file.
- **New table**: a button after the last tab, drawn as one more (unselected) tab of the same
  height, with an icon (`new_table.svg`: a table and a plus); *New table* in the File menu
  under *New project*, Ctrl+Shift+N and the command palette. There is no toolbar button; the
  one after the tabs is always visible. The new table is named “Table 2”, “Table 3” … (the first free number), is
  added after the selected tab, and is selected. One undo step.
- **Closing.** Each tab has a close button (the thin × of section 3) while the project has
  more than one table. *Close table…* is in the File menu above *Close project* (Ctrl+W),
  and in the tab's context menu. Closing a table that holds data, analyses or graphs asks
  first: window title “Close table”, the first line “Closing “<name>” deletes the table from
  the project.”, then the analyses and graphs that go with it, then “You can bring it back with
  Undo (Ctrl+Z).” The buttons are *Delete table* and *Cancel*; Cancel has the default focus.
  An empty table closes without asking.
- **The last table cannot be closed.** Its tab has no close button, and *Close table…* is
  disabled with the reason “A project needs at least one table.”
- **Renaming and order.** Double-click a tab to rename it in place: Enter keeps the name, Esc
  cancels, and a name already used keeps the old name and says so in the status bar. The
  context menu has *Rename*, *Duplicate table*, *Duplicate table without data*, *Apply to another
  table…*, *Close table…* and *New table*. Tabs can be dragged to reorder.
- **Layouts** (since 1.7, section 14) are tabs after the tables, with the layout icon before
  the name. They are renamed as tables are, stay in the order they were made, and
  always come after the tables. The context menu has *Delete layout…* for *Close table…*, and
  every tab's menu also has *New layout*. The *New layout* button (`new_layout.svg`: a page
  with panels, and a plus) is right of the one for tables and adds a layout with one click.
- **Plates** (since 1.8, section 16) are tables, so their tabs stand between them, with the plate
  icon before the name. *New plate…* is in every tab's menu, and its button (`new_plate.svg`) is
  between the ones for tables and layouts.
- **Reusing a table** (since 1.8). *Duplicate table*, *Duplicate table without data* and *Apply to
  another table…* are in the File menu under *Rename table*, too. Duplicating asks nothing; the
  copy is selected. *Apply to another table…* is disabled with a reason for a table without
  calculated columns, analyses and graphs, or when it is the only table.
- **Apply to another table dialog**: a workbench dialog without choice tabs. *Apply to* on top
  starts at the table with the most columns of the same name. Under it (stretch 3) is a list with
  a row per column or replicate group: its name and role, a list to pick the match, and how it was
  matched, with ⚠ for a match by place and for *No match*. Picking a column that another row has
  swaps the two. The mouse wheel scrolls the list and never changes a match. At the bottom
  (stretch 2) is what comes of it: *Added*, *Left out* with the reason in `PlaceholderText`, and
  *Not used in “<table>”*. The feedback line sums it up and says how many matches to check;
  *Apply* is disabled when nothing can be added.
- **Keyboard.** Ctrl+Page Down and Ctrl+Page Up select the next and previous tab.

## 9. Renaming in the column header

Mockup: `docs/mockups/table-tabs.html`, board 6.

- **Start.** Double-click a column name, or use *Rename column* (menu, header context menu
  and command palette) on the current column: a field opens over the name in the header with the text selected. The role line
  under it (X, Y, ƒ Y …) stays visible. *Rename column* opens no dialog, so its menu text has
  no ellipsis.
- **Keys.** Enter or a click elsewhere keeps the name. Esc cancels the header being edited.
  Tab keeps the name and edits the next column header to the right, Shift+Tab the one to the
  left. Tab on the last column keeps the name, adds a Y column (named A, B, … as free) and
  edits its name; Esc there keeps the added column. Tab in a cell of the last column adds a
  Y column too and moves into it.
- **Undo.** Each changed name is one undo step (“Rename column 'Drug' to 'Drug A'”). A name
  left unchanged adds none, and names kept with Tab stay when a later header is cancelled.
- **Invalid names.** An empty name or one already used in the table keeps the field open and
  says why in the status bar: “Enter a column name.” or “'Control' is already used in this
  table. Enter another name.” Esc gives up and keeps the old name.
- **Group and category bands** rename the same way (double-click, Enter, Esc), instead of a
  dialog; Tab moves to the next band in the same row. Bulk rename stays for many names at once.

## 10. Launcher

Mockup: `docs/mockups/launcher.html`.

- **Layout.** One centred column, 760 px wide (narrower windows: the full width with the
  12 px margin). From the top: a row of tiles, then the *Recent projects* heading with the
  *Open project…* button at its right, then the recent list. No logo, version or
  tagline; the window title already says Curvis. The launcher shows **no key
  combinations**: Ctrl+N and Ctrl+O work as everywhere, and the menus name them.
- **Tiles.** 178 px wide: a framed picture 104 px high on `Base`, the name under it, and a
  secondary line (*Sample* for a sample; empty for Blank project). *Blank project* comes
  first and has the focus, so Enter starts a project. Sample tiles show a small picture of
  their graph drawn with `Link` and `PlaceholderText`. A sample with a layout opens
  on it, and its picture is the page. A sample opens as a new, untitled
  copy named after the sample (no file until it is saved; not added to the recent list); the
  samples are also under *File › New from sample*. Hover and focus outline the picture in
  `Highlight`. Tiles that do not fit wrap to a second row.
- **Recent list.** Rows of about 48 px on `Base`: a file icon, the name (semibold) with the
  folder under it in `PlaceholderText` (elided in the middle), and the relative time at the
  right. The hovered row is shaded with `Text` at 7 %. One click or Enter opens. A missing file
  uses the disabled text colour, says *File not found* in place of the time, and does not open.
- **Recovered projects.** Only after Curvis did not close normally: above *Recent projects*,
  the heading *Recovered projects* with the sentence “Curvis did not close normally. These
  projects had unsaved changes.” in `PlaceholderText`, then a framed list on `Base`. Each row
  has the name (semibold) with the folder of its file under it (*Never saved* for a project
  that had no file), the time of the copy (relative, as in the recent list), and the buttons
  *Open* and *Discard*. *Discard* asks first. A copy that cannot be read says *Cannot be
  recovered* in place of the time and has *Discard* only. The section goes away when the
  last row is opened or discarded; copies are never removed otherwise.
- **Context menu** (right-click, the menu key or Shift+F10): *Open*, *Remove from list*.
  Removing never touches the file and adds no undo step.
- **Empty list**: the centred sentence “Projects you open or save will appear here.”
  (`EmptyState`).
- **Keyboard.** Tab order: tiles → the buttons of the recovered projects → *Open project…* →
  list. Arrow keys move along the tiles
  and in the list.

## 11. Analyze dialog

Mockup: `docs/mockups/analyze-dialog.html` (it replaces board 1 of `docs/mockups/index.html`).
A workbench dialog (section 1) with one change of layout:

```
┌ Analyze ─────────────────────────────────────────────────────────────┐
│ [Compare groups] [Fit a curve] [Survival]                            │
│ One sentence on the family.                                          │
│ ┌ Data ────────────────┐ ┌ Analysis ──────────────────────────────┐ │
│ │ series list (grows)  │ │ filter field                           │ │
│ │ Select all / Desel.  │ │ grouped list, ~6 rows, scrolls         │ │
│ ├ Options ─────────────┤ ├ About this analysis ───────────────────┤ │
│ │ options of the kind  │ │ equation + sketch, or hypothesis       │ │
│ │ ▸ Advanced           │ │ what will run · when to use it (grows) │ │
│ └──────────────────────┘ └────────────────────────────────────────┘ │
│ ⚠ Feedback line                                      [Run] [Cancel] │
└──────────────────────────────────────────────────────────────────────┘
```

- **Analysis list.** One list per family, in sections taken from the analysis types, with a
  *Recent* section on top (up to three). A row is the name, then what it reports in
  `PlaceholderText` at the right. List rows have no mnemonics; the *Analysis* group box has
  one, and the filter field has an accessible name. Typing in the filter narrows the list;
  Up/Down move from the filter into the list, Enter runs. The list is about six rows high and
  scrolls, so the dialog keeps its size.
- **Options** sit under the data at the height of their page. Fields that belong together sit
  on one line (*Fit only X from [ ] to [ ]*, with the count of points used after them).
  Values the user would otherwise type as text (a range, fixed parameters) are number fields
  or a table, never a syntax to learn. The Fix table has a row per model parameter (*Fix*, *Parameter*,
  *Value*); ticking *Fix* fills in the sketch's example value, and the last free parameter
  cannot be ticked. Both write the same stored text as before, so saved projects do not
  change.
- **About this analysis** takes the rest of the right column's height. From the top: the
  equation (fits) or the null hypothesis and assumptions (tests), the sketch (fits), the
  sentence that says what will run, and a “use when” line in `PlaceholderText`. The sketch is
  drawn from the model with `Link` for the curve, `PlaceholderText` for markers and labels,
  and `Highlight` for a fixed parameter; it is an illustration, never a fit of the data. All
  of this text is data on the analysis types (`AnalysisType.about`, `CurveFit.equation`),
  never written in the dialog; the equation is rendered from the formula language.
- **Height.** The dialog is a grid: *Data* is as high as *Analysis*, and *Options* starts
  level with *About this analysis* and is exactly as high, taking the extra height with it.
  A parameter table that does not fit scrolls (down to two rows); other options that do not
  fit scroll inside *Options*. At 900 × 640 with Advanced open nothing is cut off.

## 12. Format dialog

Mockup: `docs/mockups/format-dialog.html`. A workbench dialog (section 1) whose sections are
the tabs *Graph*, *Axes*, *Series*, *Colors and text* and *Annotations*, with two changes:

```
┌ Format graph ────────────────────────────────────────────────────────┐
│ [Graph] [Axes] [Series] [Colors and text] [Annotations]              │
│ One sentence on the section.                                         │
│ Axis [X axis|Y axis]           ┌ Preview ───────────────────────────┐ │
│ ┌ Title and scale ─────────┐   │                                    │ │
│ ┌ Ticks and numbers ───────┐   │  the graph, as it will look        │ │
│ ┌ Lines (both axes) ───────┐   │  (the same place on every tab)     │ │
│                                └────────────────────────────────────┘ │
│ ⚠ Feedback line                                    [Apply] [Cancel] │
└──────────────────────────────────────────────────────────────────────┘
```

- **The preview never moves.** It fills the right column on every tab, so switching tabs
  changes only the left.
- **Every option is shown.** No collapsed sections: the options of a tab sit on the left in
  group boxes, each named for what it sets. An option that does not apply is disabled, not
  hidden (error-bar options while *Error bars* is None).
- **Axes.** The axis is chosen with joined buttons (*X axis | Y axis*) above its options; the
  arrow keys move between them. *Title and scale* and *Ticks and numbers* belong to the
  chosen axis; *Lines (both axes)* holds what the whole graph shares (frame, tick direction,
  line width, tick length).
- **Series.** The series list is on top and takes the height the options leave, down to
  three rows (it then scrolls); a taller dialog shows more rows. *Legend label* is
  disabled unless one entry of the legend is selected. Under it, *Symbol and line*
  and *Error bars*, or *Comparisons* when only the comparisons are selected.
- **Annotations** (since 1.7). The list, with *Add…*, *Remove*, *Move up* and *Move down*, over
  *Selected annotation*. Its rows depend on the kind (a text has no line, an arrow no fill),
  so rows that do not apply are left out here. A line under them says what the anchor means
  for the numbers in *Place*: units of the axes, or percent of the page. Several of a kind
  are numbered (*Arrow 1*, *Arrow 2*); lines and bands at axis values are listed by them (*Line: Y = 0*,
  *Band: X = 1 to 2*), and *Place* has only the fields they need. The preview marks the selected one with the handles
  it has on the graph, and a click on another one selects it. A value that is not in the results
  now is listed as "?", and the line under the options says so. Bold and italic are the format
  buttons of the text field only.

- **Heat maps** (since 1.8). Options that no heat map has are left out, not disabled: the
  series options, the legend place and the color scheme. *Series* is then only the list of
  columns. *Graph* has *Row names*, *Columns*, *Scale values* and *Show the values*, the same rows
  as in the Plot window (`src/curvis/ui/heat_map_options.py`). On *Axes*, *Color bar* takes the
  place of the right-hand Y axis; a line says why the two axes of names have no range.
  *Colors and text* starts with *Color scale*: a list with a picture of each scale, *Reverse*,
  and *Middle* for a diverging one.

## 13. Match style dialog

Mockup: `docs/mockups/match-style.html`. A workbench dialog (section 1) without choice tabs,
900 × 640 like the workbench dialogs; the OK button is *Match*.

- **Left column.** *Look like* (the source): a list with the sections *Saved styles* (with
  where each is kept at the right, in `PlaceholderText`) and *Graphs* (with their table), then
  *Save as style…*, *Edit…*, *Import…* and *Delete*. *Edit…* and *Delete* act on a saved
  style and are disabled with a reason while a graph is picked. Under it, *Apply to* (the
  targets, stretch 1): every graph of the project with a check box, grouped by table, with its
  type at the right, and a header check box that ticks all (partly ticked when some are).
  The source is shown with the disabled text colour and cannot be ticked.
- **Right column.** *What to match*: seven check boxes in two columns, then *Axis range* with
  three radio buttons, indented. Under it, *Preview* (stretch 1): a list to pick the ticked
  graph shown, *Now* and *After* side by side, and a three-column list of how its series are
  matched (series, the source series or *Next in pattern* with a colour swatch, and why, in
  `PlaceholderText`).
- **Feedback line**: how many graphs will change and what is skipped (“3 graphs will change.
  Error bands are skipped on Box graph 1, which has none.”); with nothing ticked, *Match* is
  disabled with “Tick a graph to change.”
- **Edit style** is the Format dialog (section 12) titled “Edit style · <name>”, with *Preview
  with* above the preview, *Export…* at the left of the button row, and *Save* as OK. Its
  *Series* tab lists the style's series in order (*Add series*, *Remove*) and ends with a dim
  row “Further series continue the pattern”.
- **Save style** is a simple dialog: *Name*, and *Keep in* with *This project* (the default)
  and *All projects (Settings)*. A name used in that place asks to replace it.
- **Icon** (`match_style.svg`): a stamp tilted clockwise (object) above the imprint of three
  bars on a baseline, tallest at the left (action).

## 14. Layouts

A layout fills the project tab: the page at the left (stretch 1), its side panel at the right,
with a splitter between them. The table, Results and Graph panels are hidden, and table actions
are disabled with a reason.

- **Layout toolbar**: the page size with a menu (*Single column* … *Custom*, the present one
  checked, then *Page setup…*), *Letters* (A, a, (a) or none, then *Letters and annotations…*),
  *Annotate* (text, arrow, line, rectangle) and *Match style*, then *Copy layout* and *Export
  layout*, with the icons they have for a graph.
- **Page.** White in both themes, as large as fits (or as the zoom under it says, section 7) with 24 px around it, on a `Window` darkened
  by 8 %. An empty page says how to start. A selected panel has a 1.5 px `Highlight` outline, and
  handles (8 px squares, as annotations have) when it is the only one. While a panel is dragged,
  thin lines show what it snapped to (6 px reach).
- **Lined-up plots.** *Line up plots* comes after the six *Align* buttons, and last in the *Align*
  submenu of the right-click menu. It lines up the plots of the graphs selected, and is pressed
  when exactly the graphs lined up with each other are selected; then it lines them up no more.
  It is disabled with a reason for fewer than two graphs, and when their panels share no edge.
  While a panel is dragged or resized, the plots of the others stay still, and line up when it is
  let go.
- **Letters** are drawn in the upper left corner of the panels, over them. *Letter the panel*
  (side panel and right-click menu) leaves a panel out, and the next one gets its letter.
  The Y axis of a graph stays 2 pt away from its letter: the plot shrinks at its top, only as
  much as needed. Images fill their panel, under the letter.
  A letter is dragged by itself (open hand over it) and snaps as panels do. Selected, it has
  the 1.5 px outline without handles, and the side panel says “Letter of …” and how to move it.
  The arrow keys move it by 0.5 mm, with Shift 5 mm; Delete leaves it out, and Enter or a
  double-click opens *Letters and annotations*. *Move letter* (right-click menu of a panel)
  selects it, and *Put letter back* is there once it was moved.
- **Annotations** are drawn over the panels and edited as on a graph (section 7), always
  anchored to the page. Panels and annotations are never selected together. Lines and bands at
  axis values are disabled with a reason: they belong to a graph.
- **Letters and annotations dialog** (workbench): *Letters* has their style, size, bold and
  italic, and the font and text size of the page; *Annotations* is the page of the Format dialog
  without the anchor. The preview is the page.
- **Side panel.** *Graphs* with a filter beside it, then a list of cards by table: a picture,
  the name, and “On this page” in `PlaceholderText`. A card is dragged onto the page; Enter or a
  double-click puts it in the first free place. Under it is what is selected: one panel has *X*,
  *Y*, *Width* and *Height* in mm, *Format graph*, *Go to graph* and *Remove from layout*;
  several have *Align* and *Distribute* (icon buttons, tooltip with the name) and *Remove from
  layout*. A selected annotation shows its name and how to move or change it.
- **Images.** *Import image* (icon button beside the filter) or files dropped on the page. They
  are listed under *Images*, after the tables; Delete or the right-click menu deletes one from
  the project. An image keeps its proportions, so it has handles at its corners only. Selected,
  it has *Crop image* in place of the graph buttons, and its resolution under the size, with ⚠
  below 300 dpi. A new image is at most as large as it is sharp at 300 dpi,
  but no less than 30 mm wide.
- **Graphs from other projects.** *Add from project* (icon button before *Import image*) opens
  a workbench dialog: *Project* (open projects, then recent ones, and *Browse…*), and its graphs
  by table with a picture and a check box. One copied before says “In this project” and cannot be
  ticked. The feedback line says when the project has unsaved changes (the saved file is read)
  or when graphs copied before are updated, too. The copies come last in the side panel, under
  “From Kinetics”; Delete or the right-click menu deletes one, after a warning. *Go to graph* is
  disabled with a reason, because their table has no tab.
- **Updates.** Curvis looks at the original files when a layout is shown or the window is
  activated. If what was copied has changed, a line under the filter says “Kinetics” has
  changed, with an *Update* button. A file that is not found is only mentioned after *Update
  graphs from projects* (Graph menu); *Pick original file…* in a copy's menu says where it is.
- **Crop image dialog** (Enter or a double-click): the image with a frame to drag at the left,
  what is cut off darkened, and the four edges in pixels (an SVG: in its own
  units) at the right. *Show
  whole image* undoes the crop. The scale on the page stays the same.
- **Export layout dialog** (simple): the one for graphs, with the size of the page in mm and, for
  an image, in pixels. The feedback line warns (⚠) of what would be cut off, blurred or left
  out; *Export…* stays enabled. It is disabled only for an image of more than 150 megapixels.
- **Right-click menus.** *Copy layout*, *Copy with data* (Windows) and *Export layout…* come last, after a separator, in the
  menu of the page, a panel, an image and an annotation.
- **Feedback.** A note at the bottom of the side panel says when panels reach past the page, or
  when a calculated value in a text is no longer in the results. Deleting an analysis or a table
  names the layouts whose texts use its values.
  Every change is one undo step named after it (“Move 2 panels”).
- **Keyboard.** Arrows move the selection 1 mm (Shift: 10 mm), Tab selects the next panel and then
  the annotations, Enter opens the Format dialog (an image: Crop image), Delete removes, Ctrl+A selects all, Esc none, F6 goes between the
  page and the side panel.
- **Drawing.** Each panel is drawn by itself, so an edit redraws only the panels it changes, one
  after another. Until the new one is there a panel keeps its last image.

## 15. Plot window

A workbench dialog (section 1) without choice tabs: its choices are pictures. *Plot* opens it
as “Plot Growth” with the button *Plot*, and *Change graph type* as “Change graph type” with
*Change*.

```
┌ Plot Growth ─────────────────────────────────────────────────────────┐
│ ┌ Graph type ──────────────────────────┐ ┌ Preview ────────────────┐ │
│ │ X and Y                              │ │                         │ │
│ │ [Scatter] [Points and line] [Line …] │ │  the graph              │ │
│ │ Groups                               │ │                         │ │
│ │ [Bar] [Horizontal bar] [Stacked …] … │ └─────────────────────────┘ │
│ │ [Box] [Violin]                       │                             │
│ │ Distribution        Survival  Needs… │ ┌ Options ────────────────┐ │
│ │ [Histogram] [QQ]    [Kaplan-Meier]   │ │ What the type shows     │ │
│ │ Results of an analysis  Needs …      │ │ Series      [All 8 … ▾] │ │
│ │ [Interaction] [Residual plot]        │ │ Error bars  [SD      ▾] │ │
│ └──────────────────────────────────────┘ └─────────────────────────┘ │
│ ⚠ Feedback line                                      [Plot] [Cancel] │
└──────────────────────────────────────────────────────────────────────┘
```

- **Types** are tiles of 89 px, or as wide as their name, with a 64 × 38 px picture over it, five in a row; a
  section with more goes on in a second row. The
  pictures (`src/curvis/ui/icons/plot_types/`) have the two tones of the toolbar icons. The
  chosen tile has a 2 px `Highlight` outline on `AlternateBase`. The left column is as wide as
  the tiles; extra width goes to the preview.
- **A type that is not available** uses the disabled text color. Its reason is its tooltip and
  stands in `PlaceholderText` next to the heading of its section, shortened with “…” if needed.
- **Options** show only what the chosen type has. An option the user changed stays when the
  type changes. *Show as*, *Points*, *Cumulative* and *Show mean* are the same rows in the
  Format dialog (`src/curvis/ui/value_options.py`). Error bars are disabled, with a tooltip, when no series has replicates or an
  Error column.
- **Series** looks like a combo box and opens a list of up to 8 rows, which scrolls, with *All*
  and *None* and, from 7 series on, a search field. A click anywhere on a row ticks it. The
  swatch has the color of the series in the preview; a series that is not drawn has none.
- **Preview.** Drawn by the Graph panel's renderer. Until new data are calculated, it keeps the
  graph it shows.
- **Keyboard.** The focus starts on the chosen type. The arrow keys go through the types that
  are available and choose them, so the tiles have no mnemonics. Tab goes on to the options.
  In the list of series, the down arrow goes from the search field to the list, Space ticks,
  and Enter or Esc closes it.

## 16. Plates

The mockup is `docs/mockups/plate.html`. A plate takes the place of its table in the tab.

- **Bar above the plate.** *Plate / Table* and *Show: Layout / Readings* are segmented buttons.
  *Subtract the mean blank* is a check box with the mean behind it. While the table is shown, a
  note in `PlaceholderText` says that its tinted cells come from the plate.
- **Wells** are as wide as the space allows, at most 130 px, with row letters and column
  numbers around them; the strip follows right under the last row. A well
  shows what is in it and, under it, its reading. A 384-well plate has room for one of the two, which
  *Show* picks. A missing name or concentration is written in the error color.
- **Colors.** The four roles are the only colors that are no palette roles (`ui/plate/colors.py`).
  The dark theme has the hues of the light one, dimmed until they do not glare.

  | Role | Light | Dark |
  | --- | --- | --- |
  | Standard | `#bfe3e0` | `#256a63` |
  | Sample | `#dbe6f6` | `#435e88` |
  | Control | `#e7dbf3` | `#6c4f85` |
  | Blank | `#dfe2e7` | `#595e64` |

  *Readings* uses the *Blues* scale of the heat maps, dimmed in the dark theme. Text on every
  well has at least 4.5 : 1 contrast. The role is also written in the well, so no color carries
  it alone. A well that is left out is struck through.
- **Strip under the plate.** The selected wells and their number, the role as segmented buttons, and
  the fields *Name*, *Concentration* with its unit, and *Dilution factor*. A field that differs between the wells is
  empty and says *Several*. A field that does nothing for the role is disabled. Leaving a field
  without typing changes nothing. A line under the fields says which wells are not in the table and
  what is missing, or which pasted cells were no numbers.
- **Words.** Always *plate layout*, since a *layout* is a page of graphs. *Dilution factor* is a
  plain number (10), written *DF 10* in a well, never a ratio.
- **Toolbar.** While a plate is shown, its toolbar takes the place of the table's: *Number samples*,
  *Dilution series*, *Leave out*, *Plate layouts*, *Plot* and *Analyze*. Actions that need the
  table are disabled, and their tooltip says to switch to it. The *Plate* menu has everything.
- **Dialogs.** *New plate*, *Number samples*, *Dilution series*, *Save plate layout*, *Manage plate
  layouts*, *Change unit* and *Other unit* are simple dialogs. The two that fill wells have a small
  preview of the plate, and the feedback line says what will be filled.
- **Keyboard.** Arrows move the current well, Shift extends the selection, Ctrl+A selects all, typing or F2
  edits a reading, Enter goes down and Tab right while editing, Delete clears the readings. Tab goes on
  to the roles and fields, F6 to the next pane.
