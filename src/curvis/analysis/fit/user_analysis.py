"""The user-defined fit of the Analyze dialog: an equation the user typed, fitted to
every ticked series against the X column (every replicate is a point).

The analysis stores its own copy of the equation and its parameter settings (the
``equation`` parameter, as JSON; see :mod:`curvis.analysis.fit.user`), so editing or
deleting a saved equation does not change it. Results are laid out as the built-in fits':
per series the parameters with their SEs and 95% CIs, R², Sy.x, df and n, and the fitted
curves with their confidence bands for graphs.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

from curvis.analysis.base import About, AnalysisError, AnalysisInputs, Params, param, register
from curvis.analysis.fit.analyses import (
    CONFIDENCE,
    CurveFit,
    CurveParams,
    FitParams,
    _curve,
    _fit_rows,
    _global_setup,
    _global_warnings,
    _grid,
    _no_x,
    _run_global,
    _status_text,
    _summary,
    _table,
    _with_global,
    _with_reading,
    fit_points,
    x_range,
)
from curvis.analysis.fit.sketch import FloatArray, Sketch, SketchData, compute
from curvis.analysis.fit.user import METHOD, ParameterSetting, UserEquation, equation_from_text
from curvis.analysis.result import Cell, FittedCurve, Result
from curvis.data import Table

if TYPE_CHECKING:
    from curvis.analysis.base import Analysis
    from curvis.analysis.fit.engine import NonlinearFit
    from curvis.analysis.fit.global_results import GlobalRun
    from curvis.formula.equation import Equation

SECTION = "User-defined"
SKETCH_RANGE = (0.0, 10.0)
"""The X range of a sketch without data."""


@dataclass(frozen=True)
class UserFitParams(CurveParams):
    equation: str = param("", "&Equation", editor="equation")
    """The equation with its parameter settings, as JSON (:func:`equation_to_text`)."""


def user_equation(params: Params) -> UserEquation | None:
    """The equation stored in ``params``, or None when there is none or it is damaged."""
    text = str(getattr(params, "equation", ""))
    if not text:
        return None
    try:
        return equation_from_text(text)
    except ValueError:
        return None


def _parsed(params: Params, constants: Sequence[str] = ()) -> tuple[UserEquation, Equation]:
    """The stored equation and its parse; raises :class:`AnalysisError`."""
    from curvis.formula import FormulaError

    equation = user_equation(params)
    if equation is None:
        raise AnalysisError("Choose an equation, or make a new one.")
    try:
        return equation, equation.parse(constants)
    except FormulaError as e:
        raise AnalysisError(f"The equation cannot be used: {e}.") from None


class UserFit(CurveFit):
    id = "user_fit"
    label = "&User-defined equation"
    method = METHOD
    params_type = UserFitParams
    weight = "heavy"  # any equation: profile-likelihood intervals can take seconds
    section = SECTION
    uses_constants = True
    what: ClassVar[str] = "the equation"
    reports = "the parameters of the equation"
    about = About(
        "your own equation",
        "Use when none of the built-in models describes the data: type the equation in X "
        "and its parameters, and give each parameter an initial value.",
    )

    def title(self, params: Params) -> str:
        equation = user_equation(params)
        return equation.name if equation is not None and equation.name else self.name

    def check(self, table: Table, inputs: Sequence[str], params: Params) -> str | None:
        problem = super().check(table, inputs, params)
        if problem is not None:
            return problem
        try:
            equation, parsed = _parsed(params, _known_constants(params))
        except AnalysisError as exc:
            return str(exc)
        for s in equation.settings(parsed):
            problem = s.problem()
            if problem is not None:
                return problem
        if all(s.fixed is not None for s in equation.settings(parsed)):
            return "Leave at least one parameter free to fit."
        return None

    def fixed_values(self, params: Params) -> dict[str, float]:
        equation = user_equation(params)
        return {} if equation is None else equation.fixed()

    def equation_for(self, params: Params) -> str:
        equation = user_equation(params)
        if equation is None:
            return ""
        try:
            return equation.parse(_known_constants(params)).display
        except ValueError:
            return ""

    def parameters(self, params: Params) -> list[tuple[str, str]]:
        return [(s.name, s.shown) for s in self.settings(params)]

    def settings(self, params: Params) -> tuple[ParameterSetting, ...]:
        """The setting of each parameter of the equation, in its order (none while the
        equation cannot be read)."""
        try:
            equation, parsed = _parsed(params, _known_constants(params))
        except AnalysisError:
            return ()
        return equation.settings(parsed)

    def curve(self, x: FloatArray, values: Mapping[str, float], params: Params) -> FloatArray:
        from curvis.formula.equation import compile_equation

        equation = user_equation(params)
        assert equation is not None
        compiled = compile_equation(equation.equation, _stored_constants(params))
        return compiled(x, [values[p] for p in compiled.parameters])

    def sketch_for(self, params: Params) -> Sketch | None:
        return self.sketch_with(params, None, None)

    def sketch_with(
        self,
        params: Params,
        x: FloatArray | None,
        y: FloatArray | None,
        constants: Mapping[str, float] | None = None,
    ) -> Sketch | None:
        """The sketch at the initial values: rules computed on the points (x, y) when
        given, over their X range (without points, a rule gives 1 times its factor, over
        0 to 10). ``constants`` are the project's and global constants by name."""
        names = list(constants) if constants is not None else _known_constants(params)
        try:
            equation, parsed = _parsed(params, names)
        except AnalysisError:
            return None
        has_points = x is not None and y is not None and len(x) > 0
        values: dict[str, float] = {}
        for s in equation.settings(parsed):
            if has_points:
                assert x is not None and y is not None
                values[s.name] = s.initial(x, y)
            elif s.fixed is not None:
                values[s.name] = s.fixed
            elif s.rule is not None:
                values[s.name] = s.factor
            else:
                values[s.name] = s.value
        span = SKETCH_RANGE
        if has_points:
            assert x is not None
            finite = x[np.isfinite(x)]
            if len(finite) and float(finite.min()) < float(finite.max()):
                span = (float(finite.min()), float(finite.max()))
        return Sketch(values, span)

    def sketch_data_with(
        self,
        params: Params,
        x: FloatArray | None,
        y: FloatArray | None,
        constants: Mapping[str, float] | None = None,
    ) -> SketchData | None:
        """The sketch's curve and labels; see :meth:`sketch_with`."""
        from curvis.formula import FormulaError
        from curvis.formula.equation import compile_equation

        sketch = self.sketch_with(params, x, y, constants)
        equation = user_equation(params)
        if sketch is None or equation is None:
            return None
        values = dict(constants) if constants is not None else _stored_constants(params)
        try:
            compiled = compile_equation(equation.equation, values)
        except FormulaError:
            return None
        labels = {s.name: s.shown for s in equation.settings(compiled.equation)}

        def curve(xs: FloatArray, v: Mapping[str, float]) -> FloatArray:
            return compiled(xs, [v[p] for p in compiled.parameters])

        try:
            return compute(sketch, curve, {}, labels)
        except (ValueError, KeyError):
            return None

    def sketch_points(
        self, table: Table, inputs: Sequence[str], params: Params
    ) -> tuple[FloatArray, FloatArray] | None:
        """The points of the first ticked series (within the X range) that the sketch's
        rules are computed on, or None."""
        from curvis.analysis.base import x_column_id

        x_id = x_column_id(table)
        chosen = self.selected(table, inputs)
        if x_id is None or not chosen:
            return None
        assert isinstance(params, FitParams)
        try:
            xr = x_range(params)
        except AnalysisError:
            return None
        x = np.asarray(table.column(x_id).values, dtype=np.float64)
        columns = [
            np.asarray(table.column(c).values, dtype=np.float64) for c in chosen[0].column_ids
        ]
        points = fit_points(x, columns, xr)
        return (points.x, points.y) if points.n else None

    def sketch_data(self, params: Params) -> SketchData | None:
        return self.sketch_data_with(params, None, None)

    def reads(self, table: Table, analysis: Analysis) -> list[str]:
        from curvis.core.calculations import constant_node
        from curvis.formula import FormulaError, parse
        from curvis.formula.equation import equation_body

        reads = super().reads(table, analysis)
        equation = user_equation(analysis.params)
        if equation is None:
            return reads
        try:
            names = parse(equation_body(equation.equation)).constants
        except FormulaError:
            return reads
        return list(dict.fromkeys(reads + [constant_node(n) for n in names]))

    def describe(self, table: Table, inputs: Sequence[str], params: Params) -> str:
        from curvis.analysis.descriptive import name_list

        names = [c.name for c in self.selected(table, inputs)]
        assert isinstance(params, FitParams)
        limited = " within the X range" if params.x_range.strip() else ""
        title = self.title(params)
        what = f"“{title}”" if title != self.name else "the equation"
        return (
            f"Fits {what} to {name_list(names)}{limited} from its initial values: "
            "each parameter with its SE and 95% CI."
        )

    @staticmethod
    def run(inputs: AnalysisInputs, params: UserFitParams) -> Result:
        return run_user_fit(inputs, params)


def _known_constants(params: Params) -> list[str]:
    """Names treated as constants when checking an equation without the document: the
    stored settings say which names are parameters, so any other name the equation
    uses must have been a constant when it was saved."""
    from curvis.formula import FormulaError, parse
    from curvis.formula.equation import equation_body

    equation = user_equation(params)
    if equation is None or not equation.parameters:
        return []
    stored = {s.name for s in equation.parameters}
    try:
        used = parse(equation_body(equation.equation)).constants
    except FormulaError:
        return []
    return [n for n in used if n not in stored and n not in ("X", "x")]


def _stored_constants(params: Params) -> dict[str, float]:
    """Placeholder values (1) for project and global constants in a sketch; the fit
    uses the real ones. Built-in constants keep their values."""
    from curvis.formula import BUILTIN_VALUES

    return {n: BUILTIN_VALUES.get(n, 1.0) for n in _known_constants(params)}


def run_user_fit(inputs: AnalysisInputs, params: UserFitParams) -> Result:
    """Fit the equation in ``params`` to every series and lay out the results."""
    from curvis.analysis.compare.common import number
    from curvis.analysis.fit.options import (
        extras,
        fit_each,
        interval_notes,
        joint_values,
        limit_cell,
        profile_each,
        profile_run,
        read_options,
        series_fit,
        series_tables,
        weighted_fitter,
    )  # fmt: skip
    from curvis.analysis.fit.user import bounds_of, fit_user_equation, fit_user_global

    equation, parsed = _parsed(params, list(inputs.constants))
    stored = {s.name for s in equation.parameters}
    new = [p for p in parsed.parameters if stored and p not in stored]
    if new:
        raise AnalysisError(
            f"{new[0]} is now a parameter of the equation (no constant has that name any "
            "more). Click Edit… to give it an initial value, or add the constant again."
        )
    settings = equation.settings(parsed)
    x = _no_x(inputs)
    xr = x_range(params)
    fixed = equation.fixed()
    sharing = _global_setup(USER_FIT_TYPE, params, inputs)
    names = [s.name for s in inputs.series]
    options = read_options(params)
    tables, left_out = series_tables(inputs, x, xr, options)
    all_points = [t.points for t in tables]
    run: GlobalRun | None = None

    def calls(series: Sequence[int]) -> Any:
        def call(shared: Sequence[str], starts: Any, weights: Any, only: bool) -> Any:
            return fit_user_global(
                equation, [all_points[i] for i in series], shared, inputs.constants,
                CONFIDENCE, starts, [names[i] for i in series], weights, only,
            )  # fmt: skip

        return call

    if sharing is None and not options.weighted:
        single = [fit_user_equation(equation, p, inputs.constants, CONFIDENCE) for p in all_points]
    elif sharing is None:
        single = fit_each(calls, options.weighting, tables)
    else:
        fitter = weighted_fitter(calls(range(len(tables))), options.weighting, tables)
        run = _run_global(fitter, parsed.parameters, fixed, sharing)
        run = profile_run(options, tables, run, bounds_of(settings))
        single = list(run.as_set.series)
    if run is None:
        single = profile_each(options, tables, single, bounds_of(settings))
    fits: list[tuple[str, NonlinearFit]] = list(zip(names, single, strict=True))
    curves: list[FittedCurve] = []
    warnings: list[str] = _global_warnings(run)
    for s, (_, f), points in zip(inputs.series, fits, all_points, strict=True):
        if not f.ok:
            if run is None:
                warnings.append(f"{s.name}: {f.message}")
            continue
        grid = _grid(points, log_spaced=False)
        curves.append(_curve(s.id, s.name, grid, f.band(grid), log_x=False))
        if f.df == 0 and run is None:
            warnings.append(
                f"{s.name}: the curve goes through every point (no degrees of freedom "
                "left), so there are no standard errors or confidence intervals."
            )

    more = extras(
        options, tables, left_out, [series_fit(f) for f in single],
        inputs, None if run is None else joint_values(run.as_set),
    )  # fmt: skip
    labels = {st.name: st.shown for st in settings}

    def layout(fits: Sequence[tuple[str, NonlinearFit]]) -> list[tuple[str, Sequence[Cell]]]:
        def cells(get: Any) -> list[Cell]:
            return [get(f) if f.ok else None for _, f in fits]

        def stat(name: str, attr: str) -> Any:
            def get(f: NonlinearFit) -> Cell:
                if name in fixed:
                    return "(fixed)"
                return limit_cell(f, getattr(f, attr)[f.names.index(name)])

            return get

        rows: list[tuple[str, Sequence[Cell]]] = [
            ("Fit", [_status_text(f.ok, f.status.value) for _, f in fits])
        ]
        rows += [(labels[n], cells(lambda f, n=n: f.value(n))) for n in parsed.parameters]
        rows += [(f"SE of {labels[n]}", cells(stat(n, "se"))) for n in parsed.parameters]
        for n in parsed.parameters:
            rows.append((f"Lower 95% CI of {labels[n]}", cells(stat(n, "ci_lower"))))
            rows.append((f"Upper 95% CI of {labels[n]}", cells(stat(n, "ci_upper"))))
        rows += _fit_rows([f for _, f in fits], lambda f: f)
        return rows

    first_name, first = fits[0]
    one = (
        f"Fitted the equation to {first_name}; R² = {number(first.r_squared)}." if first.ok else ""
    )
    notes = [f"Equation: {parsed.display}"]
    if parsed.constants:
        values = {**_builtin_values(), **inputs.constants}
        notes.append(
            "Constants: "
            + ", ".join(f"{c} = {number(values[c])}" for c in parsed.constants if c in values)
            + "."
        )
    if fixed:
        notes.append(
            "Fixed: " + ", ".join(f"{labels[n]} = {number(v)}" for n, v in fixed.items()) + "."
        )
    notes += interval_notes(options, names, single, labels)
    result = Result(
        METHOD,
        _summary(names, [f.ok for _, f in fits], one, "the equation"),
        (*warnings, *more.warnings),
        tables=(_table("Best-fit values", names, layout(fits)), *more.tables),
        notes=(*notes, *more.notes),
        curves=tuple(curves),
        residuals=more.residuals,
        interpolated=more.interpolated,
    )
    if run is None or sharing is None:
        return _with_reading(result)
    other = None
    if run.other is not None:
        other = layout(list(zip(names, run.other.series, strict=True)))
    return _with_global(result, run, sharing, labels, names, other)


def _builtin_values() -> dict[str, float]:
    from curvis.formula import BUILTIN_VALUES

    return dict(BUILTIN_VALUES)


USER_FIT_TYPE = UserFit()
register(USER_FIT_TYPE)
