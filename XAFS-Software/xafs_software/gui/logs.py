"""Logs page: terminal-style log view with severity filtering."""
from __future__ import annotations


import customtkinter as ctk

from .theme import (
    BORDER,
    ERROR,
    FONT_MONO,
    FONT_UI,
    INK,
    INK_MUTED,
    LOG_BG,
    LOG_BORDER,
    PRIMARY,
    PRIMARY_CONTAINER,
    SURFACE_CONTAINER_HIGH,
    SURFACE_MUTED,
)


class LogsMixin:
    """Logs page: terminal-style log view with severity filtering."""

    def _build_logs_page(self, workspace: ctk.CTkFrame) -> None:
        workspace.grid_columnconfigure(0, weight=1)
        workspace.grid_rowconfigure(1, weight=1)
        header = self._panel(workspace)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Session Logs", font=ctk.CTkFont(FONT_UI, 22, "bold"), text_color=INK).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 0))
        ctk.CTkLabel(header, text="Actions, warnings, and errors from the current XAFS Plotter session.", font=ctk.CTkFont(FONT_UI, 12), text_color=INK_MUTED).grid(row=1, column=0, sticky="w", padx=14, pady=(2, 12))
        for index, label in enumerate(("All", "INFO", "WARN", "ERROR")):
            button = ctk.CTkButton(
                header,
                text=label,
                command=lambda severity=label: self.set_log_filter(severity),
                height=30,
                width=72,
                corner_radius=6,
                fg_color=SURFACE_MUTED,
                hover_color=SURFACE_CONTAINER_HIGH,
                text_color=INK_MUTED,
                border_width=1,
                border_color=BORDER,
                font=ctk.CTkFont(FONT_MONO, 11),
            )
            button.grid(row=0, column=index + 1, rowspan=2, padx=(4, 0), pady=12)
            self.log_filter_buttons[label] = button
        ctk.CTkButton(
            header,
            text="Clear Terminal",
            command=self.clear_log,
            height=30,
            width=120,
            corner_radius=6,
            fg_color="#ffdad6",
            hover_color="#f5c3bd",
            text_color=ERROR,
            font=ctk.CTkFont(FONT_UI, 11, "bold"),
        ).grid(row=0, column=5, rowspan=2, padx=(10, 14), pady=12)

        terminal = ctk.CTkFrame(workspace, fg_color=LOG_BG, corner_radius=8, border_width=1, border_color=LOG_BORDER)
        terminal.grid(row=1, column=0, sticky="nsew")
        terminal.grid_columnconfigure(0, weight=1)
        terminal.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(terminal, fg_color="#2d3133", corner_radius=0, height=34)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(bar, text="● ● ●", text_color="#fe932c", font=ctk.CTkFont(FONT_UI, 12, "bold")).grid(row=0, column=0, padx=12, pady=7)
        ctk.CTkLabel(bar, text="XAFS Plotter session log", text_color="#d8dadc", font=ctk.CTkFont(FONT_MONO, 11)).grid(row=0, column=1, sticky="w", pady=7)
        ctk.CTkLabel(bar, text="In memory", text_color="#94a3b8", font=ctk.CTkFont(FONT_MONO, 10)).grid(row=0, column=2, padx=12, pady=7)
        self.log = ctk.CTkTextbox(
            terminal,
            wrap="word",
            fg_color=LOG_BG,
            text_color="#eff1f3",
            border_width=0,
            corner_radius=0,
            font=ctk.CTkFont(FONT_MONO, 12),
        )
        self.log.grid(row=1, column=0, sticky="nsew", padx=12, pady=12)
        self.log.configure(state="disabled")
        self._sync_log_filter_buttons()
        self._sync_log_widget()

    def _append_log(self, message: str) -> None:
        self.log_lines.append(message.rstrip())
        if len(self.log_lines) > 1000:
            self.log_lines = self.log_lines[-1000:]
        self._sync_workbench_log()
        if not hasattr(self, "log"):
            return
        self._sync_log_widget()

    def set_log_filter(self, severity: str) -> None:
        if severity not in {"All", "INFO", "WARN", "ERROR"}:
            return
        self.log_filter_var.set(severity)
        self._sync_log_filter_buttons()
        self._sync_log_widget()

    def _sync_log_filter_buttons(self) -> None:
        current = self.log_filter_var.get()
        for severity, button in self.log_filter_buttons.items():
            active = severity == current
            button.configure(
                fg_color=PRIMARY_CONTAINER if active else SURFACE_MUTED,
                text_color=PRIMARY if active else INK_MUTED,
                font=ctk.CTkFont(FONT_MONO, 11, "bold" if active else "normal"),
            )

    def _filtered_log_lines(self) -> list[str]:
        severity = self.log_filter_var.get()
        if severity == "All":
            return list(self.log_lines)
        return [line for line in self.log_lines if self._log_line_matches_filter(line, severity)]

    def _log_line_matches_filter(self, line: str, severity: str) -> bool:
        upper = line.upper()
        if severity == "ERROR":
            return "ERROR" in upper or "FAILED" in upper or "TRACEBACK" in upper
        if severity == "WARN":
            return "WARN" in upper or "WARNING" in upper
        if severity == "INFO":
            return not self._log_line_matches_filter(line, "WARN") and not self._log_line_matches_filter(line, "ERROR")
        return True

    def _sync_log_widget(self) -> None:
        if not hasattr(self, "log"):
            return
        self._sync_log_filter_buttons()
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        lines = self._filtered_log_lines()
        if lines:
            self.log.insert("1.0", "\n".join(lines) + "\n")
        elif self.log_lines:
            self.log.insert("1.0", f"[INFO] No log entries match filter: {self.log_filter_var.get()}.\n")
        else:
            self.log.insert("1.0", "[INFO] XAFS Plotter ready.\n[INFO] Waiting for a scan, analysis, or WT command.\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_log(self) -> None:
        self.log_lines.clear()
        self._sync_log_widget()
