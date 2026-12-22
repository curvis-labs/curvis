"""Weighting, fitting row means and fit diagnostics in the curve-fit analyses (step 9.4).

Every curve fit with parameters has, in the advanced part of its options:

- ``weighting`` (:class:`~curvis.analysis.fit.weighting.Weighting`, default none);
- ``means``: fit the mean of each row instead of each replicate;
- ``runs_test``, ``replicates_test``, ``residual_normality``: the diagnostics to report.

This module reads them, makes the points of each series, wraps the fits so that they
are weighted, and lays out the residuals and diagnostics.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from curvis.analysis.base import AnalysisError, AnalysisInputs, Params
from curvis.analysis.fit.engine import Constraints, FitModel, NonlinearFit
from curvis.analysis.fit.global_fit import Fitter, GlobalFit, automatic_starts, fit_global
from curvis.analysis.fit.points import Points, XRange
from curvis.analysis.fit.weighting import (
    Diagnostics,
    PointTable,
    Weighting,
    curve_weights,
    fit_diagnostics,
    fit_weighted,
    fixed_weights,
    table_points,
    weighable,
)
from curvis.analysis.result import Cell, Kind, ResultColumn, ResultTable, SeriesResiduals

type FloatArray = npt.NDArray[np.float64]

WEIGHTING_CHOICES = tuple((w.value, w.label) for w in Weighting)
ALPHA = 0.05


@dataclass(frozen=True)
class FitOptions:
    weighting: Weighting = Weighting.NONE
    means: bool = False
    runs: bool = False
    replicates: bool = False
    normality: bool = False

    @property
    def weighted(self) -> bool:
        return self.weighting is not Weighting.NONE

    @property
    def diagnostics(self) -> bool:
        return self.runs or self.replicates or self.normality


def read_options(params: Params) -> FitOptions:
    text = str(getattr(params, "weighting", Weighting.NONE.value))
    try:
        weighting = Weighting(text)
    except ValueError:
        raise AnalysisError(f"Curvis has no weighting {text!r}.") from None
    return FitOptions(
        weighting,
        bool(getattr(params, "means", False)),
        bool(getattr(params, "runs_test", False)),
        bool(getattr(params, "replicates_test", False)),
        bool(getattr(params, "residual_normality", False)),
    )


def series_tables(
    inputs: AnalysisInputs,
    x: FloatArray,
    xr: XRange,
    options: FitOptions,
    *,
    log_x: bool = False,
    x_is_log: bool = False,
) -> tuple[list[PointTable], list[int]]:
    """The points of each series and how many of each could not be weighted."""
    tables, left_out = [], []
    for s in inputs.series:
        t = table_points(
            x, s.columns, xr, error=s.error, means=options.means, log_x=log_x,
            x_is_log=x_is_log, sd=options.weighting is Weighting.SD2,
        )  # fmt: skip
        t, dropped = weighable(options.weighting, t)
        tables.append(t)
        left_out.append(dropped)
    return tables, left_out


type GlobalCall = Callable[
    [Sequence[str], Sequence[FloatArray], Sequence[FloatArray] | None, bool], GlobalFit
]
"""Fits a global model: (shared, starts, weights, only those starts) -> the fit. Without
``only``, the model's automatic starts come first and ``starts`` are tried after them."""


def weighted_fitter(call: GlobalCall, weighting: Weighting, tables: Sequence[PointTable]) -> Fitter:
    """A :data:`~curvis.analysis.fit.global_fit.Fitter` (for shared parameters and
    comparisons) whose fits are weighted."""

    def fitter(shared: Sequence[str], extra: Sequence[FloatArray]) -> GlobalFit:
        def fit(weights: Sequence[FloatArray] | None, starts: Sequence[FloatArray]) -> GlobalFit:
            if starts:
                return call(shared, starts, weights, True)
            return call(shared, extra, weights, False)

        return fit_weighted(fit, weighting, tables).fit

    return fitter


def fit_each(
    calls: Callable[[Sequence[int]], GlobalCall],
    weighting: Weighting,
    tables: Sequence[PointTable],
) -> list[NonlinearFit]:
    """Each series fitted on its own with weights: ``calls([s])`` fits series ``s``."""
    out = []
    for s, t in enumerate(tables):
        fitter = weighted_fitter(calls([s]), weighting, [t])
        out.append(fitter((), ()).series[0])
    return out


type Predict = Callable[[FloatArray], FloatArray]
"""A fitted curve on the model's X scale."""


@dataclass(frozen=True)
class SeriesFit:
    """What the residuals and diagnostics need of one series' fit: its curve (None
    without a fit) and the number of values it estimated."""

    predict: Predict | None
    fitted_values: int


def series_fit(fit: NonlinearFit) -> SeriesFit:
    return SeriesFit(fit.predict if fit.ok else None, int(sum(fit.free)))


def final_weights(
    weighting: Weighting, tables: Sequence[PointTable], fits: Sequence[SeriesFit]
) -> list[FloatArray]:
    """The weights of each series' points in its fit (for 1/Y and 1/Y², those of the
    fitted curve)."""
    out = []
    for t, f in zip(tables, fits, strict=True):
        if weighting.from_curve and f.predict is not None:
            out.append(curve_weights(weighting, f.predict(t.points.x)))
        else:
            out.append(fixed_weights(weighting, t))
    return out


def notes(options: FitOptions, left_out: Sequence[int], names: Sequence[str]) -> list[str]:
    out = []
    if options.means:
        out.append("Each row's mean was fitted as one point.")
    if options.weighted:
        how = {
            Weighting.Y: "1/Y, Y being the fitted curve's value at the point",
            Weighting.Y2: (
                "1/Y² (relative weighting), Y being the fitted curve's value at the point"
            ),
            Weighting.X: "1/X",
            Weighting.X2: "1/X²",
            Weighting.SD2: "1/SD², the SD of each row",
        }[options.weighting]
        out.append(f"Weighted by {how}: R², Sy.x and the sums of squares are weighted.")
    why = {
        Weighting.X: "X is 0",
        Weighting.X2: "X is 0",
        Weighting.SD2: "their row has no SD (one value) or an SD of 0",
    }.get(options.weighting, "")
    for name, n in zip(names, left_out, strict=True):
        if n:
            s = "s" if n != 1 else ""
            out.append(f"{name}: {n} point{s} left out because {why}, so they cannot be weighted.")
    return out


# --- residuals and diagnostics ---------------------------------------------------------------


def residuals(
    tables: Sequence[PointTable],
    fits: Sequence[SeriesFit],
    weights: Sequence[FloatArray],
    ids: Sequence[str],
    names: Sequence[str],
    weighted: bool = False,
) -> tuple[SeriesResiduals, ...]:
    out = []
    for t, f, w, sid, name in zip(tables, fits, weights, ids, names, strict=True):
        if f.predict is None:
            continue
        fitted = f.predict(t.points.x)
        r = t.points.y - fitted
        out.append(
            SeriesResiduals(
                sid,
                name,
                tuple(t.x_column.tolist()),
                tuple(t.points.y.tolist()),
                tuple(np.asarray(fitted, dtype=np.float64).tolist()),
                tuple(r.tolist()),
                tuple((np.sqrt(w) * r).tolist()),
                tuple(t.row.tolist()),
                weighted,
            )
        )
    return tuple(out)


@dataclass(frozen=True)
class DiagnosticsLayout:
    tables: tuple[ResultTable, ...]
    warnings: tuple[str, ...]


def _short(name: str) -> str:
    return name.split(" (")[0].removesuffix(" omnibus")


def diagnostics(
    options: FitOptions,
    tables: Sequence[PointTable],
    fits: Sequence[SeriesFit],
    weights: Sequence[FloatArray],
    names: Sequence[str],
    joint: int | None = None,
) -> DiagnosticsLayout:
    """The diagnostics tables, one row per series. With a global fit (``joint``: the
    number of values it estimated, every series together) the replicates and normality
    tests are of the whole fit (one row, "All series")."""
    if not options.diagnostics:
        return DiagnosticsLayout((), ())
    from curvis.analysis.compare.common import number
    from curvis.analysis.result import p_marker

    ok = [f.predict is not None and t.n > 0 for f, t in zip(fits, tables, strict=True)]
    per_series: list[Diagnostics | None] = []
    for t, f, w, good in zip(tables, fits, weights, ok, strict=True):
        if not good or f.predict is None:
            per_series.append(None)
            continue
        per_series.append(
            fit_diagnostics(
                [t.x_column], [t.points.y], [f.predict(t.points.x)], [w], f.fitted_values
            )
        )
    by_fit: list[tuple[str, Diagnostics | None]] = list(zip(names, per_series, strict=True))
    if joint is not None:
        whole = None
        if all(ok):
            whole = fit_diagnostics(
                [t.x_column for t in tables],
                [t.points.y for t in tables],
                [f.predict(t.points.x) for f, t in zip(fits, tables, strict=True) if f.predict],
                list(weights),
                joint,
            )
        by_fit = [("All series", whole)]
    out: list[ResultTable] = []
    warnings: list[str] = []
    series_col = ResultColumn("Series", Kind.TEXT)
    cols: tuple[ResultColumn, ...]
    rows: list[tuple[Cell, ...]]
    if options.runs:
        rows = []
        for name, d in zip(names, per_series, strict=True):
            if d is None:
                continue
            r = d.runs[0]
            rows.append((name, r.n_above, r.n_below, r.runs, r.expected, r.p_value))
            if r.ran and r.p_value < ALPHA:
                warnings.append(
                    f"{name}: the runs test finds fewer runs than expected "
                    f"({p_marker(r.p_value)}): the points lie above or below the curve in "
                    "stretches, so the curve may not describe the data."
                )
        cols = (
            series_col,
            ResultColumn("Points above", Kind.INTEGER),
            ResultColumn("Points below", Kind.INTEGER),
            ResultColumn("Runs", Kind.INTEGER),
            ResultColumn("Expected runs"),
            ResultColumn("P value", Kind.P_VALUE),
        )
        out.append(ResultTable("Runs test", cols, tuple(rows)))
    if options.replicates:
        rows = []
        for name, d in by_fit:
            if d is None:
                continue
            lof = d.replicates
            rows.append(
                (name, lof.sd_replicates, lof.df_replicates, lof.sd_lack_of_fit,
                 lof.df_lack_of_fit, lof.f, lof.p_value)
            )  # fmt: skip
            if not lof.ran:
                warnings.append(
                    f"{name}: no replicates test. It needs replicates at some X values and "
                    "more X values than fitted parameters."
                )
            elif lof.p_value < ALPHA:
                warnings.append(
                    f"{name}: the replicates test finds a lack of fit ({p_marker(lof.p_value)}): "
                    f"the means scatter about the curve more (SD {number(lof.sd_lack_of_fit)}) "
                    f"than the replicates about their means (SD {number(lof.sd_replicates)}), "
                    "so another model may fit better."
                )
        cols = (
            series_col,
            ResultColumn("SD of replicates"),
            ResultColumn("df (replicates)", Kind.INTEGER),
            ResultColumn("SD of lack of fit"),
            ResultColumn("df (lack of fit)", Kind.INTEGER),
            ResultColumn("F"),
            ResultColumn("P value", Kind.P_VALUE),
        )
        out.append(ResultTable("Replicates test (lack of fit)", cols, tuple(rows)))
    if options.normality:
        advice = (
            "Check for outliers and the choice of model."
            if options.weighted
            else "Check for outliers; if the scatter grows with Y, try weighting the fit."
        )
        rows = []
        for name, d in by_fit:
            if d is None:
                continue
            failed = []
            for test in d.normality.tests:
                note = (
                    "" if test.ran else _not_run(test.status, test.min_n, test.max_n, d.normality.n)
                )
                rows.append((name, _short(test.name), test.statistic, test.p_value, note))
                if test.ran and test.p_value < ALPHA:
                    failed.append(_short(test.name))
            if failed:
                warnings.append(
                    f"{name}: the residuals do not look normally distributed "
                    f"({', '.join(failed)}, P < 0.05). {advice}"
                )
        cols = (
            series_col,
            ResultColumn("Test", Kind.TEXT),
            ResultColumn("Statistic"),
            ResultColumn("P value", Kind.P_VALUE),
            ResultColumn("", Kind.TEXT),
        )
        out.append(ResultTable("Normality of residuals", cols, tuple(rows)))
    return DiagnosticsLayout(tuple(out), tuple(warnings))


def _not_run(status: int, min_n: int, max_n: int | None, n: int) -> str:
    from curvis.analysis.compare.normality import Status

    if status == Status.TOO_FEW:
        return f"Needs at least {min_n} residuals; there are {n}."
    if status == Status.TOO_MANY:
        return f"Takes at most {max_n} residuals; there are {n}."
    return "Every residual is the same."


# --- building the fits --------------------------------------------------------------------


def model_calls(
    model: FitModel,
    points: Sequence[Points],
    own: Callable[[Points], FloatArray | None],
    constraints: Constraints,
    labels: Mapping[str, str],
    names: Sequence[str],
    confidence: float,
) -> Callable[[Sequence[int]], GlobalCall]:
    """``calls(series)``: the :data:`GlobalCall` fitting a built-in ``model`` to those
    series (indices into ``points``), its automatic starts made from each series' own
    unweighted fit (``own``)."""

    def for_series(series: Sequence[int]) -> GlobalCall:
        pts = [points[i] for i in series]
        nms = [names[i] for i in series]
        auto = automatic_starts(model, pts, own) if all(p.n for p in pts) else []

        def call(
            shared: Sequence[str],
            starts: Sequence[FloatArray],
            weights: Sequence[FloatArray] | None,
            only: bool,
        ) -> GlobalFit:
            return fit_global(
                model, pts, shared, constraints, list(starts) if only else [*auto, *starts],
                confidence, labels=labels, series_labels=nms, weights=weights,
            )  # fmt: skip

        return call

    return for_series


@dataclass(frozen=True)
class Extras:
    """What weighting, row means and diagnostics add to a curve fit's result."""

    notes: tuple[str, ...]
    warnings: tuple[str, ...]
    tables: tuple[ResultTable, ...]
    residuals: tuple[SeriesResiduals, ...]


def extras(
    options: FitOptions,
    tables: Sequence[PointTable],
    left_out: Sequence[int],
    fits: Sequence[SeriesFit],
    ids: Sequence[str],
    names: Sequence[str],
    joint: int | None = None,
) -> Extras:
    """The notes, diagnostics and residuals of the fits of ``tables`` (``joint``: see
    :func:`diagnostics`)."""
    weights = final_weights(options.weighting, tables, fits)
    d = diagnostics(options, tables, fits, weights, names, joint)
    return Extras(
        tuple(notes(options, left_out, names)),
        d.warnings,
        d.tables,
        residuals(tables, fits, weights, ids, names, options.weighted),
    )


def joint_values(g: GlobalFit) -> int:
    """The number of values a global fit estimated, every series together."""
    return int(sum(g.fit.free))
