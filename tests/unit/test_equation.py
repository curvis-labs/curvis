"""Equations of user-defined fits (curvis.formula.equation): names, checks with
positions, evaluation and the exact derivative."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curvis.formula import FormulaError
from curvis.formula.equation import (
    compile_equation,
    derivative,
    equation_problem,
    parse_equation,
)


def test_parameters_in_order_of_first_appearance() -> None:
    e = parse_equation("Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - X)*Hill))")
    assert e.parameters == ("Bottom", "Top", "LogEC50", "Hill")
    assert e.constants == ()


def test_y_prefix_is_accepted_and_positions_count_from_the_text() -> None:
    e = parse_equation("Y = A*X")
    assert e.parameters == ("A",)
    assert e.body == " A*X"
    with pytest.raises(FormulaError) as info:
        parse_equation("Y = A*X +")
    assert info.value.start == 9


def test_lower_case_x_is_x() -> None:
    assert parse_equation("A*x + B").parameters == ("A", "B")


def test_constants_keep_their_values() -> None:
    e = parse_equation("A*e^(-K*X) + c + T", constants=["T"])
    assert e.parameters == ("A", "K")
    assert e.constants == ("e", "c", "T")
    compiled = compile_equation("A*e^(-K*X) + T", {"T": 2.0})
    assert compiled(np.array([0.0]), [3.0, 1.0])[0] == pytest.approx(5.0)


@pytest.mark.parametrize(
    ("text", "start", "message"),
    [
        ("", 0, "Type an equation"),
        ("A*[Signal]", 2, "cannot use columns"),
        ("A*{a}", 2, "cannot use roles"),
        ("A*MEAN(X)", 2, "MEAN reads a whole column"),
        ("A + B", 0, "does not use X"),
        ("X*pi", 0, "no parameter"),
        ("A*X +", 5, "ends where a value is expected"),
        ("A*FOO(X)", 2, "Unknown function"),
    ],
)
def test_problems_say_where(text: str, start: int, message: str) -> None:
    problem = equation_problem(text)
    assert problem is not None
    assert problem.start == start
    assert message in problem.reason


def test_too_few_arguments_are_reported() -> None:
    assert equation_problem("A*IF(X, 1)") is not None


EQUATIONS = [
    "Plateau + (Y0 - Plateau)*EXP(-K*X)",
    "Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - X)*Hill))",
    "IF(X < X0, Y0, Plateau + (Y0 - Plateau)*EXP(-K*(X - X0)))",
    "Mesor + Amp*COS(2*pi*(X - Acro)/24)",
    "A*LN(1 + B*X) + C*LOG10(D + X)",
    "M*(1 - EXP(-K*SQRT(X)))",
    "Base + H*EXP(-ABS(X - C)/W)",
    "A*SIN(B*X) + TAN(C*X/10) + ATAN(D*X)",
    "A*ASIN(X/(10*B)) + ACOS(X/(10*C))",
    "A^X + X^B + A^(B*X) - -C/X",
    "A*X % B + +C",
]
POINT = {"Plateau": 10.0, "Y0": 100.0, "K": 0.3, "Bottom": 5.0, "Top": 90.0, "LogEC50": 2.0,
         "Hill": 1.3, "X0": 2.5, "Mesor": 50.0, "Amp": 12.0, "Acro": 14.0, "A": 1.7, "B": 0.8,
         "C": 3.0, "D": 2.0, "M": 90.0, "Base": 2.0, "H": 30.0, "W": 2.5}  # fmt: skip


@pytest.mark.parametrize("text", EQUATIONS)
def test_derivative_matches_central_differences(text: str) -> None:
    compiled = compile_equation(text)
    x = np.array([0.3, 1.1, 2.0, 3.7, 4.9, 7.25])
    p = np.array([POINT[n] for n in compiled.parameters])
    jac = compiled.jacobian(x, p)
    for j in range(len(p)):
        h = 1e-6 * max(abs(p[j]), 1.0)
        up, down = p.copy(), p.copy()
        up[j] += h
        down[j] -= h
        numeric = (compiled(x, up) - compiled(x, down)) / (2 * h)
        np.testing.assert_allclose(jac[:, j], numeric, rtol=1e-5, atol=1e-7)


@settings(max_examples=60, deadline=None)
@given(
    a=st.floats(0.1, 5.0),
    b=st.floats(-3.0, 3.0),
    x=st.floats(0.1, 5.0),
)
def test_derivative_of_a_power_tower(a: float, b: float, x: float) -> None:
    compiled = compile_equation("A^(B*X)*X^B")
    jac = compiled.jacobian(np.array([x]), [a, b])
    expected_a = b * x * a ** (b * x - 1) * x**b
    expected_b = a ** (b * x) * x**b * (x * math.log(a) + math.log(x))
    assert jac[0, 0] == pytest.approx(expected_a, rel=1e-9, abs=1e-12)
    assert jac[0, 1] == pytest.approx(expected_b, rel=1e-9, abs=1e-12)


def test_a_parameter_the_equation_does_not_use_has_derivative_zero() -> None:
    e = parse_equation("A*X + B")
    assert derivative(e.formula.root, "C").value == 0.0  # type: ignore[union-attr]


def test_values_follow_the_formula_rules() -> None:
    compiled = compile_equation("A/X + LN(X - B)")
    y = compiled(np.array([0.0, 1.0, 3.0]), [1.0, 2.0])
    assert math.isnan(y[0])  # 1/0 is empty
    assert math.isnan(y[1])  # LN of a negative number is empty
    assert y[2] == pytest.approx(1 / 3)


DOSE = "Bottom + (Top - Bottom)/(1 + 10^((LogEC50 - LOG10(X))*Hill))"


@pytest.mark.parametrize(("hill", "plateau"), [(1.3, 5.0), (-1.3, 90.0)])
def test_a_zero_concentration_takes_the_curves_limit(hill: float, plateau: float) -> None:
    compiled = compile_equation(DOSE)
    y = compiled(np.array([0.0, 1e-300, 100.0]), [5.0, 90.0, 2.0, hill])
    assert y[0] == plateau  # LOG10(0) = -inf, 10^(±inf) is inf or 0
    assert y[1] == pytest.approx(plateau)
    assert y[2] == pytest.approx(47.5)
    jac = compiled.jacobian(np.array([0.0]), [5.0, 90.0, 2.0, hill])
    assert jac[0, 0] == (1.0 if hill > 0 else 0.0)  # dY/dBottom
    assert jac[0, 1] == (0.0 if hill > 0 else 1.0)  # dY/dTop


@pytest.mark.parametrize(
    ("text", "x", "expected"),
    [
        ("A*EXP(-B/X^2)", 1e-160, 0.0),  # EXP(-inf) = 0
        ("A/(1 + EXP(B*X))", 1000.0, 0.0),  # A/inf = 0
        ("A*ATAN(B/X^0.5)", 0.0, math.nan),  # B/0 is empty: its limit depends on the side
        ("A*ATAN(LN(X)*B)", 0.0, -math.pi / 2),
        ("A + B*LN(X)", 0.0, math.nan),  # an infinite result is empty
        ("A + B*X*LN(X)", 0.0, math.nan),  # 0 * inf
        ("A + LN(X) - LN(X*B)", 0.0, math.nan),  # inf - inf
        ("A + EXP(LN(X)*B)", 0.0, 1.0),  # 0^B for B > 0
        ("A + (X + 1)^(B/X^2)", 1e-160, math.nan),  # 1^inf
        ("A + (-0.5 - X)^(-LN(X)*B)", 0.0, math.nan),  # a negative number^inf
        ("A + SIN(LN(X)*B)", 0.0, math.nan),
        ("A + IF(EXP(B/X^0.5) > EXP(2*B/X^0.5), 1, 2)", 1e-300, math.nan),
        ("A + IF(LN(X) < -5, 1, 2)", 0.0, 2.0),
        ("A + (LN(X) % B)", 0.0, math.nan),
        ("A + X^(-B)", 0.0, math.nan),  # 0 to a negative power
    ],
)
def test_infinite_values_on_the_way_take_their_limit(text: str, x: float, expected: float) -> None:
    compiled = compile_equation(text)
    y = compiled(np.array([x]), [{"A": 1.0, "B": 2.0}[n] for n in compiled.parameters])[0]
    if math.isnan(expected):
        assert math.isnan(y)
    else:
        assert y == pytest.approx(expected, abs=1e-12)


def test_finite_values_equal_the_formula_compilers() -> None:
    """Where the formula compiler gives a number, an equation gives the same, to the bit."""
    from curvis.formula import BUILTIN_VALUES, evaluate

    x = np.array([0.0, 0.25, 1.0, 3.5, 10.0, -2.0])
    for text in EQUATIONS:
        compiled = compile_equation(text)
        p = dict(zip(compiled.parameters, (POINT[n] for n in compiled.parameters), strict=True))
        y = compiled(x, list(p.values()))
        for xi, yi in zip(x, y, strict=True):
            expected = evaluate(text, {}, {**BUILTIN_VALUES, **p, "X": float(xi)}, 1)[0]
            if math.isfinite(expected):
                assert yi == expected, (text, xi)


def test_compiled_equations_are_cached() -> None:
    assert compile_equation("A*X") is compile_equation("A*X")
    assert compile_equation("A*X + T", {"T": 1.0}) is not compile_equation("A*X + T", {"T": 2.0})
