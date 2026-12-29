"""A graph's data and marks on broken axes (SPEC.md, Graphs: axis breaks).

When an axis of the layout has a break (:attr:`AxisLayout.warp`), both renderers draw
display coordinates (curvis.charts.warp):

- :func:`warp_data` maps the coordinates of XY points, fitted curves and survival
  curves; a point in the skipped range becomes NaN, so it is not drawn;
- :func:`cut` breaks a line (in display coordinates) where it crosses a gap: it ends at
  one side of the gap and starts again at the other;
- :func:`warp_marks` maps the marks of a bar-family graph: a bar or an error bar that
  crosses the gap is cut in two, a shape's corners in the skipped range go to the
  nearer side of the gap, and points in it are left out.

Series on a second, right-hand Y axis are first put on the left one's coordinates
(:func:`on_left_scale`), so every line, band and hit test of a renderer works on one plot.

Without a break each returns what it was given, so graphs without one are drawn as
before.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from curvis.charts.axes import AxesLayout
from curvis.charts.data import ChartData, CurveData, SurvivalCurveData, XYSeriesData
from curvis.charts.marks import Hit, Label, Lines, Marks, Point, Points, Polygon, Rect
from curvis.charts.warp import FloatArray, Warp


def has_break(layout: AxesLayout) -> bool:
    axes = (layout.x, layout.y, layout.y2)
    return any(axis is not None and axis.warp is not None for axis in axes)


def on_left_scale(data: ChartData, layout: AxesLayout) -> ChartData:
    """``data`` with the series and fitted curves on the right-hand Y axis in the plot
    coordinates of the left one (:meth:`AxesLayout.to_left`), before any break."""
    if layout.y2 is None:
        return data
    return replace(
        data,
        xy=tuple(_series_to_left(s, layout) if s.source in layout.right else s for s in data.xy),
        curves=tuple(
            _curve_to_left(c, layout) if c.series_source in layout.right else c for c in data.curves
        ),
    )


def _series_to_left(s: XYSeriesData, layout: AxesLayout) -> XYSeriesData:
    py = layout.to_left(s.py)
    low = layout.to_left(s.py - s.err_low) - py
    high = layout.to_left(s.py + s.err_high) - py
    # Where the axes run opposite ways, the larger end is the lower one.
    flipped = layout.of(s.source).flipped
    err_low, err_high = (-high, low) if flipped else (-low, high)
    dots_y = None if s.dots_y is None else layout.to_left(s.dots_y)
    return replace(s, py=py, err_low=err_low, err_high=err_high, dots_y=dots_y)


def _curve_to_left(c: CurveData, layout: AxesLayout) -> CurveData:
    low, high = layout.to_left(c.low), layout.to_left(c.high)
    if layout.of(c.series_source).flipped:
        low, high = high, low
    return replace(c, py=layout.to_left(c.py), low=low, high=high)


def _map(warp: Warp | None, v: FloatArray) -> FloatArray:
    return v if warp is None else warp.values(v)


def _ends(warp: Warp | None, base: FloatArray, size: FloatArray) -> FloatArray:
    """The display length from ``base`` to ``base + size`` (an error bar's half)."""
    if warp is None:
        return size
    return warp.clamped(base + size) - warp.values(base)


def warp_data(data: ChartData, layout: AxesLayout) -> ChartData:
    """``data`` with the coordinates it draws in display coordinates, those on the
    right-hand Y axis among them (:func:`on_left_scale`)."""
    data = on_left_scale(data, layout)
    if not has_break(layout):
        return data
    wx, wy = layout.x.warp, layout.y.warp
    xy = tuple(_warp_series(s, wx, layout.of(s.source).y.warp) for s in data.xy)
    curves = tuple(_warp_curve(c, wx, layout.of(c.series_source).y.warp) for c in data.curves)
    survival = tuple(_warp_survival(c, wx, wy) for c in data.survival)
    return replace(data, xy=xy, curves=curves, survival=survival)


def _warp_series(s: XYSeriesData, wx: Warp | None, wy: Warp | None) -> XYSeriesData:
    return replace(
        s,
        px=_map(wx, s.px),
        py=_map(wy, s.py),
        dots_x=None if s.dots_x is None else _map(wx, s.dots_x),
        dots_y=None if s.dots_y is None else _map(wy, s.dots_y),
        # Error bars as display lengths from the point: an end in the skipped range goes
        # to the nearer side of the gap, and a bar that crosses the gap is cut (cut).
        err_low=-_ends(wy, s.py, -s.err_low),
        err_high=_ends(wy, s.py, s.err_high),
    )


def _warp_curve(c: CurveData, wx: Warp | None, wy: Warp | None) -> CurveData:
    clamp = (lambda v: v) if wy is None else wy.clamped
    return replace(c, px=_map(wx, c.px), py=_map(wy, c.py), low=clamp(c.low), high=clamp(c.high))


def _warp_survival(c: SurvivalCurveData, wx: Warp | None, wy: Warp | None) -> SurvivalCurveData:
    clamp = (lambda v: v) if wy is None else wy.clamped
    return replace(
        c,
        px=_map(wx, c.px),
        py=_map(wy, c.py),
        low=clamp(c.low),
        high=clamp(c.high),
        censor_px=_map(wx, c.censor_px),
        censor_py=_map(wy, c.censor_py),
    )


# --- error bars -------------------------------------------------------------------------


def error_lines(series: XYSeriesData, cap: float) -> tuple[FloatArray, FloatArray]:
    """The error bars of ``series`` as one line broken by NaN: per point, the vertical
    bar and a cap at each end it reaches (none where ``cap`` is 0)."""
    has_low, has_high = np.isfinite(series.err_low), np.isfinite(series.err_high)
    low = np.where(has_low, series.err_low, 0.0)
    high = np.where(has_high, series.err_high, 0.0)
    keep = has_low | has_high
    x, y = series.px[keep], series.py[keep]
    top, bottom = y + high[keep], y - low[keep]
    half = cap / 2
    gap = np.full(len(x), np.nan)
    columns_x, columns_y = [x, x, gap], [bottom, top, gap]
    if cap > 0:
        # A cap is NaN (not drawn) at an end the bar does not reach.
        top_cap = np.where(has_high[keep], top, np.nan)
        bottom_cap = np.where(has_low[keep], bottom, np.nan)
        columns_x += [x - half, x + half, gap, x - half, x + half, gap]
        columns_y += [top_cap, top_cap, gap, bottom_cap, bottom_cap, gap]
    # Per point: bar (2 vertices), gap, top cap (2), gap, bottom cap (2), gap.
    return np.column_stack(columns_x).ravel(), np.column_stack(columns_y).ravel()


# --- cutting lines -----------------------------------------------------------------------


def cut(xs: FloatArray, ys: FloatArray, layout: AxesLayout) -> tuple[FloatArray, FloatArray]:
    """The line through ``xs``, ``ys`` (display coordinates, NaN between pieces) with
    each piece that crosses a gap of the layout broken there."""
    xs, ys = np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64)
    if layout.x.warp is not None:
        xs, ys = _cut_along(xs, ys, layout.x.warp.gap)
    if layout.y.warp is not None:
        ys, xs = _cut_along(ys, xs, layout.y.warp.gap)
    return xs, ys


def cut_x(xs: FloatArray, ys: FloatArray, layout: AxesLayout) -> tuple[FloatArray, FloatArray]:
    """Like :func:`cut`, but only at the gap of a broken X axis."""
    xs, ys = np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64)
    if layout.x.warp is None:
        return xs, ys
    return _cut_along(xs, ys, layout.x.warp.gap)


def _cut_along(
    a: FloatArray, b: FloatArray, gap: tuple[float, float]
) -> tuple[FloatArray, FloatArray]:
    """Cut the line (``a`` along the broken axis, ``b`` across it) at ``gap``."""
    g0, g1 = gap
    with np.errstate(invalid="ignore"):
        side = np.where(a <= g0, -1, np.where(a >= g1, 1, 0))
    side = np.where(np.isfinite(a) & np.isfinite(b), side, 2)  # 2: no point (a break)
    crossing = (side[:-1] != side[1:]) & (side[:-1] != 2) & (side[1:] != 2)
    if not np.any(crossing) and not np.any(side == 0):
        return a, b
    out_a: list[float] = []
    out_b: list[float] = []
    for i in range(len(a)):
        if side[i] == 0:
            out_a.append(np.nan)
            out_b.append(np.nan)
        else:
            out_a.append(float(a[i]))
            out_b.append(float(b[i]))
        if i + 1 < len(a) and crossing[i]:
            here, there = int(side[i]), int(side[i + 1])
            if here != 0:
                edge = g0 if here < 0 else g1
                out_a.append(edge)
                out_b.append(_across(a[i], b[i], a[i + 1], b[i + 1], edge))
            out_a.append(np.nan)
            out_b.append(np.nan)
            if there != 0:
                edge = g0 if there < 0 else g1
                out_a.append(edge)
                out_b.append(_across(a[i], b[i], a[i + 1], b[i + 1], edge))
    return np.asarray(out_a, dtype=np.float64), np.asarray(out_b, dtype=np.float64)


def _across(a0: float, b0: float, a1: float, b1: float, at: float) -> float:
    """Where the segment from (a0, b0) to (a1, b1) is when it is at ``at`` along."""
    if a1 == a0:
        return float(b0)
    return float(b0 + (b1 - b0) * (at - a0) / (a1 - a0))


# --- marks -------------------------------------------------------------------------------


def warp_marks(marks: Marks, layout: AxesLayout) -> Marks:
    """``marks`` (in plot coordinates) in display coordinates."""
    wx, wy = layout.x.warp, layout.y.warp
    if wx is None and wy is None:
        return marks
    shapes: list[Rect | Polygon] = []
    for shape in marks.shapes:
        if isinstance(shape, Rect):
            shapes += _warp_rect(shape, wx, wy)
        else:
            xs = shape.xs if wx is None else wx.clamped(shape.xs)
            ys = shape.ys if wy is None else wy.clamped(shape.ys)
            shapes.append(replace(shape, xs=xs, ys=ys))
    return Marks(
        shapes=shapes,
        lines=[_warp_lines(lines, layout) for lines in marks.lines],
        points=[_warp_points(p, wx, wy) for p in marks.points],
        over=[_warp_lines(lines, layout) for lines in marks.over],
        labels=[_warp_label(label, wx, wy) for label in marks.labels],
        legend=marks.legend,
        hits=[_warp_hit(hit, wx, wy) for hit in marks.hits],
    )


def _pieces(lo: float, hi: float, warp: Warp | None) -> list[tuple[float, float]]:
    """The parts of the interval ``lo``–``hi`` that show, in display coordinates."""
    if warp is None:
        return [(lo, hi)]
    a, b = min(lo, hi), max(lo, hi)
    found: list[tuple[float, float]] = []
    if a <= warp.start:
        found.append((warp.value(a), warp.value(min(b, warp.start))))
    if b >= warp.end:
        found.append((warp.value(max(a, warp.end)), warp.value(b)))
    if lo > hi:
        found = [(q, p) for p, q in reversed(found)]
    return found


def _warp_rect(rect: Rect, wx: Warp | None, wy: Warp | None) -> list[Rect]:
    """A bar in display coordinates: in two where it crosses the gap."""
    return [
        replace(rect, x0=x0, x1=x1, y0=y0, y1=y1)
        for x0, x1 in _pieces(rect.x0, rect.x1, wx)
        for y0, y1 in _pieces(rect.y0, rect.y1, wy)
    ]


def _warp_lines(lines: Lines, layout: AxesLayout) -> Lines:
    wx, wy = layout.x.warp, layout.y.warp
    segments: list[tuple[Point, Point]] = []
    for (x0, y0), (x1, y1) in lines.segments:
        xs = np.array([x0, x1]) if wx is None else wx.clamped([x0, x1])
        ys = np.array([y0, y1]) if wy is None else wy.clamped([y0, y1])
        cx, cy = cut(xs, ys, layout)
        for i in range(len(cx) - 1):
            pair = (cx[i], cy[i], cx[i + 1], cy[i + 1])
            if all(np.isfinite(pair)):
                segments.append(((pair[0], pair[1]), (pair[2], pair[3])))
    return replace(lines, segments=tuple(segments))


def _warp_points(points: Points, wx: Warp | None, wy: Warp | None) -> Points:
    xs, ys = _map(wx, points.xs), _map(wy, points.ys)
    keep = np.isfinite(xs) & np.isfinite(ys)
    return replace(points, xs=xs[keep], ys=ys[keep])


def _warp_label(label: Label, wx: Warp | None, wy: Warp | None) -> Label:
    x = label.x if wx is None else float(wx.clamped(label.x))
    y = label.y if wy is None else float(wy.clamped(label.y))
    return replace(label, x=x, y=y)


def _warp_hit(hit: Hit, wx: Warp | None, wy: Warp | None) -> Hit:
    x0, x1 = (hit.x0, hit.x1) if wx is None else wx.clamped([hit.x0, hit.x1])
    y0, y1 = (hit.y0, hit.y1) if wy is None else wy.clamped([hit.y0, hit.y1])
    return replace(hit, x0=float(x0), x1=float(x1), y0=float(y0), y1=float(y1))


__all__ = ("cut", "cut_x", "error_lines", "has_break", "on_left_scale", "warp_data", "warp_marks")
