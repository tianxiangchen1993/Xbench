"""Application window, header, sidebar navigation, and entry point."""
from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from xafs_software import style

from .theme import (
    APP_BG,
    APP_TITLE,
    DEFAULT_CONFIG,
    DEFAULT_DATA_ROOT,
    DEFAULT_OUTPUT_ROOT,
    FONT_UI,
    INK_MUTED,
    PRIMARY,
    PRIMARY_CONTAINER,
    PRIMARY_HOVER,
    SIDEBAR_ACTIVE,
    SIDEBAR_BG,
    SIDEBAR_MUTED,
    TITLE_BG,
)

from .widgets import WidgetsMixin
from .dashboard import DashboardMixin
from .plot_setup import PlotSetupMixin
from .logs import LogsMixin
from .workers import WorkersMixin
from .results import ResultsMixin
from .preview import PreviewMixin
from .wavelet import WaveletMixin


class XafsGui(
    WidgetsMixin,
    DashboardMixin,
    PlotSetupMixin,
    LogsMixin,
    WorkersMixin,
    ResultsMixin,
    PreviewMixin,
    WaveletMixin,
):
    """Main XAFS Plotter application window."""

    def __init__(self, root: ctk.CTk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1360x860")
        self.root.minsize(1100, 700)
        self.root.configure(fg_color=APP_BG)

        self.events: queue.Queue[tuple[str, str, Any]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.report_path: Path | None = None
        self.manifest_path: Path | None = None
        self.background_job: str | None = None

        self.config_var = ctk.StringVar(value=DEFAULT_CONFIG)
        self.data_var = ctk.StringVar(value=DEFAULT_DATA_ROOT)
        self.output_var = ctk.StringVar(value=DEFAULT_OUTPUT_ROOT)
        self.origin_var = ctk.BooleanVar(value=False)
        self.status_var = ctk.StringVar(value="Ready")
        self.summary_var = ctk.StringVar(value="No run yet")
        self.samples_var = ctk.StringVar(value="0")
        self.artifacts_var = ctk.StringVar(value="0")
        self.warning_var = ctk.StringVar(value="0")
        self.preview_mode_var = ctk.StringVar(value="XANES")
        self.preview_context_var = ctk.StringVar(value="Sample: none")
        self.preview_chart_title_var = ctk.StringVar(value="Normalized Absorption")
        self.preview_params_title_var = ctk.StringVar(value="Global Metrics")
        self.wavelet_column_var = ctk.StringVar(value="")
        self.fit_dataset_var = ctk.StringVar(value="")
        self.fit_view_var = ctk.StringVar(value="R Mag")
        self.show_derivative_var = ctk.BooleanVar(value=False)
        self.show_fit_residual_var = ctk.BooleanVar(value=True)
        self.preview_sample_vars: dict[str, ctk.BooleanVar] = {}
        self.preview_sample_files: dict[str, Any] = {}
        self.preview_results: dict[str, Any] = {}
        self.wavelet_option_map: dict[str, tuple[str, str]] = {}
        self.fit_dataset_map: dict[str, tuple[str, str]] = {}
        self.preview_canvas: FigureCanvasTkAgg | None = None
        self._preview_zoom_selectors: list[Any] = []
        self._current_figure: Figure | None = None  # kept for Expand / Export toolbar buttons
        self.current_view = "Project"
        self.top_nav_buttons: dict[str, ctk.CTkButton] = {}
        self.console_nav_buttons: dict[str, ctk.CTkButton] = {}
        self.current_console_section = "Project"
        self.beginner_mode_var = ctk.BooleanVar(value=True)
        self.edge_element_var = ctk.StringVar(value="—")
        self.edge_edge_var = ctk.StringVar(value="—")
        self.edge_e0_var = ctk.StringVar(value="—")
        self.edge_window_var = ctk.StringVar(value="—")
        self.edge_curve_count_var = ctk.StringVar(value="—")
        self.edge_warning_count_var = ctk.StringVar(value="—")
        self.fit_result_status_var = ctk.StringVar(value="")
        self.log_filter_var = ctk.StringVar(value="All")
        self.log_filter_buttons: dict[str, ctk.CTkButton] = {}
        self.log_lines: list[str] = []
        self.latest_samples: list[Any] = []
        self.latest_result: Any | None = None

        # Beginner workflow state: "idle" | "running" | "done" | "error"
        self.step_state: dict[str, str] = {
            "data": "idle",
            "output": "idle",
            "scan": "idle",
            "run": "idle",
            "result": "idle",
        }
        self.step_labels: dict[str, ctk.CTkLabel] = {}

        # Plot Setup config vars (bound to editable fields).  Seeded from the
        # shared defaults so the GUI, the config file, and both renderers agree
        # before any config is loaded.
        self.cfg_k_min = ctk.StringVar(value=str(style.DEFAULT_K_RANGE[0]))
        self.cfg_k_max = ctk.StringVar(value=str(style.DEFAULT_K_RANGE[1]))
        self.cfg_r_min = ctk.StringVar(value=str(style.DEFAULT_R_RANGE[0]))
        self.cfg_r_max = ctk.StringVar(value=str(style.DEFAULT_R_RANGE[1]))
        self.cfg_k_weight = ctk.StringVar(value=str(style.DEFAULT_K_WEIGHT))
        self.cfg_dpi = ctk.StringVar(value="600")
        self.cfg_wt_cmap = ctk.StringVar(value="magma")
        self._init_wavelet_state()

        self._build_ui()
        self.root.after_idle(self.load_config_defaults)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self) -> None:
        self._style_treeview()
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        shell = ctk.CTkFrame(self.root, fg_color=APP_BG, corner_radius=0)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.grid_columnconfigure(0, weight=0)
        shell.grid_columnconfigure(1, weight=1)
        shell.grid_rowconfigure(1, weight=1)

        self._build_header(shell)
        self._build_sidebar(shell)
        self._build_workspace(shell)

    def _build_header(self, parent: ctk.CTkFrame) -> None:
        header = ctk.CTkFrame(parent, fg_color=TITLE_BG, corner_radius=0, height=64)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_propagate(False)
        header.grid_columnconfigure(0, weight=1)

        toolbar = ctk.CTkFrame(header, fg_color=TITLE_BG, corner_radius=0, height=64)
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.grid_propagate(False)
        toolbar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            toolbar,
            text="XAFS Plotter  v0.7.1",
            font=ctk.CTkFont(FONT_UI, 15, "bold"),
            text_color="#f8fafc",
        ).grid(row=0, column=0, sticky="w", padx=(16, 12), pady=13)

        self.open_output_button = self._header_tool_button(
            toolbar, "Open Output", self.open_output
        )
        self.open_output_button.grid(row=0, column=2, sticky="e", padx=(0, 10), pady=13)

        # Progress bar — shown only during background tasks
        self.progress_bar = ctk.CTkProgressBar(
            toolbar,
            mode="indeterminate",
            width=110,
            height=6,
            corner_radius=4,
            fg_color="#1f2937",
            progress_color="#38bdf8",
        )
        self.progress_bar.grid(row=0, column=3, sticky="e", padx=(0, 8))
        self.progress_bar.grid_remove()  # hidden until task starts

        self.status_chip = ctk.CTkLabel(
            toolbar,
            textvariable=self.status_var,
            height=24,
            corner_radius=12,
            fg_color="#14352f",
            text_color="#d1fae5",
            font=ctk.CTkFont(FONT_UI, 10, "bold"),
            padx=10,
        )
        self.status_chip.grid(row=0, column=4, sticky="e", padx=(0, 14))

    def _build_sidebar(self, parent: ctk.CTkFrame) -> None:
        outer = ctk.CTkFrame(parent, fg_color=SIDEBAR_BG, corner_radius=0, width=236)
        outer.grid(row=1, column=0, sticky="nsew")
        outer.grid_propagate(False)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            outer,
            text="XAFS Plotter",
            font=ctk.CTkFont(FONT_UI, 15, "bold"),
            text_color="#f8fafc",
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(14, 2))
        ctk.CTkLabel(
            outer,
            text="XAFS analysis workspace",
            font=ctk.CTkFont(FONT_UI, 10),
            text_color=SIDEBAR_MUTED,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(0, 12))

        nav = ctk.CTkFrame(outer, fg_color="transparent")
        nav.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 8))
        nav.grid_columnconfigure(0, weight=1)
        nav_items = [
            ("Project", "Project", None),
            ("WT-EXAFS", "WT-EXAFS", None),
            ("Results", "Results", None),
            ("Settings", "Settings", None),
            ("Logs", "Logs", None),
        ]
        for row, (label, view, mode) in enumerate(nav_items):
            button = ctk.CTkButton(
                nav,
                text=label,
                command=lambda item=label, target=view, preview_mode=mode: self._navigate_console(item, target, preview_mode),
                height=38,
                corner_radius=6,
                fg_color="transparent",
                hover_color="#1f2937",
                text_color=SIDEBAR_MUTED,
                anchor="w",
                font=ctk.CTkFont(FONT_UI, 12, "bold"),
            )
            button.grid(row=row, column=0, sticky="ew", pady=(0, 4))
            self.console_nav_buttons[label] = button
        self._sync_console_nav()

        footer = ctk.CTkFrame(outer, fg_color=SIDEBAR_BG, corner_radius=0)
        footer.grid(row=3, column=0, sticky="ew", padx=12, pady=10)
        footer.grid_columnconfigure(0, weight=1)
        self._project_status_row(footer, 0, "Samples", self.samples_var)
        self._project_status_row(footer, 1, "Artifacts", self.artifacts_var)
        self._project_status_row(footer, 2, "Warnings", self.warning_var)
        self.beginner_mode_switch = ctk.CTkSwitch(
            footer,
            text="Beginner mode",
            variable=self.beginner_mode_var,
            command=self._toggle_beginner_mode,
            switch_width=38,
            switch_height=20,
            fg_color=PRIMARY,
            progress_color=PRIMARY,
            button_color="#ffffff",
            button_hover_color="#e2e8f0",
            text_color=SIDEBAR_MUTED,
            font=ctk.CTkFont(FONT_UI, 11),
        )
        self.beginner_mode_switch.grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def _navigate_console(self, section: str, view: str, preview_mode: str | None = None) -> None:
        self.current_console_section = section
        if preview_mode is not None:
            self.preview_mode_var.set(preview_mode)
        self.show_view(view)
        self._sync_console_nav()

    def _sync_console_nav(self) -> None:
        for label, button in self.console_nav_buttons.items():
            active = label == self.current_console_section
            button.configure(
                fg_color=SIDEBAR_ACTIVE if active else "transparent",
                text_color="#ffffff" if active else SIDEBAR_MUTED,
                border_width=1 if active else 0,
                border_color="#60a5fa" if active else SIDEBAR_BG,
            )

    def _build_workspace(self, parent: ctk.CTkFrame) -> None:
        self.workspace = ctk.CTkFrame(parent, fg_color=APP_BG, corner_radius=0)
        self.workspace.grid(row=1, column=1, sticky="nsew", padx=0, pady=0)
        self.workspace.grid_columnconfigure(0, weight=1)
        self.workspace.grid_rowconfigure(0, weight=1)
        self.pages: dict[str, ctk.CTkFrame] = {}
        for name in ("Project", "WT-EXAFS", "Results", "Settings", "Logs"):
            page = ctk.CTkFrame(self.workspace, fg_color=APP_BG, corner_radius=0)
            page.grid(row=0, column=0, sticky="nsew")
            page.grid_columnconfigure(0, weight=1)
            self.pages[name] = page

        self._build_dashboard_page(self.pages["Project"])
        self._build_wavelet_page(self.pages["WT-EXAFS"])
        self._build_results_page(self.pages["Results"])
        self._build_plot_setup_page(self.pages["Settings"])
        self._build_logs_page(self.pages["Logs"])
        self.show_view(self.current_view)

    def _toggle_beginner_mode(self) -> None:
        if hasattr(self, "beginner_guide"):
            if self.beginner_mode_var.get():
                self.beginner_guide.grid()
            else:
                self.beginner_guide.grid_remove()
        self._append_log(
            "Beginner mode {}".format("enabled" if self.beginner_mode_var.get() else "disabled")
        )

    def show_view(self, name: str) -> None:
        if not hasattr(self, "pages") or name not in self.pages:
            return
        self.current_view = name
        self.pages[name].tkraise()
        for label, button in self.top_nav_buttons.items():
            active = label == name
            button.configure(
                fg_color=PRIMARY_CONTAINER if active else "transparent",
                text_color=PRIMARY if active else INK_MUTED,
                font=ctk.CTkFont(FONT_UI, 12, "bold" if active else "normal"),
            )
        if name == "Results":
            self.refresh_preview()
        elif name == "Logs":
            self._sync_log_widget()

    def on_close(self) -> None:
        if self.background_job is not None:
            try:
                self.root.after_cancel(self.background_job)
            except Exception:
                pass
            self.background_job = None
        self.root.destroy()


def main() -> int:
    root = ctk.CTk()
    XafsGui(root)
    root.mainloop()
    return 0
