# The four normality tests of step 8.3 (scripts/normality.R has the definitions and
# their references): Shapiro-Wilk, D'Agostino-Pearson omnibus, Anderson-Darling and
# Kolmogorov-Smirnov with the Lilliefors P value. Used by scripts/normality.R and, on the
# residuals of a curve fit, by scripts/weighted_fit.R.
#
# Needs fBasics and nortest, and near() from R/fixture.R.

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

