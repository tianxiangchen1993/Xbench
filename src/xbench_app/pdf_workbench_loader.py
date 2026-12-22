"""Pure loading pipeline for the native PDF workbench."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np

from xbench_app.pdf_inventory_model import (
    PdfInventoryReadState,
    PdfInventoryRow,
    PdfInventoryStatus,
)
from xbench_app.pdf_plot_models import PdfPlotItem
from xbench_core.discovery import DEFAULT_EXCLUDES, FoundFile, SampleGroup, discover_pdf_inputs
from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.naming import base_sample_name, extract_qmax, has_lorch_marker
from xbench_core.readers import read_typed
from xbench_plot.figures import Curve, curves_for_kind

__all__ = [
    "PdfLoadedEntry",
    "PdfLoadResult",
    "PdfWorkbenchState",
    "load_pdf_inputs",
]


class PdfWorkbenchState(StrEnum):
    EMPTY = "empty"
    LOADING = "loading"
    READY = "ready"
    PARTIAL_WARNING = "partial_warning"
    ERROR = "error"
    EXPORTING = "exporting"


@dataclass(frozen=True, slots=True)
class PdfLoadedEntry:
    row: PdfInventoryRow
    item: PdfPlotItem | None = None


@dataclass(frozen=True, slots=True)
class PdfLoadResult:
    entries: tuple[PdfLoadedEntry, ...] = ()
    issues: tuple[str, ...] = ()

    @property
    def items(self) -> tuple[PdfPlotItem, ...]:
        return tuple(entry.item for entry in self.entries if entry.item is not None)

    @property
    def state(self) -> PdfWorkbenchState:
        if self.items and self.issues:
            return PdfWorkbenchState.PARTIAL_WARNING
        if self.items:
            return PdfWorkbenchState.READY
        if self.issues:
            return PdfWorkbenchState.ERROR
        return PdfWorkbenchState.EMPTY


def load_pdf_inputs(paths: tuple[Path, ...]) -> PdfLoadResult:
    """Discover and parse PDF inputs without touching Qt widgets or canvases."""
    discovery = discover_pdf_inputs(paths, excludes=DEFAULT_EXCLUDES)
    entries: list[PdfLoadedEntry] = []
    issues = [
        f"{rejected.path.name}: {_reject_text(rejected.reason.value)}"
        for rejected in discovery.rejected
    ]
    for accepted in discovery.accepted:
        found = _found_file(accepted.path, accepted.kind)
        try:
            _, table = read_typed(found.path)
            curves, notes, curve_warnings = curves_for_kind(
                SampleGroup(found.sample_id, [found]), found.kind
            )
            warnings = (*table.warnings, *curve_warnings)
            if not curves:
                reason = warnings[0] if warnings else "No curves to plot"
                raise DataFormatError(reason, path=found.path)
        except DataFormatError as exc:
            detail = str(exc)
            entries.append(
                PdfLoadedEntry(
                    PdfInventoryRow.from_found_file(
                        found,
                        PdfInventoryReadState(
                            status=PdfInventoryStatus.ERROR,
                            detail=detail,
                        ),
                    )
                )
            )
            issues.append(f"{found.path.name}: {detail}")
            continue
        status = PdfInventoryStatus.WARNING if warnings else PdfInventoryStatus.READY
        row = PdfInventoryRow.from_found_file(
            found,
            PdfInventoryReadState(table.n_rows, status, "\n".join(warnings)),
        )
        item = PdfPlotItem(
            source_id=row.identity,
            title=found.path.name,
            kind=found.kind,
            curves=tuple(_freeze_curve(curve) for curve in curves),
            qmax=found.qmax,
            notes=tuple(notes),
            warnings=tuple(warnings),
            sample_id=found.sample_id,
        )
        entries.append(PdfLoadedEntry(row, item))
    return PdfLoadResult(tuple(entries), tuple(issues))


def _found_file(path: Path, kind: DataKind) -> FoundFile:
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    return FoundFile(
        path=path,
        kind=kind,
        sample_id=base_sample_name(path),
        qmax=extract_qmax(path.name),
        lorch=has_lorch_marker(path.name),
        size_bytes=size,
    )


def _freeze_curve(curve: Curve) -> Curve:
    x = np.array(curve.x, copy=True)
    y = np.array(curve.y, copy=True)
    x.setflags(write=False)
    y.setflags(write=False)
    return Curve(curve.label, x, y, curve.role, curve.index)


def _reject_text(reason: str) -> str:
    return {
        "missing": "Path does not exist",
        "non_file": "Not a regular file",
        "unsupported": "Unsupported. Accepted formats .iq/.sq/.fq/.gr/.lorch.gr/.fgr",
    }[reason]