# Changelog

Curvis follows [semantic versioning](https://semver.org/). A project saved by one
version opens in every later version.

## Unreleased

**Sharing projects:** projects and style files saved by this version do not open in 1.7.0
or earlier.

### New

- **The Plot window.** **Plot** shows every graph type with a picture and a preview, and starts on
  one that suits the table. Choose the series, error bars, clusters and individual values there
  too. **Change graph type** opens the same window for the graph shown.
- **Line only** graphs: a line without symbols, with its error bars as a shaded band.
- **Stacked bar** graphs for tables with categories, as values or as 100%, with error bars and
  individual values.
- **Before-after** graphs: paired values joined by lines, matched as the paired t-test and the
  Wilcoxon signed-rank test match them, with the mean if you like.
- **More options for graphs:** every replicate as its own symbol on XY graphs, column scatter in
  clusters, histograms in percent or cumulative, and survival in percent.
- **Heat maps** of a table, with z-scores per row or column if you like, and **correlation
  matrices** of a correlation analysis. They have five color scales that work with color
  blindness, a color bar, and optional values in the cells. Empty and excluded cells are marked.
- **Plates.** **New plate…** makes a plate of 6 to 384 wells that fills a table for you. Say what
  is in each well, or use **Number samples** and **Dilution series**, and paste the readings as a
  grid. Subtract the mean blank, leave wells out, and save the plate layout for the next plate.
- **Dilution factors** when you interpolate unknowns: the results show the concentration in the
  well and in the original sample.
- **Zoom** graphs and layouts from 25% to 400%, with a slider under them, Ctrl+wheel, a pinch,
  or Ctrl+=, Ctrl+- and Ctrl+0. Ctrl+- now deletes columns only while the table is active.
- **Repeat an experiment without setting it up again.** **Duplicate table** copies a table with
  its calculated columns, analyses and graphs, and **Duplicate table without data** does so with
  empty columns. **Apply to another table…** puts them on a table you already have, after showing
  which columns were matched and what is left out. They are in the File menu and the menu of a
  table's tab.
- **Export data…** (File menu) writes tables, results and graphs to an Excel workbook, with a
  sheet for each table and each analysis, or the tables to CSV files. Numbers keep all their
  digits. In a workbook, excluded values are struck through; in CSV they are empty.
- **Line up plots on layouts.** Select graphs and click **Line up plots**, after the **Align**
  buttons: their plots, axis lines and axis titles are then in line, whatever the width of their
  tick labels, on screen and in exports. They stay in line when the data change.

### Changed

- The command palette has **Plot** and **Change graph type** in place of an entry for each graph
  type.
- **Scatter and line graphs are the same graph in different formats.** Changing the type sets the
  symbols and lines of the series, and the type shown follows their format. Changing a line
  graph to a scatter now also removes its lines.

### Fixed

- **Histograms with decimal bin edges** counted some values that lie on an edge in the next
  bin: with bins 0.3 wide from 0, the value 0.9 counted in the bin above 0.9. They now count in
  the bin that ends there, as in R's `hist()`, and no empty bin is added after the largest
  value. Saved histograms with values on such edges change when they are opened.
- The dashed lines of violins are as long in exports as on screen.
- Exported graphs and layouts can be read by the others who use a shared folder (macOS and
  Linux); only you could open them.
- The line style **None** now removes the line on line graphs and interaction graphs, where
  a solid line was still drawn. Graphs and styles saved before look as they did.

## 1.7.0 — 2026-12-27

This release is about finished figures: several graphs on one page, with annotations, a second
Y axis and calculated values, exported for a journal or pasted into Word.

**Sharing projects:** projects saved by 1.7.0 do not open in 1.6.0 or earlier. If you
share projects, update Curvis on every computer first.

### New

- **TIFF export** for journals, at the resolution you choose: 8-bit RGB with LZW
  compression and no transparency, with the same pixels as the PNG. Or in
  CMYK for print, converted for coated paper (FOGRA39).
- **Copy graph** (Ctrl+Shift+C, in the Graph panel's toolbar and the Graph menu, or
  right-click the graph) puts the
  graph on the clipboard at its size, as a 300 dpi image and as a drawing (SVG on Windows
  and Linux, PDF on macOS), to paste into a document or slides.
- **Copy with data** (Windows; in the Graph menu and on a right-click, for graphs and layouts):
  paste a figure in Word or PowerPoint and double-click it there to change it in Curvis. Save
  puts the new figure back in the document. The document then holds the data of the figure;
  *Copy graph* and *Copy layout* still copy a picture without data.
- **Editable legend labels**: double-click a name in a graph's legend to change it, or use
  *Legend label* in the Format dialog (Series) or *Graph › Edit legend labels*. Labels can
  have superscript, subscript, bold and italic parts, stay when the column is renamed, and
  leave the table alone; a blank label gives the column's name back.
- **Annotations**: draw texts, arrows, lines and rectangles on a graph with *Annotate graph*
  (the Graph panel's toolbar and the Graph menu), then drag, resize or edit them in place, or
  set them exactly in the Format dialog. Each is anchored to the data, so an arrow keeps
  pointing at its value when the axes change, or to the page. *Match style* can copy their
  look. Select several to move them or line them up with each other; the lines of a text can
  be left, centered or right-aligned.
- **Lines and bands at axis values**: mark a value with a line across the plot (such as
  Y = 0) or shade a range (such as X = 1 to 2) with *Annotate graph*, which asks for
  the values. They follow the axes, and snap to the ticks when dragged; bands are drawn behind
  the data.
- **Calculated values in annotations**: put a number from the results, such as a Km, in a text
  annotation, or let a line or an edge of a band follow it (for example a band over its 95%
  confidence interval). Click *Insert a calculated value* (Ctrl+Shift+V) and pick the number.
  It changes when the data or the analysis change.
- **Constants from the results**: a project constant can take its value from an analysis, such
  as a Km from a fit, for calculated columns and your own fit equations. What uses it is
  calculated again when the results change. Right-click a number in the results and pick *Make
  constant from result…*, or click the button beside *Value* in the Constants dialog. The uncertainty of the value is not carried into what is calculated with it.
  Projects are saved in format 37; older projects open unchanged.
- **Layouts**: put several graphs on one page for a figure (the button beside *New table* at
  the bottom, or *New layout* in the File and Graph menus). Drag graphs from the side panel, then
  move, resize, align and distribute them, with the mouse, the keyboard or in millimeters. Each
  graph is redrawn at the size of its panel, so its text keeps its size, and it follows the
  data. Pages are 85 or 180 mm wide, A4, Letter or your own size. Panels are lettered A, a or
  (a) by their place, and texts, arrows, lines and rectangles can be drawn over the page, with
  calculated values in the texts. A graph makes room for its letter, and a letter that covers
  a part of an image can be dragged to another place.
- **Images on layouts**: import PNG, JPEG, TIFF and SVG files, such as gels and schemes, or drop
  them on the page. Crop and resize them; their proportions and the file itself never change.
  The side panel shows the resolution, with a warning below 300 dpi.
- **Export and copy layouts**: *Export layout…* writes a layout as PDF, SVG, PNG or TIFF at the
  exact size of its page, as it looks on screen, and warns before exporting of panels that are
  cut off, coarse images and graphs that cannot be drawn. *Copy layout* (Ctrl+Shift+C) puts the
  page on the clipboard. Both are also in the right-click menu everywhere on the page.
- **Sample project** *Multi-panel figure*: a finished layout with four graphs, on the start
  screen and under *File › New from sample*.
- **Graphs from other projects on layouts**: *Add from project* copies graphs of another
  project into this one, with their data and results, so a figure can combine several
  projects. The copies can be formatted here and keep working without the original. When the
  original changes, the side panel offers *Update*, which keeps your format; nothing is
  updated without asking.
- **Second Y axis**: on scatter and line graphs, put a series on a right-hand Y axis with
  *Y axis* in the Format dialog (Series), to show two measurements with different units
  together. The right axis has its own title, range, scale, ticks, number format and break,
  and lines and bands at Y values can follow it. *Match style* copies its look between graphs
  that have one.

- **Format what you click**: double-click or right-click the title, an axis or the graph
  to open the Format dialog on those options, with the series you clicked selected.

### Fixed

- Pearson correlation of a column with an infinite value (such as "inf" in an imported file)
  shows a message; it used to give r = 1 with P = 0.
- Correlation of extremely small values (below about 1e-160) no longer stops with an error,
  and Pearson's r of extremely large ones (above about 1e150) is no longer given as 0.
- When a project and its copy made with *Save as* were open at the same time, one could show
  calculated values, results or graphs of the other. Each now gets only its own.
- Renaming a replicate or category group updates the names in the results of its analyses,
  as renaming a column does.
- On screen, the line of an XY graph is cut at an axis break, as it is in exports.
- In exports, ticks that point into the plot are drawn over the symbols, as on screen.
- The buttons of the Graph panel's toolbar are equally wide.
- On screen, removing a graph's title gives its room to the plot at once. The room stayed
  empty until the graph was opened again.
- Names with "<" or "&" are drawn as typed in the legend on screen, as they were in exports.
- An exported SVG keeps the space after a superscript or subscript in a title ("R² = 0.98").
- With the crash log on, closing Curvis on Windows no longer ends in an error when the
  crash log's file is in use, for example by a second Curvis window.
- A project recovered after a crash keeps the styles and curve-fit equations saved in it.
  They were missing from the recovery copy, and saving the recovered project removed them
  from its file.

## 1.6.0 — 2026-12-22

### New

- **Nine more curve fits**: Boltzmann sigmoid; one-site and two-site saturation binding and
  competitive binding (with Ki from the radioligand's concentration and Kd); two-phase
  exponential association and decay; substrate inhibition; allosteric sigmoidal; and
  Gompertz growth. Each has every option of the other built-in fits.
- **Profile-likelihood confidence intervals** for every curve fit, the default for new
  fits. They need not be symmetric, and hold the true value more reliably when the data say
  little about a parameter. *Confidence intervals* under Advanced switches back to symmetric
  ones. Best-fit values and curves come first while slow intervals are calculated, and an
  edit calculates only the intervals of its series. Projects are saved in format 27; fits in older projects keep symmetric intervals.
- **Interpolating unknowns from a standard curve**: a row with a Y value and no X is an
  unknown. Tick *Interpolate unknowns* in any curve fit (section *Interpolate*) to read
  its X from the fitted curve, with a 95% confidence interval. Unknowns outside the range
  of the standards are marked, and get an X only with *Extrapolate beyond the standards*.
  *Write interpolated X to the table* puts the values in new columns. The interval
  includes the scatter of the unknown's own readings, so it is wider than Prism's.
  Projects are saved in format 26; older projects open unchanged, with interpolation off.
- **5PL (asymmetric) dose-response curve**, common for ELISA standard curves, with every
  option of the 4PL.
- **Shared parameters and comparing fits**: with two or more series, tick *Share* next to
  a parameter of any curve fit (built-in, user-defined, linear or polynomial) to fit one
  value for all series (global fitting). Under *Compare fits*, ask whether a parameter
  (such as the EC50) differs between the series, or whether one curve fits them all,
  with the extra sum-of-squares F test (default) or AICc. The results say which model is
  preferred in one sentence and show both fits. Projects are saved in format 24; older
  projects open unchanged, with nothing shared.
- **Your own curve-fit equations**: type an equation in X in the formula language under
  *Fit a curve*, section *User-defined*, and fit it like a built-in model (standard
  errors, confidence intervals, X range, several series, curves on graphs). Each
  parameter has an initial value (a number, or a rule such as *Y at smallest X* times a
  factor), optional limits, or a fixed value. Built-in, project and global constants
  keep their values. Equations are saved in the project or for all projects, and can be
  exported to and imported from `.cvfit` files. Projects are saved in format 23; older
  projects open unchanged.
- The options of every curve fit show its parameters in a table, always open: the *Fix*
  table is no longer in a collapsed Advanced section.

- **Math functions in formulas**: EXP, LN, LOG10, SQRT, ABS and the trigonometric
  functions SIN, COS, TAN, ASIN, ACOS and ATAN (in radians), which work row by row, and
  IF(condition, a, b) with the comparisons < <= > >= = and <> (also ≤ ≥ ≠, == and !=).
  A comparison gives 1 where it is true and 0 where it is false. The logarithm of 0 or a
  negative number, the square root of a negative number and ASIN or ACOS outside −1 to 1
  give an empty cell, as division by zero does.

### Fixed

- A curve fit with a limit of 0 on a parameter that is very small in its units, such as a
  Kd of 1.5e-10 M, was called ambiguous because the parameter counted as being on the limit.

## 1.5.1 — 2026-12-16

### New

- **Descriptive statistics** also give the minimum, Q1, median, Q3, maximum, range and
  interquartile range (quartiles as in box plots, R's type 6), each set an option that is
  on by default, and, under Advanced, the coefficient of variation (100 · SD / mean).
- Descriptive statistics name a series in a category group with its category
  ("Male: Control"), and the table of single columns gets a Category column.

### Changed

- The Results panel's **Edit analysis** and **Delete analysis** are icon buttons, like
  the Graph panel's toolbar; their tooltips name them.

Projects still use file format 22, so 1.5.0 opens projects saved with this version.

## 1.5.0 — 2026-12-15

### New

- **Exclude values** (Ctrl+E): leave single values, such as an outlier, out of analyses,
  graphs and formulas without deleting them. They stay in the table in grey italics, and
  results say how many excluded values they left out. Ctrl+E again includes them.
- Prism import keeps the values Prism marks as excluded as excluded values, instead of
  leaving their cells empty.
- **Wilcoxon signed-rank test** for two matched groups: the median of the differences
  and the Hodges-Lehmann estimate with its 95% confidence interval (exact below 200
  pairs, with the confidence it actually reaches). The result says whether the P value is exact.
- **Friedman test** for three or more matched groups, with Dunn's test of every pair or
  against a control. Both new tests can show comparison brackets on graphs.
- **Normality tests**: Shapiro-Wilk, D'Agostino-Pearson, Anderson-Darling and
  Kolmogorov-Smirnov for each group. Unpaired t tests and one-way ANOVA offer them with
  a **Test for normality** button; they never run on their own.
- **Correlation**: Pearson r with its 95% confidence interval, R² and P value, or Spearman's
  rank correlation with its P value and confidence interval. Tick two columns for one
  result, or three or more for a correlation matrix of every pair.
- **Compare survival curves**: the log-rank (Mantel-Cox) and Gehan-Breslow-Wilcoxon
  tests; for two curves, Mantel-Haenszel and log-rank hazard ratios and the ratio of the
  median survival times, each with a 95% confidence interval; for three or more, the
  log-rank test for trend and every pair compared, Holm-adjusted. A survival graph can
  show the P value in a corner.
- **Comparisons after two-way ANOVA**: compare the series within each category (such as
  treated against control at each time point), the categories within each series, or
  every cell, with Tukey's, Dunnett's, Šídák's or Bonferroni's test on the pooled error.
  Grouped bar, box and violin graphs can show them as brackets inside each cluster.
- **Repeated-measures two-way ANOVA**: the series, the categories or both measured on the
  same subjects (one per row), with the Greenhouse-Geisser correction, and the same
  multiple comparisons as the ordinary two-way ANOVA.
- **QQ plot** graph type: each value against the value a normal distribution predicts,
  with the line of identity.
- Two new sample projects on the start screen and under **File › New from sample**:
  **Paired comparison** (a Wilcoxon signed-rank test) and **Survival comparison**
  (Kaplan-Meier curves compared with the log-rank test).
- Projects use file format 22. Older projects open unchanged; Curvis 1.4 cannot open a
  project saved with this version.
- **Arch Linux**: Curvis is on the AUR as `curvis-bin` (`yay -S curvis-bin`), updated
  with every release.

### Fixed

- **Descriptive statistics** of a Y column that is not in a replicate group now summarise
  all its values (n, mean, SD, SEM and 95% CI), as in a column table, instead of giving
  each row on its own with n = 1. Replicate groups are still summarised row by row.
- A Y axis title longer than the plot is high is no longer cut off at the page edge:
  the plot gets shorter so that the whole title fits, on screen and on export. A Y axis
  title longer than the page is high is broken into lines, each no longer than the plot.

## 1.4.0 — 2026-12-09

### New

- **About Curvis** in the Help menu shows which version of Curvis is running.
- XY graphs can show a series' error bars as a shaded band instead of bars (Format,
  Series, Error bars, *Show as*), for every error type and direction. The band's color
  and opacity are set in the color picker (Auto: the series color at 18%).
- New analysis: **Area under the curve** (Fit a curve, Area). The net area above and
  below a baseline (a value or the Y at the first X), its peaks, and with replicates the
  SE and 95% CI of the net area. Optionally over part of the X range. Checked against R.
- XY graphs can shade the area between a series' line and a baseline (Format, Series,
  Fill), in one color or in a second color below the baseline, split exactly where the
  line crosses it. Each color's opacity is set in the color picker (Auto: 18%).
- **Match style…** (Ctrl+Shift+L) makes the ticked graphs, of any table, look like another
  graph or a saved style, for the parts you tick, in one undo step. Series are matched by
  name, then by position; *One range that fits all the graphs* gives them the same range.
- Saved styles, in the project or in the Settings: edit them in the Format dialog, rename,
  delete, export to and import from `.cvstyle` files, and pick one for new graphs.
- Projects use file format 21. Older projects open unchanged; Curvis 1.3 cannot open a
  project saved with this version.

## 1.3.0 — 2026-12-06

### New

- Curvis starts with its window maximised, on Windows, macOS and Linux.
- The axis lines, the Box frame and the ticks can be thicker or thinner (0.25 to 5 pt),
  and the ticks longer or shorter (0 to 20 pt; 0 draws none), in Format, Axes, Lines.
  Minor ticks are two thirds as long. Auto keeps the look as before.
- Projects use file format 18. Older projects open unchanged; Curvis 1.2 cannot open a
  project saved with this version.

### Changed

- The Format dialog shows every option of the Axes and Series tabs at once, in boxes,
  with nothing to open. The axis is chosen with *X axis* and *Y axis* buttons, and the
  preview stays in the same place on every tab. The dialog is a little taller.

## 1.2.0 — 2026-12-05

### New

- Graph and axis titles can have superscript, subscript, bold and italic parts (IC₅₀,
  10⁻³, *E. coli*): select text in a title field of the Format dialog and use the buttons
  next to it, or Ctrl+Shift+=, Ctrl+=, Ctrl+B and Ctrl+I. A Symbol button inserts Greek
  letters and symbols such as µ, °, ± and ≤.
- The title, axis titles, tick labels and legend each have their own size (Auto by
  default) and can be bold or italic, in Format, Colors and text. Every chart font now
  comes with its bold and italic styles.
- Each number axis has Ticks, numbers and lines options in Format, Axes: a major tick step (or
  every N decades on a log axis), minor ticks, and labels with a fixed number of
  decimals, in scientific notation (1.5 × 10³) or as powers of ten (10³) on a log axis,
  with a thousands separator, a prefix and a suffix (such as %). Auto keeps the ticks
  and labels as before.
- Error bars can show the 95% confidence interval of the mean, the range (minimum to
  maximum) or the interquartile range (around the median) on bar, column scatter and XY
  graphs.
- Error bars can be formatted: direction (both ways, above or below), line width, color
  and cap width, under *Format* next to *Error bars* in the Format dialog.
- Gridlines (major, or major and minor) for each number axis, a Reverse option that
  runs an axis from high to low, a Box frame (lines on all four sides) and ticks that
  point in or across the axis, in Format, Axes. New graphs look as before.
- A number axis can have a break, in Format, Axes, Ticks, numbers and lines: type the
  values to leave out (from and to). The axis shows two parts with a small gap and two
  slanted lines across the axis line. Lines, curves, error bars and bars that cross the
  break are cut at the gap. The lower part's size is Auto (in proportion to the values
  each part shows) or a typed share.
- Plot draws only the series of the whole columns selected in the table (one column of a
  replicate group draws the whole group). With no whole column selected, every series is
  drawn, as before.
- Projects use file format 17. Older projects open unchanged; Curvis 1.1 cannot open a
  project saved with this version.

### Fixed

- Exported graphs (PNG, SVG, PDF) show titles, axis titles and names with dollar signs
  as typed, as the Graph panel does. Before, text between two "$" signs, such as
  "Cost $5 to $10", was drawn as a math formula in the export.
- Minor ticks in the Graph panel are drawn in full ink, as in exports; they were half
  transparent.

## 1.1.0 — 2026-11-26

### Fixed

- The Windows installer removes the old version's program files before installing over
  it, so a file the new version no longer ships cannot be left behind.
- A legend with many or long series names no longer squashes the plot into a strip. Under
  the plot it takes at most 30% of the page height, using columns, then smaller text,
  then names shortened in the middle, and with very many series a last "+N more" entry.
- The Graph panel shows the whole page again after the page gets smaller on screen (a
  tall page changed to wide, or a narrower panel); before, it stayed too large and was
  cropped.

### New

- **Updates.** Curvis checks GitHub for a newer version when it starts (Settings can turn
  this off) and shows a bar with *Install and restart*: the download is checked against
  the release's SHA-256 checksums, then the new version installs over the old one and
  starts, keeping settings and projects. *Help › Check for updates…* checks at any time.
- **Legend inside the plot.** The Format dialog's *Legend place* puts the legend in an
  empty corner of the plot, on every graph type. It never covers data: when every corner
  has some, the legend stays outside. Projects save in format 12; older projects open
  with their legends outside, as before.

## 1.0.0 — 2026-11-24

The first stable release. Every analysis is checked against reference results from R
and, for curve fits, the NIST Statistical Reference Datasets; the
[validation report](docs/validation-report.md) lists each one with its R reference and
the largest difference found. The installers are not signed, so Windows and macOS
warn before the first start; [Getting started](docs/getting-started.md) shows how to
open Curvis anyway.

### New since the 0.1.0 beta

- **Analyses.** Repeated-measures one-way ANOVA (Greenhouse-Geisser correction) and
  two-way ANOVA with Tukey's test for each significant factor; Kruskal-Wallis with
  Dunn's test (all pairs or against a control, Holm-corrected); biphasic and
  bell-shaped dose-response, exponential association and decay, Michaelis-Menten and
  Gaussian fits; Kaplan-Meier survival curves with 95% confidence intervals.
- **Graphs.** Horizontal bar, violin, column scatter and histogram graphs; grouped
  graphs for category groups; survival and interaction plots. Comparisons of a t test,
  Mann-Whitney test, ANOVA post-hoc test or Dunn's test can be drawn on bar-family graphs
  as brackets with stars or P values. Graphs can be renamed. A choice of bundled chart
  fonts makes a graph look the same on every computer.
- **Data.** Excel (.xlsx, .xls) import, and import of the data tables of GraphPad Prism
  files (.pzfx, .prism). Columns can be put in a category directly; new tables start
  with empty Y columns.
- **Analyze dialog.** One list per family with recently used analyses on top and a
  filter field.
- **Autosave and recovery.** Unsaved projects are written as recovery copies every few
  minutes, and offered back after a crash.
- **Settings.** Default palette (with an editor), graph size, chart font and text size,
  decimal places, decimal mark for import, how P values are shown, export defaults and
  the autosave interval.
- **Accessibility.** Every action is reachable by keyboard and from the command palette
  (Ctrl+K); screen-reader names on the main controls.
- **Documentation.** A user guide (docs/user-guide) next to the getting-started guide.

### Changed

- Projects use file format 11. Projects from the beta open unchanged and are saved in
  the new format.

## 0.1.0-beta

The MVP beta: data tables with replicate and category groups, CSV import, formulas and
calculated columns; descriptive statistics, t tests, one-way ANOVA with Dunnett, Holm
and Tukey, Mann-Whitney; linear, polynomial, 4PL and 3PL fits; XY, bar and box graphs
with the Format dialog and PNG, SVG and PDF export. Unsigned installers for Windows,
macOS and Linux.
