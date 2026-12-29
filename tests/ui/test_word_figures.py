"""A figure in a document, with Windows' own functions in the part of Word: paste, save,
open again, double-click, change it in Curvis, and close either one first."""

from __future__ import annotations

import ctypes
import io
import json
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

if sys.platform != "win32":
    pytest.skip("figures in documents are for Windows", allow_module_level=True)

from PySide6.QtGui import QGuiApplication
from pytestqt.qtbot import QtBot

from curvis.charts.layout import LayoutSpec, Panel
from curvis.charts.spec import ChartFamily
from curvis.core import AddTable, Document
from curvis.core.layout_commands import add_layout
from curvis.ole import CLSID, com, objects
from curvis.ole.figure import Figure, project_bytes, read_project
from curvis.ui.main_window import MainWindow
from tests.ole.compare import missed
from tests.ole.container import WordDocument, stored_figure
from tests.ole.registry import register, unregister
from tests.ui.helpers import plot
from tests.ui.test_graph_panel import settle
from tests.unit.charts_tables import replicate_table

SERVER = Path(__file__).parents[1] / "ole" / "figure_server.py"
TIMEOUT = 60_000


class Curvis:
    """What Curvis does once a figure is shown."""

    def __init__(self, script: Path, qtbot: QtBot) -> None:
        self.script, self.qtbot = script, qtbot
        self.steps: list[str] = []
        self.write()

    def write(self) -> None:
        self.script.write_text(json.dumps(self.steps))

    def do(self, *steps: str) -> str:
        """Let Curvis do ``steps``; the title of its tab."""
        self.steps += steps
        self.write()
        done = self.script.with_suffix(".done")

        def finished() -> bool:
            return done.exists() and len(json.loads(done.read_text() or "[]")) > len(self.steps)

        self.qtbot.waitUntil(finished, timeout=TIMEOUT)
        return str(json.loads(done.read_text())[-1])

    def quits(self) -> None:
        log = self.script.with_suffix(".log")
        self.qtbot.waitUntil(lambda: "quit with 0" in log.read_text(), timeout=TIMEOUT)
        self.script.with_suffix(".done").unlink(missing_ok=True)
        log.write_text("")
        self.steps.clear()
        self.write()


@pytest.fixture(scope="module")
def script(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The steps for Curvis. One path for all tests: Windows remembers how it started a class."""
    script = tmp_path_factory.mktemp("curvis") / "steps.json"
    root = SERVER.parents[2]
    run = "from tests.ole.figure_server import main; sys.exit(main())"
    boot = f"import sys; sys.path.insert(0, r'{root}'); {run}"
    register(subprocess.list2cmdline([sys.executable, "-c", boot, str(script)]))
    yield script
    unregister()


@pytest.fixture
def curvis(script: Path, qtbot: QtBot) -> Iterator[Curvis]:
    if QGuiApplication.platformName() != "windows":
        pytest.skip("needs Qt's windows platform")
    yield Curvis(script, qtbot)
    log = script.with_suffix(".log")
    print(log.read_text() if log.exists() else "Curvis did not start")
    fault = log.with_suffix(".fault")
    print(fault.read_text() if fault.exists() else "")


@pytest.fixture
def copied(window: MainWindow, qtbot: QtBot, curvis: Curvis) -> Document:
    """A project whose graph is on the clipboard."""
    tab = window.new_document()
    tab.document.execute(AddTable(replicate_table(), 0))
    plot(tab, ChartFamily.XY)
    settle(qtbot, tab)
    messages: list[str] = []
    tab.message.connect(messages.append)
    window.registry.action("graph.copy_with_data").trigger()
    qtbot.waitUntil(lambda: any("Copied" in m or "not copy" in m for m in messages), timeout=30_000)
    assert messages[-1].startswith("Copied the graph with its data"), messages
    return tab.document


def _first_value(project: bytes) -> float:
    return float(read_project(project).tables[0].columns[1].values[0])


@pytest.fixture
def pasted(copied: Document, tmp_path: Path) -> WordDocument:
    return WordDocument.paste(tmp_path / "report.doc")


def test_pasting_does_not_start_curvis(pasted: WordDocument, copied: Document) -> None:
    assert not pasted.is_running
    assert len(pasted.picture()) > 1000
    pasted.close()
    stored = read_project(stored_figure(pasted.path).project)
    assert [t.name for t in stored.tables] == [copied.tables[0].name]
    assert [g.id for g in stored.graphs] == [copied.graphs[0].id]


def test_the_document_draws_the_graph(pasted: WordDocument, tmp_path: Path) -> None:
    from PIL import Image

    size, finer = (531, 354), (531 * 4, 354 * 4)  # Windows does not smooth edges
    drawn = Image.frombuffer("RGB", finer, pasted.draw(*finer), "raw", "BGRX", 0, 1)
    drawn = drawn.resize(size, Image.Resampling.BOX)
    pasted.close()
    figure = stored_figure(pasted.path)
    with Image.open(io.BytesIO(figure.png)) as image:
        expected = image.convert("RGB").resize(size, Image.Resampling.BOX)
    assert np.asarray(expected).std() > 5  # there is something to see
    assert missed(np.asarray(drawn), np.asarray(expected)).mean() < 0.001


def test_a_change_in_curvis_reaches_the_document(
    pasted: WordDocument, curvis: Curvis, wait_for: Callable[..., None]
) -> None:
    before = pasted.picture()
    pasted.double_click()
    assert pasted.site.events[:2] == ["show", "opened"]
    assert curvis.do("edit 55", "save") == "Figure in Report.docx"
    wait_for(lambda: pasted.picture() != before)
    curvis.do("close")
    curvis.quits()
    assert pasted.site.events[-1] == "closed"
    assert not pasted.is_running
    changed = pasted.picture()
    pasted.close()
    assert _first_value(stored_figure(pasted.path).project) == 55

    again = WordDocument.open(pasted.path)  # the change is still there
    assert again.picture() == changed
    again.double_click()
    curvis.do("edit 60", "save")
    again.close()
    curvis.quits()
    assert _first_value(stored_figure(pasted.path).project) == 60


def test_closing_the_document_first_saves_the_figure(pasted: WordDocument, curvis: Curvis) -> None:
    pasted.double_click()
    curvis.do("edit 70")
    pasted.close()
    curvis.quits()
    assert _first_value(stored_figure(pasted.path).project) == 70


def test_closing_the_document_without_saving(
    pasted: WordDocument, copied: Document, curvis: Curvis
) -> None:
    pasted.double_click()
    curvis.do("edit 80")
    pasted.close(save=False)
    curvis.quits()
    first = float(copied.tables[0].columns[1].values[0])
    assert _first_value(stored_figure(pasted.path).project) == first


def test_two_figures_open_in_one_window(copied: Document, tmp_path: Path, curvis: Curvis) -> None:
    one, two = (WordDocument.paste(tmp_path / f"{n}.doc") for n in (1, 2))
    one.double_click()
    two.double_click()
    curvis.do("edit 90", "save")  # the one shown last
    one.close()
    two.close()
    curvis.quits()
    assert _first_value(stored_figure(two.path).project) == 90
    assert _first_value(stored_figure(one.path).project) != 90


def test_a_layout_opens_and_changes_too(
    copied: Document, window: MainWindow, tmp_path: Path, qtbot: QtBot, curvis: Curvis
) -> None:
    tab = window.current_tab
    assert tab is not None
    panels = tuple(Panel(copied.graphs[0].id, 90 * i, 0, 90, 60) for i in range(2))
    layout = LayoutSpec("Figure 1", 180, 60, panels)
    copied.execute(add_layout(copied, layout))
    tab.select_layout(layout.id)
    messages: list[str] = []
    tab.message.connect(messages.append)
    window.registry.action("layout.copy_with_data").trigger()
    qtbot.waitUntil(
        lambda: any(m.startswith("Copied the layout with") for m in messages), timeout=30_000
    )
    document = WordDocument.paste(tmp_path / "layout.doc")
    document.double_click()
    curvis.do("edit 55", "save")
    document.close()
    curvis.quits()
    stored = stored_figure(document.path)
    assert stored.shown == layout.id and stored.size == (18000, 6000)
    assert _first_value(stored.project) == 55
    assert read_project(stored.project).layouts == [layout]


def test_a_figure_of_the_trial_version_opens_and_gets_a_sharp_picture(
    copied: Document, tmp_path: Path, curvis: Curvis, monkeypatch: pytest.MonkeyPatch
) -> None:
    png = stored_figure(_pasted_and_closed(tmp_path / "new.doc")).png

    def write_as_the_trial(storage: com.Pointer, figure: Figure) -> None:
        clsid = com.GUID.of(CLSID)
        com.check(com.ole32.WriteClassStg(storage.address, ctypes.byref(clsid)), "WriteClassStg")
        com.write_stream(storage, objects.PROJECT_STREAM, figure.project)
        com.write_stream(storage, objects.PICTURE_STREAM, figure.png)

    with monkeypatch.context() as patch:
        patch.setattr(objects, "write_figure", write_as_the_trial)
        objects.copy_figure(Figure(project_bytes(copied), png))
        path = _pasted_and_closed(tmp_path / "trial.doc")
    assert stored_figure(path).drawing == b""
    document = WordDocument.open(path)
    document.double_click()
    curvis.do("edit 55", "save")
    document.close()
    curvis.quits()
    stored = stored_figure(path)
    assert _first_value(stored.project) == 55
    assert stored.drawing and stored.shown == copied.graphs[0].id


def _pasted_and_closed(path: Path) -> Path:
    WordDocument.paste(path).close()
    return path


def test_the_clipboard_has_a_plain_picture_too(copied: Document) -> None:
    image = QGuiApplication.clipboard().image()
    assert (image.width(), image.height()) == (1062, 708)
    assert image.pixelColor(0, 0).name() == "#ffffff"


@pytest.fixture
def wait_for(qtbot: QtBot) -> Callable[..., None]:
    return lambda condition: qtbot.waitUntil(condition, timeout=TIMEOUT)
