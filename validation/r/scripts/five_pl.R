# Five-parameter logistic (5PL, asymmetric sigmoidal) dose-response and standard curves,
# with each parameter's SE and 95% CI, the EC50 with its CI, R², Sy.x and the 95%
# confidence band.
#
# Curvis: curvis.analysis.fit.dose_response (to be written once this script is reviewed).
#
# On X' = log10(concentration) (or X' = X when x_is_log):
#
#   Y = Bottom + (Top - Bottom) / (1 + 10^((LogXb - X') * HillSlope))^S
#   LogXb = LogEC50 + log10(2^(1/S) - 1) / HillSlope
#
# as GraphPad Prism's "Asymmetrical (five parameter)" equation: LogEC50 is where the curve
# is halfway between Bottom and Top, S is the asymmetry (S = 1 is the 4PL). R/models.R has
# the equation, its gradient and the relation to drc::LL.5.
#
# - S is limited to 0.01-100. A fit that ends on a limit does not determine S: no fit
#   (as S grows the curve tends to a Gompertz curve and S loses its effect).
# - Reported form: as fitted, from starts with Top >= Bottom; the slope's sign says whether
#   the curve rises. The swapped form (Top < Bottom, slope negated) is a different curve
#   for S != 1. Every fit of this script has Top > Bottom (checked).
# - Concentration 0 (X' = -Inf) is the curve's limit: Bottom when rising, Top when falling.
# - Points, fit, SE, CI, band and the no-fit rules: R/nonlinear.R. EC50 = 10^LogEC50, its
#   CI 10^(CI of LogEC50).
#
# Cross-check: drc::drm(fct = LL.5()) finds the fit, minpack.lm::nlsLM refines it in drc's
# own parameters (b, c, d, log e, f; drc stops at a relative change of 1e-7), Gauss-Newton
# steps finish it, and the result, converted, must equal ours to 1e-6 of max(|value|, SE). With S fixed at 1 the fit
# must equal the 4PL's.

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "models.R"), local = TRUE)

# drc's LL.5 on X' = log10(concentration), with le = log10(e), in the form of R/nonlinear.R.
drc_ll5 <- list(
  name = "drc_ll5",
  params = c("b", "c", "d", "le", "f"),
  f = function(p, xl) {
    p[["c"]] + (p[["d"]] - p[["c"]]) / (1 + 10^(p[["b"]] * (xl - p[["le"]])))^p[["f"]]
  },
  grad = function(p, xl) {
    u <- 10^(p[["b"]] * (xl - p[["le"]]))
    g <- (1 + u)^(-p[["f"]])
    dz <- -p[["f"]] * g * u / (1 + u) * LN10
    span <- p[["d"]] - p[["c"]]
    cbind(b = span * dz * (xl - p[["le"]]), c = 1 - g, d = g, le = -span * dz * p[["b"]],
          f = -span * g * log1p(u))
  }
)

drc_check <- function(x, y, fixed) {
  if (length(fixed) || any(is.infinite(x))) return(NULL)
  d <- data.frame(xl = x, conc = 10^x, y = y)
  cf <- unname(coef(suppressWarnings(drc::drm(y ~ conc, data = d, fct = drc::LL.5()))))
  if (cf[5] <= 0) stop("drc ended at f <= 0")
  value <- function(xl, b, c, d, le, f) drc_ll5$f(c(b = b, c = c, d = d, le = le, f = f), xl)
  fit <- minpack.lm::nlsLM(y ~ value(xl, b, c, d, le, f), data = d,
                           start = list(b = cf[1], c = cf[2], d = cf[3], le = log10(cf[4]), f = cf[5]),
                           control = minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, maxiter = 1000))
  p <- polish(drc_ll5, coef(fit), drc_ll5$params, x, y)
  if (p[["d"]] < p[["c"]]) stop("drc found the form with Top < Bottom")
  h <- -p[["b"]]
  c(bottom = p[["c"]], top = p[["d"]],
    log_ec50 = p[["le"]] - log10(expm1(log(2) / p[["f"]])) / h, hill_slope = h, s = p[["f"]])
}

# The analytic gradient against central differences.
for (p in list(c(1, 9, -6, 1.3, 0.4), c(1, 9, -6, -0.8, 3), c(0, 2, 2, 2, 1))) {
  names(p) <- five_pl$params
  at <- p[["log_ec50"]] + c(-2, -0.7, 0, 0.4, 1.5)
  g <- five_pl$grad(p, at)
  for (nm in five_pl$params) {
    e <- 1e-5 * max(1, abs(p[[nm]]))
    up <- lo <- p
    up[[nm]] <- p[[nm]] + e
    lo[[nm]] <- p[[nm]] - e
    stopifnot(near((five_pl$f(up, at) - five_pl$f(lo, at)) / (2 * e), g[, nm], tolerance = 1e-7,
                   scale = max(abs(g[, nm]))))
  }
  stopifnot(near(five_pl$f(p, p[["log_ec50"]]), (p[["top"]] + p[["bottom"]]) / 2, tolerance = 1e-12))
}

simulate <- function(conc, p, sd, reps) {
  lapply(seq_len(reps), function(i) five_pl$f(p, log10(conc)) + rnorm(length(conc), sd = sd))
}
case <- function(case, description, x, y, truth, at = 10^seq(-10, -4, by = 1), ...) {
  span <- abs(truth[["top"]] - truth[["bottom"]])
  f <- nl_fixture(five_pl, case, description, x, y, at = at, truth = truth,
                  scale = c(bottom = 0.05 * span, top = 0.05 * span, log_ec50 = 0.3),
                  relative = c("hill_slope", "s"), crosscheck = drc_check,
                  lower = FIVE_PL_LOWER, upper = FIVE_PL_UPPER, ...)
  if (f$ok) stopifnot(f$p[["top"]] > f$p[["bottom"]])
  invisible(f)
}

# --- Cases ---------------------------------------------------------------------------

conc <- 10^seq(-10, -4, by = 0.5)                       # molar, 13 concentrations
base <- c(bottom = 0, top = 100, log_ec50 = -7, hill_slope = 1, s = 0.5)
p_b <- function(...) { p <- base; v <- c(...); p[names(v)] <- v; p }

case("clean", "13 concentrations, 3 replicates, noise 0.5% of the span, S = 0.5.", conc,
     simulate(conc, base, 0.5, 3), base)

fine <- 10^seq(-10, -4, by = 0.25)
noisy <- list(
  list(p = base, sd = 0.02, reps = 3, x = conc),
  list(p = base, sd = 0.04, reps = 3, x = conc),
  list(p = p_b(s = 0.3, hill_slope = 1.8), sd = 0.03, reps = 2, x = conc),
  list(p = p_b(s = 2), sd = 0.02, reps = 3, x = fine),
  list(p = p_b(hill_slope = -1), sd = 0.02, reps = 3, x = conc),
  list(p = p_b(hill_slope = -1.5, s = 0.4), sd = 0.04, reps = 3, x = conc),
  list(p = p_b(bottom = 0.05, top = 2.8, s = 0.6), sd = 0.02, reps = 2, x = conc),
  list(p = p_b(s = 1), sd = 0.03, reps = 3, x = conc),
  list(p = p_b(bottom = 1000, top = 50000, s = 0.35), sd = 0.03, reps = 3, x = conc),
  list(p = p_b(log_ec50 = -6, hill_slope = 1.3), sd = 0.05, reps = 3, x = fine)
)
for (i in seq_along(noisy)) {
  s <- noisy[[i]]
  span <- s$p[["top"]] - s$p[["bottom"]]
  case(sprintf("noisy_%02d", i),
       sprintf("Noise SD %.0f%% of the span, %d replicates, %d concentrations, S = %g, Hill slope %g.",
               100 * s$sd, s$reps, length(s$x), s$p[["s"]], s$p[["hill_slope"]]),
       s$x, simulate(s$x, s$p, s$sd * span, s$reps), s$p, expect_fit = !isFALSE(s$expect))
}

elisa <- c(0, 1000 / 2^(9:0))                            # pg/mL, a blank and 10 standards
p_elisa <- c(bottom = 0.06, top = 3.1, log_ec50 = 2.1, hill_slope = 2, s = 0.45)
y_elisa <- simulate(elisa, p_elisa, 0.02, 2)
case("zero_control", "An ELISA standard curve: a blank (0) and ten 2-fold dilutions, duplicates.",
     elisa, y_elisa, p_elisa, at = c(0, 2, 20, 200, 1000))

y_base <- simulate(conc, base, 2, 3)
case("log_x", "2% noise data with X entered as log10(concentration).", log10(conc), y_base, base,
     at = seq(-10, -4, by = 1), x_is_log = TRUE)
case("x_range", "The 2% noise data fitted on 1e-9.5 <= X <= 1e-4.5 only.", conc, y_base, base,
     x_min = 10^-9.5, x_max = 10^-4.5)
y_m <- y_base
y_m[[1]][c(2, 9)] <- NaN
y_m[[2]][c(5, 9)] <- NaN
y_m[[3]][12] <- NaN
x_m <- conc
x_m[7] <- NaN
case("missing", "Missing X and Y values: unbalanced replicates per row.", x_m, y_m, base)
case("ties", "Responses rounded to multiples of 5: many tied values.", conc,
     lapply(y_base, function(v) round(v / 5) * 5), base)
case("fixed_slope", "Hill slope fixed at 1.", conc, y_base, base, fixed = c(hill_slope = 1))
one <- case("fixed_s", "S fixed at 1: the 4PL.", conc, y_base, p_b(s = 1), fixed = c(s = 1))
xs <- rep(log10(conc), 3)
as_4pl <- nl_fit(four_pl, xs, unlist(y_base), perturbed_starts(base[four_pl$params], c(log_ec50 = 0.3)))
stopifnot(as_4pl$ok, near(unname(as_4pl$p), unname(one$p[four_pl$params]), tolerance = 1e-6))
i6 <- c(1, 5, 6, 7, 9, 13)
case("n_small", "Six concentrations, one replicate: df = 1.", conc[i6],
     list(five_pl$f(base, log10(conc[i6])) + c(0.3, -0.5, 0.4, -0.4, 0.5, -0.3)), base)
case("n_two", "Two points: fewer than the parameters, no fit.", conc[c(5, 9)], list(c(10, 90)),
     base, expect_fit = FALSE)
case("constant", "Every response is 42: nothing but the level is determined.", conc,
     list(rep(42, 13), rep(42, 13)), base, expect_fit = FALSE)
case("no_plateaus", "An exact straight line in log(concentration): the fit has no minimum.",
     conc, list(50 + 8 * (log10(conc) + 7)), base, expect_fit = FALSE)

nl_summary(five_pl)
