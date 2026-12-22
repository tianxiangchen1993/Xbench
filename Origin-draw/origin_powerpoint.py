"""Build a self-contained presentation from native Origin OLE storage and current previews.

The only clipboard objects accepted here come from a fresh copy of an Origin graph.
The saved .opju is never modified by the report stage.
"""
from __future__ import annotations

import csv
import io
import re
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable
from uuid import uuid4

from origin_job_protocol import OriginJobRequest
from origin_plot_plan import GraphPlan, apply_range_overrides, build_graph_plans
from origin_report import Panel, Report, check_saved_pages, plan_report, sample_label
from origin_total_scattering import (
    DataKind, _OwnedOriginApplication, _ensure_origin_visibility, _load_datasets,
)


@dataclass(frozen=True, slots=True)
class Asset:
    ole: bytes
    image: bytes
    ratio: float
    prog_id: str


def _check_storage(storage: Any) -> str:
    import pythoncom
    prog_id = pythoncom.ProgIDFromCLSID(pythoncom.ReadClassStg(storage))
    if not re.fullmatch(r"Origin\d*\.Graph(?:\.\d+)?", prog_id, re.I):
        raise RuntimeError(f"Copied object is not Origin Graph pages  {prog_id}")
    if not any(name.lower() == "contents" and size > 64 for name, _, size, *_ in storage.EnumElements()):
        raise RuntimeError("Origin object lacks native Contents Data")
    return prog_id


def copy_storage(storage: Any, dest: Path) -> tuple[bytes, str]:
    """Copy all streams, storage CLSID and caches. Never fabricate a graph from an image."""
    import pythoncom
    prog_id = _check_storage(storage)
    out = pythoncom.StgCreateDocfile(str(dest), 0x1012, 0)
    try:
        storage.CopyTo(None, None, out)
        out.Commit(0)
    finally:
        del out
    check = pythoncom.StgOpenStorage(str(dest), None, 16)
    try:
        if _check_storage(check) != prog_id:
            raise RuntimeError("After copying Origin object type changed")
    finally:
        del check
    return dest.read_bytes(), prog_id


def _from_clipboard(dest: Path) -> tuple[bytes, str]:
    import pythoncom
    import win32clipboard as cb
    obj = pythoncom.OleGetClipboard()
    errors = []
    for label in ("Embed Source", "Embedded Object"):
        fmt = (cb.RegisterClipboardFormat(label), None, pythoncom.DVASPECT_CONTENT, -1, pythoncom.TYMED_ISTORAGE)
        try:
            medium = obj.GetData(fmt)
            return copy_storage(medium.data, dest)
        except Exception as exc:
            errors.append(str(exc))
        # Some applications only expose the data when the consumer supplies IStorage.
        try:
            storage = pythoncom.StgCreateDocfile(None, 0x04001012, 0)
            medium = pythoncom.STGMEDIUM()
            medium.set(pythoncom.TYMED_ISTORAGE, storage)
            obj.GetDataHere(fmt, medium)
            return copy_storage(storage, dest)
        except Exception as exc:
            errors.append(str(exc))
    raise RuntimeError("Cannot access native OLE Data  " + " / ".join(errors)[:500])


def capture(op: Any, graph: Any, scratch: Path) -> Asset:
    import pythoncom
    import win32clipboard as cb
    from PIL import Image
    name = graph.name
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        raise ValueError(f"Invalid graph name  {name}")
    graph.activate()
    path = graph.save_fig(str(scratch / f"{name}.png"), type="png", width=1800)
    if not path:
        raise RuntimeError(f"{name} Cannot generate object preview")
    image = Path(path).read_bytes()
    with Image.open(io.BytesIO(image)) as png:
        ratio = png.width / png.height
        png.verify()
    last_error = "Clipboard unchanged"
    for attempt in range(2):
        graph.activate()
        previous = cb.GetClipboardSequenceNumber()
        try:
            if not attempt:
                op.lt_exec(f"clipboard {name};")
            else:
                graph.copy_page("OLE")
        except Exception as exc:
            last_error += f"  {exc}"
            continue
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            pythoncom.PumpWaitingMessages()
            if cb.GetClipboardSequenceNumber() != previous:
                try:
                    blob, prog_id = _from_clipboard(scratch / f"{name}.bin")
                    return Asset(blob, image, ratio, prog_id)
                except Exception as exc:
                    last_error = str(exc)
            time.sleep(0.12)
    raise RuntimeError(f"Graph pages {name} Copy failed.Check Origin copy-page settings and pause other clipboard use.{last_error}")


def _stem(plan: GraphPlan) -> Path:
    path = plan.members[0].path
    return path.with_name(re.sub(r"[_-]curve$", "", path.stem, flags=re.I))


def _params(plan: GraphPlan) -> dict[str, str]:
    stem = _stem(plan)
    source = stem.with_name(stem.name + "_params.csv")
    if not source.is_file():
        return {}
    with source.open("r", encoding="utf-8-sig", errors="replace", newline="") as inp:
        result = {}
        for row in csv.DictReader(inp):
            name = (row.get("parameter") or "").strip()
            value = (row.get("value") or "").strip()
            if name and value:
                err = row.get("error_1sigma") or row.get("uncertainty")
                result[name] = value + (f" ± {err}" if err and name != "Rw" else "")
        return result


def _ref_structures(root: Path) -> dict[str, list[Any]]:
    """Reuse only structural illustrations from a matching order's local reference deck."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE as Shape
    code = re.search(r"\d{8,}", root.name)
    if not code:
        return {}
    result = {}
    for path in sorted(root.glob("5.Origin-pptx-report*/*.pptx")):
        if code.group() not in path.name or path.name.startswith("~$"):
            continue
        try:
            deck = Presentation(path)
            for slide in deck.slides:
                titles = [s.text.splitlines()[0] for s in slide.shapes
                          if s.has_text_frame and s.text and s.top < deck.slide_height // 5]
                for title in titles:
                    m = re.match(r"^(.+?)\s+(?:standard\s+)?fit\b", title, re.I)
                    if not m:
                        continue
                    key = re.sub(r"[\W_]", "", m[1].casefold())
                    pics = [p for g in slide.shapes if g.shape_type == Shape.GROUP
                            for p in g.shapes if p.shape_type == Shape.PICTURE]
                    if key and pics:
                        result.setdefault(key, pics)
        except (ValueError, OSError, KeyError, zipfile.BadZipFile):
            continue
    return result


def _fit_box(ratio: float, x: float, y: float, w: float, h: float):
    from pptx.util import Pt
    width, height = min(w, h * ratio), min(h, w / ratio)
    return tuple(Pt(v) for v in (x + (w-width)/2, y + (h-height)/2, width, height))


def _illustration(slide: Any, part: GraphPlan, references: dict[str, list[Any]]) -> bool:
    from PIL import Image
    stem = _stem(part)
    for suffix in ("_structure.png", "_schematic.png", "_structure.jpg"):
        source = stem.with_name(stem.name + suffix)
        if source.is_file():
            with Image.open(source) as pic:
                bounds = _fit_box(pic.width / pic.height, 518, 93, 410, 335)
            slide.shapes.add_picture(str(source), *bounds)
            return True
    pics = references.get(re.sub(r"[\W_]", "", stem.name.casefold()), [])
    if not pics:
        return False
    # Preserve the original aligned crops and aspect ratios, omitting every old chart and claim.
    left, top = min(p.left for p in pics), min(p.top for p in pics)
    w = max(p.left + p.width for p in pics) - left
    h = max(p.top + p.height for p in pics) - top
    x, y, fw, _ = _fit_box(w/h, 518, 93, 410, 335)
    scale = fw / w
    for pic in pics:
        dst = slide.shapes.add_picture(io.BytesIO(pic.image.blob), int(x+(pic.left-left)*scale),
                                       int(y+(pic.top-top)*scale), int(pic.width*scale), int(pic.height*scale))
        for attr in ("crop_left", "crop_right", "crop_top", "crop_bottom"):
            setattr(dst, attr, getattr(pic, attr))
    return True


def _text(slide: Any, text: str, x: float, y: float, w: float, h: float,
          size: float, *, strong: bool = False, centered: bool = False, color: str = "19344C"):
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.util import Pt
    shape = slide.shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(h))
    frame = shape.text_frame
    frame.auto_size = None
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    frame.text = text
    for p in frame.paragraphs:
        p.alignment = PP_ALIGN.CENTER if centered else PP_ALIGN.LEFT
        p.font.name = "Arial"
        p.font.size = Pt(size)
        p.font.bold = strong
        p.font.color.rgb = RGBColor.from_string(color)
    return shape


def _add_ole(slide: Any, item: GraphPlan | Panel, asset: Asset, box: tuple[float, ...]) -> None:
    x, y, w, h = _fit_box(asset.ratio, *box)
    shape = slide.shapes.add_ole_object(io.BytesIO(asset.ole), asset.prog_id, x, y, w, h,
                                         icon_file=io.BytesIO(asset.image), icon_width=w, icon_height=h)
    shape.name = item.origin_name
    node = shape._element.find(".//{*}oleObj")
    node.set("showAsIcon", "0")
    node.set("name", item.origin_name)


def _caption(item: GraphPlan | Panel, role: str) -> str:
    if isinstance(item, Panel):
        return "     ".join(f"({chr(97+i)}) {sample_label(p)}" for i, p in enumerate(item.parts))
    if role == "gr":
        qmax = item.members[0].qmax
        return f"Qmax = {qmax:g} Å^-1" if qmax else "G(r)"
    if role in ("chain", "segment"):
        rw = _params(item).get("Rw")
        return sample_label(item) + (f"    Rw = {rw}" if rw else "")
    return item.title.split(" - ", 1)[0] if role == "pair" else item.title


def validate_deck(path: Path, report: Report, assets: dict[str, Asset]) -> None:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE as Shape
    with zipfile.ZipFile(path) as z:
        if z.testzip():
            raise ValueError("PPTX Archive verification failed")
    deck = Presentation(path)
    if len(deck.slides) != len(report.slides) + 1:
        raise ValueError("Slide count mismatch")
    for i, page in enumerate(report.slides, 1):
        native = [obj for obj in deck.slides[i].shapes if obj.shape_type == Shape.EMBEDDED_OLE_OBJECT]
        if len(native) != len(page.objects):
            raise ValueError(f"Step {i+1} Page Origin Object count mismatch")
        for shape, plan in zip(native, page.objects):
            asset = assets[plan.graph_id]
            fmt = shape.ole_format
            if (shape.name != plan.origin_name or fmt.show_as_icon or fmt.prog_id != asset.prog_id or
                fmt.blob != asset.ole or not fmt.blob.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))):
                raise ValueError(f"Step {i+1} Page {plan.origin_name} Embedding verification failed")


def build_deck(root: Path, output: Path, report: Report, assets: dict[str, Asset]) -> Path:
    from pptx import Presentation
    from pptx.util import Pt
    if output.exists():
        raise FileExistsError(output)
    if not report.slides:
        raise ValueError("No pages for export")
    refs = _ref_structures(root) if any(p.role == "fit" for p in report.slides) else {}
    deck = Presentation()
    deck.slide_width, deck.slide_height = Pt(960), Pt(540)
    blank = deck.slide_layouts[6]
    cover = deck.slides.add_slide(blank)
    _text(cover, "TOTAL SCATTERING   /   PDF", 56, 146, 840, 32, 16, strong=True, color="08766D")
    _text(cover, root.name, 54, 185, 852, 128, 36 if len(root.name) < 42 else 24, strong=True)
    _text(cover, f"{len(report.slides)} data slides     /     {len(assets)} Origin graphs", 56, 340, 840, 32, 17)
    for number, page in enumerate(report.slides, 2):
        slide = deck.slides.add_slide(blank)
        _text(slide, page.title, 28, 7, 890, 47, 22 if len(page.title) < 60 else 17, strong=True)
        _text(slide, str(number), 908, 508, 32, 18, 11, centered=True, color="537484")
        if page.role == "fit":
            item = page.objects[0]
            assert isinstance(item, GraphPlan)
            params = _params(item)
            has_pic = _illustration(slide, item, refs)
            selected = [f"{k} = {params[k]}" for k in ("Rw", "a", "c", "x", "z", "a_TiSe2", "c_TiSe2", "model") if k in params]
            if has_pic or selected:
                _add_ole(slide, item, assets[item.graph_id], (24, 66, 474, 382))
                if selected:
                    if has_pic:
                        _text(slide, "     ".join(selected[:4]), 26, 454, 875, 54, 14)
                    else:
                        _text(slide, "\n\n".join(selected[:6]), 536, 78, 388, 372, 16)
            else:
                _add_ole(slide, item, assets[item.graph_id], (28, 64, 904, 425))
            continue
        cw, ch = 916 / page.cols, 450 / page.rows
        for j, item in enumerate(page.objects):
            row, col = divmod(j, page.cols)
            x, y = 22 + col*cw, 56 + row*ch
            _add_ole(slide, item, assets[item.graph_id], (x+4, y+2, cw-8, ch-32))
            cap = _caption(item, page.role)
            _text(slide, cap, x+1, y+ch-30, cw-2, 26,
                  min(14, max(8, cw / max(1, len(cap)) * 1.55)), strong=True, centered=True, color="285F67")
    partial = output.with_name(f".partial-{uuid4().hex}.pptx")
    try:
        deck.save(partial)
        validate_deck(partial, report, assets)
        if output.exists():
            raise FileExistsError(output)
        partial.rename(output)
    finally:
        partial.unlink(missing_ok=True)
    return output


def export_powerpoint(request: OriginJobRequest, project: Path, progress: Callable[[str, str], None]) -> Path:
    import pythoncom
    import originpro as op
    datasets = _load_datasets(request.data_dir, request.xye_axis, request.xye_layout, request.selected_files)
    plans = apply_range_overrides(build_graph_plans(datasets, request.sample_labels), request.plot_ranges)
    report = plan_report(plans)
    jobs = {item.graph_id: item for page in report.slides for item in page.objects}
    output = project.with_suffix(".pptx")
    if output.exists():
        raise FileExistsError(output)
    assets = {}
    pythoncom.OleInitialize()
    session = _OwnedOriginApplication(op)
    try:
        _ensure_origin_visibility(session, False)
        session.new()
        if not session.open(str(project.resolve()), readonly=True, asksave=False):
            raise RuntimeError("Cannot reopen exported Origin Project")
        pages = {page.name: page for page in session.project.pages("g")}
        check_saved_pages(pages, [*plans, *report.panels], request.plot_ranges)
        with TemporaryDirectory(prefix="OriginDraw-") as folder:
            for i, (key, item) in enumerate(jobs.items(), 1):
                progress("powerpoint", f"Embedding {i}/{len(jobs)}  {item.title}")
                assets[key] = capture(session, pages[item.origin_name], Path(folder))
    finally:
        try:
            session.close()
        finally:
            import ctypes
            ctypes.windll.ole32.OleUninitialize()
    progress("powerpoint", "Checking embedded objects on all slides Origin object")
    return build_deck(request.data_dir, output, report, assets)
