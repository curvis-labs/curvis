# Layouts and figures

A layout is a page with several graphs, for a figure with panels A, B and C. The graphs
stay linked: change the data, an analysis or the format of a graph, and the layout shows it.

![The Multi-panel figure sample: four lettered graphs on one page](images/layout.png)

To see a finished one, open the sample **Multi-panel figure** from the start screen or
**File › New from sample**. Its four graphs come from four tables.

## Make a layout

1. Click **New layout**, the last button beside the table tabs (or use the File or Graph
   menu). The layout gets a tab after the tables, "Figure 1".
2. Pick the page size at the left of the toolbar: **Single column** (85 mm wide), **Double
   column** (180 mm), **A4**, **Letter** or **Custom**. **Page setup…** in the same menu
   sets the height of a column page.
3. Drag graphs from the side panel onto the page. Or select one there and press Enter to
   put it in the first free place.
4. Move and resize the graphs.
5. Click **Export layout** or **Copy layout**.

A graph is redrawn at the size of its panel, so its text keeps its size in points and is
never stretched. To give all graphs the same text size, click **Match style**: the graphs of
the layout are ticked already (see [Matching the style](graphs.md#matching-the-style-of-other-graphs)).

Double-click a panel to format its graph, or right-click it and pick **Go to graph** to see
its table. Removing a panel, or deleting the layout, keeps the graph in the project.

## Place the panels

- **Drag** a panel to move it, or a handle to resize it. It snaps to the page, to the other
  panels and the axis lines of their graphs, and leaves a gap of 4 mm between panels.
- **Type** its place and size in millimeters in the side panel.
- **Arrow keys** move it by 1 mm, or 10 mm with Shift.
- **Select several** with Shift+click, or drag over the empty page. **Align** and
  **Distribute** in the side panel then line them up or make the gaps between them equal.

To place things precisely, **zoom in** with the slider under the page, Ctrl+wheel or Ctrl+=.
Ctrl+0 fits the page again. It works as [on a graph](graphs.md#zoom), and changes only the view.

A note in the side panel says when a panel reaches past the page, where it would be cut off.

## Line up the plots

**Align** lines up panels. The plots in them can still start at different places, because one
graph has wider tick labels than another. To line up the plots, the axis lines and the axis
titles too:

1. Select the graphs with Shift+click. Their panels need an edge in common: use **Align** first
   if they do not.
2. Click **Line up plots**, after the **Align** buttons in the side panel or under **Align** in
   the right-click menu.

The graph that needs the most room sets it for the others, and they stay in line when your data
change. You can line up some graphs with each other and others among themselves.

To leave a graph out again, for example because its long labels make the other plots too small,
select the others and click **Line up plots**. To stop lining up, select the graphs that are
lined up and click it once more. A plot that would keep less than a quarter of the width or
height of its panel stays out by itself.

## Letters

Panels are lettered by their place, row by row, so the letters change when you move a panel.
**Letters** on the toolbar switches between A, a, (a) and none. **Letters and annotations…**
in its menu sets their size and font.

- To leave a panel out, untick **Letter the panel** in its right-click menu. The next panel
  gets its letter.
- If a letter covers a part of an image, drag the letter. Or right-click the panel, pick
  **Move letter** and use the arrow keys. **Put letter back** returns it to its corner.

## Texts and arrows

**Annotate** on the toolbar draws texts, arrows, lines and rectangles over the page. They
work as on a graph (see [Annotations](graphs.md#annotations)), also with
[calculated values](graphs.md#calculated-values-in-annotations) in a text, but keep their
place on the page. Lines and bands at axis values belong to a graph: add them there.

## Images

Click **Import image** beside the filter in the side panel, or drop files on the page, to add
gels, photos or schemes (PNG, JPEG, TIFF or SVG). Double-click an image to crop it. An image
always keeps its proportions, and Curvis never changes its brightness or contrast.

The side panel shows the resolution of the image at its size on the page, with a warning
below 300 dpi. Make the image smaller to raise it.

## Graphs from other projects

**Add from project**, beside **Import image**, copies graphs from another project into this
one, with their data and results. You can format the copies here. Their data is changed in the
original project: when it has changed, the side panel offers **Update**, which keeps your
format. The copies keep working if the original is moved or deleted.

## Export and copy

**Export layout…** writes the page as PDF, SVG, PNG or TIFF at its exact size. PDF is the best
choice for most journals: it stays sharp at any size and has its fonts embedded. The dialog warns
first about panels that are cut off, images below 300 dpi and graphs that cannot be drawn.

**Copy layout** (Ctrl+Shift+C) puts the page on the clipboard as a picture, to paste into a
document or slides. Both are also in the right-click menu of the page.

## Figures you can edit in Word and PowerPoint

*Windows only.* **Copy with data** copies a graph or a layout so that you can change it from the
document:

1. Right-click the graph or the page and pick **Copy with data** (or use the Graph menu).
2. Paste it in Word or PowerPoint.
3. Double-click the figure there. It opens in Curvis.
4. Change it and click **Save**. The figure in the document changes with it.

The document holds a copy of the figure with its data. The project you copied from does not
change, and later changes in that project do not reach the document.

- **Everyone who gets the document can see the data of the figure.** The rest of your project
  is not in it. To share a picture only, use **Copy graph** or **Copy layout**.
- **Photos lose resolution in a PDF made by Word or PowerPoint**, although they are sharp in
  the document. For a journal, send the file from **Export layout…** instead.
- To edit the figure, a computer needs Curvis 1.7 or later. Without it, the picture still shows.
