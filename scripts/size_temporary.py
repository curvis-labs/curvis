"""Temporary: print every change of size of the Format dialog on Windows."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLayout
from tests.ui.dialog_samples import SAMPLES, Context

from curvis.compute import Scheduler
from curvis.settings import Settings
from curvis.ui.format_dialog import FormatDialog

app = QApplication([])
print("screen", app.primaryScreen().availableGeometry(), app.primaryScreen().devicePixelRatio())
store = QSettings(tempfile.mkdtemp() + "/s.ini", QSettings.Format.IniFormat)
context = Context(Settings(store), Scheduler(debounce_ms=0))


def state(d: FormatDialog) -> str:
    lay = d.layout()
    return (
        f"size {d.size().toTuple()} min {d.minimumSize().toTuple()} "
        f"hint {d.minimumSizeHint().toTuple()} sizeHint {d.sizeHint().toTuple()} "
        f"hfw {lay.hasHeightForWidth()} {[lay.totalHeightForWidth(w) for w in (528, 820, 900)]} "
        f"min hfw {[lay.minimumHeightForWidth(w) for w in (528, 820, 900)]}"
    )


def run(name: str, variant: str) -> None:
    dialog = SAMPLES[name](context)
    if variant == "no-constraint":
        dialog.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    elif variant == "no-wrap":
        dialog.series_note.setWordWrap(False)
    elif variant == "again":
        dialog.set_section(0)
    print("==", name, variant)
    print("  made ", state(dialog))
    dialog.show()
    print("  shown", dialog.size().toTuple())
    for _ in range(6):
        app.processEvents()
        context.scheduler.wait_idle()
    print("  final", state(dialog))
    if variant == "again":
        dialog.set_section(2)
        for _ in range(6):
            app.processEvents()
        print("  tab  ", state(dialog))
    dialog.close()


for name in ("format_bar_series", "format_stacked_series"):
    for variant in ("as it is", "no-constraint", "no-wrap", "again"):
        run(name, variant)
context.scheduler.shutdown()
