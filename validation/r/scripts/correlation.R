# Correlation of two variables (Pearson r and Spearman rs), and the correlation matrix
# of three or more.
#
# Curvis: curvis.analysis.compare.correlation.
#
# Definitions (step 8.4; decisions confirmed by the project owner, Dec 11, 2026: the
# Spearman P value as in stats::cor.test, the Spearman CI with Fieller's variance from
# 11 pairs, pairwise deletion in a matrix with listwise as an option, and no heat map
# until heat maps are on the roadmap):
# - Two variables x and y, paired by row. A row where either value is missing (NaN) is
#   left out; n counts the complete pairs. Excluded values are missing (step 8.1), so
#   the missing-value cases cover them. P values are two-sided (Curvis offers no
#   one-sided tests).
# - Each method has a status: 0 = ran, 1 = too few pairs (fewer than 3),
#   3 = all x or all y the same (on the complete pairs; r is undefined). A method that
#   did not run has NaN for its numbers, and Curvis shows a message instead
#   ("Correlation needs at least 3 pairs; these columns have 2."). (Status 2 is not
#   used, so the codes mean the same as in normality.R.)
#
# Pearson: stats::cor.test(method = "pearson").
#   r = cor(x, y); R2 = r^2; t = sqrt(n - 2) r / sqrt(1 - r^2) with n - 2 df,
#   P = 2 min(P(T <= t), P(T >= t)). 95% CI by Fisher's z, from 4 pairs (as cor.test):
#   tanh(atanh(r) -/+ qnorm(0.975) / sqrt(n - 3)). With |r| = 1, t is infinite, P = 0 and
#   the CI is [r, r] (case perfect_linear: data for which R's arithmetic gives r = 1
#   exactly; Curvis must get exactly 1 there too).
#
# Spearman: stats::cor.test(method = "spearman"), defaults (exact = NULL,
#   continuity = FALSE). rs = cor(rank(x), rank(y)), ties get midranks.
#   S = (n^3 - n) (1 - rs) / 6. The P value:
#   * no ties, n <= 9: exact, by enumerating the n! permutations (R's prho.c, AS 89);
#   * no ties, 10 <= n <= 1290: AS 89's Edgeworth series approximation;
#   * ties in x or y, or n > 1290: the t approximation, t = rs / sqrt((1 - rs^2) / (n - 2))
#     with n - 2 df.
#   Two-sided as in cor.test: from the tail of S that the data are in, doubled, at most 1.
#   p_method in the fixture: 0 exact, 1 Edgeworth, 2 t; the result states which
#   ("exact", "approximate"). GraphPad Prism instead computes an exact P value up to 17
#   pairs, also with ties, and the t approximation from 18 pairs; so the two agree up to
#   9 pairs without ties and from 18 pairs or with ties above 17 pairs, and differ a
#   little in between. AS 89's Edgeworth series is coarse in the far tails and gives
#   P = 0 exactly in three cases: rs = -1 and rs = 1 with 12 pairs (cases
#   perfect_negative_ranks and monotone_curve; the exact P is 2 / 12! = 4.2e-9), and
#   case strong (50 pairs, where Pearson's P is about 1e-27). The validation harness
#   must compare these with 0 exactly, not with a relative tolerance. With the exact
#   P display setting Curvis shows "P = 0" there, as R does (confirmed by the project
#   owner, Dec 11, 2026).
#   95% CI: Fisher's z with Fieller, Hartley and
#   Pearson's (1957) variance 1.06 / (n - 3), as in Zar's Biostatistical Analysis:
#   tanh(atanh(rs) -/+ qnorm(0.975) sqrt(1.06 / (n - 3))). Prism cites Zar, who uses it
#   only for n > 10, and gives no CI for fewer pairs; Curvis does the same (NaN below
#   11 pairs). DescTools::SpearmanRho(conf.level = 0.95) computes the same interval
#   with variance 1 / (n - 3); the script checks its rs and its interval against the
#   formula with variance 1, then uses 1.06. With |rs| = 1 the CI is [rs, rs].
#
# Matrix (three or more variables): every pair (i, j), i < j, in column order, each as
#   above. Missing values: pairwise uses the
#   rows where both values of the pair are present, so n can differ between pairs;
#   listwise first leaves out every row with any missing value. The script checks the
#   pairwise r against cor(use = "pairwise.complete.obs") and the listwise r against
#   cor(use = "complete.obs"). P values are not adjusted for multiple comparisons (as in
#   Prism).

MIN_PAIRS <- 3L
SPEARMAN_CI_MIN_N <- 11L
FIELLER_VARIANCE <- 1.06

STATUS_RAN <- 0L
STATUS_TOO_FEW <- 1L
STATUS_CONSTANT <- 3L

P_EXACT <- 0L
P_EDGEWORTH <- 1L
P_T <- 2L

Z975 <- qnorm(0.975)

status_for <- function(x, y) {
  if (length(x) < MIN_PAIRS) return(STATUS_TOO_FEW)
  if (max(x) == min(x) || max(y) == min(y)) return(STATUS_CONSTANT)
  STATUS_RAN
}

fisher_ci <- function(r, variance) {
  if (abs(r) == 1) return(c(r, r))
  tanh(atanh(r) + c(-1, 1) * Z975 * sqrt(variance))
}

pearson <- function(x, y) {
  none <- list(status = NaN, r = NaN, r2 = NaN, t = NaN, df = NaN, p = NaN,
               ci_lower = NaN, ci_upper = NaN)
  status <- status_for(x, y)
  if (status != STATUS_RAN) return(modifyList(none, list(status = status)))
  n <- length(x)
  ct <- suppressWarnings(cor.test(x, y, method = "pearson"))
  r <- unname(ct$estimate)
  stopifnot(identical(r, cor(x, y)), identical(unname(ct$parameter), n - 2L))
  ci <- c(NaN, NaN)
  if (n >= 4L) {
    ci <- fisher_ci(r, 1 / (n - 3))
    if (abs(r) < 1) stopifnot(near(as.vector(ct$conf.int), ci, tolerance = 1e-14))
  } else {
    stopifnot(is.null(ct$conf.int))
  }
  list(status = status, r = r, r2 = r^2, t = unname(ct$statistic), df = n - 2,
       p = ct$p.value, ci_lower = ci[1L], ci_upper = ci[2L])
}

spearman <- function(x, y) {
  none <- list(status = NaN, r = NaN, s = NaN, p = NaN, p_method = NaN,
               ci_lower = NaN, ci_upper = NaN)
  status <- status_for(x, y)
  if (status != STATUS_RAN) return(modifyList(none, list(status = status)))
  n <- length(x)
  ties <- anyDuplicated(x) > 0L || anyDuplicated(y) > 0L
  # cor.test warns that it cannot compute an exact P value with ties; that is expected.
  ct <- suppressWarnings(cor.test(x, y, method = "spearman"))
  r <- unname(ct$estimate)
  stopifnot(identical(r, cor(rank(x), rank(y))))
  p_method <- if (ties || n > 1290L) P_T else if (n <= 9L) P_EXACT else P_EDGEWORTH
  if (p_method == P_T && abs(r) < 1) {
    tt <- r / sqrt((1 - r^2) / (n - 2))
    p_t <- 2 * min(pt(tt, n - 2), pt(tt, n - 2, lower.tail = FALSE))
    stopifnot(near(ct$p.value, p_t, tolerance = 1e-13))
  }
  ci <- c(NaN, NaN)
  if (n >= SPEARMAN_CI_MIN_N) {
    plain <- fisher_ci(r, 1 / (n - 3))
    dt <- DescTools::SpearmanRho(x, y, conf.level = 0.95)
    stopifnot(near(unname(dt["rho"]), r, tolerance = 1e-14),
              near(unname(dt[c("lwr.ci", "upr.ci")]), plain, tolerance = 1e-13))
    ci <- fisher_ci(r, FIELLER_VARIANCE / (n - 3))
  }
  list(status = status, r = r, s = unname(ct$statistic), p = ct$p.value,
       p_method = p_method, ci_lower = ci[1L], ci_upper = ci[2L])
}

# Which Spearman P branches the cases use, to check that every one is covered.
.methods <- new.env()
.methods$seen <- integer()

pair_expected <- function(x, y) {
  ok <- !is.na(x) & !is.na(y)
  px <- x[ok]
  py <- y[ok]
  pe <- pearson(px, py)
  sp <- spearman(px, py)
  .methods$seen <- c(.methods$seen, as.integer(sp$p_method))
  list(n = length(px), pearson = pe, spearman = sp)
}

pair_outputs <- function(e) {
  # Every output a double (NaN where a method did not run), so each field has one type.
  list(
    n = as.double(e$n),
    pearson_status = as.double(e$pearson$status), pearson_r = e$pearson$r,
    pearson_r2 = e$pearson$r2, pearson_t = e$pearson$t, pearson_df = as.double(e$pearson$df),
    pearson_p = e$pearson$p, pearson_ci_lower = e$pearson$ci_lower,
    pearson_ci_upper = e$pearson$ci_upper,
    spearman_status = as.double(e$spearman$status), spearman_r = e$spearman$r,
    spearman_s = e$spearman$s, spearman_p = e$spearman$p,
    spearman_p_method = as.double(e$spearman$p_method),
    spearman_ci_lower = e$spearman$ci_lower, spearman_ci_upper = e$spearman$ci_upper
  )
}

OUTPUT_KINDS <- c(
  n = "exact",
  pearson_status = "exact", pearson_r = "statistic", pearson_r2 = "statistic",
  pearson_t = "statistic", pearson_df = "exact", pearson_p = "p_value",
  pearson_ci_lower = "ci", pearson_ci_upper = "ci",
  spearman_status = "exact", spearman_r = "statistic", spearman_s = "statistic",
  spearman_p = "p_value", spearman_p_method = "exact",
  spearman_ci_lower = "ci", spearman_ci_upper = "ci"
)

PACKAGES <- c("stats", "DescTools")

# method: the Spearman P branch the case must use (NULL: no check).
# n: the number of complete pairs the case must have (NULL: no check).
correlation_fixture <- function(case, description, x, y, method = NULL, n = NULL) {
  x <- as.double(x)
  y <- as.double(y)
  stopifnot(length(x) == length(y))
  e <- pair_expected(x, y)
  if (!is.null(method)) stopifnot(identical(as.integer(e$spearman$p_method), method))
  if (!is.null(n)) stopifnot(e$n == n)
  out <- pair_outputs(e)
  expected <- lapply(out, scalar)
  write_fixture(
    analysis = "correlation", case = case, description = description,
    inputs = list(x = x, y = y), expected = expected, kinds = OUTPUT_KINDS,
    packages = PACKAGES
  )
}

# columns: a list of equal-length numeric vectors (three or more).
# n: the number of complete pairs of each pair (i, j), in the order of combn().
matrix_fixture <- function(case, description, columns, n, listwise = FALSE) {
  columns <- lapply(columns, as.double)
  k <- length(columns)
  stopifnot(k >= 3L, length(unique(lengths(columns))) == 1L)
  data <- do.call(cbind, columns)
  if (listwise) data <- data[stats::complete.cases(data), , drop = FALSE]
  pairs <- utils::combn(k, 2L)
  rows <- lapply(seq_len(ncol(pairs)), function(m) {
    pair_outputs(pair_expected(data[, pairs[1L, m]], data[, pairs[2L, m]]))
  })
  expected <- c(
    list(pair_i = as.integer(pairs[1L, ] - 1L), pair_j = as.integer(pairs[2L, ] - 1L)),
    lapply(stats::setNames(names(rows[[1L]]), names(rows[[1L]])), function(name) {
      vapply(rows, function(row) as.double(row[[name]]), double(1))
    })
  )
  stopifnot(length(n) == ncol(pairs), expected$n == n)
  # The pairwise r against cor() over the whole matrix.
  use <- if (listwise) "complete.obs" else "pairwise.complete.obs"
  for (method in c("pearson", "spearman")) {
    m <- suppressWarnings(cor(do.call(cbind, columns), use = use, method = method))
    # Only the pairs that ran: cor() gives NA for a constant column and r = +-1 from
    # 2 rows, where the fixture has no r.
    ran <- expected[[paste0(method, "_status")]] == STATUS_RAN
    r <- expected[[paste0(method, "_r")]]
    stopifnot(near(m[t(pairs)][ran], r[ran], tolerance = 1e-13))
  }
  write_fixture(
    analysis = "correlation_matrix", case = case, description = description,
    inputs = list(columns = columns, listwise = scalar(listwise)), expected = expected,
    kinds = c(pair_i = "exact", pair_j = "exact", OUTPUT_KINDS), packages = PACKAGES
  )
}

# Correlated normal pairs with correlation rho.
correlated <- function(n, rho, mean_x = 0, mean_y = 0, sd_x = 1, sd_y = 1) {
  a <- rnorm(n)
  b <- rnorm(n)
  list(x = mean_x + sd_x * a, y = mean_y + sd_y * (rho * a + sqrt(1 - rho^2) * b))
}

# --- Two variables -----------------------------------------------------------------
# Random cases rely on generate_all.R, which sets the same seed before every script.

d <- correlated(20, 0.6, 10, 50, 2, 8)
correlation_fixture("basic", "20 correlated normal pairs (rho about 0.6).", d$x, d$y,
                    method = P_EDGEWORTH)

d <- correlated(15, -0.7)
correlation_fixture("negative", "15 pairs with a negative correlation.", d$x, d$y)

d <- correlated(30, 0)
correlation_fixture("independent", "30 independent pairs: P values far from 0.", d$x, d$y)

d <- correlated(50, 0.95)
correlation_fixture("strong",
                    "50 strongly correlated pairs: Pearson's P far below 1e-20; Spearman's (AS 89) is 0.",
                    d$x, d$y, method = P_EDGEWORTH)

correlation_fixture("n_two", "Two pairs: too few.", c(1.2, 3.4), c(2.2, 0.7))
correlation_fixture("n_three", "Three pairs: Pearson without a CI; Spearman exact.",
                    c(1.2, 3.4, 2.5), c(2.2, 4.7, 3.1), method = P_EXACT)
correlation_fixture("n_four", "Four pairs: Pearson's CI starts.",
                    c(1.2, 3.4, 2.5, 4.1), c(2.2, 4.7, 3.1, 3.0), method = P_EXACT)
d <- correlated(9, 0.5)
correlation_fixture("n_nine", "Nine pairs: the last exact Spearman P value.", d$x, d$y,
                    method = P_EXACT)
d <- correlated(10, 0.5)
correlation_fixture("n_ten", "Ten pairs: Spearman's Edgeworth P value starts; no Spearman CI.",
                    d$x, d$y, method = P_EDGEWORTH)
d <- correlated(11, 0.5)
correlation_fixture("n_eleven", "Eleven pairs: Spearman's CI starts.", d$x, d$y,
                    method = P_EDGEWORTH)
d <- correlated(17, 0.4)
correlation_fixture("n_seventeen", "17 pairs: Prism's last exact Spearman P value.", d$x, d$y,
                    method = P_EDGEWORTH)

d <- correlated(25, 0.5, 20, 20, 3, 3)
correlation_fixture("ties", "25 pairs rounded to whole numbers: Spearman's t approximation.",
                    round(d$x), round(d$y), method = P_T)
correlation_fixture("ties_small", "Eight pairs with ties: t approximation (Prism: exact).",
                    c(1, 2, 2, 3, 4, 5, 5, 6), c(1.5, 2.5, 1.0, 4.0, 3.5, 6.0, 5.0, 5.5),
                    method = P_T)
correlation_fixture("ties_one_side", "Ties in y only, 12 pairs.",
                    1:12, c(1, 1, 2, 3, 3, 3, 5, 4, 6, 6, 8, 7), method = P_T)

d <- correlated(24, 0.5)
x <- d$x
y <- d$y
x[c(3, 11)] <- NaN
y[c(7, 11, 20)] <- NaN
correlation_fixture("missing", "Missing values in x and y: 20 complete pairs of 24 rows.",
                    x, y, n = 20)

correlation_fixture("constant_x", "Every x the same: no r.", rep(2.5, 8), c(1, 3, 2, 5, 4, 6, 8, 7))
correlation_fixture("constant_y", "Every y the same: no r.", c(1, 3, 2, 5, 4, 6, 8, 7), rep(-1, 8))
correlation_fixture("constant_complete",
                    "x varies, but not on the complete pairs: no r.",
                    c(2, 2, 9, 2, 2, 2), c(1, 4, NaN, 2, 5, 3), n = 5)
correlation_fixture("empty", "No complete pair.", c(1, NaN, 3), c(NaN, 2, NaN), n = 0)

# Integer arithmetic throughout: sums of squares 17.5 and 70, products 35, so
# sqrt(17.5 * 70) = 35 and r is exactly 1.
stopifnot(cor(1:6, 2 * (1:6)) == 1, cor(rank(1:6), rank(2 * (1:6))) == 1)
correlation_fixture("perfect_linear", "y = 2x: r = 1 exactly, P = 0, CI [1, 1].",
                    1:6, 2 * (1:6), method = P_EXACT)
correlation_fixture("perfect_negative_ranks",
                    "Decreasing, not on a line: Spearman rs = -1, Pearson above -1.",
                    1:12, 100 / (1:12), method = P_EDGEWORTH)
correlation_fixture("monotone_curve", "y = x^3 for 12 values: rs = 1, Pearson r below 1.",
                    1:12, (1:12)^3, method = P_EDGEWORTH)

d <- correlated(19, 0)
correlation_fixture("outlier", "19 unrelated pairs and one far outlier: Pearson high, Spearman not.",
                    c(d$x, 25), c(d$y, 30))

d <- correlated(30, 0.6)
correlation_fixture("large_offset", "Spread of 1 on an offset of 1e6.", 1e6 + d$x, 1e6 + d$y)
correlation_fixture("small_scale", "Values around 1e-9 that differ by about 1e-12.",
                    1e-9 + 1e-12 * d$x, 1e-9 + 1e-12 * d$y)

d <- correlated(1290, 0.05)
correlation_fixture("n_1290", "1290 pairs: the last Edgeworth P value.", d$x, d$y,
                    method = P_EDGEWORTH)
d <- correlated(1291, 0.05)
correlation_fixture("n_1291", "1291 pairs: Spearman's t approximation without ties.", d$x, d$y,
                    method = P_T)

# --- Matrices ----------------------------------------------------------------------

m_a <- rnorm(20, 10, 2)
m_b <- m_a + rnorm(20, 0, 2)
m_c <- -0.5 * m_a + rnorm(20, 0, 3)
m_d <- rnorm(20, 0, 1)
matrix_fixture("basic", "Four variables, 20 rows, no missing values.",
               list(m_a, m_b, m_c, m_d), n = rep(20, 6))

matrix_fixture("three", "Three variables, 12 rows.",
               list(1:12, c(2, 1, 4, 3, 7, 5, 6, 10, 8, 12, 9, 11), rnorm(12)), n = rep(12, 3))

w_a <- m_a
w_b <- m_b
w_c <- m_c
w_d <- m_d
w_a[c(2, 9)] <- NaN
w_b[c(5)] <- NaN
w_c[c(9, 14, 17)] <- NaN
w_d[c(1, 20)] <- NaN
matrix_fixture("pairwise", "Missing values in every column: each pair its own n.",
               list(w_a, w_b, w_c, w_d), n = c(17, 16, 16, 16, 17, 15))
matrix_fixture("listwise", "The same data, listwise: 13 rows in every pair.",
               list(w_a, w_b, w_c, w_d), n = rep(13, 6), listwise = TRUE)

matrix_fixture("constant_column", "One constant column: no r in its pairs.",
               list(m_a, rep(4, 20), m_c), n = rep(20, 3))

lw <- list(c(1, 2, NaN, 4, 5, 6), c(NaN, 2, 3, 4, 5, 1), c(3, 1, 2, NaN, 6, NaN))
matrix_fixture("listwise_too_few", "Listwise leaves 2 rows: every pair too few.", lw,
               n = rep(2, 3), listwise = TRUE)
matrix_fixture("pairwise_small", "The same data pairwise: 4, 3 and 3 pairs.", lw,
               n = c(4, 3, 3))

# Every Spearman P branch must be used.
missing_methods <- setdiff(c(P_EXACT, P_EDGEWORTH, P_T), .methods$seen)
if (length(missing_methods) > 0L) {
  stop("no case for the Spearman P methods ", paste(missing_methods, collapse = ", "))
}
