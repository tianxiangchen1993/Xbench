from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Final, Literal

COLORS: Final = {
    "surface_primary": "#FDFCF5",
    "surface_secondary": "#F6F4EA",
    "surface_elevated": "#FFFFFF",
    "surface_inset": "#E8E4D9",
    "text_primary": "#4A3B32",
    "text_secondary": "#6F6258",
    "border_default": "#8D7B68",
    "border_strong": "#5D4037",
    "accent_primary": "#8FB8CA",
    "accent_hover": "#7AA3B5",
    "accent_secondary": "#9EBC9A",
    "focus": "#2D6F8A",
    "status_success": "#4E7A4A",
    "status_warning": "#9A6817",
    "status_error": "#A23E48",
}
SPACE_XS: Final = 4
SPACE_SM: Final = 8
SPACE_MD: Final = 12
SPACE_LG: Final = 16
PATH_ENTRY_WIDTH: Final = 58
PREVIEW_KIND_WIDTH: Final = 40
MODE_COMBO_WIDTH: Final = 16
SAMPLE_MAP_WIDTH: Final = 64
IMPORT_PATH_WIDTH: Final = 70
IMPORT_OUTPUT_WIDTH: Final = 52
IMPORT_RESULT_HEIGHT: Final = 12
UI_FONT: Final = ("Microsoft YaHei UI", 10)
SECTION_FONT: Final = ("Microsoft YaHei UI", 11, "bold")
TITLE_FONT: Final = ("Microsoft YaHei UI", 18, "bold")
MONO_FONT: Final = ("Consolas", 9)

type StatusKind = Literal["ready", "working", "success", "warning", "error"]
STATUS_STYLES: Final[dict[StatusKind, str]] = {
    "ready": "Status.TLabel",
    "working": "Working.Status.TLabel",
    "success": "Success.Status.TLabel",
    "warning": "Warning.Status.TLabel",
    "error": "Error.Status.TLabel",
}


def configure_theme(root: tk.Tk) -> None:
    style = ttk.Style(root)
    style.theme_use("clam")
    root.option_add("*Font", UI_FONT)
    root.option_add("*TCombobox*Listbox.font", UI_FONT)
    style.configure(
        ".",
        background=COLORS["surface_primary"],
        foreground=COLORS["text_primary"],
        font=UI_FONT,
    )
    style.configure("App.TFrame", background=COLORS["surface_primary"])
    style.configure("Secondary.TFrame", background=COLORS["surface_secondary"])
    style.configure(
        "Title.TLabel",
        background=COLORS["surface_primary"],
        foreground=COLORS["border_strong"],
        font=TITLE_FONT,
    )
    style.configure("Muted.TLabel", foreground=COLORS["text_secondary"], font=("Microsoft YaHei UI", 9))
    style.configure("Success.TLabel", foreground=COLORS["status_success"])
    for name, foreground in (
        ("Status.TLabel", COLORS["text_secondary"]),
        ("Working.Status.TLabel", COLORS["focus"]),
        ("Success.Status.TLabel", COLORS["status_success"]),
        ("Warning.Status.TLabel", COLORS["status_warning"]),
        ("Error.Status.TLabel", COLORS["status_error"]),
    ):
        style.configure(
            name,
            background=COLORS["surface_secondary"],
            foreground=foreground,
            padding=(SPACE_MD, SPACE_SM),
        )
    style.configure(
        "Preview.TLabel",
        background=COLORS["surface_elevated"],
        bordercolor=COLORS["border_default"],
        borderwidth=1,
        relief=tk.SOLID,
        padding=SPACE_SM,
        anchor=tk.CENTER,
    )
    style.configure("TEntry", fieldbackground=COLORS["surface_elevated"], bordercolor=COLORS["border_default"], padding=SPACE_SM)
    style.configure("TCombobox", fieldbackground=COLORS["surface_elevated"], bordercolor=COLORS["border_default"], padding=SPACE_XS)
    style.map("TEntry", bordercolor=[("focus", COLORS["focus"])])
    style.map("TCombobox", bordercolor=[("focus", COLORS["focus"])])
    style.configure(
        "Primary.TButton",
        background=COLORS["accent_primary"],
        foreground=COLORS["text_primary"],
        font=SECTION_FONT,
        padding=(SPACE_MD, SPACE_SM),
    )
    style.map(
        "Primary.TButton",
        background=[
            ("disabled", COLORS["surface_inset"]),
            ("pressed", COLORS["accent_hover"]),
            ("active", COLORS["accent_hover"]),
        ],
        foreground=[("disabled", COLORS["text_secondary"])],
    )
    style.configure(
        "Secondary.TButton",
        background=COLORS["surface_elevated"],
        foreground=COLORS["text_primary"],
        padding=(SPACE_MD, SPACE_SM),
    )
    style.map(
        "Secondary.TButton",
        background=[
            ("disabled", COLORS["surface_inset"]),
            ("pressed", COLORS["accent_secondary"]),
            ("active", COLORS["surface_secondary"]),
        ],
        foreground=[("disabled", COLORS["text_secondary"])],
    )
