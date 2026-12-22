# Enzyme kinetics beyond Michaelis-Menten: substrate inhibition, and the allosteric
# sigmoidal (Hill) equation, with each parameter's SE and 95% CI, R², Sy.x and the 95%
# confidence band.
#
# Curvis: curvis.analysis.fit.kinetics (to be extended once this script is reviewed).
# Equations and definitions: docs/models.md.
#
# Substrate inhibition (a second substrate molecule binds and stops the enzyme), X the
# substrate concentration and Y the initial velocity:
#
#   Y = Vmax * X / (Km + X * (1 + X / Ki))
#
# Vmax is the velocity without the inhibition, which the curve itself never reaches. A fit
# is accepted only with 0 < Ki <= 1000 * the largest X fitted (`valid`), when Ki is free. Ki
# -> Inf is Michaelis-Menten, and past it Ki is negative. At the limit the inhibition changes
# the velocity by less than 0.1% anywhere in the data.
#
# The limit does not catch all data without inhibition. The best 1 / Ki of such data is as
# often a little above 0 as below it, so about half of them get a fit, with a large Ki. What
# tells them apart is the CI: its lower limit is 0 or below exactly when 1 / Ki is within
# t * SE of 0 (delta method: SE(1 / Ki) = SE(Ki) / Ki², so both say Ki <= t * SE(Ki)), that is,
# when the data are compatible with plain Michaelis-Menten. Curvis then warns
# (docs/models.md); the case `weak_inhibition` has such a fit.
#
# Allosteric sigmoidal:
#
#   Y = Vmax * X^HillSlope / (Khalf^HillSlope + X^HillSlope)
#
# Khalf is the concentration at half of Vmax, HillSlope 1 is Michaelis-Menten,
# above 1 positive cooperativity. Khalf is positive; |Khalf| is fitted and reported, which
# gives the same curve and a value everywhere. A point with X < 0 is left out (a power of a
# negative number has no value); X = 0 gives Y = 0 for HillSlope > 0.
#
# Fit, SE, CI, band and the no-fit rules: validation/r/R/nonlinear.R.
#
# Cross-checks, to 1e-6 of max(|value|, SE): substrate inhibition with
# stats::nls(algorithm = "plinear"); the allosteric equation with plinear too, and as the 4PL
# of R/models.R on log10(X) with Bottom fixed at 0 (Khalf = 10^LogEC50), the same curve.

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "models.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "model_cases.R"), local = TRUE)

# --- Substrate inhibition ---------------------------------------------------------------

KI_LIMIT <- 1000
inhibition <- list(
  name = "substrate_inhibition",
  params = c("vmax", "km", "ki"),
  log_x = FALSE,
  f = function(p, x) p[["vmax"]] * x / (p[["km"]] + x * (1 + x / p[["ki"]])),
  grad = function(p, x) {
    d <- p[["km"]] + x * (1 + x / p[["ki"]])
    cbind(vmax = x / d, km = -p[["vmax"]] * x / d^2, ki = p[["vmax"]] * x^3 / (d * p[["ki"]])^2)
  },
  canonical = function(p, free) p,
  valid = function(p, free, x) {
    !("ki" %in% free) || (p[["ki"]] > 0 && p[["ki"]] <= KI_LIMIT * max(x))
  },
  derived = list()
)
check_equation(inhibition, "Y = Vmax*X/(Km + X*(1 + X/Ki))", c(Vmax = "vmax", Km = "km", Ki = "ki"),
               c(vmax = 120, km = 6, ki = 40), c(0, 1, 6, 20, 200))

inhibition_plinear <- function(x, y, fixed) {
  if (length(fixed)) return(NULL)
  r <- log(range(x[x > 0]))
  plinear_fit(x, y, function(q, x) cbind(x / (exp(q[1]) + x * (1 + x / exp(q[2])))),
              around(r[1] + c(0.4, 0.7) * diff(r), c(0.2, 0.2) * diff(r)),
              function(q, b) c(vmax = b[1], km = exp(q[1]), ki = exp(q[2])))
}
run_inh <- function(case, description, x, y, truth, at = c(0, 0.2, 1, 5, 20) * truth[["km"]], ...) {
  seed_case(paste0("substrate_inhibition/", case, "/starts"))
  nl_fixture(inhibition, case, description, x, y, at = at, truth = truth,
             relative = inhibition$params, crosscheck = inhibition_plinear, ...)
}
s11 <- c(0.5, 1, 2, 4, 8, 12, 20, 40, 80, 160, 320)       # µM
bi <- c(vmax = 120, km = 6, ki = 60)
peak <- function(p) p[["vmax"]] / (1 + 2 * sqrt(p[["km"]] / p[["ki"]]))   # the highest velocity
simi <- function(...) simulate_case(inhibition, ...)
p_i <- function(...) { p <- bi; v <- c(...); p[names(v)] <- v; p }
run_inh("clean", "11 substrate concentrations, 2 replicates, noise 1% of the peak.", s11,
        simi("clean", s11, bi, 0.01 * peak(bi), 2), bi)
noisy_cases(inhibition, list(
  list(p = bi, sd = 0.05, reps = 3, x = s11),
  list(p = bi, sd = 0.08, reps = 3, x = s11),
  list(p = bi, sd = 0.12, reps = 4, x = s11),
  list(p = p_i(ki = 200), sd = 0.05, reps = 3, x = s11),
  list(p = p_i(ki = 25), sd = 0.05, reps = 3, x = s11),
  list(p = c(vmax = 0.9, km = 2e-6, ki = 4e-5), sd = 0.05, reps = 2, x = 1e-6 * s11 / 2),
  list(p = c(vmax = 5200, km = 150, ki = 900), sd = 0.04, reps = 2, x = 12 * s11),
  list(p = bi, sd = 0.05, reps = 1, x = s11),
  list(p = bi, sd = 0.07, reps = 4, x = c(0, s11)),
  list(p = p_i(km = 15, ki = 100), sd = 0.05, reps = 3, x = s11)
), peak, "the peak velocity", run_inh)
yi <- simi("base", s11, bi, 3, 3)
run_inh("x_range", "The base data fitted on 1 <= X <= 160 only.", s11, yi, bi, x_min = 1, x_max = 160)
m <- with_missing(s11, yi, 8)
run_inh("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, bi)
run_inh("ties", "Velocities rounded to multiples of 10: many tied values.", s11,
        lapply(yi, function(v) round(v / 10) * 10), bi)
run_inh("fixed_ki", "Ki fixed at 60: Vmax and Km are fitted.", s11, yi, bi, fixed = c(ki = 60))
i4 <- c(1, 4, 7, 10)
run_inh("n_small", "Four concentrations, one replicate: df = 1.", s11[i4],
        list(inhibition$f(bi, s11[i4]) + c(0.5, -1, 1.2, -0.6)), bi)
run_inh("n_two", "Two points: fewer than the parameters, no fit.", c(2, 80), list(c(30, 50)), bi,
        expect_fit = FALSE)
run_inh("constant", "Every velocity is 42: no fit.", s11, list(rep(42, 11), rep(42, 11)), bi,
        expect_fit = FALSE)
mm <- c(vmax = 120, km = 6)
# Michaelis-Menten data with a small upward bend at high X: the best curve has Ki < 0.
run_inh("no_inhibition", "Velocities that keep rising slightly above a Michaelis-Menten curve: no inhibition (the best Ki is negative), no fit.",
        s11, list(mm[["vmax"]] * s11 / (mm[["km"]] + s11) + 0.03 * s11), bi, expect_fit = FALSE)
weak <- run_inh("weak_inhibition", "Ki = 4000 with a scatter of 6 up and down: a fit whose CI of Ki reaches below 0, so no inhibition is shown.",
                s11, lapply(c(6, -6), function(e) inhibition$f(p_i(ki = 4000), s11) + e * rep_len(c(1, 1, -1), 11)),
                p_i(ki = 4000))
stopifnot(weak$p[["ki"]] < qt(0.975, weak$df) * sqrt(weak$rss / weak$df * weak$inv["ki", "ki"]))
# The limit counts the points that are fitted: 1000 * 320 with every row, 1000 * 160 without
# the highest. Ki = 240000 lies between the two; the noise is small enough to see it.
b_far <- p_i(ki = 240000)
y_far <- simi("ki_limit", s11, b_far, 3e-3, 3)
run_inh("ki_below_limit", "Ki near 240000, fitted up to X = 320: below the limit of 1000 times that, a fit.",
        s11, y_far, b_far)
run_inh("ki_limit_x_range", "The same data fitted on X <= 160 only: Ki is above 1000 times 160, no fit.",
        s11, y_far, b_far, x_max = 160, expect_fit = FALSE)
run_inh("ki_limit_missing", "The same data without a Y value at X = 320: the limit counts fitted points only, no fit.",
        s11, lapply(y_far, function(v) replace(v, 11, NaN)), b_far, expect_fit = FALSE)
run_inh("no_converge", "An exact straight line through 0: no parameter is determined.", s11,
        list(0.3 * s11), bi, expect_fit = FALSE)
finish_model(inhibition, 15L)

# --- Allosteric sigmoidal ---------------------------------------------------------------

allosteric <- list(
  name = "allosteric_sigmoidal",
  params = c("vmax", "k_half", "hill_slope"),
  log_x = FALSE,
  no_negative_x = TRUE,
  f = function(p, x) p[["vmax"]] / (1 + (abs(p[["k_half"]]) / x)^p[["hill_slope"]]),
  grad = function(p, x) {
    l <- log(abs(p[["k_half"]]) / x)
    g <- 1 / (1 + exp(p[["hill_slope"]] * l))
    w <- p[["vmax"]] * g * (1 - g)
    finite_or_zero(cbind(vmax = g, k_half = -w * p[["hill_slope"]] / p[["k_half"]], hill_slope = -w * l))
  },
  canonical = function(p, free) {
    if ("k_half" %in% free) p[["k_half"]] <- abs(p[["k_half"]])
    p
  },
  derived = list()
)
check_equation(allosteric, "Y = Vmax*X^HillSlope/(Khalf^HillSlope + X^HillSlope)", c(Vmax = "vmax", Khalf = "k_half", HillSlope = "hill_slope"),
               c(vmax = 90, k_half = 8, hill_slope = 2.3), c(0.5, 3, 8, 20, 200))
stopifnot(allosteric$f(c(vmax = 90, k_half = 8, hill_slope = 2.3), 0) == 0)

allosteric_check <- function(x, y, fixed) {
  if (length(fixed)) return(NULL)
  start <- c(bottom = 0, top = max(y), log_ec50 = median(log10(x[x > 0])), hill_slope = 1.5)
  f4 <- nl_fit(four_pl, log10(x), y, perturbed_starts(start, c(log_ec50 = 0.5), "hill_slope", 8L),
               c(bottom = 0))
  if (!f4$ok) could_not_run("no 4PL fit")
  as_4pl <- c(vmax = f4$p[["top"]], k_half = 10^f4$p[["log_ec50"]], hill_slope = f4$p[["hill_slope"]])
  # The 4PL goes through nl_fit() too; plinear, on ln(Khalf) and ln(HillSlope), does not.
  r <- log(range(x[x > 0]))
  other <- plinear_fit(x, y, function(q, x) cbind(plogis(exp(q[2]) * (log(x) - q[1]))),
                       around(c(mean(r), log(1.5)), c(0.25 * diff(r), 0.7)),
                       function(q, b) c(vmax = b[1], k_half = exp(q[1]), hill_slope = exp(q[2])))
  for (nm in names(as_4pl)) {
    if (!near(other[[nm]], as_4pl[[nm]], tolerance = 1e-6)) {
      stop("plinear and the 4PL disagree on ", nm, ": ", signif(other[[nm]], 10), ", ",
           signif(as_4pl[[nm]], 10))
    }
  }
  other
}
run_all <- function(case, description, x, y, truth, at = c(0, 0.3, 1, 2, 5) * truth[["k_half"]], ...) {
  seed_case(paste0("allosteric_sigmoidal/", case, "/starts"))
  nl_fixture(allosteric, case, description, x, y, at = at, truth = truth,
             relative = allosteric$params, crosscheck = allosteric_check, ...)
}
s10 <- c(0.5, 1, 2, 4, 6, 8, 12, 20, 40, 80)              # mM
ba <- c(vmax = 90, k_half = 8, hill_slope = 2.3)
sima <- function(...) simulate_case(allosteric, ...)
p_a <- function(...) { p <- ba; v <- c(...); p[names(v)] <- v; p }
run_all("clean", "10 substrate concentrations, 2 replicates, noise 1% of Vmax.", s10,
        sima("clean", s10, ba, 0.9, 2), ba)
noisy_cases(allosteric, list(
  list(p = ba, sd = 0.05, reps = 3, x = s10),
  list(p = ba, sd = 0.10, reps = 2, x = s10),
  list(p = ba, sd = 0.15, reps = 4, x = s10),
  list(p = p_a(hill_slope = 1), sd = 0.05, reps = 3, x = s10),
  list(p = p_a(hill_slope = 0.7), sd = 0.04, reps = 3, x = s10),
  list(p = p_a(hill_slope = 4), sd = 0.06, reps = 2, x = s10),
  list(p = c(vmax = 0.02, k_half = 3e-5, hill_slope = 1.8), sd = 0.06, reps = 2, x = 4e-6 * s10),
  list(p = c(vmax = 7400, k_half = 350, hill_slope = 2.8), sd = 0.08, reps = 3, x = 50 * s10),
  list(p = ba, sd = 0.06, reps = 1, x = c(0, s10)),
  list(p = p_a(k_half = 15), sd = 0.08, reps = 3, x = c(0, s10))
), function(p) p[["vmax"]], "Vmax", run_all)
ya <- sima("base", s10, ba, 4, 3)
run_all("x_range", "The base data fitted on 1 <= X <= 40 only.", s10, ya, ba, x_min = 1, x_max = 40)
m <- with_missing(s10, ya, 7)
run_all("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, ba)
run_all("negative_x", "A row with X = -1 and one with X = 0 before the base data: the negative X is left out, the 0 is used.",
        c(-1, 0, s10), lapply(ya, function(v) c(5, 1, v)), ba)
run_all("ties", "Velocities rounded to multiples of 10: many tied values.", s10,
        lapply(ya, function(v) round(v / 10) * 10), ba)
run_all("fixed_hill_slope", "Hill slope fixed at 1: Michaelis-Menten.", s10, ya, p_a(hill_slope = 1), fixed = c(hill_slope = 1))
i4 <- c(2, 5, 7, 9)
run_all("n_small", "Four concentrations, one replicate: df = 1.", s10[i4],
        list(allosteric$f(ba, s10[i4]) + c(0.5, -1.5, 1, -0.5)), ba)
run_all("n_two", "Two points: fewer than the parameters, no fit.", c(4, 20), list(c(15, 80)), ba,
        expect_fit = FALSE)
run_all("constant", "Every velocity is 42: no fit.", s10, list(rep(42, 10), rep(42, 10)), ba,
        expect_fit = FALSE)
run_all("no_converge", "An exact power of X (X^1.5), far below saturation: Vmax and Khalf run to infinity, no minimum.",
        s10, list(0.4 * s10^1.5), c(vmax = 900, k_half = 200, hill_slope = 1.5), expect_fit = FALSE)
finish_model(allosteric, 16L)
