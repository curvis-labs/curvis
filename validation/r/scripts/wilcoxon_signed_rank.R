# Wilcoxon matched-pairs signed-rank test, two-sided, with the median of the
# differences and the Hodges-Lehmann estimate with its 95% confidence interval.
#
# Curvis: curvis.analysis.compare.wilcoxon.
#
# Definitions (stats::wilcox.test(b, a, paired = TRUE), defaults exact = NULL,
# correct = TRUE; step 8.2, decisions to confirm in the PR):
# - Groups A (the first) and B (the second), paired by row. The differences are
#   d = B - A, as in the paired t test (t_test.R). A pair with a missing value (NaN) is
#   left out; n_pairs counts the complete pairs.
# - Zero differences are dropped before ranking (Wilcoxon's method, R's default);
#   n_zero counts them and n_ranked = n_pairs - n_zero. Pratt's method is not offered.
# - The |d| of the ranked pairs are ranked; ties get midranks. sum_positive is the sum
#   of the ranks of positive d (R's V), sum_negative of the negative d;
#   sum_positive + sum_negative = n_ranked (n_ranked + 1) / 2.
# - P value method (R >= 4.6), as for the Mann-Whitney test: exact when n_ranked < 50,
#   also with ties (the exact distribution of V given the tied ranks); otherwise the
#   normal approximation with continuity correction and tie-corrected variance:
#     z = (V - n (n + 1) / 4 - sign(.) / 2) / sqrt(n (n + 1) (2n + 1) / 24 - sum(t^3 - t) / 48)
#   with n = n_ranked, P = 2 P(Z > |z|). Exact two-sided P = min(1, 2 P(V <= v), 2 P(V >= v)).
#   The script computes both by these formulas (the exact distribution by convolution
#   over the doubled ranks, which are integers) and stops unless R agrees to 1e-12, so
#   the definition written here is the one the fixtures hold.
#   With no ranked pair (every difference is 0) there is no test: V = 0 and P is NaN.
# - median_difference: the median of all n_pairs differences, zeros included (the
#   "median of differences" in the result).
# - Hodges-Lehmann estimate and 95% CI: wilcox.test(conf.int = TRUE, exact = TRUE), so
#   the interval is always the exact one (Bauer's algorithm: order statistics of the
#   Walsh averages of the ranked differences), whatever method the P value uses; R's
#   normal-approximation interval comes from a root search to 1e-4 and could not be
#   matched at the CI tolerance. With fewer than 2 ranked pairs there is no interval
#   (NaN).
# - Confidence level. With few pairs 95% cannot be reached exactly. Without ties, R
#   takes the interval [W_(q), W_(M + 1 - q)] of the M = n (n + 1) / 2 sorted Walsh
#   averages, q = qsignrank(0.025, n) raised to at least 1, whose coverage is
#   1 - 2 psignrank(q - 1, n): 93.75% for n = 5, not 95%. R lowers the level it reports
#   (rounded, 1 - signif(alpha, 2)) only when the achieved alpha exceeds 0.075.
#   ci_level_reported is the level R reports. ci_level is the coverage actually
#   achieved, computed here for ranked differences without ties (the script stops
#   unless R's interval is [W_(q), W_(M + 1 - q)]); with tied |d| it is NaN, because
#   R 4.6's interval then comes from the conditional distribution (open question in
#   the PR).
# - exact is 1 for the exact P value, 0 for the normal approximation and for no test.

if (getRversion() < "4.6.0" && !isTRUE(getOption("curvis.allow_old_r"))) {
  stop("wilcoxon_signed_rank.R needs R >= 4.6 (exact P values with ties)")
}

# Exact two-sided P of V for the nonzero differences d, given their tied ranks.
signrank_exact_p <- function(d) {
  r2 <- as.integer(round(2 * rank(abs(d))))  # doubled midranks are integers
  stopifnot(all(abs(r2 - 2 * rank(abs(d))) == 0))
  v2 <- sum(r2[d > 0])
  total <- sum(r2)
  prob <- c(1, numeric(total))  # P(2V = s) for s = 0..total, one rank at a time
  for (s in r2) prob <- (prob + c(numeric(s), prob[seq_len(total + 1L - s)])) / 2
  lower <- sum(prob[seq_len(v2 + 1L)])
  upper <- sum(prob[(v2 + 1L):(total + 1L)])
  min(1, 2 * min(lower, upper))
}

signrank_normal_p <- function(d) {
  n <- length(d)
  r <- rank(abs(d))
  v <- sum(r[d > 0])
  ties <- as.vector(table(r))
  sigma <- sqrt(n * (n + 1) * (2 * n + 1) / 24 - sum(ties^3 - ties) / 48)
  z <- v - n * (n + 1) / 4
  z <- (z - sign(z) * 0.5) / sigma
  2 * min(pnorm(z), pnorm(z, lower.tail = FALSE))
}

# Runs expr, keeping its warnings (returned as attribute "warnings").
with_warnings <- function(expr) {
  warns <- character()
  value <- withCallingHandlers(expr, warning = function(w) {
    warns <<- c(warns, conditionMessage(w))
    invokeRestart("muffleWarning")
  })
  attr(value, "warnings") <- warns
  value
}

wilcoxon_fixture <- function(case, description, a, b) {
  a <- as.double(a)
  b <- as.double(b)
  stopifnot(length(a) == length(b))
  keep <- !is.na(a) & !is.na(b)
  d <- b[keep] - a[keep]
  dz <- d[d != 0]
  n_pairs <- length(d)
  n_ranked <- length(dz)
  r <- rank(abs(dz))
  out <- list(
    n_pairs = scalar(n_pairs), n_zero = scalar(n_pairs - n_ranked),
    n_ranked = scalar(n_ranked),
    sum_positive = scalar(sum(r[dz > 0])), sum_negative = scalar(sum(r[dz < 0])),
    p_value = scalar(NaN), exact = scalar(as.integer(n_ranked >= 1L && n_ranked < 50L)),
    median_difference = scalar(if (n_pairs > 0L) median(d) else NaN),
    hl_estimate = scalar(NaN), ci_lower = scalar(NaN), ci_upper = scalar(NaN),
    ci_level = scalar(NaN), ci_level_reported = scalar(NaN)
  )
  method <- "no ranked pairs: no test"

  if (n_ranked >= 1L) {
    wt <- with_warnings(wilcox.test(b[keep], a[keep], paired = TRUE,
                                    alternative = "two.sided"))
    method <- wt$method
    exact <- grepl("exact", method, fixed = TRUE)
    stopifnot(exact == (n_ranked < 50L), unname(wt$statistic) == out$sum_positive)
    p_formula <- if (exact) signrank_exact_p(dz) else signrank_normal_p(dz)
    stopifnot(isTRUE(all.equal(wt$p.value, p_formula, tolerance = 1e-12)))
    out$p_value <- scalar(wt$p.value)
  }

  if (n_ranked >= 2L) {
    ci <- with_warnings(wilcox.test(b[keep], a[keep], paired = TRUE, exact = TRUE,
                                    conf.int = TRUE, conf.level = 0.95))
    # Only "requested conf.level not achievable" is expected; any other warning (for
    # example a fall-back to the normal approximation) stops the script.
    other <- grep("conf.level not achievable", attr(ci, "warnings"), value = TRUE,
                  invert = TRUE, fixed = TRUE)
    if (length(other) > 0L) stop(case, ": unexpected warning: ", toString(other))
    walsh <- outer(dz, dz, "+") / 2
    walsh <- walsh[lower.tri(walsh, diag = TRUE)]
    stopifnot(isTRUE(all.equal(unname(ci$estimate), median(walsh), tolerance = 1e-12)))
    out$hl_estimate <- scalar(unname(ci$estimate))
    out$ci_lower <- scalar(ci$conf.int[1])
    out$ci_upper <- scalar(ci$conf.int[2])
    out$ci_level_reported <- scalar(attr(ci$conf.int, "conf.level"))
    if (!anyDuplicated(abs(dz))) {
      m <- length(walsh)
      q <- max(1, qsignrank(0.025, n_ranked))
      sorted <- sort(walsh)
      stopifnot(ci$conf.int[1] == sorted[q], ci$conf.int[2] == sorted[m + 1 - q])
      out$ci_level <- scalar(1 - 2 * psignrank(q - 1, n_ranked))
    }
  }

  write_fixture(
    analysis = "wilcoxon_signed_rank",
    case = case,
    description = paste0(description, " (", method, ")"),
    inputs = list(a = a, b = b),
    expected = out,
    kinds = c(n_pairs = "exact", n_zero = "exact", n_ranked = "exact",
              sum_positive = "exact", sum_negative = "exact", p_value = "p_value",
              exact = "exact", median_difference = "statistic", hl_estimate = "statistic",
              ci_lower = "ci", ci_upper = "ci", ci_level = "statistic",
              ci_level_reported = "statistic"),
    packages = "stats"
  )
}

# --- Cases -------------------------------------------------------------------------
# Random cases rely on generate_all.R, which sets the same seed before every script.

before <- rnorm(12, 10, 2)
wilcoxon_fixture("basic", "Twelve pairs, no ties or zeros.",
                 before, before + rnorm(12, 1, 1.5))

wilcoxon_fixture("n_two", "Two pairs: the smallest P value is 0.5, no 95% interval.",
                 c(1.5, 2.5), c(3.0, 4.5))

wilcoxon_fixture("one_pair", "One pair: P = 1, no interval.", 2.0, 3.5)

wilcoxon_fixture("n_three", "Three ranked pairs: the interval is the full range, level reduced.",
                 c(4.0, 6.1, 5.2), c(5.1, 8.2, 6.6))

wilcoxon_fixture("n_four", "Four ranked pairs: the interval is the full range, level reduced.",
                 c(4.0, 6.1, 5.2, 7.3), c(5.1, 8.2, 6.6, 6.5))

wilcoxon_fixture("n_five", "Five ranked pairs: R reports 95%, the coverage is 93.75%.",
                 c(4.0, 6.1, 5.2, 7.3, 3.3), c(5.1, 8.2, 6.6, 6.5, 6.4))

wilcoxon_fixture("n_five_ties", "Five ranked pairs with tied |differences|.",
                 c(4, 6, 5, 7, 3), c(5, 8, 6, 6, 6))

wilcoxon_fixture("separated", "Ten pairs, every difference positive: P = 2 / 2^10.",
                 1:10, 1:10 + c(0.3, 1.1, 0.7, 2.4, 0.9, 1.6, 0.2, 3.1, 1.3, 0.5))

wilcoxon_fixture("negative", "Most differences negative (B below A).",
                 c(8.2, 7.9, 9.4, 10.1, 8.8, 9.9, 7.5, 8.6),
                 c(7.1, 7.0, 9.6, 8.2, 8.1, 8.5, 6.9, 8.0))

wilcoxon_fixture("ties", "Rounded values: tied |differences|, exact with ties.",
                 c(3, 5, 4, 6, 2, 5, 7, 4, 3, 6), c(4, 7, 5, 8, 4, 6, 9, 5, 5, 7))

wilcoxon_fixture("zeros", "Three zero differences are dropped before ranking.",
                 c(4.1, 5.3, 6.0, 7.2, 5.5, 4.8, 6.6, 5.9, 7.7),
                 c(4.1, 6.0, 6.0, 8.4, 5.1, 4.8, 7.9, 6.8, 8.0))

wilcoxon_fixture("zeros_and_ties", "Integer scores: zeros and ties together.",
                 c(2, 3, 3, 4, 1, 2, 5, 3, 4, 2, 3, 4),
                 c(3, 3, 4, 6, 2, 2, 5, 5, 5, 4, 2, 6))

wilcoxon_fixture("missing", "Missing values in A, B and both: those pairs are left out.",
                 c(3.1, NaN, 4.4, 2.8, 5.0, NaN, 3.9, 4.6, 3.3),
                 c(3.9, 5.6, NaN, 3.7, 5.2, NaN, 5.1, 4.1, 4.4))

wilcoxon_fixture("constant_shift", "Every difference is 2: all |d| tied.",
                 c(1, 4, 2, 8, 5, 7), c(3, 6, 4, 10, 7, 9))

wilcoxon_fixture("identical", "A and B are the same: every difference is 0, no test.",
                 c(2.2, 3.4, 5.1, 6.0), c(2.2, 3.4, 5.1, 6.0))

wilcoxon_fixture("symmetric", "Differences symmetric around 0: P = 1.",
                 c(5, 5, 5, 5, 5, 5), c(4, 6, 3, 7, 2, 8))

base <- rnorm(52, 20, 4)
wilcoxon_fixture("boundary_exact",
                 "52 pairs, 3 of them zero: 49 ranked differences, still exact.",
                 base, base + c(0, 0, 0, rnorm(49, 0.6, 2)))

base <- rnorm(53, 20, 4)
wilcoxon_fixture("boundary_normal",
                 "53 pairs, 3 of them zero: 50 ranked differences, normal approximation.",
                 base, base + c(0, 0, 0, rnorm(50, 0.6, 2)))

base <- rnorm(150, 50, 10)
wilcoxon_fixture("large_ties", "150 pairs of rounded values: normal approximation with ties.",
                 round(base), round(base + rnorm(150, 0.8, 3)))

base <- rnorm(15, 1e6, 1)
wilcoxon_fixture("large_offset", "Small differences on a large offset.",
                 base, base + rnorm(15, 0.2, 0.3))
