"""Wavelet-transform (WT-EXAFS) heatmaps: k on x, R on y, colour = |W(R,k)|.

Ported from XAFS-Software — the only place in the group's tools that actually
rendered ``wt_marked_*.txt`` before this.  The normal curve pipeline
(:mod:`xbench_plot.figures`, ``Curve``/``build_figure``) cannot draw this: a WT
export is a long-format ``(k, R, magnitude)`` grid, one magnitude column per
transformed spectrum — not an ``(x, y)`` series — so it gets its own reader and
figure builder instead of being forced through ``curves_for_kind``.

standard note: every spectrum column in the file is drawn at once, on one shared
colour scale, as a grid of panels — never just one column picked from a
dropdown.  That mirrors XAFS-Software's ``_write_wt_multipanel`` (the batch
pipeline's "all data" mode), not its interactive single-column preview, because
the interactive one is exactly the "not everything shown" gap this replaces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

from xbench_core.discovery import SampleGroup
from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.readers import read_table

__all__ = [
    "DEFAULT_CMAP",
    "DEFAULT_K_RANGE",
    "DEFAULT_R_RANGE",
    "WaveletSpectrum",
    "WaveletPreviewResult",
    "wavelet_spectra",
    "preview_wavelet",
]

#: XAFS-Software's own defaults (style.py: ``plots.wt_cmap``, ``wt_k_range``,
#: ``wt_r_range``) — kept identical so a figure looks the same either tool made it.
DEFAULT_CMAP = "magma"
DEFAULT_K_RANGE: tuple[float, float] = (0.0, 12.0)
DEFAULT_R_RANGE: tuple[float, float] = (0.0, 4.0)

_LEVELS = 30


@dataclass(frozen=True, slots=True)
class WaveletSpectrum:
    """One column's WT magnitude, pivoted from the long-format file into a grid."""

    label: str
    k: np.ndarray            # (n_k,)
    r: np.ndarray            # (n_r,)
    magnitude: np.ndarray    # (n_r, n_k)


@dataclass(slots=True)
class WaveletPreviewResult:
    """Same shape as :class:`xbench_plot.figures.PreviewResult` on purpose —
    the shell's ``show_result`` only reads ``figure``/``curve_count``/``notes``/
    ``warnings``, so both result types work with it unchanged."""

    figure: Figure
    curve_count: int
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _pivot(
    k: np.ndarray, r: np.ndarray, z: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Long-format ``(k, r, z)`` triplets → a regular k×R grid.

    Ports XAFS-Software's ``_wt_grid`` pivot without adding a pandas
    dependency: the file is a full rectangular meshgrid already (every k
    repeats for every r), so a plain index lookup reconstructs it exactly.
    """
    k_values = np.unique(k)
    r_values = np.unique(r)
    grid = np.full((r_values.size, k_values.size), np.nan)
    k_index = {value: index for index, value in enumerate(k_values)}
    r_index = {value: index for index, value in enumerate(r_values)}
    for kv, rv, zv in zip(k, r, z, strict=True):
        grid[r_index[rv], k_index[kv]] = zv
    return k_values, r_values, grid


def wavelet_spectra(path: Path | str) -> list[WaveletSpectrum]:
    """Read one ``wt_marked_*.txt`` file into one k×R grid per spectrum column.

    Column 0 is k, column 1 is R, columns 2.. are one magnitude column per
    transformed chi(k) spectrum (mirrors XAFS-Software's ``_wt_z_columns``).
    """
    path = Path(path)
    table = read_table(path, min_columns=3)
    k_all = table.column(0)
    r_all = table.column(1)

    spectra: list[WaveletSpectrum] = []
    for index in range(2, table.n_columns):
        z = table.column(index)
        if np.count_nonzero(np.isfinite(z)) < 4:
            continue  # not enough points to be a real WT column, not a header artefact
        label = table.columns[index] if table.named_columns else f"Step {index - 1} Group"
        k_values, r_values, grid = _pivot(k_all, r_all, z)
        if k_values.size < 2 or r_values.size < 2:
            continue
        spectra.append(WaveletSpectrum(label=label, k=k_values, r=r_values, magnitude=grid))

    if not spectra:
        raise DataFormatError(
            "No data columns in the wavelet file",
            path=path,
            expected="At least one finite magnitude column (Step 3 starting at column), and k/R at least 2 values",
        )
    return spectra


def preview_wavelet(
    group: SampleGroup,
    *,
    cmap: str = DEFAULT_CMAP,
    k_range: tuple[float, float] = DEFAULT_K_RANGE,
    r_range: tuple[float, float] = DEFAULT_R_RANGE,
) -> WaveletPreviewResult:
    """Every spectrum in every Wavelet transform file of this sample, one shared colour
    scale, as a grid of panels — the "Preview all data" behaviour."""
    files = group.files_of(DataKind.WAVELET)
    if not files:
        return WaveletPreviewResult(figure=_empty_figure("No wavelet files"), curve_count=0)

    warnings: list[str] = []
    panels: list[tuple[str, WaveletSpectrum]] = []
    for found in files:
        try:
            for spectrum in wavelet_spectra(found.path):
                panels.append((found.path.name, spectrum))
        except DataFormatError as exc:
            warnings.append(f"{found.path.name}: {exc}")

    if not panels:
        return WaveletPreviewResult(
            figure=_empty_figure("Could not read wavelet file"), curve_count=0, warnings=warnings
        )

    vmax = max(float(np.nanmax(spectrum.magnitude)) for _name, spectrum in panels)
    ncols = min(3, len(panels))
    nrows = ceil(len(panels) / ncols)
    figure = Figure(figsize=(4.2 * ncols, 3.6 * nrows), dpi=100, layout="constrained")
    axes = figure.subplots(nrows, ncols, squeeze=False)
    levels = np.linspace(0, vmax, _LEVELS) if vmax > 0 else np.linspace(0.0, 1.0, 2)

    mappable = None
    single = len(panels) == 1
    for index, (file_name, spectrum) in enumerate(panels):
        axis = axes[index // ncols][index % ncols]
        mappable = axis.contourf(
            spectrum.k, spectrum.r, spectrum.magnitude,
            levels=levels, cmap=cmap, vmin=0, vmax=vmax, antialiased=True,
        )
        axis.set_xlim(*k_range)
        axis.set_ylim(*r_range)
        axis.set_xlabel("k (Å⁻¹)")
        axis.set_ylabel("R (Å)")
        title = spectrum.label if single else f"{file_name} · {spectrum.label}"
        axis.set_title(title, fontsize=9)
        for spine in ("top", "right"):
            axis.spines[spine].set_visible(False)

    for index in range(len(panels), nrows * ncols):
        axes[index // ncols][index % ncols].axis("off")

    if mappable is not None:
        colorbar = figure.colorbar(mappable, ax=axes.ravel().tolist(), shrink=0.85, pad=0.02)
        colorbar.set_label("Magnitude |W(R,k)|")

    notes = [f"{len(panels)} wavelet datasets, Color scale 0–{vmax:.3g} shared"]
    return WaveletPreviewResult(
        figure=figure, curve_count=len(panels), notes=notes, warnings=warnings
    )


def _empty_figure(text: str) -> Figure:
    figure = Figure(figsize=(7, 5), dpi=100, layout="constrained")
    axes = figure.add_subplot(111)
    axes.text(
        0.5, 0.5, text, ha="center", va="center", transform=axes.transAxes, color="#667085"
    )
    axes.set_xticks([])
    axes.set_yticks([])
    for spine in axes.spines.values():
        spine.set_visible(False)
    return figure
