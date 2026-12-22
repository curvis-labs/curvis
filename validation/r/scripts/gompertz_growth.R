# Gompertz growth, with each parameter's SE and 95% CI, R², Sy.x and the 95% confidence
# band.
#
# Curvis: curvis.analysis.fit.growth (to be written once this script is reviewed).
# Equation and definitions: docs/models.md.
#
#   Y = YM * (Y0 / YM)^exp(-K * X)
#
# as GraphPad Prism's "Gompertz growth": Y0 is the size at X = 0, YM the largest size (Y as
# X -> Inf for K > 0) and K the rate at which the growth rate falls (1/X units). Growth is
# fastest where Y = YM / e. Y0 and YM have the same sign (sizes: both positive), so the
# equation is fitted as YM * |Y0 / YM|^exp(-K X), which is the same curve there and has a
# value everywhere, and Y0 is reported with the sign of YM. K is unbounded.
# This is not the Gompertz curve for ln(N / N0), which starts at 0.
# Fit, SE, CI, band and the no-fit rules: validation/r/R/nonlinear.R.
#
# Cross-check, to 1e-6 of max(|value|, SE): stats::nls with the self-starting SSgompertz,
# Asym * exp(-b2 * b3^x), the same curve: YM = Asym, Y0 = Asym exp(-b2), K = -ln(b3)
# (where rounding stops it, with algorithm = "plinear").

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "model_cases.R"), local = TRUE)

model <- list(
  name = "gompertz_growth",
  params = c("y0", "ym", "k"),
  log_x = FALSE,
  f = function(p, x) p[["ym"]] * exp(log(abs(p[["y0"]] / p[["ym"]])) * exp(-p[["k"]] * x)),
  grad = function(p, x) {
    e <- exp(-p[["k"]] * x)
    l <- log(abs(p[["y0"]] / p[["ym"]]))
    g <- exp(l * e)
    cbind(y0 = p[["ym"]] * g * e / p[["y0"]], ym = g * (1 - e), k = -p[["ym"]] * g * l * x * e)
  },
  canonical = function(p, free) {
    if ("y0" %in% free) p[["y0"]] <- abs(p[["y0"]]) * sign(p[["ym"]])
    p
  },
  derived = list()
)
check_equation(model, "Y = YM*(Y0/YM)^EXP(-K*X)", c(Y0 = "y0", YM = "ym", K = "k"),
               c(y0 = 3, ym = 900, k = 0.12), c(0, 5, 10, 20, 60))

ssgompertz <- function(x, y, fixed) {
  if (length(fixed)) return(NULL)
  d <- data.frame(x = x, y = y)
  # From rough values: YM a little above the largest Y, and a line through
  # ln(ln(YM / Y)) = ln(b2) - K X (the self-start needs more distinct X than some cases have).
  asym <- 1.05 * max(y)
  use <- y > 0
  l <- coef(lm(log(log(asym / y[use])) ~ x[use]))
  start <- c(Asym = asym, b2 = exp(l[[1]]), b3 = exp(l[[2]]))
  cf <- tryCatch(tight_nls(y ~ SSgompertz(x, Asym, b2, b3), d, start), could_not_run = function(e) NULL)
  if (!is.null(cf)) {
    return(c(y0 = cf[["Asym"]] * exp(-cf[["b2"]]), ym = cf[["Asym"]], k = -log(cf[["b3"]])))
  }
  # Rounding can keep nls from its tolerance: then plinear, on ln(b2) and ln(K).
  plinear_fit(x, y, function(q, x) cbind(exp(-exp(q[1] - exp(q[2]) * x))),
              around(c(l[[1]], log(-l[[2]])), c(0.3, 0.3)),
              function(q, b) c(y0 = b[1] * exp(-exp(q[1])), ym = b[1], k = exp(q[2])))
}
run <- function(case, description, x, y, truth, at = c(0, 5, 15, 30, 60), ...) {
  seed_case(paste0("gompertz_growth/", case, "/starts"))
  nl_fixture(model, case, description, x, y, at = at, truth = truth,
             relative = model$params, crosscheck = ssgompertz, ...)
}
sim <- function(...) simulate_case(model, ...)

days <- c(0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 48)     # days
base <- c(y0 = 40, ym = 1800, k = 0.09)                    # tumour volume, mm³
p_b <- function(...) { p <- base; v <- c(...); p[names(v)] <- v; p }

run("clean", "12 days, 2 replicates, noise 0.5% of YM.", days, sim("clean", days, base, 9, 2), base)
noisy_cases(model, list(
  list(p = base, sd = 0.03, reps = 3, x = days),
  list(p = base, sd = 0.05, reps = 5, x = days),
  list(p = base, sd = 0.10, reps = 5, x = days),
  list(p = p_b(k = 0.06), sd = 0.04, reps = 4, x = days),
  list(p = p_b(y0 = 150), sd = 0.05, reps = 3, x = days),
  list(p = c(y0 = 0.05, ym = 1.6, k = 0.35), sd = 0.02, reps = 3, x = 0:18),
  list(p = c(y0 = 5e4, ym = 4e6, k = 0.05), sd = 0.04, reps = 3, x = seq(0, 120, by = 8)),
  list(p = base, sd = 0.05, reps = 1, x = seq(0, 60, by = 2)),
  list(p = c(y0 = 12, ym = 210, k = 0.03), sd = 0.03, reps = 2, x = seq(0, 180, by = 15)),
  list(p = p_b(k = 0.14), sd = 0.06, reps = 4, x = days)
), function(p) p[["ym"]], "YM", function(case, description, x, y, truth, ...) {
  run(case, description, x, y, truth, at = c(0, 0.2, 0.5, 1) * max(x), ...)
})
y <- sim("base", days, base, 60, 3)
run("x_range", "The base data fitted on 4 <= X <= 40 only.", days, y, base, x_min = 4, x_max = 40)
m <- with_missing(days, y, 7)
run("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, base)
run("ties", "Sizes rounded to multiples of 100: many tied values, zeros among them.", days,
    lapply(y, function(v) round(v / 100) * 100), base)
run("fixed_y0", "Y0 fixed at 40: YM and K are fitted.", days, y, base, fixed = c(y0 = 40))
i4 <- c(1, 5, 8, 12)
run("n_small", "Four days, one replicate: df = 1.", days[i4],
    list(model$f(base, days[i4]) + c(5, -12, 15, -8)), base)
run("n_two", "Two points: fewer than the parameters, no fit.", c(0, 24), list(c(40, 1100)), base,
    expect_fit = FALSE)
run("constant", "Every size is 42: K is not determined.", days, list(rep(42, 12), rep(42, 12)), base,
    expect_fit = FALSE)
run("no_converge", "Exact exponential growth: YM runs to infinity and K to 0, no minimum.", days,
    list(40 * exp(0.05 * days)), p_b(ym = 5000, k = 0.03), expect_fit = FALSE)
finish_model(model, 14L)
