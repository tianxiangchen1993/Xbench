"""Background scan/run/origin tasks, event pump, and result handling."""
from __future__ import annotations

import os
import queue
import threading
import traceback
import webbrowser
from pathlib import Path
from tkinter import messagebox
from typing import TYPE_CHECKING, Any, Callable

from matplotlib.figure import Figure

from .theme import (
    APP_TITLE,
    DEFAULT_CONFIG,
    DEFAULT_DATA_ROOT,
    DEFAULT_OUTPUT_ROOT,
    ERROR,
    FONT_MONO,
    INK,
    ORIGIN_SKIP_WARNING_PREFIX,
    PRIMARY_CONTAINER,
    WARNING,
)


class WorkersMixin:
    """Background scan/run/origin tasks, event pump, and result handling."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    def scan_samples(self) -> None:
        self._start_task("Scan", self._scan_worker, self._path_options())

    def run_analysis(self) -> None:
        self._start_task("Run", self._run_worker, self._path_options())

    def generate_origin_project(self) -> None:
        self._start_task("Origin export", self._origin_worker, self._path_options())

    def _path_options(self) -> tuple[str, str, str, bool]:
        return (
            self.config_var.get().strip() or DEFAULT_CONFIG,
            self.data_var.get().strip() or DEFAULT_DATA_ROOT,
            self.output_var.get().strip() or DEFAULT_OUTPUT_ROOT,
            bool(self.origin_var.get()),
        )

    def _scan_worker(self, options: tuple[str, str, str, bool]) -> list[Any]:
        from xafs_software.config import load_config
        from xafs_software.discovery import discover_samples

        config_path, data_root, _output_root, _generate_origin = options
        config = load_config(config_path)
        excluded = set(config.get("discovery", {}).get("exclude_dirs", []))
        return discover_samples(data_root, excluded)

    def _run_worker(self, options: tuple[str, str, str, bool]) -> Any:
        from xafs_software.pipeline import run_pipeline

        config_path, data_root, output_root, generate_origin = options
        return run_pipeline(config_path, data_root=data_root, output_root=output_root, generate_origin=generate_origin)

    def _origin_worker(self, options: tuple[str, str, str, bool]) -> Any:
        """Export the Origin project and merged images without running the report."""
        from xafs_software.pipeline import run_pipeline

        config_path, data_root, output_root, _generate_origin = options
        return run_pipeline(
            config_path,
            data_root=data_root,
            output_root=output_root,
            generate_origin=True,
            origin_only=True,
        )

    def _start_task(
        self,
        label: str,
        worker: Callable[[Any], Any],
        options: Any,
    ) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo(APP_TITLE, "A task is already running.")
            return

        self._set_busy(True, f"{label} running...")
        step_key = {"Scan": "scan", "Run": "run", "Origin export": "run"}.get(label)
        if step_key:
            self._update_step(step_key, "running")
        self.summary_var.set(f"{label} is running. The interface will update when the task finishes.")
        self._append_log(f"{label} started")
        self.worker = threading.Thread(target=self._thread_main, args=(label, worker, options), daemon=True)
        self.worker.start()
        self.root.after(100, self._drain_events)

    def _thread_main(
        self,
        label: str,
        worker: Callable[[Any], Any],
        options: Any,
    ) -> None:
        try:
            self.events.put(("success", label, worker(options)))
        except Exception:
            self.events.put(("error", label, traceback.format_exc()))

    def _drain_events(self) -> None:
        handled = False
        while True:
            try:
                kind, label, payload = self.events.get_nowait()
            except queue.Empty:
                break
            handled = True
            step_key = {"Scan": "scan", "Run": "run", "Origin export": "run"}.get(label)
            if kind == "success":
                if label == "Scan":
                    self._show_scan_results(payload)
                elif label == "WT-EXAFS":
                    self._show_wavelet_result(payload)
                else:
                    self._show_pipeline_result(payload)
                completion = f"{label} complete"
                state = "done"
                if label == "Origin export" and self._origin_export_was_skipped(payload):
                    completion = f"{label} skipped"
                    state = "warning"
                self.status_var.set(completion)
                self._set_status_color(state)
                self._append_log(completion)
                self._update_dashboard_output()
                if step_key:
                    self._update_step(step_key, state)
            else:
                if label == "WT-EXAFS" and hasattr(self, "wt_status_var"):
                    self.wt_status_var.set("WT calculation failed; see Logs")
                self.status_var.set(f"{label} failed")
                self._set_status_color("error")
                self.summary_var.set(f"{label} failed. See the run log for details.")
                self._append_log(payload)
                self._update_dashboard_output()
                if step_key:
                    self._update_step(step_key, "error")
                messagebox.showerror(APP_TITLE, f"{label} failed. See the run log for details.")

        if handled:
            self._set_busy(False, self.status_var.get())
            return

        if self.worker and self.worker.is_alive():
            self.root.after(100, self._drain_events)
        else:
            self._set_busy(False, "Ready")

    def _show_scan_results(self, samples: list[Any]) -> None:
        self.latest_samples = list(samples)
        self._clear_samples()
        self._refresh_project_tree()
        self._refresh_artifact_tree()
        self.samples_var.set(str(len(samples)))
        self.artifacts_var.set("0")
        self.warning_var.set("0")
        if not samples:
            self.summary_var.set("No samples were found under the selected data root.")
            self._append_log("No samples found.")
            self._set_preview_samples([])
            self._update_dashboard_output()
            return
        if hasattr(self, "samples"):
            for sample in samples:
                self.samples.insert("", "end", text=sample.name, values=(self._role_summary(sample), "", ""))
        self._set_preview_samples(samples)
        self.summary_var.set(f"Found {len(samples)} sample folder(s). Run analysis to generate figures and reports.")
        self._append_log(f"Found samples: {len(samples)}")
        self._update_dashboard_output()

    def _show_pipeline_result(self, result: Any) -> None:
        self.latest_result = result
        self.latest_samples = [sample_result.sample for sample_result in result.samples]
        self._clear_samples()
        if result.report_path is not None:
            self.report_path = Path(result.report_path)
            self.open_report_button.configure(state="normal")
        if result.manifest_path is not None:
            self.manifest_path = Path(result.manifest_path)
        self._refresh_project_tree()

        warning_count = 0
        for sample_result in result.samples:
            warning_count += len(sample_result.warnings)
            if hasattr(self, "samples"):
                self.samples.insert(
                    "",
                    "end",
                    text=sample_result.sample.name,
                    values=(
                        self._role_summary(sample_result.sample),
                        self._metric_summary(sample_result.metrics),
                        str(len(sample_result.warnings)),
                    ),
                )

        artifact_count = sum(len(sample.artifacts) for sample in result.samples) + len(getattr(result, "artifacts", []))
        self.samples_var.set(str(len(result.samples)))
        self.artifacts_var.set(str(artifact_count))
        self.warning_var.set(str(warning_count))
        if result.report_path is None:
            artifacts = [Path(path) for path in getattr(result, "artifacts", [])]
            project = next((path for path in artifacts if path.suffix.lower() == ".opju"), None)
            png_count = sum(path.suffix.lower() == ".png" for path in artifacts)
            self.summary_var.set(
                f"Processed {len(result.samples)} sample(s). "
                + (f"Saved {project.name} and {png_count} merged PNGs." if project else "No project file was written.")
            )
        else:
            self.summary_var.set(
                f"Processed {len(result.samples)} sample(s). Report and manifest are ready under {self.report_path.parent}."
            )

        self._append_log(f"Processed samples: {len(result.samples)}")
        if result.report_path is not None:
            self._append_log(f"Report: {result.report_path}")
        if result.manifest_path is not None:
            self._append_log(f"Manifest: {result.manifest_path}")
        for artifact in getattr(result, "artifacts", []):
            self._append_log(f"Artifact: {artifact}")
        for warning in self._pipeline_warnings(result):
            self._append_log(f"Warning: {warning}")
        self._set_preview_samples([sample_result.sample for sample_result in result.samples], list(result.samples))
        self._refresh_artifact_tree()
        self._update_dashboard_output()
        self._update_step("result", "done")

    def _clear_samples(self) -> None:
        if not hasattr(self, "samples"):
            return
        for item in self.samples.get_children():
            self.samples.delete(item)

    def _role_summary(self, sample: Any) -> str:
        parts = [f"{role}: {len(files)}" for role, files in sorted(sample.files.items())]
        return ", ".join(parts)

    def _metric_summary(self, metrics: list[Any]) -> str:
        if not metrics:
            return ""
        parts = [f"{metric.name}={self._format_metric_value(metric.value)}" for metric in metrics[:4]]
        if len(metrics) > 4:
            parts.append(f"+{len(metrics) - 4} more")
        return ", ".join(parts)

    def _format_metric_value(self, value: Any) -> str:
        if isinstance(value, float):
            return f"{value:.6g}"
        return str(value)

    def _set_busy(self, busy: bool, status: str) -> None:
        state = "disabled" if busy else "normal"
        buttons = [
            self.load_button,
            self.scan_button,
            self.run_button,
            self.origin_button,
            self.open_output_button,
        ]
        if hasattr(self, "wt_run_button"):
            buttons.append(self.wt_run_button)
        for button in buttons:
            button.configure(state=state)
        if self.report_path is not None:
            self.open_report_button.configure(state=state)
        self.origin_check.configure(state=state)
        self.status_var.set(status)
        if busy:
            self._set_status_color("running")
            if hasattr(self, "progress_bar"):
                self.progress_bar.grid()
                self.progress_bar.start()
        else:
            self._set_status_color("idle")
            if hasattr(self, "progress_bar"):
                self.progress_bar.stop()
                self.progress_bar.grid_remove()
        self.root.configure(cursor="watch" if busy else "")

    def _set_status_color(self, state: str) -> None:
        """Apply 4-colour styling to the status chip."""
        colors = {
            "idle":    (PRIMARY_CONTAINER, INK),
            "running": ("#fff7ed",         "#92400e"),
            "done":    ("#dcfce7",         "#15803d"),
            "warning": ("#fff7ed",         WARNING),
            "error":   ("#fee2e2",         ERROR),
        }
        bg, fg = colors.get(state, (PRIMARY_CONTAINER, INK))
        if hasattr(self, "status_chip"):
            self.status_chip.configure(fg_color=bg, text_color=fg)

    def _pipeline_warnings(self, result: Any) -> list[str]:
        warnings: list[str] = []
        for sample_result in getattr(result, "samples", []):
            warnings.extend(str(warning) for warning in getattr(sample_result, "warnings", []))
        return list(dict.fromkeys(warnings))

    def _origin_export_was_skipped(self, result: Any) -> bool:
        return any(warning.startswith(ORIGIN_SKIP_WARNING_PREFIX) for warning in self._pipeline_warnings(result))

    def open_report(self) -> None:
        if self.report_path is None:
            messagebox.showinfo(APP_TITLE, "Run analysis first.")
            return
        self._open_path(self._preferred_report_path())

    def _preferred_report_path(self) -> Path:
        """Prefer a user-facing report over Markdown on Windows.

        Markdown files are commonly associated with VS Code, which previously
        caused Electron/StorageMainService messages when Open Report was used.
        The analysis pipeline already creates DOCX/PPTX alongside the Markdown
        source, so open those formats first when available.
        """

        if self.report_path is None:
            return Path("")
        base = Path(self.report_path)
        candidates = [
            base.with_suffix(".docx"),
            base.with_suffix(".pptx"),
            base.with_suffix(".pdf"),
        ]
        if self.latest_result is not None:
            artifacts = [Path(path) for path in getattr(self.latest_result, "artifacts", [])]
            for suffix in (".docx", ".pptx", ".pdf"):
                candidates.extend(path for path in artifacts if path.suffix.lower() == suffix)
        candidates.append(base)
        return next((path for path in candidates if path.exists()), base)

    def open_output(self) -> None:
        self._open_path(Path(self.output_var.get().strip() or DEFAULT_OUTPUT_ROOT))

    def generate_pdf_report(self) -> None:
        if self.report_path is None or not self.report_path.exists():
            messagebox.showinfo(APP_TITLE, "Run analysis first.")
            return
        try:
            from matplotlib.backends.backend_pdf import PdfPages

            pdf_path = self.report_path.with_suffix(".pdf")
            text = self.report_path.read_text(encoding="utf-8", errors="ignore")
            lines = text.splitlines() or ["XAFS report"]
            with PdfPages(pdf_path) as pdf:
                for start in range(0, len(lines), 42):
                    figure = Figure(figsize=(8.27, 11.69), dpi=100)
                    axis = figure.add_subplot(111)
                    axis.axis("off")
                    page_text = "\n".join(lines[start : start + 42])
                    axis.text(
                        0.06,
                        0.96,
                        page_text,
                        va="top",
                        ha="left",
                        fontsize=8.5,
                        family=FONT_MONO,
                        color=INK,
                        linespacing=1.35,
                    )
                    pdf.savefig(figure, bbox_inches="tight")
            self._append_log(f"PDF report generated: {pdf_path}")
            self._open_path(pdf_path)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not generate PDF report:\n{exc}")
            self._append_log(f"PDF report failed: {exc}")

    def _open_path(self, path: Path) -> None:
        if not path.exists():
            messagebox.showwarning(APP_TITLE, f"Path does not exist:\n{path}")
            return
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                webbrowser.open(path.resolve().as_uri())
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"Could not open path:\n{exc}")
