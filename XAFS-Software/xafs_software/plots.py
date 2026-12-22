"""Quick-look figure generation for XAFS overview, XANES, and wavelet data.

All figures are rendered with matplotlib in non-interactive ``Agg`` mode so
that they can be produced headlessly on servers and in CI environments.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import math

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.ticker import AutoMinorLocator
import pandas as pd

from . import fitting, style
from .models import SampleResult
from .readers import numeric_xy_series, read_artemis_metadata, read_fitting_table, read_table
from .utils import find_column, safe_filename
from .xas_edges import apply_xanes_xlim, get_xanes_entry


PLOT_ROLES = (
    ("xanes", "XANES"),
    ("k_space", "k-space"),
    ("r_magnitude", "R-space"),
)

ROLE_COLUMNS: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "xanes": (("energy",), (), style.ENERGY_LABEL[style.MATHTEXT]),
    "k_space": (("k",), ("energy",), style.k_axis_label()),
    "r_magnitude": (("r",), (), style.r_axis_label()),
}

WT_X_LABEL = style.k_axis_label()
WT_Y_LABEL = style.r_axis_label()
WT_CMAP = "magma"


@dataclass(frozen=True)
class WaveletPlotSettings:
    k_range: tuple[float, float]
    r_range: tuple[float, float]
    cmap: str


def _overview_panels(
    result: SampleResult, plot_config: dict[str, Any]
) -> list[tuple[str, str, Path, int | None]]:
    """Panels for the overview figure: one per role and k weight.

    A sample exported at both k2 and k3 (``marked.chik2`` next to
    ``marked.chik3``) gets a k-space panel for each weight instead of
    silently showing only the highest; the same applies to marked
    R-space exports.  Single-weight samples keep the plain titles.
    """
    panels: list[tuple[str, str, Path, int | None]] = []
    for role, title in PLOT_ROLES:
        paths = [Path(path) for path in result.sample.files.get(role, [])]
        if not paths:
            continue
        if role == "xanes":
            panels.append((role, title, paths[0], None))
            continue
        by_weight: dict[int, Path] = {}
        for path in paths:
            by_weight.setdefault(style.k_weight(plot_config, path), path)
        weights = sorted(by_weight)
        for weight in weights:
            label = f"{title} (k{weight})" if len(weights) > 1 else title
            panels.append((role, label, by_weight[weight], weight))
    return panels


def write_overview_figure(result: SampleResult, output_dir: str | Path, plot_config: dict[str, Any]) -> Path | None:
    available = _overview_panels(result, plot_config)
    if not available:
        return None

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    width = float(plot_config.get("figure_width", 10))
    height = float(plot_config.get("figure_height", 7)) * max(1.0, len(available) / len(PLOT_ROLES))
    dpi = int(plot_config.get("dpi", 200))

    figure, axes = plt.subplots(len(available), 1, figsize=(width, height), squeeze=False)
    k_weights = {weight for role, _title, _path, weight in available if role == "k_space" and weight is not None}
    for axis, (role, title, path, panel_weight) in zip(axes[:, 0], available):
        x_columns, skip_y_columns, x_label = ROLE_COLUMNS.get(role, ((), (), "x"))
        series = numeric_xy_series(read_table(path), x_columns=x_columns, skip_y_columns=skip_y_columns)
        if not series:
            axis.text(0.5, 0.5, "No numeric data", ha="center", va="center")
        else:
            for index, (label, x, y) in enumerate(series):
                axis.plot(x, y, linewidth=1.2, color=style.color_for_index(index), label=label)
            if len(series) > 1:
                axis.legend(loc="best", fontsize=7, ncols=2)
            if role == "xanes":
                _apply_xanes_axis(result, axis, path, role, series)
        axis.set_title(title)
        axis.set_xlabel(x_label)
        # An unmarked .chir_mag carries no weight of its own; its transform
        # used the weight of the companion chi(k) export (k2 for the
        # in-situ series, k3 for the ex-situ one), so label it from there
        # instead of the configured default.  With both k2 and k3
        # companions the transform weight is ambiguous, so the configured
        # default (already in panel_weight) stands.
        weight = panel_weight
        if role in ("r_magnitude", "r_real") and style.explicit_k_weight(path) is None and len(k_weights) == 1:
            weight = next(iter(k_weights))
        _apply_ekr_axis(role, axis, plot_config, path, weight=weight)
        axis.grid(True, color="#dddddd", linewidth=0.6)

    figure.suptitle(result.sample.name)
    figure.tight_layout()
    out_path = out_dir / f"{_safe_name(result.sample.name)}_overview.png"
    figure.savefig(out_path, dpi=dpi)
    combined_path = out_dir / f"{_safe_name(result.sample.name)}_combined_EKR.png"
    figure.savefig(combined_path, dpi=dpi)
    plt.close(figure)
    result.artifacts.append(out_path)
    result.artifacts.append(combined_path)
    return out_path


def write_xanes_figures(result: SampleResult, output_dir: str | Path, plot_config: dict[str, Any]) -> list[Path]:
    paths = result.sample.files.get("xanes", [])
    if not paths:
        return []

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    width = float(plot_config.get("xanes_figure_width", plot_config.get("figure_width", 6)))
    height = float(plot_config.get("xanes_figure_height", 4))
    dpi = int(plot_config.get("dpi", 200))

    written: list[Path] = []
    for path in paths:
        frame = read_table(path)
        x_columns, skip_y_columns, x_label = ROLE_COLUMNS["xanes"]
        series = numeric_xy_series(frame, x_columns=x_columns, skip_y_columns=skip_y_columns)
        if not series:
            result.warnings.append(f"XANES figure skipped: no numeric data in {Path(path).name}")
            continue

        figure, axis = plt.subplots(figsize=(width, height))
        for index, (label, x, y) in enumerate(series):
            axis.plot(x, y, linewidth=1.2, color=style.color_for_index(index), label=label)
        if len(series) > 1:
            axis.legend(loc="best", fontsize=7, ncols=2)
        _apply_xanes_axis(result, axis, path, "xanes", series)
        entry = get_xanes_entry(result, path, "xanes")
        e0_label = f", E0 = {entry['e0']:.1f} eV" if entry else ""
        axis.set_title(f"{result.sample.name} XANES{e0_label}")
        axis.set_xlabel(x_label)
        axis.set_ylabel(style.XANES_Y_LABEL[style.MATHTEXT])
        axis.grid(True, color="#dddddd", linewidth=0.6)
        figure.tight_layout()

        edge_label = f"{entry['element']}_{entry['edge']}" if entry else _safe_name(Path(path).stem)
        out_path = out_dir / f"{_safe_name(result.sample.name)}_XANES_{edge_label}_{_safe_name(Path(path).stem)}.png"
        figure.savefig(out_path, dpi=dpi)
        plt.close(figure)
        written.append(out_path)

    result.artifacts.extend(written)
    return written


def write_wavelet_figures(result: SampleResult, output_dir: str | Path, plot_config: dict[str, Any]) -> list[Path]:
    path = result.sample.first("wavelet")
    if path is None:
        return []

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        frame = read_table(path)
        settings = _wavelet_plot_settings(plot_config)
        z_columns = _wt_z_columns(frame)
        if not z_columns:
            result.warnings.append(f"wavelet file has no Z columns: {path.name}")
            return []

        grids = {z_column: _wt_grid(frame, z_column, settings) for z_column in z_columns}
        finite_max = [
            float(np.nanmax(grid[2]))
            for grid in grids.values()
            if grid[2].size and np.isfinite(grid[2]).any()
        ]
        vmax = max(finite_max) if finite_max else 1.0
        if not np.isfinite(vmax) or vmax <= 0:
            vmax = 1.0

        written: list[Path] = []
        for z_column in z_columns:
            written.extend(
                _write_wt_single(result.sample.name, z_column, grids[z_column], out_dir, plot_config, settings, vmax)
            )
        written.extend(_write_wt_multipanel(result.sample.name, z_columns, grids, out_dir, plot_config, settings, vmax))
        written.extend(_write_wt_multipanel_independent(result.sample.name, z_columns, grids, out_dir, plot_config, settings))
        result.artifacts.extend(written)
        return written
    except Exception as exc:
        result.warnings.append(f"wavelet figures skipped: {exc}")
        return []


def write_fitting_figures(result: SampleResult, output_dir: str | Path, plot_config: dict[str, Any]) -> list[Path]:
    # One dataset per (sample, k weight): a sample exported at both k2 and
    # k3 gets both figure pairs, each with axes labelled for its own weight.
    datasets = fitting.group_fit_datasets(result.sample.files, plot_config)
    if not datasets:
        return []

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _warn_identical_data_across_weights(result, datasets)
    for dataset in datasets:
        for duplicate in dataset.duplicates:
            warning = (
                f"{dataset.label}: duplicate fit export {duplicate.name} ignored "
                "in favour of the file whose data/fit scales agree"
            )
            if warning not in result.warnings:
                result.warnings.append(warning)
    written: list[Path] = []
    for dataset in datasets:
        fit_k = dataset.path_for("fit_k")
        fit_rmag = dataset.path_for("fit_rmag")
        fit_rre = dataset.path_for("fit_rre")

        if fit_k is not None:
            path = _write_fit_kspace(result, dataset, fit_k, out_dir, plot_config)
            if path is not None:
                written.append(path)
        if fit_rmag is not None or fit_rre is not None:
            path = _write_fit_rspace(result, dataset, fit_rmag, fit_rre, out_dir, plot_config)
            if path is not None:
                written.append(path)

    result.artifacts.extend(written)
    return written


def _warn_identical_data_across_weights(
    result: SampleResult, datasets: list[fitting.FitDataset]
) -> None:
    """Flag Artemis exports whose data column was not reweighted.

    Sample0-3_8-9-k2.rmag carries a data column identical to the k3 export
    while its fit column is at k2 scale, so the k2 figure shows data and
    fit a factor of several apart.  That is in the source file, not the
    plotting; surface it instead of letting it look like a bad fit.
    """
    by_base: dict[str, list[fitting.FitDataset]] = {}
    for dataset in datasets:
        by_base.setdefault(dataset.base, []).append(dataset)
    for base, group in by_base.items():
        if len(group) < 2:
            continue
        for role, column_names in (
            ("fit_rmag", ("chir_mag", "chirmag")),
            ("fit_rre", ("chir_re", "chirre")),
        ):
            frames = []
            for dataset in group:
                path = dataset.path_for(role)
                if path is None:
                    continue
                try:
                    frame = read_fitting_table(path)
                except Exception:
                    continue
                y_col = find_column(frame, column_names)
                fit_col = find_column(frame, ("fit",))
                if y_col is None or fit_col is None:
                    continue
                frames.append(
                    (
                        dataset,
                        pd.to_numeric(frame[y_col], errors="coerce"),
                        pd.to_numeric(frame[fit_col], errors="coerce"),
                    )
                )
            for index, (first, first_data, first_fit) in enumerate(frames):
                for second, second_data, second_fit in frames[index + 1 :]:
                    if len(first_data) != len(second_data):
                        continue
                    if not np.allclose(first_data, second_data, equal_nan=True):
                        continue
                    if np.allclose(first_fit, second_fit, equal_nan=True):
                        continue
                    warning = (
                        f"{base}: {role} data column identical between "
                        f"k{first.weight} and k{second.weight} exports but fit "
                        "columns differ; the lower-weight data column was "
                        "probably not reweighted by Artemis, check the export"
                    )
                    if warning not in result.warnings:
                        result.warnings.append(warning)


def _wt_z_columns(frame: pd.DataFrame) -> list[str]:
    numeric = frame.apply(pd.to_numeric, errors="coerce")
    columns = [str(column) for column in frame.columns]
    if len(columns) < 3:
        return []
    return [column for column in columns[2:] if numeric[column].notna().sum() >= 2]




def _write_fit_kspace(
    result: SampleResult,
    dataset: fitting.FitDataset,
    path: Path,
    out_dir: Path,
    plot_config: dict[str, Any],
) -> Path | None:
    try:
        frame = read_fitting_table(path)
        x_col = find_column(frame, ("k",))
        y_col = find_column(frame, ("chi",))
        fit_col = find_column(frame, ("fit",))
        if x_col is None or y_col is None:
            # Artemis sometimes writes R-space columns into a .kN file
            # (Sample0-3_8-9.k2 holds R/chir_re); plotting those positionally
            # as k/chi(k) produces a convincing but wrong figure.
            result.warnings.append(
                f"fitting k-space skipped: {path.name} has "
                f"{'/'.join(str(column) for column in frame.columns[:2])} columns, "
                "not k/chi (R-space export under a k-space name?)"
            )
            return None
        if fit_col is None:
            result.warnings.append(f"fitting k-space skipped: no fit column in {path.name}")
            return None

        figure, axis = plt.subplots(figsize=_fit_figure_size(plot_config))
        _plot_fit_pair(axis, frame, x_col, y_col, fit_col, "Data", "Fit")
        _plot_fit_residual(axis, frame, x_col)
        k_start, k_end = style.k_range(plot_config)
        # x axis is k itself (A^-1) at every weight; the y axis carries the
        # weight: k^2 chi(k) in A^-2, k^3 chi(k) in A^-3.
        axis.set_xlim(k_start, k_end)
        axis.set_xticks(style.range_ticks(k_start, k_end, style.K_TICK_STEP))
        axis.set_xlabel(style.k_axis_label())
        axis.set_ylabel(style.kchi_label(dataset.weight))
        axis.set_title(_fit_title(dataset, path, "EXAFS fitting in k-space"))
        axis.legend(frameon=False, fontsize=8)
        axis.grid(True, alpha=0.22)
        figure.tight_layout()
        out_path = out_dir / f"{_safe_name(dataset.label)}_EXAFS_fit_kspace_K{k_start:g}to{k_end:g}.png"
        figure.savefig(out_path, dpi=int(plot_config.get("dpi", 600)), bbox_inches="tight")
        plt.close(figure)
        return out_path
    except Exception as exc:
        result.warnings.append(f"fitting k-space skipped for {path.name}: {exc}")
        return None


def _write_fit_rspace(
    result: SampleResult,
    dataset: fitting.FitDataset,
    fit_rmag: Path | None,
    fit_rre: Path | None,
    out_dir: Path,
    plot_config: dict[str, Any],
) -> Path | None:
    try:
        figure, axis = plt.subplots(figsize=_fit_figure_size(plot_config))
        plotted = False
        title_path = fit_rmag or fit_rre

        if fit_rmag is not None:
            frame = read_fitting_table(fit_rmag)
            plotted = _plot_fit_rspace_frame(axis, frame, "|chi(R)| Data", "|chi(R)| Fit") or plotted
            _plot_fit_residual(axis, frame, find_column(frame, ("R", "r")) or str(frame.columns[0]))
        if fit_rre is not None:
            frame = read_fitting_table(fit_rre)
            plotted = _plot_fit_rspace_frame(axis, frame, "Re[chi(R)] Data", "Re[chi(R)] Fit") or plotted

        if not plotted:
            plt.close(figure)
            result.warnings.append(f"fitting R-space skipped: no fit data for {dataset.label}")
            return None

        r_start, r_end = style.r_range(plot_config)
        axis.set_xlim(r_start, r_end)
        axis.set_xticks(style.range_ticks(r_start, r_end, style.R_TICK_STEP))
        axis.set_xlabel(style.r_axis_label())
        # FT magnitude units follow the transform weight: A^-3 for k2, A^-4 for k3.
        axis.set_ylabel(style.chir_transform_label(dataset.weight))
        axis.set_title(_fit_title(dataset, title_path, "EXAFS fitting in R-space"))
        axis.legend(frameon=False, fontsize=8, ncol=2)
        axis.grid(True, alpha=0.22)
        figure.tight_layout()
        out_path = out_dir / f"{_safe_name(dataset.label)}_EXAFS_fit_Rspace_R{r_start:g}to{r_end:g}.png"
        figure.savefig(out_path, dpi=int(plot_config.get("dpi", 600)), bbox_inches="tight")
        plt.close(figure)
        return out_path
    except Exception as exc:
        if fit_rmag is not None or fit_rre is not None:
            names = ", ".join(path.name for path in (fit_rmag, fit_rre) if path is not None)
            result.warnings.append(f"fitting R-space skipped for {names}: {exc}")
        return None


def _plot_fit_rspace_frame(axis: plt.Axes, frame: pd.DataFrame, data_label: str, fit_label: str) -> bool:
    x_col = find_column(frame, ("R", "r"))
    y_col = find_column(frame, ("chir_mag", "chirmag", "chir_re", "chirre"))
    if x_col is None or y_col is None:
        return False
    fit_col = find_column(frame, ("fit",))
    if fit_col is None:
        return False
    _plot_fit_pair(axis, frame, x_col, y_col, fit_col, data_label, fit_label)
    return True


def _plot_fit_pair(
    axis: plt.Axes,
    frame: pd.DataFrame,
    x_col: str,
    y_col: str,
    fit_col: str,
    data_label: str,
    fit_label: str,
) -> None:
    numeric = frame[[x_col, y_col, fit_col]].apply(pd.to_numeric, errors="coerce")
    valid_data = numeric[x_col].notna() & numeric[y_col].notna()
    valid_fit = numeric[x_col].notna() & numeric[fit_col].notna()
    axis.plot(
        numeric.loc[valid_data, x_col],
        numeric.loc[valid_data, y_col],
        linestyle="None",
        marker="o",
        markersize=4.0,
        markerfacecolor="none",
        markeredgecolor=style.DATA_COLOR,
        label=data_label,
    )
    axis.plot(
        numeric.loc[valid_fit, x_col],
        numeric.loc[valid_fit, fit_col],
        linestyle="-",
        linewidth=1.8,
        color=style.FIT_COLOR,
        label=fit_label,
    )


def _plot_fit_residual(axis: plt.Axes, frame: pd.DataFrame, x_col: str) -> None:
    residual_col = find_column(frame, ("residual",))
    if residual_col is None:
        return
    numeric = frame[[x_col, residual_col]].apply(pd.to_numeric, errors="coerce")
    valid = numeric[x_col].notna() & numeric[residual_col].notna()
    if valid.sum() < 2:
        return
    axis.plot(
        numeric.loc[valid, x_col],
        numeric.loc[valid, residual_col],
        linestyle="-",
        linewidth=1.0,
        color=style.RESIDUAL_COLOR,
        alpha=0.75,
        label="Residual",
    )


def _fit_figure_size(plot_config: dict[str, Any]) -> tuple[float, float]:
    return float(plot_config.get("fit_figure_width", 7.2)), float(plot_config.get("fit_figure_height", 4.8))


def _fit_title(dataset: fitting.FitDataset, path: Path | None, suffix: str) -> str:
    data_name = dataset.base
    if path is not None:
        metadata = read_artemis_metadata(path)
        data_name = metadata.get("Artemis.data_name", dataset.base)
    return f"{data_name} (k{dataset.weight}) {suffix}"


def _wt_grid(
    frame: pd.DataFrame,
    z_column: str,
    settings: WaveletPlotSettings,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    x_column = frame.columns[0]
    y_column = frame.columns[1]
    table = frame[[x_column, y_column, z_column]].copy()
    table.columns = ["x", "y", "z"]
    table = table.apply(pd.to_numeric, errors="coerce").dropna()

    kmin, kmax = settings.k_range
    rmin, rmax = settings.r_range
    clipped = table[(table["x"] >= kmin) & (table["x"] <= kmax) & (table["y"] >= rmin) & (table["y"] <= rmax)]
    if not clipped.empty:
        table = clipped

    pivot = table.pivot_table(index="y", columns="x", values="z", aggfunc="mean").sort_index().sort_index(axis=1)
    if pivot.shape[0] < 2 or pivot.shape[1] < 2:
        raise ValueError(f"WT column needs at least a 2x2 x/y grid: {z_column}")
    return pivot.columns.to_numpy(float), pivot.index.to_numpy(float), pivot.to_numpy(float)


def _write_wt_single(
    sample_name: str,
    z_column: str,
    grid: tuple[np.ndarray, np.ndarray, np.ndarray],
    out_dir: Path,
    plot_config: dict[str, Any],
    settings: WaveletPlotSettings,
    vmax: float,
) -> list[Path]:
    width = float(plot_config.get("wt_figure_width", 3.55))
    height = float(plot_config.get("wt_figure_height", 2.65))
    dpi = int(plot_config.get("wt_dpi", plot_config.get("dpi", 600)))
    figure, axis = plt.subplots(figsize=(width, height), dpi=dpi)
    contour = _plot_wt_contour(axis, grid, vmax, settings)
    axis.set_title(f"{sample_name} WT - {_display_label(z_column)}", fontsize=9, pad=4)
    _style_wt_axis(axis, settings)
    colorbar = figure.colorbar(contour, ax=axis, fraction=0.046, pad=0.03)
    colorbar.ax.tick_params(labelsize=7, length=2.5, width=0.7)
    colorbar.outline.set_linewidth(0.6)
    figure.tight_layout(pad=0.6)
    return _save_figure(figure, out_dir, f"{_safe_name(sample_name)}_WT_{_safe_name(z_column)}_nature_style", dpi)


def _write_wt_multipanel(
    sample_name: str,
    z_columns: list[str],
    grids: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    out_dir: Path,
    plot_config: dict[str, Any],
    settings: WaveletPlotSettings,
    vmax: float,
) -> list[Path]:
    dpi = int(plot_config.get("wt_dpi", plot_config.get("dpi", 600)))
    ncols = min(3, len(z_columns))
    nrows = int(math.ceil(len(z_columns) / ncols))
    width = max(3.2 * ncols, 3.4)
    height = max(2.55 * nrows, 2.6)
    figure, axes = plt.subplots(nrows, ncols, figsize=(width, height), dpi=dpi, squeeze=False)
    last_contour = None
    for index, z_column in enumerate(z_columns):
        axis = axes[index // ncols][index % ncols]
        last_contour = _plot_wt_contour(axis, grids[z_column], vmax, settings)
        axis.set_title(_display_label(z_column), fontsize=8, pad=3)
        _style_wt_axis(axis, settings)
    for index in range(len(z_columns), nrows * ncols):
        axes[index // ncols][index % ncols].axis("off")
    if last_contour is not None:
        colorbar = figure.colorbar(last_contour, ax=axes.ravel().tolist(), fraction=0.025, pad=0.015)
        colorbar.ax.tick_params(labelsize=7, length=2.5, width=0.7)
        colorbar.outline.set_linewidth(0.6)
    figure.suptitle(f"{sample_name} wavelet transform comparison", fontsize=10, y=0.995)
    figure.subplots_adjust(left=0.075, right=0.90, bottom=0.08, top=0.91, wspace=0.32, hspace=0.42)
    return _save_figure(figure, out_dir, f"{_safe_name(sample_name)}_WT_ALL_nature_style", dpi)


def _write_wt_multipanel_independent(
    sample_name: str,
    z_columns: list[str],
    grids: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
    out_dir: Path,
    plot_config: dict[str, Any],
    settings: WaveletPlotSettings,
) -> list[Path]:
    dpi = int(plot_config.get("wt_dpi", plot_config.get("dpi", 600)))
    ncols = min(3, len(z_columns))
    nrows = int(math.ceil(len(z_columns) / ncols))
    width = max(3.2 * ncols, 3.4)
    height = max(2.55 * nrows, 2.6)
    figure, axes = plt.subplots(nrows, ncols, figsize=(width, height), dpi=dpi, squeeze=False)
    for index, z_column in enumerate(z_columns):
        axis = axes[index // ncols][index % ncols]
        grid = grids[z_column]
        local_vmax = _grid_vmax(grid)
        contour = _plot_wt_contour(axis, grid, local_vmax, settings)
        axis.set_title(_display_label(z_column), fontsize=8, pad=3)
        _style_wt_axis(axis, settings)
        colorbar = figure.colorbar(contour, ax=axis, fraction=0.046, pad=0.02)
        colorbar.ax.tick_params(labelsize=6, length=2.0, width=0.6)
        colorbar.outline.set_linewidth(0.5)
    for index in range(len(z_columns), nrows * ncols):
        axes[index // ncols][index % ncols].axis("off")
    figure.suptitle(f"{sample_name} wavelet transform independent scales", fontsize=10, y=0.995)
    figure.subplots_adjust(left=0.075, right=0.92, bottom=0.08, top=0.91, wspace=0.42, hspace=0.45)
    return _save_figure(figure, out_dir, f"{_safe_name(sample_name)}_WT_ALL_independent_scale", dpi)


def _plot_wt_contour(
    axis: plt.Axes,
    grid: tuple[np.ndarray, np.ndarray, np.ndarray],
    vmax: float,
    settings: WaveletPlotSettings,
) -> Any:
    x, y, z = grid
    levels = np.linspace(0, vmax, 30)
    return axis.contourf(x, y, z, levels=levels, cmap=settings.cmap, vmin=0, vmax=vmax, antialiased=True)


def _grid_vmax(grid: tuple[np.ndarray, np.ndarray, np.ndarray]) -> float:
    z = grid[2]
    if z.size and np.isfinite(z).any():
        value = float(np.nanmax(z))
        if np.isfinite(value) and value > 0:
            return value
    return 1.0


def _style_wt_axis(axis: plt.Axes, settings: WaveletPlotSettings) -> None:
    kmin, kmax = settings.k_range
    rmin, rmax = settings.r_range
    axis.set_xlim(kmin, kmax)
    axis.set_ylim(rmin, rmax)
    axis.set_xticks(_range_ticks(kmin, kmax, style.K_TICK_STEP))
    axis.set_yticks(_range_ticks(rmin, rmax, style.R_TICK_STEP))
    axis.set_xlabel(WT_X_LABEL)
    axis.set_ylabel(WT_Y_LABEL)
    axis.grid(False)
    axis.xaxis.set_minor_locator(AutoMinorLocator())
    axis.yaxis.set_minor_locator(AutoMinorLocator())
    axis.spines["top"].set_visible(False)
    axis.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        axis.spines[side].set_linewidth(0.9)
    axis.tick_params(direction="out", length=3.2, width=0.8, labelsize=8, pad=2)


def _wavelet_plot_settings(plot_config: dict[str, Any]) -> WaveletPlotSettings:
    return WaveletPlotSettings(
        k_range=style.wt_k_range(plot_config),
        r_range=style.wt_r_range(plot_config),
        cmap=_plot_cmap(plot_config.get("wt_cmap", WT_CMAP)),
    )


def _plot_range(
    plot_config: dict[str, Any],
    range_key: str,
    legacy_min_key: str,
    legacy_max_key: str,
    default: tuple[float, float],
) -> tuple[float, float]:
    return style.value_range(plot_config, range_key, legacy_min_key, legacy_max_key, default)


def _valid_range(start: Any, end: Any) -> tuple[float, float] | None:
    return style.valid_range(start, end)


def _plot_cmap(value: Any) -> str:
    cmap = str(value or WT_CMAP).strip()
    return cmap if cmap in plt.colormaps() else WT_CMAP


def _range_ticks(start: float, end: float, step: float) -> np.ndarray:
    return np.asarray(style.range_ticks(start, end, step), dtype=float)


def _save_figure(figure: plt.Figure, out_dir: Path, stem: str, dpi: int) -> list[Path]:
    paths = [out_dir / f"{stem}.png", out_dir / f"{stem}.pdf", out_dir / f"{stem}.svg"]
    figure.savefig(paths[0], dpi=dpi, bbox_inches="tight")
    figure.savefig(paths[1], bbox_inches="tight")
    figure.savefig(paths[2], bbox_inches="tight")
    plt.close(figure)
    return paths


def _apply_ekr_axis(
    role: str,
    axis: plt.Axes,
    plot_config: dict[str, Any] | None = None,
    path: str | Path | None = None,
    weight: int | None = None,
) -> None:
    """Apply the configured axis range and the k-weight-aware y label."""
    if weight is None:
        weight = style.k_weight(plot_config, path)
    if role == "k_space":
        start, end = style.k_range(plot_config)
        axis.set_xlim(start, end)
        axis.set_xticks(style.range_ticks(start, end, style.K_TICK_STEP))
        axis.set_ylabel(style.kchi_label(weight))
    elif role == "r_magnitude":
        start, end = style.r_range(plot_config)
        axis.set_xlim(start, end)
        axis.set_xticks(style.range_ticks(start, end, style.R_TICK_STEP))
        axis.set_ylabel(style.chir_magnitude_label(weight))
    elif role == "r_real":
        start, end = style.r_range(plot_config)
        axis.set_xlim(start, end)
        axis.set_xticks(style.range_ticks(start, end, style.R_TICK_STEP))
        axis.set_ylabel(style.chir_real_label(weight))
    elif role == "xanes":
        axis.set_ylabel(style.XANES_Y_LABEL[style.MATHTEXT])
    elif role == "derivative":
        axis.set_ylabel(style.DERIVATIVE_Y_LABEL[style.MATHTEXT])


def _apply_xanes_axis(
    result: SampleResult,
    axis: plt.Axes,
    path: str | Path,
    role: str,
    series: list[tuple[str, pd.Series, pd.Series]],
) -> None:
    entry = get_xanes_entry(result, path, role)
    if entry is None:
        return
    if "xanes_window_ev" in entry:
        axis.set_xlim(entry["xanes_window_ev"][0], entry["xanes_window_ev"][1])
        _autoscale_xanes_ylim(axis, series)
        return
    try:
        xlim = apply_xanes_xlim(axis, _energy_values(series), entry["element"], entry["edge"], e0=entry.get("e0"))
    except Exception as exc:
        result.warnings.append(f"XANES window skipped for {Path(path).name}: {exc}")
        return
    entry.update(xlim)
    _autoscale_xanes_ylim(axis, series)
    warning = xlim.get("warning")
    if warning and warning not in result.warnings:
        result.warnings.append(warning)


def _autoscale_xanes_ylim(
    axis: plt.Axes,
    series: list[tuple[str, pd.Series, pd.Series]],
) -> None:
    """Scale the y axis to the data inside the XANES x window only.

    A normalised mu(E) file spans the whole EXAFS range, and glitches far
    outside the window (values of 3-4 where the edge step is 1) otherwise
    stretch the axis and squash the edge into the bottom of the figure.
    """
    x_low, x_high = axis.get_xlim()
    y_min: float | None = None
    y_max: float | None = None
    for _label, x_values, y_values in series:
        x = pd.to_numeric(x_values, errors="coerce")
        y = pd.to_numeric(y_values, errors="coerce")
        visible = y[(x >= x_low) & (x <= x_high)].dropna()
        if visible.empty:
            continue
        lo, hi = float(visible.min()), float(visible.max())
        y_min = lo if y_min is None else min(y_min, lo)
        y_max = hi if y_max is None else max(y_max, hi)
    if y_min is None or y_max is None or y_max <= y_min:
        return
    pad = 0.08 * (y_max - y_min)
    axis.set_ylim(y_min - pad, y_max + pad)


def _energy_values(series: list[tuple[str, pd.Series, pd.Series]]) -> list[object]:
    return [value for _label, x, _y in series for value in x]


def _display_label(value: str) -> str:
    label = str(value).strip().replace("PJ_3", "PJ-3").replace("_", " ")
    return " ".join(label.split())


def _safe_name(value: str) -> str:
    return safe_filename(value)
