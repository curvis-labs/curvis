# Multiple comparisons after two-way ANOVA: within each level of one factor (simple
# effects), or between all cells, with Tukey, Dunnett, Šídák or Bonferroni correction.
#
# Curvis: curvis.analysis.compare.two_way_comparisons (step 8.6).
#
# Each case writes one fixture, two_way_comparisons/<case>. The ANOVA itself is checked
# by two_way_anova.R; this script reuses its cell layout.
#
# Decisions (confirmed by the project owner for step 8.6, 2026-12-15):
# - Pooled error: every comparison uses MS_residual and df_residual of the full two-way
#   model (the pooled within-cell variance), as Prism and emmeans do.
# - Default correction: Tukey for all pairs, Dunnett against a control; Šídák and
#   Bonferroni as options.
# - Families: one family per level of the other factor by default (Prism 10's
#   recommendation, emmeans' contrast(by = ...)); one family for all levels as an
#   option, with Šídák or Bonferroni only (there is no standard R reference for a
#   Tukey or Dunnett family spread over independent blocks).
#
# Definitions:
# - Input: cells[[i]][[j]], the values of level i of factor A (the series) at level j
#   of factor B (the category groups), as in two_way_anova.R. Missing values (NaN) are
#   left out. Indices in the fixtures start at 0.
# - compare:
#     "within_b"  : within each category j, compare the series (levels of A). One
#                   family per category, by = j.
#     "within_a"  : within each series i, compare the categories (levels of B). One
#                   family per series, by = i.
#     "all_cells" : every cell with every other (or with a control cell), one family,
#                   by = -1. Cells are numbered in A-major order (cell (i, j) = i b + j).
# - type "pairs": pairs (g, h), g < h, in the order of TukeyHSD, difference =
#   mean_h - mean_g. type "control": control c against every other level h in order,
#   difference = mean_h - mean_c (group_i = c, group_j = h).
# - SE = sqrt(MS_residual (1/n_g + 1/n_h)), t = difference / SE on df_residual.
# - k = number of means in the family (levels compared), m = comparisons in the family;
#   with one_family = TRUE, m is the number of comparisons over all families.
# - Corrections (95% CI = difference -/+ crit SE):
#     tukey     : P = P(Q_k > |t| sqrt 2) for the studentized range of k means on
#                 df_residual (Tukey-Kramer for unequal n); crit = q_crit / sqrt 2.
#     dunnett   : P = P(max_h |T_h| >= |t|) for the family's comparisons, with
#                 lambda_h = sqrt(n_h / (n_h + n_c)); crit from the same integral.
#     sidak     : P = 1 - (1 - p)^m with p the two-sided t P value; crit = the t
#                 quantile at 1 - alpha_m / 2, alpha_m = 1 - 0.95^(1/m).
#     bonferroni: P = min(1, m p); crit = the t quantile at 1 - 0.05 / (2 m).
#   Tukey and Dunnett use the exact integrals in R/posthoc.R (see one_way_anova.R for
#   why), checked against ptukey and multcomp::glht within their accuracy. Šídák and
#   Bonferroni are checked against emmeans::contrast(adjust = "sidak" / "bonferroni")
#   at 1e-8, for each family and for one family over all of them (summary(by = NULL)).
#   Estimates and SEs are checked against emmeans on lm(y ~ A * B).
# - With SS_residual = 0 (no variation within cells) t, P and the CIs are NaN.

suppressPackageStartupMessages({
  library(emmeans)
  library(multcomp)
})
source(file.path(r_project_dir(), "R", "posthoc.R"), local = TRUE)

ALPHA <- 0.05

comparisons_case <- function(case, description, cells, compare, type = "pairs",
                             control = -1L, correction = NULL, one_family = FALSE) {
  if (is.null(correction)) correction <- if (type == "pairs") "tukey" else "dunnett"
  stopifnot(compare %in% c("within_b", "within_a", "all_cells"),
            type %in% c("pairs", "control"),
            correction %in% c("tukey", "dunnett", "sidak", "bonferroni"),
            correction != "tukey" || type == "pairs",
            correction != "dunnett" || type == "control",
            !one_family || (compare != "all_cells" && correction %in% c("sidak", "bonferroni")),
            (type == "control") == (control >= 0L))
  a <- length(cells)
  b <- unique(lengths(cells))
  stopifnot(a >= 2L, length(b) == 1L, b >= 2L)
  cells <- lapply(cells, function(row) lapply(row, as.double))
  kept <- lapply(cells, function(row) lapply(row, function(v) v[!is.na(v)]))
  flat <- unlist(kept, recursive = FALSE)  # A-major
  n <- lengths(flat)
  stopifnot(all(n >= 1L))
  N <- sum(n)
  df_r <- N - a * b
  stopifnot(df_r > 0L)
  mu <- vapply(flat, mean, numeric(1))
  ss_r <- sum(vapply(flat, function(v) sum((v - mean(v))^2), numeric(1)))
  ms_r <- ss_r / df_r
  defined <- ss_r > 0
  cell <- function(i, j) (i - 1L) * b + j  # 1-based flat index

  # Families: list of (by, vector of flat cell indices of the compared levels).
  families <- switch(compare,
    within_b = lapply(seq_len(b), function(j) list(by = j - 1L, idx = cell(seq_len(a), j))),
    within_a = lapply(seq_len(a), function(i) list(by = i - 1L, idx = cell(i, seq_len(b)))),
    all_cells = list(list(by = -1L, idx = seq_len(a * b))))
  k <- length(families[[1]]$idx)
  stopifnot(type == "pairs" || control < k)

  rows <- do.call(rbind, lapply(families, function(f) {
    pr <- if (type == "pairs") {
      do.call(rbind, lapply(seq_len(k - 1L), function(g) cbind(g, (g + 1L):k)))
    } else {
      c0 <- control + 1L
      cbind(c0, setdiff(seq_len(k), c0))
    }
    data.frame(by = f$by, gi = pr[, 1], gj = pr[, 2],
               ci = f$idx[pr[, 1]], cj = f$idx[pr[, 2]])
  }))
  m_family <- nrow(rows) / length(families)
  m <- if (one_family) nrow(rows) else m_family

  diff <- mu[rows$cj] - mu[rows$ci]
  se <- sqrt(ms_r * (1 / n[rows$ci] + 1 / n[rows$cj]))
  if (defined) {
    t <- diff / se
    p_raw <- 2 * pt(abs(t), df_r, lower.tail = FALSE)
    if (correction == "tukey") {
      p <- vapply(abs(t) * sqrt(2), tukey_upper, numeric(1), k = k, df = df_r)
      crit <- critical_value(function(x) tukey_upper(x, k, df_r)) / sqrt(2)
      crit <- rep(crit, nrow(rows))
      # Cross-check with ptukey (relative error up to ~7e-3 at small df).
      pt_p <- ptukey(abs(t) * sqrt(2), k, df_r, lower.tail = FALSE)
      usable <- p >= 1e-6
      rel <- max(c(0, abs(pt_p[usable] - p[usable]) / p[usable]))
      message(sprintf("  two_way_comparisons/%s: ptukey P rel. diff %.1e", case, rel))
      stopifnot(rel < 1e-2)
    } else if (correction == "dunnett") {
      p <- crit <- numeric(nrow(rows))
      for (f in unique(rows$by)) {
        r <- which(rows$by == f)
        lambda <- sqrt(n[rows$cj[r]] / (n[rows$cj[r]] + n[rows$ci[r]]))
        p[r] <- vapply(abs(t[r]), dunnett_upper, numeric(1), lambda = lambda, df = df_r)
        crit[r] <- critical_value(function(x) dunnett_upper(x, lambda, df_r))
      }
    } else if (correction == "sidak") {
      p <- -expm1(m * log1p(-p_raw))
      crit <- rep(qt(1 - (-expm1(log1p(-ALPHA) / m)) / 2, df_r), nrow(rows))
    } else {
      p <- pmin(1, m * p_raw)
      crit <- rep(qt(1 - ALPHA / (2 * m), df_r), nrow(rows))
    }
    lwr <- diff - crit * se
    upr <- diff + crit * se
  } else {
    t <- p <- lwr <- upr <- rep(NaN, nrow(rows))
  }

  # --- Cross-checks ----------------------------------------------------------------
  long <- data.frame(
    y = unlist(flat),
    A = factor(rep(rep(paste0("a", seq_len(a)), each = b), n), levels = paste0("a", seq_len(a))),
    B = factor(rep(rep(paste0("b", seq_len(b)), times = a), n), levels = paste0("b", seq_len(b)))
  )
  long$cell <- interaction(long$A, long$B, lex.order = TRUE)  # A-major, as mu
  fit <- lm(y ~ A * B, data = long)
  emm <- emmeans(fit, ~ A * B)  # cells in B-major order
  # Contrast vectors on emmeans' cell order for each comparison.
  emm_pos <- function(flat_idx) {  # flat A-major -> emmeans B-major
    i <- (flat_idx - 1L) %/% b + 1L
    j <- (flat_idx - 1L) %% b + 1L
    (j - 1L) * a + i
  }
  vecs <- lapply(seq_len(nrow(rows)), function(r) {
    v <- numeric(a * b)
    v[emm_pos(rows$cj[r])] <- 1
    v[emm_pos(rows$ci[r])] <- -1
    v
  })
  names(vecs) <- paste0("r", seq_len(nrow(rows)))
  em_none <- summary(contrast(emm, vecs, adjust = "none"), infer = c(TRUE, TRUE))
  scale <- max(abs(mu))
  stopifnot(near(em_none$estimate, diff, tolerance = 1e-10, scale = scale),
            all(em_none$df == df_r))
  if (defined) {
    stopifnot(near(em_none$SE, se, tolerance = 1e-8),
              near(em_none$t.ratio, t, tolerance = 1e-8, scale = max(1, max(abs(t)))))
  }
  if (defined && correction %in% c("sidak", "bonferroni")) {
    # emmeans adjusts within each family it is given; one call per family, or one call
    # with every comparison for one family over all of them.
    groups <- if (one_family) list(seq_len(nrow(rows))) else split(seq_len(nrow(rows)), rows$by)
    for (r in groups) {
      em <- summary(contrast(emm, vecs[r], adjust = correction), infer = c(TRUE, TRUE),
                    level = 1 - ALPHA)
      usable <- p[r] >= 1e-6  # emmeans computes 1 - (1 - p)^m, inexact below that
      stopifnot(near(em$p.value[usable], p[r][usable], tolerance = 1e-8),
                near(em$lower.CL, lwr[r], tolerance = 1e-8, scale = max(abs(se))),
                near(em$upper.CL, upr[r], tolerance = 1e-8, scale = max(abs(se))))
    }
  }
  if (defined && correction == "dunnett") {
    cell_fit <- lm(y ~ 0 + cell, data = long)
    for (f in unique(rows$by)) {
      r <- which(rows$by == f)
      K <- matrix(0, length(r), a * b)
      K[cbind(seq_along(r), rows$cj[r])] <- 1
      K[cbind(seq_along(r), rows$ci[r])] <- -1
      set.seed(1L)
      sm <- summary(glht(cell_fit, linfct = K), test = adjusted("single-step"))
      err <- attr(sm$test$pvalues, "error")
      mc_p <- unname(as.numeric(sm$test$pvalues))
      stopifnot(near(unname(sm$test$coefficients), diff[r], tolerance = 1e-10, scale = scale),
                all(abs(mc_p - p[r]) <= 3 * err + 1e-7 * p[r] + 1e-12))
      message(sprintf("  two_way_comparisons/%s: multcomp P within %.1e (its error %.1e)",
                      case, max(abs(mc_p - p[r])), err))
    }
  }

  inputs <- list(cells = cells, compare = compare, type = type,
                 control = scalar(as.integer(control)), correction = correction,
                 one_family = scalar(one_family))
  pos <- function(flat_idx, rel) {
    # Level index within the family for within_*; flat cell index for all_cells.
    if (compare == "all_cells") flat_idx - 1L else rel - 1L
  }
  write_fixture(
    "two_way_comparisons", case, description, inputs,
    expected = list(by = as.integer(rows$by),
                    group_i = as.integer(pos(rows$ci, rows$gi)),
                    group_j = as.integer(pos(rows$cj, rows$gj)),
                    comparisons = scalar(as.integer(m)),
                    df = scalar(as.integer(df_r)),
                    difference = diff, se = se, t = t, p_value = p,
                    ci_lower = lwr, ci_upper = upr),
    kinds = c(by = "exact", group_i = "exact", group_j = "exact", comparisons = "exact",
              df = "exact", difference = "statistic", se = "statistic", t = "statistic",
              p_value = "p_value", ci_lower = "ci", ci_upper = "ci"),
    packages = c("stats", "emmeans", if (correction == "dunnett") c("multcomp", "mvtnorm"))
  )
}

# cells[[i]][[j]] ~ normal with the given cell means (a x b matrix) and sizes.
simulate <- function(means, sizes, sd = 1) {
  sizes <- matrix(sizes, nrow(means), ncol(means))
  lapply(seq_len(nrow(means)), function(i)
    lapply(seq_len(ncol(means)), function(j) rnorm(sizes[i, j], means[i, j], sd)))
}

# --- Data sets ---------------------------------------------------------------------

# Treated vs control at four time points: the most common use (Prism's "within each
# row, compare columns").
time_course <- simulate(rbind(c(10, 11, 12, 12.5), c(10.2, 12.5, 14.5, 16)), 5L)
three_series <- simulate(rbind(c(5, 6, 7), c(5.5, 7.5, 7), c(6, 6, 9)), 4L)
unbalanced <- simulate(rbind(c(20, 23), c(21, 27), c(19, 24)),
                       rbind(c(3L, 9L), c(5L, 2L), c(7L, 4L)), sd = 2)
many_levels <- simulate(outer(c(0, 0.5, 1.5, 1), c(0, 1, 0.3), "+"),
                        rbind(c(4L, 5L, 6L), c(6L, 4L, 5L), c(5L, 6L, 4L), c(4L, 4L, 7L)))
missing <- list(list(c(5.1, NaN, 6.2, 5.8), c(7.0, 7.4, NaN, 6.9)),
                list(c(NaN, NaN, 4.8, 5.5), c(8.1, 8.8, 9.0, 8.2)),
                list(c(6.6, 6.0, 5.7, NaN), c(NaN, 7.9, 8.4, 7.7)))
n_two <- list(list(c(1.2, 1.9), c(2.4, 3.0), c(3.1, 2.2)),
              list(c(2.0, 2.8), c(3.9, 3.3), c(4.6, 5.1)))
single_values <- list(list(c(3.2), c(4.1, 4.6, 3.9)),
                      list(c(5.0, 5.7, 4.4), c(6.3)),
                      list(c(4.0, 4.8), c(7.2, 6.6, 7.9)))
ties <- list(list(c(3, 3, 4, 4), c(4, 4, 5, 5)),
             list(c(4, 4, 4, 5), c(6, 6, 7, 7)),
             list(c(3, 4, 4, 4), c(5, 5, 5, 6)))
identical_cells <- rep(list(rep(list(c(2.5, 3.1, 4.7)), 3)), 3)
constant_cells <- list(list(c(1, 1, 1), c(2, 2, 2)), list(c(3, 3, 3), c(5, 5, 5)),
                       list(c(2, 2, 2), c(4, 4, 4)))
tiny_p <- simulate(rbind(c(0, 4, 1), c(3, 9, 1.2), c(0.5, 4.2, 6)), 10L, sd = 0.5)
large_offset <- lapply(simulate(rbind(c(0, 0.3), c(0.2, 0.4), c(0.1, 0.5)), 4L, sd = 0.05),
                       function(row) lapply(row, function(v) 1e6 + v))

# --- Cases -------------------------------------------------------------------------

# Time course: 2 series x 4 categories, one comparison per category.
comparisons_case("time_course_tukey", "Treated vs control at 4 time points; Tukey per time point (k = 2, so the plain t test).",
                 time_course, "within_b")
comparisons_case("time_course_sidak", "As time_course_tukey, Šídák per time point (m = 1).",
                 time_course, "within_b", correction = "sidak")
comparisons_case("time_course_sidak_one_family", "Treated vs control at 4 time points, Šídák over one family of 4 (older Prism).",
                 time_course, "within_b", correction = "sidak", one_family = TRUE)
comparisons_case("time_course_bonferroni_one_family", "As above with Bonferroni over one family of 4.",
                 time_course, "within_b", correction = "bonferroni", one_family = TRUE)
comparisons_case("time_course_within_series", "Time points compared within each series, Tukey (k = 4).",
                 time_course, "within_a")
comparisons_case("time_course_within_series_control", "Each time point against the first within each series, Dunnett.",
                 time_course, "within_a", type = "control", control = 0L)
comparisons_case("time_course_all_cells", "All 8 cells, Tukey (k = 8).",
                 time_course, "all_cells")

# Three series x 3 categories.
comparisons_case("three_series_tukey", "3 series compared within each of 3 categories, Tukey.",
                 three_series, "within_b")
comparisons_case("three_series_dunnett", "Each series against the first within each category, Dunnett.",
                 three_series, "within_b", type = "control", control = 0L)
comparisons_case("three_series_dunnett_last", "Control is the last series.",
                 three_series, "within_b", type = "control", control = 2L)
comparisons_case("three_series_sidak", "All pairs within each category, Šídák (m = 3).",
                 three_series, "within_b", correction = "sidak")
comparisons_case("three_series_bonferroni", "All pairs within each category, Bonferroni (m = 3).",
                 three_series, "within_b", correction = "bonferroni")
comparisons_case("three_series_control_sidak", "Against a control within each category, Šídák (m = 2).",
                 three_series, "within_b", type = "control", control = 0L, correction = "sidak")
comparisons_case("three_series_control_bonferroni_one_family", "Against a control, Bonferroni over one family of 6.",
                 three_series, "within_b", type = "control", control = 0L,
                 correction = "bonferroni", one_family = TRUE)
comparisons_case("three_series_within_series", "Categories compared within each series, Tukey.",
                 three_series, "within_a")
comparisons_case("three_series_all_cells", "All 9 cells, Tukey (36 pairs).",
                 three_series, "all_cells")
comparisons_case("three_series_all_cells_dunnett", "Every cell against cell (0, 0), Dunnett (8 comparisons).",
                 three_series, "all_cells", type = "control", control = 0L)
comparisons_case("three_series_all_cells_sidak", "All 9 cells, Šídák (m = 36).",
                 three_series, "all_cells", correction = "sidak")
comparisons_case("three_series_all_cells_bonferroni", "All 9 cells, Bonferroni (m = 36).",
                 three_series, "all_cells", correction = "bonferroni")

# Unbalanced, missing values, small samples.
comparisons_case("unbalanced_tukey", "3 x 2 design with cell sizes 2 to 9, Tukey within categories (Tukey-Kramer).",
                 unbalanced, "within_b")
comparisons_case("unbalanced_dunnett", "Unbalanced, Dunnett within categories (unequal lambda).",
                 unbalanced, "within_b", type = "control", control = 1L)
comparisons_case("unbalanced_within_series", "Unbalanced, categories within each series (k = 2).",
                 unbalanced, "within_a")
comparisons_case("unbalanced_all_cells", "Unbalanced, all 6 cells, Tukey-Kramer.",
                 unbalanced, "all_cells")
comparisons_case("unbalanced_all_cells_dunnett", "Unbalanced, every cell against cell (1, 1).",
                 unbalanced, "all_cells", type = "control", control = 3L)
comparisons_case("unbalanced_sidak_one_family", "Unbalanced, Šídák over one family of 6.",
                 unbalanced, "within_b", correction = "sidak", one_family = TRUE)
comparisons_case("missing_tukey", "Missing values in several cells, Tukey within categories.",
                 missing, "within_b")
comparisons_case("missing_dunnett", "Missing values, Dunnett within categories.",
                 missing, "within_b", type = "control", control = 0L)
comparisons_case("n_two_tukey", "2 values per cell (df_residual = 6), Tukey within categories.",
                 n_two, "within_b")
comparisons_case("n_two_all_cells", "2 values per cell, all 6 cells.",
                 n_two, "all_cells")
comparisons_case("single_values_dunnett", "Some cells hold a single value, Dunnett within categories.",
                 single_values, "within_b", type = "control", control = 0L)
comparisons_case("single_values_all_cells", "Some cells hold a single value, all cells, Tukey.",
                 single_values, "all_cells")
comparisons_case("ties_tukey", "Repeated values within and across cells.",
                 ties, "within_b")
comparisons_case("many_levels_tukey", "4 x 3 unbalanced, 4 series within each category.",
                 many_levels, "within_b")
comparisons_case("many_levels_dunnett", "4 x 3 unbalanced, Dunnett against the third series.",
                 many_levels, "within_b", type = "control", control = 2L)
comparisons_case("many_levels_within_series_bonferroni", "4 x 3 unbalanced, categories within series, Bonferroni.",
                 many_levels, "within_a", correction = "bonferroni")
comparisons_case("many_levels_all_cells", "4 x 3 unbalanced, all 12 cells (66 pairs), Tukey.",
                 many_levels, "all_cells")

# Degenerate and extreme data.
comparisons_case("identical_tukey", "Every cell has the same values: differences 0, P = 1.",
                 identical_cells, "within_b")
comparisons_case("identical_dunnett", "Every cell the same, Dunnett: P = 1.",
                 identical_cells, "within_b", type = "control", control = 0L)
comparisons_case("identical_sidak", "Every cell the same, Šídák: P = 1.",
                 identical_cells, "within_b", correction = "sidak")
comparisons_case("constant_cells_tukey", "Every cell constant: no residual variation, t, P and CIs are NaN.",
                 constant_cells, "within_b")
comparisons_case("constant_cells_dunnett", "Every cell constant, Dunnett: NaN.",
                 constant_cells, "within_b", type = "control", control = 0L)
comparisons_case("tiny_p_tukey", "Large effects, 10 values per cell: very small P values.",
                 tiny_p, "within_b")
comparisons_case("tiny_p_dunnett", "Large effects, Dunnett.",
                 tiny_p, "within_b", type = "control", control = 0L)
comparisons_case("tiny_p_sidak_one_family", "Large effects, Šídák over one family (P below 1e-6 where 1 - (1 - p)^m is inexact).",
                 tiny_p, "within_b", correction = "sidak", one_family = TRUE)
comparisons_case("large_offset_tukey", "Small spread on a large offset.",
                 large_offset, "within_b")
