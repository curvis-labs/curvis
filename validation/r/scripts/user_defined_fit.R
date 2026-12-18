# User-defined curve fits (step 9.2): an equation typed in Curvis' formula language,
# fitted from the initial values the user gives (numbers or rules), with fixed
# parameters, bounds and an X range, and the NIST StRD nonlinear datasets typed as
# user-defined equations.
#
# Curvis: curvis.analysis.fit.user (to be written once this script is reviewed).
#
# The equation is stored in each fixture exactly as a user types it in Curvis, and this
# script reads that same text: curvis_to_r() turns it into an R expression by renaming
# functions and operators only (EXP -> exp, LN -> log, LOG10 -> log10, SQRT, ABS, SIN,
# COS, TAN, ASIN, ACOS, ATAN in lower case, IF -> ifelse, = -> ==, <> and ≠ -> !=,
# × ÷ − ≤ ≥ π -> * / - <= >= pi). Precedence and associativity are the same in both
# languages for everything used here (^ binds tighter than unary minus on its left and
# is right-associative in both); % (modulo) binds differently in R and is refused.
#
# Names (confirmed by the project owner, Dec 18, 2026): X is the independent variable;
# a name that is a constant keeps the constant's value: the built-in constants (pi, π,
# e, N_A, R, k_B, h, c, q_e, F, with the values of curvis.formula.constants) and the
# project's and global constants (a fixture's `constants` input, name -> value, holds
# the ones it uses). Every other name is a parameter. Parameters are listed in the
# order they first appear in the equation, which is the order of R's all.vars().
#
# Initial values (confirmed by the project owner, Dec 18, 2026): a number, or a rule times
# a factor (default 1). The rules, on the points that are fitted (after missing values
# and the X range are left out):
#   y_at_x_min  mean of the Y values at the smallest X     ("Y at smallest X")
#   y_at_x_max  mean of the Y values at the largest X      ("Y at largest X")
#   y_min, y_max, y_mid   smallest Y, largest Y, (smallest + largest) / 2
#   x_min, x_max, x_mid   the same for X
#   x_at_y_min  X of the smallest Y; when several points tie, the smallest such X
#   x_at_y_max  X of the largest Y; ties as above
#   x_at_y_mid  X of the point whose Y is nearest y_mid; ties as above
# The initial values are outputs of each fixture (initial_values, one per parameter,
# fixed ones at their fixed value), so Curvis' rules are checked too.
#
# Fit: as the built-in models (validation/r/R/nonlinear.R): unweighted least squares
# with minpack.lm::nlsLM, polished with Gauss-Newton steps on the analytic Jacobian,
# asymptotic SEs, t-based CIs, R², Sy.x and the delta-method confidence band. Curvis
# fits a user-defined equation from the user's initial values alone (one start), so
# here:
# - The first nlsLM start is the user's initial values; 24 random perturbations of
#   `truth` follow, and the lowest RSS wins, as for the built-in models.
# - Every case that has a fit must also reach that same minimum from the user's initial
#   values alone (RSS within 1e-10 relative, parameters within 1e-7 on the scale of
#   max(|value|, SE)); otherwise the script stops. Cases without a fit must have no fit
#   from the user's initial values either. So the expected results are what a correct
#   fit from the stated initial values gives, and not an accident of the extra starts.
# - The Jacobian is the analytic derivative of the equation (d_expr(), below, which
#   knows the functions of the formula language and IF), checked against central
#   differences at the initial values and at the fit.
# - Bounds are passed to nlsLM; a parameter that ends on its bound means no fit (Curvis
#   reports the fit as ambiguous).
#
# NIST StRD (fixtures nist_<dataset>_start<1|2>): every nonlinear dataset with one
# predictor (as scripts/nist_strd.R), its model typed as a user-defined equation with
# NIST's parameter names b1, b2, ..., from both NIST starting points. Expected values
# are NIST's certified values (not R results); the script checks that the typed
# equation gives the certified residual sum of squares at the certified parameters
# (1e-7 relative, as tests/validation/test_nist_models.py), so a typing error in an
# equation stops it. Lanczos1: parameters and df only, as in nist_strd.R.

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "nist.R"), local = TRUE)

# --- Equations ---------------------------------------------------------------------

FUNCTIONS <- c(EXP = "exp", LN = "log", LOG10 = "log10", SQRT = "sqrt", ABS = "abs",
               SIN = "sin", COS = "cos", TAN = "tan", ASIN = "asin", ACOS = "acos",
               ATAN = "atan", IF = "ifelse")
R_CALLS <- c(unname(FUNCTIONS), "+", "-", "*", "/", "^", "(", "<", "<=", ">", ">=", "==",
             "!=")

# The R expression of a Curvis equation (see the header).
curvis_to_r <- function(text) {
  if (grepl("%", text, fixed = TRUE)) stop("% (modulo) is not translated: ", text)
  s <- text
  for (pair in list(c("×", "*"), c("÷", "/"), c("−", "-"), c("≤", "<="), c("≥", ">="),
                    c("≠", "!="), c("<>", "!="), c("π", "pi"))) {
    s <- gsub(pair[1], pair[2], s, fixed = TRUE)
  }
  s <- gsub("(?<![<>=!])=(?!=)", "==", s, perl = TRUE)
  for (name in names(FUNCTIONS)) {
    s <- gsub(paste0("\\b", name, "\\s*\\("), paste0(FUNCTIONS[[name]], "("), s,
              ignore.case = TRUE, perl = TRUE)
  }
  e <- str2lang(s)
  calls <- unique(unlist(lapply(all.names(e), identity)))
  used <- setdiff(calls, all.vars(e))
  if (!all(used %in% R_CALLS)) {
    stop("unknown function in ", text, ": ", paste(setdiff(used, R_CALLS), collapse = ", "))
  }
  e
}

# Built-in constants: CODATA 2018 (exact since the 2019 SI), as curvis.formula.constants.
BUILTIN_CONSTANTS <- c(pi = pi, e = exp(1), N_A = 6.02214076e23, R = 8.31446261815324,
                       k_B = 1.380649e-23, h = 6.62607015e-34, c = 299792458,
                       q_e = 1.602176634e-19, F = 96485.33212331001)
stopifnot(near(BUILTIN_CONSTANTS[["R"]], 6.02214076e23 * 1.380649e-23, 1e-15),
          near(BUILTIN_CONSTANTS[["F"]], 6.02214076e23 * 1.602176634e-19, 1e-15))

equation_parameters <- function(e, constants = numeric()) {
  v <- all.vars(e)
  if (!("X" %in% v)) stop("the equation does not use X")
  if ("x" %in% v) stop("write X in capitals in these fixtures")
  setdiff(v, c("X", names(BUILTIN_CONSTANTS), names(constants)))
}

# Symbolic derivative of an R expression from curvis_to_r() in the variable `v`, with
# the trivial simplifications that keep 0 * Inf out of the result.
is_zero <- function(e) is.numeric(e) && length(e) == 1L && e == 0
is_one <- function(e) is.numeric(e) && length(e) == 1L && e == 1
s_add <- function(a, b) if (is_zero(a)) b else if (is_zero(b)) a else call("+", a, b)
s_sub <- function(a, b) if (is_zero(b)) a else if (is_zero(a)) call("-", b) else call("-", a, b)
s_mul <- function(a, b) {
  if (is_zero(a) || is_zero(b)) 0 else if (is_one(a)) b else if (is_one(b)) a else call("*", a, b)
}
s_div <- function(a, b) if (is_zero(a)) 0 else if (is_one(b)) a else call("/", a, b)
p_ <- function(e) call("(", e)

d_expr <- function(e, v) {
  if (is.numeric(e)) return(0)
  if (is.name(e)) return(if (identical(as.character(e), v)) 1 else 0)
  stopifnot(is.call(e))
  if (!(v %in% all.vars(e))) return(0)
  f <- as.character(e[[1]])
  a <- if (length(e) > 1L) e[[2]]
  b <- if (length(e) > 2L) e[[3]]
  da <- if (!is.null(a)) d_expr(a, v)
  db <- if (!is.null(b)) d_expr(b, v)
  switch(f,
    "(" = da,
    "+" = if (length(e) == 2L) da else s_add(da, db),
    "-" = if (length(e) == 2L) s_sub(0, da) else s_sub(da, db),
    "*" = s_add(s_mul(da, b), s_mul(a, db)),
    "/" = s_sub(s_div(da, b), s_div(s_mul(a, db), call("^", b, 2))),
    "^" = {
      if (is_zero(db)) {          # a^c: c a^(c - 1) a'
        s_mul(s_mul(b, call("^", a, p_(call("-", b, 1)))), da)
      } else if (is_zero(da)) {   # c^b: c^b ln(c) b'
        s_mul(s_mul(e, call("log", a)), db)
      } else {
        s_mul(e, s_add(s_mul(db, call("log", a)), s_div(s_mul(b, da), a)))
      }
    },
    "exp" = s_mul(e, da),
    "log" = s_div(da, a),
    "log10" = s_div(da, call("*", a, quote(log(10)))),
    "sqrt" = s_div(da, call("*", 2, e)),
    "abs" = s_mul(call("sign", a), da),
    "sin" = s_mul(call("cos", a), da),
    "cos" = s_sub(0, s_mul(call("sin", a), da)),
    "tan" = s_div(da, call("^", call("cos", a), 2)),
    "asin" = s_div(da, call("sqrt", call("-", 1, call("^", a, 2)))),
    "acos" = s_sub(0, s_div(da, call("sqrt", call("-", 1, call("^", a, 2))))),
    "atan" = s_div(da, call("+", 1, call("^", a, 2))),
    "ifelse" = call("ifelse", a, db, d_expr(e[[4]], v)),
    "<" = , "<=" = , ">" = , ">=" = , "==" = , "!=" = 0,
    stop("no derivative for ", f)
  )
}

eval_at <- function(e, p, x, constants = numeric()) {
  env <- list2env(c(as.list(BUILTIN_CONSTANTS), as.list(constants), as.list(p), list(X = x)),
                  parent = baseenv())
  rep_len(as.double(eval(e, env)), length(x))
}

# A model (as validation/r/R/nonlinear.R expects) from the equation text.
# `constants`: the project's and global constants the equation may use (name -> value).
user_model <- function(equation, constants = numeric()) {
  e <- curvis_to_r(equation)
  params <- equation_parameters(e, constants)
  grads <- setNames(lapply(params, function(v) d_expr(e, v)), params)
  list(
    name = "user_fit",
    equation = equation,
    params = params,
    log_x = FALSE,
    f = function(p, x) suppressWarnings(eval_at(e, p, x, constants)),
    grad = function(p, x) {
      m <- vapply(params, function(v) suppressWarnings(eval_at(grads[[v]], p, x, constants)),
                  double(length(x)))
      matrix(m, nrow = length(x), dimnames = list(NULL, params))
    },
    canonical = function(p, free) p,
    derived = list()
  )
}

# The analytic Jacobian against central differences (relative to each column's size).
check_gradient <- function(model, p, x, label) {
  g <- model$grad(p, x)
  for (v in model$params) {
    h <- if (p[[v]] != 0) 1e-6 * abs(p[[v]]) else 1e-6
    up <- p
    dn <- p
    up[[v]] <- p[[v]] + h
    dn[[v]] <- p[[v]] - h
    num <- (model$f(up, x) - model$f(dn, x)) / (2 * h)
    ok <- is.finite(num) & is.finite(g[, v])
    scale <- max(abs(num[ok]), 1e-300)
    if (any(ok) && max(abs(num[ok] - g[ok, v])) > 1e-5 * scale) {
      stop(label, ": the derivative in ", v, " disagrees with central differences")
    }
  }
}

# --- Initial values ------------------------------------------------------------------

RULES <- c("y_at_x_min", "y_at_x_max", "y_min", "y_max", "y_mid", "x_min", "x_max",
           "x_mid", "x_at_y_min", "x_at_y_max", "x_at_y_mid")

rule_value <- function(rule, x, y) {
  y_mid <- (min(y) + max(y)) / 2
  switch(rule,
    y_at_x_min = mean(y[x == min(x)]),
    y_at_x_max = mean(y[x == max(x)]),
    y_min = min(y),
    y_max = max(y),
    y_mid = y_mid,
    x_min = min(x),
    x_max = max(x),
    x_mid = (min(x) + max(x)) / 2,
    x_at_y_min = min(x[y == min(y)]),
    x_at_y_max = min(x[y == max(y)]),
    x_at_y_mid = {
      d <- abs(y - y_mid)
      min(x[d == min(d)])
    },
    stop("unknown rule ", rule)
  )
}

# initial: a named list, one entry per free parameter: a number, or rule("y_max", 0.5).
rule <- function(name, factor = 1) list(rule = name, factor = factor)

initial_values <- function(model, initial, fixed, x, y) {
  p <- setNames(double(length(model$params)), model$params)
  for (nm in model$params) {
    if (nm %in% names(fixed)) {
      p[[nm]] <- fixed[[nm]]
      next
    }
    spec <- initial[[nm]]
    if (is.null(spec)) stop("no initial value for ", nm)
    p[[nm]] <- if (is.list(spec)) spec$factor * rule_value(spec$rule, x, y) else spec
  }
  p
}

initial_json <- function(model, initial, fixed) {
  out <- list()
  for (nm in setdiff(model$params, names(fixed))) {
    spec <- initial[[nm]]
    out[[nm]] <- if (is.list(spec)) {
      list(rule = spec$rule, factor = scalar(as.double(spec$factor)))
    } else {
      list(value = scalar(as.double(spec)))
    }
  }
  if (length(out) == 0L) structure(list(), names = character()) else out
}

bounds_json <- function(lower, upper) {
  nms <- union(names(lower), names(upper))
  if (length(nms) == 0L) return(structure(list(), names = character()))
  out <- list()
  for (nm in nms) {
    lo <- if (nm %in% names(lower)) lower[[nm]] else -Inf
    hi <- if (nm %in% names(upper)) upper[[nm]] else Inf
    out[[nm]] <- as.double(c(lo, hi))
  }
  out
}

# --- Fixtures ------------------------------------------------------------------------

# One user-defined fit. `truth` seeds the extra starts (default: the initial values).
user_case <- function(case, description, equation, x, y, initial, truth = NULL,
                      fixed = numeric(), lower = numeric(), upper = numeric(),
                      x_min = -Inf, x_max = Inf, at = NULL, expect_fit = TRUE,
                      constants = numeric()) {
  model <- user_model(equation, constants)
  stopifnot(all(names(fixed) %in% model$params),
            all(c(names(lower), names(upper)) %in% model$params),
            setequal(names(initial), setdiff(model$params, names(fixed))))
  xs <- rep(as.double(x), times = length(y))
  ys <- unlist(lapply(y, as.double))
  keep <- !is.na(xs) & !is.na(ys) & xs >= x_min & xs <= x_max
  xf <- xs[keep]
  yf <- ys[keep]
  p0 <- initial_values(model, initial, fixed, xf, yf)
  if (is.null(truth)) truth <- p0
  truth <- truth[model$params]
  truth[names(fixed)] <- fixed
  if (is.null(at)) at <- seq(min(xf), max(xf), length.out = 5L)
  check_gradient(model, p0, xf, case)

  single <- nl_fit(model, xf, yf, list(p0), fixed, lower, upper)
  f <- nl_fixture(
    model, case, description, x, y, at = at, truth = truth, fixed = fixed,
    x_min = x_min, x_max = x_max, expect_fit = expect_fit, relative = model$params,
    first_start = p0, lower = lower, upper = upper,
    extra_inputs = list(equation = equation, parameters = as.list(model$params),
                        initial = initial_json(model, initial, fixed),
                        bounds = bounds_json(lower, upper),
                        constants = if (length(constants)) lapply(as.list(constants), function(v) scalar(as.double(v)))
                                    else structure(list(), names = character())),
    extra_expected = list(initial_values = unname(p0)),
    extra_kinds = c(initial_values = "statistic")
  )
  if (f$ok) {
    check_gradient(model, f$p, xf, case)
    if (!single$ok) stop(case, ": no fit from the initial values alone (", single$reason, ")")
    se <- sqrt(diag(f$rss / max(f$df, 1) * f$inv))
    same <- near(f$rss, single$rss, tolerance = 1e-10) &&
      all(vapply(f$free, function(nm) {
        near(f$p[[nm]], single$p[[nm]], tolerance = 1e-7,
             scale = max(abs(f$p[[nm]]), se[[nm]], na.rm = TRUE))
      }, logical(1)))
    if (!same) stop(case, ": the initial values alone reach another minimum (RSS ",
                    signif(single$rss, 10), " against ", signif(f$rss, 10), ")")
  } else if (single$ok) {
    stop(case, ": no fit from all starts, but a fit from the initial values alone")
  }
  invisible(f)
}

simulate <- function(equation, p, x, sd, reps, constants = numeric()) {
  model <- user_model(equation, constants)
  lapply(seq_len(reps), function(i) model$f(p[model$params], x) + rnorm(length(x), sd = sd))
}

# --- Cases: equations a user might type ----------------------------------------------

DECAY <- "Plateau + (Y0 - Plateau)*EXP(-K*X)"
t11 <- c(0, 1, 2, 3, 4, 6, 8, 10, 15, 20, 30)
decay_truth <- c(Plateau = 10, Y0 = 100, K = 0.15)
decay_initial <- list(Plateau = rule("y_at_x_max"), Y0 = rule("y_at_x_min"), K = 0.1)
y_decay <- simulate(DECAY, decay_truth, t11, 3, 2)

user_case("exp_decay", "One-phase decay typed by hand; Y0 and Plateau start from rules.",
          DECAY, t11, y_decay, decay_initial, decay_truth)

FOUR_PL <- "Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - X)*Hill))"
log_conc <- seq(-9, -4, by = 0.5)
fourpl_truth <- c(Bottom = 5, Top = 100, LogEC50 = -6.5, Hill = 1.2)
fourpl_initial <- list(Bottom = rule("y_min"), Top = rule("y_max"),
                       LogEC50 = rule("x_at_y_mid"), Hill = 1)
y_4pl <- simulate(FOUR_PL, fourpl_truth, log_conc, 4, 3)
user_case("four_pl", "The 4PL typed by hand on log10 concentrations, 3 replicates.",
          FOUR_PL, log_conc, y_4pl, fourpl_initial, fourpl_truth)

FOUR_PL_LOG10 <- "Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - LOG10(X))*Hill))"
conc <- 10^log_conc
user_case("four_pl_log10", "The 4PL on concentrations, with LOG10(X) in the equation.",
          FOUR_PL_LOG10, conc, simulate(FOUR_PL_LOG10, fourpl_truth, conc, 4, 2),
          list(Bottom = rule("y_min"), Top = rule("y_max"), LogEC50 = -6, Hill = 1),
          fourpl_truth)

PLATEAU_DECAY <- "IF(X < X0, Y0, Plateau + (Y0 - Plateau)*EXP(-K*(X - X0)))"
t21 <- 0:20
pd_truth <- c(X0 = 5.3, Y0 = 100, Plateau = 20, K = 0.3)
user_case("plateau_then_decay",
          "Plateau then one-phase decay (IF); X0 starts at 0.55 times the middle X.",
          PLATEAU_DECAY, t21, simulate(PLATEAU_DECAY, pd_truth, t21, 2, 2),
          list(X0 = rule("x_mid", 0.55), Y0 = rule("y_at_x_min"), Plateau = rule("y_at_x_max"),
               K = 0.2), pd_truth)

COSINOR <- "Mesor + Amplitude*COS(2*pi*(X - Acrophase)/24)"
hours <- seq(0, 22, by = 2)
cos_truth <- c(Mesor = 50, Amplitude = 12, Acrophase = 14)
user_case("cosinor_bounds",
          "Cosinor with pi and COS; Amplitude >= 0 and 0 <= Acrophase <= 24 (not reached).",
          COSINOR, hours, simulate(COSINOR, cos_truth, hours, 3, 2),
          list(Mesor = rule("y_mid"), Amplitude = 10, Acrophase = rule("x_at_y_max")),
          cos_truth, lower = c(Amplitude = 0, Acrophase = 0), upper = c(Acrophase = 24))

LOG_GROWTH <- "A*LN(1 + B*X)"
x_lg <- c(0.5, 1, 2, 4, 8, 16, 32)
user_case("log_growth", "Logarithmic growth with LN; both initial values typed.",
          LOG_GROWTH, x_lg, simulate(LOG_GROWTH, c(A = 20, B = 0.8), x_lg, 0.5, 2),
          list(A = 10, B = 1), c(A = 20, B = 0.8))

RELEASE <- "Mmax*(1 - EXP(-K*SQRT(X)))"
x_rel <- c(0.25, 0.5, 1, 2, 4, 8, 16, 24)
user_case("sqrt_release", "Diffusion-controlled release with SQRT.",
          RELEASE, x_rel, simulate(RELEASE, c(Mmax = 90, K = 0.6), x_rel, 1.5, 3),
          list(Mmax = rule("y_max"), K = 1), c(Mmax = 90, K = 0.6))

PEAK <- "Base + Height*EXP(-ABS(X - Center)/Width)"
x_pk <- 0:20
pk_truth <- c(Base = 2, Height = 30, Center = 9.6, Width = 2.5)
user_case("abs_peak", "A sharp (Laplace) peak with ABS; the centre is between two X values.",
          PEAK, x_pk, simulate(PEAK, pk_truth, x_pk, 0.8, 2),
          list(Base = rule("y_min"), Height = rule("y_max"), Center = rule("x_at_y_max"),
               Width = 2), pk_truth)

BOLTZMANN <- "Bottom + Span/(1 + EXP((V50 - X)/Slope))"
volts <- seq(-80, 20, by = 10)
bz_truth <- c(Bottom = 1e6, Span = 500, V50 = -32, Slope = 7)
user_case("large_offset",
          "Boltzmann sigmoid with a baseline of 1e6 and a span of 500 (cancellation).",
          BOLTZMANN, volts, simulate(BOLTZMANN, bz_truth, volts, 15, 2),
          list(Bottom = rule("y_min"), Span = 400, V50 = rule("x_at_y_mid"), Slope = 5),
          bz_truth)

# Constants keep their values: e (built-in), and F, R and a project constant T.
EULER <- "A*e^(-K*X)"
user_case("builtin_e", "Decay written with Euler's e, a built-in constant: A and K are the parameters.",
          EULER, t11, simulate(EULER, c(A = 80, K = 0.2), t11, 2, 2),
          list(A = rule("y_max"), K = 0.1), c(A = 80, K = 0.2))
CHANNEL <- "Gmax/(1 + EXP(z*F*(V50 - X)/(R*T)))"
volts_si <- seq(-0.08, 0.02, by = 0.01)
ch_truth <- c(Gmax = 12, z = 2.5, V50 = -0.03)
temp <- c(T = 310.15)
user_case("constants",
          "Boltzmann channel activation with the built-in F and R and a project constant T (K).",
          CHANNEL, volts_si, simulate(CHANNEL, ch_truth, volts_si, 0.3, 2, constants = temp),
          list(Gmax = rule("y_max"), z = 2, V50 = rule("x_at_y_mid")), ch_truth,
          constants = temp)

# --- Cases: edge cases ---------------------------------------------------------------

user_case("fixed", "One-phase decay with Plateau fixed at 0: two free parameters.",
          DECAY, t11, simulate(DECAY, c(Plateau = 0, Y0 = 100, K = 0.15), t11, 3, 2),
          list(Y0 = rule("y_at_x_min"), K = 0.1), fixed = c(Plateau = 0))
user_case("x_range", "The decay data fitted on 1 <= X <= 20 only; rules use those points.",
          DECAY, t11, y_decay, decay_initial, decay_truth, x_min = 1, x_max = 20)
y_m <- y_decay
y_m[[1]][c(1, 7)] <- NaN
y_m[[2]][5] <- NaN
x_m <- t11
x_m[9] <- NaN
user_case("missing",
          "Missing X and Y values: unbalanced replicates, one replicate at the smallest X.",
          DECAY, x_m, y_m, decay_initial, decay_truth)
user_case("ties",
          "4PL responses rounded to multiples of 10: ties at the smallest, largest and middle Y.",
          FOUR_PL, log_conc, lapply(y_4pl, function(v) round(v / 10) * 10),
          fourpl_initial, fourpl_truth)
user_case("n_small", "One-phase decay at four times, one replicate: df = 1.",
          DECAY, c(0, 3, 10, 30),
          list(user_model(DECAY)$f(decay_truth, c(0, 3, 10, 30)) + c(2, -3, 1, -1)),
          decay_initial, decay_truth)
user_case("n_two", "Two points and three parameters: no fit.", DECAY, c(0, 10),
          list(c(100, 30)), decay_initial, expect_fit = FALSE)
user_case("constant", "Every response is 42: K is not determined, no fit.", DECAY, t11,
          list(rep(42, 11), rep(42, 11)), decay_initial, expect_fit = FALSE)
user_case("no_converge", "An exact straight line fitted with the decay: no minimum (K -> 0).",
          DECAY, t11, list(100 - 2 * t11), decay_initial, c(Plateau = 0, Y0 = 100, K = 0.05),
          expect_fit = FALSE)
user_case("bound_reached", "Decay with K <= 0.1 where the data say 0.15: K ends on its limit.",
          DECAY, t11, y_decay, decay_initial, c(Plateau = 10, Y0 = 100, K = 0.08),
          upper = c(K = 0.1), expect_fit = FALSE)

# --- NIST StRD -----------------------------------------------------------------------

NIST_EQUATIONS <- c(
  Misra1a = "b1*(1 - EXP(-b2*X))",
  Chwirut2 = "EXP(-b1*X)/(b2 + b3*X)",
  Chwirut1 = "EXP(-b1*X)/(b2 + b3*X)",
  Lanczos3 = "b1*EXP(-b2*X) + b3*EXP(-b4*X) + b5*EXP(-b6*X)",
  Gauss1 = "b1*EXP(-b2*X) + b3*EXP(-(X - b4)^2/b5^2) + b6*EXP(-(X - b7)^2/b8^2)",
  Gauss2 = "b1*EXP(-b2*X) + b3*EXP(-(X - b4)^2/b5^2) + b6*EXP(-(X - b7)^2/b8^2)",
  DanWood = "b1*X^b2",
  Misra1b = "b1*(1 - (1 + b2*X/2)^(-2))",
  Kirby2 = "(b1 + b2*X + b3*X^2)/(1 + b4*X + b5*X^2)",
  Hahn1 = "(b1 + b2*X + b3*X^2 + b4*X^3)/(1 + b5*X + b6*X^2 + b7*X^3)",
  MGH17 = "b1 + b2*EXP(-X*b4) + b3*EXP(-X*b5)",
  Lanczos1 = "b1*EXP(-b2*X) + b3*EXP(-b4*X) + b5*EXP(-b6*X)",
  Lanczos2 = "b1*EXP(-b2*X) + b3*EXP(-b4*X) + b5*EXP(-b6*X)",
  Gauss3 = "b1*EXP(-b2*X) + b3*EXP(-(X - b4)^2/b5^2) + b6*EXP(-(X - b7)^2/b8^2)",
  Misra1c = "b1*(1 - (1 + 2*b2*X)^(-0.5))",
  Misra1d = "b1*b2*X*((1 + b2*X)^(-1))",
  Roszman1 = "b1 - b2*X - ATAN(b3/(X - b4))/pi",
  ENSO = paste("b1 + b2*COS(2*pi*X/12) + b3*SIN(2*pi*X/12) + b5*COS(2*pi*X/b4)",
               "+ b6*SIN(2*pi*X/b4) + b8*COS(2*pi*X/b7) + b9*SIN(2*pi*X/b7)"),
  MGH09 = "b1*(X^2 + X*b2)/(X^2 + X*b3 + b4)",
  Thurber = "(b1 + b2*X + b3*X^2 + b4*X^3)/(1 + b5*X + b6*X^2 + b7*X^3)",
  BoxBOD = "b1*(1 - EXP(-b2*X))",
  Rat42 = "b1/(1 + EXP(b2 - b3*X))",
  MGH10 = "b1*EXP(b2/(X + b3))",
  Eckerle4 = "(b1/b2)*EXP(-0.5*((X - b3)/b2)^2)",
  Rat43 = "b1/((1 + EXP(b2 - b3*X))^(1/b4))",
  Bennett5 = "b1*(b2 + X)^(-1/b3)"
)
NIST_ROUNDING_LEVEL <- c("Lanczos1")

nist_user <- function(name, equation) {
  lines <- nist_lines("nls", name)
  d <- nist_data(lines)
  stopifnot(identical(colnames(d), c("y", "x")))
  start <- section(lines, "Starting Values")
  rows <- grep("^\\s*b\\d+\\s*=", start, value = TRUE)
  v <- do.call(rbind, lapply(rows, function(r) numbers(sub("^\\s*b\\d+\\s*=", "", r))))
  rownames(v) <- paste0("b", seq_len(nrow(v)))
  cert <- section(lines, "Certified Values")
  rss <- labelled_value(cert, "Residual Sum of Squares:")
  sy_x <- labelled_value(cert, "Residual Standard Deviation:")
  df <- nrow(d) - nrow(v)

  model <- user_model(equation)
  if (!setequal(model$params, rownames(v))) {
    stop(name, ": the equation's parameters are ", paste(model$params, collapse = ", "))
  }
  order <- model$params  # as Curvis lists them: by first appearance
  p_cert <- setNames(v[order, 3], order)
  rss_typed <- sum((d[, "y"] - model$f(p_cert, d[, "x"]))^2)
  if (!(name %in% NIST_ROUNDING_LEVEL) && !near(rss, rss_typed, tolerance = 1e-7)) {
    stop(name, ": the typed equation gives RSS ", signif(rss_typed, 12), " at the certified ",
         "values, not the certified ", rss)
  }
  check_gradient(model, p_cert, d[, "x"], name)

  expected <- list(parameters = unname(p_cert), se = unname(v[order, 4]), rss = scalar(rss),
                   sy_x = scalar(sy_x), df = scalar(as.integer(df)))
  kinds <- c(parameters = "parameter", se = "parameter", rss = "statistic",
             sy_x = "statistic", df = "exact")
  note <- ""
  if (name %in% NIST_ROUNDING_LEVEL) {
    expected <- expected[c("parameters", "df")]
    kinds <- kinds[c("parameters", "df")]
    note <- " Residuals at rounding level: the certified SDs, RSS and residual SD are not compared."
  }
  for (s in 1:2) {
    initial <- lapply(order, function(b) list(value = scalar(v[b, s])))
    names(initial) <- order
    write_fixture(
      analysis = "user_fit",
      case = paste0("nist_", tolower(name), "_start", s),
      description = paste0("NIST StRD dataset ", name, " typed as a user-defined equation, ",
                           "from NIST's starting values ", s, "; certified values.", note),
      inputs = list(dataset = name, equation = equation, parameters = as.list(order),
                    x = d[, "x"], y = list(d[, "y"]), initial = initial,
                    fixed = structure(list(), names = character()),
                    bounds = structure(list(), names = character()),
                    constants = structure(list(), names = character()),
                    x_min = scalar(-Inf), x_max = scalar(Inf)),
      expected = expected,
      kinds = kinds
    )
  }
}

for (name in names(NIST_EQUATIONS)) nist_user(name, NIST_EQUATIONS[[name]])
