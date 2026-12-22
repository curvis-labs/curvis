# Shared parameters and comparing fits (step 9.3): one model fitted to several series
# at once, with chosen parameters shared between them, and the comparison of two such
# fits, one nested in the other, by the extra-sum-of-squares F test and by AICc.
#
# Needs R/nonlinear.R (finite_or_zero, on_limit, scaled_inverse, near, no_fit).
#
# A global fit:
# - Data: series s = 1..S, each with its own points (as nl_fixture(): every replicate
#   value is a point paired with the X of its row; missing X or Y, X outside
#   [x_min, x_max] and, for a log-X model, a negative concentration are left out).
# - Parameters: each free parameter of the model is either shared (one value for every
#   series) or separate (one value per series). Fixed parameters have one value for
#   every series. The fitted vector theta holds the shared parameters once and the
#   separate ones once per series ("<name>_<s>"), in the model's parameter order.
# - Fit: one unweighted least-squares problem over all points of all series, with
#   minpack.lm::nlsLM from several starts (the lowest RSS wins), then Gauss-Newton steps
#   with the analytic Jacobian (polish), as nl_fit(). The Jacobian of a shared parameter
#   is the model's derivative on the points of every series; of a separate one, on the
#   points of its own series and 0 elsewhere.
# - n = all points; k = length(theta); df = n - k; s² = RSS / df, one for all series.
#   Covariance s² (JᵀJ)⁻¹ over theta, so a shared parameter has one SE, and the SEs of
#   separate parameters use the pooled s² and df. CI = estimate -/+ qt(0.975, df) SE.
#   Sy.x = sqrt(RSS / df). R² of series s = 1 - RSS_s / TSS_s (its own residuals and the
#   TSS about its own mean). The band of series s uses the joint covariance and df.
# - No fit: the rules of nl_fit() (fewer points than parameters, no start converges, a
#   parameter without effect, JᵀJ singular, |r| > 0.9999, a parameter on its bound).
# - Canonical form (4PL: Top >= Bottom) is applied to each series; a case where that
#   would change a shared parameter stops the script (Curvis keeps the fitted form then).
#
# Comparing fits: the null model is nested in the alternative (it shares more
# parameters). With RSS0, df0 (null) and RSS1, df1 (alternative):
# - F = ((RSS0 - RSS1) / (df0 - df1)) / (RSS1 / df1) on (df0 - df1, df1) df,
#   P = upper tail of the F distribution. When RSS0 and RSS1 agree to 1e-12 relative
#   (for example identical series), F = 0 and P = 1, so rounding does not make a
#   statistic. No F test (NaN) when a fit fails, df1 = 0 or RSS1 = 0. The alternative is
#   preferred when P < 0.05. Checked against stats::anova() on the two nlsLM fits.
# - AICc = n ln(RSS / n) + 2K + 2K(K + 1) / (n - K - 1), K = k + 1 (the parameters and
#   the variance), as GraphPad Prism defines it; NaN when n - K - 1 <= 0 or RSS = 0.
#   Difference = AICc0 - AICc1 (positive: the alternative is more likely); probability
#   that the alternative is correct = 1 / (1 + exp(-difference / 2)) (Akaike weights).
#   The alternative is preferred when its AICc is lower. The AIC part is checked
#   against stats::AIC() of the two nlsLM fits (whose constant terms cancel).

# The points of each series, as the fit sees them.
global_points <- function(model, x, y, x_is_log = FALSE, x_min = -Inf, x_max = Inf) {
  lapply(y, function(series) {
    stopifnot(is.list(series), all(lengths(series) == length(x)))
    xs <- rep(as.double(x), times = length(series))
    ys <- unlist(lapply(series, as.double))
    keep <- !is.na(xs) & !is.na(ys) & xs >= x_min & xs <= x_max
    if (model$log_x && !x_is_log) keep <- keep & xs >= 0
    list(x = if (model$log_x && !x_is_log) log10(xs[keep]) else xs[keep], y = ys[keep])
  })
}

theta_names <- function(free, shared, S) {
  unlist(lapply(free, function(p) if (p %in% shared) p else paste0(p, "_", seq_len(S))))
}

# Every parameter of every series (S x params) from theta.
expand_theta <- function(model, theta, free, shared, fixed, S) {
  P <- matrix(0, nrow = S, ncol = length(model$params), dimnames = list(NULL, model$params))
  for (p in model$params) {
    if (p %in% names(fixed)) P[, p] <- fixed[[p]]
    else if (p %in% shared) P[, p] <- theta[[p]]
    else P[, p] <- theta[paste0(p, "_", seq_len(S))]
  }
  P
}

global_value <- function(model, P, pts) {
  unlist(lapply(seq_along(pts), function(s) model$f(P[s, ], pts[[s]]$x)))
}

global_jacobian <- function(model, P, pts, free, shared, tn) {
  S <- length(pts)
  sizes <- vapply(pts, function(p) length(p$y), integer(1))
  J <- matrix(0, nrow = sum(sizes), ncol = length(tn), dimnames = list(NULL, tn))
  start <- cumsum(c(0L, sizes))
  for (s in seq_len(S)) {
    if (sizes[s] == 0L) next
    rows <- (start[s] + 1L):start[s + 1L]
    g <- finite_or_zero(model$grad(P[s, ], pts[[s]]$x))
    for (p in free) {
      col <- if (p %in% shared) p else paste0(p, "_", s)
      J[rows, col] <- g[, p]
    }
  }
  J
}

# Gauss-Newton steps, each halved until it lowers the RSS and stays in bounds. A full
# step that leaves the RSS unchanged within its rounding error, 4 eps sum(|r| (|y| +
# |f|)), is taken too: with a large offset (Y near 1e6) the RSS is known only to ~1e-11
# relative, and the last steps to the minimum change it by less than that. It stops
# when the step is below 1e-12 of each parameter, or no step is taken.
global_polish <- function(rss_of, jac_of, res_of, theta, lo, hi, y) {
  rss <- rss_of(theta)
  for (i in 1:100) {
    step <- tryCatch(qr.solve(jac_of(theta), res_of(theta)), error = function(e) NULL)
    if (is.null(step) || any(!is.finite(step))) break
    if (all(abs(step) <= 1e-12 * pmax(abs(theta), 1e-300))) break
    r <- res_of(theta)
    noise <- 4 * .Machine$double.eps * sum(abs(r) * (abs(y) + abs(y - r)))
    improved <- FALSE
    for (k in 0:30) {
      q <- theta + step / 2^k
      if (any(q < lo | q > hi)) next
      rss_q <- rss_of(q)
      if (is.finite(rss_q) && (rss_q < rss || (k == 0L && rss_q <= rss + noise))) {
        improved <- TRUE
        break
      }
    }
    if (!improved) break
    theta <- q
    rss <- rss_q
  }
  # As polish(): where rounding hides the last decrease of the RSS, on to where the gradient
  # is smallest.
  at <- gradient_size(y, y - res_of(theta), jac_of(theta), theta)
  for (i in 1:10) {
    if (!isTRUE(at$off > at$allowed)) break
    step <- tryCatch(qr.solve(jac_of(theta), res_of(theta)), error = function(e) NULL)
    if (is.null(step) || any(!is.finite(step))) break
    q <- theta + step
    if (any(q < lo | q > hi)) break
    at_q <- gradient_size(y, y - res_of(q), jac_of(q), q)
    if (!isTRUE(at_q$off < at$off)) break
    theta <- q
    at <- at_q
  }
  theta
}

# The fit: list(ok = FALSE, reason) or list(ok = TRUE, theta, P, ...).
# `starts`: list of S x params matrices (or named vectors, the same for every series).
# `all_same`: whether every Y value of every series is the same (default: from `pts`;
# a weighted fit passes it for the data before weighting).
global_fit <- function(model, pts, shared, fixed = numeric(), starts, lower = numeric(),
                       upper = numeric(), keep_nls = FALSE,
                       all_same = all(vapply(pts, function(p) length(unique(p$y)) <= 1L, logical(1)))) {
  S <- length(pts)
  free <- setdiff(model$params, names(fixed))
  stopifnot(all(shared %in% free))
  tn <- theta_names(free, shared, S)
  base <- sub("_[0-9]+$", "", tn)
  base[tn %in% shared] <- tn[tn %in% shared]
  lo <- setNames(ifelse(base %in% names(lower), lower[base], -Inf), tn)
  hi <- setNames(ifelse(base %in% names(upper), upper[base], Inf), tn)
  bounded <- any(is.finite(c(lo, hi)))
  y <- unlist(lapply(pts, `[[`, "y"))
  n <- length(y)
  k <- length(tn)
  if (n < k) return(no_fit(sprintf("%d points for %d parameters", n, k)))
  value_of <- function(theta) global_value(model, expand_theta(model, theta, free, shared, fixed, S), pts)
  res_of <- function(theta) y - value_of(theta)
  rss_of <- function(theta) sum(res_of(theta)^2)
  jac_of <- function(theta) global_jacobian(model, expand_theta(model, theta, free, shared, fixed, S),
                                            pts, free, shared, tn)

  env <- new.env(parent = globalenv())
  env$.gv <- function(...) value_of(setNames(c(...), tn))
  safe <- paste0("t", seq_along(tn))
  formula <- as.formula(paste0("y ~ .gv(", paste(safe, collapse = ", "), ")"), env = env)
  d <- data.frame(y = y)
  best <- NULL
  n_ok <- 0L
  for (st in starts) {
    th <- start_theta(model, st, free, shared, S, tn)
    th <- pmin(pmax(th, lo), hi)
    args <- list(formula, data = d, start = as.list(setNames(th, safe)),
                 control = minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, maxiter = 1000))
    if (bounded) args <- c(args, list(lower = unname(lo), upper = unname(hi)))
    fit <- tryCatch(suppressWarnings(do.call(minpack.lm::nlsLM, args)), error = function(e) NULL)
    if (is.null(fit) || !isTRUE(fit$convInfo$isConv)) next
    if (!is.null(model$valid)) {
      P <- expand_theta(model, setNames(unname(coef(fit)), tn), free, shared, fixed, S)
      if (!all(vapply(seq_len(S), function(s) model$valid(P[s, ], free, pts[[s]]$x), logical(1)))) next
    }
    n_ok <- n_ok + 1L
    if (is.null(best) || deviance(fit) < deviance(best)) best <- fit
  }
  if (is.null(best)) return(no_fit(sprintf("none of the %d starts converged", length(starts))))
  theta <- setNames(unname(coef(best)), tn)
  theta <- global_polish(rss_of, jac_of, res_of, theta, lo, hi, y)
  jac <- jac_of(theta)
  norms <- sqrt(colSums(jac^2))
  on_bound <- tn[on_limit(theta, lo, y, norms) | on_limit(theta, hi, y, norms)]
  if (length(on_bound)) return(no_fit(paste("ended on its limit:", paste(on_bound, collapse = ", "))))
  rss <- rss_of(theta)
  if (any(norms == 0)) return(no_fit(paste("no effect on the curve:", paste(tn[norms == 0], collapse = ", "))))
  if (k > 1 && all_same) {
    return(no_fit("every Y value of every series is the same"))
  }
  js <- sweep(jac, 2, norms, "/")
  if (rcond(crossprod(js)) < 1e-12) return(no_fit(sprintf("JtJ singular (rcond %.1e)", rcond(crossprod(js)))))
  inv <- scaled_inverse(jac)
  corr <- cov2cor(inv)
  if (k > 1 && max(abs(corr[upper.tri(corr)])) > 0.9999) {
    return(no_fit(sprintf("max |r| = %.6f", max(abs(corr[upper.tri(corr)])))))
  }
  # The checks of nl_fit(): at a minimum, allowing for rounding, and the SEs.
  at <- gradient_size(y, value_of(theta), jac, theta)
  if (at$off > at$allowed) {
    stop(model$name, ": global fit not at the minimum (cosine ", signif(at$off / sqrt(rss), 3), ")")
  }
  df <- n - k
  if (df > 0) check_se(paste0(model$name, ", global fit"), value_of, theta, jac, inv)
  # Canonical form, series by series; shared parameters must not change.
  P <- expand_theta(model, theta, free, shared, fixed, S)
  Q <- P
  for (s in seq_len(S)) Q[s, ] <- model$canonical(P[s, ], free)
  if (!identical(Q, P)) {
    if (any(Q[, shared, drop = FALSE] != P[, shared, drop = FALSE])) {
      stop(model$name, ": the canonical form would change a shared parameter")
    }
    for (t in seq_along(tn)) {
      theta[[t]] <- if (tn[t] %in% shared) Q[1, tn[t]]
                    else Q[as.integer(sub(".*_", "", tn[t])), base[t]]
    }
    stopifnot(near(rss_of(theta), rss, tolerance = 1e-12))
    P <- Q
    jac <- jac_of(theta)
    inv <- scaled_inverse(jac)
  }
  out <- list(ok = TRUE, theta = theta, P = P, free = free, shared = shared, tn = tn,
              base = base, rss = rss, df = df, inv = inv, n = n, k = k, starts_ok = n_ok)
  if (keep_nls) {
    # nlsLM restarted at the optimum, for stats::anova() and AIC().
    th <- setNames(as.list(unname(theta)), safe)
    out$nls <- tryCatch(suppressWarnings(minpack.lm::nlsLM(
      formula, data = d, start = th,
      control = minpack.lm::nls.lm.control(ftol = 1e-15, ptol = 1e-15, maxiter = 1000))),
      error = function(e) NULL)
  }
  out
}

# theta from a start: a named vector (every series) or an S x params matrix. A shared
# parameter starts at the mean of its series' starts.
start_theta <- function(model, st, free, shared, S, tn) {
  if (is.null(dim(st))) st <- matrix(st[model$params], nrow = S, ncol = length(model$params),
                                    byrow = TRUE, dimnames = list(NULL, model$params))
  th <- setNames(double(length(tn)), tn)
  for (p in free) {
    if (p %in% shared) th[[p]] <- mean(st[, p])
    else th[paste0(p, "_", seq_len(S))] <- st[, p]
  }
  th
}

# Starts: `truth` (S x params) first, then `count` random perturbations (as
# perturbed_starts(), series by series).
global_starts <- function(truth, scale = numeric(), relative = character(), count = 24L) {
  starts <- list(truth)
  for (i in seq_len(count)) {
    s <- truth
    for (nm in names(scale)) s[, nm] <- s[, nm] + rnorm(nrow(s), sd = scale[[nm]])
    for (nm in relative) s[, nm] <- s[, nm] * exp(rnorm(nrow(s), sd = 0.3))
    starts[[i + 1L]] <- s
  }
  starts
}

# Outputs of one global fit, each prefixed with `pre`. Per-series values are vectors
# over the series; the band is a list of one vector per series.
global_outputs <- function(model, f, pts, at_f, free, pre = "", S) {
  out <- list()
  kinds <- character()
  add <- function(name, value, kind) {
    out[[paste0(pre, name)]] <<- value
    kinds[[paste0(pre, name)]] <<- kind
  }
  nan_s <- rep(NaN, S)
  add("fit_ok", isTRUE(f$ok), "exact")
  add("n", as.integer(sum(vapply(pts, function(p) length(p$y), integer(1)))), "exact")
  add("n_series", vapply(pts, function(p) length(p$y), integer(1)), "exact")
  add("df", if (isTRUE(f$ok)) f$df else NaN, "exact")
  add("rss", if (isTRUE(f$ok)) f$rss else NaN, "statistic")
  ok <- isTRUE(f$ok)
  pos <- ok && f$df > 0
  q <- if (pos) qt(0.975, f$df) else NaN
  v <- if (pos) f$rss / f$df * f$inv else NULL
  for (p in free) {
    est <- se <- nan_s
    if (ok) {
      est <- f$P[, p]
      if (pos) {
        idx <- if (p %in% f$shared) rep(p, S) else paste0(p, "_", seq_len(S))
        se <- sqrt(diag(v))[idx]
      }
    }
    add(p, unname(est), "parameter")
    add(paste0(p, "_se"), unname(se), "parameter")
    add(paste0(p, "_ci_lower"), unname(est - q * se), "ci")
    add(paste0(p, "_ci_upper"), unname(est + q * se), "ci")
  }
  # Derived values of the model, per series.
  for (entry in model$derived) {
    nm <- entry$name
    if (!is.null(entry$linear)) {
      if (!all(names(entry$linear)[entry$linear != 0] %in% free)) next
      val <- se <- nan_s
      if (ok) {
        for (s in seq_len(S)) {
          val[s] <- entry$value(f$P[s, ])
          if (pos) {
            cv <- setNames(double(length(f$tn)), f$tn)
            for (p in names(entry$linear)) {
              col <- if (p %in% f$shared) p else paste0(p, "_", s)
              cv[[col]] <- cv[[col]] + entry$linear[[p]]
            }
            se[s] <- sqrt(drop(t(cv) %*% v %*% cv))
          }
        }
      }
      add(nm, val, "parameter")
      add(paste0(nm, "_se"), se, "parameter")
      add(paste0(nm, "_ci_lower"), val - q * se, "ci")
      add(paste0(nm, "_ci_upper"), val + q * se, "ci")
    } else {
      if (!(entry$from %in% free)) next
      val <- lo <- hi <- nan_s
      if (ok) {
        lower <- out[[paste0(pre, entry$from, "_ci_lower")]]
        upper <- out[[paste0(pre, entry$from, "_ci_upper")]]
        for (s in seq_len(S)) {
          x <- f$P[s, entry$from]
          if (isTRUE(entry$reciprocal) && x <= 0) next
          val[s] <- entry$map(x)
          if (is.nan(lower[s])) next
          lims <- if (isTRUE(entry$reciprocal) && lower[s] <= 0) c(entry$map(upper[s]), Inf)
                  else sort(c(entry$map(lower[s]), entry$map(upper[s])))
          lo[s] <- lims[1]
          hi[s] <- lims[2]
        }
      }
      add(nm, val, "parameter")
      add(paste0(nm, "_ci_lower"), lo, "ci")
      add(paste0(nm, "_ci_upper"), hi, "ci")
    }
  }
  r2 <- nan_s
  bf <- bl <- bu <- lapply(seq_len(S), function(s) rep(NaN, length(at_f)))
  if (ok) {
    for (s in seq_len(S)) {
      ys <- pts[[s]]$y
      tss <- sum((ys - mean(ys))^2)
      if (length(ys) && tss > 0) r2[s] <- 1 - sum((ys - model$f(f$P[s, ], pts[[s]]$x))^2) / tss
      bf[[s]] <- model$f(f$P[s, ], at_f)
      if (pos) {
        g <- finite_or_zero(model$grad(f$P[s, ], at_f))
        G <- matrix(0, nrow = length(at_f), ncol = length(f$tn), dimnames = list(NULL, f$tn))
        for (p in free) G[, if (p %in% f$shared) p else paste0(p, "_", s)] <- g[, p]
        se_fit <- sqrt(rowSums((G %*% v) * G))
        bl[[s]] <- bf[[s]] - q * se_fit
        bu[[s]] <- bf[[s]] + q * se_fit
      }
    }
  }
  add("r_squared", r2, "statistic")
  add("sy_x", if (pos) sqrt(f$rss / f$df) else NaN, "parameter")
  add("band_fit", bf, "parameter")
  add("band_lower", bl, "ci")
  add("band_upper", bu, "ci")
  list(out = out, kinds = kinds)
}

.global_checks <- new.env()
.global_checks$anova <- 0L
.global_checks$aic <- 0L

# The F test and AICc of a null fit nested in an alternative fit (see the header).
compare_outputs <- function(f0, f1) {
  out <- list(rss_null = NaN, df_null = NaN, rss_alt = NaN, df_alt = NaN, f = NaN,
              dfn = NaN, dfd = NaN, p_value = NaN, prefer_alt_f = NaN, aicc_null = NaN,
              aicc_alt = NaN, aicc_difference = NaN, probability_alt = NaN,
              prefer_alt_aicc = NaN)
  kinds <- c(rss_null = "statistic", df_null = "exact", rss_alt = "statistic",
             df_alt = "exact", f = "statistic", dfn = "exact", dfd = "exact",
             p_value = "p_value", prefer_alt_f = "exact", aicc_null = "statistic",
             aicc_alt = "statistic", aicc_difference = "statistic",
             probability_alt = "statistic", prefer_alt_aicc = "exact")
  if (!isTRUE(f0$ok) || !isTRUE(f1$ok)) return(list(out = out, kinds = kinds))
  stopifnot(f0$n == f1$n, f0$k < f1$k)
  out$rss_null <- f0$rss
  out$df_null <- f0$df
  out$rss_alt <- f1$rss
  out$df_alt <- f1$df
  # Nested: the alternative can always do at least as well.
  if (f0$rss < f1$rss * (1 - 1e-10)) stop("the null model fits better than the alternative: a local minimum")
  dfn <- f0$df - f1$df
  dfd <- f1$df
  if (dfd > 0 && f1$rss > 0) {
    out$dfn <- dfn
    out$dfd <- dfd
    if (abs(f0$rss - f1$rss) <= 1e-12 * f1$rss) {
      out$f <- 0
      out$p_value <- 1
    } else {
      out$f <- ((f0$rss - f1$rss) / dfn) / (f1$rss / dfd)
      out$p_value <- pf(out$f, dfn, dfd, lower.tail = FALSE)
      if (!is.null(f0$nls) && !is.null(f1$nls)) {
        a <- anova(f0$nls, f1$nls)
        stopifnot(near(a[["F value"]][2], out$f, tolerance = 1e-6),
                  near(a[["Pr(>F)"]][2], out$p_value, tolerance = 1e-5))
        .global_checks$anova <- .global_checks$anova + 1L
      }
    }
    out$prefer_alt_f <- as.double(out$p_value < 0.05)
  }
  aicc <- function(f) {
    K <- f$k + 1
    if (f$n - K - 1 <= 0 || f$rss <= 0) return(NaN)
    f$n * log(f$rss / f$n) + 2 * K + 2 * K * (K + 1) / (f$n - K - 1)
  }
  out$aicc_null <- aicc(f0)
  out$aicc_alt <- aicc(f1)
  if (!is.nan(out$aicc_null) && !is.nan(out$aicc_alt)) {
    out$aicc_difference <- out$aicc_null - out$aicc_alt
    out$probability_alt <- plogis(out$aicc_difference / 2)
    out$prefer_alt_aicc <- as.double(out$aicc_alt < out$aicc_null)
    if (!is.null(f0$nls) && !is.null(f1$nls)) {
      # AIC() = n ln(2 pi) + n ln(RSS / n) + n + 2K; the constants cancel.
      aic_diff <- AIC(f0$nls) - AIC(f1$nls)
      ours <- f0$n * log(f0$rss / f0$n) + 2 * (f0$k + 1) - (f1$n * log(f1$rss / f1$n) + 2 * (f1$k + 1))
      stopifnot(near(aic_diff, ours, tolerance = 1e-6, scale = max(1, abs(ours))))
      .global_checks$aic <- .global_checks$aic + 1L
    }
  }
  list(out = out, kinds = kinds)
}
