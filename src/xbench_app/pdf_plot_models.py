"""Typed payloads and states for the native PDF plot panel."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from xbench_core.kinds import DataKind
from xbench_plot.figures import Curve

__all__ = ["PdfPlotItem", "PdfPlotPayload", "PdfPlotVisualState"]


class PdfPlotVisualState(StrEnum):
    """Truthful visual state shown by the panel."""

    EMPTY = "empty"
    LOADING = "loading"
    READY = "ready"
    PARTIAL_WARNING = "partial_warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class PdfPlotItem:
    """One selected PDF source already parsed by the caller."""

    source_id: str
    title: str
    kind: DataKind
    curves: tuple[Curve, ...]
    qmax: float | None = None
    notes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    sample_id: str = ""


@dataclass(frozen=True, slots=True)
class PdfPlotPayload:
    """Immutable selected-curve payload consumed by the plot panel."""

    items: tuple[PdfPlotItem, ...] = ()
