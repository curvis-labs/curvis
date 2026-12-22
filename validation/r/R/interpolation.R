# Interpolating unknowns from a fitted curve (step 9.5): the X at which the curve has the
# unknown's Y, and its 95% confidence interval. scripts/interpolation.R has the
# definitions in its header.
#
# Needs R/nonlinear.R, R/global_fit.R and R/weighted_fit.R.

GRID <- 4001L                                 # points of the search window for sign changes

STATUS <- c(ok = 0L, below = 1L, above = 2L, no_x = 3L, several = 4L, no_fit = 5L, both_sides = 6L)

# The unknowns of one series: the rows with at least one Y value and no X. `reps`: its
# replicate columns; `error`: its Error column or NULL.
unknown_rows <- function(x, reps, error = NULL) {
  m <- matrix(unlist(lapply(reps, as.double)), nrow = length(x))
  rows <- which(is.na(x) & rowSums(!is.na(m)) > 0)
  lapply(rows, function(i) {
    v <- m[i, !is.na(m[i, ])]
    sd <- if (!is.null(error)) error[[i]] else if (length(v) >= 2L) stats::sd(v) else NaN
    # The df of the SD: that of its readings; an SD typed in an Error column counts as known.
    list(row = i, y = mean(v), n = length(v), sd = if (is.na(sd)) NaN else sd,
         sd_df = if (!is.null(error)) Inf else length(v) - 1)
  })
}

# Every root of g in [lo, hi]: uniroot in each grid cell where g changes sign, and each grid
# point where g is exactly 0, counted once: a cell with a 0 at one of its ends has no
# change of sign (the product is 0, not negative), so its root is not found again. Cells
# where g is not defined (NaN) are passed over. A curve that only touches 0 between two
# grid points is not seen.
crossings <- function(g, lo, hi) {
  at <- seq(lo, hi, length.out = GRID)
  v <- g(at)
  out <- at[!is.na(v) & v == 0]
  i <- which(!is.na(v[-1]) & !is.na(v[-GRID]) & v[-1] * v[-GRID] < 0)
  for (k in i) {
    out <- c(out, uniroot(g, c(at[k], at[k + 1L]), tol = .Machine$double.eps, maxiter = 500)$root)
  }
  sort(out)
}
# A root on a grid point, at an end, between grid points, and where g is NaN for x < 0.
stopifnot(identical(crossings(function(x) x - 3, -3, 9), 3),
          identical(crossings(function(x) (x + 3) * (x - 9), -3, 9), c(-3, 9)),
          near(crossings(function(x) x^2 - 2, -3, 9), c(-1, 1) * sqrt(2), tolerance = 1e-14),
          near(suppressWarnings(crossings(function(x) x^1.3 - 1.7, -3, 9)), 1.7^(1 / 1.3), tolerance = 1e-14))

# The curve and the variance of its fitted value for series s of a fit, from the joint
# covariance (shared parameters count once).
series_curve <- function(model, f, s) {
  pos <- f$df > 0
  v <- if (pos) f$rss / f$df * f$inv else NULL
  list(
    f = function(x) model$f(f$P[s, ], x),
    var = function(x) {
      if (!pos) return(rep(NaN, length(x)))
      g <- finite_or_zero(model$grad(f$P[s, ], x))
      G <- matrix(0, nrow = length(x), ncol = length(f$tn), dimnames = list(NULL, f$tn))
      for (p in f$free) G[, if (p %in% f$shared) p else paste0(p, "_", s)] <- g[, p]
      rowSums((G %*% v) * G)
    },
    s2 = if (pos) f$rss / f$df else NaN,
    df = f$df,
    p = f$P[s, ]
  )
}

# The variance of the mean of an unknown's m readings at x (the model's X): s² over the
# weight a point has there, over m. When row means are fitted, s² is the variance of a
# mean of n readings, n the readings per standard (harmonic mean `row_n` over the rows
# fitted), so it is scaled by n / m. `row_n` is 1 when each replicate is a point.
unknown_variance <- function(s2, weighting, u, x, fitted, row_n, to_column) {
  w <- switch(weighting,
    "none" = rep(1, length(x)),
    "1/y" = 1 / abs(fitted),
    "1/y2" = 1 / fitted^2,
    "1/x" = 1 / abs(to_column(x)),
    "1/x2" = 1 / to_column(x)^2,
    "1/sd2" = rep(if (is.nan(u$sd) || u$sd <= 0) NaN else 1 / u$sd^2, length(x)))
  s2 / w * row_n / u$n
}

.icheck <- new.env()
for (nm in c("closed", "roots", "fieller", "drc")) .icheck[[nm]] <- 0L

# One unknown. `std`: the lowest and highest standard on the model's X. `floor_zero`: no X
# below 0 is given (a linear X axis whose standards are all 0 or more).
interpolate <- function(model, curve, u, std, weighting, row_n, extrapolate, x_is_log) {
  on_log <- model$log_x && !x_is_log
  to_column <- if (on_log) function(x) 10^x else identity
  floor_zero <- !model$log_x && std[1] >= 0
  width <- std[2] - std[1]
  win <- c(std[1] - width, std[2] + width)
  g <- function(x) suppressWarnings(curve$f(x)) - u$y   # NaN where the curve has no value
  all_x <- crossings(g, win[1], win[2])
  # At a standard's own X, to rounding, is inside.
  inside <- all_x >= std[1] - 1e-9 * width & all_x <= std[2] + 1e-9 * width
  check_solutions(model, curve$p, u$y, all_x, win)
  out <- list(status = STATUS[["no_x"]], x = NaN, lower = NaN, upper = NaN, solutions = double())
  if (sum(inside) > 1L) {
    out$status <- STATUS[["several"]]
    out$solutions <- to_column(all_x[inside])
    return(out)
  }
  if (sum(inside) == 1L) {
    x0 <- all_x[inside]
    out$status <- STATUS[["ok"]]
  } else if (length(all_x)) {
    low <- all_x[all_x < std[1]]
    high <- all_x[all_x > std[2]]
    if (length(low) && length(high)) {
      out$status <- STATUS[["both_sides"]]
      return(out)
    }
    x0 <- if (length(low)) max(low) else min(high)      # the nearest to the standards
    out$status <- if (length(low)) STATUS[["below"]] else STATUS[["above"]]
    if (!extrapolate || (floor_zero && x0 < 0)) return(out)
  } else {
    return(out)
  }
  out$x <- to_column(x0)
  if (curve$df <= 0) return(out)
  # Inside the interval: |curve - Y| <= t * sqrt(var of the unknown's mean + var of the curve).
  d <- function(x) {
    fx <- suppressWarnings(curve$f(x))
    a <- unknown_variance(curve$s2, weighting, u, x, fx, row_n, to_column)
    b <- suppressWarnings(curve$var(x))
    # 1/SD² with the SD of the unknown's own readings: Welch-Satterthwaite df.
    df <- if (weighting == "1/sd2" && is.finite(u$sd_df)) (a + b)^2 / (a^2 / u$sd_df + b^2 / curve$df)
          else rep(curve$df, length(x))
    qt(0.975, df)^2 * (a + b) - (fx - u$y)^2
  }
  if (!is.finite(d(x0))) return(out)
  stopifnot(d(x0) > 0)
  from <- if (floor_zero) max(win[1], 0) else win[1]
  left <- if (x0 > from) crossings(d, from, x0) else double()
  right <- if (x0 < win[2]) crossings(d, x0, win[2]) else double()
  if (length(left)) out$lower <- to_column(max(left))
  else if (floor_zero && win[1] <= 0) out$lower <- 0     # the interval reaches 0 and stops there
  if (length(right)) out$upper <- to_column(min(right))
  if (model$name == "linear" && weighting == "none") {
    check_fieller(curve, u$n / row_n, u$y, out, c(from, win[2]), floor_zero && win[1] <= 0)
  }
  out
}

# The solutions against the inverse of the equation (4PL, 5PL, exponential decay) or the
# roots of the polynomial (polyroot).
check_solutions <- function(model, p, y, all_x, win) {
  if (!is.null(model$inverse)) {
    x <- model$inverse(p, y)
    if (is.nan(x) || x < win[1] || x > win[2]) stopifnot(length(all_x) == 0L)
    else stopifnot(length(all_x) == 1L, near(x, all_x, tolerance = 1e-9, scale = diff(win)))
    .icheck$closed <- .icheck$closed + 1L
  } else if (!is.null(model$roots)) {
    x <- model$roots(p, y)
    x <- x[x >= win[1] & x <= win[2]]
    stopifnot(length(x) == length(all_x), near(x, all_x, tolerance = 1e-7, scale = diff(win)))
    .icheck$roots <- .icheck$roots + 1L
  }
}

# A straight line without weighting: the limits solve a quadratic (Fieller's theorem).
check_fieller <- function(curve, m, y, out, win, floor_zero) {
  b0 <- curve$p[["b0"]]
  b1 <- curve$p[["b1"]]
  t2 <- qt(0.975, curve$df)^2
  v <- function(x) curve$var(x)                # v0 + 2 v01 x + v11 x²
  v0 <- v(0)
  v11 <- (v(1) + v(-1)) / 2 - v0
  v01 <- (v(1) - v(-1)) / 4
  a <- b1^2 - t2 * v11
  b <- 2 * (b1 * (b0 - y) - t2 * v01)
  c <- (b0 - y)^2 - t2 * (v0 + curve$s2 / m)
  if (a <= 0) return(invisible())              # the slope is not significant: no finite interval
  lims <- (-b + c(-1, 1) * sqrt(b^2 - 4 * a * c)) / (2 * a)
  if (floor_zero) lims[1] <- max(lims[1], 0)
  lims[lims < win[1] | lims > win[2]] <- NaN
  stopifnot(near(c(out$lower, out$upper), lims, tolerance = 1e-7, scale = diff(win)))
  .icheck$fieller <- .icheck$fieller + 1L
}

# 4PL and 5PL without weighting, one series, every parameter free: X from
# drc::ED(type = "absolute") on drc's own fit of the same points. drc stops at a relative
# change of 1e-7, so the two agree to about 1e-4.
check_drc <- function(model, p, unknowns, results) {
  fct <- if (model$name == "4pl") drc::LL.4() else drc::LL.5()
  d <- data.frame(conc = 10^p$x, y = p$y)
  fit <- drc::drm(y ~ conc, data = d, fct = fct)
  for (i in seq_along(unknowns)) {
    if (results[[i]]$status != STATUS[["ok"]]) next
    ed <- drc::ED(fit, unknowns[[i]]$y, type = "absolute", display = FALSE)[1, 1]
    if (!near(results[[i]]$x, ed, tolerance = 1e-3)) {
      stop("drc::ED gives ", signif(ed, 8), " against ", signif(results[[i]]$x, 8))
    }
    .icheck$drc <- .icheck$drc + 1L
  }
}
