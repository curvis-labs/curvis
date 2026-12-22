# Weighted curve fits and fit diagnostics (step 9.4): the weighting choices, weighted
# least squares on top of the global fit of R/global_fit.R (one series is a global fit
# with S = 1), the runs test, the replicates test and the normality tests of the
# residuals. scripts/weighted_fit.R has the definitions in its header.
#
# Needs R/nonlinear.R, R/global_fit.R and R/normality.R.

WEIGHTINGS <- c("none", "1/y", "1/y2", "1/x", "1/x2", "1/sd2")
FITTED_Y_WEIGHTINGS <- c("1/y", "1/y2")

# --- Points --------------------------------------------------------------------------

# The points of each series, with what weighting needs: the X of the model (log10 of
# the concentration for a log-X model), the X of the column (for 1/X and 1/X²), the row,
# and the SD of the row (from its replicates or from an Error column).
# `y`: a list of series, each a list of replicate columns. `error`: NULL or a list of
# one Error column (the SD of each row) per series. `means`: fit the mean of each row.
weighted_points <- function(model, x, y, error = NULL, means = FALSE, x_is_log = FALSE,
                            x_min = -Inf, x_max = Inf) {
  x <- as.double(x)
  lapply(seq_along(y), function(s) {
    reps <- lapply(y[[s]], as.double)
    stopifnot(all(lengths(reps) == length(x)))
    m <- matrix(unlist(reps), nrow = length(x))
    m[is.na(x) | x < x_min | x > x_max, ] <- NA
    if (model$log_x && !x_is_log) m[!is.na(x) & x < 0, ] <- NA
    row_n <- rowSums(!is.na(m))
    row_mean <- ifelse(row_n > 0, rowSums(m, na.rm = TRUE) / pmax(row_n, 1), NA)
    row_sd <- vapply(seq_len(nrow(m)), function(i) {
      v <- m[i, !is.na(m[i, ])]
      if (length(v) >= 2L) sd(v) else NaN
    }, double(1))
    if (!is.null(error)) {
      e <- as.double(error[[s]])
      stopifnot(length(e) == length(x))
      row_sd <- ifelse(is.na(e), NaN, e)
    }
    if (means) {
      keep <- which(row_n > 0)
      rows <- keep
      yy <- row_mean[keep]
    } else {
      idx <- which(!is.na(m))
      rows <- (idx - 1L) %% length(x) + 1L
      yy <- m[idx]
    }
    xc <- x[rows]
    list(x = if (model$log_x && !x_is_log) log10(xc) else xc, x_column = xc, y = yy,
         row = rows, sd = row_sd[rows])
  })
}

# Fixed weights (every choice except 1/Y and 1/Y²): NaN where a point cannot be
# weighted (X = 0 for 1/X or 1/X²; no SD, or SD = 0, for 1/SD²).
fixed_weights <- function(weighting, p) {
  w <- switch(weighting,
    "none" = rep(1, length(p$y)),
    "1/x" = 1 / abs(p$x_column),
    "1/x2" = 1 / p$x_column^2,
    "1/sd2" = 1 / p$sd^2,
    "1/y" = rep(1, length(p$y)),
    "1/y2" = rep(1, length(p$y)),
    stop("unknown weighting ", weighting))
  w[!is.finite(w) | w <= 0] <- NaN
  w
}

# Leaves out the points that cannot be weighted; returns the points and how many were
# left out in each series.
drop_unweighted <- function(pts, weighting) {
  left_out <- integer(length(pts))
  for (s in seq_along(pts)) {
    w <- fixed_weights(weighting, pts[[s]])
    bad <- is.nan(w)
    left_out[s] <- sum(bad)
    pts[[s]] <- lapply(pts[[s]], function(v) v[!bad])
    pts[[s]]$w_fixed <- w[!bad]
  }
  list(pts = pts, left_out = left_out)
}

# Weights from the curve, for 1/Y (1 / |Ycurve|) and 1/Y² (1 / Ycurve²).
curve_weights <- function(weighting, fitted) {
  if (weighting == "1/y") 1 / abs(fitted) else 1 / fitted^2
}

# --- The weighted fit ----------------------------------------------------------------

# A model on point indices: f(p, i) = sqrt(w[i]) f(p, x[i]), so that unweighted least
# squares of sqrt(w) y is the weighted least squares of y. `x` and `w` are for all
# points of all series together; the series' points are the indices into them.
sqrt_weighted_model <- function(model, x, w) {
  sw <- sqrt(w)
  list(name = model$name, params = model$params, log_x = FALSE,
       f = function(p, i) sw[i] * model$f(p, x[i]),
       grad = function(p, i) sw[i] * finite_or_zero(model$grad(p, x[i])),
       canonical = model$canonical,
       valid = if (!is.null(model$valid)) function(p, free, i) model$valid(p, free, x[i]),
       derived = list())
}

indexed_points <- function(pts, w) {
  sizes <- vapply(pts, function(p) length(p$y), integer(1))
  start <- cumsum(c(0L, sizes))
  lapply(seq_along(pts), function(s) {
    i <- if (sizes[s]) (start[s] + 1L):start[s + 1L] else integer()
    list(x = i, y = sqrt(w[i]) * pts[[s]]$y)
  })
}

all_of <- function(pts, name) unlist(lapply(pts, `[[`, name))

# The fitted values of every point, from S x params P.
fitted_all <- function(model, P, pts) {
  unlist(lapply(seq_along(pts), function(s) model$f(P[s, ], pts[[s]]$x)))
}

# A global fit with fixed weights `w` (all points): global_fit() on the sqrt-weighted
# model. Its RSS is the weighted RSS and its covariance s² (JᵀWJ)⁻¹.
fit_with_weights <- function(model, pts, w, shared, fixed, starts, lower, upper,
                             keep_nls = FALSE) {
  wm <- sqrt_weighted_model(model, all_of(pts, "x"), w)
  all_same <- all(vapply(pts, function(p) length(unique(p$y)) <= 1L, logical(1)))
  global_fit(wm, indexed_points(pts, w), shared, fixed, starts, lower, upper,
             keep_nls = keep_nls, all_same = all_same)
}

theta_change <- function(a, b, f) {
  se <- if (f$df > 0) sqrt(diag(f$rss / f$df * f$inv)) else abs(f$theta)
  max(abs(a$theta - b$theta) / pmax(abs(b$theta), se, 1e-300))
}

# The weighted fit (see the header of scripts/weighted_fit.R):
# - fixed weights: one weighted fit from every start;
# - 1/Y, 1/Y²: the unweighted fit from every start, then weighted fits, each from the
#   last one's parameters with the weights of its curve, until the parameters change by
#   less than 1e-10 of max(|value|, SE) (at most 100 rounds).
# Returns the fit (as global_fit) with w (the final weights) and rounds.
weighted_fit <- function(model, pts, weighting, shared, fixed, starts, lower = numeric(),
                         upper = numeric(), keep_nls = FALSE) {
  S <- length(pts)
  free <- setdiff(model$params, names(fixed))
  if (!(weighting %in% FITTED_Y_WEIGHTINGS)) {
    w <- all_of(pts, "w_fixed")
    f <- fit_with_weights(model, pts, w, shared, fixed, starts, lower, upper, keep_nls)
    f$w <- w
    f$rounds <- 0L
    return(f)
  }
  f <- fit_with_weights(model, pts, rep(1, length(all_of(pts, "y"))), shared, fixed,
                        starts, lower, upper)
  if (!f$ok) return(f)
  for (round in 1:100) {
    fitted <- fitted_all(model, f$P, pts)
    w <- curve_weights(weighting, fitted)
    if (any(!is.finite(w))) return(no_fit("the curve is 0 at a point, so it cannot be weighted"))
    g <- fit_with_weights(model, pts, w, shared, fixed, list(f$P), lower, upper)
    if (!g$ok) return(g)
    change <- theta_change(f, g, g)
    f <- g
    if (round > 1L && change <= 1e-10) {
      # The fixed point: the weights of the final curve are the weights it was fitted with.
      w_end <- curve_weights(weighting, fitted_all(model, f$P, pts))
      stopifnot(near(w_end, w, tolerance = 1e-8))
      if (keep_nls) f <- fit_with_weights(model, pts, w, shared, fixed, list(f$P), lower, upper, TRUE)
      f$w <- w
      f$rounds <- round
      return(f)
    }
  }
  no_fit("the weighted fit did not settle in 100 rounds")
}

# Cross-check of one series with fixed weights: nlsLM(weights = w) on the model itself
# from our optimum, and (a polynomial) lm(weights = w). Coefficients agree to 1e-6 of
# max(|value|, SE), SEs to 1e-4.
.wcheck <- new.env()
.wcheck$nls <- 0L
.wcheck$lm <- 0L
.wcheck$irls <- 0L

crosscheck_weighted <- function(case, model, pts, f, weighting) {
  if (length(pts) != 1L || !f$ok || f$df <= 0) return(invisible())
  p <- pts[[1]]
  free <- f$free
  se <- sqrt(diag(f$rss / f$df * f$inv))
  names(se) <- ifelse(names(se) %in% f$shared, names(se), sub("_1$", "", names(se)))
  agree <- function(theirs, their_se, what) {
    for (nm in free) {
      if (!near(f$P[1, nm], theirs[[nm]], tolerance = 1e-6, scale = max(abs(f$P[1, nm]), se[[nm]]))) {
        stop(case, ": ", what, " disagrees on ", nm, ": ", signif(theirs[[nm]], 10),
             " against ", signif(f$P[1, nm], 10))
      }
      if (!near(se[[nm]], their_se[[nm]], tolerance = 1e-4)) {
        stop(case, ": ", what, " disagrees on the SE of ", nm)
      }
    }
  }
  fixed <- setdiff(model$params, free)
  env <- new.env(parent = globalenv())
  env$.mv <- function(x, ...) {
    q <- f$P[1, ]
    q[free] <- c(...)
    model$f(q, x)
  }
  formula <- as.formula(paste0("y ~ .mv(x, ", paste(free, collapse = ", "), ")"), env = env)
  d <- data.frame(x = p$x, y = p$y)
  if (weighting %in% FITTED_Y_WEIGHTINGS) {
    # Repeated nlsLM(weights =) fits from the unweighted curve, as GraphPad describes it.
    fit <- minpack.lm::nlsLM(formula, data = d, start = as.list(f$P[1, free]),
                             control = minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, maxiter = 1000))
    for (i in 1:200) {
      old <- coef(fit)
      d$w <- curve_weights(weighting, fitted(fit))
      fit <- minpack.lm::nlsLM(formula, data = d, start = as.list(coef(fit)), weights = w,
                               control = minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, maxiter = 1000))
      if (max(abs(coef(fit) - old) / pmax(abs(old), 1e-300)) < 1e-13) break
    }
    cf <- summary(fit)$coefficients
    q <- f$P[1, ]
    q[free] <- coef(fit)
    q <- model$canonical(q, free)
    agree(q, setNames(cf[, 2], free), "repeated nlsLM")
    .wcheck$irls <- .wcheck$irls + 1L
  } else {
    d$w <- f$w
    fit <- minpack.lm::nlsLM(formula, data = d, start = as.list(f$P[1, free]), weights = w,
                             control = minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, maxiter = 1000))
    cf <- summary(fit)$coefficients
    agree(setNames(cf[, 1], free), setNames(cf[, 2], free), "nlsLM(weights =)")
    .wcheck$nls <- .wcheck$nls + 1L
  }
  if (grepl("^(linear|polynomial)", model$name) && !length(fixed)) {
    degree <- length(model$params) - 1L
    d$w <- f$w
    fit <- lm(y ~ poly(x, degree, raw = TRUE), data = d, weights = w)
    cf <- summary(fit)$coefficients
    agree(setNames(cf[, 1], model$params), setNames(cf[, 2], model$params), "lm(weights =)")
    .wcheck$lm <- .wcheck$lm + 1L
  }
}

# Weighted R² of each series (GraphPad Prism 6 and later): 1 - wRSS / wTSS, wTSS about
# the weighted mean, with the final weights.
weighted_r_squared <- function(model, f, pts) {
  vapply(seq_along(pts), function(s) {
    p <- pts[[s]]
    if (!length(p$y)) return(NaN)
    w <- f$w_series[[s]]
    r <- p$y - model$f(f$P[s, ], p$x)
    m <- sum(w * p$y) / sum(w)
    tss <- sum(w * (p$y - m)^2)
    if (tss > 0) 1 - sum(w * r^2) / tss else NaN
  }, double(1))
}

split_by_series <- function(v, pts) {
  sizes <- vapply(pts, function(p) length(p$y), integer(1))
  start <- cumsum(c(0L, sizes))
  lapply(seq_along(pts), function(s) if (sizes[s]) v[(start[s] + 1L):start[s + 1L]] else double())
}

# --- Diagnostics ---------------------------------------------------------------------

# The P value of the runs test: P(R <= runs) for n_a points above and n_b below the
# curve in random order (Wald-Wolfowitz, exact).
runs_p <- function(runs, na, nb) {
  n <- na + nb
  total <- lchoose(n, na)
  prob <- function(r) {
    if (r < 2) return(0)
    if (r %% 2 == 0) {
      k <- r / 2
      if (k > na || k > nb) return(0)
      log(2) + lchoose(na - 1, k - 1) + lchoose(nb - 1, k - 1) - total
    } else {
      k <- (r - 1) / 2
      a <- if (k <= na - 1 && k - 1 <= nb - 1 && k >= 1) exp(lchoose(na - 1, k) + lchoose(nb - 1, k - 1) - total) else 0
      b <- if (k - 1 <= na - 1 && k <= nb - 1 && k >= 1) exp(lchoose(na - 1, k - 1) + lchoose(nb - 1, k) - total) else 0
      return(log(a + b))
    }
  }
  p <- 0
  for (r in 2:runs) {
    p <- p + exp(prob(r))
  }
  min(p, 1)
}

# Brute force over every order of n_a signs + and n_b signs - (small n only).
runs_p_brute <- function(runs, na, nb) {
  n <- na + nb
  pos <- combn(n, na)
  count <- 0
  for (j in seq_len(ncol(pos))) {
    s <- rep(-1, n)
    s[pos[, j]] <- 1
    if (1 + sum(diff(s) != 0) <= runs) count <- count + 1
  }
  count / ncol(pos)
}

.runs_checks <- new.env()
.runs_checks$brute <- 0L

# Runs test of one series: on the weighted mean residual at each distinct X, in
# increasing X. A mean residual that, times the square root of the mean weight at its
# X, is within 1e-9 of the RMS weighted residual of 0 is on the curve and left out.
runs_test <- function(x, r, w) {
  none <- list(runs_n_above = NaN, runs_n_below = NaN, runs = NaN, runs_expected = NaN,
               runs_p = NaN)
  if (!length(r)) return(none)
  xs <- sort(unique(x))
  mr <- vapply(xs, function(v) sum((w * r)[x == v]) / sum(w[x == v]), double(1))
  mw <- vapply(xs, function(v) mean(w[x == v]), double(1))
  rms <- sqrt(mean(w * r^2))
  s <- sign(mr)
  s[abs(mr) * sqrt(mw) <= 1e-9 * rms] <- 0
  s <- s[s != 0]
  na <- sum(s > 0)
  nb <- sum(s < 0)
  out <- list(runs_n_above = na, runs_n_below = nb, runs = NaN, runs_expected = NaN,
              runs_p = NaN)
  if (na == 0 || nb == 0) return(out)
  runs <- 1 + sum(diff(s) != 0)
  out$runs <- runs
  out$runs_expected <- 2 * na * nb / (na + nb) + 1
  out$runs_p <- runs_p(runs, na, nb)
  if (choose(na + nb, na) <= 2e5) {
    stopifnot(near(out$runs_p, runs_p_brute(runs, na, nb), tolerance = 1e-12))
    .runs_checks$brute <- .runs_checks$brute + 1L
  }
  out
}

.lof_checks <- new.env()
.lof_checks$lm <- 0L

# Replicates test (lack of fit) of one fit: the points grouped by series and X.
replicates_test <- function(pts, r_all, w_all, k, wrss) {
  none <- list(sd_replicates = NaN, df_replicates = NaN, sd_lack_of_fit = NaN,
               df_lack_of_fit = NaN, lof_f = NaN, lof_p = NaN)
  group <- unlist(lapply(seq_along(pts), function(s) paste(s, format(pts[[s]]$x_column, digits = 17))))
  y_all <- all_of(pts, "y")
  n <- length(y_all)
  if (!n) return(none)
  g <- factor(group)
  groups <- nlevels(g)
  df_pure <- n - groups
  df_lof <- groups - k
  if (df_pure <= 0 || df_lof <= 0) return(modifyList(none, list(df_replicates = df_pure, df_lack_of_fit = df_lof)))
  gm <- tapply(w_all * y_all, g, sum) / tapply(w_all, g, sum)
  ss_pure <- sum(w_all * (y_all - gm[as.integer(g)])^2)
  # lm on the groups gives the same pure-error sum of squares.
  ss_lm <- deviance(lm(y ~ 0 + g, data = data.frame(y = y_all, g = g, w = w_all), weights = w))
  stopifnot(near(ss_lm, ss_pure, tolerance = 1e-9, scale = max(ss_pure, 1e-300)))
  .lof_checks$lm <- .lof_checks$lm + 1L
  ss_lof <- wrss - ss_pure
  out <- list(sd_replicates = sqrt(ss_pure / df_pure), df_replicates = df_pure,
              sd_lack_of_fit = sqrt(max(ss_lof, 0) / df_lof), df_lack_of_fit = df_lof,
              lof_f = NaN, lof_p = NaN)
  if (ss_pure > 0) {
    out$lof_f <- (max(ss_lof, 0) / df_lof) / (ss_pure / df_pure)
    out$lof_p <- pf(out$lof_f, df_lof, df_pure, lower.tail = FALSE)
  }
  out
}

# Normality tests of the weighted residuals (R/normality.R).
residual_normality <- function(v) {
  sw <- shapiro_wilk(v)
  dp <- dagostino_pearson(v)
  ad <- anderson_darling(v)
  ks <- lilliefors(v)
  list(sw_status = sw$status, sw_w = sw$w, sw_p = sw$p,
       dp_status = dp$status, dp_k2 = dp$k2, dp_p = dp$p,
       ad_status = ad$status, ad_a = ad$a, ad_p = ad$p,
       ks_status = ks$status, ks_d = ks$d, ks_p = ks$p)
}

NORMALITY_KINDS <- c(sw_status = "exact", sw_w = "statistic", sw_p = "p_value",
                     dp_status = "exact", dp_k2 = "statistic", dp_p = "p_value",
                     ad_status = "exact", ad_a = "statistic", ad_p = "p_value",
                     ks_status = "exact", ks_d = "statistic", ks_p = "p_value")
