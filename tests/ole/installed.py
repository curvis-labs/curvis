"""Checks that the installed Curvis opens a figure from a document (run by installers.yml):
paste one, double-click it, press Ctrl+S in Curvis, and close the document. No pytest."""

from __future__ import annotations

import ctypes
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))

VK_CONTROL, KEY_UP = 0x11, 2


def main() -> None:
    from PySide6.QtWidgets import QApplication

    from curvis.charts.builder import default_spec
    from curvis.charts.data import compute, gather
    from curvis.charts.layout import LayoutSpec, Panel
    from curvis.charts.render_mpl.emf import copy_layout
    from curvis.charts.render_mpl.layout_export import LayoutContent
    from curvis.charts.spec import ChartFamily
    from curvis.core import Document, add_graph
    from curvis.ole import com
    from curvis.ole.figure import Figure, project_bytes
    from curvis.ole.objects import copy_figure
    from tests.ole.container import WordDocument, stored_figure
    from tests.unit.charts_tables import replicate_table

    app = QApplication([])
    com.ole32.OleInitialize(None)

    def wait(what: str, condition: Callable[[], bool], seconds: float = 60) -> None:
        end = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > end:
                raise SystemExit(f"FAILED: {what}")
            app.processEvents()
            time.sleep(0.05)
        print("ok:", what)

    table = replicate_table()
    project = Document(tables=[table])
    spec = default_spec(table, ChartFamily.XY)
    project.execute(add_graph(project, spec))
    layout = LayoutSpec("Figure 1", 180, 60, tuple(Panel(spec.id, x, 0, 90, 60) for x in (0, 90)))
    project.layouts.append(layout)
    content = LayoutContent(layout, {spec.id: (spec, compute(gather(table, spec, {})))})
    picture = copy_layout(content)
    # Without the drawing, to see that Curvis makes it.
    copy_figure(Figure(project_bytes(project), picture.png, b"", layout.id))

    path = Path(tempfile.mkdtemp()) / "report.doc"
    document = WordDocument.paste(path)
    start = time.monotonic()
    document.double_click()
    print(f"The double-click took {time.monotonic() - start:.1f} s")
    wait("Curvis shows the figure", lambda: "opened" in document.site.events)

    window = com.user32.FindWindowW(None, "Figure in Report.docx — Curvis")
    if not window:
        raise SystemExit("FAILED: there is no window of Curvis with the figure")
    com.user32.SetForegroundWindow(window)
    wait("Curvis is in front", lambda: com.user32.GetForegroundWindow() == window, 10)
    for key, flags in ((VK_CONTROL, 0), (ord("S"), 0), (ord("S"), KEY_UP), (VK_CONTROL, KEY_UP)):
        com.user32.keybd_event(key, 0, flags, None)
    wait("Ctrl+S saves the figure in the document", lambda: "save" in document.site.events)
    document.close()
    wait("Curvis quits", lambda: not com.user32.IsWindow(ctypes.c_void_p(window)))
    stored = stored_figure(path)
    if stored.drawing != picture.vector:  # the installed Curvis draws the same lines and shapes
        raise SystemExit(f"FAILED: the picture has {len(stored.drawing)} bytes")
    print("ok: the document has the new picture")


if __name__ == "__main__":
    main()
