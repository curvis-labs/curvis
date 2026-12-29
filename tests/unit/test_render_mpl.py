"""The export renderer: every graph type, the three formats, resolution and fonts."""

import io
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageCms

from curvis.charts.builder import default_spec, with_variant
from curvis.charts.data import compute, gather
from curvis.charts.render_mpl.export import (
    CMYK_PROFILE,
    ExportFormat,
    TiffColors,
    copy_graph,
    export_graph,
    render_image,
)
from curvis.charts.richtext import Script, TextSpan
from curvis.charts.spec import ChartFamily, ChartVariant, LineStyle
from tests.unit.charts_tables import column_table, replicate_table, two_way_table


def xy():  # type: ignore[no-untyped-def]
    table = replicate_table()
    spec = default_spec(table, ChartFamily.XY)
    return spec, compute(gather(table, spec, {}))


def bars(variant: ChartVariant):  # type: ignore[no-untyped-def]
    table = two_way_table() if variant is ChartVariant.STACKED_BAR else column_table()
    spec = with_variant(default_spec(table, ChartFamily.BAR), variant, table)
    return spec, compute(gather(table, spec, {}))


@pytest.mark.parametrize("variant", [ChartVariant.SCATTER, ChartVariant.LINE])
def test_xy_variants_render(variant: ChartVariant) -> None:
    spec, data = xy()
    image, box = render_image(with_variant(spec, variant, replicate_table()), data, 96)
    assert image.shape == (226, 340, 4)
    left, top, width, height = box
    assert 0 < left < left + width < 340 and 0 < top < top + height < 226


def test_a_line_graph_without_lines_is_drawn_as_a_scatter() -> None:
    """The line style of the series decides, not the graph type."""
    spec, data = xy()
    line = with_variant(spec, ChartVariant.LINE, replicate_table())
    none = replace(line, series=tuple(replace(s, line_style=LineStyle.NONE) for s in line.series))
    scatter, _ = render_image(spec, data, 96)
    assert not np.array_equal(render_image(line, data, 96)[0], scatter)
    assert np.array_equal(render_image(none, data, 96)[0], scatter)


BAR_FAMILY = [v for v in ChartVariant if v.family is ChartFamily.BAR]


@pytest.mark.parametrize("variant", BAR_FAMILY)
def test_bar_variants_render(variant: ChartVariant) -> None:
    """Every variant of the Bar family exports (none says it cannot be drawn)."""
    spec, data = bars(variant)
    image, _box = render_image(spec, data, 96)
    assert image.shape[2] == 4


def test_png_has_the_page_size_and_resolution(tmp_path: Path) -> None:
    spec, data = xy()
    path = Path(export_graph(spec, data, str(tmp_path / "g.png"), ExportFormat.PNG, 300))
    with Image.open(path) as image:
        assert image.size == (1062, 708)  # 9 x 6 cm at 300 dpi
        assert image.info["dpi"] == pytest.approx((300, 300), abs=0.01)


@pytest.mark.parametrize("dpi", [300, 450])
def test_tiff_is_the_png_as_journals_ask_for_it(tmp_path: Path, dpi: int) -> None:
    spec, data = xy()
    png = export_graph(spec, data, str(tmp_path / "g.png"), ExportFormat.PNG, dpi)
    tiff = export_graph(spec, data, str(tmp_path / "g.tiff"), ExportFormat.TIFF, dpi)
    with Image.open(png) as expected, Image.open(tiff) as image:
        assert image.mode == "RGB"  # 8 bits per channel, no transparency
        assert image.info["compression"] == "tiff_lzw"
        assert image.info["dpi"] == pytest.approx((dpi, dpi), abs=0.01)
        assert image.n_frames == 1  # type: ignore[attr-defined]
        assert expected.convert("RGBA").getextrema()[3] == (255, 255)
        assert np.array_equal(np.asarray(image), np.asarray(expected.convert("RGB")))


def test_cmyk_tiff_shows_the_same_colors_in_print_inks(tmp_path: Path) -> None:
    spec, data = xy()
    path = str(tmp_path / "g.tiff")
    rgb = render_image(spec, data, 300)[0][..., :3].astype(int)
    export_graph(spec, data, path, ExportFormat.TIFF, 300, TiffColors.CMYK)
    with Image.open(path) as image:
        assert image.mode == "CMYK" and image.size == (1062, 708)
        assert image.info["compression"] == "tiff_lzw"
        assert image.info["dpi"] == pytest.approx((300, 300), abs=0.01)
        profile = image.info["icc_profile"]
        assert profile == CMYK_PROFILE.read_bytes()
        inks = np.asarray(image).astype(int)
        back = ImageCms.profileToProfile(
            image,
            ImageCms.getOpenProfile(io.BytesIO(profile)),
            ImageCms.createProfile("sRGB"),
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
            outputMode="RGB",
            flags=ImageCms.Flags.BLACKPOINTCOMPENSATION,
        )
    assert (inks[(rgb == 255).all(axis=2)] == 0).all()  # white paper has no ink
    assert inks.sum(axis=2).max() <= 3 * 255  # 300%, a usual limit of printers
    difference = np.abs(np.asarray(back).astype(int) - rgb).max(axis=2)
    assert difference.max() <= 30 and difference.mean() < 1


def test_only_a_tiff_has_a_choice_of_colors(tmp_path: Path) -> None:
    spec, data = xy()
    plain = export_graph(spec, data, str(tmp_path / "a.png"), "png", 100)
    asked = export_graph(spec, data, str(tmp_path / "b.png"), "png", 100, "cmyk")
    assert Path(plain).read_bytes() == Path(asked).read_bytes()


def test_a_copied_graph_is_the_png_and_a_drawing(tmp_path: Path) -> None:
    spec, data = xy()
    png = Path(export_graph(spec, data, str(tmp_path / "g.png"), ExportFormat.PNG, 300))
    copied = copy_graph(spec, data, "svg")
    assert copied.png == png.read_bytes()
    svg = copied.vector.decode("utf-8")
    assert 'width="255.118' in svg  # 9 cm in points
    assert "<text" not in svg  # drawn as shapes: the font need not be installed
    pdf = copy_graph(spec, data, "pdf")
    assert pdf.vector.startswith(b"%PDF") and b"/FontFile2" in pdf.vector


def test_pdf_embeds_the_font(tmp_path: Path) -> None:
    spec, data = xy()
    raw = Path(export_graph(spec, data, str(tmp_path / "g.pdf"), "pdf")).read_bytes()
    assert raw.startswith(b"%PDF")
    assert b"/FontFile2" in raw  # an embedded TrueType font
    assert b"DejaVuSans" in raw
    assert b"/Type3" not in raw
    # 9 x 6 cm in points
    box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", raw)
    assert box is not None
    assert float(box.group(1)) == pytest.approx(9 / 2.54 * 72, abs=0.01)
    assert float(box.group(2)) == pytest.approx(6 / 2.54 * 72, abs=0.01)


def test_svg_keeps_text_as_text(tmp_path: Path) -> None:
    spec, data = xy()
    text = Path(export_graph(spec, data, str(tmp_path / "g.svg"), "svg")).read_text()
    assert "<text" in text and "DejaVu Sans" in text
    assert ">Assay<" in text and ">Control<" in text
    assert 'width="255.118' in text  # 9 cm in points


def test_dollar_signs_are_drawn_as_typed(tmp_path: Path) -> None:
    # Matplotlib reads text between two $ as math; the Graph panel draws it as typed.
    spec, data = xy()
    title = "Cost $5 to $10"
    spec = replace(
        spec,
        title=title,
        x_axis=replace(spec.x_axis, title="IC$_{50}$"),
        y_axis=replace(spec.y_axis, title="Price ($)"),
    )
    text = Path(export_graph(spec, data, str(tmp_path / "g.svg"), "svg")).read_text()
    assert f">{title}<" in text
    assert ">IC$_{50}$<" in text and ">Price ($)<" in text


def test_a_formatted_text_keeps_its_spaces_in_an_svg(tmp_path: Path) -> None:
    # An SVG viewer drops the spaces a <text> starts with, so " = 0.98" moved left.
    spec, data = xy()
    spec = replace(spec, title="R2 = 0.98", title_spans=(TextSpan(1, 2, script=Script.SUPER),))
    text = Path(export_graph(spec, data, str(tmp_path / "g.svg"), "svg")).read_text()
    assert ">= 0.98<" in text and "> " not in text
    places = [float(x) for x in re.findall(r"translate\(([\d.]+) [\d.]+\)\">(?:2|= 0.98)<", text)]
    assert len(places) == 2
    space = 0.318 * 1.2 * spec.text_size  # of DejaVu Sans, in points
    digit = 0.636 * 0.7 * 1.2 * spec.text_size
    assert places[1] - places[0] == pytest.approx(digit + space, abs=0.3)


def test_text_is_unhinted_whatever_the_matplotlibrc_says() -> None:
    # The Graph panel lays text out unhinted; a formatted title's pieces are measured one
    # by one, so hinting (Matplotlib's default) made its lines wider on export.
    from curvis.charts.render_mpl.figure import chart_rc

    spec, _data = xy()
    assert chart_rc(spec)["text.hinting"] == "no_hinting"


def test_the_same_graph_gives_the_same_svg(tmp_path: Path) -> None:
    spec, data = xy()
    first = Path(export_graph(spec, data, str(tmp_path / "a.svg"), "svg")).read_bytes()
    second = Path(export_graph(spec, data, str(tmp_path / "b.svg"), "svg")).read_bytes()
    assert first == second


def test_hidden_series_and_legend_flags(tmp_path: Path) -> None:
    spec, data = xy()
    hidden = spec.with_series_visible(spec.series[0].source, False)
    text = Path(export_graph(hidden, data, str(tmp_path / "h.svg"), "svg")).read_text()
    assert ">Control<" not in text and ">Drug<" in text
    quiet = replace(spec, series=(replace(spec.series[0], in_legend=False), spec.series[1]))
    text = Path(export_graph(quiet, data, str(tmp_path / "q.svg"), "svg")).read_text()
    assert ">Control<" not in text
    none = replace(spec, show_legend=False)
    text = Path(export_graph(none, data, str(tmp_path / "n.svg"), "svg")).read_text()
    assert ">Drug<" not in text


def test_a_failed_export_leaves_no_file(tmp_path: Path) -> None:
    spec, data = xy()
    with pytest.raises(ValueError, match="resolution"):
        export_graph(spec, data, str(tmp_path / "g.png"), "png", 5000)
    target = tmp_path / "existing.png"
    target.write_bytes(b"old")
    with pytest.raises(ValueError):
        export_graph(replace(spec, variant=ChartVariant.LINE), None, str(target), "bmp")
    assert target.read_bytes() == b"old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["existing.png"]


def test_matplotlib_is_not_imported_at_start_up() -> None:
    import subprocess
    import sys

    code = (
        "import sys, curvis.charts.axes, curvis.charts.render_mpl.figure, "
        "curvis.charts.render_mpl.export; print('matplotlib' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def titled(title: str):  # type: ignore[no-untyped-def]
    """The XY graph on a square page with its legend and ``title``, drawn: (title text
    as drawn, title box, plot box, legend box, page box) in pixels."""
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    from curvis.charts.render_mpl.figure import RC_PARAMS, make_figure

    spec, data = xy()
    spec = replace(spec, title=title, aspect_ratio="square", show_legend=True)
    with matplotlib.rc_context(RC_PARAMS):  # type: ignore[arg-type]
        fig = make_figure(spec, data)
        canvas = FigureCanvasAgg(fig)
        canvas.draw()
        renderer = canvas.get_renderer()
        ax = fig.axes[0]
        return (
            ax.title.get_text(),
            ax.title.get_window_extent(renderer),
            ax.bbox,
            fig.legends[0].get_window_extent(renderer),
            fig.bbox,
        )


@pytest.mark.parametrize(
    ("title", "lines"),
    [
        ("Dose by sex and time", 2),
        ("Response of HeLa cells to increasing doses of cisplatin", 6),
    ],
)
def test_a_title_wider_than_the_plot_breaks_into_lines(title: str, lines: int) -> None:
    """Not past the page edge and over the legend, as it was."""
    shown, title_box, plot, legend, page = titled(title)
    assert len(shown.split("\n")) == lines
    assert shown.split() == title.split()
    assert plot.x0 - 1 <= title_box.x0 and title_box.x1 <= plot.x1 + 1
    assert title_box.x1 <= legend.x0
    # The layout made room for every line: on the page, above the plot.
    assert title_box.y1 <= page.y1 and title_box.y0 >= plot.y1


def test_a_title_that_fits_is_left_whole() -> None:
    assert titled("Dose")[0] == "Dose"


def _membrane(y_title: str):  # type: ignore[no-untyped-def]
    """The bug report: bars with turned category labels, a title and a Y axis title
    longer than the plot is high."""
    from curvis.charts.spec import LabelAngle

    spec, data = bars(ChartVariant.BAR)
    spec = replace(
        spec,
        title="Membrane thickness",
        text_size=12.0,
        x_axis=replace(spec.x_axis, label_angle=LabelAngle.ANGLED),
        y_axis=replace(spec.y_axis, title=y_title),
    )
    return spec, data


def _y_title_extent(spec, data) -> tuple[float, ...]:  # type: ignore[no-untyped-def]
    """(title bottom, title top, plot bottom, plot top, page height, page padding) in
    pixels."""
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    from curvis.charts.axes import PAGE_PAD_PT
    from curvis.charts.render_mpl.figure import chart_rc, make_figure

    with matplotlib.rc_context(chart_rc(spec)):
        fig = make_figure(spec, data)
        canvas = FigureCanvasAgg(fig)
        canvas.draw()
        ax = fig.axes[0]
        title = ax.yaxis.label.get_window_extent(canvas.get_renderer())
        plot = ax.get_window_extent()
        pad = PAGE_PAD_PT / 72 * fig.dpi
        return title.y0, title.y1, plot.y0, plot.y1, fig.bbox.height, pad


def test_a_long_y_axis_title_shrinks_the_plot_to_fit_the_page() -> None:
    spec, data = _membrane("Membrane thickness [nm]")
    low, high, plot_low, plot_high, page, pad = _y_title_extent(spec, data)
    assert low >= pad - 0.5 and high <= page - pad + 0.5
    assert high == pytest.approx(page - pad, abs=0.5)  # no more than it takes
    _l, _h, short_low, short_high, _p, _d = _y_title_extent(*_membrane("Thickness"))
    assert plot_low == pytest.approx(short_low)  # shrunk at the top only
    assert plot_high < short_high - 10


def test_a_y_axis_title_longer_than_the_page_breaks_into_lines() -> None:
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    from curvis.charts.render_mpl.figure import chart_rc, make_figure

    title = "Membrane thickness of the cells after treatment [nm]"
    spec, data = _membrane(title)
    low, high, plot_low, plot_high, page, pad = _y_title_extent(spec, data)
    assert low >= pad - 0.5 and high <= page - pad + 0.5
    assert high - low <= plot_high - plot_low + 0.5  # each line no longer than the plot
    _l, _h, short_low, short_high, _p, _d = _y_title_extent(*_membrane("Thickness"))
    assert (plot_low, plot_high) == pytest.approx((short_low, short_high))  # not shrunk
    with matplotlib.rc_context(chart_rc(spec)):
        fig = make_figure(spec, data)
        FigureCanvasAgg(fig).draw()
        lines = fig.axes[0].yaxis.label.get_text().split("\n")
    assert len(lines) > 1 and " ".join(lines) == title
