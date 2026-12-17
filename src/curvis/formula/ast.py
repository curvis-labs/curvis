"""Syntax tree of a formula. Every node keeps the span of text it came from."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class BinaryOp(StrEnum):
    ADD = "+"
    SUB = "-"
    MUL = "*"
    DIV = "/"
    MOD = "%"
    POW = "^"
    LT = "<"
    LE = "<="
    GT = ">"
    GE = ">="
    EQ = "="
    NE = "<>"

    @property
    def is_comparison(self) -> bool:
        """``<``, ``<=``, ``>``, ``>=``, ``=`` or ``<>``: 1 where true, 0 where false."""
        return self in _COMPARISONS


class UnaryOp(StrEnum):
    NEG = "-"
    POS = "+"


class Function(StrEnum):
    """Functions. Column functions (FIRST … COUNT) read a whole column and give one number;
    math functions (EXP … ATAN; angles in radians) and IF work row by row. All take one
    argument except ROW, which takes two, and IF, which takes three."""

    FIRST = "FIRST"
    LAST = "LAST"
    ROW = "ROW"
    MIN = "MIN"
    MAX = "MAX"
    MEAN = "MEAN"
    SUM = "SUM"
    COUNT = "COUNT"
    EXP = "EXP"
    LN = "LN"
    LOG10 = "LOG10"
    SQRT = "SQRT"
    ABS = "ABS"
    SIN = "SIN"
    COS = "COS"
    TAN = "TAN"
    ASIN = "ASIN"
    ACOS = "ACOS"
    ATAN = "ATAN"
    IF = "IF"

    @property
    def arity(self) -> int:
        return {Function.ROW: 2, Function.IF: 3}.get(self, 1)

    @property
    def is_column_function(self) -> bool:
        """True for the functions that read a whole column (FIRST … COUNT)."""
        return self in _COLUMN_FUNCTIONS

    @property
    def signature(self) -> str:
        """How the function is written, for error messages."""
        if self is Function.ROW:
            return "ROW(column, n)"
        if self is Function.IF:
            return "IF(condition, a, b)"
        return f"{self.value}(column)" if self.is_column_function else f"{self.value}(x)"


_COLUMN_FUNCTIONS = frozenset(
    {
        Function.FIRST,
        Function.LAST,
        Function.ROW,
        Function.MIN,
        Function.MAX,
        Function.MEAN,
        Function.SUM,
        Function.COUNT,
    }
)
_COMPARISONS = frozenset(
    {BinaryOp.LT, BinaryOp.LE, BinaryOp.GT, BinaryOp.GE, BinaryOp.EQ, BinaryOp.NE}
)


class RoleStat(StrEnum):
    """A statistic over all columns of a role, row by row: ``{A:mean}``."""

    MEAN = "mean"


@dataclass(frozen=True, slots=True)
class Span:
    """0-based character offsets ``[start, end)`` in the formula text."""

    start: int
    end: int


# Spans are left out of equality so trees parsed from differently spaced text compare equal.


@dataclass(frozen=True, slots=True)
class Number:
    value: float
    span: Span = field(compare=False)


@dataclass(frozen=True, slots=True)
class ColumnRef:
    name: str
    span: Span = field(compare=False)


@dataclass(frozen=True, slots=True)
class DeletedRef:
    """``#DELETED[name]``: a reference to the column ``name``, which was deleted. It reads
    nothing and always fails the check, so the formula reports it instead of reading a
    column that later takes the name."""

    name: str
    span: Span = field(compare=False)


@dataclass(frozen=True, slots=True)
class ConstantRef:
    name: str
    span: Span = field(compare=False)


@dataclass(frozen=True, slots=True)
class RoleRef:
    """``{A}`` (the column of role A that goes with the column being calculated) or
    ``{A:mean}`` (the row-wise mean of all columns of role A). See :mod:`curvis.data.pairing`."""

    role: str
    stat: RoleStat | None
    span: Span = field(compare=False)

    @property
    def key(self) -> str:
        """Key of the values this reference reads: the role name ignoring case, plus the stat."""
        key = self.role.casefold()
        return key if self.stat is None else f"{key}:{self.stat.value}"


@dataclass(frozen=True, slots=True)
class Unary:
    op: UnaryOp
    operand: Node
    span: Span = field(compare=False)


@dataclass(frozen=True, slots=True)
class Binary:
    op: BinaryOp
    left: Node
    right: Node
    span: Span = field(compare=False)


@dataclass(frozen=True, slots=True)
class Call:
    function: Function
    args: tuple[Node, ...]
    span: Span = field(compare=False)


type Node = Number | ColumnRef | DeletedRef | ConstantRef | RoleRef | Unary | Binary | Call


def to_text(node: Node) -> str:
    """Formula text for ``node``, fully parenthesized. Parsing it gives the same tree."""
    match node:
        case Number(value):
            return repr(value)
        case ColumnRef(name):
            return "[" + name.replace("]", "]]") + "]"
        case DeletedRef(name):
            return "#DELETED[" + name.replace("]", "]]") + "]"
        case ConstantRef(name):
            return name
        case RoleRef(role, stat):
            return "{" + role + ("" if stat is None else f":{stat.value}") + "}"
        case Unary(op, operand):
            return f"({op.value}{to_text(operand)})"
        case Binary(op, left, right):
            return f"({to_text(left)} {op.value} {to_text(right)})"
        case Call(function, args):
            return f"{function.value}({', '.join(to_text(a) for a in args)})"
