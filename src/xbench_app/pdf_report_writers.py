"""File writers for offline PDF report exports."""

from __future__ import annotations

import base64
import os
from collections.abc import Callable
from html import escape
from io import BytesIO
from pathlib import Path
from typing import assert_never
from uuid import uuid4

from xbench_app.pdf_reports import (
    ReportContext,
    ReportDependencyMissing,
    ReportEmptyView,
    ReportExportError,
    ReportFormat,
    ReportImageBuildFailed,
    ReportInputMissing,
    ReportOverwriteRefused,
    build_report_figure,
)
from xbench_origin.style import profile_named


def write_report(
    context: ReportContext,
    destination: Path | str,
    fmt: ReportFormat,
    *,
    overwrite: bool = False,
) -> Path:
    destination = Path(destination)
    if destination.exists() and not overwrite:
        raise ReportOverwriteRefused(destination)

    match fmt:
        case ReportFormat.PNG:
            _atomic_write(destination, lambda temp: temp.write_bytes(_png_bytes(context)))
        case ReportFormat.HTML:
            _atomic_write(destination, lambda temp: _write_html(context, temp))
        case ReportFormat.DOCX:
            _atomic_write(destination, lambda temp: _write_docx(context, temp))
        case ReportFormat.PPTX:
            _atomic_write(destination, lambda temp: _write_pptx(context, temp))
        case unreachable:
            assert_never(unreachable)
    return destination


def metadata_lines(context: ReportContext) -> tuple[str, ...]:
    files = ", ".join(file.path.name for file in context.files)
    return (
        f"generated={context.generated_at.isoformat()}",
        f"mode={context.mode}",
        f"profile={context.profile_name}",
        f"range={context.x_range if context.x_range else 'auto'}",
        f"files={files}",
        *context.provenance,
    )


def _png_bytes(context: ReportContext) -> bytes:
    figure = build_report_figure(context)
    buffer = BytesIO()
    try:
        figure.savefig(
            buffer,
            format="png",
            dpi=profile_named(context.profile_name).dpi,
            facecolor="white",
        )
    except OSError as exc:
        raise ReportImageBuildFailed(str(exc)) from exc
    return buffer.getvalue()


def _write_html(context: ReportContext, path: Path) -> None:
    encoded = base64.b64encode(_png_bytes(context)).decode("ascii")
    lines = "".join(f"<li>{escape(line)}</li>" for line in metadata_lines(context))
    path.write_text(
        '<!doctype html>\n<html><head><meta charset="utf-8"><title>'
        f"{escape(context.sample_id)} report</title></head><body>"
        f"<h1>{escape(context.sample_id)} report</h1><ul>{lines}</ul>"
        f'<img alt="Composite report figure" src="data:image/png;base64,{encoded}">'
        "</body></html>\n",
        encoding="utf-8",
    )


def _write_docx(context: ReportContext, path: Path) -> None:
    try:
        from docx import Document
        from docx.shared import Inches
    except ModuleNotFoundError as exc:
        raise ReportDependencyMissing("python-docx", "docx") from exc

    image_path = _sibling_temp(path, ".png")
    try:
        image_path.write_bytes(_png_bytes(context))
        document = Document()
        document.add_heading(f"{context.sample_id} report", level=1)
        for line in metadata_lines(context):
            document.add_paragraph(line)
        document.add_picture(str(image_path), width=Inches(6.5))
        document.save(path)
    finally:
        _remove_temp(image_path)


def _write_pptx(context: ReportContext, path: Path) -> None:
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except ModuleNotFoundError as exc:
        raise ReportDependencyMissing("python-pptx", "pptx") from exc

    image_path = _sibling_temp(path, ".png")
    try:
        image_path.write_bytes(_png_bytes(context))
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = f"{context.sample_id} report"
        slide.shapes.add_picture(str(image_path), Inches(0.6), Inches(1.1), width=Inches(8.2))
        box = slide.shapes.add_textbox(Inches(0.6), Inches(6.4), Inches(8.2), Inches(0.7))
        box.text_frame.text = "\n".join(metadata_lines(context))
        deck.save(path)
    finally:
        _remove_temp(image_path)


def _atomic_write(destination: Path, writer: Callable[[Path], int | None]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = _sibling_temp(destination, destination.suffix)
    try:
        writer(temp)
        os.replace(temp, destination)
    except (
        ReportEmptyView,
        ReportInputMissing,
        ReportDependencyMissing,
        ReportImageBuildFailed,
    ):
        _remove_temp(temp)
        raise
    except OSError as exc:
        _remove_temp(temp)
        raise ReportExportError(str(exc)) from exc


def _sibling_temp(path: Path, suffix: str) -> Path:
    return path.with_name(f".{path.stem}.{uuid4().hex}.tmp{suffix}")


def _remove_temp(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise ReportExportError(str(exc)) from exc


