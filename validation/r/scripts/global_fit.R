# Shared parameters and comparing fits (step 9.3): one model fitted to several series at
# once with chosen parameters shared between them (global fitting), and the comparison
# of two such fits by the extra-sum-of-squares F test (the default, confirmed by the
# project owner, Dec 19, 2026) and by AICc.
#
# Curvis: curvis.analysis.fit (to be written once this script is reviewed).
#
# Models: the Hill 4PL of scripts/dose_response.R (on log10 X, Top >= Bottom), the
# one-phase exponential decay of scripts/exp_decay.R, and user-defined equations as in
# scripts/user_defined_fit.R (R/equations.R). Sharing works for every nonlinear fit,
# user-defined ones included (confirmed by the project owner, Dec 19, 2026).
#
# Global fit, its outputs and the two comparison methods: R/global_fit.R. In short:
# one least-squares problem over every point of every series; shared parameters have
# one value, separate ones a value per series; one s² and df for all series.
#
# The two questions (comparing is an option of each curve fit, confirmed by the
# project owner, Dec 19, 2026):
# - "Is <parameter> different between the series?" The alternative is the fit as set
#   with that parameter separate; the null is the same fit with it shared. Every other
#   parameter stays as set (shared, separate or fixed).
# - "Does one curve fit all the series?" The alternative is the fit as set; the null
#   shares every free parameter.
# With three or more series each question is one test over all series (df0 - df1 =
# S - 1 for one parameter), not a test per pair.
#
# Starts: as the built-in fits' fixtures, nlsLM runs from the true parameters and 24
# random perturbations of them (series by series), and the lowest RSS wins. For a
# user-defined equation the first start is the user's initial values, and the fit must
# reach the same minimum from them alone (as scripts/user_defined_fit.R). The initial
# values of a global fit: a rule is computed on the points of each series for a
# separate parameter, and on the points of all series together for a shared one; they
# are outputs (initial_values, one vector per series) so Curvis' rules are checked too.
#
# Fixture outputs:
# - Without a comparison: the fit as set (fit_ok, n, n_series, df, rss, each free
#   parameter with _se, _ci_lower, _ci_upper as one value per series, derived values
#   per series, r_squared per series, sy_x, band_fit / band_lower / band_upper as one
#   vector per series at `at`).
# - With a comparison: the same outputs for both fits, prefixed null_ and alt_, and the
#   comparison: rss_null, df_null, rss_alt, df_alt, f, dfn, dfd, p_value, prefer_alt_f,
#   aicc_null, aicc_alt, aicc_difference, probability_alt, prefer_alt_aicc (1 when the
#   alternative is preferred, 0 when not, NaN without a test).
#
# Linear regression and polynomials (scripts/linear_fit.R's coefficients b0 ... bd) can
# share coefficients too: comparing the slopes of lines is the F test of analysis of
# covariance. They are fitted by the same code; lm() on the same design checks them.
#
# Cross-checks: the F test against stats::anova() and the AIC difference against
# stats::AIC() of the two nlsLM fits (R/global_fit.R); for 4PL cases on concentrations,
# drc::drm() with curveid and pmodels (relTol 1e-12) must find the same shared fit:
# its RSS is never lower than ours, and where it is the same minimum (RSS within 1e-4)
# every parameter agrees to 1e-3 of max(|value|, SE) and drc::compParm() gives the
# same differences of the EC50s when they are separate. Where drc stops at a higher
# RSS (another local minimum, seen for null models that fit badly) it is counted.

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "global_fit.R"), local = TRUE)

# --- Models --------------------------------------------------------------------------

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

.drc <- new.env()
.drc$count <- 0L
.drc$local <- 0L

empty_object <- function() structure(list(), names = character())
named_scalars <- function(v) {
  if (length(v)) lapply(as.list(v), function(x) scalar(as.double(x))) else empty_object()
}

# Truth as an S x params matrix (a named vector is the same for every series).
truth_matrix <- function(model, truth, S) {
  if (is.null(dim(truth))) {
    truth <- matrix(truth[model$params], nrow = S, ncol = length(model$params), byrow = TRUE,
                    dimnames = list(NULL, model$params))
  }
  truth[, model$params, drop = FALSE]
}

# Initial values of a user-defined equation for a global fit (see the header).
global_initial <- function(model, initial, fixed, shared, pts) {
  all_x <- unlist(lapply(pts, `[[`, "x"))
  all_y <- unlist(lapply(pts, `[[`, "y"))
  t(vapply(pts, function(p) {
    v <- setNames(double(length(model$params)), model$params)
    for (nm in model$params) {
      if (nm %in% names(fixed)) {
        v[[nm]] <- fixed[[nm]]
        next
      }
      spec <- initial[[nm]]
      if (!is.list(spec)) {
        v[[nm]] <- spec
      } else if (nm %in% shared) {
        v[[nm]] <- spec$factor * rule_value(spec$rule, all_x, all_y)
      } else {
        v[[nm]] <- spec$factor * rule_value(spec$rule, p$x, p$y)
      }
    }
    v
  }, double(length(model$params))))
}

# A fit of the fixture, from every start, and (user-defined) the check that the initial
# values alone reach the same minimum.
fit_case <- function(model, case, pts, shared, fixed, starts, lower, upper, user_start) {
  f <- global_fit(model, pts, shared, fixed, starts, lower, upper, keep_nls = TRUE)
  if (!is.null(user_start)) {
    single <- global_fit(model, pts, shared, fixed, list(user_start), lower, upper)
    if (f$ok) {
      if (!single$ok) stop(case, ": no fit from the initial values alone (", single$reason, ")")
      se <- if (f$df > 0) sqrt(diag(f$rss / f$df * f$inv)) else abs(f$theta)
      # (An RSS at rounding level, as when the curves go through every point, is 0.)
      floor <- 1e-24 * sum(unlist(lapply(pts, `[[`, "y"))^2)
      same <- ((f$rss <= floor && single$rss <= floor) ||
               near(f$rss, single$rss, tolerance = 1e-10)) &&
        all(vapply(f$tn, function(nm) near(f$theta[[nm]], single$theta[[nm]], tolerance = 1e-7,
                                             scale = max(abs(f$theta[[nm]]), se[[nm]])),
                   logical(1)))
      if (!same) stop(case, ": the initial values alone reach another minimum: ", paste(signif(f$theta, 12), collapse = " "), " | ", paste(signif(single$theta, 12), collapse = " "), " rss ", f$rss, " ", single$rss)
    } else if (single$ok) {
      stop(case, ": no fit from all starts, but a fit from the initial values alone")
    }
  }
  f
}

# drc::drm() with the same sharing must find the same fit (4PL on concentrations).
drc_check <- function(case, x, y, shared, f, compare_ec50) {
  S <- length(y)
  d <- do.call(rbind, lapply(seq_len(S), function(s) {
    data.frame(conc = rep(as.double(x), times = length(y[[s]])),
               y = unlist(lapply(y[[s]], as.double)), series = factor(s, levels = seq_len(S)))
  }))
  d <- d[!is.na(d$conc) & !is.na(d$y) & d$conc >= 0, ]
  form <- function(p) if (p %in% shared) ~1 else ~series - 1
  # drc's LL.4: b = -Hill slope, c = Bottom, d = Top, e = EC50.
  fit <- tryCatch(drc::drm(y ~ conc, curveid = series, data = d, fct = drc::LL.4(), control = drc::drmc(relTol = 1e-12, maxIt = 2000),
                           pmodels = list(form("hill_slope"), form("bottom"), form("top"),
                                          form("log_ec50"))),
                  error = function(e) NULL)
  if (is.null(fit)) {
    message("  ", case, ": drc did not fit")
    return(invisible())
  }
  cf <- coef(fit)
  # drc's minimum is never lower; when it is higher, drc stopped in another (local)
  # minimum, which is counted and not compared.
  rss_drc <- sum(residuals(fit)^2)
  stopifnot(rss_drc >= f$rss * (1 - 1e-12))
  if (rss_drc > f$rss * (1 + 1e-4)) {
    message(sprintf("  %s: drc stopped at a higher RSS (%.8g against %.8g)", case, rss_drc, f$rss))
    .drc$local <- .drc$local + 1L
    return(invisible())
  }
  se <- if (f$df > 0) sqrt(diag(f$rss / f$df * f$inv)) else abs(f$theta)
  ours <- list(b = -f$P[, "hill_slope"], c = f$P[, "bottom"], d = f$P[, "top"],
               e = 10^f$P[, "log_ec50"])
  ours_par <- c(b = "hill_slope", c = "bottom", d = "top", e = "log_ec50")
  for (letter in names(ours)) {
    p <- ours_par[[letter]]
    keys <- grep(paste0("^", letter, ":"), names(cf), value = TRUE)
    theirs <- cf[keys]
    mine <- if (length(keys) == 1L) ours[[letter]][1] else ours[[letter]]
    idx <- if (p %in% shared) p else paste0(p, "_", seq_len(S))
    scale <- pmax(abs(mine), if (letter == "e") mine * LN10 * se[idx] else se[idx])
    for (i in seq_along(mine)) {
      if (!near(mine[i], unname(theirs[i]), tolerance = 1e-3, scale = scale[i])) {
        stop(case, ": drc disagrees on ", keys[i], ": ", signif(theirs[i], 8), " against ",
             signif(mine[i], 8))
      }
    }
  }
  if (compare_ec50 && S > 1) {
    cp <- drc::compParm(fit, "e", "-", display = FALSE)
    for (row in rownames(cp)) {
      ij <- as.integer(regmatches(row, gregexpr("[0-9]+", row))[[1]])
      stopifnot(length(ij) == 2L)
      mine <- ours$e[ij[1]] - ours$e[ij[2]]
      if (!near(mine, cp[row, 1], tolerance = 1e-3, scale = max(abs(mine), cp[row, 2]))) {
        stop(case, ": drc::compParm disagrees on EC50 ", row, ": ", signif(cp[row, 1], 8),
             " (SE ", signif(cp[row, 2], 4), ") against ", signif(mine, 8))
      }
    }
  }
  .drc$count <- .drc$count + 1L
}

# A polynomial global fit is linear least squares: lm() on the same design matrix (the
# Jacobian) must give the same coefficients (1e-8 of max(|value|, SE)) and RSS (1e-10).
.lm <- new.env()
.lm$count <- 0L
lm_check <- function(case, model, pts, f) {
  J <- global_jacobian(model, f$P, pts, f$free, f$shared, f$tn)
  y <- unlist(lapply(pts, `[[`, "y"))
  fit <- lm(y ~ 0 + J)
  cf <- setNames(unname(coef(fit)), f$tn)
  se <- if (f$df > 0) sqrt(diag(f$rss / f$df * f$inv)) else abs(f$theta)
  for (nm in f$tn) {
    if (!near(f$theta[[nm]], cf[[nm]], tolerance = 1e-8, scale = max(abs(cf[[nm]]), se[[nm]]))) {
      stop(case, ": lm disagrees on ", nm)
    }
  }
  stopifnot(near(sum(residuals(fit)^2), f$rss, tolerance = 1e-10,
                 scale = max(f$rss, 1e-20 * sum(y^2))))
  .lm$count <- .lm$count + 1L
}

# One fixture. `y` is a list of series, each a list of replicate columns.
# `compare`: NULL, "all" (one curve for all series) or a parameter name.
global_case <- function(model, case, description, x, y, shared = character(),
                        compare = NULL, truth = NULL, fixed = numeric(), x_is_log = FALSE,
                        x_min = -Inf, x_max = Inf, at, scale = numeric(),
                        relative = character(), lower = numeric(), upper = numeric(),
                        initial = NULL, constants = numeric(), expect_fit = TRUE,
                        expect_other = expect_fit, series = NULL) {
  S <- length(y)
  stopifnot(S >= 2, all(shared %in% model$params), !any(shared %in% names(fixed)))
  if (is.null(series)) series <- paste("Series", LETTERS[seq_len(S)])
  free <- setdiff(model$params, names(fixed))
  pts <- global_points(model, x, y, x_is_log, x_min, x_max)
  at_f <- if (model$log_x && !x_is_log) log10(as.double(at)) else as.double(at)

  fits <- list()
  if (is.null(compare)) {
    fits$fit <- shared
  } else if (identical(compare, "all")) {
    stopifnot(!setequal(shared, free))
    fits$null <- free
    fits$alt <- shared
  } else {
    stopifnot(compare %in% free)
    fits$null <- union(shared, compare)
    fits$alt <- setdiff(shared, compare)
  }
  expected <- list()
  kinds <- character()
  results <- list()
  init_out <- NULL
  for (role in names(fits)) {
    sh <- intersect(model$params, fits[[role]])
    user_start <- NULL
    tm <- if (!is.null(truth)) truth_matrix(model, truth, S) else NULL
    if (!is.null(initial)) {
      user_start <- global_initial(model, initial, fixed, sh, pts)
      check_gradient(model, user_start[1, ], pts[[1]]$x, case)
      if (is.null(tm)) tm <- user_start
      if (role %in% c("fit", "alt")) init_out <- lapply(seq_len(S), function(s) unname(user_start[s, ]))
    }
    tm[, names(fixed)] <- rep(fixed, each = S)
    starts <- global_starts(tm, scale, relative)
    if (!is.null(user_start)) starts <- c(list(user_start), starts)
    for (i in seq_along(starts)) starts[[i]][, names(fixed)] <- rep(fixed, each = S)
    f <- fit_case(model, case, pts, sh, fixed, starts, lower, upper, user_start)
    want <- if (role == "null") expect_other else expect_fit
    if (!f$ok) message(sprintf("  global_fit/%s (%s): no fit (%s)", case, role, f$reason))
    if (isTRUE(f$ok) != want) stop(case, " (", role, "): fit_ok is ", isTRUE(f$ok))
    if (f$ok && model$name == "4pl" && !x_is_log && is.infinite(x_min) && is.infinite(x_max) &&
        length(fixed) == 0L) {
      drc_check(case, x, y, sh, f, compare_ec50 = !("log_ec50" %in% sh))
    }
    if (f$ok && grepl("^(linear|polynomial)", model$name)) lm_check(case, model, pts, f)
    pre <- if (role == "fit") "" else paste0(role, "_")
    o <- global_outputs(model, f, pts, at_f, free, pre, S)
    expected <- c(expected, o$out)
    kinds <- c(kinds, o$kinds)
    results[[role]] <- f
  }
  if (!is.null(compare)) {
    cmp <- compare_outputs(results$null, results$alt)
    expected <- c(expected, cmp$out)
    kinds <- c(kinds, cmp$kinds)
    message(sprintf("  global_fit/%s: F = %.4g, P = %.4g, AICc difference = %.4g", case,
                    cmp$out$f, cmp$out$p_value, cmp$out$aicc_difference))
  }
  if (!is.null(init_out)) {
    expected$initial_values <- init_out
    kinds[["initial_values"]] <- "statistic"
  }

  inputs <- list(model = if (is.null(model$equation)) model$name else "user",
                 x = as.double(x), y = lapply(y, function(s) lapply(s, as.double)),
                 series = as.list(series))
  if (model$log_x) inputs$x_is_log <- scalar(x_is_log)
  inputs <- c(inputs, list(
    fixed = named_scalars(fixed), shared = as.list(intersect(model$params, shared)),
    compare = if (is.null(compare)) "" else compare,
    x_min = scalar(as.double(x_min)), x_max = scalar(as.double(x_max)), at = as.double(at)))
  if (!is.null(model$equation)) {
    inputs <- c(inputs, list(equation = model$equation, parameters = as.list(model$params),
                             initial = initial_json(model, initial, fixed),
                             bounds = bounds_json(lower, upper),
                             constants = named_scalars(constants)))
  }
  write_fixture(
    analysis = "global_fit", case = case, description = description, inputs = inputs,
    expected = expected, kinds = kinds[names(expected)],
    packages = c("stats", "minpack.lm", if (model$name == "4pl") "drc")
  )
}

dr_case <- function(case, description, x, y, ..., truth = c(bottom = 0, top = 100,
                    log_ec50 = -7, hill_slope = 1)) {
  global_case(four_pl, case, description, x, y, truth = truth,
              at = c(1e-10, 1e-8, 1e-7, 1e-6, 1e-4),
              scale = c(bottom = 5, top = 5, log_ec50 = 0.3, hill_slope = 0.2), ...)
}
decay_case <- function(case, description, x, y, ..., truth) {
  global_case(exp_decay, case, description, x, y, truth = truth, at = c(0, 2, 5, 10, 20),
              scale = c(y0 = 10, plateau = 5), relative = "k", ...)
}
user_case <- function(case, description, equation, x, y, initial, ..., at = NULL,
                      constants = numeric()) {
  model <- user_model(equation, constants)
  if (is.null(at)) at <- seq(min(x, na.rm = TRUE), max(x, na.rm = TRUE), length.out = 5L)
  global_case(model, case, description, x, y, initial = initial, at = at,
              relative = model$params, constants = constants, ...)
}

# Series of replicate columns around a curve.
sim <- function(fun, x, p, sd, reps = 2L) lapply(seq_len(reps), function(i) fun(p, x) + rnorm(length(x), sd = sd))
ll4 <- function(p, conc) four_pl$f(p, log10(conc))
decay <- function(p, x) exp_decay$f(p, x)

# --- Cases: 4PL ----------------------------------------------------------------------

conc <- 10^seq(-10, -5, by = 0.5)                   # 11 concentrations, molar
p_a <- c(bottom = 2, top = 98, log_ec50 = -7.5, hill_slope = 1.1)
p_b <- c(bottom = 2, top = 98, log_ec50 = -6.8, hill_slope = 1.1)
p_c <- c(bottom = 2, top = 98, log_ec50 = -6.2, hill_slope = 1.1)
y3 <- list(sim(ll4, conc, p_a, 4), sim(ll4, conc, p_b, 4), sim(ll4, conc, p_c, 4))
tr3 <- rbind(p_a, p_b, p_c)

dr_case("dr_shared_slope", "Three agonist curves with Bottom, Top and Hill slope shared; only the EC50s differ.",
        conc, y3, shared = c("bottom", "top", "hill_slope"), truth = tr3,
        series = c("Agonist", "+ 1 nM antagonist", "+ 10 nM antagonist"))
dr_case("dr_compare_ec50", "Is the EC50 different between three curves, with Bottom, Top and Hill slope shared? (It is.)",
        conc, y3, shared = c("bottom", "top", "hill_slope"), compare = "log_ec50", truth = tr3)
dr_case("dr_compare_ec50_separate", "Is the EC50 different, with every other parameter separate too?",
        conc, y3, compare = "log_ec50", truth = tr3)
dr_case("dr_compare_slope", "Is the Hill slope different between three curves with the same slope? (Not by design.)",
        conc, y3, compare = "hill_slope", truth = tr3)
dr_case("dr_one_curve_different", "Does one curve fit all three? The EC50s differ, so no.",
        conc, y3, compare = "all", truth = tr3)

y_same <- list(sim(ll4, conc, p_b, 5, 3), sim(ll4, conc, p_b, 5, 3))
dr_case("dr_one_curve_same", "Does one curve fit both? Two series from the same curve.",
        conc, y_same, compare = "all", truth = p_b)
dr_case("dr_compare_ec50_same", "Is the EC50 different between two series from the same curve?",
        conc, y_same, shared = c("bottom", "top", "hill_slope"), compare = "log_ec50", truth = p_b)

conc0 <- c(0, conc)
y_zero <- list(sim(ll4, conc0, p_a, 4), sim(ll4, conc0, p_c, 4))
dr_case("dr_zero_control", "A 0 control in each series (the curve's limit); Bottom and Top shared, EC50 compared.",
        conc0, y_zero, shared = c("bottom", "top"), compare = "log_ec50", truth = rbind(p_a, p_c))

p_inh <- c(bottom = 10, top = 90, log_ec50 = -7, hill_slope = -1)
p_inh2 <- c(bottom = 10, top = 90, log_ec50 = -6.4, hill_slope = -1)
y_log <- list(sim(ll4, conc, p_inh, 3, 3), sim(ll4, conc, p_inh2, 3, 3))
dr_case("dr_inhibition_log_x", "Falling curves on X already in log10; Top and Bottom shared.",
        log10(conc), y_log, shared = c("bottom", "top"), compare = "log_ec50", x_is_log = TRUE,
        truth = rbind(p_inh, p_inh2))

y_unb <- list(sim(ll4, conc, p_a, 4, 3), sim(ll4, conc, p_c, 4, 1))
y_unb[[1]][[2]][c(2, 7)] <- NA
y_unb[[2]][[1]][c(4)] <- NA
dr_case("dr_unbalanced_missing", "Three replicates against one, with missing values; Hill slope shared.",
        conc, y_unb, shared = "hill_slope", compare = "log_ec50", truth = rbind(p_a, p_c))
dr_case("dr_x_range", "Only 1e-9 to 1e-5 M is fitted; Bottom and Top shared.",
        conc, y3[1:2], shared = c("bottom", "top"), compare = "log_ec50", x_min = 1e-9,
        x_max = 1e-5, truth = rbind(p_a, p_b))
dr_case("dr_fixed_bottom", "Bottom fixed at 0 (as 3PL) for both series; Top shared, EC50 compared.",
        conc, y3[2:3], fixed = c(bottom = 0), shared = "top", compare = "log_ec50",
        truth = rbind(p_b, p_c))

p_big <- c(bottom = 1e6, top = 1e6 + 400, log_ec50 = -7, hill_slope = 1.3)
y_big <- list(sim(ll4, conc, p_big, 15), sim(ll4, conc, p_big + c(0, 0, 0.5, 0), 15))
dr_case("dr_large_offset", "Signals near 1e6 that change by 400; Bottom and Top shared.",
        conc, y_big, shared = c("bottom", "top"), compare = "log_ec50",
        truth = rbind(p_big, p_big + c(0, 0, 0.5, 0)))

# --- Cases: exponential decay --------------------------------------------------------

t11 <- c(0, 1, 2, 3, 4, 6, 8, 10, 15, 20, 30)
d_a <- c(y0 = 100, plateau = 10, k = 0.15)
d_b <- c(y0 = 100, plateau = 10, k = 0.30)
d_c <- c(y0 = 100, plateau = 10, k = 0.22)
yd <- list(sim(decay, t11, d_a, 3), sim(decay, t11, d_b, 3), sim(decay, t11, d_c, 3))
trd <- rbind(d_a, d_b, d_c)

decay_case("decay_shared_plateau", "Three decays sharing Y0 and the plateau, each with its own rate.",
           t11, yd, shared = c("y0", "plateau"), truth = trd)
decay_case("decay_compare_k", "Is the rate constant different between three decays? (It is.)",
           t11, yd, shared = c("y0", "plateau"), compare = "k", truth = trd)
decay_case("decay_one_curve", "Does one decay fit all three series?",
           t11, yd, compare = "all", truth = trd)
decay_case("decay_fixed_plateau", "Plateau fixed at 10; is K different between two decays?",
           t11, yd[1:2], fixed = c(plateau = 10), compare = "k", truth = trd[1:2, ])

y_ident <- list(yd[[1]], yd[[1]])
decay_case("decay_identical", "Two identical series: F = 0 and P = 1 by definition, not from rounding.",
           t11, y_ident, compare = "all", truth = d_a)

y_const <- list(list(rep(42, 11), rep(42, 11)), list(rep(42, 11), rep(42, 11)))
decay_case("decay_constant", "Every Y is 42: neither fit is determined, so there is no comparison.",
           t11, y_const, shared = "plateau", compare = "k", truth = c(y0 = 50, plateau = 40, k = 0.2),
           expect_fit = FALSE)

decay_case("decay_too_few_points", "Two series of two points: too few for Y0 and K per series.",
           c(0, 5), list(list(c(100, 40)), list(c(100, 60))), shared = "plateau",
           truth = c(y0 = 100, plateau = 10, k = 0.2), expect_fit = FALSE)

# --- Cases: linear regression and polynomials ---------------------------------------

line <- polynomial(1L)
lf <- function(p, x) line$f(p, x)
x10 <- c(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
l_a <- c(b0 = 2, b1 = 1.5)
l_b <- c(b0 = 5, b1 = 1.5)
l_c <- c(b0 = 3, b1 = 2.2)
yl <- list(sim(lf, x10, l_a, 0.8), sim(lf, x10, l_b, 0.8), sim(lf, x10, l_c, 0.8))
line_case <- function(case, description, y, ...) {
  global_case(line, case, description, x10, y, at = c(0, 5, 10), scale = c(b0 = 1, b1 = 0.5), ...)
}
line_case("line_compare_slope", "Are the slopes of three lines different? (One of them is.)",
          yl, compare = "b1", truth = rbind(l_a, l_b, l_c))
line_case("line_compare_intercept", "Two parallel lines with the slope shared: are the intercepts different?",
          yl[1:2], shared = "b1", compare = "b0", truth = rbind(l_a, l_b))
line_case("line_one_curve", "Does one line fit two series from the same line?",
          list(sim(lf, x10, l_a, 0.8), sim(lf, x10, l_a, 0.8)), compare = "all", truth = l_a)

quad <- polynomial(2L)
qf <- function(p, x) quad$f(p, x)
q_a <- c(b0 = 1, b1 = 2, b2 = -0.15)
q_b <- c(b0 = 1, b1 = 2.4, b2 = -0.15)
global_case(quad, "quadratic_compare", "Second-order polynomials with b0 and b2 shared: is b1 different?",
            x10, list(sim(qf, x10, q_a, 0.5), sim(qf, x10, q_b, 0.5)), shared = c("b0", "b2"),
            compare = "b1", truth = rbind(q_a, q_b), at = c(0, 5, 10),
            scale = c(b0 = 1, b1 = 0.5, b2 = 0.05))

# --- Cases: user-defined equations ---------------------------------------------------

hill_eq <- "Bmax*X^nH/(Kd^nH + X^nH)"   # not h: that is Planck's constant
hill_init <- list(Bmax = rule("y_max"), Kd = rule("x_at_y_mid"), nH = 1)
xb <- c(0.5, 1, 2, 4, 8, 16, 32, 64, 128)
hb <- function(p, x) p[["Bmax"]] * x^p[["nH"]] / (p[["Kd"]]^p[["nH"]] + x^p[["nH"]])
b_a <- c(Bmax = 1200, Kd = 6, nH = 1.2)
b_b <- c(Bmax = 1150, Kd = 14, nH = 1.2)
yb <- list(sim(hb, xb, b_a, 30), sim(hb, xb, b_b, 30))

user_case("user_hill_shared", "Specific binding with a Hill slope (typed equation); Bmax and nH shared, Kd per series.",
          hill_eq, xb, yb, hill_init, shared = c("Bmax", "nH"), truth = rbind(b_a, b_b))
user_case("user_hill_compare_kd", "Typed equation: is Kd different between two series? (It is.)",
          hill_eq, xb, yb, hill_init, shared = c("Bmax", "nH"), compare = "Kd", truth = rbind(b_a, b_b))
user_case("user_hill_one_curve", "Typed equation: does one curve fit both series?",
          hill_eq, xb, yb, hill_init, compare = "all", truth = rbind(b_a, b_b))
user_case("user_hill_bounds", "Typed equation with 0.5 <= nH <= 3 and Kd > 0; nH compared.",
          hill_eq, xb, yb, hill_init, shared = "Bmax", compare = "nH", lower = c(nH = 0.5, Kd = 0),
          upper = c(nH = 3), truth = rbind(b_a, b_b))

xs5 <- c(0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24)
growth <- "Ymax*(1 - EXP(-K*X)) + Base"
g_init <- list(Ymax = rule("y_max"), K = 0.1, Base = rule("y_at_x_min"))
gf <- function(p, x) p[["Ymax"]] * (1 - exp(-p[["K"]] * x)) + p[["Base"]]
g_truth <- t(vapply(1:5, function(i) c(Ymax = 50 + 4 * i, K = 0.08 + 0.02 * i, Base = 5),
                    double(3)))
yg <- lapply(1:5, function(i) sim(gf, xs5, g_truth[i, ], 2, 2))
user_case("user_five_series", "Five series of 12 points; Base shared; is K different between them?",
          growth, xs5, yg, g_init, shared = "Base", compare = "K", truth = g_truth)

user_case("user_n_two", "Two points per series, straight lines with a shared slope: the separate-slope fit has df = 0, so there is no test.",
          "A + B*X", c(1, 3), list(list(c(2, 6.2)), list(c(5, 8.8))), list(A = rule("y_at_x_min"), B = 1),
          shared = "B", compare = "B", at = c(1, 2, 3))

user_case("user_constant_e", "A built-in constant (e) and a project constant (Tref) in the equation; A shared.",
          "A*e^(-X/Tref) + C", t11, yd[1:2], list(A = rule("y_at_x_min"), C = rule("y_min")),
          constants = c(Tref = 8), shared = "A", compare = "C")

user_case("user_no_converge", "An equation whose parameters cannot be told apart (A*B): no fit, so no comparison.",
          "A*B*X + C", t11, yd[1:2], list(A = 1, B = 1, C = rule("y_min")), shared = "C",
          compare = "A", expect_fit = FALSE)

message(sprintf("  lm cross-checks: %d", .lm$count))
message(sprintf("  stats::anova cross-checks: %d; stats::AIC cross-checks: %d",
                .global_checks$anova, .global_checks$aic))
message(sprintf("  drc cross-checks: %d agree; %d where drc stopped at a higher RSS", .drc$count, .drc$local))
