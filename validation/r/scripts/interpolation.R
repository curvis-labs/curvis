# Interpolating unknowns from a standard curve (step 9.5): the X of samples whose Y was
# measured, read from a curve fitted to the standards, with a 95% confidence interval.
#
# Curvis: curvis.analysis.fit (to be written once this script is reviewed).
#
# Choices the project owner is asked to confirm (see the pull request): unknowns are the
# rows with a Y and no X; interpolation is an option of every curve fit; the interval
# includes the unknown's own scatter.
#
# Definitions:
# - Unknown: a row with at least one Y value and no X value, per series. Its Y is the
#   mean of the row's m values in that series. It takes no part in the fit.
# - The curve: the fit of the standards (rows with an X), with every option of a curve
#   fit: fixed and shared parameters, X range, weighting, row means (steps 9.3 and 9.4;
#   R/global_fit.R, R/weighted_fit.R).
# - The standards' range: the lowest to the highest X of the points fitted, on the
#   model's X (log10 of the concentration for the 4PL and 5PL). A concentration of 0 has
#   no place on a log axis, so there the range starts at the lowest standard above 0.
# - Interpolated X: where the curve equals the unknown's Y inside that range. Curves that
#   turn (polynomials, bell-shaped, Gaussian) can do so more than once: then no X is
#   chosen, and every solution is listed.
# - Outside the range: Curvis looks one width of the range further on each side (on the
#   model's X). A solution there gets the status below or above and no X, unless
#   extrapolating is asked for: then the solution nearest to the range is given, with its
#   status. No solution there either: no X (the curve does not reach that Y).
# - 95% CI (inversion of the prediction interval): every X around the interpolated X with
#     |Ycurve(X) - Y| <= t(0.975, df) * sqrt(s² / (m w(X)) + var(Ycurve(X))),
#   s² = (weighted) RSS / df of the fit, var(Ycurve) from the fit's covariance (the
#   delta method, as the confidence band), and w the weight a point has: 1; 1/|Ycurve(X)|,
#   1/Ycurve(X)²; 1/|X|, 1/X² (X of the column); or 1/SD² with the SD of the unknown's own
#   row (its replicates, or the Error column). So the limits are where the unknown's Y
#   crosses the 95% prediction band for the mean of m readings. When row means are
#   fitted, s² is the scatter of means and the unknown's mean counts as one point (m = 1).
#   For a straight line this is Fieller's interval.
#   Leaving out s² / (m w) would give the interval where Y crosses the confidence band
#   (as GraphPad Prism's guide describes); it treats the unknown's Y as known exactly.
# - A limit that is not reached inside the search window (the range and one width on each
#   side) is not given (NaN): the data do not bound X on that side. No interval at df = 0,
#   or for 1/SD² when the unknown has no SD.
# - No fit: no X for any unknown.
# X and its limits are in the units of the X column.
#
# Status codes: 0 interpolated, 1 below the lowest standard, 2 above the highest standard,
# 3 the curve does not reach Y, 4 more than one X, 5 no fit.
#
# Method: uniroot in every one of 4000 cells of the search window in which the curve
# passes Y (or the interval's condition changes sign). Checked against the inverted
# equation (4PL, 5PL, exponential decay), polyroot (polynomials), Fieller's quadratic
# (lines without weighting) and drc::ED(type = "absolute") (4PL and 5PL without weighting,
# to 1e-3: drc's own fit stops early).

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "global_fit.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "weighted_fit.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "models.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "interpolation.R"), local = TRUE)

empty_object <- function() structure(list(), names = character())

# One fixture. `x` holds NaN for the unknowns. `y`: a list of series, each a list of
# replicate columns. `truth`: a named vector, or one row per series. `status`: the status
# codes the case is meant to give, all series one after the other (checked).
interpolation_case <- function(model, case, description, x, y, truth, status,
                               weighting = "none", means = FALSE, error = NULL,
                               shared = character(), fixed = numeric(), extrapolate = FALSE,
                               x_is_log = FALSE, x_min = -Inf, x_max = Inf,
                               scale = numeric(), relative = character(), expect_fit = TRUE) {
  S <- length(y)
  pts <- drop_unweighted(weighted_points(model, x, y, error, means, x_is_log, x_min, x_max),
                         weighting)$pts
  if (is.null(dim(truth))) {
    truth <- matrix(truth[model$params], nrow = S, ncol = length(model$params), byrow = TRUE,
                    dimnames = list(NULL, model$params))
  }
  truth[, names(fixed)] <- rep(fixed, each = S)
  bounded <- model$name == "five_pl"
  # Each series on its own, or all together when a parameter is shared.
  groups <- if (length(shared)) list(seq_len(S)) else as.list(seq_len(S))
  curves <- vector("list", S)
  for (g in groups) {
    starts <- global_starts(truth[g, , drop = FALSE], scale, relative)
    for (i in seq_along(starts)) starts[[i]][, names(fixed)] <- rep(fixed, each = length(g))
    f <- weighted_fit(model, pts[g], weighting, shared, fixed, starts,
                      lower = if (bounded) FIVE_PL_LOWER else numeric(),
                      upper = if (bounded) FIVE_PL_UPPER else numeric())
    if (isTRUE(f$ok) != expect_fit) stop(case, ": fit_ok is ", isTRUE(f$ok), " ", f$reason)
    if (f$ok) for (i in seq_along(g)) curves[[g[i]]] <- series_curve(model, f, i)
  }
  cols <- c("row", "n", "y", "status", "x", "x_ci_lower", "x_ci_upper", "solutions")
  expected <- setNames(rep(list(vector("list", S)), length(cols)), cols)
  for (s in seq_len(S)) {
    u <- unknown_rows(x, y[[s]], if (is.null(error)) NULL else error[[s]])
    none <- list(status = STATUS[["no_fit"]], x = NaN, lower = NaN, upper = NaN, solutions = double())
    r <- lapply(u, function(one) {
      if (is.null(curves[[s]])) return(none)
      xs <- pts[[s]]$x[is.finite(pts[[s]]$x)]
      interpolate(model, curves[[s]], one, range(xs), weighting, means, extrapolate, x_is_log)
    })
    if (S == 1L && model$name %in% c("4pl", "five_pl") && weighting == "none" && !means &&
        !length(fixed) && expect_fit && !x_is_log && all(is.finite(pts[[1]]$x)) &&
        length(pts[[1]]$y) > length(model$params)) {
      check_drc(model, pts[[1]], u, r)
    }
    pick <- function(l, nm) vapply(l, function(v) as.double(v[[nm]]), double(1))
    expected$row[[s]] <- pick(u, "row") - 1                # 0-based, as in Curvis
    expected$n[[s]] <- pick(u, "n")
    expected$y[[s]] <- pick(u, "y")
    expected$status[[s]] <- pick(r, "status")
    expected$x[[s]] <- pick(r, "x")
    expected$x_ci_lower[[s]] <- pick(r, "lower")
    expected$x_ci_upper[[s]] <- pick(r, "upper")
    expected$solutions[[s]] <- as.double(unlist(lapply(r, `[[`, "solutions")))
  }
  got <- unlist(expected$status)
  if (!identical(as.double(got), as.double(status))) {
    stop(case, ": status ", paste(got, collapse = " "), ", meant ", paste(status, collapse = " "))
  }
  if (model$name == "user") check_gradient(model, truth[1, ], x[!is.na(x) & x > 0], case)
  inputs <- list(model = if (is.null(model$equation)) model$name else "user",
                 x = as.double(x), y = lapply(y, function(s) lapply(s, as.double)))
  if (!is.null(error)) inputs$error <- lapply(error, as.double)
  if (model$log_x) inputs$x_is_log <- scalar(x_is_log)
  inputs <- c(inputs, list(
    weighting = weighting, means = scalar(means),
    fixed = if (length(fixed)) lapply(as.list(fixed), function(v) scalar(as.double(v))) else empty_object(),
    shared = as.list(intersect(model$params, shared)), extrapolate = scalar(extrapolate),
    x_min = scalar(as.double(x_min)), x_max = scalar(as.double(x_max))))
  if (!is.null(model$equation)) {
    inputs <- c(inputs, list(equation = model$equation, parameters = as.list(model$params)))
  }
  write_fixture(
    analysis = "interpolation", case = case, description = description, inputs = inputs,
    expected = expected,
    kinds = c(row = "exact", n = "exact", y = "statistic", status = "exact", x = "parameter",
              x_ci_lower = "ci", x_ci_upper = "ci", solutions = "parameter"),
    packages = c("stats", "minpack.lm", "drc")
  )
}

# Standards and unknowns in one table: the unknowns' rows go below, without an X.
# `unknown`: a list with the readings of each unknown (at most as many as replicates).
with_unknowns <- function(x, reps, unknown) {
  k <- length(reps)
  list(x = c(x, rep(NaN, length(unknown))),
       y = lapply(seq_len(k), function(j) {
         c(reps[[j]], vapply(unknown, function(v) if (length(v) >= j) v[j] else NaN, double(1)))
       }))
}
sim <- function(fun, x, sd = 0, cv = 0, reps = 3L) {
  m <- fun(x)
  lapply(seq_len(reps), function(i) m * (1 + cv * rnorm(length(x))) + sd * rnorm(length(x)))
}

# --- Cases: 4PL ----------------------------------------------------------------------

elisa <- 1000 / 2^(9:0)                                   # pg/mL, ten 2-fold dilutions
p4 <- c(bottom = 0.08, top = 2.9, log_ec50 = 2, hill_slope = 1.2)
f4 <- function(x) four_pl$f(p4, log10(x))
s4 <- list(scale = c(bottom = 0.1, top = 0.2, log_ec50 = 0.2, hill_slope = 0.1))
case4 <- function(...) do.call(interpolation_case, c(list(four_pl, ...), s4))
y4 <- sim(f4, elisa, sd = 0.03)
unk <- list(c(0.42, 0.45, 0.40), c(1.31, 1.36), 2.05, c(0.052, 0.049, 0.055), c(2.83, 2.86, 2.80),
            c(3.4, 3.5, 3.45))
t4 <- with_unknowns(elisa, y4, unk)
case4("4pl_basic", "ELISA standards in triplicate and six unknowns with 1 to 3 readings: three inside the standards, one below the curve, one above the highest standard, one above the curve's top.",
      t4$x, list(t4$y), p4, c(0, 0, 0, 3, 2, 3))
case4("4pl_extrapolate", "The same unknowns, extrapolating.", t4$x, list(t4$y), p4,
      c(0, 0, 0, 3, 2, 3), extrapolate = TRUE)
case4("4pl_at_the_ends", "Unknowns just inside and just outside the lowest and highest standard, extrapolating.",
      with_unknowns(elisa, y4, list(f4(2.3), f4(1.6), f4(900), f4(1300)))$x,
      list(with_unknowns(elisa, y4, list(f4(2.3), f4(1.6), f4(900), f4(1300)))$y), p4,
      c(0, 1, 0, 2), extrapolate = TRUE)
z4 <- with_unknowns(c(0, elisa), sim(f4, c(0, elisa), sd = 0.02, reps = 2L), list(c(0.6, 0.63), 0.09))
case4("4pl_zero_control", "A blank (0) among the standards: the second unknown reads between the blank and the lowest standard, so it is below the standards.",
      z4$x, list(z4$y), p4, c(0, 1))
l4 <- with_unknowns(log10(elisa), y4, unk[1:3])
case4("4pl_log_x", "X typed as log10(concentration): the interpolated X is a log10 too.",
      l4$x, list(l4$y), p4, c(0, 0, 0), x_is_log = TRUE)
pf <- c(bottom = 0.1, top = 2.4, log_ec50 = 1.8, hill_slope = -1)
yf <- sim(function(x) four_pl$f(pf, log10(x)), elisa, sd = 0.03, reps = 2L)
tf <- with_unknowns(elisa, yf, list(c(1.9, 1.95), c(0.8, 0.76), 2.33))
case4("4pl_falling", "A competitive ELISA: the curve falls; the last unknown reads near the top, below the lowest standard.",
      tf$x, list(tf$y), pf, c(0, 0, 1))
yc <- sim(f4, elisa, cv = 0.05)
tc <- with_unknowns(elisa, yc, list(c(0.31, 0.33, 0.3), c(1.4, 1.5), 2.2))
case4("4pl_relative", "Noise proportional to Y, weighted by 1/Y²: the unknown's scatter follows the curve's Y.",
      tc$x, list(tc$y), p4, c(0, 0, 0), weighting = "1/y2")
case4("4pl_poisson", "The same data weighted by 1/Y.", tc$x, list(tc$y), p4, c(0, 0, 0), weighting = "1/y")
case4("4pl_sd", "Weighted by 1/SD²: each unknown has the SD of its own readings, so the one read once has no interval.",
      tc$x, list(tc$y), p4, c(0, 0, 0), weighting = "1/sd2")
case4("4pl_means", "Fitted to the row means: an unknown's mean counts as one point.",
      tc$x, list(tc$y), p4, c(0, 0, 0), means = TRUE)
case4("4pl_fixed", "Bottom fixed at 0.08.", t4$x, list(t4$y), p4, c(0, 0, 0, 3, 2, 3),
      fixed = c(bottom = 0.08))
case4("4pl_x_range", "Standards from 10 to 150 only, plateaus fixed: the third unknown, inside all the standards, is now above them.",
      t4$x, list(t4$y), p4, c(0, 0, 2, 3, 3, 3), fixed = c(bottom = 0.08, top = 2.9), x_min = 10, x_max = 150)
pb <- replace(p4, "log_ec50", 2.4)
yb <- sim(function(x) four_pl$f(pb, log10(x)), elisa, sd = 0.03)
ts <- with_unknowns(elisa, y4, list(c(0.9, 0.95, 0.92), c(NaN, NaN, NaN), 1.5))
tb <- with_unknowns(elisa, yb, list(c(0.9, 0.95, 0.92), c(1.8, 1.7, 1.75), NaN))
case4("4pl_two_series", "Two plates with their own curves; the second unknown was read on plate 2 only, the third on plate 1 only.",
      ts$x, list(ts$y, tb$y), rbind(p4, pb), c(0, 0, 0, 0))
case4("4pl_shared", "The same with Bottom, Top and Hill slope shared: the intervals use the joint fit.",
      ts$x, list(ts$y, tb$y), rbind(p4, pb), c(0, 0, 0, 0), shared = c("bottom", "top", "hill_slope"))
ym <- y4
ym[[1]][c(3, 8)] <- NaN
ym[[2]][c(3, 5)] <- NaN
ym[[3]][9] <- NaN
tm <- with_unknowns(elisa, ym, list(c(0.7, NaN, 0.74), c(NaN, 1.9)))
case4("4pl_missing", "Missing standards and missing readings of the unknowns.", tm$x, list(tm$y), p4, c(0, 0))
i4 <- c(2, 5, 7, 10)
tn <- with_unknowns(elisa[i4], list(f4(elisa[i4])), list(1.2))
case4("4pl_df_zero", "Four standards and four parameters: the curve goes through every point, so there is an X but no interval.",
      tn$x, list(tn$y), p4, 0)
tk <- with_unknowns(elisa, list(rep(1.2, 10), rep(1.2, 10)), list(c(1.2, 1.2), 0.8))
case4("4pl_constant", "Every standard reads the same: no fit, so no X.", tk$x, list(tk$y), p4, c(5, 5),
      expect_fit = FALSE)
case4("4pl_no_unknowns", "Standards only.", elisa, list(y4), p4, double())

# --- Cases: 5PL ----------------------------------------------------------------------

p5 <- c(bottom = 0.06, top = 3.1, log_ec50 = 2.1, hill_slope = 2, s = 0.45)
f5 <- function(x) five_pl$f(p5, log10(x))
case5 <- function(...) {
  interpolation_case(five_pl, ..., scale = c(bottom = 0.1, top = 0.2, log_ec50 = 0.2),
                     relative = c("hill_slope", "s"))
}
y5 <- sim(f5, elisa, sd = 0.02)
t5 <- with_unknowns(elisa, y5, list(c(0.35, 0.37, 0.33), c(1.6, 1.64), 2.7, 0.02, c(3.0, 3.01, 3.02), 3.6))
case5("5pl_basic", "An asymmetric ELISA curve and six unknowns, two outside the curve and one above the highest standard.",
      t5$x, list(t5$y), p5, c(0, 0, 0, 3, 2, 3))
case5("5pl_extrapolate", "The same, extrapolating.", t5$x, list(t5$y), p5, c(0, 0, 0, 3, 2, 3),
      extrapolate = TRUE)
yr <- sim(f5, c(0, elisa), cv = 0.04)
tr <- with_unknowns(c(0, elisa), yr, list(c(0.4, 0.42, 0.39), c(1.9, 2.0), 1.1))
case5("5pl_relative", "Noise proportional to Y with a blank, weighted by 1/Y².", tr$x, list(tr$y), p5,
      c(0, 0, 0), weighting = "1/y2")
pg <- c(bottom = 0.1, top = 2.4, log_ec50 = 1.8, hill_slope = -1.4, s = 0.6)
yg <- sim(function(x) five_pl$f(pg, log10(x)), elisa, sd = 0.015)
tg <- with_unknowns(elisa, yg, list(c(2, 2.05, 2.02), c(0.9, 0.93), 0.4))
case5("5pl_falling", "A falling asymmetric curve.", tg$x, list(tg$y), pg, c(0, 0, 0))

# --- Cases: lines and polynomials ----------------------------------------------------

lx <- 1:8                                                 # qPCR: Ct against log10(copies)
p1 <- c(b0 = 38, b1 = -3.35)
poly_case <- function(degree, case, description, x, y, truth, ...) {
  model <- polynomial(degree)
  interpolation_case(model, case, description, x, y, truth, ...,
                     scale = setNames(rep(0.5, degree + 1L), model$params))
}
line <- function(x) polynomial(1L)$f(p1, x)
y1 <- sim(line, lx, sd = 0.2)
t1 <- with_unknowns(lx, y1, list(c(24.1, 24.3, 24.0), c(18.2, 18.5), 30.7, c(9.2, 9.1), 60))
poly_case(1L, "line_basic", "A qPCR standard curve (Ct against log10 copies): three unknowns inside the standards, one above, one beyond the search window.",
          t1$x, list(t1$y), p1, c(0, 0, 0, 2, 3))
poly_case(1L, "line_extrapolate", "The same, extrapolating.", t1$x, list(t1$y), p1, c(0, 0, 0, 2, 3),
          extrapolate = TRUE)
poly_case(1L, "line_means", "The line fitted to row means.", t1$x, list(t1$y), p1, c(0, 0, 0, 2, 3), means = TRUE)
xb <- c(0, 25, 125, 250, 500, 750, 1000, 1500, 2000)       # BCA, µg/mL
p_bca <- c(b0 = 0.09, b1 = 0.0011)
yb1 <- sim(function(x) polynomial(1L)$f(p_bca, x), xb, sd = 0.02, reps = 2L)
tb1 <- with_unknowns(xb, yb1, list(c(0.62, 0.65), c(0.095, 0.11), 0.05))
bca_case <- function(degree, case, description, t, truth, ...) {
  model <- polynomial(degree)
  interpolation_case(model, case, description, t$x, list(t$y), truth, ...,
                     scale = setNames(c(0.02, 1e-4, 1e-8)[seq_len(degree + 1L)], model$params))
}
bca_case(1L, "line_low_unknown", "A BCA line with a blank at X = 0: the second unknown's interval reaches below 0; the third reads below the blank.",
         tb1, p_bca, c(0, 0, 1))
err <- list(c(rep(0.02, 9), 0.02, NaN, 0.03))
e1 <- with_unknowns(xb, yb1[1], list(0.62, 0.7, 0.4))
bca_case(1L, "line_error_column", "One Y column with an Error column (SD), weighted by 1/SD²; the second unknown has no Error value, so no interval.",
         e1, p_bca, c(0, 0, 0), weighting = "1/sd2", error = err)
y0 <- with_unknowns(xb[-1], lapply(yb1, `[`, -1), list(c(0.62, 0.65), 1.4))
bca_case(1L, "line_x", "The line weighted by 1/X.", y0, p_bca, c(0, 0), weighting = "1/x")
bca_case(1L, "line_x2", "The line weighted by 1/X².", y0, p_bca, c(0, 0), weighting = "1/x2")
t2 <- with_unknowns(c(1, 5), list(c(2, 10)), list(6))
poly_case(1L, "line_n_two", "Two standards: the line goes through both, so there is no interval.",
          t2$x, list(t2$y), c(b0 = 0, b1 = 2), 0)
tw <- with_unknowns(1:6, list(c(5.1, 4.2, 6.3, 4.4, 6.9, 5.6)), list(5.4))
poly_case(1L, "line_weak_slope", "A slope that does not differ from 0: the interval has no limits.",
          tw$x, list(tw$y), c(b0 = 5, b1 = 0.2), 0)
tt <- with_unknowns(c(1, 1, 2, 2, 3, 4, 5), list(c(2, 2, 4, 4, 6, 8, 9)), list(c(6), 4))
poly_case(1L, "line_ties", "Repeated X values and tied Y values.", tt$x, list(tt$y), c(b0 = 0, b1 = 2), c(0, 0))
q_bca <- c(b0 = 0.09, b1 = 0.0013, b2 = -1.6e-7)
yq <- sim(function(x) polynomial(2L)$f(q_bca, x), xb, sd = 0.012)
tq <- with_unknowns(xb, yq, list(c(0.71, 0.7, 0.73), 1.5, c(2.2, 2.25), 5))
bca_case(2L, "quadratic_basic", "A BCA quadratic: two unknowns inside, one above the highest standard, one above the curve.",
         tq, q_bca, c(0, 0, 2, 3))
bca_case(2L, "quadratic_extrapolate", "The same, extrapolating.", tq, q_bca, c(0, 0, 2, 3), extrapolate = TRUE)
bca_case(2L, "quadratic_relative", "The quadratic weighted by 1/Y².", tq, q_bca, c(0, 0, 2, 3), weighting = "1/y2")
xh <- 0:10
yh <- sim(function(x) polynomial(2L)$f(c(b0 = 1, b1 = 4, b2 = -0.35), x), xh, sd = 0.2, reps = 2L)
th <- with_unknowns(xh, yh, list(10, 5, 14))
poly_case(2L, "quadratic_two_x", "A quadratic that turns inside the standards: the first unknown has two X values, the second one (the other is outside), the third none.",
          th$x, list(th$y), c(b0 = 1, b1 = 4, b2 = -0.35), c(4, 0, 3))
cub <- c(b0 = 0.05, b1 = 0.4, b2 = -0.03, b3 = 0.0015)
y3 <- sim(function(x) polynomial(3L)$f(cub, x), xh, sd = 0.03)
t3 <- with_unknowns(xh, y3, list(c(1.2, 1.25, 1.18), 2))
poly_case(3L, "cubic_basic", "A cubic that rises throughout.", t3$x, list(t3$y), cub, c(0, 0))

# --- Cases: other curves -------------------------------------------------------------

pd <- c(y0 = 1000, plateau = 50, k = 0.3)
xd <- seq(0, 12, by = 1.5)
yd <- sim(function(x) exp_decay$f(pd, x), xd, sd = 15)
td <- with_unknowns(xd, yd, list(c(500, 520, 490), 30, 1100))
interpolation_case(exp_decay, "decay_basic", "Exponential decay: the time at which a level was reached; one unknown below the plateau or late, one before time 0.",
                   td$x, list(td$y), pd, c(0, 3, 1), scale = c(y0 = 10, plateau = 5), relative = "k")
pn <- c(baseline = 2, amplitude = 50, center = 5, sd = 1.5)
yn <- sim(function(x) gaussian$f(pn, x), seq(0, 10, by = 0.5), sd = 1, reps = 2L)
tg2 <- with_unknowns(seq(0, 10, by = 0.5), yn, list(30, 70))
interpolation_case(gaussian, "gaussian_two_x", "A Gaussian peak: a level is met on both flanks; the other is above the peak.",
                   tg2$x, list(tg2$y), pn, c(4, 3), relative = c("amplitude", "center", "sd"))
hill <- user_model("Bmax*X^nH/(Kd^nH + X^nH)")
ph <- c(Bmax = 1500, nH = 1.3, Kd = 6)
xu <- c(0.5, 1, 2, 4, 8, 16, 32, 64)
yu <- sim(function(x) hill$f(ph, x), xu, sd = 25)
tu <- with_unknowns(xu, yu, list(c(600, 620, 590), 1200, 1700))
interpolation_case(hill, "user_hill", "A user-defined equation (binding with a Hill slope).", tu$x, list(tu$y),
                   ph, c(0, 0, 3), relative = names(ph))

message(sprintf("  interpolation: checked against the inverted equation %d times, polyroot %d, Fieller %d, drc::ED %d",
                .icheck$closed, .icheck$roots, .icheck$fieller, .icheck$drc))
