# Plates

For an ELISA or another assay in a multiwell plate, say what is in each well and paste the
readings. Curvis fills a table from the plate, in the shape that curve fits, tests and graphs
expect, and keeps it up to date.

![An ELISA plate with standards, samples, controls and blanks](images/plate.png)

## From a plate to concentrations

1. **File › New plate…** Choose the size (6 to 384 wells) and the concentration unit.
2. Select the wells of the standards and click **Dilution series**. Give the top concentration
   and the factor per step.
3. Select the wells of the samples and click **Number samples**. Set the replicates and, if the
   samples are diluted, the **dilution factor**.
4. Set the blanks to **Blank** under the plate, and tick **Subtract the mean blank** above it.
5. Select A1 and paste the readings from your plate reader (Ctrl+V).
6. Click **Analyze**, choose a curve such as the 4PL, open **Interpolate** and tick
   **Interpolate unknowns**. The results show the concentration of every sample, in the well
   and in the original sample.

## What is in a well

Select wells with the mouse or Shift+arrow keys. A click on a row letter or column number
selects all of its wells. Then set the role and fields under the plate, for all of them at once.

| Role | Use it for |
| --- | --- |
| Standard | Known concentrations, for the standard curve. 0 is allowed |
| Sample | What you want to know. It needs a name |
| Control | A sample that you know, such as a QC. It is read from the curve like a sample |
| Blank | Background. Blanks are never in the table |
| Empty | Nothing |

Wells with the same role, name, concentration and dilution factor are replicates. You do not
number them yourself.

- The **dilution factor** is a plain number: 10 means 1 part of sample in 10 parts in total. A
  sample at several dilutions has one row for each; Curvis does not average them.
- The **unit** belongs to the whole plate. When you change it, Curvis asks whether to convert the
  concentrations or to keep the numbers.
- A name or concentration that is missing is shown in the well and listed under the plate. Such a
  well is not in the table yet.

![The Dilution series dialog](images/dilution-series.png)

## Readings

Type them, or paste a grid with or without its row letters and column numbers. Text such as
“OVRFLW” becomes an empty reading, and Curvis tells you which. **Show: Readings** colors the
wells by their reading, which makes edge effects and mistakes easy to see.

- **Leave out** (Ctrl+E) keeps a reading but does not use it, for example for a bubble. Ctrl+E
  again uses it.
- **Subtract the mean blank** takes the mean of the blanks off every other reading. The readings on
  the plate do not change. Without a blank that can be used, the table stays empty and says so.

## The table

**Table** above the plate, or Ctrl+Shift+P, shows the table that the plate fills. Its tinted cells
can be changed on the plate only. Columns that you add yourself, such as notes, are kept, and their values stay
with their sample. If a sample goes, its values go too, and Curvis says so; undo brings them back.

| The plate has | The table has |
| --- | --- |
| Standards | A row per standard and sample: name, concentration, dilution factor and readings |
| Samples with concentrations, no standards | A replicate group per sample over the concentration, for dose-response curves |
| No concentrations | A column per sample, for t tests and ANOVA |

## Using a plate layout again

**Plate › Save plate layout…** keeps what is in the wells, without the readings, for this project or
for all projects. Choose it in **New plate…**, or put it on a plate with **Plate layouts**.

To repeat the analyses and graphs too, use **File › Duplicate table without data**: you get an empty
plate, and the results appear as soon as you paste the readings.
