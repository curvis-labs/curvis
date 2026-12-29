# Graphs

Graphs are drawn straight from a data table and redraw when the data change. Click
**Plot** on the toolbar (or **Graph › Plot**) to open the Plot window. It starts on a graph
type that suits the table, so clicking **Plot** in it makes a sensible graph.

![The Plot window](images/plot-window.png)

| Section | Graph types |
| --- | --- |
| **X and Y** | Scatter, points and line, and line only, with error bars and fitted curves. In a line-only graph the error bars are a shaded band. |
| **Groups** | Bar, horizontal bar, stacked bar, column scatter, before-after, box and violin |
| **Distribution** | Histogram and QQ plot |
| **Survival** | Kaplan-Meier step curves with confidence bands and censor marks |
| **Whole table** | [Heat map](#heat-maps) |
| **Results of an analysis** | Interaction, the means of a two-way ANOVA; residual plot, how far each point is from its fitted curve; [correlation matrix](#heat-maps) |

Types the table cannot draw are grayed out, with the reason (a scatter needs an X column with
values). The preview follows what you choose:

- **Series** says which series are drawn. Click it to tick or untick them; a long list has a
  search field, and **All** and **None** then work on the series it finds. If you select whole
  columns in the table before you click **Plot**, only their series are ticked. Selecting one
  column of a replicate group ticks the whole group.
- **Error bars** sets them for all series. A series without replicates shows its Error column.
- **Clusters** is there for tables with categories, **Show individual values** for every kind of
  bar graph, boxes and violins, and **Show confidence bands** for survival curves.
- **Show as** switches stacked bars to 100%, histograms to the percent of values and survival
  curves to percent. **Cumulative** makes each bin of a histogram also count the bins before it.
- **Points** draws every replicate of an XY graph as its own symbol instead of the mean with
  error bars. A line still goes through the means.
- **Analysis** or **Curve fit** appears when the table has several to choose from.

Everything else is in the [Format dialog](#the-format-dialog).

**Change graph type** (Graph panel toolbar, or the Graph menu) opens the same window for the
graph shown. Its title, colors, axes and other formatting are kept, and one Undo takes the
change back. A series you untick is removed from the graph, not from the table. Survival,
interaction and residual graphs, heat maps and correlation matrices keep their type; make
another graph with **Plot** instead.

### Stacked bars

A stacked bar puts the means of a cluster on top of each other, so the table needs
[categories](tables.md). **Clusters** chooses whether each bar is a series or a category.

![A stacked bar graph in the Plot window](images/plot-stacked.png)

- Negative means stack down from 0.
- Each part has its own error bar at its outer end. As 100% there are no error bars.
- **Show individual values** measures each value from where its part starts, so the symbols lie
  around the end of their part.
- As 100%, a bar with a negative mean is not drawn, and a note under the graph says so.

### Before-after graphs

A before-after graph joins the values of the same row with a line, for measurements of the
same subjects. It matches values as the paired t-test and the Wilcoxon signed-rank test do,
so the series need the same number of columns. A value without a partner is drawn without a
line, and a note says how many there are.

![A before-after graph in the Plot window](images/plot-before-after.png)

**Show mean** adds the mean and error bars of the complete pairs. The lines are thin at first;
change their style and width under **Series** in the Format dialog.

### Heat maps

A heat map draws a table as a grid of colored cells, for example genes by samples. Each series
is a column, and the first row of the table is at the top.

![A heat map in the Plot window](images/plot-heat-map.png)

- **Row names** picks the column that names the rows. At the start this is a Text column, else
  X, else the row numbers.
- **Columns** is there for tables with replicates: the mean of each group, or every replicate as
  its own column.
- **Scale values** turns the values of each row or column into z-scores: how many standard
  deviations a value is above or below the mean of its row or column. Use *Per row* to compare
  the pattern of genes with very different levels. The table keeps its values, and the tooltip
  shows both.
- **Show the values** writes the number in each cell. If the numbers do not fit, make the graph
  larger; a note under the graph says so.

An empty or excluded cell has a diagonal line, so it does not look like a low value. Rest the
pointer on a cell to see its value, or why it has none. A row or column has no z-scores if it
has fewer than 2 values or if all its values are the same.

A **correlation matrix** shows the r of every pair of variables. First run a
[correlation](analyses.md) of three or more variables; then choose **Correlation matrix**
under *Results of an analysis*.

![A correlation matrix in the Plot window](images/plot-correlation-matrix.png)

Change the colors in the [Format dialog](#the-format-dialog), under **Colors and text**:

- Viridis, Magma and Blues go from low to high. Blue-red and Purple-green go in two directions
  from a **Middle**, such as 0 for z-scores. All can be told apart with color blindness.
- The **Color bar** button under **Axes** sets its title, range, tick step and number format.
  Values outside a range you type get the color of the end, and that end of the bar is pointed.

To compare heat maps, give them the same colors with
[Match style](#matching-the-style-of-other-graphs) and *One range that fits all the graphs*.

![The colors of a heat map in the Format dialog](images/format-heat-map-colors.png)

## The Graph panel

The graph appears in the **Graph** panel next to the table (**View › Graph panel**). Pick
the graph to show at the top. Its small toolbar changes the graph type, shows comparisons,
annotates, formats, deletes, copies and exports the graph shown. Deleting a graph asks first; Undo brings it
back.

Graphs are named after their type ("Bar graph", "Bar graph 2") until you rename them. To
rename the graph shown, press Ctrl+Shift+M (or **Graph › Rename graph**, or right-click the
graph list), type the name and press Enter; Esc keeps the old name. Names are up to 80
characters and differ between the graphs of a table. The name is only used in the list: it
is not drawn on the graph (that is the title).

![The Graph panel with a dose-response curve](images/graph-panel.png)

On XY and survival graphs, click an entry in the legend to hide or show that series. In the
Format dialog, the eye at the right end of each row of the series list does the same: it
is open while the series is shown and closed while it is hidden. From the keyboard, select
series in the list and press Space.

### Zoom

The whole graph fits the panel. To place an annotation precisely, enlarge it:

- **Slider** under the graph: from 25% to 400%, with 100% (about the real size) in the middle.
  Click the percentage beside it for **Fit**, **100%** and **200%**.
- **Ctrl+wheel** (Cmd on a Mac) or a pinch on a trackpad zooms at the pointer.
- **Ctrl+=** and **Ctrl+-** zoom in and out, and **Ctrl+0** fits the graph again. Click the
  graph first: in the table, Ctrl+- deletes the selected columns.

When the graph is larger than the panel, the wheel scrolls it. You can also drag it with the
middle mouse button, or with Space held.

Zooming only changes the view. The graph, its size and its export stay the same, and there is
nothing to undo. Each graph keeps its zoom until you close the project.

### Legend labels

The legend shows the names of your columns. To show something else, double-click a name in
the legend, type the label and press Enter; Esc cancels. Tab goes to the next label, and
Shift+Tab to the previous one. From the keyboard, start with **Graph › Edit legend labels**.
The buttons next to the field make the selected text superscript, subscript, bold or italic
and insert symbols, as in the titles. *Legend label* in the Series section of the Format
dialog does the same.

A label changes only the legend of that graph: the table, the results and the tick labels
keep the column's name, and renaming the column leaves the label alone. Clear the label to
get the column's name back. On a grouped graph, where one color stands for several series,
the label names the color.

A curve fit is drawn over the XY graphs of its table. Deleting the fit also removes its
curves from the graphs.

## Comparisons

The results of a t-test, Mann-Whitney test, Wilcoxon signed-rank test, one-way ANOVA,
Kruskal-Wallis test or Friedman test can be
shown on a bar, box, violin, column scatter or before-after graph of the same table, as brackets between
the groups compared. Click **Show comparisons** on the Graph panel toolbar (or
**Graph › Show comparisons**) and pick the test; with several tests of the table, the menu
lists each. Brackets are only added when you ask for them, and a graph shows the
comparisons of one test at a time. **Hide comparisons** takes them off.

![Comparison brackets of a one-way ANOVA with Dunnett's test](images/graph-comparisons.png)

Each bracket shows stars (* P < 0.05, ** P < 0.01, *** P < 0.001) or, if you choose, the
P value, written as set in [Settings](projects.md#settings). Pairs that do not differ are
left out unless you turn on **Show non-significant pairs (ns)**. Both choices are in the
Format dialog's Series section, where the comparisons are listed with the series. Short
brackets sit lowest, and longer ones go over them; the value axis grows to make room.

Comparisons are drawn on upright graphs; on horizontal bars and histograms the button says
why it is not available. A grouped graph draws only the brackets inside a cluster, so it
can show the comparisons of a two-way ANOVA: the series within each category when it is
clustered by category, the categories within each series when it is clustered by series.
Comparisons between all cells are not drawn. The brackets follow the test:
they change when the data change or the test is run again, and go away when the test is
deleted.

A survival graph can show the P value of a **Compare survival curves** analysis of the same
table in the same way (**Show comparisons**, or **Add** in the Format dialog): the test's
name with its P value under it, in an empty corner of the plot, in the legend's text style.
Pairwise P values are not drawn on the graph.

## Annotations

Click **Annotate graph** on the Graph panel toolbar (or **Graph › Annotate graph**) and pick
a text, arrow, line or rectangle. Then drag over the graph, or click for one of a default
size. For a text, click where it goes, type it and press Enter. Shift+Enter starts a new
line, and the buttons format the text as in the titles.

![A graph with a line at Y = 50, a band, an arrow and a text](images/graph-annotations.png)

Click an annotation to select it. Drag it to move it, or drag a handle to resize it; hold
Shift to keep a line level or a rectangle square. Double-click a text to edit it, and
anything else to open its options. From the keyboard, Tab selects the next annotation, the
arrow keys move it (with Shift, in larger steps), Enter opens it and Delete deletes it.
Undo takes back any of these.

To line annotations up, click the first, then Ctrl+click (or Shift+click) the others, and
right-click one of them: **Align with each other** has Left, Center, Right, Top, Middle and
Bottom. What is selected together also moves and is deleted together. With a single
annotation, the menu lines it up in the plot instead. For a text of several lines, **Align
text** in the same menu sets its lines to the left, centered or to the right.

An annotation is anchored to one of two things. Right-click it to switch:

- **The data** (the default): it stays at its values on the axes. Change the range or switch
  to a log scale, and an arrow still points at the same peak. It is hidden while the axes do
  not show its place, and cut off at the edges of the plot.
- **The page**: it stays at its place on the page, whatever the axes do. Use it for a panel
  letter or a note such as "n = 6". What you draw outside the plot is anchored to the page.

### Lines and bands at axis values

To mark a value or a range of an axis, pick **Add line at X**, **Add line at Y**, **Add band
over X** or **Add band over Y** from the same menu, and type the value in the field on
the graph: 0 for a line at Y = 0, or from 1 to 2 for a band from X = 1 to 2. Enter keeps it.
Drag the line, or an edge of the band, to move it later; it snaps to the ticks. Double-click
it to type other values. To change its look, right-click it and pick **Format annotation…**.

They cross the whole plot and stay at their values when the axes change. Bands are behind
the data and lines in front. They do not stretch an axis: if a line is outside the range,
set the range of the axis so it includes the value. On an axis with names, the first name is
at 0 and the next at 1, so a band from 0.5 to 1.5 shades the second group.

### Calculated values in annotations

A text can show a number from your results, such as a Km, and a line or band can follow one.
The number changes when the results do.

1. While you type a text, click the last button of its field, **Insert a calculated value**
   (Ctrl+Shift+V). For a line or band, click the button after its value.
2. Pick the analysis, click a number in its results and click **Insert**. For a text,
   **Show as** sets how the number is written.
3. Type the rest of the text, such as the unit.

For a band over the 95% confidence interval of a Km, use *Lower 95% CI of Km* for the
first value and *Upper 95% CI of Km* for the second. A value goes on the axis as it is: on an axis of
log concentrations, use the LogEC50 instead of the EC50.

A line that follows a value cannot be dragged. Double-click it and type a number to make it
an ordinary line again. If the text shows "?" or the line is gone, the results do not have
the number any more, for example because the analysis was deleted. A note under the graph
says so.

## The Format dialog

**Format graph…** (Ctrl+Shift+F, or double-click the graph) has five sections. The
preview shows each change; **Apply** keeps them. Or double-click the part of the graph to
change, or right-click it: **Format title…**, **Format X axis…**, **Format Y axis…** (or **Format
right Y axis…**) or **Format graph…** (the
series) opens the dialog on those options. Do so on a point, line or bar, or right-click a
legend entry, to open it with that series selected.

**Graph**: the name (shown in the graph list), the title, the graph type (XY and bar graphs can change between the types of
their family; survival and interaction graphs and heat maps keep theirs), the page size (Tall 4 × 6 cm,
Wide 9 × 6 cm, Square 6 × 6 cm, or your own width and height), whether the graph shows
a legend, and its **Legend place**: outside the plot, or inside it. Bar-family graphs of categories choose how they are grouped: clustered by
replicate group (colored by category) or by category (colored by replicate group), and
whether to show the individual values as symbols. Violins can be trimmed at the range of
the data. Histograms choose their bins: automatic, a number of bins, or a bin width and
where the first bin starts. A value on the edge between two bins counts in the lower one, as
in R's `hist()`. The options of the Plot window (**Show as**, **Points**, **Cumulative** and
**Show mean**) are here too.

A **QQ plot** (in the Plot window, under Distribution) shows how far each group's values are
from a normal distribution: each value (Actual, on X) against the value a normal
distribution with the group's mean and SD predicts for its rank (Predicted, on Y), with
the line of identity. Values from a normal distribution lie close to the line. Both axes
are linear, and a group needs at least 2 values.

![Format graph: the Graph section](images/format-graph.png)

**Axes**: for each axis, its title, range, whether it shows labels, a linear or log scale,
and the angle of the X tick labels (Auto, horizontal, 45° or 90°; Auto turns them when
they do not fit side by side).

![Format graph: the Axes section](images/format-axes.png)

**A second Y axis.** To show two measurements with different units on one XY graph, such as
cell density and glucose over time, select a series in the Series section and set *Y axis* to
**Right**. The graph gets a Y axis on the right for the series on it, and the Axes section a
**Right Y axis** button for its title, range, scale, ticks and numbers. The titles are filled
in from the names and units of the series; type your own to change them. Set every series back
to **Left** to remove the axis. Annotations anchored to the data follow the left axis; for a line or band at a Y
value, choose **Left Y** or **Right Y** in the field where you type the value, or later with
*Y axis* in the Annotations section.

**Series**: for each series, whether it is shown on the graph (the eye in the list, on XY
and survival graphs), its symbol, symbol size, line style, line width, color,
error bars, whether it is listed in the legend and its
[label](#legend-labels) there. Scatter, points and line, and line only differ only here: choose the line
style **None** to remove a line, or any other to add one, and the graph type follows. Select several series to change them
together. Series can be added, removed and reordered; fitted curves are listed with the
series and can be removed. On bar-family graphs, **Add** also adds the comparisons of a
test (see [Comparisons](#comparisons)).

![Format graph: the Series section](images/format-series.png)

**Error bands.** On XY graphs, *Show as* in the *Error bars* box draws a series' error
bars as **Bars** (the default) or as a **Band**: a shaded area from the lower to the upper
end of each error bar, joined from point to point. It works with every error type (SD,
SEM, 95% CI, range, interquartile range or an Error column) and direction (*Above* shades
from the mean up only). The band takes the error bar *Color* (Auto: the series color).
Choose *Other…* to set its opacity in the color picker; Auto is 18%. A point without an
error bar (fewer than two values) leaves a gap in the band.

**Fill to a baseline.** On XY graphs, tick *Fill to a baseline* in the *Fill* box to shade
the area between a series' line and a horizontal *Baseline* (0 by default). The fill takes
the *Fill color* (Auto: the series color). Tick *Other color below* to shade the part
below the baseline in a second color; where the line crosses the baseline the fill is
split exactly at the crossing. Choose *Other…* in either color list to set its opacity in
the color picker; Auto is 18%. On a log Y axis the baseline must be above 0. Fills are
drawn behind lines, symbols and error bars. To get the area as a number, use the *Area
under the curve* analysis (see [Analyses](analyses.md#area-under-the-curve)).

**Colors and text**: the color scheme, the chart font (DejaVu Sans, Liberation Sans,
Liberation Serif or Inter) and the chart text size. The fonts come with Curvis, so a graph
looks the same on screen, in an export and on every computer.

![Format graph: Colors and text](images/format-colors.png)

**Annotations**: the texts, arrows, lines and rectangles on the graph (see
[Annotations](#annotations)). The preview marks the one selected in the list; click another
one in the preview to select that. Add, remove or reorder them (the last is drawn on top), and
set what the selected one is anchored to, its exact place, color, line and text size. A
rectangle can have a fill, for example to shade a range, and no outline.

![Format graph: Annotations](images/format-annotations.png)

The page leaves room for everything the graph shows: tick labels that reach past the plot
get a margin, turned labels too long for the page are shortened with "…", and a legend
too wide or too tall for the right of the plot moves under it. A long Y axis title makes
the plot shorter so the whole title fits; one longer than the page breaks into lines.

The legend never squeezes the plot. Under the plot it takes at most 30% of the page
height: it spreads over columns, then uses smaller text, then shortens long names in
the middle ("BL21 Star -…500 ml_bl"), and with very many series it lists as many as fit
and ends with "+12 more". A larger page, or shorter series names, gives it more room.

With **Inside the plot**, the legend goes in an empty corner of the plot: the upper right,
or else the upper left, lower right or lower left, whichever has no point, line, error
bar, band or bar in it. When every corner has data, the legend stays outside the plot,
so it never hides data. If you change the data so that its corner fills up, the legend
moves to another corner.

A new graph takes its palette, size, font and text size from
[Settings](projects.md#settings), then keeps its own copy: changing the settings later does
not change existing graphs, so a project looks the same on every computer. In Settings,
New graphs, *Style* picks a saved style for every new graph instead.

## Matching the style of other graphs

**Match style…** (Ctrl+Shift+L, the stamp on the Graph panel toolbar, **Graph › Match
style…**, or right-click the graph) makes graphs look like another graph or a saved style.
Pick what they should look like, tick the graphs to change (of any table), and tick what to
match: size and legend, colors, axes and ticks, series styles, font and text sizes,
comparison labels, and annotation styles. The preview shows a graph now and after. OK changes all the ticked graphs
in one step, so one Undo takes it back.

Series are matched by name first, then by position. A graph with more series than the
source continues its pattern: the next palette color and the next symbol. Axis ranges stay
as they are, unless you pick *Same as the source* or *One range that fits all the graphs*,
which gives every ticked graph (and the source graph) the same range. What a graph cannot
take, such as error bands on a bar graph or a log scale on an axis with values at or below
0, is skipped, and the line under the preview says so. A right-hand Y axis takes the look of
the source's, if both graphs have one; series stay on the axis they are on. Color scales and
color bars are matched between heat maps. Data, titles, series names, fitted
curves, comparisons and the annotations themselves never change.

**Save as style…** keeps the look of a graph under a name, in this project or for all
projects (Settings). **Edit…** opens a saved style in the Format dialog, previewed on a
graph of your choice. Saved styles can be renamed (F2), deleted, exported to a `.cvstyle`
file to share, and imported again (**Graph › Styles**).

## Copying and exporting

**Copy graph** (Ctrl+Shift+C, or right-click the graph) puts the graph shown on the clipboard. Paste it into a document
or slides: it has the graph's page size, and arrives as a drawing or as a 300 dpi image,
whichever the program prefers. *Paste special*, where a program has it, lets you choose.

On Windows, **Copy with data** pastes a graph into Word or PowerPoint that opens in Curvis with
a double-click. The document then holds the graph's data (see
[Figures you can edit in Word and PowerPoint](layouts.md#figures-you-can-edit-in-word-and-powerpoint)).

To put several graphs on one page, see [Layouts and figures](layouts.md).

**Export graph…** (Ctrl+Shift+X) saves the graph shown at its page size:

- **PNG** for slides and documents, at the resolution you choose (300 dpi by default).
- **TIFF** for journals that ask for it, at the resolution you choose: RGB, LZW compression,
  no transparency. Choose **CMYK** under *Colors* only when a journal asks for it: the
  colors are converted for coated paper (FOGRA39) and look duller.
- **PDF** for print and journals, with its font embedded.
- **SVG** to edit the drawing in a vector program.

![Export graph](images/export-graph.png)

The default format and image resolution come from Settings.
