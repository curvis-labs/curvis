# Calculations and formulas

**Table › Calculate…** (Ctrl+Shift+K, also on the toolbar) adds calculated columns to the
table. A calculated column is shaded and stays live: when its inputs change, it is
calculated again. **Edit calculation…** (Ctrl+Shift+E) reopens the calculation of the
selected calculated column, to change it.

![The Calculate dialog](images/calculate.png)

## Ready-made calculations

The tabs across the top of the dialog pick the calculation:

- **Baseline subtraction**: subtract the first value of each column, a value you type,
  another column row by row, or the mean of another column.
- **Normalize to 0–100%**: scale each column to its own minimum (0%) and maximum (100%), or
  to 0% and 100% values you type.
- **Fold change**: divide by a reference value, picked the same ways as for baseline
  subtraction.
- **Custom formula**: type your own formula.

Tick the columns to calculate on the left. One calculation applied to several columns
makes one calculated column per column, named with a suffix (**Column suffix**). New
columns go next to their source, or at the end of the table with **Append at the end**.

## Formulas

![A custom formula](images/calculate-custom.png)

A formula refers to columns by name in square brackets, such as `[Rep 1]`, and uses the
operators `+ − × ÷ ^` and `%` (the remainder of a division); `*`, `/` and `-` work as
well. Column functions read a whole column:

| Function | Gives |
| --- | --- |
| `FIRST([c])`, `LAST([c])` | The first or the last value of the column |
| `ROW([c], n)` | The value in row *n* of the column |
| `MIN`, `MAX`, `MEAN`, `SUM`, `COUNT` | Over the column's values, ignoring missing values |

Math functions work row by row:

| Function | Gives |
| --- | --- |
| `EXP(x)` | *e* to the power *x* |
| `LN(x)`, `LOG10(x)` | The natural or the base-10 logarithm of *x* |
| `SQRT(x)` | The square root of *x* |
| `ABS(x)` | *x* without its sign |
| `SIN(x)`, `COS(x)`, `TAN(x)` | The sine, cosine or tangent of the angle *x*, in radians |
| `ASIN(x)`, `ACOS(x)`, `ATAN(x)` | The angle, in radians, whose sine, cosine or tangent is *x* |
| `IF(condition, a, b)` | *a* where the condition is true, otherwise *b* |

A condition compares two values with `<`, `<=`, `>`, `>=`, `=` or `<>` (`≤`, `≥`, `≠`,
`==` and `!=` work as well), for example `IF([Signal] < 0, 0, [Signal])`. A comparison
gives 1 where it is true and 0 where it is false, so `([Dose] > 10) * [Response]` keeps
only the responses above a dose of 10. A value a function cannot take, such as the
logarithm of 0 or of a negative number, the square root of a negative number, or `ASIN`
or `ACOS` of a number outside −1 to 1, gives an empty cell, as division by zero does.
So does a missing value in a comparison.

Formulas are parsed and checked as you type; a mistake is underlined and explained under
the field. They are never run as program code.

If you delete a column that a formula uses, its references become `#DELETED[name]`, like a
spreadsheet's `#REF!`. The calculated column then reports "Column 'name' was deleted"
until you edit the formula, and no other column of that name, now or later, is read in
its place. Undo brings the column and the formula back.

## Pairing columns

Choose **Paired (A/B roles)** to calculate one set of columns against another. Give the
selected columns role A or role B (**Set role A**, **Set role B**); you can rename the
roles, to "Control" and "Treated" say. Columns pair by position: the first B column with
the first A column, and so on. A single A column goes with every B column. Paired
analyses use the same pairing later.

![Pairing columns](images/calculate-paired.png)

In a formula, `{A}` is the matching role A column, `{B}` the column being calculated, and
`{A:mean}` the row-by-row mean of all role A columns, ignoring missing values. Baseline
subtraction, fold change and custom formulas can use pairing; normalizing works on each
column by itself.

## Constants

Formulas can use built-in physical constants: Avogadro's number, the gas constant, the
Boltzmann, Planck and Faraday constants, the speed of light, the elementary charge, π and
e. Add your own under **Table › Constants…** (or **Manage constants…** in Calculate). A
**Project** constant is saved in the project file; a **Global** constant is saved on your
computer and available in every project. The **Built-in** tab lists the physical
constants with their names and units.

### Constants from the results

A project constant can take its value from an analysis, for example the Km of a fit, so you
can calculate with it:

1. Click **Add…** on the **Project** tab and type a name, such as `Km_ctrl`.
2. Click the button beside **Value**, **Take the value from the results** (Ctrl+Shift+V),
   click a number in the results and then **Insert**.
3. Type a unit if you want one, and click **Add**. The **From** column says where the value
   comes from.

Or start from the results: right-click a number in the Results panel, pick **Make constant
from result…**, and change the name and unit if you like.

Use the name in formulas and in your own fit equations like any other constant. When the
results change, everything that uses it is calculated again, with the number at full
precision, not as it is shown.

- **Its uncertainty is not carried along.** A column calculated with a Km treats it as an
  exact number: error bars and P values of what you calculate with it do not include the
  uncertainty of the fit.
- A value that depends on the constant itself, such as a Km from a fit to a column that is
  calculated with that Km, cannot be chosen. Curvis tells you what the circle is.
- If the value is gone, because the analysis was deleted or cannot run, columns and fits
  that use the constant show an error that names it. They never keep an old number.
- To type the value yourself again, edit the constant and type over it.
- Global constants are always typed numbers, because all your projects share them.

![Constants](images/constants.png)
