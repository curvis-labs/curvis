"""*About Curvis* (Help menu): the name, the version and the licence."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QDialog, QLabel, QWidget

from curvis import __version__
from curvis.ui.dialogs import DialogSkeleton, secondary_label, size_simple

TITLE = "About Curvis"
DESCRIPTION = "Open-source data analysis and graphing for scientists."
LICENCE = "Free software under the GNU General Public License, version 3."


def version_text(version: str = __version__) -> str:
    return f"Version {version}"


class AboutDialog(QDialog):
    """A small dialog with the Curvis name, version and licence, and a Close button."""

    def __init__(self, parent: QWidget | None = None, version: str = __version__) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.skeleton = DialogSkeleton(self, close_only=True)
        self.name = QLabel("Curvis", self)
        font = QFont(self.name.font())
        font.setPointSizeF(font.pointSizeF() * 1.5)
        font.setWeight(QFont.Weight.DemiBold)
        self.name.setFont(font)
        self.version = QLabel(version_text(version), self)
        self.version.setAccessibleName(f"Curvis {version_text(version).lower()}")
        self.description = QLabel(DESCRIPTION, self)
        self.description.setWordWrap(True)
        self.licence = secondary_label(LICENCE, self)
        self.licence.setWordWrap(True)
        for label in (self.name, self.version, self.description, self.licence):
            self.skeleton.body.addWidget(label)
        # Selectable, so the version can be copied into a bug report.
        self.version.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.skeleton.body.addStretch(1)
        size_simple(self)
