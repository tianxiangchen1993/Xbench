"""Matplotlib previews built from the same StyleProfile Origin will use.

This is the half of "the preview looks like the final figure" that runs
everywhere — no Origin, no Windows, no COM.  It is also what makes the GUI
useful on a machine that has no OriginPro licence at all.

Every appearance decision here is delegated to :mod:`xbench_origin.style`;
this module only decides *what* is drawn, never *how* it looks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

from xbench_core.discovery import SampleGroup
from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind, spec_for
from xbench_core.readers import (
    DifferenceConvention,
    fgr_difference_convention,
    read_typed,
)
from xbench_core.units import pdf_real_space_resolution
from xbench_origin.style import PUBLICATION, Role, StyleProfile

from .fonts import configure_cjk_fonts
from .labels import to_mathtext

__all__ = [
    "Curve",
    "PreviewResult",
    "curves_for_kind",
    "build_figure",
    "preview_for_kind",
    "plottable_kinds",
    "auto_x_limits",
    "save_png",
    "MAX_MARKERS",
    "SIGNAL_FLOOR_FRACTION",
]

#: Dense symbol series are thinned to about this many visible markers.  A PDF
#: fit has ~2,000 points; drawing every one as an open circle produces a solid
#: band that hides the calculated curve underneath it.
MAX_MARKERS = 180

#: An r-axis is auto-trimmed past the last point whose |y| exceeds this
#: fraction of the maximum.  G(r) is routinely computed out to 200 Å while all
#: the structure sits below 30 Å.
SIGNAL_FLOOR_FRACTION = 0.02


@dataclass(frozen=True, slots=True)
class Curve:
    """One line on a figure, with its role already decided."""

    label: str
    x: np.ndarray
    y: np.ndarray
    role: Role
    index: int = 0


@dataclass(slots=True)
class PreviewResult:
    """A rendered preview plus what the user should be told about it."""

    figure: Figure
    kind: DataKind
    curve_count: int
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def plottable_kinds(group: SampleGroup) -> list[DataKind]:
    """Kinds in this sample that this module knows how to draw."""
    skip = {DataKind.HKL_TICKS, DataKind.WAVELET}
    return [kind for kind in group.kinds if kind not in skip]


def _sorted_files(group: SampleGroup, kind: DataKind):
    """Files of one kind, highest Q_max first — the existing plot convention."""
    files = group.files_of(kind)
    return sorted(
        files,
        key=lambda found: (-(found.qmax or -1.0), found.path.name),
    )


def curves_for_kind(
    group: SampleGroup,
    kind: DataKind,
    *,
    profile: StyleProfile = PUBLICATION,
) -> tuple[list[Curve], list[str], list[str]]:
    """Read the files of one kind and turn them into curves.

    Returns ``(curves, notes, warnings)``.  A file that cannot be read becomes
    a warning rather than an exception, so one bad file does not blank the
    whole preview — but it is never silently dropped.
    """
    curves: list[Curve] = []
    notes: list[str] = []
    warnings: list[str] = []

    for index, found in enumerate(_sorted_files(group, kind)):
        try:
            _, table = read_typed(found.path)
        except DataFormatError as exc:
            warnings.append(f"{found.path.name}: {exc}")
            continue
        warnings.extend(f"{found.path.name}: {note}" for note in table.notes)

        if kind is DataKind.FGR:
            curves.extend(_fit_curves(table, profile, notes, warnings))
            continue

        label = found.path.stem
        if found.qmax is not None:
            label = f"{label}  (Q$_{{max}}$ = {found.qmax:g} " + to_mathtext("Å⁻¹") + ")"
        x, y = table.data[:, 0], table.data[:, 1]
        curves.append(Curve(label, x, y, Role.SERIES, index))

    if kind is DataKind.GR_LORCH and curves:
        notes.append("Applied Lorch correction —— Peaks are broadened, Compare separately with uncorrected data")
    return curves, notes, warnings


def _fit_curves(
    table,
    profile: StyleProfile,
    notes: list[str],
    warnings: list[str],
) -> list[Curve]:
    """Observed / calculated / difference from a PDFgui ``.fgr``.

    The difference is re-derived from the measured sign convention rather than
    assumed, and re-offset by the style profile so the gap looks the same
    whatever the data's magnitude.
    """
    r = table.column(table.columns[0])
    calc = table.column(table.columns[1])
    obs = table.column(table.columns[2])

    convention, stored_offset = fgr_difference_convention(table)
    if convention is DifferenceConvention.UNKNOWN:
        warnings.append(
            "The .fgr difference column is not a simple residual, using Gobs − Gcalc recalculated and annotated"
        )
        residual = obs - calc
    else:
        residual = obs - calc
        notes.append(
            f"Difference convention in file {convention} (Original offset {stored_offset:+.4g}), "
            "Preview uses Gobs − Gcalc consistent rendering"
        )

    offset = profile.difference_offset(
        observed_min=float(np.min(obs)),
        difference_max=float(np.max(residual)),
    )
    return [
        Curve("Observed", r, obs, Role.OBSERVED),
        Curve("Calculated", r, calc, Role.CALCULATED),
        Curve("Difference", r, residual + offset, Role.DIFFERENCE),
    ]


def auto_x_limits(kind: DataKind, curves: list[Curve]) -> tuple[float, float] | None:
    """Trim a real-space axis to where there is actually signal.

    Returns ``None`` for axes that should keep their full range (Q, energy,
    2θ), and for data whose signal never falls away.  The GUI always lets the
    user override this — the trim is a starting view, not a claim about the
    data.
    """
    if spec_for(kind).x_axis != "r" or not curves:
        return None

    last_significant = 0.0
    lowest = None
    for curve in curves:
        if curve.role is Role.DIFFERENCE:   # offset, so its |y| is meaningless here
            continue
        if curve.y.size == 0:
            continue
        peak = float(np.max(np.abs(curve.y)))
        if peak <= 0:
            continue
        significant = np.nonzero(np.abs(curve.y) > SIGNAL_FLOOR_FRACTION * peak)[0]
        if significant.size:
            last_significant = max(last_significant, float(curve.x[significant[-1]]))
        lowest = float(curve.x[0]) if lowest is None else min(lowest, float(curve.x[0]))

    if lowest is None or last_significant <= lowest:
        return None
    span = last_significant - lowest
    return lowest, last_significant + 0.02 * span


def _within(value: float, limits: tuple[float, float] | None) -> bool:
    """Only annotate the resolution limit when it is actually on the plot."""
    if limits is None:
        return True
    return limits[0] <= value <= limits[1]


def _marker_every(count: int) -> int | None:
    """Thin dense marker series so the line underneath stays visible."""
    if count <= MAX_MARKERS:
        return None
    return max(1, count // MAX_MARKERS)


def build_figure(
    kind: DataKind,
    curves: list[Curve],
    *,
    profile: StyleProfile = PUBLICATION,
    title: str = "",
    qmax: float | None = None,
    figsize: tuple[float, float] = (7.0, 5.0),
    x_limits: tuple[float, float] | None = None,
    auto_trim: bool = True,
) -> Figure:
    """Draw curves onto a figure using the profile, and nothing else.

    Args:
        x_limits: Explicit x range.  Wins over ``auto_trim``.
        auto_trim: Apply :func:`auto_x_limits` when no explicit range is given.
    """
    configure_cjk_fonts()   # idempotent; Unicode sample ids must not become boxes
    figure = Figure(figsize=figsize, dpi=100, layout="constrained")
    axes = figure.add_subplot(111)

    reference = profile.reference_line(kind)
    if reference is not None:
        style = profile.line_for(Role.REFERENCE)
        axes.axhline(reference, **style.matplotlib_kwargs(), zorder=0)

    for curve in curves:
        style = profile.line_for(curve.role, curve.index)
        kwargs = style.matplotlib_kwargs()
        if style.symbol:
            every = _marker_every(int(curve.x.size))
            if every is not None:
                kwargs["markevery"] = every
        axes.plot(curve.x, curve.y, label=curve.label, **kwargs)

    # The resolution limit that stops termination ripple being read as structure.
    limits = x_limits or (auto_x_limits(kind, curves) if auto_trim else None)
    if limits is not None:
        axes.set_xlim(*limits)
    if spec_for(kind).x_reversed:           # ppm, binding energy, wavenumber
        axes.invert_xaxis()

    if qmax and spec_for(kind).x_axis == "r" and _within(
        pdf_real_space_resolution(qmax), limits
    ):
        limit = pdf_real_space_resolution(qmax)
        axes.axvline(
            limit,
            color=profile.reference_color,
            linewidth=profile.reference_width,
            linestyle=":",
            zorder=0,
        )
        axes.annotate(
            f"Δr = π/Q$_{{max}}$ = {limit:.3f} Å",
            xy=(limit, 1.0),
            xycoords=("data", "axes fraction"),
            xytext=(4, -12),
            textcoords="offset points",
            fontsize=profile.legend_pt - 1,
            color=profile.reference_color,
        )

    x_label, y_label = profile.axis_labels(kind)
    # mathtext, so the exponent does not depend on the CJK font having U+207B.
    axes.set_xlabel(to_mathtext(x_label), fontsize=profile.axis_title_pt)
    axes.set_ylabel(to_mathtext(y_label), fontsize=profile.axis_title_pt)
    axes.tick_params(labelsize=profile.axis_tick_pt)
    for spine in axes.spines.values():          # four-sided box, no grid
        spine.set_visible(True)
    axes.grid(False)
    if title:
        axes.set_title(title, fontsize=profile.axis_title_pt + 1)
    if curves:
        axes.legend(fontsize=profile.legend_pt, frameon=False)
    return figure


def preview_for_kind(
    group: SampleGroup,
    kind: DataKind,
    *,
    profile: StyleProfile = PUBLICATION,
    figsize: tuple[float, float] = (7.0, 5.0),
    x_limits: tuple[float, float] | None = None,
    auto_trim: bool = True,
) -> PreviewResult:
    """Read, draw and report — the one call the GUI needs."""
    curves, notes, warnings = curves_for_kind(group, kind, profile=profile)
    qmax_values = [found.qmax for found in group.files_of(kind) if found.qmax]
    figure = build_figure(
        kind,
        curves,
        profile=profile,
        title=f"{group.sample_id} — {kind}",
        qmax=max(qmax_values) if qmax_values else None,
        figsize=figsize,
        x_limits=x_limits,
        auto_trim=auto_trim,
    )
    trimmed = x_limits or (auto_x_limits(kind, curves) if auto_trim else None)
    if trimmed is not None and x_limits is None:
        notes.append(
            f"x axis automatically cropped to {trimmed[0]:.3g}–{trimmed[1]:.3g} Å (signal decay), "
            "Switch to the full range in the interface"
        )
    if not curves and not warnings:
        warnings.append("No curves of this type")
    return PreviewResult(
        figure=figure,
        kind=kind,
        curve_count=len(curves),
        notes=notes,
        warnings=warnings,
    )


def save_png(figure: Figure, path: Path | str, *, profile: StyleProfile = PUBLICATION) -> Path:
    """Write a figure at the profile's export resolution."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=profile.dpi, facecolor="white")
    return path
