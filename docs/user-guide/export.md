# Exporting data

**File › Export data…** writes the tables, results and graphs of the project to an Excel
workbook, or its tables to CSV files, for use in other programs. To keep working in Curvis,
save the project: the exported files hold no live analyses or graph formatting. To export one
graph as a picture, see [Graphs](graphs.md); for a page of graphs, see
[Layouts and figures](layouts.md).

![The Export data dialog](images/export-data.png)

While results are still being calculated, **Export…** waits for them.

## Excel workbook

Tick what to export:

- **Tables**: a sheet for each table, with the column names in the first row. Calculated
  columns are written as their values. An excluded value stays, grey and struck through, with
  the comment "Excluded in Curvis".
- **Results of analyses**: a sheet for each analysis, with its settings, the plain-language
  reading, warnings and all results.
- **Graphs, as pictures**: one sheet with every graph at 300 dpi.

Excel allows 31 characters in the name of a sheet and not every character, so some names are
shortened or changed. A table of more than 1,048,575 rows or 16,384 columns does not fit in a
sheet; export it as CSV.

## CSV files

- **Tables**: all tables, or only the one you are looking at. For several tables you pick a
  folder, and each gets a file with its name.
- **Numbers**: *1.5* with commas between the columns, or *1,5* with semicolons, which Excel
  expects in countries that use a decimal comma. It starts on the decimal mark in
  [Settings](projects.md#settings).

Excluded values are empty in a CSV file.

## Importing the files again

Numbers are written with all their digits, so [importing](import.md) an exported table gives
the same values. The files do not hold column roles, units, replicate groups or categories. A
Text column that holds only numbers comes back as numbers, and a value that was excluded in a
workbook comes back as an ordinary value.
