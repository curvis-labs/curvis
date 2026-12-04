# Error bars on graphs: for each group of values, where each type of error bar is
# centred and where its two ends are.
#
# Curvis: curvis.charts.data.compute, which turns a graph's series into the bars and
# points it draws (CategoryData for bar-family graphs, XYSeriesData for XY graphs).
#
# Two ways of grouping the values, as the graphs do:
# - "pooled" (bar, horizontal bar, column scatter and grouped graphs): every value of a
#   series, over all of its replicate columns, is one group (one bar).
# - "rows" (XY graphs with replicates): each row of the replicate columns is one group
#   (one point).
#
# Definitions:
# - Missing values (NaN) are left out; n counts the rest. Every case here is finite.
# - mean: base::mean. median: stats::median.
# - SD: mean -/+ stats::sd (n - 1 in the denominator). SEM: mean -/+ SD / sqrt(n).
# - 95% CI: mean -/+ qt(0.975, n - 1) * SEM, as stats::t.test (checked against it where
#   t.test accepts the data; SD = 0 gives [mean, mean]).
# - Range: from min to max, around the mean.
# - Interquartile range: from Q1 to Q3, around the median; quartiles by
#   stats::quantile(type = 6), as box plots (box_stats.R) and GraphPad Prism.
# - SD, SEM and 95% CI need n >= 2: below that both ends are NaN (no error bar).
#   Range and IQR need n >= 1: with one value both ends are that value.
#   n = 0: every output is NaN.
#
# The ends are the full interval, both ways. Which part a graph draws (both, above,
# below, or away from zero on bars) is drawing, not statistics, and is tested in
# tests/unit.

ci95 <- function(x, m, sem) {
  n <- length(x)
  if (n < 2L || !is.finite(sem)) return(c(NaN, NaN))
  if (sem == 0) return(c(m, m))
  formula <- m + c(-1, 1) * qt(0.975, df = n - 1) * sem
  if (sqrt(var(x) / n) < 10 * .Machine$double.eps * abs(m)) return(formula)
  tested <- as.numeric(t.test(x, conf.level = 0.95)$conf.int)
  stopifnot(isTRUE(all.equal(tested, formula, tolerance = 1e-13)))
  tested
}

error_bar_row <- function(values) {
  x <- values[!is.na(values)]
  n <- length(x)
  if (n == 0L) {
    nan <- c(NaN, NaN)
    return(list(n = 0L, mean = NaN, median = NaN, sd = nan, sem = nan, ci = nan,
                range = nan, iqr = nan))
  }
  m <- mean(x)
  s <- if (n >= 2L) sd(x) else NaN
  sem <- s / sqrt(n)
  q <- unname(quantile(x, probs = c(0.25, 0.5, 0.75), type = 6, names = FALSE))
  stopifnot(q[2] == median(x))
  list(
    n = n, mean = m, median = q[2],
    sd = m + c(-1, 1) * s,
    sem = m + c(-1, 1) * sem,
    ci = ci95(x, m, sem),
    range = c(min(x), max(x)),
    iqr = c(q[1], q[3])
  )
}

# columns: list of the replicate columns (equal lengths). mode: "pooled" or "rows".
error_bars_fixture <- function(case, description, columns, mode) {
  columns <- lapply(columns, as.double)
  stopifnot(length(columns) > 0L, all(lengths(columns) == length(columns[[1]])))
  groups <- if (mode == "pooled") {
    list(unlist(columns))
  } else {
    lapply(seq_along(columns[[1]]), function(i) vapply(columns, `[`, numeric(1), i))
  }
  stats <- lapply(groups, error_bar_row)
  one <- function(name) vapply(stats, function(s) as.double(s[[name]]), numeric(1))
  end <- function(name, k) vapply(stats, function(s) as.double(s[[name]][k]), numeric(1))
  write_fixture(
    analysis = "error_bars",
    case = case,
    description = description,
    inputs = list(mode = mode, replicates = columns),
    expected = list(
      n = as.integer(one("n")),
      mean = one("mean"),
      median = one("median"),
      sd_low = end("sd", 1), sd_high = end("sd", 2),
      sem_low = end("sem", 1), sem_high = end("sem", 2),
      ci_low = end("ci", 1), ci_high = end("ci", 2),
      range_low = end("range", 1), range_high = end("range", 2),
      iqr_low = end("iqr", 1), iqr_high = end("iqr", 2)
    ),
    kinds = c(n = "exact", mean = "statistic", median = "statistic",
              sd_low = "statistic", sd_high = "statistic",
              sem_low = "statistic", sem_high = "statistic",
              ci_low = "ci", ci_high = "ci",
              range_low = "exact", range_high = "exact",
              iqr_low = "statistic", iqr_high = "statistic"),
    packages = "stats"
  )
}

# Splits a vector of rows x width values into `width` replicate columns.
as_columns <- function(values, width) {
  m <- matrix(values, ncol = width, byrow = TRUE)
  lapply(seq_len(width), function(j) m[, j])
}

# --- Pooled (bar-family graphs): one bar per fixture ----------------------------------

error_bars_fixture(
  "pooled_basic", "Three replicate columns of 8 normal values, pooled into one bar.",
  as_columns(rnorm(24, 40, 6), 3), "pooled"
)

error_bars_fixture(
  "pooled_skewed", "Skewed values (gamma), where the median and mean differ.",
  list(rgamma(31, shape = 1.2, rate = 0.3)), "pooled"
)

error_bars_fixture(
  "pooled_n2", "Two values (n = 2).", list(c(3.5, 9.25)), "pooled"
)

error_bars_fixture(
  "pooled_n1", "One value: no SD, SEM or CI; range and IQR are that value.",
  list(c(NaN, 7.5, NaN)), "pooled"
)

error_bars_fixture(
  "pooled_empty", "No values: every output is NaN.", list(c(NaN, NaN)), "pooled"
)

error_bars_fixture(
  "pooled_ties", "Repeated values, with ties at the quartile positions.",
  list(c(1, 1, 1, 5, 5), c(2, 2, 3, 3, 3)), "pooled"
)

error_bars_fixture(
  "pooled_missing", "Unbalanced replicate columns with missing values (NaN).",
  local({
    x <- rnorm(36, -12, 3)
    x[sample(36, 11)] <- NaN
    as_columns(x, 4)
  }), "pooled"
)

error_bars_fixture(
  "pooled_constant", "Equal values: SD, SEM, CI, range and IQR are all the value.",
  list(rep(-2.75, 6)), "pooled"
)

error_bars_fixture(
  "pooled_large_offset", "Small spread on a large offset.",
  list(1e9 + c(0.1, 0.2, 0.3, 0.4, 0.5, 0.65)), "pooled"
)

# --- Rows (XY graphs with replicates): one point per row ------------------------------

error_bars_fixture(
  "rows_basic", "Twelve rows of three normal replicates with different means and SDs.",
  as_columns(rnorm(36, mean = rep(c(1, 5, 20, 80, 150, 160, 155, 100, 60, 30, 10, -4),
                                  each = 3),
                   sd = rep(c(0.2, 1, 3, 9, 12, 10, 14, 8, 5, 3, 2, 1), each = 3)), 3),
  "rows"
)

error_bars_fixture(
  "rows_n_small", "n = 0, 1, 2, 3 and 4 in rows of four replicate columns.",
  as_columns(c(NaN, NaN, NaN, NaN,
               4.2, NaN, NaN, NaN,
               5, NaN, 7, NaN,
               -1, 3, 8, NaN,
               1, 2, 4, 8), 4),
  "rows"
)

error_bars_fixture(
  "rows_ties", "Repeated values within rows.",
  as_columns(c(2, 2, 3, 3, 3,
               1, 1, 1, 5, 5,
               4, 4, 4, 4, 4,
               0.1, 0.1, 0.2, 0.2, 0.3), 5),
  "rows"
)

error_bars_fixture(
  "rows_unbalanced", "Six replicates with missing values, so n differs per row.",
  local({
    x <- rnorm(60, 10, 2)
    x[sample(60, 22)] <- NaN
    as_columns(x, 6)
  }), "rows"
)

error_bars_fixture(
  "rows_constant", "Equal values in each row.",
  as_columns(rep(c(0, 3.3, -7.77, 1e6), each = 3), 3), "rows"
)
