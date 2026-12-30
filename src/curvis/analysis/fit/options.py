"""Weighting, fitting row means, fit diagnostics (step 9.4) and interpolating unknowns
(step 9.5) in the curve-fit analyses.

Every curve fit with parameters has, in the advanced part of its options:

- ``weighting`` (:class:`~curvis.analysis.fit.weighting.Weighting`, default none);
- ``means``: fit the mean of each row instead of each replicate;
- ``interpolate``, ``interpolation_ci``, ``extrapolate``: reading unknowns from the curve;
- ``runs_test``, ``replicates_test``, ``residual_normality``: the diagnostics to report.

This module reads them, makes the points of each series, wraps the fits so that they
are weighted, and lays out the residuals and diagnostics.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np
import numpy.typing as npt

from curvis.analysis.base import AnalysisError, AnalysisInputs, Params
from curvis.analysis.fit.engine import Constraints, FitModel, Interval, NonlinearFit
from curvis.analysis.fit.global_fit import Fitter, GlobalFit, automatic_starts, fit_global
from curvis.analysis.fit.interpolate import (
    Curve,
    InSample,
    Interpolated,
    Interpolator,
    Status,
    in_sample,
    unknown_rows,
    usable_factor,
)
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
from curvis.analysis.result import (
    Cell,
    InterpolatedSeries,
    Kind,
    Result,
    ResultColumn,
    ResultTable,
    SeriesResiduals,
)

if TYPE_CHECKING:
    from curvis.analysis.fit.global_results import GlobalRun
    from curvis.analysis.fit.nonlinear import Derived
    from curvis.analysis.fit.profile import Combination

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
    interpolate: bool = False
    intervals: bool = True
    extrapolate: bool = False
    profile: bool = False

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
        bool(getattr(params, "interpolate", False)),
        bool(getattr(params, "interpolation_ci", True)),
        bool(getattr(params, "extrapolate", False)),
        getattr(params, "intervals", "") == Interval.PROFILE.value,
    )


def series_tables(
    inputs: AnalysisInputs,
    x: FloatArray,
    xr: XRange,
    options: FitOptions,
    *,
    log_x: bool = False,
    x_is_log: bool = False,
    no_negative_x: bool = False,
) -> tuple[list[PointTable], list[int]]:
    """The points of each series and how many of each could not be weighted."""
    tables, left_out = [], []
    for s in inputs.series:
        t = table_points(
            x, s.columns, xr, error=s.error, means=options.means, log_x=log_x,
            x_is_log=x_is_log, sd=options.weighting is Weighting.SD2,
            no_negative_x=no_negative_x,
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
    """What the residuals, diagnostics and interpolation need of one series' fit: its
    curve (None without a fit) and the number of values it estimated."""

    curve: Curve | None
    fitted_values: int

    @property
    def predict(self) -> Predict | None:
        return None if self.curve is None else self.curve.predict


def series_fit(fit: NonlinearFit) -> SeriesFit:
    return SeriesFit(fit if fit.ok else None, int(sum(fit.free)))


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


# --- profile-likelihood intervals ------------------------------------------------------------


type Bounds = Mapping[str, tuple[float, float]]


def _combinations(derived: Sequence[Derived]) -> list[Combination]:
    from curvis.analysis.fit.profile import Combination

    return [Combination(d.name, d.linear) for d in derived if d.linear is not None]


def _weights_of(
    options: FitOptions, tables: Sequence[PointTable], fits: Sequence[NonlinearFit]
) -> list[FloatArray] | None:
    if not options.weighted:
        return None
    return final_weights(options.weighting, tables, [series_fit(f) for f in fits])


def profile_each(
    options: FitOptions,
    tables: Sequence[PointTable],
    fits: Sequence[NonlinearFit],
    bounds: Bounds | None = None,
    derived: Sequence[Derived] = (),
) -> list[NonlinearFit]:
    """The series' own ``fits`` with the intervals the options ask for."""
    if not options.profile:
        return list(fits)
    from curvis.analysis.fit.profile import profile_fits

    points = [t.points for t in tables]
    weights = _weights_of(options, tables, fits)
    return profile_fits(fits, points, weights, bounds, _combinations(derived))


def profile_run(
    options: FitOptions,
    tables: Sequence[PointTable],
    run: GlobalRun,
    bounds: Bounds | None = None,
    derived: Sequence[Derived] = (),
) -> GlobalRun:
    """The series fitted together (and the other model of a comparison) with the intervals
    the options ask for."""
    if not options.profile:
        return run
    from curvis.analysis.fit.profile import profile_global

    points = [t.points for t in tables]

    def profiled(g: GlobalFit) -> GlobalFit:
        weights = _weights_of(options, tables, g.series)
        return profile_global(g, points, weights, bounds, _combinations(derived))

    other = None if run.other is None else profiled(run.other)
    return replace(run, as_set=profiled(run.as_set), other=other)


PROFILE_NOTE = (
    "The 95% CIs are by profile likelihood, so they need not be symmetric about the best-fit value."
)
SYMMETRIC_NOTE = "The 95% CIs are symmetric: best-fit value ± t · SE."


PENDING_NOTE = "The 95% CIs marked “calculating…” follow when they are ready."
PENDING_CELL = "calculating…"


def limit_cell(fit: NonlinearFit, limit: float) -> float | str:
    """A confidence limit as the results show it."""
    if fit.interval is Interval.PENDING and fit.df > 0 and math.isnan(limit):
        return PENDING_CELL
    return float(limit)


def interval_notes(
    options: FitOptions,
    names: Sequence[str],
    fits: Sequence[NonlinearFit],
    labels: Mapping[str, str],
) -> list[str]:
    """How the intervals were made, and which parameters the data leave open."""
    with_ci = [f for f in fits if f.ok and f.df > 0]
    if not with_ci:
        return []
    if not options.profile:
        return [SYMMETRIC_NOTE]
    out = [PROFILE_NOTE]
    if any(f.interval is Interval.PENDING for f in with_ci):
        out.append(PENDING_NOTE)
    for name, f in zip(names, fits, strict=True):
        if not f.ok or f.df <= 0:
            continue
        keeps_sign = f.model.keeps_sign
        sides = []
        for side, limits in (("lower", f.ci_lower), ("upper", f.ci_upper)):
            nearest = [
                labels.get(p, p)
                for p, free, v in zip(f.names, f.free, limits, strict=True)
                if free and (math.isinf(v) or (v == 0 and p in keeps_sign))
            ]
            if nearest:
                sides.append(f"no {side} limit for {_listed(nearest)}")
        if sides:
            out.append(f"{name}: the data give {' and '.join(sides)}.")
    return out


def _listed(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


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


# --- interpolating unknowns -----------------------------------------------------------------


@dataclass(frozen=True)
class InterpolationLayout:
    tables: tuple[ResultTable, ...] = ()
    notes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    series: tuple[InterpolatedSeries, ...] = ()


NO_UNKNOWNS = InterpolationLayout()
NO_UNKNOWNS_WARNING = (
    "There are no unknowns to interpolate. Type their Y values in rows without an X value, "
    "for example below the standards."
)
WIDER_NOTE = (
    "The 95% CI of an interpolated X includes the scatter of the unknown's own readings, so "
    "it is wider than Prism's."
)
OWN_SD_NOTE = (
    "Weighted by 1/SD² with the SD of the unknown's own readings, the interval is somewhat "
    "too narrow when these are few (with 2 readings it holds the true X about 88% of the time)."
)
DILUTION_NOTE = (
    "X in the sample is X in the well times the dilution factor. The factor counts as exact: "
    "the interval leaves out the uncertainty of the dilution."
)
LOG_DILUTION_NOTE = (
    "X is a logarithm, so X in the sample is X in the well plus log10 of the dilution factor. "
    "The factor counts as exact: the interval leaves out the uncertainty of the dilution."
)
NO_FACTORS_WARNING = (
    "No unknown has a dilution factor, so there is no X in the sample. Choose the column with "
    "the factors under Interpolate, or None."
)
OPEN_NOTE = "A limit is left empty where the data do not bound X on that side."


def interpolation(
    options: FitOptions,
    tables: Sequence[PointTable],
    fits: Sequence[SeriesFit],
    inputs: AnalysisInputs,
    log_model: bool,
    x_is_log: bool,
) -> InterpolationLayout:
    """The table of interpolated unknowns, one row per unknown, with its notes."""
    assert inputs.x is not None
    factors, names = inputs.dilution, inputs.row_names
    x_is_log = log_model and x_is_log
    rows: list[tuple[Cell, ...]] = []
    series = []
    results: list[Interpolated] = []
    for s, t, f in zip(inputs.series, tables, fits, strict=True):
        unknowns = unknown_rows(inputs.x, s.columns, s.error, inputs.x_excluded)
        read = Interpolator(
            f.curve, t, log_model, x_is_log, options.weighting, options.means,
            options.extrapolate, options.intervals,
        )  # fmt: skip
        found = [read(u) for u in unknowns]
        results += found
        written = []
        for r in found:
            u = r.unknown
            name = (names[u.row],) if names else ()
            shown: Interpolated | InSample = r
            x: tuple[Cell, ...] = (r.x,)
            if factors is not None:
                factor = float(factors[u.row])
                shown = in_sample(r, factor, x_is_log)
                x = (r.x, factor, shown.x)
            limits = (shown.lower, shown.upper) if options.intervals else ()
            remark = _remark(r, options, shown.solutions if factors is not None else None)
            if factors is not None:
                remark = ". ".join(t for t in (remark, _factor_remark(factor)) if t)
            rows.append((s.name, u.row + 1, *name, u.y, u.n, *x, *limits, remark))
            written.append(shown.x)
        if found:
            at = tuple(r.unknown.row for r in found)
            series.append(InterpolatedSeries(s.id, s.name, at, tuple(written), factors is not None))
    if not rows:
        return InterpolationLayout(warnings=(NO_UNKNOWNS_WARNING,))
    columns = [
        ResultColumn("Series", Kind.TEXT),
        ResultColumn("Row", Kind.INTEGER),
        *([ResultColumn("Sample", Kind.TEXT)] if names else []),
        ResultColumn("Y"),
        ResultColumn("n", Kind.INTEGER),
    ]
    if factors is None:
        columns.append(ResultColumn("Interpolated X"))
    else:
        columns += [
            ResultColumn("X in the well"),
            ResultColumn("Dilution factor"),
            ResultColumn("X in the sample"),
        ]
    if options.intervals:
        where = "" if factors is None else " in the sample"
        columns += [ResultColumn(f"Lower 95% CI{where}"), ResultColumn(f"Upper 95% CI{where}")]
    columns.append(ResultColumn("Remark", Kind.TEXT))
    notes = []
    with_x = [r for r in results if not math.isnan(r.x)]
    if factors is not None and with_x:
        notes.append(LOG_DILUTION_NOTE if x_is_log else DILUTION_NOTE)
    if options.intervals:
        if any(not math.isnan(r.lower) or not math.isnan(r.upper) for r in with_x):
            notes.append(WIDER_NOTE)
        if options.weighting is Weighting.SD2 and any(
            math.isfinite(r.unknown.sd_df) and r.unknown.n > 1 for r in with_x
        ):
            notes.append(OWN_SD_NOTE)
        if any(math.isnan(r.lower) or math.isnan(r.upper) for r in with_x):
            notes.append(OPEN_NOTE)
    table = ResultTable("Interpolated unknowns", tuple(columns), tuple(rows))
    warnings: tuple[str, ...] = ()
    if factors is not None and all(math.isnan(factors[r.unknown.row]) for r in results):
        warnings = (NO_FACTORS_WARNING,)
    return InterpolationLayout((table,), tuple(notes), warnings, tuple(series))


def _factor_remark(factor: float) -> str:
    if math.isnan(factor):
        return "No dilution factor"
    return "" if usable_factor(factor) else "The dilution factor must be a number above 0"


def _remark(r: Interpolated, options: FitOptions, diluted: Sequence[float] | None = None) -> str:
    """What the results say about an unknown, "" for a plain interpolated X. ``diluted``: its
    solutions in the sample, for a fit that multiplies by the dilution."""
    if r.status is Status.SEVERAL:
        from curvis.analysis.compare.common import number

        found = ", ".join(number(x) for x in r.solutions)
        if diluted is not None:
            found += " in the well"
            if not any(math.isnan(x) for x in diluted):
                found += f"; {', '.join(number(x) for x in diluted)} in the sample"
        return f"More than one X: {found}. Limit the X range to choose one."
    if r.status in (Status.BELOW, Status.ABOVE):
        where = "below the lowest" if r.status is Status.BELOW else "above the highest"
        if not math.isnan(r.x):
            return f"Extrapolated {where} standard"
        text = f"{where[0].upper()}{where[1:]} standard"
        return f"{text}: X would be negative" if options.extrapolate else text
    if r.status is Status.OK and options.intervals and math.isnan(r.lower + r.upper):
        if options.weighting is Weighting.SD2 and not r.unknown.sd > 0:
            return "No SD, so no interval"
        return ""
    return {
        Status.BOTH_SIDES: "On both sides of the standards",
        Status.NOT_REACHED: "The curve does not reach this Y",
        Status.NO_FIT: "No fit",
    }.get(r.status, "")


def interpolation_reading(result: Result) -> str:
    """The sentence that a fit's one-line reading ends with when it interpolates."""
    x = [v for s in result.interpolated for v in s.x]
    if not x:
        return ""
    given = sum(not math.isnan(v) for v in x)
    unknowns = "unknown" if len(x) == 1 else "unknowns"
    if given == len(x):
        return f" X was read from the curve for {len(x)} {unknowns}."
    if given == 0:
        return f" No X could be given for the {unknowns}: see the remarks."
    return f" X was read from the curve for {given} of {len(x)} unknowns: see the remarks."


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
    """What weighting, row means, interpolation and diagnostics add to a curve fit's
    result."""

    notes: tuple[str, ...]
    warnings: tuple[str, ...]
    tables: tuple[ResultTable, ...]
    residuals: tuple[SeriesResiduals, ...]
    interpolated: tuple[InterpolatedSeries, ...] = ()


def extras(
    options: FitOptions,
    tables: Sequence[PointTable],
    left_out: Sequence[int],
    fits: Sequence[SeriesFit],
    inputs: AnalysisInputs,
    joint: int | None = None,
    *,
    log_model: bool = False,
    x_is_log: bool = False,
) -> Extras:
    """The notes, interpolated unknowns, diagnostics and residuals of the fits of
    ``tables`` (``joint``: see :func:`diagnostics`; ``log_model``: the model is written on
    log10 X)."""
    ids = [s.id for s in inputs.series]
    names = [s.name for s in inputs.series]
    weights = final_weights(options.weighting, tables, fits)
    d = diagnostics(options, tables, fits, weights, names, joint)
    found = NO_UNKNOWNS
    if options.interpolate:
        found = interpolation(options, tables, fits, inputs, log_model, x_is_log)
    return Extras(
        (*notes(options, left_out, names), *found.notes),
        (*found.warnings, *d.warnings),
        (*found.tables, *d.tables),
        residuals(tables, fits, weights, ids, names, options.weighted),
        found.series,
    )


def joint_values(g: GlobalFit) -> int:
    """The number of values a global fit estimated, every series together."""
    return int(sum(g.fit.free))
