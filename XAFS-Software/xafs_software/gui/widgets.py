"""Shared widget factory helpers used across GUI pages."""
from __future__ import annotations

from tkinter import ttk
from typing import Any, Callable

import customtkinter as ctk

from .theme import (
    ACCENT,
    BORDER,
    FONT_MONO,
    FONT_UI,
    INK,
    INK_MUTED,
    LOG_BG,
    LOG_BORDER,
    PRIMARY,
    PRIMARY_CONTAINER,
    PRIMARY_HOVER,
    SURFACE,
    SURFACE_CONTAINER,
    SURFACE_CONTAINER_HIGH,
)


class WidgetsMixin:
    """Shared widget factory helpers used across GUI pages."""

    def _header_tool_button(
        self,
        parent: ctk.CTkFrame,
        text: str,
        command: Callable[[], None],
        primary: bool = False,
    ) -> ctk.CTkButton:
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            height=38,
            corner_radius=5,
            fg_color=PRIMARY if primary else "#111827",
            hover_color=PRIMARY_HOVER if primary else "#1f2937",
            text_color="#ffffff" if primary else "#e5e7eb",
            border_width=1,
            border_color=PRIMARY if primary else "#334155",
            font=ctk.CTkFont(FONT_UI, 12, "bold" if primary else "normal"),
        )

    def _section_label(self, parent: ctk.CTkFrame, row: int, text: str) -> None:
        ctk.CTkLabel(
            parent,
            text=text.upper(),
            font=ctk.CTkFont(FONT_MONO, 9, "bold"),
            text_color=INK_MUTED,
        ).grid(row=row, column=0, sticky="w", padx=16, pady=(4, 6))

    def _terminal_panel(self, parent: ctk.CTkFrame, title: str) -> ctk.CTkFrame:
        panel = ctk.CTkFrame(parent, fg_color=LOG_BG, corner_radius=8, border_width=1, border_color=LOG_BORDER)
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(1, weight=1)
        header = ctk.CTkFrame(panel, fg_color="#2d3133", corner_radius=0, height=32)
        header.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(header, text=title, text_color="#dae2fd", font=ctk.CTkFont(FONT_MONO, 11, "bold")).pack(side="left", padx=12, pady=7)
        snippet = ctk.CTkTextbox(panel, fg_color=LOG_BG, text_color="#eff1f3", border_width=0, corner_radius=0, font=ctk.CTkFont(FONT_MONO, 11), height=128)
        snippet.grid(row=1, column=0, sticky="nsew", padx=12, pady=10)
        snippet.insert("1.0", "[INFO] XAFS Plotter ready.\n[INFO] No task has been run in this session.\n")
        snippet.configure(state="disabled")
        return panel

    def _cfg_entry_pair(
        self, parent: ctk.CTkFrame, row: int, column: int, label: str, variable: ctk.StringVar
    ) -> None:
        """Labelled entry field bound to a StringVar for Plot Setup."""
        host = ctk.CTkFrame(parent, fg_color="transparent")
        host.grid(row=row, column=column, sticky="ew", padx=8, pady=6)
        host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            host, text=label.upper(), text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 10, "bold")
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkEntry(
            host, textvariable=variable, height=34, corner_radius=6,
            fg_color=SURFACE, border_color=BORDER, text_color=INK, font=ctk.CTkFont(FONT_UI, 12),
        ).grid(row=1, column=0, sticky="ew", pady=(3, 0))

    def _setup_card(self, parent: ctk.CTkFrame, title: str, subtitle: str) -> ctk.CTkFrame:
        card = self._panel(parent)
        card.pack(fill="x", padx=0, pady=(0, 14))
        ctk.CTkLabel(card, text=title, font=ctk.CTkFont(FONT_UI, 18, "bold"), text_color=INK).pack(anchor="w", padx=16, pady=(16, 2))
        ctk.CTkLabel(card, text=subtitle, font=ctk.CTkFont(FONT_UI, 12), text_color=INK_MUTED).pack(anchor="w", padx=16, pady=(0, 10))
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="x", padx=8, pady=(0, 12))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        card.body = body  # type: ignore[attr-defined]
        return card

    def _setup_field(self, parent: ctk.CTkFrame, row: int, column: int, label: str, value: str) -> None:
        host = ctk.CTkFrame(parent, fg_color="transparent")
        host.grid(row=row, column=column, sticky="ew", padx=8, pady=6)
        host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(host, text=label.upper(), text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 10, "bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkEntry(host, height=34, corner_radius=6, fg_color=SURFACE, border_color=BORDER, text_color=INK, font=ctk.CTkFont(FONT_UI, 12)).grid(row=1, column=0, sticky="ew", pady=(3, 0))
        host.grid_slaves(row=1, column=0)[0].insert(0, value)

    def _setup_entry(self, parent: ctk.CTkFrame, row: int, label: str, variable: ctk.StringVar, command: Callable[[], None]) -> None:
        host = ctk.CTkFrame(parent, fg_color="transparent")
        host.grid(row=row, column=0, columnspan=2, sticky="ew", padx=8, pady=6)
        host.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(host, text=label.upper(), text_color=INK_MUTED, font=ctk.CTkFont(FONT_MONO, 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        ctk.CTkEntry(host, textvariable=variable, height=34, corner_radius=6, fg_color=SURFACE, border_color=BORDER, text_color=INK, font=ctk.CTkFont(FONT_UI, 12)).grid(row=1, column=0, sticky="ew", pady=(3, 0))
        ctk.CTkButton(host, text="Browse", command=command, width=78, height=34, corner_radius=6, fg_color=SURFACE, hover_color=SURFACE_CONTAINER_HIGH, text_color=PRIMARY, border_width=1, border_color=BORDER, font=ctk.CTkFont(FONT_UI, 11, "bold")).grid(row=1, column=1, padx=(6, 0), pady=(3, 0))

    def _property_row(self, parent: ctk.CTkFrame, row: int, label: str, variable: ctk.StringVar) -> None:
        host = ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=6, border_width=1, border_color=BORDER)
        host.grid(row=row, column=0, sticky="ew", padx=12, pady=(0, 6))
        host.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            host,
            text=label.upper(),
            font=ctk.CTkFont(FONT_MONO, 9, "bold"),
            text_color=INK_MUTED,
        ).grid(row=0, column=0, sticky="w", padx=(10, 6), pady=8)
        ctk.CTkLabel(
            host,
            textvariable=variable,
            font=ctk.CTkFont(FONT_UI, 11, "bold"),
            text_color=INK,
            wraplength=198,
            justify="left",
        ).grid(row=0, column=1, sticky="w", padx=(0, 10), pady=8)

    def _toolbar_button(self, parent: ctk.CTkFrame, text: str, command: Callable[[], None]) -> ctk.CTkButton:
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            height=32,
            width=120,
            corner_radius=8,
            fg_color="#eef2f7",
            hover_color="#e2e8f0",
            text_color=INK,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(FONT_UI, 12, "bold"),
        )

    def _panel(self, parent: ctk.CTkFrame, width: int | None = None) -> ctk.CTkFrame:
        options: dict[str, Any] = {}
        if width is not None:
            options["width"] = width
        return ctk.CTkFrame(
            parent,
            fg_color=SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=BORDER,
            **options,
        )

    def _add_path_card(
        self,
        parent: ctk.CTkFrame,
        row: int,
        label: str,
        variable: ctk.StringVar,
        command: Callable[[], None],
    ) -> None:
        card = ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=8, border_width=1, border_color="#d7dce5")
        card.grid(row=row, column=0, sticky="ew", padx=16, pady=(0, 8))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=label.upper(), font=ctk.CTkFont(FONT_MONO, 9, "bold"), text_color=INK_MUTED).grid(
            row=0, column=0, sticky="w", padx=10, pady=(8, 2)
        )
        entry = ctk.CTkEntry(
            card,
            textvariable=variable,
            height=30,
            fg_color="#fbfcfe",
            border_color=BORDER,
            text_color=INK,
            corner_radius=6,
            font=ctk.CTkFont(FONT_UI, 11),
        )
        entry.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 10))
        browse = ctk.CTkButton(
            card,
            text="Browse",
            command=command,
            height=30,
            width=64,
            corner_radius=6,
            fg_color=SURFACE,
            hover_color=SURFACE_CONTAINER_HIGH,
            text_color=PRIMARY,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(FONT_UI, 10, "bold"),
        )
        browse.grid(row=1, column=1, padx=(0, 10), pady=(0, 10))

    def _action_button(
        self,
        parent: ctk.CTkFrame,
        text: str,
        command: Callable[[], None],
        color: str,
        text_color: str,
    ) -> ctk.CTkButton:
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            height=36,
            corner_radius=7,
            fg_color=color,
            hover_color=self._hover_color(color),
            text_color=text_color,
            border_width=1,
            border_color=BORDER if color == SURFACE_CONTAINER else color,
            font=ctk.CTkFont(FONT_UI, 12, "bold"),
        )

    def _hover_color(self, color: str) -> str:
        if color == PRIMARY:
            return PRIMARY_HOVER
        if color == ACCENT:
            return "#6e3900"
        return SURFACE_CONTAINER_HIGH

    def _stat_card(self, parent: ctk.CTkFrame, column: int, label: str, value: ctk.StringVar, detail: str) -> None:
        card = self._panel(parent)
        card.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 6, 0 if column == 2 else 6))
        ctk.CTkLabel(card, text=label, font=ctk.CTkFont(FONT_MONO, 10, "bold"), text_color=INK_MUTED).pack(
            anchor="w", padx=14, pady=(12, 2)
        )
        ctk.CTkLabel(card, textvariable=value, font=ctk.CTkFont(FONT_UI, 26, "bold"), text_color=INK).pack(
            anchor="w", padx=14
        )
        ctk.CTkLabel(card, text=detail, font=ctk.CTkFont(FONT_UI, 11), text_color=INK_MUTED).pack(
            anchor="w", padx=14, pady=(0, 12)
        )

    def _style_treeview(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            background="#fbfdff",
            fieldbackground="#fbfdff",
            foreground=INK,
            rowheight=30,
            borderwidth=0,
            font=(FONT_UI, 10),
        )
        style.configure(
            "Treeview.Heading",
            background="#e7edf5",
            foreground=INK,
            relief="flat",
            font=(FONT_UI, 10, "bold"),
        )
        style.map("Treeview", background=[("selected", PRIMARY_CONTAINER)], foreground=[("selected", INK)])
