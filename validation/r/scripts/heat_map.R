# The values that a heat map colors: means of replicates, and z-scores.
#
# Curvis: curvis.charts.heat_map (Heat map graphs).
#
# Run it with validation/r/generate_all.R, which loads the helpers it uses (R/fixture.R:
# seed_case, near and write_fixture). It does not run on its own.
#
# heat_map - a table whose columns are groups of one or more replicate columns:
# - mean: each group's mean in each row, of the replicates that have a value (NaN without
#   any). A group of one column is that column. These are the cells of the map.
# - row_z: each cell minus the mean of its row, divided by the SD of its row (n - 1), as
#   base R's scale() on the transposed map. Empty cells are left out and stay empty.
# - column_z: the same per column, as scale().
# - A row or column has no z-scores (NaN) when it has fewer than 2 values, when one of them
#   is infinite, or when they are all equal. Means that differ only by rounding, such as
#   those of 0.6, 0, 0 and of 0.2, 0.2, 0.2, count as equal: the SD is then at most
#   10 * .Machine$double.eps times the largest replicate (as an absolute value) behind them,
#   a limit like the one that t.test() uses for "essentially constant" data. It is the
#   largest replicate and not the largest mean, because a mean is rounded in proportion to
#   its replicates, which are much larger when positive and negative ones cancel out.
#   scale() alone would blow that rounding up to z-scores of about 1.
# - A cell whose replicates include both Inf and -Inf has no mean, so it counts as empty and
#   the rest of its row and column still have z-scores.
#
# The z-scores are of the cells, so with replicates they are z-scores of the group means:
# the SD is that between the means, not between the replicates.

heat_map_fixture <- function(case, description, groups) {
  groups <- lapply(groups, function(g) lapply(g, as.double))
  stopifnot(length(unique(unlist(lapply(groups, lengths)))) == 1L)  # equally long columns
  cells <- do.call(cbind, lapply(groups, function(g) {
    means <- rowMeans(do.call(cbind, g), na.rm = TRUE)
    if (length(g) == 1L) stopifnot(near(g[[1]], means, 0))  # one column is taken as it is
    means
  }))
  # The largest replicate behind each cell.
  sizes <- do.call(cbind, lapply(groups, function(g) {
    do.call(pmax, c(lapply(g, abs), na.rm = TRUE))
  }))

  # Along the columns of m. scale() leaves out missing values and divides by the SD with
  # n - 1.
  z_scores <- function(m, size) {
    z <- matrix(as.vector(scale(m)), nrow(m), ncol(m))
    z[is.na(z)] <- NaN
    for (j in seq_len(ncol(m))) {
      v <- m[!is.na(m[, j]), j]
      largest <- max(0, size[!is.na(m[, j]), j])
      if (length(v) < 2L || any(is.infinite(v)) ||
            sd(v) <= 10 * .Machine$double.eps * largest) {
        z[, j] <- NaN
        next
      }
      rounding <- 1 + largest / sd(v)  # a mean is rounded in proportion to its replicates
      stopifnot(
        # The definition, and what z-scores are: mean 0 and SD 1.
        near((m[, j] - mean(v)) / sd(v), z[, j], 1e-14, scale = rounding),
        near(0, mean(z[, j], na.rm = TRUE), 1e-14, scale = rounding),
        near(1, sd(z[, j], na.rm = TRUE), 1e-12, scale = rounding)
      )
    }
    z
  }

  write_fixture(
    analysis = "heat_map",
    case = case,
    description = description,
    inputs = list(groups = groups),
    expected = list(
      mean = cells,
      row_z = t(z_scores(t(cells), t(sizes))),
      column_z = z_scores(cells, sizes)
    ),
    kinds = c(mean = "statistic", row_z = "statistic", column_z = "statistic"),
    packages = c("base", "stats")
  )
}

seed_case("heat_map_basic")
heat_map_fixture(
  "basic", "Six rows by four columns without replicates.",
  lapply(c(5, 8, 6, 12), function(m) list(rnorm(6, m, 2)))
)
seed_case("heat_map_replicates")
heat_map_fixture(
  "replicates", "Three groups of 3 replicate columns: the cells are their means.",
  lapply(c(20, 35, 28), function(m) lapply(1:3, function(i) rnorm(5, m, 4)))
)
seed_case("heat_map_unbalanced")
heat_map_fixture(
  "unbalanced", "Groups of 1, 2 and 4 replicate columns, some with missing values.",
  list(
    list(rnorm(4, 10, 2)),
    list(c(9.5, NaN, 12, NaN), c(10.25, 11, NaN, NaN)),
    lapply(1:4, function(i) replace(rnorm(4, 14, 3), i, NaN))
  )
)
heat_map_fixture(
  "n_two", "n = 2: two rows by two columns, so every z-score is +-1/sqrt(2).",
  list(list(c(1, 4)), list(c(2.5, 3)))
)
heat_map_fixture(
  "missing", "Empty cells, a row and a column with one value, and an empty row and column.",
  list(
    list(c(1, NaN, 3, NaN, 7)),
    list(c(2, 5, NaN, NaN, 4)),
    list(c(NaN, NaN, 6, NaN, NaN)),
    list(c(NaN, NaN, NaN, NaN, NaN)),
    list(c(8, NaN, 2.5, NaN, 1))
  )
)
heat_map_fixture(
  "ties", "Ties within rows and columns.",
  list(list(c(2, 2, 3, 3)), list(c(2, 4, 3, 1)), list(c(5, 4, 3.5, 1)))
)
heat_map_fixture(
  "constant", "A row and a column whose values are all equal (SD 0) have no z-scores.",
  list(list(c(0.1, 0.3, 0.7)), list(c(0.1, 0.1, 0.1)), list(c(0.1, 0.9, 0.2)))
)
heat_map_fixture(
  "constant_but_for_rounding",
  "Group means that are all 0.2 or differ from it by rounding: no z-scores in that row.",
  list(
    list(c(0.1, 1), c(0.2, 2), c(0.3, 4)),
    list(c(0.2, 3), c(0.2, 5), c(0.2, 4)),
    list(c(0.6, 2), c(0, 2), c(0, 3))
  )
)
heat_map_fixture(
  "zero_but_for_rounding",
  "Group means that are 0 or differ from it by rounding: no z-scores in that row.",
  list(
    # The mean of the first row is 2^-53 / 3 with and without extended precision, so that it
    # can be compared. That of 0.1, 0.2, -0.3 depends on it.
    list(c(1.1, 1), c(-0.4, 2), c(-0.7, 4)),
    list(c(0.5, 3), c(-0.2, 5), c(-0.3, 4)),
    list(c(0, 2), c(0, 2), c(0, 3))
  )
)
heat_map_fixture(
  "infinite", "An infinite value: no z-scores in its row or column.",
  list(list(c(1, 2, 4)), list(c(3, Inf, 5)), list(c(2, 6, 9)))
)
heat_map_fixture(
  "large_offset", "Small differences on top of a large value.",
  list(list(1e6 + c(1, 2, 4)), list(1e6 + c(3, 7, 5)), list(1e6 + c(2, 6, 9)))
)
heat_map_fixture(
  "negative", "Positive and negative values, as log2 fold changes.",
  list(list(c(-2.5, 0.75, 1.25, 0)), list(c(-1, 0.5, 3, -0.25)), list(c(1.5, -0.5, 2, 0.5)))
)
