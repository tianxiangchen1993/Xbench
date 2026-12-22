"""Report snapshots and save-path confirmation for the PDF workbench."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from xbench_app.pdf_reports import ReportContext, ReportFile, ReportFormat, ReportMode
from xbench_app.pdf_workbench_loader import PdfLoadedEntry
from xbench_plot.pdf_views import PdfViewState

__all__ = ["build_report_context", "choose_report_destination"]


def build_report_context(
    entries: tuple[PdfLoadedEntry, ...],
    view_state: PdfViewState,
) -> ReportContext | None:
    if not entries:
        return None
    files = tuple(
        ReportFile(
            entry.row.path,
            entry.row.kind,
            entry.row.sample_id,
            entry.row.qmax,
            entry.row.kind.value == "lorch.gr",
        )
        for entry in entries
    )
    kinds = tuple(dict.fromkeys(file.kind for file in files))
    samples = tuple(dict.fromkeys(file.sample_id for file in files))
    return ReportContext(
        sample_id=", ".join(samples),
        files=files,
        kinds=kinds,
        mode=ReportMode(view_state.mode.value),
        x_range=view_state.r_range,
        profile_name="publication",
        provenance=("XBench native PDF workbench", "source files unchanged"),
        generated_at=datetime.now(UTC),
    )


def choose_report_destination(
    parent: QWidget,
    fmt: ReportFormat,
) -> tuple[Path, bool] | None:
    suffix = f".{fmt.value}"
    name, _ = QFileDialog.getSaveFileName(
        parent,
        "Export current view",
        f"pdf-report{suffix}",
        f"{fmt.value.upper()} (*{suffix})",
    )
    if not name:
        return None
    target = Path(name)
    if target.suffix.lower() != suffix:
        target = target.with_suffix(suffix)
    if not target.exists():
        return target, False
    answer = QMessageBox.question(
        parent,
        "Confirm overwrite",
        f"File already exists: \n{target}\n\n Overwrite?",
    )
    if answer != QMessageBox.StandardButton.Yes:
        return None
    return target, True