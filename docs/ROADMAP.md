# Curvis — roadmap after 1.3

Dec 9, 2026 · continues the numbering in `docs/PHASES.md` after phase 6

Curvis 1.0–1.3 brought the graphs close to Prism. Since 1.0, the only new analysis has been area under the curve. The next releases therefore turn to statistics and curve fitting first, then to finished figures.

| Phase | Release | Steps | Ends with (gate) |
| --- | --- | --- | --- |
| 7 Release what's done | 1.4.0 | 7.1–7.2 | 1.4.0 released with an up-to-date validation report |
| 8 Statistics catch-up | 1.5.0 | 8.1–8.8 | New tests match R; excluded values work everywhere |
| 9 Curve-fitting depth | 1.6.0 | 9.1–9.6 | User-defined fits, comparing fits and interpolation match R |
| 10 Finished figures | 1.7.0 | 10.1–10.7, 10.3b | A multi-panel figure can be built and exported for a journal in Curvis alone |
| Later | — | backlog | Not scheduled yet |

## Rules for every phase

- **Spec first.** CLAUDE.md allows no feature that isn't in `docs/SPEC.md`. Before a phase starts, add its features to the spec, with a version tag (for example "since 1.5").
- **Validation first.** Every new analysis follows the usual order: you review the R fixture script, then fixtures are generated, then the analysis is implemented until `tests/validation` passes at the CLAUDE.md tolerances. Each step below names the R functions to use as references. Edge-case fixtures are required as usual (n = 2, ties, missing and excluded values, unbalanced groups, constant data, non-convergence).
- **One file-format bump per release.** Steps marked *(format change)* change the `.cvp` format. Internally the format number may go up more than once, but users should meet one new format per release, so collect a release's format changes before the release is cut and test the migrations together.
- **Every release step** regenerates the validation report, updates the user guide and changelog, and adds or updates a sample project where it helps.

---

## Phase 7 — Release what's done (1.4.0)

### Step 7.1 — Cut 1.4.0

Release what's on `main`: About Curvis, error bands, area under the curve, fill to a baseline, Match style and saved styles (format 21).

**Done when**
- [x] PR #81 (Enter or Esc on a header name adds a column) is merged after its macOS checks pass.
- [x] `docs/validation-report.md` is regenerated and has an Area under the curve section.
- [x] Steps 5.1–5.5 are ticked in `docs/PHASES.md`.
- [x] The changelog's Unreleased section becomes 1.4.0; the version is bumped; installers, `SHA256SUMS.txt` and attestations are on the GitHub Release.
- [x] The auto-updater offers 1.4.0 to a 1.3.0 install and the update succeeds on all three platforms. (Checked by hand on Windows; the installer builds upgrade over 1.3.0 on all three in CI.)

### Step 7.2 — Installer signing *(optional, your decision)*

The auto-updater installs over the app by itself, so OS warnings and blocks on managed lab computers matter more than they did at 1.0.

**Done when**
- [ ] Windows installers are signed and macOS builds are signed and notarized in CI.
- [ ] The updater checks the signature as well as the SHA-256 before installing.

**Decisions to confirm**
- Sign at all, and from which release?
- Windows: a code-signing certificate or a cloud signing service?

**Decision (Dec 9, 2026):** not now. Curvis has no users yet, so the installers stay unsigned; revisit when people start using it.

**Gate for phase 7:** 1.4.0 is released and installs and updates cleanly on Windows, macOS and Linux.

---

## Phase 8 — Statistics catch-up (1.5.0)

### Step 8.1 — Excluding single values *(format change)*

This was already planned after 1.0. It comes first because every new analysis in this phase must respect it.

- A per-column exclusion mask, stored in the table's Arrow file.
- Exclude and include commands (context menu, shortcut, command palette), undoable as one command per selection.
- Excluded cells keep their value and are shown differently (for example grey italics), using palette roles.
- Analyses and graphs skip excluded values; results say how many values were excluded.
- Prism import maps Prism's excluded values to excluded instead of empty, and the import note is updated.

**Done when**
- [x] For every existing analysis, a fixture shows that excluding a value gives the same result as deleting it.
- [x] Projects in older formats open with no exclusions; save and open round-trips the mask (hypothesis test).
- [x] Excluding a value re-runs dependent analyses and redraws graphs within the existing benchmark targets.

**Decisions to confirm**
- Do formulas and calculated columns see excluded values, or treat them as missing?
- On graphs, are excluded points hidden, or drawn hollow?

**Decision (Dec 10, 2026):** excluded values count as missing everywhere except the table, as in Prism ("the same as if you had deleted the value"): formulas and calculated columns see an empty cell, and graphs do not draw the point. Ctrl+E excludes the selected values, or includes them again when all are excluded (Prism's key). Typing a new value into an excluded cell includes it. The exclude-equals-delete check runs every analysis through the app's own code path against the same table with the value deleted (`tests/validation/test_excluded_values.py`); the R fixtures already cover each analysis with missing values, so no new R script was needed.

### Step 8.2 — Wilcoxon signed-rank and Friedman

These are the non-parametric partners of the paired t test and repeated-measures one-way ANOVA.

- Wilcoxon matched-pairs signed-rank test, with the median of differences and its CI.
- Friedman test, with Dunn's post-hoc test (all pairs or against a control).
- Both appear in the Analyze dialog's Compare groups family and can draw comparison brackets.

R references: `stats::wilcox.test(paired = TRUE)` (and `coin::wilcoxsign_test` if Pratt's method is offered), `stats::friedman.test`, and the Friedman post-hoc functions in `PMCMRplus`.

**Done when**
- [x] Both match R fixtures, including ties, zero differences and n = 2.
- [x] The result states whether an exact or approximate P value was used.

**Decisions to confirm**
- Zero differences in Wilcoxon: drop them (Wilcoxon, R's default) or keep them (Pratt)?
- Which R function reproduces Prism's Dunn's test after Friedman?

### Step 8.3 — Normality tests and QQ plot

- Shapiro-Wilk, D'Agostino-Pearson omnibus, Anderson-Darling and Kolmogorov-Smirnov (Lilliefors P value), for each column or replicate group.
- A QQ plot chart variant.
- The assumption warnings in t tests and ANOVA can point to these tests.

R references: `stats::shapiro.test`, `fBasics::dagoTest`, `nortest::ad.test`, `nortest::lillie.test`.

**Done when**
- [x] All four tests match R fixtures, including n below each test's minimum (a clear message instead of a result).
- [x] The QQ plot draws and exports in both renderers (image-diff test).

**Decisions to confirm**
- Offer all four tests, or only Shapiro-Wilk and D'Agostino-Pearson?
- Should a normality test ever run automatically before a t test or ANOVA? (Recommendation: no, only link to it.)

### Step 8.4 — Correlation

- Pearson r with 95% CI, R² and P value; Spearman rank correlation with CI and P value.
- For two columns, a single result; for three or more, a correlation matrix.

R references: `stats::cor.test`; for Spearman's CI, `DescTools::SpearmanRho(conf.level = 0.95)` or another method agreed in the decisions.

**Done when**
- [x] Both match R fixtures, including ties, constant columns and missing or excluded values.

**Decisions to confirm**
- Which method gives Spearman's CI (R's `cor.test` gives none)?
- For a matrix: pairwise or listwise deletion of missing values? Should it also draw a heat map now, or wait until heat maps are on the roadmap?

### Step 8.5 — Comparing survival curves

- Log-rank (Mantel-Cox) and Gehan-Breslow-Wilcoxon tests; log-rank test for trend when there are three or more ordered groups.
- Hazard ratio with 95% CI, and the ratio of median survival times.
- With three or more groups: pairwise comparisons with a chosen correction.
- An option to show the P value on the survival graph.

R references: `survival::survdiff` (`rho = 0` for log-rank) and `survival::coxph` for the hazard ratio. `survdiff` with `rho = 1` is the Peto-Peto test, not Gehan-Breslow, so the Gehan-Breslow reference has to be chosen separately.

**Done when**
- [x] Tests and hazard ratios match R fixtures, including ties, all-censored groups and one event per group.
- [x] The P value shown on a survival graph stays in sync when the analysis re-runs.

**Decisions to confirm**
- Hazard ratio method: Mantel-Haenszel, log-rank (O/E), or Cox (what is the default)?
- R reference for Gehan-Breslow-Wilcoxon and the trend test.
- Correction for pairwise comparisons: Bonferroni, Holm or none?

### Step 8.6 — Two-way ANOVA: comparisons within rows and columns

The most common grouped analysis in Prism compares treatment and control at each level of the other factor (for example, at each time point).

- Multiple comparisons within each row, within each column, or between all cells, beyond the current Tukey test for each main factor.
- Corrections: Šídák, Bonferroni, Tukey and Dunnett (against a chosen control).
- Results can draw comparison brackets on grouped charts.

R references: `emmeans::emmeans` and `contrast(..., by = ...)` with `adjust = "sidak"`, `"bonferroni"`, `"tukey"` and `"dunnettx"` or `"mvt"`.

**Done when**
- [x] Every comparison family and correction matches R fixtures, balanced and unbalanced.
- [x] Dunnett P values from numerical integration stay within an approved exception in `TOLERANCES.md`, or match exactly.

**Decisions to confirm**
- Default correction (Prism's default is Šídák)?
- Use the pooled error term from the full model (as Prism does), or separate tests per row?

**Decision (Dec 15, 2026):** pooled error of the full model; Tukey for all pairs and Dunnett against a control by default, with Šídák and Bonferroni as options; one family per category (or series) by default, as Prism 10 recommends and emmeans does, with an option for one family over all of them (Šídák or Bonferroni only). The R reference is `validation/r/scripts/two_way_comparisons.R` (exact Tukey and Dunnett integrals checked against `ptukey` and `multcomp`, Šídák and Bonferroni against `emmeans` at 1e-8). Grouped graphs draw only brackets within a cluster.

### Step 8.7 — Repeated-measures two-way ANOVA

- One factor repeated (for example time measured on the same subjects), or both factors repeated.
- Greenhouse-Geisser correction, as in repeated-measures one-way ANOVA.
- The comparisons from step 8.6 work with repeated measures.

R references: `afex::aov_car` (or `stats::aov` with an `Error()` term) and `emmeans` for the comparisons.

**Done when**
- [x] Matches R fixtures for one and both factors repeated, balanced and with a missing subject.
- [x] The Analyze dialog explains how the table must be laid out for each design.

**Decisions to confirm**
- How subjects are identified in the table for each design (rows, columns or a subject column)?
- Missing values: drop the subject for now, with mixed-effects models in the backlog?

**Decision (Dec 15, 2026):** subjects are rows, as in repeated-measures one-way ANOVA (series repeated: each category holds its own subjects; categories repeated: each series holds its own; both: a row is one subject in every cell); a subject with a missing value is left out, with mixed-effects models in the backlog. Comparisons assume sphericity and use the pooled error of the univariate model (as Prism does when sphericity is assumed); Greenhouse-Geisser corrects the F tests only. With repeated measures, comparing all cells takes Šídák or Bonferroni, since its comparisons mix error terms. The R reference is `validation/r/scripts/two_way_rm_anova.R` (`car::Anova`, `aov` with `Error()`, `emmeans`, and `lme4::lmer` with Kenward-Roger df for unbalanced designs).

### Step 8.8 — Release 1.5.0

**Done when**
- [x] The validation report covers every analysis added in this phase.
- [x] The user guide has pages or sections for excluded values, the new tests and survival comparisons; a sample project shows a paired non-parametric analysis and a survival comparison.
- [x] All benchmarks meet their targets; 1.5.0 is released and offered by the updater.

**Released (Dec 15, 2026):** [v1.5.0](https://github.com/curvis-labs/curvis/releases/tag/v1.5.0) has all four installers, `SHA256SUMS.txt` and the validation report (48 analyses, 901 fixtures, all within tolerance), and is the latest release, which the updater offers. The benchmarks passed in CI. Not yet on the AUR: `curvis-bin` waits until an AUR account can be registered (registration is closed for now) and its key is the `AUR_SSH_PRIVATE_KEY` secret; then re-run the AUR job of the v1.5.0 release.

**Gate for phase 8:** all validation tests pass, and excluded values behave the same in every analysis and graph.

**Patch 1.5.1 (Dec 16, 2026):** the median, quartiles, range, IQR and CV in descriptive statistics, with the category of each series (#105), and icon buttons in the Results panel (#104). Released as a patch so that 1.6.0 stays the curve-fitting release; the file format is still 22.

---

## Phase 9 — Curve-fitting depth (1.6.0)

### Step 9.1 — Mathematical functions in the formula language

User-defined fits need them, and calculated columns benefit too. Today the language has only + − × ÷ ^ % and column aggregates.

- EXP, LN, LOG10, SQRT, ABS, and possibly trigonometric functions and IF.
- Same rules as before: Lark grammar, compiled to NumPy, never `eval`.

**Done when**
- [x] Every new function has unit tests, including domain errors (LN of a negative number gives NaN, not an error), and the fuzzing tests still pass.
- [x] The 100,000-row formula benchmark still meets its target.

**Decisions to confirm**
- Which functions, and is IF needed (piecewise models such as "plateau then exponential" need it)?

**Decision (Dec 17, 2026):** EXP, LN, LOG10, SQRT and ABS, the trigonometric functions SIN, COS, TAN, ASIN, ACOS and ATAN (radians, for periodic models), and IF(condition, a, b) with the comparisons < ≤ > ≥ = ≠ (1 where true, 0 where false, one at a time without parentheses). The math functions are NumPy's, always called on an array so a typed number and a column value give the same result, and are tested to be within one unit in the last place of the C library; a new benchmark times a 100,000-row formula that uses all of them.

### Step 9.2 — User-defined curve fits *(format change)*

This was already planned after 1.0.

- Type an equation in the formula language using X and named parameters, for example `Bottom + (Top-Bottom)/(1+10^((LogEC50-X)*Hill))`.
- For each parameter: an initial value (a number, or a rule based on the data such as "Y at smallest X" or "X at Y max"), bounds, or fixed.
- Saved equations live in the project or in Settings and can be exported and imported.
- They appear in the Analyze dialog with the same results, About this analysis sketch, X range and multi-series fitting as built-in fits.

R references: `minpack.lm::nlsLM` with the same equation, plus the NIST StRD nonlinear datasets typed as user-defined equations.

**Done when**
- [x] The NIST StRD nonlinear datasets pass when entered as user-defined equations.
- [x] Re-entering every built-in model as a user equation reproduces the built-in results. (All 140 fixtures. A 0 control takes the curve's limit in an equation, as in the built-in fits: decision of Dec 19, 2026.)
- [x] Equations that cannot be parsed, or that never use X, give a clear message with the position of the problem.

**Decisions to confirm**
- Which initial-value rules to offer?
- File format for exported equations: its own extension, or part of `.cvstyle`-style files?

**Decision (Dec 18, 2026):** initial values are a number or a rule times a factor (default 1): Y at smallest X, Y at largest X, smallest, largest and middle Y, smallest, largest and middle X, and X at smallest, largest and middle Y. In an equation, X is the X value, built-in, project and global constants keep their values, and every other name is a parameter. Exported equations use their own `.cvfit` file (versioned JSON, one or more equations).

### Step 9.3 — Shared parameters and comparing fits *(format change)*

This answers "is the EC50 different between these curves?"

- Global fitting: fit several series at once, with chosen parameters shared between them.
- Comparing fits: test whether one parameter differs between series, or whether one curve fits all series, with the extra-sum-of-squares F test or AICc.
- Results state the preferred model, the F or AICc result and the P value or probability, in plain language.

R references: `minpack.lm::nlsLM` with indicator variables for shared parameters, `stats::anova` on nested fits for the F test, AICc computed in the fixture script, and `drc::compParm` as a cross-check for dose-response.

**Done when**
- [x] Shared fits and both comparison methods match R fixtures for 4PL, exponential and a user-defined model.
- [x] The 12 points × 20 series benchmark still meets its target with shared parameters.

**Decisions to confirm**
- Default comparison method (Prism's default is the extra-sum-of-squares F test)?
- Should shared parameters be stored in the fit framework for every model, including user-defined ones?

**Decision (Dec 19, 2026):** the extra-sum-of-squares F test is the default, AICc an option. Sharing lives in the fit framework for every curve fit that has parameters, user-defined equations, linear regression and polynomials included. Comparing is an option of each curve fit (a *Compare* section, like Prism's Compare tab), not an analysis of its own.

### Step 9.4 — Weighting and fit diagnostics

- Weighting: none, 1/Y, 1/Y², 1/X², or 1/SD² (from replicates or an Error column).
- Residual plot as a chart variant linked to the fit.
- Runs test, replicates test (lack of fit), and the normality tests from step 8.3 on residuals.

R references: `minpack.lm::nlsLM(weights = ...)`; runs and replicates tests computed in the fixture scripts.

**Done when**
- [x] Weighted fits match R fixtures and the applicable NIST StRD datasets.
- [x] Residual plots draw and export in both renderers.

**Decisions to confirm**
- Fit each replicate as its own point, or the means? (Prism fits each replicate by default.)
- Which weighting choices to offer?

**Decision (Dec 21, 2026):** each replicate stays a point by default, with an option to fit the mean of each row. Weighting offers none, 1/Y, 1/Y², 1/X, 1/X² and 1/SD² (from replicates or an Error column). 1/Y and 1/Y² use the Y of the fitted curve, as GraphPad Prism does: an unweighted fit, then weighted fits with the weights of the last curve until the parameters stop changing (reference: repeated `nlsLM(weights = )` fits to the fixed point).

### Step 9.5 — Interpolating unknowns from a standard curve

For ELISA, BCA and qPCR standard curves.

- Rows with Y but no X are treated as unknowns; their X is read from any fitted curve.
- Results: an interpolated X for each unknown, optionally with a 95% CI, plus an option to write them into a new column.
- Unknowns outside the range of the standards are flagged and not extrapolated by default.
- Adds the 5PL (asymmetric sigmoidal) model, which is common for ELISA.

R references: inverting the fitted curve with `stats::uniroot` in the fixture script; `drc::ED(type = "absolute")` and `drc::LL.5` for 4PL and 5PL.

**Done when**
- [x] Interpolated values match R fixtures for linear, polynomial, 4PL and 5PL standard curves, including unknowns outside the standards' range.

**Decisions to confirm**
- How unknowns are marked in the table (missing X, or a separate column role)?
- Should interpolation be its own analysis, or an option on every fit?

**Decision (Dec 22, 2026):** a row with a Y value and no X is an unknown. Interpolation is an option of every curve fit (an *Interpolate* section), not an analysis of its own. The 95% CI of an interpolated X covers the uncertainty of the curve and the scatter of the unknown's own readings (inversion of the prediction interval), not the curve alone as GraphPad Prism's guide describes. After review of the R scripts: with row means the variance is scaled by the readings per standard over those of the unknown, and 1/SD² uses Welch-Satterthwaite df.

### Step 9.6 — More built-in models and 1.6.0 release

- Competitive binding (one site, fitting log IC50 and reporting Ki via Cheng-Prusoff from the radioligand concentration and Kd), two-site binding, two-phase association and decay, Boltzmann sigmoid, Gompertz growth, substrate inhibition, and allosteric sigmoidal enzyme kinetics.
- Each equation is written into `docs/models.md` and reviewed before implementation.
- R reference: `minpack.lm::nlsLM` with the same equations.

**Done when**
- [x] Each model matches R fixtures on clean, noisy and non-converging data; convergence rates on noisy fixtures are reported (10 of 10 for each of the nine models).
- [x] Profile-likelihood intervals match R fixtures for every curve fit with parameters.
- [x] The validation report and user guide cover phase 9; 1.6.0 is released (Dec 22, 2026).

**Decisions to confirm**
- Which models make the list, and which wait?

**Decision (Dec 22, 2026):** the eight models above plus one-site saturation binding, which gives the Kd that Ki needs. Two-site binding is saturation (a Bmax and Kd per site), not competition: that can be fitted with the biphasic model and both Hill slopes fixed at −1, without a Ki.

**Decision (Dec 22, 2026):** profile-likelihood confidence intervals, for every curve fit with parameters, are part of 1.6.0 and the default for new fits; fits in saved projects keep symmetric intervals. R reference: `stats::uniroot` on refits with `minpack.lm::nls.lm`, checked against `stats::profile`.

**Decision (Dec 22, 2026):** best-fit values and curves are shown first, and slow profile-likelihood intervals follow. The speed targets of the fits hold with symmetric intervals, and with profile-likelihood intervals for the 4PL.

**Gate for phase 9:** two dose-response curves can be compared for a different EC50, and unknowns read off a standard curve, with results that match R.

---

## Phase 10 — Finished figures (1.7.0)

### Step 10.1 — TIFF export and copy to clipboard

- TIFF export with chosen dpi and LZW compression.
- Copy graph to clipboard (as an image, and as vector where the platform supports it).

**Done when**
- [x] TIFF output matches PNG output (image-diff test); 300 dpi export stays under 1 s.
- [ ] A copied graph pastes into Word, PowerPoint and LibreOffice on each platform. (Checked Dec 22, 2026: Word and PowerPoint of Office 365 on Windows, as an SVG; LibreOffice on Linux, as an image. Still to check: LibreOffice on Windows, and macOS.)

**Decided (Dec 22, 2026)**
- RGB and CMYK. RGB is the default; CMYK is converted for coated paper (FOGRA39, a CC0 profile bundled with Curvis).
- No EMF: a copied graph is an image with an SVG (Windows, Linux) or a PDF (macOS).

### Step 10.2 — Editable legend labels

This was already planned after 1.0. A series can have a legend label that differs from its column name; Match style leaves it alone.

**Done when**
- [x] Labels can be edited in the Format dialog and in place on the legend, use formatted text, and survive renaming the column.

**Decided (Dec 23, 2026)**
- A label is kept with the graph, not with the column: two graphs of a table can use different labels, and only the legend shows them. Projects are saved in format 28.
- On grouped graphs a label names a color of the legend, for all the series that share it.

### Step 10.3 — Annotations *(format change)*

- Text boxes (with formatted text), arrows, lines and rectangles on a graph.
- Each is anchored to data coordinates (moves with the data) or to the page (stays put).
- Part of the chart spec, so both renderers draw them; Match style can copy annotation styles but never the annotations themselves.

**Done when**
- [x] Annotations draw identically on screen and in every export format (image-diff test).
- [x] Adding, moving and deleting annotations is undoable.

**Decided (Dec 23, 2026)**
- A new annotation is anchored to the data, and each can be switched to the page and back. One started outside the plot (such as a panel letter) is anchored to the page, as the data has no place there.
- A text is formatted like the titles; Shift+Enter starts a new line, and its lines can be left, centered or right-aligned.
- Several annotations can be selected on the graph, to move, delete or line them up with each other. Projects are saved in format 29.

### Step 10.3b — Lines and bands at axis values *(format change)*

Added Dec 23, 2026.

- Lines across the whole plot at a value of an axis (such as X = 0 or Y = 0), and bands across it from one value to another (such as X = 1 to 2).
- They are annotations: the same menu, Format dialog section, undo and Match style.

**Done when**
- [x] Lines and bands draw identically on screen and in every export format, also on log, reversed and broken axes (image-diff test).
- [x] They can be placed by typing their values and moved on the graph, and every change is undoable.

**Decided (Dec 23, 2026)**
- Always on the data, never on the page. Bands are drawn behind the data, lines over it.
- Adding one opens a field on the graph for its values, as for a text. New lines are black, new bands light grey.
- Dragged on the graph they snap to the ticks, and on a category axis also halfway between two names.
- They do not change the range of an axis on Auto: a line outside it is not visible, and the Format dialog says so.
- Projects are saved in format 30. Until step 10.4, Y values are those of the left axis.

### Step 10.4 — Second Y axis *(format change)*

- Series on an XY graph can be assigned to a right-hand Y axis, with its own title, range, scale and number format.

**Done when**
- [x] Both axes format independently and export correctly; Match style handles graphs with and without a second axis.

**Decided (Dec 23, 2026)**
- XY graphs only (scatter and line). A graph changed to another type keeps its right-hand axis for when it is an XY graph again.
- Match style never moves a series to the other axis: it copies the look of the right-hand axis to graphs that have one. Lines and bands at Y values (step 10.3b) follow either axis; other annotations on the data follow the left one. Projects are saved in format 31.

### Step 10.4b — Calculated values in annotations *(format change)*

Added Dec 23, 2026.

- Numbers from the results of an analysis (such as a Km) can be put in a text annotation, and a line or an edge of a band at axis values can follow one.
- They change when the calculation changes, on screen and in exports.

**Done when**
- [x] Any number in the results of every analysis can be used, and is found again after the data change, columns are renamed or the project is reopened; never another number in its place.
- [x] A text, a line and a band with calculated values draw identically on screen and in exports (image-diff test).
- [x] A graph that uses them is redrawn after an edit within the redraw benchmark target.

**Decided (Dec 23, 2026)**
- Any number in the results of any analysis of the project; not table cells or formulas. Not in arrows, rectangles, titles and legend labels.
- A value that is gone, or not certain, shows "?" in a text, and its line or band is not drawn; a note says so.
- A line that follows a value is not moved by dragging; typing a number ends the link.
- Projects are saved in format 32.

### Step 10.4c — Calculated values in constants *(format change)*

Added Dec 23, 2026.

- A project constant can take its value from the results of an analysis, for use in calculated columns and user-defined fits.

**Done when**
- [x] What uses the constant is recalculated in order when the result changes, at full precision, and a link that would go in a circle is refused.
- [x] When the result is gone, what uses the constant shows an error that names it.

**Decided (Dec 23, 2026)**
- Global constants stay typed numbers: they are shared by all projects.
- A right-click on a number in the results makes a constant from it.
- The uncertainty of the value is not carried into what is calculated with it, and the dialog says so.
- A circle that a later change closes (for example, adding the column to the fit) shows an error where it was closed, until a change opens it.
- Projects are saved in format 33.

### Step 10.5 — Layouts *(format change)*

A new document type that puts several graphs on one page for a figure.

- Page sizes: journal single and double column widths (for example 85 mm and 180 mm), A4, Letter and custom.
- Graphs are placed as live links, so they update when data changes; snapping, alignment and even distribution.
- Panel labels (A, B, C…) added automatically, with their own text style.
- Text and the annotations from step 10.3 can be placed on the layout.

**Done when**
- [x] A layout with four graphs from different tables can be built, saved and reopened.
- [x] Changing data updates the layout within the redraw benchmark target. (The graph that changed is there in 20-27 ms. Four graphs of one table with 12,000 values take 66-79 ms together, over the 50 ms target; accepted for 1.7.0.)

**Decided (Dec 23, 2026)**
- Layouts are tabs in the bottom row, after the tables. A side panel lists every graph of the project, to drag onto the page.
- A graph is redrawn at the size of its panel, so its text keeps its size in points. Its own size does not change.
- Panels get the same text size with *Match style*, opened from the layout.
- Letters follow the place of the panels.
- Images (PNG, JPEG, TIFF, SVG) can be placed on a layout. They can be cropped and resized only.
- Graphs from other projects are copied in with their data, and updated only when asked.
- There is no button that arranges all panels: snapping, *Align* and *Distribute* do that.

**Built in five parts**
- [x] The layout in the project and its commands (projects are saved in format 34).
- [x] The page and the side panel.
- [x] Letters and annotations.
- [x] Images (projects are saved in format 35).
- [x] Graphs from other projects (projects are saved in format 36).

### Step 10.6 — Layout export

- PDF, SVG, PNG and TIFF export at the exact page size, with fonts embedded and consistent text size across panels.

**Done when**
- [x] Exported layouts match the on-screen layout (image-diff test); a four-panel 300 dpi export stays under 1 s or a new target is agreed.

**Decided (Dec 24, 2026)**
- *Copy layout* is part of this step, also in every right-click menu on the page.
- The suggested file name is the name on the layout's tab.
- Images in PDF and SVG keep their pixels up to 600 dpi, and imported SVG files become pictures. A PNG or TIFF has at most 150 megapixels.

### Step 10.6b — Edit a pasted figure from Word *(Windows only)*

- A graph or layout pasted into Word or PowerPoint opens in Curvis with a double-click, and the picture in the document changes with it (Microsoft's object embedding, OLE).
- The document holds a copy of the figure with only the tables and analyses it needs, not a link to a file. Pasting as a plain picture stays possible, for documents that are shared without the data.
- It starts with a small trial version to test in Word, and gets a plan of its own after that. A new dependency needs approval first.

**Done when**
- [x] The trial version works in Word on Windows, and the rest is planned. (Checked Dec 25, 2026, in Word and PowerPoint.)
- [x] A graph with an error band and a layout with a photo look right in Word and PowerPoint, on screen and saved as PDF, and open with a double-click. (Checked Dec 26, 2026. In a PDF saved from Office a photo has a lower resolution than in the document.)

**Decided (Dec 25, 2026)**
- A command of its own, *Copy with data*, for graphs and layouts. *Copy graph* and *Copy layout* stay pictures without data, so no data goes into a document unnoticed.
- The picture is a classic EMF, not EMF+, which Word does not save to PDF reliably. Transparent areas become images in it.

### Step 10.6c — Move the letters of a layout *(format change)*

- The letter of a panel can be dragged, or moved with the arrow keys, when it covers a part of an image. It goes with its panel, and can be put back in the corner.

**Done when**
- [x] A moved letter is saved, undone and exported where the page shows it (projects are saved in format 37).

### Step 10.7 — Release 1.7.0

**Done when**
- [x] The user guide covers annotations, the second Y axis, layouts and *Copy with data* (with a note that Word lowers the resolution of photos in a PDF); a sample project includes a finished multi-panel figure.
- [x] All benchmarks meet their targets, except the redraw of four large graphs of one table (step 10.5); 1.7.0 is released (Dec 27, 2026). The AUR package still waits for an AUR account.

**Gate for phase 10:** you build a real figure from your lab's data, as you would for a journal, without leaving Curvis.

---

## Later (backlog, not scheduled)

- **Contingency tables:** chi-square, Fisher's exact test, odds ratio and relative risk (a new kind of table).
- **Reuse an analysis chain:** apply a table's analyses and graphs to a new table of the same shape (like Prism's Clone).
- **Mixed-effects models** for repeated measures with missing values.
- **Nested t test and nested one-way ANOVA.**
- **Multiple t tests** with FDR correction, and volcano plots.
- **Outlier detection:** ROUT and Grubbs.
- **Plate-reader import** with a 96- and 384-well layout editor.
- **Heat maps.**
- **Python console** and a headless API for scripting.
- **Generated methods paragraph** for papers, built from the analyses, the change log and the validation report.
- **Signal processing** (as in Origin): smoothing, derivatives, baseline correction and peak finding.
