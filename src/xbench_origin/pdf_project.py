"""Build an OriginPro project from an immutable native-PDF selection."""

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
    "OriginPdfCurve",
    "OriginPdfExportRequest",
    "OriginPdfItem",
    "export_pdf_project",
    "build_pdf_workbooks_and_graphs",
]


@dataclass(frozen=True, slots=True)
class OriginPdfCurve:
    label: str
    x: np.ndarray
    y: np.ndarray
    role: Role
    index: int = 0


@dataclass(frozen=True, slots=True)
class OriginPdfItem:
    title: str
    kind: DataKind
    curves: tuple[OriginPdfCurve, ...]
    #: Which sample this file belongs to.  One graph page is built per
    #: (sample, kind), so this is what decides how many pages come out.
    #: Empty falls back to :attr:`title` rather than silently merging files
    #: from different samples onto one page.
    sample_id: str = ""


@dataclass(frozen=True, slots=True)
class OriginPdfExportRequest:
    items: tuple[OriginPdfItem, ...]
    destination: Path
    profile: StyleProfile = PUBLICATION


def build_pdf_workbooks_and_graphs(
    session: OriginSession,
    items: tuple[OriginPdfItem, ...],
    profile: StyleProfile = PUBLICATION,
) -> None:
    """Add PDF worksheets and graph pages to the current Origin project."""
    if not items:
        return
    backend = session.backend
    default_book = next(backend.pages("w"), None)
    grouped: dict[DataKind, list[OriginPdfItem]] = {}
    for item in items:
        grouped.setdefault(item.kind, []).append(item)

    for kind, kind_items in grouped.items():
        page_title = kind.value
        if default_book is None:
            book = backend.new_book("w", lname=page_title)
        else:
            book = default_book
            book.lname = page_title
            default_book = None

        by_sample: dict[str, list[tuple[OriginPdfItem, object]]] = {}
        for item_index, item in enumerate(kind_items):
            sheet = book[0] if item_index == 0 else book.add_sheet()
            sheet.lname = _safe_name(item.title)
            for curve_index, curve in enumerate(item.curves):
                x_column = curve_index * 2
                y_column = x_column + 1
                sheet.from_list(
                    x_column,
                    curve.x.tolist(),
                    "X",
                    "",
                    item.title,
                    axis="X",
                )
                sheet.from_list(
                    y_column,
                    curve.y.tolist(),
                    curve.label,
                    "",
                    item.title,
                    axis="Y",
                )
            by_sample.setdefault(_sample_of(item), []).append((item, sheet))

        x_title, y_title = profile.axis_labels(kind)
        for sample, pairs in by_sample.items():
            graph = backend.new_graph(
                lname=_safe_name(f"{sample} {page_title}"), template="line"
            )
            layer = graph[0]
            for item, sheet in pairs:
                for curve_index, curve in enumerate(item.curves):
                    x_column = curve_index * 2
                    plot = layer.add_plot(
                        sheet,
                        x_column + 1,
                        x_column,
                        type=_plot_type(curve.role),
                    )
                    _apply_style(plot, profile.line_for(curve.role, curve.index))

            layer.axis("x").title = x_title
            layer.axis("y").title = y_title
            layer.rescale()
            layer.lt_exec("legend -r")


def export_pdf_project(session: OriginSession, request: OriginPdfExportRequest) -> Path:
    """Create worksheets and graph pages, then save without overwriting a project."""
    if not request.items:
        raise OriginSessionError("Origin Export requires at least one curve")

    output = available_output(request.destination)
    session.new_project()
    build_pdf_workbooks_and_graphs(session, request.items, request.profile)
    session.save_project(output)
    return output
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


def _sample_of(item: OriginPdfItem) -> str:
    """Which sample a file belongs to, never an empty grouping key."""
    return item.sample_id.strip() or item.title


def _safe_name(value: str) -> str:
    cleaned = "".join("_" if char in '\\/:*?\"<>|' else char for char in value)
    return cleaned[:64] or "PDF data"