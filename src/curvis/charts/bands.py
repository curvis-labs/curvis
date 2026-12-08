"""Shaded bands of XY graphs as polygons that both renderers draw.

An error band (SPEC.md, Graphs: error bands) runs from the lower to the upper end of
each point's error bar, joined point to point in the order the line joins them. It has
a gap at a point without an error bar, and on a broken X axis it is cut at the gap, as
the line is. :func:`error_band` gives the polygons in the coordinates the renderers draw
(plot coordinates, or display coordinates on a broken axis); the Graph panel and the
export only fill them, so the two cannot differ.

Pure: no Qt and no Matplotlib.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from curvis.charts.axes import AxesLayout
from curvis.charts.breaks import cut_x
from curvis.charts.data import XYSeriesData

type FloatArray = npt.NDArray[np.float64]
type Polygon = tuple[FloatArray, FloatArray]
"""The corners of a closed polygon: (xs, ys)."""


def band_edges(series: XYSeriesData) -> tuple[FloatArray, FloatArray]:
    """The lower and upper edge of the error band of ``series`` at each point (NaN
    where the point has no error bar). A side the error bars do not reach (direction
    Above or Below) is the point itself."""
    has_low, has_high = np.isfinite(series.err_low), np.isfinite(series.err_high)
    some = has_low | has_high
    low = np.where(has_low, series.py - np.where(has_low, series.err_low, 0.0), series.py)
    high = np.where(has_high, series.py + np.where(has_high, series.err_high, 0.0), series.py)
    return np.where(some, low, np.nan), np.where(some, high, np.nan)


def band_polygons(
    x: FloatArray, low: FloatArray, high: FloatArray, layout: AxesLayout | None = None
) -> list[Polygon]:
    """The band between ``low`` and ``high`` along ``x`` as polygons: one for each run of
    neighbouring points that all have both edges, cut at the gap of a broken X axis.
    A run of one point has no width and gives none."""
    x, low, high = (np.asarray(v, dtype=np.float64) for v in (x, low, high))
    ok = np.isfinite(x) & np.isfinite(low) & np.isfinite(high)
    polygons: list[Polygon] = []
    for run in _runs(ok):
        xs, lows, highs = x[run], low[run], high[run]
        if layout is not None and layout.x.warp is not None:
            # Both edges have the same X, so they are cut at the same places. Across a
            # Y break the band is clamped to the sides of the gap, as fit and survival
            # bands are.
            cx, clow = cut_x(xs, lows, layout)
            _cx, chigh = cut_x(xs, highs, layout)
            pieces = _split(cx, clow, chigh)
        else:
            pieces = [(xs, lows, highs)]
        for px, plow, phigh in pieces:
            if len(px) >= 2:
                polygons.append(
                    (np.concatenate([px, px[::-1]]), np.concatenate([phigh, plow[::-1]]))
                )
    return polygons


def error_band(series: XYSeriesData, layout: AxesLayout | None = None) -> list[Polygon]:
    """The error band of ``series`` as polygons (see :func:`band_polygons`)."""
    low, high = band_edges(series)
    return band_polygons(series.px, low, high, layout)


def band_outline(polygons: list[Polygon]) -> tuple[FloatArray, FloatArray]:
    """The polygons as one line broken by NaN (their outlines), e.g. for the legend's
    test of what a corner covers."""
    if not polygons:
        return np.empty(0), np.empty(0)
    gap = np.array([np.nan])
    xs = np.concatenate([part for p in polygons for part in (p[0], p[0][:1], gap)])
    ys = np.concatenate([part for p in polygons for part in (p[1], p[1][:1], gap)])
    return xs, ys


def _runs(ok: npt.NDArray[np.bool_]) -> list[npt.NDArray[np.int64]]:
    """Index arrays of the runs of True in ``ok``."""
    runs: list[npt.NDArray[np.int64]] = []
    start = None
    for i, value in enumerate(ok):
        if value and start is None:
            start = i
        elif not value and start is not None:
            runs.append(np.arange(start, i, dtype=np.int64))
            start = None
    if start is not None:
        runs.append(np.arange(start, len(ok), dtype=np.int64))
    return runs


def _split(x: FloatArray, low: FloatArray, high: FloatArray) -> list[tuple[FloatArray, ...]]:
    """The pieces of a band whose edges are lines broken by NaN at the same places."""
    finite = np.isfinite(x) & np.isfinite(low) & np.isfinite(high)
    return [(x[run], low[run], high[run]) for run in _runs(finite)]


__all__ = ("band_edges", "band_outline", "band_polygons", "error_band")
