"""Adapter from the native PDF selection to the single OriginPro service."""

from __future__ import annotations

from pathlib import Path

from xbench_app.pdf_plot_models import PdfPlotPayload
from xbench_origin.pdf_project import (
    OriginPdfCurve,
    OriginPdfExportRequest,
    OriginPdfItem,
    export_pdf_project,
)
from xbench_origin.service import ensure_service

__all__ = ["export_pdf_selection"]


def export_pdf_selection(payload: PdfPlotPayload, destination: Path) -> Path:
    """Export the immutable current selection on Origin's owned worker thread."""
    items = tuple(
        OriginPdfItem(
            item.title,
            item.kind,
            tuple(
                OriginPdfCurve(
                    curve.label,
                    curve.x,
                    curve.y,
                    curve.role,
                    curve.index,
                )
                for curve in item.curves
            ),
            item.sample_id,
        )
        for item in payload.items
    )
    request = OriginPdfExportRequest(items, destination)
    service = ensure_service(visible=True, adopt_existing=True)
    service.set_visible(True).result()
    return service.run_sync(lambda session: export_pdf_project(session, request))