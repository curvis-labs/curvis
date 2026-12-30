"""The ``.cvp`` project file: a zip with ``project.json`` and one Arrow IPC file per table.

Layout::

    project.json          definitions, constants, settings, change log, schema_version
    tables/<n>.arrow      the column arrays of one table, one field per column id (those of
                          the project, then those copied from other projects)
    images/<n>.<format>   an imported image, the file as it was

Column metadata (name, role, unit, group) lives in ``project.json``; the Arrow files hold
only the arrays. Numeric columns are stored as ``float64`` (NaN, infinities and -0.0 are
kept exactly), text columns as ``string`` with nulls for missing cells. The undo stack is
session state and is not saved; the change log is.

:func:`save` writes to a temporary file in the same folder, syncs it to disk and then
renames it over the target, so an interrupted save never damages an existing project.
:func:`load` upgrades older files with the migrations in :data:`MIGRATIONS`.
"""

import json
import math
import os
import secrets
import stat
import zipfile
import zlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np
import pyarrow as pa

from curvis import __version__
from curvis.analysis import base as analysis_base
from curvis.analysis.anchored import ref_from_json, ref_to_json
from curvis.analysis.base import Analysis, params_from_json, params_to_json
from curvis.analysis.fit.user import UserEquation, equation_from_json, equation_to_json
from curvis.charts.colors import scheme
from curvis.charts.fonts import DEFAULT_FONT
from curvis.charts.images import ProjectImage, image_from_json, image_to_json
from curvis.charts.layout import LayoutSpec, layout_from_json, layout_to_json
from curvis.charts.spec import (
    OLD_ASPECTS,
    ChartSpec,
    palette_to_json,
    spec_from_json,
    spec_to_json,
)
from curvis.charts.style import SavedStyle, saved_style_from_json, saved_style_to_json
from curvis.core.calculations import CalculatedColumn, Calculation, CalculationKind
from curvis.core.change_log import ChangeLog, ChangeLogEntry
from curvis.core.constants import JsonValue, ProjectConstant
from curvis.core.document import Document
from curvis.core.linked_projects import LinkedProject
from curvis.data import (
    DEFAULT_CATEGORY_FACTOR,
    CategoryGroup,
    Column,
    ColumnRole,
    Pairing,
    ReplicateGroup,
    Table,
    name_clashes,
    name_error,
)
from curvis.data.plate import (
    filled_ids,
    plate_from_json,
    plate_layout_from_json,
    plate_layout_to_json,
    plate_to_json,
)

FORMAT_NAME = "curvis-project"
SCHEMA_VERSION = 42
"""Version of the ``project.json`` layout written by this build. Bump it for every change
to the format and register a migration from the previous version."""

PROJECT_JSON = "project.json"

type Migration = Callable[[dict[str, Any]], dict[str, Any]]

EXCLUDED_SUFFIX = ":excluded"
"""Name of a column's mask of excluded values in the Arrow file: ``<column id>:excluded``."""

MIGRATIONS: dict[int, Migration] = {}
"""Migrations keyed by the version they upgrade from: ``MIGRATIONS[n]`` turns a version
``n`` project dict into a version ``n + 1`` one (it need not set ``schema_version``)."""

# Fixed zip timestamp so the same document always gives the same bytes.
_ZIP_DATE = (1980, 1, 1, 0, 0, 0)


class ProjectFileError(Exception):
    """A project file cannot be opened."""


class CorruptProjectError(ProjectFileError):
    """The file is not a valid Curvis project (damaged, truncated or not a project)."""


class NewerVersionError(ProjectFileError):
    """The file was saved by a newer version of Curvis with a format this build cannot read."""

    def __init__(self, path: Path, version: int) -> None:
        self.path = path
        self.version = version
        super().__init__(
            f"'{path.name}' was saved by a newer version of Curvis (file format {version}; "
            f"this version reads up to {SCHEMA_VERSION}). Update Curvis to open it."
        )


def register_migration(from_version: int) -> Callable[[Migration], Migration]:
    """Decorator that registers a migration from ``from_version`` to ``from_version + 1``."""

    def decorator(func: Migration) -> Migration:
        if from_version in MIGRATIONS:
            raise ValueError(f"a migration from version {from_version} is already registered")
        MIGRATIONS[from_version] = func
        return func

    return decorator


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade a ``project.json`` dict to :data:`SCHEMA_VERSION`, one version at a time."""
    version: int = data["schema_version"]
    while version < SCHEMA_VERSION:
        migration = MIGRATIONS.get(version)
        if migration is None:
            raise ProjectFileError(f"Cannot upgrade project files from format {version}.")
        data = migration(data)
        version += 1
        data["schema_version"] = version
    return data


@register_migration(1)
def _add_category_factor(data: dict[str, Any]) -> dict[str, Any]:
    """Format 2 names the second factor of each table (its category groups) and lets a
    column without a replicate group sit in a category (``category_id``, absent here)."""
    document = data.get("document")
    tables = document.get("tables") if isinstance(document, dict) else None
    for table in tables if isinstance(tables, list) else []:
        if isinstance(table, dict):
            table.setdefault("category_factor", DEFAULT_CATEGORY_FACTOR)
    return data


@register_migration(2)
def _add_calculations(data: dict[str, Any]) -> dict[str, Any]:
    """Format 3 stores calculations (calculated columns and their formulas)."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("calculations", [])
    return data


@register_migration(3)
def _add_analyses(data: dict[str, Any]) -> dict[str, Any]:
    """Format 4 stores analyses (type, source table, inputs and parameters)."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("analyses", [])
    return data


@register_migration(4)
def _add_graphs(data: dict[str, Any]) -> dict[str, Any]:
    """Format 5 stores graphs (chart specs)."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("graphs", [])
    return data


@register_migration(5)
def _page_presets_and_legends(data: dict[str, Any]) -> dict[str, Any]:
    """Format 6 sizes graphs with the Tall, Wide and Square pages instead of ratios, and
    stores whether a graph shows its legend (format 5 showed one on XY graphs only)."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        ratio = graph.get("aspect_ratio")
        if isinstance(ratio, str) and ratio in OLD_ASPECTS:
            graph["aspect_ratio"] = OLD_ASPECTS[ratio]
        graph.setdefault("show_legend", graph.get("family") == "xy")
    return data


@register_migration(6)
def _tick_label_angles(data: dict[str, Any]) -> dict[str, Any]:
    """Format 7 stores how each axis turns its tick labels (``label_angle``). Graphs of
    format 6 get Auto, which turns X labels only when they do not fit side by side."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        for key in ("x_axis", "y_axis"):
            axis = graph.get(key)
            if isinstance(axis, dict):
                axis.setdefault("label_angle", "auto")
    return data


@register_migration(7)
def _interaction_graphs(data: dict[str, Any]) -> dict[str, Any]:
    """Format 8 lets a graph name the analysis it draws (``analysis_id``: the two-way
    ANOVA of an interaction graph). Graphs of format 7 draw no analysis."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict):
            graph.setdefault("analysis_id", None)
    return data


@register_migration(8)
def _survival_bands(data: dict[str, Any]) -> dict[str, Any]:
    """Format 9 stores whether a survival graph draws its confidence bands
    (``show_bands``). Format 8 had no survival graphs; its graphs get the default."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict):
            graph.setdefault("show_bands", True)
    return data


@register_migration(9)
def _graph_palettes_and_fonts(data: dict[str, Any]) -> dict[str, Any]:
    """Format 10 keeps a copy of each graph's colours (``palette``) instead of the name
    of a colour scheme, and stores its chart font, grouping, individual values, violin
    trimming and histogram bins. Format 9 graphs drew with the named scheme in DejaVu
    Sans, ungrouped, without individual values: they keep exactly that look."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        name = graph.pop("color_scheme", "curvis")
        graph.setdefault("palette", palette_to_json(scheme(name if isinstance(name, str) else "")))
        graph.setdefault("font", DEFAULT_FONT)
        graph.setdefault("grouping", "none")
        graph.setdefault("show_points", False)
        graph.setdefault("violin_trim", True)
        graph.setdefault("bins", {"mode": "auto", "count": 10, "width": 1.0, "start": 0.0})
    return data


@register_migration(10)
def _graph_names_and_comparisons(data: dict[str, Any]) -> dict[str, Any]:
    """Format 11 stores a graph's own name (``name``, "" for the default "Bar graph 2")
    and the comparisons a bar-family graph shows as brackets (``comparisons``, none)."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict):
            graph.setdefault("name", "")
            graph.setdefault("comparisons", None)
    return data


@register_migration(11)
def _legend_positions(data: dict[str, Any]) -> dict[str, Any]:
    """Format 12 stores where a graph's legend goes (``legend_position``): outside the
    plot, as every graph before it."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict):
            graph.setdefault("legend_position", "outside")
    return data


@register_migration(12)
def _text_formats(data: dict[str, Any]) -> dict[str, Any]:
    """Format 13 stores the formatted parts of the graph title and the axis titles
    (``title_spans``: none before, so plain) and the style of each kind of text
    (``text_styles``: every size Auto, nothing bold or italic, as before)."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        graph.setdefault("title_spans", [])
        graph.setdefault("text_styles", {})
        for key in ("x_axis", "y_axis"):
            axis = graph.get(key)
            if isinstance(axis, dict):
                axis.setdefault("title_spans", [])
    return data


@register_migration(13)
def _tick_options(data: dict[str, Any]) -> dict[str, Any]:
    """Format 14 stores the tick and number options of each axis: every one Auto (the
    ticks and labels as before), no separator, prefix or suffix."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        for key in ("x_axis", "y_axis"):
            axis = graph.get(key)
            if not isinstance(axis, dict):
                continue
            axis.setdefault("major_step", None)
            axis.setdefault("minor_ticks", None)
            axis.setdefault("number_format", "auto")
            axis.setdefault("decimals", 2)
            axis.setdefault("separator", "none")
            axis.setdefault("prefix", "")
            axis.setdefault("suffix", "")
    return data


@register_migration(14)
def _error_bar_styles(data: dict[str, Any]) -> dict[str, Any]:
    """Format 15 stores how each series' error bars are drawn (``error_style``: every
    setting Auto, as before) and adds the 95% CI, range and IQR error bar types."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        series = graph.get("series") if isinstance(graph, dict) else None
        for s in series if isinstance(series, list) else []:
            if isinstance(s, dict):
                s.setdefault("error_style", {})
    return data


@register_migration(15)
def _axis_extras(data: dict[str, Any]) -> dict[str, Any]:
    """Format 16 stores the gridlines and the reversal of each axis (none, not reversed)
    and the frame and tick direction of each graph (open, out), as graphs were drawn."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        graph.setdefault("frame", "open")
        graph.setdefault("tick_direction", "out")
        for key in ("x_axis", "y_axis"):
            axis = graph.get(key)
            if isinstance(axis, dict):
                axis.setdefault("gridlines", "none")
                axis.setdefault("reversed", False)
    return data


@register_migration(16)
def _axis_breaks(data: dict[str, Any]) -> dict[str, Any]:
    """Format 17 stores the break of each axis: none before."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        for key in ("x_axis", "y_axis"):
            axis = graph.get(key)
            if isinstance(axis, dict):
                axis.setdefault("break_from", None)
                axis.setdefault("break_to", None)
                axis.setdefault("break_share", None)
    return data


@register_migration(17)
def _axis_lines(data: dict[str, Any]) -> dict[str, Any]:
    """Format 18 stores the axis line width and tick length of each graph: Auto before."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict):
            graph.setdefault("axis_width", None)
            graph.setdefault("tick_length", None)
    return data


@register_migration(18)
def _error_bands(data: dict[str, Any]) -> dict[str, Any]:
    """Format 19 stores how each series shows its error bars (bars or a band) and the
    band's opacity: bars and Auto before."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        series = graph.get("series") if isinstance(graph, dict) else None
        for s in series if isinstance(series, list) else []:
            style = s.get("error_style") if isinstance(s, dict) else None
            if isinstance(style, dict):
                style.setdefault("show_as", "bars")
                style.setdefault("opacity", None)
    return data


@register_migration(19)
def _area_fills(data: dict[str, Any]) -> dict[str, Any]:
    """Format 20 stores each series' fill to a baseline: none before."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        series = graph.get("series") if isinstance(graph, dict) else None
        for s in series if isinstance(series, list) else []:
            if isinstance(s, dict):
                s.setdefault(
                    "fill",
                    {
                        "on": False,
                        "baseline": 0.0,
                        "color": None,
                        "below_color": None,
                        "opacity": None,
                        "below_opacity": None,
                    },
                )
    return data


@register_migration(20)
def _saved_styles(data: dict[str, Any]) -> dict[str, Any]:
    """Format 21 stores the styles saved in the project (Match style): none before."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("styles", [])
    return data


@register_migration(21)
def _excluded_values(data: dict[str, Any]) -> dict[str, Any]:
    """Format 22 can exclude single values: each table's Arrow file may hold, after its
    columns, a Boolean mask ``<column id>:excluded`` for a column that excludes values.
    Older files have no masks, so nothing is excluded; project.json does not change."""
    return data


@register_migration(22)
def _saved_equations(data: dict[str, Any]) -> dict[str, Any]:
    """Format 23 stores the equations saved in the project (user-defined fits): none
    before."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("equations", [])
    return data


@register_migration(23)
def _shared_parameters(data: dict[str, Any]) -> dict[str, Any]:
    """Format 24 lets a curve fit share parameters between its series and compare fits
    (the fit's ``shared``, ``compare`` and ``compare_method`` parameters). A format-23
    fit has none of them, which reads as nothing shared and no comparison, so nothing
    changes; the new number keeps an older Curvis from opening a file whose fits it
    would run differently."""
    return data


@register_migration(24)
def _weighting_and_residual_plots(data: dict[str, Any]) -> dict[str, Any]:
    """Format 25 lets a curve fit weight its points, fit row means and run diagnostics
    (the fit's ``weighting``, ``means``, ``runs_test``, ``replicates_test`` and
    ``residual_normality`` parameters), and adds the residual plot of a fit as a graph.
    A format-24 fit has none of these parameters, which reads as unweighted, every
    replicate a point and no diagnostics, so nothing changes; the new number keeps an
    older Curvis from opening a file whose fits it would run differently."""
    return data


@register_migration(25)
def _interpolated_unknowns(data: dict[str, Any]) -> dict[str, Any]:
    """Format 26 lets a curve fit interpolate unknowns (the fit's ``interpolate``,
    ``interpolation_ci`` and ``extrapolate`` parameters) and adds the 5PL. A format-25 fit
    has none of these parameters, which reads as no interpolation, so nothing changes; the
    new number keeps an older Curvis from opening a file whose fits it would run
    differently."""
    return data


SYMMETRIC_UNTIL_26 = (
    "hill_4pl",
    "hill_3pl",
    "five_pl",
    "biphasic",
    "bell_shaped",
    "exp_association",
    "exp_decay",
    "michaelis_menten",
    "gaussian",
    "user_fit",
)


@register_migration(26)
def _profile_intervals(data: dict[str, Any]) -> dict[str, Any]:
    """Format 27 stores how a curve fit makes its confidence intervals (``intervals``):
    by profile likelihood, the default for new fits, or symmetric, as every fit before.
    It also adds the models of step 9.6, with the radioligand's concentration and Kd of a
    competitive binding fit."""
    document = data.get("document")
    analyses = document.get("analyses") if isinstance(document, dict) else None
    for analysis in analyses if isinstance(analyses, list) else []:
        if not isinstance(analysis, dict) or analysis.get("type") not in SYMMETRIC_UNTIL_26:
            continue
        params = analysis.get("params")
        if isinstance(params, dict):
            params.setdefault("intervals", "symmetric")
    return data


@register_migration(27)
def _legend_labels(data: dict[str, Any]) -> dict[str, Any]:
    """Format 28 stores the names typed for entries of a graph's legend
    (``legend_labels``). A format-27 graph has none: its legend shows the names in the
    table, as before."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict):
            graph.setdefault("legend_labels", [])
    return data


@register_migration(28)
def _annotations(data: dict[str, Any]) -> dict[str, Any]:
    """Format 29 stores the texts, arrows, lines and rectangles drawn over a graph
    (``annotations``), and in a saved style how those of the graph it came from looked. A
    format-28 graph has none."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict):
            graph.setdefault("annotations", [])
    return data


@register_migration(29)
def _lines_and_bands(data: dict[str, Any]) -> dict[str, Any]:
    """Format 30 adds four kinds of annotation: lines and bands across the plot, whose
    points are single values. A format-29 graph has none, so nothing changes; the new
    number keeps builds that do not know them from opening the file."""
    return data


@register_migration(30)
def _second_y_axis(data: dict[str, Any]) -> dict[str, Any]:
    """Format 31 stores a second, right-hand Y axis of XY graphs (``y2_axis``), and the
    one of the two each series is on and each annotation follows (``axis``; only lines and
    bands at Y values can follow the right one). In a format-30 graph that is the left one."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict):
            continue
        graph.setdefault("y2_axis", {})
        for key in ("series", "annotations"):
            items = graph.get(key)
            for item in items if isinstance(items, list) else []:
                if isinstance(item, dict):
                    item.setdefault("axis", "y")
    return data


@register_migration(31)
def _anchored_values(data: dict[str, Any]) -> dict[str, Any]:
    """Format 32 stores the calculated values in the text of an annotation (``inserted``)
    and those a line or band follows (``links``). A format-31 graph has none."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        items = graph.get("annotations") if isinstance(graph, dict) else None
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                item.setdefault("inserted", [])
                item.setdefault("links", [])
    return data


@register_migration(32)
def _linked_constants(data: dict[str, Any]) -> dict[str, Any]:
    """Format 33 stores which result a constant takes its value from (``link``). A
    format-32 constant is a typed number."""
    document = data.get("document")
    constants = document.get("constants") if isinstance(document, dict) else None
    for constant in constants if isinstance(constants, list) else []:
        if isinstance(constant, dict):
            constant.setdefault("link", None)
    return data


@register_migration(33)
def _layouts(data: dict[str, Any]) -> dict[str, Any]:
    """Format 34 stores layouts: pages with several graphs of the project. A format-33
    project has none."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("layouts", [])
    return data


@register_migration(34)
def _images(data: dict[str, Any]) -> dict[str, Any]:
    """Format 35 stores images, and lets a panel of a layout show a part of one
    (``image_id``, ``crop``). In a format-34 project every panel shows a graph."""
    document = data.get("document")
    if not isinstance(document, dict):
        return data
    document.setdefault("images", [])
    layouts = document.get("layouts")
    for layout in layouts if isinstance(layouts, list) else []:
        panels = layout.get("panels") if isinstance(layout, dict) else None
        for panel in panels if isinstance(panels, list) else []:
            if isinstance(panel, dict):
                panel.setdefault("image_id", "")
                panel.setdefault("crop", [0.0, 0.0, 1.0, 1.0])
    return data


@register_migration(35)
def _linked_projects(data: dict[str, Any]) -> dict[str, Any]:
    """Format 36 stores the other projects that graphs were copied from (``linked``), with
    the copied tables. In a format-35 project every graph is of its own tables."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("linked", [])
    return data


@register_migration(36)
def _moved_letters(data: dict[str, Any]) -> dict[str, Any]:
    """Format 37 stores how far the letter of a panel was moved (``letter_x``,
    ``letter_y``). In a format-36 project every letter is in the corner of its panel."""
    document = data.get("document")
    layouts = document.get("layouts") if isinstance(document, dict) else None
    for layout in layouts if isinstance(layouts, list) else []:
        panels = layout.get("panels") if isinstance(layout, dict) else None
        for panel in panels if isinstance(panels, list) else []:
            if isinstance(panel, dict):
                panel.setdefault("letter_x", 0.0)
                panel.setdefault("letter_y", 0.0)
    return data


@register_migration(37)
def _line_style_none(data: dict[str, Any]) -> dict[str, Any]:
    """From format 38, a series with the line style None has no line on any graph. Line and
    interaction graphs drew a solid one until format 37, so theirs becomes Solid."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if not isinstance(graph, dict) or graph.get("variant") not in ("line", "interaction"):
            continue
        series = graph.get("series")
        for s in series if isinstance(series, list) else []:
            if isinstance(s, dict) and s.get("line_style") == "none":
                s["line_style"] = "solid"
    return data


@register_migration(38)
def _column_scatter_clusters(data: dict[str, Any]) -> dict[str, Any]:
    """From format 39, a column scatter can be clustered. One that was a clustered bar graph
    before kept those clusters without drawing them, so they are cleared: it looks as it
    did. The options that format 39 adds are off without a key."""
    document = data.get("document")
    graphs = document.get("graphs") if isinstance(document, dict) else None
    for graph in graphs if isinstance(graphs, list) else []:
        if isinstance(graph, dict) and graph.get("variant") == "column_scatter":
            graph["grouping"] = "none"
    return data


@register_migration(39)
def _line_up_plots(data: dict[str, Any]) -> dict[str, Any]:
    """Format 40 stores which graphs on a layout have their plots lined up with each other
    (``line_up``). None were in format 39."""
    document = data.get("document")
    layouts = document.get("layouts") if isinstance(document, dict) else None
    for layout in layouts if isinstance(layouts, list) else []:
        panels = layout.get("panels") if isinstance(layout, dict) else None
        for panel in panels if isinstance(panels, list) else []:
            if isinstance(panel, dict):
                panel.setdefault("line_up", "")
    return data


@register_migration(40)
def _heat_maps(data: dict[str, Any]) -> dict[str, Any]:
    """Format 41 adds heat maps and correlation matrices, with their options in the
    ``heat_map`` of a graph. Format 40 has none, and a graph without the key gets the
    defaults, which other graph types do not use."""
    return data


@register_migration(41)
def _plates(data: dict[str, Any]) -> dict[str, Any]:
    """Format 42 stores the plate of a table and the plate layouts saved in the project:
    none before. A curve fit that interpolates can multiply by a dilution factor (its
    ``dilution`` parameter); an older fit has none, which reads as no factor."""
    document = data.get("document")
    if isinstance(document, dict):
        document.setdefault("plate_layouts", [])
    return data


# --- save --------------------------------------------------------------------------------


def save(document: Document, path: str | os.PathLike[str]) -> None:
    """Save ``document`` to ``path`` atomically.

    The project is written to a temporary file next to ``path``, synced to disk and then
    renamed over ``path``. If anything fails, ``path`` is left exactly as it was.
    """
    path = Path(path)
    tmp = write_temp(document, path)
    try:
        if path.exists():
            os.chmod(tmp, stat.S_IMODE(path.stat().st_mode))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    fsync_dir(path.parent)


def write_temp(document: Document, path: str | os.PathLike[str]) -> Path:
    """Write ``document`` to a new temporary file next to ``path``, synced to disk, and
    return it; the caller renames it over ``path`` (or deletes it). ``path`` is not
    touched. If writing fails, the temporary file is removed and the error raised."""
    path = Path(path)
    for table in document.all_tables:
        table.check(check_names=document.linked_of(table.id) is None)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    # os.open with 0o666 applies the user's umask, unlike tempfile's 0o600.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o666)
    try:
        with os.fdopen(fd, "wb") as f:
            _write_project(document, f)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def fsync_dir(folder: Path) -> None:
    """Make the rename durable (POSIX only; Windows has no directory handles for this)."""
    if os.name == "nt":
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_project(document: Document, f: BinaryIO) -> None:
    with zipfile.ZipFile(f, "w", allowZip64=True) as zf:
        files = [f"tables/{i}.arrow" for i in range(len(document.all_tables))]
        info = zipfile.ZipInfo(PROJECT_JSON, _ZIP_DATE)
        info.compress_type = zipfile.ZIP_DEFLATED
        text = json.dumps(_project_dict(document, files), ensure_ascii=False, allow_nan=False)
        zf.writestr(info, text.encode("utf-8"))
        for table, name in zip(document.all_tables, files, strict=True):
            _write_table(zf, name, table)
        for image, name in zip(document.images, _image_files(document), strict=True):
            info = zipfile.ZipInfo(name, _ZIP_DATE)
            info.compress_type = zipfile.ZIP_STORED  # these files are compressed already
            zf.writestr(info, image.data)


def _image_files(document: Document) -> list[str]:
    return [f"images/{i}.{image.format.value}" for i, image in enumerate(document.images)]


def _write_table(zf: zipfile.ZipFile, name: str, table: Table) -> None:
    """Write the arrays of ``table`` as an uncompressed Arrow IPC file (fast to open)."""
    arrays = [_to_arrow(c) for c in table.columns]
    names = [c.id for c in table.columns]
    for column in table.columns:
        if column.excluded:
            mask = np.zeros(len(column), dtype=np.bool_)
            mask[sorted(column.excluded)] = True
            arrays.append(pa.array(mask, type=pa.bool_()))
            names.append(column.id + EXCLUDED_SUFFIX)
    batch = pa.record_batch(arrays, names=names)
    sink = pa.BufferOutputStream()
    with pa.ipc.new_file(sink, batch.schema) as writer:
        writer.write_batch(batch)
    info = zipfile.ZipInfo(name, _ZIP_DATE)
    info.compress_type = zipfile.ZIP_STORED
    with zf.open(info, "w", force_zip64=True) as out:
        out.write(memoryview(sink.getvalue()))


def _to_arrow(column: Column) -> pa.Array:
    if column.role.is_numeric:
        return pa.array(column.values, type=pa.float64(), from_pandas=False)
    return pa.array(column.values, type=pa.string())


def _project_dict(document: Document, files: list[str]) -> dict[str, Any]:
    return {
        "format": FORMAT_NAME,
        "schema_version": SCHEMA_VERSION,
        "app_version": __version__,
        "document": {
            "id": document.id,
            "name": document.name,
            "tables": [_table_dict(t, f) for t, f in zip(document.tables, files, strict=False)],
            "constants": [
                {
                    "id": c.id,
                    "name": c.name,
                    "value": None if c.link else c.value,
                    "unit": c.unit,
                    "link": ref_to_json(c.link) if c.link else None,
                }
                for c in document.constants
            ],
            "calculations": [_calculation_dict(c) for c in document.calculations],
            "analyses": [_analysis_dict(a) for a in document.analyses],
            "graphs": [spec_to_json(g) for g in document.graphs],
            "layouts": [layout_to_json(x) for x in document.layouts],
            "images": [
                {**image_to_json(i), "file": f}
                for i, f in zip(document.images, _image_files(document), strict=True)
            ],
            "linked": _linked_list(document, files[len(document.tables) :]),
            "styles": [saved_style_to_json(s) for s in document.styles],
            "plate_layouts": [plate_layout_to_json(x) for x in document.plate_layouts],
            "equations": [equation_to_json(e) for e in document.equations],
            "settings": document.settings,
        },
        "change_log": [
            {
                "timestamp": e.timestamp.isoformat(),
                "command_type": e.command_type,
                "summary": e.summary,
            }
            for e in document.change_log
        ],
    }


def _linked_list(document: Document, files: list[str]) -> list[dict[str, Any]]:
    """The other projects, whose tables are in ``files``."""
    left = iter(files)
    return [
        {
            "id": p.id,
            "name": p.name,
            "path": p.path,
            "stamp": list(p.stamp),
            "tables": [_table_dict(t, next(left)) for t in p.tables],
            "constants": {i: dict(values) for i, values in p.constants.items()},
            "ids": dict(p.ids),
        }
        for p in document.linked
    ]


def _calculation_dict(calculation: Calculation) -> dict[str, Any]:
    pairing = calculation.pairing
    return {
        "id": calculation.id,
        "table_id": calculation.table_id,
        "kind": calculation.kind.value,
        "formula": calculation.formula,
        "params": calculation.params,
        "suffix": calculation.suffix,
        "append_at_end": calculation.append_at_end,
        "pairing": _pairing_dict(pairing),
        "columns": [
            {"column_id": c.column_id, "source_id": c.source_id} for c in calculation.columns
        ],
    }


def _pairing_dict(pairing: Pairing) -> dict[str, Any]:
    return {
        "paired": pairing.paired,
        "a_name": pairing.a_name,
        "b_name": pairing.b_name,
        "a_columns": list(pairing.a_columns),
        "b_columns": list(pairing.b_columns),
    }


def _analysis_dict(analysis: Analysis) -> dict[str, Any]:
    return {
        "id": analysis.id,
        "type": analysis.type,
        "table_id": analysis.table_id,
        "inputs": list(analysis.inputs),
        "params": params_to_json(analysis.params),
        "pairing": None if analysis.pairing is None else _pairing_dict(analysis.pairing),
    }


def _table_dict(table: Table, file: str) -> dict[str, Any]:
    return {
        "id": table.id,
        "name": table.name,
        "n_rows": table.n_rows,
        "file": file,
        "columns": [
            {
                "id": c.id,
                "name": c.name,
                "role": c.role.value,
                "unit": c.unit,
                "group_id": c.group_id,
                "category_id": c.category_id,
            }
            for c in table.columns
        ],
        "replicate_groups": [
            {"id": g.id, "name": g.name, "category_id": g.category_id}
            for g in table.replicate_groups
        ],
        "category_groups": [{"id": g.id, "name": g.name} for g in table.category_groups],
        "category_factor": table.category_factor,
        **({} if table.plate is None else {"plate": plate_to_json(table.plate)}),
    }


# --- load --------------------------------------------------------------------------------


def load(path: str | os.PathLike[str]) -> Document:
    """Open the project at ``path``.

    Raises :class:`CorruptProjectError` if the file is damaged or not a project,
    :class:`NewerVersionError` if it needs a newer Curvis, and ``OSError`` (e.g.
    ``FileNotFoundError``) if it cannot be read at all.
    """
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as zf:
            data = _read_json(zf)
            version = _check_header(data, path)
            if version < SCHEMA_VERSION:
                data = migrate(data)
            return _build_document(zf, data)
    except _ContentError as e:
        raise CorruptProjectError(f"'{path.name}' is damaged and cannot be opened: {e}") from e
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, pa.ArrowException) as e:
        raise CorruptProjectError(
            f"'{path.name}' is damaged or is not a Curvis project ({e})."
        ) from e
    except ValueError as e:  # bad values rejected by the model, bad UTF-8, zlib errors
        raise CorruptProjectError(f"'{path.name}' is damaged and cannot be opened: {e}") from e


class _ContentError(Exception):
    """Internal: the project content does not match the format."""


def _read_json(zf: zipfile.ZipFile) -> Any:
    try:
        raw = zf.read(PROJECT_JSON)
    except KeyError:
        raise _ContentError(f"{PROJECT_JSON} is missing") from None
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except json.JSONDecodeError as e:
        raise _ContentError(f"{PROJECT_JSON} is not valid JSON ({e})") from None


def _reject_constant(name: str) -> None:
    raise _ContentError(f"{PROJECT_JSON} contains {name}, which is not valid JSON")


def _check_header(data: Any, path: Path) -> int:
    obj = _obj(data, PROJECT_JSON)
    if obj.get("format") != FORMAT_NAME:
        raise _ContentError(f"{PROJECT_JSON} is not a Curvis project description")
    version = _int(obj.get("schema_version"), "schema_version")
    if version < 1:
        raise _ContentError(f"schema_version {version} is not valid")
    if version > SCHEMA_VERSION:
        raise NewerVersionError(path, version)
    return version


def _build_document(zf: zipfile.ZipFile, data: dict[str, Any]) -> Document:
    doc_data = _obj(data.get("document"), "document")
    tables = [
        _read_table(zf, t, f"table {i + 1}")
        for i, t in enumerate(_list(doc_data.get("tables"), "tables"))
    ]
    linked = [
        _read_linked(zf, p, f"other project {i + 1}")
        for i, p in enumerate(_list(doc_data.get("linked"), "linked"))
    ]
    _check_unique([p.id for p in linked], "ids of other projects")
    # What analyses and graphs can be of; calculated columns are only in own tables.
    all_tables = [*tables, *(t for p in linked for t in p.tables)]
    _check_unique([t.id for t in all_tables], "table ids")
    if not tables:
        tables.append(Table.blank())  # a project always has at least one table
    constants = [
        _read_constant(c, f"constant {i + 1}")
        for i, c in enumerate(_list(doc_data.get("constants"), "constants"))
    ]
    _check_unique([c.id for c in constants], "constant ids")
    calculations = [
        _read_calculation(c, f"calculation {i + 1}", tables)
        for i, c in enumerate(_list(doc_data.get("calculations"), "calculations"))
    ]
    _check_unique([c.id for c in calculations], "calculation ids")
    _check_unique([o.column_id for c in calculations for o in c.columns], "calculated columns")
    analyses = [
        _read_analysis(a, f"analysis {i + 1}", all_tables)
        for i, a in enumerate(_list(doc_data.get("analyses"), "analyses"))
    ]
    _check_unique([a.id for a in analyses], "analysis ids")
    graphs = [
        _read_graph(g, f"graph {i + 1}", all_tables)
        for i, g in enumerate(_list(doc_data.get("graphs"), "graphs"))
    ]
    _check_unique([g.id for g in graphs], "graph ids")
    images = [
        _read_image(zf, x, f"image {i + 1}")
        for i, x in enumerate(_list(doc_data.get("images"), "images"))
    ]
    _check_unique([i.id for i in images], "image ids")
    layouts = [
        _read_layout(x, f"layout {i + 1}", graphs, images)
        for i, x in enumerate(_list(doc_data.get("layouts"), "layouts"))
    ]
    _check_unique([x.id for x in layouts], "layout ids")
    styles = [
        _read_style(s, f"style {i + 1}")
        for i, s in enumerate(_list(doc_data.get("styles", []), "styles"))
    ]
    _check_unique([s.id for s in styles], "style ids")
    equations = [
        _read_equation(e, f"equation {i + 1}")
        for i, e in enumerate(_list(doc_data.get("equations", []), "equations"))
    ]
    _check_unique([e.id for e in equations], "equation ids")
    plate_layouts = [
        plate_layout_from_json(x) for x in _list(doc_data.get("plate_layouts", []), "plate layouts")
    ]
    _check_unique([x.id for x in plate_layouts], "plate layout ids")
    settings: dict[str, JsonValue] = _obj(doc_data.get("settings"), "settings")
    change_log = ChangeLog()
    for i, e in enumerate(_list(data.get("change_log"), "change_log")):
        change_log.append(_read_log_entry(e, f"change log entry {i + 1}"))
    return Document(
        name=_str(doc_data.get("name"), "document name"),
        tables=tables,
        constants=constants,
        calculations=calculations,
        analyses=analyses,
        graphs=graphs,
        layouts=layouts,
        images=images,
        linked=linked,
        settings=settings,
        styles=styles,
        plate_layouts=plate_layouts,
        equations=equations,
        change_log=change_log,
        id=_str(doc_data.get("id"), "document id"),
    )


def _read_table(zf: zipfile.ZipFile, value: Any, where: str) -> Table:
    obj = _obj(value, where)
    n_rows = _int(obj.get("n_rows"), f"{where} n_rows")
    file = _str(obj.get("file"), f"{where} file")
    columns = [
        _read_column_def(c, f"{where} column {i + 1}")
        for i, c in enumerate(_list(obj.get("columns"), f"{where} columns"))
    ]
    replicate_groups = [
        ReplicateGroup(
            name=_str(g.get("name"), f"{where} group name"),
            category_id=_opt_str(g.get("category_id"), f"{where} group category_id"),
            id=_str(g.get("id"), f"{where} group id"),
        )
        for g in (_obj(x, f"{where} group") for x in _list(obj.get("replicate_groups"), where))
    ]
    category_groups = [
        CategoryGroup(
            name=_str(g.get("name"), f"{where} category name"),
            id=_str(g.get("id"), f"{where} category id"),
        )
        for g in (_obj(x, f"{where} category") for x in _list(obj.get("category_groups"), where))
    ]
    _check_unique([g.id for g in replicate_groups], f"{where} group ids")
    _check_unique([g.id for g in category_groups], f"{where} category ids")
    table = Table(
        name=_str(obj.get("name"), f"{where} name"),
        columns=columns,
        replicate_groups=replicate_groups,
        category_groups=category_groups,
        id=_str(obj.get("id"), f"{where} id"),
        category_factor=_str(obj.get("category_factor"), f"{where} category_factor"),
    )
    _read_arrays(zf, file, table, n_rows)
    if obj.get("plate") is not None:
        table.plate = plate_from_json(obj["plate"])
        ids = filled_ids(table.plate)
        if ids != [c.id for c in table.columns[: len(ids)]]:
            raise _ContentError(f"the plate of table '{table.name}' does not match its columns")
    try:
        table.check(check_names=False)
    except ValueError as e:
        raise _ContentError(str(e)) from None
    # Projects saved before full names ("Male: Control") can hold clashing full names;
    # they open, and fix_name_clashes renames them (see curvis.core.commands).
    error = name_error(table, column_names=name_clashes(table))
    if error is not None:
        raise _ContentError(f"table '{table.name}': {error}")
    return table


def _read_linked(zf: zipfile.ZipFile, value: Any, where: str) -> LinkedProject:
    obj = _obj(value, where)
    stamp = _list(obj.get("stamp"), f"{where} stamp")
    if len(stamp) != 2:
        raise _ContentError(f"{where} stamp is not valid")
    constants: dict[str, dict[str, float]] = {}
    for analysis_id, values in _obj(obj.get("constants"), f"{where} constants").items():
        constants[analysis_id] = {}
        for name, number in _obj(values, f"{where} constants").items():
            if isinstance(number, bool) or not isinstance(number, int | float):
                raise _ContentError(f"{where} constant '{name}' is not a number")
            constants[analysis_id][name] = float(number)
    ids = _obj(obj.get("ids"), f"{where} ids")
    return LinkedProject(
        name=_str(obj.get("name"), f"{where} name"),
        path=_str(obj.get("path"), f"{where} path"),
        stamp=(_int(stamp[0], f"{where} stamp"), _int(stamp[1], f"{where} stamp")),
        tables=tuple(
            _read_table(zf, t, f"{where} table {i + 1}")
            for i, t in enumerate(_list(obj.get("tables"), f"{where} tables"))
        ),
        constants=constants,
        ids={old: _str(new, f"{where} id") for old, new in ids.items()},
        id=_str(obj.get("id"), f"{where} id"),
    )


def _read_column_def(value: Any, where: str) -> Column:
    obj = _obj(value, where)
    role_name = _str(obj.get("role"), f"{where} role")
    try:
        role = ColumnRole(role_name)
    except ValueError:
        raise _ContentError(f"{where} has an unknown role '{role_name}'") from None
    return Column(
        name=_str(obj.get("name"), f"{where} name"),
        role=role,
        unit=_str(obj.get("unit"), f"{where} unit"),
        group_id=_opt_str(obj.get("group_id"), f"{where} group_id"),
        category_id=_opt_str(obj.get("category_id"), f"{where} category_id"),
        id=_str(obj.get("id"), f"{where} id"),
    )


def _read_arrays(zf: zipfile.ZipFile, file: str, table: Table, n_rows: int) -> None:
    """Fill the columns of ``table`` from its Arrow file, checking it matches the JSON."""
    try:
        raw = zf.read(file)
    except KeyError:
        raise _ContentError(f"the data of table '{table.name}' ({file}) is missing") from None
    arrow = pa.ipc.open_file(pa.py_buffer(raw)).read_all()
    n_columns = len(table.columns)
    if arrow.column_names[:n_columns] != [c.id for c in table.columns]:
        raise _ContentError(f"the columns stored for table '{table.name}' do not match")
    masks = _read_masks(arrow, table, n_columns)
    if arrow.num_rows != n_rows:
        raise _ContentError(f"table '{table.name}' should have {n_rows} rows, not {arrow.num_rows}")
    for column, data in zip(table.columns, arrow.columns[:n_columns], strict=True):
        expected = pa.float64() if column.role.is_numeric else pa.string()
        if data.type != expected:
            raise _ContentError(f"column '{column.name}' holds {data.type}, expected {expected}")
        if column.role.is_numeric:
            if data.null_count:
                raise _ContentError(f"numeric column '{column.name}' contains nulls")
            values = np.array(data.to_numpy(), dtype=np.float64, copy=True)
        else:
            values = np.empty(len(data), dtype=object)
            values[:] = data.to_pylist()
        values.flags.writeable = False
        column.values = values
        column.excluded = masks.get(column.id, frozenset())


def _read_masks(arrow: pa.Table, table: Table, n_columns: int) -> dict[str, frozenset[int]]:
    """The excluded rows of each column, from the masks after the table's columns."""
    ids = {c.id for c in table.columns}
    masks: dict[str, frozenset[int]] = {}
    for name, data in zip(arrow.column_names[n_columns:], arrow.columns[n_columns:], strict=True):
        column_id = name.removesuffix(EXCLUDED_SUFFIX)
        if name == column_id or column_id not in ids or column_id in masks:
            raise _ContentError(f"the columns stored for table '{table.name}' do not match")
        if data.type != pa.bool_() or data.null_count:
            raise _ContentError(f"the excluded values of table '{table.name}' are damaged")
        rows = np.flatnonzero(np.asarray(data.to_numpy(zero_copy_only=False), dtype=np.bool_))
        masks[column_id] = frozenset(int(r) for r in rows)
    return masks


def _read_constant(value: Any, where: str) -> ProjectConstant:
    obj = _obj(value, where)
    number, link = obj.get("value"), None
    if obj.get("link") is not None:
        number = math.nan  # it follows a result
        try:
            link = ref_from_json(obj["link"])
        except ValueError:
            raise _ContentError(f"{where} link is not valid") from None
    elif isinstance(number, bool) or not isinstance(number, int | float):
        raise _ContentError(f"{where} value is not a number")
    return ProjectConstant(
        name=_str(obj.get("name"), f"{where} name"),
        value=float(number),
        unit=_str(obj.get("unit"), f"{where} unit"),
        id=_str(obj.get("id"), f"{where} id"),
        link=link,
    )


def _read_calculation(value: Any, where: str, tables: list[Table]) -> Calculation:
    obj = _obj(value, where)
    table_id = _str(obj.get("table_id"), f"{where} table_id")
    table = next((t for t in tables if t.id == table_id), None)
    if table is None:
        raise _ContentError(f"{where} refers to a table that does not exist")
    try:
        kind = CalculationKind(_str(obj.get("kind"), f"{where} kind"))
    except ValueError:
        raise _ContentError(f"{where} has an unknown kind") from None
    pairing = _read_pairing(obj.get("pairing"), where)
    column_ids = {c.id for c in table.columns}
    columns: list[CalculatedColumn] = []
    for i, item in enumerate(_list(obj.get("columns"), f"{where} columns")):
        item_obj = _obj(item, f"{where} column {i + 1}")
        column_id = _str(item_obj.get("column_id"), f"{where} column {i + 1} id")
        if column_id not in column_ids:
            raise _ContentError(f"{where} refers to a column that does not exist")
        source_id = _str(item_obj.get("source_id"), f"{where} column {i + 1} source")
        columns.append(CalculatedColumn(column_id, source_id))
    return Calculation(
        table_id=table_id,
        formula=_str(obj.get("formula"), f"{where} formula"),
        pairing=pairing,
        kind=kind,
        params=_obj(obj.get("params"), f"{where} params"),
        suffix=_str(obj.get("suffix"), f"{where} suffix"),
        append_at_end=_bool(obj.get("append_at_end"), f"{where} append_at_end"),
        columns=tuple(columns),
        id=_str(obj.get("id"), f"{where} id"),
    )


def _read_pairing(value: Any, where: str) -> Pairing:
    pairing_obj = _obj(value, f"{where} pairing")
    return Pairing(
        a_columns=tuple(_str_list(pairing_obj.get("a_columns"), f"{where} role A columns")),
        b_columns=tuple(_str_list(pairing_obj.get("b_columns"), f"{where} role B columns")),
        paired=_bool(pairing_obj.get("paired"), f"{where} paired"),
        a_name=_str(pairing_obj.get("a_name"), f"{where} role A name"),
        b_name=_str(pairing_obj.get("b_name"), f"{where} role B name"),
    )


def _read_analysis(value: Any, where: str, tables: list[Table]) -> Analysis:
    obj = _obj(value, where)
    table_id = _str(obj.get("table_id"), f"{where} table_id")
    if not any(t.id == table_id for t in tables):
        raise _ContentError(f"{where} refers to a table that does not exist")
    type_id = _str(obj.get("type"), f"{where} type")
    try:
        analysis_type = analysis_base.get(type_id)
    except KeyError:
        raise _ContentError(f"{where} is of an unknown type '{type_id}'") from None
    try:
        params = params_from_json(analysis_type.params_type, _obj(obj.get("params"), where))
    except ValueError as e:
        raise _ContentError(f"{where}: {e}") from None
    raw_pairing = obj.get("pairing")
    return Analysis(
        type=type_id,
        table_id=table_id,
        inputs=tuple(_str_list(obj.get("inputs"), f"{where} inputs")),
        params=params,
        pairing=None if raw_pairing is None else _read_pairing(raw_pairing, where),
        id=_str(obj.get("id"), f"{where} id"),
    )


def _read_graph(value: Any, where: str, tables: list[Table]) -> ChartSpec:
    try:
        graph = spec_from_json(value)
    except ValueError as e:
        raise _ContentError(f"{where}: {e}") from None
    if not any(t.id == graph.table_id for t in tables):
        raise _ContentError(f"{where} refers to a table that does not exist")
    return graph


def _read_image(zf: zipfile.ZipFile, value: Any, where: str) -> ProjectImage:
    file = _str(_obj(value, where).get("file"), f"{where} file")
    try:
        data = zf.read(file)
    except KeyError:
        raise _ContentError(f"the file of {where} ({file}) is missing") from None
    try:
        return image_from_json(value, data)
    except ValueError as e:
        raise _ContentError(f"{where}: {e}") from None


def _read_layout(
    value: Any, where: str, graphs: list[ChartSpec], images: list[ProjectImage]
) -> LayoutSpec:
    try:
        layout = layout_from_json(value)
    except ValueError as e:
        raise _ContentError(f"{where}: {e}") from None
    known = {g.id for g in graphs}
    if any(graph_id not in known for graph_id in layout.graph_ids):
        raise _ContentError(f"{where} shows a graph that does not exist")
    if not {i.id for i in images}.issuperset(layout.image_ids):
        raise _ContentError(f"{where} shows an image that does not exist")
    return layout


def _read_style(value: Any, where: str) -> SavedStyle:
    try:
        return saved_style_from_json(value)
    except ValueError as e:
        raise _ContentError(f"{where}: {e}") from None


def _read_equation(value: Any, where: str) -> UserEquation:
    try:
        return equation_from_json(value)
    except ValueError as e:
        raise _ContentError(f"{where}: {e}") from None


def _read_log_entry(value: Any, where: str) -> ChangeLogEntry:
    obj = _obj(value, where)
    return ChangeLogEntry(
        timestamp=datetime.fromisoformat(_str(obj.get("timestamp"), f"{where} timestamp")),
        command_type=_str(obj.get("command_type"), f"{where} command_type"),
        summary=_str(obj.get("summary"), f"{where} summary"),
    )


# --- JSON shape checks ---------------------------------------------------------------------


def _obj(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _ContentError(f"{where} is missing or not an object")
    return value


def _list(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise _ContentError(f"{where} is missing or not a list")
    return value


def _str(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise _ContentError(f"{where} is missing or not text")
    return value


def _opt_str(value: Any, where: str) -> str | None:
    return None if value is None else _str(value, where)


def _str_list(value: Any, where: str) -> list[str]:
    return [_str(v, where) for v in _list(value, where)]


def _bool(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise _ContentError(f"{where} is missing or not true/false")
    return value


def _int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ContentError(f"{where} is missing or not a whole number")
    return value


def _check_unique(ids: list[str], what: str) -> None:
    if len(set(ids)) != len(ids):
        raise _ContentError(f"duplicate {what}")
