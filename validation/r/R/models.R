# Models used by more than one script since step 9.5 (scripts/five_pl.R and
# scripts/interpolation.R), in the form of R/nonlinear.R. The equations are in
# docs/models.md. (Older scripts keep their own copies of the 4PL, the exponential decay
# and the polynomials.)
#
# Needs R/nonlinear.R (LN10).

# Hill 4PL on X' = log10(concentration).
four_pl <- list(
  name = "4pl",
  params = c("bottom", "top", "log_ec50", "hill_slope"),
  log_x = TRUE,
  f = function(p, xl) {
    b <- p[["bottom"]]; t <- p[["top"]]; l <- p[["log_ec50"]]; h <- p[["hill_slope"]]
    y <- b + (t - b) / (1 + 10^((l - xl) * h))
    y[is.infinite(xl)] <- if (h > 0) b else if (h < 0) t else (b + t) / 2
    y
  },
  grad = function(p, xl) {
    b <- p[["bottom"]]; t <- p[["top"]]; l <- p[["log_ec50"]]; h <- p[["hill_slope"]]
    g <- 1 / (1 + 10^((l - xl) * h))
    w <- g * (1 - g) * LN10
    finite_or_zero(cbind(bottom = 1 - g, top = g, log_ec50 = -(t - b) * w * h,
                         hill_slope = -(t - b) * w * (l - xl)))
  },
  canonical = function(p, free) {
    if (all(c("bottom", "top", "hill_slope") %in% free) && p[["top"]] < p[["bottom"]]) {
      p[c("bottom", "top", "hill_slope")] <- c(p[["top"]], p[["bottom"]], -p[["hill_slope"]])
    }
    p
  },
  # X' at which the curve is y (NaN outside the plateaus).
  inverse = function(p, y) {
    r <- (p[["top"]] - p[["bottom"]]) / (y - p[["bottom"]]) - 1
    if (is.finite(r) && r > 0) p[["log_ec50"]] - log10(r) / p[["hill_slope"]] else NaN
  },
  derived = list(list(name = "ec50", from = "log_ec50", map = function(l) 10^l))
)

# 5PL: the 4PL with an asymmetry S, written so that LogEC50 is where the curve is halfway
# between Bottom and Top for every S (GraphPad Prism's asymmetrical sigmoidal equation):
#
#   Y = Bottom + (Top - Bottom) / (1 + 10^((LogXb - X') * HillSlope))^S
#   LogXb = LogEC50 + log10(2^(1/S) - 1) / HillSlope
#
# drc's LL.5 is the same curve with b = -HillSlope, c = Bottom, d = Top, e = 10^LogXb and
# f = S. S = 1 is the 4PL. Unlike the 4PL, swapping Top and Bottom and negating the slope
# gives another curve (the asymmetry moves to the other plateau). Curvis fits one of the
# two forms, Top >= Bottom (when both are free), so that Top, Bottom and S always mean the
# same: a start that ends with Top < Bottom is passed over, and when every start does there
# is no fit.
five_pl <- list(
  name = "five_pl",
  params = c("bottom", "top", "log_ec50", "hill_slope", "s"),
  log_x = TRUE,
  z = function(p, xl) {
    (p[["log_ec50"]] - xl) * p[["hill_slope"]] + log10(expm1(log(2) / p[["s"]]))
  },
  f = function(p, xl) {
    p[["bottom"]] + (p[["top"]] - p[["bottom"]]) * (1 + 10^five_pl$z(p, xl))^(-p[["s"]])
  },
  grad = function(p, xl) {
    h <- p[["hill_slope"]]; s <- p[["s"]]
    span <- p[["top"]] - p[["bottom"]]
    u <- 10^five_pl$z(p, xl)
    g <- (1 + u)^(-s)
    dz <- -s * g * LN10 / (1 + 1 / u)                       # d g / d z
    e <- log(2) / s
    dq <- -(e / s) * exp(e) / (expm1(e) * LN10)             # d log10(2^(1/S) - 1) / d S
    finite_or_zero(cbind(bottom = 1 - g, top = g, log_ec50 = span * dz * h,
                         hill_slope = span * dz * (p[["log_ec50"]] - xl),
                         s = span * (dz * dq - g * log1p(u))))
  },
  canonical = function(p, free) p,
  valid = function(p, free, x) {
    !all(c("bottom", "top") %in% free) || p[["top"]] >= p[["bottom"]]
  },
  inverse = function(p, y) {
    g <- (y - p[["bottom"]]) / (p[["top"]] - p[["bottom"]])
    if (!is.finite(g) || g <= 0 || g >= 1) return(NaN)
    q <- log10(expm1(log(2) / p[["s"]]))
    p[["log_ec50"]] - (log10(g^(-1 / p[["s"]]) - 1) - q) / p[["hill_slope"]]
  },
  derived = list(list(name = "ec50", from = "log_ec50", map = function(l) 10^l))
)
# S stays within these limits; a fit that ends on one does not determine S (no fit).
FIVE_PL_LOWER <- c(s = 0.01)
FIVE_PL_UPPER <- c(s = 100)

exp_decay <- list(
  name = "exp_decay",
  params = c("y0", "plateau", "k"),
  log_x = FALSE,
  f = function(p, x) p[["plateau"]] + (p[["y0"]] - p[["plateau"]]) * exp(-p[["k"]] * x),
  grad = function(p, x) {
    e <- exp(-p[["k"]] * x)
    cbind(y0 = e, plateau = 1 - e, k = -(p[["y0"]] - p[["plateau"]]) * x * e)
  },
  canonical = function(p, free) p,
  inverse = function(p, y) {
    r <- (y - p[["plateau"]]) / (p[["y0"]] - p[["plateau"]])
    if (is.finite(r) && r > 0) -log(r) / p[["k"]] else NaN
  },
  derived = list()
)

gaussian <- list(
  name = "gaussian",
  params = c("baseline", "amplitude", "center", "sd"),
  log_x = FALSE,
  f = function(p, x) {
    p[["baseline"]] + p[["amplitude"]] * exp(-((x - p[["center"]]) / p[["sd"]])^2 / 2)
  },
  grad = function(p, x) {
    u <- (x - p[["center"]]) / p[["sd"]]
    e <- exp(-u^2 / 2)
    a <- p[["amplitude"]]
    cbind(baseline = 1, amplitude = e, center = a * e * u / p[["sd"]], sd = a * e * u^2 / p[["sd"]])
  },
  canonical = function(p, free) {
    if ("sd" %in% free) p[["sd"]] <- abs(p[["sd"]])
    p
  },
  derived = list()
)

# Y = b0 + b1 X + ... + bd X^d.
polynomial <- function(degree) {
  params <- paste0("b", 0:degree)
  list(
    name = if (degree == 1L) "linear" else paste0("polynomial_", degree),
    params = params,
    log_x = FALSE,
    f = function(p, x) drop(outer(x, 0:degree, `^`) %*% p[params]),
    grad = function(p, x) {
      m <- outer(x, 0:degree, `^`)
      colnames(m) <- params
      m
    },
    canonical = function(p, free) p,
    # Every real X at which the curve is y.
    roots = function(p, y) {
      cf <- unname(p[params])
      cf[1] <- cf[1] - y
      r <- polyroot(cf)
      sort(Re(r)[abs(Im(r)) < 1e-7 * pmax(1, Mod(r))])
    },
    derived = list()
  )
}
