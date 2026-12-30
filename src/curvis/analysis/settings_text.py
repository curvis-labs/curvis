"""The settings of an analysis as text, for the exported workbook (SPEC.md, Export).

:func:`setting_rows` lists each setting under the label it has in the Analyze dialog, in the
dialog's order, with its value in words: "Tukey", "Yes", "Top = 100". Settings that have no
effect with the others as they are (a control group without a test against one) are left out.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING

from curvis.analysis.base import (
    AnalysisError,
    AnalysisType,
    ParamInfo,
    Params,
    input_param,
    param_fields,
)
from curvis.data import Table

if TYPE_CHECKING:
    from curvis.analysis.fit.user import ParameterSetting

NOTHING = "None"
_EDITOR_LABELS = {
    "x_range": "X range",
    "fixed": "Fixed parameters",
    "shared": "Shared parameters",
    "compare": "Compare fits",
}
"""Labels of the settings whose own label only reads well beside its field."""


def plain_label(text: str) -> str:
    """A label without its mnemonic marker."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


def setting_rows(
    kind: AnalysisType, params: Params, table: Table, inputs: Sequence[str]
) -> list[tuple[str, str]]:
    """The settings ``params`` of an analysis of ``kind`` as (label, value)."""
    rows: list[tuple[str, str]] = []
    for f, info in param_fields(type(params)):
        if info.enabled_when is not None:
            other, wanted = info.enabled_when
            if getattr(params, other) != wanted:
                continue
        value = getattr(params, f.name)
        if f.name == "compare_method" and not getattr(params, "compare", ""):
            continue
        if info.editor == "equation":
            rows += _equation_rows(kind, params)
            continue
        label = _EDITOR_LABELS.get(info.editor, plain_label(info.label))
        if f.name == "compare_method":
            label = "Comparison method"
        rows.append((label, _value_text(kind, params, f.name, value, info, table, inputs)))
    return rows


def _value_text(
    kind: AnalysisType,
    params: Params,
    name: str,
    value: object,
    info: ParamInfo,
    table: Table,
    inputs: Sequence[str],
) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return _number(value)
    text = str(value).strip()
    if info.from_inputs:
        chosen = kind.selected(table, inputs)
        wanted = input_param(params, name, [c.id for c in chosen])
        return next((c.name for c in chosen if c.id == wanted), NOTHING)
    if info.choices:
        return next((plain_label(label) for v, label in info.choices if v == text), text)
    match info.editor:
        case "column":
            return next((c.name for c in table.columns if c.id == text), NOTHING)
        case "x_range":
            return text or "All"
        case "fixed":
            return _fixed_text(kind, params, text)
        case "shared":
            names = _parameter_names(kind, params)
            parts = [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
            return ", ".join(names.get(p, p) for p in parts) or NOTHING
        case "compare":
            return _compare_text(text, _parameter_names(kind, params))
    return text or NOTHING


def _parameter_names(kind: AnalysisType, params: Params) -> dict[str, str]:
    """The display names of a fit's parameters, by the names that are stored."""
    from curvis.analysis.fit.analyses import CurveFit

    if not isinstance(kind, CurveFit):
        return {}
    return {**dict(kind.parameters(params)), **dict(kind.shareable(params))}


def _fixed_text(kind: AnalysisType, params: Params, text: str) -> str:
    from curvis.analysis.fit.analyses import CurveFit

    if not text:
        return NOTHING
    if not isinstance(kind, CurveFit):
        return text
    try:
        values = kind.fixed_values(params)
    except AnalysisError:
        return text  # as it was typed
    names = _parameter_names(kind, params)
    return ", ".join(f"{names.get(p, p)} = {_number(v)}" for p, v in values.items()) or NOTHING


def _compare_text(text: str, names: dict[str, str]) -> str:
    from curvis.analysis.fit.global_fit import ALL_PARAMETERS, ONE_CURVE_QUESTION, question

    if not text:
        return NOTHING
    return ONE_CURVE_QUESTION if text == ALL_PARAMETERS else question(names.get(text, text))


def _equation_rows(kind: AnalysisType, params: Params) -> list[tuple[str, str]]:
    """The equation of a user-defined fit, then how each of its parameters is fitted."""
    from curvis.analysis.fit.user_analysis import UserFit, user_equation

    equation = user_equation(params)
    if equation is None:
        return [("Equation", NOTHING)]
    settings = kind.settings(params) if isinstance(kind, UserFit) else equation.parameters
    return [
        ("Equation", equation.equation),
        *((f"Parameter {s.shown}", _parameter_text(s)) for s in settings),
    ]


def _parameter_text(s: ParameterSetting) -> str:
    if s.fixed is not None:
        return f"Fixed at {_number(s.fixed)}"
    if s.rule is None:
        text = f"Starts at {_number(s.value)}"
    elif s.factor == 1:
        text = f"Starts at: {s.rule.label}"
    else:
        text = f"Starts at: {_number(s.factor)} × {s.rule.label}"
    if math.isfinite(s.lower):
        text += f", at least {_number(s.lower)}"
    if math.isfinite(s.upper):
        text += f", at most {_number(s.upper)}"
    return text


def _number(value: float) -> str:
    return f"{value:.15g}"
