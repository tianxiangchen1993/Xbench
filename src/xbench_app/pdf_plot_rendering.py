"""Figure routing helpers for the native PDF plot panel."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import assert_never

from matplotlib.figure import Figure

from xbench_core.kinds import DataKind
from xbench_core.naming import base_sample_name
from xbench_origin.style import PUBLICATION
from xbench_plot.figures import Curve, build_figure
from xbench_plot.pdf_views import (
    PdfViewState,
    apply_pdf_view,
    curve_identity,
    is_q_space_kind,
    is_real_space_kind,
)

from .pdf_plot_models import PdfPlotItem, PdfPlotPayload

__all__ = [
    "PdfPlotRegion",
    "RenderedPdfRegion",
    "first_kind",
    "items_for_region",
    "payload_warnings",
    "placeholder_figure",
    "plot_figure",
    "region_empty_text",
    "rendered_region",
]


class PdfPlotRegion(StrEnum):
    """Q- or r-axis family used by one suffix-specific plot page."""

    Q = "q"
    R = "r"


@dataclass(frozen=True, slots=True)
class RenderedPdfRegion:
    """Curves and axis metadata after mode/selection transforms."""

    kind: DataKind | None
    curves: tuple[Curve, ...]
    qmax: float | None
    title: str


def items_for_region(
    payload: PdfPlotPayload,
    region: PdfPlotRegion,
) -> tuple[PdfPlotItem, ...]:
    """Return only items that belong to one axis family."""
    match region:
        case PdfPlotRegion.Q:
            return tuple(item for item in payload.items if is_q_space_kind(item.kind))
        case PdfPlotRegion.R:
            return tuple(item for item in payload.items if is_real_space_kind(item.kind))
        case unreachable:
            assert_never(unreachable)


def first_kind(payload: PdfPlotPayload, region: PdfPlotRegion) -> DataKind | None:
    """First kind in a region, used for r-range validation."""
    items = items_for_region(payload, region)
    if not items:
        return None
    return items[0].kind


def rendered_region(
    payload: PdfPlotPayload,
    region: PdfPlotRegion,
    view_state: PdfViewState,
) -> RenderedPdfRegion:
    """Group samples and apply view state to all curves in one suffix page."""
    items = tuple(sorted(items_for_region(payload, region), key=_item_sort_key))
    if not items:
        return RenderedPdfRegion(None, (), None, "")
    kind = items[0].kind
    sources = tuple(
        (curve, item.qmax)
        for item in items
        for curve in item.curves
    )
    curves = _display_curves(sources, kind, view_state)
    qmax_values = [item.qmax for item in items if item.qmax is not None]
    title = items[0].title if len(items) == 1 else f"{len(items)} selected PDF files"
    return RenderedPdfRegion(
        kind,
        curves,
        max(qmax_values, default=None),
        title,
    )


def _display_curves(
    sources: tuple[tuple[Curve, float | None], ...],
    kind: DataKind,
    view_state: PdfViewState,
) -> tuple[Curve, ...]:
    selected = frozenset(view_state.selected)
    visible = tuple(
        (curve, qmax)
        for curve, qmax in sources
        if not selected or curve_identity(curve) in selected
    )
    displayed = apply_pdf_view(kind, [curve for curve, _qmax in sources], view_state)
    if not _uses_qmax_palette(kind):
        return displayed
    qmax_values = sorted(
        {qmax for _curve, qmax in sources if qmax is not None},
        reverse=True,
    )
    indexes = {value: index for index, value in enumerate(qmax_values)}
    unknown_index = len(qmax_values)
    return tuple(
        replace(curve, index=indexes.get(qmax, unknown_index))
        for curve, (_source, qmax) in zip(displayed, visible, strict=True)
    )


def _item_sort_key(item: PdfPlotItem) -> tuple[str, float, str]:
    sample = item.sample_id or base_sample_name(item.title)
    qmax_order = float("inf") if item.qmax is None else -item.qmax
    if not _uses_qmax_palette(item.kind):
        qmax_order = 0.0
    return sample.casefold(), qmax_order, item.title.casefold()


def _uses_qmax_palette(kind: DataKind) -> bool:
    match kind:
        case DataKind.SQ | DataKind.FQ:
            return True
        case (
            DataKind.IQ
            | DataKind.GR
            | DataKind.GR_LORCH
            | DataKind.FGR
            | DataKind.XYE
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


def plot_figure(
    rendered: RenderedPdfRegion,
    region: PdfPlotRegion,
    view_state: PdfViewState,
) -> Figure:
    """Build a plot figure, or a truthful placeholder when no curves route here."""
    if rendered.kind is None:
        return placeholder_figure(region_empty_text(region))
    return build_figure(
        rendered.kind,
        list(rendered.curves),
        profile=PUBLICATION,
        title=rendered.title,
        qmax=rendered.qmax,
        figsize=(5.0, 4.0),
        x_limits=view_state.r_range if region is PdfPlotRegion.R else None,
    )


def payload_warnings(payload: PdfPlotPayload) -> tuple[str, ...]:
    """Visible per-file warnings plus unsupported selected items."""
    messages: list[str] = []
    for item in payload.items:
        for warning in item.warnings:
            clean = warning.strip()
            messages.append(f"{item.title}: {clean or 'Empty warning'}")
    hidden = [item.title for item in payload.items if _is_hidden(item.kind)]
    messages.extend(f"{title}: is not PDF Q/r Curve, Hidden" for title in hidden)
    return tuple(messages)


def placeholder_figure(text: str) -> Figure:
    """Matplotlib placeholder used for empty/loading/error states."""
    figure = Figure(figsize=(5, 4), dpi=100, layout="constrained")
    axes = figure.add_subplot(111)
    axes.text(0.5, 0.5, text, ha="center", va="center", transform=axes.transAxes)
    axes.set_xticks([])
    axes.set_yticks([])
    for spine in axes.spines.values():
        spine.set_visible(False)
    return figure


def region_empty_text(region: PdfPlotRegion) -> str:
    """Human-readable empty text for one region."""
    match region:
        case PdfPlotRegion.Q:
            return "Not selected I(Q), S(Q) or F(Q)"
        case PdfPlotRegion.R:
            return "Not selected G(r), Lorch G(r) or FGR"
        case unreachable:
            assert_never(unreachable)


def _is_hidden(kind: DataKind) -> bool:
    return not is_q_space_kind(kind) and not is_real_space_kind(kind)


