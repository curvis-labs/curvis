# Profile-likelihood confidence intervals of curve-fit parameters (step 9.6).
#
# Needs R/nonlinear.R (near(), finite_or_zero()).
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
# - Sign. A parameter that is a concentration, a width or a factor (`keep`: Kd, Km, Khalf,
#   Ki, SD, the Boltzmann Slope, Gompertz's Y0) or the rate of one of two phases (KFast,
#   KSlow) keeps the sign of its estimate, both when it is profiled and when it is refitted.
#   Without a crossing on the way to 0 the limit is 0.
# - Order. Where a curve can be written in two ways, the refits stay in the form that is
#   reported (`ordered`: KFast >= KSlow, Kd_1 <= Kd_2, LogEC50_1 <= LogEC50_2,
#   Top >= Bottom), so that W(v) is about the parameter that is named, and not about the
#   other phase or site when the two trade places. The best refit can have the two equal.
# - No crossing. When W is still below the threshold at a factor 1e6 from the estimate
#   (`keep`, and a log10 of a concentration: 6 log10 units) or 100 SE (other parameters), the
#   data do not bound the parameter on that side and the limit is Inf or -Inf.
# - Bounds. A parameter with bounds (S of the 5PL, user-defined fits) stays within them, also
#   when it is refitted. Without a crossing the limit is the bound.
# - A jump. Where W passes the threshold in a jump (the refitted curve ceases to exist, or
#   another parameter runs off to infinity), the limit is the place of the jump.
# - A monotone function of one parameter (EC50 = 10^LogEC50, half-life = ln 2 / K, Ki): the
#   function of the limits, sorted; for ln 2 / K and 1 / K, Inf when K's lower limit is <= 0.
# - A linear combination of parameters (span, width, ...) is profiled as a parameter itself:
#   it takes the place of the parameter with the largest coefficient, the others stay.
# - df = 0: no interval (NaN).
# - Exact data. When the RSS is at most (1e-8)^2 of the sum of the squares of Y, rounding
#   matters in W. The interval is then the symmetric one, estimate -/+ t SE, to which the
#   profile interval tends as the scatter goes to 0; for RSS = 0 both limits are the
#   estimate.
#
# These rules give a limit for every fit. In fixtures (`strict`) two situations stop the script,
# because rounding or the algorithm could decide them: W within 2% of the threshold (as t)
# where the search ends, and a jump.
#
# Computation: W(v) by minpack.lm::nls.lm with the analytic Jacobian. While the search goes
# outward (in steps that move sqrt((W - RSS) / (RSS / df)) by at most 0.35 t), each refit starts
# from the last solution, from the best fit, and from the best fit with each other parameter
# moved down and up and the rest fitted to that; the lowest RSS counts. The crossing is solved
# for with stats::uniroot from the solutions on both sides of it. All starts are then tried
# again at the crossing and just beyond it: if one finds a lower RSS, below the threshold, the
# search goes on from there.
# Check: at each finite limit the equations that define it (Venzon & Moolgavkar, Appl. Stat.
# 1988: RSS on the threshold, and its derivative 0 in every other parameter) are solved
# again by Newton steps from a point beside it, to 1e-6 of the distance to the estimate.

PROFILE_FACTOR <- 1e6
PROFILE_SES <- 100
PROFILE_EXACT <- 1e-8

# `problem`: list(resid = function(theta) y - curve, jac = function(theta) d curve / d theta
# with one named column per parameter, theta, se, rss, df, size = sqrt(sum(y^2)) (weighted
# as rss), keep = names that keep their sign, log10 = names that are a log10 of a
# concentration, ordered = a list of c(low, high) names, lower, upper = named bounds).
# Returns a matrix, one row per name in `which`.
profile_limits <- function(problem, which = names(problem$theta), label = "", strict = TRUE) {
  out <- matrix(NaN, length(which), 2, dimnames = list(which, c("lower", "upper")))
  if (problem$df <= 0) return(out)
  est <- problem$theta[which]
  if (sqrt(problem$rss) <= PROFILE_EXACT * problem$size) {
    half <- qt(0.975, problem$df) * problem$se[match(which, names(problem$theta))]
    out[] <- c(est - half, est + half)
    return(out)
  }
  for (nm in which) {
    for (side in c(-1, 1)) out[nm, (side + 3) / 2] <- profile_limit(problem, nm, side, label, strict)
  }
  stopifnot(all(out[, 1] <= est), all(out[, 2] >= est))
  out
}

# The coordinates of the search: u = theta, or for a parameter that keeps its sign s,
# u = s ln|theta|, which rises with theta for either sign.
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
  to <- function(theta) ifelse(logged, sgn * log(abs(theta)), theta)
  # A parameter that runs off to 0 or infinity stays a number: at a factor exp(100) the
  # curve no longer depends on it.
  centre <- to(est)
  held <- function(u) ifelse(logged, pmin(pmax(u, centre - 100), centre + 100), u)
  # The pairs whose order the best fit has, as positions. (A pair of opposite signs that
  # both keep them cannot trade places.)
  pairs <- lapply(problem$ordered, match, names(est))
  pairs <- Filter(function(k) !anyNA(k) && est[k[1]] <= est[k[2]] && logged[k[1]] == logged[k[2]] &&
                    (!logged[k[1]] || sgn[k[1]] == sgn[k[2]]), pairs)
  list(
    logged = logged, sign = sgn, lo = lo, hi = hi, pairs = pairs, to = to,
    from = function(u) setNames(ifelse(logged, sgn * exp(sgn * held(u)), u), names(est)),
    slope = function(u) ifelse(logged, exp(sgn * held(u)), 1)
  )
}

profile_limit <- function(problem, nm, side, label, strict) {
  co <- profile_coordinates(problem)
  j <- match(nm, names(problem$theta))
  u_hat <- co$to(problem$theta)
  se_all <- problem$se / co$slope(u_hat)
  se_u <- se_all[[j]]
  others <- setdiff(seq_along(u_hat), j)
  t_crit <- qt(0.975, problem$df)

  resid <- function(u) {
    r <- problem$resid(co$from(u))
    ifelse(is.finite(r), r, 1e100)
  }
  jac <- function(u) finite_or_zero(sweep(finite_or_zero(problem$jac(co$from(u))), 2, co$slope(u), "*"))
  refit <- function(v, start, rough = FALSE) {
    profile_refit(resid, jac, co, others, replace(start, j, v), rough)
  }
  lowest <- function(fits) fits[[which.min(vapply(fits, `[[`, double(1), "rss"))]]
  # Each other parameter moved, by t SE; when that crosses 0, also to a tenth of it, on its
  # own side. (A refit cannot cross 0 by itself where the curve is a straight line there and
  # its plateau runs off to infinity: a rate K of exponential decay.) One that keeps its sign
  # also by a factor exp(5), towards a slow phase that is a straight line or a site that is
  # always full.
  moved <- unlist(lapply(others, function(i) {
    d <- min(t_crit * se_all[[i]], if (co$logged[[i]]) 3 else Inf)
    to <- u_hat[[i]] + c(-d, d, if (co$logged[[i]]) c(-5, 5))
    if (!co$logged[[i]] && any(to * u_hat[[i]] < 0)) to <- c(to, u_hat[[i]] / 10)
    lapply(to, function(to) {
      list(i = i, u = replace(u_hat, i, min(max(to, co$lo[[i]]), co$hi[[i]])))
    })
  }), recursive = FALSE)
  # The rest follow the parameter that was moved before it is let go: the others at the best
  # fit would pull it straight back.
  from_moved <- function(v, m) {
    settled <- profile_refit(resid, jac, co, setdiff(others, m$i), replace(m$u, j, v), rough = TRUE)
    refit(v, if (is.finite(settled$rss)) settled$u else m$u, rough = TRUE)
  }
  # The other starts are followed to the end only where they lead to a lower RSS.
  W <- function(v, ...) {
    best <- lowest(lapply(list(...), function(s) refit(v, s)))
    other <- lowest(c(list(refit(v, u_hat, rough = TRUE)), lapply(moved, function(m) from_moved(v, m))))
    if (other$rss < best$rss * (1 - 1e-9)) lowest(list(best, refit(v, other$u))) else best
  }
  # The signed distance to the threshold, in units of t.
  excess <- function(f) sqrt(max(f$rss / problem$rss - 1, 0) * problem$df) - t_crit

  end <- if (co$logged[[j]]) u_hat[[j]] + side * log(PROFILE_FACTOR)
         else if (nm %in% problem$log10) u_hat[[j]] + side * log10(PROFILE_FACTOR)
         else u_hat[[j]] + side * PROFILE_SES * se_u
  bound <- if (side < 0) co$lo[[j]] else co$hi[[j]]
  stop_at <- if (is.finite(bound)) bound else end
  at <- list(u = u_hat, rss = problem$rss)
  step <- min(t_crit * se_u, if (co$logged[[j]] || nm %in% problem$log10) 2 else Inf) / 4
  smallest <- step * 1e-3
  repeat {
    # Outward until the threshold is passed.
    repeat {
      v <- at$u[[j]] + side * step
      if (side * (v - stop_at) >= 0) v <- stop_at
      new <- W(v, at$u)
      if (excess(new) - excess(at) > 0.35 * t_crit && step > smallest) {
        step <- step / 2
        next
      }
      if (excess(new) >= 0) break
      at <- new
      if (v == stop_at) {
        if (is.finite(bound)) return(bound)
        if (strict && excess(new) > -0.02 * t_crit) {
          stop(label, ": whether ", nm, " has a limit is decided by rounding")
        }
        if (co$logged[[j]] && side != co$sign[[j]]) return(0)
        return(side * Inf)
      }
      step <- step * 1.4
    }
    tol <- 1e-13 * max(se_u, abs(u_hat[[j]]))
    local <- function(v) lowest(list(refit(v, at$u), refit(v, new$u)))
    # W is known here to about eps |Y| |r|, relative to RSS.
    fuzz <- 1e-6 * t_crit + 1e-15 * problem$size / sqrt(problem$rss) * problem$df
    solve_with <- function(f) {
      W(uniroot(function(v) excess(f(v)), sort(c(at$u[[j]], new$u[[j]])), tol = tol, maxiter = 200)$root, at$u, new$u)
    }
    limit <- solve_with(local)
    # Another start found a lower RSS there: all starts at every step of the solver.
    if (excess(limit) < -fuzz) limit <- solve_with(function(v) W(v, at$u, new$u))
    root <- limit$u[[j]]
    past <- root + side * 1e-3 * abs(root - u_hat[[j]])
    beyond <- if (side * (past - stop_at) < 0) W(past, limit$u, new$u) else list(rss = Inf)
    if (excess(beyond) < 0) at <- beyond else break
  }
  if (abs(excess(limit)) > fuzz) {
    if (strict) stop(label, ": W jumps over the threshold of ", nm, " at ", signif(co$from(limit$u)[[j]], 6))
    return(co$from(limit$u)[[j]])
  }
  if (strict) {
    profile_check(resid, jac, co, limit$u, u_hat, se_all, j, problem$rss, 1 + t_crit^2 / problem$df,
                  paste0(label, ": ", nm))
  }
  co$from(limit$u)[[j]]
}

# The parameters `others` fitted again from `start`, within the bounds and the order of the
# pairs in `co`: every bounded parameter free, on its lower or on its upper bound, and every
# pair free or equal; the lowest RSS that respects them all. Only the first of these, all
# free, is needed when it does. (nls.lm's own bounds cut its steps off, and it can stop short
# of the minimum beside one.)
profile_refit <- function(resid, jac, co, others, start, rough = FALSE) {
  bounded <- others[is.finite(co$lo[others]) | is.finite(co$hi[others])]
  states <- as.matrix(expand.grid(c(rep(list(0:2), length(bounded)), rep(list(0:1), length(co$pairs)))))
  allowed <- function(u) {
    all(u >= co$lo & u <= co$hi) && all(vapply(co$pairs, function(k) u[k[1]] <= u[k[2]], logical(1)))
  }
  best <- list(u = start, rss = Inf)
  for (i in seq_len(max(nrow(states), 1L))) {
    from <- start
    held <- integer()
    for (b in seq_along(bounded)) {
      if (states[i, b] == 0) next
      from[bounded[b]] <- (if (states[i, b] == 1) co$lo else co$hi)[bounded[b]]
      held <- c(held, bounded[b])
    }
    if (any(!is.finite(from))) next
    # An equal pair: the second follows the first, or both a parameter that is held.
    ties <- list()
    for (k in seq_along(co$pairs)) {
      if (states[i, length(bounded) + k] == 0) next
      pair <- co$pairs[[k]]
      lead <- if (pair[2] %in% others && !(pair[2] %in% held)) pair[1] else pair[2]
      follow <- setdiff(pair, lead)
      from[follow] <- from[lead]
      ties <- c(ties, list(c(lead, follow)))
    }
    f <- profile_refit_free(resid, jac, setdiff(others, held), ties, from, rough)
    if (f$rss < best$rss && allowed(f$u)) best <- f
    if (i == 1L && is.finite(best$rss)) break
  }
  best
}

profile_refit_free <- function(resid, jac, moving, ties, start, rough) {
  moving <- setdiff(moving, vapply(ties, `[`, integer(1), 2L))
  put <- function(par) {
    u <- replace(start, moving, par)
    for (tie in ties) u[tie[2]] <- u[tie[1]]
    u
  }
  if (!length(moving)) return(list(u = put(numeric()), rss = sum(resid(put(numeric()))^2)))
  slopes <- function(par) {
    g <- jac(put(par))
    for (tie in ties) g[, tie[1]] <- g[, tie[1]] + g[, tie[2]]
    g[, moving, drop = FALSE]
  }
  fit <- tryCatch(suppressWarnings(minpack.lm::nls.lm(
    par = unname(start[moving]), fn = function(par) resid(put(par)), jac = function(par) -slopes(par),
    control = if (rough) minpack.lm::nls.lm.control(ftol = 1e-7, ptol = 1e-7, gtol = 0, maxiter = 50)
              else minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, gtol = 0, maxiter = 500)
  )), error = function(e) NULL)
  if (is.null(fit) || any(!is.finite(fit$par))) return(list(u = start, rss = Inf))
  list(u = put(fit$par), rss = sum(resid(put(fit$par))^2))
}

.profile <- new.env()
.profile$checked <- 0L
.profile$failed <- character()

# Solves the defining equations again by Newton steps from a point moved 1% of the way back
# to the estimate. (Where another parameter has run off towards infinity at the limit, the
# equations are singular: counted as could not run.) Parameters on a bound at the limit stay
# on it, and an equal pair stays equal.
profile_check <- function(resid, jac, co, u, u_hat, se, j, rss, ratio, label) {
  held <- setdiff(which(u == co$lo | u == co$hi), j)
  ties <- Filter(function(k) u[k[1]] == u[k[2]], co$pairs)
  # The one that follows is never the parameter that is profiled.
  ties <- lapply(ties, function(k) if (k[2] == j) rev(k) else k)
  moving <- setdiff(seq_along(u), c(held, vapply(ties, `[`, integer(1), 2L)))
  whole <- u
  put <- function(v) {
    w <- replace(whole, moving, v)
    for (tie in ties) w[tie[2]] <- w[tie[1]]
    w
  }
  full_jac <- jac
  jac <- function(v) {
    g <- full_jac(put(v))
    for (tie in ties) g[, tie[1]] <- g[, tie[1]] + g[, tie[2]]
    g[, moving, drop = FALSE]
  }
  u <- u[moving]
  u_hat <- u_hat[moving]
  se <- se[moving]
  j <- match(j, moving)
  others <- setdiff(seq_along(u), j)
  .profile$checked <- .profile$checked + 1L
  size <- pmax(abs(u - u_hat), 1e-6 * se)
  equations <- function(z) {
    v <- u_hat + z * size
    r <- resid(put(v))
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
  stopifnot(!any(names(coefs) %in% c(problem$keep, names(problem$lower), names(problem$upper),
                                     unlist(problem$ordered))))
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
