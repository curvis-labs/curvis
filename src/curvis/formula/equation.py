"""Equations for user-defined curve fits: a formula in X and named parameters.

An equation is written in the formula language, for example
``Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - X)*Hill))``; a leading ``Y =`` may be
typed. Names:

- ``X`` (or ``x``) is the X value.
- A name that is a constant keeps the constant's value: the built-in constants (pi, π,
  e, N_A, R, k_B, h, c, q_e, F) and the project's and global constants passed to
  :func:`parse_equation`.
- Every other name is a parameter. Parameters are listed in the order they first
  appear in the equation.

The math functions and IF may be used; column references, roles and the column
functions (FIRST … COUNT) may not, since an equation is a function of X alone.

:class:`CompiledEquation` evaluates an equation and its derivatives in the parameters
with the formula compiler (NumPy, never ``eval``). The derivatives are computed from
the syntax tree (:func:`derivative`), so fits get an exact Jacobian.

Values follow the formula rules, with one difference: inside an equation, a value may
be infinite on the way to the result, and takes its limit. LN(0) and LOG10(0) are −∞,
EXP of a large number is ∞, a number divided by ±∞ is 0, 10^∞ is ∞ and 10^−∞ is 0, so
``Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - LOG10(X))*Hill))`` at a 0 control is
Bottom (or Top, for a negative Hill slope), as in the built-in dose-response fits. A
form without one limit is empty: ∞ − ∞, 0 · ∞, ∞/∞, division by 0, 0 to a negative
power, 1^±∞, (±∞)^0, a negative number to the power ±∞, −∞ to a power that is not a
whole number, ``%`` with ±∞, two infinities of the same sign compared, and SIN, COS,
TAN, ASIN and ACOS of ±∞. Only the equation's result must be finite: an infinite Y is
empty.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property, lru_cache
from typing import Any

import numpy as np
import numpy.typing as npt

from curvis.formula.ast import (
    Binary,
    BinaryOp,
    Call,
    ColumnRef,
    ConstantRef,
    DeletedRef,
    Function,
    Node,
    Number,
    RoleRef,
    Span,
    Unary,
    UnaryOp,
)
from curvis.formula.compiler import _BINARY, _divide, _Env, _if, _power
from curvis.formula.constants import BUILTIN_VALUES
from curvis.formula.errors import FormulaError
from curvis.formula.parser import Formula, parse

type FloatArray = npt.NDArray[np.float64]

X_NAMES = frozenset({"X", "x"})
"""The names of the X value."""
EXAMPLE = "Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - X)*Hill))"

_Y_PREFIX = re.compile(r"\s*[Yy]\s*=(?![=])")


@dataclass(frozen=True)
class Equation:
    """A parsed equation and the names it uses."""

    text: str
    """As typed (with any leading ``Y =``)."""
    formula: Formula
    """The right-hand side; its spans count from :attr:`offset` in :attr:`text`."""
    offset: int
    parameters: tuple[str, ...]
    """The parameters, in the order they first appear."""
    constants: tuple[str, ...]
    """The constants it uses (built-in, project or global), in order of first use."""

    @property
    def body(self) -> str:
        """The right-hand side as typed."""
        return self.formula.text

    @property
    def display(self) -> str:
        """``Y = …``, as the Analyze dialog renders equations."""
        return f"Y = {self.body.strip()}"


def parse_equation(text: str, constants: Collection[str] = ()) -> Equation:
    """Parse ``text``; ``constants`` are the names of the project's and global constants.

    Raises :class:`FormulaError` with the position of the problem in ``text``."""
    match = _Y_PREFIX.match(text)
    offset = match.end() if match else 0
    body = text[offset:]
    if not body.strip():
        raise FormulaError(
            f"Type an equation in X, for example {EXAMPLE}", offset, max(len(text), offset + 1)
        )
    try:
        formula = parse(body)
    except FormulaError as e:
        raise FormulaError(e.reason, e.start + offset, e.end + offset) from None
    _check_nodes(formula.root, offset)
    known = set(BUILTIN_VALUES) | set(constants)
    if not any(name in X_NAMES for name in formula.constants):
        raise FormulaError(
            "The equation does not use X: write how Y depends on X", offset, len(text)
        )
    parameters = tuple(n for n in formula.constants if n not in X_NAMES and n not in known)
    if not parameters:
        raise FormulaError(
            "The equation has no parameter to fit: use a name such as Top or K", offset, len(text)
        )
    used = tuple(n for n in formula.constants if n not in X_NAMES and n in known)
    return Equation(text, formula, offset, parameters, used)


def equation_body(text: str) -> str:
    """``text`` without a leading ``Y =``."""
    match = _Y_PREFIX.match(text)
    return text[match.end() :] if match else text


def equation_problem(text: str, constants: Collection[str] = ()) -> FormulaError | None:
    """The problem :func:`parse_equation` reports for ``text``, or None."""
    try:
        parse_equation(text, constants)
    except FormulaError as e:
        return e
    return None


def _check_nodes(node: Node, offset: int) -> None:
    def fail(message: str, span: Span) -> None:
        raise FormulaError(message, span.start + offset, span.end + offset)

    match node:
        case ColumnRef(span=span) | DeletedRef(span=span):
            fail("An equation cannot use columns: write X and names of parameters", span)
        case RoleRef(span=span):
            fail("An equation cannot use roles: write X and names of parameters", span)
        case Call(function, args, span):
            if function.is_column_function:
                fail(
                    f"{function.value} reads a whole column, so it cannot be used in an equation",
                    span,
                )
            for arg in args:
                _check_nodes(arg, offset)
        case Unary(_, operand):
            _check_nodes(operand, offset)
        case Binary(_, left, right):
            _check_nodes(left, offset)
            _check_nodes(right, offset)


# --- derivatives ---------------------------------------------------------------------

_NO_SPAN = Span(0, 0)
ZERO = Number(0.0, _NO_SPAN)
ONE = Number(1.0, _NO_SPAN)


def _num(value: float) -> Number:
    return Number(value, _NO_SPAN)


def _is(node: Node, value: float) -> bool:
    return isinstance(node, Number) and node.value == value


def _neg(a: Node) -> Node:
    if _is(a, 0.0):
        return ZERO
    return Unary(UnaryOp.NEG, a, _NO_SPAN)


def _add(a: Node, b: Node) -> Node:
    if _is(a, 0.0):
        return b
    if _is(b, 0.0):
        return a
    return Binary(BinaryOp.ADD, a, b, _NO_SPAN)


def _sub(a: Node, b: Node) -> Node:
    if _is(b, 0.0):
        return a
    if _is(a, 0.0):
        return _neg(b)
    return Binary(BinaryOp.SUB, a, b, _NO_SPAN)


def _mul(a: Node, b: Node) -> Node:
    if _is(a, 0.0) or _is(b, 0.0):
        return ZERO
    if _is(a, 1.0):
        return b
    if _is(b, 1.0):
        return a
    return Binary(BinaryOp.MUL, a, b, _NO_SPAN)


def _div(a: Node, b: Node) -> Node:
    if _is(a, 0.0):
        return ZERO
    if _is(b, 1.0):
        return a
    return Binary(BinaryOp.DIV, a, b, _NO_SPAN)


def _pow(a: Node, b: Node) -> Node:
    return Binary(BinaryOp.POW, a, b, _NO_SPAN)


def _call(function: Function, *args: Node) -> Node:
    return Call(function, args, _NO_SPAN)


def _sign(a: Node) -> Node:
    """1, 0 or −1 by the sign of ``a``: (a > 0) − (a < 0)."""
    return Binary(
        BinaryOp.SUB,
        Binary(BinaryOp.GT, a, ZERO, _NO_SPAN),
        Binary(BinaryOp.LT, a, ZERO, _NO_SPAN),
        _NO_SPAN,
    )


def _uses(node: Node, name: str) -> bool:
    match node:
        case ConstantRef(n):
            return n == name
        case Unary(_, operand):
            return _uses(operand, name)
        case Binary(_, left, right):
            return _uses(left, name) or _uses(right, name)
        case Call(_, args):
            return any(_uses(a, name) for a in args)
    return False


def derivative(node: Node, name: str) -> Node:
    """The derivative of ``node`` in the name ``name``, as a syntax tree (with the trivial
    simplifications that keep 0 · ∞ out). Comparisons have derivative 0; ABS has
    derivative sign(u)·u', IF(c, a, b) has IF(c, a', b')."""
    if not _uses(node, name):
        return ZERO
    match node:
        case ConstantRef():
            return ONE
        case Unary(op, operand):
            d = derivative(operand, name)
            return d if op is UnaryOp.POS else _neg(d)
        case Binary(op, a, b):
            return _binary_derivative(node, op, a, b, name)
        case Call(function, args):
            return _call_derivative(node, function, args, name)
    raise AssertionError(node)  # pragma: no cover


def _binary_derivative(node: Node, op: BinaryOp, a: Node, b: Node, name: str) -> Node:
    if op.is_comparison:
        return ZERO
    da, db = derivative(a, name), derivative(b, name)
    match op:
        case BinaryOp.ADD:
            return _add(da, db)
        case BinaryOp.SUB:
            return _sub(da, db)
        case BinaryOp.MUL:
            return _add(_mul(da, b), _mul(a, db))
        case BinaryOp.DIV:
            return _sub(_div(da, b), _div(_mul(a, db), _pow(b, _num(2.0))))
        case BinaryOp.MOD:
            # a % b = a − b·floor(a/b), and floor(a/b) = (a − a % b)/b.
            quotient = _div(_sub(a, node), b)
            return _sub(da, _mul(quotient, db))
        case BinaryOp.POW:
            if _is(db, 0.0):  # a^c: c·a^(c − 1)·a'
                return _mul(_mul(b, _pow(a, _sub(b, ONE))), da)
            log_a = _call(Function.LN, a)
            if _is(da, 0.0):  # c^b: c^b·ln(c)·b'
                return _mul(_mul(node, log_a), db)
            return _mul(node, _add(_mul(db, log_a), _div(_mul(b, da), a)))
    raise AssertionError(op)  # pragma: no cover


def _call_derivative(node: Node, function: Function, args: tuple[Node, ...], name: str) -> Node:
    if function is Function.IF:
        condition, a, b = args
        return _call(Function.IF, condition, derivative(a, name), derivative(b, name))
    (u,) = args
    du = derivative(u, name)
    one_minus_square = _sub(ONE, _pow(u, _num(2.0)))
    match function:
        case Function.EXP:
            return _mul(node, du)
        case Function.LN:
            return _div(du, u)
        case Function.LOG10:
            return _div(du, _mul(u, _num(math.log(10.0))))
        case Function.SQRT:
            return _div(du, _mul(_num(2.0), node))
        case Function.ABS:
            return _mul(_sign(u), du)
        case Function.SIN:
            return _mul(_call(Function.COS, u), du)
        case Function.COS:
            return _neg(_mul(_call(Function.SIN, u), du))
        case Function.TAN:
            return _div(du, _pow(_call(Function.COS, u), _num(2.0)))
        case Function.ASIN:
            return _div(du, _call(Function.SQRT, one_minus_square))
        case Function.ACOS:
            return _neg(_div(du, _call(Function.SQRT, one_minus_square)))
        case Function.ATAN:
            return _div(du, _add(ONE, _pow(u, _num(2.0))))
    raise AssertionError(function)  # pragma: no cover - column functions are refused


# --- evaluation ----------------------------------------------------------------------

# The formula compiler's operations, but a value may be infinite (its limit) until the
# end, where an infinite result becomes NaN. Every form without a single limit is NaN.


def _where_nan(result: Any, nan: Any) -> Any:
    """``result`` with NaN where ``nan`` holds (both arrays or both scalars, or mixed)."""
    if isinstance(result, np.ndarray) and result.ndim:
        if np.any(nan):
            result = np.where(nan, np.nan, result)
        return result
    return np.nan if bool(np.any(nan)) else float(result)


def _any_inf(*values: Any) -> bool:
    return any(bool(np.isinf(v).any()) for v in values)


def _limit_mod(a: Any, b: Any) -> Any:
    result = np.mod(a, b)
    if not _any_inf(a, b):
        return result
    return _where_nan(result, np.isinf(a) | np.isinf(b))


def _limit_power(a: Any, b: Any) -> Any:
    """a ^ b with the compiler's exact powers; NaN for 0 to a negative power, 1^±∞,
    (±∞)^0, a negative number to the power ±∞ and −∞ to a power that is not whole."""
    result = _power(a, b)
    if not _any_inf(a, b, result):  # every form below has an infinity in or out
        return result
    a_inf, b_inf = np.isinf(a), np.isinf(b)
    with np.errstate(invalid="ignore"):
        not_whole = b_inf | (np.asarray(b) != np.floor(b))
    nan = (
        ((a == 0) & (b < 0))
        | ((a == 1) & b_inf)
        | (a_inf & (b == 0))
        | ((a < 0) & b_inf)
        | (np.isneginf(a) & not_whole)
    )
    return _where_nan(result, nan)


def _limit_comparison(op: BinaryOp) -> Any:
    """The compiler's comparison, NaN where both sides are the same infinity (which of
    two numbers too large to store is larger is not known)."""
    compare = _BINARY[op]

    def run(a: Any, b: Any) -> Any:
        result = compare(a, b)
        if not _any_inf(a):
            return result
        return _where_nan(result, np.isinf(a) & (np.asarray(a) == b))

    return run


_LIMIT_BINARY: dict[BinaryOp, Any] = {
    **_BINARY,
    BinaryOp.DIV: _divide,  # division by 0 is NaN (its limit depends on the side)
    BinaryOp.MOD: _limit_mod,
    BinaryOp.POW: _limit_power,
    **{op: _limit_comparison(op) for op in BinaryOp if op.is_comparison},
}


def _limit_row_by_row(ufunc: np.ufunc, at_infinity: bool) -> Any:
    """A math function of one value per row, as the compiler's; ``at_infinity`` False
    makes ±∞ in NaN out (SIN, COS … have no limit there)."""

    def apply(env: _Env, value: Any) -> Any:
        array = value if isinstance(value, np.ndarray) else np.array([value], dtype=np.float64)
        result = ufunc(array)
        if not at_infinity and np.isinf(array).any():
            result = np.where(np.isinf(array), np.nan, result)
        return result if isinstance(value, np.ndarray) else float(result[0])

    return apply


_LIMIT_FUNCTIONS: dict[Function, Any] = {
    Function.EXP: _limit_row_by_row(np.exp, True),
    Function.LN: _limit_row_by_row(np.log, True),
    Function.LOG10: _limit_row_by_row(np.log10, True),
    Function.SQRT: _limit_row_by_row(np.sqrt, True),
    Function.ABS: _limit_row_by_row(np.abs, True),
    Function.SIN: _limit_row_by_row(np.sin, False),
    Function.COS: _limit_row_by_row(np.cos, False),
    Function.TAN: _limit_row_by_row(np.tan, False),
    Function.ASIN: _limit_row_by_row(np.arcsin, False),
    Function.ACOS: _limit_row_by_row(np.arccos, False),
    Function.ATAN: _limit_row_by_row(np.arctan, True),
    Function.IF: _if,
}


class _Tape:
    """Several formulas evaluated together, each distinct subexpression once.

    The steps are those of :class:`~curvis.formula.compiler.CompiledFormula` (the same
    NumPy operations in the same order, so the same finite results to the last bit),
    except that a value may be infinite until the end (see the module's notes); a fit
    evaluates the equation and its derivatives hundreds of times, and the derivatives
    share most of their terms."""

    def __init__(self, roots: Sequence[Node], names: Sequence[str]) -> None:
        self._names = {n: i for i, n in enumerate(names)}
        self._index: dict[tuple[object, ...], int] = {}
        self._steps: list[tuple[str, object, tuple[int, ...]]] = []
        self.outputs = tuple(self._add(root) for root in roots)

    def _add(self, node: Node) -> int:
        match node:
            case Number(value):
                key: tuple[object, ...] = ("number", value)
                step: tuple[str, object, tuple[int, ...]] = ("number", value, ())
            case ConstantRef(name) if name in X_NAMES:
                key, step = ("x",), ("x", None, ())
            case ConstantRef(name):
                key, step = ("name", name), ("name", self._names[name], ())
            case Unary(op, operand):
                inner = self._add(operand)
                if op is UnaryOp.POS:
                    return inner
                key, step = ("neg", inner), ("neg", None, (inner,))
            case Binary(op, left, right):
                args = (self._add(left), self._add(right))
                key, step = ("binary", op, *args), ("binary", _LIMIT_BINARY[op], args)
            case Call(function, args):
                indices = tuple(self._add(a) for a in args)
                key = ("call", function, *indices)
                step = ("call", _LIMIT_FUNCTIONS[function], indices)
            case _:  # pragma: no cover - refused when the equation is parsed
                raise AssertionError(node)
        found = self._index.get(key)
        if found is None:
            found = self._index[key] = len(self._steps)
            self._steps.append(step)
        return found

    def run(self, x: FloatArray, values: Sequence[Any]) -> list[FloatArray]:
        """Each formula at ``x`` (float64) with ``values`` of the names; a result of
        ±inf is NaN (values on the way may be infinite)."""
        env = _Env((x,), (), tuple(values), len(x), [])
        results: list[Any] = []
        with np.errstate(all="ignore"):
            for kind, payload, args in self._steps:
                if kind == "binary":
                    op: Any = payload
                    results.append(op(results[args[0]], results[args[1]]))
                elif kind == "call":
                    impl: Any = payload
                    results.append(impl(env, *(results[i] for i in args)))
                elif kind == "neg":
                    results.append(np.negative(results[args[0]]))
                elif kind == "x":
                    results.append(x)
                elif kind == "name":
                    assert isinstance(payload, int)
                    results.append(values[payload])
                else:
                    results.append(payload)
            out: list[FloatArray] = []
            for i in self.outputs:
                column = np.empty(len(x), dtype=np.float64)
                column[...] = results[i]
                np.copyto(column, np.nan, where=np.isinf(column))
                out.append(column)
        return out


class CompiledEquation:
    """An equation ready to evaluate at X for parameter values (a vector, in the order
    of :attr:`Equation.parameters`) with the given constant values."""

    def __init__(self, equation: Equation, constants: Mapping[str, float]) -> None:
        self.equation = equation
        self.parameters = equation.parameters
        missing = [n for n in equation.constants if n not in constants and n not in BUILTIN_VALUES]
        if missing:
            raise FormulaError(f"Unknown constant '{missing[0]}'", 0)
        self._constant_values = tuple(
            float(constants[n]) if n in constants else BUILTIN_VALUES[n] for n in equation.constants
        )
        self._names = (*equation.parameters, *equation.constants)
        self._value = _Tape([equation.formula.root], self._names)

    @property
    def constants(self) -> tuple[tuple[str, float], ...]:
        """The constants the equation uses, with the values it was compiled with."""
        return tuple(zip(self.equation.constants, self._constant_values, strict=True))

    @cached_property
    def _derivatives(self) -> _Tape:
        root = self.equation.formula.root
        return _Tape([derivative(root, p) for p in self.parameters], self._names)

    def _values(self, p: Sequence[float] | FloatArray) -> list[float]:
        if len(p) != len(self.parameters):
            raise ValueError(f"expected {len(self.parameters)} parameter values, got {len(p)}")
        return [float(v) for v in p] + list(self._constant_values)

    def _many(self, x: npt.ArrayLike, p: FloatArray) -> tuple[FloatArray, list[Any], int]:
        """X and the values for many parameter vectors, one after another in one column."""
        sets = len(p)
        xs = np.asarray(x, dtype=np.float64)
        flat = np.broadcast_to(xs, (sets, xs.shape[-1])).ravel()
        n = xs.shape[-1]
        return flat, [*(np.repeat(p[:, i], n) for i in range(p.shape[1])),
                      *self._constant_values], sets  # fmt: skip

    def __call__(self, x: npt.ArrayLike, p: Sequence[float] | FloatArray) -> FloatArray:
        """Y at ``x``; NaN where the equation is not defined. ``p`` of shape (sets,
        parameters) gives (sets, points), with X one row for all sets or one per set."""
        if isinstance(p, np.ndarray) and p.ndim == 2:
            many, values, sets = self._many(x, p)
            return self._value.run(many, values)[0].reshape(sets, -1)
        xs = np.asarray(x, dtype=np.float64)
        flat = np.ascontiguousarray(xs.reshape(-1))
        return self._value.run(flat, self._values(p))[0].reshape(xs.shape)

    def jacobian(self, x: npt.ArrayLike, p: Sequence[float] | FloatArray) -> FloatArray:
        """dY/dp, shape (len(x), number of parameters), with the sets of ``p`` in front."""
        if isinstance(p, np.ndarray) and p.ndim == 2:
            many, values, sets = self._many(x, p)
            columns = self._derivatives.run(many, values)
            return np.stack([c.reshape(sets, -1) for c in columns], axis=-1)
        xs = np.ascontiguousarray(np.asarray(x, dtype=np.float64).reshape(-1))
        out = np.empty((len(xs), len(self.parameters)))
        for j, column in enumerate(self._derivatives.run(xs, self._values(p))):
            out[:, j] = column
        return out


@lru_cache(maxsize=64)
def _compiled(text: str, constants: tuple[tuple[str, float], ...]) -> CompiledEquation:
    values = dict(constants)
    return CompiledEquation(parse_equation(text, values), values)


def compile_equation(text: str, constants: Mapping[str, float] | None = None) -> CompiledEquation:
    """Parse and compile ``text`` (cached). ``constants`` are the project's and global
    constants by name; raises :class:`FormulaError`."""
    return _compiled(text, tuple(sorted((constants or {}).items())))
