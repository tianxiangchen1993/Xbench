"""Results page UI: preview toolbar, panels, fit tables, and metadata."""
from __future__ import annotations

from pathlib import Path
from tkinter import ttk
from typing import Any

import customtkinter as ctk

from .theme import (
    APP_BG,
    BORDER,
    FONT_MONO,
    FONT_UI,
    INK,
    INK_MUTED,
    PRIMARY,
    PRIMARY_CONTAINER,
    PRIMARY_HOVER,
    SURFACE,
    SURFACE_CONTAINER,
    SURFACE_CONTAINER_HIGH,
    SURFACE_CONTAINER_HIGHEST,
    SURFACE_MUTED,
)


class ResultsMixin:
    """Results page UI: preview toolbar, panels, fit tables, and metadata."""

    def _build_results_page(self, workspace: ctk.CTkFrame) -> None:
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(1, weight=1)

        self._build_preview_toolbar(workspace)
        self._build_result_preview(workspace)

    def _build_preview_toolbar(self, parent: ctk.CTkFrame) -> None:
        toolbar = ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=8, border_width=1, border_color=BORDER, height=54)
        toolbar.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 0))
        toolbar.grid_propagate(False)
        toolbar.grid_columnconfigure(0, weight=1)

        mode = ctk.CTkSegmentedButton(
            toolbar,
            values=["XANES", "1st derivative", "k-space", "R-space", "Fitting", "LCF", "Wavelet"],
            variable=self.preview_mode_var,
            command=lambda _value: self.refresh_preview(),
            corner_radius=4,
            selected_color=PRIMARY_CONTAINER,
            selected_hover_color="#c7d2fe",
            unselected_color=SURFACE_CONTAINER,
            unselected_hover_color=SURFACE_CONTAINER_HIGH,
            text_color=INK,
            text_color_disabled=INK_MUTED,
            font=ctk.CTkFont(FONT_UI, 11, "bold"),
        )
        mode.grid(row=0, column=0, sticky="w", padx=12, pady=10)

        for index, (label, cmd) in enumerate((("Export Figure", self.export_current_figure), ("Reset", self.reset_preview_selection), ("Expand", self.expand_preview))):
            ctk.CTkButton(
                toolbar,
                text=label,
                command=cmd,
                height=30,
                width=88,
                corner_radius=4,
                fg_color=SURFACE,
                hover_color=SURFACE_CONTAINER_HIGH,
                text_color=INK,
                border_width=1,
                border_color=BORDER,
                font=ctk.CTkFont(FONT_UI, 11),
            ).grid(row=0, column=index + 1, sticky="e", padx=(0, 8), pady=10)

    def _build_result_preview(self, parent: ctk.CTkFrame) -> None:
        preview = ctk.CTkFrame(parent, fg_color=APP_BG, corner_radius=0)
        preview.grid(row=1, column=0, sticky="nsew")
        preview.grid_columnconfigure(0, weight=1)
        preview.grid_columnconfigure(1, weight=0)
        preview.grid_rowconfigure(0, weight=1)

        chart_panel = ctk.CTkFrame(preview, fg_color=SURFACE, corner_radius=8, border_width=1, border_color=BORDER)
        chart_panel.grid(row=0, column=0, sticky="nsew", padx=(14, 8), pady=12)
        chart_panel.grid_columnconfigure(0, weight=1)
        chart_panel.grid_rowconfigure(2, weight=1)
        chart_header = ctk.CTkFrame(chart_panel, fg_color=SURFACE_MUTED, corner_radius=8)
        chart_header.grid(row=0, column=0, sticky="ew")
        chart_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            chart_header,
            textvariable=self.preview_chart_title_var,
            font=ctk.CTkFont(FONT_UI, 14, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w", padx=12, pady=9)
        ctk.CTkLabel(
            chart_header,
            textvariable=self.preview_context_var,
            font=ctk.CTkFont(FONT_UI, 11),
            text_color=INK_MUTED,
        ).grid(row=0, column=1, sticky="e", padx=12, pady=9)
        self.preview_controls_host = ctk.CTkFrame(chart_panel, fg_color=SURFACE, corner_radius=0)
        self.preview_controls_host.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 4))
        self.preview_controls_host.grid_columnconfigure(0, weight=1)
        self.preview_chart_host = ctk.CTkFrame(chart_panel, fg_color="#fbfdff", corner_radius=6, border_width=1, border_color="#e2e8f0")
        self.preview_chart_host.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.preview_chart_host.grid_columnconfigure(0, weight=1)
        self.preview_chart_host.grid_rowconfigure(0, weight=1)
        self._draw_empty_preview("Run analysis or scan samples to preview scientific curves.")
        self._build_fit_result_display(chart_panel)

        inspector = ctk.CTkFrame(preview, fg_color=SURFACE_MUTED, corner_radius=8, border_width=1, border_color=BORDER, width=334)
        inspector.grid(row=0, column=1, sticky="nsew", padx=(0, 14), pady=12)
        inspector.grid_propagate(False)
        inspector.grid_columnconfigure(0, weight=1)
        inspector.grid_rowconfigure(9, weight=1)
        ctk.CTkLabel(
            inspector,
            text="Edge / E0 Metadata",
            font=ctk.CTkFont(FONT_UI, 13, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 8))
        self._property_row(inspector, 1, "View", self.preview_chart_title_var)
        self._property_row(inspector, 2, "Selection", self.preview_context_var)
        self._property_row(inspector, 3, "Element", self.edge_element_var)
        self._property_row(inspector, 4, "Edge", self.edge_edge_var)
        self._property_row(inspector, 5, "E0", self.edge_e0_var)
        self._property_row(inspector, 6, "X range", self.edge_window_var)
        self._property_row(inspector, 7, "Curves", self.edge_curve_count_var)
        self._property_row(inspector, 8, "Warnings", self.edge_warning_count_var)
        params_box = ctk.CTkFrame(inspector, fg_color="transparent", corner_radius=0)
        params_box.grid(row=9, column=0, sticky="nsew", padx=12, pady=(4, 10))
        params_box.grid_columnconfigure(0, weight=1)
        params_box.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(
            params_box,
            textvariable=self.preview_params_title_var,
            font=ctk.CTkFont(FONT_UI, 12, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.preview_sample_list = ctk.CTkScrollableFrame(params_box, fg_color=SURFACE, corner_radius=6, border_width=1, border_color=BORDER, height=124)
        self.preview_sample_list.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.preview_sample_list.grid_columnconfigure(0, weight=1)
        self.params_text = ctk.CTkTextbox(
            params_box,
            wrap="word",
            fg_color=SURFACE,
            text_color=INK,
            border_width=1,
            border_color=BORDER,
            corner_radius=6,
            font=ctk.CTkFont(FONT_MONO, 10),
        )
        self.params_text.grid(row=2, column=0, sticky="nsew")
        self.params_text.configure(state="disabled")

    def _build_fit_result_display(self, parent: ctk.CTkFrame) -> None:
        self.fit_result_panel = ctk.CTkFrame(parent, fg_color=SURFACE_MUTED, corner_radius=6, border_width=1, border_color=BORDER)
        self.fit_result_panel.grid(row=3, column=0, sticky="ew", padx=10, pady=(0, 10))
        self.fit_result_panel.grid_columnconfigure(0, weight=1)
        header = ctk.CTkFrame(self.fit_result_panel, fg_color="transparent", corner_radius=0)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header,
            text="Fitting Results",
            font=ctk.CTkFont(FONT_UI, 12, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 4))
        ctk.CTkLabel(
            header,
            textvariable=self.fit_result_status_var,
            font=ctk.CTkFont(FONT_MONO, 10, "bold"),
            text_color=INK_MUTED,
        ).grid(row=0, column=1, sticky="e", padx=10, pady=(8, 4))
        columns = [column[0] for column in self._fit_result_columns()]
        self.fit_result_tree = ttk.Treeview(self.fit_result_panel, columns=columns, show="headings", height=5)
        for key, label, _candidates, width in self._fit_result_columns():
            self.fit_result_tree.heading(key, text=label)
            self.fit_result_tree.column(key, width=width, minwidth=width, anchor="w", stretch=False)
        fit_xscroll = ttk.Scrollbar(self.fit_result_panel, orient="horizontal", command=self.fit_result_tree.xview)
        self.fit_result_tree.configure(xscrollcommand=fit_xscroll.set)
        self.fit_result_tree.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        fit_xscroll.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.fit_result_panel.grid_remove()

    def _build_workbench_log(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=0)
        frame.grid(row=0, column=0, sticky="nsew", padx=(10, 8), pady=10)
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(frame, text="Run Log", font=ctk.CTkFont(FONT_UI, 12, "bold"), text_color=INK).grid(row=0, column=0, sticky="w")
        self.workbench_log = ctk.CTkTextbox(
            frame,
            height=132,
            wrap="word",
            fg_color="#fbfcfe",
            text_color=INK,
            border_width=1,
            border_color=BORDER,
            corner_radius=4,
            font=ctk.CTkFont(FONT_MONO, 10),
        )
        self.workbench_log.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.workbench_log.configure(state="disabled")
        self._sync_workbench_log()

    def _build_artifact_manifest(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=0)
        frame.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=10)
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(frame, text="Artifacts / Manifest", font=ctk.CTkFont(FONT_UI, 12, "bold"), text_color=PRIMARY).grid(row=0, column=0, sticky="w")
        self.artifact_tree = ttk.Treeview(frame, columns=("type", "path", "status"), show="headings", height=5)
        for column, title, width in (("type", "Type", 120), ("path", "Path", 360), ("status", "Status", 80)):
            self.artifact_tree.heading(column, text=title)
            self.artifact_tree.column(column, width=width, anchor="w")
        self.artifact_tree.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self._refresh_artifact_tree()

    def _sync_workbench_log(self) -> None:
        if not hasattr(self, "workbench_log"):
            return
        lines = self.log_lines[-8:] if self.log_lines else ["Ready.", "Choose data folder, rescan, then run analysis."]
        self.workbench_log.configure(state="normal")
        self.workbench_log.delete("1.0", "end")
        self.workbench_log.insert("1.0", "\n".join(lines))
        self.workbench_log.configure(state="disabled")

    def _refresh_artifact_tree(self) -> None:
        if not hasattr(self, "artifact_tree"):
            return
        for item in self.artifact_tree.get_children():
            self.artifact_tree.delete(item)
        rows: list[tuple[str, Path]] = []
        if self.report_path is not None:
            rows.append(("Report", self.report_path))
        if self.manifest_path is not None:
            rows.append(("Manifest", self.manifest_path))
        if self.latest_result is not None:
            for path in getattr(self.latest_result, "artifacts", []):
                rows.append(("Project Artifact", Path(path)))
            for sample_result in getattr(self.latest_result, "samples", []):
                for path in getattr(sample_result, "artifacts", []):
                    rows.append(("Figure", Path(path)))
        if not rows:
            self.artifact_tree.insert("", "end", values=("Pending", "Run analysis to populate artifacts", "—"))
            return
        seen: set[str] = set()
        for kind, path in rows:
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            status = "OK" if path.exists() else "Missing"
            self.artifact_tree.insert("", "end", values=(kind, str(path), status))

    def _set_preview_samples(self, samples: list[Any], results: list[Any] | None = None) -> None:
        for child in self.preview_sample_list.winfo_children():
            child.destroy()
        self.preview_sample_vars.clear()
        self.preview_sample_files = {sample.name: sample for sample in samples}
        self.preview_results = {result.sample.name: result for result in results or []}

        if not samples:
            self._draw_empty_preview("No samples available for preview.")
            self._set_params_text("No fitting parameters available.")
            return

        for index, sample in enumerate(samples):
            variable = ctk.BooleanVar(value=index < min(3, len(samples)))
            self.preview_sample_vars[sample.name] = variable
            check = ctk.CTkCheckBox(
                self.preview_sample_list,
                text=sample.name,
                variable=variable,
                command=self.refresh_preview,
                corner_radius=6,
                checkbox_width=18,
                checkbox_height=18,
                fg_color=PRIMARY,
                hover_color=PRIMARY_HOVER,
                border_color=BORDER,
                text_color=INK,
                font=ctk.CTkFont(FONT_UI, 11),
            )
            check.grid(row=index, column=0, sticky="ew", padx=4, pady=3)
        # Building the selection list is cheap; parsing and plotting can be
        # expensive for large WT tables.  Render only when Results is visible.
        if getattr(self, "current_view", None) == "Results":
            self.refresh_preview()

    def _update_preview_chrome(self, mode: str, selected: list[str]) -> None:
        active_sample = selected[0] if selected else "none"
        self.preview_context_var.set(f"Sample: {active_sample} / Analysis")
        chart_titles = {
            "XANES": "Normalized Absorption",
            "1st derivative": "1st Derivative",
            "k-space": "k-space Oscillation",
            "R-space": "Radial Distribution Function",
            "Wavelet": "Wavelet Transform Heatmap",
            "Fitting": "EXAFS Fitting",
            "LCF": "LCF Data and Fit",
        }
        params_titles = {
            "XANES": "Global Metrics",
            "1st derivative": "Derivative Metrics",
            "k-space": "k-space Parameters",
            "R-space": "R-space Fit Limits",
            "Wavelet": "Wavelet Parameters",
            "Fitting": "Fitting Parameters",
            "LCF": "LCF Parameters",
        }
        self.preview_chart_title_var.set(chart_titles.get(mode, "Scientific Preview"))
        self.preview_params_title_var.set(params_titles.get(mode, "Parameters"))

        for child in self.preview_controls_host.winfo_children():
            child.destroy()
        if mode == "XANES":
            self._preview_checkbox(0, "Show 1st Derivative", self.show_derivative_var)
            self._preview_static_control(1, "smoothing", "none")
        elif mode == "1st derivative":
            self._preview_static_control(0, "mode", "1st derivative replaces XANES")
        elif mode == "k-space":
            # Show the weight the data actually carries (k2 in-situ data
            # must not be labelled with the configured k3 default).
            selected_weight = str(self._preview_k_weight(selected, "k_space"))
            self._preview_static_control(0, "k-weight", selected_weight)
            k_range, _r_range, _cmap = self._current_wavelet_settings()
            self._preview_static_control(1, "k range", self._format_range_label(k_range, "A-1"))
            self._preview_static_control(2, "window", "Hanning")
        elif mode == "R-space":
            _k_range, r_range, _cmap = self._current_wavelet_settings()
            self._preview_static_control(0, "R-min", f"{r_range[0]:g} A")
            self._preview_static_control(1, "R-max", f"{r_range[1]:g} A")
            self._preview_static_control(2, "dk", "0.0 A-1")
            self._preview_static_control(3, "window", "Hanning")
        elif mode == "Wavelet":
            self._preview_static_control(0, "Transform", "Morlet")
            k_range, r_range, cmap = self._current_wavelet_settings()
            wavelet_options = self._wavelet_preview_options(selected)
            if wavelet_options:
                ctk.CTkLabel(
                    self.preview_controls_host,
                    text="WT Z",
                    font=ctk.CTkFont(FONT_MONO, 11),
                    text_color=INK_MUTED,
                ).grid(row=0, column=1, sticky="e", padx=(10, 4), pady=2)
                ctk.CTkOptionMenu(
                    self.preview_controls_host,
                    values=wavelet_options,
                    variable=self.wavelet_column_var,
                    command=lambda _value: self.refresh_preview(),
                    height=28,
                    width=220,
                    corner_radius=6,
                    fg_color=SURFACE,
                    button_color=SURFACE_CONTAINER_HIGH,
                    button_hover_color=SURFACE_CONTAINER_HIGHEST,
                    text_color=INK,
                    font=ctk.CTkFont(FONT_UI, 11),
                ).grid(row=0, column=2, sticky="w", padx=(0, 8), pady=2)
            else:
                self._preview_static_control(1, "WT Z", "none")
            self._preview_static_control(3, "k range", self._format_range_label(k_range, "A-1"))
            self._preview_static_control(4, "R range", self._format_range_label(r_range, "A"))
            self._preview_static_control(5, "palette", cmap)
        elif mode == "Fitting":
            fit_options = self._fitting_preview_options(selected)
            if fit_options:
                ctk.CTkLabel(
                    self.preview_controls_host,
                    text="FIT DATA",
                    font=ctk.CTkFont(FONT_MONO, 11),
                    text_color=INK_MUTED,
                ).grid(row=0, column=0, sticky="e", padx=(4, 4), pady=2)
                ctk.CTkOptionMenu(
                    self.preview_controls_host,
                    values=fit_options,
                    variable=self.fit_dataset_var,
                    command=lambda _value: self.refresh_preview(),
                    height=28,
                    width=220,
                    corner_radius=6,
                    fg_color=SURFACE,
                    button_color=SURFACE_CONTAINER_HIGH,
                    button_hover_color=SURFACE_CONTAINER_HIGHEST,
                    text_color=INK,
                    font=ctk.CTkFont(FONT_UI, 11),
                ).grid(row=0, column=1, sticky="w", padx=(0, 8), pady=2)
            else:
                self._preview_static_control(0, "fit data", "none")
            ctk.CTkOptionMenu(
                self.preview_controls_host,
                values=["R Mag", "R Real", "k-space"],
                variable=self.fit_view_var,
                command=lambda _value: self.refresh_preview(),
                height=28,
                width=96,
                corner_radius=6,
                fg_color=SURFACE,
                button_color=SURFACE_CONTAINER_HIGH,
                button_hover_color=SURFACE_CONTAINER_HIGHEST,
                text_color=INK,
                font=ctk.CTkFont(FONT_UI, 11),
            ).grid(row=0, column=2, sticky="w", padx=(0, 8), pady=2)
            self._preview_checkbox(3, "Residual", self.show_fit_residual_var)
        else:
            self._preview_static_control(0, "mode", "Athena .lcf")
            self._preview_static_control(1, "curves", "data / fit / components")

    def _preview_checkbox(self, column: int, label: str, variable: ctk.BooleanVar) -> None:
        ctk.CTkCheckBox(
            self.preview_controls_host,
            text=label,
            variable=variable,
            command=self.refresh_preview,
            checkbox_width=16,
            checkbox_height=16,
            corner_radius=4,
            fg_color=PRIMARY,
            hover_color=PRIMARY_HOVER,
            border_color=BORDER,
            text_color=INK,
            font=ctk.CTkFont(FONT_UI, 11),
        ).grid(row=0, column=column, sticky="w", padx=(4, 8), pady=2)

    def _preview_static_control(self, column: int, label: str, value: str) -> None:
        box = ctk.CTkFrame(self.preview_controls_host, fg_color=SURFACE_MUTED, corner_radius=6, border_width=1, border_color=BORDER)
        box.grid(row=0, column=column, sticky="w", padx=(4, 6), pady=2)
        ctk.CTkLabel(box, text=label, font=ctk.CTkFont(FONT_MONO, 10), text_color=INK_MUTED).pack(side="left", padx=(8, 4), pady=5)
        ctk.CTkLabel(box, text=value, font=ctk.CTkFont(FONT_UI, 11, "bold"), text_color=INK).pack(side="left", padx=(0, 8), pady=5)

    def _update_params_panel(self, selected: list[str]) -> None:
        mode = self.preview_mode_var.get()
        lines: list[str] = self._mode_parameter_lines(mode)
        if mode == "Fitting":
            lines.extend(self._selected_fit_parameter_lines(selected))
            self._set_params_text("\n".join(lines))
            return
        for name in selected:
            result = self.preview_results.get(name)
            if result is None:
                lines.extend([f"\n{name}", "  Run analysis to compute metrics."])
                continue
            lines.append(f"\n{name}")
            metric_map = {metric.name: metric for metric in result.metrics}
            for wanted in ("fit_r_factor_min", "fit_r_factor_max", "estimated_e0", "k_peak", "r_peak"):
                metric = metric_map.get(wanted)
                if metric is not None:
                    unit = f" {metric.unit}" if metric.unit else ""
                    lines.append(f"  {wanted}: {self._format_metric_value(metric.value)}{unit}")
            for wanted in ("lcf_files", "lcf_rfactor_min", "lcf_rfactor_max", "lcf_average_Rh_valence_mean"):
                metric = metric_map.get(wanted)
                if metric is not None:
                    unit = f" {metric.unit}" if metric.unit else ""
                    lines.append(f"  {wanted}: {self._format_metric_value(metric.value)}{unit}")
            if mode == "LCF":
                lines.extend(self._lcf_summary_lines(result))
            lines.extend(self._fit_table_summary(result.sample.first("fit_table")))
            if result.warnings:
                lines.append("  Warnings:")
                lines.extend(f"    - {warning}" for warning in result.warnings[:4])
        self._set_params_text("\n".join(lines))

    def _refresh_fit_result_display(self, selected: list[str], mode: str) -> None:
        if not hasattr(self, "fit_result_panel") or not hasattr(self, "fit_result_tree"):
            return
        if mode != "Fitting" or not selected:
            self.fit_result_status_var.set("")
            self.fit_result_panel.grid_remove()
            return

        rows = self._fit_result_rows(selected)
        for item in self.fit_result_tree.get_children():
            self.fit_result_tree.delete(item)
        if not rows:
            self.fit_result_status_var.set("")
            self.fit_result_panel.grid_remove()
            return

        for row in rows:
            self.fit_result_tree.insert("", "end", values=row)
        self.fit_result_status_var.set(f"{len(rows)} rows")
        self.fit_result_panel.grid()

    def _fit_result_rows(self, selected: list[str]) -> list[list[str]]:
        try:
            from xafs_software.readers import read_table
            from xafs_software.utils import find_column
        except Exception:
            return []

        rows: list[list[str]] = []
        seen_paths: set[Path] = set()
        columns = self._fit_result_columns()
        for sample_name in selected:
            sample = self.preview_sample_files.get(sample_name)
            if sample is None:
                continue
            path = sample.first("fit_table")
            if path is None or path in seen_paths:
                continue
            seen_paths.add(path)
            try:
                table = read_table(path)
            except Exception as exc:
                self._append_log(f"Fitting result table skipped for {sample_name}: {exc}")
                continue
            resolved = [(find_column(table, candidates), label) for _key, label, candidates, _width in columns]
            for _, record in table.iterrows():
                values: list[str] = []
                for column, _label in resolved:
                    values.append(self._table_cell_text(record[column]) if column is not None else "")
                rows.append(values)
        return rows

    def _fit_result_columns(self) -> list[tuple[str, str, tuple[str, ...], int]]:
        return [
            ("sample", "Sample", ("Sample",), 130),
            ("path", "Path", ("Path",), 72),
            ("cn", "CN", ("C.N.(N)", "CN", "N"), 70),
            ("r", "R(A)", ("R(A)", "R"), 64),
            ("sigma2", "sigma2", ("sigma2(A2)", "sigma2"), 82),
            ("de0", "dE0", ("dE0(eV)", "dE0"), 70),
            ("rfactor", "R-factor", ("R-factor", "R factor", "rfactor"), 76),
            ("s02", "S02", ("S02", "S0^2"), 54),
            ("krange", "K-range", ("K-range", "K range"), 82),
            ("rrange", "R-range", ("R-range", "R range"), 82),
        ]

    def _table_cell_text(self, value: Any) -> str:
        if value is None:
            return ""
        try:
            if value != value:
                return ""
        except Exception:
            pass
        text = str(value).strip()
        return "" if text.lower() == "nan" else text

    def _update_edge_metadata(self, selected: list[str], mode: str) -> None:
        if not selected:
            for variable in (
                self.edge_element_var,
                self.edge_edge_var,
                self.edge_e0_var,
                self.edge_window_var,
                self.edge_curve_count_var,
                self.edge_warning_count_var,
            ):
                variable.set("—")
            return

        entry = self._selected_xanes_entry(selected[0], mode)
        if entry is None:
            self.edge_element_var.set("—")
            self.edge_edge_var.set("—")
            self.edge_e0_var.set("—")
            self.edge_window_var.set("—")
        else:
            self.edge_element_var.set(str(entry.get("element", "—")))
            self.edge_edge_var.set(str(entry.get("edge", "—")))
            e0 = entry.get("e0")
            self.edge_e0_var.set(f"{float(e0):.2f} eV" if e0 is not None else "—")
            window = entry.get("xanes_window_ev") or entry.get("default_window_ev")
            if isinstance(window, (list, tuple)) and len(window) == 2:
                self.edge_window_var.set(f"{float(window[0]):.1f} – {float(window[1]):.1f} eV")
            else:
                self.edge_window_var.set("E0 ±30 eV")

        self.edge_curve_count_var.set(str(self._preview_curve_count(selected, mode)))
        warning_count = sum(len(getattr(self.preview_results.get(name), "warnings", [])) for name in selected)
        self.edge_warning_count_var.set(str(warning_count))

    def _selected_xanes_entry(self, sample_name: str, mode: str) -> dict[str, Any] | None:
        result = self.preview_results.get(sample_name)
        if result is None:
            return None
        role = "derivative" if mode == "1st derivative" else "xanes"
        sample = self.preview_sample_files.get(sample_name)
        if sample is not None:
            path = sample.first(role)
            if path is not None:
                try:
                    from xafs_software.xas_edges import get_xanes_entry

                    entry = get_xanes_entry(result, path, role)
                    if entry is not None:
                        return entry
                except Exception:
                    pass
        entries = result.metadata.get("xanes_windows", [])
        for item in entries:
            if item.get("role") == role:
                return item
        return entries[0] if entries else None

    def _preview_curve_count(self, selected: list[str], mode: str) -> int:
        try:
            from xafs_software.readers import numeric_xy_series, read_table
        except Exception:
            return 0
        role = {
            "XANES": "xanes",
            "1st derivative": "derivative",
            "k-space": "k_space",
            "R-space": "r_magnitude",
            "Wavelet": "wavelet",
            "Fitting": self._fitting_role(),
            "LCF": "lcf",
        }.get(mode, "xanes")
        x_columns = {
            "xanes": ("energy",),
            "derivative": ("energy",),
            "k_space": ("k",),
            "r_magnitude": ("r",),
            "wavelet": ("k",),
            "fit_k": ("k",),
            "fit_rmag": ("r",),
            "fit_rre": ("r",),
            "lcf": ("energy",),
        }.get(role, ())
        skip_y_columns = ("energy",) if role == "k_space" else ()
        count = 0
        for name in selected:
            sample = self.preview_sample_files.get(name)
            if sample is None:
                continue
            path = sample.first(role)
            if path is None and role == "derivative":
                path = sample.first("xanes")
            if path is None:
                continue
            try:
                count += len(numeric_xy_series(read_table(path), x_columns=x_columns, skip_y_columns=skip_y_columns))
            except Exception:
                continue
        return count

    def _selected_fit_parameter_lines(self, selected: list[str]) -> list[str]:
        if not self.fit_dataset_map:
            self._fitting_preview_options(selected)
        mapped = self.fit_dataset_map.get(self.fit_dataset_var.get())
        if mapped is None:
            return ["", "No EXAFS fitting data found."]
        sample_name, stem = mapped
        sample = self.preview_sample_files.get(sample_name)
        if sample is None:
            return ["", "No EXAFS fitting data found."]

        lines = [f"\n{stem}"]
        metadata_path = self._fit_metadata_path(sample, stem)
        if metadata_path is not None:
            lines.extend(self._fit_metadata_parameter_lines(metadata_path))
        table_path = sample.first("fit_table")
        if table_path is None:
            lines.append("  Fit table: not found")
            return lines
        from xafs_software import style as _style

        lines.extend(self._fit_table_parameter_lines(table_path, _style.strip_k_weight_marker(stem)[0]))
        return lines

    def _fit_metadata_path(self, sample: Any, stem: str) -> Path | None:
        for role in (self._fitting_role(), "fit_rmag", "fit_rre", "fit_k"):
            path = self._sample_fit_path(sample, role, stem)
            if path is not None:
                return path
        return None

    def _fit_metadata_parameter_lines(self, path: Path) -> list[str]:
        try:
            from xafs_software.readers import read_artemis_metadata

            metadata = read_artemis_metadata(path)
        except Exception as exc:
            return [f"  Metadata: unreadable ({exc})"]
        lines = [f"  Source file: {path.name}"]
        for label, key in (
            ("Data name", "Artemis.data_name"),
            ("Element", "Element.symbol"),
            ("Edge", "Element.edge"),
            ("k-weight", "Artemis.output_kweight"),
            ("k-range", "Artemis.k_range"),
            ("R-range", "Artemis.R_range"),
        ):
            value = metadata.get(key)
            if value:
                lines.append(f"  {label}: {value}")
        return lines

    def _fit_table_parameter_lines(self, path: Path, stem: str) -> list[str]:
        try:
            from xafs_software.readers import read_table

            table = read_table(path)
        except Exception as exc:
            return [f"  Fit table: unreadable ({exc})"]
        if table.empty:
            return ["  Fit table: empty"]
        row = self._match_fit_table_row(table, stem)
        if row is None:
            return [f"  Fit table: no row matched {stem}"]
        fields = (
            ("Sample", ("Sample",)),
            ("Path", ("Path",)),
            ("CN", ("C.N.(N)", "CN", "N")),
            ("R(A)", ("R(A)", "R")),
            ("sigma2(A2)", ("sigma2(A2)", "sigma2")),
            ("dE0(eV)", ("dE0(eV)", "dE0")),
            ("R-factor", ("R-factor", "R factor", "rfactor")),
            ("S02", ("S02", "S0^2")),
            ("K-range", ("K-range", "K range")),
            ("R-range", ("R-range", "R range")),
        )
        lines = [f"  Fit table: {path.name}"]
        for label, candidates in fields:
            value = self._row_value(table, row, candidates)
            if value is not None:
                lines.append(f"  {label}: {value}")
        return lines

    def _match_fit_table_row(self, table: Any, stem: str) -> Any | None:
        from xafs_software.utils import find_column

        sample_col = find_column(table, ("Sample",))
        if sample_col is None:
            return table.iloc[0] if len(table) else None
        wanted = self._fit_match_key(stem)
        for _, row in table.iterrows():
            value = self._fit_match_key(str(row[sample_col]))
            if value == wanted or value.startswith(wanted) or wanted.startswith(value):
                return row
        return None

    def _row_value(self, table: Any, row: Any, candidates: tuple[str, ...]) -> str | None:
        from xafs_software.utils import find_column

        column = find_column(table, candidates)
        if column is None:
            return None
        value = row[column]
        if value is None:
            return None
        text = str(value).strip()
        if not text or text.lower() == "nan":
            return None
        return text

    def _fit_match_key(self, value: str) -> str:
        return "".join(ch.lower() for ch in value if ch.isalnum())

    def _mode_parameter_lines(self, mode: str) -> list[str]:
        if mode == "1st derivative":
            return [
                "Derivative Preview",
                "  Source: marked.nder when available",
                "  Fallback: d/dE from XANES",
                "  X range: E0 - 30 eV to E0 + 30 eV",
            ]
        if mode == "XANES":
            return [
                "Global Metrics",
                "  E0 SHIFT (dE): from derivative peak",
                "  R-FACTOR: shown after fitting",
                "  EDGE STEP (dmu): normalized XANES step",
                "",
                "XANES Preview",
                "  Show 1st Derivative: replaces XANES curves with derivative curves",
                "  Smoothing: selectable in toolbar",
            ]
        if mode == "k-space":
            return [
                "k-space Parameters",
                "  k-weight: 2",
                "  k min: 2.00 A-1",
                "  k max: 12.50 A-1",
                "  Window: Hanning",
                "  dk1/dk2: 1.0 / 1.0 A-1",
                "  Rbkg: 1.0",
            ]
        if mode == "R-space":
            return [
                "R-space Fit Limits",
                "  R-min: 1.0 A",
                "  R-max: 3.0 A",
                "  dk: 0.0 A-1",
                "  Window: Hanning",
                "",
                "Shell Parameters",
            ]
        if mode == "Wavelet":
            return [
                "Wavelet Parameters",
                "  Transform: Morlet",
                "  k-weight: 2",
                "  R-range: 1.0 - 5.0 A",
                "  eta: 5.0",
                "",
                "Cursor Position",
                "  R: -- A",
                "  k: -- A-1",
                "  intensity: --",
                "",
                "Overlay Paths",
                "  Fe-O / first shell",
                "  Fe-Fe / second shell",
            ]
        if mode == "LCF":
            return [
                "LCF Parameters",
                "  Source: Athena .lcf files",
                "  Expected curves: data / fit / component spectra",
                "  Rh fractions: normalized to component sum = 1 when Rh foil and Rh2O3 are present",
            ]
        return [
            "Fitting Parameters",
            "  Source: Artemis EXAFS fitting files",
            "  Expected curves: data / fit / residual",
        ]

    def _lcf_summary_lines(self, result: Any) -> list[str]:
        metadata = result.metadata.get("lcf", {})
        entries = metadata.get("summaries", [])
        if not entries:
            return ["  LCF files: none"]
        lines = ["  LCF files:"]
        for entry in entries[:6]:
            parts = [f"    {entry.get('source_file', 'LCF')}"]
            for label, key, suffix in (
                ("R-factor", "rfactor", ""),
                ("Rh0", "Rh0_fraction_percent", "%"),
                ("Rh3+", "Rh3_fraction_percent", "%"),
                ("valence", "average_Rh_valence", ""),
            ):
                value = entry.get(key)
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                if number == number:
                    parts.append(f"{label}: {number:.4g}{suffix}")
            lines.append(" | ".join(parts))
        return lines

    def _fit_table_summary(self, path: Path | None) -> list[str]:
        if path is None:
            return ["  Shell Parameters: none"]
        try:
            from xafs_software.readers import read_table

            table = read_table(path)
        except Exception as exc:
            return [f"  Shell Parameters: unreadable ({exc})"]
        if table.empty:
            return ["  Shell Parameters: empty"]
        columns = [str(column) for column in table.columns[:5]]
        lines = ["  Shell Parameters:", f"    columns: {', '.join(columns)}"]
        for _, row in table.head(4).iterrows():
            values = [str(row[column]) for column in table.columns[:5]]
            lines.append(f"    {' | '.join(values)}")
        return lines

    def _set_params_text(self, text: str) -> None:
        if not hasattr(self, "params_text"):
            return
        self.params_text.configure(state="normal")
        self.params_text.delete("1.0", "end")
        self.params_text.insert("1.0", text)
        self.params_text.configure(state="disabled")
