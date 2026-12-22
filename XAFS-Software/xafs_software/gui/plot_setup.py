"""Settings page: analysis parameters, execution, report, and export controls."""
from __future__ import annotations

from pathlib import Path
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from .theme import (
    ACCENT,
    APP_TITLE,
    BORDER,
    DEFAULT_CONFIG,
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
)


class PlotSetupMixin:
    """Settings page: analysis parameters, execution, report, and export controls."""

    def _build_plot_setup_page(self, workspace: ctk.CTkFrame) -> None:
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(workspace, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header, text="Settings", font=ctk.CTkFont(FONT_UI, 22, "bold"), text_color=INK
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Review parameters, run the complete analysis, and open the generated report.",
            font=ctk.CTkFont(FONT_UI, 12),
            text_color=INK_MUTED,
        ).grid(row=1, column=0, sticky="w")
        ctk.CTkButton(
            header, text="Load Profile", command=self.load_config_defaults,
            height=34, corner_radius=8, fg_color=SURFACE, hover_color=SURFACE_CONTAINER_HIGH,
            text_color=INK, border_width=1, border_color=BORDER, font=ctk.CTkFont(FONT_UI, 12, "bold"),
        ).grid(row=0, column=1, rowspan=2, padx=(8, 4))
        ctk.CTkButton(
            header, text="Apply & Save", command=self.apply_plot_settings,
            height=34, corner_radius=8, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
            text_color="#ffffff", font=ctk.CTkFont(FONT_UI, 12, "bold"),
        ).grid(row=0, column=2, rowspan=2, padx=(4, 0))

        grid = ctk.CTkFrame(workspace, fg_color="transparent")
        grid.grid(row=1, column=0, sticky="nsew")
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)
        left = ctk.CTkFrame(grid, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.grid_columnconfigure(0, weight=1)
        right = ctk.CTkFrame(grid, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right.grid_columnconfigure(0, weight=1)
        self._build_analysis_windows_card(left)
        self._build_figure_output_card(right)
        self._build_analysis_actions_card(right)

    def _build_analysis_windows_card(self, parent: ctk.CTkFrame) -> None:
        card = self._panel(parent)
        card.pack(fill="x", padx=0, pady=(0, 14))
        ctk.CTkLabel(
            card, text="Analysis Windows", font=ctk.CTkFont(FONT_UI, 16, "bold"), text_color=INK
        ).pack(anchor="w", padx=16, pady=(16, 2))
        ctk.CTkLabel(
            card,
            text="Default ranges for preview and export. Click Apply & Save to persist to config.yaml.",
            font=ctk.CTkFont(FONT_UI, 12), text_color=INK_MUTED, wraplength=380, justify="left",
        ).pack(anchor="w", padx=16, pady=(0, 10))
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="x", padx=8, pady=(0, 14))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        self._cfg_entry_pair(body, 0, 0, "k Range Min  (Å⁻¹)", self.cfg_k_min)
        self._cfg_entry_pair(body, 0, 1, "k Range Max  (Å⁻¹)", self.cfg_k_max)
        self._cfg_entry_pair(body, 1, 0, "R Range Min  (Å)", self.cfg_r_min)
        self._cfg_entry_pair(body, 1, 1, "R Range Max  (Å)", self.cfg_r_max)
        kw_host = ctk.CTkFrame(body, fg_color="transparent")
        kw_host.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=6)
        kw_host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            kw_host, text="K-WEIGHT", text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 10, "bold")
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkSegmentedButton(
            kw_host, values=["1", "2", "3"], variable=self.cfg_k_weight,
            corner_radius=8, selected_color=PRIMARY_CONTAINER, selected_hover_color="#c7d2fe",
            unselected_color=SURFACE_CONTAINER, text_color=INK,
            font=ctk.CTkFont(FONT_UI, 12, "bold"),
        ).grid(row=1, column=0, sticky="w", pady=(3, 0))

    def _build_figure_output_card(self, parent: ctk.CTkFrame) -> None:
        card = self._panel(parent)
        card.pack(fill="x", padx=0, pady=(0, 14))
        ctk.CTkLabel(
            card, text="Figure Output", font=ctk.CTkFont(FONT_UI, 16, "bold"), text_color=INK
        ).pack(anchor="w", padx=16, pady=(16, 2))
        ctk.CTkLabel(
            card, text="DPI and wavelet colour map for exported figures.",
            font=ctk.CTkFont(FONT_UI, 12), text_color=INK_MUTED
        ).pack(anchor="w", padx=16, pady=(0, 10))
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="x", padx=8, pady=(0, 14))
        body.grid_columnconfigure(0, weight=1)
        self._cfg_entry_pair(body, 0, 0, "Figure DPI", self.cfg_dpi)
        cmap_host = ctk.CTkFrame(body, fg_color="transparent")
        cmap_host.grid(row=1, column=0, sticky="ew", padx=8, pady=6)
        cmap_host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            cmap_host, text="WT PALETTE", text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 10, "bold")
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkOptionMenu(
            cmap_host,
            values=["magma", "viridis", "plasma", "inferno", "cividis", "turbo"],
            variable=self.cfg_wt_cmap,
            height=34, corner_radius=6, fg_color=SURFACE,
            button_color=SURFACE_CONTAINER_HIGH, button_hover_color=SURFACE_CONTAINER_HIGHEST,
            text_color=INK, font=ctk.CTkFont(FONT_UI, 12),
        ).grid(row=1, column=0, sticky="ew", pady=(3, 0))

    def _build_analysis_actions_card(self, parent: ctk.CTkFrame) -> None:
        card = self._panel(parent)
        card.pack(fill="x", padx=0, pady=(0, 14))
        ctk.CTkLabel(
            card, text="Analysis and report", font=ctk.CTkFont(FONT_UI, 16, "bold"), text_color=INK
        ).pack(anchor="w", padx=16, pady=(16, 2))
        ctk.CTkLabel(
            card, text="Run Analysis and Open Report are kept here so parameters are checked before execution.",
            font=ctk.CTkFont(FONT_UI, 12), text_color=INK_MUTED
        ).pack(anchor="w", padx=16, pady=(0, 10))
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="x", padx=16, pady=(0, 16))
        self.load_button = ctk.CTkButton(
            body, text="Choose Config...", command=self.choose_config,
            height=36, corner_radius=8, fg_color=SURFACE, hover_color=SURFACE_CONTAINER_HIGH,
            text_color=INK, border_width=1, border_color=BORDER, font=ctk.CTkFont(FONT_UI, 12, "bold"),
        )
        self.load_button.pack(fill="x", pady=(0, 8))
        self.run_button = ctk.CTkButton(
            body, text="Run Analysis", command=self.run_analysis,
            height=40, corner_radius=8, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
            text_color="#ffffff", font=ctk.CTkFont(FONT_UI, 13, "bold"),
        )
        self.run_button.pack(fill="x", pady=(0, 8))
        self.open_report_button = ctk.CTkButton(
            body, text="Open Report", command=self.open_report,
            height=36, corner_radius=8, fg_color=SURFACE, hover_color=SURFACE_CONTAINER_HIGH,
            text_color=PRIMARY, border_width=1, border_color=BORDER, font=ctk.CTkFont(FONT_UI, 12, "bold"),
            state="disabled",
        )
        self.open_report_button.pack(fill="x", pady=(0, 10))
        self.origin_check = ctk.CTkCheckBox(
            body,
            text="Include OriginPro project during analysis",
            variable=self.origin_var,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=5,
            fg_color=PRIMARY,
            hover_color=PRIMARY_HOVER,
            border_color=BORDER,
            text_color=INK,
            font=ctk.CTkFont(FONT_UI, 11),
        )
        self.origin_check.pack(anchor="w", pady=(0, 10))
        self.origin_button = ctk.CTkButton(
            body, text="Export Origin Project + Merged PNGs", command=self.generate_origin_project,
            height=36, corner_radius=8, fg_color=ACCENT, hover_color="#6e3900",
            text_color="#ffffff", font=ctk.CTkFont(FONT_UI, 12, "bold"),
        )
        self.origin_button.pack(fill="x")
        ctk.CTkLabel(
            body,
            text="Saves the editable project and white-background PNGs under output/origin. Skips the report.",
            font=ctk.CTkFont(FONT_UI, 11),
            text_color=INK_MUTED,
            wraplength=320,
            justify="left",
        ).pack(anchor="w", pady=(6, 0))

    def apply_plot_settings(self) -> None:
        """Write current Settings values to config.yaml."""
        import yaml

        config_path = self.config_var.get().strip() or DEFAULT_CONFIG
        try:
            path = Path(config_path)
            existing: dict[str, Any] = {}
            if path.exists():
                with path.open("r", encoding="utf-8") as fh:
                    existing = yaml.safe_load(fh) or {}
            plots = existing.setdefault("plots", {})
            try:
                k_range = [float(self.cfg_k_min.get()), float(self.cfg_k_max.get())]
                r_range = [float(self.cfg_r_min.get()), float(self.cfg_r_max.get())]
                if k_range[0] >= k_range[1] or r_range[0] >= r_range[1]:
                    raise ValueError("range minimum must be smaller than range maximum")
                plots["k_range"] = k_range
                plots["r_range"] = r_range
                plots["k_weight"] = int(self.cfg_k_weight.get())
                plots["dpi"] = int(self.cfg_dpi.get())
                plots["wt_cmap"] = self.cfg_wt_cmap.get()
            except ValueError as exc:
                messagebox.showerror(APP_TITLE, f"Invalid value: {exc}")
                return
            with path.open("w", encoding="utf-8") as fh:
                yaml.safe_dump(existing, fh, sort_keys=False)
            self._append_log(f"Plot settings saved to {config_path}")
            self.status_var.set("Settings saved")
            self._set_status_color("done")
            if hasattr(self, "preview_controls_host"):
                self.refresh_preview()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not save settings:\n{exc}")
            self._append_log(f"Save settings failed: {exc}")
