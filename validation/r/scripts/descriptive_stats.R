# Descriptive statistics of replicate groups: for each row of a table of replicate
# columns, n, mean, SD, SEM, the 95% confidence interval of the mean, the coefficient
# of variation, the minimum, quartiles and maximum, the range and the interquartile
# range.
#
# Curvis: curvis.data.replicates.row_stats (n, mean, SD, SEM), mean_ci (95% CI) and
# row_quantiles (minimum, quartiles, maximum, range, IQR, CV).
#
# Definitions (the same as GraphPad Prism and R):
# - Missing values (NaN) are left out; n counts the rest. Infinite values are not missing.
# - mean: base::mean. NaN when n = 0.
# - SD: stats::sd, the sample standard deviation (n - 1 in the denominator). NaN when n < 2.
# - SEM: SD / sqrt(n). NaN when n < 2.
# - 95% CI of the mean: mean -/+ qt(0.975, n - 1) * SEM, taken from stats::t.test.
#   t.test refuses some inputs, and the expected value is then stated here:
#   - n < 2, or SD not finite (infinite values): NaN.
#   - SD = 0 (constant data): the CI is [mean, mean].
#   - SD > 0 but tiny next to the mean (t.test: "data are essentially constant", e.g.
#     1e15 + small spread): the same formula with stats::qt, which is what t.test
#     computes when it does accept the data.
# - Coefficient of variation: 100 * SD / mean, in percent, with the sign of the mean
#   (as GraphPad Prism). NaN when the SD is NaN or the mean is 0.
# - Minimum and maximum: base::min and base::max. NaN when n = 0.
# - Quartiles (Q1, median, Q3): stats::quantile with type = 6, the (n + 1)p definition
#   of GraphPad Prism, SPSS and Minitab, and of Curvis's box plots and IQR error bars
#   (box_stats.R, error_bars.R). The median is the same for every type and is checked
#   against stats::median. With n = 1 all three are the single value. NaN when n = 0.
# - Range: maximum - minimum. Interquartile range (IQR): Q3 - Q1, checked against
#   stats::IQR(type = 6). Both are 0 when n = 1.
# - Infinite values take part as in R: a quartile between -Inf and Inf is NaN, one
#   between a finite value and Inf is Inf, and so are the range and IQR.

describe_row <- function(row) {
  x <- row[!is.na(row)]  # drops NA and NaN, keeps -Inf and Inf
  n <- length(x)
  m <- if (n > 0L) mean(x) else NaN
  s <- if (n >= 2L) sd(x) else NaN
  sem <- s / sqrt(n)
  ci <- ci95_of_mean(x, m, sem)
  cv <- if (is.nan(s) || m == 0) NaN else 100 * s / m
  q <- quartiles(x)
  low <- if (n > 0L) min(x) else NaN
  high <- if (n > 0L) max(x) else NaN
  list(n = n, mean = m, sd = s, sem = sem, ci_lower = ci[1], ci_upper = ci[2], cv = cv,
       min = low, q1 = q[1], median = q[2], q3 = q[3], max = high,
       range = high - low, iqr = q[3] - q[1])
}

quartiles <- function(x) {
  if (length(x) == 0L) return(c(NaN, NaN, NaN))
  q <- unname(quantile(x, probs = c(0.25, 0.5, 0.75), type = 6, names = FALSE))
  if (all(is.finite(x))) {
    stopifnot(q[2] == median(x), near(q[3] - q[1], IQR(x, type = 6), tolerance = 0))
  }
  q
}

# The expected outputs and their tolerance classes, shared by the row and column cases.
expected_of <- function(stats) {
  column <- function(name) vapply(stats, function(s) as.double(s[[name]]), numeric(1))
  names <- c("mean", "sd", "sem", "ci_lower", "ci_upper", "cv",
             "min", "q1", "median", "q3", "max", "range", "iqr")
  c(list(n = as.integer(column("n"))), setNames(lapply(names, column), names))
}

EXPECTED_KINDS <- c(
  n = "exact", mean = "statistic", sd = "statistic", sem = "statistic",
  ci_lower = "ci", ci_upper = "ci", cv = "statistic",
  min = "exact", q1 = "statistic", median = "statistic", q3 = "statistic", max = "exact",
  range = "exact", iqr = "statistic"
)

ci95_of_mean <- function(x, m, sem) {
  n <- length(x)
  if (n < 2L || !is.finite(sem)) return(c(NaN, NaN))
  if (sem == 0) return(c(m, m))
  formula <- m + c(-1, 1) * qt(0.975, df = n - 1) * sem
  # t.test's own test for refusing the data (its error message is translated, so the
  # rule is repeated here instead of matching the message).
  if (sqrt(var(x) / n) < 10 * .Machine$double.eps * abs(m)) return(formula)
  tested <- as.numeric(t.test(x, conf.level = 0.95)$conf.int)
  # t.test and the formula differ at most by rounding (sqrt(var / n) vs sd / sqrt(n)).
  stopifnot(near(tested, formula, tolerance = 1e-13))
  tested
}

# rows: list of numeric vectors, one per table row, all as long as the number of
# replicate columns. Writes the replicate columns as inputs and the per-row statistics
# as expected outputs.
descriptive_fixture <- function(case, description, rows) {
  widths <- lengths(rows)
  stopifnot(length(rows) > 0L, all(widths == widths[1]))
  table <- do.call(rbind, rows)  # rows x replicates
  storage.mode(table) <- "double"
  stats <- lapply(rows, describe_row)
  write_fixture(
    analysis = "descriptive_stats",
    case = case,
    description = description,
    inputs = list(replicates = table),  # written as a list of replicate columns
    expected = expected_of(stats),
    kinds = EXPECTED_KINDS,
    packages = "stats"
  )
}

# Splits a vector into rows of `width` values.
as_rows <- function(values, width) {
  split(values, rep(seq_len(length(values) / width), each = width))
}

# --- Cases -------------------------------------------------------------------------

descriptive_fixture(
  "basic", "Ten rows of three normal replicates with different means and SDs.",
  as_rows(rnorm(30, mean = rep(c(1, 10, 100, -5, 0.01, 1e3, 2.5, 50, -0.3, 7), each = 3),
                sd = rep(c(0.1, 1, 15, 2, 0.002, 80, 0.5, 5, 0.05, 3), each = 3)), 3)
)

descriptive_fixture(
  "n_small", "n = 0, 1 and 2 in three replicate columns (the others missing).",
  list(
    c(NaN, NaN, NaN),
    c(4.2, NaN, NaN),
    c(NaN, NaN, -3.5),
    c(5, 7, NaN),
    c(-1.5, NaN, 2.25),
    c(NaN, 0.1, 0.2),
    c(1e-8, 3e-8, NaN)
  )
)

descriptive_fixture(
  "single_column", "One replicate column, so n is 0 or 1 in every row.",
  as_rows(c(1.5, NaN, -2, 0, 1e6, NaN), 1)
)

descriptive_fixture(
  "missing", "Six replicates with missing values scattered so n differs per row (0 to 6).",
  local({
    values <- rnorm(72, mean = 20, sd = 4)
    values[sample(72, 30)] <- NaN
    values[1:6] <- NaN          # a row with n = 0
    values[7:11] <- NaN         # a row with n = 1
    values[67:72] <- rnorm(6)   # a row with n = 6
    as_rows(values, 6)
  })
)

descriptive_fixture(
  "ties", "Repeated values within rows.",
  list(
    c(2, 2, 3, 3),
    c(1, 1, 1, 5),
    c(0.1, 0.1, 0.2, 0.2),
    c(-3, -3, -3, 7),
    c(9.75, 9.75, NaN, 9.5),
    c(4, 4, 4, 4)
  )
)

descriptive_fixture(
  "constant", "Equal values in every row: SD and SEM are 0 and the CI is [mean, mean].",
  c(
    lapply(c(0, 0.1, 3.3, -7.77, 123456.789, 1e-300, 5e-324, 1e300, -1e300),
           function(v) rep(v, 5)),
    list(c(2.5, NaN, 2.5, 2.5, NaN))
  )
)

descriptive_fixture(
  "large_offset", "Small spread on a large offset, where naive sums lose precision.",
  list(
    1e9 + c(0.1, 0.2, 0.3, 0.4),
    -1e9 + c(0.1, 0.2, 0.3, 0.4),
    1e12 + rnorm(4),
    1e15 + c(1, 2, 3, 4),
    1e15 + c(0.5, 1.5, 2, 4.5),
    1e8 + c(1e-4, 2e-4, 3e-4, NaN),
    1e-12 * c(1, 2, 3, 4),
    1e-300 * c(1.5, 2.5, 3.5, 4.5)
  )
)

descriptive_fixture(
  "infinite", "Infinite values: the mean is infinite (or NaN), SD, SEM and CI are NaN.",
  list(
    c(1, 2, Inf),
    c(1, -Inf, 2),
    c(Inf, -Inf, 1),
    c(Inf, Inf, Inf),
    c(-Inf, -Inf, NaN),
    c(Inf, NaN, NaN),
    c(-Inf, NaN, 3)
  )
)

descriptive_fixture(
  "many_replicates", "100 replicates per row, some missing.",
  local({
    values <- rnorm(500, mean = rep(c(0, 5, -100, 1e4, 0.5), each = 100),
                    sd = rep(c(1, 0.5, 30, 250, 0.01), each = 100))
    values[sample(500, 40)] <- NaN
    as_rows(values, 100)
  })
)

# No case for values near the largest double (about 1e308): R's own results are wrong
# there and depend on the platform. sd(c(1.5e308, 1.7e308, 1.6e308)) is Inf (true SD
# 1e307), and mean(c(1e308, -1e308, 5)) is 2.78 (true mean 5/3), because the
# refinement pass subtracts the mean in double precision. A fixture must hold correct
# answers, so this range is left untested.

# --- Column statistics ---------------------------------------------------------------
#
# A Y column on its own (not in a replicate group) holds its replicates down the rows,
# as in a GraphPad Prism column table. Descriptive statistics then summarise all values
# of the column: one row of statistics per column, with the same definitions as
# describe_row above.
#
# Curvis: curvis.analysis.descriptive, for each ticked series that is a single column.
#
# These cases come after the row cases so the row cases keep their random numbers.

# columns: list of numeric vectors, one per Y column. Columns of a table have the same
# length, so shorter ones are padded with NaN (empty cells), which the statistics leave
# out like any missing value.
column_fixture <- function(case, description, columns) {
  stopifnot(length(columns) > 0L)
  length_out <- max(lengths(columns))
  padded <- lapply(columns, function(x) c(as.double(x), rep(NaN, length_out - length(x))))
  stats <- lapply(padded, describe_row)
  write_fixture(
    analysis = "column_stats",
    case = case,
    description = description,
    inputs = list(columns = padded),
    expected = expected_of(stats),
    kinds = EXPECTED_KINDS,
    packages = "stats"
  )
}

column_fixture(
  "basic", "Three columns of eight normal replicates each (a column table).",
  list(rnorm(8, mean = 10, sd = 2), rnorm(8, mean = 14, sd = 3), rnorm(8, mean = 9, sd = 1))
)

column_fixture(
  "one_column", "A single column of twelve replicates.",
  list(rnorm(12, mean = 0.5, sd = 0.1))
)

column_fixture(
  "unbalanced", "Columns of 3, 10 and 25 values; the shorter ones end in empty cells.",
  list(rnorm(3, 1, 0.2), rnorm(10, 2, 0.5), rnorm(25, 3, 1))
)

column_fixture(
  "n_small", "Columns with n = 0, 1 and 2.",
  list(c(NaN, NaN, NaN), c(NaN, 4.2, NaN), c(5, NaN, 7))
)

column_fixture(
  "missing", "Missing values scattered inside the columns.",
  list(c(1.2, NaN, 3.4, 2.2, NaN, 2.9), c(NaN, NaN, 10, 12, 11.5, NaN), c(7, 8, 9, 10, 11, 12))
)

column_fixture(
  "ties", "Repeated values within columns.",
  list(c(2, 2, 3, 3), c(1, 1, 1, 5), c(4, 4, 4, 4.5))
)

column_fixture(
  "constant", "All values equal: SD and SEM are 0 and the CI is [mean, mean].",
  list(rep(3.3, 6), rep(-7.77, 4), c(1e300, 1e300, NaN), rep(0, 5))
)

column_fixture(
  "large_offset", "Small spread on a large offset, where naive sums lose precision.",
  list(1e9 + c(0.1, 0.2, 0.3, 0.4, 0.5), 1e15 + c(1, 2, 3, 4, 6), 1e-300 * c(1.5, 2.5, 3.5))
)

column_fixture(
  "infinite", "Infinite values: the mean is infinite (or NaN), SD, SEM and CI are NaN.",
  list(c(1, 2, Inf), c(Inf, -Inf, 1), c(-Inf, NaN, 3))
)

column_fixture(
  "many_values", "10,000 values in one column and 5,000 in another, some missing.",
  local({
    a <- rnorm(10000, mean = 100, sd = 15)
    b <- rnorm(5000, mean = -2, sd = 0.3)
    a[sample(10000, 200)] <- NaN
    list(a, b)
  })
)

# --- Quartile positions (added with the median and quartiles) -------------------------
#
# These cases come last so every case above keeps its random numbers.

descriptive_fixture(
  "quartile_positions",
  paste("n = 1 to 8 in eight replicate columns: the quartiles fall on a value, between",
        "two values, or (n < 3) outside the values and are clamped to the minimum or",
        "maximum."),
  lapply(1:8, function(n) c(c(3, -1, 8, 2.5, 10, 0.25, 7, 4)[seq_len(n)], rep(NaN, 8 - n)))
)

descriptive_fixture(
  "quartile_ties", "Ties at and around the quartile positions, and a negative mean.",
  list(
    c(1, 1, 1, 2, 2, 2, 3, 3),
    c(5, 5, 5, 5, 5, 5, 5, 9),
    c(-4, -4, -2, -2, -1, -1, -1, NaN),
    c(-10, -12, -11, -10, -13, -12, NaN, NaN),
    c(0, 0, 0, 0, 1, 1, 1, 1)
  )
)

descriptive_fixture(
  "cv_zero_mean", "Rows whose mean is 0 (no coefficient of variation) or negative.",
  list(
    c(-1, 1, -2, 2),
    c(-3, 0, 3, NaN),
    c(-1, -2, -3, -4),
    c(0, 0, 0, 0)
  )
)

column_fixture(
  "quartiles", "Columns of 1, 2, 3, 4, 7 and 11 values, with ties and negatives.",
  list(c(6.5), c(2, -2), c(1, 5, 3), c(4, 4, 1, 9), c(-3, 8, 0, 0, 2.5, 11, 6),
       c(1, 2, 2, 2, 3, 5, 8, 13, 21, 34, 55))
)
