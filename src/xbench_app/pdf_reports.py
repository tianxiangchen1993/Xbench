"""Immutable report snapshots and figures for the PDF preview workbench."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import assert_never

from matplotlib.axes import Axes
from matplotlib.figure import Figure

from xbench_core.discovery import FoundFile, SampleGroup
from xbench_core.kinds import DataKind, spec_for
from xbench_origin.style import Role, profile_named
from xbench_plot.figures import Curve, curves_for_kind
from xbench_plot.labels import to_mathtext
from xbench_plot.pdf_views import PdfViewMode, PdfViewState, apply_pdf_view


class ReportFormat(StrEnum):
    PNG = "png"
    PPTX = "pptx"
    DOCX = "docx"
    HTML = "html"


class ReportMode(StrEnum):
    OVERLAY = "overlay"
    STACK = "stack"


type ReportRange = tuple[float, float]
type AxisPlan = tuple[str, tuple[DataKind, ...]]


@dataclass(frozen=True, slots=True)
class ReportFile:
    path: Path
    kind: DataKind
    sample_id: str
    qmax: float | None
    lorch: bool


@dataclass(frozen=True, slots=True)
class ReportContext:
    sample_id: str
    files: tuple[ReportFile, ...]
    kinds: tuple[DataKind, ...]
    mode: ReportMode
    x_range: ReportRange | None
    profile_name: str
    provenance: tuple[str, ...]
    generated_at: datetime


class ReportExportError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ReportOverwriteRefused(ReportExportError):
    path: Path

    def __str__(self) -> str:
        return f"refusing to overwrite existing report: {self.path}"


@dataclass(frozen=True, slots=True)
class ReportEmptyView(ReportExportError):
    sample_id: str

    def __str__(self) -> str:
        return f"no selected report curves for sample {self.sample_id!r}"


@dataclass(frozen=True, slots=True)
class ReportInputMissing(ReportExportError):
    path: Path

    def __str__(self) -> str:
        return f"report input is missing: {self.path}"


@dataclass(frozen=True, slots=True)
class ReportImageBuildFailed(ReportExportError):
    reason: str

    def __str__(self) -> str:
        return f"could not build report image: {self.reason}"


@dataclass(frozen=True, slots=True)
class ReportDependencyMissing(ReportExportError):
    package: str
    module: str

    def __str__(self) -> str:
        return f"missing report dependency {self.package} (import {self.module})"


def export_report(
    context: ReportContext,
    destination: Path | str,
    fmt: ReportFormat,
    *,
    overwrite: bool = False,
) -> Path:
    from xbench_app.pdf_report_writers import write_report

    return write_report(context, destination, fmt, overwrite=overwrite)


def build_report_figure(context: ReportContext) -> Figure:
    plans = _axis_plans(context)
    if not plans:
        raise ReportEmptyView(context.sample_id)

    profile = profile_named(context.profile_name)
    view = PdfViewState(mode=_pdf_view_mode(context.mode))
    figure = Figure(
        figsize=(9.0, 7.0 if len(plans) == 2 else 4.8),
        dpi=100,
        layout="constrained",
    )
    for axis, plan in zip(_make_axes(figure, len(plans)), plans, strict=True):
        title, kinds = plan
        axis.set_title(title, fontsize=profile.axis_title_pt + 1)
        for kind in kinds:
            curves = _display_curves(context, kind, view)
            if not curves:
                continue
            reference = profile.reference_line(kind)
            if reference is not None:
                style = profile.line_for(Role.REFERENCE)
                axis.axhline(reference, **style.matplotlib_kwargs(), zorder=0)
            for curve in curves:
                style = profile.line_for(curve.role, curve.index)
                axis.plot(
                    curve.x,
                    curve.y,
                    label=f"{kind}: {curve.label}",
                    **style.matplotlib_kwargs(),
                )
        x_label = to_mathtext(profile.axis_labels(kinds[0])[0])
        axis.set_xlabel(x_label, fontsize=profile.axis_title_pt)
        axis.set_ylabel("Intensity / signal", fontsize=profile.axis_title_pt)
        axis.tick_params(labelsize=profile.axis_tick_pt)
        axis.grid(False)
        for spine in axis.spines.values():
            spine.set_visible(True)
        if context.x_range is not None and title == "r-space":
            axis.set_xlim(*context.x_range)
        if axis.lines:
            axis.legend(fontsize=profile.legend_pt, frameon=False)
    figure.suptitle(f"{context.sample_id} report", fontsize=profile.axis_title_pt + 2)
    return figure


def _pdf_view_mode(mode: ReportMode) -> PdfViewMode:
    match mode:
        case ReportMode.OVERLAY:
            return PdfViewMode.OVERLAY
        case ReportMode.STACK:
            return PdfViewMode.STACK
        case unreachable:
            assert_never(unreachable)


def _display_curves(
    context: ReportContext,
    kind: DataKind,
    view: PdfViewState,
) -> tuple[Curve, ...]:
    group = _group_for(context, kind)
    curves, _, _ = curves_for_kind(group, kind, profile=profile_named(context.profile_name))
    return apply_pdf_view(kind, curves, view)


def _make_axes(figure: Figure, count: int) -> tuple[Axes, ...]:
    if count == 1:
        return (figure.add_subplot(111),)
    return (figure.add_subplot(211), figure.add_subplot(212))


def _axis_plans(context: ReportContext) -> tuple[AxisPlan, ...]:
    selected = tuple(kind for kind in context.kinds if _files_for(context, kind))
    q_kinds = tuple(kind for kind in selected if spec_for(kind).x_axis != "r")
    r_kinds = tuple(kind for kind in selected if spec_for(kind).x_axis == "r")
    plans: list[AxisPlan] = []
    if q_kinds:
        plans.append(("Q-space", q_kinds))
    if r_kinds:
        plans.append(("r-space", r_kinds))
    return tuple(plans)


def _files_for(context: ReportContext, kind: DataKind) -> tuple[ReportFile, ...]:
    files = tuple(file for file in context.files if file.kind == kind)
    for file in files:
        if not file.path.exists():
            raise ReportInputMissing(file.path)
    return files


def _group_for(context: ReportContext, kind: DataKind) -> SampleGroup:
    files = [
        FoundFile(
            file.path,
            file.kind,
            file.sample_id,
            file.qmax,
            file.lorch,
            file.path.stat().st_size,
        )
        for file in _files_for(context, kind)
    ]
    return SampleGroup(sample_id=context.sample_id, files=files)
