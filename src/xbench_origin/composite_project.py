"""Multi-technique unified OriginPro project exporter."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import OriginSessionError
from .pdf_project import OriginPdfItem, build_pdf_workbooks_and_graphs
from .session import OriginSession, available_output
from .style import PUBLICATION, StyleProfile
from .verify import export_graph_pngs, verify_project_roundtrip
from .xas_project import OriginXasItem, build_xas_workbooks_and_graphs
from .xrd_project import OriginXrdItem, build_xrd_workbooks_and_graphs

__all__ = [
    "OriginCompositeExportRequest",
    "export_composite_project",
]


@dataclass(frozen=True, slots=True)
class OriginCompositeExportRequest:
    destination: Path
    pdf_items: tuple[OriginPdfItem, ...] = ()
    xrd_items: tuple[OriginXrdItem, ...] = ()
    xas_items: tuple[OriginXasItem, ...] = ()
    profile: StyleProfile = PUBLICATION
    #: When set, capture graph PNGs before save, reopen the .opju, re-export,
    #: and pixel-compare.  Failures raise ``VerificationError``.
    verify_dir: Path | None = None


def export_composite_project(
    session: OriginSession, request: OriginCompositeExportRequest
) -> Path:
    """Export any combination of PDF, XRD, and XAS items into a single .opju project."""
    total_items = (
        len(request.pdf_items) + len(request.xrd_items) + len(request.xas_items)
    )
    if total_items == 0:
        raise OriginSessionError("Origin Combined export requires at least one dataset (PDF, XRD or XAS)")

    output = available_output(request.destination)
    session.new_project()

    build_pdf_workbooks_and_graphs(session, request.pdf_items, request.profile)
    build_xrd_workbooks_and_graphs(session, request.xrd_items, request.profile)
    build_xas_workbooks_and_graphs(session, request.xas_items, request.profile)

    preview_pngs: dict[str, Path] = {}
    if request.verify_dir is not None:
        preview_dir = Path(request.verify_dir) / "preview"
        preview_pngs = export_graph_pngs(
            session, preview_dir, width_px=request.profile.png_width_px
        )

    session.save_project(output)

    if request.verify_dir is not None:
        verify_project_roundtrip(
            session,
            output,
            preview_pngs,
            request.verify_dir,
            width_px=request.profile.png_width_px,
        )

    return output
