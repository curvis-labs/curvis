# Curvis equations in R, shared by the fixtures of user-defined fits (step 9.2,
# scripts/user_defined_fit.R) and of shared parameters and comparing fits (step 9.3,
# scripts/global_fit.R). How an equation is read, which names are parameters and how
# the initial-value rules work: see the header of scripts/user_defined_fit.R.
#
# Needs R/nonlinear.R (near() comes from R/fixture.R).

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

