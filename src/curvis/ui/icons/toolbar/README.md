# Toolbar icons

20 × 20 line icons for the main, table and Graph panel toolbars (docs/DESIGN.md, section 7),
and the eyes of the Format dialog's series list (`series_shown`, `series_hidden`) and the
buttons that format its titles (`format_superscript`, `format_subscript`, `format_bold`,
`format_italic`, `insert_symbol`, and `insert_value` for a calculated value), and the Results panel's toolbar
(`edit_analysis`, `chart_residuals` for Plot residuals; Delete analysis reuses `delete_graph`), and the equation buttons of the
Analyze dialog (`new_equation`; Edit and Delete reuse `edit_analysis` and `delete_graph`).
Each file uses two colours, which the app replaces with palette colours for the theme:

| Colour in the file | Part | Palette role |
| --- | --- | --- |
| `#1d3557` navy, 1.5 px | the object's outline | `ButtonText` |
| `#00a6a6` teal, 1.5 px | the action (plus, lid, arrow, data) | `Link` |

Layouts (section 14): `layout` (their tabs), `page_setup` (the page size), `letters` (a panel
and its letter A, the action), `align_*` and
`distribute_*` (the line is the object, the panels the action), `go_to_graph`,
`remove_panel`, `import_image` (a picture, and the arrow of `import_data`),
`add_from_project` (the folder of `open_project`, and an arrow out of it) and `crop` (the two
angles of a crop tool).

`annotate` (Annotate graph) is the axes of a graph (object) and a pencil (action).

`new_table` and `new_layout` (the buttons after the table tabs) are a table and a page with
panels, with the plus of `new_project`.

Plates (section 16): `plate` (their tabs: a plate with three wells) and `new_plate` (with the plus
of `new_project`), `number_samples`, `dilution_series`, `leave_out` (a well struck through) and
`plate_layouts`.

Disabled icons use the disabled text colour for both; on a highlighted menu row both use
`HighlightedText`. Thin detail such as grid lines is left out: it blurs at 20 px. The two
colours never meet at a joint: an action part is either a closed shape with a gap around
it or a separate stroke.
