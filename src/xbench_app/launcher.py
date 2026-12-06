"""The hub: native PDF and XBench windows plus two existing process tools.

Why the XAS and XRD technique cards launch old programs rather than reimplementing
them: XAFS-Plotter and TOPAS Lab Console already contain the group's mature
analysis workflows.  The PDF card opens XBench's native Qt workbench — the old
Origin 全散射 tool that used to sit beside it as a secondary entry has been
removed, so there is exactly one way to turn PDF data into an .opju.  Separate
processes keep the remaining legacy GUI toolkits isolated from Qt.

The detected launch command is deliberately **not** shown on the cards.  It is
a fixed path on a working machine and unreadable noise on every screen; the
field appears only when detection failed, which is the one case where typing
one is the way forward.

They no longer bring separate *Python* environments, though, which is a
deliberate reversal: each tool's ``.bat`` hunted for an interpreter on the
local machine, so the folder failed on any computer where that Conda env had
never been set up.  The ``.py`` entry points now run on XBench's own 3.12,
created automatically per machine — one environment instead of three.  See
:mod:`xbench_app.external`.

The fourth card opens the one thing none of them can do: read all three
techniques out of a single folder and draw them in one style.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .external import (
    LEGACY_TOOLS,
    Detection,
    detect,
    ensurepip_command,
    install_commands,
    launch,
    optional_install_commands,
)
from .jobs import JobRunner
from .pdf_workbench import PdfWorkbenchWindow
from .technique_window import ALL_TECHNIQUES, TechniqueWindow, WorkbenchSpec
from .theme import LIGHT, stylesheet
from .workflow.profiles.xas import XAS_PROFILE
from .workflow.shell import WorkflowShell

__all__ = ["LauncherWindow", "CARD_TITLES", "LAUNCH_CHECK_MS"]

#: How long a tool gets to reach its window before a still-dead process counts
#: as a failed start.  Long enough for a cold PyQt6 import off a network drive,
#: short enough that the user is still looking at the screen.
LAUNCH_CHECK_MS = 4000

#: Which legacy tool each technique card starts, and what to call it here.
CARD_TITLES: dict[str, tuple[str, str]] = {
    "xafs": ("XAS 工作台", "X 射线吸收谱"),
    "topas": ("XRD / TOPAS 工作台", "衍射与 Rietveld 精修"),
}


class LauncherWindow(QMainWindow):
    """One entry point: three existing tools, plus the XBench preview bench."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("XBench — 同步辐射数据工作台")
        self.resize(1280, 800)
        self.setMinimumSize(1040, 660)
        self.setStyleSheet(stylesheet())

        #: Kept alive here; otherwise Python collects the window on return.
        self._windows: dict[str, TechniqueWindow] = {}
        self._pdf_window: PdfWorkbenchWindow | None = None
        self._xas_workflow_window: WorkflowShell | None = None
        self._detections: dict[str, Detection] = {}
        self._command_edits: dict[str, QLineEdit] = {}

        self._build()

        # Installing a tool's dependencies takes minutes; a frozen window would
        # look like a crash, so it goes through the same worker the workbench
        # uses.
        self.runner = JobRunner(self)
        self.runner.message.connect(self.status.showMessage)
        self.runner.finished.connect(self._on_install_finished)
        self.runner.failed.connect(self._on_install_failed)
        self.runner.busy_changed.connect(self._set_busy)

        self._detect_tools()

    # ---- construction ---------------------------------------------------

    def _build(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(18)

        title = QLabel("XBench")
        title.setStyleSheet("font-size: 22pt; font-weight: 600;")
        outer.addWidget(title)

        subtitle = QLabel(
            "XAS 与 XRD 保持原程序独立启动；PDF 使用 XBench 原生工作台"
            "（旧版 Origin 全散射入口已移除）。所有入口共享 XBench 自带的 Python，"
            "换电脑不用再配多套环境。"
        )
        subtitle.setObjectName("Hint")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)

        cards = QGridLayout()
        cards.setSpacing(14)
        for index, tool in enumerate(LEGACY_TOOLS):
            cards.addWidget(self._tool_card(tool.key), 0, index)
        cards.addWidget(self._pdf_card(), 0, len(LEGACY_TOOLS))
        cards.addWidget(self._xas_workflow_card(), 0, len(LEGACY_TOOLS) + 1)
        outer.addLayout(cards)

        outer.addWidget(self._xbench_card(ALL_TECHNIQUES), 1)

        self.detail_label = QLabel("")
        self.detail_label.setObjectName("Detail")
        self.detail_label.setWordWrap(True)
        self.detail_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.detail_label.setVisible(False)
        outer.addWidget(self.detail_label)

        self.status = self.statusBar()
        self.status.showMessage("就绪")
        self.setCentralWidget(central)

    def _tool_card(self, key: str) -> QFrame:
        tool = next(t for t in LEGACY_TOOLS if t.key == key)
        card_title, card_subtitle = CARD_TITLES[key]

        card = QFrame()
        card.setObjectName("Panel")
        card.setMinimumHeight(230)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(6)

        name = QLabel(card_title)
        name.setStyleSheet("font-size: 13pt; font-weight: 600;")
        layout.addWidget(name)

        sub = QLabel(card_subtitle)
        sub.setStyleSheet(f"color: {LIGHT.text_secondary};")
        layout.addWidget(sub)

        program = QLabel(f"启动：{tool.name}")
        program.setObjectName("Hint")
        program.setWordWrap(True)
        layout.addWidget(program)

        detail = QLabel(tool.description)
        detail.setObjectName("Hint")
        detail.setWordWrap(True)
        detail.setStyleSheet("font-size: 9pt;")
        layout.addWidget(detail, 1)

        status = QLabel("检测中…")
        status.setObjectName(f"status_{key}")
        status.setWordWrap(True)
        layout.addWidget(status)

        # The launch path stays off the card.  When detection works it is
        # noise on every screen; the field appears only when detection failed
        # and a hand-typed command is the only way forward.
        edit = QLineEdit()
        edit.setPlaceholderText("启动命令（自动探测失败时可手填）")
        edit.textChanged.connect(lambda text, k=key: self._command_changed(k, text))
        edit.setVisible(False)
        layout.addWidget(edit)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        install = QPushButton("安装依赖")
        install.setObjectName(f"install_{key}")
        install.setVisible(False)
        install.clicked.connect(lambda _=False, k=key: self.install_dependencies(k))
        actions.addWidget(install)
        button = QPushButton("启动")
        button.setObjectName(f"launch_{key}")
        button.setProperty("primary", True)
        button.setEnabled(False)
        button.clicked.connect(lambda _=False, k=key: self.launch_tool(k))
        actions.addWidget(button, 1)
        layout.addLayout(actions)

        self._command_edits[key] = edit
        setattr(self, f"_status_{key}", status)
        setattr(self, f"_button_{key}", button)
        setattr(self, f"_install_{key}", install)
        return card

    def _pdf_card(self) -> QFrame:
        """The native PDF workbench — the legacy Origin tool is gone.

        It used to sit here as a secondary "旧版可选入口".  Everything it did
        (the seven total-scattering file types, the Origin export, the report
        formats) is in the native workbench now, and keeping a second entry
        that writes .opju files a different way only invited the two to drift.
        """
        card = QFrame()
        card.setObjectName("Panel")
        card.setMinimumHeight(230)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(6)

        name = QLabel("PDF / G(r) 工作台")
        name.setStyleSheet("font-size: 13pt; font-weight: 600;")
        layout.addWidget(name)

        subtitle = QLabel("原生双图区 · 叠加/堆叠 · 四格式报告")
        subtitle.setStyleSheet(f"color: {LIGHT.text_secondary};")
        layout.addWidget(subtitle)

        detail = QLabel(
            "七类全散射文件的读取、绘图、Origin 导出与报告都在这里；"
            "Origin 导出按「样品 × 数据类型」逐张出图。"
        )
        detail.setObjectName("Hint")
        detail.setWordWrap(True)
        detail.setStyleSheet("font-size: 9pt;")
        layout.addWidget(detail, 1)

        primary = QPushButton("打开 PDF 工作台")
        primary.setObjectName("open_pdf_workbench_button")
        primary.setAccessibleName("打开原生 PDF 工作台")
        primary.setProperty("primary", True)
        primary.clicked.connect(self.open_pdf_workbench)
        layout.addWidget(primary)
        return card

    def _xas_workflow_card(self) -> QFrame:
        """规范 v1.0 的第一个原生五步工作台 —— 并列于旧的「XAS 工作台」卡片。

        旧卡片仍然启动 XAFS-Plotter（真正的 EXAFS 拟合/小波变换在那里）；这张
        新卡片打开的原生窗口目前只做"浏览已处理数据 → 统一样式出图 → 导出
        PNG"，不重复实现拟合，所以标题特意不叫"XAS 工作台"，避免和旧卡片撞名。
        """
        card = QFrame()
        card.setObjectName("Panel")
        card.setMinimumHeight(230)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(6)

        name = QLabel("XAS 数据工作台")
        name.setStyleSheet("font-size: 13pt; font-weight: 600;")
        layout.addWidget(name)

        subtitle = QLabel("五步流程 · 出图 · 导出（规范 v1.0）")
        subtitle.setStyleSheet(f"color: {LIGHT.text_secondary};")
        layout.addWidget(subtitle)

        detail = QLabel(
            "浏览已处理的 .nor / .nder / .chik3 / .chir_mag / .chir_re / .lcf，"
            "按统一样式出图并导出 PNG。真正的 EXAFS 拟合与小波变换请用左边的"
            "「XAS 工作台」（XAFS-Plotter）。"
        )
        detail.setObjectName("Hint")
        detail.setWordWrap(True)
        detail.setStyleSheet("font-size: 9pt;")
        layout.addWidget(detail, 1)

        primary = QPushButton("打开 XAS 数据工作台")
        primary.setObjectName("open_xas_workflow_button")
        primary.setProperty("primary", True)
        primary.clicked.connect(self.open_xas_workflow)
        layout.addWidget(primary)
        return card

    def _xbench_card(self, spec: WorkbenchSpec) -> QFrame:
        card = QFrame()
        card.setObjectName("Panel")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        header = QHBoxLayout()
        name = QLabel(spec.title)
        name.setStyleSheet("font-size: 13pt; font-weight: 600;")
        header.addWidget(name)
        header.addStretch(1)
        button = QPushButton("打开")
        button.setObjectName(f"open_{spec.key}")
        button.clicked.connect(lambda _=False, s=spec: self.open_workbench(s))
        header.addWidget(button)
        layout.addLayout(header)

        sub = QLabel(spec.subtitle)
        sub.setStyleSheet(f"color: {LIGHT.text_secondary};")
        layout.addWidget(sub)

        body = QLabel(
            "上面三个工具各自只认自己的数据。这个工作台一次扫描就认全三种技术，"
            "并用同一套调色板、线宽和参考线规则出图 —— 这是三个旧工具都做不到的部分。"
            "不需要 OriginPro。"
        )
        body.setObjectName("Hint")
        body.setWordWrap(True)
        layout.addWidget(body)
        layout.addStretch(1)
        return card

    # ---- messages -------------------------------------------------------

    def show_detail(self, headline: str, body: str) -> None:
        """Put a failure on screen where it can be read and copied."""
        text = headline if not body else f"{headline}\n{body}"
        self.detail_label.setText(text)
        self.detail_label.setVisible(True)

    def clear_detail(self) -> None:
        self.detail_label.clear()
        self.detail_label.setVisible(False)

    # ---- detection ------------------------------------------------------

    def _detect_tools(self) -> None:
        for tool in LEGACY_TOOLS:
            self._refresh_tool(tool.key)

    def _refresh_tool(self, key: str) -> None:
        tool = next(t for t in LEGACY_TOOLS if t.key == key)
        self._apply_detection(key, detect(tool))

    def _apply_detection(self, key: str, found: Detection) -> None:
        """Put one detection on screen.

        Separate from :meth:`_refresh_tool` because searching the disk and
        deciding what the card should say are two different questions, and
        only the second one can be checked without the real folders present.
        """
        self._detections[key] = found

        status: QLabel = getattr(self, f"_status_{key}")
        install: QPushButton = getattr(self, f"_install_{key}")
        edit = self._command_edits[key]

        if not found.found:
            status.setText("未找到，请手填启动命令")
            state = "warning"
            install.setVisible(False)
        elif found.missing:
            # Found, but this machine's environment lacks what it imports.
            status.setText("缺少依赖：" + "、".join(found.missing))
            state = "warning"
            install.setVisible(True)
        elif found.uses_uv_script:
            # uv builds the environment from the script's own PEP 723 header,
            # so this venv's contents are not the relevant question and there
            # is nothing for 安装依赖 to do.
            status.setText("可用 · " + found.environment_note)
            state = "success"
            install.setVisible(False)
        elif found.missing_optional:
            # Startable, but part of what it does will fail.  Since v0.6.0 the
            # tool runs on XBench's interpreter, so an originpro that lives in
            # its old environment is not on its path any more — and the tool
            # only finds out when it tries to drive Origin.
            status.setText(found.optional_note)
            state = "warning"
            install.setVisible(True)
        else:
            status.setText("可用")
            state = "success"
            install.setVisible(False)

        # Only a tool we could not find needs a command typed at it, so that
        # is the only case where the field — and the path in it — is shown.
        edit.setVisible(not found.found)
        self._refresh_launch_enabled(key)

        status.setProperty("state", state)
        status.setToolTip(found.blocking_note or found.environment_note)
        edit.setToolTip(found.note if not found.found else "")
        status.style().unpolish(status)
        status.style().polish(status)

    def install_dependencies(self, key: str) -> bool:
        """Install this tool's packages into XBench's own environment.

        One environment per machine, created automatically, instead of three
        per-machine setups that break the moment the folder is synced to a
        different computer.

        The environment is built by ``uv venv``, which creates a venv with **no
        pip inside it** — so the obvious ``python -m pip install`` fails on the
        first line with ``No module named pip``.  Candidates are therefore
        tried in order (uv, then pip, then pip after ``ensurepip``), and the
        full transcript is written to a log file whose path is shown, because
        「依赖安装失败」 on its own is not something anyone can act on.
        """
        tool = next(t for t in LEGACY_TOOLS if t.key == key)
        required = install_commands(tool)
        if not required:
            return False
        optional = optional_install_commands(tool)

        name = CARD_TITLES.get(key, (tool.name, ""))[0]
        self.status.showMessage(f"正在为 {name} 安装依赖，这可能需要几分钟…")
        log_path = self._install_log_path(key)
        runner = self.runner

        def attempt(commands: list[list[str]], lines: list[str]) -> str | None:
            """Run candidates until one succeeds.  Returns the last error."""
            import subprocess

            last = "没有可用的安装命令"
            for command in commands:
                shown = subprocess.list2cmdline(command)
                lines.append(f"$ {shown}")
                runner.log(f"运行：{shown}")
                try:
                    result = subprocess.run(
                        command, capture_output=True, text=True, timeout=1800
                    )
                except subprocess.TimeoutExpired:
                    last = "安装超过 30 分钟仍未结束，已放弃（通常是网络到不了 PyPI）"
                    lines.append(last)
                    continue
                except OSError as exc:
                    last = str(exc)
                    lines.append(last)
                    continue
                lines.append(result.stdout or "")
                lines.append(result.stderr or "")
                if result.returncode == 0:
                    return None
                last = (result.stderr or result.stdout or "").strip().splitlines()
                last = last[-1] if last else f"返回码 {result.returncode}"
                if "No module named pip" in (result.stderr or ""):
                    # A uv-built venv has no pip.  Bootstrap it and retry *this*
                    # command — the previous version bootstrapped and then fell
                    # off the end of the loop, so the work was done and the
                    # install never actually retried.
                    boot = ensurepip_command()
                    lines.append(f"$ {subprocess.list2cmdline(boot)}")
                    boot_result = subprocess.run(
                        boot, capture_output=True, text=True, timeout=600
                    )
                    lines.append(boot_result.stdout or "")
                    lines.append(boot_result.stderr or "")
                    if boot_result.returncode != 0:
                        continue
                    lines.append(f"$ {shown}  (ensurepip 之后重试)")
                    retry = subprocess.run(
                        command, capture_output=True, text=True, timeout=1800
                    )
                    lines.append(retry.stdout or "")
                    lines.append(retry.stderr or "")
                    if retry.returncode == 0:
                        return None
                    tail = (retry.stderr or retry.stdout or "").strip().splitlines()
                    last = tail[-1] if tail else f"返回码 {retry.returncode}"
            return last

        def work() -> str:
            lines: list[str] = [f"XBench 依赖安装 — {name}", f"解释器：{sys.executable}", ""]
            error = attempt(required, lines)
            optional_error = None
            if error is None and optional:
                runner.log("必需依赖已装好，继续尝试可选组件（originpro 等）")
                optional_error = attempt(optional, lines)
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")
            except OSError:
                pass
            if error is not None:
                raise RuntimeError(f"{error}\n完整记录：{log_path}")
            if optional_error is not None:
                runner.log(f"可选组件未装上（不影响启动）：{optional_error}")
            runner.log(f"安装记录：{log_path}")
            return key

        self.runner.submit(f"install:{key}", work)
        return True

    def _install_log_path(self, key: str) -> Path:
        """Where an install transcript goes: beside XBench, not in a temp dir."""
        return Path(__file__).resolve().parents[2] / "_logs" / f"install_{key}.log"

    def _on_install_finished(self, name: str, result: object) -> None:
        if not name.startswith("install:"):
            return
        key = str(result)
        self._refresh_tool(key)
        found = self._detections.get(key)
        title = CARD_TITLES.get(key, (key, ""))[0]
        if found and found.ready:
            self.clear_detail()
            note = found.optional_note
            self.status.showMessage(
                f"{title} 依赖安装完成，可以启动了" + (f"（{note}）" if note else "")
            )
        else:
            still = "、".join(found.missing) if found else ""
            self.show_detail(f"「{title}」安装结束，但仍缺少：{still}", "")
            self.status.showMessage("安装结束，但仍有缺失，详情见下方")

    def _on_install_failed(self, name: str, message: str, trace: str) -> None:
        if not name.startswith("install:"):
            return
        key = name.split(":", 1)[1]
        status: QLabel = getattr(self, f"_status_{key}", None)
        if status is not None:
            status.setText("依赖安装失败")
            status.setToolTip(message)
            status.setProperty("state", "error")
            status.style().unpolish(status)
            status.style().polish(status)
        # A tooltip is not a place to report a failure: the reason has to be on
        # screen, or all the user can see is that the button did not work.
        self.show_detail(f"「{CARD_TITLES.get(key, (key, ''))[0]}」依赖安装失败", message)
        self.status.showMessage("依赖安装失败，详情见下方")

    def _set_busy(self, busy: bool) -> None:
        for tool in LEGACY_TOOLS:
            getattr(self, f"_install_{tool.key}").setEnabled(not busy)
            if busy:
                getattr(self, f"_button_{tool.key}").setEnabled(False)
            else:
                self._refresh_launch_enabled(tool.key)

    def _refresh_launch_enabled(self, key: str) -> None:
        """The single rule for whether 启动 is available.

        Two ways to be startable, and the command field is no longer one of
        the *required* ones: a successful detection is enough on its own, now
        that the detected command is not displayed.  A hand-typed command
        still overrides everything, dependency check included — otherwise one
        unrelated install on another card would leave the button dead with
        nothing on screen saying why.
        """
        edit = self._command_edits[key]
        text = edit.text().strip()
        found = self._detections.get(key)
        detected = found.display_command if found and found.found else ""
        edited = bool(text) and text != detected
        button: QPushButton = getattr(self, f"_button_{key}")
        ready = bool(found and found.ready)
        typed_ok = edited or (not found.missing if found else True)
        button.setEnabled(typed_ok if text else ready)
        if edited or ready:
            button.setToolTip("")
        elif found and found.found and found.missing:
            button.setToolTip("缺少依赖：" + "、".join(found.missing) + "，请先点“安装依赖”")
        else:
            button.setToolTip("没有找到该程序，请在卡片上填写启动命令")

    def _command_changed(self, key: str, text: str) -> None:
        """A hand-typed command overrides detection, dependency check included.

        If the user points at a ``.bat`` or another interpreter, our venv's
        contents stop being the relevant question, so the block is lifted.
        """
        self._refresh_launch_enabled(key)

    # ---- actions --------------------------------------------------------

    def open_pdf_workbench(self) -> PdfWorkbenchWindow:
        """Open, raise, or recreate the native PDF workbench."""
        window = self._pdf_window
        if window is not None and window.is_spent:
            window.deleteLater()
            window = None
        if window is None:
            window = PdfWorkbenchWindow()
            window.destroyed.connect(self._forget_pdf_window)
            self._pdf_window = window
        window.show()
        window.raise_()
        window.activateWindow()
        self.status.showMessage("已打开 PDF / G(r) 工作台")
        return window

    def _forget_pdf_window(self) -> None:
        self._pdf_window = None

    def open_xas_workflow(self) -> WorkflowShell:
        """Open, raise, or recreate the native five-step XAS workbench."""
        window = self._xas_workflow_window
        if window is not None and window.is_spent:
            window.deleteLater()
            window = None
        if window is None:
            window = WorkflowShell(XAS_PROFILE)
            window.destroyed.connect(self._forget_xas_workflow_window)
            self._xas_workflow_window = window
        window.show()
        window.raise_()
        window.activateWindow()
        self.status.showMessage("已打开 XAS 数据工作台")
        return window

    def _forget_xas_workflow_window(self) -> None:
        self._xas_workflow_window = None

    def open_workbench(self, spec: WorkbenchSpec) -> TechniqueWindow:
        """Open the XBench workbench, or raise it if it is already open."""
        window = self._windows.get(spec.key)
        if window is not None and window.is_spent:
            # Closing a workbench shuts its JobRunner down for good.  Re-showing
            # that instance gave a window where every button looked live and
            # every click raised "JobRunner 已关闭" into a Qt slot, where
            # nothing displays it.
            self._windows.pop(spec.key, None)
            window.deleteLater()
            window = None
        if window is None:
            window = TechniqueWindow(spec)
            window.destroyed.connect(lambda _=None, k=spec.key: self._windows.pop(k, None))
            self._windows[spec.key] = window
        window.show()
        window.raise_()
        window.activateWindow()
        self.status.showMessage(f"已打开 {spec.title}")
        return window

    def launch_tool(self, key: str) -> bool:
        """Start a legacy tool.

        The detected command is launched from the stored **list**, never
        re-parsed from the text field: splitting a displayed Windows path back
        into arguments mangles its backslashes, which is what produced
        ``Windows 找不到 '\\' 文件``.  Only a command the user actually typed
        is passed on as a string, and then the shell does the quoting.

        The field is empty on a machine where detection worked, since the path
        is no longer shown there — so an empty field means "use what was
        detected", and only an empty field *and* no detection is a refusal.
        """
        found = self._detections.get(key)
        text = self._command_edits[key].text().strip()
        detected = found.display_command if found and found.found else ""
        command: list[str] | str
        if text and text != detected:
            command = text
        elif found and found.found:
            command = found.command
        else:
            return False

        cwd = found.path.parent if found and found.path else None
        log_path = self._launch_log_path(key)
        # A .bat keeps its own console — its diagnostics are the point of it.
        # Anything we start ourselves writes to a log instead, so a tool that
        # dies on import has somewhere to say why, rather than flashing a
        # console that closes with the traceback still in it.
        capture = not (
            isinstance(command, list)
            and command[0].lower().endswith((".bat", ".cmd"))
        )
        try:
            process = launch(command, cwd=cwd, log_path=log_path if capture else None)
        except OSError as exc:
            status: QLabel = getattr(self, f"_status_{key}")
            status.setText("启动失败")
            status.setToolTip(str(exc))
            status.setProperty("state", "error")
            status.style().unpolish(status)
            status.style().polish(status)
            self.status.showMessage(f"启动失败：{exc}")
            return False

        name = CARD_TITLES.get(key, (key, ""))[0]
        self.clear_detail()
        self.status.showMessage(f"已启动 {name}（独立窗口，关闭 XBench 不影响它）")
        if capture:
            # Give it a few seconds to get past its imports.  A GUI tool still
            # alive by then has a window; one that has already exited failed,
            # and the log says how.
            QTimer.singleShot(
                LAUNCH_CHECK_MS, lambda: self._check_launch(key, name, process, log_path)
            )
        return True

    def _launch_log_path(self, key: str) -> Path:
        """Where a launched tool's output goes, so a failure can be read."""
        return Path(__file__).resolve().parents[2] / "_logs" / f"launch_{key}.log"

    def _check_launch(
        self, key: str, name: str, process: object, log_path: Path
    ) -> bool:
        """Report a tool that exited instead of showing a window.

        Returns True when it had already died — the caller in the tests uses
        that; the timer ignores it.
        """
        code = process.poll()  # type: ignore[attr-defined]
        if code is None:
            return False
        try:
            output = log_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            output = ""
        tail = "\n".join(output.splitlines()[-14:]) if output else "（没有任何输出）"
        status: QLabel | None = getattr(self, f"_status_{key}", None)
        if status is not None:
            status.setText("启动后立即退出")
            status.setProperty("state", "error")
            status.style().unpolish(status)
            status.style().polish(status)
        self.show_detail(
            f"「{name}」启动后立即退出（退出码 {code}）。完整输出：{log_path}", tail
        )
        self.status.showMessage("工具启动失败，详情见下方")
        return True

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        """Closing the hub closes the XBench workbench, never a launched tool."""
        for window in list(self._windows.values()):
            window.close()
        if self._pdf_window is not None:
            self._pdf_window.close()
        if self._xas_workflow_window is not None:
            self._xas_workflow_window.close()
        self.runner.shutdown(wait=False)
        super().closeEvent(event)
