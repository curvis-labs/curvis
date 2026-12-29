"""Temporary: print every change of size of the Format dialog on Windows."""

import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication
from tests.ui.dialog_samples import SAMPLES, Context

from curvis.compute import Scheduler
from curvis.settings import Settings
from curvis.ui.format_dialog import FormatDialog

app = QApplication([])
print("screen", app.primaryScreen().availableGeometry(), app.primaryScreen().devicePixelRatio())
store = QSettings(tempfile.mkdtemp() + "/s.ini", QSettings.Format.IniFormat)
context = Context(Settings(store), Scheduler(debounce_ms=0))
old_event = FormatDialog.event


def state(d: FormatDialog) -> str:
    return (
        f"size {d.size().toTuple()} min {d.minimumSize().toTuple()} "
        f"hint {d.minimumSizeHint().toTuple()} fill {d.fill_section.isVisibleTo(d)}"
    )


def event(self: FormatDialog, e: QEvent) -> bool:
    kind = e.type()
    watched = kind in (QEvent.Type.Resize, QEvent.Type.LayoutRequest, QEvent.Type.Show)
    if watched and hasattr(self, "fill_section"):
        extra = f" {e.oldSize().toTuple()}->{e.size().toTuple()}" if kind == QEvent.Type.Resize else ""
        where = [f"{x.name}:{x.lineno}" for x in traceback.extract_stack()[-6:-1]]
        print("   before", kind.name + extra, state(self), where)
    handled = old_event(self, e)
    if watched and hasattr(self, "fill_section"):
        print("   after ", kind.name, state(self))
    return handled


FormatDialog.event = event
for name in (
    "format_stacked",
    "format_stacked_series",
    "format_bar_series",
    "format_column_scatter_series",
    "format_series",
):
    print("==", name)
    dialog = SAMPLES[name](context)
    print("  made ", state(dialog))
    dialog.show()
    print("  shown", state(dialog))
    for _ in range(6):
        app.processEvents()
        context.scheduler.wait_idle()
    print("  final", state(dialog), flush=True)
    dialog.close()
context.scheduler.shutdown()
