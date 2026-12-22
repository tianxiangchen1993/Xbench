"""The XBench workbench: one window over every technique.

It began as three windows, one per technique.  That is no longer what happens:
the launcher's three technique cards start the group's *existing* programs, and
this window is the fourth card — the one thing none of them can do, which is
read XAS, XRD/TOPAS and total-scattering data out of a single folder and draw
them all in one style.  :data:`WORKBENCHES` survives from the old design purely
as the Filter filter, narrowing the view without re-walking the folder.

Structure inside a window follows the TOPAS ``GUI_REDESIGN_PLAN``: workflow
destinations rather than file-type tabs, one primary action per view, and an
activity drawer that holds detail without competing with the data.

Every long operation goes through :class:`~xbench_app.jobs.JobRunner`, so the
window never freezes and actions disable and re-enable as a set.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from xbench_core.discovery import Inventory, scan
from xbench_core.kinds import DataKind, Technique
from xbench_core.readers import fgr_difference_convention, read_typed
from xbench_origin.composite_project import (
    OriginCompositeExportRequest,
    export_composite_project,
)
from xbench_origin.errors import OriginSessionError, OriginUnavailable
from xbench_origin.pdf_project import OriginPdfCurve, OriginPdfItem
from xbench_origin.service import ensure_service
from xbench_origin.style import Role, profile_named
from xbench_origin.xas_project import OriginXasCurve, OriginXasItem
from xbench_origin.xrd_project import OriginXrdCurve, OriginXrdHklTick, OriginXrdItem
from xbench_plot import plottable_kinds, preview_for_kind, save_png

from .jobs import JobRunner
from .panes.export_pane import (
    ORIGIN_EXPORT_PENDING_REASON,
    ORIGIN_EXPORT_READY,
    ExportPane,
)
from .panes.preview_pane import PreviewPane
from .panes.scan_pane import ScanPane
from .theme import stylesheet

__all__ = [
    "TechniqueWindow",
    "WORKFLOW_STEPS",
    "WORKBENCHES",
    "ALL_TECHNIQUES",
    "WorkbenchSpec",
]

WORKFLOW_STEPS = ("① Scan data", "② Preview curves", "③ Export")


@dataclass(frozen=True, slots=True)
class WorkbenchSpec:
    """What distinguishes one workbench window from another."""

    key: str
    title: str
    subtitle: str
    techniques: frozenset[Technique]
    hint: str


#: The XBench preview workbench: one window over every technique.
#:
#: The three per-technique tools are the group's existing programs, launched
#: from the hub — reproducing their features here would mean rewriting some
#: 23,000 lines.  What this window adds instead is what none of them can do:
#: read all three techniques from one folder and draw them in one style.
ALL_TECHNIQUES = WorkbenchSpec(
    key="xbench",
    title="XBench Preview workbench",
    subtitle="Cross-technique scan · Consistent plot styling · PNG Batch export",
    techniques=frozenset(Technique),
    hint="Find data for all three techniques in one scan, Apply a common palette and line width",
)

#: Technique slices.  Once these were three separate windows; they are now
#: only the Filter filter's options — the same scan, seen one technique at a time.
WORKBENCHES: tuple[WorkbenchSpec, ...] = (
    WorkbenchSpec(
        key="xas",
        title="XAS Workbench",
        subtitle="X-ray absorption spectra",
        techniques=frozenset({Technique.XAS}),
        hint="Athena / Artemis Export: .nor  .nder  .chik3  .chir_mag  .lcf",
    ),
    WorkbenchSpec(
        key="xrd",
        title="XRD / TOPAS Workbench",
        subtitle="Diffraction and Rietveld refinement",
        techniques=frozenset({Technique.XRD, Technique.ND}),
        hint="TOPAS exports and diffraction patterns: .xye  X_Yobs.xy  hklm_d_Th2_Ip.txt",
    ),
    WorkbenchSpec(
        key="pdf",
        title="PDF / Total scattering workbench",
        subtitle="Pair distribution function",
        techniques=frozenset({Technique.TOTAL_SCATTERING}),
        hint="PDFgetX / PDFgui Export: .iq  .sq  .fq  .gr  .lorch.gr  .fgr",
    ),
)


class TechniqueWindow(QMainWindow):
    """Scan a folder, preview any technique in it, export — in one window."""

    def __init__(self, spec: WorkbenchSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.setWindowTitle(f"XBench — {spec.title}")
        self.resize(1280, 840)
        self.setMinimumSize(1040, 700)
        self.setStyleSheet(stylesheet())
        # A top-level window, not a child dialog, so it gets its own taskbar
        # entry and can sit on a second monitor.
        self.setWindowFlag(Qt.WindowType.Window, True)

        self.runner = JobRunner(self)
        self._inventory: Inventory | None = None
        self._full_inventory: Inventory | None = None
        self._preview_profile: str = ""
        #: Extra narrowing chosen in the UI, on top of ``spec.techniques``.
        self._filter_key: str = ""

        self._build()
        self._connect()

    # ---- construction ---------------------------------------------------

    def _build(self) -> None:
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.rail = QListWidget()
        self.rail.setObjectName("WorkflowRail")
        self.rail.setFixedWidth(190)
        for step in WORKFLOW_STEPS:
            self.rail.addItem(QListWidgetItem(step))
        self.rail.setCurrentRow(0)
        layout.addWidget(self.rail)

        self.scan_pane = ScanPane()
        self.preview_pane = PreviewPane()
        self.export_pane = ExportPane()

        self.stack = QStackedWidget()
        for pane in (self.scan_pane, self.preview_pane, self.export_pane):
            self.stack.addWidget(pane)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.stack)

        drawer = QWidget()
        drawer_layout = QVBoxLayout(drawer)
        drawer_layout.setContentsMargins(16, 8, 16, 8)
        drawer_layout.setSpacing(4)
        heading = QLabel("Activity log")
        heading.setStyleSheet("font-weight: 600;")
        drawer_layout.addWidget(heading)
        self.activity_log = QPlainTextEdit()
        self.activity_log.setObjectName("ActivityLog")
        self.activity_log.setReadOnly(True)
        drawer_layout.addWidget(self.activity_log)
        splitter.addWidget(drawer)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([680, 170])

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._build_banner())
        right_layout.addWidget(splitter, 1)

        layout.addWidget(right, 1)
        self.setCentralWidget(central)

        self.status = self.statusBar()
        self.status.showMessage("Ready")
        self.log(f"{self.spec.title} Opened.{self.spec.hint}")
        self.log("Step 1: Choose a directory and scan.Only the selected technique is shown.")

    def _build_banner(self) -> QFrame:
        """An inline problem banner.

        The design system reserves modal dialogs for things the user must
        acknowledge, and keeps full tracebacks in the log rather than in a
        message box.  A banner also leaves the window scriptable — a modal
        blocks the event loop, which is why the GUI tests could not run past
        the first failure.
        """
        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(16, 8, 16, 8)
        banner_layout.setSpacing(12)
        self.banner_label = QLabel("")
        self.banner_label.setWordWrap(True)
        banner_layout.addWidget(self.banner_label, 1)
        self.banner_dismiss = QPushButton("OK")
        self.banner_dismiss.clicked.connect(self.clear_banner)
        banner_layout.addWidget(self.banner_dismiss)
        self.banner.setVisible(False)
        return self.banner

    def show_banner(self, title: str, message: str, level: str = "error") -> None:
        """Report a problem inline, and put the detail in the activity log."""
        first_line = message.strip().splitlines()[0] if message.strip() else ""
        self.banner_label.setText(f"<b>{title}</b> {first_line}")
        self.banner_label.setProperty("state", level)
        self.banner_label.style().unpolish(self.banner_label)
        self.banner_label.style().polish(self.banner_label)
        colour = {"error": "#B42318", "warning": "#A85D00"}.get(level, "#667085")
        self.banner.setStyleSheet(
            f"QFrame#Banner {{ background: #FFFFFF; border-bottom: 2px solid {colour}; }}"
        )
        self.banner.setVisible(True)
        self.log(f"{title}: {message}")

    def clear_banner(self) -> None:
        self.banner.setVisible(False)
        self.banner_label.setText("")

    def _connect(self) -> None:
        self.rail.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.scan_pane.scan_requested.connect(self._start_scan)
        self.scan_pane.filter_changed.connect(self._apply_filter)
        self.preview_pane.preview_requested.connect(self._start_preview)
        self.preview_pane.save_requested.connect(self._save_current_png)
        self.export_pane.png_export_requested.connect(self._start_png_export)
        self.export_pane.origin_check_requested.connect(self._start_origin_check)
        self.export_pane.origin_export_requested.connect(self._start_origin_export)

        self.runner.started.connect(self._on_started)
        self.runner.finished.connect(self._on_finished)
        self.runner.failed.connect(self._on_failed)
        self.runner.message.connect(self.log)
        self.runner.busy_changed.connect(self._set_busy)

    # ---- logging --------------------------------------------------------

    def log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.activity_log.appendPlainText(f"[{stamp}] {text}")

    def _set_busy(self, busy: bool) -> None:
        self.scan_pane.set_busy(busy)
        self.preview_pane.set_busy(busy)
        self.export_pane.set_busy(busy)
        self.rail.setEnabled(not busy)
        self.status.showMessage("Processing…" if busy else "Ready")

    # ---- jobs -----------------------------------------------------------

    def _start_scan(self, root: Path, identity) -> None:
        if not root.is_dir():
            self._warn("Directory does not exist", f"Directory not found: {root}")
            return
        self.clear_banner()
        self.log(f"Start scan: {root}")
        self.runner.submit("scan", lambda: scan(root, identity=identity))

    def _start_preview(
        self, sample_id: str, kind: DataKind, profile_name: str, x_limits
    ) -> None:
        if self._inventory is None:
            return
        group = self._inventory.groups[sample_id]
        profile = profile_named(profile_name)
        #: Remembered so the finished figure is labelled with the profile it
        #: was built from, whatever the combo box says by the time it arrives.
        self._preview_profile = profile_name
        self.log(f"Generate preview: {sample_id} / {kind} (Style {profile_name})")
        self.runner.submit(
            "preview",
            lambda: preview_for_kind(
                group, kind, profile=profile, x_limits=x_limits, auto_trim=x_limits is None
            ),
        )

    def _start_png_export(self, directory: Path, all_samples: bool) -> None:
        if self._inventory is None:
            self._warn("No scan yet", "Scan a data directory in step 1 first.")
            return
        profile = profile_named(self.preview_pane.profile_combo.currentText())
        if all_samples:
            sample_ids = list(self._inventory.sample_ids)
        else:
            current, _ = self.preview_pane.current_selection()
            sample_ids = [current] if current else []
        if not sample_ids:
            self._warn("No samples", "No exportable samples found.")
            return

        inventory = self._inventory
        runner = self.runner
        # The same x-range the preview is showing.  Batch export used to take
        # the defaults, so unchecking Auto-crop and setting a range changed the
        # figure on screen and nothing about the files — the opposite of this
        # module's promise that what is on screen is what the paper gets.
        x_limits = self.preview_pane.x_limits()
        auto_trim = x_limits is None
        skipped: list[str] = []

        def work() -> tuple[list[Path], list[str]]:
            written: list[Path] = []
            for sample_id in sample_ids:
                if runner.cancelled:
                    runner.log("Export interrupted (Window closed)")
                    break
                group = inventory.groups[sample_id]
                for kind in plottable_kinds(group):
                    result = preview_for_kind(
                        group, kind, profile=profile,
                        x_limits=x_limits, auto_trim=auto_trim,
                    )
                    if result.curve_count == 0:
                        skipped.append(f"{sample_id}/{kind}")
                        continue
                    safe = f"{sample_id}_{kind}".replace("/", "_").replace(" ", "_")
                    written.append(save_png(result.figure, directory / f"{safe}.png",
                                            profile=profile))
                    runner.log(f"Written {written[-1].name}")
            return written, skipped

        self.log(f"Start export PNG, Total {len(sample_ids)} samples → {directory}")
        self.runner.submit("png", work)

    def _start_origin_check(self) -> None:
        self.log("Detect OriginPro…")

        def work() -> tuple[bool, str, str]:
            # Through OriginService, not a bare import.  The service is what
            # actually owns the single COM-affine thread and the single
            # session, and the reply below says so — so the check has to be the
            # thing it describes, or the sentence is decoration.
            from xbench_origin.service import ensure_service, shutdown_service

            try:
                adopted = ensure_service().run_sync(
                    lambda session: session.adopted_existing_origin
                )
            except OriginUnavailable as exc:
                # A service whose session failed to open would sit there as a
                # broken singleton and refuse every later attempt.
                shutdown_service(wait=False)
                detail = str(exc)
                return False, detail.splitlines()[0], detail
            where = "Using the existing Origin" if adopted else "Background session created"
            summary = f"OriginPro Available ({where}).Exports run sequentially in one session."
            return True, summary, summary + "\n" + ORIGIN_EXPORT_PENDING_REASON

        self.runner.submit("origin_check", work)

    def _start_origin_export(self, target: Path, verify: bool) -> None:
        if not ORIGIN_EXPORT_READY:  # pragma: no cover - button is disabled
            self._warn("Origin Plot builder unavailable", ORIGIN_EXPORT_PENDING_REASON)
            return
        if self._inventory is None or not self._inventory.groups:
            self._warn("No scan yet", "Scan a data directory in step 1 first.")
            return

        all_samples = self.export_pane.all_samples.isChecked()
        if all_samples:
            sample_ids = list(self._inventory.sample_ids)
        else:
            current, _ = self.preview_pane.current_selection()
            sample_ids = [current] if current else []
        if not sample_ids:
            self._warn("No samples selected", "Choose a sample in step 2, or select“Export all samples”.")
            return

        profile_name = self.preview_pane.profile_combo.currentText()
        profile = profile_named(profile_name)
        inventory = self._inventory

        def work(runner: JobRunner) -> Path:
            runner.log(f"Preparing Origin Export data ({len(sample_ids)} samples)…")
            pdf_items: list[OriginPdfItem] = []
            xrd_items: list[OriginXrdItem] = []
            xas_items: list[OriginXasItem] = []
            # HKL tick rows collected per sample, then attached to XRD/ND items.
            hkl_ticks: dict[str, list[OriginXrdHklTick]] = {}

            for sid in sample_ids:
                group = inventory.groups.get(sid)
                if group is None:
                    continue
                for found in group.files:
                    kind = found.kind
                    try:
                        _, table = read_typed(found.path)
                    except Exception as exc:  # noqa: BLE001
                        runner.log(f"  ⚠ Skip unreadable files {found.path.name}: {exc}")
                        continue

                    if kind == DataKind.HKL_TICKS:
                        # Reflection lists become tick rows, never curve series.
                        try:
                            positions = table.column("two_theta")
                        except Exception:
                            # Fall back to the 6th numeric column (0-based index 5).
                            positions = table.column(5)
                        phase_name = (found.phase or found.path.stem).strip() or sid
                        rows = hkl_ticks.setdefault(sid, [])
                        rows.append(
                            OriginXrdHklTick(
                                phase_name=phase_name,
                                phase_index=len(rows),
                                positions=positions,
                            )
                        )
                        runner.log(
                            f"  · HKL tick: {sid} / {phase_name} ({len(positions)} entries)"
                        )
                        continue

                    if kind.technique == Technique.TOTAL_SCATTERING:
                        curves_pdf: list[OriginPdfCurve] = []
                        if kind == DataKind.FGR:
                            _ = fgr_difference_convention(table)
                            cols = {c.lower(): c for c in table.columns}
                            x = table.column(cols.get("r", table.columns[0]))
                            gcalc = table.column(cols.get("gcalc", table.columns[1]))
                            gobs = table.column(cols.get("gobs", table.columns[2]))
                            gdiff = table.column(cols.get("gdiff", table.columns[3]))
                            curves_pdf.append(
                                OriginPdfCurve(
                                    label="Observed", x=x, y=gobs, role=Role.OBSERVED
                                )
                            )
                            curves_pdf.append(
                                OriginPdfCurve(
                                    label="Calculated", x=x, y=gcalc, role=Role.CALCULATED
                                )
                            )
                            curves_pdf.append(
                                OriginPdfCurve(
                                    label="Difference", x=x, y=gdiff, role=Role.DIFFERENCE
                                )
                            )
                        else:
                            x_col, y_col = table.columns[:2]
                            curves_pdf.append(
                                OriginPdfCurve(
                                    label=sid,
                                    x=table.column(x_col),
                                    y=table.column(y_col),
                                    role=Role.SERIES,
                                )
                            )
                        pdf_items.append(
                            OriginPdfItem(
                                title=found.path.stem,
                                kind=kind,
                                curves=tuple(curves_pdf),
                                sample_id=sid,
                            )
                        )
                    elif kind.technique in (Technique.XRD, Technique.ND):
                        curves_xrd: list[OriginXrdCurve] = []
                        x_col, y_col = table.columns[:2]
                        curves_xrd.append(
                            OriginXrdCurve(
                                label=found.path.stem,
                                x=table.column(x_col),
                                y=table.column(y_col),
                                role=Role.SERIES,
                            )
                        )
                        axis_mode = "d-spacing" if kind.technique == Technique.ND else "2theta"
                        xrd_items.append(
                            OriginXrdItem(
                                title=found.path.stem,
                                sample_id=sid,
                                curves=tuple(curves_xrd),
                                ticks=(),  # filled after the file loop
                                axis_kind=axis_mode,
                                kind=kind,
                            )
                        )
                    elif kind.technique == Technique.XAS:
                        curves_xas: list[OriginXasCurve] = []
                        x_col, y_col = table.columns[:2]
                        curves_xas.append(
                            OriginXasCurve(
                                label=found.path.stem,
                                x=table.column(x_col),
                                y=table.column(y_col),
                                role=Role.SERIES,
                            )
                        )
                        xas_items.append(
                            OriginXasItem(
                                title=found.path.stem,
                                sample_id=sid,
                                kind=kind,
                                curves=tuple(curves_xas),
                            )
                        )

            if hkl_ticks:
                xrd_items = [
                    OriginXrdItem(
                        title=item.title,
                        sample_id=item.sample_id,
                        curves=item.curves,
                        ticks=tuple(hkl_ticks.get(item.sample_id, ())),
                        axis_kind=item.axis_kind,
                        wavelength=item.wavelength,
                        kind=item.kind,
                    )
                    for item in xrd_items
                ]

            total_items = len(pdf_items) + len(xrd_items) + len(xas_items)
            if total_items == 0:
                raise OriginSessionError("No valid data to export for selected samples")

            runner.log(f"Prepared {total_items} plots, Calling Origin session…")
            service = ensure_service()
            verify_dir = None
            if verify:
                verify_dir = target.parent / f".xbench-verify-{target.stem}"
                verify_dir.mkdir(parents=True, exist_ok=True)
                runner.log(f"Pixel check enabled, Working directory: {verify_dir}")
            req = OriginCompositeExportRequest(
                destination=target,
                pdf_items=tuple(pdf_items),
                xrd_items=tuple(xrd_items),
                xas_items=tuple(xas_items),
                profile=profile,
                verify_dir=verify_dir,
            )
            out_path = service.run_sync(lambda s: export_composite_project(s, req))
            if verify:
                runner.log("Pixel check passed: Pages match after reopening")
            runner.log(f"Origin Project created: {out_path.name}")
            return out_path

        self.log(f"Start export Origin Project → {target}")
        self.runner.submit("origin_export", work)

    # ---- job results ----------------------------------------------------

    def _active_techniques(self) -> frozenset[Technique]:
        """The window's techniques, narrowed by the filter combo if one is set."""
        if not self._filter_key:
            return self.spec.techniques
        chosen = next((s for s in WORKBENCHES if s.key == self._filter_key), None)
        if chosen is None:
            return self.spec.techniques
        return frozenset(chosen.techniques & self.spec.techniques)

    def _apply_filter(self, key: str) -> None:
        """Re-slice the existing scan — no folder is walked again."""
        self._filter_key = key
        if self._full_inventory is None:
            return
        self._show_inventory(self._full_inventory)

    def _show_inventory(self, full: Inventory) -> None:
        inventory = full.filtered(self._active_techniques())
        self._inventory = inventory
        self.scan_pane.show_inventory(inventory)
        self.preview_pane.set_inventory(inventory)

        dropped = full.n_files - inventory.n_files
        if dropped:
            self.log(f" (Additional {dropped} files outside the current filter)")
        if not inventory.groups:
            self.show_banner(
                "No data for this filter",
                f"No matching files in this folder.{self.spec.hint}",
                level="warning",
            )
        else:
            self.clear_banner()

    def _on_started(self, name: str) -> None:
        self.status.showMessage(f"Running: {name}")

    def _on_finished(self, name: str, result: object) -> None:
        if name == "scan":
            self._full_inventory = result
            self._show_inventory(result)
            inventory = self._inventory
            self.log(
                f"Scan complete: {inventory.n_files} data files, "
                f"{len(inventory.groups)} samples, "
                f"{len(inventory.unrecognised)} unrecognized files"
            )
            for group in inventory.groups_with_issues():
                self.log(
                    f"  ⚠ {group.sample_id}: "
                    + ", ".join(str(issue) for issue in group.issues)
                )
            if inventory.groups:
                self.rail.setCurrentRow(1)
        elif name == "preview":
            self.preview_pane.show_result(result, self._preview_profile)
            self.log(f"Preview complete: {result.curve_count} curves")
            for note in result.notes:
                self.log(f"  · {note}")
            for warning in result.warnings:
                self.log(f"  ⚠ {warning}")
        elif name == "png":
            paths, skipped = result
            for path in paths:
                self.export_pane.add_record(str(path))
            if paths:
                self.log(f"PNG Export complete: {len(paths)} files")
                if skipped:
                    self.log(f"  ⚠ {len(skipped)} items have no curves to plot, Skipped")
            else:
                # "Export complete: 0 files" reads as success and sends the user off
                # to look for figures that were never written.
                self.log("PNG Export finished, No files were written")
                self.show_banner(
                    "No plots exported",
                    "No curves for selected samples —— Check file readability, "
                    "and current filters.See the activity log.",
                    level="warning",
                )
        elif name == "origin_check":
            available, summary, detail = result
            self.export_pane.set_origin_available(available, summary)
            for line in detail.splitlines():
                self.log(line)
            if not available:
                self.show_banner("OriginPro Unavailable", summary, level="warning")
        elif name == "origin_export":
            path = result
            self.export_pane.add_record(str(path))
            self.log(f"Origin Project export complete: {path.name} → {path}")
            self.show_banner("Origin Export complete", f"Project saved at: {path.name}", level="success")

    def _on_failed(self, name: str, message: str, trace: str) -> None:
        # The traceback goes to the log only — it is evidence, not a dialog.
        self.log(f"Task failed ({name}): {message}")
        self.log(trace.strip())
        self.show_banner("Operation failed", message, level="error")

    # ---- misc -----------------------------------------------------------

    def _save_current_png(self) -> None:  # pragma: no cover - needs a dialog
        result = self.preview_pane.result
        if result is None:
            return
        chosen, _ = QFileDialog.getSaveFileName(self, "Save preview", "", "PNG Image (*.png)")
        if not chosen:
            return
        # The profile the figure was *rendered* with, not whatever the combo
        # box says now: switching it after previewing used to write a
        # publication-weight figure at presentation DPI.
        profile = profile_named(self.preview_pane.result_profile)
        path = self.preview_pane.save_figure(Path(chosen), profile.dpi)
        self.log(f"Saved: {path}")
        self.export_pane.add_record(str(path))

    def _warn(self, title: str, message: str) -> None:
        self.show_banner(title, message, level="warning")

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        """Close for good: the runner shuts down, so this window is spent.

        ``JobRunner.shutdown`` is one-way — a reopened instance would look
        normal and raise ``JobRunner Closed`` from inside a Qt slot on the first
        click, where nothing shows it.  The launcher checks
        :attr:`JobRunner.is_shutdown` and builds a fresh window instead of
        handing this one back.
        """
        if self.runner.busy:
            self.log("Closing window, Running tasks will stop at the next checkpoint")
        self.runner.shutdown(wait=False)
        super().closeEvent(event)

    @property
    def is_spent(self) -> bool:
        """True when this window can no longer run anything."""
        return self.runner.is_shutdown
