"""Immutable PDF display state and stack transforms."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import assert_never

import numpy as np

from xbench_core.kinds import DataKind
from xbench_origin.style import Role
from xbench_plot.figures import Curve

__all__ = [
    "PdfCurveIdentity",
    "PdfRangeError",
    "PdfRRange",
    "PdfViewMode",
    "PdfViewState",
    "apply_pdf_view",
    "curve_identity",
    "is_q_space_kind",
    "is_real_space_kind",
    "update_r_range",
]

type PdfRRange = tuple[float, float]

_STACK_GAP_MULTIPLIER = 1.2
_FLAT_STACK_SPAN = 1.0


class PdfViewMode(StrEnum):
    """How selected PDF traces are displayed."""

    OVERLAY = "overlay"
    STACK = "stack"


@dataclass(frozen=True, slots=True)
class PdfRangeError(Exception):
    """Rejected r-range edit that must leave the previous state intact."""

    kind: DataKind
    start: float
    stop: float
    reason: str

    def __str__(self) -> str:
        return f"invalid r range for {self.kind}: {self.reason}"


@dataclass(frozen=True, slots=True)
class PdfCurveIdentity:
    """Stable identity for choosing a displayed curve without array identity."""

    label: str
    role: Role
    index: int


@dataclass(frozen=True, slots=True)
class PdfViewState:
    """GUI-free immutable state for a PDF plot viewport."""

    mode: PdfViewMode = PdfViewMode.OVERLAY
    selected: tuple[PdfCurveIdentity, ...] = ()
    r_range: PdfRRange | None = None


def curve_identity(curve: Curve) -> PdfCurveIdentity:
    """Identity fields that survive copied display curves."""
    return PdfCurveIdentity(label=curve.label, role=curve.role, index=curve.index)


def is_q_space_kind(kind: DataKind) -> bool:
    """Whether ``kind`` belongs on the Q-space PDF panel."""
    match kind:
        case DataKind.IQ | DataKind.SQ | DataKind.FQ:
            return True
        case DataKind.GR | DataKind.GR_LORCH | DataKind.FGR:
            return False
        case (
            DataKind.XYE
            | DataKind.XY_PROFILE
            | DataKind.HKL_TICKS
            | DataKind.MU_NORM
            | DataKind.MU_DERIV
            | DataKind.CHI_K
            | DataKind.CHI_R_MAG
            | DataKind.CHI_R_RE
            | DataKind.WAVELET
            | DataKind.LCF
        ):
            return False
        case unreachable:
            assert_never(unreachable)


def is_real_space_kind(kind: DataKind) -> bool:
    """Whether ``kind`` belongs on the real-space PDF panel."""
    match kind:
        case DataKind.GR | DataKind.GR_LORCH | DataKind.FGR:
            return True
        case DataKind.IQ | DataKind.SQ | DataKind.FQ:
            return False
        case (
            DataKind.XYE
            | DataKind.XY_PROFILE
            | DataKind.HKL_TICKS
            | DataKind.MU_NORM
            | DataKind.MU_DERIV
            | DataKind.CHI_K
            | DataKind.CHI_R_MAG
            | DataKind.CHI_R_RE
            | DataKind.WAVELET
            | DataKind.LCF
        ):
            return False
        case unreachable:
            assert_never(unreachable)


def update_r_range(
    state: PdfViewState,
    kind: DataKind,
    bounds: PdfRRange,
) -> PdfViewState:
    """Return a new state with a validated r range."""
    start, stop = bounds
    if not is_real_space_kind(kind):
        raise PdfRangeError(
            kind=kind,
            start=start,
            stop=stop,
            reason="kind is not real-space PDF",
        )
    if not np.isfinite(start) or not np.isfinite(stop):
        raise PdfRangeError(
            kind=kind,
            start=start,
            stop=stop,
            reason="range contains NaN or Inf",
        )
    if stop <= start:
        raise PdfRangeError(
            kind=kind,
            start=start,
            stop=stop,
            reason="stop must be greater than start",
        )
    return replace(state, r_range=(float(start), float(stop)))


def apply_pdf_view(
    kind: DataKind,
    curves: list[Curve],
    state: PdfViewState,
) -> tuple[Curve, ...]:
    """Copy curves into their display form without mutating source arrays."""
    display_curves = _selected_curves(curves, state.selected)
    match state.mode:
        case PdfViewMode.OVERLAY:
            return tuple(_copy_curve(curve, 0.0) for curve in display_curves)
        case PdfViewMode.STACK:
            span = _stack_span(display_curves)
            return tuple(
                _copy_curve(curve, float(position) * span * _STACK_GAP_MULTIPLIER)
                for position, curve in enumerate(display_curves)
            )
        case unreachable:
            assert_never(unreachable)


def _selected_curves(
    curves: list[Curve],
    selected: tuple[PdfCurveIdentity, ...],
) -> tuple[Curve, ...]:
    if not selected:
        return tuple(curves)
    selected_identities = frozenset(selected)
    return tuple(curve for curve in curves if curve_identity(curve) in selected_identities)


def _copy_curve(curve: Curve, offset: float) -> Curve:
    return Curve(
        label=curve.label,
        x=curve.x.copy(),
        y=curve.y.copy() + offset,
        role=curve.role,
        index=curve.index,
    )


def _stack_span(curves: tuple[Curve, ...]) -> float:
    span = max((_finite_span(curve.y) for curve in curves), default=0.0)
    if span > 0.0:
        return span
    return _FLAT_STACK_SPAN


def _finite_span(values: np.ndarray) -> float:
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return 0.0
    return float(np.max(finite) - np.min(finite))
