"""Change the names of columns and constants in a formula, keeping the rest of its text as
written."""

from collections.abc import Iterable, Iterator, Mapping

from curvis.data.names import name_key
from curvis.formula.ast import Binary, Call, ColumnRef, ConstantRef, Node, Unary
from curvis.formula.errors import FormulaError
from curvis.formula.parser import parse


def rename_columns(text: str, renames: Mapping[str, str]) -> str:
    """``text`` with every ``[old]`` in ``renames`` (old name → new name) replaced by ``[new]``.

    Names match ignoring case, as everywhere in formulas. All references are replaced at
    once, so names can be swapped. A formula that does not parse is returned unchanged.
    """
    return _replace_refs(text, renames, "[")


def mark_deleted(text: str, names: Iterable[str]) -> str:
    """``text`` with every ``[name]`` of ``names`` written ``#DELETED[name]``.

    Used when the column a reference points at is deleted, so that the reference cannot
    silently move to another column that has (or later takes) the name. Names match
    ignoring case; each reference keeps the name as it was written. A formula that does
    not parse is returned unchanged.
    """
    return _replace_refs(text, {name: None for name in names}, "#DELETED[")


def rename_constants(text: str, renames: Mapping[str, str]) -> str:
    """``text`` with every constant (or parameter) in ``renames`` called by its new name.

    Names match exactly, as constants do. A formula that does not parse is returned
    unchanged.
    """
    if not renames:
        return text
    try:
        root = parse(text).root
    except FormulaError:
        return text
    refs = [n for n in constant_refs(root) if n.name in renames]
    for ref in sorted(refs, key=lambda n: n.span.start, reverse=True):
        text = text[: ref.span.start] + renames[ref.name] + text[ref.span.end :]
    return text


def _replace_refs(text: str, renames: Mapping[str, str | None], opening: str) -> str:
    """Rewrite the column references of ``text`` named in ``renames`` as ``opening``,
    the new name (the name as written for None) and ``]``."""
    if not renames:
        return text
    by_key = {name_key(old): new for old, new in renames.items()}
    try:
        root = parse(text).root
    except FormulaError:
        return text
    refs = [n for n in column_refs(root) if name_key(n.name) in by_key]
    for ref in sorted(refs, key=lambda n: n.span.start, reverse=True):
        name = by_key[name_key(ref.name)]
        new = opening + (ref.name if name is None else name).replace("]", "]]") + "]"
        text = text[: ref.span.start] + new + text[ref.span.end :]
    return text


def column_refs(node: Node) -> Iterator[ColumnRef]:
    """Every column reference in the tree under ``node``, in the order written."""
    return (n for n in _leaves(node) if isinstance(n, ColumnRef))


def constant_refs(node: Node) -> Iterator[ConstantRef]:
    """Every name of a constant (or parameter) under ``node``, in the order written."""
    return (n for n in _leaves(node) if isinstance(n, ConstantRef))


def _leaves(node: Node) -> Iterator[Node]:
    match node:
        case Unary(_, operand):
            yield from _leaves(operand)
        case Binary(_, left, right):
            yield from _leaves(left)
            yield from _leaves(right)
        case Call(_, args):
            for arg in args:
                yield from _leaves(arg)
        case _:
            yield node
