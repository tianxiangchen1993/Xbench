"""Step 3 — export.  PNG always; Origin when this machine has it.

Origin is checked lazily and reported honestly: a machine without it still
gets every PNG, which is the fallback the TOPAS tool already relied on.  The
pane never pretends Origin is available when it is not.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# Re-exported for backward compatibility — moved to xbench_origin so a
# Qt-free consumer (WorkbenchProfile, 规范 §10) can read this one fact
# without dragging PySide6 in as a side effect of the import.
from xbench_origin.export_status import ORIGIN_EXPORT_PENDING_REASON, ORIGIN_EXPORT_READY

__all__ = ["ExportPane", "ORIGIN_EXPORT_READY", "ORIGIN_EXPORT_PENDING_REASON"]


class ExportPane(QWidget):
    """Batch PNG export, and the Origin project export behind an honest check."""

    png_export_requested = Signal(Path, bool)      # (directory, all_samples)
    origin_check_requested = Signal()
    origin_export_requested = Signal(Path, bool)   # (opju path, verify)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._origin_ready = False
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(self._png_group())
        layout.addWidget(self._origin_group())

        layout.addWidget(_bold("导出记录"))
        self.log_list = QListWidget()
        layout.addWidget(self.log_list, 1)

    def _png_group(self) -> QGroupBox:
        box = QGroupBox("PNG 批量导出（不需要 OriginPro）")
        outer = QVBoxLayout(box)

        row = QHBoxLayout()
        row.addWidget(QLabel("输出目录"))
        self.png_dir_edit = QLineEdit()
        self.png_dir_edit.setPlaceholderText("每个样品的每种数据类型各输出一张 PNG")
        row.addWidget(self.png_dir_edit, 1)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse_png_dir)
        row.addWidget(browse)
        outer.addLayout(row)

        options = QHBoxLayout()
        self.png_hint = QLabel("请先选择输出目录")
        self.png_hint.setObjectName("Hint")
        outer.addWidget(self.png_hint)
        self.all_samples = QCheckBox("导出全部样品（不勾选则只导出当前选中的样品）")
        self.all_samples.setChecked(True)
        options.addWidget(self.all_samples)
        options.addStretch(1)
        self.png_button = QPushButton("导出 PNG")
        self.png_button.setProperty("primary", True)
        self.png_button.clicked.connect(self._emit_png)
        options.addWidget(self.png_button)
        outer.addLayout(options)
        self.png_dir_edit.textChanged.connect(lambda _: self._refresh_png_enabled())
        self._refresh_png_enabled()
        return box

    def _origin_group(self) -> QGroupBox:
        box = QGroupBox("OriginPro 工程导出（需要 Windows + OriginPro）")
        outer = QVBoxLayout(box)

        self.origin_status = QLabel("尚未检测 OriginPro。详细说明会写入下方的活动记录。")
        self.origin_status.setWordWrap(True)
        self.origin_status.setMinimumHeight(40)
        self.origin_status.setProperty("state", "neutral")
        outer.addWidget(self.origin_status)

        row = QHBoxLayout()
        self.check_button = QPushButton("检测 OriginPro")
        self.check_button.clicked.connect(self.origin_check_requested)
        row.addWidget(self.check_button)
        row.addStretch(1)
        outer.addLayout(row)

        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("输出工程"))
        self.opju_edit = QLineEdit()
        self.opju_edit.setPlaceholderText("目标已存在时会自动编号，绝不覆盖")
        path_row.addWidget(self.opju_edit, 1)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse_opju)
        path_row.addWidget(browse)
        outer.addLayout(path_row)

        self.origin_hint = QLabel("")
        self.origin_hint.setObjectName("Hint")
        self.origin_hint.setWordWrap(True)
        outer.addWidget(self.origin_hint)

        options = QHBoxLayout()
        self.verify_check = QCheckBox("保存后重开工程并逐像素校验")
        self.verify_check.setChecked(True)
        options.addWidget(self.verify_check)
        options.addStretch(1)
        self.origin_button = QPushButton("导出 Origin 工程")
        self.origin_button.setEnabled(False)
        self.origin_button.clicked.connect(self._emit_origin)
        options.addWidget(self.origin_button)
        outer.addLayout(options)
        self.opju_edit.textChanged.connect(lambda _: self._refresh_origin_enabled())
        self._refresh_origin_enabled()
        return box

    # ---- behaviour ------------------------------------------------------

    def _browse_png_dir(self) -> None:  # pragma: no cover - needs a real dialog
        chosen = QFileDialog.getExistingDirectory(self, "选择 PNG 输出目录")
        if chosen:
            self.png_dir_edit.setText(chosen)

    def _browse_opju(self) -> None:  # pragma: no cover - needs a real dialog
        chosen, _ = QFileDialog.getSaveFileName(
            self, "保存 Origin 工程", "", "Origin 工程 (*.opju)"
        )
        if chosen:
            self.opju_edit.setText(chosen)

    def _refresh_png_enabled(self) -> None:
        """Enable 导出 PNG only with a directory, and say so when there is none.

        The button used to be enabled always and return silently on an empty
        path — a primary action that does nothing and says nothing is
        indistinguishable from a frozen window.
        """
        ready = bool(self.png_dir_edit.text().strip())
        self.png_button.setEnabled(ready)
        self.png_hint.setText("" if ready else "请先选择输出目录")
        self.png_button.setToolTip("" if ready else "请先选择 PNG 输出目录")

    def _emit_png(self) -> None:
        directory = self.png_dir_edit.text().strip()
        if not directory:
            return
        self.png_export_requested.emit(Path(directory), self.all_samples.isChecked())

    def _emit_origin(self) -> None:
        target = self.opju_edit.text().strip()
        if not target or not self._origin_ready:
            return
        self.origin_export_requested.emit(Path(target), self.verify_check.isChecked())

    def set_origin_available(self, available: bool, summary: str) -> None:
        """Report the Origin check result without dressing it up.

        ``summary`` is one line.  The full "check these three things" guidance
        goes to the activity log, where it has room — a label that silently
        clips its own advice is worse than no advice.
        """
        self._origin_ready = available
        self.origin_status.setText(summary)
        self.origin_status.setProperty("state", "success" if available else "warning")
        self.origin_status.style().unpolish(self.origin_status)
        self.origin_status.style().polish(self.origin_status)
        self._refresh_origin_enabled()

    def _refresh_origin_enabled(self) -> None:
        """Enable the Origin export only when it could actually run."""
        ready = self._origin_ready and ORIGIN_EXPORT_READY and bool(
            self.opju_edit.text().strip()
        )
        self.origin_button.setEnabled(ready)
        if not ORIGIN_EXPORT_READY:
            reason = ORIGIN_EXPORT_PENDING_REASON
        elif not self._origin_ready:
            reason = "本机未检测到 OriginPro"
        elif not self.opju_edit.text().strip():
            reason = "请先选择输出工程路径"
        else:
            reason = ""
        self.origin_button.setToolTip(reason)
        self.origin_hint.setText(reason)

    def add_record(self, text: str) -> None:
        self.log_list.addItem(text)
        self.log_list.scrollToBottom()

    def set_busy(self, busy: bool) -> None:
        for widget in (self.check_button, self.all_samples):
            widget.setEnabled(not busy)
        if busy:
            self.png_button.setEnabled(False)
            self.origin_button.setEnabled(False)
        else:
            self._refresh_png_enabled()
            self._refresh_origin_enabled()


def _bold(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label
