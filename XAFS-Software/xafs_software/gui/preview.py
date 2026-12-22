"""Matplotlib preview rendering: XANES/EXAFS/fitting/wavelet plots and zoom."""
from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from matplotlib.widgets import RectangleSelector

from xafs_software import fitting, style

from .theme import (
    APP_TITLE,
    BORDER,
    DEFAULT_CONFIG,
    ERROR,
    INK,
    INK_MUTED,
    PRIMARY,
    SURFACE,
)


class PreviewMixin:
    """Matplotlib preview rendering: XANES/EXAFS/fitting/wavelet plots and zoom."""

    def _current_plot_config(self) -> dict[str, Any]:
        return {
            "k_range": [self.cfg_k_min.get(), self.cfg_k_max.get()],
            "r_range": [self.cfg_r_min.get(), self.cfg_r_max.get()],
            "k_weight": self.cfg_k_weight.get(),
            "dpi": self.cfg_dpi.get(),
            "wt_cmap": self.cfg_wt_cmap.get(),
        }

    def _current_wavelet_settings(self) -> tuple[tuple[float, float], tuple[float, float], str]:
        config = self._current_plot_config()
        return (
            style.wt_k_range(config),
            style.wt_r_range(config),
            self._parse_cmap(config.get("wt_cmap")),
        )

    def _apply_config_axis(self, axis: Any, kind: str) -> None:
        """Set the x range and ticks from the configured k/R range."""
        config = self._current_plot_config()
        if kind == "k":
            start, end = style.k_range(config)
            step = style.K_TICK_STEP
        else:
            start, end = style.r_range(config)
            step = style.R_TICK_STEP
        axis.set_xlim(start, end)
        axis.set_xticks(style.range_ticks(start, end, step))

    def _parse_range(self, values: Any, default: tuple[float, float]) -> tuple[float, float]:
        if isinstance(values, (list, tuple)) and len(values) == 2:
            try:
                lower = float(values[0])
                upper = float(values[1])
            except (TypeError, ValueError):
                return default
            if lower < upper:
                return lower, upper
        return default

    def _parse_cmap(self, value: Any) -> str:
        cmap = str(value or "magma").strip()
        try:
            from matplotlib import colormaps

            return cmap if cmap in colormaps else "magma"
        except Exception:
            return cmap or "magma"

    def _format_range_label(self, values: tuple[float, float], unit: str) -> str:
        return f"{values[0]:g} - {values[1]:g} {unit}"

    def refresh_preview(self) -> None:
        selected = [
            name
            for name, variable in self.preview_sample_vars.items()
            if bool(variable.get()) and name in self.preview_sample_files
        ]
        mode = self.preview_mode_var.get()
        self._update_preview_chrome(mode, selected)
        if not selected:
            self._draw_empty_preview("Select one or more samples to preview.")
            self._set_params_text("No sample selected.")
            self._update_edge_metadata([], mode)
            self._refresh_fit_result_display([], mode)
            return

        role = {
            "XANES": "xanes",
            "1st derivative": "xanes",
            "k-space": "k_space",
            "R-space": "r_magnitude",
            "Wavelet": "wavelet",
            "LCF": "lcf",
        }.get(mode, "xanes")
        xanes_derivative_only = mode == "1st derivative" or (mode == "XANES" and bool(self.show_derivative_var.get()))
        if mode == "Fitting":
            x_label, y_label = self._fitting_axis_labels()
        else:
            x_label = {
                "xanes": "Energy (eV)",
                "k_space": r"Wavenumber (Å$^{-1}$)",
                "r_magnitude": r"R (Å)",
                "wavelet": r"k (Å$^{-1}$)",
                "lcf": "Energy (eV)",
            }.get(role, "x")
            weight = self._preview_k_weight(selected, role)
            y_label = {
                "xanes": style.XANES_Y_LABEL[style.MATHTEXT],
                "k_space": style.kchi_label(weight),
                "r_magnitude": style.chir_magnitude_label(weight),
                "wavelet": style.r_axis_label(),
                "lcf": style.XANES_Y_LABEL[style.MATHTEXT],
            }.get(role, "signal")
            if xanes_derivative_only:
                y_label = style.DERIVATIVE_Y_LABEL[style.MATHTEXT]

        figure = Figure(figsize=(7.6, 4.2), dpi=100)
        axis = figure.add_subplot(111)
        xanes_windows: list[tuple[float, float]] = []
        plotted = 0
        if mode == "Fitting":
            plotted = self._plot_selected_fitting_preview(axis)
        elif role == "wavelet":
            plotted = self._plot_selected_wavelet_preview(axis)
        else:
            for sample_name in selected:
                sample = self.preview_sample_files[sample_name]
                path = sample.first(role)
                if role == "xanes" and xanes_derivative_only:
                    derivative_path = sample.first("derivative")
                    plotted += self._plot_xanes_derivative_preview(axis, sample_name, sample, path)
                    window_path = derivative_path or path
                    if window_path is not None:
                        window_role = "derivative" if derivative_path is not None else "xanes"
                        window = self._preview_xanes_window(sample_name, sample, window_path, window_role)
                        if window is not None:
                            xanes_windows.append(window)
                    continue
                if path is not None:
                    plotted += self._plot_sample_preview(axis, sample_name, path, role, fitting=(mode == "Fitting"))
                    if role == "xanes":
                        window = self._preview_xanes_window(sample_name, sample, path, "xanes")
                        if window is not None:
                            xanes_windows.append(window)

        if plotted == 0:
            self._draw_empty_preview(f"No {mode} data found for selected samples.")
        else:
            if xanes_windows:
                x_min = min(window[0] for window in xanes_windows)
                x_max = max(window[1] for window in xanes_windows)
                axis.set_xlim(x_min, x_max)
                self._autoscale_y_to_window(
                    axis, x_min, x_max,
                    floor_zero=(role == "xanes" and not xanes_derivative_only),
                )
            elif mode != "Fitting" and role == "k_space":
                self._apply_config_axis(axis, "k")
            elif mode != "Fitting" and role == "r_magnitude":
                self._apply_config_axis(axis, "r")
                axis.set_ylim(bottom=0)
            if mode != "Fitting":
                axis.set_title(mode, fontsize=11, fontweight="bold", color=INK)
            axis.set_xlabel(x_label, fontsize=9)
            axis.set_ylabel(y_label, fontsize=9)
            axis.tick_params(labelsize=8, width=0.6, length=3)
            axis.grid(True, color="#e5e7eb", linewidth=0.6)
            for spine in axis.spines.values():
                spine.set_color("#7b8494")
                spine.set_linewidth(0.7)
            if role != "wavelet":
                self._draw_preview_legend(axis)
            figure.tight_layout(pad=1.1)
            self._show_figure(figure)

        self._update_params_panel(selected)
        self._update_edge_metadata(selected, mode)
        self._refresh_fit_result_display(selected, mode)

    def _plot_sample_preview(self, axis: Any, sample_name: str, path: Path, role: str, fitting: bool) -> int:
        try:
            from xafs_software.readers import numeric_xy_series, read_table

            if role == "wavelet":
                return self._plot_wavelet_preview(axis, sample_name, read_table(path))
            if role == "xanes":
                x_columns = ("energy",)
            elif role == "k_space":
                x_columns = ("k",)
            elif role == "lcf":
                x_columns = ("energy",)
            else:
                x_columns = ("r",)
            skip_y_columns = ("energy",) if role == "k_space" else ()
            series = numeric_xy_series(read_table(path), x_columns=x_columns, skip_y_columns=skip_y_columns)
        except Exception as exc:
            self._append_log(f"Preview skipped for {sample_name}: {exc}")
            return 0

        if not series:
            return 0
        count = 0
        for index, (label, x_data, y_data) in enumerate(series):
            if fitting and index == 1:
                linestyle = "--"
                linewidth = 1.2
                alpha = 0.85
                line_color = ERROR
            elif fitting and index > 1:
                linestyle = ":"
                linewidth = 0.9
                alpha = 0.55
                line_color = self._preview_line_color(index)
            else:
                linestyle = "-"
                linewidth = 1.25
                alpha = 0.90
                line_color = self._preview_line_color(index)
            axis.plot(
                x_data,
                y_data,
                linestyle=linestyle,
                linewidth=linewidth,
                alpha=alpha,
                color=line_color,
                label=f"{sample_name}: {label}",
            )
            count += 1
        return count

    def _autoscale_y_to_window(
        self, axis: Any, x_min: float, x_max: float, floor_zero: bool = False
    ) -> None:
        """Rescale the y-axis to the data visible inside the current x-window."""
        import numpy as np

        y_min: float | None = None
        y_max: float | None = None
        for line in axis.get_lines():
            x_data = np.asarray(line.get_xdata(), dtype=float)
            y_data = np.asarray(line.get_ydata(), dtype=float)
            mask = (x_data >= x_min) & (x_data <= x_max) & np.isfinite(y_data)
            if not mask.any():
                continue
            lo = float(y_data[mask].min())
            hi = float(y_data[mask].max())
            y_min = lo if y_min is None else min(y_min, lo)
            y_max = hi if y_max is None else max(y_max, hi)
        if y_min is None or y_max is None:
            return
        span = y_max - y_min
        margin = span * 0.05 if span > 0 else max(abs(y_max), 1.0) * 0.05
        bottom = 0.0 if floor_zero else y_min - margin
        axis.set_ylim(bottom, y_max + margin)

    def _preview_line_color(self, index: int) -> Any:
        return style.color_for_index(index)

    def _plot_xanes_derivative_preview(self, axis: Any, sample_name: str, sample: Any, xanes_path: Path | None) -> int:
        try:
            from xafs_software.readers import numeric_xy_series, read_table

            derivative_path = sample.first("derivative")
            if derivative_path is not None:
                series = numeric_xy_series(read_table(derivative_path), x_columns=("energy",), skip_y_columns=())
                return self._plot_derivative_series(axis, sample_name, series, recomputed=False)

            if xanes_path is None:
                return 0
            series = numeric_xy_series(read_table(xanes_path), x_columns=("energy",), skip_y_columns=())
            return self._plot_derivative_series(axis, sample_name, series, recomputed=True)
        except Exception as exc:
            self._append_log(f"Derivative preview skipped for {sample_name}: {exc}")
            return 0

    def _plot_derivative_series(
        self,
        axis: Any,
        sample_name: str,
        series: list[tuple[str, Any, Any]],
        recomputed: bool,
    ) -> int:
        import numpy as np

        count = 0
        for index, (label, x_data, y_data) in enumerate(series):
            x_values, y_values = self._clean_preview_xy(x_data, y_data)
            if x_values.size < 2:
                continue
            if recomputed:
                y_values = np.gradient(y_values, x_values)
                label_text = f"{sample_name}: d/dE {label}"
            else:
                label_text = f"{sample_name}: {label} dmu/dE"
            axis.plot(
                x_values,
                y_values,
                linestyle="--",
                linewidth=1.05,
                alpha=0.82,
                color=self._preview_line_color(index),
                label=label_text,
            )
            count += 1
        return count

    def _clean_preview_xy(self, x_data: Any, y_data: Any) -> tuple[Any, Any]:
        import numpy as np

        x_values = np.asarray(x_data, dtype=float)
        y_values = np.asarray(y_data, dtype=float)
        valid = np.isfinite(x_values) & np.isfinite(y_values)
        x_values = x_values[valid]
        y_values = y_values[valid]
        if x_values.size < 2:
            return x_values, y_values
        order = np.argsort(x_values)
        x_values = x_values[order]
        y_values = y_values[order]
        unique = np.concatenate(([True], np.diff(x_values) != 0))
        return x_values[unique], y_values[unique]

    def _preview_xanes_window(self, sample_name: str, sample: Any, path: Path, role: str) -> tuple[float, float] | None:
        try:
            from xafs_software.readers import read_table
            from xafs_software.utils import find_column
            from xafs_software.xas_edges import calculate_xanes_xlim, get_xanes_entry, resolve_xas_edge

            result = self.preview_results.get(sample_name)
            if result is not None:
                entry = get_xanes_entry(result, path, role)
                if entry is not None:
                    if "xanes_window_ev" in entry:
                        return float(entry["xanes_window_ev"][0]), float(entry["xanes_window_ev"][1])
                    frame = read_table(path)
                    energy_values = self._energy_values(frame, find_column)
                    if energy_values:
                        xlim = calculate_xanes_xlim(
                            energy_values,
                            entry["element"],
                            entry["edge"],
                            e0=entry.get("e0"),
                            emit_warning=False,
                        )
                        entry.update(xlim)
                        return float(xlim["xanes_window_ev"][0]), float(xlim["xanes_window_ev"][1])

            resolved = resolve_xas_edge(
                sample_name=sample_name,
                sample_root=sample.root,
                path=path,
                xas_config=self._preview_xas_config(),
            )
            if resolved is None:
                return None
            frame = read_table(path)
            energy_values = self._energy_values(frame, find_column)
            if not energy_values:
                return None
            xlim = calculate_xanes_xlim(
                energy_values,
                resolved["element"],
                resolved["edge"],
                emit_warning=False,
            )
            return float(xlim["xanes_window_ev"][0]), float(xlim["xanes_window_ev"][1])
        except Exception as exc:
            self._append_log(f"XANES window skipped for {Path(path).name}: {exc}")
            return None

    def _energy_values(self, frame: Any, find_column: Callable[[Any, tuple[str, ...]], Any]) -> list[float]:
        import pandas as pd

        energy_column = find_column(frame, ("energy",))
        numeric = frame.apply(pd.to_numeric, errors="coerce")
        if energy_column is None:
            columns = [column for column in numeric.columns if numeric[column].notna().sum() >= 2]
            if not columns:
                return []
            energy_column = columns[0]
        return [float(value) for value in numeric[energy_column].dropna().tolist()]

    def _preview_xas_config(self) -> dict[str, Any]:
        try:
            from xafs_software.config import load_config

            config = load_config(self.config_var.get().strip() or DEFAULT_CONFIG)
            return dict(config.get("xas", {}))
        except Exception:
            return {}

    def _draw_preview_legend(self, axis: Any) -> None:
        handles, labels = axis.get_legend_handles_labels()
        if handles:
            axis.legend(handles, labels, loc="best", fontsize=7, ncols=2, frameon=False)

    def _preview_k_weight(self, selected: list[str], role: str) -> int:
        """k weight of the previewed files themselves (k2 data stays k2).

        The configured weight is only the fallback for files that do not
        encode one; an unmarked R-space file takes the weight of its
        companion chi(k) export.
        """
        config = self._current_plot_config()
        for sample_name in selected:
            sample = self.preview_sample_files.get(sample_name)
            if sample is None:
                continue
            path = sample.first(role)
            if path is None:
                continue
            if style.explicit_k_weight(path) is not None:
                return style.k_weight(config, path)
            if role in ("r_magnitude", "r_real"):
                companion = sample.first("k_space")
                if companion is not None:
                    return style.k_weight(config, companion)
            return style.k_weight(config, path)
        return style.k_weight(config)

    def _fit_datasets(self, sample: Any) -> list[fitting.FitDataset]:
        return fitting.group_fit_datasets(sample.files, self._current_plot_config())

    def _fitting_preview_options(self, selected: list[str]) -> list[str]:
        self.fit_dataset_map.clear()
        options: list[str] = []
        for sample_name in selected:
            sample = self.preview_sample_files.get(sample_name)
            if sample is None:
                continue
            # One entry per (sample, k weight): Sample0-1-k2 and Sample0-1-k3 are
            # separate datasets, not one stem shadowing the other.
            for dataset in self._fit_datasets(sample):
                label = dataset.label if len(selected) == 1 else f"{sample_name}: {dataset.label}"
                self.fit_dataset_map[label] = (sample_name, dataset.label)
                options.append(label)
        if options and self.fit_dataset_var.get() not in self.fit_dataset_map:
            self.fit_dataset_var.set(options[0])
        if not options:
            self.fit_dataset_var.set("")
        return options

    def _fitting_role(self) -> str:
        return {
            "R Mag": "fit_rmag",
            "R Real": "fit_rre",
            "k-space": "fit_k",
        }.get(self.fit_view_var.get(), "fit_rmag")

    def _selected_fit_dataset(self) -> fitting.FitDataset | None:
        mapped = self.fit_dataset_map.get(self.fit_dataset_var.get())
        if mapped is None:
            return None
        sample_name, label = mapped
        sample = self.preview_sample_files.get(sample_name)
        if sample is None:
            return None
        for dataset in self._fit_datasets(sample):
            if dataset.label == label:
                return dataset
        return None

    def _fitting_axis_labels(self) -> tuple[str, str]:
        dataset = self._selected_fit_dataset()
        weight = dataset.weight if dataset is not None else style.k_weight(self._current_plot_config())
        if self._fitting_role() == "fit_k":
            return style.k_axis_label(), style.kchi_label(weight)
        if self._fitting_role() == "fit_rre":
            return style.r_axis_label(), style.chir_real_label(weight)
        return style.r_axis_label(), style.chir_magnitude_label(weight)

    def _plot_selected_fitting_preview(self, axis: Any) -> int:
        option = self.fit_dataset_var.get()
        mapped = self.fit_dataset_map.get(option)
        if mapped is None:
            return 0
        sample_name, stem = mapped
        sample = self.preview_sample_files.get(sample_name)
        if sample is None:
            return 0
        role = self._fitting_role()
        dataset = self._selected_fit_dataset()
        path = dataset.path_for(role) if dataset is not None else self._sample_fit_path(sample, role, stem)
        if path is None:
            return 0
        try:
            from xafs_software.readers import read_artemis_metadata, read_fitting_table
            from xafs_software.utils import find_column

            frame = read_fitting_table(path)
            if role == "fit_k":
                x_col = find_column(frame, ("k",)) or str(frame.columns[0])
                y_col = find_column(frame, ("chi",)) or str(frame.columns[1])
            elif role == "fit_rre":
                x_col = find_column(frame, ("R", "r")) or str(frame.columns[0])
                y_col = find_column(frame, ("chir_re", "chirre")) or str(frame.columns[1])
            else:
                x_col = find_column(frame, ("R", "r")) or str(frame.columns[0])
                y_col = find_column(frame, ("chir_mag", "chirmag")) or str(frame.columns[1])
            fit_col = find_column(frame, ("fit",))
            if fit_col is None:
                self._append_log(f"Fitting preview skipped for {path.name}: no fit column")
                return 0
            marker = "s" if role == "fit_rre" else "o"
            plotted = self._plot_fitting_pair(axis, frame, x_col, y_col, fit_col, marker=marker)
            if self.show_fit_residual_var.get():
                self._plot_fitting_residual(axis, frame, x_col)
            self._apply_config_axis(axis, "k" if role == "fit_k" else "r")
            metadata = read_artemis_metadata(path)
            data_name = metadata.get("Artemis.data_name", stem)
            weight = dataset.weight if dataset is not None else style.k_weight(self._current_plot_config(), path)
            axis.set_title(f"{data_name} (k{weight}) EXAFS fitting", fontsize=11, fontweight="bold", color=INK)
            return plotted
        except Exception as exc:
            self._append_log(f"Fitting preview skipped for {sample_name}: {exc}")
            return 0

    def _sample_fit_path(self, sample: Any, role: str, stem: str) -> Path | None:
        for dataset in self._fit_datasets(sample):
            if dataset.label == stem:
                return dataset.path_for(role)
        for path in sample.files.get(role, []):
            if path.stem == stem:
                return path
        return None

    def _plot_fitting_pair(
        self, axis: Any, frame: Any, x_col: str, y_col: str, fit_col: str, marker: str = "o"
    ) -> int:
        import pandas as pd

        numeric = frame[[x_col, y_col, fit_col]].apply(pd.to_numeric, errors="coerce")
        valid_data = numeric[x_col].notna() & numeric[y_col].notna()
        valid_fit = numeric[x_col].notna() & numeric[fit_col].notna()
        if valid_data.sum() < 2 or valid_fit.sum() < 2:
            return 0
        axis.plot(
            numeric.loc[valid_data, x_col],
            numeric.loc[valid_data, y_col],
            linestyle="None",
            marker=marker,
            markersize=4.5,
            markerfacecolor="none",
            markeredgecolor=style.DATA_COLOR,
            alpha=0.9,
            label="Data",
        )
        axis.plot(
            numeric.loc[valid_fit, x_col],
            numeric.loc[valid_fit, fit_col],
            linestyle="-",
            linewidth=1.8,
            color=style.FIT_COLOR,
            alpha=0.95,
            label="Fit",
        )
        return 2

    def _plot_fitting_residual(self, axis: Any, frame: Any, x_col: str) -> None:
        import pandas as pd

        from xafs_software.utils import find_column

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
            alpha=0.72,
            label="Residual",
        )

    def _plot_selected_wavelet_preview(self, axis: Any) -> int:
        option = self.wavelet_column_var.get()
        mapped = self.wavelet_option_map.get(option)
        if mapped is None:
            return 0
        sample_name, z_column = mapped
        sample = self.preview_sample_files.get(sample_name)
        if sample is None:
            return 0
        path = sample.first("wavelet")
        if path is None:
            return 0
        try:
            from xafs_software.readers import read_table

            return self._plot_wavelet_preview(axis, sample_name, read_table(path), z_column)
        except Exception as exc:
            self._append_log(f"Wavelet preview skipped for {sample_name}: {exc}")
            return 0

    def _plot_wavelet_preview(self, axis: Any, sample_name: str, frame: Any, z_column: str | None = None) -> int:
        try:
            import numpy as np
            import pandas as pd

            x_col, y_col, z_columns = self._wavelet_columns(frame)
            if x_col is None or y_col is None or not z_columns:
                return 0
            z_col = z_column if z_column in z_columns else z_columns[0]
            plot_df = frame[[x_col, y_col, z_col]].copy()
            plot_df.columns = ["x", "y", "z"]
            plot_df = plot_df.apply(lambda series: pd.to_numeric(series, errors="coerce"), axis=0).dropna()
            if plot_df.empty:
                return 0
            k_range, r_range, cmap = self._current_wavelet_settings()
            clipped = plot_df[
                (plot_df["x"] >= k_range[0])
                & (plot_df["x"] <= k_range[1])
                & (plot_df["y"] >= r_range[0])
                & (plot_df["y"] <= r_range[1])
            ]
            if not clipped.empty:
                plot_df = clipped
            pivot = plot_df.pivot_table(index="y", columns="x", values="z", aggfunc="mean").sort_index().sort_index(axis=1)
            if pivot.shape[0] < 2 or pivot.shape[1] < 2:
                return 0
            finite = pivot.to_numpy(float)
            finite = finite[np.isfinite(finite)]
            vmax = float(np.nanmax(finite)) if finite.size else 1.0
            if not np.isfinite(vmax) or vmax <= 0:
                vmax = 1.0
            contour = axis.contourf(
                pivot.columns.to_numpy(float),
                pivot.index.to_numpy(float),
                pivot.to_numpy(float),
                levels=60,
                cmap=cmap,
                vmin=0,
                vmax=vmax,
            )
            if finite.size:
                levels = np.linspace(float(np.nanpercentile(finite, 60)), float(np.nanpercentile(finite, 95)), 4)
                if np.all(np.diff(levels) > 0):
                    axis.contour(
                        pivot.columns.to_numpy(float),
                        pivot.index.to_numpy(float),
                        pivot.to_numpy(float),
                        levels=levels,
                        colors="white",
                        linewidths=0.35,
                        alpha=0.8,
                    )
            axis.figure.colorbar(contour, ax=axis, fraction=0.046, pad=0.03)
            axis.set_xlim(k_range[0], k_range[1])
            axis.set_ylim(r_range[0], r_range[1])
            axis.text(0.02, 0.96, f"{sample_name}: {z_col}", transform=axis.transAxes, va="top", ha="left", fontsize=8, color="#ffffff")
            return 1
        except Exception as exc:
            self._append_log(f"Wavelet preview skipped for {sample_name}: {exc}")
            return 0

    def _wavelet_preview_options(self, selected: list[str]) -> list[str]:
        self.wavelet_option_map.clear()
        options: list[str] = []
        for sample_name in selected:
            sample = self.preview_sample_files.get(sample_name)
            if sample is None:
                continue
            path = sample.first("wavelet")
            if path is None:
                continue
            try:
                from xafs_software.readers import read_table

                frame = read_table(path)
                _x_col, _y_col, z_columns = self._wavelet_columns(frame)
            except Exception as exc:
                self._append_log(f"Wavelet columns skipped for {sample_name}: {exc}")
                continue
            for z_column in z_columns:
                label = f"{sample_name}: {z_column}"
                self.wavelet_option_map[label] = (sample_name, z_column)
                options.append(label)
        if options and self.wavelet_column_var.get() not in self.wavelet_option_map:
            self.wavelet_column_var.set(options[0])
        if not options:
            self.wavelet_column_var.set("")
        return options

    def _wavelet_columns(self, frame: Any) -> tuple[Any | None, Any | None, list[str]]:
        import pandas as pd

        numeric = frame.apply(lambda column: column, axis=0)
        columns = list(numeric.columns)
        if len(columns) < 3:
            return None, None, []
        x_col = self._find_column_by_name(columns, ("x", "k")) or columns[0]
        y_col = self._find_column_by_name(columns, ("y", "r")) or columns[1]
        numeric_frame = frame.apply(lambda column: pd.to_numeric(column, errors="coerce"), axis=0)
        z_columns = [
            str(column)
            for column in columns
            if column not in {x_col, y_col} and numeric_frame[column].notna().sum() >= 2
        ]
        return x_col, y_col, z_columns

    def _find_column_by_name(self, columns: list[Any], names: tuple[str, ...]) -> Any | None:
        wanted = {name.lower().replace("_", "").replace("-", "").replace(" ", "") for name in names}
        for column in columns:
            normalized = str(column).strip().lower().replace("_", "").replace("-", "").replace(" ", "")
            if normalized in wanted:
                return column
        return None

    def _draw_empty_preview(self, message: str) -> None:
        figure = Figure(figsize=(7.6, 4.2), dpi=100)
        axis = figure.add_subplot(111)
        axis.set_facecolor("#fbfcfe")
        axis.text(0.5, 0.5, message, ha="center", va="center", fontsize=11, color=INK_MUTED)
        axis.set_xticks([])
        axis.set_yticks([])
        for spine in axis.spines.values():
            spine.set_color(BORDER)
        figure.tight_layout(pad=1.1)
        self._show_figure(figure)

    def _show_figure(self, figure: Figure) -> None:
        self._current_figure = figure  # keep reference for Export
        if self.preview_canvas is not None:
            self.preview_canvas.get_tk_widget().destroy()
        self.preview_canvas = FigureCanvasTkAgg(figure, master=self.preview_chart_host)
        self.preview_canvas.draw()
        self._preview_zoom_selectors = self._attach_rectangle_zoom(self.preview_canvas, figure)
        widget = self.preview_canvas.get_tk_widget()
        widget.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

    def _attach_rectangle_zoom(self, canvas: FigureCanvasTkAgg, figure: Figure) -> list[Any]:
        interactions: list[Any] = []
        zoom_axes = [axis for axis in figure.axes if axis.get_label() != "<colorbar>" and axis.has_data()]
        initial_limits = {axis: (axis.get_xlim(), axis.get_ylim()) for axis in zoom_axes}
        legend_items: dict[int, tuple[Any, Any, Any]] = {}

        def reset_axes(_event: Any = None) -> None:
            for target_axis, (xlim, ylim) in initial_limits.items():
                target_axis.set_xlim(xlim)
                target_axis.set_ylim(ylim)
            canvas.draw_idle()

        def on_button_press(event: Any) -> None:
            if event.button == 3:
                reset_axes(event)

        def on_pick(event: Any) -> None:
            mapped = legend_items.get(id(event.artist))
            if mapped is None:
                return
            original_artist, legend_handle, legend_text = mapped
            visible = not bool(original_artist.get_visible())
            original_artist.set_visible(visible)
            alpha = 1.0 if visible else 0.25
            if hasattr(legend_handle, "set_alpha"):
                legend_handle.set_alpha(alpha)
            legend_text.set_alpha(alpha)
            canvas.draw_idle()

        interactions.append(canvas.mpl_connect("button_press_event", on_button_press))
        interactions.append(canvas.mpl_connect("pick_event", on_pick))

        for axis in figure.axes:
            if axis.get_label() == "<colorbar>" or not axis.has_data():
                continue

            def onselect(start_event: Any, end_event: Any, target_axis: Any = axis) -> None:
                if start_event.xdata is None or start_event.ydata is None:
                    return
                if end_event.xdata is None or end_event.ydata is None:
                    return
                x0, x1 = sorted((float(start_event.xdata), float(end_event.xdata)))
                y0, y1 = sorted((float(start_event.ydata), float(end_event.ydata)))
                if abs(x1 - x0) <= 1e-12 or abs(y1 - y0) <= 1e-12:
                    return
                target_axis.set_xlim(x0, x1)
                target_axis.set_ylim(y0, y1)
                canvas.draw_idle()

            selector_kwargs = {
                "useblit": True,
                "button": [1],
                "minspanx": 5,
                "minspany": 5,
                "spancoords": "pixels",
                "interactive": False,
            }
            try:
                selector = RectangleSelector(
                    axis,
                    onselect,
                    props={"facecolor": PRIMARY, "edgecolor": PRIMARY, "alpha": 0.18, "fill": True},
                    **selector_kwargs,
                )
            except TypeError:
                selector = RectangleSelector(
                    axis,
                    onselect,
                    rectprops={"facecolor": PRIMARY, "edgecolor": PRIMARY, "alpha": 0.18, "fill": True},
                    **selector_kwargs,
                )
            interactions.append(selector)

            legend = axis.get_legend()
            if legend is None:
                continue
            original_handles, _labels = axis.get_legend_handles_labels()
            legend_handles = getattr(legend, "legend_handles", None) or getattr(legend, "legendHandles", [])
            legend_texts = legend.get_texts()
            for original_handle, legend_handle, legend_text in zip(original_handles, legend_handles, legend_texts):
                if not hasattr(original_handle, "get_visible") or not hasattr(original_handle, "set_visible"):
                    continue
                if hasattr(legend_handle, "set_picker"):
                    legend_handle.set_picker(True)
                if hasattr(legend_handle, "set_pickradius"):
                    legend_handle.set_pickradius(6)
                legend_text.set_picker(True)
                legend_items[id(legend_handle)] = (original_handle, legend_handle, legend_text)
                legend_items[id(legend_text)] = (original_handle, legend_handle, legend_text)
        interactions.append(legend_items)
        return interactions

    def expand_preview(self) -> None:
        """Open the current figure in a resizable toplevel window."""
        if self._current_figure is None:
            messagebox.showinfo(APP_TITLE, "No figure to expand. Preview a sample first.")
            return
        top = ctk.CTkToplevel(self.root)
        top.title("Chart Preview")
        top.geometry("900x600")
        top.configure(fg_color=SURFACE)
        canvas = FigureCanvasTkAgg(self._current_figure, master=top)
        canvas.draw()
        canvas._xafs_zoom_selectors = self._attach_rectangle_zoom(canvas, self._current_figure)  # type: ignore[attr-defined]
        canvas.get_tk_widget().pack(fill="both", expand=True, padx=12, pady=12)

    def reset_preview_selection(self) -> None:
        """Re-select the first 3 samples and refresh the preview."""
        for idx, (name, var) in enumerate(self.preview_sample_vars.items()):
            var.set(idx < 3)
        self.refresh_preview()

    def export_current_figure(self) -> None:
        """Save the currently displayed figure as PNG or PDF."""
        if self._current_figure is None:
            messagebox.showinfo(APP_TITLE, "No figure to export. Preview a sample first.")
            return
        path = filedialog.asksaveasfilename(
            title="Export Figure",
            defaultextension=".png",
            filetypes=[("PNG image", "*.png"), ("PDF document", "*.pdf"), ("SVG vector", "*.svg")],
        )
        if not path:
            return
        try:
            dpi = int(self.cfg_dpi.get()) if self.cfg_dpi.get().isdigit() else 200
            self._current_figure.savefig(path, dpi=dpi, bbox_inches="tight")
            self._append_log(f"Figure exported: {path}")
            self._open_path(Path(path))
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Export failed:\n{exc}")
            self._append_log(f"Figure export failed: {exc}")
