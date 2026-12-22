"""Project page: data selection, beginner workflow, and project status."""
from __future__ import annotations

from pathlib import Path
from tkinter import filedialog
from typing import Any

import customtkinter as ctk

from xafs_software import style

from .theme import (
    APP_TITLE,
    BORDER,
    DEFAULT_CONFIG,
    DEFAULT_DATA_ROOT,
    DEFAULT_OUTPUT_ROOT,
    ERROR,
    FONT_MONO,
    FONT_UI,
    INK,
    INK_MUTED,
    PRIMARY,
    PRIMARY_CONTAINER,
    PRIMARY_HOVER,
    SIDEBAR_MUTED,
    SUCCESS,
    SURFACE,
    SURFACE_MUTED,
    WARNING,
)


class DashboardMixin:
    """Project page: data selection, beginner workflow, and project status."""

    def _build_dashboard_page(self, workspace: ctk.CTkFrame) -> None:
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(4, weight=1)

        header = ctk.CTkFrame(workspace, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Project", font=ctk.CTkFont(FONT_UI, 22, "bold"), text_color=INK).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkLabel(header, text="Choose your data and output folders, scan the samples, then configure analysis in Settings.", font=ctk.CTkFont(FONT_UI, 12), text_color=INK_MUTED).grid(
            row=1, column=0, sticky="w"
        )

        folders = self._panel(workspace)
        folders.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        folders.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            folders,
            text="Project folders",
            font=ctk.CTkFont(FONT_UI, 16, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(
            folders,
            text="The data folder contains Athena/Artemis exports. All reports and WT files are written under the output folder.",
            font=ctk.CTkFont(FONT_UI, 11),
            text_color=INK_MUTED,
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 8))
        folder_body = ctk.CTkFrame(folders, fg_color="transparent")
        folder_body.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 12))
        folder_body.grid_columnconfigure(0, weight=1)
        self._setup_entry(folder_body, 0, "Data folder", self.data_var, self.choose_data_root)
        self._setup_entry(folder_body, 1, "Output folder", self.output_var, self.choose_output_root)

        self.beginner_guide = self._panel(workspace)
        self.beginner_guide.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        self.beginner_guide.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            self.beginner_guide,
            text="Beginner workflow",
            font=ctk.CTkFont(FONT_UI, 16, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(14, 2))
        ctk.CTkLabel(
            self.beginner_guide,
            text="Complete the steps in order. Step 4 is intentionally run from Settings so parameters can be checked first.",
            font=ctk.CTkFont(FONT_UI, 11),
            text_color=INK_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        steps = ctk.CTkFrame(self.beginner_guide, fg_color="transparent")
        steps.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))
        steps.grid_columnconfigure(0, weight=1)
        self._build_step_card(steps, 0, "1", "Select data folder", "Import the folder containing your sample data.", "data", self.choose_data_root, "Select")
        self._build_step_card(steps, 1, "2", "Select output folder", "Choose where reports and the WT folder will be saved.", "output", self.choose_output_root, "Select")
        self._build_step_card(steps, 2, "3", "Scan samples", "Check which samples and data types were detected.", "scan", self.scan_samples, "Scan")
        self._build_step_card(steps, 3, "4", "Configure and run analysis", "Open Settings, review parameters, then click Run Analysis.", "run", lambda: self._navigate_console("Settings", "Settings"), "Settings")
        self._build_step_card(steps, 4, "5", "Review results", "Results become available from the Results page after analysis.", "result", None, None)

        top = ctk.CTkFrame(workspace, fg_color="transparent")
        top.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        for column in range(3):
            top.grid_columnconfigure(column, weight=1)
        self._stat_card(top, 0, "Total Samples", self.samples_var, "Detected or processed sample folders")
        self._stat_card(top, 1, "Artifacts", self.artifacts_var, "Reports, figures, manifests")
        self._stat_card(top, 2, "Warnings", self.warning_var, "Items needing attention")

        outputs = self._panel(workspace)
        outputs.grid(row=4, column=0, sticky="nsew", pady=(0, 12))
        outputs.grid_columnconfigure(0, weight=1)
        outputs.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(outputs, text="Latest Output", font=ctk.CTkFont(FONT_UI, 16, "bold"), text_color=INK).grid(row=0, column=0, sticky="w", padx=14, pady=(14, 8))
        self.dashboard_output_text = ctk.CTkTextbox(outputs, wrap="word", fg_color=SURFACE_MUTED, text_color=INK, border_width=1, border_color=BORDER, corner_radius=8, height=140, font=ctk.CTkFont(FONT_MONO, 11))
        self.dashboard_output_text.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.dashboard_output_text.configure(state="disabled")
        self._update_dashboard_output()

    def _project_status_row(self, parent: ctk.CTkFrame, row: int, label: str, variable: ctk.StringVar) -> None:
        ctk.CTkLabel(
            parent,
            text=label,
            font=ctk.CTkFont(FONT_MONO, 10, "bold"),
            text_color=SIDEBAR_MUTED,
        ).grid(row=row, column=0, sticky="w", pady=2)
        ctk.CTkLabel(
            parent,
            textvariable=variable,
            font=ctk.CTkFont(FONT_UI, 11, "bold"),
            text_color="#f8fafc",
        ).grid(row=row, column=1, sticky="e", pady=2)

    def _refresh_project_tree(self) -> None:
        if not hasattr(self, "project_tree"):
            return
        tree = self.project_tree
        for item in tree.get_children():
            tree.delete(item)
        root_id = tree.insert("", "end", text="XAFS_Workspace", open=True)
        config_id = tree.insert(root_id, "end", text="config", open=True)
        tree.insert(config_id, "end", text=Path(self.config_var.get().strip() or DEFAULT_CONFIG).name, tags=("ok",))
        data_id = tree.insert(root_id, "end", text=f"data ({len(self.latest_samples)} samples)", open=True)
        for sample in self.latest_samples:
            sample_id = tree.insert(data_id, "end", text=sample.name, open=False)
            for role, files in sorted(sample.files.items()):
                role_id = tree.insert(sample_id, "end", text=f"{role} ({len(files)})", open=False)
                for path in files[:12]:
                    tree.insert(role_id, "end", text=path.name, tags=("ok",))
                if len(files) > 12:
                    tree.insert(role_id, "end", text=f"+ {len(files) - 12} more", tags=("warn",))
        results_id = tree.insert(root_id, "end", text="results", open=True)
        for label, path in (("report", self.report_path), ("manifest", self.manifest_path)):
            if path is not None:
                tree.insert(results_id, "end", text=f"{label}: {path.name}", tags=("ok",))
        if self.report_path is None and self.manifest_path is None:
            tree.insert(results_id, "end", text="run analysis to populate", tags=("warn",))

    def _build_step_card(
        self,
        parent: ctk.CTkFrame,
        row: int,
        number: str,
        title: str,
        hint: str,
        key: str,
        command: Any | None,
        button_text: str | None = "Go",
    ) -> None:
        """Build a compact workflow row with a status indicator and action button."""
        card = ctk.CTkFrame(
            parent,
            fg_color=SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=BORDER,
        )
        card.grid(row=row, column=0, sticky="ew", pady=(0, 6))
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text=number,
            width=30,
            height=30,
            corner_radius=15,
            fg_color=PRIMARY_CONTAINER,
            text_color=PRIMARY,
            font=ctk.CTkFont(FONT_UI, 12, "bold"),
        ).grid(row=0, column=0, rowspan=2, padx=(10, 8), pady=8)

        ctk.CTkLabel(
            card, text=title, font=ctk.CTkFont(FONT_UI, 12, "bold"), text_color=INK, anchor="w"
        ).grid(row=0, column=1, sticky="sw", padx=(0, 4), pady=(7, 0))
        ctk.CTkLabel(
            card,
            text=hint,
            font=ctk.CTkFont(FONT_UI, 10),
            text_color=INK_MUTED,
            anchor="w",
        ).grid(row=1, column=1, sticky="nw", padx=(0, 4), pady=(0, 7))

        status_lbl = ctk.CTkLabel(
            card,
            text="─",
            font=ctk.CTkFont(FONT_UI, 11),
            text_color=INK_MUTED,
            width=54,
            anchor="e",
        )
        status_lbl.grid(row=0, column=2, rowspan=2, padx=(0, 6), pady=8)
        self.step_labels[key] = status_lbl

        if command is not None and button_text:
            btn = ctk.CTkButton(
                card,
                text=button_text,
                command=command,
                width=72,
                height=30,
                corner_radius=6,
                fg_color=PRIMARY,
                hover_color=PRIMARY_HOVER,
                text_color="#ffffff",
                font=ctk.CTkFont(FONT_UI, 11, "bold"),
            )
            btn.grid(row=0, column=3, rowspan=2, padx=(0, 10), pady=7)

            if key == "scan":
                self.scan_button = btn

    def _update_step(self, key: str, state: str) -> None:
        """Update the visual state of a workflow step card."""
        self.step_state[key] = state
        label = self.step_labels.get(key)
        if label is None:
            return
        icons = {
            "idle": ("─", INK_MUTED),
            "running": ("●  …", "#d97706"),
            "done": ("✓ Done", SUCCESS),
            "warning": ("! Skipped", WARNING),
            "error": ("✗ Error", ERROR),
        }
        text, color = icons.get(state, ("─", INK_MUTED))
        label.configure(text=text, text_color=color)

    def _dashboard_path_row(self, parent: ctk.CTkFrame, label: str, variable: ctk.StringVar) -> None:
        row = ctk.CTkFrame(parent, fg_color=SURFACE_MUTED, corner_radius=6)
        row.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(row, text=label, text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 10, "bold"), width=78, anchor="w").pack(side="left", padx=(10, 6), pady=7)
        ctk.CTkLabel(row, textvariable=variable, text_color=INK, font=ctk.CTkFont(FONT_UI, 11), anchor="w", wraplength=430, justify="left").pack(side="left", fill="x", expand=True, padx=(0, 10), pady=7)

    def _update_dashboard_output(self) -> None:
        if not hasattr(self, "dashboard_output_text"):
            return
        lines = [
            f"Status: {self.status_var.get()}",
            f"Summary: {self.summary_var.get()}",
        ]
        if self.report_path:
            lines.append(f"Report: {self.report_path}")
        if self.manifest_path:
            lines.append(f"Manifest: {self.manifest_path}")
        if self.latest_samples:
            lines.append("Samples:")
            lines.extend(f"  - {sample.name}" for sample in self.latest_samples[:8])
        else:
            lines.append("Samples: scan data to populate this list.")
        self.dashboard_output_text.configure(state="normal")
        self.dashboard_output_text.delete("1.0", "end")
        self.dashboard_output_text.insert("1.0", "\n".join(lines))
        self.dashboard_output_text.configure(state="disabled")

    def choose_config(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose config.yaml",
            filetypes=(("YAML files", "*.yaml *.yml"), ("All files", "*.*")),
        )
        if path:
            self.config_var.set(path)
            self.load_config_defaults()

    def choose_data_root(self) -> None:
        path = filedialog.askdirectory(title="Choose input data folder")
        if path:
            self.data_var.set(path)
            self._update_step("data", "done")
            self._update_step("scan", "idle")
            self._refresh_project_tree()

    def choose_output_root(self) -> None:
        path = filedialog.askdirectory(title="Choose output folder")
        if path:
            self.output_var.set(path)
            self._update_step("output", "done")
            if hasattr(self, "_sync_wt_output_folder"):
                self._sync_wt_output_folder()
            self._refresh_project_tree()

    def load_config_defaults(self) -> None:
        try:
            from xafs_software.config import load_config, write_default_config

            config_path = self.config_var.get().strip() or DEFAULT_CONFIG
            if config_path == DEFAULT_CONFIG and not Path(config_path).exists():
                write_default_config(config_path)
                self._append_log(f"Created default config: {config_path}")
            config = load_config(config_path)
            project = config.get("project", {})
            self.data_var.set(str(project.get("data_root", DEFAULT_DATA_ROOT)))
            self.output_var.set(str(project.get("output_root", DEFAULT_OUTPUT_ROOT)))
            self.origin_var.set(bool(config.get("origin", {}).get("enabled", False)))
            if hasattr(self, "_sync_wt_output_folder"):
                self._sync_wt_output_folder()

            # Back-fill Plot Setup fields from loaded config
            plots = config.get("plots", {})
            k_range = plots.get("k_range", list(style.DEFAULT_K_RANGE))
            r_range = plots.get("r_range", list(style.DEFAULT_R_RANGE))
            if isinstance(k_range, (list, tuple)) and len(k_range) == 2:
                self.cfg_k_min.set(str(k_range[0]))
                self.cfg_k_max.set(str(k_range[1]))
            if isinstance(r_range, (list, tuple)) and len(r_range) == 2:
                self.cfg_r_min.set(str(r_range[0]))
                self.cfg_r_max.set(str(r_range[1]))
            self.cfg_k_weight.set(str(plots.get("k_weight", style.DEFAULT_K_WEIGHT)))
            self.cfg_dpi.set(str(plots.get("dpi", 600)))
            self.cfg_wt_cmap.set(str(plots.get("wt_cmap", "magma")))
            self._load_wavelet_config(config)

            self.status_var.set("Config loaded")
            self._set_status_color("done")
            self.summary_var.set(f"Loaded {config_path}. Ready to scan samples or run the analysis pipeline.")
            self._append_log(f"Loaded config: {config_path}")
            self._refresh_project_tree()
            self._update_dashboard_output()
        except FileNotFoundError:
            self.status_var.set("Config not found")
            self._set_status_color("error")
            self.summary_var.set("Choose a valid config file or create one with the CLI init-config command.")
            self._append_log(f"Config not found: {self.config_var.get().strip() or DEFAULT_CONFIG}")
            self._update_dashboard_output()
        except Exception as exc:
            self.status_var.set("Config load failed")
            self._set_status_color("error")
            self.summary_var.set("The config could not be loaded. Check the run log for details.")
            self._append_log(f"Could not load config: {exc}")
            self._update_dashboard_output()
