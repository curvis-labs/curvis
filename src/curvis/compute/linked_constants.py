"""The project constants that take their value from the results of an analysis (SPEC.md,
Constants: from the results).

Each is a node of the dependency graph between its analysis and the formulas and fits that
use it, so these run after the analysis. The node computes nothing: the number is looked up
in the results whenever it is needed, so an old one is never used. When there is none, the
node fails, and what reads it with it.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable, Iterable, Mapping

from curvis.analysis.anchored import ValueRef, find, label_of
from curvis.analysis.result import Result
from curvis.core import Document, ProjectConstant, constant_node

type _Signature = tuple[ValueRef, bool]
"""What a constant follows, and whether that analysis exists."""


class NoValueError(ValueError):
    """A constant follows a value that is not there. The message names both."""


def linked_value(
    document: Document,
    constant: ProjectConstant,
    results: Mapping[str, Result],
    computing: Callable[[str], bool] = lambda _analysis_id: False,
) -> float:
    """The number ``constant`` follows, at full precision; :class:`NoValueError` if there is
    none. ``computing`` tells if an analysis is still at work, to say so."""
    ref = constant.link
    assert ref is not None
    start = f"The constant '{constant.name}' has no value: "
    names = document.names_in(ref.analysis_id)
    if names is None:
        raise NoValueError(f"{start}the analysis it came from was deleted.")
    label = label_of(ref, names)
    result = results.get(ref.analysis_id)
    if result is None:
        raise NoValueError(f"{start}the analysis with {label} has no results.")
    found = find(ref, result, names)
    if found is None:
        if computing(ref.analysis_id):
            raise NoValueError(f"{start}{label} is still being calculated.")
        raise NoValueError(f"{start}{label} is not in the results any more.")
    if not math.isfinite(found.value):
        raise NoValueError(f"{start}{label} is infinite.")
    return found.value


class LinkedConstants:
    """The nodes and values of ``document``'s linked constants."""

    def __init__(self, document: Document, computing: Callable[[str], bool]) -> None:
        self.document = document
        self.results: Mapping[str, Result] = {}
        """By analysis id; the analysis engine fills it."""
        self._computing = computing
        self._signatures: dict[str, _Signature] = {}

    def owns(self, node: str) -> bool:
        return node in self._signatures

    @property
    def nodes(self) -> list[str]:
        return list(self._signatures)

    def sync(
        self, declare: Callable[[str, Iterable[str]], None], forget: Callable[[str], None]
    ) -> list[str]:
        """``declare`` the node of every linked constant, with what it reads, and ``forget``
        those that are gone; return the nodes whose definition changed."""
        old = self._signatures
        analyses = {a.id for a in self.document.analyses}
        new = {
            constant_node(c.name): (c.link, c.link.analysis_id in analyses)
            for c in self.document.constants
            if c.link is not None
        }
        for node in old:
            if node not in new:
                forget(node)
        changed = [n for n, signature in new.items() if old.get(n) != signature]
        for node in changed:
            declare(node, (new[node][0].analysis_id,))
        self._signatures = new
        return changed

    def _constant(self, node: str) -> ProjectConstant | None:
        return next(
            (c for c in self.document.constants if c.link and constant_node(c.name) == node), None
        )

    def values(self, nodes: Iterable[str]) -> dict[str, float]:
        """The values of the linked constants among ``nodes``, by the constant's id;
        :class:`NoValueError` if one has none."""
        values: dict[str, float] = {}
        for node in nodes:
            constant = self._constant(node) if node in self._signatures else None
            if constant is not None:
                values[constant.id] = linked_value(
                    self.document, constant, self.results, self._computing
                )
        return values

    def known(self) -> dict[str, float]:
        """The values of the linked constants that have one, by the constant's id."""
        values: dict[str, float] = {}
        for node in self._signatures:
            with contextlib.suppress(NoValueError):
                values |= self.values([node])
        return values

    def of_analysis(self, analysis_id: str) -> dict[str, float | None]:
        """The value of each constant that follows ``analysis_id``, by node."""
        values: dict[str, float | None] = {}
        for node, (ref, _exists) in self._signatures.items():
            if ref.analysis_id == analysis_id:
                try:
                    values[node] = next(iter(self.values([node]).values()), None)
                except NoValueError:
                    values[node] = None
        return values
