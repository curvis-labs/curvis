# Wilcoxon matched-pairs signed-rank test, two-sided, with the median of the
# differences and the Hodges-Lehmann estimate with its 95% confidence interval.
#
# Curvis: curvis.analysis.compare.wilcoxon.
#
# Definitions (stats::wilcox.test, two-sided, defaults exact = NULL, correct = TRUE;
# decisions confirmed by the project owner for step 8.2, Dec 10, 2026):
# - Groups A (the first) and B (the second), paired by row. The differences are
#   d = B - A, as in the paired t test (t_test.R). A pair with a missing value (NaN) is
#   left out; n_pairs counts the complete pairs.
# - Zero differences: Wilcoxon's method throughout. They are dropped before ranking;
#   n_zero counts them and n_ranked = n_pairs - n_zero. (R 4.6.1's wilcox.test is not
#   consistent here: its exact path ranks the zeros with the other differences and then
#   drops them, Pratt's ranking, while its normal path drops them first, and its "fewer
#   than 50" counts the zeros. So the reference is wilcox.test on the nonzero
#   differences, as a one-sample test: Wilcoxon's method on both paths, with
#   n = n_ranked.) Pratt's method is not offered.
# - The |d| of the ranked pairs are ranked; ties get midranks. sum_positive is the sum
#   of the ranks of positive d (R's V), sum_negative of the negative d;
#   sum_positive + sum_negative = n_ranked (n_ranked + 1) / 2.
# - P value: exact when n_ranked < 50, also with ties (the distribution of V given the
#   tied ranks); otherwise the normal approximation with continuity correction and
#   tie-corrected variance:
#     z = (V - n (n + 1) / 4 - sign(.) / 2) / sqrt(n (n + 1) (2n + 1) / 24 - sum(t^3 - t) / 48)
#   with n = n_ranked, P = 2 P(Z > |z|). Exact two-sided P = min(1, 2 P(V <= v), 2 P(V >= v)).
#   The script computes both by these formulas (the exact distribution by convolution
#   over the doubled ranks, which are integers) and stops unless R agrees to 1e-12.
#   With no ranked pair (every difference is 0) there is no test: V = 0, P is NaN and
#   exact is 0. exact is 1 for the exact P value and 0 otherwise.
# - median_difference: the median of all n_pairs differences, zeros included.
# - Hodges-Lehmann estimate and 95% CI, from all n_pairs differences (zeros included:
#   the interval asks which shifts theta the data reject, and a pair with d = 0 is an
#   ordinary pair when theta != 0). The estimate is the median of the Walsh averages
#   W = (d_i + d_j) / 2, i <= j. The interval inverts the exact conditional signed-rank
#   test, one tail of alpha / 2 = 0.025 on each side:
#   * Let u_1 < ... < u_m be the distinct Walsh averages. On each open segment
#     (-Inf, u_1), (u_1, u_2), ..., (u_m, Inf), the ranks of |d - theta| and
#     V(theta) = sum of the ranks of d - theta > 0 do not change; each segment is
#     evaluated at one point: u_1 - 1, (u_s + u_{s+1}) / 2, u_m + 1 (no d - theta is 0
#     there, because every d_i is itself a Walsh average; in floating point, a segment
#     between two Walsh averages one ulp apart has no point of its own, and is skipped).
#   * On a segment, p_lower = P(V >= v) and p_upper = P(V <= v) under the distribution
#     of V given that segment's (tied) ranks, with random signs. A segment is rejected
#     on that side when p <= 0.025 (plus 10 machine epsilons, for rounding).
#   * The lower limit is the left end of the first segment, scanning up from -Inf,
#     whose p_lower is not rejected (-Inf if that is the first segment); the upper
#     limit is the right end of the first segment, scanning down from +Inf, whose
#     p_upper is not rejected (+Inf if that is the last segment).
#   * ci_level is the conditional coverage: 1 - a_lower - a_upper. a_lower is the size
#     of the one-sided test on the last rejected segment below the interval: the
#     largest P(V >= c) <= 0.025 over the values c that V can take, under that
#     segment's (tied) ranks; 0 if no segment is rejected. a_upper likewise, with
#     P(V <= c), above the interval. (It is the size of the test, not the p of the
#     segment: where two Walsh averages coincide, V jumps by 2 between segments and
#     no segment has V = c.) Without ties in |d| the ranks are the same on every
#     segment, and this is exactly the coverage 1 - 2 psignrank(q - 1, n) of the
#     order-statistic interval [W_(q), W_(M + 1 - q)]. For n <= 5 even [W_(1), W_(M)] would be passed
#     with probability 2 / 2^n > 0.05, so the interval is (-Inf, Inf) at 100%; for
#     n = 6 it is [W_(1), W_(21)] at 96.875%. With ties it is the conditional size
#     under the tied ranks next to each limit.
#   * Without tied differences (no two d equal) the ranks are 1..n on every segment and
#     the scan comes to [W_(q), W_(M + 1 - q)], so that interval is computed directly
#     (it is also what Curvis does: fast for many pairs, and free of rounding ties).
#   * Checked against wilcox.test(conf.int = TRUE, exact = TRUE) when no |d| is tied
#     and no d is 0 (R's order-statistic path: limits and level to 1e-12). With ties or
#     zeros R 4.6.1 uses another path, which (from reading its source) inverts P(V > v)
#     instead of P(V >= v), so it ends one step inside the interval above and its level
#     leaves out the probability of the limit itself; it is not used as the reference
#     there (approved by the project owner, Dec 10, 2026). R's estimate is compared in
#     every case below 200 pairs; from 200 pairs (where R's exact path with ties takes
#     very long) the estimate is checked against the median of the Walsh averages built
#     separately with outer().
#   * From 200 pairs (n = n_pairs, zeros included; GraphPad Prism's limit for exact
#     values) the critical value comes from the normal approximation of V instead:
#     mu = n (n + 1) / 4, sigma^2 = n (n + 1) (2n + 1) / 24 - sum(t^3 - t) / 48 over
#     the groups of equal differences, q = floor(mu - 1/2 - z sigma) + 1 with z the
#     97.5% normal quantile, the interval [W_(q), W_(M + 1 - q)] of the sorted Walsh
#     averages (duplicates kept), and ci_level = 1 - 2 Phi((q - 1/2 - mu) / sigma)
#     (approved by the project owner, Dec 10, 2026: the exact path takes seconds to
#     minutes for many tied pairs). V on a segment is always the number of Walsh
#     averages above theta (tied |d - theta| come from equal d, which have the same
#     sign), so the order statistics apply with ties too. There is no R function for
#     this interval: wilcox.test's asymptotic interval solves for the limits with a
#     root search (tolerance 1e-4), so it is only reported next to ours.
#   With no pair there is no interval (NaN). R is not asked for the interval when every
#   difference is 0 (its exact path has no ranks left).

if (getRversion() < "4.6.0" && !isTRUE(getOption("curvis.allow_old_r"))) {
  stop("wilcoxon_signed_rank.R needs R >= 4.6 (exact P values with ties)")
}

# Distribution of 2V for random signs on the doubled (integer) ranks r2:
# P(2V = s) for s = 0..sum(r2). Cached by the multiset of ranks.
.signrank_cache <- new.env()
signrank_density <- function(r2) {
  key <- paste(sort(r2), collapse = ",")
  prob <- .signrank_cache[[key]]
  if (is.null(prob)) {
    total <- sum(r2)
    prob <- c(1, numeric(total))
    for (s in r2) prob <- (prob + c(numeric(s), prob[seq_len(total + 1L - s)])) / 2
    assign(key, prob, envir = .signrank_cache)
  }
  prob
}

# Doubled ranks of |e| and 2V for the values e (none 0).
doubled_ranks <- function(e) {
  r <- rank(abs(e))
  r2 <- as.integer(round(2 * r))
  stopifnot(all(e != 0), all(r2 == 2 * r))
  list(r2 = r2, v2 = sum(r2[e > 0]))
}

# P(V >= v) and P(V <= v) for the values e.
signrank_tails <- function(e) {
  s <- doubled_ranks(e)
  prob <- signrank_density(s$r2)
  c(upper = sum(prob[(s$v2 + 1L):length(prob)]), lower = sum(prob[seq_len(s$v2 + 1L)]))
}

# Size of the one-sided test at level limit for the values e: the largest
# P(V >= c) (side "upper") or P(V <= c) (side "lower") that is <= limit, or 0.
signrank_size <- function(e, side, limit) {
  prob <- signrank_density(doubled_ranks(e)$r2)
  tail <- if (side == "upper") rev(cumsum(rev(prob))) else cumsum(prob)
  max(c(0, tail[tail <= limit]))
}

# Exact two-sided P of V for the nonzero differences d, given their tied ranks.
signrank_exact_p <- function(d) {
  t <- signrank_tails(d)
  min(1, 2 * min(t[["lower"]], t[["upper"]]))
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

# Hodges-Lehmann estimate, exact conditional 95% interval and its coverage (header).
hl_interval <- function(d, alpha = 0.05) {
  w <- outer(d, d, "+") / 2
  w <- sort(w[!lower.tri(w)])
  limit <- alpha / 2 + 10 * .Machine$double.eps
  n <- length(d)
  m <- length(w)
  if (n >= 200L) {
    # Normal approximation of the critical value (header).
    # Tie groups by exact equality, as rank() sees them (table() would merge values
    # that agree to 15 significant digits).
    t <- tabulate(match(d, unique(d)))
    mu <- n * (n + 1) / 4
    sigma <- sqrt(n * (n + 1) * (2 * n + 1) / 24 - sum(t^3 - t) / 48)
    q <- max(0, floor(mu - 0.5 - qnorm(1 - alpha / 2) * sigma) + 1)
    stopifnot(q >= 1)
    return(list(estimate = median(w), lower = w[q], upper = w[m + 1 - q],
                level = 1 - 2 * pnorm((q - 0.5 - mu) / sigma)))
  }
  if (!anyDuplicated(d)) {
    # No tied differences: the ranks are 1..n on every segment, and the scan below
    # comes to the order-statistic interval (in exact arithmetic; rounding can tie
    # |d - theta| for values far apart in magnitude), so that interval is used.
    q <- sum(psignrank(0:(n * (n + 1) / 2), n) <= limit)
    if (q == 0) return(list(estimate = median(w), lower = -Inf, upper = Inf, level = 1))
    return(list(estimate = median(w), lower = w[q], upper = w[m + 1 - q],
                level = 1 - 2 * psignrank(q - 1, n)))
  }
  u <- unique(w)
  m <- length(u)
  points <- c(u[1L] - 1, (u[-m] + u[-1L]) / 2, u[m] + 1)  # segment s: left of u[s]
  # Two Walsh averages one ulp apart have no double strictly between them: their
  # midpoint rounds to one of them. That segment is empty in floating point and is
  # skipped, in both scans.
  empty <- points %in% u
  lower <- -Inf
  a_lower <- 0
  for (s in seq_len(m + 1L)) {
    if (empty[s]) next
    p <- signrank_tails(d - points[s])[["upper"]]
    if (p > limit) {
      if (s > 1L) lower <- u[s - 1L]
      break
    }
    a_lower <- signrank_size(d - points[s], "upper", limit)
  }
  upper <- Inf
  a_upper <- 0
  for (s in seq(m + 1L, 1L)) {
    if (empty[s]) next
    p <- signrank_tails(d - points[s])[["lower"]]
    if (p > limit) {
      if (s <= m) upper <- u[s]
      break
    }
    a_upper <- signrank_size(d - points[s], "lower", limit)
  }
  list(estimate = median(w), lower = lower, upper = upper, level = 1 - a_lower - a_upper)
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
    p_value = scalar(NaN), exact = scalar(0L),
    median_difference = scalar(if (n_pairs > 0L) median(d) else NaN),
    hl_estimate = scalar(NaN), ci_lower = scalar(NaN), ci_upper = scalar(NaN),
    ci_level = scalar(NaN)
  )
  method <- "no ranked pairs: no test"

  if (n_ranked >= 1L) {
    wt <- wilcox.test(dz, mu = 0, alternative = "two.sided")
    method <- wt$method
    exact <- grepl("exact", method, fixed = TRUE)
    stopifnot(exact == (n_ranked < 50L), unname(wt$statistic) == out$sum_positive)
    p_formula <- if (exact) signrank_exact_p(dz) else signrank_normal_p(dz)
    stopifnot(near(wt$p.value, p_formula, tolerance = 1e-12))
    out$p_value <- scalar(wt$p.value)
    out$exact <- scalar(as.integer(exact))
  }

  if (n_pairs >= 1L) {
    hl <- hl_interval(d)
    out$hl_estimate <- scalar(hl$estimate)
    out$ci_lower <- scalar(hl$lower)
    out$ci_upper <- scalar(hl$upper)
    out$ci_level <- scalar(hl$level)
    if (n_pairs >= 200L) {
      # R's exact path with ties is very slow for this many pairs, and its asymptotic
      # estimate is a root search, so check against Walsh averages built separately.
      w <- outer(d, d, "+") / 2
      stopifnot(near(median(w[upper.tri(w, diag = TRUE)]), hl$estimate, tolerance = 1e-12))
    } else if (n_ranked >= 1L) {
      ci <- suppressWarnings(wilcox.test(d, mu = 0, exact = TRUE, conf.int = TRUE,
                                         conf.level = 0.95))
      stopifnot(near(unname(ci$estimate), hl$estimate, tolerance = 1e-12))
    }
    if (n_ranked >= 1L) {
      if (n_pairs >= 200L) {
        asym <- suppressWarnings(wilcox.test(d, mu = 0, exact = FALSE, conf.int = TRUE,
                                             conf.level = 0.95))
        cat(sprintf("  wilcoxon_signed_rank/%s: CI %.6g to %.6g; wilcox.test (asymptotic) %.6g to %.6g\n",
                    case, hl$lower, hl$upper, asym$conf.int[1], asym$conf.int[2]))
      } else if (n_ranked == n_pairs && !anyDuplicated(abs(d))) {
        # R's order-statistic interval, [W_(q), W_(M + 1 - q)] (or (-Inf, Inf)).
        stopifnot(near(ci$conf.int[1], hl$lower, tolerance = 1e-12),
                  near(ci$conf.int[2], hl$upper, tolerance = 1e-12),
                  near(attr(ci$conf.int, "conf.level"), hl$level, tolerance = 1e-12))
      }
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
              ci_lower = "ci", ci_upper = "ci", ci_level = "statistic"),
    packages = "stats"
  )
}

# --- Cases -------------------------------------------------------------------------
# Random cases rely on generate_all.R, which sets the same seed before every script.

before <- rnorm(12, 10, 2)
wilcoxon_fixture("basic", "Twelve pairs, no ties or zeros.",
                 before, before + rnorm(12, 1, 1.5))

wilcoxon_fixture("n_two", "Two pairs: the smallest P value is 0.5; (-Inf, Inf) at 100%.",
                 c(1.5, 2.5), c(3.0, 4.5))

wilcoxon_fixture("one_pair", "One pair: P = 1; (-Inf, Inf) at 100%.", 2.0, 3.5)

wilcoxon_fixture("n_three", "Three pairs: (-Inf, Inf) at 100%.",
                 c(4.0, 6.1, 5.2), c(5.1, 8.2, 6.6))

wilcoxon_fixture("n_four", "Four pairs: (-Inf, Inf) at 100%.",
                 c(4.0, 6.1, 5.2, 7.3), c(5.1, 8.2, 6.6, 6.5))

wilcoxon_fixture("n_five", "Five pairs: still (-Inf, Inf) at 100%.",
                 c(4.0, 6.1, 5.2, 7.3, 3.3), c(5.1, 8.2, 6.6, 6.5, 6.4))

wilcoxon_fixture("n_six", "Six pairs: the first finite interval, [W_(1), W_(21)] at 96.875%.",
                 c(4.0, 6.1, 5.2, 7.3, 3.3, 5.0), c(5.1, 8.2, 6.6, 6.5, 6.4, 7.7))

wilcoxon_fixture("n_six_zero", "Six pairs, one zero: the zero counts in the interval.",
                 c(4.0, 6.1, 5.2, 7.3, 3.3, 5.0), c(5.1, 8.2, 6.6, 6.5, 6.4, 5.0))

wilcoxon_fixture("n_five_ties", "Five pairs with tied |differences|.",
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

base <- rnorm(250, 30, 5)
wilcoxon_fixture("ci_normal", "250 pairs: the interval from the normal critical value.",
                 base, base + rnorm(250, 0.4, 1.5))

base <- rnorm(199, 30, 5)
wilcoxon_fixture("ci_exact_199", "199 pairs: the last exact interval (no ties).",
                 base, base + rnorm(199, 0.4, 1.5))

base <- round(rnorm(200, 30, 5))
wilcoxon_fixture("ci_normal_200_ties", "200 pairs of whole numbers: normal critical value with ties.",
                 base, base + round(rnorm(200, 0.4, 1.5)))

base <- round(rnorm(320, 12, 3), 1)
wilcoxon_fixture("ci_normal_zeros", "320 pairs rounded to 0.1, with zeros and ties.",
                 base, base + round(rnorm(320, 0.1, 0.4), 1))
