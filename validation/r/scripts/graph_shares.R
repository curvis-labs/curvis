# What stacked bars, relative histograms and before-after graphs draw.
#
# Curvis: curvis.charts.data.compute (Bar family).
#
# Run it with validation/r/generate_all.R, which loads the helpers it uses (R/fixture.R:
# seed_case, near, scalar and write_fixture). It does not run on its own.
#
# stacked_bar - one bar whose parts are groups of values:
# - A part is the mean of its values (missing ones left out). Means of 0 or more stack up
#   from 0 and negative ones stack down from 0, each in the order given: `start` is the end
#   of the part before it on the same side, `end` is start + mean. A part without values is
#   not drawn (NaN) and takes no room.
# - Its error bar goes from `end` away from 0: by the SD, the SEM, or half the width of the
#   95% CI of the mean (t distribution, n - 1 df). None with fewer than 2 values.
# - Its individual values are drawn at start + value, so their mean is `end`.
# - As 100%, means and values are divided by the sum of the means of the bar and multiplied
#   by 100. A bar with a negative mean, or whose means are all 0, has no shares (NaN).
#   Curvis draws no error bars as 100%, so there are none here.
#
# relative_histogram - counts in given bins, (a, b] with [a, b] for the first:
# - percent: of the values of the group that are in the bins; cumulative: the sum up to and
#   including the bin. A group without values in the bins has 0 in each of them.
# - The edges are those of histogram_bins.R for a bin width: start, start + width ... up to
#   the first one at or above the largest value, and at least one bin. A value within 1e-7
#   of a bin width of an edge is on that edge, as in hist().
#
# before_after - groups of the same length, matched value by value:
# - The lines join the values of a row, up to a missing one. Means and error bars are those
#   of the complete rows; with two groups they are the samples of the paired t test.

# --- Stacked bars ------------------------------------------------------------------

stacked_fixture <- function(case, description, parts) {
  parts <- lapply(parts, as.double)
  clean <- lapply(parts, function(v) v[!is.na(v)])
  n <- lengths(clean)
  means <- vapply(clean, mean, numeric(1))  # NaN for a part without values
  sds <- vapply(clean, sd, numeric(1))
  sds[n < 2L] <- NaN  # sd() gives NA
  sems <- sds / sqrt(n)
  half <- vapply(clean, function(v) {
    if (length(v) < 2L) return(NaN)
    qt(0.975, length(v) - 1) * sd(v) / sqrt(length(v))
  }, numeric(1))
  # t.test() gives the same interval where it accepts the data. It refuses values that are
  # constant but for rounding, by this limit.
  for (i in seq_along(clean)) {
    if (n[i] >= 2L && sems[i] > 10 * .Machine$double.eps * abs(means[i])) {
      stopifnot(near(diff(t.test(clean[[i]])$conf.int) / 2, half[i], 1e-10))
    }
  }

  stack <- function(m) {
    start <- end <- rep(NaN, length(m))
    for (side in list(which(m >= 0), which(m < 0))) {
      if (length(side) == 0L) next
      end[side] <- cumsum(m[side])
      start[side] <- c(0, end[side][-length(side)])
    }
    list(start = start, end = end)
  }
  values <- stack(means)
  away <- ifelse(means < 0, -1, 1)

  drawn <- !is.nan(means)
  if (any(means[drawn] < 0) || sum(means[drawn]) == 0) {
    share <- rep(NaN, length(means))
    total <- NaN
  } else {
    share <- rep(NaN, length(means))
    share[drawn] <- 100 * prop.table(means[drawn])
    total <- sum(means[drawn])
    stopifnot(near(100, sum(share[drawn]), 1e-12))
  }
  shares <- stack(share)

  points <- function(start, scale) {
    unlist(lapply(seq_along(clean), function(i) start[i] + scale * clean[[i]]))
  }
  share_points <- points(shares$start, 100 / total)
  write_fixture(
    analysis = "stacked_bar",
    case = case,
    description = description,
    inputs = list(parts = parts),
    expected = list(
      n = as.integer(n),
      start = values$start,
      end = values$end,
      sd_end = values$end + away * sds,
      sem_end = values$end + away * sems,
      ci_end = values$end + away * half,
      points = points(values$start, 1),
      share_start = shares$start,
      share_end = shares$end,
      share_points = share_points
    ),
    kinds = c(
      n = "exact", start = "statistic", end = "statistic", sd_end = "statistic",
      sem_end = "statistic", ci_end = "ci", points = "statistic",
      share_start = "statistic", share_end = "statistic", share_points = "statistic"
    ),
    packages = "stats"
  )
}

seed_case("stacked_basic")
stacked_fixture(
  "basic", "Three parts of 6 values each.",
  list(rnorm(6, 40, 5), rnorm(6, 25, 4), rnorm(6, 12, 2))
)
stacked_fixture("n_two", "n = 2 in each part.", list(c(3, 4.5), c(1.25, 2)))
stacked_fixture(
  "n_one_and_empty", "A part with one value (no error bar) and one without values.",
  list(c(5, 6, 7.5), 4, c(NaN, NaN), c(2, 2.5))
)
stacked_fixture(
  "missing", "Missing values, which are left out.",
  list(c(10, NaN, 12, 11.5), c(NaN, 4, 5, NaN), c(1, 2, NaN, 4))
)
seed_case("stacked_unbalanced")
stacked_fixture(
  "unbalanced", "Parts of 3, 40 and 12 values.",
  list(rnorm(3, 8, 1), rnorm(40, 5, 2), rnorm(12, 9, 1.5))
)
stacked_fixture(
  "ties_and_constant", "Ties, and a part whose values are all equal (SD 0).",
  list(c(2, 2, 3, 3, 3), rep(4, 5), c(1, 1, 1, 2, 2))
)
stacked_fixture(
  "negative", "Positive and negative means: they stack away from 0 on their own side.",
  list(c(5, 6, 7), c(-2, -3, -4), c(1, 2, 3), c(-1, -1.5, -0.5))
)
stacked_fixture(
  "negative_values", "Some values below 0 but no negative mean: the bar has shares.",
  list(c(-1, 3, 4), c(2, -0.5, 1.5))
)
stacked_fixture("all_zero", "Every mean is 0, so there are no shares.", list(c(0, 0), c(-1, 1)))

# --- Relative and cumulative histograms ----------------------------------------------

relative_fixture <- function(case, description, groups, width, start) {
  groups <- lapply(groups, as.double)
  pooled <- unlist(groups)
  stopifnot(width > 0, any(!is.na(pooled)))
  top <- max(pooled, na.rm = TRUE)
  stopifnot(is.finite(top), top >= start)
  fuzz <- 1e-7  # of a bin width, as in histogram_bins.R
  breaks <- start + width * (0:max(1, ceiling((top - start) / width - fuzz)))
  rows <- lapply(groups, function(v) {
    v <- v[!is.na(v) & v >= breaks[1] - fuzz * width]
    counts <- hist(v, breaks = breaks, plot = FALSE)$counts
    percent <- if (sum(counts) == 0) rep(0, length(counts)) else 100 * counts / sum(counts)
    # The cumulative percentages are the empirical distribution function at the right edges.
    if (length(v) > 0L) {
      at_edges <- ecdf(v)(breaks[-1] + fuzz * width)
      stopifnot(near(100 * at_edges, cumsum(percent), 1e-12))
    }
    list(count = as.integer(counts), percent = percent,
         cumulative_count = as.integer(cumsum(counts)), cumulative_percent = cumsum(percent))
  })
  pick <- function(name) lapply(rows, function(r) r[[name]])
  write_fixture(
    analysis = "relative_histogram",
    case = case,
    description = description,
    inputs = list(
      groups = groups, width = scalar(as.double(width)), start = scalar(as.double(start))
    ),
    expected = list(
      count = pick("count"), percent = pick("percent"),
      cumulative_count = pick("cumulative_count"),
      cumulative_percent = pick("cumulative_percent")
    ),
    kinds = c(count = "exact", percent = "statistic", cumulative_count = "exact",
              cumulative_percent = "statistic"),
    packages = c("graphics", "stats")
  )
}

seed_case("relative_basic")
relative_fixture(
  "basic", "Two groups of 30 and 80 values.",
  list(rnorm(30, 10, 2), rnorm(80, 12, 3)), width = 2, start = 0
)
relative_fixture("n_two", "n = 2.", list(c(1.5, 4.25)), width = 1, start = 1)
relative_fixture(
  "ties_on_edges", "Values on an edge belong to the bin on its left, except on the first edge.",
  list(c(0, 1, 1, 2, 2, 2, 3, 4)), width = 1, start = 0
)
relative_fixture(
  "missing_and_outside", "Missing values, and values below the first bin, are not counted.",
  list(c(-3, -1, 0.5, 2, NaN, 6.5), c(-0.5, 1, 9)), width = 2, start = 0
)
relative_fixture(
  "group_outside", "A group with no values in the bins.",
  list(c(-3, -1), c(1, 3, 5)), width = 2, start = 0
)
relative_fixture("constant", "Equal values.", list(rep(3.3, 6)), width = 1, start = 3)
relative_fixture(
  "decimal_width", "Bins 0.3 wide with values on the edges.",
  list(c(0.3, 0.6, 0.6, 0.9, 1.2, 1.5), c(0.1, 0.9, 1.8)), width = 0.3, start = 0
)
relative_fixture(
  "all_on_start", "Every value is on the first edge: one bin.",
  list(c(5, 5, 5)), width = 1, start = 5
)

# --- Before-after ----------------------------------------------------------------------

before_after_fixture <- function(case, description, groups) {
  groups <- lapply(groups, as.double)
  stopifnot(length(unique(lengths(groups))) == 1L)  # cbind() would repeat a shorter one
  rows <- do.call(cbind, groups)
  ok <- complete.cases(rows)
  k <- ncol(rows)
  kept <- lapply(seq_len(k), function(j) rows[ok, j])
  n <- sum(ok)
  means <- vapply(kept, mean, numeric(1))
  sds <- if (n < 2L) rep(NaN, k) else vapply(kept, sd, numeric(1))
  half <- if (n < 2L) rep(NaN, k) else qt(0.975, n - 1) * sds / sqrt(n)
  joined <- vapply(seq_len(k - 1L), function(j) {
    sum(complete.cases(rows[, j], rows[, j + 1L]))
  }, integer(1))
  if (k == 2L && n >= 2L) {
    d <- kept[[1]] - kept[[2]]
    if (sd(d) / sqrt(n) > 10 * .Machine$double.eps * abs(mean(d))) {  # the limit of t.test()
      t <- t.test(rows[, 1], rows[, 2], paired = TRUE)
      stopifnot(near(unname(t$estimate), means[1] - means[2], 1e-9), t$parameter == n - 1)
    }
  }
  write_fixture(
    analysis = "before_after",
    case = case,
    description = description,
    inputs = list(groups = groups),
    expected = list(
      n_complete = scalar(as.integer(n)),
      joined = as.integer(joined),
      mean = means,
      sd = sds,
      sem = sds / sqrt(n),
      ci_low = means - half,
      ci_high = means + half
    ),
    kinds = c(n_complete = "exact", joined = "exact", mean = "statistic", sd = "statistic",
              sem = "statistic", ci_low = "ci", ci_high = "ci"),
    packages = "stats"
  )
}

seed_case("before_after_basic")
before <- rnorm(10, 120, 12)
before_after_fixture("basic", "Ten complete pairs.", list(before, before - rnorm(10, 8, 5)))
before_after_fixture("n_two", "n = 2 pairs.", list(c(4, 6), c(5, 9)))
before_after_fixture(
  "n_one", "One complete pair: a mean without error bars.", list(c(4, NaN, 3), c(5, 2, NaN))
)
before_after_fixture(
  "missing", "Values without a partner on either side.",
  list(c(1, 2, NaN, 4, 5, 6), c(2, NaN, 3, 5.5, 5, 8))
)
before_after_fixture(
  "three_groups", "Three groups: a row with a gap is joined where it can be, and is in no mean.",
  list(c(1, 2, 3, 4, 5), c(2, NaN, 4, 5, 7), c(3, 4, NaN, 6, 9))
)
before_after_fixture(
  "ties_and_constant", "Ties between pairs, and one group with equal values.",
  list(c(3, 3, 3, 3), c(4, 4, 5, 5))
)
