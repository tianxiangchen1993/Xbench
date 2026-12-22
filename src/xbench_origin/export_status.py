"""Whether the Origin worksheet/graph builders are wired up (plan step P3.5).

A tiny, dependency-free home for this one fact so it can be reported honestly
from anywhere that needs it — a Qt export pane, or a pure-data
``WorkbenchProfile`` (standard §10: a profile must not import a GUI toolkit, even
indirectly through a constant it borrows).

P3.5 is complete: ``pdf_project`` / ``xrd_project`` / ``xas_project`` /
``composite_project`` build worksheets and graphs through ``OriginService``.
``ORIGIN_EXPORT_READY`` stays as the kill switch if a regression forces the
export button back off without deleting the builders.
"""

from __future__ import annotations

__all__ = ["ORIGIN_EXPORT_READY", "ORIGIN_EXPORT_PENDING_REASON"]

ORIGIN_EXPORT_READY = True
ORIGIN_EXPORT_PENDING_REASON = ""
