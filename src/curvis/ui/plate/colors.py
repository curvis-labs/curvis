"""The colours of the wells on a plate, in the light and the dark theme (DESIGN.md, 16).

The four roles have a colour of their own, which no palette role has. Everything else (text,
lines, the selection in the light theme) comes from the palette.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette

from curvis.charts.color_scales import BLUES, table
from curvis.data.plate import WellRole
from curvis.ui.theme import contrast

_LIGHT = {
    WellRole.STANDARD: "#bfe3e0",
    WellRole.SAMPLE: "#dbe6f6",
    WellRole.CONTROL: "#e7dbf3",
    WellRole.BLANK: "#dfe2e7",
}
_DARK = {
    WellRole.STANDARD: "#256a63",
    WellRole.SAMPLE: "#435e88",
    WellRole.CONTROL: "#6c4f85",
    WellRole.BLANK: "#595e64",
}
_DARK_ERROR = "#ffd9d6"
"""A missing name or concentration on a dark well: BrightText is too weak on those."""
_SELECTED_ALPHA = 0.14
_LIGHT_SELECTED_ALPHA = 0.24
_DIM = 0.542
"""How far the lightest reading is darkened in the dark theme (brightness 48)."""
_DIM_CHANNELS = (1.3, 1.0, 0.7)

_R = QPalette.ColorRole


@dataclass(frozen=True)
class PlateColors:
    dark: bool
    fills: dict[WellRole, QColor]
    text: QColor
    """On a well with a role."""
    error: QColor
    """What is missing, on a well with a role."""
    selected: QColor
    """Drawn over the selected wells (it is see-through)."""
    current: QColor
    """The outline of the current well."""

    def reading(self, share: float) -> QColor:
        """The colour of a reading at ``share`` (0 to 1) between the lowest and highest."""
        colors = table(BLUES.id)
        r, g, b = (int(v) for v in colors[round(share * (len(colors) - 1))])
        if self.dark:
            luma = (0.299 * r + 0.587 * g + 0.114 * b) / 255
            r, g, b = (
                round(v * (1 - _DIM * luma * k))
                for v, k in zip((r, g, b), _DIM_CHANNELS, strict=True)
            )
        return QColor(r, g, b)

    def on(self, fill: QColor) -> QColor:
        """The text colour that is easiest to read on ``fill``."""
        light, dark = QColor("white"), QColor("black")
        return light if contrast(light, fill) > contrast(dark, fill) else dark


def plate_colors(palette: QPalette) -> PlateColors:
    dark = palette.color(_R.Base).lightness() < 128
    text = QColor("white") if dark else palette.color(_R.Text)
    selected = QColor("white") if dark else palette.color(_R.Highlight)
    selected.setAlphaF(_SELECTED_ALPHA if dark else _LIGHT_SELECTED_ALPHA)
    return PlateColors(
        dark=dark,
        fills={role: QColor(c) for role, c in (_DARK if dark else _LIGHT).items()},
        text=text,
        error=QColor(_DARK_ERROR) if dark else palette.color(_R.BrightText),
        selected=selected,
        current=palette.color(_R.Text if dark else _R.Highlight),
    )
