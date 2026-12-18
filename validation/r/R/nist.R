# Reading the NIST Statistical Reference Datasets (StRD) in validation/r/nist/: used by
# scripts/nist_strd.R (certified values) and scripts/user_defined_fit.R (the nonlinear
# datasets typed as user-defined equations).

NIST_DIR <- file.path(r_project_dir(), "nist")
NIST_URL <- "https://www.itl.nist.gov/div898/strd/%s/data/LINKS/DATA/%s.dat"

nist_lines <- function(kind, name) {
  dir.create(NIST_DIR, showWarnings = FALSE)
  path <- file.path(NIST_DIR, paste0(name, ".dat"))
  if (!file.exists(path)) {
    utils::download.file(sprintf(NIST_URL, kind, name), path, mode = "wb", quiet = TRUE)
  }
  sub("\r$", "", readLines(path, warn = FALSE))
}

# The line numbers of a section, from the header line "<label> (lines a to b)".
section_range <- function(lines, label) {
  hit <- grep(paste0(label, "\\s*\\(lines\\s+\\d+\\s+to\\s+\\d+\\)"), lines, value = TRUE,
              ignore.case = TRUE)
  if (length(hit) != 1L) stop("no single '", label, " (lines a to b)' line in the header")
  m <- regmatches(hit, regexec("lines\\s+(\\d+)\\s+to\\s+(\\d+)", hit))[[1]]
  as.integer(m[2]):as.integer(m[3])
}

section <- function(lines, label) lines[section_range(lines, label)]

numbers <- function(line) {
  tokens <- strsplit(trimws(line), "\\s+")[[1]]
  as.double(tokens[grepl("^[-+]?[0-9.]+([EeDd][-+]?[0-9]+)?$", tokens)])
}

# The data section: numeric rows. The column names are on the last non-blank line
# above the first data row ("Data:   y   x" in the StRD files; the "Data:" is optional).
nist_data <- function(lines) {
  range <- section_range(lines, "Data")
  rows <- lines[range]
  rows <- rows[nzchar(trimws(rows))]
  m <- do.call(rbind, lapply(rows, numbers))
  above <- which(nzchar(trimws(lines[seq_len(range[1] - 1L)])))
  header <- lines[max(above)]
  cols <- strsplit(trimws(sub("^\\s*Data:", "", header)), "\\s+")[[1]]
  if (ncol(m) != length(cols)) {
    stop("data columns: ", ncol(m), " numbers per row, but the line above the data reads '",
         trimws(header), "'")
  }
  colnames(m) <- tolower(cols)
  m
}

# The number after `label` on the one line where a number follows it.
labelled_value <- function(lines, label) {
  hit <- grep(paste0(label, "\\s+[-+]?[0-9.]"), lines, value = TRUE)
  stopifnot(length(hit) == 1L)
  v <- numbers(sub(paste0(".*", label), "", hit))
  stopifnot(length(v) >= 1L)
  v[1]
}
