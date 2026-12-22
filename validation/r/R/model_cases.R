# Shared by the scripts of the models of step 9.6 (binding.R, two_phase.R,
# enzyme_kinetics.R, boltzmann.R, gompertz_growth.R): checks of a model's equation and
# gradient, an independent second fit, and the cases every model has.
#
# Needs R/nonlinear.R, R/equations.R (user_model(), check_gradient()).

# The model's own function and gradient against the equation as docs/models.md and the
# Analyze dialog show it (`equation`, in Curvis' formula language, with the display names
# mapped by `names`: c(Y0 = "y0", ...)), at parameters `p` and X values `x`. The gradient
# of the typed equation is derived symbolically, so a slip in either shows.
check_equation <- function(model, equation, names, p, x) {
  typed <- user_model(sub("^Y *= *", "", equation))
  stopifnot(setequal(typed$params, base::names(names)), setequal(names, model$params))
  q <- setNames(p[names[typed$params]], typed$params)
  scale <- max(abs(model$f(p, x)))
  stopifnot(near(typed$f(q, x), model$f(p, x), tolerance = 1e-12, scale = scale))
  g <- model$grad(p, x)
  t <- typed$grad(q, x)
  for (v in typed$params) {
    col <- g[, names[[v]]]
    stopifnot(near(t[, v], col, tolerance = 1e-9, scale = max(abs(col))))
  }
  check_gradient(model, p, x, model$name)
}

# A second fit with another algorithm: stats::nls(algorithm = "plinear") (Golub-Pereyra
# variable projection), which searches only the parameters that enter nonlinearly and
# solves the linear ones exactly. `basis(q, x)` is the matrix of the linear terms at the
# nonlinear parameters q; `back(q, b)` turns q and the coefficients b into the model's
# parameters. From each start in `starts` (vectors of q); the lowest RSS wins. Rounding
# can keep plinear from a tight tolerance; it then stops at 1e-4, and a Nelder-Mead search
# (stats::optim) of the residual sum of squares, with the linear terms solved exactly at
# every step, goes on from there.
plinear_fit <- function(x, y, basis, starts, back) {
  best <- NULL
  k <- length(starts[[1]])
  names_q <- paste0("q", seq_len(k))
  env <- new.env(parent = globalenv())
  env$.basis <- function(x, ...) basis(c(...), x)
  form <- as.formula(paste0("y ~ .basis(x, ", paste(names_q, collapse = ", "), ")"), env = env)
  for (s in starts) {
    for (tol in c(1e-9, 1e-8, 1e-4)) {
      fit <- tryCatch(suppressWarnings(
        nls(form, data = data.frame(x = x, y = y), start = as.list(setNames(s, names_q)),
            algorithm = "plinear", control = nls.control(tol = tol, maxiter = 500))),
        error = function(e) NULL)
      if (!is.null(fit)) break
    }
    if (is.null(fit)) next
    if (is.null(best) || deviance(fit) < deviance(best$fit)) best <- list(fit = fit, tol = tol)
  }
  if (is.null(best)) could_not_run("plinear did not converge")
  cf <- unname(coef(best$fit))
  q <- cf[seq_len(k)]
  b <- cf[-seq_len(k)]
  if (best$tol > 1e-8) {
    linear <- function(q) qr(basis(q, x))
    rss <- function(q) sum(qr.resid(linear(q), y)^2)
    # Twice: the second search starts with a fresh simplex around the end of the first.
    for (i in 1:2) {
      q <- optim(q, rss, control = list(reltol = 1e-16, maxit = 5000, parscale = rep(1e-3, k)))$par
    }
    b <- qr.coef(linear(q), y)
  }
  back(q, unname(b))
}

# q itself and every combination of q -/+ d.
around <- function(q, d) {
  g <- as.matrix(expand.grid(lapply(seq_along(q), function(i) q[i] + c(0, -d[i], d[i]))))
  lapply(seq_len(nrow(g)), function(i) unname(g[i, ]))
}

# Noisy data on the curve, one seed per case.
simulate_case <- function(model, case, x, p, sd, reps) {
  seed_case(paste0(model$name, "/", case))
  xf <- if (model$log_x) log10(x) else x
  lapply(seq_len(reps), function(i) model$f(p, xf) + rnorm(length(x), sd = sd))
}

# Realistic designs: `noisy` is a list of list(p, sd (a fraction of size(p)), reps, x,
# optionally expect = FALSE for a draw whose best fit is not determined).
# `run(case, description, x, y, truth, ...)` writes one fixture. Returns the number of
# fits that are determined.
noisy_cases <- function(model, noisy, size, of, run) {
  ok <- 0L
  for (i in seq_along(noisy)) {
    s <- noisy[[i]]
    name <- sprintf("noisy_%02d", i)
    f <- run(name, sprintf("Noise SD %g%% of %s, %d replicate(s), %d X values.%s", 100 * s$sd, of,
                           s$reps, length(s$x),
                           if (isFALSE(s$expect)) " The data do not determine the parameters: no fit." else ""),
             s$x, simulate_case(model, name, s$x, s$p, s$sd * size(s$p), s$reps), s$p,
             expect_fit = !isFALSE(s$expect))
    ok <- ok + f$ok
  }
  message(sprintf("  %s: %d of %d noisy cases have a determined fit", model$name, ok, length(noisy)))
  invisible(ok)
}

# Missing values: two Y values of the first column and one of the second, one X.
with_missing <- function(x, y, x_at) {
  y[[1]][c(2, 6)] <- NaN
  y[[2]][4] <- NaN
  x[x_at] <- NaN
  list(x = x, y = y)
}

# Prints the cross-check summary, stops when fewer than `at_least` were tried or more than
# `may_fail` could not run (rounding can stop the other method), and starts counting again for the next model of the script.
finish_model <- function(model, at_least, may_fail = 1L) {
  nl_summary(model)
  stopifnot(.crosscheck$count >= at_least, .crosscheck$failed <= may_fail)
  .crosscheck$count <- 0L
  .crosscheck$failed <- 0L
  .crosscheck$reasons <- character()
}
