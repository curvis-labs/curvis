# Normality tests of one column (or replicate group): Shapiro-Wilk, D'Agostino-Pearson
# omnibus, Anderson-Darling and Kolmogorov-Smirnov with the Lilliefors P value; and the
# points and line of a normal QQ plot.
#
# Curvis: curvis.analysis.compare.normality (tests) and curvis.charts.qq (QQ plot).
#
# Definitions (step 8.3; decisions confirmed by the project owner, Dec 11, 2026: all
# four tests are offered, D'Agostino-Pearson starts at 20 values as in fBasics, and the
# QQ plot is drawn as in GraphPad Prism, below):
# - The values of one column; missing values (NaN) are left out and n counts the rest.
#   Excluded values are missing (step 8.1), so the missing-value cases cover them.
# - Each test has a status: 0 = ran, 1 = too few values, 2 = too many values,
#   3 = all values are the same. A test that did not run has NaN for its numbers, and
#   Curvis shows a message instead ("Shapiro-Wilk needs at least 3 values; this column
#   has 2."). The minimum n is the R function's own:
#     Shapiro-Wilk 3 (and at most 5000), D'Agostino-Pearson DAGO_MIN_N (below),
#     Anderson-Darling 8, Kolmogorov-Smirnov (Lilliefors) 5.
#   "All the same" means every value is equal (range 0); then no test is defined
#   (SD = 0): a test has status 1 when n is below its minimum, otherwise 3.
#
# Shapiro-Wilk: stats::shapiro.test (Royston's algorithm AS R94, R's C code swilk.c).
#   shapiro.test also refuses data whose range is below 1e-10 (an absolute number, so it
#   would refuse, say, concentrations in mol/L that differ by 1e-11). W and P do not
#   depend on the scale or location of the data, so Curvis runs the test on such data,
#   and the reference is shapiro.test((x - mean(x)) / sd(x)) (case small_scale).
#
# D'Agostino-Pearson omnibus K2 (D'Agostino, Belanger and D'Agostino 1990): the
#   skewness z (D'Agostino 1970) and the kurtosis z (Anscombe and Glynn 1983) from the
#   moment estimates b1 = m3 / m2^1.5 and b2 = m4 / m2^2 (divisor n), K2 = z_skew^2 +
#   z_kurt^2, P = P(chi-square with 2 df > K2). Reference: fBasics::dagoTest. Two
#   details, computed here by the formulas and checked against fBasics where it agrees:
#   * P is the upper tail, pchisq(K2, 2, lower.tail = FALSE) (= exp(-K2 / 2)).
#     fBasics computes 1 - pchisq(K2, 2), which loses all precision below about 1e-16
#     (it gives 0) and is only good to about 1e-16 / P relative before that, so its P
#     is compared with an absolute tolerance of 1e-14.
#   * The cube root in the kurtosis z is sign-preserving, as in fBasics from 4052.98
#     (2023) and in SciPy; before that, fBasics gave NaN when the base is negative (very
#     flat data, e.g. two values only, from about 36 values; case two_values).
#   The skewness and kurtosis z are in the fixture as checks, but Curvis shows only K2
#   and P: on very flat data the sign-preserving root makes the kurtosis z large and
#   positive, which would read as heavy tails (approved by the project owner, Dec 11,
#   2026).
#   DAGO_MIN_N = 20: fBasics refuses fewer than 20 values (the kurtosis approximation is
#   recommended from 20); GraphPad Prism computes the test from 8, which Curvis does
#   not follow.
#
# Anderson-Darling: nortest::ad.test. A from the values standardized with the mean and
#   the sample SD (n - 1); P from Stephens' modified statistic A* = A (1 + 0.75 / n +
#   2.25 / n^2) and his piecewise formulas (P = 3.7e-24 from A* = 10).
#
# Kolmogorov-Smirnov with the Lilliefors P value: nortest::lillie.test. D = the largest
#   distance between the empirical CDF and the normal CDF with the mean and sample SD;
#   P from Dallal and Wilkinson's approximation (n above 100 scaled to n = 100), and
#   above 0.1 from Stephens' modified statistic and nortest's polynomials (1 when it is
#   at most 0.302).
#
# QQ plot: stats::qqnorm and stats::qqline. For the n values sorted in increasing order,
#   the normal quantiles z = qnorm(ppoints(n)) (plotting positions (i - a) / (n + 1 - 2a),
#   a = 3/8 for n <= 10, otherwise 1/2), and the value a normal distribution with the
#   data's mean and sample SD predicts there, mean + SD z. Tied values each get their own
#   position, in sorted order. The reference line of qqline: through the first and third
#   quartiles (quantile type 7) against qnorm(0.25) and qnorm(0.75); its slope and
#   intercept on axes (normal quantile, value). Curvis draws the QQ plot as Prism does:
#   the sorted values on X, the predicted values on Y and the line of identity; the
#   quantiles and qqline's line are in the fixture as well, as a check on the rest.

DAGO_MIN_N <- 20L

# The sign-preserving cube root (header) is needed in fBasics for the comparison in
# case two_values. Checked in the code rather than by version: Debian's fBasics
# 4032.96 carries the fix as a patch.
if (!any(grepl("sign(pos0)", deparse(body(fBasics:::.kurtosis.test)), fixed = TRUE))) {
  stop("normality.R needs fBasics >= 4052.98 (sign-preserving cube root in dagoTest)")
}

STATUS_RAN <- 0L
STATUS_TOO_FEW <- 1L
STATUS_TOO_MANY <- 2L
STATUS_CONSTANT <- 3L

status_for <- function(x, min_n, max_n = Inf) {
  n <- length(x)
  if (n < min_n) return(STATUS_TOO_FEW)
  if (n > max_n) return(STATUS_TOO_MANY)
  if (max(x) == min(x)) return(STATUS_CONSTANT)
  STATUS_RAN
}

shapiro_wilk <- function(x) {
  status <- status_for(x, 3L, 5000L)
  if (status != STATUS_RAN) return(list(status = status, w = NaN, p = NaN))
  # shapiro.test's absolute range check (header): run it on standardized values.
  y <- if (diff(range(x)) < 1e-10) (x - mean(x)) / sd(x) else x
  st <- shapiro.test(y)
  list(status = status, w = unname(st$statistic), p = st$p.value)
}

dagostino_pearson <- function(x) {
  none <- list(status = NaN, skew_z = NaN, kurt_z = NaN, k2 = NaN, p = NaN)
  status <- status_for(x, DAGO_MIN_N)
  if (status != STATUS_RAN) return(modifyList(none, list(status = status)))
  n <- length(x)
  d <- x - mean(x)
  m2 <- mean(d^2)
  b1 <- mean(d^3) / m2^1.5
  b2 <- mean(d^4) / m2^2
  # Skewness (D'Agostino 1970).
  y <- b1 * sqrt((n + 1) * (n + 3) / (6 * (n - 2)))
  beta2 <- 3 * (n^2 + 27 * n - 70) * (n + 1) * (n + 3) / ((n - 2) * (n + 5) * (n + 7) * (n + 9))
  w2 <- sqrt(2 * (beta2 - 1)) - 1
  delta <- 1 / sqrt(log(sqrt(w2)))
  alpha <- sqrt(2 / (w2 - 1))
  skew_z <- delta * log(y / alpha + sqrt((y / alpha)^2 + 1))
  # Kurtosis (Anscombe and Glynn 1983).
  mean_b2 <- 3 * (n - 1) / (n + 1)
  var_b2 <- 24 * n * (n - 2) * (n - 3) / ((n + 1)^2 * (n + 3) * (n + 5))
  u <- (b2 - mean_b2) / sqrt(var_b2)
  beta1 <- 6 * (n^2 - 5 * n + 2) / ((n + 7) * (n + 9)) *
    sqrt(6 * (n + 3) * (n + 5) / (n * (n - 2) * (n - 3)))
  a <- 6 + 8 / beta1 * (2 / beta1 + sqrt(1 + 4 / beta1^2))
  base <- (1 - 2 / a) / (1 + u * sqrt(2 / (a - 4)))
  kurt_z <- (1 - 2 / (9 * a) - sign(base) * abs(base)^(1 / 3)) / sqrt(2 / (9 * a))
  k2 <- skew_z^2 + kurt_z^2
  out <- list(status = status, skew_z = skew_z, kurt_z = kurt_z, k2 = k2,
              p = pchisq(k2, 2, lower.tail = FALSE), base = base)
  stopifnot(near(out$p, exp(-k2 / 2), tolerance = 1e-13))

  # fBasics (header). Its functions are internal; dagoTest's result holds the
  # statistic and the three P values (omnibus, skewness, kurtosis).
  skew_fb <- fBasics:::.skewness.test(x)
  stopifnot(near(unname(skew_fb$statistic), skew_z, tolerance = 1e-12))
  if (n >= 20L) {
    fb <- fBasics:::.omnibus.test(x)
    kurt_fb <- fBasics:::.kurtosis.test(x)
    stopifnot(near(unname(fb$statistic), k2, tolerance = 1e-12),
              near(unname(kurt_fb$statistic), kurt_z, tolerance = 1e-12),
              abs(fb$p.value - out$p) <= 1e-14)
  }
  out
}

anderson_darling <- function(x) {
  status <- status_for(x, 8L)
  if (status != STATUS_RAN) return(list(status = status, a = NaN, p = NaN))
  ad <- nortest::ad.test(x)
  list(status = status, a = unname(ad$statistic), p = ad$p.value)
}

lilliefors <- function(x) {
  status <- status_for(x, 5L)
  if (status != STATUS_RAN) return(list(status = status, d = NaN, p = NaN))
  ks <- nortest::lillie.test(x)
  list(status = status, d = unname(ks$statistic), p = ks$p.value)
}

# Which branch of each P value formula a case used, to check that the cases cover them:
# the number of the interval, compared as a number (not cut()'s label text).
# Anderson-Darling: 0-4 for A* below 0.2, 0.34, 0.6, 10, and from 10 (nortest's "<").
ad_branch <- function(x, n) {
  if (length(x) < 8L || max(x) == min(x)) return(NA_character_)
  a <- unname(nortest::ad.test(x)$statistic) * (1 + 0.75 / n + 2.25 / n^2)
  as.character(findInterval(a, c(0.2, 0.34, 0.6, 10)))
}

# Lilliefors: "small" (n <= 100) or "large", then "dw" for Dallal and Wilkinson's P, or
# 0-4 for Stephens' KK at most 0.302, 0.5, 0.9, 1.31, and above 1.31 (nortest's "<=").
ks_branch <- function(x, n) {
  if (length(x) < 5L || max(x) == min(x)) return(NA_character_)
  k <- unname(nortest::lillie.test(x)$statistic)
  kd <- if (n <= 100) k else k * (n / 100)^0.49
  nd <- min(n, 100)
  p <- exp(-7.01256 * kd^2 * (nd + 2.78019) + 2.99587 * kd * sqrt(nd + 2.78019) -
             0.122119 + 0.974598 / sqrt(nd) + 1.67997 / nd)
  size <- if (n <= 100) "small" else "large"
  if (p <= 0.1) return(paste(size, "dw"))
  kk <- (sqrt(n) - 0.01 + 0.85 / sqrt(n)) * k
  paste(size, findInterval(kk, c(0.302, 0.5, 0.9, 1.31), left.open = TRUE))
}

.branches <- new.env()
.branches$ad <- character()
.branches$ks <- character()

# negative_base: the case must take the kurtosis cube root of a negative number.
normality_fixture <- function(case, description, x, negative_base = FALSE) {
  x <- as.double(x)
  values <- x[!is.na(x)]
  n <- length(values)
  sw <- shapiro_wilk(values)
  dp <- dagostino_pearson(values)
  if (negative_base) stopifnot(dp$status == STATUS_RAN, dp$base < 0)
  ad <- anderson_darling(values)
  ks <- lilliefors(values)
  .branches$ad <- c(.branches$ad, ad_branch(values, n))
  .branches$ks <- c(.branches$ks, ks_branch(values, n))
  write_fixture(
    analysis = "normality",
    case = case,
    description = description,
    inputs = list(values = x),
    expected = list(
      n = scalar(n),
      sw_status = scalar(sw$status), sw_w = scalar(sw$w), sw_p = scalar(sw$p),
      dp_status = scalar(as.integer(dp$status)), dp_skew_z = scalar(dp$skew_z),
      dp_kurt_z = scalar(dp$kurt_z), dp_k2 = scalar(dp$k2), dp_p = scalar(dp$p),
      ad_status = scalar(ad$status), ad_a = scalar(ad$a), ad_p = scalar(ad$p),
      ks_status = scalar(ks$status), ks_d = scalar(ks$d), ks_p = scalar(ks$p)
    ),
    kinds = c(n = "exact",
              sw_status = "exact", sw_w = "statistic", sw_p = "p_value",
              dp_status = "exact", dp_skew_z = "statistic", dp_kurt_z = "statistic",
              dp_k2 = "statistic", dp_p = "p_value",
              ad_status = "exact", ad_a = "statistic", ad_p = "p_value",
              ks_status = "exact", ks_d = "statistic", ks_p = "p_value"),
    packages = c("stats", "fBasics", "nortest")
  )
}

qq_fixture <- function(case, description, x) {
  x <- as.double(x)
  values <- x[!is.na(x)]
  n <- length(values)
  sorted <- sort(values)
  z <- if (n > 0L) qnorm(ppoints(n)) else numeric()
  if (n > 0L) {
    q <- qqnorm(values, plot.it = FALSE)
    # qqnorm returns the points in the data's order; sorted, they are (z, sorted).
    stopifnot(identical(sort(q$y), sorted), near(sort(q$x), z, tolerance = 1e-15))
  }
  sd_x <- if (n >= 2L) sd(values) else NaN
  predicted <- mean(values) + sd_x * z
  slope <- intercept <- NaN
  if (n >= 1L) {
    # qqline's own computation (stats:::qqline draws it; the numbers are repeated here).
    yq <- quantile(values, c(0.25, 0.75), names = FALSE, type = 7)
    xq <- qnorm(c(0.25, 0.75))
    slope <- diff(yq) / diff(xq)
    intercept <- yq[1L] - slope * xq[1L]
  }
  write_fixture(
    analysis = "qq_plot",
    case = case,
    description = description,
    inputs = list(values = x),
    expected = list(
      n = scalar(n), sorted = sorted, quantile = z, predicted = predicted,
      line_slope = scalar(slope), line_intercept = scalar(intercept)
    ),
    kinds = c(n = "exact", sorted = "exact", quantile = "statistic",
              predicted = "statistic", line_slope = "statistic",
              line_intercept = "statistic"),
    packages = "stats"
  )
}

both <- function(case, description, x, negative_base = FALSE) {
  normality_fixture(case, description, x, negative_base)
  qq_fixture(case, description, x)
}

# --- Cases -------------------------------------------------------------------------
# Random cases rely on generate_all.R, which sets the same seed before every script.

both("basic", "30 values from a normal distribution.", rnorm(30, 10, 2))

both("skewed", "40 values from a log-normal distribution: small P values.",
     rlnorm(40, 0, 1))

both("heavy_tails", "60 values from a t distribution with 3 df.", rt(60, 3))

both("uniform", "25 values from a uniform distribution: flat (low kurtosis).",
     runif(25, 0, 10))

# Half and half between two values: the base of the cube root turns negative from about
# n = 36; near n = 34-36 it passes through 0 and the kurtosis z is huge, so n = 50.
both("two_values", "50 values, half 0 and half 1: the kurtosis cube root of a negative number.",
     rep(c(0, 1), 25), negative_base = TRUE)

both("ties", "50 normal values rounded to whole numbers: many ties.",
     round(rnorm(50, 20, 3)))

both("missing", "Missing values are left out (26 values, 24 present).",
     c(rnorm(10, 5, 1), NaN, rnorm(10, 5, 1), NaN, rnorm(4, 5, 1)))

both("outlier", "29 normal values and one far outlier: P values far below 1e-10.",
     c(rnorm(29, 0, 1), 40))

both("far_outliers", "95 normal values and 5 at 1000: Anderson-Darling's P = 3.7e-24 branch.",
     c(rnorm(95, 0, 1), rep(1000, 5)))

both("constant", "Every value the same: no test.", rep(3.7, 12))

both("constant_missing", "The same value with missing values between: no test.",
     c(2, NaN, 2, 2, NaN, 2, 2, 2, 2, 2))

both("small_scale", "Values around 1e-9 that differ by about 1e-12 (shapiro.test refuses them).",
     1e-9 + rnorm(15, 0, 1e-12))

both("large_offset", "Spread of 1 on an offset of 1e6.", 1e6 + rnorm(30, 0, 1))

both("empty", "No values: no test and no QQ points.", c(NaN, NaN))
both("n_one", "One value: no test.", 4.2)
both("n_two", "Two values: no test.", c(4.2, 5.9))
both("n_three", "Three values: Shapiro-Wilk only, with its exact P value.", c(4.2, 5.9, 4.8))
both("n_three_close", "Three values, two nearly equal: Shapiro-Wilk W near its minimum 0.75.",
     c(1, 1.0001, 3))
both("n_four", "Four values: Shapiro-Wilk only.", c(4.2, 5.9, 4.8, 7.7))
both("n_five", "Five values: Shapiro-Wilk and Kolmogorov-Smirnov.", c(4.2, 5.9, 4.8, 7.7, 5.1))
both("n_seven", "Seven values: one short of Anderson-Darling.", rnorm(7, 50, 5))
both("n_eight", "Eight values: Anderson-Darling starts.", rnorm(8, 50, 5))
both("n_eleven", "Eleven values: the last size with Royston's small-sample P formula.",
     rnorm(11, 50, 5))
both("n_twelve", "Twelve values: the first size with Royston's large-sample P formula.",
     rnorm(12, 50, 5))
both("n_nineteen", "19 values: one short of D'Agostino-Pearson (fBasics).", rgamma(19, 2, 1))
both("n_twenty", "20 values: D'Agostino-Pearson starts (fBasics).", rgamma(20, 2, 1))

both("n_150", "150 values: Lilliefors above 100 values (scaled to 100).", rnorm(150, 0, 1))
both("n_150_skewed", "150 skewed values: Lilliefors' Dallal-Wilkinson P above 100 values.",
     rexp(150))
both("near_normal", "Normal quantiles themselves: every P value close to 1.",
     qnorm(ppoints(40), 100, 15))
both("mild_skew", "60 mildly skewed values.", rgamma(60, 8, 1))
both("moderate_skew", "35 moderately skewed values.", rgamma(35, 3, 1))

both("n_5000", "5000 values: the largest Shapiro-Wilk accepts.", rnorm(5000, 0, 1))
both("n_5001", "5001 values: too many for Shapiro-Wilk; the other tests run.",
     rnorm(5001, 0, 1))

# Every branch of the Anderson-Darling and Lilliefors P value formulas must be used.
# (Lilliefors above 1.31 is never reached: there the Dallal-Wilkinson P is below 0.1.)
ad_needed <- as.character(0:4)
ks_needed <- c("small dw", "small 0", "small 1", "small 2", "large dw")
ad_seen <- unique(na.omit(.branches$ad))
ks_seen <- unique(na.omit(.branches$ks))
cat("  normality: Anderson-Darling P branches", paste(sort(ad_seen), collapse = " "), "\n")
cat("  normality: Lilliefors P branches", paste(sort(ks_seen), collapse = " "), "\n")
missing_branches <- c(setdiff(ad_needed, ad_seen), setdiff(ks_needed, ks_seen))
if (length(missing_branches) > 0L) {
  stop("no case for the P value branches ", paste(missing_branches, collapse = ", "))
}
