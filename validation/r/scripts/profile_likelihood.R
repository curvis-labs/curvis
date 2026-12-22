# Profile-likelihood 95% confidence intervals for every curve fit with parameters: the
# built-in models, polynomials and user-defined equations, with fixed, shared and bounded
# parameters and with weighting.
#
# Curvis: curvis.analysis.fit.profile (to be written once this script is reviewed).
# Definition, the rules for limits that do not exist, the computation and its checks:
# validation/r/R/profile.R and docs/models.md ("Profile-likelihood intervals").
#
# The fit is that of the other scripts: weighted_fit() of R/weighted_fit.R, which for one
# series without weights is the ordinary fit. The models are read from the scripts that own
# them (definitions_of()), so there is one definition of each.
#
# Outputs: fit_ok, n, df; for each free parameter <name>, its estimate, <name>_lower and
# <name>_upper ("<name>_<s>" for the separate parameter of series s of a shared fit); the
# same for the values derived from them, for one series.
#
# Checks besides those of R/profile.R:
# - stats::profile() of an nls fit, which refits the curve with other code: each limit read
#   from it agrees to 0.1% of the distance to the estimate (one series, no weights or
#   bounds).
# - A straight line: the profile interval is the symmetric one, to 1e-7.

for (file in c("nonlinear.R", "models.R", "equations.R", "model_cases.R", "global_fit.R",
               "weighted_fit.R", "profile.R")) {
  source(file.path(r_project_dir(), "R", file), local = TRUE)
}

# The objects `names` that `script` assigns at its top level, evaluated on their own.
definitions_of <- function(script, names) {
  env <- new.env(parent = environment(nl_fit))
  for (e in parse(file.path(r_project_dir(), "scripts", script))) {
    if (is.call(e) && identical(e[[1]], as.name("<-")) && is.name(e[[2]]) &&
        as.character(e[[2]]) %in% names) eval(e, env)
  }
  stopifnot(all(names %in% ls(env)))
  mget(names, envir = env)
}
binding <- definitions_of("binding.R", c("one_site", "two_site", "competitive"))
kinetics <- definitions_of("enzyme_kinetics.R", c("KI_LIMIT", "inhibition", "allosteric"))
phases <- definitions_of("two_phase.R", c("two_phase", "decay", "association"))
MODELS <- list(
  hill_4pl = four_pl, five_pl = five_pl,
  biphasic = definitions_of("biphasic.R", "model")$model,
  bell_shaped = definitions_of("bell_shaped.R", "model")$model,
  boltzmann = definitions_of("boltzmann.R", "model")$model,
  one_site_binding = binding$one_site, two_site_binding = binding$two_site,
  competitive_binding = binding$competitive(radioligand = 1, kd = 2),
  exp_association = definitions_of("exp_association.R", "model")$model,
  exp_decay = definitions_of("exp_decay.R", "model")$model,
  two_phase_association = phases$association, two_phase_decay = phases$decay,
  michaelis_menten = definitions_of("michaelis_menten.R", "model")$model,
  substrate_inhibition = kinetics$inhibition, allosteric_sigmoidal = kinetics$allosteric,
  gompertz_growth = definitions_of("gompertz_growth.R", "model")$model,
  gaussian = definitions_of("gaussian.R", c("FWHM_FACTOR", "model"))$model,
  line = polynomial(1L), quadratic = polynomial(2L)
)
KEEP_SIGN <- list(
  boltzmann = "slope", one_site_binding = "kd", two_site_binding = c("kd_1", "kd_2"),
  michaelis_menten = "km", substrate_inhibition = c("km", "ki"), allosteric_sigmoidal = "k_half",
  gompertz_growth = "y0", gaussian = "sd",
  two_phase_association = c("k_fast", "k_slow"), two_phase_decay = c("k_fast", "k_slow")
)
# The reported form where a curve can be written in two ways: c(low, high). It applies when
# the parameters in `free` are all fitted (the rule of each model's canonical()).
ORDERED <- list(
  hill_4pl = list(list(pair = c("bottom", "top"), free = c("bottom", "top", "hill_slope"))),
  five_pl = list(list(pair = c("bottom", "top"), free = c("bottom", "top"))),
  biphasic = list(
    list(pair = c("bottom", "top"), free = c("bottom", "top", "hill_slope_1", "hill_slope_2")),
    list(pair = c("log_ec50_1", "log_ec50_2"),
         free = c("frac", "log_ec50_1", "log_ec50_2", "hill_slope_1", "hill_slope_2"))),
  two_site_binding = list(list(pair = c("kd_1", "kd_2"), free = c("bmax_1", "kd_1", "bmax_2", "kd_2"))),
  two_phase_association = list(list(pair = c("k_slow", "k_fast"), free = c("frac_fast", "k_fast", "k_slow"))),
  two_phase_decay = list(list(pair = c("k_slow", "k_fast"), free = c("frac_fast", "k_fast", "k_slow")))
)

.confint <- new.env()
.confint$limits <- 0L
.confint$missing <- 0L

# stats::profile() of an nls fit of the same model, from the best fit, with steps four times
# finer than its default: the limit is where a spline through its points on that side
# crosses t. (confint() draws one spline through both sides, which is up to 30% off when one
# side has no limit.)
# It follows W from the best fit on, so where the refits have several minima (`minima`) it can
# miss a lower one and give a limit nearer the estimate.
against_profile <- function(label, model, pts, fixed, theta, limits, minima) {
  free <- names(theta)
  env <- new.env(parent = globalenv())
  env$.mv <- function(x, ...) model$f(full_params(model, free, c(...), fixed), x)
  form <- as.formula(paste0("y ~ .mv(x, ", paste(free, collapse = ", "), ")"), env = env)
  fit <- tryCatch(nls(form, data = pts[c("x", "y")], start = as.list(theta),
                      control = nls.control(tol = 1e-5, maxiter = 200)),
                  error = function(e) NULL)
  t_crit <- qt(0.975, length(pts$y) - length(free))
  cutoff <- sqrt(qf(0.99, 1, length(pts$y) - length(free)))
  for (nm in free) {
    pr <- if (!is.null(fit)) tryCatch(suppressWarnings(suppressMessages(
      profile(fit, which = nm, alphamax = 0.01, delta.t = cutoff / 20)[[1]])), error = function(e) NULL)
    for (side in c(-1, 1)) {
      mine <- limits[nm, (side + 3) / 2]
      if (!is.finite(mine) || mine == 0) next
      tau <- side * pr$tau
      use <- which(tau >= 0)
      if (is.null(pr) || length(use) < 4L || max(tau) < t_crit) {
        .confint$missing <- .confint$missing + 1L
        next
      }
      theirs <- spline(tau[use], pr$par.vals[use, nm], xout = t_crit)$y
      if (minima && abs(theirs - theta[[nm]]) < 0.999 * abs(mine - theta[[nm]])) {
        .confint$missing <- .confint$missing + 1L
        next
      }
      .confint$limits <- .confint$limits + 1L
      if (abs(theirs - mine) > 0.001 * abs(mine - theta[[nm]])) {
        stop(label, ": profile() gives ", signif(theirs, 8), " for a limit of ", nm, ", not ", signif(mine, 8))
      }
    }
  }
}

# One fixture. `y`: a list of series, each a list of replicate columns (weighted_case() of
# weighted_fit.R). `infinite`: the limits meant to be missing (Inf, -Inf or 0), as
# c("ki_upper"), so that a case cannot change meaning unseen. `equation`: the text of a
# user-defined equation, whose model is `model`. `minima`: the refits have several minima, or
# end where the two phases or sites are equal and another parameter has no effect (or runs off), which some
# of the checks cannot follow.
profile_case <- function(model_name, case, description, x, y, truth, weighting = "none",
                         shared = character(), fixed = numeric(), x_min = -Inf, x_max = Inf,
                         scale = numeric(), relative = character(), lower = numeric(),
                         upper = numeric(), infinite = character(), minima = FALSE,
                         expect_fit = TRUE,
                         model = MODELS[[model_name]], equation = NULL) {
  label <- paste0(model_name, "_", case)
  seed_case(paste0("profile_likelihood/", label, "/starts"))
  if (identical(model_name, "five_pl")) {
    lower <- FIVE_PL_LOWER
    upper <- FIVE_PL_UPPER
  }
  S <- length(y)
  pts <- drop_unweighted(weighted_points(model, x, y, x_min = x_min, x_max = x_max), weighting)$pts
  tm <- matrix(truth[model$params], S, length(model$params), byrow = TRUE,
               dimnames = list(NULL, model$params))
  starts <- lapply(global_starts(tm, scale, relative), function(s) {
    s[, names(fixed)] <- rep(fixed, each = S)
    s
  })
  f <- weighted_fit(model, pts, weighting, shared, fixed, starts, lower, upper)
  if (isTRUE(f$ok) != expect_fit) stop(label, ": fit_ok is ", isTRUE(f$ok), " ", f$reason)

  free <- setdiff(model$params, names(fixed))
  tn <- if (S == 1L) free else theta_names(free, shared, S)
  out <- list(fit_ok = f$ok, n = length(all_of(pts, "y")), df = if (f$ok) f$df else NaN)
  kinds <- c(fit_ok = "exact", n = "exact", df = "exact")
  add <- function(name, value, limits) {
    out[[name]] <<- value
    out[[paste0(name, "_lower")]] <<- limits[[1]]
    out[[paste0(name, "_upper")]] <<- limits[[2]]
    kinds[paste0(name, c("", "_lower", "_upper"))] <<- c("parameter", "ci", "ci")
  }
  if (f$ok) {
    y_all <- all_of(pts, "y")
    sw <- sqrt(f$w)
    P_of <- function(theta) expand_theta(model, setNames(theta, f$tn), free, shared, fixed, S)
    vcov <- (if (f$df > 0) f$rss / f$df else NaN) * f$inv
    dimnames(vcov) <- list(tn, tn)
    base <- setNames(f$base, tn)
    base[] <- sub("_[0-9]+$", "", ifelse(tn %in% free, NA, tn))
    base[is.na(base)] <- tn[is.na(base)]
    # The parameters of `pair` in each series, by their names in the fit.
    orders <- unlist(lapply(ORDERED[[model_name]], function(o) {
      if (!all(o$free %in% free)) return(list())
      named <- lapply(o$pair, function(p) if (p %in% tn) rep(p, S) else paste0(p, "_", seq_len(S)))
      unique(lapply(seq_len(S), function(s) c(named[[1]][s], named[[2]][s])))
    }), recursive = FALSE)
    bounds <- function(b) {
      out <- unname(b[base])
      setNames(out, tn)[!is.na(out)]
    }
    problem <- list(
      resid = function(theta) sw * (y_all - fitted_all(model, P_of(theta), pts)),
      jac = function(theta) {
        g <- sw * global_jacobian(model, P_of(theta), pts, free, shared, f$tn)
        colnames(g) <- tn
        g
      },
      theta = setNames(unname(f$theta), tn), se = unname(sqrt(diag(vcov))), rss = f$rss, df = f$df,
      size = sqrt(sum((sw * y_all)^2)), ordered = orders,
      keep = tn[base %in% KEEP_SIGN[[model_name]]], log10 = tn[grepl("^log_", base)],
      lower = bounds(lower), upper = bounds(upper)
    )
    n_failed <- length(.profile$failed)
    limits <- profile_limits(problem, label = label)
    # Another parameter can run off only where the data leave one without a limit.
    stopifnot(length(.profile$failed) == n_failed || length(infinite) || length(lower) || minima)
    for (nm in tn) add(nm, problem$theta[[nm]], limits[nm, ])
    if (S == 1L && weighting == "none" && !length(lower) && f$df > 0) {
      against_profile(label, model, pts[[1]], fixed, problem$theta, limits, minima)
    }
    if (model_name %in% c("line", "quadratic") && f$df > 0) {
      half <- qt(0.975, f$df) * problem$se
      stopifnot(near(limits[, 1], problem$theta - half, tolerance = 1e-7, scale = max(half)),
                near(limits[, 2], problem$theta + half, tolerance = 1e-7, scale = max(half)))
    }
    if (S == 1L) for (entry in model$derived) {
      if (!is.null(entry$linear)) {
        cf <- entry$linear[entry$linear != 0]
        if (!all(names(cf) %in% free)) next
        lims <- if (length(cf) == 1L) sort(cf[[1]] * limits[names(cf), ])
                else profile_limits(profile_combination(problem, entry$name, cf, vcov), entry$name, label)[1, ]
        if (f$df == 0) lims <- c(NaN, NaN)
        add(entry$name, entry$value(problem$theta), lims)
      } else if (entry$from %in% free) {
        v <- problem$theta[[entry$from]]
        l <- limits[entry$from, ]
        if (isTRUE(entry$reciprocal)) {
          add(entry$name, if (v > 0) entry$map(v) else NaN,
              if (v <= 0 || is.nan(l[[1]])) c(NaN, NaN) else c(entry$map(l[[2]]), if (l[[1]] > 0) entry$map(l[[1]]) else Inf))
        } else {
          add(entry$name, entry$map(v), if (is.nan(l[[1]])) l else sort(entry$map(l)))
        }
      }
    }
    lims <- unlist(out[grepl("^(.*)_(lower|upper)$", names(out)) & sub("_(lower|upper)$", "", names(out)) %in% tn])
    missing <- names(lims)[is.infinite(lims) | lims %in% 0]
    if (!setequal(missing, infinite)) stop(label, ": limits not found: ", paste(missing, collapse = ", "))
  } else message(sprintf("  %s: no fit (%s)", label, f$reason))

  inputs <- list(model = model_name, x = as.double(x), y = lapply(y, function(s) lapply(s, as.double)),
                 weighting = weighting, shared = as.list(shared),
                 fixed = if (length(fixed)) lapply(as.list(fixed), function(v) scalar(as.double(v)))
                         else structure(list(), names = character()),
                 x_min = scalar(as.double(x_min)), x_max = scalar(as.double(x_max)))
  if (!is.null(equation)) {
    inputs$equation <- equation
    inputs$start <- lapply(as.list(truth), function(v) scalar(as.double(v)))
    ends <- function(b) if (length(b)) lapply(as.list(b), function(v) scalar(as.double(v)))
                        else structure(list(), names = character())
    inputs$lower <- ends(lower)
    inputs$upper <- ends(upper)
  }
  if (identical(model_name, "competitive_binding")) {
    inputs$radioligand <- scalar(1)
    inputs$kd <- scalar(2)
  }
  out$n <- as.integer(out$n)
  write_fixture(analysis = "profile_likelihood", case = label, description = description,
                inputs = inputs, expected = out, kinds = kinds[names(out)],
                packages = c("stats", "minpack.lm"))
  invisible(f)
}

# Noisy data on the model's curve; `sd` in Y units.
draw <- function(model_name, case, x, p, sd, reps, model = MODELS[[model_name]]) {
  seed_case(paste0("profile_likelihood/", model_name, "_", case))
  xf <- if (model$log_x) log10(x) else x
  lapply(seq_len(reps), function(i) model$f(p, xf) + rnorm(length(x), sd = sd))
}

# --- Every built-in model: precise data, and data that leave a parameter uncertain -------

conc <- 10^seq(-10, -4, by = 0.5)
wide <- 10^seq(-10, -3, by = 0.5)
sub11 <- c(0.5, 1, 2, 4, 8, 12, 20, 40, 80, 160, 320)
lig9 <- c(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32)
lig14 <- c(0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 400, 800)
t16 <- c(0, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64)
designs <- list(
  hill_4pl = list(x = conc, p = c(bottom = 5, top = 100, log_ec50 = -7, hill_slope = 1.2), size = 95,
                  scale = c(bottom = 5, top = 5, log_ec50 = 0.3), relative = "hill_slope"),
  five_pl = list(x = 10^seq(-10, -4, by = 0.25), p = c(bottom = 5, top = 100, log_ec50 = -7, hill_slope = 1.2, s = 0.6),
                 size = 95, scale = c(bottom = 5, top = 5, log_ec50 = 0.3), relative = c("hill_slope", "s")),
  biphasic = list(x = wide, p = c(bottom = 0, top = 100, frac = 0.5, log_ec50_1 = -8.5, log_ec50_2 = -5,
                                  hill_slope_1 = 1, hill_slope_2 = 1), size = 100,
                  scale = c(bottom = 5, top = 5, frac = 0.1, log_ec50_1 = 0.3, log_ec50_2 = 0.3),
                  relative = c("hill_slope_1", "hill_slope_2")),
  bell_shaped = list(x = wide, p = c(plateau_1 = 0, dip = 100, plateau_2 = 10, log_ec50_1 = -8, log_ec50_2 = -5,
                                     hill_slope_1 = 1, hill_slope_2 = 1), size = 95,
                     scale = c(plateau_1 = 5, dip = 5, plateau_2 = 5, log_ec50_1 = 0.3, log_ec50_2 = 0.3),
                     relative = c("hill_slope_1", "hill_slope_2")),
  boltzmann = list(x = seq(-80, 40, by = 10), p = c(bottom = 0, top = 1, v50 = -25, slope = 7), size = 1,
                   scale = c(bottom = 0.05, top = 0.05, v50 = 5), relative = "slope"),
  one_site_binding = list(x = lig9, p = c(bmax = 800, kd = 1.5), size = 800, relative = c("bmax", "kd")),
  two_site_binding = list(x = lig14, p = c(bmax_1 = 300, kd_1 = 0.5, bmax_2 = 900, kd_2 = 50), size = 1200,
                          relative = c("bmax_1", "kd_1", "bmax_2", "kd_2")),
  competitive_binding = list(x = conc, p = c(bottom = 150, top = 2400, log_ic50 = -7.3), size = 2250,
                             scale = c(bottom = 100, top = 100, log_ic50 = 0.5)),
  exp_association = list(x = 0:12 * 2, p = c(y0 = 5, plateau = 90, k = 0.25), size = 85,
                         scale = c(y0 = 10, plateau = 10), relative = "k"),
  exp_decay = list(x = 0:12 * 2, p = c(y0 = 100, plateau = 10, k = 0.25), size = 90,
                   scale = c(y0 = 10, plateau = 10), relative = "k"),
  two_phase_association = list(x = t16, p = c(y0 = 10, plateau = 100, frac_fast = 0.6, k_fast = 1, k_slow = 0.08),
                               size = 90, scale = c(y0 = 5, plateau = 5, frac_fast = 0.1), relative = c("k_fast", "k_slow")),
  two_phase_decay = list(x = t16, p = c(y0 = 100, plateau = 10, frac_fast = 0.6, k_fast = 1, k_slow = 0.08),
                         size = 90, scale = c(y0 = 5, plateau = 5, frac_fast = 0.1), relative = c("k_fast", "k_slow")),
  michaelis_menten = list(x = sub11, p = c(vmax = 120, km = 6), size = 120, relative = c("vmax", "km")),
  substrate_inhibition = list(x = sub11, p = c(vmax = 120, km = 6, ki = 60), size = 73, relative = c("vmax", "km", "ki")),
  allosteric_sigmoidal = list(x = c(0.5, 1, 2, 4, 6, 8, 12, 20, 40, 80), p = c(vmax = 90, k_half = 8, hill_slope = 2.3),
                              size = 90, relative = c("vmax", "k_half", "hill_slope")),
  gompertz_growth = list(x = c(0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 48), p = c(y0 = 40, ym = 1800, k = 0.09),
                         size = 1800, relative = c("y0", "ym", "k")),
  gaussian = list(x = 0:20, p = c(baseline = 5, amplitude = 50, center = 10, sd = 2.5), size = 50,
                  scale = c(baseline = 5, amplitude = 10, center = 1), relative = "sd"),
  line = list(x = 1:10, p = c(b0 = 3, b1 = 2), size = 20, relative = c("b0", "b1")),
  quadratic = list(x = -4:6, p = c(b0 = 3, b1 = 2, b2 = -0.7), size = 20, relative = c("b0", "b1", "b2"))
)
run <- function(name, case, description, x = d$x, y, truth = d$p, ...) {
  d <- designs[[name]]
  profile_case(name, case, description, x, y, truth, scale = if (is.null(d$scale)) numeric() else d$scale,
               relative = if (is.null(d$relative)) character() else d$relative, ...)
}
for (name in names(designs)) {
  d <- designs[[name]]
  run(name, "precise", "Noise 1% of the size of the curve, 3 replicates.",
      y = list(draw(name, "precise", d$x, d$p, 0.01 * d$size, 3)))
  run(name, "noisy", "Noise 5% of the size of the curve, 3 replicates.",
      y = list(draw(name, "noisy", d$x, d$p, 0.05 * d$size, 3)))
}
# --- Data that do not bound every parameter ------------------------------------------------

hard <- function(name, case, description, x, p = designs[[name]]$p, noise, reps = 3, data = case, ...) {
  run(name, case, description, x = x, y = list(draw(name, data, x, p, noise * designs[[name]]$size, reps)),
      truth = p, ...)
}
hard("hill_4pl", "no_top", "Concentrations up to the EC50 only, noise 3%: no upper limit for Top.",
     10^seq(-10, -7, by = 0.25), noise = 0.03, infinite = c("top_upper", "log_ec50_upper"))
hard("hill_4pl", "steep", "A curve that rises between two concentrations, LogEC50 fixed: no upper limit for the Hill slope.",
     10^(-10:-4), c(bottom = 5, top = 100, log_ec50 = -7.4, hill_slope = 4), noise = 0.05, fixed = c(log_ec50 = -7.4), infinite = "hill_slope_upper")
hard("five_pl", "symmetric", "Data of a symmetric curve, noise 10%, 2 replicates: the interval of S reaches its bound of 100.",
     10^seq(-10, -4, by = 0.5), c(bottom = 5, top = 100, log_ec50 = -7, hill_slope = 1, s = 1), noise = 0.1, reps = 2)
hard("boltzmann", "steep", "A step between two voltages, V50 fixed: Slope has no lower limit above 0.",
     seq(-80, 40, by = 10), c(bottom = 0, top = 1, v50 = -27, slope = 0.8), noise = 0.05, fixed = c(v50 = -27), infinite = "slope_lower")
hard("boltzmann", "inactivation", "A falling curve, the usual shape for inactivation, noise 5%: Slope is negative and keeps its sign.",
     seq(-80, 40, by = 10), c(bottom = 0, top = 1, v50 = -25, slope = -7), noise = 0.05)
hard("boltzmann", "inactivation_steep", "A falling step between two voltages, V50 fixed: Slope has no upper limit below 0.",
     seq(-80, 40, by = 10), c(bottom = 0, top = 1, v50 = -27, slope = -0.8), noise = 0.05, fixed = c(v50 = -27), infinite = "slope_upper")
hard("one_site_binding", "no_plateau", "Ligand up to a third of Kd, noise 1% of Bmax: no upper limits.",
     c(0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5), noise = 0.01, infinite = c("bmax_upper", "kd_upper"))
hard("two_site_binding", "uncertain", "Noise 9% of the total Bmax, 2 replicates: the high-affinity site is uncertain.",
     lig14, noise = 0.09, reps = 2)
hard("competitive_binding", "no_bottom", "Competitor up to the IC50 only, noise 4%: an interval of Bottom that is far from symmetric.",
     10^seq(-10, -7.25, by = 0.25), noise = 0.04)
hard("exp_decay", "short", "Times up to half a half-life: the plateau has no lower limit, and K may be 0 or less (half-life without upper limit).",
     seq(0, 1.6, by = 0.2), noise = 0.02, infinite = "plateau_lower")
hard("exp_association", "short", "Times up to one half-time: the plateau has no upper limit.",
     seq(0, 2.8, by = 0.4), noise = 0.03, infinite = "plateau_upper")
hard("two_phase_decay", "uncertain", "Noise 8%, 2 replicates: both phases are uncertain.", t16, noise = 0.08, reps = 2)
# Data (`data` names the random draw) for which the rules of R/profile.R decide the limits.
hard("two_phase_decay", "order", "Noise 8%, 2 replicates: FracFast would get a lower limit of 0.12 instead of 0.37 if the phases could trade places.",
     t16, noise = 0.08, reps = 2, data = "ordered_18")
hard("two_phase_decay", "second_minimum", "Noise 8%, 2 replicates: near the lower limit of FracFast the refits have two minima, and the lower one is not the one next to the best fit.",
     t16, noise = 0.08, reps = 2, data = "ordered_34", minima = TRUE)
hard("two_site_binding", "order", "Noise 10%, 2 replicates: Bmax of the first site would get an upper limit of 1360 instead of 948 if the sites could trade places.",
     lig14, noise = 0.1, reps = 2, data = "ordered_4", minima = TRUE, infinite = "kd_1_lower")
hard("michaelis_menten", "no_plateau", "Substrate up to a quarter of Km, noise 5% of Vmax: no upper limits.",
     c(0.1, 0.2, 0.4, 0.6, 0.8, 1, 1.5), noise = 0.05, infinite = c("vmax_upper", "km_upper"))
run("substrate_inhibition", "weak", "Hardly any inhibition (Ki = 4000, a scatter of 6 up and down): Ki has no upper limit, as the F test against Michaelis-Menten says.",
    y = list(lapply(c(6, -6), function(e) MODELS$substrate_inhibition$f(c(vmax = 120, km = 6, ki = 4000), sub11) +
                                    e * rep_len(c(1, 1, -1), 11))),
    truth = c(vmax = 120, km = 6, ki = 4000), infinite = "ki_upper")
hard("allosteric_sigmoidal", "steep", "A curve that rises between two concentrations, Khalf fixed: no upper limit for the Hill slope.",
     c(1, 2, 4, 8, 16, 32, 64), c(vmax = 90, k_half = 11, hill_slope = 10), noise = 0.05, fixed = c(k_half = 11), infinite = "hill_slope_upper")
hard("gompertz_growth", "early", "Days before growth slows down much, noise 3% of YM: no upper limit for YM.",
     c(0, 3, 6, 9, 12, 15), noise = 0.03, infinite = "ym_upper")
hard("gaussian", "narrow", "A peak hardly wider than the distance between two X values: SD has no lower limit above 0.",
     0:12, c(baseline = 5, amplitude = 50, center = 6, sd = 0.35), noise = 0.05, fixed = c(center = 6), infinite = "sd_lower")

# --- Designs and edge cases ----------------------------------------------------------------

p4 <- designs$hill_4pl$p
y4 <- draw("hill_4pl", "base", conc, p4, 6, 3)
run("hill_4pl", "fixed_bottom", "Bottom fixed at 0: the 3PL.", y = list(y4), fixed = c(bottom = 0))
run("hill_4pl", "falling", "A falling curve.", y = list(draw("hill_4pl", "falling", conc, replace(p4, 4, -1), 6, 3)),
    truth = replace(p4, 4, -1))
m <- with_missing(conc, y4, 7)
run("hill_4pl", "missing", "Missing X and Y values: unbalanced replicates per row.", x = m$x, y = list(m$y))
run("hill_4pl", "ties", "Responses rounded to multiples of 10: many tied values.",
    y = list(lapply(y4, function(v) round(v / 10) * 10)))
run("hill_4pl", "zero_control", "A control at concentration 0, and an X range that leaves out the two highest concentrations.",
    x = c(0, conc), y = list(draw("hill_4pl", "zero_control", c(0, conc), p4, 6, 3)), x_max = 1e-5)
i5 <- c(1, 6, 7, 9, 13)
run("hill_4pl", "n_small", "Five concentrations, one replicate: df = 1.", x = conc[i5],
    y = list(list(four_pl$f(p4, log10(conc[i5])) + c(0.1, -0.2, 0.2, -0.1, 0.1))))
run("one_site_binding", "n_two", "Two points: an exact fit, df = 0, no intervals.", x = c(0.5, 8), y = list(list(c(200, 700))))
run("one_site_binding", "fixed_kd", "Kd fixed at 1.5: Bmax alone, in which the curve is linear.",
    y = list(draw("one_site_binding", "fixed_kd", lig9, designs$one_site_binding$p, 60, 2)), fixed = c(kd = 1.5))
run("one_site_binding", "constant", "Every value is 42: no fit.", y = list(list(rep(42, 9), rep(42, 9))), expect_fit = FALSE)
run("exp_decay", "no_converge", "An exact straight line: no fit.", y = list(list(100 - 2 * (0:12 * 2))), expect_fit = FALSE)

# Very small and exact values.
profile_case("michaelis_menten", "small_units", "Velocities in mol/s (Vmax 1e-10) and concentrations in M (Km 3e-10), noise 5%.",
             sub11 * 5e-11, list(draw("michaelis_menten", "small_units", sub11 * 5e-11, c(vmax = 1e-10, km = 3e-10), 5e-12, 3)),
             c(vmax = 1e-10, km = 3e-10), relative = c("vmax", "km"))
pm <- designs$michaelis_menten$p
run("michaelis_menten", "exact", "Values on the curve, with df = 9: the scatter is rounding, so both limits are the estimate.",
    y = list(list(MODELS$michaelis_menten$f(pm, sub11))))
run("michaelis_menten", "nearly_exact", "Noise of 1e-9 of Vmax.", y = list(draw("michaelis_menten", "nearly_exact", sub11, pm, 1.2e-7, 2)))
run("michaelis_menten", "nearly_exact_shared", "Two series with Km shared, noise of 1e-9 of Vmax.", shared = "km",
    y = list(draw("michaelis_menten", "nearly_exact_shared_1", sub11, pm, 1.2e-7, 2),
             draw("michaelis_menten", "nearly_exact_shared_2", sub11, pm * c(2, 1), 1.2e-7, 2)))

# Shared parameters: two and three series.
two4 <- list(draw("hill_4pl", "shared_a", conc, p4, 6, 2), draw("hill_4pl", "shared_b", conc, replace(p4, 3, -6.2), 6, 2))
run("hill_4pl", "shared", "Two series with Bottom, Top and the Hill slope shared: one interval for each, and one per series for LogEC50.",
    y = two4, shared = c("bottom", "top", "hill_slope"))
pd <- designs$exp_decay$p
run("exp_decay", "shared", "Three series with K shared.", shared = "k",
    y = lapply(1:3, function(i) draw("exp_decay", paste0("shared_", i), 0:12 * 2, pd * c(1, 1 + i / 2, 1), 5, 2)))
run("one_site_binding", "shared", "Two series with Kd shared, which keeps its sign.", shared = "kd",
    y = list(draw("one_site_binding", "shared_1", lig9, c(bmax = 800, kd = 1.5), 90, 2),
             draw("one_site_binding", "shared_2", lig9, c(bmax = 400, kd = 1.5), 90, 2)))

p5 <- designs$five_pl$p
run("five_pl", "shared", "Two series with everything but LogEC50 and S shared, noise 6%: the S of each series has the bounds of S.",
    x = conc, y = list(draw("five_pl", "shared_1", conc, replace(p5, 5, 1), 5.7, 2),
                       draw("five_pl", "shared_2", conc, replace(p5, c(3, 5), c(-6.5, 1)), 5.7, 2)),
    shared = c("bottom", "top", "hill_slope"))

# Weighting: W is the weighted sum of squares with the weights of the best fit.
relative_noise <- function(name, case, sd, reps = 3) {
  d <- designs[[name]]
  lapply(draw(name, case, d$x, d$p, 1, reps), function(v) {
    clean <- MODELS[[name]]$f(d$p, if (MODELS[[name]]$log_x) log10(d$x) else d$x)
    clean * (1 + sd * (v - clean))
  })
}
run("hill_4pl", "weight_y2", "Noise 8% of Y, weighted by 1/Y² of the curve.", y = list(relative_noise("hill_4pl", "weight_y2", 0.08)),
    weighting = "1/y2")
run("michaelis_menten", "weight_y", "Noise 8% of Y, weighted by 1/Y of the curve.",
    y = list(relative_noise("michaelis_menten", "weight_y", 0.08)), weighting = "1/y")
run("michaelis_menten", "weight_x2", "Noise 8% of Y, weighted by 1/X².",
    y = list(relative_noise("michaelis_menten", "weight_x2", 0.08)), weighting = "1/x2")
run("exp_decay", "weight_sd2", "Noise 8% of Y, weighted by 1/SD² of the replicates.",
    y = list(relative_noise("exp_decay", "weight_sd2", 0.08, 4)), weighting = "1/sd2")

# User-defined equations, with bounds.
typed <- "A*EXP(-K*X) + C"
typed_model <- user_model(typed)
pt <- c(A = 90, K = 0.25, C = 10)
yt <- list(draw("user_defined", "decay", 0:12 * 2, pt, 6, 2, model = typed_model))
user_case <- function(case, description, ...) {
  profile_case("user_defined", case, description, 0:12 * 2, yt, pt, scale = c(A = 10, C = 10), relative = "K",
               model = typed_model, equation = typed, ...)
}
user_case("free", "A typed exponential decay without bounds.")
user_case("bounded", "The same with C kept within 12 and 16, narrower than its interval: its limits are the bounds.",
          lower = c(C = 12), upper = c(C = 16))
user_case("lower_bound", "The same with K kept above 0, which is far from its interval.", lower = c(K = 0))
molar <- "B*X/(K + X)"
pk <- c(B = 800, K = 1.5e-10)
profile_case("user_defined", "small_k", "Binding with K near 1.5e-10 M, kept at 0 or more: K is not on its bound.",
             lig9 * 1e-10, list(draw("user_defined", "small_k", lig9 * 1e-10, pk, 40, 2, model = user_model(molar))), pk,
             relative = c("B", "K"), model = user_model(molar), equation = molar, lower = c(K = 0))

message(sprintf("  profile_likelihood: %d limits found again by Newton steps, %d could not be: %s",
                .profile$checked - length(.profile$failed), length(.profile$failed), paste(.profile$failed, collapse = "; ")))
message(sprintf("  profile_likelihood: %d limits agree with stats::profile(), which does not get to %d others",
                .confint$limits, .confint$missing))
# The two checks cannot follow every limit; most of them they must (here: 566 and 16, 383 and
# 63; a few can differ with the platform's rounding).
stopifnot(.profile$checked - length(.profile$failed) >= 555L, length(.profile$failed) <= 24L,
          .confint$limits >= 370L, .confint$missing <= 75L)
