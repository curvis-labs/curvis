"""The parts of a graph the user can point at (for its right-click menu)."""

from __future__ import annotations

from enum import Enum


class ChartPart(Enum):
    """Its value is what a menu calls it."""

    GRAPH = "graph"
    TITLE = "title"
    X_AXIS = "X axis"
    Y_AXIS = "Y axis"
    Y2_AXIS = "right Y axis"
    COLOR_BAR = "color bar"


__all__ = ("ChartPart",)
