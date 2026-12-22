from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from tkinter import ttk
from typing import assert_never, final

from origin_gui_theme import COLORS, SPACE_SM, SPACE_XS
from origin_sample_labels import (
    SampleLabelsInvalid,
    SampleLabelsValid,
    SampleLabelValidationResult,
    SampleScanResult,
    validate_sample_labels,
)


@dataclass(frozen=True, slots=True)
class _SampleTableRow:
    source_key: str
    detected_label: str
    label_var: tk.StringVar
    status_var: tk.StringVar
    frame: ttk.Frame


@final
class OriginSampleTable(ttk.Frame):
    def __init__(self, parent: tk.Misc, on_change: Callable[[], None]) -> None:
        super().__init__(parent)
        self.on_change = on_change
        self.scan_result: SampleScanResult | None = None
        self.is_stale = False
        self._rows: dict[str, _SampleTableRow] = {}
        self._validation: SampleLabelValidationResult | None = None
        self.summary_var = tk.StringVar(value="Scan the data directory first.")
        self._body = self._build()

    @property
    def row_count(self) -> int:
        return len(self._rows)

    @property
    def has_error(self) -> bool:
        return isinstance(self._validation, SampleLabelsInvalid)

    @property
    def has_warning(self) -> bool:
        return self._validation is not None and bool(self._validation.warnings)

    @property
    def label_mapping(self) -> Mapping[str, str]:
        _ = self.validate_labels()
        if isinstance(self._validation, SampleLabelsValid):
            return self._validation.label_mapping
        return {}

    @property
    def can_export(self) -> bool:
        _ = self.validate_labels()
        return (
            self.scan_result is not None
            and self.row_count > 0
            and not self.is_stale
            and isinstance(self._validation, SampleLabelsValid)
        )

    def set_scan_result(self, result: SampleScanResult) -> None:
        self.scan_result = result
        self.is_stale = False
        self._replace_rows(result)
        _ = self.validate_labels()
        self.on_change()

    def clear(self, message: str = "Scan the data directory first.") -> None:
        self.scan_result = None
        self.is_stale = False
        self._validation = None
        self._clear_rows()
        self.summary_var.set(message)
        self.on_change()

    def mark_stale(self, *, notify: bool = True) -> None:
        if self.scan_result is None:
            return
        self.is_stale = True
        self.summary_var.set("Data directory changed, Rescan the samples.")
        if notify:
            self.on_change()

    def set_label(self, source_key: str, label: str) -> None:
        self._rows[source_key].label_var.set(label)

    def validate_labels(self) -> SampleLabelValidationResult | None:
        if self.scan_result is None:
            self._validation = None
            return None
        self._validation = validate_sample_labels(self.scan_result, self._current_labels())
        self._render_validation()
        return self._validation

    def _build(self) -> ttk.Frame:
        header = ttk.Frame(self)
        header.pack(fill=tk.X)
        ttk.Label(header, text="Detected label", width=24).grid(row=0, column=0, sticky=tk.W, padx=(0, SPACE_SM))
        ttk.Label(header, text="File count / Data type", width=24).grid(row=0, column=1, sticky=tk.W, padx=(0, SPACE_SM))
        ttk.Label(header, text="Final label").grid(row=0, column=2, sticky=tk.W, padx=(0, SPACE_SM))
        body = ttk.Frame(self)
        body.pack(fill=tk.X, pady=(SPACE_XS, 0))
        ttk.Label(self, textvariable=self.summary_var, foreground=COLORS["text_secondary"]).pack(
            anchor=tk.W,
            pady=(SPACE_SM, 0),
        )
        return body

    def _replace_rows(self, result: SampleScanResult) -> None:
        self._clear_rows()
        for row_index, row in enumerate(result.rows):
            frame = ttk.Frame(self._body)
            _ = frame.grid(row=row_index, column=0, sticky=tk.EW, pady=(0, SPACE_XS))
            _ = frame.columnconfigure(2, weight=1)
            label_var = tk.StringVar(value=row.detected_label)
            status_var = tk.StringVar(value="")
            table_row = _SampleTableRow(
                source_key=row.source_key,
                detected_label=row.detected_label,
                label_var=label_var,
                status_var=status_var,
                frame=frame,
            )
            self._rows[row.source_key] = table_row
            ttk.Label(frame, text=row.detected_label, width=24).grid(row=0, column=0, sticky=tk.W, padx=(0, SPACE_SM))
            ttk.Label(frame, text=_metadata_text(row.file_count, row.data_kinds), width=24).grid(
                row=0,
                column=1,
                sticky=tk.W,
                padx=(0, SPACE_SM),
            )
            entry = ttk.Entry(frame, textvariable=label_var)
            entry.grid(row=0, column=2, sticky=tk.EW, padx=(0, SPACE_SM))
            ttk.Button(frame, text="Restore defaults", command=lambda key=row.source_key: self._restore_default(key)).grid(
                row=0,
                column=3,
                sticky=tk.E,
            )
            ttk.Label(frame, textvariable=status_var, foreground=COLORS["text_secondary"]).grid(
                row=1,
                column=2,
                columnspan=2,
                sticky=tk.W,
                pady=(SPACE_XS, 0),
            )
            _ = label_var.trace_add("write", self._on_label_change)

    def _clear_rows(self) -> None:
        for row in self._rows.values():
            row.frame.destroy()
        self._rows = {}

    def _restore_default(self, source_key: str) -> None:
        row = self._rows[source_key]
        row.label_var.set(row.detected_label)

    def _on_label_change(self, _name: str, _index: str, _mode: str) -> None:
        _ = self.validate_labels()
        self.on_change()

    def _current_labels(self) -> dict[str, str]:
        return {source_key: row.label_var.get() for source_key, row in self._rows.items()}

    def _render_validation(self) -> None:
        for row in self._rows.values():
            row.status_var.set("")
        if self.is_stale:
            self.summary_var.set("Data directory changed, Rescan the samples.")
            return
        validation = self._validation
        if validation is None:
            self.summary_var.set("Scan the data directory first.")
            return
        for warning in validation.warnings:
            for source_key in warning.source_keys:
                self._rows[source_key].status_var.set(warning.message)
        match validation:
            case SampleLabelsInvalid(errors=errors):
                for error in errors:
                    self._rows[error.source_key].status_var.set(error.message)
                self.summary_var.set(f"Found {len(errors)} label errors.")
            case SampleLabelsValid(warnings=warnings):
                if warnings:
                    self.summary_var.set(f"Duplicate label warnings: {len(warnings)}. Export is still available.")
                    return
                self.summary_var.set(f"Scanned {self.row_count} base samples.")
            case unreachable:
                assert_never(unreachable)


def _metadata_text(file_count: int, data_kinds: tuple[StrEnum, ...]) -> str:
    kind_labels = " / ".join(str(kind.value).upper() for kind in data_kinds)
    return f"{file_count} files · {kind_labels}"
