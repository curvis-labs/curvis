# Image-diff tests: screen vs. export

`tests/ui/test_image_diff.py` checks that an exported graph (Matplotlib,
`curvis.charts.render_mpl`) matches the Graph panel (pyqtgraph,
`curvis.charts.render_qt`). It draws every graph type (scatter, line with a fitted curve and
its band, bar, box, interaction, and survival with its bands and censor ticks), with and without a legend, in the light and the dark app theme,
plus layouts that once differed: titles wider than the plot and turned category labels.

Step 3.5 added the rest of the Bar family: horizontal bars, violins (trimmed, and not
trimmed with individual values), column scatter, histograms (automatic bins and bins of a
set width), bars and boxes with individual values, and grouped bars (by series and by
category), grouped horizontal bars, boxes and violins; a graph in a palette of its own; and
each bundled chart font (DejaVu Sans, Liberation Sans, Liberation Serif, Inter) on an XY
graph with a fit, a grouped bar graph and a histogram, each with a title long enough to
wrap. Both renderers draw bar-family graphs from the same shapes
(`curvis.charts.marks`), so these differ only where text does.
The helpers are in `tests/ui/image_diff.py`.

Step 5.1 added formatted titles and text styles: in each bundled font, an XY graph with a
fit and a grouped bar graph whose title (long enough to wrap) and axis titles have
subscripts, superscripts, italic and bold parts; and a scatter and a bar graph whose
title, axis titles, tick labels and legend each have their own size, bold or italic.
Both renderers place formatted runs with `curvis.charts.richtext`. Measured on Linux
(offscreen): plot 0 in every case; page 0 to 0.035 for formatted titles (the most for
Liberation Serif, where the legend sits a few pixels apart as in every graph with a
legend) and 0.005 to 0.009 for text styles.
Exports are drawn unhinted (`text.hinting: no_hinting`), as the Graph panel draws text,
whatever a matplotlibrc says: with Matplotlib's default hinting each piece of a formatted
title is rounded on its own, and a six-line title broke into more lines on export.

Step 5.2 added tick spacing and number formats: in each bundled font, a scatter with a
typed step and minor ticks on both axes and Y labels with one decimal and a suffix; a
bar graph with a thin-space thousands separator and a prefix; a scatter with scientific
labels (1.5 × 10³) on both axes; and a log axis with powers of ten every 2 decades and no
minor ticks. Labels with an exponent are runs of `curvis.charts.richtext`, drawn by
`ChartAxis` on screen and `render_mpl.rich` on export. Measured on Linux (offscreen):
plot 0 in every case; page 0 to 0.060 (the most for scientific labels in Liberation Serif
and Inter, where the legend sits a few pixels apart as in every graph with a legend).

Step 5.3 added axis extras: a scatter with major gridlines on X and major and minor on Y;
a line graph with a fit whose log X axis (with gridlines) and Y axis are reversed; a bar
graph with comparison brackets under the bars of a reversed value axis (their text hangs
from its place); a boxed bar graph with ticks in and Y gridlines; and a boxed horizontal
bar graph with ticks across and a reversed value axis. Exports draw the ticks over the
marks (`set_axisbelow(False)`), as the Graph panel draws its axes over the plot, so ticks
that point in show alike. Measured on Linux (offscreen): plot 0 to 0.005, page 0 to
0.009.

Step 5.4 added axis breaks: a line graph with a fit and error bars across a Y break
(Auto share, with a legend); a bar graph whose bars are cut at a Y break with a typed
share; a boxed scatter with ticks in, Y gridlines and a Y break (the right line has its
gap too); and a scatter with a break on a reversed X axis. Both renderers draw the same
display coordinates (`curvis.charts.breaks`); on screen `BreakLines` draws the axis
lines and marks of a graph with a break. Measured on Linux (offscreen): plot 0 in every
case, page 0 to 0.021 (the line graph, from its legend).

Step 5.5 added the axis line width and tick length: a line graph with a fit, 2.5 pt
lines and 8 pt ticks out (with Y minor ticks and a legend); a boxed bar graph with
1.5 pt lines and 6 pt ticks in; a scatter with 0.25 pt lines and no ticks; and a boxed
scatter with 2 pt lines and 10 pt ticks across a Y break. The Graph panel now draws tick
ends flat, the Box frame's corners square and the break marks' ends flat, as Matplotlib
does (pyqtgraph's pens had round ends, which show on thick lines). The plot measure
cuts off the inner half of the axis lines (`image_diff.inset`), at least 3 px as
before, so thick lines are compared by the page measure only. In the last case X
starts at -10: where a thick tick crosses a point, the renderers' 1 px rounding of the
plot's place shows as a miss of about 0.02. Measured on Linux (offscreen): plot 0 in
every case, page 0 to 0.009.

Step 6.1 added error bands: SD bands on a line graph with a fit and a legend, a 95% CI
band above the mean only in a colour of its own at 45% opacity, interquartile-range bands
on a log Y axis, and bands cut at an X break. Both renderers fill the polygons of
`curvis.charts.bands`. A see-through band blends with the page, so its pixels have no
key colour except where it is opaque enough (the 45% band); the band's place was also
checked by eye in side-by-side images. Measured on Linux (offscreen): plot 0 in every
case, page 0.005 to 0.010.

Step 6.3 added fills to a baseline: one color on a line graph with a fit and a legend,
two colors with opacities of their own across a baseline a series crosses, fills on a log
Y axis, and fills cut at an X break. Both renderers fill the polygons of
`curvis.charts.fill`. As with bands, the fills' place was also checked by eye in
side-by-side images. Measured on Linux (offscreen): plot 0 in every case, page 0.005 to
0.010.

Step 11.2c added stacked bars (by series and by category, as values and as 100%, with
individual values, and with a negative mean), before-after graphs (three series with gaps,
dashed lines and the mean; and clusters), clustered column scatters, histograms in percent
and cumulative, every replicate on scatters and line graphs (also on the right axis), and
survival in percent. The cases are in `tests/unit/graph_type_cases.py`; some are also drawn
after Match style and on a layout. Two differences were found and fixed: the outline of
symbols was thinner on screen, and Matplotlib scaled the dashes of bar-family lines twice.

## Method

Both renderers draw the graph's page at the same size in pixels, at 192 dpi (96 dpi × 2,
like a high-resolution screen). They share the page size, view ranges, ticks, font
(the graph's chart font, loaded from the same bundled file by both, with the same line
metrics: `curvis.charts.fonts`), line widths and legend sizes (`curvis.charts.axes`), so
the same data should land on the same pixels.

A plain pixel difference does not work well here: most of a graph is white, so a series
drawn in the wrong colour changes only a few per cent of the pixels, while antialiasing
and a one-pixel offset change many. The test therefore compares **colours where they
are**:

1. The **key colours** are the ink (axes, text) and the colour of each shown series.
2. In each image, every pixel is given the key colour (or the page colour) it is nearest
   to, if it is within a distance of 60 (Euclidean, in RGB). A pixel nearer to the mix of
   two colours than to either (an antialiased edge) gets none.
3. The **miss** of a colour is the share of its pixels in one image that have no pixel of
   that colour within a radius in the other image, taken both ways. The result is the
   largest miss over the colours. Colours with fewer than 30 pixels are skipped.

Two measures:

| Measure | What is compared | Radius | Threshold | Measured (step 2.8 cases) | Measured (step 3.5 cases) |
| --- | --- | --- | --- | --- | --- |
| **plot** | The plot area inside the axes, cut out of each image (3 px inset, because Matplotlib's axes box holds the axis lines and pyqtgraph's view box does not). The export's colour masks are scaled to the size of the screen's plot area. | 3 px (0.4 mm) | 0.01 | 0 – 0.0048 | 0 – 0.0022 |
| **page** | The whole page. | 8 px (1 mm) | 0.12 | 0 – 0.037 | 0 – 0.051 |

The 99 comparisons of step 3.5 (68 of them new) are on Linux with Qt's offscreen platform. The
plot measures above 0 come from symbols: the interaction graph's with a legend (0.0048,
as before step 3.5) and individual values on bars (0.0022), where a symbol's antialiased
rim on a coloured bar falls between two key colours. The largest page measures (0.049 to
0.051) are box plots and violins with a legend. They come from the legend of patches,
which sits 3 px (at 192 dpi) lower on screen than on export in every bar-family graph,
as it did in step 2.8 (bar 0.023, box 0.037); a box plot's or violin's own marks are
light, so the legend's patches and names are a larger share of its key-colour pixels.
Not yet fixed; well under the threshold.

The thresholds were set after the measurements, with a margin. The control test
(`test_the_measure_sees_a_wrong_colour_and_a_wrong_range`) shows that the plot measure
exceeds five times its threshold when a series has another colour, the Y range changes,
or a series is hidden. `test_the_app_theme_does_not_change_a_graph` checks that both
renderers give identical pixels in the light and the dark theme: chart colours never come
from the theme (DESIGN.md §3).

Fonts have two controls. `test_the_measure_sees_a_wrong_font` draws the screen in DejaVu
Sans and the export in Liberation Serif or Liberation Sans: the page measure is then 0.29
and 0.18, above its threshold. Inter is so close to DejaVu Sans in width and shape that
the page measure would not see a swap (0.048), so
`test_both_renderers_use_the_graphs_font` checks what each renderer resolves the font
to: Qt's `QFontInfo` family and the file Matplotlib's font manager picks (the bundled
one, also where another version of the font is installed).

## What still differs (page measure)

- **Tick labels at the ends of the X axis.** Both renderers make the plot narrower so a
  label at the end of the axis (e.g. "100") fits, also when a legend is to the right. The
  plots can still differ in width by a few pixels (Qt's page is cut to whole pixels, and
  text advances differ by a fraction of a pixel).
- **Where a long title breaks.** It follows from the plot's width, so a title whose break
  falls within a pixel or two of the plot's edge can break one word apart on screen and
  in the export (with the default size, "Response of cells to dose" on a square page
  with a legend: its second line fits the export's plot by 0.75 px).
- **Text rasterising.** Qt and Matplotlib draw the chart fonts with slightly different
  hinting and kerning; titles and labels can sit a pixel or two apart. With a long title
  that wraps, the font cases measure 0 – 0.040 on the page (the largest: DejaVu Sans on
  grouped bars; Liberation Serif at most 0.032).
- **Hidden series** (legend click) are left out of an exported legend; the screen lists
  them dimmed so they can be clicked back on. The tests compare graphs with every series
  shown.

## Pitfalls found on the CI runners

- **Subpixel text.** Where the system asks for subpixel (LCD) antialiasing, Qt drew chart
  text with coloured fringes that the measure counted as series colour (page 0.21). Chart
  fonts now always use grey antialiasing, as Matplotlib does (`chart_font`). On Windows
  with ClearType, Qt's raster engine ignores that for an opaque target, so `render_page`
  paints into a non-premultiplied ARGB32 image, where it always draws grey text. A
  Windows screen may still show chart text with ClearType: a display effect only.
- **Title and text lines.** pyqtgraph's own title row is 30 px high at any zoom and as
  wide as its text, so a long title widened the plot and squeezed the legend, and the
  screen plot sat about 9 px higher than the export's. The Graph panel now has its own
  title item (`ChartTitle`) laid out as Matplotlib lays out `Axes.set_title`: baseline
  `FONT_ASCENT_EM` under the page padding, plot `TITLE_PAD_PT` under the last baseline. A
  title wider than the plot is broken into lines between words in both renderers
  (`wrap_to_fit`), 1.2 em apart (`FONT_LINE_GAP_EM`). The export wraps it while the
  constrained layout runs, and runs the layout again while the lines do not fit the
  plot's final width. Axis titles and X tick labels, level or turned, take Matplotlib's
  1 em line (`FONT_ASCENT_EM + FONT_DESCENT_EM`) instead of Qt's 1.16 em one.
  `test_title_and_turned_labels_match` covers long titles on a square page with a legend
  and turned category labels on square and wide pages (bars, and the interaction graph,
  which no longer needs a tall page).
- **Legend spacing.** Matplotlib's constrained layout puts the legend's frame against the
  page edge and, before it, the room for a tick label reaching past the end of the X
  axis and three paddings (the plot's, and the legend's on both its sides); the legend has
  a border inside. The screen legend has the same margins (`PAGE_PAD_PT`,
  `LEGEND_BORDER_EM`). Before, the screen put one padding to the right of the legend and
  let the end label reach into the gap, so its legend sat about 7 px further left.

- **Legend places.** `test_legend_places_match` covers the legends added after 1.0
  (`curvis.charts.legend`): seven long names under the plot (two columns, smaller text,
  names shortened in the middle), sixty series ending in "+N more", and legends inside the
  plot of a line graph of spectra, a scatter graph, a line graph with a fit, a survival
  graph and a histogram. Both renderers take the place, text size, columns and shortened
  names from `graph_layout`. An inside legend is left out of the plot measure
  (`compare(..., mask_legend=True)` paints the export's legend box, plus 6 px, in the page
  colour in both images): its text would be the only ink in the plot, so a 1 – 2 px
  shift of a few hundred pixels of 7.5 pt text was up to 0.16 of that colour on CI. The
  legend is still compared by the page measure, and `tests/unit/test_chart_legend.py`
  checks that no data is drawn under it. Measured: plot at most 0.0015, page at most
  0.052, with the usual thresholds.

When a comparison fails, both images are saved side by side in `build/image-diff/` (CI
uploads them as an artifact), and the failure message says where each key colour's pixels
are on screen and in the export, so it can be read from the log alone.

Step 8.3 added the normal QQ plot: three series with a legend (outside and inside the
plot) and one series in a symbol of its own without a legend. The line of identity is
drawn over the symbols in both renderers (drawn under them, its few uncovered pixels
differed between the two). Measured on Linux (offscreen): plot 0 to 0.002, page 0 to
0.007.

Step 8.5 added the P value of Compare survival curves on survival graphs: a square graph
with the legend outside (the text wider than the plot runs past it, alike in both), a
wide graph with the legend inside, and a wide graph with Gehan-Breslow-Wilcoxon in bold
legend text. The P value, like an inside legend, is text the plot measure leaves out
(`p_text_box` in `tests/ui/image_diff.py`); the page measure compares it. Measured on
Linux (offscreen): plot 0 in every case, page 0 to 0.028.

Step 10.3 added annotations: a text, arrows, lines and rectangles on the data and on the
page, some past the edges of the plot, on seven graphs (linear, log, reversed and broken
axes, bars upright and on their side, survival). The shapes on the data are compared by
the usual measures. Then all of them are compared over the whole page by their own colours,
within the plot's radius and threshold: those on the page do not move with the plot, which
the plot measure lays on each other. Measured on Linux (offscreen): plot 0 to 0.0084, page
0 to 0.028, all by their colours 0 to 0.0094. `test_annotations_match_in_every_export` reads
back an exported PNG, TIFF, SVG and PDF (the drawings with Qt) and compares each with the
screen: 0 in every format. Qt reads no clip paths, so the SVG is compared without the shapes
the plot cuts off, and those are checked for their clip path in the file.

Step 10.4 added the second Y axis: a line graph with one series on a right-hand axis, plain
(with and without a legend), log, with decimals and a suffix and ticks in, reversed with a
two-colour fill, with a break, with a Box frame and gridlines, with every series on the
right, with a title longer than the plot, and with the legend inside. The new cases found two
differences that graphs with one Y axis had too, now fixed: the line on screen was not cut at
an axis break, and ticks pointing in were under the symbols in exports.

Step 10.6 added layouts (`tests/ui/test_layout_image_diff.py`, with the page and its exports
from `tests/ui/layout_diff.py`): the page as `LayoutView` paints it, against an exported PNG,
SVG and PDF read back as above. One page has four graphs, each in a bundled font of its own,
an image, letters, a rectangle, an arrow and a text; the other has panels and an image that
overlap and a panel that reaches past the page. A TIFF has to have the pixels of the PNG. The
annotations and the image are compared within the plot's radius and threshold (measured on
Linux, offscreen: 0 and at most 0.0008), the graphs within the page's radius (at most 0.0094)
and a threshold of 0.05: with the usual 0.12, a panel 4 mm from its place (0.098) would pass.
A third page has graphs that make room for their letter: long Y axis titles, on one line and on
several, and tick labels in the corner (graphs at most 0.0034).
Qt reads no clip paths, so that panels are cut off in an SVG is checked in
`tests/unit/test_layout_export.py`.

Step 11.3 added heat maps (`tests/ui/test_heat_map.py`). Their colours are not a few key
colours, so each cell and each step of the colour bar is looked up at its place, on screen and
in the exported PNG, TIFF, SVG and PDF: a cell may differ by 3 of 255 from its own colour, a step
of the colour bar by 12. No cell differs. The texts are compared by the page measure as before.
A map of one colour is checked to have no lines between its cells in SVG and PDF. The Word
picture (EMF) and a layout of three heat maps lined up with a line graph are compared in
`test_figure_picture.py` and `test_layout_image_diff.py`.
