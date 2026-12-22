from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Final

from PIL import Image, ImageTk

from origin_gui_jobs import GuiServices
from origin_gui_theme import PREVIEW_KIND_WIDTH, SPACE_MD, SPACE_SM, SPACE_XS

PREVIEW_KIND_LABELS: Final = {
    "xye": "XYE Raw diffraction",
    "iq": "I(Q) Scattering intensity",
    "sq": "S(Q) Structure factor",
    "fq": "F(Q) Reduced structure function",
    "gr": "G(r) Pair distribution function",
    "fgr": "G(r) Fit results",
    "lorch.gr": "G(r) Lorch correction",
}


class OriginPreviewPane(ttk.Frame):
    def __init__(self, parent: tk.Misc, services: GuiServices) -> None:
        super().__init__(parent)
        self.services = services
        self.preview_images: dict[str, Path] = {}
        self.tk_preview_image: ImageTk.PhotoImage | None = None
        self.current_kind: str | None = None
        self.kind_by_label: dict[str, str] = {}
        self.resize_job: str | None = None
        self.kind_var = tk.StringVar()
        ttk.Label(self, text="Preview categories").pack(anchor=tk.W)
        self.kind_combo = ttk.Combobox(
            self,
            textvariable=self.kind_var,
            state="readonly",
            width=PREVIEW_KIND_WIDTH,
            values=[],
        )
        self.kind_combo.pack(anchor=tk.W, pady=(SPACE_XS, SPACE_SM))
        self.kind_combo.bind("<<ComboboxSelected>>", self._on_kind_change)
        self.image_label = ttk.Label(self, text="No preview yet", style="Preview.TLabel")
        self.image_label.pack(fill=tk.BOTH, expand=True)
        self.image_label.bind("<Configure>", self._on_resize)

    def set_images(self, preview_images: dict[str, Path]) -> None:
        self.preview_images = preview_images
        if not preview_images:
            self.kind_by_label = {}
            self.kind_combo["values"] = []
            self.kind_var.set("")
            self.current_kind = None
            self.tk_preview_image = None
            self.image_label.configure(image="", text="No preview yet")
            return
        kinds = [kind for kind in PREVIEW_KIND_LABELS if kind in preview_images]
        kinds.extend(sorted(set(preview_images) - set(kinds)))
        self.kind_by_label = {PREVIEW_KIND_LABELS.get(kind, kind.upper()): kind for kind in kinds}
        labels = list(self.kind_by_label)
        self.kind_combo["values"] = labels
        self.kind_var.set(labels[0])
        self.show(kinds[0])

    def show(self, kind: str) -> None:
        self.current_kind = kind
        image_path = self.preview_images.get(kind)
        if image_path is None or not image_path.exists():
            self.tk_preview_image = None
            self.image_label.configure(image="", text=f"Preview not found: {PREVIEW_KIND_LABELS.get(kind, kind)}")
            self.services.set_status("Selected preview not found", "warning")
            return
        try:
            with Image.open(image_path) as source:
                image = source.copy()
        except OSError as error:
            self.tk_preview_image = None
            self.image_label.configure(image="", text=f"Cannot read preview: {image_path.name}")
            self.services.log(f"Preview read failed: {error}")
            self.services.set_status("Cannot read selected preview", "error")
            return
        target_w = max(self.image_label.winfo_width() - 2 * SPACE_MD, 1)
        target_h = max(self.image_label.winfo_height() - 2 * SPACE_MD, 1)
        image.thumbnail((target_w, target_h))
        self.tk_preview_image = ImageTk.PhotoImage(image)
        self.image_label.configure(image=str(self.tk_preview_image), text="")

    def _on_kind_change(self, _event: tk.Event[tk.Misc]) -> None:
        kind = self.kind_by_label.get(self.kind_var.get().strip(), "")
        if kind:
            self.show(kind)

    def _on_resize(self, _event: tk.Event[tk.Misc]) -> None:
        if self.current_kind is None or self.resize_job is not None:
            return
        self.resize_job = self.after_idle(self._refresh)

    def _refresh(self) -> None:
        self.resize_job = None
        if self.current_kind is not None:
            self.show(self.current_kind)
