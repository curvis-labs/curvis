# Histogram bins: the bin edges and, for each group of values, the count in each bin.
#
# Curvis: curvis.charts.data.histogram_bins (histograms in the Bar family).
#
# Definitions:
# - Missing values (NaN) are left out. All groups of a graph share one set of bins,
#   computed from their values pooled.
# - Bins hold their right edge, and the first bin also its left edge: (a, b], with
#   [a, b] for the first (graphics::hist's right = TRUE, include.lowest = TRUE).
# - Bin choice, as in the Format dialog:
#   - Auto: hist()'s default, base::pretty(range(x), n = nclass.Sturges(x), min.n = 1).
#   - A number of bins k: exactly k equal bins from the smallest to the largest value
#     (seq(min, max, length.out = k + 1)). hist(breaks = k) takes k only as a hint for
#     pretty(), which is not what a typed number of bins promises. When every value is
#     the same (no range to split) the Auto bins are used instead.
#   - A bin width w from a start s: edges s, s + w, s + 2w ... up to the first edge at or
#     above the largest value. Values below s are left out and counted in n_outside.
# - A value within 1e-7 of a bin width of an edge is on that edge, as in hist() (its fuzz).
#   Decimal edges are not exact: 3 * 0.3 is slightly below 0.9, and 0.9 still belongs to
#   the bin that ends there. This also decides the last edge of width bins, so a largest
#   value on an edge does not add an empty bin. (With 1 or 2 bins hist() takes 1e-7 of the
#   range of the values instead of the bin width.)
# - Counts use cut() on the edges moved by that much, and are checked against hist()$counts
#   wherever hist() accepts the edges (they span every value).

fuzz <- 1e-7  # of a bin width; the default of hist()

auto_breaks <- function(x) pretty(range(x), n = nclass.Sturges(x), min.n = 1)

count_bins <- function(values, breaks) {
  x <- values[!is.na(values)]
  off <- fuzz * (breaks[2] - breaks[1])
  edges <- breaks + c(-off, rep(off, length(breaks) - 1L))
  bins <- cut(x, edges, right = TRUE, include.lowest = TRUE)
  counts <- as.integer(table(bins))
  if (length(x) > 0L && min(x) >= edges[1] && max(x) <= edges[length(edges)]) {
    stopifnot(identical(counts, as.integer(hist(x, breaks = breaks, plot = FALSE)$counts)))
  }
  list(counts = counts, n_outside = as.integer(sum(is.na(bins))))
}

histogram_fixture <- function(case, description, groups, bins = "auto", start = NULL,
                              width = NULL, count = NULL) {
  groups <- lapply(groups, as.double)
  pooled <- unlist(groups)
  pooled <- pooled[!is.na(pooled)]
  breaks <- switch(
    bins,
    auto = auto_breaks(pooled),
    count = if (min(pooled) == max(pooled)) auto_breaks(pooled) else {
      b <- seq(min(pooled), max(pooled), length.out = count + 1L)
      b[c(1L, count + 1L)] <- c(min(pooled), max(pooled))
      b
    },
    width = {
      m <- max(1, ceiling((max(pooled) - start) / width - fuzz))
      start + width * (0:m)
    }
  )
  rows <- lapply(groups, count_bins, breaks = breaks)
  inputs <- list(groups = groups, bins = bins)
  if (!is.null(count)) inputs$count <- scalar(as.integer(count))
  if (!is.null(width)) inputs$width <- scalar(as.double(width))
  if (!is.null(start)) inputs$start <- scalar(as.double(start))
  write_fixture(
    analysis = "histogram_bins",
    case = case,
    description = description,
    inputs = inputs,
    expected = list(
      breaks = breaks,
      counts = lapply(rows, function(r) r$counts),
      n_outside = vapply(rows, function(r) r$n_outside, integer(1))
    ),
    kinds = c(breaks = "statistic", counts = "exact", n_outside = "exact"),
    packages = c("graphics", "stats")
  )
}

# --- Cases -------------------------------------------------------------------------

histogram_fixture(
  "auto_basic", "Auto bins of two normal groups (30 and 80 values).",
  list(rnorm(30, 10, 2), rnorm(80, 12, 3))
)

histogram_fixture(
  "auto_skewed", "Auto bins of one skewed group of 500 values.",
  list(rexp(500, 0.3))
)

histogram_fixture(
  "auto_n_two", "n = 2: the smallest histogram.",
  list(c(1.5, 4.25))
)

histogram_fixture(
  "auto_ties_on_edges", "Values on the bin edges, which belong to the bin on their left.",
  list(c(0, 1, 1, 2, 2, 2, 3, 4, 5, 5, 6, 8, 10))
)

histogram_fixture(
  "auto_missing", "Groups with missing values (NaN), which are left out.",
  list(c(1, NaN, 3, 4, NaN, 6, 2.5), c(NaN, NaN, 7, 0.5))
)

histogram_fixture(
  "auto_unbalanced", "Groups of 3, 50 and 400 values.",
  list(c(0.5, 0.7, 0.2), rgamma(50, 2, 1), rnorm(400, 3, 1))
)

histogram_fixture(
  "auto_constant", "Equal values: pretty() widens a zero range.",
  list(rep(3.3, 6))
)

histogram_fixture(
  "auto_large_offset", "Small spread on a large offset, and a very small scale.",
  list(1e9 + c(0.1, 0.2, 0.3, 0.4, 0.5, 0.55, 0.61))
)

histogram_fixture(
  "auto_tiny_scale", "Values of the order of 1e-12.",
  list(1e-12 * c(3, 1, 4, 1, 5, 9, 2, 6, 5, 3, 5))
)

histogram_fixture(
  "count_basic", "Exactly 7 bins of two groups.",
  list(rnorm(40, 0, 1), rnorm(25, 1, 1.5)), bins = "count", count = 7L
)

histogram_fixture(
  "count_one", "A single bin.",
  list(c(2, 3, 5, 8)), bins = "count", count = 1L
)

histogram_fixture(
  "count_constant", "Equal values with a number of bins: the Auto bins are used.",
  list(rep(-2, 5)), bins = "count", count = 5L
)

histogram_fixture(
  "width_basic", "Bins 0.5 wide from 0.",
  list(c(0.1, 0.5, 0.6, 1.0, 1.2, 2.49, 2.5, 3.0)), bins = "width", width = 0.5, start = 0
)

histogram_fixture(
  "width_start_above_min", "A start above the smallest values: they are left out.",
  list(c(-3, -1, 0.5, 2, 4, 6.5), c(-0.5, 1, 9)), bins = "width", width = 2, start = 0
)

histogram_fixture(
  "width_max_on_edge", "The largest value lies on an edge.",
  list(c(1, 2, 3, 4, 5, 6)), bins = "width", width = 1, start = 1
)

histogram_fixture(
  "width_decimal", "Bins 0.3 wide with a value on every edge: one in each bin.",
  list(c(0.3, 0.6, 0.9, 1.2, 1.5, 1.8, 2.1, 2.4, 2.7, 3.0)),
  bins = "width", width = 0.3, start = 0
)

histogram_fixture(
  "width_decimal_start", "Bins 0.1 wide from 0.1; the largest value is on the third edge.",
  list(c(0.1, 0.15, 0.2, 0.3, 0.4), c(0.05, 0.1 + 0.2, 0.35)),
  bins = "width", width = 0.1, start = 0.1
)

histogram_fixture(
  "width_near_edge", "Values 1e-6 of a bin width past an edge are in the next bin.",
  list(c(0.3 + 3e-7, 0.6, 0.6 - 3e-7, 0.9 + 3e-7, 1.4)),
  bins = "width", width = 0.3, start = 0
)

histogram_fixture(
  "width_all_on_start", "Every value is on the first edge: one bin.",
  list(c(5, 5, 5)), bins = "width", width = 1, start = 5
)

histogram_fixture(
  "count_decimal", "9 bins from 0.1 to 1, with values on the edges.",
  list(c(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1)), bins = "count", count = 9L
)

histogram_fixture(
  "auto_decimal", "Auto bins 0.2 wide, with values on the edges.",
  list(rep(c(0.2, 0.4, 0.6, 0.8, 1, 1.2, 1.4, 1.6), 1:8))
)
