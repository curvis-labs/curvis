# Repeated-measures two-way ANOVA: one factor repeated (a mixed, or split-plot, design)
# or both factors repeated, with the Greenhouse-Geisser correction, Tukey's test on the
# marginal means of each factor, and the multiple comparisons of the cell means from
# step 8.6 (within each category, within each series, or between all cells).
#
# Curvis: curvis.analysis.compare.two_way_rm_anova (step 8.7).
#
# Each case writes two_way_rm_anova/<case>, two_way_rm_tukey_a/<case> and
# two_way_rm_tukey_b/<case>; comparisons cases write two_way_rm_comparisons/<case>.
#
# Decisions for step 8.7 (pooled error confirmed by the project owner, 2026-12-15; the
# others follow repeated-measures one-way ANOVA):
# - Subjects are rows, as in repeated-measures one-way ANOVA. Factor A is the series,
#   factor B the category groups (as in two_way_anova.R). repeated = "a": the series
#   are repeated; each subject belongs to one category and row r of that category's
#   series is subject r (each category its own subjects). repeated = "b": the
#   categories are repeated; row r of a series across the categories is one subject
#   (each series its own subjects). repeated = "both": row r across every cell is one
#   subject. (Curvis matches replicate columns column by column, as the paired t test
#   and RM one-way ANOVA do; here each subject is one element of the cell vectors.)
# - Missing values: a subject with no values is ignored; a subject with some but not
#   all of its values is left out entirely (listwise) and counted in n_incomplete.
#   Mixed-effects models stay in the backlog.
# - Type III sums of squares (unweighted means), as two_way_anova.R and car::Anova.
# - Multiple comparisons assume sphericity and use the pooled error of the univariate
#   model (as emmeans does on the aov model with an Error() term, and as GraphPad Prism
#   does when sphericity is assumed). The Greenhouse-Geisser correction applies only to
#   the F tests; the comparisons do not change with it (Prism, when told not to assume
#   sphericity, instead compares each pair on its own data; Curvis does not offer that).
#   series_sphericity has comparisons, so this behaviour is fixed in a fixture.
# - A comparison family must share one error term: Tukey and Dunnett for the families
#   within each category or each series; the family of all cells mixes error terms in
#   a repeated-measures design, so it takes Šídák or Bonferroni only.
#
# Definitions. G is the between-subjects factor and W the within-subjects factor of a
# mixed design (repeated = "a": W = A, G = B; repeated = "b": W = B, G = A); g and w
# their numbers of levels; group h has n_h complete subjects, N = sum n_h. Y_h is the
# n_h x w matrix of group h. P is any w x (w - 1) matrix with orthonormal columns
# orthogonal to 1 (contr.poly), D_h = Y_h P, and z = Y 1 / sqrt(w) for each subject.
# - G:              SS = sum_h n_h (zbar_h - zbar)^2 on g - 1 df (one-way ANOVA of z;
#                   with one between factor Type III equals the one-way test).
#   Subjects (G):   SS = sum (z - zbar_h)^2 on N - g df; F_G = MS_G / MS_S.
# - W:              Type III: dbar = mean_h dbar_h (unweighted), c = sum_h 1/n_h / g^2,
#                   SS = |dbar|^2 / c on w - 1 df.
#   G x W:          SS = trace sum_h n_h (dbar_h - dtilde)(dbar_h - dtilde)' with dtilde
#                   the weighted mean of the d's, on (g - 1)(w - 1) df.
#   W x Subjects (G): E = sum_h sum_i (d_i - dbar_h)(d_i - dbar_h)',
#                   SS = trace E on (w - 1)(N - g) df; F = MS / MS_E for W and G x W.
#   Greenhouse-Geisser: epsilon = trace(E)^2 / ((w - 1) trace(E^2)) for W and G x W
#   (1 when w = 2). The between effect needs no correction (epsilon 1).
# - Both repeated, n subjects, Y the n x ab matrix (A-major columns). For each effect,
#   L is an orthonormal basis of its contrasts: A: P_a (x) 1_b / sqrt(b),
#   B: 1_a / sqrt(a) (x) P_b, A x B: P_a (x) P_b. D = Y L, E = sum_i (d_i - dbar)(d_i -
#   dbar)'. SS_effect = n |dbar|^2 on r = ncol(L) df; SS_error = trace E (the effect x
#   subjects interaction) on r (n - 1) df; epsilon = trace(E)^2 / (r trace(E^2)).
#   Subjects: SS = ab sum_i (ybar_i - ybar)^2 on n - 1 df.
# - An error SS at the rounding level of the data (64 eps max|y|)^2 times the number of
#   values counts as 0; that effect's F, P and epsilon are then NaN.
# - Checked against car::Anova on the multivariate linear model (idata / idesign,
#   type = 3, univariate tests and GG epsilon) and, for balanced data, stats::aov with
#   Error(subject / W) or Error(subject / (A * B)).
#
# Tukey on marginal means (unweighted, as two_way_anova.R), each factor with its own
# error term: between factor G: SE = sqrt(MS_S / w (1/n_h + 1/n_h')) on N - g df;
# within factor W: SE = sqrt(2 MS_E sum_h (1/n_h) / g^2) on df_E; both repeated:
# A: SE = sqrt(2 MS_AxS / (b n)) on df_AxS, B likewise. q = |difference| / (SE / sqrt 2);
# P and q_crit are the exact integrals in R/posthoc.R. Checked against emmeans on the
# aov model with an Error() term.
#
# Cell comparisons: cells (i, j), difference = mean_h - mean_g as in
# two_way_comparisons.R (same families, pairs and control order, indices). SE and df:
# - Mixed design, two cells of one group (same subjects, W differs):
#     SE = sqrt(2 MS_E / n_h) on df_E.
#   Two cells of different groups (different subjects): with
#     V = (MS_S + (w - 1) MS_E) / w   (the variance of one value),
#     SE = sqrt(V (1/n_h + 1/n_h')), df = Satterthwaite:
#     V^2 / ((MS_S / w)^2 / df_S + ((w - 1) MS_E / w)^2 / df_E).
# - Both repeated (n subjects): two cells that differ in A only:
#     V = (MS_AxS + (b - 1) MS_AxBxS) / b; in B only: V = (MS_BxS + (a - 1) MS_AxBxS) / a;
#     in both: V = MS_AxS / b + MS_BxS / a + (1 - 1/a - 1/b) MS_AxBxS.
#     SE = sqrt(2 V / n), df = Satterthwaite: V^2 / sum_k (c_k MS_k)^2 / df_k.
#   These are the univariate model's variances; SE and df are checked against emmeans
#   on the aov model with an Error() term at 1e-8.
# - t = difference / SE. Corrections as in two_way_comparisons.R, each comparison on its
#   own df. Within each family of a within_* comparison every comparison has the same
#   error term (and so the same df): Tukey uses the studentized range on that df,
#   Dunnett lambda_h = sqrt(n_h / (n_h + n_c)) (1/2 correlation within subjects).
#   Šídák and Bonferroni are checked against emmeans(adjust = ...) at 1e-8; Tukey
#   against ptukey within its accuracy; Dunnett against mvtnorm::pmvt (integer df) or
#   bracketed by it at the neighbouring integer df (Satterthwaite df).
# - When the variance of the difference (V, or MS_E for two cells of one group) is 0,
#   t, P and the CIs are NaN; a single zero error term inside a Satterthwaite
#   combination drops out of the combination.
# - Unbalanced mixed designs are also checked against an independent method: a
#   compound-symmetric mixed model (lme4::lmer with a random subject intercept, REML)
#   with Kenward-Roger df (pbkrtest via emmeans), whose SE and df agree with the
#   univariate formulas when the subject variance estimate is positive (at 1e-6, the
#   accuracy of the REML optimum).
#
# Reproducibility: each case draws its data from its own seed (from the case name), so
# adding or changing a case never changes the data of another; the Dunnett cross-check
# draws from its own seed and restores the random number state afterwards.

suppressPackageStartupMessages({
  library(car)
  library(emmeans)
  library(mvtnorm)
  library(lme4)
})
source(file.path(r_project_dir(), "R", "posthoc.R"), local = TRUE)

ALPHA <- 0.05
ROUNDING <- 64 * .Machine$double.eps

ortho <- function(m) {
  p <- contr.poly(m)
  dimnames(p) <- NULL
  p
}

# --- Subjects ----------------------------------------------------------------------

# Splits cells into subject matrices. Returns list(groups = list of matrices (one per
# group, or one for "both"), n_incomplete).
subjects <- function(cells, repeated) {
  a <- length(cells)
  b <- length(cells[[1]])
  pick <- function(vs) {
    if (length(unique(lengths(vs))) != 1L) {
      stop("all cells of one subject group must have the same number of rows")
    }
    m <- do.call(cbind, vs)
    present <- rowSums(!is.na(m))
    list(m = m[present == ncol(m), , drop = FALSE],
         incomplete = sum(present > 0 & present < ncol(m)))
  }
  parts <- switch(repeated,
    a = lapply(seq_len(b), function(j) pick(lapply(seq_len(a), function(i) cells[[i]][[j]]))),
    b = lapply(seq_len(a), function(i) pick(cells[[i]])),
    both = list(pick(unlist(cells, recursive = FALSE))))  # A-major columns
  list(groups = lapply(parts, `[[`, "m"),
       n_incomplete = sum(vapply(parts, `[[`, numeric(1), "incomplete")))
}

# scale: the largest |value| of the data as given (before centring).
zero_if_rounding <- function(ss, scale, count) {
  if (ss > (ROUNDING * scale)^2 * count) ss else 0
}

effect_row <- function(ss, df, ss_e, df_e, eps = 1) {
  ms <- ss / df
  ms_e <- ss_e / df_e
  if (ss_e > 0) {
    f <- ms / ms_e
    p <- pf(f, df, df_e, lower.tail = FALSE)
    gg_p <- pf(f, eps * df, eps * df_e, lower.tail = FALSE)
  } else {
    f <- p <- eps <- gg_p <- NaN
  }
  list(ss = ss, df = df, ms = ms, f = f, p = p, ss_error = ss_e, df_error = df_e,
       ms_error = ms_e, epsilon = eps, gg_p = gg_p)
}

# Which effects are exactly 0, from the cell means mu (a x b) of the values as given:
# equal marginal means (A or B), or rows of mu that differ by constants (interaction).
# The SS is then exactly 0, as in two_way_anova.R, rather than rounding noise.
exact_zero <- function(mu) {
  rows <- rowMeans(mu)
  cols <- colMeans(mu)
  steps <- sweep(mu, 2, mu[1, ])  # mu[i, j] - mu[1, j]
  c(a = all(rows == rows[1]), b = all(cols == cols[1]),
    interaction = all(steps == steps[, 1]))
}

gg_epsilon <- function(E) {
  r <- ncol(E)
  if (r == 1L) 1 else sum(diag(E))^2 / (r * sum(E * E))
}

mixed_anova <- function(groups, scale, zero) {
  g <- length(groups)
  w <- ncol(groups[[1]])
  n_h <- vapply(groups, nrow, integer(1))
  N <- sum(n_h)
  stopifnot(g >= 2L, w >= 2L, all(n_h >= 1L), N - g >= 1L)
  all_y <- unlist(groups)
  P <- ortho(w)
  z <- lapply(groups, function(Y) drop(Y %*% rep(1 / sqrt(w), w)))
  zbar_h <- vapply(z, mean, numeric(1))
  zbar <- mean(unlist(z))
  ss_g <- if (zero[["between"]]) 0 else sum(n_h * (zbar_h - zbar)^2)
  ss_s <- sum(vapply(seq_len(g), function(h) sum((z[[h]] - zbar_h[h])^2), numeric(1)))
  d <- lapply(groups, function(Y) Y %*% P)
  dbar_h <- t(vapply(d, colMeans, numeric(w - 1L)))  # g x (w - 1)
  if (w - 1L == 1L) dbar_h <- matrix(dbar_h, ncol = 1L)
  dbar <- colMeans(dbar_h)
  c_un <- sum(1 / n_h) / g^2
  ss_w <- if (zero[["within"]]) 0 else sum(dbar^2) / c_un
  dtilde <- colSums(dbar_h * n_h) / N
  dev <- sweep(dbar_h, 2, dtilde)
  ss_gw <- if (zero[["interaction"]]) 0 else sum(n_h * rowSums(dev^2))
  E <- Reduce(`+`, lapply(seq_len(g), function(h) {
    r <- sweep(d[[h]], 2, dbar_h[h, ])
    crossprod(r)
  }))
  ss_e <- zero_if_rounding(sum(diag(E)), scale, length(all_y))
  ss_s <- zero_if_rounding(ss_s, scale, length(all_y))
  df_s <- N - g
  df_e <- (w - 1L) * df_s
  eps <- gg_epsilon(E)
  list(g = g, w = w, n_h = n_h, N = N,
       between = effect_row(ss_g, g - 1L, ss_s, df_s),
       within = effect_row(ss_w, w - 1L, ss_e, df_e, eps),
       interaction = effect_row(ss_gw, (g - 1L) * (w - 1L), ss_e, df_e, eps),
       ss_subjects = ss_s, df_subjects = df_s)
}

both_anova <- function(Y, a, b, scale, zero) {
  n <- nrow(Y)
  stopifnot(n >= 2L)
  Pa <- ortho(a)
  Pb <- ortho(b)
  one <- function(m) matrix(1 / sqrt(m), m, 1)
  test <- function(L, is_zero) {
    D <- Y %*% L
    dbar <- colMeans(D)
    ss <- if (is_zero) 0 else n * sum(dbar^2)
    R <- sweep(D, 2, dbar)
    E <- crossprod(R)
    ss_e <- zero_if_rounding(sum(diag(E)), scale, length(Y))
    r <- ncol(L)
    effect_row(ss, r, ss_e, r * (n - 1L), gg_epsilon(E))
  }
  ybar_i <- rowMeans(Y)
  ss_subj <- a * b * sum((ybar_i - mean(Y))^2)
  list(n = n,
       a = test(kronecker(Pa, one(b)), zero[["a"]]),
       b = test(kronecker(one(a), Pb), zero[["b"]]),
       interaction = test(kronecker(Pa, Pb), zero[["interaction"]]),
       ss_subjects = ss_subj, df_subjects = n - 1L)
}

# Long data frame (subject, A, B, y) for the cross-checks.
long_data <- function(groups, repeated, a, b) {
  n_h <- vapply(groups, nrow, integer(1))
  k <- ncol(groups[[1]])
  Y <- do.call(rbind, groups)  # subjects x k
  subject <- rep(seq_len(nrow(Y)), times = k)
  group <- rep(rep(seq_along(groups), n_h), times = k)
  col <- rep(seq_len(k), each = nrow(Y))
  ai <- switch(repeated, a = col, b = group, both = (col - 1L) %/% b + 1L)
  bj <- switch(repeated, a = group, b = col, both = (col - 1L) %% b + 1L)
  data.frame(subject = factor(subject),
             A = factor(paste0("a", ai), levels = paste0("a", seq_len(a))),
             B = factor(paste0("b", bj), levels = paste0("b", seq_len(b))),
             y = as.vector(Y))
}

aov_fit <- function(d, repeated) {
  old <- options(contrasts = c("contr.sum", "contr.poly"))
  on.exit(options(old))
  switch(repeated,
    a = aov(y ~ A * B + Error(subject / A), data = d),
    b = aov(y ~ A * B + Error(subject / B), data = d),
    both = aov(y ~ A * B + Error(subject / (A * B)), data = d))
}

# --- The ANOVA ---------------------------------------------------------------------

# A seed from the case name, so each case's data do not depend on the other cases.
case_seed <- function(case) {
  codes <- utf8ToInt(case)
  as.integer(sum(codes * seq_along(codes) * 7919L) %% 2147483647L)
}

# Runs expr with the given seed and restores the caller's random number state.
with_seed <- function(seed, expr) {
  had <- exists(".Random.seed", envir = globalenv(), inherits = FALSE)
  old <- if (had) get(".Random.seed", envir = globalenv())
  on.exit(if (had) assign(".Random.seed", old, envir = globalenv())
          else rm(".Random.seed", envir = globalenv()))
  set.seed(seed)
  expr
}

rm_case <- function(case, description, cells, repeated, comparisons = list()) {
  stopifnot(repeated %in% c("a", "b", "both"))
  # cells is a promise: its simulation runs here, with this case's own seed.
  set.seed(case_seed(case))
  force(cells)
  a <- length(cells)
  b <- unique(lengths(cells))
  stopifnot(a >= 2L, length(b) == 1L, b >= 2L)
  cells <- lapply(cells, function(row) lapply(row, as.double))
  sub <- subjects(cells, repeated)
  groups <- sub$groups
  # Sums of squares do not change with a shift of all values; centring on the mean
  # keeps them exact for data on a large offset. Cell means are of the values as given.
  centre <- mean(unlist(groups))
  centred <- lapply(groups, function(Y) Y - centre)

  if (repeated == "both") {
    Y <- groups[[1]]
    mu <- matrix(colMeans(Y), a, b, byrow = TRUE)
    res <- both_anova(centred[[1]], a, b, max(abs(Y)), exact_zero(mu))
    eff <- list(a = res$a, b = res$b, interaction = res$interaction)
    n_cell <- matrix(res$n, a, b)
    n_subjects <- res$n
  } else {
    mu <- if (repeated == "a") vapply(groups, colMeans, numeric(a))  # a x b
          else t(vapply(groups, colMeans, numeric(b)))
    z <- exact_zero(mu)
    zero <- if (repeated == "a") c(within = z[["a"]], between = z[["b"]])
            else c(within = z[["b"]], between = z[["a"]])
    zero <- c(zero, interaction = z[["interaction"]])
    res <- mixed_anova(centred, max(abs(unlist(groups))), zero)
    if (repeated == "a") {
      eff <- list(a = res$within, b = res$between, interaction = res$interaction)
      n_cell <- matrix(res$n_h, a, b, byrow = TRUE)
    } else {
      eff <- list(a = res$between, b = res$within, interaction = res$interaction)
      n_cell <- matrix(res$n_h, a, b)
    }
    n_subjects <- res$n_h
  }
  all_y <- unlist(centred)

  # Cross-check with car (multivariate linear model, type 3, univariate tests), on the
  # centred values like the sums of squares.
  by_car <- check_car(centred, repeated, a, b, eff, all_y)
  d <- long_data(centred, repeated, a, b)
  balanced <- length(unique(vapply(groups, nrow, integer(1)))) == 1L
  if (balanced) check_aov(d, repeated, eff, all_y)
  # aov gives Type I sums of squares, so unbalanced cases rest on car.
  stopifnot(balanced || by_car)

  out_effect <- function(e, prefix) {
    x <- list(e$ss, as.integer(e$df), e$ms, e$f, e$p, e$ss_error, as.integer(e$df_error),
              e$ms_error, e$epsilon, e$gg_p)
    names(x) <- paste0(c("ss_", "df_", "ms_", "f_", "p_", "ss_error_", "df_error_",
                         "ms_error_", "gg_epsilon_", "gg_p_"), prefix)
    lapply(x, scalar)
  }
  expected <- c(
    list(n_subjects = as.integer(n_subjects), n_incomplete = scalar(as.integer(sub$n_incomplete)),
         cell_mean = as.vector(t(mu)),
         ss_subjects = scalar(res$ss_subjects), df_subjects = scalar(as.integer(res$df_subjects))),
    out_effect(eff$a, "a"), out_effect(eff$b, "b"), out_effect(eff$interaction, "interaction"))
  kinds <- vapply(names(expected), function(k) {
    if (k %in% c("n_subjects", "n_incomplete", "df_subjects") || startsWith(k, "df_")) "exact"
    else if (startsWith(k, "p_") || startsWith(k, "gg_p_")) "p_value"
    else "statistic"
  }, character(1))
  inputs <- list(cells = cells, repeated = repeated)
  write_fixture("two_way_rm_anova", case, description, inputs, expected, kinds,
                packages = c("stats", "car"))

  ctx <- list(case = case, description = description, cells = cells, repeated = repeated,
              a = a, b = b, mu = mu, n_cell = n_cell, eff = eff, res = res, d = d,
              inputs = inputs)
  tukey_marginal(ctx, "a")
  tukey_marginal(ctx, "b")
  for (cmp in comparisons) do.call(comparisons_case, c(list(ctx), cmp))
}

check_car <- function(groups, repeated, a, b, eff, all_y) {
  if (repeated == "both") {
    Y <- groups[[1]]
    idata <- data.frame(A = factor(rep(seq_len(a), each = b)), B = factor(rep(seq_len(b), a)))
    fit <- lm(Y ~ 1)
    idesign <- ~ A * B
    rows <- c(a = "A", b = "B", interaction = "A:B")
    df_ok <- nrow(Y) - 1L
    sscp_dim <- (a - 1L) * (b - 1L)  # the largest error SSCP matrix
  } else {
    Y <- do.call(rbind, groups)
    G <- factor(rep(seq_along(groups), vapply(groups, nrow, integer(1))))
    old <- options(contrasts = c("contr.sum", "contr.poly"))
    on.exit(options(old))
    fit <- lm(Y ~ G)
    idata <- data.frame(W = factor(seq_len(ncol(Y))))
    idesign <- ~ W
    rows <- if (repeated == "a") c(a = "W", b = "G", interaction = "G:W")
            else c(a = "G", b = "W", interaction = "G:W")
    df_ok <- nrow(Y) - length(groups)
    sscp_dim <- ncol(Y) - 1L
  }
  # car needs a non-singular error SSCP matrix: enough subjects and some residual
  # variation. Only then may it fail; any other error stops the script.
  expected_fail <- df_ok < sscp_dim ||
    any(vapply(eff, function(e) e$ss_error == 0, logical(1)))
  sm <- tryCatch(suppressWarnings(summary(Anova(fit, idata = idata, idesign = idesign,
                                                 type = 3), multivariate = FALSE)),
                 error = function(e) {
                   if (!expected_fail) stop("car failed: ", conditionMessage(e))
                   NULL
                 })
  if (is.null(sm)) {
    message("  two_way_rm_anova: car cannot test this case (too few subjects or no ",
            "residual variation); checked by aov only")
    return(FALSE)
  }
  uni <- sm$univariate.tests
  adj <- sm$pval.adjustments
  ss_scale <- sum((all_y - mean(all_y))^2)
  for (k in names(rows)) {
    e <- eff[[k]]
    row <- rows[[k]]
    stopifnot(uni[row, "num Df"] == e$df, uni[row, "den Df"] == e$df_error,
              abs(uni[row, "Sum Sq"] - e$ss) <= 1e-10 * ss_scale,
              abs(uni[row, "Error SS"] - e$ss_error) <= 1e-10 * ss_scale)
    if (e$ss_error > 0 && e$ss > 1e-6 * ss_scale) {
      stopifnot(near(uni[row, "F value"], e$f, tolerance = 1e-8),
                near(uni[row, "Pr(>F)"], e$p, tolerance = 1e-8))
    }
    # car gives no epsilon when the repeated factor has 2 levels: it is then 1.
    if (!is.null(adj) && row %in% rownames(adj) && is.na(adj[row, "GG eps"])) {
      stopifnot(is.nan(e$epsilon) || e$epsilon == 1)
    } else if (!is.null(adj) && row %in% rownames(adj) && e$ss_error > 0) {
      stopifnot(near(adj[row, "GG eps"], e$epsilon, tolerance = 1e-8))
      if (e$ss > 1e-6 * ss_scale) stopifnot(near(adj[row, "Pr(>F[GG])"], e$gg_p, tolerance = 1e-8))
    }
  }
  TRUE
}

check_aov <- function(d, repeated, eff, all_y) {
  sm <- summary(aov_fit(d, repeated))
  ss_scale <- sum((all_y - mean(all_y))^2)
  find <- function(term) {
    for (s in sm) {
      tab <- s[[1]]
      nm <- trimws(rownames(tab))
      if (term %in% nm) {
        r <- which(nm == term)
        e <- which(nm == "Residuals")
        return(list(ss = tab[r, "Sum Sq"], df = tab[r, "Df"],
                    ss_e = tab[e, "Sum Sq"], df_e = tab[e, "Df"]))
      }
    }
    stop("no term ", term)
  }
  for (k in c("a", "b", "interaction")) {
    term <- c(a = "A", b = "B", interaction = "A:B")[[k]]
    x <- find(term)
    e <- eff[[k]]
    stopifnot(x$df == e$df, x$df_e == e$df_error,
              abs(x$ss - e$ss) <= 1e-10 * ss_scale,
              abs(x$ss_e - e$ss_error) <= 1e-10 * ss_scale + 1e-20)
  }
}

# --- Tukey on marginal means -------------------------------------------------------

tukey_marginal <- function(ctx, factor_name) {
  a <- ctx$a
  b <- ctx$b
  e <- ctx$eff[[factor_name]]
  M <- if (factor_name == "a") ctx$mu else t(ctx$mu)
  Nn <- if (factor_name == "a") ctx$n_cell else t(ctx$n_cell)
  m <- nrow(M)
  other <- ncol(M)
  marg <- rowMeans(M)
  is_between <- (ctx$repeated == "a" && factor_name == "b") ||
                (ctx$repeated == "b" && factor_name == "a")
  pr <- do.call(rbind, lapply(seq_len(m - 1L), function(i) cbind(i, (i + 1L):m)))
  pi_ <- pr[, 1]
  pj_ <- pr[, 2]
  dif <- marg[pj_] - marg[pi_]
  df_ <- e$df_error
  if (is_between) {
    # Level i of the between factor is one group of n_i subjects (Nn[i, ] all equal).
    se <- sqrt(e$ms_error / other * (1 / Nn[pi_, 1] + 1 / Nn[pj_, 1]))
  } else if (ctx$repeated == "both") {
    se <- rep(sqrt(2 * e$ms_error / (other * ctx$res$n)), length(dif))
  } else {
    # Within factor: groups are the levels of the other factor (columns of Nn).
    se <- rep(sqrt(2 * e$ms_error * sum(1 / Nn[1, ]) / other^2), length(dif))
  }
  fixture <- paste0("two_way_rm_tukey_", factor_name)
  if (e$ss_error > 0) {
    q <- abs(dif) / (se / sqrt(2))
    p <- vapply(q, tukey_upper, numeric(1), k = m, df = df_)
    q_crit <- critical_value(function(x) tukey_upper(x, m, df_))
    lwr <- dif - q_crit * se / sqrt(2)
    upr <- dif + q_crit * se / sqrt(2)
    fac <- if (factor_name == "a") "A" else "B"
    em <- suppressMessages(summary(pairs(emmeans(aov_fit(ctx$d, ctx$repeated), fac),
                                         adjust = "tukey", reverse = TRUE),
                                   infer = c(TRUE, TRUE)))
    lab <- paste0(tolower(fac), pj_, " - ", tolower(fac), pi_)
    idx <- match(lab, as.character(em$contrast))
    stopifnot(!anyNA(idx),
              near(em$estimate[idx], dif, tolerance = 1e-10, scale = max(abs(ctx$mu))),
              near(em$SE[idx], se, tolerance = 1e-8),
              near(em$df[idx], rep(df_, length(idx)), tolerance = 1e-8))
    usable <- p >= 1e-6 & df_ >= 2  # ptukey needs df >= 2
    rel <- max(c(0, abs(em$p.value[idx][usable] - p[usable]) / p[usable]))
    message(sprintf("  %s/%s: emmeans (ptukey) P rel. dif %.1e", fixture, ctx$case, rel))
    stopifnot(rel < 1e-2)
  } else {
    q <- p <- lwr <- upr <- rep(NaN, length(dif))
  }
  write_fixture(
    fixture, ctx$case, ctx$description, ctx$inputs,
    expected = list(group_i = as.integer(pi_ - 1L), group_j = as.integer(pj_ - 1L),
                    df = scalar(as.integer(df_)),
                    difference = dif, se = se, q = q, p_value = p,
                    ci_lower = lwr, ci_upper = upr),
    kinds = c(group_i = "exact", group_j = "exact", df = "exact", difference = "statistic",
              se = "statistic", q = "statistic", p_value = "p_value",
              ci_lower = "ci", ci_upper = "ci"),
    packages = c("stats", "emmeans")
  )
}

# --- Cell comparisons --------------------------------------------------------------

# SE and df of the difference between cells (i1, j1) and (i2, j2) (1-based).
pair_error <- function(ctx, i1, j1, i2, j2) {
  sat <- function(coef, ms, df) {
    v <- sum(coef * ms)
    list(v = v, df = v^2 / sum((coef * ms)^2 / df))
  }
  if (ctx$repeated == "both") {
    n <- ctx$res$n
    a <- ctx$a
    b <- ctx$b
    ms <- c(ctx$eff$a$ms_error, ctx$eff$b$ms_error, ctx$eff$interaction$ms_error)
    df <- c(ctx$eff$a$df_error, ctx$eff$b$df_error, ctx$eff$interaction$df_error)
    coef <- if (j1 == j2) c(1 / b, 0, (b - 1) / b)
            else if (i1 == i2) c(0, 1 / a, (a - 1) / a)
            else c(1 / b, 1 / a, 1 - 1 / a - 1 / b)
    keep <- coef != 0
    s <- sat(coef[keep], ms[keep], df[keep])
    ok <- s$v > 0
    return(list(se = sqrt(2 * s$v / n), df = s$df, ok = ok,
                stratum = if (j1 == j2) "a" else if (i1 == i2) "b" else "ab"))
  }
  within <- if (ctx$repeated == "a") "a" else "b"
  between <- if (ctx$repeated == "a") "b" else "a"
  same_group <- if (ctx$repeated == "a") j1 == j2 else i1 == i2
  e_w <- ctx$eff[[within]]
  e_b <- ctx$eff[[between]]
  n1 <- ctx$n_cell[i1, j1]
  n2 <- ctx$n_cell[i2, j2]
  if (same_group) {
    list(se = sqrt(2 * e_w$ms_error / n1), df = e_w$df_error, ok = e_w$ss_error > 0,
         stratum = "within")
  } else {
    w <- ctx$res$w
    s <- sat(c(1 / w, (w - 1) / w), c(e_b$ms_error, e_w$ms_error),
             c(e_b$df_error, e_w$df_error))
    list(se = sqrt(s$v * (1 / n1 + 1 / n2)), df = s$df,
         ok = s$v > 0, stratum = "between")
  }
}

# Independent check of SE and df for unbalanced mixed designs: a compound-symmetric
# mixed model with Kenward-Roger df. It matches the univariate model only when the
# REML subject variance is positive (MS of subjects above MS_E), so only then.
check_lmer <- function(ctx, vecs, se, df_, ok) {
  if (ctx$repeated == "both") return(invisible())
  n_h <- ctx$res$n_h
  within <- if (ctx$repeated == "a") "a" else "b"
  between <- if (ctx$repeated == "a") "b" else "a"
  if (length(unique(n_h)) == 1L ||
      !(ctx$eff[[between]]$ms_error > ctx$eff[[within]]$ms_error)) return(invisible())
  old <- options(contrasts = c("contr.sum", "contr.poly"))
  on.exit(options(old))
  fit <- lmer(y ~ A * B + (1 | subject), data = ctx$d, REML = TRUE,
              control = lmerControl(optimizer = "bobyqa",
                                    optCtrl = list(rhobeg = 1e-2, rhoend = 1e-12)))
  emm <- suppressMessages(emmeans(fit, ~ A * B, lmer.df = "kenward-roger"))
  em <- summary(contrast(emm, vecs, adjust = "none"))
  stopifnot(near(em$SE[ok], se[ok], tolerance = 1e-6),
            near(em$df[ok], df_[ok], tolerance = 1e-6))
  message(sprintf("  lmer (Kenward-Roger) SE and df within %.1e",
                  max(abs(c(em$SE[ok] / se[ok], em$df[ok] / df_[ok]) - 1))))
}

comparisons_case <- function(ctx, suffix, description, compare, type = "pairs",
                             control = -1L, correction = NULL, one_family = FALSE) {
  if (is.null(correction)) {
    correction <- if (compare == "all_cells") "sidak"
                  else if (type == "pairs") "tukey" else "dunnett"
  }
  stopifnot(compare %in% c("within_b", "within_a", "all_cells"),
            type %in% c("pairs", "control"),
            correction %in% c("tukey", "dunnett", "sidak", "bonferroni"),
            correction != "tukey" || type == "pairs",
            correction != "dunnett" || type == "control",
            compare != "all_cells" || correction %in% c("sidak", "bonferroni"),
            !one_family || (compare != "all_cells" && correction %in% c("sidak", "bonferroni")),
            (type == "control") == (control >= 0L))
  case <- paste0(ctx$case, "_", suffix)
  a <- ctx$a
  b <- ctx$b
  mu <- as.vector(t(ctx$mu))  # A-major
  cell <- function(i, j) (i - 1L) * b + j
  ij <- function(flat) c((flat - 1L) %/% b + 1L, (flat - 1L) %% b + 1L)
  families <- switch(compare,
    within_b = lapply(seq_len(b), function(j) list(by = j - 1L, idx = cell(seq_len(a), j))),
    within_a = lapply(seq_len(a), function(i) list(by = i - 1L, idx = cell(i, seq_len(b)))),
    all_cells = list(list(by = -1L, idx = seq_len(a * b))))
  k <- length(families[[1]]$idx)
  stopifnot(type == "pairs" || control < k)
  rows <- do.call(rbind, lapply(families, function(f) {
    pr <- if (type == "pairs") {
      do.call(rbind, lapply(seq_len(k - 1L), function(g) cbind(g, (g + 1L):k)))
    } else {
      c0 <- control + 1L
      cbind(c0, setdiff(seq_len(k), c0))
    }
    data.frame(by = f$by, gi = pr[, 1], gj = pr[, 2], ci = f$idx[pr[, 1]], cj = f$idx[pr[, 2]])
  }))
  m <- if (one_family) nrow(rows) else nrow(rows) / length(families)
  dif <- mu[rows$cj] - mu[rows$ci]
  errs <- lapply(seq_len(nrow(rows)), function(r) {
    x <- ij(rows$ci[r]); y <- ij(rows$cj[r])
    pair_error(ctx, x[1], x[2], y[1], y[2])
  })
  se <- vapply(errs, `[[`, numeric(1), "se")
  df_ <- vapply(errs, `[[`, numeric(1), "df")
  ok <- vapply(errs, `[[`, logical(1), "ok")
  n_flat <- as.vector(t(ctx$n_cell))
  t_ <- p <- lwr <- upr <- rep(NaN, nrow(rows))
  for (f in unique(rows$by)) {
    r <- which(rows$by == f)
    if (correction %in% c("tukey", "dunnett")) {
      # One error term per family (stopifnot), so one df.
      stopifnot(length(unique(vapply(errs[r], `[[`, character(1), "stratum"))) == 1L,
                near(df_[r], rep(df_[r][1], length(r)), tolerance = 1e-12))
    }
    if (!all(ok[r])) next
    t_[r] <- dif[r] / se[r]
    p_raw <- 2 * pt(abs(t_[r]), df_[r], lower.tail = FALSE)
    if (correction == "tukey") {
      d0 <- df_[r][1]
      p[r] <- vapply(abs(t_[r]) * sqrt(2), tukey_upper, numeric(1), k = k, df = d0)
      crit <- critical_value(function(x) tukey_upper(x, k, d0)) / sqrt(2)
      # ptukey needs df >= 2; on 1 df the integral is checked by the case alone.
      pt_p <- if (d0 >= 2) ptukey(abs(t_[r]) * sqrt(2), k, d0, lower.tail = FALSE) else p[r]
      usable <- p[r] >= 1e-6
      rel <- max(c(0, abs(pt_p[usable] - p[r][usable]) / p[r][usable]))
      message(sprintf("  two_way_rm_comparisons/%s: ptukey P rel. dif %.1e", case, rel))
      stopifnot(rel < 1e-2)
      crit <- rep(crit, length(r))
    } else if (correction == "dunnett") {
      d0 <- df_[r][1]
      lambda <- sqrt(n_flat[rows$cj[r]] / (n_flat[rows$cj[r]] + n_flat[rows$ci[r]]))
      p[r] <- vapply(abs(t_[r]), dunnett_upper, numeric(1), lambda = lambda, df = d0)
      crit <- rep(critical_value(function(x) dunnett_upper(x, lambda, d0)), length(r))
      corr <- outer(lambda, lambda)
      diag(corr) <- 1
      mv <- function(x, dfi) with_seed(1L, {
        1 - pmvt(lower = rep(-x, length(r)), upper = rep(x, length(r)), df = dfi,
                 corr = corr, algorithm = GenzBretz(abseps = 1e-6, maxpts = 1e6))
      })
      for (q in seq_along(r)) {
        x <- abs(t_[r][q])
        if (d0 == round(d0)) {
          stopifnot(abs(mv(x, d0) - p[r][q]) <= 1e-5)
        } else {
          lo <- mv(x, ceiling(d0)); hi <- mv(x, floor(d0))
          stopifnot(p[r][q] >= lo - 1e-5, p[r][q] <= hi + 1e-5)
        }
      }
    } else if (correction == "sidak") {
      p[r] <- -expm1(m * log1p(-p_raw))
      crit <- qt(1 - (-expm1(log1p(-ALPHA) / m)) / 2, df_[r])
    } else {
      p[r] <- pmin(1, m * p_raw)
      crit <- qt(1 - ALPHA / (2 * m), df_[r])
    }
    lwr[r] <- dif[r] - crit * se[r]
    upr[r] <- dif[r] + crit * se[r]
  }

  # Cross-check SE, df and Šídák / Bonferroni with emmeans on the aov model.
  emm <- suppressMessages(emmeans(aov_fit(ctx$d, ctx$repeated), ~ A * B))  # B-major cells
  emm_pos <- function(flat) {
    x <- ij(flat)
    (x[2] - 1L) * a + x[1]
  }
  vecs <- lapply(seq_len(nrow(rows)), function(r) {
    v <- numeric(a * b)
    v[emm_pos(rows$cj[r])] <- 1
    v[emm_pos(rows$ci[r])] <- -1
    v
  })
  names(vecs) <- paste0("r", seq_len(nrow(rows)))
  em_none <- summary(contrast(emm, vecs, adjust = "none"), infer = c(TRUE, TRUE))
  stopifnot(near(em_none$estimate, dif, tolerance = 1e-10, scale = max(abs(mu))))
  stopifnot(near(em_none$SE[ok], se[ok], tolerance = 1e-8),
            near(em_none$df[ok], df_[ok], tolerance = 1e-8))
  check_lmer(ctx, vecs, se, df_, ok)
  if (all(ok)) {
    if (correction %in% c("sidak", "bonferroni")) {
      groups <- if (one_family) list(seq_len(nrow(rows))) else split(seq_len(nrow(rows)), rows$by)
      for (r in groups) {
        em <- summary(contrast(emm, vecs[r], adjust = correction), infer = c(TRUE, TRUE),
                      level = 1 - ALPHA)
        usable <- p[r] >= 1e-6
        stopifnot(near(em$p.value[usable], p[r][usable], tolerance = 1e-8),
                  near(em$lower.CL, lwr[r], tolerance = 1e-8, scale = max(se)),
                  near(em$upper.CL, upr[r], tolerance = 1e-8, scale = max(se)))
      }
    }
  }

  pos <- function(flat_idx, rel) if (compare == "all_cells") flat_idx - 1L else rel - 1L
  inputs <- c(ctx$inputs, list(compare = compare, type = type,
                               control = scalar(as.integer(control)), correction = correction,
                               one_family = scalar(one_family)))
  write_fixture(
    "two_way_rm_comparisons", case, description, inputs,
    expected = list(by = as.integer(rows$by),
                    group_i = as.integer(pos(rows$ci, rows$gi)),
                    group_j = as.integer(pos(rows$cj, rows$gj)),
                    comparisons = scalar(as.integer(m)),
                    df = df_, difference = dif, se = se, t = t_, p_value = p,
                    ci_lower = lwr, ci_upper = upr),
    kinds = c(by = "exact", group_i = "exact", group_j = "exact", comparisons = "exact",
              df = "statistic", difference = "statistic", se = "statistic", t = "statistic",
              p_value = "p_value", ci_lower = "ci", ci_upper = "ci"),
    packages = c("stats", "emmeans", "lme4", "pbkrtest", if (correction == "dunnett") "mvtnorm")
  )
}

# --- Data sets ---------------------------------------------------------------------

# Subjects with their own level (sd_subject) and noise; means[i, j] for cell (i, j).
# repeated = "a": n[j] subjects in category j; "b": n[i] subjects in series i; "both":
# n subjects. Returns cells[[i]][[j]].
simulate_rm <- function(means, repeated, n, sd = 1, sd_subject = 2) {
  a <- nrow(means)
  b <- ncol(means)
  cells <- lapply(seq_len(a), function(i) vector("list", b))
  if (repeated == "both") {
    s <- rnorm(n, 0, sd_subject)
    for (i in seq_len(a)) for (j in seq_len(b)) cells[[i]][[j]] <- means[i, j] + s + rnorm(n, 0, sd)
  } else if (repeated == "a") {
    n <- rep_len(n, b)
    for (j in seq_len(b)) {
      s <- rnorm(n[j], 0, sd_subject)
      for (i in seq_len(a)) cells[[i]][[j]] <- means[i, j] + s + rnorm(n[j], 0, sd)
    }
  } else {
    n <- rep_len(n, a)
    for (i in seq_len(a)) {
      s <- rnorm(n[i], 0, sd_subject)
      for (j in seq_len(b)) cells[[i]][[j]] <- means[i, j] + s + rnorm(n[i], 0, sd)
    }
  }
  cells
}

# Sets values to NaN: list of c(i, j, row).
knock_out <- function(cells, where) {
  for (x in where) cells[[x[1]]][[x[2]]][x[3]] <- NaN
  cells
}

time_means <- rbind(c(10, 10.5), c(12, 14), c(13, 17), c(13.5, 19))  # 4 times x 2 groups

# --- Cases: series repeated (each category its own subjects) ------------------------

rm_case("series_basic", "Time (4 series) repeated within subjects; 2 treatment categories of 6 subjects.",
        simulate_rm(time_means, "a", 6L), "a",
        comparisons = list(
          list("tukey", "Time points compared within each treatment, Tukey (one error term).", "within_b"),
          list("dunnett", "Each time point against the first within each treatment, Dunnett.", "within_b",
               type = "control", control = 0L),
          list("sidak_between", "Treatments compared at each time point (between subjects), Šídák.", "within_a",
               correction = "sidak"),
          list("tukey_between", "Treatments at each time point, Tukey (k = 2, Satterthwaite df).", "within_a"),
          list("all_cells", "All 8 cells, Šídák (mixed error terms).", "all_cells"),
          list("all_cells_bonferroni", "All 8 cells, Bonferroni.", "all_cells", correction = "bonferroni")))

rm_case("series_unbalanced", "3 series repeated; 3 categories of 4, 7 and 5 subjects.",
        simulate_rm(rbind(c(5, 6, 5.5), c(6, 8, 6), c(7, 9, 8.5)), "a", c(4L, 7L, 5L), sd_subject = 3), "a",
        comparisons = list(
          list("between_tukey", "Categories compared within each series (unequal n), Tukey-Kramer.", "within_a"),
          list("between_dunnett", "Each category against the second within each series, Dunnett.", "within_a",
               type = "control", control = 1L),
          list("within_bonferroni_one_family", "Series within each category, Bonferroni over one family.",
               "within_b", correction = "bonferroni", one_family = TRUE),
          list("all_cells_control", "Every cell against cell (0, 0), Šídák.", "all_cells",
               type = "control", control = 0L)))

rm_case("series_missing", "3 series repeated; 2 categories of 6 with 3 incomplete subjects and one empty row; listwise leaves 4 + 4.",
        knock_out(simulate_rm(rbind(c(5, 6), c(6, 8), c(7, 9.5)), "a", c(6L, 6L)),
                  list(c(1, 1, 2), c(3, 1, 5), c(2, 2, 1), c(1, 2, 6), c(2, 2, 6), c(3, 2, 6))),
        "a",
        comparisons = list(
          list("tukey", "Series within each category after dropping subjects, Tukey.", "within_b"),
          list("sidak_between", "Categories within each series, Šídák.", "within_a", correction = "sidak")))

rm_case("series_two_levels", "2 series repeated (epsilon 1); 3 categories of 5.",
        simulate_rm(rbind(c(1, 2, 3), c(1.5, 3, 5)), "a", 5L), "a")

rm_case("series_n_two", "3 series repeated; 2 subjects in each of 2 categories (df 2 and 4).",
        list(list(c(4.1, 5.0), c(6.2, 7.1)), list(c(5.3, 5.9), c(7.0, 8.4)), list(c(6.0, 7.2), c(7.7, 9.3))),
        "a",
        comparisons = list(list("tukey", "Series within each category, Tukey on 4 df.", "within_b")))

rm_case("series_sphericity", "4 series with very unequal variances of the differences: small epsilon.",
        local({
          cells <- simulate_rm(matrix(10, 4, 2), "a", 8L, sd = 0.3, sd_subject = 1)
          for (j in 1:2) cells[[4]][[j]] <- cells[[4]][[j]] + rnorm(8, 1, 4)
          cells
        }), "a",
        comparisons = list(
          list("tukey", "Series within each category with small epsilon: pooled error (sphericity assumed).", "within_b"),
          list("dunnett", "Each series against the first, pooled error.", "within_b", type = "control", control = 0L)))

# --- Cases: categories repeated (each series its own subjects) ----------------------

rm_case("categories_basic", "4 time points as categories, repeated; 2 series (groups) of 5 subjects.",
        simulate_rm(t(time_means), "b", 5L), "b",
        comparisons = list(
          list("tukey_between", "Series compared within each category (between subjects), Tukey.", "within_b"),
          list("within_tukey", "Categories within each series (within subjects), Tukey.", "within_a"),
          list("within_dunnett", "Each category against the first within each series, Dunnett.", "within_a",
               type = "control", control = 0L),
          list("sidak_one_family", "Series within each category, Šídák over one family of 4.", "within_b",
               correction = "sidak", one_family = TRUE),
          list("all_cells", "All 8 cells, Šídák.", "all_cells")))

rm_case("categories_unbalanced", "3 categories repeated; 3 series of 3, 6 and 4 subjects.",
        simulate_rm(rbind(c(2, 3, 4), c(2.5, 3, 6), c(3, 5, 5)), "b", c(3L, 6L, 4L)), "b",
        comparisons = list(
          list("between_dunnett", "Each series against the first within each category, Dunnett (unequal n).",
               "within_b", type = "control", control = 0L),
          list("within_bonferroni", "Categories within each series, Bonferroni.", "within_a",
               correction = "bonferroni")))

rm_case("categories_missing", "3 categories repeated; 2 series of 6 with 2 incomplete subjects.",
        knock_out(simulate_rm(rbind(c(2, 3, 4), c(2.5, 4, 6)), "b", 6L),
                  list(c(1, 2, 3), c(2, 3, 1))), "b",
        comparisons = list(list("tukey_between", "Series within each category, Tukey.", "within_b")))

# --- Cases: both factors repeated ---------------------------------------------------

rm_case("both_basic", "2 x 3 design, both repeated on 6 subjects.",
        simulate_rm(rbind(c(10, 11, 12), c(10, 12.5, 14)), "both", 6L), "both",
        comparisons = list(
          list("within_b_tukey", "Series within each category, Tukey (k = 2).", "within_b"),
          list("within_a_tukey", "Categories within each series, Tukey.", "within_a"),
          list("within_a_dunnett", "Each category against the first within each series, Dunnett.", "within_a",
               type = "control", control = 0L),
          list("within_b_sidak_one_family", "Series within each category, Šídák over one family.", "within_b",
               correction = "sidak", one_family = TRUE),
          list("all_cells", "All 6 cells, Šídák (three error terms).", "all_cells"),
          list("all_cells_bonferroni", "All 6 cells, Bonferroni.", "all_cells", correction = "bonferroni")))

rm_case("both_three_by_three", "3 x 3 design, both repeated on 7 subjects.",
        simulate_rm(outer(c(0, 1, 1.5), c(5, 5.5, 7), "+"), "both", 7L), "both",
        comparisons = list(
          list("within_b_tukey", "Series within each category, Tukey.", "within_b"),
          list("within_b_dunnett", "Each series against the last within each category, Dunnett.", "within_b",
               type = "control", control = 2L),
          list("all_cells_control", "Every cell against cell (0, 0), Bonferroni.", "all_cells",
               type = "control", control = 0L, correction = "bonferroni")))

rm_case("both_missing", "2 x 2 design, both repeated; 9 rows with 2 incomplete subjects.",
        knock_out(simulate_rm(rbind(c(3, 4), c(3.5, 6)), "both", 9L), list(c(1, 2, 4), c(2, 1, 8))),
        "both",
        comparisons = list(list("all_cells", "All 4 cells after dropping subjects, Šídák.", "all_cells")))

rm_case("both_n_two", "2 x 2 design, both repeated on 2 subjects (every error on 1 df).",
        list(list(c(1.0, 2.1), c(2.2, 3.0)), list(c(1.9, 2.6), c(4.1, 4.4))), "both",
        comparisons = list(list("within_b_tukey", "Series within each category, Tukey on 1 df.", "within_b")))

# --- Edge cases ---------------------------------------------------------------------

rm_case("ties", "Series repeated, integer scores with many ties; 2 categories of 5.",
        list(list(c(3, 3, 4, 4, 5), c(2, 3, 3, 4, 4)),
             list(c(4, 4, 4, 5, 6), c(3, 3, 4, 4, 5)),
             list(c(5, 4, 6, 6, 6), c(3, 4, 4, 4, 5))), "a",
        comparisons = list(list("tukey", "Series within each category, Tukey.", "within_b")))

rm_case("no_effect", "Both repeated; every cell mean is equal (subjects are rotations of 1 to 4): effects 0, P = 1.",
        list(list(c(1, 2, 3, 4), c(2, 3, 4, 1)), list(c(3, 4, 1, 2), c(4, 1, 2, 3))), "both",
        comparisons = list(list("tukey", "Series within each category: differences 0, P = 1.", "within_b")))

rm_case("no_effect_mixed", "Series repeated; the 3 series have equal means in each of 2 categories (subjects are rotations): series and interaction 0, P = 1; equal subject means leave the category test undefined.",
        list(list(c(1, 2, 3), c(2, 4, 6)), list(c(2, 3, 1), c(4, 6, 2)), list(c(3, 1, 2), c(6, 2, 4))), "a",
        comparisons = list(list("dunnett", "Each series against the first within each category: P = 1.",
                                "within_b", type = "control", control = 0L)))

rm_case("additive", "Exactly additive data (subject + cell effects): no error variation, F and P are NaN.",
        lapply(1:2, function(i) lapply(1:3, function(j) c(1, 4, 2, 7) + i + 2 * j)), "both",
        comparisons = list(list("tukey", "No error variation: t, P and CIs are NaN.", "within_b")))

rm_case("constant_between", "Series repeated; every subject has the same mean in its category: Subjects SS 0.",
        list(list(c(1, 2, 3), c(5, 6, 7)), list(c(3, 2, 1), c(7, 6, 5))), "a",
        comparisons = list(list("sidak_between", "Categories within each series: defined, the pooled variance is then (w - 1) MS_E / w.", "within_a",
                                correction = "sidak"),
                            list("tukey", "Series within each category: still defined.", "within_b")))

rm_case("large_offset", "Small spread on a large offset (1e6), series repeated.",
        lapply(simulate_rm(rbind(c(0, 0.3), c(0.2, 0.4), c(0.1, 0.5)), "a", 5L, sd = 0.05, sd_subject = 0.1),
               function(row) lapply(row, function(v) 1e6 + v)), "a",
        comparisons = list(list("tukey", "Series within each category, Tukey.", "within_b")))

rm_case("tiny_p", "Large effects on 10 subjects, both repeated: very small P values.",
        simulate_rm(rbind(c(0, 4, 1), c(3, 9, 1.2)), "both", 10L, sd = 0.3), "both",
        comparisons = list(list("sidak_one_family", "Series within each category, Šídák over one family.",
                                "within_b", correction = "sidak", one_family = TRUE)))
