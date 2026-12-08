# Area under the curve of an XY series: areas above and below a baseline, the peaks,
# and the SE and 95% CI of the net area.
#
# Curvis: curvis.analysis.area (the "Area under the curve" analysis, step 6.2).
#
# Definitions (SPEC.md, Analyses: area under the curve; as GraphPad Prism):
# - Points: the X column and the replicate columns of one series. A row with a missing
#   X, or without any Y value, is left out. Rows with the same X are one point: all of
#   their values are pooled (mean, SD and n of the pooled values).
# - Y of a point: the mean of its values. SD: stats::sd of them; n: their number.
# - Points are sorted by X. The line between neighbouring points is straight; nothing
#   is smoothed and nothing is extrapolated past the first or last point.
# - X range (x_from, x_to; NaN = the data's own end): the line is cut at the range's
#   ends by linear interpolation between the two neighbouring points. A range end past
#   the data is moved to the data's end.
# - Baseline: a typed value ("value"), or the Y at the first X of the range ("first_y",
#   e.g. the incremental AUC of a glucose tolerance test).
# - Trapezoid rule on Y - baseline. A segment that crosses the baseline is split at the
#   crossing x_c = x1 + (b - y1) (x2 - x1) / (y2 - y1); its part above adds to
#   area_above, its part below to area_below (a positive number). net_area =
#   area_above - area_below.
# - Regions: maximal runs of the line on one side of the baseline. A crossing or a
#   point exactly on the baseline ends one region; a segment lying on the baseline is
#   in none. Each region has a start and end X, an area, and its highest point (the
#   point farthest from the baseline, the first one on a tie).
# - Peaks: regions above the baseline, plus those below when peaks_below is TRUE, whose
#   highest point is at least min_peak_percent % of (max Y - min Y over the range,
#   interpolated ends included) away from the baseline. total_peak_area = sum of the
#   areas of the peaks above minus those below; peak_percent = a peak's area as % of
#   the sum of all peak areas (each counted positive).
# - SE of the net area (Bailer 1988; Gagnon & Peterson 1998, the method Prism cites):
#   the net area is a linear function sum(w_i * mean_i) of the point means (the
#   baseline and the interpolated range ends included), so
#   SE^2 = sum(w_i^2 * SD_i^2 / n_i). The weights are found by evaluating the net area
#   on unit vectors, which needs no formula for them. NaN when a point with a weight
#   other than 0 has n < 2. 95% CI: net_area -/+ qnorm(0.975) * SE (normal
#   approximation, as Prism and PK::auc(method = "z")).
# - Each replicate column on its own (per_replicate): the same rules on that column's
#   values only (its own baseline for "first_y"); NaN for a column with fewer than two
#   points in the range.
#
# Independent checks, run on every case before it is written (stop on a mismatch):
# - net and absolute area vs. DescTools::AUC(method = "trapezoid"), with
#   absolutearea = FALSE and TRUE;
# - SE and CI vs. PK::auc(design = "ssd", method = "z") for cases whose design PK
#   takes (X starts at 0, baseline 0 as a value, whole range, every n >= 2).
# The peaks have no R package with these rules; they rest on this script and on
# hand-worked cases in tests/unit.

has_desctools <- requireNamespace("DescTools", quietly = TRUE)
has_pk <- requireNamespace("PK", quietly = TRUE)
if (!has_desctools || !has_pk) {
  stop("area_under_curve.R needs the R packages DescTools and PK")
}

# --- points ------------------------------------------------------------------------

# x: numeric vector; reps: matrix rows x replicate columns. Returns the points, sorted
# by X, with the pooled values of each X.
pool_points <- function(x, reps) {
  reps <- as.matrix(reps)
  keep <- !is.na(x) & rowSums(!is.na(reps)) > 0
  xs <- sort(unique(x[keep]))
  values <- lapply(xs, function(v) {
    rows <- which(keep & x == v)
    vals <- as.vector(reps[rows, , drop = FALSE])
    vals[!is.na(vals)]
  })
  list(
    x = xs,
    mean = vapply(values, mean, numeric(1)),
    sd = vapply(values, function(v) if (length(v) >= 2L) sd(v) else NaN, numeric(1)),
    n = vapply(values, length, integer(1))
  )
}

# The line through (x, y) cut to [from, to]: the points inside, with interpolated
# points at the ends. Returns the new x and a matrix M with y_new = M %*% y, so the cut
# stays a linear function of the means.
cut_range <- function(x, from, to) {
  k <- length(x)
  from <- if (is.nan(from)) x[1] else max(from, x[1])
  to <- if (is.nan(to)) x[k] else min(to, x[k])
  if (!(from < to)) stop("the X range holds no segment")
  at <- function(v) {  # row of M for the line's value at x = v
    row <- numeric(k)
    j <- which(x == v)
    if (length(j)) { row[j[1]] <- 1; return(row) }
    i <- max(which(x < v))
    t <- (v - x[i]) / (x[i + 1] - x[i])
    row[i] <- 1 - t
    row[i + 1] <- t
    row
  }
  inner <- which(x > from & x < to)
  xs <- c(from, x[inner], to)
  m <- rbind(at(from), diag(k)[inner, , drop = FALSE], at(to))
  list(x = xs, m = m)
}

# --- areas and regions -------------------------------------------------------------

# Pieces of the line relative to the baseline: each segment, split at a crossing.
# d = y - b. Returns a data frame of pieces (x0, x1, d0, d1) and the index of the
# point each piece starts after.
pieces_of <- function(x, d) {
  out <- list()
  for (i in seq_len(length(x) - 1L)) {
    x0 <- x[i]; x1 <- x[i + 1]; d0 <- d[i]; d1 <- d[i + 1]
    if (d0 * d1 < 0) {
      xc <- x0 + (0 - d0) * (x1 - x0) / (d1 - d0)
      out[[length(out) + 1L]] <- c(x0, xc, d0, 0, i)
      out[[length(out) + 1L]] <- c(xc, x1, 0, d1, i)
    } else {
      out[[length(out) + 1L]] <- c(x0, x1, d0, d1, i)
    }
  }
  p <- as.data.frame(do.call(rbind, out))
  names(p) <- c("x0", "x1", "d0", "d1", "seg")
  p$area <- (p$x1 - p$x0) * (p$d0 + p$d1) / 2
  p$sign <- sign(p$d0 + p$d1)
  p
}

net_area_of <- function(x, y, b) {
  d <- y - b
  sum(diff(x) * (head(d, -1) + tail(d, -1)) / 2)
}

areas_of <- function(x, y, b) {
  p <- pieces_of(x, y - b)
  list(above = sum(p$area[p$sign > 0]), below = -sum(p$area[p$sign < 0]), pieces = p)
}

# Regions: runs of pieces with the same non-zero sign, broken where the line touches
# the baseline (a piece ends at d = 0 before the next starts).
regions_of <- function(x, y, b) {
  p <- pieces_of(x, y - b)
  regions <- list()
  current <- NULL
  close <- function() {
    if (!is.null(current)) regions[[length(regions) + 1L]] <<- current
    current <<- NULL
  }
  for (j in seq_len(nrow(p))) {
    s <- p$sign[j]
    if (s == 0) { close(); next }
    if (!is.null(current) && (current$sign != s || p$d0[j] == 0)) close()
    if (is.null(current)) {
      current <- list(sign = s, start = p$x0[j], end = p$x1[j], area = 0, pts = integer())
    }
    current$end <- p$x1[j]
    current$area <- current$area + abs(p$area[j])
    # The points of the line in this piece (not the crossing points, which are on the
    # baseline and cannot be the highest).
    for (q in c(p$seg[j], p$seg[j] + 1)) {
      if (x[q] >= p$x0[j] && x[q] <= p$x1[j] && (y[q] - b) * s > 0) {
        current$pts <- union(current$pts, q)
      }
    }
    if (p$d1[j] == 0) close()
  }
  close()
  lapply(regions, function(r) {
    pts <- sort(r$pts)
    h <- abs(y[pts] - b)
    top <- pts[which(h == max(h))[1]]
    list(sign = r$sign, start = r$start, end = r$end, area = r$area,
         peak_x = x[top], peak_y = y[top], height = abs(y[top] - b))
  })
}

# --- the analysis ------------------------------------------------------------------

auc_of <- function(x, reps, baseline_mode, baseline, x_from, x_to,
                   min_peak_percent, peaks_below) {
  pts <- pool_points(x, reps)
  if (length(pts$x) < 2L) stop("fewer than two points")
  cr <- cut_range(pts$x, x_from, x_to)
  xs <- cr$x
  ys <- as.vector(cr$m %*% pts$mean)
  # The baseline as a linear function of the means too.
  b_row <- if (baseline_mode == "first_y") cr$m[1, ] else numeric(length(pts$x))
  b <- if (baseline_mode == "first_y") ys[1] else baseline
  a <- areas_of(xs, ys, b)
  net <- a$above - a$below
  stopifnot(isTRUE(all.equal(net, net_area_of(xs, ys, b), tolerance = 1e-12)))

  # Weights of the means in the net area: sum(w * mean) + const.
  net_lin <- function(mean) {
    yv <- as.vector(cr$m %*% mean)
    bv <- if (baseline_mode == "first_y") sum(b_row * mean) else baseline
    net_area_of(xs, yv, bv)
  }
  k <- length(pts$x)
  const <- net_lin(numeric(k))
  w <- vapply(seq_len(k), function(i) { e <- numeric(k); e[i] <- 1; net_lin(e) - const },
              numeric(1))
  used <- abs(w) > 0
  se <- if (any(pts$n[used] < 2L)) NaN else sqrt(sum(w[used]^2 * pts$sd[used]^2 / pts$n[used]))
  z <- qnorm(0.975)

  regions <- regions_of(xs, ys, b)
  span <- max(ys) - min(ys)
  threshold <- min_peak_percent / 100 * span
  is_peak <- vapply(regions, function(r) {
    (r$sign > 0 || peaks_below) && r$height >= threshold
  }, logical(1))
  peaks <- regions[is_peak]
  field <- function(name) vapply(peaks, `[[`, numeric(1), name)
  peak_area <- field("area")
  total_abs <- sum(peak_area)

  list(
    n_points = length(pts$x),
    baseline = b,
    x_start = xs[1],
    x_end = xs[length(xs)],
    area_above = a$above,
    area_below = a$below,
    net_area = net,
    total_peak_area = sum(field("sign") * peak_area),
    n_peaks = length(peaks),
    peak_start = field("start"),
    peak_end = field("end"),
    peak_x = field("peak_x"),
    peak_y = field("peak_y"),
    peak_area = peak_area,
    peak_percent = if (total_abs > 0) 100 * peak_area / total_abs else numeric(),
    peak_sign = as.integer(field("sign")),
    se = se,
    ci_lower = net - z * se,
    ci_upper = net + z * se,
    xs = xs, ys = ys, pts = pts
  )
}

# The net area of each replicate column on its own.
per_replicate <- function(x, reps, baseline_mode, baseline, x_from, x_to) {
  reps <- as.matrix(reps)
  vapply(seq_len(ncol(reps)), function(j) {
    col <- reps[, j, drop = FALSE]
    pts <- pool_points(x, col)
    if (length(pts$x) < 2L) return(NaN)
    ok <- tryCatch(cut_range(pts$x, x_from, x_to), error = function(e) NULL)
    if (is.null(ok)) return(NaN)
    ys <- as.vector(ok$m %*% pts$mean)
    b <- if (baseline_mode == "first_y") ys[1] else baseline
    net_area_of(ok$x, ys, b)
  }, numeric(1))
}

# --- independent checks ------------------------------------------------------------

check_with_packages <- function(r, x, reps, baseline_mode, baseline, x_from, x_to) {
  # DescTools::AUC on the line as cut to the range (its own interpolation at zero
  # crossings for the absolute area).
  d <- r$ys - r$baseline
  net_dt <- DescTools::AUC(r$xs, d, method = "trapezoid")
  abs_dt <- DescTools::AUC(r$xs, d, method = "trapezoid", absolutearea = TRUE)
  stopifnot(
    isTRUE(all.equal(net_dt, r$net_area, tolerance = 1e-10, scale = max(1, abs(r$net_area)))),
    isTRUE(all.equal(abs_dt, r$area_above + r$area_below, tolerance = 1e-10))
  )
  # PK::auc for serial sampling: each value is one observation at its time.
  pk_takes <- r$pts$x[1] == 0 && baseline_mode == "value" && baseline == 0 &&
    is.nan(x_from) && is.nan(x_to) && all(r$pts$n >= 2L)
  if (pk_takes) {
    reps <- as.matrix(reps)
    keep <- !is.na(x) & rowSums(!is.na(reps)) > 0
    time <- rep(x[keep], times = ncol(reps))
    conc <- as.vector(reps[keep, , drop = FALSE])
    ok <- !is.na(conc)
    pk <- PK::auc(conc = conc[ok], time = time[ok], method = "z", design = "ssd")
    ci <- pk$CIs
    stopifnot(
      isTRUE(all.equal(as.numeric(pk$est[1]), r$net_area, tolerance = 1e-10)),
      isTRUE(all.equal(as.numeric(ci[1, "stderr"]), r$se, tolerance = 1e-10)),
      isTRUE(all.equal(as.numeric(ci[1, "lower"]), r$ci_lower, tolerance = 1e-10)),
      isTRUE(all.equal(as.numeric(ci[1, "upper"]), r$ci_upper, tolerance = 1e-10))
    )
  }
  invisible(pk_takes)
}

# --- fixtures ------------------------------------------------------------------------

auc_fixture <- function(case, description, x, reps, baseline_mode = "value",
                        baseline = 0, x_from = NaN, x_to = NaN,
                        min_peak_percent = 10, peaks_below = FALSE) {
  reps <- as.matrix(reps)
  storage.mode(reps) <- "double"
  x <- as.double(x)
  r <- auc_of(x, reps, baseline_mode, baseline, x_from, x_to, min_peak_percent, peaks_below)
  pk <- check_with_packages(r, x, reps, baseline_mode, baseline, x_from, x_to)
  write_fixture(
    analysis = "area_under_curve",
    case = case,
    description = description,
    inputs = list(
      x = x,
      replicates = reps,  # written as a list of replicate columns
      baseline_mode = baseline_mode,
      baseline = scalar(as.double(baseline)),
      x_from = scalar(as.double(x_from)),
      x_to = scalar(as.double(x_to)),
      min_peak_percent = scalar(as.double(min_peak_percent)),
      peaks_below = scalar(peaks_below)
    ),
    expected = list(
      n_points = scalar(as.integer(r$n_points)),
      baseline = scalar(r$baseline),
      x_start = scalar(r$x_start),
      x_end = scalar(r$x_end),
      area_above = scalar(r$area_above),
      area_below = scalar(r$area_below),
      net_area = scalar(r$net_area),
      total_peak_area = scalar(r$total_peak_area),
      n_peaks = scalar(as.integer(r$n_peaks)),
      peak_start = r$peak_start,
      peak_end = r$peak_end,
      peak_x = r$peak_x,
      peak_y = r$peak_y,
      peak_area = r$peak_area,
      peak_percent = r$peak_percent,
      peak_sign = r$peak_sign,
      se = scalar(r$se),
      ci_lower = scalar(r$ci_lower),
      ci_upper = scalar(r$ci_upper),
      replicate_net_area = per_replicate(x, reps, baseline_mode, baseline, x_from, x_to)
    ),
    kinds = c(
      n_points = "exact", baseline = "statistic", x_start = "statistic",
      x_end = "statistic", area_above = "statistic", area_below = "statistic",
      net_area = "statistic", total_peak_area = "statistic", n_peaks = "exact",
      peak_start = "statistic", peak_end = "statistic", peak_x = "statistic",
      peak_y = "statistic", peak_area = "statistic", peak_percent = "statistic",
      peak_sign = "exact", se = "statistic", ci_lower = "ci", ci_upper = "ci",
      replicate_net_area = "statistic"
    ),
    packages = c("stats", "DescTools", "PK")
  )
}

# A glucose-tolerance-like curve: 0, 15, 30, 60, 90, 120 min, three replicates.
gtt_x <- c(0, 15, 30, 60, 90, 120)
gtt <- cbind(
  c(5.1, 9.8, 11.2, 8.9, 7.0, 5.9),
  c(4.8, 10.4, 12.0, 9.6, 6.6, 5.5),
  c(5.3, 9.1, 10.7, 8.2, 7.4, 6.1)
)

auc_fixture(
  "basic", "Even spacing, one column, baseline 0: one peak, the whole curve.",
  x = 0:8, reps = cbind(c(0, 1, 3, 6, 8, 6, 3, 1, 0))
)
auc_fixture(
  "uneven_replicates", "Uneven X (a glucose tolerance test), three replicates: SE and CI (checked against PK).",
  x = gtt_x, reps = gtt
)
auc_fixture(
  "incremental", "Baseline Y at the first X (incremental AUC, as for a glucose tolerance test).",
  x = gtt_x, reps = gtt, baseline_mode = "first_y"
)
auc_fixture(
  "one_crossing", "One crossing of a typed baseline between two points.",
  x = c(0, 1, 2, 3, 4), reps = cbind(c(2, 3, 1, -2, -1)), baseline = 0.5
)
auc_fixture(
  "several_crossings", "A sine-like curve crossing the baseline four times, peaks below counted.",
  x = seq(0, 10, by = 0.5), reps = cbind(round(sin(seq(0, 10, by = 0.5)) * 10, 1)),
  peaks_below = TRUE
)
auc_fixture(
  "touches_baseline", "A point exactly on the baseline splits two peaks; a segment lies on it.",
  x = 0:7, reps = cbind(c(0, 2, 0, 3, 1, 1, 0, 0)), baseline = 0
)
auc_fixture(
  "all_below", "Every point below the baseline: no peak above, net area negative.",
  x = c(1, 2, 4, 8), reps = cbind(c(-1, -3, -2, -0.5))
)
auc_fixture(
  "all_below_peaks", "Every point below the baseline, regions below counted as peaks.",
  x = c(1, 2, 4, 8), reps = cbind(c(-1, -3, -2, -0.5)), peaks_below = TRUE
)
auc_fixture(
  "n2_points", "Two points: a single trapezoid.",
  x = c(2, 5), reps = cbind(c(1, 4), c(1.5, 3.5))
)
auc_fixture(
  "missing_values", "Missing X, a row without values and single missing replicates.",
  x = c(0, 1, NaN, 3, 4, 5, 6),
  reps = cbind(c(1, 2, 9, 5, NaN, 3, 1), c(1.2, NaN, 9, 5.5, NaN, 2.6, 1.1),
               c(0.8, 2.4, 9, 4.7, NaN, 3.3, 0.9))
)
auc_fixture(
  "unbalanced", "Unbalanced replicates: n differs from X to X (2 to 4).",
  x = c(0, 10, 20, 40, 80),
  reps = cbind(c(1, 6, 9, 7, 3), c(1.4, 5.2, NaN, 7.9, NaN), c(NaN, 6.6, 8.1, NaN, 2.2),
               c(0.9, 5.9, 9.6, 6.4, 3.4))
)
auc_fixture(
  "duplicate_x", "Rows with the same X are pooled into one point; X not sorted in the table.",
  x = c(3, 0, 1, 1, 2, 3), reps = cbind(c(1, 0, 2, 4, 5, 3), c(1.5, 0.5, 2.5, 3.5, 4.5, 2.5))
)
auc_fixture(
  "constant_on_baseline", "Constant data on the baseline: every area 0, no peak.",
  x = 0:4, reps = cbind(rep(2, 5)), baseline = 2
)
auc_fixture(
  "constant_above", "Constant data above the baseline: one peak, area = height x width.",
  x = 0:4, reps = cbind(rep(2, 5), rep(2, 5))
)
auc_fixture(
  "x_range", "An X range that cuts between points at both ends.",
  x = gtt_x, reps = gtt, x_from = 10, x_to = 100
)
auc_fixture(
  "x_range_first_y", "An X range with the baseline at its first, interpolated, X.",
  x = gtt_x, reps = gtt, baseline_mode = "first_y", x_from = 10, x_to = 100
)
auc_fixture(
  "x_range_past_data", "An X range wider than the data: nothing is extrapolated.",
  x = c(1, 2, 3), reps = cbind(c(1, 2, 1)), x_from = -5, x_to = 50
)
auc_fixture(
  "small_peak", "A small peak under 10% of the Y span is left out; with 0% it counts.",
  x = 0:10, reps = cbind(c(0, 0.3, 0, 0, 2, 6, 9, 6, 2, 0, 0))
)
auc_fixture(
  "small_peak_counted", "The same curve with the peak threshold at 0%.",
  x = 0:10, reps = cbind(c(0, 0.3, 0, 0, 2, 6, 9, 6, 2, 0, 0)), min_peak_percent = 0
)
auc_fixture(
  "noisy_replicates", "Twelve time points, four noisy replicates starting at 0 (checked against PK).",
  x = c(0, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 24),
  reps = matrix(round(
    rep(50 * (exp(-0.2 * c(0, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 24)) -
          exp(-1.5 * c(0, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 24))), 4) +
      rnorm(48, sd = 2), 3), ncol = 4)
)
