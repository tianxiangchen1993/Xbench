"""Build an OriginPro project from XAS (XANES / EXAFS / LCF) data."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import assert_never

import numpy as np

from xbench_core.kinds import DataKind

from .errors import OriginSessionError
from .session import OriginSession, available_output
from .style import PUBLICATION, LineStyle, Role, StyleProfile

__all__ = [
    "OriginXasCurve",
    "OriginXasItem",
    "OriginXasExportRequest",
    "export_xas_project",
    "build_xas_workbooks_and_graphs",
]


@dataclass(frozen=True, slots=True)
class OriginXasCurve:
    label: str
    x: np.ndarray
    y: np.ndarray
    role: Role
    index: int = 0


@dataclass(frozen=True, slots=True)
class OriginXasItem:
    title: str
    sample_id: str
    kind: DataKind
    curves: tuple[OriginXasCurve, ...]
    k_weight: int | None = None
    e0: float | None = None


@dataclass(frozen=True, slots=True)
class OriginXasExportRequest:
    items: tuple[OriginXasItem, ...]
    destination: Path
    profile: StyleProfile = PUBLICATION


def build_xas_workbooks_and_graphs(
    session: OriginSession,
    items: tuple[OriginXasItem, ...],
    profile: StyleProfile = PUBLICATION,
) -> None:
    """Add XAS worksheets and graph pages to the current Origin project."""
    if not items:
        return
    backend = session.backend
    default_book = next(backend.pages("w"), None)

    by_sample: dict[str, list[OriginXasItem]] = {}
    for item in items:
        by_sample.setdefault(_sample_of(item), []).append(item)

    for book_index, (sample, sample_items) in enumerate(by_sample.items()):
        book_title = _safe_name(f"{sample}_XAS")
        if book_index == 0 and default_book is not None:
            book = default_book
            book.lname = book_title
        else:
            book = backend.new_book("w", lname=book_title)

        for item_index, item in enumerate(sample_items):
            sheet = book[0] if item_index == 0 else book.add_sheet()
            sheet.lname = _safe_name(f"{item.kind.value}_{item.title}")

            x_unit, y_unit, x_title, y_title = _xas_axis_meta(item.kind, item.k_weight)

            # Populate columns
            for curve_index, curve in enumerate(item.curves):
                x_col = curve_index * 2
                y_col = x_col + 1
                sheet.from_list(
                    x_col,
                    curve.x.tolist(),
                    "X",
                    x_unit,
                    item.title,
                    axis="X",
                )
                sheet.from_list(
                    y_col,
                    curve.y.tolist(),
                    curve.label,
                    y_unit,
                    item.title,
                    axis="Y",
                )

            # Create Graph Page
            graph_title = _safe_name(f"{sample} {item.kind.value} {item.title}")
            graph = backend.new_graph(lname=graph_title, template="line")
            layer = graph[0]

            for curve_index, curve in enumerate(item.curves):
                x_col = curve_index * 2
                y_col = x_col + 1
                plot = layer.add_plot(
                    sheet,
                    y_col,
                    x_col,
                    type=_plot_type(curve.role),
                )
                _apply_style(plot, profile.line_for(curve.role, curve.index))

            layer.axis("x").title = x_title
            layer.axis("y").title = y_title
            layer.rescale()
            layer.lt_exec("legend -r")


def export_xas_project(session: OriginSession, request: OriginXasExportRequest) -> Path:
    """Create worksheets and graph pages for XAS data, then save safely."""
    if not request.items:
        raise OriginSessionError("Origin Export requires at least one XAS Curve")

    output = available_output(request.destination)
    session.new_project()
    build_xas_workbooks_and_graphs(session, request.items, request.profile)
    session.save_project(output)
    return output


def _xas_axis_meta(kind: DataKind, k_weight: int | None = None) -> tuple[str, str, str, str]:
    """Return (x_unit, y_unit, x_title, y_title) for a given XAS DataKind."""
    kw = k_weight if k_weight is not None else 3
    match kind:
        case DataKind.MU_NORM:
            return "eV", "norm", "Energy (eV)", "Normalized Absorption (a.u.)"
        case DataKind.MU_DERIV:
            return "eV", "deriv", "Energy (eV)", "dμ/dE (a.u.)"
        case DataKind.CHI_K:
            kw_str = f"k^{kw}" if kw != 1 else "k"
            return "Å⁻¹", f"Å⁻{kw}", "k (Å⁻¹)", f"{kw_str}χ(k) (Å⁻{kw})"
        case DataKind.CHI_R_MAG:
            return "Å", "Å⁻³", "r (Å)", "|χ(R)| (Å⁻³)"
        case DataKind.CHI_R_RE:
            return "Å", "Å⁻³", "r (Å)", "Re[χ(R)] (Å⁻³)"
        case DataKind.LCF:
            return "eV", "norm", "Energy (eV)", "Normalized Absorption (a.u.)"
        case _:
            return "", "", "x", "Intensity (a.u.)"


def _plot_type(role: Role) -> str:
    match role:
        case Role.OBSERVED:
            return "s"
        case (
            Role.SERIES
            | Role.CALCULATED
            | Role.DIFFERENCE
            | Role.REFERENCE
            | Role.TICKS
        ):
            return "l"
        case unreachable:
            assert_never(unreachable)


def _apply_style(plot, style: LineStyle) -> None:
    plot.color = style.color
    plot.set_float("line.width", style.width)
    if style.dashed:
        plot.set_cmd("-d 1")
    if style.symbol == "open_circle":
        plot.symbol_interior = 2
        plot.symbol_size = style.symbol_size


def _sample_of(item: OriginXasItem) -> str:
    return item.sample_id.strip() or item.title


def _safe_name(value: str) -> str:
    cleaned = "".join("_" if char in '\\/:*?\"<>|' else char for char in value)
    return cleaned[:64] or "XAS data"
