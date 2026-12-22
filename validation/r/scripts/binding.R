# Binding curves: one-site and two-site saturation binding, and one-site competitive
# binding with the Ki, with each parameter's SE and 95% CI, R², Sy.x and the 95%
# confidence band.
#
# Curvis: curvis.analysis.fit.binding (to be written once this script is reviewed).
# Equations and definitions: docs/models.md.
#
# One site (specific binding), X the free ligand concentration, Y the specific binding:
#
#   Y = Bmax * X / (Kd + X)
#
# Two sites, reported with Kd1 <= Kd2 (site 1 has the higher affinity; the sites are
# swapped when all four parameters are free):
#
#   Y = Bmax1 * X / (Kd1 + X) + Bmax2 * X / (Kd2 + X)
#
# Neither equation has a term for nonspecific binding: Y is what is left after it has been
# subtracted. Every parameter is unbounded, as for Michaelis-Menten.
#
# Competition for one site, on X' = log10(concentration of the unlabelled competitor):
#
#   Y = Bottom + (Top - Bottom) / (1 + 10^(X' - LogIC50))
#
# which is the 4PL with a Hill slope of -1. Derived: IC50 = 10^LogIC50 and, when the
# concentration L of the radioligand and its Kd are given, Ki by Cheng and Prusoff (1973),
#
#   Ki = IC50 / (1 + L / Kd),
#
# in the units of X (L and Kd share a unit of their own). Both are monotone functions of
# LogIC50 alone, so their CIs are the same functions of its CI; L and Kd are taken as known
# exactly. Inputs `radioligand` and `kd` are NaN when they are not given. There is a Ki only with
# both given, L >= 0 and Kd > 0.
#
# Fit, SE, CI, band and the no-fit rules: validation/r/R/nonlinear.R.
#
# Cross-checks, to 1e-6 of max(|value|, SE): one site with stats::nls and SSmicmen; two
# sites and competition with stats::nls(algorithm = "plinear"), another algorithm (one site too,
# where rounding stops nls);
# competition also as the 4PL of R/models.R with its slope fixed at -1. Each equation is
# checked against its text in docs/models.md, with its derivatives.

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "models.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "model_cases.R"), local = TRUE)

# --- One site --------------------------------------------------------------------------

one_site <- list(
  name = "one_site_binding",
  params = c("bmax", "kd"),
  log_x = FALSE,
  f = function(p, x) p[["bmax"]] * x / (p[["kd"]] + x),
  grad = function(p, x) {
    d <- p[["kd"]] + x
    cbind(bmax = x / d, kd = -p[["bmax"]] * x / d^2)
  },
  canonical = function(p, free) p,
  derived = list()
)
check_equation(one_site, "Y = Bmax*X/(Kd + X)", c(Bmax = "bmax", Kd = "kd"),
               c(bmax = 800, kd = 1.5), c(0, 0.2, 1, 4, 30))

ssmicmen <- function(x, y, fixed) {
  # nls cannot stop at an exact fit (df = 0).
  if (length(fixed) || length(y) == 2L) return(NULL)
  d <- data.frame(x = x, y = y)
  start <- c(Vm = max(y), K = median(x))
  cf <- tryCatch(tight_nls(y ~ SSmicmen(x, Vm, K), d, start), could_not_run = function(e) NULL)
  if (!is.null(cf)) return(c(bmax = cf[["Vm"]], kd = cf[["K"]]))
  # Rounding can keep nls from its tolerance: then plinear, on ln(Kd).
  r <- log(range(x[x > 0]))
  plinear_fit(x, y, function(q, x) cbind(x / (exp(q[1]) + x)), around(mean(r), 0.25 * diff(r)),
              function(q, b) c(bmax = b[1], kd = exp(q[1])))
}
run_one <- function(case, description, x, y, truth, at = c(0, 0.5, 1, 3, 10) * truth[["kd"]], ...) {
  seed_case(paste0("one_site_binding/", case, "/starts"))
  nl_fixture(one_site, case, description, x, y, at = at, truth = truth,
             relative = c("bmax", "kd"), crosscheck = ssmicmen, ...)
}

l9 <- c(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32)               # nM
b1 <- c(bmax = 800, kd = 1.5)                             # fmol/mg, nM
sim1 <- function(...) simulate_case(one_site, ...)
run_one("clean", "9 ligand concentrations, 2 replicates, noise 1% of Bmax.", l9,
        sim1("clean", l9, b1, 8, 2), b1)
noisy_cases(one_site, list(
  list(p = b1, sd = 0.05, reps = 3, x = l9),
  list(p = b1, sd = 0.10, reps = 2, x = l9),
  list(p = b1, sd = 0.20, reps = 3, x = l9),
  list(p = c(bmax = 1.8, kd = 2.5e-10), sd = 0.06, reps = 2, x = 1e-10 * c(0.2, 0.5, 1, 2, 5, 10, 20, 50)),
  list(p = c(bmax = 25000, kd = 40), sd = 0.08, reps = 2, x = c(2, 5, 10, 20, 50, 100, 200)),
  list(p = b1, sd = 0.10, reps = 1, x = c(0.2, 0.5, 1, 2, 5, 10)),
  list(p = c(bmax = 120, kd = 12), sd = 0.05, reps = 3, x = c(1, 2, 4, 8, 16, 24)),
  list(p = b1, sd = 0.12, reps = 4, x = c(0, l9)),
  list(p = c(bmax = 0.6, kd = 0.03), sd = 0.10, reps = 2, x = l9 / 50),
  list(p = b1, sd = 0.15, reps = 2, x = l9)
), function(p) p[["bmax"]], "Bmax", run_one)
y1 <- sim1("base", l9, b1, 60, 2)
run_one("x_range", "The base data fitted on 0.25 <= X <= 16 only.", l9, y1, b1, x_min = 0.25, x_max = 16)
m <- with_missing(l9, y1, 8)
run_one("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, b1)
run_one("ties", "Binding rounded to multiples of 100: many tied values.", l9,
        lapply(y1, function(v) round(v / 100) * 100), b1)
run_one("fixed_kd", "Kd fixed at 1.5: only Bmax is fitted.", l9, y1, b1, fixed = c(kd = 1.5))
run_one("n_small", "Three concentrations, one replicate: df = 1.", c(0.5, 2, 16),
        list(one_site$f(b1, c(0.5, 2, 16)) + c(10, -15, 8)), b1)
run_one("n_two", "Two points: an exact fit, df = 0, no SE.", c(0.5, 8), list(c(200, 700)), b1)
run_one("n_one", "One point: fewer than the parameters, no fit.", 2, list(400), b1, expect_fit = FALSE)
run_one("constant", "Every value is 42: no fit by the rule for equal Y values (Kd = 0 would fit them exactly).", l9,
        list(rep(42, 9), rep(42, 9)), c(bmax = 42, kd = 1), expect_fit = FALSE)
run_one("constant_fixed_kd", "Every value is 42 and Kd is fixed at 1.5: Bmax is fitted; R² is not defined (TSS = 0).",
        l9, list(rep(42, 9), rep(42, 9)), b1, fixed = c(kd = 1.5))
run_one("no_converge", "An exact straight line through 0 (nonspecific binding only): no minimum (Kd -> Inf).",
        l9, list(20 * l9), c(bmax = 2000, kd = 100), expect_fit = FALSE)
finish_model(one_site, 15L)

# --- Two sites -------------------------------------------------------------------------

two_site <- list(
  name = "two_site_binding",
  params = c("bmax_1", "kd_1", "bmax_2", "kd_2"),
  log_x = FALSE,
  f = function(p, x) p[["bmax_1"]] * x / (p[["kd_1"]] + x) + p[["bmax_2"]] * x / (p[["kd_2"]] + x),
  grad = function(p, x) {
    d1 <- p[["kd_1"]] + x
    d2 <- p[["kd_2"]] + x
    cbind(bmax_1 = x / d1, kd_1 = -p[["bmax_1"]] * x / d1^2,
          bmax_2 = x / d2, kd_2 = -p[["bmax_2"]] * x / d2^2)
  },
  canonical = function(p, free) {
    if (all(two_site$params %in% free) && p[["kd_1"]] > p[["kd_2"]]) {
      p[] <- p[c("bmax_2", "kd_2", "bmax_1", "kd_1")]
    }
    p
  },
  derived = list()
)
check_equation(two_site, "Y = Bmax_1*X/(Kd_1 + X) + Bmax_2*X/(Kd_2 + X)",
               c(Bmax_1 = "bmax_1", Kd_1 = "kd_1", Bmax_2 = "bmax_2", Kd_2 = "kd_2"),
               c(bmax_1 = 300, kd_1 = 0.5, bmax_2 = 900, kd_2 = 40), c(0, 0.1, 1, 10, 200))

two_site_plinear <- function(x, y, fixed) {
  if (length(fixed)) return(NULL)
  r <- log(range(x[x > 0]))
  starts <- around(r[1] + c(0.3, 0.7) * diff(r), c(0.15, 0.15) * diff(r))
  plinear_fit(x, y, function(q, x) cbind(x / (exp(q[1]) + x), x / (exp(q[2]) + x)),
              starts, function(q, b) {
    o <- order(q)
    c(bmax_1 = b[o[1]], kd_1 = exp(q[o[1]]), bmax_2 = b[o[2]], kd_2 = exp(q[o[2]]))
  })
}
run_two <- function(case, description, x, y, truth, at = NULL, ...) {
  seed_case(paste0("two_site_binding/", case, "/starts"))
  if (is.null(at)) at <- c(0, truth[["kd_1"]], 3 * truth[["kd_1"]], truth[["kd_2"]], 5 * truth[["kd_2"]])
  nl_fixture(two_site, case, description, x, y, at = at, truth = truth,
             relative = two_site$params, crosscheck = two_site_plinear, ...)
}
l14 <- c(0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 400, 800)   # nM
b2 <- c(bmax_1 = 300, kd_1 = 0.5, bmax_2 = 900, kd_2 = 50)
total <- function(p) p[["bmax_1"]] + p[["bmax_2"]]
sim2 <- function(...) simulate_case(two_site, ...)
run_two("clean", "14 ligand concentrations, 2 replicates, noise 0.5% of the total Bmax.", l14,
        sim2("clean", l14, b2, 6, 2), b2)
p2 <- function(...) { p <- b2; v <- c(...); p[names(v)] <- v; p }
noisy_cases(two_site, list(
  list(p = b2, sd = 0.02, reps = 3, x = l14),
  list(p = b2, sd = 0.03, reps = 3, x = l14),
  list(p = b2, sd = 0.05, reps = 3, x = l14),
  list(p = p2(bmax_1 = 700, bmax_2 = 500), sd = 0.03, reps = 2, x = l14),
  list(p = p2(kd_2 = 20), sd = 0.03, reps = 3, x = l14),
  list(p = c(bmax_1 = 0.4, kd_1 = 2e-10, bmax_2 = 1.1, kd_2 = 3e-8), sd = 0.02, reps = 3, x = 4e-10 * l14),
  list(p = p2(kd_1 = 0.2, kd_2 = 100), sd = 0.04, reps = 2, x = l14),
  list(p = p2(bmax_1 = 600, bmax_2 = 600), sd = 0.05, reps = 4, x = c(0, l14)),
  list(p = c(bmax_1 = 2e4, kd_1 = 5, bmax_2 = 5e4, kd_2 = 400), sd = 0.03, reps = 2, x = 8 * l14),
  list(p = b2, sd = 0.03, reps = 1, x = l14)
), total, "the total Bmax", run_two)
y2 <- sim2("base", l14, b2, 25, 3)
run_two("x_range", "The base data fitted on 0.1 <= X <= 400 only.", l14, y2, b2, x_min = 0.1, x_max = 400)
m <- with_missing(l14, y2, 9)
run_two("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, b2)
run_two("ties", "Binding rounded to multiples of 50: many tied values.", l14,
        lapply(y2, function(v) round(v / 50) * 50), b2)
run_two("fixed_kd_1", "Kd 1 fixed at 0.5: 3 free parameters.", l14, y2, b2, fixed = c(kd_1 = 0.5))
run_two("swapped", "The base data started from the low-affinity site first: reported with Kd 1 below Kd 2.",
        l14, y2, p2(bmax_1 = 900, kd_1 = 50, bmax_2 = 300, kd_2 = 0.5), at = c(0, 1, 10, 100))
i5 <- c(2, 5, 7, 10, 13)
run_two("n_small", "Five concentrations, one replicate: df = 1.", l14[i5],
        list(two_site$f(b2, l14[i5]) + c(2, -4, 5, -6, 3)), b2)
run_two("n_two", "Two points: fewer than the parameters, no fit.", c(1, 100), list(c(200, 900)), b2,
        expect_fit = FALSE)
run_two("constant", "Every value is 42: no Kd is determined.", l14, list(rep(42, 14), rep(42, 14)), b2,
        expect_fit = FALSE)
run_two("no_converge", "Exact one-site data: the second site is not determined.", l14,
        list(one_site$f(c(bmax = 1000, kd = 5), l14)), b2, expect_fit = FALSE)
finish_model(two_site, 14L)

# --- Competition for one site -----------------------------------------------------------

competitive <- function(radioligand = NaN, kd = NaN) {
  derived <- list(list(name = "ic50", from = "log_ic50", map = function(l) 10^l))
  if (is.finite(radioligand) && is.finite(kd) && radioligand >= 0 && kd > 0) {
    derived <- c(derived, list(list(name = "ki", from = "log_ic50",
                                    map = function(l) 10^l / (1 + radioligand / kd))))
  }
  list(
    name = "competitive_binding",
    params = c("bottom", "top", "log_ic50"),
    log_x = TRUE,
    f = function(p, xl) {
      p[["bottom"]] + (p[["top"]] - p[["bottom"]]) * logistic_g(xl - p[["log_ic50"]])
    },
    grad = function(p, xl) {
      g <- logistic_g(xl - p[["log_ic50"]])
      cbind(bottom = 1 - g, top = g, log_ic50 = -(p[["top"]] - p[["bottom"]]) * logistic_dg(g))
    },
    canonical = function(p, free) p,
    derived = derived
  )
}
check_equation(competitive(), "Y = Bottom + (Top - Bottom)/(1 + 10^(X - LogIC50))",
               c(Bottom = "bottom", Top = "top", LogIC50 = "log_ic50"),
               c(bottom = 150, top = 2400, log_ic50 = -7.3), c(-11, -8, -7.3, -7, -4))

competitive_check <- function(x, y, fixed) {
  # The 4PL with its slope fixed at -1 (its canonical form needs the slope free).
  start <- c(bottom = min(y), top = max(y), log_ec50 = median(x[is.finite(x)]), hill_slope = -1)
  held <- c(setNames(fixed, sub("log_ic50", "log_ec50", names(fixed))), hill_slope = -1)
  start[names(held)] <- held
  f4 <- nl_fit(four_pl, x, y, perturbed_starts(start, c(log_ec50 = 1), count = 8L), held)
  if (!f4$ok) could_not_run("no 4PL fit")
  as_4pl <- setNames(f4$p[c("bottom", "top", "log_ec50")], c("bottom", "top", "log_ic50"))
  as_4pl <- as_4pl[setdiff(names(as_4pl), names(fixed))]
  if (length(fixed)) return(as_4pl)
  other <- plinear_fit(x, y, function(q, x) {
    g <- 1 / (1 + 10^(x - q[1]))
    cbind(1 - g, g)
  }, around(median(x[is.finite(x)]), 1), function(q, b) c(bottom = b[1], top = b[2], log_ic50 = q[1]))
  # On the scale of the span and of 1 log10 unit: Bottom can be near 0.
  for (nm in names(as_4pl)) {
    if (!near(other[[nm]], as_4pl[[nm]], tolerance = 1e-6,
              scale = if (nm == "log_ic50") 1 else diff(range(y)))) {
      stop("plinear and the 4PL disagree on ", nm, ": ", signif(other[[nm]], 10), ", ",
           signif(as_4pl[[nm]], 10))
    }
  }
  as_4pl
}
run_comp <- function(case, description, x, y, truth, at = 10^seq(-10, -4, by = 1),
                     radioligand = NaN, kd = NaN, ...) {
  seed_case(paste0("competitive_binding/", case, "/starts"))
  span <- abs(truth[["top"]] - truth[["bottom"]])
  nl_fixture(competitive(radioligand, kd), case, description, x, y, at = at, truth = truth,
             scale = c(bottom = 0.05 * span, top = 0.05 * span, log_ic50 = 0.5),
             crosscheck = competitive_check,
             extra_inputs = list(radioligand = scalar(radioligand), kd = scalar(kd)), ...)
}
conc <- 10^seq(-10, -4, by = 0.5)                         # competitor, M
bc <- c(bottom = 150, top = 2400, log_ic50 = -7.3)        # cpm
simc <- function(...) simulate_case(competitive(), ...)
# The noisy cases differ in the radioligand too (nM): L / Kd from 0.1 to 10.
hot <- list(c(1, 1), c(0.5, 2), c(2, 0.4), c(3, 1), c(0.2, 2), c(5, 0.5), c(1, 0.8), c(2, 2), c(0.1, 0.05), c(1.5, 3))
.noisy_at <- new.env()
.noisy_at$i <- 0L
run_comp("clean", "13 concentrations, 3 replicates, noise 1% of the span; radioligand 1 nM, Kd 2 nM.",
         conc, simc("clean", conc, bc, 22, 3), bc, radioligand = 1, kd = 2)
pc <- function(...) { p <- bc; v <- c(...); p[names(v)] <- v; p }
noisy_cases(competitive(), list(
  list(p = bc, sd = 0.05, reps = 3, x = conc),
  list(p = bc, sd = 0.10, reps = 2, x = conc),
  list(p = bc, sd = 0.20, reps = 3, x = conc),
  list(p = pc(log_ic50 = -8.4), sd = 0.06, reps = 2, x = conc),
  list(p = pc(log_ic50 = -5.6), sd = 0.05, reps = 3, x = conc),
  list(p = c(bottom = 2, top = 100, log_ic50 = -6.8), sd = 0.08, reps = 2, x = 10^seq(-9, -4, by = 1)),
  list(p = bc, sd = 0.10, reps = 1, x = conc),
  list(p = c(bottom = 0.1, top = 0.9, log_ic50 = -7), sd = 0.07, reps = 4, x = conc),
  list(p = c(bottom = 500, top = 42000, log_ic50 = -7.7), sd = 0.05, reps = 2, x = 10^seq(-10, -5, by = 0.25)),
  list(p = pc(bottom = 900), sd = 0.12, reps = 3, x = conc)
), function(p) p[["top"]] - p[["bottom"]], "the span", function(...) {
  .noisy_at$i <- .noisy_at$i + 1L
  h <- hot[[.noisy_at$i]]
  run_comp(..., radioligand = h[1], kd = h[2])
})
yc <- simc("base", conc, bc, 120, 3)
run_comp("no_ki", "Radioligand and Kd not given: the IC50, no Ki.", conc, yc, bc)
run_comp("no_radioligand", "Radioligand concentration 0: Ki equals the IC50.", conc, yc, bc,
         radioligand = 0, kd = 2)
run_comp("only_radioligand", "Radioligand concentration given, its Kd not: the IC50, no Ki.", conc, yc, bc,
         radioligand = 1)
run_comp("only_kd", "Kd given, the radioligand concentration not: the IC50, no Ki.", conc, yc, bc, kd = 2)
run_comp("kd_zero", "Kd 0 is not a dissociation constant: the IC50, no Ki.", conc, yc, bc,
         radioligand = 1, kd = 0)
run_comp("kd_negative", "A negative Kd: the IC50, no Ki.", conc, yc, bc, radioligand = 1, kd = -2)
run_comp("radioligand_negative", "A negative radioligand concentration: the IC50, no Ki.", conc, yc, bc,
         radioligand = -1, kd = 2)
run_comp("log_x", "The base data with X entered as log10(concentration).", log10(conc), yc, bc,
         at = seq(-10, -4, by = 1), x_is_log = TRUE, radioligand = 1, kd = 2)
conc0 <- c(0, conc)
run_comp("zero_control", "A control without competitor (0) in front of the 13 concentrations.", conc0,
         simc("zero_control", conc0, bc, 100, 2), bc, at = c(0, 1e-9, 1e-7, 1e-5), radioligand = 1, kd = 2)
run_comp("rising", "A response that rises with the competitor: Top (no competitor) below Bottom.", conc,
         simc("rising", conc, pc(bottom = 2400, top = 150), 100, 2), pc(bottom = 2400, top = 150),
         radioligand = 1, kd = 2)
run_comp("x_range", "The base data fitted on 10^-9.75 <= X <= 10^-4.25 only.", conc, yc, bc,
         x_min = 10^-9.75, x_max = 10^-4.25, radioligand = 1, kd = 2)
m <- with_missing(conc, yc, 7)
run_comp("missing", "Missing X and Y values: unbalanced replicates per row.", m$x, m$y, bc,
         radioligand = 1, kd = 2)
run_comp("ties", "Counts rounded to multiples of 250: many tied values.", conc,
         lapply(yc, function(v) round(v / 250) * 250), bc, radioligand = 1, kd = 2)
run_comp("fixed_plateaus", "Bottom fixed at 150 and Top at 2400: only LogIC50 is fitted.", conc, yc, bc,
         fixed = c(bottom = 150, top = 2400), radioligand = 1, kd = 2)
run_comp("fixed_log_ic50", "LogIC50 fixed at -7.3: no IC50 and no Ki are reported.", conc, yc, bc,
         fixed = c(log_ic50 = -7.3), radioligand = 1, kd = 2)
i4 <- c(1, 5, 7, 12)
run_comp("n_small", "Four concentrations, one replicate: df = 1.", conc[i4],
         list(competitive()$f(bc, log10(conc[i4])) + c(20, -35, 30, -15)), bc, radioligand = 1, kd = 2)
run_comp("n_two", "Two points: fewer than the parameters, no fit.", conc[c(4, 9)], list(c(2200, 400)), bc,
         expect_fit = FALSE, radioligand = 1, kd = 2)
run_comp("constant", "Every count is 42: the IC50 is not determined.", conc, list(rep(42, 13), rep(42, 13)),
         bc, expect_fit = FALSE, radioligand = 1, kd = 2)
run_comp("no_converge", "An exact exponential rise in log(concentration), the left end of a curve without its top: no minimum (LogIC50 -> Inf).",
         conc, list(100 + 10^(log10(conc) + 5)), c(bottom = 1e4, top = 100, log_ic50 = -2),
         expect_fit = FALSE, radioligand = 1, kd = 2)
finish_model(competitive(), 27L)
