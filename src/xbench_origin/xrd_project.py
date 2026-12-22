"""Build an OriginPro project from XRD / TOPAS diffraction patterns and Rietveld refinements."""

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
    "OriginXrdCurve",
    "OriginXrdHklTick",
    "OriginXrdItem",
    "OriginXrdExportRequest",
    "export_xrd_project",
    "build_xrd_workbooks_and_graphs",
]


@dataclass(frozen=True, slots=True)
class OriginXrdCurve:
    label: str
    x: np.ndarray
    y: np.ndarray
    role: Role
    index: int = 0


@dataclass(frozen=True, slots=True)
class OriginXrdHklTick:
    phase_name: str
    phase_index: int
    positions: np.ndarray


@dataclass(frozen=True, slots=True)
class OriginXrdItem:
    title: str
    sample_id: str
    curves: tuple[OriginXrdCurve, ...]
    ticks: tuple[OriginXrdHklTick, ...] = ()
    axis_kind: str = "2theta"  # "2theta" | "d-spacing"
    wavelength: float | None = None
    kind: DataKind = DataKind.XY_PROFILE


@dataclass(frozen=True, slots=True)
class OriginXrdExportRequest:
    items: tuple[OriginXrdItem, ...]
    destination: Path
    profile: StyleProfile = PUBLICATION


def build_xrd_workbooks_and_graphs(
    session: OriginSession,
    items: tuple[OriginXrdItem, ...],
    profile: StyleProfile = PUBLICATION,
) -> None:
    """Add XRD worksheets and graph pages to the current Origin project."""
    if not items:
        return
    backend = session.backend
    default_book = next(backend.pages("w"), None)

    # Group by sample
    by_sample: dict[str, list[OriginXrdItem]] = {}
    for item in items:
        by_sample.setdefault(_sample_of(item), []).append(item)

    for book_index, (sample, sample_items) in enumerate(by_sample.items()):
        book_title = _safe_name(f"{sample}_XRD")
        if book_index == 0 and default_book is not None:
            book = default_book
            book.lname = book_title
        else:
            book = backend.new_book("w", lname=book_title)

        for item_index, item in enumerate(sample_items):
            sheet = book[0] if item_index == 0 else book.add_sheet()
            sheet.lname = _safe_name(item.title)

            # Write standard curves
            col_idx = 0
            for _curve_idx, curve in enumerate(item.curves):
                x_col = col_idx
                y_col = col_idx + 1
                sheet.from_list(
                    x_col,
                    curve.x.tolist(),
                    "X",
                    _axis_unit(item.axis_kind),
                    item.title,
                    axis="X",
                )
                sheet.from_list(
                    y_col,
                    curve.y.tolist(),
                    curve.label,
                    "a.u.",
                    item.title,
                    axis="Y",
                )
                col_idx += 2

            # Compute HKL ticks coordinates with vertical segments separated by NaNs
            tick_cols: list[tuple[str, int, int]] = []  # (phase_name, x_col, y_col)
            if item.ticks:
                y_span, y_min = _compute_y_bounds(item.curves)
                hkl_base = y_min - 0.08 * y_span
                hkl_height = 0.035 * y_span
                row_gap = max(hkl_height * 1.6, 0.035 * y_span)

                for tick_phase in item.ticks:
                    phase_base = hkl_base - tick_phase.phase_index * row_gap
                    x_vals, y_vals = _build_tick_segments(
                        tick_phase.positions, phase_base, hkl_height
                    )
                    if len(x_vals) > 0:
                        x_col = col_idx
                        y_col = col_idx + 1
                        sheet.from_list(
                            x_col,
                            x_vals,
                            f"{tick_phase.phase_name}_x",
                            _axis_unit(item.axis_kind),
                            tick_phase.phase_name,
                            axis="X",
                        )
                        sheet.from_list(
                            y_col,
                            y_vals,
                            f"{tick_phase.phase_name}_tick",
                            "a.u.",
                            tick_phase.phase_name,
                            axis="Y",
                        )
                        tick_cols.append((tick_phase.phase_name, x_col, y_col))
                        col_idx += 2

            # Create Graph Page for this item
            graph_title = _safe_name(f"{sample} {item.title}")
            graph = backend.new_graph(lname=graph_title, template="line")
            layer = graph[0]

            # Plot curves
            current_col = 0
            for curve in item.curves:
                x_c = current_col
                y_c = current_col + 1
                current_col += 2
                plot_t = _plot_type(curve.role)
                plot = layer.add_plot(sheet, y_c, x_c, type=plot_t)
                _apply_style(plot, profile.line_for(curve.role, curve.index))

            # Plot HKL ticks
            for _phase_name, t_x, t_y in tick_cols:
                tick_plot = layer.add_plot(sheet, t_y, t_x, type="l")
                tick_style = profile.line_for(Role.TICKS)
                _apply_style(tick_plot, tick_style)

            # Axis labels and rescale
            x_label = _axis_label(item.axis_kind)
            y_label = "Intensity (a.u.)"
            layer.axis("x").title = x_label
            layer.axis("y").title = y_label
            layer.rescale()
            layer.lt_exec("legend -r")


def export_xrd_project(session: OriginSession, request: OriginXrdExportRequest) -> Path:
    """Create worksheets and graph pages for XRD / TOPAS data, then save safely."""
    if not request.items:
        raise OriginSessionError("Origin Export requires at least one XRD Project")

    output = available_output(request.destination)
    session.new_project()
    build_xrd_workbooks_and_graphs(session, request.items, request.profile)
    session.save_project(output)
    return output


def _axis_unit(axis_kind: str) -> str:
    if axis_kind == "d-spacing":
        return "Å"
    return "deg."


def _axis_label(axis_kind: str) -> str:
    if axis_kind == "d-spacing":
        return "d (Å)"
    return "2θ (°)"


def _compute_y_bounds(curves: tuple[OriginXrdCurve, ...]) -> tuple[float, float]:
    """Compute overall span and minimum y value for placing ticks."""
    all_y = [c.y for c in curves if len(c.y) > 0 and c.role in (Role.OBSERVED, Role.CALCULATED)]
    if not all_y:
        all_y = [c.y for c in curves if len(c.y) > 0]
    if not all_y:
        return 1.0, 0.0

    concatenated = np.concatenate(all_y)
    finite = concatenated[np.isfinite(concatenated)]
    if len(finite) == 0:
        return 1.0, 0.0

    y_min = float(np.min(finite))
    y_max = float(np.max(finite))
    span = max(y_max - y_min, 1.0)
    return span, y_min


def _build_tick_segments(
    positions: np.ndarray, base: float, height: float
) -> tuple[list[float], list[float]]:
    """Build vertical segment pairs separated by np.nan to avoid connecting lines."""
    x_out: list[float] = []
    y_out: list[float] = []
    for pos in positions:
        p = float(pos)
        if not np.isfinite(p):
            continue
        x_out.extend([p, p, float("nan")])
        y_out.extend([base, base + height, float("nan")])
    return x_out, y_out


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


def _sample_of(item: OriginXrdItem) -> str:
    return item.sample_id.strip() or item.title


def _safe_name(value: str) -> str:
    cleaned = "".join("_" if char in '\\/:*?\"<>|' else char for char in value)
    return cleaned[:64] or "XRD data"
