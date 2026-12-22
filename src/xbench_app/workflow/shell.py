"""``WorkflowShell`` — standard §2 shell: Command bar / Step bar / Workspace / Activity log / Status bar.

One shell class, driven entirely by a :class:`~.profile.WorkbenchProfile` —
the three workbenches differ only in which profile they pass in here.  standard
§2.1's navigation rule is load-bearing: the rail always jumps freely between
steps; only each step's own primary action is gated (via
:class:`~.state.WorkflowState`).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from xbench_core.discovery import Inventory, scan
from xbench_core.exporting import ManifestRow, append_manifest, atomic_write
from xbench_core.kinds import DataKind, kind_for_path
from xbench_core.session import load_workbench, save_workbench
from xbench_origin.style import profile_named
from xbench_plot import preview_for_kind, preview_wavelet

from ..jobs import JobRunner
from ..theme import stylesheet
from .profile import WorkbenchProfile
from .state import STATE_SYMBOL, Step, StepState, WorkflowState
from .steps.step1_source import Step1Source
from .steps.step2_output import Step2Output
from .steps.step3_scan import Step3Scan
from .steps.step4_params import Step4Params
from .steps.step5_export import Step5Export

__all__ = ["WorkflowShell"]

STEP_LABELS: tuple[str, ...] = (
    "① Data folder", "② Output folder", "③ Scan and select", "④ Parameters and preview", "⑤ Export",
)

#: Kinds this pipeline reads but cannot turn into a figure at all (standard §3.3's
#: "Issues" column for a candidate that will never be batchable).  ``WAVELET`` is
#: NOT here — it renders through :func:`xbench_plot.preview_wavelet` instead of
#: the curve pipeline, but it is fully supported, not skipped.
_UNPLOTTABLE_KINDS = frozenset({DataKind.HKL_TICKS})
UNSUPPORTED_KIND_REASON = "Preview unavailable for this file type/Export (Use the dedicated application)"


class WorkflowShell(QMainWindow):
    """Scan → select → parameterise/preview → export, in one window."""

    def __init__(self, profile: WorkbenchProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self.workflow = WorkflowState()
        self.runner = JobRunner(self)
        self._inventory: Inventory | None = None
        self._preview_sample_id: str = ""
        self._preview_kind: DataKind | None = None
        self._preview_chips: list[str] = []
        self._export_cancelled = False
        self._open_after_export = False
        self._output_auto = True  # Step 2 follows Step 1 automatic defaults
        self._setting_output_programmatically = False
        self._recent_folders: list[str] = []
        self._primary_action_shortcuts: list[QShortcut] = []

        self.setWindowTitle(f"XBench · {profile.title}")
        self.resize(1280, 840)
        self.setMinimumSize(1040, 700)
        self.setStyleSheet(stylesheet())
        self.setWindowFlag(Qt.WindowType.Window, True)

        self._build()
        self._connect()
        self._restore_session()
        self._refresh_gates()

    # ---- construction -------------------------------------------------

    def _build(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_command_bar())

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self.rail = self._build_rail()
        body_layout.addWidget(self.rail)

        self.step1 = Step1Source(self.profile)
        self.step2 = Step2Output(self.profile)
        self.step3 = Step3Scan(self.profile)
        self.step4 = Step4Params(self.profile)
        self.step5 = Step5Export(self.profile)

        self.stack = QStackedWidget()
        for widget in (self.step1, self.step2, self.step3, self.step4, self.step5):
            self.stack.addWidget(widget)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.stack)

        self.drawer = QWidget()
        drawer_layout = QVBoxLayout(self.drawer)
        drawer_layout.setContentsMargins(16, 8, 16, 8)
        drawer_layout.setSpacing(4)
        heading = QLabel("▾ Activity log")
        heading.setStyleSheet("font-weight: 600;")
        drawer_layout.addWidget(heading)
        self.activity_log = QPlainTextEdit()
        self.activity_log.setObjectName("ActivityLog")
        self.activity_log.setReadOnly(True)
        drawer_layout.addWidget(self.activity_log)
        splitter.addWidget(self.drawer)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([680, 170])
        self._log_splitter = splitter

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._build_banner())
        right_layout.addWidget(splitter, 1)

        body_layout.addWidget(right, 1)
        outer.addWidget(body, 1)
        self.setCentralWidget(central)

        self.status = self.statusBar()
        self.status.showMessage("Ready")
        self.log(f"{self.profile.title} Opened.Step 1: Select data folder.")

        self._log_shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        self._log_shortcut.activated.connect(self._toggle_log)

        for sequence in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(self._trigger_current_primary_action)
            self._primary_action_shortcuts.append(shortcut)

    def _build_command_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("Panel")
        bar.setFixedHeight(52)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(16)

        title = QLabel(f"XBench · {self.profile.title}")
        title.setStyleSheet("font-weight: 600; font-size: 12pt;")
        layout.addWidget(title)
        layout.addStretch(1)

        self.data_path_label = _PathReadout("Data: ")
        layout.addWidget(self.data_path_label)
        self.output_path_label = _PathReadout("Output: ")
        layout.addWidget(self.output_path_label)
        return bar

    def _build_rail(self) -> QListWidget:
        # Reuses technique_window.py's "WorkflowRail" QSS (item padding, hover
        # and :selected highlight, right border) rather than duplicating it
        # under a new object name for a widget that behaves identically.
        rail = QListWidget()
        rail.setObjectName("WorkflowRail")
        rail.setFixedWidth(208)
        for label in STEP_LABELS:
            rail.addItem(QListWidgetItem(f"─  {label}"))
        rail.setCurrentRow(0)
        return rail

    def _build_banner(self) -> QFrame:
        """Inline problem banner — modal dialogs are reserved for §7.2's
        one overwrite-policy question and destructive-action confirmation."""
        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        layout = QHBoxLayout(self.banner)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(12)
        self.banner_label = QLabel("")
        self.banner_label.setWordWrap(True)
        layout.addWidget(self.banner_label, 1)
        dismiss = QPushButton("OK")
        dismiss.clicked.connect(self.clear_banner)
        layout.addWidget(dismiss)
        self.banner.setVisible(False)
        return self.banner

    # ---- connections ----------------------------------------------------

    def _connect(self) -> None:
        self.rail.currentRowChanged.connect(self.stack.setCurrentIndex)

        self.step1.folder_changed.connect(self._on_data_folder_text_changed)
        self.step1.folder_committed.connect(self._on_data_folder_committed)
        self.step1.recent_picked.connect(self._on_recent_picked)

        self.step2.folder_changed.connect(self._on_output_folder_changed)
        self.step2.suggestion_accepted.connect(self._accept_output_suggestion)
        self.step2.open_after_export.toggled.connect(lambda _=None: self._save_session())

        self.step3.scan_requested.connect(self._start_scan)
        self.step3.focus_changed.connect(self._on_focus_changed)
        self.step3.selection_changed.connect(self._on_selection_changed)

        self.step4.preview_requested.connect(self._start_preview)
        self.step4.params_changed.connect(self._on_params_changed)
        self.step4.view_changed.connect(lambda: None)

        self.step5.export_requested.connect(self._start_export)
        self.step5.cancel_requested.connect(self._cancel_export)
        self.step5.open_folder_requested.connect(self._open_output_folder)
        self.step5.products_changed.connect(self._refresh_gates)

        self.runner.started.connect(self._on_started)
        self.runner.finished.connect(self._on_finished)
        self.runner.failed.connect(self._on_failed)
        self.runner.message.connect(self.log)
        self.runner.progress.connect(self.step5.set_progress)
        self.runner.busy_changed.connect(self._set_busy)

    # ---- logging / banner -------------------------------------------------

    def log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.activity_log.appendPlainText(f"[{stamp}] {text}")

    def _toggle_log(self) -> None:
        self.drawer.setVisible(not self.drawer.isVisible())

    def _trigger_current_primary_action(self) -> None:
        """Ctrl+Enter / Ctrl+Return — standard §3: Primary action for each step, can trigger it.

        ``QPushButton.click()`` on a disabled button is already a safe no-op,
        so this never needs to duplicate the gate table's own logic.
        """
        primary_buttons = (
            self.step1.browse_button,
            self.step2.browse_button,
            self.step3.scan_button,
            self.step4.preview_button,
            self.step5.export_button,
        )
        primary_buttons[self.stack.currentIndex()].click()

    def show_banner(self, title: str, message: str, level: str = "error") -> None:
        first_line = message.strip().splitlines()[0] if message.strip() else ""
        self.banner_label.setText(f"<b>{title}</b> {first_line}")
        colour = {"error": "#B42318", "warning": "#A85D00"}.get(level, "#667085")
        self.banner.setStyleSheet(
            f"QFrame#Banner {{ background: #FFFFFF; border-bottom: 2px solid {colour}; }}"
        )
        self.banner.setVisible(True)
        self.log(f"{title}: {message}")

    def clear_banner(self) -> None:
        self.banner.setVisible(False)
        self.banner_label.setText("")

    def _warn(self, title: str, message: str) -> None:
        self.show_banner(title, message, level="warning")

    # ---- step ① Data folder --------------------------------------------

    def _on_recent_picked(self, folder: str) -> None:
        self.step1.set_folder(folder)
        self._on_data_folder_committed(folder)

    def _on_data_folder_text_changed(self, text: str) -> None:
        self.data_path_label.set_path(text.strip())
        stripped = text.strip()
        valid_dir = bool(stripped) and Path(stripped).is_dir()
        if not stripped:
            self.step1.set_validation("neutral", "")
        elif not valid_dir:
            self.step1.set_validation("error", "Directory does not exist")
        self.workflow.readiness.data_folder_valid = valid_dir
        self._refresh_gates()

    def _on_data_folder_committed(self, text: str) -> None:
        stripped = text.strip()
        path = Path(stripped) if stripped else None
        valid_dir = path is not None and path.is_dir()

        if valid_dir:
            found = False
            try:
                for entry in path.iterdir():
                    if entry.is_file() and kind_for_path(entry) in self.profile.kinds:
                        found = True
                        break
            except OSError:
                found = True  # Cannot list directory (Permissions)——allow manual selection
            if found:
                self.step1.set_validation("success", "")
            else:
                suffixes = "  ".join(f".{k.value}" for k in self.profile.kinds)
                self.step1.set_validation(
                    "warning",
                    f"No supported files at the top level {suffixes} (Subfolders will be scanned recursively)",
                )

        was_scanned = self.workflow.status(Step.SCAN) is not StepState.NOT_STARTED
        if was_scanned:
            self.workflow.invalidate_from(Step.SOURCE)
            self._inventory = None
            self._preview_sample_id = ""
            self._preview_kind = None
            self.step3.clear_results("Data folder changed, Scan again")
            self.step4.show_empty("Data changed, Scan and regenerate the preview")
            self.step5.reset_to_preview()

        if valid_dir and self._output_auto:
            self._auto_fill_output(str(path / "XBench-Output"))

        self._save_session()
        self._refresh_gates()
        self._refresh_badges()

    def _auto_fill_output(self, text: str) -> None:
        self._setting_output_programmatically = True
        try:
            self.step2.set_folder(text)
        finally:
            self._setting_output_programmatically = False

    # ---- step ② Output folder --------------------------------------------

    def _accept_output_suggestion(self, suggestion: str) -> None:
        self._output_auto = False
        self.step2.set_folder(suggestion)

    def _on_output_folder_changed(self, text: str) -> None:
        if not self._setting_output_programmatically:
            self._output_auto = False

        stripped = text.strip()
        self.output_path_label.set_path(stripped)
        valid = True
        reason = ""
        if not stripped:
            self.step2.set_validation("neutral", "")
        else:
            output_path = Path(stripped)
            data_text = self.step1.folder_text()
            inside = False
            if data_text.strip():
                data_path = Path(data_text.strip())
                try:
                    resolved_output = output_path.resolve()
                    resolved_output.relative_to(data_path.resolve())
                    inside = True
                except ValueError:
                    inside = False
                if inside and resolved_output == data_path.resolve() / "XBench-Output":
                    inside = False
            if inside:
                valid = False
                reason = "Output folder cannot be inside the data folder"
                suggestion = str(data_path.parent / f"{data_path.name}-Output")
                self.step2.set_validation("error", reason, suggestion)
            else:
                self.step2.set_validation("success", "")

        self.workflow.readiness.output_folder_valid = valid
        self.workflow.readiness.output_folder_reason = reason
        self._invalidate_if_needed(Step.PARAMS, True)
        self._save_session()
        self._refresh_gates()

    # ---- step ③ Scan and select --------------------------------------------

    def _start_scan(self) -> None:
        root = Path(self.step1.folder_text())
        self.clear_banner()
        self.workflow.set_status(Step.SCAN, StepState.IN_PROGRESS)
        self._refresh_badges()
        self.log(f"Start scan: {root}")
        self.runner.submit("scan", lambda: scan(root))

    def _plottable_kinds(self) -> frozenset[DataKind]:
        return frozenset(self.profile.kinds) - _UNPLOTTABLE_KINDS

    def _handle_scan_finished(self, inventory: Inventory) -> None:
        filtered = inventory.filtered(self.profile.techniques)
        self._inventory = filtered
        self.step3.show_inventory(filtered, self._plottable_kinds(), UNSUPPORTED_KIND_REASON)

        self.step4.show_empty("No preview yet")
        self.step5.reset_to_preview()
        self.workflow.set_status(Step.PARAMS, StepState.NOT_STARTED)
        self.workflow.set_status(Step.EXPORT, StepState.NOT_STARTED)
        self._preview_sample_id = ""
        self._preview_kind = None

        has_issues = bool(filtered.groups_with_issues())
        if not filtered.groups:
            self.workflow.set_status(Step.SCAN, StepState.WARNING)
            suffixes = "  ".join(f".{k.value}" for k in self.profile.kinds)
            self.show_banner(
                "Scan complete, No supported files found", f"recognized suffixes: {suffixes}", level="warning"
            )
        else:
            scan_state = StepState.WARNING if has_issues else StepState.DONE
            self.workflow.set_status(Step.SCAN, scan_state)

        self.log(f"Scan complete: {filtered.n_files} data files, {len(filtered.groups)} samples")
        for group in filtered.groups_with_issues():
            issues = ", ".join(str(issue) for issue in group.issues)
            self.log(f"  ⚠ {group.sample_id}: {issues}")

        self._refresh_gates()
        self._refresh_badges()

    def _on_focus_changed(self) -> None:
        """Row selection changed: The previous sample, has a stale preview."""
        current = self.step3.current_sample_id()
        self._invalidate_if_needed(Step.SCAN, current != self._preview_sample_id)
        self._refresh_gates()

    def _on_selection_changed(self) -> None:
        """Selection changed: Previous export may be out of date."""
        self._invalidate_if_needed(Step.PARAMS, True)
        self._refresh_gates()

    # ---- step ④ Parameters and preview --------------------------------------------

    def _on_params_changed(self) -> None:
        """Parameters changed: Existing previews, and derived exports, are out of date."""
        self._invalidate_if_needed(Step.SCAN, True)
        self._refresh_gates()

    def _start_preview(self) -> None:
        if self._inventory is None:
            return
        sample_id = self.step3.current_sample_id()
        if not sample_id or sample_id not in self._inventory.groups:
            self._warn("Select a sample first", "In Step 3 select a sample row to preview.")
            return
        view_key = self.step4.current_view_key()
        kind = next((v.kind for v in self.profile.preview_views if v.key == view_key), None)
        if kind is None:
            return

        group = self._inventory.groups[sample_id]
        values = self.step4.param_values()

        self._preview_sample_id = sample_id
        self._preview_kind = kind
        self.workflow.set_status(Step.PARAMS, StepState.IN_PROGRESS)
        self._refresh_badges()
        self.log(f"Generate preview: {sample_id} / {kind}")

        if kind is DataKind.WAVELET:
            cmap = str(values.get("wt_cmap", "magma"))
            k_range = (float(values.get("wt_k_min", 0.0)), float(values.get("wt_k_max", 12.0)))
            r_range = (float(values.get("wt_r_min", 0.0)), float(values.get("wt_r_max", 4.0)))
            self._preview_chips = [
                f"Sample {sample_id}", "Type .wavelet",
                f"Color scale {cmap}", f"k [{k_range[0]:g}, {k_range[1]:g}]",
                f"R [{r_range[0]:g}, {r_range[1]:g}]",
            ]
            self.runner.submit(
                "preview",
                lambda: preview_wavelet(group, cmap=cmap, k_range=k_range, r_range=r_range),
            )
            return

        dpi = int(values.get("dpi", 300))
        style_name = str(values.get("style", "publication"))
        style = profile_named(style_name).with_overrides(dpi=dpi)
        self._preview_style = style
        self._preview_chips = [
            f"Sample {sample_id}", f"Type .{kind.value}",
            f"DPI {style.dpi}", f"Palette {style.name}",
        ]
        self.runner.submit("preview", lambda: preview_for_kind(group, kind, profile=style))

    def _handle_preview_finished(self, result) -> None:
        self.step4.show_result(result, self._preview_chips)
        params_state = StepState.WARNING if result.warnings else StepState.DONE
        self.workflow.set_status(Step.PARAMS, params_state)
        self.log(f"Preview complete: {result.curve_count} curves")
        for note in result.notes:
            self.log(f"  · {note}")
        for warning in result.warnings:
            self.log(f"  ⚠ {warning}")
        self._refresh_gates()
        self._refresh_badges()

    # ---- step ⑤ Export ---------------------------------------------------

    def _start_export(self) -> None:
        if self._inventory is None:
            return
        checked = sorted(self.step3.checked_sample_ids())
        if not checked:
            return
        products = self.step5.selected_products()
        if "png" not in products:
            self._warn("No available outputs", "Select PNG plots to export.")
            return

        output_text = self.step2.folder_text()
        if not output_text:
            return
        base = Path(output_text) / self.profile.key.upper()
        figures_dir = base / "figures"
        manifest_path = base / "manifest.csv"

        values = self.step4.param_values()
        dpi = int(values.get("dpi", 300))
        style_name = str(values.get("style", "publication"))
        style = profile_named(style_name).with_overrides(dpi=dpi)
        wt_cmap = str(values.get("wt_cmap", "magma"))
        wt_k_range = (float(values.get("wt_k_min", 0.0)), float(values.get("wt_k_max", 12.0)))
        wt_r_range = (float(values.get("wt_r_min", 0.0)), float(values.get("wt_r_max", 4.0)))

        exportable_kinds = self._plottable_kinds()
        planned: list[tuple[str, DataKind, Path]] = []
        for sample_id in checked:
            group = self._inventory.groups[sample_id]
            for kind in group.kinds:
                if kind not in exportable_kinds:
                    continue
                safe = f"{sample_id}_{kind}".replace("/", "_").replace(" ", "_")
                planned.append((sample_id, kind, figures_dir / f"{safe}.png"))

        if not planned:
            self._warn("No curves to export", "No supported data for the selected samples.")
            return

        overwrite_mode = "overwrite"
        existing = [path for _, _, path in planned if path.exists()]
        if existing:
            choice = QMessageBox.question(
                self,
                "File already exists",
                f"{len(existing)} files already exist. Overwrite them? Choose No to skip existing files.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            overwrite_mode = "overwrite" if choice == QMessageBox.StandardButton.Yes else "skip"

        self._export_cancelled = False
        self._open_after_export = self.step2.open_after_export.isChecked()
        self.workflow.set_status(Step.EXPORT, StepState.IN_PROGRESS)
        self._refresh_badges()
        self.step5.set_running(True)
        runner = self.runner
        inventory = self._inventory

        def work() -> list[tuple[str, str, str, str]]:
            rows: list[tuple[str, str, str, str]] = []
            manifest_rows: list[ManifestRow] = []
            total = len(planned)
            for index, (sample_id, kind, path) in enumerate(planned, start=1):
                label = f"{sample_id}/{kind}"
                if runner.cancelled or self._export_cancelled:
                    rows.append((label, str(path), "Cancelled", "Export cancelled"))
                    continue
                runner.report_progress(index - 1, total, path.name)
                if path.exists() and overwrite_mode == "skip":
                    rows.append((label, str(path), "Skip", "File already exists, Skipped by policy"))
                    continue
                group = inventory.groups[sample_id]
                try:
                    if kind is DataKind.WAVELET:
                        result = preview_wavelet(
                            group, cmap=wt_cmap, k_range=wt_k_range, r_range=wt_r_range
                        )
                        params = {
                            "dpi": dpi, "cmap": wt_cmap,
                            "k_range": wt_k_range, "r_range": wt_r_range,
                        }
                    else:
                        result = preview_for_kind(group, kind, profile=style)
                        params = {"dpi": style.dpi, "style": style.name}
                    if result.curve_count == 0:
                        reason = ". ".join(result.warnings) or "No curves to plot"
                        rows.append((label, str(path), "Failed", reason))
                        continue
                    atomic_write(path, lambda tmp, fig=result.figure: fig.savefig(
                        tmp, dpi=dpi, facecolor="white"
                    ))
                except OSError as exc:
                    rows.append((label, str(path), "Failed", f"Write failed: {exc}"))
                    continue
                sources = tuple(f.path for f in group.files_of(kind))
                manifest_rows.append(ManifestRow(path, sources, params))
                rows.append((label, str(path), "Success", ""))
                runner.log(f"Written {path.name}")
            runner.report_progress(total, total, "")
            if manifest_rows:
                append_manifest(manifest_path, manifest_rows)
            return rows

        self.log(f"Start export, Total {len(planned)} files → {figures_dir}")
        self.runner.submit("export", work)

    def _handle_export_finished(self, rows: list[tuple[str, str, str, str]]) -> None:
        output_dir = str(Path(self.step2.folder_text()) / self.profile.key.upper())
        self.step5.show_results(rows, output_dir=output_dir)
        self.step5.set_running(False)
        succeeded = sum(1 for row in rows if row[2] == "Success")
        skipped = sum(1 for row in rows if row[2] in ("Skip", "Cancelled"))
        failed = sum(1 for row in rows if row[2] == "Failed")
        self.log(f"Export complete: Success {succeeded} · Skip {skipped} · Failed {failed}")
        export_state = StepState.DONE if failed == 0 else StepState.WARNING
        self.workflow.set_status(Step.EXPORT, export_state)
        self._refresh_badges()
        self._refresh_gates()
        if self._open_after_export and succeeded:
            self._open_output_folder()

    def _cancel_export(self) -> None:
        self._export_cancelled = True
        self.log("Export cancellation requested, Stopping after the current file")

    def _open_output_folder(self) -> None:
        output_text = self.step2.folder_text()
        if not output_text:
            return
        target = Path(output_text) / self.profile.key.upper()
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ---- gating / badges --------------------------------------------------

    def _invalidate_if_needed(self, from_step: Step, changed: bool) -> None:
        """standard's ``⤼``: flag downstream steps stale when something upstream of
        them changed after they had already produced a real result.

        Deliberately a no-op when nothing downstream has run yet (``NOT_STARTED``)
        or is already flagged (``STALE``) — otherwise every keystroke while
        still filling in Step 2 or Step 4 would flip badges that were never
        meaningful in the first place.  This only repaints badges; it never
        gates a button on its own — :meth:`WorkflowState.gate_reason` reads
        live readiness, not badge state, so a stale export is still available
        to re-run, not locked out.
        """
        if not changed:
            return
        if any(
            self.workflow.status(step) not in (StepState.NOT_STARTED, StepState.STALE)
            for step in Step
            if step > from_step
        ):
            self.workflow.invalidate_from(from_step)

    def _refresh_gates(self) -> None:
        readiness = self.workflow.readiness
        readiness.scan_selection_count = self.step3.selection_count()
        readiness.batchable_selection_count = self.step3.batchable_selection_count()
        readiness.products_selected_count = len(self.step5.selected_products())
        readiness.job_running = self.runner.busy
        error = self.step4.validation_error()
        readiness.params_valid = error is None
        readiness.params_error = error or ""

        self.step3.set_scan_enabled(
            self.workflow.gate_reason(Step.SCAN) is None,
            self.workflow.gate_reason(Step.SCAN) or "",
        )
        self.step4.set_preview_enabled(
            self.workflow.gate_reason(Step.PARAMS) is None,
            self.workflow.gate_reason(Step.PARAMS) or "",
        )
        self.step5.set_export_enabled(
            self.workflow.gate_reason(Step.EXPORT) is None,
            self.workflow.gate_reason(Step.EXPORT) or "",
        )
        self._update_export_preview()
        self._refresh_badges()

    def _update_export_preview(self) -> None:
        output_text = self.step2.folder_text()
        if output_text:
            target = Path(output_text) / self.profile.key.upper()
            self.step5.set_target(f"Will write {target}")
        else:
            self.step5.set_target("In Step 2, choose an output folder")

        file_count = 0
        if self._inventory is not None and "png" in self.step5.selected_products():
            exportable_kinds = self._plottable_kinds()
            for sample_id in self.step3.checked_sample_ids():
                group = self._inventory.groups.get(sample_id)
                if group:
                    file_count += len(exportable_kinds & set(group.kinds))
        if file_count:
            self.step5.set_predicted(f"Planned output {file_count} files (Plot {file_count})")
        else:
            self.step5.set_predicted("No files will be generated")

    def _refresh_badges(self) -> None:
        for step in Step:
            symbol = STATE_SYMBOL[self.workflow.status(step)]
            self.rail.item(step.value).setText(f"{symbol}  {STEP_LABELS[step.value]}")

    # ---- job plumbing -------------------------------------------------

    def _on_started(self, name: str) -> None:
        self.status.showMessage(f"Running: {name}")

    def _on_finished(self, name: str, result: object) -> None:
        if name == "scan":
            self._handle_scan_finished(result)
        elif name == "preview":
            self._handle_preview_finished(result)
        elif name == "export":
            self._handle_export_finished(result)

    def _on_failed(self, name: str, message: str, trace: str) -> None:
        self.log(f"Task failed ({name}): {message}")
        self.log(trace.strip())
        if name == "scan":
            self.workflow.set_status(Step.SCAN, StepState.FAILED)
        elif name == "preview":
            self.workflow.set_status(Step.PARAMS, StepState.FAILED)
        elif name == "export":
            self.workflow.set_status(Step.EXPORT, StepState.FAILED)
            self.step5.set_running(False)
        self._refresh_badges()
        self._refresh_gates()
        self.show_banner("Operation failed", message, level="error")

    def _set_busy(self, busy: bool) -> None:
        self.step1.set_busy(busy)
        self.step2.set_busy(busy)
        self.step3.set_busy(busy)
        self.step4.set_busy(busy)
        self.step5.set_busy(busy)
        self.status.showMessage("Processing…" if busy else "Ready")
        self.workflow.readiness.job_running = busy
        self._refresh_gates()

    # ---- session (standard §8) ----------------------------------------------

    def _restore_session(self) -> None:
        values = load_workbench(self.profile.key)
        self._recent_folders = list(values.get("recent_folders", []))
        self.step1.set_recent(self._recent_folders)

        data_folder = str(values.get("data_folder", ""))
        if data_folder:
            self.step1.set_folder(data_folder)
            self._on_data_folder_committed(data_folder)

        output_folder = str(values.get("output_folder", ""))
        if output_folder:
            self._setting_output_programmatically = True
            try:
                self.step2.set_folder(output_folder)
            finally:
                self._setting_output_programmatically = False
            self._output_auto = False

        if values.get("open_after_export"):
            self.step2.open_after_export.setChecked(True)

        param_values = {
            key[len("param_"):]: value
            for key, value in values.items()
            if key.startswith("param_")
        }
        if param_values:
            self.step4.set_param_values(param_values)

    def _save_session(self) -> None:
        data_folder = self.step1.folder_text()
        recent = [f for f in self._recent_folders if f != data_folder]
        if data_folder:
            recent.insert(0, data_folder)
        self._recent_folders = recent[:5]
        self.step1.set_recent(self._recent_folders)

        values: dict[str, object] = {
            "data_folder": data_folder,
            "output_folder": self.step2.folder_text(),
            "open_after_export": self.step2.open_after_export.isChecked(),
            "recent_folders": self._recent_folders,
        }
        for key, value in self.step4.param_values().items():
            values[f"param_{key}"] = value
        save_workbench(self.profile.key, values)

    # ---- lifecycle ------------------------------------------------------

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self._save_session()
        if self.runner.busy:
            self.log("Closing window, Running tasks will stop at the next checkpoint")
        self.runner.shutdown(wait=False)
        super().closeEvent(event)

    @property
    def is_spent(self) -> bool:
        return self.runner.is_shutdown


class _PathReadout(QLabel):
    """Read-only path: Ellipsis + hover Full path + Click to copy (standard §2)."""

    def __init__(self, prefix: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._prefix = prefix
        self._full = ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to copy full path")
        self.set_path("")

    def set_path(self, text: str) -> None:
        self._full = text
        display = text if text else "—"
        metrics = self.fontMetrics()
        elided = metrics.elidedText(display, Qt.TextElideMode.ElideMiddle, 240)
        self.setText(f"{self._prefix}{elided}")
        if text:
            self.setToolTip(f"{text}\n Click to copy full path")
        else:
            self.setToolTip("Not selected yet")

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if self._full:
            QGuiApplication.clipboard().setText(self._full)
        super().mousePressEvent(event)
