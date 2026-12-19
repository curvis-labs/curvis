"""Shared parameters and comparing fits in the curve-fit analyses (step 9.3).

Every curve fit with parameters stores which of them are shared between the series
(``shared``, names separated by commas) and an optional comparison (``compare``: a
parameter name, :data:`~curvis.analysis.fit.global_fit.ALL_PARAMETERS`, or "" for
none) with its method (``compare_method``). With either set and two or more series,
the series are fitted together (:func:`~curvis.analysis.fit.global_fit.fit_global`);
this module reads the settings, runs the fits and lays out the comparison.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from curvis.analysis.base import AnalysisError, Params
from curvis.analysis.fit.global_fit import (
    ALL_PARAMETERS,
    CompareMethod,
    Comparison,
    Fitter,
    GlobalFit,
    fit_and_compare,
)
from curvis.analysis.result import Cell, Kind, ResultColumn, ResultTable, Value

NEEDS_SERIES = "Tick two or more series to share parameters or compare fits."


@dataclass(frozen=True)
class Sharing:
    shared: tuple[str, ...] = ()
    compare: str = ""
    method: CompareMethod = CompareMethod.F_TEST

    @property
    def active(self) -> bool:
        return bool(self.shared or self.compare)


def split_names(text: str) -> list[str]:
    return [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]


def read_sharing(
    params: Params, names: Sequence[str], fixed: Mapping[str, float], labels: Mapping[str, str]
) -> Sharing:
    """The sharing settings of ``params`` for a model with parameters ``names`` (in
    order); raises :class:`AnalysisError` for a name the model does not have or that is
    fixed."""
    shared_text = str(getattr(params, "shared", ""))
    compare = str(getattr(params, "compare", "")).strip()
    method_text = str(getattr(params, "compare_method", CompareMethod.F_TEST.value))
    shared = split_names(shared_text)
    for name in shared:
        if name not in names:
            raise AnalysisError(f"The model has no parameter {name} to share.")
    shared_set = {p for p in shared if p not in fixed}
    if compare and compare != ALL_PARAMETERS:
        if compare not in names:
            raise AnalysisError(f"The model has no parameter {compare} to compare.")
        if compare in fixed:
            raise AnalysisError(
                f"{labels.get(compare, compare)} is fixed, so it cannot differ between the "
                "series. Compare another parameter, or free it."
            )
    free = [p for p in names if p not in fixed]
    if compare == ALL_PARAMETERS and set(free) <= shared_set:
        raise AnalysisError(
            "Every parameter is already shared, so there is one curve for all series: "
            "there is nothing to compare."
        )
    try:
        method = CompareMethod(method_text)
    except ValueError:
        method = CompareMethod.F_TEST
    return Sharing(tuple(p for p in names if p in shared_set), compare, method)


@dataclass(frozen=True)
class GlobalRun:
    """The fit as set, and with a comparison the other model and the comparison."""

    as_set: GlobalFit
    other: GlobalFit | None = None
    comparison: Comparison | None = None
    other_is_null: bool = True


def run_global(fitter: Fitter, free: Sequence[str], sharing: Sharing) -> GlobalRun:
    if not sharing.compare:
        return GlobalRun(fitter(sharing.shared, ()))
    null, alt, comparison = fit_and_compare(fitter, free, sharing.shared, sharing.compare)
    as_set_is_null = sharing.compare != ALL_PARAMETERS and sharing.compare in sharing.shared
    if as_set_is_null:
        return GlobalRun(null, alt, comparison, other_is_null=False)
    return GlobalRun(alt, null, comparison, other_is_null=True)


def model_names(sharing: Sharing, labels: Mapping[str, str]) -> tuple[str, str]:
    """Short names of the (simpler, more complex) models of the comparison."""
    if sharing.compare == ALL_PARAMETERS:
        return "One curve for all series", "A curve for each series"
    label = labels.get(sharing.compare, sharing.compare)
    return f"One {label} for all series", f"A {label} for each series"


def shared_note(sharing: Sharing, labels: Mapping[str, str]) -> str:
    if not sharing.shared:
        return (
            "The series were fitted together (global fit), with no parameter shared: df and "
            "Sy.x are for all series."
        )
    names = ", ".join(labels.get(p, p) for p in sharing.shared)
    one = "has" if len(sharing.shared) == 1 else "have"
    return (
        f"Shared between the series: {names} ({one} one value for all series). The series "
        "were fitted together (global fit), so df and Sy.x are for all series."
    )


def _f_text(c: Comparison) -> str:
    from curvis.analysis.compare.common import number, p_text

    return f"F({c.dfn}, {c.dfd}) = {number(c.f)}, {p_text(c.p_value)}"


def comparison_summary(c: Comparison, sharing: Sharing, labels: Mapping[str, str]) -> str:
    """One plain sentence: what the comparison found and which model is preferred."""
    from curvis.analysis.compare.common import number

    every = sharing.compare == ALL_PARAMETERS
    label = labels.get(sharing.compare, sharing.compare)
    simple, complex_ = model_names(sharing, labels)
    if sharing.method is CompareMethod.F_TEST:
        if not c.has_f:
            return c.reason or "There is no F test."
        if c.prefer_alt_f:
            found = (
                "The series need different curves"
                if every
                else f"{label} differs between the series"
            )
            return f"{found} ({_f_text(c)}): {lower_first(complex_)} is preferred."
        found = (
            "One curve fits all the series"
            if every
            else f"{label} does not differ significantly between the series"
        )
        return f"{found} ({_f_text(c)}): {lower_first(simple)} is preferred."
    if not c.has_aicc:
        return "There is no AICc comparison: there are too few points for the parameters."
    p_alt = c.probability_alt
    if c.prefer_alt_aicc:
        return (
            f"{complex_} is more likely to be correct ({percent(p_alt)} against "
            f"{percent(1 - p_alt)}; AICc difference {number(c.aicc_difference)})."
        )
    return (
        f"{simple} is more likely to be correct ({percent(1 - p_alt)} against "
        f"{percent(p_alt)}; AICc difference {number(-c.aicc_difference)})."
    )


def lower_first(text: str) -> str:
    """``text`` with its first letter in lower case ("One K for…" → "one K for…")."""
    return text[:1].lower() + text[1:]


def percent(p: float) -> str:
    if math.isnan(p):
        return ""
    value = 100 * p
    if value > 99.99:
        return "> 99.99%"
    if value < 0.01:
        return "< 0.01%"
    return f"{value:.2f}%".replace(".00%", "%")


def comparison_values(
    c: Comparison, sharing: Sharing, labels: Mapping[str, str]
) -> tuple[Value, ...]:
    simple, complex_ = model_names(sharing, labels)
    prefer = c.prefer_alt(sharing.method)
    preferred: Cell = None if prefer is None else (complex_ if prefer else simple)
    if sharing.method is CompareMethod.F_TEST:
        return (
            Value("P value", c.p_value, Kind.P_VALUE),
            Value("F", c.f),
            Value("DFn", c.dfn if c.has_f else None, Kind.INTEGER),
            Value("DFd", c.dfd if c.has_f else None, Kind.INTEGER),
            Value("Preferred model", preferred, Kind.TEXT),
        )
    return (
        Value("Probability that the simpler model is correct", 1 - c.probability_alt),
        Value("Probability that the more complex model is correct", c.probability_alt),
        Value("AICc difference (simpler − more complex)", c.aicc_difference),
        Value("Preferred model", preferred, Kind.TEXT),
    )


def comparison_table(c: Comparison, sharing: Sharing, labels: Mapping[str, str]) -> ResultTable:
    simple, complex_ = model_names(sharing, labels)
    columns = (
        ResultColumn("", Kind.TEXT),
        ResultColumn(f"Simpler: {lower_first(simple)}"),
        ResultColumn(f"More complex: {lower_first(complex_)}"),
    )
    have = not math.isnan(c.rss_null)
    rows: tuple[tuple[Cell, ...], ...] = (
        ("Sum of squares", c.rss_null, c.rss_alt),
        ("Degrees of freedom", str(c.df_null) if have else None, str(c.df_alt) if have else None),
        ("AICc", c.aicc_null, c.aicc_alt),
    )
    return ResultTable(f"Comparison of fits ({sharing.method.label})", columns, rows)
