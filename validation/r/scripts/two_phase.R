# Two-phase exponential association and decay, with each parameter's SE and 95% CI, the
# span, the half-life and tau of each phase with their CIs, R², Sy.x and the 95%
# confidence band.
#
# Curvis: curvis.analysis.fit.kinetics (to be extended once this script is reviewed).
# Equations and definitions: docs/models.md.
#
#   decay:        Y = Plateau + (Y0 - Plateau) * (FracFast * exp(-KFast * X)
#                                                 + (1 - FracFast) * exp(-KSlow * X))
#   association:  Y = Y0 + (Plateau - Y0) * (FracFast * (1 - exp(-KFast * X))
#                                            + (1 - FracFast) * (1 - exp(-KSlow * X)))
#
# The two describe the same curves, as the one-phase equations do, and are reported with
# KFast >= KSlow: otherwise the phases are swapped and FracFast becomes 1 - FracFast (needs
# FracFast, KFast and KSlow free). FracFast is a fraction (GraphPad Prism's PercentFast is
# 100 times it), as Frac in the biphasic dose-response curve. Every parameter is
# unbounded; a FracFast outside 0-1 is a curve whose phases go in opposite directions.
# Derived:
# - Span = Y0 - Plateau (decay) or Plateau - Y0 (association): SE = sqrt(cᵀVc).
# - Half-life (decay) or half-time (association) ln(2) / K and tau 1 / K of each phase, for
#   K > 0 only; CI from the CI of K, with upper limit Inf when K's lower limit is <= 0.
# Fit, SE, CI, band and the no-fit rules: validation/r/R/nonlinear.R.
#
# Cross-check, to 1e-6 of max(|value|, SE): stats::nls(algorithm = "plinear"), which
# searches the two rate constants alone. NIST's MGH17, y = b1 + b2 exp(-x b4) + b3 exp(-x b5),
# is this model; Curvis is also tested on its certified values (nist_nls).

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "model_cases.R"), local = TRUE)

two_phase <- function(name, rising, time_name) {
  list(
    name = name,
    params = c("y0", "plateau", "frac_fast", "k_fast", "k_slow"),
    log_x = FALSE,
    f = function(p, x) {
      s <- p[["frac_fast"]] * exp(-p[["k_fast"]] * x) + (1 - p[["frac_fast"]]) * exp(-p[["k_slow"]] * x)
      p[["plateau"]] + (p[["y0"]] - p[["plateau"]]) * s
    },
    grad = function(p, x) {
      e1 <- exp(-p[["k_fast"]] * x)
      e2 <- exp(-p[["k_slow"]] * x)
      fr <- p[["frac_fast"]]
      s <- fr * e1 + (1 - fr) * e2
      d <- p[["y0"]] - p[["plateau"]]
      cbind(y0 = s, plateau = 1 - s, frac_fast = d * (e1 - e2), k_fast = -d * fr * x * e1,
            k_slow = -d * (1 - fr) * x * e2)
    },
    canonical = function(p, free) {
      if (all(c("frac_fast", "k_fast", "k_slow") %in% free) && p[["k_fast"]] < p[["k_slow"]]) {
        p[c("k_fast", "k_slow")] <- p[c("k_slow", "k_fast")]
        p[["frac_fast"]] <- 1 - p[["frac_fast"]]
      }
      p
    },
    derived = c(
      list(list(name = "span",
                value = function(p) if (rising) p[["plateau"]] - p[["y0"]] else p[["y0"]] - p[["plateau"]],
                linear = if (rising) c(y0 = -1, plateau = 1) else c(y0 = 1, plateau = -1))),
      unlist(lapply(c("fast", "slow"), function(phase) {
        k <- paste0("k_", phase)
        list(list(name = paste0(time_name, "_", phase), from = k, map = function(k) log(2) / k,
                  reciprocal = TRUE),
             list(name = paste0("tau_", phase), from = k, map = function(k) 1 / k, reciprocal = TRUE))
      }), recursive = FALSE))
  )
}
decay <- two_phase("two_phase_decay", FALSE, "half_life")
association <- two_phase("two_phase_association", TRUE, "half_time")
SHOWN <- c(Y0 = "y0", Plateau = "plateau", FracFast = "frac_fast", KFast = "k_fast", KSlow = "k_slow")
check_equation(decay,
  "Y = Plateau + (Y0 - Plateau)*(FracFast*EXP(-KFast*X) + (1 - FracFast)*EXP(-KSlow*X))",
  SHOWN, c(y0 = 100, plateau = 10, frac_fast = 0.6, k_fast = 1, k_slow = 0.08), c(0, 0.5, 2, 10, 40))
check_equation(association,
  "Y = Y0 + (Plateau - Y0)*(FracFast*(1 - EXP(-KFast*X)) + (1 - FracFast)*(1 - EXP(-KSlow*X)))",
  SHOWN, c(y0 = 5, plateau = 90, frac_fast = 0.4, k_fast = 1, k_slow = 0.08), c(0, 0.5, 2, 10, 40))

plinear_check <- function(x, y, fixed) {
  if (length(fixed)) return(NULL)
  width <- diff(range(x))
  # Log rate constants: 1.5 and 12 half-lives in the X range, and around them.
  plinear_fit(x, y, function(q, x) cbind(1, exp(-exp(q[1]) * x), exp(-exp(q[2]) * x)),
              around(log(c(12, 1.5) * log(2) / width), c(1, 0.7)), function(q, b) {
    o <- order(-q)
    y0 <- sum(b)
    c(y0 = y0, plateau = b[1], frac_fast = b[1 + o[1]] / (y0 - b[1]), k_fast = exp(q[o[1]]),
      k_slow = exp(q[o[2]]))
  })
}

t16 <- c(0, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64)      # minutes

all_cases <- function(model, base, flip) {
  run <- function(case, description, x, y, truth, at = c(0, 1, 5, 20, 60), ...) {
    seed_case(paste0(model$name, "/", case, "/starts"))
    span <- abs(truth[["y0"]] - truth[["plateau"]])
    nl_fixture(model, case, description, x, y, at = at, truth = truth,
               scale = c(y0 = 0.1 * span, plateau = 0.1 * span, frac_fast = 0.1),
               relative = c("k_fast", "k_slow"), crosscheck = plinear_check, ...)
  }
  sim <- function(...) simulate_case(model, ...)
  span <- function(p) abs(p[["y0"]] - p[["plateau"]])
  # The same design for both models: association runs from the plateau of the decay to its Y0.
  v <- function(...) {
    p <- base
    q <- c(...)
    p[names(q)] <- q
    p
  }
  ends <- function(high, low) if (flip) c(y0 = low, plateau = high) else c(y0 = high, plateau = low)

  run("clean", "16 times, 2 replicates, noise 0.5% of the span.", t16,
      sim("clean", t16, base, 0.005 * span(base), 2), base)
  noisy_cases(model, list(
    list(p = base, sd = 0.02, reps = 3, x = t16),
    list(p = base, sd = 0.03, reps = 3, x = t16),
    list(p = base, sd = 0.05, reps = 3, x = t16),
    list(p = v(frac_fast = 0.3), sd = 0.03, reps = 2, x = t16),
    list(p = v(frac_fast = 0.8), sd = 0.03, reps = 3, x = t16),
    list(p = v(k_fast = 0.6), sd = 0.02, reps = 4, x = t16),
    list(p = c(ends(1.4, 0.2), frac_fast = 0.5, k_fast = 0.02, k_slow = 0.0015), sd = 0.03, reps = 2, x = 40 * t16),
    list(p = c(ends(52000, 1500), frac_fast = 0.6, k_fast = 1.5, k_slow = 0.1), sd = 0.04, reps = 3, x = t16),
    list(p = base, sd = 0.03, reps = 1, x = seq(0, 60, by = 1)),
    list(p = v(k_slow = 0.04), sd = 0.03, reps = 3, x = c(t16, 96, 128))
  ), span, "the span", function(case, description, x, y, truth, ...) {
    run(case, description, x, y, truth, at = c(0, 0.1, 0.3, 1) * max(x), ...)
  })
  y <- sim("base", t16, base, 0.02 * span(base), 3)
  run("x_range", "The base data fitted on 0.25 <= X <= 48 only.", t16, y, base, x_min = 0.25, x_max = 48)
  m <- with_missing(t16, y, 9)
  run("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, base)
  run("ties", "Responses rounded to multiples of 5: many tied values.", t16,
      lapply(y, function(v) round(v / 5) * 5), base)
  fixed_name <- if (flip) "y0" else "plateau"
  p0 <- base
  p0[[fixed_name]] <- 0
  run(paste0("fixed_", fixed_name), sprintf("%s fixed at 0: 4 free parameters, no span.", if (flip) "Y0" else "Plateau"),
      t16, sim("fixed", t16, p0, 2, 3), p0, fixed = setNames(0, fixed_name))
  run("swapped", "Starts with the slow phase first: reported with KFast above KSlow.", t16, y,
      v(frac_fast = 1 - base[["frac_fast"]], k_fast = base[["k_slow"]], k_slow = base[["k_fast"]]))
  i6 <- c(1, 4, 6, 9, 12, 16)
  run("n_small", "Six times, one replicate: df = 1.", t16[i6],
      list(model$f(base, t16[i6]) + c(0.3, -0.5, 0.4, -0.3, 0.2, -0.1)), base)
  run("n_two", "Two points: fewer than the parameters, no fit.", c(0, 10), list(c(90, 30)), base,
      expect_fit = FALSE)
  run("constant", "Every response is 42: no rate constant is determined.", t16,
      list(rep(42, 16), rep(42, 16)), base, expect_fit = FALSE)
  run("no_converge", "Exact one-phase data: the second phase is not determined.", t16,
      list(model$f(v(frac_fast = 1, k_fast = 0.2), t16)), base, expect_fit = FALSE)
  finish_model(model, 15L)
}

all_cases(decay, c(y0 = 100, plateau = 10, frac_fast = 0.6, k_fast = 1, k_slow = 0.08), FALSE)
all_cases(association, c(y0 = 10, plateau = 100, frac_fast = 0.6, k_fast = 1, k_slow = 0.08), TRUE)
