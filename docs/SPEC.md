# Curvis — Software Description

Oct 29, 2026 · @Max

## Overview

Curvis is a desktop application for analyzing and plotting scientific data. You enter or import measurements into data tables, then run statistical tests and curve fits and draw publication-ready graphs, all from one project window.

It is aimed at lab scientists who need common bench statistics, such as dose-response fits, enzyme kinetics, group comparisons and survival curves, without writing code.

It runs on Windows, macOS and Linux and has light and dark themes.

## Workflow

Data is imported or typed into a table, and calculated columns are written back into the same table. Analyses and graphs both read from that table, and curve fits can be overlaid on XY graphs.

## Data tables and formulas

Data lives in spreadsheet-style tables where every column has a role. The role tells Curvis how to analyze and plot that column.

| Column role | Used for |
| --- | --- |
| X | Independent variable, e.g. concentration or time |
| Y | Measured values |
| Error | Pre-computed error values for a Y column |
| Time + Event pair | Survival data: follow-up time plus an event or censoring flag |

Columns can be organized further:

- **Replicate groups** combine several Y columns into one series, from which mean, SD and SEM are calculated.
- **Category groups** define a second factor for two-way ANOVA and grouped charts.
- **Renaming in place.** Double-clicking a column name in the header edits it in place; Tab keeps the name and moves to the next column header on the right (Shift+Tab to the left), so a row of names can be typed in one go; Tab on the last column's name adds a Y column and edits its name. Replicate group and category names in the header edit the same way.
- **Bulk rename** relabels many columns and groups in one step.
- **Columns in a category.** A Y column put in a category directly (not through a replicate group) is a series of one column, with its values down the rows. The header shows its name, e.g. "Control", under the category's name. Its *full name* is "category: name" ("Male: Control"), so "Control" can be a column in every category. Full names are unique in the table (a column outside every category has its plain name as its full name). Formulas, copied and exported headers use the full name; a formula may use the short name where only one column has it. Renaming a category renames its columns' full names, and formulas follow. Taking a column out of its category makes its full name its name ("Male: Control"); putting a column into a category whose name begins its name drops that beginning ("Male: Control" put in Male is "Control"). A column cannot move into a category that already has a series of its name; Curvis says so. Undo restores the names exactly.
- **Empty columns.** A new table has an X column and three empty Y columns, A, B and C. They are ordinary columns: values are typed or pasted into them, and they can be renamed, given another role or deleted. While a column has no values, analyses do not tick it and new graphs leave it out. More columns are added with *Add column*, or by pressing Tab in the last column (in a cell or its header), which adds a Y column and moves into it; a paste that runs past the last column adds Y columns for the rest of it.

Columns and column groups are movable by drag and drop.

**Import.** CSV, TSV and Excel (.xlsx and .xls) files load through a preview dialog where you pick the header row, the delimiter (auto-detect, comma, semicolon, tab or space; for Excel, the sheet instead) and the decimal mark (auto-detect, point or comma; the default comes from Settings), and optionally the range of rows and columns to import. Auto-detect reads the mark only from cells that settle it ("1,5" or "1.234,5"); a cell such as "1,234" could be a thousands separator, so when nothing settles it the Settings default is used and the preview says so. In Excel the decimal mark applies to text cells only; number cells are used as they are.

**Prism import.** The data tables of GraphPad Prism files (.pzfx and .prism) import through a dialog that lists them, each ticked, with its kind and size; each imported table becomes a new table in the project (a blank selected table is replaced). XY tables give an X column and a Y column or replicate group per data set; column tables a Y column per data set; survival tables a Time column and an Event column per group; row titles a Text column. Grouped tables of raw values put each Prism column in a category, with one column per row (named by its row title) holding that row's replicates, ready for two-way ANOVA. Means entered with SD or SEM become a Y column with its Error column, and N a Text column (these are not put in categories); %CV, ± errors and upper/lower limits are kept as Text columns. Values Prism marks as excluded are left empty, with a note. Contingency, parts-of-whole, multiple-variables and nested tables, analyses, graphs and their styling are not imported; the dialog says so.

**Calculated columns.** The Calculate dialog adds derived columns from four ready-made calculations or a custom formula:

- Baseline subtraction
- Normalize to 0–100%
- Fold change relative to a reference value
- Custom formula

Formulas use `[column]` references, the operators + − × ÷ ^ and %, and the column functions FIRST, LAST, ROW(column, n) (the value in row n of a column), MIN, MAX, MEAN, SUM and COUNT. They are parsed safely. Calculated columns can be edited after they are created. Deleting a column that a formula uses writes its references as `#DELETED[name]` (like a spreadsheet's #REF!): the calculated column then reports "Column 'name' was deleted" until the formula is edited, and no other column of that name, now or later, is read in its place. Undo restores the formula.

One calculation can be applied to many columns at once: it makes one calculated column per selected column, named with a suffix. The selected columns can be **paired** with two roles, A and B (the names can be changed, e.g. "Control" and "Treated"). Columns are paired by position: the first B column with the first A column, and so on (index-matched replicates); a single A column goes with every B column. The same pairing is used later by paired analyses. Formulas refer to roles with `{A}` (the matching column), `{B}` (the column being calculated) and `{A:mean}` (the row-wise mean of all columns of the role, ignoring missing values). Baseline subtraction, fold change and custom formulas can use pairing; normalizing works on each column by itself, to its own minimum and maximum or to typed 0% and 100% values.

**Constants.** Formulas can use built-in physical constants (Avogadro, gas constant, Boltzmann, Planck, speed of light, elementary charge, Faraday, π and e). They can also use your own constants, saved either in the project or globally on your computer.

## Analyses

Curvis has 20 built-in analyses in three families. The Analyze dialog shows only the analyses your table can support. It opens on the family that best fits the data: survival when there are time/event pairs, curve fits when there are XY pairs, and group comparisons otherwise.

In the dialog the analyses of a family are one list, grouped in sections (for curve fits: linear, dose-response, kinetics and shape-based), with recently used ones on top and a filter field to find one by name or by what it reports. The options sit under the data: a fit's X range is two number fields, and parameters are fixed in a table (a *Fix* check box and a value per parameter), so nothing has to be typed in a syntax. A panel, *About this analysis*, explains the chosen analysis before it runs: for a fit, its equation and a sketch of its curve with the parameters marked (a fixed parameter shown at its value); for a test, its null hypothesis and assumptions; for every analysis, one sentence on what will run and when to use it.

| Family | Analysis | Details |
| --- | --- | --- |
| Compare groups | Descriptive statistics | n, mean, SD, SEM and 95% confidence interval of each replicate group, row by row |
| Compare groups | t-test | Unpaired or paired; mean difference with a confidence interval |
| Compare groups | One-way ANOVA | Ordinary or repeated measures; Dunnett (vs. control), Holm or Tukey post-hoc tests |
| Compare groups | Two-way ANOVA | Two named factors, built from category groups; Tukey post-hoc test for each significant factor |
| Compare groups | Mann-Whitney U | Non-parametric test for two groups |
| Compare groups | Kruskal-Wallis | Non-parametric test for 3+ groups; Dunn post-hoc test (all pairs or vs. control, Holm-corrected) |
| Fit a curve: linear | Linear regression; polynomial of degree 2, 3 or a custom degree (2–6) | Slope, intercept, R² and confidence bands |
| Fit a curve: sigmoidal / dose-response | Hill 4PL (Hill slope sign is free), 3PL (bottom fixed at 0), biphasic | EC50, Hill slope, top and bottom |
| Fit a curve: kinetics | Exponential association, exponential decay, Michaelis-Menten | Rate constants, plateaus, Vmax and Km |
| Fit a curve: shape-based | Bell-shaped, Gaussian | Peak center, width and amplitude |
| Fit a curve: area | Area under the curve (trapezoid rule) | Area above, below and net of a baseline (a value, or Y at the first X) over all X or an X range; the peaks with their start, end, highest point and area; SE and 95% CI of the net area for series with replicates |
| Survival | Kaplan-Meier | Survival curves with 95% confidence intervals |

Curve fits use lmfit (least-squares fitting with parameter constraints) and report each parameter with its standard error and confidence interval. A fit can be limited to an X range, and several series can be fitted in one run.

Area under the curve uses the linear trapezoid rule on the mean of each series at each X, with no smoothing and no extrapolation (points without a value are skipped; rows with the same X are averaged). A segment that crosses the baseline is split at the crossing, found by linear interpolation, so the areas above and below are counted apart; the net area is above minus below. A peak is a region on one side of the baseline between two crossings or a crossing and the end of the data; peaks lower than a share of the distance from the lowest to the highest Y (10% by default) are ignored, and regions below the baseline count as peaks only when asked. For series with replicates the SE of the net area comes from the SD and n at each X (Bailer's method, as Prism uses), and the 95% CI is the net area ± 1.96 · SE; the area of each replicate column can also be reported. The fixtures are checked against `DescTools::AUC` and `PK::auc` in R.

Results appear in a Results panel next to the data, with significance stars (\*, \*\*, \*\*\*). The values can be copied with Ctrl+C. An analysis keeps a link to its source table, so you can change its parameters and run it again later. Recently used analyses are remembered.

## Graphs

Graphs are drawn directly from a data table. You pick a chart family from the toolbar, and the graph redraws when the data changes. The graph appears in a Graph panel next to the data. The user can toggle between Result and Graph panel.

| Chart family | Variants |
| --- | --- |
| XY | Scatter and line plots with error bars (SD, SEM, 95% CI, range or interquartile range of the replicates, or an Error column), and fitted curves overlaid |
| Bar | Bar, horizontal bar, box, violin (trimmed at the data range or not), scatter and histogram (automatic bins, a number of bins, or a bin width and start); grouped bar, horizontal bar, box and violin for category groups, clustered by replicate group (colored by category) or by category (colored by replicate group); option to show individual values with symbols |
| Survival | Kaplan-Meier step curves with confidence bands |
| Interaction | Plot of two-way ANOVA results |

The Format dialog controls:

- Graph title, graph type (the types of its family: XY and Bar graphs can change between theirs; survival and interaction graphs keep theirs), size (Tall 4 × 6 cm, Wide 9 × 6 cm, Square 6 × 6 cm, or a custom width and height), whether the graph shows a legend, and where: outside the plot (the default) or inside it
- Each axis: title, range, label, linear or log scale, and the angle of the X tick labels (Auto, horizontal, 45° or 90°; Auto turns them when they do not fit side by side)
- Ticks of each number axis: major ticks every Auto (as before) or a typed step (such as 0.5 or 25), starting at a round multiple of the step; minor ticks Auto, None, or 1 to 9 between each two major ticks. On a log axis, major ticks every decade (Auto) or every 2, 3 … decades, and minor ticks Auto (on) or None. A step that would give more than 50 ticks is refused, with a reason under the field. Category axes (bar groups, interaction levels) keep their names.
- Number format of the tick labels of each number axis: Auto (as before), a fixed number of decimals (0 to 6), or scientific (1.5 × 10³); on a log axis also powers of ten (10⁻³, 10³). A thousands separator (none, a comma or a thin space; the decimal mark is a point), and a prefix and a suffix added to every label (for example %, or a unit such as h). They are stored with the graph, so it looks the same on every computer.
- Axis extras: gridlines for each number axis (None, the default; Major; or Major and minor), drawn behind the data in a light tint of the chart's ink, minor ones dotted, at the ticks of the axis; category axes have none. Each number axis can be reversed (values run from high to low), also on a log axis and with a typed range. The frame of the graph is Open (the left and bottom axis lines, the default) or Box (also lines on the top and the right, without ticks or labels). Ticks point Out (the default), In or Across, major and minor alike.
- Axis breaks: a linear number axis can skip a range of values (Off by default; a typed "from" and "to", such as 50 to 400). The axis then shows two parts with a small gap between them, and two short slanted lines cross the axis line at the gap (on both sides with a Box frame). Each part gets room in proportion to the values it shows (Auto), or the lower part gets a typed share of the axis (10% to 90%). Ticks and gridlines follow each part, with the same step and number format. Points inside the skipped range are not drawn; lines, bars, error bars and fitted curves that cross it are cut at the gap. A break outside the axis range, one whose "from" is not below its "to", and a break on a log axis are refused, with a reason under the field; category axes have none.
- Axis lines: the axis lines, the Box frame and the ticks share one line width, Auto (0.75 pt, as before) or a typed width from 0.25 to 5 pt. Major ticks are Auto (3.75 pt long, as before) or a typed length from 0 to 20 pt; minor ticks are two thirds as long. A width or length outside the range is refused, with a reason under the field.
- Each series: symbol, symbol size, line style, line width, color, error-bar type and whether it is listed in the legend; series can be added, removed and reordered
- Error bars of each series: the type (None, SD, SEM, 95% CI, Range, Interquartile range; Error column for an XY column that has one), the direction (Auto, Both, Above or Below; Right or Left on horizontal bars), the line width, the color (Auto, or a color of the palette or any color) and the cap width (Auto, or a width in points; 0 draws no caps). Auto keeps the look of the graph type: bars and column scatter draw ink error bars, bars only away from zero, and XY points draw them in the series color, both ways. SD, SEM and 95% CI (mean ± t₀.₉₇₅,ₙ₋₁ · SEM) and the range (minimum to maximum) are drawn around the mean; the interquartile range (Q1 to Q3, the quartiles of box plots) around the median, so a bar or point with IQR error bars shows the median. They apply to bar, horizontal bar, column scatter and grouped graphs, and to XY series with replicates; interaction graphs keep SD and SEM, which come from the two-way ANOVA. A group with too few values for its error bar (n < 2 for SD, SEM and 95% CI) is drawn without one.
- Error bands: on XY graphs, a series' error bars can be shown as **Bars** (the default) or as a **Band**: a shaded area from the lower to the upper end of each point's error bar, joined point to point, for every error type and direction. Its color is the error-bar color (Auto: the series color); its opacity is set in the color picker (Auto: 18%). The band has a gap at a point without an error bar and is cut at an axis break.
- Fill to a baseline: on XY graphs, the area between a series' line and a horizontal baseline (a typed value, 0 by default) can be shaded, in the series color (Auto) or any color, and optionally in a second color below the baseline. Where the line crosses the baseline the fill is split at the crossing, so the colors change exactly there. Each color has its own opacity, set in the color picker (Auto: 18%). On a log Y axis the baseline must be above 0. Fills are drawn behind lines, symbols and error bars, and count as data for the legend inside the plot.
- Fitted curves laid over the graph, listed with the series; they can be removed
- Color scheme, chart font (DejaVu Sans, Liberation Sans, Liberation Serif or Inter, bundled with Curvis so a graph looks the same on screen, in exports and on every computer) and chart text size
- Formatted titles: the graph title and the axis titles can have superscript, subscript, bold and italic parts (IC₅₀, 10⁻³, *Escherichia coli*). Buttons next to each title field apply them to the selected text, also with Ctrl+Shift+= (superscript), Ctrl+= (subscript), Ctrl+B and Ctrl+I. A *Symbol* button inserts Greek letters and µ ° ± × ≤ ≥. The field shows the formatting as it will be drawn. Formatting comes only from the buttons and shortcuts, never from typed codes, so a title such as "a_b" or "$5" is drawn as typed.
- Text styles: the title, the axis titles, the tick labels and the legend each have their own size (Auto by default: the title 1.2 × the chart text size, the rest the chart text size) and can be bold or italic. Changing the chart text size changes every size left on Auto. Each bundled chart font comes with its bold, italic and bold italic styles.

The graph's page leaves room for everything it shows: tick labels that reach past the plot get a margin, turned labels too long for the page are shortened with "…", and a legend too wide or too tall for the right of the plot goes under it.

The legend never takes over the graph. Under the plot it is at most 30% of the page height: it uses as many columns as fit, then smaller text (down to 75% of the chart text, and not below 6 pt), then names shortened in the middle with "…" (keeping their beginning and end), and when even that is not enough it lists as many series as fit and ends with "+N more". Inside the plot, the legend goes in the first corner (upper right, upper left, lower right, lower left) where it covers no data: no point, line, error bar, band, bar, box or bracket. It may take smaller text or two or three columns to fit a corner. When every corner has data, the legend goes outside instead. A data edit that fills its corner moves it.

The Graph panel has a small toolbar to change the graph type (scatter, line, bar or box), show comparisons, format, match the style of, delete and export the graph shown.

- **Graph names.** The Graph panel lists a table's graphs by name. A graph is named after its family and number ("Bar graph 2", shown with its title) until it is renamed: in place over the list (*Rename graph*, Ctrl+Shift+M, in the Graph menu, the command palette or the list's context menu) or in the *Name* field of the Format dialog. The name is not drawn on the graph (the title is). Two graphs of one table cannot have the same name (ignoring case); a blank name gives the default one back. Renaming can be undone.
- **Comparisons on graphs.** Bar, box, violin and column-scatter graphs with one bar per group can show the comparisons of a t-test, Mann-Whitney U test, one-way ANOVA post-hoc test (Tukey, Holm or Dunnett) or Dunn's test after Kruskal-Wallis of the same table: a bracket between each pair of groups compared, with stars above it (\* P < 0.05, \*\* P < 0.01, \*\*\* P < 0.001). They are added by the user, never automatically: *Show comparisons* in the Graph panel toolbar and Graph menu, or *Add* in the Format dialog's series list, picks the analysis. Brackets stack so they do not overlap, the shortest spans lowest, and the Y axis grows to fit them; Dunnett's brackets go from the control to each group. The Format dialog chooses stars or the P value (shown as the Settings say) and whether non-significant pairs are shown as "ns" (off by default). The graph keeps a link to the analysis: running it again redraws the brackets, and deleting it removes them. Grouped graphs and two-way ANOVA are not covered.
- **Match style.** Makes graphs look like another graph or a saved style, without touching their data. *Match style…* (Ctrl+Shift+L, in the Graph panel toolbar after *Format graph…*, the Graph menu, the graph list's context menu and the command palette) opens a dialog that lists, under *Look like*, the saved styles and every graph of the project, and under *Apply to* every graph of the project, grouped by table, with the graph shown ticked (the source cannot be ticked). A live preview shows one ticked graph before and after. *Match* changes all ticked graphs in one undo step.
  - *What to match* has six parts, all ticked by default: **Size and legend** (size, whether the legend is shown and where); **Axes and ticks** (for each number axis: scale, tick step, minor ticks, number format, gridlines, reversal and break; for the graph: frame, tick direction, axis line width and tick length; and the X label angle); **Font and text sizes** (chart font, chart text size, text styles); **Colors** (the palette and each series' color); **Series styles** (symbol, size, line, error-bar type and look, shown as bars or a band, fill to a baseline); **Comparison labels** (stars or P values, "ns"). Never matched: the graph type, the name, the title and axis titles, which series are shown and listed in the legend, an Error column, fitted curves and the link to a comparison analysis.
  - *Axis range*: **Keep each graph's own** (the default), **Same as the source** (Auto or the typed range of the source; not offered for a saved style), or **One range that fits all the graphs**: each number axis of the ticked graphs and the source graph gets the same typed range, the smallest that shows all their data, rounded as Auto rounds. Category axes keep theirs.
  - Series are matched by name first (the name in the legend, ignoring case), then by position among the series left. A graph with more series than the source continues its pattern: the next colors of the source's palette and the next symbols. The dialog lists how the previewed graph's series are matched.
  - What does not apply to a graph is skipped, and the dialog says what (an error band on a bar graph, comparison labels on a graph without comparisons, an axis break outside a graph's range, an error-bar type its graph type does not offer).
- **Saved styles.** *Save as style…* in the Match style dialog saves the look of the graph picked under *Look like* under a name, kept in **this project** (saved in the `.cvp` file, so it travels with the project) or in **all projects** (in the Settings, like palettes). A saved style holds the six parts above and the style of each series in order, with the name of the series it came from; it holds no axis range. Saved styles can be edited (*Edit…*: the Format dialog without the options a style does not hold, with *Preview with* to draw it on any graph of the project, or a sample graph when there is none), renamed and deleted, and exported to and imported from a `.cvstyle` file (*Export…*, *Import…*) to share them. *Edit style…* and *Import style…* are also in the Graph menu and the command palette. Editing or deleting a saved style does not change graphs that matched it earlier. Saving, renaming, editing and deleting a project's style can be undone.

Deleting a graph or an analysis asks first (the Results panel has *Delete…* next to *Edit…*) and can be undone. Deleting a curve fit also removes its curves from the graphs that show them.

Clicking a legend entry on XY and survival charts toggles that series on or off. Graphs export as PNG (at a chosen resolution), SVG or PDF, at the graph's size.

## Projects, history and settings

- **Projects.** All of a project's tables, graphs and analyses, plus its own constants, are saved together in one `.cvp` file. Each document opens as a tab in the main window.
- **Tables in a project.** A project holds one or more tables, shown as tabs along the bottom of the project's tab, like the sheets of a spreadsheet. The Results and Graph panels show the analyses and graphs of the selected table, and Import data and the table toolbar act on it. Each table remembers, while the project is open, the graph and the analysis last shown for it and where it was: the selected cells and the scroll position. Switching back to a table brings them back (a table not shown before starts at its top left, on its first graph and analysis). This is not saved in the project file. *New table* (File menu, the + after the last table tab, Ctrl+Shift+N) adds a blank table after the selected one. Table tabs can be renamed (double-click) and reordered (drag). Closing a table deletes it, with its calculated columns, analyses and graphs, after a warning that lists them; Undo brings it back. A project always keeps at least one table, so the last table cannot be closed.
- **Toolbars.** A main toolbar with New project, Open project, Save project, Undo and Redo, and a table toolbar with Import data, Add column, Group as replicates, Set category, Calculate, Plot and Analyze. Plot opens the chart families to pick from. When whole columns are selected, the new graph draws only the series (or Time + Event pairs) with a selected column; with no whole column selected it draws every series of the table. An interaction graph always draws its two-way ANOVA. Every toolbar button is also in the menus and the command palette.
- **Main window.** Curvis always starts with its main window maximised, on every platform. Un-maximising gives a 1200 × 800 window.
- **Launcher.** On start-up, and whenever no project is open, a launcher screen shows a row of tiles to start from (a blank project and the sample projects, each sample with a small picture of its graph), an Open button, and a list of recent projects with their folder and a relative timestamp (e.g. "2 days ago"). A recent project opens with one click; right-clicking it offers to remove it from the list (the file is kept). A missing file is shown as "File not found".
- **Undo and redo.** Each document keeps up to 50 undo steps.
- **Autosave and recovery.** Every few minutes (3 by default, set in Settings), each open project with unsaved changes, including one never saved, is written as a recovery copy to the app's own data folder. A recovery copy never replaces the project file and is deleted when the project is saved, closed or its changes discarded. If Curvis did not close normally, the launcher shows the recovered projects with their name and the time of the copy; each can be opened or discarded, and copies are kept until then. A recovered project opens with unsaved changes, and Save writes to its original file, after a warning if that file was changed since the copy was made. Its undo history starts empty; its change log is kept.
- **Settings.**
  - Appearance: theme (light, dark or follow the system).
  - New graphs: default color palette for new columns and series (with a palette editor), default graph size (one of the Format dialog's sizes or a custom width and height), chart font and chart text size, and a style for new graphs (None, the default, or a saved style kept in all projects), which new graphs take on top of these.
  - Tables: the number of decimal places shown in calculated columns, and the default decimal mark for import (point or comma).
  - Results: how P values are shown: "P < 0.001" (the default), "P < 0.0001", or exact (e.g. 2.3 × 10⁻⁷). This changes only the display; stored results keep full precision, and the significance stars do not change.
  - Export: default file format and PNG resolution, filled in by the Export dialog.
  - Projects: how often to autosave a recovery copy (1–30 minutes, default 3; autosave is always on), and *Clear recent projects*, which asks first and keeps the files.
  - Privacy: keep a local crash log (off by default; nothing is sent), and check for updates when Curvis starts (on by default; see *Updates*).
  - *Reset to defaults* asks first and restores every setting above; recent projects, global constants and recovery copies are kept.

  Settings only give starting values. A new graph copies the palette, size, font and text size into its own definition, so changing a setting later does not change existing graphs, and a project looks the same on every computer. Only the theme and the display of numbers and P values follow the current settings.

## Updates

- **Checking.** A few seconds after start-up (so start-up is not slower), Curvis asks GitHub Releases whether a newer version is out, unless Settings turn this off. The request carries no data about the user or their projects. Pre-releases are offered only to someone running a pre-release. *Check for updates…* in the Help menu and the command palette checks at any time and says what it found, also "Curvis 1.0.0 is the newest version." and a failure to reach GitHub; the check at start-up says nothing unless there is an update.
- **The update bar.** A newer version shows a bar across the top of the window: "Curvis 1.1.0 is available." with *Install and restart*, *What's new* (the release notes), *Skip this version* (not offered at start-up again; the Help menu still finds it) and a close button (*Not now*).
- **Installing.** *Install and restart* downloads the release's file for this computer and checks its SHA-256 against the release's `SHA256SUMS.txt` (and GitHub's own digest); a file that does not match is deleted and nothing is installed. Then Curvis asks to save unsaved projects, as when quitting (Cancel keeps Curvis open and the download), installs the new version over the old one and starts it. No uninstall is needed, and settings, recent projects, global constants and project files are kept. Windows: the installer runs with its progress window; an all-users install asks for administrator rights. macOS: the new `Curvis.app` replaces the old one. AppImage: the new file replaces the old one. `.deb`: Curvis asks for the password (`pkexec`) to install the package. Where Curvis cannot replace itself (no write access, no `pkexec`), it downloads the file and opens it for the user; run from source, it links to the release page.
- **About Curvis.** *About Curvis* in the Help menu (on macOS, in the application menu) and the command palette shows the name, the version ("Version 1.4.0", selectable to copy), one line on what Curvis is and the licence.

## Planned after 1.0

Not part of 1.0; do not build. Listed so that 1.0 does not make it harder.

- **Editable legend labels.** The name a series has in the legend can be changed in the Format dialog (and formatted like the titles), without renaming its column. A blank label gives the column's name back.
- **Excluding values.** The user marks single values as excluded: they stay in the table, shown as excluded, and analyses and graphs leave them out. Prism import already keeps the values Prism marks as excluded and their places (they import empty in 1.0), so they can then import as excluded. Needs a per-column mask in the project file (a `schema_version` bump with a migration) and fixtures that check analyses skip excluded values.
- **User-defined curve fits.** The user types a model as a formula (in the same formula language, never evaluated as Python), names its parameters and gives starting values; it appears in the Analyze dialog under its own section, with a sketch drawn from the formula and the same parameter table as the built-in fits (later with bounds). Validation comes from the fit engine (NIST StRD and fixtures for general formulas), as a user's model has no R reference of its own.
