"""② 输出文件夹 — 规范 §3.2.

The output folder auto-prefills from the data folder the moment 第①步 has one,
so it never blocks someone who just wants to look at a figure.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from xbench_app.workflow.profile import WorkbenchProfile

__all__ = ["Step2Output"]


class Step2Output(QWidget):
    """Folder picker + auto-prefill + product tree preview + hard rule."""

    folder_changed = Signal(str)
    suggestion_accepted = Signal(str)

    def __init__(self, profile: WorkbenchProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(_title("② 输出文件夹"))

        row = QHBoxLayout()
        row.setSpacing(8)
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("默认是数据文件夹旁边的 XBench-输出")
        self.folder_edit.textChanged.connect(self.folder_changed)
        row.addWidget(self.folder_edit, 1)
        # 规范 §3.2：第②步的主按钮就是"选择文件夹…"，永远可用。
        self.browse_button = QPushButton("选择文件夹…")
        self.browse_button.setProperty("primary", True)
        self.browse_button.clicked.connect(self._browse)
        row.addWidget(self.browse_button)
        layout.addLayout(row)

        self.validation_label = QLabel("")
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)

        self.suggestion_button = QPushButton("")
        self.suggestion_button.setVisible(False)
        self.suggestion_button.clicked.connect(
            lambda: self.suggestion_accepted.emit(self._suggestion)
        )
        layout.addWidget(self.suggestion_button)
        self._suggestion = ""

        self.open_after_export = QCheckBox("导出后打开该文件夹")
        layout.addWidget(self.open_after_export)

        layout.addWidget(_title("产物目录树预览"))
        preview = QLabel(self._tree_text())
        preview.setObjectName("ActivityLog")
        preview.setStyleSheet(
            "font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 9pt; padding: 8px;"
        )
        layout.addWidget(preview)
        layout.addStretch(1)

    def _tree_text(self) -> str:
        key = self.profile.key.upper()
        return (
            f"<输出文件夹>/\n"
            f"  {key}/\n"
            f"    figures/      <样品>_<数据类型>.png\n"
            f"    origin/       {key}_<日期>.opju\n"
            f"    tables/       <样品>_<数据类型>.csv\n"
            f"    reports/      {key}_report.docx / .pptx / .pdf / .html\n"
            f"    manifest.csv  这一次导出的全部产物、来源文件、参数、SHA-256"
        )

    def _browse(self) -> None:  # pragma: no cover - needs a real dialog
        chosen = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if chosen:
            self.folder_edit.setText(chosen)

    # ---- state ------------------------------------------------------------

    def folder_text(self) -> str:
        return self.folder_edit.text().strip()

    def set_folder(self, text: str, *, silent: bool = False) -> None:
        if silent:
            self.folder_edit.blockSignals(True)
        self.folder_edit.setText(text)
        if silent:
            self.folder_edit.blockSignals(False)

    def set_validation(self, state: str, message: str, suggestion: str = "") -> None:
        self.validation_label.setText(message)
        self.validation_label.setProperty("state", state)
        self.validation_label.style().unpolish(self.validation_label)
        self.validation_label.style().polish(self.validation_label)
        self._suggestion = suggestion
        self.suggestion_button.setVisible(bool(suggestion))
        if suggestion:
            self.suggestion_button.setText(f"改用建议路径：{suggestion}")

    def set_busy(self, busy: bool) -> None:
        self.folder_edit.setEnabled(not busy)


def _title(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label
