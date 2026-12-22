"""Dedicated WT-EXAFS calculation page and background-job adapter."""
from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox
from typing import TYPE_CHECKING, Any

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from .theme import (
    APP_TITLE,
    BORDER,
    DEFAULT_OUTPUT_ROOT,
    FONT_MONO,
    FONT_UI,
    INK,
    INK_MUTED,
    PRIMARY,
    PRIMARY_CONTAINER,
    PRIMARY_HOVER,
    SUCCESS,
    SURFACE,
    SURFACE_CONTAINER,
    SURFACE_CONTAINER_HIGH,
    SURFACE_CONTAINER_HIGHEST,
    SURFACE_MUTED,
)


class WaveletMixin:
    """Build and operate the WT-EXAFS calculation workspace."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    def _init_wavelet_state(self) -> None:
        self.wt_input_var = ctk.StringVar(value="")
        self.wt_output_dir_var = ctk.StringVar(value=str(Path(DEFAULT_OUTPUT_ROOT) / "WT"))
        self.wt_k_column_var = ctk.StringVar(value="1")
        self.wt_chi_columns_var = ctk.StringVar(value="")
        self.wt_file_info_var = ctk.StringVar(value="Choose marked.chik3 or another Athena chi(k) file.")
        self.wt_calc_k_min_var = ctk.StringVar(value="2.0")
        self.wt_calc_k_max_var = ctk.StringVar(value="12.0")
        self.wt_delta_k_var = ctk.StringVar(value="0.05")
        self.wt_r_min_var = ctk.StringVar(value="0.5")
        self.wt_r_max_var = ctk.StringVar(value="4.0")
        self.wt_delta_r_var = ctk.StringVar(value="")
        self.wt_k_weight_var = ctk.StringVar(value="0")
        self.wt_wavelet_var = ctk.StringVar(value="Morlet")
        self.wt_sigma_var = ctk.StringVar(value="1.0")
        self.wt_eta_var = ctk.StringVar(value="10.0")
        self.wt_n_order_var = ctk.StringVar(value="100")
        self.wt_cmap_var = ctk.StringVar(value="magma")
        self.wt_compatibility_var = ctk.BooleanVar(value=True)
        self.wt_status_var = ctk.StringVar(value="No WT calculation yet")
        self.wt_result_column_var = ctk.StringVar(value="No result")
        self.wt_result: Any | None = None
        self.wt_artifacts: Any | None = None
        self.wt_canvas: FigureCanvasTkAgg | None = None
        self._wt_current_figure: Figure | None = None

    def _build_wavelet_page(self, workspace: ctk.CTkFrame) -> None:
        workspace.grid_columnconfigure(0, weight=0, minsize=420)
        workspace.grid_columnconfigure(1, weight=1)
        workspace.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(workspace, fg_color="transparent")
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header,
            text="WT-EXAFS",
            font=ctk.CTkFont(FONT_UI, 22, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="Convert Athena chi(k) data to wt_marked_MULTIPLE.txt and inspect the k-R map directly.",
            font=ctk.CTkFont(FONT_UI, 12),
            text_color=INK_MUTED,
        ).grid(row=1, column=0, sticky="w")
        ctk.CTkButton(
            header,
            text="Use Selected Sample",
            command=self.use_selected_sample_for_wt,
            height=34,
            corner_radius=8,
            fg_color=SURFACE,
            hover_color=SURFACE_CONTAINER_HIGH,
            text_color=INK,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(FONT_UI, 12, "bold"),
        ).grid(row=0, column=1, rowspan=2, padx=(8, 0))

        controls = ctk.CTkScrollableFrame(
            workspace,
            width=410,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color=SURFACE_CONTAINER_HIGH,
            scrollbar_button_hover_color=PRIMARY_CONTAINER,
        )
        controls.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        controls.grid_columnconfigure(0, weight=1)
        self._build_wt_file_card(controls)
        self._build_wt_parameter_card(controls)
        self._build_wt_action_card(controls)

        preview = self._panel(workspace)
        preview.grid(row=1, column=1, sticky="nsew", padx=(8, 0))
        preview.grid_columnconfigure(0, weight=1)
        preview.grid_rowconfigure(1, weight=1)
        preview_header = ctk.CTkFrame(preview, fg_color=SURFACE_MUTED, corner_radius=8)
        preview_header.grid(row=0, column=0, sticky="ew", padx=10, pady=10)
        preview_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            preview_header,
            text="WT magnitude preview",
            font=ctk.CTkFont(FONT_UI, 14, "bold"),
            text_color=INK,
        ).grid(row=0, column=0, sticky="w", padx=10, pady=8)
        self.wt_result_column_menu = ctk.CTkOptionMenu(
            preview_header,
            values=["No result"],
            variable=self.wt_result_column_var,
            command=lambda _value: self._draw_wt_result(),
            width=180,
            height=30,
            fg_color=SURFACE,
            button_color=SURFACE_CONTAINER_HIGH,
            button_hover_color=SURFACE_CONTAINER_HIGHEST,
            text_color=INK,
            font=ctk.CTkFont(FONT_UI, 11),
        )
        self.wt_result_column_menu.grid(row=0, column=1, padx=(8, 6), pady=6)
        ctk.CTkButton(
            preview_header,
            text="Export Figure",
            command=self.export_current_wt_figure,
            width=106,
            height=30,
            fg_color=SURFACE,
            hover_color=SURFACE_CONTAINER_HIGH,
            text_color=PRIMARY,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(FONT_UI, 11, "bold"),
        ).grid(row=0, column=2, padx=(0, 8), pady=6)
        self.wt_preview_host = ctk.CTkFrame(preview, fg_color="#fbfcfe", corner_radius=6)
        self.wt_preview_host.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.wt_preview_host.grid_columnconfigure(0, weight=1)
        self.wt_preview_host.grid_rowconfigure(0, weight=1)
        self._draw_empty_wt_preview()

    def _load_wavelet_config(self, config: dict[str, Any]) -> None:
        """Apply persisted WT defaults while leaving file-specific columns untouched."""

        values = config.get("wavelet_transform", {})
        self.wt_calc_k_min_var.set(str(values.get("k_min", 2.0)))
        self.wt_calc_k_max_var.set(str(values.get("k_max", 12.0)))
        delta_k = values.get("delta_k")
        self.wt_delta_k_var.set("" if delta_k is None else str(delta_k))
        self.wt_r_min_var.set(str(values.get("r_min", 0.5)))
        self.wt_r_max_var.set(str(values.get("r_max", 4.0)))
        delta_r = values.get("delta_r")
        self.wt_delta_r_var.set("" if delta_r is None else str(delta_r))
        self.wt_k_weight_var.set(str(values.get("k_weight", 0)))
        self.wt_wavelet_var.set(str(values.get("wavelet", "morlet")).title())
        self.wt_sigma_var.set(str(values.get("sigma", 1.0)))
        self.wt_eta_var.set(str(values.get("eta", 10.0)))
        self.wt_n_order_var.set(str(values.get("n_order", 100)))
        self.wt_compatibility_var.set(bool(values.get("compatibility_mode", True)))
        self.wt_cmap_var.set(str(config.get("plots", {}).get("wt_cmap", "magma")))

    def _build_wt_file_card(self, parent: ctk.CTkFrame) -> None:
        card = self._panel(parent)
        card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Input and columns", font=ctk.CTkFont(FONT_UI, 16, "bold"), text_color=INK).grid(
            row=0, column=0, sticky="w", padx=14, pady=(14, 2)
        )
        ctk.CTkLabel(
            card,
            text="Column numbers are one-based, matching wtEXAFS. Energy/index columns are excluded automatically.",
            font=ctk.CTkFont(FONT_UI, 11),
            text_color=INK_MUTED,
            wraplength=370,
            justify="left",
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 12))
        body.grid_columnconfigure(0, weight=1)
        self._wt_path_field(body, 0, "ATHENA CHI(K) FILE", self.wt_input_var, self.choose_wt_input)
        self._wt_path_field(body, 1, "WT AUTO-SAVE FOLDER", self.wt_output_dir_var, self.choose_wt_output_dir)
        column_grid = ctk.CTkFrame(body, fg_color="transparent")
        column_grid.grid(row=2, column=0, sticky="ew", padx=6, pady=4)
        for column in range(2):
            column_grid.grid_columnconfigure(column, weight=1)
        self._wt_entry(column_grid, 0, 0, "k column", self.wt_k_column_var)
        self._wt_entry(column_grid, 0, 1, "chi columns", self.wt_chi_columns_var)
        ctk.CTkLabel(
            body,
            textvariable=self.wt_file_info_var,
            text_color=INK_MUTED,
            font=ctk.CTkFont(FONT_MONO, 10),
            wraplength=372,
            justify="left",
        ).grid(row=3, column=0, sticky="w", padx=8, pady=(4, 0))

    def _build_wt_parameter_card(self, parent: ctk.CTkFrame) -> None:
        card = self._panel(parent)
        card.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Transformation parameters", font=ctk.CTkFont(FONT_UI, 16, "bold"), text_color=INK).grid(
            row=0, column=0, sticky="w", padx=14, pady=(14, 2)
        )
        ctk.CTkLabel(
            card,
            text="For marked.chik3, additional k-weight should normally remain 0.",
            font=ctk.CTkFont(FONT_UI, 11),
            text_color=INK_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 12))
        for column in range(2):
            body.grid_columnconfigure(column, weight=1)
        fields = (
            (0, 0, "k min", self.wt_calc_k_min_var),
            (0, 1, "k max", self.wt_calc_k_max_var),
            (1, 0, "delta k", self.wt_delta_k_var),
            (1, 1, "delta R (blank=auto)", self.wt_delta_r_var),
            (2, 0, "R min", self.wt_r_min_var),
            (2, 1, "R max", self.wt_r_max_var),
            (3, 0, "Morlet sigma", self.wt_sigma_var),
            (3, 1, "Morlet eta", self.wt_eta_var),
            (4, 0, "Cauchy n order", self.wt_n_order_var),
        )
        for row, column, label, variable in fields:
            self._wt_entry(body, row, column, label, variable)

        wavelet_host = ctk.CTkFrame(body, fg_color="transparent")
        wavelet_host.grid(row=4, column=1, sticky="ew", padx=6, pady=4)
        wavelet_host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(wavelet_host, text="WAVELET", text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkOptionMenu(
            wavelet_host,
            values=["Morlet", "Cauchy"],
            variable=self.wt_wavelet_var,
            height=32,
            fg_color=SURFACE,
            button_color=SURFACE_CONTAINER_HIGH,
            button_hover_color=SURFACE_CONTAINER_HIGHEST,
            text_color=INK,
        ).grid(row=1, column=0, sticky="ew", pady=(3, 0))

        weight_host = ctk.CTkFrame(body, fg_color="transparent")
        weight_host.grid(row=5, column=0, columnspan=2, sticky="ew", padx=6, pady=4)
        weight_host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            weight_host,
            text="ADDITIONAL K-WEIGHT",
            text_color=INK_MUTED,
            font=ctk.CTkFont(FONT_MONO, 9, "bold"),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkSegmentedButton(
            weight_host,
            values=["0", "1", "2", "3"],
            variable=self.wt_k_weight_var,
            selected_color=PRIMARY_CONTAINER,
            selected_hover_color="#c7d2fe",
            unselected_color=SURFACE_CONTAINER,
            text_color=INK,
            font=ctk.CTkFont(FONT_UI, 11, "bold"),
        ).grid(row=1, column=0, sticky="w", pady=(3, 0))

        bottom = ctk.CTkFrame(body, fg_color="transparent")
        bottom.grid(row=6, column=0, columnspan=2, sticky="ew", padx=6, pady=(6, 2))
        bottom.grid_columnconfigure(0, weight=1)
        ctk.CTkCheckBox(
            bottom,
            text="Strict wtEXAFS 0.2.1 compatibility",
            variable=self.wt_compatibility_var,
            fg_color=PRIMARY,
            hover_color=PRIMARY_HOVER,
            border_color=BORDER,
            text_color=INK,
            font=ctk.CTkFont(FONT_UI, 11),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkOptionMenu(
            bottom,
            values=["magma", "viridis", "plasma", "inferno", "cividis", "turbo", "rainbow"],
            variable=self.wt_cmap_var,
            width=120,
            height=30,
            fg_color=SURFACE,
            button_color=SURFACE_CONTAINER_HIGH,
            button_hover_color=SURFACE_CONTAINER_HIGHEST,
            text_color=INK,
        ).grid(row=0, column=1, sticky="e")

    def _build_wt_action_card(self, parent: ctk.CTkFrame) -> None:
        card = self._panel(parent)
        card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        self.wt_run_button = ctk.CTkButton(
            card,
            text="Run WT-EXAFS",
            command=self.start_wavelet_transform,
            height=40,
            corner_radius=8,
            fg_color=PRIMARY,
            hover_color=PRIMARY_HOVER,
            text_color="#ffffff",
            font=ctk.CTkFont(FONT_UI, 13, "bold"),
        )
        self.wt_run_button.grid(row=0, column=0, columnspan=2, sticky="ew", padx=14, pady=(14, 8))
        ctk.CTkButton(
            card,
            text="Open WT Folder",
            command=self.open_wt_output,
            height=32,
            fg_color=SURFACE,
            hover_color=SURFACE_CONTAINER_HIGH,
            text_color=INK,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(FONT_UI, 11, "bold"),
        ).grid(row=1, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 8))
        ctk.CTkLabel(
            card,
            textvariable=self.wt_status_var,
            text_color=SUCCESS,
            font=ctk.CTkFont(FONT_MONO, 10, "bold"),
            wraplength=370,
            justify="left",
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 14))

    def _wt_path_field(self, parent: ctk.CTkFrame, row: int, label: str, variable: ctk.StringVar, command: Any) -> None:
        host = ctk.CTkFrame(parent, fg_color="transparent")
        host.grid(row=row, column=0, sticky="ew", padx=6, pady=4)
        host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(host, text=label, text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 9, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        ctk.CTkEntry(
            host,
            textvariable=variable,
            height=32,
            fg_color=SURFACE,
            border_color=BORDER,
            text_color=INK,
            font=ctk.CTkFont(FONT_UI, 11),
        ).grid(row=1, column=0, sticky="ew", pady=(3, 0))
        ctk.CTkButton(
            host,
            text="Browse",
            command=command,
            width=66,
            height=32,
            fg_color=SURFACE,
            hover_color=SURFACE_CONTAINER_HIGH,
            text_color=PRIMARY,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(FONT_UI, 10, "bold"),
        ).grid(row=1, column=1, padx=(6, 0), pady=(3, 0))

    def _wt_entry(self, parent: ctk.CTkFrame, row: int, column: int, label: str, variable: ctk.StringVar) -> None:
        host = ctk.CTkFrame(parent, fg_color="transparent")
        host.grid(row=row, column=column, sticky="ew", padx=6, pady=4)
        host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(host, text=label.upper(), text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkEntry(
            host,
            textvariable=variable,
            height=32,
            fg_color=SURFACE,
            border_color=BORDER,
            text_color=INK,
            font=ctk.CTkFont(FONT_UI, 11),
        ).grid(row=1, column=0, sticky="ew", pady=(3, 0))

    def choose_wt_input(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose Athena chi(k) data",
            filetypes=(
                ("Athena chi(k)", "*.chik3 *.chik2 *.chik *.chi"),
                ("Text data", "*.txt *.dat"),
                ("All files", "*.*"),
            ),
        )
        if path:
            self._set_wt_input(Path(path))

    def choose_wt_output_dir(self) -> None:
        path = filedialog.askdirectory(title="Choose the parent output folder for WT files")
        if path:
            selected = Path(path)
            wt_folder = selected if selected.name.lower() == "wt" else selected / "WT"
            self.wt_output_dir_var.set(str(wt_folder))

    def _sync_wt_output_folder(self) -> None:
        """Keep the WT destination under the currently selected project output."""

        output_root = Path(self.output_var.get().strip() or DEFAULT_OUTPUT_ROOT)
        wt_folder = output_root if output_root.name.lower() == "wt" else output_root / "WT"
        self.wt_output_dir_var.set(str(wt_folder))

    def use_selected_sample_for_wt(self) -> None:
        selected = [name for name, variable in self.preview_sample_vars.items() if bool(variable.get())]
        names = selected or [sample.name for sample in self.latest_samples]
        for sample_name in names:
            sample = self.preview_sample_files.get(sample_name)
            if sample is None:
                sample = next((item for item in self.latest_samples if item.name == sample_name), None)
            if sample is None:
                continue
            path = sample.first("k_space")
            if path is not None:
                self._set_wt_input(path)
                return
        messagebox.showinfo(APP_TITLE, "Scan the data folder or choose a marked.chik3 file first.")

    def _set_wt_input(self, path: Path) -> None:
        try:
            from xafs_software.wavelet import inspect_athena_chik

            info = inspect_athena_chik(path)
            self.wt_input_var.set(str(path))
            self._sync_wt_output_folder()
            self.wt_k_column_var.set(str(info.suggested_k_column + 1))
            self.wt_chi_columns_var.set(" ".join(str(index + 1) for index in info.suggested_chi_columns))
            preferred_min = max(info.k_min, self._float_or_default(self.cfg_k_min.get(), info.k_min))
            preferred_max = min(info.k_max, self._float_or_default(self.cfg_k_max.get(), info.k_max))
            if preferred_max <= preferred_min:
                preferred_min, preferred_max = info.k_min, info.k_max
            self.wt_calc_k_min_var.set("{:.6g}".format(preferred_min))
            self.wt_calc_k_max_var.set("{:.6g}".format(preferred_max))
            self.wt_delta_k_var.set("{:.8g}".format(info.delta_k))
            detected = "k{}".format(info.source_k_weight) if info.source_k_weight is not None else "unknown"
            labels = ", ".join("{}:{}".format(index + 1, label) for index, label in enumerate(info.column_labels))
            self.wt_file_info_var.set(
                "{} rows | k={:.4g}-{:.4g} A^-1 | input weight={}\n{}".format(
                    info.row_count, info.k_min, info.k_max, detected, labels
                )
            )
            self.wt_status_var.set("Input inspected; review columns and run WT-EXAFS.")
            self._append_log("WT input selected: {}".format(path))
        except Exception as exc:
            messagebox.showerror(APP_TITLE, "Could not inspect WT input:\n{}".format(exc))
            self._append_log("WT input inspection failed: {}".format(exc))

    def start_wavelet_transform(self) -> None:
        try:
            options = self._wavelet_job_options()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, "Invalid WT setting:\n{}".format(exc))
            return
        self.wt_status_var.set("WT calculation is running...")
        self._start_task("WT-EXAFS", self._wavelet_worker, options)

    def _wavelet_job_options(self) -> dict[str, Any]:
        input_path = Path(self.wt_input_var.get().strip())
        if not input_path.is_file():
            raise ValueError("choose a valid chi(k) input file")
        output_text = self.wt_output_dir_var.get().strip()
        output_dir = Path(output_text) if output_text else Path(self.output_var.get().strip() or DEFAULT_OUTPUT_ROOT) / "WT"
        if output_dir.name.lower() != "wt":
            output_dir = output_dir / "WT"
            self.wt_output_dir_var.set(str(output_dir))
        k_column = int(self.wt_k_column_var.get()) - 1
        chi_columns = self._parse_wt_columns(self.wt_chi_columns_var.get())
        delta_r_text = self.wt_delta_r_var.get().strip()
        return {
            "input_path": input_path,
            "output_dir": output_dir,
            "k_column": k_column,
            "chi_columns": chi_columns,
            "k_min": float(self.wt_calc_k_min_var.get()),
            "k_max": float(self.wt_calc_k_max_var.get()),
            "delta_k": float(self.wt_delta_k_var.get()),
            "r_min": float(self.wt_r_min_var.get()),
            "r_max": float(self.wt_r_max_var.get()),
            "delta_r": float(delta_r_text) if delta_r_text else None,
            "k_weight": int(self.wt_k_weight_var.get()),
            "wavelet": self.wt_wavelet_var.get().lower(),
            "sigma": float(self.wt_sigma_var.get()),
            "eta": float(self.wt_eta_var.get()),
            "n_order": float(self.wt_n_order_var.get()),
            "compatibility_mode": bool(self.wt_compatibility_var.get()),
            "cmap": self.wt_cmap_var.get(),
            "dpi": int(self.cfg_dpi.get()),
        }

    def _wavelet_worker(self, options: dict[str, Any]) -> Any:
        from xafs_software.wavelet import WTConfig, write_wt_artifacts

        config = WTConfig(
            k_min=options["k_min"],
            k_max=options["k_max"],
            delta_k=options["delta_k"],
            r_min=options["r_min"],
            r_max=options["r_max"],
            delta_r=options["delta_r"],
            k_weight=options["k_weight"],
            wavelet=options["wavelet"],
            sigma=options["sigma"],
            eta=options["eta"],
            n_order=options["n_order"],
            compatibility_mode=options["compatibility_mode"],
        )
        return write_wt_artifacts(
            options["input_path"],
            config=config,
            output_dir=options["output_dir"],
            k_column=options["k_column"],
            chi_columns=options["chi_columns"],
            cmap=options["cmap"],
            dpi=options["dpi"],
            export_images=False,
        )

    def _show_wavelet_result(self, artifacts: Any) -> None:
        self.wt_artifacts = artifacts
        self.wt_result = artifacts.result
        labels = list(artifacts.result.column_labels)
        self.wt_result_column_menu.configure(values=labels or ["No result"])
        self.wt_result_column_var.set(labels[0] if labels else "No result")
        self.wt_status_var.set("Saved {}".format(artifacts.txt_path.name))
        self._append_log("WT data: {}".format(artifacts.txt_path))
        self._append_log("WT parameters: {}".format(artifacts.parameters_path))
        self._draw_wt_result()
        self.summary_var.set(
            "WT-EXAFS complete for {}. Data and parameters were saved in the WT folder; rerunning overwrites these files.".format(
                artifacts.result.source_path.name if artifacts.result.source_path else "input"
            )
        )

    def _draw_wt_result(self) -> None:
        if self.wt_result is None:
            self._draw_empty_wt_preview()
            return
        try:
            from xafs_software.wavelet import plot_wt

            label = self.wt_result_column_var.get()
            index = self.wt_result.column_labels.index(label) if label in self.wt_result.column_labels else 0
            figure, _axis = plot_wt(self.wt_result, spectrum_index=index, cmap=self.wt_cmap_var.get())
            self._show_wt_figure(figure)
        except Exception as exc:
            self._append_log("WT preview failed: {}".format(exc))
            self._draw_empty_wt_preview("WT result was saved, but the preview could not be rendered.")

    def _draw_empty_wt_preview(self, message: str = "Choose a chi(k) file and click Run WT-EXAFS") -> None:
        figure = Figure(figsize=(7.2, 5.2), dpi=100)
        axis = figure.add_subplot(111)
        axis.set_facecolor("#fbfcfe")
        axis.text(0.5, 0.5, message, ha="center", va="center", color=INK_MUTED, fontsize=11)
        axis.set_xticks([])
        axis.set_yticks([])
        for spine in axis.spines.values():
            spine.set_color(BORDER)
        figure.tight_layout(pad=1.0)
        self._show_wt_figure(figure)

    def _show_wt_figure(self, figure: Figure) -> None:
        previous = self._wt_current_figure
        self._wt_current_figure = figure
        if self.wt_canvas is not None:
            self.wt_canvas.get_tk_widget().destroy()
            self.wt_canvas = None
        if previous is not None and previous is not figure:
            previous.clear()
        self.wt_canvas = FigureCanvasTkAgg(figure, master=self.wt_preview_host)
        self.wt_canvas.draw()
        self.wt_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

    def export_current_wt_figure(self) -> None:
        if self._wt_current_figure is None or self.wt_result is None:
            messagebox.showinfo(APP_TITLE, "Run WT-EXAFS first.")
            return
        path = filedialog.asksaveasfilename(
            title="Export WT figure",
            defaultextension=".png",
            filetypes=(("PNG image", "*.png"), ("PDF figure", "*.pdf"), ("SVG figure", "*.svg")),
        )
        if path:
            self._wt_current_figure.savefig(path, dpi=int(self.cfg_dpi.get()), bbox_inches="tight")
            self._append_log("WT figure exported: {}".format(path))

    def open_wt_output(self) -> None:
        if self.wt_artifacts is None:
            messagebox.showinfo(APP_TITLE, "Run WT-EXAFS first.")
            return
        self._open_path(self.wt_artifacts.txt_path.parent)

    def _parse_wt_columns(self, value: str) -> tuple[int, ...]:
        tokens = value.replace(",", " ").replace(";", " ").split()
        if not tokens:
            raise ValueError("enter at least one chi(k) column")
        columns = tuple(sorted({int(token) - 1 for token in tokens}))
        if any(column < 0 for column in columns):
            raise ValueError("column numbers must start from 1")
        return columns

    def _float_or_default(self, value: str, default: float) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
