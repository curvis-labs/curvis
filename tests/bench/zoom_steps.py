"""Zooms a layout of four panels near 400% on a screen with a device pixel ratio of 2
(``test_layout.py`` runs this as its own process: the ratio is set when the app starts).

Says "ready", then does one step for each line on stdin and says "done" once the page is on
the screen again."""

import os
import sys

os.environ["QT_SCALE_FACTOR"] = "2"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication

from curvis.compute import Scheduler
from tests.bench.test_layout import LayoutBench


def main() -> None:
    app = QApplication([])
    scheduler = Scheduler(debounce_ms=0, max_threads=1, max_processes=1)
    bench = LayoutBench(scheduler, 4)
    zoom = bench.page.zoom
    assert bench.view.devicePixelRatioF() == 2
    zoom.set_share(4.0)
    zoom.settle()
    bench.settle()
    shares = (3.8, 4.0)
    print("ready", flush=True)
    for i, _line in enumerate(sys.stdin):
        zoom.set_share(shares[i % 2])
        app.sendPostedEvents()
        app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        print("done", flush=True)
    os._exit(0)  # nothing to save, and the scheduler need not be waited for


if __name__ == "__main__":
    main()
