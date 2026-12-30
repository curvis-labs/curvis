# Analyses

Click **Analyze** on the toolbar (Ctrl+Shift+A, or **Analyze › Analyze…**). The Analyze
dialog shows only the analyses your table can support, and opens on the family that fits
the data best: **Survival** when the table has Time + Event pairs, **Fit a curve** when it
has XY pairs, and **Compare groups** otherwise.

![The Analyze dialog with a one-way ANOVA and Dunnett's test against a control](images/analyze-compare.png)

## Choosing an analysis

The analyses of a family are one list, grouped in sections (for curve fits: linear,
dose-response, kinetics and shape-based). Recently used analyses come first. Type in the
filter field to find one by name or by what it reports: "ec50" lists the fits that report
an EC50. The arrow keys move through the list from the filter, and Enter runs.

Under the list, tick the series (Y columns or replicate groups) to analyze, then set the
options. Each dialog works with one click on **Run** for the common case; less common
options are under **Advanced**.

The panel **About this analysis** explains the chosen analysis before it runs: one
sentence on what will run and when to use it; for a test, its null hypothesis and
assumptions; for a fit, its equation and a sketch of its curve with the parameters
marked (a fixed parameter is drawn at its value).

## Compare groups

| Analysis | What it does | Options |
| --- | --- | --- |
| Descriptive statistics | n, mean, SD, SEM and the 95% confidence interval, the minimum, Q1, median, Q3, maximum, range and interquartile range (quartiles as in box plots), and if asked the coefficient of variation (100 · SD / mean), of each replicate group, row by row, and of each Y column on its own, over all its values. A series in a category group is named with its category ("Male: Control") | Show the confidence interval, the median and quartiles, and the minimum, maximum and range (all ticked); under Advanced, the coefficient of variation and leave out rows without values |
| Normality tests | Whether each group's values could come from a normal distribution: a table per test with W, K², A² or D, the P value and whether the group passed (P ≥ 0.05). A test needs at least 3 (Shapiro-Wilk), 20 (D'Agostino-Pearson), 8 (Anderson-Darling) or 5 (Kolmogorov-Smirnov) values, and Shapiro-Wilk takes at most 5000; the result says when a group has too few. They never run on their own: the results of an unpaired t test or an ordinary one-way ANOVA have a **Test for normality** button that adds them for the same groups | Shapiro-Wilk, D'Agostino-Pearson omnibus, Anderson-Darling and Kolmogorov-Smirnov (Lilliefors P value), all ticked |
| Correlation | Whether two variables measured on the same rows rise or fall together. Pearson: r with its 95% confidence interval, R² and the P value. Spearman: rs from ranks, its P value (exact up to 9 pairs without ties, otherwise approximate; the result says which) and, from 11 pairs, its 95% confidence interval. The variables are the ticked Y columns (a replicate group by its row means) and the X column, which is listed first. Two ticked give one result; three or more a matrix of r and a table of every pair with its n, confidence interval and P value. A pair needs at least 3 rows with both values. P values are two-tailed and not adjusted for multiple comparisons | Pearson (the default) or Spearman; under Advanced, leave out any row with a missing value in a ticked column, so every pair has the same rows |
| t test | Two groups: the mean difference with its confidence interval | Unpaired with Welch's correction (the default; SDs may differ), unpaired assuming equal SDs (Student), or paired (values matched by row) |
| One-way ANOVA | Three or more groups | Ordinary, or repeated measures matched by row (with the Greenhouse-Geisser correction, or assuming sphericity); post-hoc Tukey (every pair), Dunnett (each group against a control) or Holm (t tests of every pair, Holm-corrected) |
| Two-way ANOVA | Two factors: the replicate groups and the table's categories (see [Data tables](tables.md#categories-a-second-factor)), with their interaction; Tukey's test for each significant factor | The name of the first factor; **Multiple comparisons** of the cells (see below) |
| Mann-Whitney test | Non-parametric test for two groups | — |
| Wilcoxon signed-rank test | Non-parametric test for two matched groups (pairs by row): the median of the differences, and the Hodges-Lehmann estimate with its 95% confidence interval (exact below 200 pairs). Pairs with no difference are left out of the test. The P value is exact below 50 differing pairs, and the result says which method it used | — |
| Kruskal-Wallis test | Non-parametric test for three or more groups | Dunn's test of every pair, or of each group against a control, Holm-corrected |
| Friedman test | Non-parametric test for three or more matched groups (each row a subject; rows with a missing value are left out) | Dunn's test of every pair, or of each group against a control, Holm-corrected |

![A two-way ANOVA of the factors Group and Sex](images/analyze-two-way.png)

### Comparisons after a two-way ANOVA

Besides Tukey's test for each significant factor, a two-way ANOVA can compare the means of
its cells. Choose them under **Multiple comparisons**:

- **Series within each category**: for example treated against control at each time
  point (Prism calls this "within each row").
- **Categories within each series**: for example each time point against the first,
  within each treatment.
- **Every cell with every other cell**.

**Compare each with** every other one (Tukey's test) or a control (Dunnett's test); the
control is the series, category or cell of the ticked series you pick. Every comparison
uses the error of the whole ANOVA (its residual mean square and degrees of freedom), as
Prism does. The results list each difference with its 95% confidence interval, t and the
adjusted P value.

Each category (or series) is its own family of comparisons, so with two series there is
one comparison per category and no correction. Under Advanced, **Correction** offers Šídák
or Bonferroni instead, and **One family for all categories or series** corrects for every
comparison at once (with Šídák or Bonferroni), as older versions of Prism did.

### Repeated measures in a two-way ANOVA

When the same subjects are measured more than once, choose a repeated-measures **Design**.
Each row is one subject; a series with several replicate columns is matched column by
column.

- **Series repeated**: each category holds its own subjects, and each row is measured in
  every series. For example, the categories are Control and Drug and the series are time
  points: row 3 of Control is one animal measured on every day.
- **Categories repeated**: each series holds its own subjects, and each row is measured in
  every category.
- **Both repeated**: each row is one subject measured in every cell.

A subject with a missing value is left out, and the result says how many. Each effect is
tested against its own error term, with the Greenhouse-Geisser correction (under
Advanced, **Assume sphericity** turns it off). Tukey's test and the multiple comparisons
use the pooled error of the model and assume sphericity, as Prism does when sphericity is
assumed; comparisons between different subjects get their own degrees of freedom, shown
in the results. Comparing every cell uses Šídák's or Bonferroni's test.

## Fit a curve

| Section | Fits | Reports |
| --- | --- | --- |
| Linear | Linear regression; polynomial of degree 2, 3 or a custom degree (2 to 6) | Slope, intercept, R² and confidence bands |
| Dose-response | Hill 4PL (variable slope; the Hill slope's sign is free), 3PL (bottom fixed at 0), 5PL (asymmetric), biphasic, Boltzmann (for a linear X such as voltage) | EC50 or V50, slope, top and bottom; the asymmetry S for the 5PL |
| Binding | One-site and two-site binding (saturation), competitive binding | Bmax and Kd of each site; IC50 and Ki |
| Kinetics | Exponential association and decay, with one or two phases; Michaelis-Menten, substrate inhibition, allosteric sigmoidal; Gompertz growth | Rate constants, half-lives and plateaus; Vmax, Km, Ki, Khalf; Y0, YM and K |
| Shape-based | Bell-shaped dose-response, Gaussian | Peak center, width and amplitude |

Each parameter comes with its standard error and confidence interval. Several series are
fitted in one run, each on its own, unless they share a parameter (below).

- **Fit only X from … to …**: limit the fit to a range of X, with two number fields.
- **Fix parameters**: the options show a table of the parameters. Tick *Fix* next to one
  and type its value, for example to fix the top of a dose-response curve at 100.
- **X values are log10(concentration)**: for dose-response fits whose X column already
  holds log concentrations.

![A 4PL fit with the top fixed, and its sketch](images/analyze-fit.png)

A fit that cannot converge says so in the results instead of showing numbers that do not
hold.

### Confidence intervals of the parameters

New fits give 95% confidence intervals by **profile likelihood**: every value of a
parameter that still fits the data when the other parameters are fitted again. Such an
interval need not be symmetric, and holds the true value more reliably when the data say
little about a parameter. Where the data give no limit at all, the results show ∞ or −∞ (or
0, for a value such as a Kd that cannot be negative), and a note names the parameter.

To get best-fit value ± t · SE instead, open **Advanced** and set **Confidence intervals**
to **Symmetric (from the SE)**. Fits saved by an older version keep symmetric intervals.
Standard errors, confidence bands and interpolated X values are the same with either.
For a straight line and a polynomial the two are equal, so there is nothing to choose.

Profile-likelihood intervals take longer. For many series, or a curve with two sites or
phases, they can take some seconds. The best-fit values and the curve come first, and the
limits read *calculating…* until they are ready; you can go on working meanwhile. After you
edit a value, Curvis computes only the intervals of that series again. Changing an X value, or
sharing a parameter between the series, makes it compute all of them.

### Binding, two phases and inhibition

- **One-site and two-site binding** fit *specific* binding: subtract the nonspecific
  binding first. X is the concentration of free ligand.
- **Competitive binding** gives the IC50. For Ki, fill in **Radioligand concentration** and
  **Radioligand Kd** in the options, both in the same unit. The two count as known exactly,
  so the interval of Ki leaves out their uncertainty.
- **Two-site binding** and **two-phase** fits need data that show both components. When
  they show one, the fit is ambiguous, and the results suggest the simpler model.
- **Substrate inhibition** says so when the data do not show inhibition, and suggests
  Michaelis-Menten.
- **Gompertz growth** fits the size or count itself, not its logarithm.

### Sharing parameters and comparing fits

With two or more series ticked, a fit can treat them together.

- **Share**: tick *Share* next to a parameter in the parameter table to give it one value
  for all series, for example the top and bottom of dose-response curves measured on the
  same plate. The series are then fitted together, in one fit over all their points, and
  a shared parameter has one standard error. A fixed parameter cannot be shared: it
  already has its value for every series.
- **Compare fits** (a closed section under the parameters) asks one question about the
  series: *Is the EC50 different between the series?* (or any other parameter), or *Does
  one curve fit all the series?* Curvis fits both models, the fit as you set it and the
  simpler one, and tests them against each other: with the **extra sum-of-squares F
  test** (the default; the more complex model is preferred when P < 0.05) or with
  **AICc** (the model with the lower AICc is preferred, with the probability that it is
  the right one). With three or more series this is one test over all of them, not one
  per pair.

The results start with a sentence that names the preferred model and the numbers behind
it, for example "The EC50 differs between the series (F = 330.1, DFn = 2, DFd = 60, P <
0.0001): the model with a separate EC50 for each series is preferred." Both fits are
shown, with the comparison table; the graph draws the fit as you set it.

### Weighting and checking a fit

By default every replicate value is a point and every point counts the same. Two options
in the closed **Weighting** section, under the parameters, change that:

- **Weighting** gives each point a weight in the fit: **1/Y** or **1/Y²** (relative
  weighting, for scatter that grows with Y), **1/X** or **1/X²**, or **1/SD²** (the SD
  of the point's row, from its replicates or from the series' Error column). 1/Y and 1/Y²
  use the Y of the fitted curve, not the measured Y, as GraphPad Prism does. A point that
  cannot be weighted (X = 0 for 1/X, a row without an SD for 1/SD²) is left out, and the
  notes say how many. R², Sy.x and the sums of squares are then weighted.
- **Fit the mean of each row** fits one point per row, the mean of its replicates.

**Diagnostics** (a closed section) offers three checks of the residuals, each with a
warning when P < 0.05:

- the **runs test**: do the points lie above or below the curve in long stretches?
- the **replicates test** (lack of fit): do the means scatter about the curve more than
  the replicates scatter about their means? It needs replicates.
- **normality of residuals**: the four normality tests on the (weighted) residuals.

**Plot residuals** (Analyze menu, the Results panel's toolbar or Ctrl+K) makes a graph of
the fit's residuals against X, with a line at 0. For a weighted fit it plots the weighted
residuals, so a good weighting shows an even band of points. It redraws when the fit
changes, and deleting the fit deletes it.

### Interpolating unknowns from a standard curve

For ELISA, BCA, qPCR and other standard curves, a fit can read the X (such as the
concentration) of samples from its curve.

1. Enter the standards with their X and Y. Enter each unknown in a row of its own below
   them, with its readings under Y and **X left empty**.
2. Fit a curve, open the closed **Interpolate** section and tick **Interpolate unknowns**.
   For ELISA, try the 4PL first, or the **5PL** when the curve is not symmetric.

The unknowns take no part in the fit. The table *Interpolated unknowns* has a row for
each: its mean Y, the number of readings, the X in the units of the X column, a 95%
confidence interval and a remark. A row whose X is *excluded* (Ctrl+E) is not an unknown.

- **Outside the standards**: an unknown whose X lies below the lowest or above the highest
  standard is marked and gets no X. **Extrapolate beyond the standards** gives one up to
  one width of the standards' range away, and marks it. X is never negative when all
  standards are 0 or more. A blank (X = 0) does not count as the lowest standard for fits
  on log X.
- **More than one X**: a curve that turns, such as a Gaussian, can have the same Y twice.
  The remark lists both; limit the X range to choose one.
- **95% confidence intervals** cover the uncertainty of the curve *and* the scatter of the
  unknown's own readings, so more readings give a narrower interval. GraphPad Prism's
  interval covers the curve only, so Curvis' intervals are wider: they hold the true X in
  about 95% of experiments, which an interval from the curve alone does not. With 1/SD²
  weighting an unknown's SD comes from its own few readings, and the interval is somewhat
  too narrow (about 90%).

- **Diluted samples**: put the dilution factors in a column (10 for 1 part of sample in 10
  parts in total) and pick it under **Multiply by dilution**. The results then have the X in
  the well and in the original sample. The factor counts as exact, so its interval leaves out
  pipetting errors of the dilution. A [plate](plates.md) picks the column by itself.

**Write interpolated X to the table** (Analyze menu, the Results panel's toolbar or
Ctrl+K) adds a column per series with the X in the unknowns' rows. They are plain values:
they do not change when the data or the fit do. Undo removes them.

### Your own equation

When no built-in model fits, type your own equation (section *User-defined*). Click
**New equation** (the button next to the filter field), give the equation a name and type it in X, for example
`Y = Plateau + (Y0 - Plateau)*e^(-K*X)`. The math functions and IF of formulas may be
used, but not columns. Every name other than X is a parameter, except the constants: the
built-in ones (pi, e, N_A, R, k_B, h, c, q_e, F) and your project and global constants
keep their values. Under the equation the dialog says which names are which, so you can
see that `c` is the speed of light; call a parameter something else, or fix it.

For each parameter you can set:

- **Shown as**: the name in the results (by default the name in the equation).
- **Initial value**: a number, or a rule computed from the points that are fitted, times
  a factor: *Y at smallest X*, *Y at largest X*, *Smallest Y*, *Largest Y*, *Middle Y*,
  *Smallest X*, *Largest X*, *Middle X*, *X at smallest Y*, *X at largest Y* or *X at
  middle Y*. A rule makes the equation work on new data without new numbers.
- **Fixed**: keep the parameter at its value instead of fitting it.
- **Lower limit** and **Upper limit**: the range the parameter must stay in. A parameter
  that ends on a limit makes the fit ambiguous, and the results say so.

An equation that cannot be read, that does not use X or that has no parameter is
underlined, with one sentence that says what is wrong and at which character.

The fit starts once, from the initial values (built-in fits try several starts), so give
values near the answer if the fit does not converge. The results are those of built-in
fits: each parameter with its standard error and confidence interval, R², Sy.x, the X
range, several series in one run and the curves on graphs. *About this analysis* shows the
equation and its curve at the initial values over the X range of the first ticked series.

A 0 control works as in the built-in dose-response fits. Type the equation on
concentrations with `LOG10(X)`, for example
`Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - LOG10(X))*Hill))`: LOG10(0) is −∞ inside an
equation, so at X = 0 the curve takes its plateau (Bottom, or Top for a falling curve) and
the 0 control is fitted, not left out.

Equations are kept in **this project** (in the project file, so they travel with it; Undo
works) or in **all projects** (in the Settings). While a user-defined fit is chosen, the
**Edit** and **Delete** buttons next to the filter field change (or rename) and delete it.
In the equation dialog, **Export…** saves the equation to a `.cvfit` file to share with
colleagues, and **Import…** fills the dialog in from one. **Constants…** opens the
Constants dialog, to add a constant the equation should use instead of fitting it. Under
Options, a table lists each parameter with its initial value and limits. An analysis keeps its own copy
of its equation, so editing or deleting a saved equation does not change fits you made
with it.

### Area under the curve

**Area under the curve** (section *Area*) adds up the area between a series and a
baseline by the trapezoid rule: straight lines between the points, with the means where
a series has replicates. It reports the area above and below the baseline, the net area
(above minus below), the total area of the peaks, and for replicates the standard error
and 95% confidence interval of the net area (Bailer's method).

- **Baseline**: *A value* (0 by default) or *Y at the first X*, for an area relative to
  the starting level.
- **Only X from … to …**: the area over part of the curve; the ends are interpolated.
- **Advanced**: ignore peaks lower than a percentage of the Y span (10% by default),
  count regions below the baseline as peaks too, and report the net area of each replicate.

Where the curve crosses the baseline, the area is split at the crossing point, and the
results say that the net area mixes both sides.

## Survival

**Kaplan-Meier survival** estimates a survival curve with its 95% confidence interval for
each Event column, from the table's Time column.

**Compare survival curves** tests whether two or more ticked curves differ. The
**log-rank (Mantel-Cox) test** weighs every time alike; the **Gehan-Breslow-Wilcoxon
test** gives early events more weight. Pick the one to show first under **Test**; the
result also gives the P value of the other. Both match R's `survdiff`.

- **Two curves:** the hazard ratio of the first to the second (and the other way round),
  by Mantel-Haenszel and by log-rank, each with its 95% confidence interval, and the
  ratio of the median survival times with its 95% confidence interval. That interval
  assumes exponential survival, and there is no ratio when a median is not reached. When
  the two hazard ratios differ a lot, a warning says so: the effect is large, or the
  hazards are not proportional.
- **Three or more curves:** the log-rank test for trend, which scores the curves 1, 2,
  3 … in the order they are ticked (use it only for ordered, evenly spaced groups), and
  every pair compared on its own subjects. Pairs' P values are adjusted with Holm's method;
  under **Advanced**, choose Bonferroni or no adjustment.

There is no P value when the curves have no events, or when every event happens at a time
when everyone still at risk has it; the result says so. A survival graph can show the P
value (see [Graphs](graphs.md#comparisons)).

## The Results panel

Results appear in the **Results** panel next to the table (**View › Results panel**).
Pick the analysis to show at the top; the pencil button (**Edit analysis**) reopens it
with its settings, and the bin button (**Delete analysis**) removes it after asking (Undo
brings it back).

![Results of a one-way ANOVA](images/results-panel.png)

Each result starts with the method, named exactly (such as "Dunnett's multiple comparisons
test"), and a one-line reading in plain words. Warnings follow when an assumption looks
violated. Then come the numbers, with significance stars: * P < 0.05, ** P < 0.01,
*** P < 0.001. Select values and press Ctrl+C to copy them, for a spreadsheet or a
document.

An analysis keeps a link to its table and its settings: when the data change, it runs
again by itself, and the old result stays visible with a "Recalculating…" badge until the
new one is ready. How P values are shown is set in [Settings](projects.md#settings).
