"""The XBench workbench: one window over every technique.

It began as three windows, one per technique.  That is no longer what happens:
the launcher's three technique cards start the group's *existing* programs, and
this window is the fourth card — the one thing none of them can do, which is
read XAS, XRD/TOPAS and total-scattering data out of a single folder and draw
them all in one style.  :data:`WORKBENCHES` survives from the old design purely
as the 只看 filter, narrowing the view without re-walking the folder.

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

WORKFLOW_STEPS = ("① 扫描数据", "② 预览曲线", "③ 导出")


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
    title="XBench 预览工作台",
    subtitle="跨技术扫描 · 统一风格预览 · PNG 批量导出",
    techniques=frozenset(Technique),
    hint="一次扫描认全三种技术的数据，用同一套调色板和线宽出图",
)

#: Technique slices.  Once these were three separate windows; they are now
#: only the 只看 filter's options — the same scan, seen one technique at a time.
WORKBENCHES: tuple[WorkbenchSpec, ...] = (
    WorkbenchSpec(
        key="xas",
        title="XAS 工作台",
        subtitle="X 射线吸收谱",
        techniques=frozenset({Technique.XAS}),
        hint="Athena / Artemis 导出：.nor  .nder  .chik3  .chir_mag  .lcf",
    ),
    WorkbenchSpec(
        key="xrd",
        title="XRD / TOPAS 工作台",
        subtitle="衍射与 Rietveld 精修",
        techniques=frozenset({Technique.XRD, Technique.ND}),
        hint="TOPAS 导出与衍射图样：.xye  X_Yobs.xy  hklm_d_Th2_Ip.txt",
    ),
    WorkbenchSpec(
        key="pdf",
        title="PDF / 全散射工作台",
        subtitle="对分布函数",
        techniques=frozenset({Technique.TOTAL_SCATTERING}),
        hint="PDFgetX / PDFgui 导出：.iq  .sq  .fq  .gr  .lorch.gr  .fgr",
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
        heading = QLabel("活动记录")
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
        self.status.showMessage("就绪")
        self.log(f"{self.spec.title} 已打开。{self.spec.hint}")
        self.log("第一步：选择数据目录并扫描。只显示本工作台负责的技术。")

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
        self.banner_dismiss = QPushButton("知道了")
        self.banner_dismiss.clicked.connect(self.clear_banner)
        banner_layout.addWidget(self.banner_dismiss)
        self.banner.setVisible(False)
        return self.banner

    def show_banner(self, title: str, message: str, level: str = "error") -> None:
        """Report a problem inline, and put the detail in the activity log."""
        first_line = message.strip().splitlines()[0] if message.strip() else ""
        self.banner_label.setText(f"<b>{title}</b>　{first_line}")
        self.banner_label.setProperty("state", level)
        self.banner_label.style().unpolish(self.banner_label)
        self.banner_label.style().polish(self.banner_label)
        colour = {"error": "#B42318", "warning": "#A85D00"}.get(level, "#667085")
        self.banner.setStyleSheet(
            f"QFrame#Banner {{ background: #FFFFFF; border-bottom: 2px solid {colour}; }}"
        )
        self.banner.setVisible(True)
        self.log(f"{title}：{message}")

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
        self.status.showMessage("正在处理…" if busy else "就绪")

    # ---- jobs -----------------------------------------------------------

    def _start_scan(self, root: Path, identity) -> None:
        if not root.is_dir():
            self._warn("目录不存在", f"找不到目录：{root}")
            return
        self.clear_banner()
        self.log(f"开始扫描：{root}")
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
        self.log(f"生成预览：{sample_id} / {kind}（样式 {profile_name}）")
        self.runner.submit(
            "preview",
            lambda: preview_for_kind(
                group, kind, profile=profile, x_limits=x_limits, auto_trim=x_limits is None
            ),
        )

    def _start_png_export(self, directory: Path, all_samples: bool) -> None:
        if self._inventory is None:
            self._warn("尚未扫描", "请先在第一步扫描一个数据目录。")
            return
        profile = profile_named(self.preview_pane.profile_combo.currentText())
        if all_samples:
            sample_ids = list(self._inventory.sample_ids)
        else:
            current, _ = self.preview_pane.current_selection()
            sample_ids = [current] if current else []
        if not sample_ids:
            self._warn("没有样品", "扫描结果里没有可导出的样品。")
            return

        inventory = self._inventory
        runner = self.runner
        # The same x-range the preview is showing.  Batch export used to take
        # the defaults, so unchecking 自动裁剪 and setting a range changed the
        # figure on screen and nothing about the files — the opposite of this
        # module's promise that what is on screen is what the paper gets.
        x_limits = self.preview_pane.x_limits()
        auto_trim = x_limits is None
        skipped: list[str] = []

        def work() -> tuple[list[Path], list[str]]:
            written: list[Path] = []
            for sample_id in sample_ids:
                if runner.cancelled:
                    runner.log("导出已中止（窗口关闭）")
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
                    runner.log(f"已写出 {written[-1].name}")
            return written, skipped

        self.log(f"开始导出 PNG，共 {len(sample_ids)} 个样品 → {directory}")
        self.runner.submit("png", work)

    def _start_origin_check(self) -> None:
        self.log("检测 OriginPro…")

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
            where = "已接管你已打开的 Origin" if adopted else "已新建后台会话"
            summary = f"OriginPro 可用（{where}）。导出在唯一的会话中串行执行。"
            return True, summary, summary + "\n" + ORIGIN_EXPORT_PENDING_REASON

        self.runner.submit("origin_check", work)

    def _start_origin_export(self, target: Path, verify: bool) -> None:
        if not ORIGIN_EXPORT_READY:  # pragma: no cover - button is disabled
            self._warn("Origin 建图逻辑尚未接入", ORIGIN_EXPORT_PENDING_REASON)
            return
        if self._inventory is None or not self._inventory.groups:
            self._warn("尚未扫描", "请先在第一步扫描一个数据目录。")
            return

        all_samples = self.export_pane.all_samples.isChecked()
        if all_samples:
            sample_ids = list(self._inventory.sample_ids)
        else:
            current, _ = self.preview_pane.current_selection()
            sample_ids = [current] if current else []
        if not sample_ids:
            self._warn("没有选中的样品", "请先在第二步选择一个样品，或勾选「导出全部样品」。")
            return

        profile_name = self.preview_pane.profile_combo.currentText()
        profile = profile_named(profile_name)
        inventory = self._inventory

        def work(runner: JobRunner) -> Path:
            runner.log(f"正在准备 Origin 导出数据（{len(sample_ids)} 个样品）…")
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
                        runner.log(f"  ⚠ 跳过无法读取的文件 {found.path.name}: {exc}")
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
                            f"  · HKL tick：{sid} / {phase_name}（{len(positions)} 条）"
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
                raise OriginSessionError("所选样品没有可导出的有效数据")

            runner.log(f"已准备 {total_items} 个图目，正在调用 Origin 会话…")
            service = ensure_service()
            verify_dir = None
            if verify:
                verify_dir = target.parent / f".xbench-verify-{target.stem}"
                verify_dir.mkdir(parents=True, exist_ok=True)
                runner.log(f"已开启像素校验，工作目录：{verify_dir}")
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
                runner.log("像素校验通过：保存前后图页一致")
            runner.log(f"Origin 工程生成成功：{out_path.name}")
            return out_path

        self.log(f"开始导出 Origin 工程 → {target}")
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
            self.log(f"（另有 {dropped} 个文件不在当前筛选范围内）")
        if not inventory.groups:
            self.show_banner(
                "当前筛选下没有数据",
                f"该目录里没有匹配的文件。{self.spec.hint}",
                level="warning",
            )
        else:
            self.clear_banner()

    def _on_started(self, name: str) -> None:
        self.status.showMessage(f"正在执行：{name}")

    def _on_finished(self, name: str, result: object) -> None:
        if name == "scan":
            self._full_inventory = result
            self._show_inventory(result)
            inventory = self._inventory
            self.log(
                f"扫描完成：{inventory.n_files} 个数据文件，"
                f"{len(inventory.groups)} 个样品，"
                f"{len(inventory.unrecognised)} 个未识别文件"
            )
            for group in inventory.groups_with_issues():
                self.log(
                    f"  ⚠ {group.sample_id}："
                    + "、".join(str(issue) for issue in group.issues)
                )
            if inventory.groups:
                self.rail.setCurrentRow(1)
        elif name == "preview":
            self.preview_pane.show_result(result, self._preview_profile)
            self.log(f"预览完成：{result.curve_count} 条曲线")
            for note in result.notes:
                self.log(f"  · {note}")
            for warning in result.warnings:
                self.log(f"  ⚠ {warning}")
        elif name == "png":
            paths, skipped = result
            for path in paths:
                self.export_pane.add_record(str(path))
            if paths:
                self.log(f"PNG 导出完成：{len(paths)} 个文件")
                if skipped:
                    self.log(f"  ⚠ {len(skipped)} 项没有可绘制的曲线，已跳过")
            else:
                # "导出完成：0 个文件" reads as success and sends the user off
                # to look for figures that were never written.
                self.log("PNG 导出结束，但没有写出任何文件")
                self.show_banner(
                    "没有导出任何图",
                    "所选样品里没有可绘制的曲线 —— 通常是文件读取失败，"
                    "或当前筛选把数据排除在外了。详情见活动记录。",
                    level="warning",
                )
        elif name == "origin_check":
            available, summary, detail = result
            self.export_pane.set_origin_available(available, summary)
            for line in detail.splitlines():
                self.log(line)
            if not available:
                self.show_banner("OriginPro 不可用", summary, level="warning")
        elif name == "origin_export":
            path = result
            self.export_pane.add_record(str(path))
            self.log(f"Origin 工程导出完成：{path.name} → {path}")
            self.show_banner("Origin 导出完成", f"工程已保存至：{path.name}", level="success")

    def _on_failed(self, name: str, message: str, trace: str) -> None:
        # The traceback goes to the log only — it is evidence, not a dialog.
        self.log(f"任务失败（{name}）：{message}")
        self.log(trace.strip())
        self.show_banner("操作失败", message, level="error")

    # ---- misc -----------------------------------------------------------

    def _save_current_png(self) -> None:  # pragma: no cover - needs a dialog
        result = self.preview_pane.result
        if result is None:
            return
        chosen, _ = QFileDialog.getSaveFileName(self, "保存预览图", "", "PNG 图片 (*.png)")
        if not chosen:
            return
        # The profile the figure was *rendered* with, not whatever the combo
        # box says now: switching it after previewing used to write a
        # publication-weight figure at presentation DPI.
        profile = profile_named(self.preview_pane.result_profile)
        path = self.preview_pane.save_figure(Path(chosen), profile.dpi)
        self.log(f"已保存：{path}")
        self.export_pane.add_record(str(path))

    def _warn(self, title: str, message: str) -> None:
        self.show_banner(title, message, level="warning")

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        """Close for good: the runner shuts down, so this window is spent.

        ``JobRunner.shutdown`` is one-way — a reopened instance would look
        normal and raise ``JobRunner 已关闭`` from inside a Qt slot on the first
        click, where nothing shows it.  The launcher checks
        :attr:`JobRunner.is_shutdown` and builds a fresh window instead of
        handing this one back.
        """
        if self.runner.busy:
            self.log("窗口关闭中，正在执行的任务会在下一个检查点停止")
        self.runner.shutdown(wait=False)
        super().closeEvent(event)

    @property
    def is_spent(self) -> bool:
        """True when this window can no longer run anything."""
        return self.runner.is_shutdown
