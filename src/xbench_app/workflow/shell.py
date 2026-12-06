"""``WorkflowShell`` — 规范 §2 的壳层：命令条 / 步骤栏 / 工作区 / 活动记录 / 状态栏.

One shell class, driven entirely by a :class:`~.profile.WorkbenchProfile` —
the three workbenches differ only in which profile they pass in here.  规范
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
    "① 数据文件夹", "② 输出文件夹", "③ 扫描与选样", "④ 参数与预览", "⑤ 导出",
)

#: Kinds this pipeline reads but cannot turn into a figure at all (规范 §3.3's
#: "问题" column for a candidate that will never be batchable).  ``WAVELET`` is
#: NOT here — it renders through :func:`xbench_plot.preview_wavelet` instead of
#: the curve pipeline, but it is fully supported, not skipped.
_UNPLOTTABLE_KINDS = frozenset({DataKind.HKL_TICKS})
UNSUPPORTED_KIND_REASON = "此文件类型暂不支持预览/导出（需使用对应的专用工具）"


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
        self._output_auto = True  # 第②步是否还在跟随第①步自动预填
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
        heading = QLabel("▾ 活动记录")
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
        self.status.showMessage("就绪")
        self.log(f"{self.profile.title} 已打开。第一步：选择数据文件夹。")

        self._log_shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        self._log_shortcut.activated.connect(self._toggle_log)

        # 规范 §3：每步唯一主按钮，Ctrl+Enter 触发 —— 两个按键都要接（数字小键盘
        # 上是 Enter，主键盘上是 Return，Qt 把它们当两个不同的键序列）。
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

        self.data_path_label = _PathReadout("数据：")
        layout.addWidget(self.data_path_label)
        self.output_path_label = _PathReadout("输出：")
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
        dismiss = QPushButton("知道了")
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
        """Ctrl+Enter / Ctrl+Return — 规范 §3：每步唯一主按钮，都能用它触发。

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
        self.banner_label.setText(f"<b>{title}</b>　{first_line}")
        colour = {"error": "#B42318", "warning": "#A85D00"}.get(level, "#667085")
        self.banner.setStyleSheet(
            f"QFrame#Banner {{ background: #FFFFFF; border-bottom: 2px solid {colour}; }}"
        )
        self.banner.setVisible(True)
        self.log(f"{title}：{message}")

    def clear_banner(self) -> None:
        self.banner.setVisible(False)
        self.banner_label.setText("")

    def _warn(self, title: str, message: str) -> None:
        self.show_banner(title, message, level="warning")

    # ---- step ① 数据文件夹 --------------------------------------------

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
            self.step1.set_validation("error", "目录不存在")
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
                found = True  # 无法列出目录（权限）——不要用一次猜测挡住用户
            if found:
                self.step1.set_validation("success", "")
            else:
                suffixes = "  ".join(f".{k.value}" for k in self.profile.kinds)
                self.step1.set_validation(
                    "warning",
                    f"这个目录顶层没有识别到 {suffixes}（子目录会在扫描时递归查找）",
                )

        was_scanned = self.workflow.status(Step.SCAN) is not StepState.NOT_STARTED
        if was_scanned:
            self.workflow.invalidate_from(Step.SOURCE)
            self._inventory = None
            self._preview_sample_id = ""
            self._preview_kind = None
            # 必须真的清空第③步的表，不能只改摘要文字：勾选/焦点若原样留着，
            # checked_sample_ids() 就还非空，导出门禁照样放行，点下去因
            # self._inventory is None 悄悄什么也不做 —— 这正是规范禁止的
            # 静默失败。
            self.step3.clear_results("数据文件夹已更改，请重新扫描")
            self.step4.show_empty("数据已变更，请重新扫描并生成预览")
            self.step5.reset_to_preview()

        if valid_dir and self._output_auto:
            self._auto_fill_output(str(path / "XBench-输出"))

        self._save_session()
        self._refresh_gates()
        self._refresh_badges()

    def _auto_fill_output(self, text: str) -> None:
        self._setting_output_programmatically = True
        try:
            self.step2.set_folder(text)
        finally:
            self._setting_output_programmatically = False

    # ---- step ② 输出文件夹 --------------------------------------------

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
                # 规范 §3.2 的默认值 `<数据文件夹>/XBench-输出` 字面上就"位于数据
                # 文件夹之内"，与同一节的硬规则直接冲突 —— 这里的判断是：硬规则真正
                # 要防的是用户把输出指到数据树里某个既有、会被下次扫描重新当成数据
                # 的位置，而不是 XBench 自己管理、自己创建的默认导出目录本身。
                if inside and resolved_output == data_path.resolve() / "XBench-输出":
                    inside = False
            if inside:
                valid = False
                reason = "输出文件夹不能位于数据文件夹之内"
                suggestion = str(data_path.parent / f"{data_path.name}-输出")
                self.step2.set_validation("error", reason, suggestion)
            else:
                self.step2.set_validation("success", "")

        self.workflow.readiness.output_folder_valid = valid
        self.workflow.readiness.output_folder_reason = reason
        # 目标路径变了，之前那次导出的结果不再代表"现在会写到哪"。
        self._invalidate_if_needed(Step.PARAMS, True)
        self._save_session()
        self._refresh_gates()

    # ---- step ③ 扫描与选样 --------------------------------------------

    def _start_scan(self) -> None:
        root = Path(self.step1.folder_text())
        self.clear_banner()
        self.workflow.set_status(Step.SCAN, StepState.IN_PROGRESS)
        self._refresh_badges()
        self.log(f"开始扫描：{root}")
        self.runner.submit("scan", lambda: scan(root))

    def _plottable_kinds(self) -> frozenset[DataKind]:
        return frozenset(self.profile.kinds) - _UNPLOTTABLE_KINDS

    def _handle_scan_finished(self, inventory: Inventory) -> None:
        filtered = inventory.filtered(self.profile.techniques)
        self._inventory = filtered
        self.step3.show_inventory(filtered, self._plottable_kinds(), UNSUPPORTED_KIND_REASON)

        self.step4.show_empty("尚未生成预览")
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
                "扫描完成，但没有找到可识别的文件", f"认的后缀：{suffixes}", level="warning"
            )
        else:
            scan_state = StepState.WARNING if has_issues else StepState.DONE
            self.workflow.set_status(Step.SCAN, scan_state)

        self.log(f"扫描完成：{filtered.n_files} 个数据文件，{len(filtered.groups)} 个样品")
        for group in filtered.groups_with_issues():
            issues = "、".join(str(issue) for issue in group.issues)
            self.log(f"  ⚠ {group.sample_id}：{issues}")

        self._refresh_gates()
        self._refresh_badges()

    def _on_focus_changed(self) -> None:
        """行选变了：如果之前已经为另一个样品生成过预览，那份预览现在过时了。"""
        current = self.step3.current_sample_id()
        self._invalidate_if_needed(Step.SCAN, current != self._preview_sample_id)
        self._refresh_gates()

    def _on_selection_changed(self) -> None:
        """勾选范围变了：上一次导出不再代表现在会导出什么。"""
        self._invalidate_if_needed(Step.PARAMS, True)
        self._refresh_gates()

    # ---- step ④ 参数与预览 --------------------------------------------

    def _on_params_changed(self) -> None:
        """参数变了：已经生成的预览、以及基于它的导出，都不再代表当前参数。"""
        self._invalidate_if_needed(Step.SCAN, True)
        self._refresh_gates()

    def _start_preview(self) -> None:
        if self._inventory is None:
            return
        sample_id = self.step3.current_sample_id()
        if not sample_id or sample_id not in self._inventory.groups:
            self._warn("请先选择样品", "在第③步表格里点击一行来选择要预览的样品。")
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
        self.log(f"生成预览：{sample_id} / {kind}")

        if kind is DataKind.WAVELET:
            cmap = str(values.get("wt_cmap", "magma"))
            k_range = (float(values.get("wt_k_min", 0.0)), float(values.get("wt_k_max", 12.0)))
            r_range = (float(values.get("wt_r_min", 0.0)), float(values.get("wt_r_max", 4.0)))
            self._preview_chips = [
                f"样品 {sample_id}", "类型 .wavelet",
                f"色标 {cmap}", f"k [{k_range[0]:g}, {k_range[1]:g}]",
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
            f"样品 {sample_id}", f"类型 .{kind.value}",
            f"DPI {style.dpi}", f"色板 {style.name}",
        ]
        self.runner.submit("preview", lambda: preview_for_kind(group, kind, profile=style))

    def _handle_preview_finished(self, result) -> None:
        self.step4.show_result(result, self._preview_chips)
        params_state = StepState.WARNING if result.warnings else StepState.DONE
        self.workflow.set_status(Step.PARAMS, params_state)
        self.log(f"预览完成：{result.curve_count} 条曲线")
        for note in result.notes:
            self.log(f"  · {note}")
        for warning in result.warnings:
            self.log(f"  ⚠ {warning}")
        self._refresh_gates()
        self._refresh_badges()

    # ---- step ⑤ 导出 ---------------------------------------------------

    def _start_export(self) -> None:
        if self._inventory is None:
            return
        checked = sorted(self.step3.checked_sample_ids())
        if not checked:
            return
        products = self.step5.selected_products()
        if "png" not in products:
            self._warn("没有可执行的产物", "本轮只实现了 PNG 导出，请勾选「PNG 图」。")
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
            self._warn("没有可导出的曲线", "所选样品里没有本工具能绘制的数据类型。")
            return

        # 规范 §7.2：覆盖策略只问一次，整批统一 —— 仅有的两处模态框场景之一。
        overwrite_mode = "overwrite"
        existing = [path for _, _, path in planned if path.exists()]
        if existing:
            choice = QMessageBox.question(
                self,
                "文件已存在",
                f"已有 {len(existing)} 个同名文件。是否全部覆盖？（选择「否」将跳过它们）",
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
            # (product, path, status, reason) — 规范 §3.5：结果清单的失败/跳过
            # 行必须写原因，不能只有一个"失败"字样让人猜.
            rows: list[tuple[str, str, str, str]] = []
            manifest_rows: list[ManifestRow] = []
            total = len(planned)
            for index, (sample_id, kind, path) in enumerate(planned, start=1):
                label = f"{sample_id}/{kind}"
                if runner.cancelled or self._export_cancelled:
                    rows.append((label, str(path), "已取消", "导出被取消"))
                    continue
                runner.report_progress(index - 1, total, path.name)
                if path.exists() and overwrite_mode == "skip":
                    rows.append((label, str(path), "跳过", "文件已存在，按所选策略跳过"))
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
                        reason = "；".join(result.warnings) or "没有可绘制的曲线"
                        rows.append((label, str(path), "失败", reason))
                        continue
                    atomic_write(path, lambda tmp, fig=result.figure: fig.savefig(
                        tmp, dpi=dpi, facecolor="white"
                    ))
                except OSError as exc:
                    # 单个候选失败要继续下一个，不能让整批都倒下（规范 §7.7）。
                    rows.append((label, str(path), "失败", f"写入失败：{exc}"))
                    continue
                sources = tuple(f.path for f in group.files_of(kind))
                manifest_rows.append(ManifestRow(path, sources, params))
                rows.append((label, str(path), "成功", ""))
                runner.log(f"已写出 {path.name}")
            runner.report_progress(total, total, "")
            if manifest_rows:
                append_manifest(manifest_path, manifest_rows)
            return rows

        self.log(f"开始导出，共 {len(planned)} 个文件 → {figures_dir}")
        self.runner.submit("export", work)

    def _handle_export_finished(self, rows: list[tuple[str, str, str, str]]) -> None:
        output_dir = str(Path(self.step2.folder_text()) / self.profile.key.upper())
        self.step5.show_results(rows, output_dir=output_dir)
        self.step5.set_running(False)
        succeeded = sum(1 for row in rows if row[2] == "成功")
        skipped = sum(1 for row in rows if row[2] in ("跳过", "已取消"))
        failed = sum(1 for row in rows if row[2] == "失败")
        self.log(f"导出完成：成功 {succeeded} · 跳过 {skipped} · 失败 {failed}")
        export_state = StepState.DONE if failed == 0 else StepState.WARNING
        self.workflow.set_status(Step.EXPORT, export_state)
        self._refresh_badges()
        self._refresh_gates()
        if self._open_after_export and succeeded:
            self._open_output_folder()

    def _cancel_export(self) -> None:
        self._export_cancelled = True
        self.log("导出取消请求已发出，会在下一个文件边界停止")

    def _open_output_folder(self) -> None:
        output_text = self.step2.folder_text()
        if not output_text:
            return
        target = Path(output_text) / self.profile.key.upper()
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ---- gating / badges --------------------------------------------------

    def _invalidate_if_needed(self, from_step: Step, changed: bool) -> None:
        """规范's ``⤼``: flag downstream steps stale when something upstream of
        them changed after they had already produced a real result.

        Deliberately a no-op when nothing downstream has run yet (``NOT_STARTED``)
        or is already flagged (``STALE``) — otherwise every keystroke while
        still filling in 第②步 or 第④步 would flip badges that were never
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
            self.step5.set_target(f"将写入 {target}")
        else:
            self.step5.set_target("请先在第②步选择输出文件夹")

        file_count = 0
        if self._inventory is not None and "png" in self.step5.selected_products():
            exportable_kinds = self._plottable_kinds()
            for sample_id in self.step3.checked_sample_ids():
                group = self._inventory.groups.get(sample_id)
                if group:
                    file_count += len(exportable_kinds & set(group.kinds))
        if file_count:
            self.step5.set_predicted(f"本次将生成 {file_count} 个文件（图 {file_count}）")
        else:
            self.step5.set_predicted("本次不会生成任何文件")

    def _refresh_badges(self) -> None:
        for step in Step:
            symbol = STATE_SYMBOL[self.workflow.status(step)]
            self.rail.item(step.value).setText(f"{symbol}  {STEP_LABELS[step.value]}")

    # ---- job plumbing -------------------------------------------------

    def _on_started(self, name: str) -> None:
        self.status.showMessage(f"正在执行：{name}")

    def _on_finished(self, name: str, result: object) -> None:
        if name == "scan":
            self._handle_scan_finished(result)
        elif name == "preview":
            self._handle_preview_finished(result)
        elif name == "export":
            self._handle_export_finished(result)

    def _on_failed(self, name: str, message: str, trace: str) -> None:
        self.log(f"任务失败（{name}）：{message}")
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
        self.show_banner("操作失败", message, level="error")

    def _set_busy(self, busy: bool) -> None:
        self.step1.set_busy(busy)
        self.step2.set_busy(busy)
        self.step3.set_busy(busy)
        self.step4.set_busy(busy)
        self.step5.set_busy(busy)
        self.status.showMessage("正在处理…" if busy else "就绪")
        self.workflow.readiness.job_running = busy
        self._refresh_gates()

    # ---- session (规范 §8) ----------------------------------------------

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
            self.log("窗口关闭中，正在执行的任务会在下一个检查点停止")
        self.runner.shutdown(wait=False)
        super().closeEvent(event)

    @property
    def is_spent(self) -> bool:
        return self.runner.is_shutdown


class _PathReadout(QLabel):
    """命令条的只读路径显示：省略号 + hover 全路径 + 点击复制（规范 §2）。"""

    def __init__(self, prefix: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._prefix = prefix
        self._full = ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击复制完整路径")
        self.set_path("")

    def set_path(self, text: str) -> None:
        self._full = text
        display = text if text else "—"
        metrics = self.fontMetrics()
        elided = metrics.elidedText(display, Qt.TextElideMode.ElideMiddle, 240)
        self.setText(f"{self._prefix}{elided}")
        if text:
            self.setToolTip(f"{text}\n点击复制完整路径")
        else:
            self.setToolTip("尚未选择")

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if self._full:
            QGuiApplication.clipboard().setText(self._full)
        super().mousePressEvent(event)
