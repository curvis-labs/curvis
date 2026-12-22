"""User-defined curve fits (step 9.2): an equation typed in the formula language,
fitted with the nonlinear engine from the user's initial values.

A :class:`UserEquation` is plain data: a name, the equation text and a
:class:`ParameterSetting` for each parameter (display name, initial value as a number
or a rule times a factor, bounds, or a fixed value). It is stored in a project, in the
Settings, in ``.cvfit`` files, and as a copy in each analysis that uses it.

Definitions (as ``validation/r/scripts/user_defined_fit.R``):

- Initial-value rules are computed on the points that are fitted (after missing and
  excluded values and the X range are left out); see :class:`Rule`.
- The fit runs once, from the initial values (built-in fits try several starts), with
  the equation's own derivative as the Jacobian (:mod:`curvis.formula.equation`).
- A free parameter that ends on one of its bounds makes the fit ambiguous.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from curvis.analysis.fit.engine import Constraints, FitModel, NonlinearFit, fit_model
from curvis.analysis.fit.global_fit import GlobalFit, fit_global
from curvis.data import new_id
from curvis.formula.equation import CompiledEquation, Equation, compile_equation, parse_equation

if TYPE_CHECKING:
    from curvis.analysis.fit.points import Points

type FloatArray = npt.NDArray[np.float64]

DEFAULT_INITIAL = 1.0
"""The initial value of a parameter nobody set."""
EQUATION_VERSION = 1
"""Version of an equation's JSON (in project.json, the Settings and .cvfit files)."""
FIT_FILE_SUFFIX = ".cvfit"
FIT_FILE_FORMAT = "curvis-fit"
METHOD = "User-defined equation fit (least squares)"
MAX_EQUATION_NAME = 60
"""Longest saved-equation name, in characters."""
MAX_EQUATIONS = 100
"""Saved equations kept in one place (a project, or the Settings) at most."""


class Rule(StrEnum):
    """Initial values computed from the fitted points."""

    Y_AT_X_MIN = "y_at_x_min"
    Y_AT_X_MAX = "y_at_x_max"
    Y_MIN = "y_min"
    Y_MAX = "y_max"
    Y_MID = "y_mid"
    X_MIN = "x_min"
    X_MAX = "x_max"
    X_MID = "x_mid"
    X_AT_Y_MIN = "x_at_y_min"
    X_AT_Y_MAX = "x_at_y_max"
    X_AT_Y_MID = "x_at_y_mid"

    @property
    def label(self) -> str:
        return _RULE_LABELS[self]

    def compute(self, x: FloatArray, y: FloatArray) -> float:
        """The rule on the points (x, y); NaN without points.

        "Y at smallest X" is the mean of the Y values there; "X at smallest Y" is the X
        of the smallest Y, and of several equal ones the smallest X; "X at middle Y" is
        the X of the point whose Y is nearest (smallest + largest Y) / 2."""
        if len(x) == 0:
            return math.nan
        y_min, y_max = float(np.min(y)), float(np.max(y))
        x_min, x_max = float(np.min(x)), float(np.max(x))
        match self:
            case Rule.Y_AT_X_MIN:
                return float(np.mean(y[x == x_min]))
            case Rule.Y_AT_X_MAX:
                return float(np.mean(y[x == x_max]))
            case Rule.Y_MIN:
                return y_min
            case Rule.Y_MAX:
                return y_max
            case Rule.Y_MID:
                return (y_min + y_max) / 2
            case Rule.X_MIN:
                return x_min
            case Rule.X_MAX:
                return x_max
            case Rule.X_MID:
                return (x_min + x_max) / 2
            case Rule.X_AT_Y_MIN:
                return float(np.min(x[y == y_min]))
            case Rule.X_AT_Y_MAX:
                return float(np.min(x[y == y_max]))
            case Rule.X_AT_Y_MID:
                d = np.abs(y - (y_min + y_max) / 2)
                return float(np.min(x[d == np.min(d)]))
        raise AssertionError(self)  # pragma: no cover


_RULE_LABELS = {
    Rule.Y_AT_X_MIN: "Y at smallest X",
    Rule.Y_AT_X_MAX: "Y at largest X",
    Rule.Y_MIN: "Smallest Y",
    Rule.Y_MAX: "Largest Y",
    Rule.Y_MID: "Middle Y",
    Rule.X_MIN: "Smallest X",
    Rule.X_MAX: "Largest X",
    Rule.X_MID: "Middle X",
    Rule.X_AT_Y_MIN: "X at smallest Y",
    Rule.X_AT_Y_MAX: "X at largest Y",
    Rule.X_AT_Y_MID: "X at middle Y",
}


@dataclass(frozen=True)
class ParameterSetting:
    """How one parameter is fitted. The initial value is :attr:`rule` times
    :attr:`factor` when a rule is set, else :attr:`value`. A :attr:`fixed` value keeps
    the parameter out of the fit."""

    name: str
    label: str = ""
    """Display name in results ("" for the name itself)."""
    value: float = DEFAULT_INITIAL
    rule: Rule | None = None
    factor: float = 1.0
    fixed: float | None = None
    lower: float = -math.inf
    upper: float = math.inf

    @property
    def shown(self) -> str:
        return self.label.strip() or self.name

    def initial(self, x: FloatArray, y: FloatArray) -> float:
        if self.fixed is not None:
            return self.fixed
        if self.rule is not None:
            return self.factor * self.rule.compute(x, y)
        return self.value

    def problem(self) -> str | None:
        """Why these settings cannot be used, or None."""
        for what, v in (("initial value", self.value), ("factor", self.factor)):
            if not math.isfinite(v):
                return f"The {what} of {self.shown} must be a finite number."
        if self.fixed is not None and not math.isfinite(self.fixed):
            return f"The fixed value of {self.shown} must be a finite number."
        if math.isnan(self.lower) or math.isnan(self.upper) or self.lower >= self.upper:
            return f"The lower limit of {self.shown} must be below its upper limit."
        if self.fixed is None and self.rule is None and not self.lower <= self.value <= self.upper:
            return f"The initial value of {self.shown} is outside its limits."
        return None


@dataclass(frozen=True)
class UserEquation:
    """A saved equation: its name, text and parameter settings (by parameter name;
    parameters without one get the defaults)."""

    name: str
    equation: str
    parameters: tuple[ParameterSetting, ...] = ()
    id: str = field(default_factory=new_id)

    def setting(self, name: str) -> ParameterSetting:
        for s in self.parameters:
            if s.name == name:
                return s
        return ParameterSetting(name)

    def parse(self, constants: Mapping[str, float] | Sequence[str] = ()) -> Equation:
        """The parsed equation; raises :class:`~curvis.formula.FormulaError`."""
        return parse_equation(self.equation, list(constants))

    def settings(self, parsed: Equation) -> tuple[ParameterSetting, ...]:
        """A setting for each parameter of ``parsed``, in its order."""
        return tuple(self.setting(p) for p in parsed.parameters)

    def with_parameters(self, parsed: Equation) -> UserEquation:
        """This equation with exactly one setting per parameter of ``parsed``."""
        return replace(self, parameters=self.settings(parsed))

    def fixed(self) -> dict[str, float]:
        return {s.name: s.fixed for s in self.parameters if s.fixed is not None}


def bounds_of(settings: Sequence[ParameterSetting]) -> dict[str, tuple[float, float]]:
    """The limits of the free parameters that have any."""
    return {
        s.name: (s.lower, s.upper)
        for s in settings
        if s.fixed is None and (math.isfinite(s.lower) or math.isfinite(s.upper))
    }


def clean_name(name: str) -> str:
    """``name`` with runs of white space made one space, trimmed."""
    return " ".join(name.split())


def equation_name_problem(name: str) -> str | None:
    """Why ``name`` cannot name a saved equation, or None. A clash is not a problem
    here: saving asks to replace it."""
    clean = clean_name(name)
    if not clean:
        return "Enter a name for the equation."
    if len(clean) > MAX_EQUATION_NAME:
        return f"An equation name can have at most {MAX_EQUATION_NAME} characters."
    return None


def find_equation(equations: Sequence[UserEquation], name: str) -> UserEquation | None:
    """The equation called ``name`` (ignoring case and extra spaces), or None."""
    key = clean_name(name).casefold()
    return next((e for e in equations if clean_name(e.name).casefold() == key), None)


# --- JSON ------------------------------------------------------------------------------


def _number(value: float) -> float | str:
    """JSON has no infinity: limits are written "Inf" and "-Inf"."""
    if math.isinf(value):
        return "Inf" if value > 0 else "-Inf"
    return value


def _read_number(value: Any, what: str) -> float:
    if value in ("Inf", "-Inf"):
        return math.inf if value == "Inf" else -math.inf
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{what} must be a number")
    return float(value)


def setting_to_json(s: ParameterSetting) -> dict[str, Any]:
    out: dict[str, Any] = {"name": s.name}
    if s.label:
        out["label"] = s.label
    if s.rule is not None:
        out["rule"] = s.rule.value
        out["factor"] = s.factor
    else:
        out["value"] = s.value
    if s.fixed is not None:
        out["fixed"] = s.fixed
    if s.lower != -math.inf:
        out["lower"] = _number(s.lower)
    if s.upper != math.inf:
        out["upper"] = _number(s.upper)
    return out


def setting_from_json(data: Any) -> ParameterSetting:
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        raise ValueError("a parameter needs a name")
    label = data.get("label", "")
    if not isinstance(label, str):
        raise ValueError("a parameter's label must be text")
    rule = Rule(data["rule"]) if "rule" in data else None
    fixed = data.get("fixed")
    return ParameterSetting(
        data["name"],
        label,
        _read_number(data.get("value", DEFAULT_INITIAL), "an initial value"),
        rule,
        _read_number(data.get("factor", 1.0), "a factor"),
        None if fixed is None else _read_number(fixed, "a fixed value"),
        _read_number(data.get("lower", "-Inf"), "a lower limit"),
        _read_number(data.get("upper", "Inf"), "an upper limit"),
    )


def equation_to_json(e: UserEquation) -> dict[str, Any]:
    return {
        "version": EQUATION_VERSION,
        "id": e.id,
        "name": e.name,
        "equation": e.equation,
        "parameters": [setting_to_json(s) for s in e.parameters],
    }


def equation_from_json(data: Any) -> UserEquation:
    """Raises ``ValueError`` for anything that is not an equation of a known version."""
    if not isinstance(data, dict):
        raise ValueError("an equation must be an object")
    version = data.get("version", EQUATION_VERSION)
    if not isinstance(version, int) or version > EQUATION_VERSION:
        raise ValueError("the equation was saved by a newer version of Curvis")
    name, text = data.get("name"), data.get("equation")
    if not isinstance(name, str) or not isinstance(text, str):
        raise ValueError("an equation needs a name and an equation")
    parameters = data.get("parameters", [])
    if not isinstance(parameters, list):
        raise ValueError("an equation's parameters must be a list")
    equation_id = data.get("id")
    return UserEquation(
        name,
        text,
        tuple(setting_from_json(p) for p in parameters),
        equation_id if isinstance(equation_id, str) and equation_id else new_id(),
    )


def equation_to_text(e: UserEquation) -> str:
    """The equation as one line of JSON (how an analysis stores its copy)."""
    return json.dumps(equation_to_json(e), separators=(",", ":"), ensure_ascii=False)


def equation_from_text(text: str) -> UserEquation:
    """Raises ``ValueError``."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError("the equation is not valid JSON") from None
    return equation_from_json(data)


def fit_file_content(equations: Sequence[UserEquation]) -> str:
    """The text of a ``.cvfit`` file holding ``equations``."""
    data = {
        "format": FIT_FILE_FORMAT,
        "version": EQUATION_VERSION,
        "equations": [equation_to_json(e) for e in equations],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def read_fit_file(text: str) -> list[UserEquation]:
    """The equations in a ``.cvfit`` file, each with a new id. Raises ``ValueError``
    with a plain sentence."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError("The file is not a Curvis equation file.") from None
    if not isinstance(data, dict) or data.get("format") != FIT_FILE_FORMAT:
        raise ValueError("The file is not a Curvis equation file.")
    version = data.get("version")
    if not isinstance(version, int) or version > EQUATION_VERSION:
        raise ValueError(
            "The file was saved by a newer version of Curvis. Update Curvis to open it."
        )
    items = data.get("equations")
    if not isinstance(items, list) or not items:
        raise ValueError("The file holds no equations.")
    try:
        return [replace(equation_from_json(item), id=new_id()) for item in items]
    except (ValueError, KeyError):
        raise ValueError("The file is damaged: an equation in it cannot be read.") from None


# --- fitting ---------------------------------------------------------------------------


class UserModel(FitModel):
    """A :class:`FitModel` evaluating a compiled equation and its exact derivative."""

    def __init__(self, compiled: CompiledEquation, name: str = "") -> None:
        self.compiled = compiled
        self.name = name or "user-defined equation"
        self.parameters = compiled.parameters

    def identity(self) -> tuple[Any, ...]:
        text = self.compiled.equation.text
        return (*super().identity(), text, self.compiled.constants)

    def f(self, x: FloatArray, p: FloatArray) -> FloatArray:
        return self.compiled(x, p)

    def jacobian(self, x: FloatArray, p: FloatArray) -> FloatArray | None:
        """The exact derivative; where it is not finite (an infinite X, such as log10 of
        a zero concentration, where the curve has reached its limit), 0."""
        jac = self.compiled.jacobian(x, p)
        jac[~np.isfinite(jac)] = 0.0
        return jac


def initial_values(settings: Sequence[ParameterSetting], points: Points) -> FloatArray:
    """The initial value of each parameter (a fixed one at its value)."""
    return np.array([s.initial(points.x, points.y) for s in settings], dtype=np.float64)


def fit_user_equation(
    equation: UserEquation,
    points: Points,
    constants: Mapping[str, float] | None = None,
    confidence: float = 0.95,
) -> NonlinearFit:
    """Fit ``equation`` to ``points`` from its initial values. Raises
    :class:`~curvis.formula.FormulaError` for an equation that does not parse."""
    compiled = compile_equation(equation.equation, constants)
    settings = equation.settings(compiled.equation)
    fixed = {s.name: s.fixed for s in settings if s.fixed is not None}
    bounds = bounds_of(settings)
    start = initial_values(settings, points)
    start = np.where(np.isfinite(start), start, DEFAULT_INITIAL)
    labels = {s.name: s.shown for s in settings}
    model = UserModel(compiled, equation.name)
    fit = fit_model(model, points, Constraints(fixed, bounds), start, confidence, labels=labels)
    if not fit.converged and points.n:
        with np.errstate(all="ignore"):
            at_start = model.f(points.x, np.clip(start, *_limits(settings)))
        empty = ~np.isfinite(at_start)
        if np.any(empty):
            from curvis.analysis.compare.common import number

            x = float(points.x[np.argmax(empty)])
            message = (
                f"The equation has no value at X = {number(x)} with the initial values. "
                "Change the initial values, or leave that X out with the X range."
            )
            fit = replace(fit, message=message)
    return fit


def _limits(settings: Sequence[ParameterSetting]) -> tuple[FloatArray, FloatArray]:
    low = np.array([s.lower if s.fixed is None else s.fixed for s in settings])
    high = np.array([s.upper if s.fixed is None else s.fixed for s in settings])
    return low, high


def global_initial_values(
    settings: Sequence[ParameterSetting], points: Sequence[Points], shared: Sequence[str]
) -> FloatArray:
    """Initial values of a global fit, shape (series, parameters): a rule is computed on
    each series' own points for a parameter that is not shared, and on the points of
    all series together for a shared one."""
    all_x = np.concatenate([p.x for p in points]) if points else np.empty(0)
    all_y = np.concatenate([p.y for p in points]) if points else np.empty(0)
    rows = []
    for p in points:
        rows.append(
            [s.initial(all_x, all_y) if s.name in shared else s.initial(p.x, p.y) for s in settings]
        )
    return np.array(rows, dtype=np.float64).reshape(len(points), len(settings))


def fit_user_global(
    equation: UserEquation,
    points: Sequence[Points],
    shared: Sequence[str],
    constants: Mapping[str, float] | None = None,
    confidence: float = 0.95,
    extra_starts: Sequence[FloatArray] = (),
    series_labels: Sequence[str] = (),
    weights: Sequence[FloatArray] | None = None,
    only_extra: bool = False,
) -> GlobalFit:
    """Fit ``equation`` to several series at once from its initial values (then from
    ``extra_starts``), the parameters in ``shared`` shared. ``only_extra``: start from
    ``extra_starts`` alone (the rounds of a weighted fit). ``weights``: see
    :func:`~curvis.analysis.fit.global_fit.fit_global`."""
    compiled = compile_equation(equation.equation, constants)
    settings = equation.settings(compiled.equation)
    fixed = {s.name: s.fixed for s in settings if s.fixed is not None}
    bounds = bounds_of(settings)
    start = global_initial_values(settings, points, shared)
    start = np.where(np.isfinite(start), start, DEFAULT_INITIAL)
    labels = {s.name: s.shown for s in settings}
    model = UserModel(compiled, equation.name)
    return fit_global(
        model, points, shared, Constraints(fixed, bounds),
        list(extra_starts) if only_extra and extra_starts else [start, *extra_starts],
        confidence, labels=labels, series_labels=series_labels, weights=weights,
    )  # fmt: skip
