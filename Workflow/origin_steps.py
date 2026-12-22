"""Steps 4-6 of the workflow: Origin workbooks and graphs, combined pages, PowerPoint with OLE objects.

Needs Windows, OriginPro 2021 or later and originpro + pywin32. The Origin and
clipboard calls are the project's own (Origin-draw); this file only feeds them.
"""
from __future__ import annotations

import os
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable
from uuid import uuid4

import analyse as steps   # also puts Origin-draw on sys.path

from origin_graph_builder import _format_legend, _style_layer, _style_plot, export_graph_png
from origin_plot_style import legend_position
from origin_powerpoint import Asset, _add_ole, _text, capture
from origin_report import merge_panel
from origin_total_scattering import _ensure_origin_visibility, _new_origin_project, _OwnedOriginApplication

Say = Callable[[str], None]
_SUPERSCRIPTS = str.maketrans("⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "-0123456789")


def origin_text(text: str) -> str:
    """Unicode superscripts as Origin escapes: Å⁻¹ becomes Å\\+(-1)."""
    import re
    return re.sub("[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "\\+(" + m[0].translate(_SUPERSCRIPTS) + ")", text)


def _fill_sheet(sheet: Any, curve: steps.Curve) -> dict[str, int]:
    """Write one curve; returns the column that holds each plotted role."""
    x_title, y_title = origin_text(curve.x_title), origin_text(curve.y_title)
    sheet.from_list(0, curve.x.tolist(), x_title, "", curve.source, "X")
    sheet.from_list(1, curve.y.tolist(), y_title, "", curve.label, "Y")
    if curve.is_fit:
        sheet.from_list(2, curve.calc.tolist(), "Calculated", "", curve.label, "Y")
        sheet.from_list(3, curve.residual.tolist(), "Obs - calc", "", curve.label, "Y")
        sheet.from_list(4, steps.shifted_residual(curve).tolist(), "Obs - calc, shifted for plotting", "", curve.label, "Y")
    elif curve.sigma is not None:
        sheet.from_list(2, curve.sigma.tolist(), "Error", "", curve.label, "E")
    return {"line": 1, "obs": 1, "calc": 2, "diff": 4}


def draw(op: Any, figure: steps.Figure, book: Any) -> Any:
    sheets = []
    for i, curve in enumerate(figure.curves):
        sheet = book[0] if i == 0 else book.add_sheet()
        sheet.lname = curve.label
        sheets.append((sheet, _fill_sheet(sheet, curve)))
    graph = op.new_graph(lname=figure.title, template="line")
    layer = graph[0]
    for item in figure.series:
        sheet, columns = sheets[item.curve]
        plot = layer.add_plot(sheet, columns[item.role], 0, type="s" if item.role == "obs" else "l")
        if plot is None:
            raise RuntimeError(f"Origin did not add the curve {item.label} to {figure.title}")
        _style_plot(plot, item)
    layer.axis("x").title = origin_text(figure.x_title)
    layer.axis("y").title = origin_text(figure.y_title)
    _style_layer(layer)
    if figure.x_reversed:
        low, high, step = figure.x_range
        layer.set_xlim(high, low, step)
        limits = layer.axis("x").limits
        if limits[0] < limits[1]:               # this Origin put them back in ascending order
            layer.lt_exec("layer.x.reverse=1")
    else:
        layer.set_xlim(*figure.x_range)
    layer.set_ylim(*figure.y_range)
    layer.lt_exec("legend -r")
    legend = layer.label("Legend")
    if legend is not None:
        labels = [item.label for item in figure.series]
        _format_legend(legend, list(enumerate(labels, 1)), *legend_position(labels, "top-right"))
    graph.name = figure.origin_name
    if graph.name != figure.origin_name:
        raise RuntimeError(f"Origin renamed graph {figure.origin_name} to {graph.name}")
    return graph


def build_project(figures: list[steps.Figure], panels: list[steps.Panel], output: Path, images: Path, say: Say,
                  op: Any = None) -> Path:
    if op is None:
        import originpro as op
    if output.exists():
        raise FileExistsError(output)
    session = _OwnedOriginApplication(op)
    partial = output.with_name(f".partial-{uuid4().hex}.opju")
    try:
        _ensure_origin_visibility(session, False)
        spare = _new_origin_project(session)
        version = session.org_ver()
        say(f"Origin version {version:g} (2021 is 9.8, 2024 is 10.1)")
        if version < 9.79:
            raise RuntimeError("Origin 2021 or later is needed")
        for i, figure in enumerate(figures, 1):
            say(f"Origin graph {i}/{len(figures)}: {figure.title}")
            book = spare if spare is not None else session.new_book("w", lname=figure.title)
            book.lname, spare = figure.title, None
            export_graph_png(draw(session, figure, book), images, figure.graph_id)
        for panel in panels:
            say(f"Origin combined page: {panel.title}")
            try:
                export_graph_png(merge_panel(session, panel, None), images, panel.graph_id)
            except RuntimeError as error:       # the single graphs are complete without it
                say(f"SKIPPED combined page {panel.title}: {error}")
        if not session.save(str(partial.resolve())) or not partial.is_file() or not partial.stat().st_size:
            raise RuntimeError(f"Origin could not save {output}")
    except BaseException:
        session.close()
        partial.unlink(missing_ok=True)
        raise
    session.close()
    from origin_total_scattering import _replace_with_retry
    _replace_with_retry(partial, output)
    return output


def copy_graphs(project: Path, items: list[Any], say: Say) -> dict[str, Asset]:
    """Reopen the saved project read-only and take each page as a native OLE object."""
    import ctypes

    import originpro as op
    import pythoncom
    pythoncom.OleInitialize()
    session = _OwnedOriginApplication(op)
    assets = {}
    try:
        _ensure_origin_visibility(session, False)
        session.new()
        if not session.open(str(project.resolve()), readonly=True, asksave=False):
            raise RuntimeError(f"Origin could not reopen {project}")
        pages = {page.name: page for page in session.project.pages("g")}
        for item in [i for i in items if isinstance(i, steps.Panel) and i.origin_name not in pages]:
            say(f"No combined page in this project: {item.title}")
        items = [i for i in items if not isinstance(i, steps.Panel) or i.origin_name in pages]
        missing = [item.origin_name for item in items if item.origin_name not in pages]
        if missing:
            raise RuntimeError(f"Graphs missing from the saved project: {', '.join(missing)}")
        with TemporaryDirectory(prefix="XBench-") as scratch:
            for i, item in enumerate(items, 1):
                say(f"Copying Origin object {i}/{len(items)}: {item.title}")
                assets[item.graph_id] = capture(session, pages[item.origin_name], Path(scratch))
    finally:
        try:
            session.close()
        finally:
            ctypes.windll.ole32.OleUninitialize()
    return assets


# ---- the deck: python-pptx only, so it can be tested without Origin ---------

def format_value(value: float | str) -> str:
    return value if isinstance(value, str) else f"{value:.5g}"


def _table(slide: Any, rows: list[tuple[str, ...]], widths: list[float], x: float, y: float, size: float) -> None:
    from pptx.dml.color import RGBColor
    from pptx.util import Pt
    shape = slide.shapes.add_table(len(rows), len(widths), Pt(x), Pt(y), Pt(sum(widths)), Pt(len(rows) * size * 1.9))
    for i, width in enumerate(widths):
        shape.table.columns[i].width = Pt(width)
    for r, row in enumerate(rows):
        shape.table.rows[r].height = Pt(size * 1.9)
        for c, text in enumerate(row):
            cell = shape.table.cell(r, c)
            cell.text = text
            cell.margin_top = cell.margin_bottom = Pt(2)
            cell.margin_left = cell.margin_right = Pt(5)
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string("285F67" if r == 0 else "FFFFFF" if r % 2 else "F1F5F5")
            font = cell.text_frame.paragraphs[0].font
            font.size, font.name, font.bold = Pt(size), "Arial", r == 0
            font.color.rgb = RGBColor.from_string("FFFFFF" if r == 0 else "19344C")


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def build_deck(name: str, output: Path, curves: list[steps.Curve], skipped: list[tuple[str, str]],
               figures: list[steps.Figure], panels: list[steps.Panel], assets: dict[str, Asset]) -> Path:
    from pptx import Presentation
    from pptx.util import Pt
    if output.exists():
        raise FileExistsError(output)
    deck = Presentation()
    deck.slide_width, deck.slide_height = Pt(960), Pt(540)
    expected: dict[int, Any] = {}
    panels = [panel for panel in panels if panel.graph_id in assets]

    def new(title: str) -> Any:
        slide = deck.slides.add_slide(deck.slide_layouts[5])     # "Title Only": keeps a real title
        box = slide.shapes.title
        box.left, box.top, box.width, box.height = Pt(36), Pt(14), Pt(860), Pt(44)
        box.text_frame.text = title
        box.text_frame.word_wrap = True
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
        box.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        paragraph = box.text_frame.paragraphs[0]
        paragraph.alignment = PP_ALIGN.LEFT
        paragraph.font.size, paragraph.font.name, paragraph.font.bold = Pt(24 if len(title) < 60 else 18), "Arial", True
        paragraph.font.color.rgb = RGBColor.from_string("19344C")
        _text(slide, str(len(deck.slides)), 900, 510, 36, 18, 11, centered=True, color="537484")
        return slide

    cover = new(name)
    cover.shapes.title.top, cover.shapes.title.height = Pt(180), Pt(90)
    cover.shapes.title.text_frame.paragraphs[0].font.size = Pt(36 if len(name) < 40 else 24)
    note = f"{len(curves)} files, {len(figures)} graphs" + (f", {len(skipped)} not used" if skipped else "")
    _text(cover, note, 36, 280, 860, 30, 18, color="285F67")

    rows = [(_short(c.source, 46), _short("; ".join(c.changes) or "nothing changed", 78), _short("; ".join(c.warnings), 60))
            for c in curves]
    for i in range(0, len(rows), 12):
        _table(new("Data and cleaning"), [("File", "Changed", "Check"), *rows[i:i + 12]], [250, 360, 278], 36, 70, 10.5)
    for i in range(0, len(skipped), 12):
        _table(new("Files not used"), [("File", "Reason"), *((_short(a, 60), _short(b, 110)) for a, b in skipped[i:i + 12])],
               [330, 558], 36, 70, 10.5)

    for section in dict.fromkeys(f.section for f in figures):
        for panel in (p for p in panels if p.section == section):
            slide = new(panel.title)
            _add_ole(slide, panel, assets[panel.graph_id], (36, 62, 888, 410))
            caption = "     ".join(f"({chr(97 + i)}) {part.title}" for i, part in enumerate(panel.parts))
            _text(slide, caption, 36, 478, 850, 28, 12 if len(caption) < 130 else 9, centered=True, color="285F67")
            expected[len(deck.slides) - 1] = panel
        for figure in (f for f in figures if f.section == section):
            slide = new(figure.title)
            _add_ole(slide, figure, assets[figure.graph_id], (24, 66, 560, 440))
            many = len(figure.curves) > 1
            values = [((_short(c.label, 18),) if many else ()) + (_short(quantity, 44 if not many else 34), f"{format_value(value)} {unit}".strip())
                      for c in figure.curves for quantity, value, unit in c.metrics]
            room = 15
            if len(values) > room:
                hidden = len(values) - (room - 1)
                values = values[:room - 1] + [(("",) if many else ()) + (f"{hidden} more in metrics.csv", "")]
            head = (("Curve",) if many else ()) + ("Quantity", "Value")
            _table(slide, [head, *values], [92, 150, 88] if many else [220, 110], 598, 76, 10.5)
            expected[len(deck.slides) - 1] = figure
    partial = output.with_name(f".partial-{uuid4().hex}.pptx")
    try:
        deck.save(partial)
        check_deck(partial, expected, assets)
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)
    return output


def check_deck(path: Path, expected: dict[int, Any], assets: dict[str, Asset]) -> None:
    """Reopen the file and confirm each slide still holds its own Origin object, not a picture."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    with zipfile.ZipFile(path) as archive:
        if archive.testzip():
            raise ValueError("The presentation file is damaged")
    for i, slide in enumerate(Presentation(path).slides):
        objects = [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.EMBEDDED_OLE_OBJECT]
        item = expected.get(i)
        if len(objects) != (item is not None):
            raise ValueError(f"Slide {i + 1} holds {len(objects)} Origin objects")
        if item is not None:
            asset = assets[item.graph_id]
            ole = objects[0].ole_format
            if ole.blob != asset.ole or ole.prog_id != asset.prog_id or ole.show_as_icon:
                raise ValueError(f"Slide {i + 1}: the Origin object was not stored correctly")
