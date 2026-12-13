# Comparing survival curves: log-rank (Mantel-Cox) and Gehan-Breslow-Wilcoxon tests,
# the log-rank test for trend, hazard ratios, the ratio of median survival times, and
# pairwise comparisons with Holm's or Bonferroni's correction.
#
# Curvis: curvis.analysis.survival.compare.
#
# Decisions (step 8.5; the recommended options, until the project owner confirms them):
# hazard ratios by Mantel-Haenszel and by log-rank (both shown, as in GraphPad Prism);
# Gehan-Breslow-Wilcoxon and the trend test written out below and checked against
# survival::survdiff and survival::coxph (no new R package); pairwise comparisons
# Holm-adjusted by default, Bonferroni or none as options.
#
# Definitions:
# - Input: k >= 2 groups (the ticked Time + Event pairs, in order), each with follow-up
#   times (>= 0) and events (1 = event, 0 = censored). A subject with a missing time or
#   event (NaN) is left out, as in kaplan_meier.R; every group must keep at least one
#   subject (Curvis refuses a pair without one before running). Excluded values are
#   missing (step 8.1), so the missing-value cases cover them.
# - Times that differ only by rounding are one time: survival::aeqSurv on the pooled
#   subjects of the groups compared (survdiff's default timefix = TRUE). Pairwise
#   comparisons apply it to the subjects of the two groups only.
# - At each distinct event time t_j of the pooled data: n_j at risk (time >= t_j) and
#   d_j events in all, n_gj and d_gj in group g. A censoring at an event time counts as
#   at risk. With a weight w_j:
#     U_g   = sum_j w_j (d_gj - n_gj d_j / n_j)
#     V_gh  = sum_j w_j^2 d_j (n_j - d_j) / (n_j - 1) (n_gj / n_j) (delta_gh - n_hj / n_j),
#   the V term only where n_j > 1 (the hypergeometric variance, survdiff's). Weights:
#     log-rank (Mantel-Cox):        w_j = 1;
#     Gehan-Breslow-Wilcoxon:       w_j = n_j (Gehan 1965, Breslow 1970; Machin, Cheung
#                                   and Parmar, Survival Analysis, 2nd ed., eq. 10.2,
#                                   which Prism cites);
#     Peto-Peto (check only):       w_j = S(t_j-), the pooled Kaplan-Meier estimate just
#                                   before t_j (survdiff's rho = 1).
#   Groups whose weighted expected count sum_j w_j n_gj d_j / n_j is 0 are left out
#   (as survdiff does: they have no one at risk at any event time); of the m groups
#   left, the first is dropped from U and V, and
#     chi^2 = U' V^-1 U  on m - 1 df,  P = P(chi^2_{m-1} >= chi^2).
#   For two groups this is (O_1 - E_1)^2 / V_11. GraphPad Prism calls this the
#   "recommended" method for three or more groups (its "conservative" alternative,
#   sum (O - E)^2 / E, is not offered).
#   The script computes U, V and chi^2 by these formulas with weights 1 and S(t-) and
#   stops unless they agree with survdiff(rho = 0) and survdiff(rho = 1) to 1e-12
#   (obs, exp, var and chisq), then uses the same code with w_j = n_j for Gehan. It also
#   checks the log-rank chi^2 against the score test of coxph(ties = "exact") on the
#   group as a factor, which equals it.
# - Status: 0 = ran; 1 = no test: no events in the groups compared, fewer than two
#   groups with someone at risk at an event time, or V = 0 (every event at a time when
#   everyone at risk has the event, e.g. constant data). survdiff gives chisq = 0 or
#   stops with a singular matrix there; Curvis says why instead of giving a P value. A
#   test that did not run has NaN for its numbers.
# - Log-rank test for trend (three or more groups, log-rank weights): scores s = 1..k in
#   the order of the groups (Prism uses the column number),
#     chi^2_trend = (s' U)^2 / (s' V s)  on 1 df,
#   with U and V of all k groups (a group with no one at risk adds nothing). This is the
#   SAS LIFETEST trend test, which Prism 6 and later say they match. The script checks
#   it against the score test of coxph(ties = "exact") with the score as a numeric
#   covariate, which equals it.
# - Hazard ratio of group A (first) to group B (second), two groups only, from the
#   log-rank O, E and V (Machin, Cheung and Parmar, chapter 3, as Prism):
#     Mantel-Haenszel: ln HR = (O_A - E_A) / V_AA, SE = 1 / sqrt(V_AA);
#     log-rank:        HR = (O_A / E_A) / (O_B / E_B), SE(ln HR) = sqrt(1 / E_A + 1 / E_B);
#   95% CI exp(ln HR -/+ z SE), z = qnorm(0.975). NaN when the test did not run, and for
#   the log-rank ratio when O_A or O_B is 0 (the ratio is 0 or infinite). Curvis shows
#   B/A too, as 1 / HR with the limits swapped.
# - Ratio of median survival times, A / B, two groups only: the medians as in
#   kaplan_meier.R (quantile.survfit of each group on its own), NaN when either is not
#   reached or is 0. 95% CI as Prism (its FAQ 718, assuming exponential survival):
#   exp(ln ratio -/+ z sqrt(1 / O_A + 1 / O_B)), O the events of each group. Prism
#   uses 1.96 for z; Curvis uses qnorm(0.975), a difference in the fourth digit at most.
# - Pairwise comparisons (three or more groups): every pair (i, j), i < j, in group
#   order, each as a two-group comparison of those two groups' subjects alone (as Prism
#   suggests): log-rank and Gehan chi^2 and P, both hazard ratios and the ratio of
#   medians. Adjusted P values with stats::p.adjust, "holm" and "bonferroni", over the
#   pairs of one test; a pair whose test did not run is left out of the count (as
#   p.adjust does with NA).
#
# Inputs: time, event (one array per group, NaN for missing).
# Writes survival_comparison/<case>.

Z <- qnorm(0.975)
STATUS_RAN <- 0
STATUS_NO_TEST <- 1
WEIGHTS <- c("logrank", "gehan", "peto")

# U, V, weighted O and E, chi^2, df and P for groups 1..k (group: integer codes).
weighted_test <- function(time, event, group, k, weight = WEIGHTS) {
  weight <- match.arg(weight)
  y <- survival::aeqSurv(survival::Surv(time, event))
  t <- y[, 1]
  e <- y[, 2]
  obs <- numeric(k)
  expct <- numeric(k)
  v <- matrix(0, k, k)
  km <- 1
  for (tj in sort(unique(t[e == 1]))) {
    at <- t >= tj
    n_g <- tabulate(group[at], k)
    d_g <- tabulate(group[at & t == tj & e == 1], k)
    n <- sum(n_g)
    d <- sum(d_g)
    w <- switch(weight, logrank = 1, gehan = n, peto = km)
    obs <- obs + w * d_g
    expct <- expct + w * n_g * d / n
    if (n > 1) {
      p <- n_g / n
      v <- v + w^2 * d * (n - d) / (n - 1) * (diag(p, k) - outer(p, p))
    }
    km <- km * (1 - d / n)
  }
  u <- obs - expct
  keep <- expct > 0
  res <- list(status = STATUS_NO_TEST, obs = obs, exp = expct, var = v, u = u,
              chisq = NaN, df = NaN, p = NaN)
  if (sum(keep) < 2L) return(res)
  u_r <- u[keep][-1L]
  v_r <- v[keep, keep, drop = FALSE][-1L, -1L, drop = FALSE]
  if (all(v_r == 0)) return(res)
  chisq <- sum(solve(v_r, u_r) * u_r)
  df <- sum(keep) - 1
  modifyList(res, list(status = STATUS_RAN, chisq = chisq, df = df,
                       p = pchisq(chisq, df, lower.tail = FALSE)))
}

# The formulas against survdiff (rho = 0 and 1) and coxph's score test.
check_against_survival <- function(time, event, group, k, lr) {
  g <- factor(group, levels = seq_len(k))
  for (rho in c(0, 1)) {
    mine <- if (rho == 0) lr else weighted_test(time, event, group, k, "peto")
    if (mine$status != STATUS_RAN) next
    sd <- survival::survdiff(survival::Surv(time, event) ~ g, rho = rho)
    stopifnot(
      near(unname(sd$obs), mine$obs, tolerance = 1e-12),
      near(unname(sd$exp), mine$exp, tolerance = 1e-12),
      near(unname(sd$var), mine$var, tolerance = 1e-12, scale = max(abs(mine$var))),
      near(sd$chisq, mine$chisq, tolerance = 1e-10, scale = max(1, mine$chisq))
    )
    if (!is.null(sd$pvalue)) stopifnot(near(sd$pvalue, mine$p, tolerance = 1e-9))
  }
  # coxph's score test at beta = 0 (a group with nobody at risk at an event time would
  # make its information matrix singular, so only where every group has some).
  if (lr$status == STATUS_RAN && all(lr$exp > 0)) {
    cx <- suppressWarnings(survival::coxph(survival::Surv(time, event) ~ g, ties = "exact"))
    stopifnot(near(unname(cx$score), lr$chisq, tolerance = 1e-8, scale = max(1, lr$chisq)))
  }
}

trend_test <- function(time, event, group, k, lr) {
  if (k < 3L || lr$status != STATUS_RAN) return(list(chisq = NaN, p = NaN))
  s <- seq_len(k)
  den <- drop(t(s) %*% lr$var %*% s)
  if (den <= 0) return(list(chisq = NaN, p = NaN))
  chisq <- sum(s * lr$u)^2 / den
  score <- s[group]
  cx <- suppressWarnings(survival::coxph(survival::Surv(time, event) ~ score, ties = "exact"))
  stopifnot(near(unname(cx$score), chisq, tolerance = 1e-8, scale = max(1, chisq)))
  list(chisq = chisq, p = pchisq(chisq, 1, lower.tail = FALSE))
}

group_median <- function(time, event) {
  fit <- survival::survfit(survival::Surv(time, event) ~ 1)
  unname(quantile(fit, probs = 0.5, conf.int = FALSE))
}

ci_exp <- function(log_est, se) exp(log_est + c(0, -1, 1) * Z * se)

# Hazard ratios and the ratio of medians of group 1 (A) to group 2 (B) of a two-group test.
two_group_estimates <- function(lr, events, medians) {
  none <- c(NaN, NaN, NaN)
  mh <- lrr <- mr <- none
  if (lr$status == STATUS_RAN) {
    v <- lr$var[1L, 1L]
    mh <- ci_exp((lr$obs[1L] - lr$exp[1L]) / v, 1 / sqrt(v))
    if (all(lr$obs > 0) && all(lr$exp > 0)) {
      lrr <- ci_exp(log((lr$obs[1L] / lr$exp[1L]) / (lr$obs[2L] / lr$exp[2L])),
                    sqrt(1 / lr$exp[1L] + 1 / lr$exp[2L]))
    }
  }
  if (all(is.finite(medians)) && all(medians > 0)) {
    mr <- ci_exp(log(medians[1L] / medians[2L]), sqrt(1 / events[1L] + 1 / events[2L]))
  }
  list(hr_mh = mh, hr_lr = lrr, median_ratio = mr)
}

# Everything for groups (lists of times and events, missing already left out).
compare <- function(times, events) {
  k <- length(times)
  time <- unlist(times)
  event <- unlist(events)
  group <- rep(seq_len(k), lengths(times))
  lr <- weighted_test(time, event, group, k, "logrank")
  gehan <- weighted_test(time, event, group, k, "gehan")
  check_against_survival(time, event, group, k, lr)
  medians <- mapply(group_median, times, events)
  n_events <- vapply(events, sum, numeric(1))
  list(k = k, lr = lr, gehan = gehan, trend = trend_test(time, event, group, k, lr),
       medians = medians, n_events = n_events,
       est = two_group_estimates(lr, n_events, medians))
}

OUTPUT_KINDS <- c(
  n = "exact", n_events = "exact", median = "statistic", status = "exact",
  logrank_observed = "exact", logrank_expected = "statistic",
  logrank_chisq = "statistic", logrank_df = "exact", logrank_p = "p_value",
  gehan_status = "exact", gehan_chisq = "statistic", gehan_df = "exact", gehan_p = "p_value",
  trend_chisq = "statistic", trend_p = "p_value",
  hr_mh = "statistic", hr_mh_lower = "ci", hr_mh_upper = "ci",
  hr_logrank = "statistic", hr_logrank_lower = "ci", hr_logrank_upper = "ci",
  median_ratio = "statistic", median_ratio_lower = "ci", median_ratio_upper = "ci",
  pair_i = "exact", pair_j = "exact", pair_status = "exact",
  pair_logrank_chisq = "statistic", pair_logrank_p = "p_value",
  pair_logrank_p_holm = "p_value", pair_logrank_p_bonferroni = "p_value",
  pair_gehan_chisq = "statistic", pair_gehan_p = "p_value",
  pair_gehan_p_holm = "p_value", pair_gehan_p_bonferroni = "p_value",
  pair_hr_mh = "statistic", pair_hr_mh_lower = "ci", pair_hr_mh_upper = "ci",
  pair_hr_logrank = "statistic", pair_hr_logrank_lower = "ci", pair_hr_logrank_upper = "ci",
  pair_median_ratio = "statistic", pair_median_ratio_lower = "ci",
  pair_median_ratio_upper = "ci"
)

# status: the log-rank status the case must have (NULL: no check).
survival_case <- function(case, description, time, event, status = NULL) {
  time <- lapply(time, as.double)
  event <- lapply(event, as.double)
  k <- length(time)
  stopifnot(k >= 2L, lengths(time) == lengths(event))
  keep <- mapply(function(t, e) !is.na(t) & !is.na(e), time, event, SIMPLIFY = FALSE)
  times <- mapply(function(t, ok) t[ok], time, keep, SIMPLIFY = FALSE)
  events <- mapply(function(e, ok) e[ok], event, keep, SIMPLIFY = FALSE)
  stopifnot(all(lengths(times) >= 1L), all(unlist(times) >= 0),
            all(unlist(events) %in% c(0, 1)))

  all_groups <- compare(times, events)
  if (!is.null(status)) stopifnot(all_groups$lr$status == status)

  pairs <- if (k >= 3L) t(combn(k, 2L)) else matrix(integer(), 0L, 2L)
  per_pair <- lapply(seq_len(nrow(pairs)), function(r) {
    ij <- pairs[r, ]
    compare(times[ij], events[ij])
  })
  pick <- function(f) vapply(per_pair, f, numeric(1))
  pick3 <- function(name, i) pick(function(p) p$est[[name]][i])
  lr_p <- pick(function(p) p$lr$p)
  gehan_p <- pick(function(p) p$gehan$p)
  two <- if (k == 2L) all_groups$est else
    list(hr_mh = rep(NaN, 3), hr_lr = rep(NaN, 3), median_ratio = rep(NaN, 3))

  expected <- list(
    n = as.double(lengths(times)),
    n_events = all_groups$n_events,
    median = all_groups$medians,
    status = scalar(all_groups$lr$status),
    logrank_observed = all_groups$lr$obs,
    logrank_expected = all_groups$lr$exp,
    logrank_chisq = scalar(all_groups$lr$chisq),
    logrank_df = scalar(all_groups$lr$df),
    logrank_p = scalar(all_groups$lr$p),
    gehan_status = scalar(all_groups$gehan$status),
    gehan_chisq = scalar(all_groups$gehan$chisq),
    gehan_df = scalar(all_groups$gehan$df),
    gehan_p = scalar(all_groups$gehan$p),
    trend_chisq = scalar(all_groups$trend$chisq),
    trend_p = scalar(all_groups$trend$p),
    hr_mh = scalar(two$hr_mh[1L]), hr_mh_lower = scalar(two$hr_mh[2L]),
    hr_mh_upper = scalar(two$hr_mh[3L]),
    hr_logrank = scalar(two$hr_lr[1L]), hr_logrank_lower = scalar(two$hr_lr[2L]),
    hr_logrank_upper = scalar(two$hr_lr[3L]),
    median_ratio = scalar(two$median_ratio[1L]),
    median_ratio_lower = scalar(two$median_ratio[2L]),
    median_ratio_upper = scalar(two$median_ratio[3L]),
    pair_i = as.double(pairs[, 1L] - 1L),
    pair_j = as.double(pairs[, 2L] - 1L),
    pair_status = pick(function(p) p$lr$status),
    pair_logrank_chisq = pick(function(p) p$lr$chisq),
    pair_logrank_p = lr_p,
    pair_logrank_p_holm = p.adjust(lr_p, "holm"),
    pair_logrank_p_bonferroni = p.adjust(lr_p, "bonferroni"),
    pair_gehan_chisq = pick(function(p) p$gehan$chisq),
    pair_gehan_p = gehan_p,
    pair_gehan_p_holm = p.adjust(gehan_p, "holm"),
    pair_gehan_p_bonferroni = p.adjust(gehan_p, "bonferroni"),
    pair_hr_mh = pick3("hr_mh", 1L), pair_hr_mh_lower = pick3("hr_mh", 2L),
    pair_hr_mh_upper = pick3("hr_mh", 3L),
    pair_hr_logrank = pick3("hr_lr", 1L), pair_hr_logrank_lower = pick3("hr_lr", 2L),
    pair_hr_logrank_upper = pick3("hr_lr", 3L),
    pair_median_ratio = pick3("median_ratio", 1L),
    pair_median_ratio_lower = pick3("median_ratio", 2L),
    pair_median_ratio_upper = pick3("median_ratio", 3L)
  )
  write_fixture(
    analysis = "survival_comparison", case = case,
    description = paste0(description, " Log-rank, Gehan-Breslow-Wilcoxon",
                         if (k >= 3L) ", trend and pairwise comparisons." else
                           ", hazard ratios and ratio of medians."),
    inputs = list(time = time, event = event),
    expected = expected, kinds = OUTPUT_KINDS,
    packages = c("survival", "stats")
  )
}

# --- Cases -------------------------------------------------------------------------

survival_case(
  "basic", "Two groups of 15, distinct times, a few censored.",
  time = list(round(rexp(15, 1 / 10), 2), round(rexp(15, 1 / 20), 2)),
  event = list(c(1, 1, 0, 1, 1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1),
               c(1, 0, 1, 1, 1, 0, 1, 1, 0, 1, 1, 1, 0, 1, 1)),
  status = STATUS_RAN)

survival_case(
  "ties", "Tied event times within and across groups, and events and censorings at one time.",
  time = list(c(2, 3, 3, 5, 5, 6, 8, 8, 10, 12), c(3, 3, 5, 6, 8, 8, 8, 12, 12, 15)),
  event = list(c(1, 1, 1, 1, 0, 1, 1, 0, 1, 1), c(1, 0, 1, 1, 1, 1, 0, 1, 0, 0)),
  status = STATUS_RAN)

survival_case(
  "crossing", "Curves that cross: early deaths in A, late in B, so Gehan and log-rank differ.",
  time = list(c(1, 1, 2, 2, 3, 20, 22, 24, 26, 28, 30, 32),
              c(6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17)),
  event = list(rep(1, 12), rep(1, 12)),
  status = STATUS_RAN)

survival_case(
  "strong", "A large difference: a P value far below 1e-10.",
  time = list(round(rexp(40, 1 / 5), 2), round(rexp(40, 1 / 60), 2)),
  event = list(rep(1, 40), rbinom(40, 1, 0.8)),
  status = STATUS_RAN)

survival_case(
  "identical", "The same data in both groups: chi-square 0, P = 1, hazard ratios 1.",
  time = list(c(2, 4, 6, 8, 10, 12), c(2, 4, 6, 8, 10, 12)),
  event = list(c(1, 1, 0, 1, 1, 0), c(1, 1, 0, 1, 1, 0)),
  status = STATUS_RAN)

survival_case(
  "group_all_censored", "Every subject of B is censored: O_B = 0, no log-rank hazard ratio, B's median not reached.",
  time = list(c(2, 3, 5, 7, 9, 11), c(4, 6, 8, 10, 12, 14)),
  event = list(c(1, 1, 1, 0, 1, 1), c(0, 0, 0, 0, 0, 0)),
  status = STATUS_RAN)

survival_case(
  "all_censored", "No events in either group: no test.",
  time = list(c(3, 5, 7), c(4, 6, 8)),
  event = list(c(0, 0, 0), c(0, 0, 0)),
  status = STATUS_NO_TEST)

survival_case(
  "constant", "Constant data: every subject has an event at the same time, so V = 0: no test.",
  time = list(c(5, 5, 5), c(5, 5, 5)),
  event = list(c(1, 1, 1), c(1, 1, 1)),
  status = STATUS_NO_TEST)

survival_case(
  "one_event_each", "One event per group among censored subjects.",
  time = list(c(2, 4, 6, 8, 10), c(3, 5, 7, 9, 11)),
  event = list(c(0, 1, 0, 0, 0), c(0, 0, 0, 1, 0)),
  status = STATUS_RAN)

survival_case(
  "n_two", "n = 2 per group, all events.",
  time = list(c(3, 7), c(5, 9)), event = list(c(1, 1), c(1, 1)),
  status = STATUS_RAN)

survival_case(
  "missing", "Missing times and events are left out of each group.",
  time = list(c(2, NaN, 4, 5, 7, 8, 11), c(3, 6, NaN, 9, 12, 14, 16)),
  event = list(c(1, 1, NaN, 1, 0, 1, 1), c(1, 1, 0, NaN, 1, 0, 1)),
  status = STATUS_RAN)

survival_case(
  "time_zero", "Events and a censoring at time 0.",
  time = list(c(0, 0, 2, 4, 6, 9), c(0, 3, 5, 8, 10, 13)),
  event = list(c(1, 0, 1, 1, 1, 0), c(1, 1, 0, 1, 1, 1)),
  status = STATUS_RAN)

survival_case(
  "near_ties", "Times that differ only by rounding (0.1 + 0.2 and 0.3) are one time, across groups.",
  time = list(c(0.1 + 0.2, 1, 2, 3 * (1 + 1e-9), 5), c(0.3, 1 + 1e-10, 2.5, 3, 6)),
  event = list(c(1, 1, 0, 1, 1), c(1, 1, 1, 1, 0)),
  status = STATUS_RAN)

survival_case(
  "unbalanced", "Unbalanced groups: 4 and 25 subjects; one group ends early.",
  time = list(c(1, 2, 3, 4), round(rweibull(25, shape = 1.5, scale = 15), 1)),
  event = list(c(1, 1, 1, 1), rbinom(25, 1, 0.7)),
  status = STATUS_RAN)

survival_case(
  "large", "Two groups of 200, times rounded to whole days: many ties, about 30% censored.",
  time = list(round(rweibull(200, shape = 1.3, scale = 40)),
              round(rweibull(200, shape = 1.3, scale = 50))),
  event = list(rbinom(200, 1, 0.7), rbinom(200, 1, 0.7)),
  status = STATUS_RAN)

survival_case(
  "three_groups", "Three ordered groups (e.g. doses) with a trend.",
  time = list(round(rexp(12, 1 / 25), 1), round(rexp(12, 1 / 15), 1),
              round(rexp(12, 1 / 8), 1)),
  event = list(rbinom(12, 1, 0.8), rbinom(12, 1, 0.8), rbinom(12, 1, 0.8)),
  status = STATUS_RAN)

survival_case(
  "four_groups_ties", "Four unbalanced groups with tied times and one all-censored group.",
  time = list(c(2, 4, 4, 6, 8, 8, 10), c(3, 4, 6, 6, 9),
              c(1, 2, 2, 4, 5, 6, 6, 7, 8), c(5, 7, 9, 11)),
  event = list(c(1, 1, 0, 1, 1, 1, 0), c(1, 1, 1, 0, 1),
               c(1, 1, 1, 1, 0, 1, 1, 1, 1), c(0, 0, 0, 0)),
  status = STATUS_RAN)

survival_case(
  "group_before_events", "A group censored before the first event has expected 0 and is left out of the df (m - 1 = 1).",
  time = list(c(0.5, 0.8), c(2, 3, 5, 7), c(1, 4, 6, 8)),
  event = list(c(0, 0), c(1, 1, 0, 1), c(1, 1, 1, 0)),
  status = STATUS_RAN)

survival_case(
  "three_groups_no_trend", "Three groups that differ without a trend (middle group worst).",
  time = list(c(10, 12, 14, 16, 18, 20, 22, 24), c(2, 3, 4, 5, 6, 7, 8, 9),
              c(11, 13, 15, 17, 19, 21, 23, 25)),
  event = list(c(1, 1, 1, 0, 1, 1, 1, 0), c(1, 1, 1, 1, 1, 0, 1, 1),
               c(1, 1, 0, 1, 1, 1, 0, 1)),
  status = STATUS_RAN)

survival_case(
  "pair_without_test", "Three groups where two have no events: that pair has no test and is left out of the Holm and Bonferroni counts.",
  time = list(c(2, 4, 6, 8), c(3, 5, 7), c(4, 6, 9)),
  event = list(c(1, 1, 1, 0), c(0, 0, 0), c(0, 0, 0)),
  status = STATUS_RAN)
