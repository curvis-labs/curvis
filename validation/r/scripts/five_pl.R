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
# - Form: Top >= Bottom when both are free; the slope's sign says whether the curve rises.
#   The swapped form (Top < Bottom, slope negated) is a different curve for S != 1 and is
#   not accepted: a start that ends there is passed over (`valid` in R/models.R), and when
#   every start does there is no fit. Case swapped_form has data made with it.
# - Concentration 0 (X' = -Inf) is the curve's limit: Bottom when rising, Top when falling.
# - Points, fit, SE, CI, band and the no-fit rules: R/nonlinear.R. EC50 = 10^LogEC50, its
#   CI 10^(CI of LogEC50).
#
# Cross-check: drc::drm(fct = LL.5()) finds the fit, nl_fit() refines it in drc's own
# parameters (b, c, d, log e, f; drc stops at a relative change of 1e-7), and the result,
# converted, must equal ours to 1e-6 of max(|value|, SE). With S fixed at 1 the fit
# must equal the 4PL's. Every fit must reach this check, and the script stops when
# drc fails on more than one of them.
#
# Every case has its own seed (seed_case() in R/fixture.R).

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "models.R"), local = TRUE)

# drc's LL.5 on X' = log10(concentration), with le = log10(e), in the form of R/nonlinear.R.
drc_ll5 <- list(
  name = "drc_ll5",
  params = c("b", "c", "d", "le", "f"),
  log_x = TRUE,
  f = function(p, xl) {
    p[["c"]] + (p[["d"]] - p[["c"]]) / (1 + 10^(p[["b"]] * (xl - p[["le"]])))^p[["f"]]
  },
  grad = function(p, xl) {
    u <- 10^(p[["b"]] * (xl - p[["le"]]))
    g <- (1 + u)^(-p[["f"]])
    dz <- -p[["f"]] * g * u / (1 + u) * LN10
    span <- p[["d"]] - p[["c"]]
    out <- cbind(b = span * dz * (xl - p[["le"]]), c = 1 - g, d = g, le = -span * dz * p[["b"]],
                 f = -span * g * log1p(u))
    # Concentration 0: the curve is c when it rises (b < 0) and d when it falls.
    zero <- is.infinite(xl)
    out[zero, ] <- rep(c(0, p[["b"]] < 0, p[["b"]] > 0, 0, 0), each = sum(zero))
    out
  },
  canonical = function(p, free) p
)

DRC_NAMES <- c(hill_slope = "b", bottom = "c", top = "d", s = "f")

drc_check <- function(x, y, fixed) {
  d <- data.frame(conc = 10^x, y = y)
  hold <- setNames(rep(NA_real_, 5), c("b", "c", "d", "e", "f"))
  hold[DRC_NAMES[names(fixed)]] <- ifelse(names(fixed) == "hill_slope", -fixed, fixed)
  cf <- coef(other_method(suppressWarnings(
    drc::drm(y ~ conc, data = d, fct = drc::LL.5(fixed = unname(hold))))))
  p <- hold
  p[sub(":.*", "", names(cf))] <- cf
  if (p[["f"]] <= 0) could_not_run("drc ended at f <= 0")
  start <- c(p[c("b", "c", "d")], le = log10(p[["e"]]), p["f"])
  held <- hold[!is.na(hold)]
  fit <- nl_fit(drc_ll5, x, y, list(start), held)
  if (!fit$ok) could_not_run("no fit from drc's: ", fit$reason)
  p <- fit$p
  if (p[["d"]] < p[["c"]]) could_not_run("drc found the form with Top < Bottom")
  h <- -p[["b"]]
  out <- c(bottom = p[["c"]], top = p[["d"]],
           log_ec50 = p[["le"]] - log10(expm1(log(2) / p[["f"]])) / h, hill_slope = h,
           s = p[["f"]])
  out[setdiff(names(out), names(fixed))]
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

simulate <- function(name, conc, p, sd, reps) {
  seed_case(paste0("five_pl/", name))
  lapply(seq_len(reps), function(i) five_pl$f(p, log10(conc)) + rnorm(length(conc), sd = sd))
}
# Fits made; each one must reach the cross-check.
.n_fits <- 0L

case <- function(case, description, x, y, truth, at = 10^seq(-10, -4, by = 1), ...) {
  span <- abs(truth[["top"]] - truth[["bottom"]])
  seed_case(paste0("five_pl/", case, "/starts"))
  f <- nl_fixture(five_pl, case, description, x, y, at = at, truth = truth,
                  scale = c(bottom = 0.05 * span, top = 0.05 * span, log_ec50 = 0.3),
                  relative = c("hill_slope", "s"), crosscheck = drc_check,
                  lower = FIVE_PL_LOWER, upper = FIVE_PL_UPPER, ...)
  if (f$ok) {
    stopifnot(f$p[["top"]] > f$p[["bottom"]])
    .n_fits <<- .n_fits + 1L
  }
  invisible(f)
}

# --- Cases ---------------------------------------------------------------------------

conc <- 10^seq(-10, -4, by = 0.5)                       # molar, 13 concentrations
base <- c(bottom = 0, top = 100, log_ec50 = -7, hill_slope = 1, s = 0.5)
p_b <- function(...) { p <- base; v <- c(...); p[names(v)] <- v; p }

case("clean", "13 concentrations, 3 replicates, noise 0.5% of the span, S = 0.5.", conc,
     simulate("clean", conc, base, 0.5, 3), base)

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
       s$x, simulate(sprintf("noisy_%02d", i), s$x, s$p, s$sd * span, s$reps), s$p)
}

elisa <- c(0, 1000 / 2^(9:0))                            # pg/mL, a blank and 10 standards
p_elisa <- c(bottom = 0.06, top = 3.1, log_ec50 = 2.1, hill_slope = 2, s = 0.45)
y_elisa <- simulate("zero_control", elisa, p_elisa, 0.02, 2)
case("zero_control", "An ELISA standard curve: a blank (0) and ten 2-fold dilutions, duplicates.",
     elisa, y_elisa, p_elisa, at = c(0, 2, 20, 200, 1000))

y_base <- simulate("base", conc, base, 2, 3)
case("log_x", "2% noise data with X entered as log10(concentration).", log10(conc), y_base, base,
     at = seq(-10, -4, by = 1), x_is_log = TRUE)
case("x_range", "The 2% noise data fitted on 10^-9.5 <= X <= 10^-4.5 only.", conc, y_base, base,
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

# S at its limits. A Gompertz curve is the 5PL as S grows without end: the fit ends at
# S = 100. An exponential rise that stops at Top is the 5PL as S goes to 0. There the data
# stop determining S (JtJ singular) well before S = 0.01, so that limit is only a guard.
half <- function(x) (log10(x) + 7) * 1.2
f_max <- case("s_upper_limit", "Points on a Gompertz curve, the limit of the 5PL as S grows: the fit ends at S = 100, so there is no fit.",
              conc, list(100 * exp(-log(2) * 10^(-half(conc)))), p_b(s = 20), expect_fit = FALSE)
f_min <- case("s_to_zero", "Points on an exponential rise that stops at Top, the limit of the 5PL as S goes to 0: S and the slope are not determined, so there is no fit.",
              conc, list(100 * pmin(1, 0.5 * 10^half(conc))), p_b(s = 0.05, hill_slope = 20), expect_fit = FALSE)
stopifnot(grepl("ended on its limit: s", f_max$reason, fixed = TRUE),
          grepl("singular", f_min$reason, fixed = TRUE))

# The other form: Top < Bottom.
swapped <- c(bottom = 100, top = 0, log_ec50 = -7, hill_slope = -1, s = 0.5)
case("swapped_form", "Rising data made with Top < Bottom and a negative slope (shallow at the high plateau): fitted with Top above Bottom.",
     conc, simulate("swapped_form", conc, swapped, 2, 3), p_b(s = 2))

nl_summary(five_pl)
stopifnot(.crosscheck$count == .n_fits, .crosscheck$failed <= 1L)
