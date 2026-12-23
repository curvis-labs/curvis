"""Project constants: named numbers that formulas in this project can use."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from curvis.data import new_id

if TYPE_CHECKING:
    from curvis.analysis.anchored import ValueRef

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None
"""A plain JSON value, used for per-project settings."""


@dataclass
class ProjectConstant:
    """A user constant saved in the project, e.g. ``k_on = 1.2e5 1/(M*s)``.

    With a ``link`` it takes its value from the results of an analysis. The number is then
    not stored here (``value`` is NaN), so that an old one is never used:
    :class:`~curvis.compute.linked_constants.LinkedConstants` looks it up.
    """

    name: str
    value: float
    unit: str = ""
    id: str = field(default_factory=new_id)
    link: ValueRef | None = None

    def __post_init__(self) -> None:
        if self.link is not None:
            self.value = math.nan
            return
        self.value = float(self.value)
        if not math.isfinite(self.value):
            raise ValueError(f"constant '{self.name}' must be a finite number")
