"""Make the screenshots of the user guide (docs/user-guide/images), from the real app.

    uv run python scripts/user_guide_screenshots.py

Every picture is drawn offscreen in the light theme, at twice the pixel density so it
stays sharp on high-resolution screens. The dialogs use the sample data of
tests/ui/dialog_samples.py; the main window opens the sample projects of
curvis.samples. Run it again after a change to a screen the guide shows; the page that
uses a picture is named in IMAGES.
"""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "2")
sys.path.insert(0, str(Path(__file__).parents[1]))

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QWidget
from tests.ui.dialog_samples import SAMPLES, Context, settle, two_way_document

from curvis.charts.spec import Annotation, AnnotationKind, AnnotationStyle, LineStyle
from curvis.compute import Scheduler
from curvis.core import AddTable, plate_table, set_annotation
from curvis.data.plate import Plate, Well, WellRole
from curvis.data.plate_fill import Block, SeriesOf, dilution_series, number_samples
from curvis.settings import Settings, Theme
from curvis.ui.main_window import MainWindow, SaveChoice
from curvis.ui.theme import ThemeManager

OUT = Path(__file__).parents[1] / "docs" / "user-guide" / "images"

DIALOGS = {
    # picture: dialog sample (tests/ui/dialog_samples.py)
    "import-csv": "import",
    "import-excel": "import_excel",
    "import-prism": "import_prism",
    "bulk-rename": "bulk_rename",
    "calculate": "calculate",
    "calculate-paired": "calculate_paired",
    "calculate-custom": "calculate_custom",
    "constants": "constants_linked",
    "analyze-compare": "analyze_anova_dunnett",
    "analyze-fit": "analyze_fit",
    "analyze-two-way": "analyze_two_way",
    "plot-window": "plot_line_only",
    "plot-stacked": "plot_stacked",
    "plot-before-after": "plot_before_after",
    "plot-heat-map": "plot_heat_map",
    "plot-correlation-matrix": "plot_correlation_matrix",
    "format-heat-map-colors": "format_heat_map_colors",
    "format-graph": "format_graph",
    "format-axes": "format_axes",
    "format-series": "format_series",
    "format-colors": "format_colors",
    "format-annotations": "format_annotations_rectangle",
    "apply-chain": "apply_chain",
    "dilution-series": "plate_dilution_series",
    "export-data": "export_data",
    "export-graph": "export_graph",
    "settings": "settings",
}


def pump(app: QApplication, window: MainWindow | None = None) -> None:
    if window is not None and window._scheduler is not None:
        window.scheduler.wait_idle()
    for _ in range(10):
        app.processEvents()


def save(widget: QWidget, name: str) -> None:
    path = OUT / f"{name}.png"
    widget.grab().save(str(path))
    print(path.relative_to(OUT.parents[2]), f"{widget.width()}x{widget.height()}")


def window_shot(
    settings: Settings,
    app: QApplication,
    name: str,
    setup: Callable[[MainWindow], None],
    size: tuple[int, int] = (1100, 620),
) -> None:
    window = MainWindow(settings)
    window._ask_save = lambda _tab: SaveChoice.DISCARD  # type: ignore[method-assign]
    window.resize(*size)
    window.show()
    pump(app, window)
    setup(window)
    pump(app, window)
    save(window, name)
    window.close()
    if window._scheduler is not None:
        window._scheduler.shutdown()
    window.deleteLater()
    app.processEvents()


def launcher(window: MainWindow) -> None:
    """Nothing to do: the launcher shows the recent projects of the settings."""


def dose_response_results(window: MainWindow) -> None:
    tab = window.new_from_sample("dose_response")
    tab.show_results()


def dose_response_graph(window: MainWindow) -> None:
    tab = window.new_from_sample("dose_response")
    tab.show_graph()


def annotated_graph(window: MainWindow) -> None:
    """The dose-response graph with a line at 50, a band over a range of doses, and an arrow
    and a text at a point."""
    dose_response_graph(window)
    pump(QApplication.instance(), window)  # type: ignore[arg-type]
    tab = window.current_tab
    assert tab is not None
    doc = tab.document
    red = AnnotationStyle(color="#d55e00", line_width=1.5)
    orange = AnnotationStyle(fill="#e69f00", line_style=LineStyle.NONE)
    dashed = AnnotationStyle(color="#7f7f7f", line_style=LineStyle.DASH)
    for annotation in (
        Annotation(AnnotationKind.X_BAND, 1.0, 0.0, 10.0, 0.0, style=orange),
        Annotation(AnnotationKind.Y_LINE, 0.0, 50.0, style=dashed),
        Annotation(AnnotationKind.ARROW, 0.12, 74.0, 1.0, 53.0, style=red),
        Annotation(AnnotationKind.TEXT, 0.015, 88.0, text="Half response", style=red),
    ):
        doc.execute(set_annotation(doc, doc.graphs[0].id, annotation))


def multi_panel_figure(window: MainWindow) -> None:
    tab = window.new_from_sample("figure")
    end = monotonic() + 5  # its graphs, then (on a timer) their pictures in the side panel
    while monotonic() < end:
        pump(QApplication.instance(), window)  # type: ignore[arg-type]
    page = tab.layout_page
    assert page is not None
    assert page.view.is_drawn


def group_comparison_results(window: MainWindow) -> None:
    tab = window.new_from_sample("group_comparison")
    tab.show_results()


def group_comparison_brackets(window: MainWindow) -> None:
    tab = window.new_from_sample("group_comparison")
    tab.show_graph()
    pump(QApplication.instance(), window)  # type: ignore[arg-type]
    analysis = tab.document.analyses[0]
    tab.set_comparisons(analysis.id)


def categories(window: MainWindow) -> None:
    tab = window._add_tab(two_way_document(), None)
    tab.show_results()


def plate(window: MainWindow) -> None:
    """A 96-well ELISA: standards, samples at 10-fold dilution, controls and blanks."""
    p = Plate.of_size(96)
    wells = dilution_series(p, Block(0, 0, 7, 1), SeriesOf.STANDARD, 1000, 2, last_zero=True)
    wells |= number_samples(p, Block(0, 2, 7, 9), "Sample", dilution=10)
    for name, rows in (("QC high", (0, 1)), ("QC low", (2, 3))):
        wells |= {
            p.index(r, c): Well(WellRole.CONTROL, name, None, 1.0) for r in rows for c in (10, 11)
        }
    wells |= {p.index(r, c): Well(WellRole.BLANK) for r in (6, 7) for c in (10, 11)}
    readings: dict[int, float | None] = {}
    for i, well in wells.items():
        x = well.concentration
        if x is None:
            known = {"QC high": 400.0, "QC low": 60.0, "": 0.0}
            known |= {f"Sample {n}": 30.0 + 37 * (7 * n % 17) for n in range(1, 33)}
            x = known[well.name]
        noise = 1 + 0.02 * ((i * 7) % 5 - 2) / 2
        readings[i] = round((0.05 + 2.4 * x**1.15 / (260**1.15 + x**1.15)) * noise, 3)
    p = replace(p.with_wells(wells).with_readings(readings), subtract_blank=True)
    p = replace(p, left_out=frozenset({p.index(4, 3)}))
    window.new_document()
    tab = window.current_tab
    assert tab is not None
    tab.document.execute(AddTable(plate_table("ELISA", p)))
    assert tab.plate_pane is not None
    tab.plate_pane.view.select((0, 2), (0, 3))


def recent_projects(settings: Settings, root: Path) -> None:
    now = datetime.now(UTC)
    for relative, ago in (
        ("Lab/Viability/Viability 24 h.cvp", timedelta(days=3)),
        ("Lab/Cell assays/Dose response HeLa.cvp", timedelta(days=1)),
        ("Lab/Cell assays/Experiment 12.cvp", timedelta(hours=2)),
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        settings.add_recent_project(path, now - ago)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication(sys.argv)
    assert isinstance(app, QApplication)
    ThemeManager(app).apply(Theme.LIGHT)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = QSettings(str(root / "settings.ini"), QSettings.Format.IniFormat)
        settings = Settings(store)
        ctx = Context(settings, Scheduler(debounce_ms=0))
        try:
            for name, sample in DIALOGS.items():
                dialog = SAMPLES[sample](ctx)
                dialog.show()
                settle(dialog, ctx, app)
                save(dialog, name)
                dialog.done(0)
                dialog.deleteLater()
                app.processEvents()
            recent_projects(settings, root)
            window_shot(settings, app, "launcher", launcher, (1000, 700))
            window_shot(settings, app, "main-window", dose_response_results)
            window_shot(settings, app, "graph-panel", dose_response_graph)
            window_shot(settings, app, "graph-annotations", annotated_graph)
            window_shot(settings, app, "layout", multi_panel_figure, (1200, 760))
            window_shot(settings, app, "results-panel", group_comparison_results)
            window_shot(settings, app, "graph-comparisons", group_comparison_brackets)
            window_shot(settings, app, "plate", plate, (1360, 776))
            window_shot(settings, app, "categories", categories, (1400, 620))
        finally:
            ctx.scheduler.shutdown()


if __name__ == "__main__":
    main()
