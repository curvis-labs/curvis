"""Curvis as Windows starts it for a figure, with a user who follows a script: a JSON file
with a list of steps, whose path is the first argument. What happened goes next to it."""

from __future__ import annotations

import json
import logging
import sys
import traceback
from pathlib import Path


def main() -> int:
    import faulthandler

    script = Path(sys.argv[1])
    log = script.with_suffix(".log")
    logging.basicConfig(filename=log, level=logging.DEBUG, format="%(asctime)s %(message)s")
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    logging.info("started: %s", sys.argv)
    faulthandler.enable(log.with_suffix(".fault").open("w"))
    from PySide6.QtCore import QTimer

    from curvis import app, crash
    from curvis.core import SetCellValue
    from curvis.ui.main_window import MainWindow

    done: list[str] = []
    windows: list[MainWindow] = []
    timer: list[QTimer] = []
    make = MainWindow.__init__

    def init(self: MainWindow, *args: object, **kwargs: object) -> None:
        make(self, *args, **kwargs)  # type: ignore[arg-type]
        windows.append(self)
        timer.append(QTimer(self))
        timer[0].timeout.connect(step)
        timer[0].start(100)

    MainWindow.__init__ = init  # type: ignore[method-assign]
    MainWindow._show_error = lambda _s, title, text: logging.error("%s: %s", title, text)  # type: ignore[method-assign,assign]
    crash.CrashLog.install = lambda _self: None  # type: ignore[method-assign]
    sys.excepthook = lambda *e: logging.error("".join(traceback.format_exception(*e)))

    def step() -> None:
        steps = json.loads(script.read_text())
        tab = windows[0].current_tab if windows else None
        if len(done) == len(steps) or tab is None or tab.is_computing:
            return
        what = steps[len(done)]
        done.append(what)
        logging.info("step: %s", what)
        if what.startswith("edit "):
            table = tab.document.tables[0]
            tab.document.execute(SetCellValue(table.id, table.columns[1].id, 0, float(what[5:])))
        elif what == "save":
            windows[0].save_tab(tab)
        elif what == "close":
            windows[0].close_tab(tab)
        script.with_suffix(".done").write_text(json.dumps([*done, tab.title]))

    code = app.main([sys.argv[0], *sys.argv[2:]])
    logging.info("quit with %s", code)
    return code


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    sys.exit(main())
