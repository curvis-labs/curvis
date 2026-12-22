# Profile-likelihood confidence intervals of curve-fit parameters (step 9.6).
#
# Needs R/nonlinear.R (near(), finite_or_zero(), could_not_run()).
#
# Definition (docs/models.md, "Profile-likelihood intervals"). RSS is the residual sum of
# squares of the best fit (weighted, with the weights of that fit, for a weighted one), df
# its degrees of freedom, and W(v) the lowest RSS that is left when one parameter is held at
# v and the other free ones are fitted again. The 95% interval holds every v around the
# estimate with
#
#   (W(v) - RSS) / (RSS / df) <= qt(0.975, df)^2 = qf(0.95, 1, df):
#
# the values that the extra-sum-of-squares F test does not reject at P < 0.05 (Bates & Watts,
# "Nonlinear Regression Analysis and Its Applications", 1988, section 6.1; as confint() of an
# nls fit, which interpolates between a few points of W where this file solves for the limit).
# Each limit is the first crossing met going outward from the estimate.
#
# - Sign. A parameter that is a concentration, a width or a factor (`keep_sign`: Kd, Km,
#   Khalf, Ki, SD, the Boltzmann Slope, Gompertz's Y0) keeps the sign of its estimate, both when it is
#   profiled and when it is refitted. Without a crossing on the way to 0 the limit is 0.
# - No crossing. When W stays below the threshold as far as a factor 1e6 from the estimate
#   (`keep_sign`, and a log10 of a concentration: 6 log10 units) or 100 SE (other
#   parameters), the data do not bound the parameter on that side and the limit is Inf or
#   -Inf. A case whose W ends within 2% of the threshold there
#   stops the script: rounding could decide it.
# - Bounds. A parameter with bounds (S of the 5PL, user-defined fits) stays within them, also
#   when it is refitted. Without a crossing the limit is the bound.
# - A monotone function of one parameter (EC50 = 10^LogEC50, half-life = ln 2 / K, Ki): the
#   function of the limits, sorted; for ln 2 / K and 1 / K, Inf when K's lower limit is <= 0.
# - A linear combination of parameters (span, width, ...) is profiled as a parameter itself:
#   it takes the place of the parameter with the largest coefficient, the others stay.
# - df = 0: no interval (NaN).
#
# For a curve that is linear in all its parameters this is the usual interval exactly.
#
# Computation: every W(v) by minpack.lm::nls.lm with the analytic Jacobian, from the
# neighbouring solution and from the best fit (the lower RSS counts); the crossing by
# stats::uniroot on sqrt((W - RSS) / (RSS / df)), which is close to linear in v.
# Check: at each finite limit the equations that define it (Venzon & Moolgavkar, Appl. Stat.
# 1988: RSS on the threshold, and its derivative 0 in every other parameter) are solved
# again by Newton steps from a point beside it, to 1e-6 of the distance to the estimate.

PROFILE_FACTOR <- 1e6
PROFILE_SES <- 100

# `problem`: list(resid = function(theta) y - curve, jac = function(theta) d curve / d theta
# with one named column per parameter, theta, se, rss, df, keep = names that keep their
# sign, log10 = names that are a log10 of a concentration, lower, upper = named bounds). Returns a matrix, one row per name in `which`.
profile_limits <- function(problem, which = names(problem$theta), label = "") {
  out <- matrix(NaN, length(which), 2, dimnames = list(which, c("lower", "upper")))
  if (problem$df <= 0) return(out)
  for (nm in which) {
    for (side in c(-1, 1)) out[nm, (side + 3) / 2] <- profile_limit(problem, nm, side, label)
  }
  stopifnot(all(out[, 1] <= problem$theta[which]), all(out[, 2] >= problem$theta[which]))
  out
}

# The coordinates of the search: u = ln|theta| for a parameter that keeps its sign, else theta.
profile_coordinates <- function(problem) {
  est <- problem$theta
  logged <- names(est) %in% problem$keep & est != 0
  sgn <- sign(est)
  bound <- function(b, default) {
    v <- setNames(rep(default, length(est)), names(est))
    v[names(b)] <- b
    v
  }
  lo <- bound(problem$lower, -Inf)
  hi <- bound(problem$upper, Inf)
  stopifnot(!any(logged & (is.finite(lo) | is.finite(hi))))
  list(
    logged = logged, sign = sgn, lo = lo, hi = hi,
    to = function(theta) ifelse(logged, log(abs(theta)), theta),
    from = function(u) setNames(ifelse(logged, sgn * exp(u), u), names(est)),
    slope = function(u) ifelse(logged, sgn * exp(u), 1)
  )
}

profile_limit <- function(problem, nm, side, label) {
  co <- profile_coordinates(problem)
  j <- match(nm, names(problem$theta))
  u_hat <- co$to(problem$theta)
  se_u <- problem$se[[j]] / abs(co$slope(u_hat)[[j]])
  others <- setdiff(seq_along(u_hat), j)
  t_crit <- qt(0.975, problem$df)

  resid <- function(u) {
    r <- problem$resid(co$from(u))
    ifelse(is.finite(r), r, 1e100)
  }
  jac <- function(u) sweep(finite_or_zero(problem$jac(co$from(u))), 2, co$slope(u), "*")
  # The other parameters fitted again without bounds; those in `held` stay where `start` has
  # them.
  refit_free <- function(start, held) {
    moving <- setdiff(others, held)
    if (!length(moving)) return(list(u = start, rss = sum(resid(start)^2)))
    put <- function(par) replace(start, moving, par)
    fit <- tryCatch(suppressWarnings(minpack.lm::nls.lm(
      par = unname(start[moving]),
      fn = function(par) resid(put(par)),
      jac = function(par) -jac(put(par))[, moving, drop = FALSE],
      control = minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, gtol = 0, maxiter = 500)
    )), error = function(e) NULL)
    if (is.null(fit)) return(list(u = start, rss = Inf))
    list(u = put(fit$par), rss = sum(resid(put(fit$par))^2))
  }
  # With bounds: every bounded parameter free, on its lower or on its upper bound; the lowest
  # RSS that is within the bounds. (nls.lm's own bounds cut its steps off, and it can stop
  # short of the minimum beside one.)
  bounded <- others[is.finite(co$lo[others]) | is.finite(co$hi[others])]
  states <- as.matrix(expand.grid(rep(list(0:2), length(bounded))))
  refit <- function(v, start) {
    start <- replace(start, j, v)
    if (!length(bounded)) return(refit_free(start, integer()))
    best <- list(u = start, rss = Inf)
    for (i in seq_len(nrow(states))) {
      to <- ifelse(states[i, ] == 1, co$lo[bounded], ifelse(states[i, ] == 2, co$hi[bounded], start[bounded]))
      if (any(!is.finite(to))) next
      f <- refit_free(replace(start, bounded, to), bounded[states[i, ] > 0])
      if (all(f$u >= co$lo & f$u <= co$hi) && f$rss < best$rss) best <- f
    }
    best
  }
  best_of <- function(v, near_u) {
    a <- refit(v, near_u)
    b <- refit(v, u_hat)
    if (b$rss < a$rss) b else a
  }
  # The signed distance to the threshold, in units of t.
  excess <- function(rss) sqrt(max(rss / problem$rss - 1, 0) * problem$df) - t_crit

  # Outward in growing steps until the threshold is passed.
  end <- if (co$logged[[j]]) u_hat[[j]] + side * log(PROFILE_FACTOR)
         else if (nm %in% problem$log10) u_hat[[j]] + side * log10(PROFILE_FACTOR)
         else u_hat[[j]] + side * PROFILE_SES * se_u
  bound <- if (side < 0) co$lo[[j]] else co$hi[[j]]
  stop_at <- if (is.finite(bound)) bound else end
  at <- list(u = u_hat, rss = problem$rss)
  step <- min(t_crit * se_u, if (co$logged[[j]] || nm %in% problem$log10) 2 else Inf) / 4
  repeat {
    v <- at$u[[j]] + side * step
    if (side * (v - stop_at) > 0) v <- stop_at
    new <- best_of(v, at$u)
    if (excess(new$rss) >= 0) break
    at <- new
    if (v == stop_at) {
      if (is.finite(bound)) return(bound)
      if (excess(new$rss) > -0.02 * t_crit) {
        stop(label, ": whether ", nm, " has a limit is decided by rounding")
      }
      if (!co$logged[[j]]) return(side * Inf)
      return(if (side < 0) (if (co$sign[[j]] > 0) 0 else -0) else co$sign[[j]] * Inf)
    }
    step <- step * 1.4
  }
  inside <- at
  root <- uniroot(function(v) {
    f <- best_of(v, inside$u)
    excess(f$rss)
  }, sort(c(at$u[[j]], new$u[[j]])), tol = 1e-13 * max(1, abs(u_hat[[j]])), maxiter = 200)$root
  limit <- best_of(root, inside$u)
  if (abs(excess(limit$rss)) > 1e-6 * t_crit) {
    stop(label, ": W jumps over the threshold of ", nm, " at ", signif(co$from(limit$u)[[j]], 6))
  }
  held <- others[on_limit(limit$u, co$lo)[others] | on_limit(limit$u, co$hi)[others]]
  profile_check(resid, jac, limit$u, u_hat, j, held, problem$rss, 1 + t_crit^2 / problem$df,
                paste0(label, ": ", nm))
  co$from(limit$u)[[j]]
}

.profile <- new.env()
.profile$checked <- 0L
.profile$failed <- character()

# Solves the defining equations again by Newton steps from a point moved 1% of the way back
# to the estimate. (Where another parameter has run off towards infinity at the limit, the
# equations are singular: counted as could not run.) `held`: parameters on a bound there,
# which stay on it.
profile_check <- function(resid, jac, u, u_hat, j, held, rss, ratio, label) {
  moving <- setdiff(seq_along(u), held)
  whole <- u
  full_resid <- resid
  full_jac <- jac
  resid <- function(v) full_resid(replace(whole, moving, v))
  jac <- function(v) full_jac(replace(whole, moving, v))[, moving, drop = FALSE]
  u <- u[moving]
  u_hat <- u_hat[moving]
  j <- match(j, moving)
  others <- setdiff(seq_along(u), j)
  .profile$checked <- .profile$checked + 1L
  size <- pmax(abs(u - u_hat), 1e-6 * abs(u - u_hat)[j])
  equations <- function(z) {
    v <- u_hat + z * size
    r <- resid(v)
    g <- sweep(jac(v), 2, size, "*")
    c(sum(r^2) / rss - ratio, if (length(others)) drop(crossprod(g[, others, drop = FALSE], r)) / rss)
  }
  z_end <- (u - u_hat) / size
  z <- 0.99 * z_end
  for (i in 1:50) {
    h <- 1e-5
    m <- vapply(seq_along(z), function(k) {
      e <- replace(double(length(z)), k, h)
      (equations(z + e) - equations(z - e)) / (2 * h)
    }, double(length(z)))
    step <- tryCatch(solve(m, equations(z)), error = function(e) NULL)
    if (is.null(step) || any(!is.finite(step)) || max(abs(step)) > 10) break
    z <- z - step
    if (max(abs(step)) < 1e-10) break
  }
  if (is.null(step) || any(!is.finite(step)) || max(abs(step)) > 1e-7) {
    .profile$failed <- c(.profile$failed, label)
    return(invisible())
  }
  if (abs(z[j] - z_end[j]) > 1e-6) {
    stop(label, ": Newton steps on the defining equations end elsewhere: ", signif(z[j] / z_end[j], 10))
  }
}

# The problem with the linear combination `coefs` (named) in the place of one parameter.
profile_combination <- function(problem, name, coefs, vcov) {
  coefs <- coefs[coefs != 0]
  swap <- names(coefs)[which.max(abs(coefs))]
  rest <- coefs[names(coefs) != swap]
  back <- function(q) {
    p <- q
    names(p)[match(name, names(p))] <- swap
    p[[swap]] <- (q[[name]] - sum(rest * q[names(rest)])) / coefs[[swap]]
    p
  }
  theta <- problem$theta
  theta[[swap]] <- sum(coefs * problem$theta[names(coefs)])
  se <- setNames(problem$se, names(theta))
  se[[swap]] <- sqrt(drop(t(coefs) %*% vcov[names(coefs), names(coefs)] %*% coefs))
  log10_too <- if (all(names(coefs) %in% problem$log10)) name
  names(theta)[match(swap, names(theta))] <- name
  names(se) <- names(theta)
  stopifnot(!any(names(coefs) %in% c(problem$keep, names(problem$lower), names(problem$upper))))
  modifyList(problem, list(
    theta = theta, se = se, log10 = c(problem$log10, log10_too),
    resid = function(q) problem$resid(back(q)),
    jac = function(q) {
      g <- problem$jac(back(q))
      for (nm in names(rest)) g[, nm] <- g[, nm] - g[, swap] * rest[[nm]] / coefs[[swap]]
      g[, swap] <- g[, swap] / coefs[[swap]]
      colnames(g)[match(swap, colnames(g))] <- name
      g
    }
  ))
}
