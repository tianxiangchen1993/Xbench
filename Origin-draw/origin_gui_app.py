from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import ttk
from typing import ParamSpec, Protocol, final

from origin_export_panel import OriginExportPanel
from origin_gui_jobs import ActionButton, GuiServices, JobRunner, UiCallback
from origin_gui_theme import (
    COLORS,
    MONO_FONT,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    SPACE_XS,
    STATUS_STYLES,
    StatusKind,
    configure_theme,
)
from origin_job_protocol import OriginJobRequest

P = ParamSpec("P")


@dataclass(frozen=True, slots=True)
class _TkScheduler:
    root: tk.Misc

    def after(self, delay_ms: int, callback: Callable[P, None], *args: P.args, **kwargs: P.kwargs) -> str:
        def invoke() -> None:
            callback(*args, **kwargs)

        return self.root.after(delay_ms, invoke)


class _GuiJobRunner(Protocol):
    busy: bool

    def submit(self, request: OriginJobRequest, success_callback: UiCallback) -> bool: ...

    def register_action(self, button: ActionButton) -> None: ...

    def close(self) -> None: ...


@final
class OriginGui(tk.Tk):
    def __init__(self, job_runner: _GuiJobRunner | None = None, *, start_hidden: bool = False) -> None:
        super().__init__()
        if start_hidden:
            self.withdraw()
        self.title("Origin Total Scattering GUI")
        self.geometry("1260x820")
        self.minsize(1040, 780)
        _ = self.configure(background=COLORS["surface_primary"])
        configure_theme(self)

        header = ttk.Frame(self, style="App.TFrame")
        header.pack(fill=tk.X, padx=SPACE_LG, pady=(SPACE_MD, SPACE_XS))
        ttk.Label(header, text="Origin Total Scattering", style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(
            header,
            text="PDF Data preview, Origin project export and pixel verification",
            style="Muted.TLabel",
        ).pack(side=tk.LEFT, padx=(SPACE_LG, 0), pady=(SPACE_SM, 0))

        log_frame = ttk.Frame(self, style="Secondary.TFrame")
        ttk.Label(log_frame, text="Run log").pack(anchor=tk.W)
        log_body = ttk.Frame(log_frame, style="Secondary.TFrame")
        log_body.pack(fill=tk.BOTH, expand=True, pady=(SPACE_XS, 0))
        self.log_text = tk.Text(
            log_body,
            height=2,
            wrap=tk.WORD,
            state=tk.DISABLED,
            background=COLORS["surface_inset"],
            foreground=COLORS["text_primary"],
            insertbackground=COLORS["text_primary"],
            selectbackground=COLORS["accent_primary"],
            font=MONO_FONT,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=COLORS["border_default"],
            highlightcolor=COLORS["focus"],
        )
        log_widget_name = str(self.log_text)

        def scroll_log(*args: str) -> None:
            _ = self.tk.call(log_widget_name, "yview", *args)

        scrollbar = ttk.Scrollbar(log_body, orient=tk.VERTICAL, command=scroll_log)
        _ = self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.status_var = tk.StringVar(value="Ready")
        self.status_label = ttk.Label(self, textvariable=self.status_var, style="Status.TLabel", anchor=tk.W)
        self.status_label.pack(side=tk.BOTTOM, fill=tk.X, padx=SPACE_MD, pady=(0, SPACE_SM))
        log_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=SPACE_MD, pady=(0, SPACE_XS))

        self.job_runner = job_runner or JobRunner(_TkScheduler(self), self._log, self._report_job_error)
        services = GuiServices(
            submit=self.job_runner.submit,
            log=self._log,
            set_status=self._set_status,
            register_action=self.job_runner.register_action,
        )
        self.export_panel = OriginExportPanel(self, services)
        self.export_panel.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=SPACE_MD, pady=(SPACE_XS, SPACE_SM))
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    @property
    def worker_busy(self) -> bool:
        return self.job_runner.busy

    def _log(self, text: str) -> None:
        _ = self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, text + "\n")
        self.log_text.see(tk.END)
        _ = self.log_text.configure(state=tk.DISABLED)

    def _set_status(self, text: str, kind: StatusKind = "ready") -> None:
        self.status_var.set(text)
        _ = self.status_label.configure(style=STATUS_STYLES[kind])

    def _report_job_error(self, title: str, message: str, details: str) -> None:
        self._log(f"{title}: {message}")
        self._log(details)
        self._set_status(title, "error")

    def _on_close(self) -> None:
        if self.job_runner.busy:
            self._log("A task is still running: Wait for the current Origin job to finish before closing the window.")
            self._set_status("A task is still running", "warning")
            return
        self.job_runner.close()
        self.destroy()


if __name__ == "__main__":
    app = OriginGui()
    app.mainloop()
