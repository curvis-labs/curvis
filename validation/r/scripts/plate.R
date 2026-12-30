# Plate layouts (step 11.4): from the readings of a plate to a table, less the mean blank,
# and from the interpolated concentrations in the wells to those in the original samples.
#
# Curvis: curvis.data.plate and curvis.analysis.fit (to be written once this script is
# reviewed).
#
# Run it with validation/r/generate_all.R, which loads the helpers it uses (R/fixture.R).
#
# Definitions (plan approved by the project owner, Dec 30, 2026):
#
# plate - a plate with standards, and the unknowns read from its curve:
# - Wells are numbered down the columns: A1, B1, ..., H1, A2, ... (from 0 in the fixture).
# - Mean blank: the mean of the readings of the blanks that have a reading and are not left
#   out. With subtraction on, it is taken off every other reading. Nothing else changes, and
#   the raw readings are kept. When no blank can be used, every value of the table is empty
#   (NaN): readings are never passed on unsubtracted.
# - Rows of the table: one for every different combination of role, name, concentration and
#   dilution factor. Standards come first, then the samples and controls together, in the
#   order of their first well. The wells of a row are its replicates, in the order of the
#   wells. A dilution factor on a standard means nothing: it is ignored.
#   A well without a reading keeps its place as an empty value; a well that is left out keeps
#   its value, but takes no part in the fit, the means and the counts.
# - Not in the table: blanks, empty wells, a standard without a concentration, and a sample or
#   control without a name. A plate with none of the wells above gives a table without rows.
# - The curve is fitted to the standards (their concentration is X, a 0 included); samples and
#   controls are the unknowns, also when they have a concentration of their own (such as the
#   nominal one of a QC control): it tells rows apart, but it is never an X. Fit, interpolated X, its 95% CI and the status codes are
#   those of scripts/interpolation.R, unchanged.
#
# dilution - the same correction for a table that was typed:
# - The interpolated X is the concentration in the well. In the original sample it is that
#   times the dilution factor (10 means 1 part of sample in 10 parts in total). The limits of
#   the 95% CI are multiplied by the same factor: it counts as known exactly.
# - X typed as log10(concentration) (4PL and 5PL): log10(factor) is added instead.
# - A factor that is empty, 0, negative or infinite gives no value for the sample. The
#   concentration in the well stays.
# - A factor below 1 is allowed (a sample that was concentrated).
# - Whether an unknown lies outside the standards is decided in the well, before the factor.
# - An X or a limit that is not given stays not given. When the curve has the unknown's Y at
#   several X values, each of them is multiplied.
#
# What the interval leaves out: the uncertainty of the mean blank and of the dilution. For a
# curve with a free bottom or intercept, fitted without weighting, the blank does not matter:
# subtracting any constant moves the bottom by it and leaves X and its interval as they
# are. The script checks this. With weighting by Y the blank does change them, because the
# weights are those of the subtracted readings.
#
# Checks, besides those in R/interpolation.R (the inverted equation, polyroot, Fieller):
# - The table of a plate against base R's aggregate() on the wells; its mean blank against the
#   sum of the blanks over their number; its replicates are in the order of the wells.
# - The dilution: with the standards' concentrations multiplied by the factor, the same fit
#   gives the concentration in the sample directly, limits included.
# - The blank: X and its limits with and without subtraction, as above.
# The script stops when fewer of these checks ran than it is written for.

source(file.path(r_project_dir(), "R", "nonlinear.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "equations.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "global_fit.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "weighted_fit.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "models.R"), local = TRUE)
source(file.path(r_project_dir(), "R", "interpolation.R"), local = TRUE)

.pcheck <- new.env()
for (nm in c("table", "dilution", "blank")) .pcheck[[nm]] <- 0L

# --- Unknowns and dilution ------------------------------------------------------------

# The unknowns of one series read from its curve. `x`: NaN for the unknowns. `reps`: the
# replicate columns. `how`: the model and the options of the fit.
read_unknowns <- function(x, reps, how) {
  if (length(x) == 0L) return(list())
  model <- how$model
  pts <- drop_unweighted(weighted_points(model, x, list(reps), NULL, how$means, how$x_is_log),
                         how$weighting)$pts
  truth <- matrix(how$truth[model$params], nrow = 1, dimnames = list(NULL, model$params))
  seed_case(paste0("plate/", how$case, "/starts"))
  f <- weighted_fit(model, pts, how$weighting, character(), numeric(),
                    global_starts(truth, how$scale, character()))
  if (isTRUE(f$ok) != how$expect_fit) stop(how$case, ": fit_ok is ", isTRUE(f$ok), " ", f$reason)
  n_row <- rowSums(!is.na(matrix(unlist(reps), ncol = length(reps))))
  row_n <- if (how$means) 1 / mean(1 / n_row[pts[[1]]$row]) else 1
  xs <- pts[[1]]$x[is.finite(pts[[1]]$x)]
  lapply(unknown_rows(x, reps), function(u) {
    r <- if (f$ok) {
      interpolate(model, series_curve(model, f, 1), u, range(xs), how$weighting, row_n,
                  how$extrapolate, how$x_is_log)
    } else {
      list(status = STATUS[["no_fit"]], x = NaN, lower = NaN, upper = NaN, solutions = double())
    }
    c(list(row = u$row, n = u$n, y = u$y), r)
  })
}

# X values in the well -> in the original sample.
in_sample <- function(v, factor, x_is_log) {
  if (is.na(factor) || factor <= 0 || is.infinite(factor)) return(rep(NaN, length(v)))
  if (x_is_log) v + log10(factor) else v * factor
}

# The outputs of the unknowns, with the factor of each row of the table.
unknown_outputs <- function(x, reps, dilution, how) {
  r <- read_unknowns(x, reps, how)
  pick <- function(nm) vapply(r, function(v) as.double(v[[nm]]), double(1))
  factor <- dilution[pick("row")]
  corrected <- function(nm) {
    v <- pick(nm)
    as.double(unlist(lapply(seq_along(v), function(i) in_sample(v[i], factor[i], how$x_is_log))))
  }
  out <- list(
    unknown_row = pick("row") - 1, n = pick("n"), y = pick("y"), status = pick("status"),
    x = pick("x"), x_ci_lower = pick("lower"), x_ci_upper = pick("upper"),
    sample_x = corrected("x"), sample_ci_lower = corrected("lower"), sample_ci_upper = corrected("upper"),
    n_solutions = as.double(vapply(r, function(v) length(v$solutions), integer(1))),
    solutions = as.double(unlist(lapply(r, `[[`, "solutions"))),
    sample_solutions = as.double(unlist(lapply(seq_along(r), function(i) {
      in_sample(r[[i]]$solutions, factor[i], how$x_is_log)
    }))))
  check_dilution(x, reps, factor, how, out)
  out
}
UNKNOWN_KINDS <- c(
  unknown_row = "exact", n = "exact", y = "statistic", status = "exact", x = "parameter",
  x_ci_lower = "ci", x_ci_upper = "ci", sample_x = "parameter", sample_ci_lower = "ci",
  sample_ci_upper = "ci", n_solutions = "exact", solutions = "parameter",
  sample_solutions = "parameter")

# The standards' concentrations times the factor, fitted again: X is then the concentration
# in the sample. Weights by X would change with the units, so those are not checked.
check_dilution <- function(x, reps, factor, how, out) {
  if (!how$expect_fit || length(factor) == 0L) return(invisible())
  usable <- unique(factor[is.finite(factor) & factor > 0 & factor != 1])
  for (d in usable) {
    scaled <- how
    if (how$model$log_x) {
      scaled$truth[["log_ec50"]] <- how$truth[["log_ec50"]] + log10(d)
    } else {
      power <- seq_along(how$truth) - 1                      # b0, b1, b2
      scaled$truth <- how$truth / d^power
      scaled$scale <- how$scale / d^power
    }
    r <- read_unknowns(if (how$x_is_log) x + log10(d) else x * d, reps, scaled)
    for (i in which(factor == d)) {
      stopifnot(
        r[[i]]$status == out$status[i],
        near(r[[i]]$x, out$sample_x[i], 1e-7),
        near(r[[i]]$lower, out$sample_ci_lower[i], 1e-6),
        near(r[[i]]$upper, out$sample_ci_upper[i], 1e-6))
      .pcheck$dilution <- .pcheck$dilution + 1L
    }
  }
}

options_of <- function(case, model, truth, scale, weighting = "none", means = FALSE,
                       extrapolate = FALSE, x_is_log = FALSE, expect_fit = TRUE) {
  list(case = case, model = model, truth = truth, scale = scale, weighting = weighting,
       means = means, extrapolate = extrapolate, x_is_log = x_is_log, expect_fit = expect_fit)
}
option_inputs <- function(how) {
  list(model = how$model$name, weighting = how$weighting, means = scalar(how$means),
       extrapolate = scalar(how$extrapolate), x_is_log = scalar(how$x_is_log))
}
check_status <- function(case, got, meant) {
  if (!identical(as.double(got), as.double(meant))) {
    stop(case, ": status ", paste(got, collapse = " "), ", meant ", paste(meant, collapse = " "))
  }
}

# --- Plates ---------------------------------------------------------------------------

# An empty plate: one row per well, down the columns.
new_plate <- function(rows, columns) {
  n <- rows * columns
  p <- data.frame(role = rep("empty", n), name = rep("", n), concentration = rep(NaN, n),
                  dilution = rep(NaN, n), left_out = rep(FALSE, n), reading = rep(NaN, n))
  rownames(p) <- paste0(LETTERS[seq_len(rows)], rep(seq_len(columns), each = rows))
  attr(p, "size") <- c(rows, columns)
  p
}
# Sets wells by name. Samples and controls have a dilution factor, 1 unless given.
fill <- function(p, wells, role, name = "", concentration = NaN, dilution = 1) {
  stopifnot(wells %in% rownames(p))
  p[wells, "role"] <- role
  p[wells, "name"] <- name
  p[wells, "concentration"] <- concentration
  p[wells, "dilution"] <- if (role %in% c("sample", "control")) dilution else NaN
  p
}
at <- function(rows, columns) {
  paste0(rep(strsplit(rows, "")[[1]], times = length(columns)), rep(columns, each = nchar(rows)))
}

# The table of a plate.
plate_table <- function(p, subtract) {
  p$dilution[p$role == "standard"] <- NaN
  value <- p$reading
  blanks <- value[p$role == "blank" & !p$left_out & !is.na(value)]
  blank <- if (length(blanks)) mean(blanks) else NaN
  if (subtract) value <- value - blank
  used <- (p$role == "standard" & !is.na(p$concentration)) |
    (p$role %in% c("sample", "control") & p$name != "")
  key <- paste(p$role, p$name, format_double(p$concentration), format_double(p$dilution), sep = "\r")
  keys <- c(unique(key[used & p$role == "standard"]), unique(key[used & p$role != "standard"]))
  wells <- lapply(keys, function(k) which(used & key == k))
  width <- max(0L, lengths(wells))
  cells <- matrix(as.double(unlist(lapply(wells, function(w) c(w, rep(NA, width - length(w)))))),
                  nrow = length(wells), ncol = width, byrow = TRUE)
  first <- vapply(wells, function(w) w[1], integer(1))
  list(blank = blank, blank_n = length(blanks), cells = cells, first = first,
       x = ifelse(p$role[first] == "standard", p$concentration[first], NaN), dilution = p$dilution[first],
       values = matrix(value[cells], nrow = nrow(cells)),
       used = matrix(!p$left_out[cells], nrow = nrow(cells)))
}

# Each row's mean and count of the wells that take part, against aggregate() on the wells.
check_table <- function(p, t, subtract) {
  b <- p[p$role == "blank" & !p$left_out & !is.na(p$reading), "reading"]
  stopifnot(
    t$blank_n == length(b),
    if (length(b)) near(t$blank, sum(b) / length(b), 1e-13) else is.nan(t$blank),
    # The replicates are in the order of the wells, and so are the rows after the standards.
    apply(t$cells, 1, function(w) all(diff(w[!is.na(w)]) > 0)),
    diff(t$first[p$role[t$first] == "standard"]) > 0,
    diff(t$first[p$role[t$first] != "standard"]) > 0,
    diff(p$role[t$first] != "standard") >= 0,
    # Only standards have an X.
    is.na(t$x) == (p$role[t$first] != "standard"))
  if (nrow(t$cells) == 0L) return(invisible())
  m <- t$values
  m[!t$used] <- NA
  d <- p[!p$left_out & !is.na(p$reading) & p$role %in% c("standard", "sample", "control"), ]
  if (subtract) d$reading <- d$reading - t$blank
  d$dilution[d$role == "standard"] <- NaN
  code <- function(v) ifelse(is.na(v), -Inf, v)             # aggregate() drops missing keys
  d$dilution <- code(d$dilution)
  d$concentration <- code(d$concentration)
  a <- aggregate(reading ~ role + name + concentration + dilution, data = d, na.action = na.pass,
                 FUN = function(v) c(mean(v), length(v)))
  for (i in seq_along(t$first)) {
    w <- p[t$first[i], ]
    hit <- a$role == w$role & a$name == w$name & a$concentration == code(w$concentration) &
      a$dilution == code(t$dilution[i])
    have <- !is.na(m[i, ])
    if (!any(have) && !(subtract && is.nan(t$blank))) stopifnot(!any(hit))
    if (any(have)) stopifnot(sum(hit) == 1L, near(a$reading[hit, 1], mean(m[i, have]), 1e-13),
                             a$reading[hit, 2] == sum(have))
    .pcheck$table <- .pcheck$table + 1L
  }
}

plate_case <- function(case, description, p, model, truth, scale, status, subtract = TRUE, ...) {
  how <- options_of(paste0("plate_", case), model, truth, scale, ...)
  t <- plate_table(p, subtract)
  check_table(p, t, subtract)
  columns_of <- function(t) {
    m <- t$values
    m[!t$used] <- NaN
    m[is.na(m)] <- NaN
    lapply(seq_len(ncol(m)), function(j) m[, j])
  }
  out <- unknown_outputs(t$x, columns_of(t), t$dilution, how)
  check_status(case, out$status, status)
  if (subtract && how$weighting == "none" && how$expect_fit) {   # a free bottom or intercept
    raw <- read_unknowns(t$x, columns_of(plate_table(p, FALSE)), how)
    for (i in seq_along(raw)) {
      stopifnot(near(raw[[i]]$x, out$x[i], 1e-6), near(raw[[i]]$lower, out$x_ci_lower[i], 1e-5),
                near(raw[[i]]$upper, out$x_ci_upper[i], 1e-5))
      .pcheck$blank <- .pcheck$blank + 1L
    }
  }
  size <- attr(p, "size")
  flat <- function(m) ifelse(is.na(as.vector(m)), NaN, as.double(as.vector(m)))
  write_fixture(
    analysis = "plate", case = case, description = description,
    inputs = c(list(rows = scalar(as.integer(size[1])), columns = scalar(as.integer(size[2])),
                    role = p$role, name = p$name, concentration = p$concentration,
                    dilution = p$dilution, left_out = p$left_out, reading = p$reading,
                    subtract_blank = scalar(subtract)), option_inputs(how)),
    # The table, one replicate column after the other: the well of each cell (NaN: none),
    # its value, and whether it takes part (1) or is left out (0).
    expected = c(list(blank_mean = t$blank, blank_n = as.double(t$blank_n),
                      table_rows = as.double(nrow(t$cells)), table_well = flat(t$cells - 1),
                      table_x = as.double(t$x), table_dilution = as.double(t$dilution),
                      table_value = flat(t$values), table_used = flat(t$used)), out),
    kinds = c(blank_mean = "statistic", blank_n = "exact", table_rows = "exact",
              table_well = "exact", table_x = "exact", table_dilution = "exact",
              table_value = "statistic", table_used = "exact", UNKNOWN_KINDS),
    packages = c("stats", "minpack.lm"))
}

# The readings of a plate: the curve at each well's concentration, plus the blank, with noise.
# `truth_of`: the concentration in the well of each sample and control, by name.
read_plate <- function(p, seed, curve, truth_of, blank = 0.05, sd = 0.01, cv = 0) {
  seed_case(paste0("plate/", seed))
  conc <- ifelse(p$role == "standard", p$concentration, truth_of[p$name] / p$dilution)
  y <- ifelse(p$role == "blank", 0, curve(conc))
  noise <- rnorm(nrow(p))
  y <- blank + y * (1 + cv * noise) + sd * rnorm(nrow(p))
  p$reading <- ifelse(p$role == "empty", NaN, round(y, 4))   # as a reader gives them
  p
}

# --- Cases: an ELISA on 96 wells -------------------------------------------------------

p4 <- c(bottom = 0.02, top = 2.6, log_ec50 = 2.4, hill_slope = 1.15)
s4 <- c(bottom = 0.05, top = 0.2, log_ec50 = 0.2, hill_slope = 0.1)
f4 <- function(x) four_pl$f(p4, log10(x))

standards <- c(1000, 500, 250, 125, 62.5, 31.25, 15.625, 0)
elisa <- new_plate(8, 12)
for (i in 1:8) elisa <- fill(elisa, at(LETTERS[i], 1:2), "standard", concentration = standards[i])
names_30 <- paste("Sample", 1:30)
for (i in 1:30) {
  column <- 3 + 2 * ((i - 1) %/% 8)
  elisa <- fill(elisa, at(LETTERS[(i - 1) %% 8 + 1], column + 0:1), "sample", names_30[i], dilution = 10)
}
elisa <- fill(elisa, at("G", 9:10), "sample", "Sample 31", dilution = 10)
elisa <- fill(elisa, at("H", 9:10), "sample", "Sample 31", dilution = 100)
elisa <- fill(elisa, at("AB", 11:12), "control", "QC high")
elisa <- fill(elisa, at("CD", 11:12), "control", "QC low")
elisa <- fill(elisa, at("GH", 11:12), "blank")
seed_case("plate/concentrations")
truth <- c(setNames(round(10 * 10^runif(30, 1.4, 2.8), 1), names_30), "Sample 31" = 6000,
           "QC high" = 400, "QC low" = 50)
elisa <- read_plate(elisa, "elisa", f4, truth)

ok <- function(n) rep(0, n)
plate_case("elisa_96", "A 96-well ELISA in duplicate: 7 standards and a zero standard, 31 samples diluted 10-fold (the last one also 100-fold), two controls in 4 wells, and 4 blanks, subtracted.",
           elisa, four_pl, p4, s4, ok(34))
plate_case("elisa_96_raw", "The same plate without subtracting the blank: the values are the readings, and the concentrations are the same.",
           elisa, four_pl, p4, s4, ok(34), subtract = FALSE)
plate_case("elisa_96_means", "The same plate fitted to the row means.", elisa, four_pl, p4, s4, ok(34), means = TRUE)

relative <- read_plate(elisa, "elisa_cv", f4, truth, sd = 0.001, cv = 0.04)
plate_case("elisa_96_relative", "Noise proportional to the reading, weighted by 1/Y^2: the weights are those of the subtracted readings.",
           relative, four_pl, p4, s4, ok(34), weighting = "1/y2")

# Changes to the wells, as a user makes them.
gaps <- elisa
gaps[c("A3", "C5", "C6", "D1", "H12"), "reading"] <- NaN       # not read (C5 and C6: all of Sample 11)
gaps["E4", "reading"] <- 1.873                                 # an outlier, left out
gaps[c("E4", "B2", "G11", "F7", "F8"), "left_out"] <- TRUE     # F7 and F8: all of Sample 22
gaps["C2", "concentration"] <- NaN                             # a standard without a concentration
gaps[c("G7", "G8"), "name"] <- ""                              # a sample without a name
gaps["E11", "reading"] <- 0.31                                 # a reading in an empty well
plate_case("elisa_96_gaps", "Wells without a reading, wells left out (a standard, a blank, one and both wells of a sample), a standard without a concentration, a sample without a name and a reading in an empty well.",
           gaps, four_pl, p4, s4, ok(31))

outside <- elisa
outside[c("A3", "A4"), "reading"] <- c(2.95, 3.02)             # above the curve
outside[c("B3", "B4"), "reading"] <- c(2.30, 2.32)             # above the highest standard
outside[c("C3", "C4"), "reading"] <- c(0.078, 0.079)           # below the lowest standard
for (e in c(FALSE, TRUE)) {
  plate_case(if (e) "elisa_96_outside_extrapolate" else "elisa_96_outside",
             paste0("Samples above the curve, above the highest and below the lowest standard above 0",
                    if (e) ", extrapolating: the extrapolated values are multiplied too." else ": they get no concentration, in the well or in the sample."),
             outside, four_pl, p4, s4, c(3, 2, 1, ok(31)), extrapolate = e)
}

# --- Cases: small plates and edge cases ------------------------------------------------

# 24 wells: 7 standards read once, 3 samples with 1, 2 and 3 wells spread over the plate, a
# control with the name of a sample, and one blank.
small <- new_plate(4, 6)
wells <- c("A1", "B1", "C1", "D1", "A2", "B2", "C2")
for (i in 1:7) small <- fill(small, wells[i], "standard", concentration = standards[i])
small <- fill(small, c("D6", "A3", "C4"), "sample", "Serum", dilution = 20)
small <- fill(small, c("B3", "D5"), "sample", "Plasma", dilution = 4)
small <- fill(small, "C3", "sample", "Saliva")
small <- fill(small, c("D3", "A4"), "control", "Serum", dilution = 20)
small <- fill(small, "D2", "blank")
small <- read_plate(small, "small", f4, c(Serum = 4000, Plasma = 600, Saliva = 90), sd = 0.015)
plate_case("one_blank", "24 wells with one blank, standards read once, samples with 1 to 3 wells spread over the plate, and a control with the same name as a sample, which is a row of its own.",
           small, four_pl, p4, s4, ok(4))
mixed <- small
qc <- c("A3", "C4", "D6")
mixed[qc, "role"] <- "control"
mixed[qc, "name"] <- "QC"
mixed[qc, "concentration"] <- 200
plate_case("control_first", "A control in the wells before the samples, with its nominal concentration: it is still an unknown.",
           mixed, four_pl, p4, s4, ok(4))
factors <- small
factors["B1", "dilution"] <- 5
factors["D6", "dilution"] <- NaN
factors["A3", "dilution"] <- -1
factors["C4", "dilution"] <- 0
plate_case("bad_factors", "One sample with an empty, a negative and a zero factor: three rows, with a concentration in the well and none in the sample. A factor on a standard is ignored.",
           factors, four_pl, p4, s4, ok(6))
split <- elisa
split["D1", "dilution"] <- 5
plate_case("standard_factor", "The 96-well ELISA with a factor typed on one of the two wells of a standard, fitted to the row means: they are still replicates.",
           split, four_pl, p4, s4, ok(34), means = TRUE)
only <- new_plate(2, 3)
only <- fill(only, at("AB", 1:2), "blank")
only$reading <- c(0.04, 0.05, 0.06, 0.05, NaN, NaN)
plate_case("only_blanks", "A plate with only blanks: a mean blank and a table without rows.",
           only, four_pl, p4, s4, double(), expect_fit = FALSE)
unread <- small
unread["D2", "left_out"] <- TRUE
plate_case("no_blank", "The only blank is left out, with subtraction on: every value of the table is empty, so there are no unknowns.",
           unread, four_pl, p4, s4, double(), expect_fit = FALSE)

ties <- small
ties$reading <- round(ties$reading, 1)
plate_case("ties", "Readings with one decimal: tied standards and tied replicates.", ties, four_pl, p4, s4, ok(4))

flat_plate <- small
flat_plate$reading[flat_plate$role != "empty"] <- 0.5
plate_case("constant", "Every well reads the same, the blank too: every value is 0, no fit, no concentrations.",
           flat_plate, four_pl, p4, s4, rep(5, 4), expect_fit = FALSE)

# A BCA assay: a straight line through a zero standard.
pb <- c(b0 = 0, b1 = 0.0011)
sb <- c(b0 = 0.02, b1 = 1e-4)
bca <- new_plate(6, 8)
bca_x <- c(0, 125, 250, 500, 1000, 2000)
for (i in 1:6) bca <- fill(bca, at(LETTERS[i], 1:3), "standard", concentration = bca_x[i])
bca <- fill(bca, at("ABC", 4), "sample", "Lysate 1", dilution = 5)
bca <- fill(bca, at("DEF", 4), "sample", "Lysate 2", dilution = 2.5)
bca <- fill(bca, at("AB", 5), "sample", "Lysate 3", dilution = 5)
bca <- fill(bca, at("ABC", 8), "blank")
bca <- read_plate(bca, "bca", function(x) polynomial(1L)$f(pb, x),
                  c("Lysate 1" = 4000, "Lysate 2" = 1500, "Lysate 3" = 50), blank = 0.09, sd = 0.015)
plate_case("line_48", "A BCA assay on 48 wells with a straight line; the interval of the last sample stops at 0, in the well and in the sample.",
           bca, polynomial(1L), pb, sb, ok(3))
two <- new_plate(2, 3)
two <- fill(two, "A1", "standard", concentration = 0)
two <- fill(two, "B1", "standard", concentration = 100)
two <- fill(two, "A2", "sample", "Sample 1", dilution = 3)
two <- fill(two, "B2", "sample", "Sample 2")
two <- fill(two, at("AB", 3), "blank")
two$reading <- c(0.1, 1.1, 0.6, 0.35, 0.04, 0.06)
plate_case("n_two", "6 wells with two standards: the line goes through both, so there are concentrations without intervals.",
           two, polynomial(1L), pb, sb, ok(2))

# --- Cases: a dilution column in a typed table -----------------------------------------

dilution_case <- function(case, description, x, y, dilution, model, truth, scale, status, ...) {
  how <- options_of(paste0("dilution_", case), model, truth, scale, ...)
  stopifnot(length(x) == length(dilution), lengths(y) == length(x))
  out <- unknown_outputs(x, y, dilution, how)
  check_status(case, out$status, status)
  write_fixture(
    analysis = "dilution", case = case, description = description,
    inputs = c(list(x = as.double(x), y = lapply(y, as.double), dilution = as.double(dilution)),
               option_inputs(how)),
    expected = out, kinds = UNKNOWN_KINDS, packages = c("stats", "minpack.lm"))
}
# Standards read `reps` times, and unknowns (a list of readings) below them.
typed <- function(seed, x, curve, sd, unknown, reps = 3L) {
  seed_case(paste0("dilution/", seed))
  lapply(seq_len(reps), function(j) {
    c(curve(x) + sd * rnorm(length(x)),
      vapply(unknown, function(u) if (length(u) >= j) u[j] else NaN, double(1)))
  })
}
none <- function(n) rep(NaN, n)
conc <- standards[7:1]
u4 <- list(c(0.42, 0.45, 0.40), c(1.31, 1.36), 1.9, c(0.42, 0.45, 0.40), 0.8, 0.8, 1.1, 1.1)
d4 <- c(10, 2.5, 1, 0.5, NaN, 0, -2, Inf)
y4 <- typed("4pl", conc, f4, 0.02, u4)
dilution_case("factors", "Factors of 10, 2.5, 1 and 0.5 (a sample that was concentrated); then an empty, a zero, a negative and an infinite factor, which give no value for the sample.",
              c(conc, none(8)), y4, c(none(7), d4), four_pl, p4, s4, ok(8))
dilution_case("log_x", "X typed as log10(concentration): log10 of the factor is added.",
              c(log10(conc), none(8)), y4, c(none(7), d4), four_pl, p4, s4, ok(8), x_is_log = TRUE)
dilution_case("standards_ignored", "A factor typed next to a standard changes nothing.",
              c(conc, none(8)), y4, c(rep(7, 7), d4), four_pl, p4, s4, ok(8))
xh <- 0:10
ph <- c(b0 = 1, b1 = 4, b2 = -0.35)
sh <- c(b0 = 0.5, b1 = 0.5, b2 = 0.05)
yh <- typed("parabola", xh, function(x) polynomial(2L)$f(ph, x), 0.2, list(10, 5, 14, 10), reps = 2L)
dilution_case("several_x", "A quadratic that turns inside the standards: both X values of the first unknown are multiplied; the last one has them without a factor.",
              c(xh, none(4)), yh, c(none(11), 4, 4, 4, NaN), polynomial(2L), ph, sh, c(4, 0, 3, 4))
pw <- c(b0 = 5, b1 = 0.2)
dilution_case("no_limits", "A slope that does not differ from 0: an X without limits, in the well and in the sample.",
              c(1:6, NaN), list(c(5.1, 4.2, 6.3, 4.4, 6.9, 5.6, 5.4)), c(none(6), 10),
              polynomial(1L), pw, c(b0 = 0.5, b1 = 0.1), 0)
dilution_case("no_fit", "Standards that all read the same: no fit, so nothing to multiply.",
              c(conc, none(2)), list(c(rep(1.2, 7), 1.2, 0.8)), c(none(7), 10, 10), four_pl, p4, s4,
              c(5, 5), expect_fit = FALSE)

message(sprintf("  plate: checked %d table rows, %d diluted values, %d values with and without the blank",
                .pcheck$table, .pcheck$dilution, .pcheck$blank))
stopifnot(.pcheck$table >= 416L, .pcheck$dilution >= 281L, .pcheck$blank >= 224L)
