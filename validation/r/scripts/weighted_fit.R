# Weighting and fit diagnostics (step 9.4): weighted curve fits, the residuals, the runs
# test, the replicates test (lack of fit) and the normality tests of the residuals.
#
# Curvis: curvis.analysis.fit (to be written once this script is reviewed).
#
# Decisions (confirmed by the project owner, Dec 21, 2026):
# - Points: each replicate is a point (as today); an option fits the mean of each row
#   instead (one point per row, n = rows with at least one value).
# - Weighting: none, 1/Y, 1/Y², 1/X, 1/X² or 1/SD².
# - 1/Y and 1/Y² weight by the Y of the fitted curve, as GraphPad Prism (5.02 and
#   later) does, by repeated weighted fits (below; the reference was changed from the
#   minimum of sum(((y - f)/f)^2) after checking GraphPad's description).
#
# Weights w of each point:
# - none: 1.
# - 1/X, 1/X²: 1 / |X|, 1 / X², X in the units of the X column (the concentration for a
#   4PL fitted on log10 of it). A point with X = 0 cannot be weighted and is left out.
# - 1/SD²: SD of the point's row: the sample SD (n - 1) of the row's replicate values in
#   that series, or the row's value in an Error column (taken as an SD). Each replicate
#   of a row has its row's weight; a fitted mean has it too. A row with no SD (one value,
#   or a missing Error value) or SD = 0 cannot be weighted: its points are left out.
#   The fixtures give the number of points left out (left_out, per series).
# - 1/Y: 1 / |Ycurve|; 1/Y²: 1 / Ycurve², Ycurve the fitted curve at the point's X.
#   These weights depend on the fit. As GraphPad describes it: the first fit is
#   unweighted; then each round fits with the weights of the last round's curve, held
#   fixed, from the last round's parameters, until no parameter changes by more than
#   1e-10 of max(|value|, SE) (at most 100 rounds, else no fit). The result is the fixed
#   point: a weighted least-squares fit whose weights are those of its own curve (the
#   script checks this to 1e-8). It is not the minimum of sum((y - f)² / f²), which
#   counts the weights' dependence on the parameters, nor nlme::gnls(weights =
#   varPower()), which maximises a likelihood; both give other numbers. A curve that is
#   0 at a point gives no fit.
#
# The weighted fit (fixed weights): minimise wRSS = sum w (y - f)², by nlsLM on
# sqrt(w) y and sqrt(w) f (the same problem), with the multi-start, polish and checks of
# R/global_fit.R; one series is a global fit with S = 1. Then:
# - df = n - number of fitted values (n counts the points that were weighted);
#   s² = wRSS / df; covariance s² (JᵀWJ)⁻¹; CI = estimate -/+ qt(0.975, df) SE;
#   Sy.x = sqrt(wRSS / df); band: fitted value -/+ qt(0.975, df) sqrt(g C gᵀ).
#   Weights are relative: multiplying them all by a constant changes nothing.
# - R² (GraphPad Prism 6 and later): 1 - wRSS / wTSS, wTSS = sum w (y - ȳw)², ȳw the
#   weighted mean, per series, with the final weights. Without weighting it is the
#   usual R².
# - rss in the fixtures is wRSS. Comparing fits (step 9.3) uses wRSS in the F test and
#   AICc. With 1/Y or 1/Y² the null and the alternative each have their own weights.
# Cross-checks: for one series, nlsLM(weights = w) on the model itself (fixed weights),
# or repeated nlsLM(weights = ) fits from the unweighted fit (1/Y, 1/Y²), give the same
# parameters (1e-6 of max(|value|, SE)) and SEs (1e-4); polynomials also lm(weights =).
# A case with every weight equal must give the unweighted fit (checked).
#
# Residuals: residual = y - Ycurve; weighted residual = sqrt(w) (y - Ycurve), which
# GraphPad Prism tabulates and plots for weighted fits (equal to the residual without
# weighting). One per point, in the order of the points: replicate column by column,
# row by row (rows with fitted means). The residual plot draws them against X.
#
# Runs test (per series): the points are taken in increasing X; at each distinct X the
# weighted mean residual sum(w r) / sum(w) (one value per X, so replicates count once, as
# GraphPad Prism 4.01 and later). A mean residual m at an X whose mean weight is w̄ is on
# the curve, and left out, when |m| sqrt(w̄) <= 1e-9 times the RMS weighted residual. With n_a values above and n_b below the
# curve (both at least 1; otherwise no test), runs = 1 + the number of sign changes,
# expected runs = 2 n_a n_b / (n_a + n_b) + 1, and P = P(runs <= observed) under random
# order (Wald-Wolfowitz, exact; one-tailed, as Prism: a small P means too few runs).
# Checked by enumerating every order when there are at most 200,000.
#
# Replicates test (lack of fit, per fit): the points grouped by series and X value.
# SS_replicates = sum w (y - weighted mean of its group)², df_replicates = n - groups;
# SS_lack_of_fit = wRSS - SS_replicates, df_lack_of_fit = groups - number of fitted
# values. SD replicates = sqrt(SS_replicates / df), SD lack of fit = sqrt(SS_lof / df);
# F = (SS_lof / df_lof) / (SS_rep / df_rep), P its upper tail. No test unless both df are
# at least 1; no F when SS_replicates = 0. SS_replicates is checked against lm(y ~ group,
# weights = w).
#
# Normality of the residuals (per fit): the four tests of step 8.3 (R/normality.R) on
# the weighted residuals of every point, with their status codes.
#
# Fixtures:
# - weighted_fit: the fit outputs of the global fit of step 9.3 (one value per series),
#   with R² weighted, plus left_out, and for each point its X, Y, weight and fitted
#   value (fitted, at the parameter tolerance).
# - fit_diagnostics (one per weighted_fit case without a comparison that has a fit):
#   inputs are those points, weights and fitted values and the number of fitted values;
#   expected are the residuals, weighted residuals, runs test, replicates test and
#   normality tests. A residual is the difference of two nearly equal numbers, so it is
#   known only to the precision of the fit; checking the tests on R's own fitted values
#   holds them to the tolerance of a statistic.

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "global_fit.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "normality.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "weighted_fit.R"), local = TRUE)

# --- Models (as scripts/global_fit.R) ------------------------------------------------

four_pl <- list(
  name = "4pl",
  params = c("bottom", "top", "log_ec50", "hill_slope"),
  log_x = TRUE,
  f = function(p, xl) {
    b <- p[["bottom"]]; t <- p[["top"]]; l <- p[["log_ec50"]]; h <- p[["hill_slope"]]
    y <- b + (t - b) / (1 + 10^((l - xl) * h))
    y[is.infinite(xl)] <- if (h > 0) b else if (h < 0) t else (b + t) / 2
    y
  },
  grad = function(p, xl) {
    b <- p[["bottom"]]; t <- p[["top"]]; l <- p[["log_ec50"]]; h <- p[["hill_slope"]]
    u <- 10^((l - xl) * h)
    g <- 1 / (1 + u)
    w <- u * LN10 / (1 + u)^2
    out <- cbind(bottom = 1 - g, top = g, log_ec50 = -(t - b) * w * h,
                 hill_slope = -(t - b) * w * (l - xl))
    lim <- is.infinite(xl)
    if (any(lim)) {
      out[lim, ] <- matrix(c(as.double(h > 0), as.double(h < 0), 0, 0), nrow = sum(lim),
                           ncol = 4, byrow = TRUE)
      if (h == 0) out[lim, 1:2] <- 0.5
    }
    out
  },
  canonical = function(p, free) {
    if (all(c("bottom", "top", "hill_slope") %in% free) && p[["top"]] < p[["bottom"]]) {
      p[c("bottom", "top", "hill_slope")] <- c(p[["top"]], p[["bottom"]], -p[["hill_slope"]])
    }
    p
  },
  derived = list(list(name = "ec50", from = "log_ec50", map = function(l) 10^l))
)

exp_decay <- list(
  name = "exp_decay",
  params = c("y0", "plateau", "k"),
  log_x = FALSE,
  f = function(p, x) p[["plateau"]] + (p[["y0"]] - p[["plateau"]]) * exp(-p[["k"]] * x),
  grad = function(p, x) {
    e <- exp(-p[["k"]] * x)
    cbind(y0 = e, plateau = 1 - e, k = -(p[["y0"]] - p[["plateau"]]) * x * e)
  },
  canonical = function(p, free) p,
  derived = list(
    list(name = "span", value = function(p) p[["y0"]] - p[["plateau"]],
         linear = c(y0 = 1, plateau = -1)),
    list(name = "half_life", from = "k", map = function(k) log(2) / k, reciprocal = TRUE),
    list(name = "tau", from = "k", map = function(k) 1 / k, reciprocal = TRUE)
  )
)

# Linear regression (degree 1) and polynomials: Y = b0 + b1 X + ... + bd X^d, the
# coefficients of scripts/linear_fit.R. Linear in the parameters, so the global fit is
# ordinary least squares; it goes through the same code and is cross-checked with lm().
polynomial <- function(degree) {
  params <- paste0("b", 0:degree)
  list(
    name = if (degree == 1L) "linear" else paste0("polynomial_", degree),
    params = params,
    log_x = FALSE,
    f = function(p, x) drop(outer(x, 0:degree, `^`) %*% p[params]),
    grad = function(p, x) {
      m <- outer(x, 0:degree, `^`)
      colnames(m) <- params
      m
    },
    canonical = function(p, free) p,
    derived = list()
  )
}


# --- Fixtures ------------------------------------------------------------------------

empty_object <- function() structure(list(), names = character())
named_scalars <- function(v) {
  if (length(v)) lapply(as.list(v), function(x) scalar(as.double(x))) else empty_object()
}

truth_matrix <- function(model, truth, S) {
  if (is.null(dim(truth))) {
    truth <- matrix(truth[model$params], nrow = S, ncol = length(model$params), byrow = TRUE,
                    dimnames = list(NULL, model$params))
  }
  truth[, model$params, drop = FALSE]
}

per_series <- function(v, S) if (S == 1L) v else v

# One fixture. `y`: a list of series, each a list of replicate columns. `error`: NULL
# or one Error column per series. `compare`: NULL, "all" or a parameter name (step 9.3).
weighted_case <- function(model, case, description, x, y, weighting = "none", error = NULL,
                          means = FALSE, shared = character(), compare = NULL, truth,
                          fixed = numeric(), x_is_log = FALSE, x_min = -Inf, x_max = Inf,
                          at, scale = numeric(), relative = character(), expect_fit = TRUE,
                          expect_other = expect_fit, same_as_unweighted = FALSE) {
  stopifnot(weighting %in% WEIGHTINGS, is.list(y), all(shared %in% model$params))
  S <- length(y)
  free <- setdiff(model$params, names(fixed))
  raw <- weighted_points(model, x, y, error, means, x_is_log, x_min, x_max)
  dropped <- drop_unweighted(raw, weighting)
  pts <- dropped$pts
  at_f <- if (model$log_x && !x_is_log) log10(as.double(at)) else as.double(at)
  fits <- list()
  if (is.null(compare)) {
    fits$fit <- shared
  } else if (identical(compare, "all")) {
    fits$null <- free
    fits$alt <- shared
  } else {
    fits$null <- union(shared, compare)
    fits$alt <- setdiff(shared, compare)
  }
  expected <- list(left_out = dropped$left_out)
  kinds <- c(left_out = "exact")
  results <- list()
  tm <- truth_matrix(model, truth, S)
  tm[, names(fixed)] <- rep(fixed, each = S)
  for (role in names(fits)) {
    sh <- intersect(model$params, fits[[role]])
    starts <- global_starts(tm, scale, relative)
    for (i in seq_along(starts)) starts[[i]][, names(fixed)] <- rep(fixed, each = S)
    keep_nls <- !is.null(compare) && !(weighting %in% FITTED_Y_WEIGHTINGS)
    f <- if (sum(vapply(pts, function(p) length(p$y), integer(1))) == 0L) no_fit("no points")
         else weighted_fit(model, pts, weighting, sh, fixed, starts, keep_nls = keep_nls)
    want <- if (role == "null") expect_other else expect_fit
    if (!f$ok) message(sprintf("  weighted_fit/%s (%s): no fit (%s)", case, role, f$reason))
    if (isTRUE(f$ok) != want) stop(case, " (", role, "): fit_ok is ", isTRUE(f$ok))
    if (f$ok) {
      f$w_series <- split_by_series(f$w, pts)
      crosscheck_weighted(case, model, pts, f, weighting)
      if (same_as_unweighted) {
        u <- weighted_fit(model, lapply(pts, function(p) modifyList(p, list(w_fixed = rep(1, length(p$y))))),
                          "none", sh, fixed, starts)
        stopifnot(u$ok, near(unname(u$theta), unname(f$theta), tolerance = 1e-8))
      }
    }
    pre <- if (role == "fit") "" else paste0(role, "_")
    o <- global_outputs(model, f, pts, at_f, free, pre, S)
    if (f$ok) o$out[[paste0(pre, "r_squared")]] <- weighted_r_squared(model, f, pts)
    o$out[[paste0(pre, "rounds")]] <- NULL
    expected <- c(expected, o$out)
    kinds <- c(kinds, o$kinds)
    results[[role]] <- f
  }
  if (!is.null(compare)) {
    cmp <- compare_outputs(results$null, results$alt)
    expected <- c(expected, cmp$out)
    kinds <- c(kinds, cmp$kinds)
    message(sprintf("  weighted_fit/%s: F = %.4g, P = %.4g, AICc difference = %.4g", case,
                    cmp$out$f, cmp$out$p_value, cmp$out$aicc_difference))
  } else {
    f <- results$fit
    diag <- diagnostics(model, f, pts, S, case, description)
    expected <- c(expected, diag$out)
    kinds <- c(kinds, diag$kinds)
  }

  inputs <- list(model = if (is.null(model$equation)) model$name else "user",
                 x = as.double(x), y = lapply(y, function(s) lapply(s, as.double)))
  if (!is.null(error)) inputs$error <- lapply(error, as.double)
  if (model$log_x) inputs$x_is_log <- scalar(x_is_log)
  inputs <- c(inputs, list(
    weighting = weighting, means = scalar(means),
    fixed = named_scalars(fixed), shared = as.list(intersect(model$params, shared)),
    compare = if (is.null(compare)) "" else compare,
    x_min = scalar(as.double(x_min)), x_max = scalar(as.double(x_max)), at = as.double(at)))
  if (!is.null(model$equation)) {
    inputs <- c(inputs, list(equation = model$equation, parameters = as.list(model$params)))
  }
  write_fixture(
    analysis = "weighted_fit", case = case, description = description, inputs = inputs,
    expected = expected, kinds = kinds[names(expected)],
    packages = c("stats", "minpack.lm")
  )
}

# Points, weights, residuals and the diagnostics of a fit (one value or vector per series
# where marked).
diagnostics <- function(model, f, pts, S, case, description) {
  out <- list()
  kinds <- character()
  add <- function(name, value, kind) {
    out[[name]] <<- value
    kinds[[name]] <<- kind
  }
  ok <- isTRUE(f$ok)
  nan_list <- function() lapply(pts, function(p) rep(NaN, length(p$y)))
  add("point_x", lapply(pts, function(p) p$x_column), "exact")
  add("point_y", lapply(pts, function(p) p$y), "exact")
  fitted <- ws <- nan_list()
  if (ok) {
    for (s in seq_len(S)) {
      fitted[[s]] <- model$f(f$P[s, ], pts[[s]]$x)
      ws[[s]] <- f$w_series[[s]]
    }
  }
  add("weights", ws, "parameter")
  add("fitted", fitted, "parameter")
  if (ok) diagnostics_fixture(case, description, pts, fitted, ws, f$k)
  list(out = out, kinds = kinds)
}

# The diagnostics of a fit, as a fixture of their own (analysis fit_diagnostics) whose
# inputs are the fit's points, fitted values and weights: the residuals are differences
# of nearly equal numbers, known only to the precision of the fit (parameter tolerance),
# so the tests are checked on R's own fitted values, at the tolerance of a statistic.
diagnostics_fixture <- function(case, description, pts, fitted, ws, k) {
  S <- length(pts)
  out <- list()
  kinds <- character()
  add <- function(name, value, kind) {
    out[[name]] <<- value
    kinds[[name]] <<- kind
  }
  res <- lapply(seq_len(S), function(s) pts[[s]]$y - fitted[[s]])
  wres <- lapply(seq_len(S), function(s) sqrt(ws[[s]]) * res[[s]])
  add("residuals", res, "statistic")
  add("weighted_residuals", wres, "statistic")
  runs <- lapply(seq_len(S), function(s) runs_test(pts[[s]]$x_column, res[[s]], ws[[s]]))
  for (nm in names(runs[[1]])) {
    add(nm, vapply(runs, function(r) as.double(r[[nm]]), double(1)),
        if (nm == "runs_p") "p_value" else if (nm == "runs_expected") "statistic" else "exact")
  }
  wrss <- sum(unlist(ws) * unlist(res)^2)
  lof <- replicates_test(pts, unlist(res), unlist(ws), k, wrss)
  lof_kinds <- c(sd_replicates = "statistic", df_replicates = "exact",
                 sd_lack_of_fit = "statistic", df_lack_of_fit = "exact",
                 lof_f = "statistic", lof_p = "p_value")
  for (nm in names(lof_kinds)) add(nm, as.double(lof[[nm]]), lof_kinds[[nm]])
  nt <- residual_normality(unlist(wres))
  for (nm in names(NORMALITY_KINDS)) add(nm, as.double(nt[[nm]]), NORMALITY_KINDS[[nm]])
  inputs <- list(x = lapply(pts, function(p) as.double(p$x_column)),
                 y = lapply(pts, function(p) as.double(p$y)),
                 fitted = lapply(fitted, as.double), weights = lapply(ws, as.double),
                 fitted_values = scalar(as.integer(k)))
  write_fixture(
    analysis = "fit_diagnostics", case = case, description = description, inputs = inputs,
    expected = out, kinds = kinds[names(out)],
    packages = c("stats", "fBasics", "nortest")
  )
}

dr_case <- function(case, description, x, y, ..., truth = c(bottom = 0, top = 100,
                    log_ec50 = -7, hill_slope = 1)) {
  weighted_case(four_pl, case, description, x, y, truth = truth,
                at = c(1e-10, 1e-8, 1e-7, 1e-6, 1e-4),
                scale = c(bottom = 5, top = 5, log_ec50 = 0.3, hill_slope = 0.2), ...)
}
decay_case <- function(case, description, x, y, ..., truth) {
  weighted_case(exp_decay, case, description, x, y, truth = truth, at = c(0, 2, 5, 10, 20),
                scale = c(y0 = 10, plateau = 5), relative = "k", ...)
}
poly_case <- function(case, description, degree, x, y, ..., truth) {
  model <- polynomial(degree)
  weighted_case(model, case, description, x, y, truth = truth,
                at = seq(min(x, na.rm = TRUE), max(x, na.rm = TRUE), length.out = 5L),
                scale = setNames(rep(1, degree + 1L), model$params), ...)
}
user_case <- function(case, description, equation, x, y, ..., truth) {
  model <- user_model(equation)
  check_gradient(model, truth, x[x > 0], case)
  weighted_case(model, case, description, x, y, truth = truth,
                at = seq(min(x, na.rm = TRUE), max(x, na.rm = TRUE), length.out = 5L),
                relative = model$params, ...)
}

# Replicate columns around a curve: proportional noise (sd = cv * Y) or constant noise.
sim_cv <- function(fun, x, p, cv, reps = 3L) {
  lapply(seq_len(reps), function(i) {
    m <- fun(p, x)
    m * (1 + rnorm(length(x), sd = cv))
  })
}
sim_sd <- function(fun, x, p, sd, reps = 3L) {
  lapply(seq_len(reps), function(i) fun(p, x) + rnorm(length(x), sd = sd))
}
ll4 <- function(p, conc) four_pl$f(p, log10(conc))
decay <- function(p, x) exp_decay$f(p, x)
poly_f <- function(p, x) drop(outer(x, seq_along(p) - 1L, `^`) %*% p)

# --- Cases: exponential decay --------------------------------------------------------

tx <- seq(0, 20, by = 2)                              # 11 times, starting at 0
p_dec <- c(y0 = 1000, plateau = 50, k = 0.3)
y_dec <- list(sim_cv(decay, tx, p_dec, 0.08))
dec_args <- list(truth = p_dec)

decay_case("decay_none", "Exponential decay with noise proportional to Y (CV 8%), triplicates, no weighting.",
           tx, y_dec, truth = p_dec)
decay_case("decay_relative", "The same decay weighted by 1/Y² (relative weighting): the weights come from the curve.",
           tx, y_dec, weighting = "1/y2", truth = p_dec)
y_counts <- list(lapply(1:3, function(i) as.double(rpois(length(tx), decay(p_dec, tx)))))
decay_case("decay_poisson", "Radioactive counts (Poisson) decaying over time, weighted by 1/Y.",
           tx, y_counts, weighting = "1/y", truth = p_dec)
decay_case("decay_x2", "The decay weighted by 1/X²: the three points at X = 0 cannot be weighted and are left out.",
           tx, y_dec, weighting = "1/x2", truth = p_dec)
decay_case("decay_x", "The decay weighted by 1/X (points at X = 0 left out).",
           tx, y_dec, weighting = "1/x", truth = p_dec)
decay_case("decay_sd", "The decay weighted by 1/SD², the SD of each row's triplicates; each replicate a point.",
           tx, y_dec, weighting = "1/sd2", truth = p_dec)
decay_case("decay_sd_means", "The decay fitted to the row means, weighted by 1/SD² of the replicates.",
           tx, y_dec, weighting = "1/sd2", means = TRUE, truth = p_dec)
decay_case("decay_means", "The decay fitted to the row means without weighting.",
           tx, y_dec, means = TRUE, truth = p_dec)
decay_case("decay_relative_means", "The row means weighted by 1/Y².",
           tx, y_dec, weighting = "1/y2", means = TRUE, truth = p_dec)
decay_case("decay_relative_fixed_plateau", "1/Y² weighting with the plateau fixed at 50.",
           tx, y_dec, weighting = "1/y2", fixed = c(plateau = 50), truth = p_dec)
decay_case("decay_relative_x_range", "1/Y² weighting over X from 4 to 16 only.",
           tx, y_dec, weighting = "1/y2", x_min = 4, x_max = 16, truth = p_dec)

# --- Cases: dose-response (4PL) ------------------------------------------------------

conc <- c(0, 10^seq(-10, -5, by = 0.5))               # a 0 control and 11 concentrations
p_dr <- c(bottom = 5, top = 120, log_ec50 = -7.3, hill_slope = 0.9)
y_dr <- list(sim_cv(ll4, conc, p_dr, 0.07))
dr_case("dr_relative", "Dose-response with noise proportional to Y and a 0 control, weighted by 1/Y².",
        conc, y_dr, weighting = "1/y2", truth = p_dr)
dr_case("dr_poisson", "The dose-response weighted by 1/Y.", conc, y_dr, weighting = "1/y", truth = p_dr)
dr_case("dr_sd", "The dose-response weighted by 1/SD² of the triplicates.", conc, y_dr,
        weighting = "1/sd2", truth = p_dr)
dr_case("dr_x2", "The dose-response weighted by 1/X² of the concentration: the 0 control is left out.",
        conc, y_dr, weighting = "1/x2", truth = p_dr)
y_miss <- y_dr
y_miss[[1]][[2]][c(3, 9)] <- NA
y_miss[[1]][[3]][c(3, 5, 12)] <- NA
dr_case("dr_sd_missing", "1/SD² with missing values: row 3 keeps one value, so it has no SD and its point is left out; rows 5, 9 and 12 keep two.",
        conc, y_miss, weighting = "1/sd2", truth = p_dr)
y_tie <- y_dr
y_tie[[1]][[2]][6] <- y_tie[[1]][[1]][6]
y_tie[[1]][[3]][6] <- y_tie[[1]][[1]][6]
dr_case("dr_sd_zero", "1/SD² with one row of three equal values (SD 0): that row is left out.",
        conc, y_tie, weighting = "1/sd2", truth = p_dr)
y_one <- list(list(ll4(p_dr, conc) * (1 + rnorm(length(conc), sd = 0.05))))
err <- list(c(3, 3.5, 4, 5, 7, 9, 12, 14, 15, 16, 17, 17))
dr_case("dr_error_column", "One Y column with an Error column (SD) for each row, weighted by 1/SD².",
        conc, y_one, error = err, weighting = "1/sd2", truth = p_dr)
dr_case("dr_error_constant", "An Error column with the same SD in every row: the same fit as without weighting.",
        conc, y_one, error = list(rep(6, length(conc))), weighting = "1/sd2", truth = p_dr,
        same_as_unweighted = TRUE)
dr_case("dr_sd_no_replicates", "1/SD² with one Y column and no Error column: no row has an SD, so there is no fit.",
        conc, y_one, weighting = "1/sd2", truth = p_dr, expect_fit = FALSE)
y_flat <- list(sim_sd(function(p, x) rep(50, length(x)), conc, p_dr, 3))
dr_case("dr_relative_no_converge", "1/Y² on data with no dose-response: the fit cannot determine the curve.",
        conc, y_flat, weighting = "1/y2", truth = p_dr, expect_fit = FALSE)

# Two and three series: shared parameters and comparing fits with weights.
p_a <- c(bottom = 5, top = 120, log_ec50 = -7.6, hill_slope = 1)
p_b <- c(bottom = 5, top = 120, log_ec50 = -6.9, hill_slope = 1)
y_ab <- list(sim_cv(ll4, conc, p_a, 0.07), sim_cv(ll4, conc, p_b, 0.07))
tr_ab <- rbind(p_a, p_b)
dr_case("dr_shared_relative", "Two curves with Bottom, Top and Hill slope shared, weighted by 1/Y².",
        conc, y_ab, weighting = "1/y2", shared = c("bottom", "top", "hill_slope"), truth = tr_ab)
dr_case("dr_compare_ec50_relative", "Is the EC50 different between two curves, weighted by 1/Y²? (It is.)",
        conc, y_ab, weighting = "1/y2", shared = c("bottom", "top", "hill_slope"),
        compare = "log_ec50", truth = tr_ab)
dr_case("dr_compare_ec50_sd", "Is the EC50 different, weighted by 1/SD² of the triplicates?",
        conc, y_ab, weighting = "1/sd2", shared = c("bottom", "top", "hill_slope"),
        compare = "log_ec50", truth = tr_ab)
dr_case("dr_one_curve_relative", "Does one curve fit both, weighted by 1/Y²? (No.)",
        conc, y_ab, weighting = "1/y2", compare = "all", truth = tr_ab)

# --- Cases: lines and polynomials ----------------------------------------------------

xl <- c(1, 2, 3, 5, 8, 12, 17, 23, 30)
p_line <- c(b0 = 4, b1 = 2.5)
y_line <- list(sim_cv(poly_f, xl, p_line, 0.06))
poly_case("line_relative", "A line with noise proportional to Y, weighted by 1/Y².", 1L, xl, y_line,
          weighting = "1/y2", truth = p_line)
poly_case("line_sd", "A line weighted by 1/SD² of its triplicates.", 1L, xl, y_line,
          weighting = "1/sd2", truth = p_line)
poly_case("line_x", "A line weighted by 1/X.", 1L, xl, y_line, weighting = "1/x", truth = p_line)
p_quad <- c(b0 = 2, b1 = 3, b2 = -0.06)
y_quad <- list(sim_cv(poly_f, xl, p_quad, 0.05, reps = 2L))
poly_case("quadratic_x2", "A quadratic weighted by 1/X².", 2L, xl, y_quad, weighting = "1/x2",
          truth = p_quad)
poly_case("line_n2_relative", "Two points and a line weighted by 1/Y²: df = 0, the line goes through both.",
          1L, c(1, 3), list(list(c(5, 11))), weighting = "1/y2", truth = p_line)
decay_case("decay_constant_relative", "Every Y the same (40), weighted by 1/Y²: the data cannot determine the decay, so no fit.",
           tx, list(list(rep(40, length(tx)))), weighting = "1/y2", truth = p_dec, expect_fit = FALSE)

# --- Cases: a user-defined equation --------------------------------------------------

hill_eq <- "Bmax*X^nH/(Kd^nH + X^nH)"
xb <- c(0.5, 1, 2, 4, 8, 16, 32, 64)
p_hill <- c(Bmax = 1500, nH = 1.3, Kd = 6)
hill_fun <- function(p, x) p[["Bmax"]] * x^p[["nH"]] / (p[["Kd"]]^p[["nH"]] + x^p[["nH"]])
y_hill <- list(sim_cv(hill_fun, xb, p_hill, 0.06))
user_case("user_hill_relative", "Specific binding with a Hill slope (a user-defined equation), weighted by 1/Y².",
          hill_eq, xb, y_hill, weighting = "1/y2", truth = p_hill)
user_case("user_hill_sd", "The same binding data weighted by 1/SD².", hill_eq, xb, y_hill,
          weighting = "1/sd2", truth = p_hill)

# --- Cases: diagnostics --------------------------------------------------------------

xd <- 1:10
curved <- function(p, x) 10 + 8 * x - 0.5 * x^2
y_curved <- list(sim_sd(curved, xd, NULL, 1, reps = 3L))
poly_case("diag_line_to_curve", "A line fitted to curved data with triplicates: too few runs and a clear lack of fit.",
          1L, xd, y_curved, truth = c(b0 = 20, b1 = 2))
y_straight <- list(sim_sd(poly_f, xd, c(b0 = 3, b1 = 2), 1, reps = 3L))
poly_case("diag_line_good", "A line fitted to straight data with triplicates: runs and lack of fit unremarkable.",
          1L, xd, y_straight, truth = c(b0 = 3, b1 = 2))
y_unbal <- y_straight
y_unbal[[1]][[2]][c(2, 5, 7)] <- NA
y_unbal[[1]][[3]][c(2, 3, 5, 8, 9)] <- NA
poly_case("diag_unbalanced", "Straight data with unbalanced replicates (1 to 3 per X).",
          1L, xd, y_unbal, truth = c(b0 = 3, b1 = 2))
xz <- 1:16
y_zig <- list(list(3 + 2 * xz + 0.8 * (-1)^xz + rnorm(16, sd = 0.05)))
poly_case("diag_many_runs", "Residuals that alternate above and below the line: more runs than expected (P near 1); no replicates, so no replicates test.",
          1L, xz, y_zig, truth = c(b0 = 3, b1 = 2))
xs <- c(1, 2, 2, 3, 4, 4, 5, 6)
y_dupx <- list(list(c(2.1, 4.3, 3.7, 6.2, 7.9, 8.4, 9.8, 12.3)))
poly_case("diag_repeated_x", "Rows that repeat an X value: the replicates test groups them by X.",
          1L, xs, y_dupx, truth = c(b0 = 0, b1 = 2))
xn <- seq(0, 30, length.out = 40)
y_long <- list(list(decay(p_dec, xn) * (1 + rnorm(40, sd = 0.05))))
decay_case("diag_relative_40", "40 single points weighted by 1/Y²: the runs test beyond enumeration and all four normality tests.",
           xn, y_long, weighting = "1/y2", truth = p_dec)
poly_case("diag_quadratic_curve_relative", "A quadratic to the curved triplicates, weighted by 1/Y²: no lack of fit.",
          2L, xd, y_curved, weighting = "1/y2", truth = c(b0 = 10, b1 = 8, b2 = -0.5))

message(sprintf("  weighted_fit: %d nlsLM(weights =) checks, %d repeated-nlsLM checks, %d lm checks, %d runs enumerations, %d pure-error lm checks",
                .wcheck$nls, .wcheck$irls, .wcheck$lm, .runs_checks$brute, .lof_checks$lm))
