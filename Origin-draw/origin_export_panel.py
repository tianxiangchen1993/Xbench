from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Final, Literal, final
from uuid import uuid4

from origin_gui_jobs import GuiServices
from origin_gui_theme import (
    MODE_COMBO_WIDTH,
    PATH_ENTRY_WIDTH,
    SPACE_MD,
    SPACE_SM,
    SPACE_XS,
)
from origin_job_protocol import PROTOCOL_VERSION, JobAction, OriginJobRequest
from origin_preview_pane import OriginPreviewPane
from origin_sample_labels import (
    SampleLabelsValid,
    is_scan_stale,
    scan_samples,
)
from origin_sample_table import OriginSampleTable
from origin_total_scattering import available_output

XYE_AXIS_MODES: Final[dict[str, Literal["auto", "xrd", "nd"]]] = {
    "Auto": "auto",
    "XRD: 2theta (deg.)": "xrd",
    "ND: d spacing (Angstrom)": "nd",
}
XYE_LAYOUT_MODES: Final[dict[str, Literal["auto", "standard", "rietveld"]]] = {
    "Auto": "auto",
    "Standard: X / Y [/ Error]": "standard",
    "Refinement: X / Yobs / Ycalc / Ydiff": "rietveld",
}


@dataclass(frozen=True, slots=True)
class _ActionControl:
    button: ttk.Button

    def configure(self, *, state: str) -> None:
        _ = self.button.configure(state=state)


@final
class OriginExportPanel(ttk.Frame):
    def __init__(self, parent: tk.Misc, services: GuiServices) -> None:
        super().__init__(parent)
        self.services = services
        self.data_dir_var = tk.StringVar(value=str(Path.cwd()))
        self.output_opju_var = tk.StringVar(value=str((Path.cwd() / "output.opju").resolve()))
        self.preview_dir_var = tk.StringVar(value=str((Path.cwd() / "preview_png").resolve()))
        self.xye_axis_var = tk.StringVar(value="Auto")
        self.xye_layout_var = tk.StringVar(value="Auto")
        self.sample_table, self.preview_pane, self.scan_button, self.export_button = self._build()
        _ = self.data_dir_var.trace_add("write", self._on_data_dir_changed)
        self._update_action_states()

    def _build(self) -> tuple[OriginSampleTable, OriginPreviewPane, ttk.Button, ttk.Button]:
        content = ttk.Frame(self)
        content.pack(fill=tk.BOTH, expand=True, padx=SPACE_MD, pady=SPACE_MD)

        step_one = ttk.Frame(content)
        step_one.pack(fill=tk.X, pady=(0, SPACE_MD))
        ttk.Label(step_one, text="1. Choose data directory").pack(anchor=tk.W)
        data_row = ttk.Frame(step_one)
        data_row.pack(fill=tk.X, pady=SPACE_XS)
        ttk.Entry(data_row, textvariable=self.data_dir_var, width=PATH_ENTRY_WIDTH).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(data_row, text="Select", command=self._choose_data_dir).pack(side=tk.LEFT, padx=SPACE_XS)
        scan_button = ttk.Button(data_row, text="Scan samples", command=self.scan_samples, style="Secondary.TButton")
        scan_button.pack(side=tk.LEFT, padx=SPACE_XS)
        self.services.register_action(_ActionControl(scan_button))

        step_two = ttk.Frame(content)
        step_two.pack(fill=tk.X, pady=(0, SPACE_MD))
        ttk.Label(step_two, text="2. Confirm sample labels").pack(anchor=tk.W)
        sample_table = OriginSampleTable(step_two, self._update_action_states)
        sample_table.pack(fill=tk.X, pady=SPACE_XS)

        step_three = ttk.Frame(content)
        step_three.pack(fill=tk.X, pady=(0, SPACE_MD))
        ttk.Label(step_three, text="3. Output path").pack(anchor=tk.W)
        output_row = ttk.Frame(step_three)
        output_row.pack(fill=tk.X, pady=SPACE_XS)
        ttk.Entry(output_row, textvariable=self.output_opju_var, width=PATH_ENTRY_WIDTH).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(output_row, text="Select", command=self._choose_output_opju).pack(side=tk.LEFT, padx=SPACE_XS)
        export_button = ttk.Button(output_row, text="Create Origin project", command=self.run_export, style="Primary.TButton")
        export_button.pack(side=tk.LEFT, padx=SPACE_XS)
        self.services.register_action(_ActionControl(export_button))

        advanced = ttk.LabelFrame(content, text="Advanced settings")
        advanced.pack(fill=tk.BOTH, expand=True, pady=(SPACE_XS, 0))
        options = ttk.Frame(advanced)
        options.pack(fill=tk.X, padx=SPACE_SM, pady=SPACE_SM)
        ttk.Label(options, text="XYE horizontal axis").pack(side=tk.LEFT)
        ttk.Combobox(
            options,
            textvariable=self.xye_axis_var,
            state="readonly",
            values=list(XYE_AXIS_MODES),
            width=MODE_COMBO_WIDTH,
        ).pack(side=tk.LEFT, padx=(SPACE_SM, SPACE_MD))
        ttk.Label(options, text="XYE column layout").pack(side=tk.LEFT)
        ttk.Combobox(
            options,
            textvariable=self.xye_layout_var,
            state="readonly",
            values=list(XYE_LAYOUT_MODES),
            width=MODE_COMBO_WIDTH + 6,
        ).pack(side=tk.LEFT, padx=(SPACE_SM, 0))

        preview_path = ttk.Frame(advanced)
        preview_path.pack(fill=tk.X, padx=SPACE_SM, pady=(0, SPACE_SM))
        ttk.Label(preview_path, text="Preview directory").pack(side=tk.LEFT)
        ttk.Entry(preview_path, textvariable=self.preview_dir_var, width=PATH_ENTRY_WIDTH).pack(
            side=tk.LEFT,
            fill=tk.X,
            expand=True,
            padx=SPACE_XS,
        )
        ttk.Button(preview_path, text="Select", command=self._choose_preview_dir).pack(side=tk.LEFT)

        buttons = ttk.Frame(advanced)
        buttons.pack(fill=tk.X, padx=SPACE_SM, pady=(0, SPACE_SM))
        for text, command in (
            ("Generate preview", self.run_preview),
            ("Compare preview and export", self.run_verify),
        ):
            button = ttk.Button(buttons, text=text, command=command, style="Secondary.TButton")
            button.pack(side=tk.LEFT, padx=(0, SPACE_SM))
            self.services.register_action(_ActionControl(button))

        preview_pane = OriginPreviewPane(advanced, self.services)
        preview_pane.pack(fill=tk.BOTH, expand=True, padx=SPACE_SM, pady=(0, SPACE_SM))
        return sample_table, preview_pane, scan_button, export_button

    def _choose_data_dir(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.data_dir_var.get() or str(Path.cwd()))
        if selected:
            self.data_dir_var.set(selected)

    def _choose_output_opju(self) -> None:
        selected = filedialog.asksaveasfilename(
            defaultextension=".opju",
            filetypes=[("Origin Project", "*.opju")],
            initialfile=Path(self.output_opju_var.get()).name,
        )
        if selected:
            self.output_opju_var.set(selected)

    def _choose_preview_dir(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.preview_dir_var.get() or str(Path.cwd()))
        if selected:
            self.preview_dir_var.set(selected)

    def _axis(self) -> Literal["auto", "xrd", "nd"]:
        return XYE_AXIS_MODES[self.xye_axis_var.get()]

    def _layout(self) -> Literal["auto", "standard", "rietveld"]:
        return XYE_LAYOUT_MODES[self.xye_layout_var.get()]

    def scan_samples(self) -> None:
        data_dir = Path(self.data_dir_var.get()).resolve()
        try:
            result = scan_samples(data_dir)
        except (NotADirectoryError, OSError) as error:
            self.sample_table.clear(f"Scan failed: {error}")
            self.services.log(f"Scan failed: {error}")
            self.services.set_status("Scan failed", "error")
            return
        self.sample_table.set_scan_result(result)
        if result.rows:
            self.services.log(f"Scan complete: {data_dir} ({len(result.rows)} base samples)")
            self.services.set_status(f"Scan complete: {len(result.rows)} base samples", "success")
            return
        self.services.log(f"No supported data found: {data_dir}")
        self.services.set_status("No supported data files found", "warning")

    def run_preview(self) -> None:
        request = self._request(JobAction.PREVIEW, self._validated_labels())
        if request is not None:
            self.services.log(f"Submit preview: {request.data_dir}")
            self.services.set_status("Generating preview…", "working")
            _ = self.services.submit(request, lambda: self.services.set_status("Preview complete", "success"))

    def run_export(self) -> None:
        labels = self._validated_labels()
        if labels is None:
            return
        requested = Path(self.output_opju_var.get()).resolve()
        output = available_output(requested)
        self.output_opju_var.set(str(output))
        if output != requested:
            self.services.log(f"Output file already exists, Using: {output}")
        request = self._request(JobAction.EXPORT, labels)
        if request is None:
            return
        self.services.log(f"Submit export Origin project job: root={request.data_dir}, output={request.output_opju}")
        self.services.set_status("Generating Origin Project…", "working")
        _ = self.services.submit(request, lambda: self.services.set_status("Export complete", "success"))

    def run_verify(self) -> None:
        request = self._request(JobAction.VERIFY, self._validated_labels())
        if request is not None:
            self.services.log(f"Submit preview comparison: {request.data_dir}")
            self.services.set_status("Comparing preview with export in isolation…", "working")
            _ = self.services.submit(request, lambda: self.services.set_status("Comparison complete", "success"))

    def _validated_labels(self) -> dict[str, str] | None:
        result = self.sample_table.scan_result
        if result is None:
            _ = self.sample_table.validate_labels()
            self.services.set_status("Scan samples first", "warning")
            return None
        if is_scan_stale(result, Path(self.data_dir_var.get())):
            self.sample_table.mark_stale()
            self.services.set_status("Data directory changed, Scan again", "warning")
            return None
        validation = self.sample_table.validate_labels()
        if not isinstance(validation, SampleLabelsValid):
            self._update_action_states()
            self.services.set_status("Correct the sample labels", "error")
            return None
        for warning in validation.warnings:
            self.services.log(warning.message)
        return dict(validation.label_mapping)

    def _request(self, action: JobAction, labels: dict[str, str] | None) -> OriginJobRequest | None:
        if labels is None:
            return None
        return OriginJobRequest(
            version=PROTOCOL_VERSION,
            job_id=uuid4().hex,
            action=action,
            data_dir=Path(self.data_dir_var.get()).resolve(),
            output_opju=Path(self.output_opju_var.get()).resolve(),
            preview_dir=Path(self.preview_dir_var.get()).resolve(),
            xye_axis=self._axis(),
            xye_layout=self._layout(),
            sample_labels=labels,
        )

    def _on_data_dir_changed(self, _name: str, _index: str, _mode: str) -> None:
        self.sample_table.mark_stale()
        self._update_action_states()

    def _update_action_states(self) -> None:
        self._refresh_scan_stale()
        state = tk.NORMAL if self.sample_table.can_export else tk.DISABLED
        _ = self.export_button.configure(state=state)

    def _refresh_scan_stale(self) -> None:
        result = self.sample_table.scan_result
        if result is None or self.sample_table.is_stale:
            return
        if is_scan_stale(result, Path(self.data_dir_var.get())):
            self.sample_table.mark_stale(notify=False)
