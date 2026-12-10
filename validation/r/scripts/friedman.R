# Friedman test for 3 or more matched treatments (rows are subjects), with Dunn's
# multiple comparisons test of all pairs or of each treatment against a control, P
# values adjusted with Holm's method.
#
# Curvis: curvis.analysis.compare.friedman.
#
# Each case writes three fixtures: friedman, friedman_dunn_all_pairs and
# friedman_dunn_control.
#
# Random cases rely on generate_all.R, which sets the same seed before every script.
#
# Definitions (step 8.2, decisions to confirm in the PR):
# - Input: k treatments (columns), each a vector over the same rows (subjects), as for
#   the repeated-measures ANOVA (rm_anova.R). A row with no values is ignored; a row
#   with some but not all values is left out entirely (listwise) and counted in
#   n_incomplete. n is the number of complete subjects. Treatment indices start at 0.
# - The values of each subject are ranked within that subject (1..k, ties get
#   midranks). R_j is the rank sum of treatment j and Rbar_j = R_j / n its mean rank.
#   C = sum(t^3 - t) over the groups of tied values within each subject.
# - Friedman (stats::friedman.test on the n x k matrix):
#     Q = 12 sum_j (R_j - n (k + 1) / 2)^2 / (n k (k + 1) - C / (k - 1)),
#   on df = k - 1, P = P(chi^2_df >= Q). The P value is always the chi-square
#   approximation (friedman.test has no exact P value); the result says so. With every
#   subject's values tied the denominator is 0, and Q and P are NaN.
# - Dunn's test after Friedman, as Prism computes it (Siegel and Castellan; GraphPad
#   Statistics Guide, "How the Dunn method for nonparametric comparisons works"):
#   for treatments i < j (in input order)
#     z = (Rbar_j - Rbar_i) / sqrt(k (k + 1) / (6 n)),   P = 2 P(Z >= |z|),
#   with no tie correction of the standard error. The script computes z by this
#   formula and stops unless |z| and the unadjusted P agree to 1e-12 with
#   PMCMRplus::frdAllPairsSiegelTest (all pairs) and PMCMRplus::frdManyOneDemsarTest
#   (against the control), both with p.adjust.method = "none". z keeps Curvis' "j - i"
#   sign convention (and "treatment - control" against a control).
# - Holm's adjustment (stats::p.adjust(method = "holm")), as for Dunn's test after
#   Kruskal-Wallis: over the k (k - 1) / 2 pairs, or over the k - 1 comparisons with the
#   control. (Prism multiplies by the number of comparisons, Bonferroni; Curvis uses
#   Holm for every Dunn's test.)
# - Also the median and the mean rank of each treatment (over complete subjects).
#
# Needs PMCMRplus in the renv library (not yet in renv.lock: renv::install("PMCMRplus"),
# then renv::snapshot()).

if (!requireNamespace("PMCMRplus", quietly = TRUE)) {
  stop("friedman.R needs the PMCMRplus package in the renv library")
}

# Element-by-element relative check (all.equal on vectors uses one mean relative
# difference, so it would miss an error in a tiny P value next to large ones).
near <- function(x, y, tol = 1e-12) {
  length(x) == length(y) &&
    all(mapply(function(a, b) isTRUE(all.equal(a, b, tolerance = tol)), x, y))
}

# Unadjusted two-sided P values of a PMCMRplus test for the given rows of (i, j)
# pairs, checked against z and P from the formula. PMCMRplus returns lower-triangular
# matrices with rows named by the later and columns by the earlier treatment.
pmcmr_check <- function(res, first, second, z, p_formula) {
  stat <- res$statistic
  pval <- res$p.value
  z_pkg <- mapply(function(i, j) stat[as.character(j), as.character(i)], first, second)
  p_pkg <- mapply(function(i, j) pval[as.character(j), as.character(i)], first, second)
  stopifnot(
    near(abs(unname(z_pkg)), abs(z)),
    near(unname(p_pkg), p_formula)
  )
  unname(p_pkg)
}

friedman_case <- function(case, description, treatments, control = 0L) {
  treatments <- lapply(treatments, as.double)
  k <- length(treatments)
  rows <- unique(lengths(treatments))
  stopifnot(k >= 3L, length(rows) == 1L, control >= 0L, control < k)
  full <- do.call(cbind, treatments)
  present <- !is.na(full)
  empty <- rowSums(present) == 0L
  complete <- rowSums(present) == k
  n_incomplete <- sum(!empty & !complete)
  Y <- full[complete, , drop = FALSE]
  n <- nrow(Y)
  stopifnot(n >= 2L)
  colnames(Y) <- as.character(seq_len(k))

  ft <- friedman.test(Y)
  q <- unname(ft$statistic)
  p <- ft$p.value

  ranks <- t(apply(Y, 1L, rank))
  rank_sum <- colSums(ranks)
  mean_rank <- rank_sum / n
  ties_c <- sum(apply(Y, 1L, function(row) {
    t <- as.vector(table(row))
    sum(t^3 - t)
  }))
  q_formula <- 12 * sum((rank_sum - n * (k + 1) / 2)^2) /
    (n * k * (k + 1) - ties_c / (k - 1))
  stopifnot(is.nan(q) == is.nan(q_formula),
            is.nan(q) || isTRUE(all.equal(q, q_formula, tolerance = 1e-12)))

  se <- sqrt(k * (k + 1) / (6 * n))
  pairs <- t(combn(k, 2L))
  p_i <- pairs[, 1L]
  p_j <- pairs[, 2L]
  diff <- mean_rank[p_j] - mean_rank[p_i]
  z <- unname(diff / se)
  p_formula <- 2 * pnorm(-abs(z))
  p_raw <- pmcmr_check(PMCMRplus::frdAllPairsSiegelTest(Y, p.adjust.method = "none"),
                       p_i, p_j, z, p_formula)

  inputs <- list(treatments = treatments, control = scalar(as.integer(control)))
  packages <- c("stats", "PMCMRplus")
  description <- paste0(description, " Friedman with Dunn's test, Holm-adjusted.")

  write_fixture(
    analysis = "friedman", case = case, description = description,
    inputs = inputs,
    expected = list(n = scalar(n), n_incomplete = scalar(as.integer(n_incomplete)),
                    median = unname(apply(Y, 2L, median)), mean_rank = unname(mean_rank),
                    rank_sum = unname(rank_sum), q = scalar(q),
                    df = scalar(as.integer(k - 1L)), p_value = scalar(p),
                    exact = scalar(0L)),
    kinds = c(n = "exact", n_incomplete = "exact", median = "statistic",
              mean_rank = "statistic", rank_sum = "exact", q = "statistic",
              df = "exact", p_value = "p_value", exact = "exact"),
    packages = packages
  )

  write_fixture(
    analysis = "friedman_dunn_all_pairs", case = case, description = description,
    inputs = inputs,
    expected = list(group_i = as.integer(p_i - 1L), group_j = as.integer(p_j - 1L),
                    mean_rank_diff = unname(diff), z = z, p_unadjusted = p_raw,
                    p_value = p.adjust(p_raw, method = "holm")),
    kinds = c(group_i = "exact", group_j = "exact", mean_rank_diff = "statistic",
              z = "statistic", p_unadjusted = "p_value", p_value = "p_value"),
    packages = packages
  )

  # Against the control: the control goes first, as frdManyOneDemsarTest compares
  # every other column with the first.
  c1 <- control + 1L
  others <- setdiff(seq_len(k), c1)
  z_control <- unname((mean_rank[others] - mean_rank[c1]) / se)
  p_control_formula <- 2 * pnorm(-abs(z_control))
  demsar <- PMCMRplus::frdManyOneDemsarTest(Y[, c(c1, others), drop = FALSE],
                                            p.adjust.method = "none")
  z_pkg <- as.vector(demsar$statistic)
  p_control <- as.vector(demsar$p.value)
  stopifnot(
    length(z_pkg) == k - 1L,
    near(abs(z_pkg), abs(z_control)),
    near(p_control, p_control_formula)
  )
  write_fixture(
    analysis = "friedman_dunn_control", case = case, description = description,
    inputs = inputs,
    expected = list(group = as.integer(others - 1L),
                    mean_rank_diff = unname(mean_rank[others] - mean_rank[c1]),
                    z = z_control, p_unadjusted = p_control,
                    p_value = p.adjust(p_control, method = "holm")),
    kinds = c(group = "exact", mean_rank_diff = "statistic", z = "statistic",
              p_unadjusted = "p_value", p_value = "p_value"),
    packages = packages
  )
}

# --- Cases -------------------------------------------------------------------------

subject <- rnorm(10, 20, 4)
friedman_case("basic", "Ten subjects, four treatments, no ties within subjects.",
              lapply(c(0, 1, 1.5, 3), function(m) subject + m + rnorm(10, 0, 1.2)))

friedman_case("n_two", "Two subjects, three treatments.",
              list(c(1.1, 2.3), c(3.4, 1.9), c(5.2, 6.8)))

friedman_case("ties", "Integer scores: ties within subjects.",
              list(c(1, 2, 3, 2, 4, 3, 2, 1), c(2, 2, 3, 3, 4, 4, 3, 2),
                   c(3, 4, 3, 4, 5, 4, 3, 3), c(3, 3, 5, 4, 5, 5, 4, 2)))

friedman_case("missing",
              "Two incomplete subjects are left out; an empty row is ignored.",
              list(c(3.1, NaN, 4.4, 2.8, NaN, 5.0, 3.9, 4.2),
                   c(4.9, 5.6, NaN, 6.1, NaN, 5.3, 4.7, 5.0),
                   c(5.5, 7.2, 6.4, 8.1, NaN, 5.9, 6.0, 6.3)))

friedman_case("unbalanced_ties", "Some subjects tied in every treatment, some not.",
              list(c(5, 2, 7, 3, 3, 6), c(5, 4, 7, 5, 3, 8), c(5, 6, 9, 4, 3, 9)))

friedman_case("same_order", "Every subject ranks the treatments the same way.",
              list(c(1.0, 2.0, 1.5, 3.0, 2.2), c(2.0, 3.1, 2.2, 3.9, 2.9),
                   c(3.5, 4.0, 3.0, 4.4, 3.6)))

friedman_case("no_treatment_effect",
              "Each subject's values are a permutation of the same three: Q = 0, P = 1.",
              list(c(1, 2, 3, 1, 2, 3), c(2, 3, 1, 3, 1, 2), c(3, 1, 2, 2, 3, 1)))

friedman_case("constant", "Every value is the same: Q and P are not defined (NaN).",
              list(rep(4, 5), rep(4, 5), rep(4, 5)))

friedman_case("constant_within_subject",
              "Each subject is constant, the subjects differ: Q and P are NaN.",
              list(c(1, 5, 9, 2), c(1, 5, 9, 2), c(1, 5, 9, 2)))

subject <- rnorm(8, 50, 10)
friedman_case("control_not_first", "The control is the third of five treatments.",
              lapply(c(2, 1, 0, 3, -1), function(m) subject + m + rnorm(8, 0, 1)),
              control = 2L)

subject <- rnorm(12, 0, 3)
friedman_case("many_treatments", "Seven treatments (21 pairs): Holm's order matters.",
              lapply(seq(0, 3, by = 0.5), function(m) subject + m + rnorm(12, 0, 1)))

subject <- rnorm(40, 100, 15)
friedman_case("tiny_p", "Forty subjects, large effects: very small P values.",
              lapply(c(0, 5, 10), function(m) subject + m + rnorm(40, 0, 1)))

subject <- rnorm(200, 10, 2)
friedman_case("large", "Two hundred subjects of rounded values: many ties.",
              lapply(c(0, 0.2, 0.5), function(m) round(subject + m + rnorm(200, 0, 1))))
