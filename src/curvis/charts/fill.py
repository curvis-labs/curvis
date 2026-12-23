"""The fill between an XY series' line and a baseline, as polygons both renderers draw.

The fill (SPEC.md, Graphs: fill to a baseline) follows the drawn line: the points joined
in the order the line joins them, with a gap where a point is missing. Where the line
crosses the baseline it is split at the crossing, with the crossing code of the area
under the curve analysis (:func:`curvis.analysis.area.pieces`), so the colour changes
exactly at the baseline. The crossing is found on the drawn line: in plot coordinates
(log10 on a log Y axis), or display coordinates on a broken axis.

Pure: no Qt and no Matplotlib.
"""

from __future__ import annotations

import math

import numpy as np

from curvis.analysis.area import pieces
from curvis.charts.axes import AxesLayout
from curvis.charts.bands import FloatArray, Polygon, _runs, band_polygons
from curvis.charts.data import XYSeriesData
from curvis.charts.spec import ChartSpec, Scale, SeriesSpec


def fill_baseline(spec: ChartSpec, style: SeriesSpec, layout: AxesLayout | None = None) -> float:
    """The baseline of ``style``'s fill in plot coordinates (log10 on a log Y axis; NaN
    when a log axis cannot draw it); with ``layout``, those both renderers draw in, also
    for a series on the right-hand Y axis."""
    b = style.fill.baseline
    if spec.y_axis_of(style).scale is Scale.LOG:
        b = math.log10(b) if b > 0 else math.nan
    if layout is not None and style.source in layout.right:
        b = float(layout.to_left(np.array([b]))[0])
    return b


def split_at_baseline(
    x: FloatArray, y: FloatArray, baseline: float
) -> tuple[FloatArray, FloatArray]:
    """The line through ``x``, ``y`` (NaN: a gap) with a point added on the baseline
    wherever it crosses it. Gaps stay as NaN."""
    x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    ok = np.isfinite(x) & np.isfinite(y)
    gap = np.array([np.nan])
    xs: list[FloatArray] = []
    ys: list[FloatArray] = []
    for run in _runs(ok):
        if xs:
            xs.append(gap)
            ys.append(gap)
        if len(run) < 2:
            xs.append(x[run])
            ys.append(y[run])
            continue
        p = pieces(x[run], y[run] - baseline)
        xs.append(np.concatenate([p.x0, p.x1[-1:]]))
        d = np.concatenate([p.d0, p.d1[-1:]])
        # On the baseline exactly where the line crosses it.
        ys.append(np.where(d == 0, baseline, d + baseline))
    if not xs:
        return np.empty(0), np.empty(0)
    return np.concatenate(xs), np.concatenate(ys)


def fill_polygons(
    series: XYSeriesData, baseline: float, layout: AxesLayout | None = None
) -> tuple[list[Polygon], list[Polygon]]:
    """The fill between ``series``' line and ``baseline`` (plot coordinates) as polygons
    above and below the baseline. ``series`` is in the coordinates the renderers draw
    (see :func:`curvis.charts.bands.error_band`); on a broken Y axis the baseline is
    moved the same way, to the nearer side of the gap when it falls in it. ``layout`` is
    the axes of the series (:meth:`AxesLayout.of`)."""
    if not math.isfinite(baseline):
        return [], []
    if layout is not None and layout.y.warp is not None:
        baseline = float(layout.y.warp.clamped(np.array([baseline]))[0])
    x, y = split_at_baseline(series.px, series.py, baseline)
    with np.errstate(invalid="ignore"):
        up = y >= baseline
        down = y <= baseline
    above = band_polygons(x, np.where(up, baseline, np.nan), np.where(up, y, np.nan), layout)
    below = band_polygons(x, np.where(down, y, np.nan), np.where(down, baseline, np.nan), layout)
    # On a right-hand axis that runs the other way, larger values are drawn below.
    return (below, above) if layout is not None and layout.flipped else (above, below)


def polygon_area(polygon: Polygon) -> float:
    """The area of a closed polygon (shoelace formula), always ≥ 0."""
    xs, ys = polygon
    return float(abs(np.dot(xs, np.roll(ys, -1)) - np.dot(ys, np.roll(xs, -1))) / 2)


__all__ = ("fill_baseline", "fill_polygons", "polygon_area", "split_at_baseline")
