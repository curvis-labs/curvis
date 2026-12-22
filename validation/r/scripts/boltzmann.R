# Boltzmann sigmoid (voltage dependence of activation or inactivation), with each
# parameter's SE and 95% CI, R², Sy.x and the 95% confidence band.
#
# Curvis: curvis.analysis.fit.sigmoid (to be written once this script is reviewed).
# Equation and definitions: docs/models.md.
#
#   Y = Bottom + (Top - Bottom) / (1 + exp((V50 - X) / Slope))
#
# on X itself (a voltage, so X may be negative or 0), not on its logarithm. V50 is the X
# halfway between Bottom and Top; Slope is in X units: the larger, the shallower (the
# curve's slope at V50 is (Top - Bottom) / (4 Slope)). Positive rises, negative falls.
# Reported form: Top >= Bottom; otherwise Top and Bottom are swapped and Slope is negated,
# the same curve (needs all three free), as for the 4PL.
# Fit, SE, CI, band and the no-fit rules: validation/r/R/nonlinear.R.
#
# Cross-check, to 1e-6 of max(|value|, SE): stats::nls with the self-starting SSfpl
# (A = Bottom, B = Top, xmid = V50, scal = Slope), the same curve (where rounding stops
# it, with algorithm = "plinear"). NIST's Rat42,
# y = b1 / (1 + exp(b2 - b3 x)), is this model with Bottom fixed at 0 (Top = b1,
# V50 = b2 / b3, Slope = 1 / b3); Curvis is also tested on its certified values (nist_nls).

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "model_cases.R"), local = TRUE)

model <- list(
  name = "boltzmann",
  params = c("bottom", "top", "v50", "slope"),
  log_x = FALSE,
  f = function(p, x) {
    p[["bottom"]] + (p[["top"]] - p[["bottom"]]) * plogis((x - p[["v50"]]) / p[["slope"]])
  },
  grad = function(p, x) {
    z <- (x - p[["v50"]]) / p[["slope"]]
    g <- plogis(z)
    w <- (p[["top"]] - p[["bottom"]]) * g * plogis(-z) / p[["slope"]]
    cbind(bottom = plogis(-z), top = g, v50 = -w, slope = -w * z)
  },
  canonical = function(p, free) {
    if (all(c("bottom", "top", "slope") %in% free) && p[["top"]] < p[["bottom"]]) {
      p[c("bottom", "top", "slope")] <- c(p[["top"]], p[["bottom"]], -p[["slope"]])
    }
    p
  },
  derived = list()
)
check_equation(model, "Y = Bottom + (Top - Bottom)/(1 + EXP((V50 - X)/Slope))",
               c(Bottom = "bottom", Top = "top", V50 = "v50", Slope = "slope"),
               c(bottom = 0.05, top = 0.98, v50 = -25, slope = 6), c(-80, -40, -25, -10, 0, 40))

ssfpl <- function(x, y, fixed) {
  if (length(fixed)) return(NULL)
  d <- data.frame(x = x, y = y)
  # Plain nls from rough values read off the data, then a tight tolerance.
  up <- cor(x, y) > 0
  start <- c(A = min(y), B = max(y), xmid = x[which.min(abs(y - mean(range(y))))],
             scal = (if (up) 1 else -1) * diff(range(x)) / 15)
  cf <- tryCatch(tight_nls(y ~ SSfpl(x, A, B, xmid, scal), d, start), could_not_run = function(e) NULL)
  if (!is.null(cf)) {
    return(c(bottom = cf[["A"]], top = cf[["B"]], v50 = cf[["xmid"]], slope = cf[["scal"]]))
  }
  # Rounding can keep nls from its tolerance: then plinear, on V50 and Slope.
  plinear_fit(x, y, function(q, x) {
    g <- plogis((x - q[1]) / q[2])
    cbind(1 - g, g)
  }, around(start[c("xmid", "scal")], abs(start[["scal"]]) * c(1, 0.4)),
  function(q, b) c(bottom = b[1], top = b[2], v50 = q[1], slope = q[2]))
}
run <- function(case, description, x, y, truth, at = c(-80, -40, -20, 0, 40), ...) {
  seed_case(paste0("boltzmann/", case, "/starts"))
  span <- abs(truth[["top"]] - truth[["bottom"]])
  nl_fixture(model, case, description, x, y, at = at, truth = truth,
             scale = c(bottom = 0.05 * span, top = 0.05 * span, v50 = abs(truth[["slope"]])),
             relative = "slope", crosscheck = ssfpl, ...)
}
sim <- function(...) simulate_case(model, ...)

mv <- seq(-80, 40, by = 10)                                # mV
base <- c(bottom = 0, top = 1, v50 = -25, slope = 7)       # G / Gmax: activation
p_b <- function(...) { p <- base; v <- c(...); p[names(v)] <- v; p }

run("clean", "13 voltages, 3 replicates, noise 1% of the span.", mv, sim("clean", mv, base, 0.01, 3), base)
noisy_cases(model, list(
  list(p = base, sd = 0.05, reps = 3, x = mv),
  list(p = base, sd = 0.08, reps = 4, x = mv),
  list(p = base, sd = 0.15, reps = 5, x = mv),
  list(p = p_b(v50 = -55, slope = -6), sd = 0.05, reps = 3, x = seq(-120, 0, by = 10)),
  list(p = p_b(v50 = -60, slope = -9, bottom = 0.1), sd = 0.08, reps = 4, x = seq(-120, 0, by = 10)),
  list(p = p_b(slope = 12), sd = 0.05, reps = 3, x = mv),
  list(p = c(bottom = -20, top = 2500, v50 = 5, slope = 9), sd = 0.06, reps = 2, x = seq(-60, 80, by = 10)),
  list(p = p_b(slope = 4), sd = 0.06, reps = 1, x = seq(-80, 40, by = 5)),
  list(p = c(bottom = 0, top = 1, v50 = 54.2, slope = 1.8), sd = 0.04, reps = 2, x = seq(40, 70, by = 2)),
  list(p = p_b(v50 = -10), sd = 0.10, reps = 5, x = mv)
), function(p) p[["top"]] - p[["bottom"]], "the span", function(case, description, x, y, truth, ...) {
  run(case, description, x, y, truth, at = truth[["v50"]] + c(-3, -1, 0, 1, 3) * abs(truth[["slope"]]), ...)
})
y <- sim("base", mv, base, 0.04, 3)
run("top_below_bottom", "Falling data started from Top < Bottom and a positive slope: reported with Top above Bottom.",
    mv, sim("top_below_bottom", mv, p_b(slope = -7), 0.04, 3), p_b(bottom = 1, top = 0))
run("x_range", "The base data fitted on -70 <= X <= 30 only.", mv, y, base, x_min = -70, x_max = 30)
m <- with_missing(mv, y, 8)
run("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, base)
run("ties", "Responses rounded to multiples of 0.1: many tied values.", mv,
    lapply(y, function(v) round(v * 10) / 10), base)
run("fixed_plateaus", "Bottom fixed at 0 and Top at 1: V50 and Slope are fitted.", mv, y, base,
    fixed = c(bottom = 0, top = 1))
i5 <- c(1, 5, 6, 7, 11)
run("n_small", "Five voltages, one replicate: df = 1.", mv[i5],
    list(model$f(base, mv[i5]) + c(0.01, -0.02, 0.015, -0.01, 0.005)), base)
run("n_two", "Two points: fewer than the parameters, no fit.", c(-60, 10), list(c(0.02, 0.97)), base,
    expect_fit = FALSE)
run("constant", "Every response is 0.42: nothing but the level is determined.", mv,
    list(rep(0.42, 13), rep(0.42, 13)), base, expect_fit = FALSE)
run("no_converge", "An exact straight line: the fit has no minimum (Slope -> Inf).", mv,
    list(0.5 + 0.002 * mv), base, expect_fit = FALSE)
finish_model(model, 15L)
