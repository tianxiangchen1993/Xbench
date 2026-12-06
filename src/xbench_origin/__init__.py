"""xbench_origin — the platform's single OriginPro service.

Replaces four overlapping implementations (~2,070 lines) that each opened
their own Origin session with their own palette:

* ``xafs_software.origin_project``                        (956 lines)
* ``topas_multiphase_core.export_to_originpro``           (~274)
* ``origin_total_scattering._build_origin_project``       (~520)
* ``xafs_originpro_ppt_word_pipeline_v11.import_to_origin`` (~320)

Three guarantees this module exists to provide:

1. **One session.** Origin's COM server is single-instance; every call is
   serialised through :class:`~xbench_origin.service.OriginService`.
2. **One style.** :mod:`~xbench_origin.style` drives the matplotlib preview and
   the Origin page from the same profile, so figures match across techniques.
3. **All-or-nothing saves.** :func:`~xbench_origin.session.transactional_save`
   never overwrites an existing project and leaves nothing behind on failure.

Importing this package does *not* import ``originpro``; that happens on the
worker thread when a session is opened, so the package stays importable on
machines without Origin.
"""

from __future__ import annotations

from xbench_core import __version__  # one number for the whole suite

from .errors import (
    OriginConcurrencyError,
    OriginError,
    OriginSaveError,
    OriginSessionError,
    OriginUnavailable,
    VerificationError,
)
from .service import OriginService, active_service
from .session import (
    OriginBackend,
    OriginSession,
    available_output,
    load_originpro,
    transactional_save,
)
from .style import (
    PRESENTATION,
    PROFILES,
    PUBLICATION,
    LineStyle,
    Role,
    StyleProfile,
    profile_named,
)
from .verify import (
    ImageComparison,
    compare_png,
    export_graph_pngs,
    verify_all,
    verify_project_roundtrip,
)

__all__ = [
    "__version__",
    # errors
    "OriginError", "OriginUnavailable", "OriginSessionError", "OriginSaveError",
    "OriginConcurrencyError", "VerificationError",
    # session
    "OriginBackend", "OriginSession", "load_originpro", "available_output",
    "transactional_save",
    # service
    "OriginService", "active_service",
    # style
    "Role", "LineStyle", "StyleProfile", "PUBLICATION", "PRESENTATION",
    "PROFILES", "profile_named",
    # verify
    "ImageComparison", "compare_png", "verify_all",
    "export_graph_pngs", "verify_project_roundtrip",
    # pdf export
    "OriginPdfCurve", "OriginPdfItem", "OriginPdfExportRequest",
    "export_pdf_project", "build_pdf_workbooks_and_graphs",
    # xrd export
    "OriginXrdCurve", "OriginXrdHklTick", "OriginXrdItem",
    "OriginXrdExportRequest", "export_xrd_project", "build_xrd_workbooks_and_graphs",
    # xas export
    "OriginXasCurve", "OriginXasItem", "OriginXasExportRequest",
    "export_xas_project", "build_xas_workbooks_and_graphs",
    # composite export
    "OriginCompositeExportRequest", "export_composite_project",
    # export status
    "ORIGIN_EXPORT_READY", "ORIGIN_EXPORT_PENDING_REASON",
]

from .composite_project import (  # noqa: E402
    OriginCompositeExportRequest,
    export_composite_project,
)
from .export_status import (  # noqa: E402
    ORIGIN_EXPORT_PENDING_REASON,
    ORIGIN_EXPORT_READY,
)
from .pdf_project import (  # noqa: E402
    OriginPdfCurve,
    OriginPdfExportRequest,
    OriginPdfItem,
    build_pdf_workbooks_and_graphs,
    export_pdf_project,
)
from .xas_project import (  # noqa: E402
    OriginXasCurve,
    OriginXasExportRequest,
    OriginXasItem,
    build_xas_workbooks_and_graphs,
    export_xas_project,
)
from .xrd_project import (  # noqa: E402
    OriginXrdCurve,
    OriginXrdExportRequest,
    OriginXrdHklTick,
    OriginXrdItem,
    build_xrd_workbooks_and_graphs,
    export_xrd_project,
)
