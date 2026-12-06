"""③ 扫描与选样 — 规范 §3.3.

Selection is deliberately two-track, carried over from the TOPAS discovery
layer this platform is unifying: clicking a row (or its 样品 name) chooses the
*focus* sample for 第④步's preview; the checkbox column chooses the *scope*
第⑤步 exports.  A row that cannot be batched (its kind is not one this
pipeline can plot) keeps its checkbox disabled but is never hidden — the user
has to be able to see why it was left out.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from xbench_app.workflow.profile import ColumnSpec, WorkbenchProfile
from xbench_core.discovery import FoundFile, Inventory, IssueCode

__all__ = ["Step3Scan"]

#: Full words, matching scan_pane.py's ISSUE_TEXT so the same problem reads the
#: same way whether the user is looking at the old window or this one.
ISSUE_TEXT: dict[IssueCode, str] = {
    IssueCode.MISSING_QMAX: "缺少 Q_max",
    IssueCode.NO_DATASETS: "没有数据文件",
    IssueCode.DUPLICATE_NAME: "存在同名文件",
    IssueCode.MIXED_TECHNIQUES: "包含多种技术",
    IssueCode.FGR_WITHOUT_OBSERVED: "有拟合结果但缺少对应的实测数据",
}


@dataclass(slots=True)
class _Row:
    sample_id: str
    found: FoundFile
    checkable: bool
    checked: bool
    status: str
    reason: str


class _DiscoveryModel(QAbstractTableModel):
    checked_changed = Signal()

    def __init__(self, columns: tuple[ColumnSpec, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.columns = columns
        self.rows: list[_Row] = []

    def load(
        self,
        inventory: Inventory,
        plottable: set,
        unsupported_reason: str,
    ) -> None:
        self.beginResetModel()
        self.rows = []
        for sample_id in inventory.sample_ids:
            group = inventory.groups[sample_id]
            group_reason = "、".join(ISSUE_TEXT.get(i, str(i)) for i in group.issues)
            for found in group.files:
                checkable = found.kind in plottable
                reasons = [text for text in (group_reason,) if text]
                if not checkable:
                    reasons.append(unsupported_reason)
                self.rows.append(
                    _Row(
                        sample_id=sample_id,
                        found=found,
                        checkable=checkable,
                        checked=checkable,  # 规范:「推荐项默认勾选」— 可批量的行默认勾选
                        status="就绪" if checkable else "不支持",
                        reason="；".join(reasons),
                    )
                )
        self.endResetModel()

    # ---- Qt model contract -------------------------------------------------

    def rowCount(self, parent: QModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section].label
        return None

    def flags(self, index: QModelIndex):  # noqa: N802
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if self.columns[index.column()].key == "checked":
            row = self.rows[index.row()]
            if row.checkable:
                base |= Qt.ItemFlag.ItemIsUserCheckable
            return base
        return base

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        key = self.columns[index.column()].key
        if role == Qt.ItemDataRole.CheckStateRole and key == "checked":
            return Qt.CheckState.Checked if row.checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text_for(row, key)
        if role == Qt.ItemDataRole.ToolTipRole:
            if row.reason:
                return f"问题：{row.reason}\n{row.found.path}"
            return str(row.found.path)
        return None

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole):  # noqa: N802
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.CheckStateRole and row.checkable:
            row.checked = value == Qt.CheckState.Checked.value
            self.dataChanged.emit(index, index, [role])
            self.checked_changed.emit()
            return True
        return False

    def _text_for(self, row: _Row, key: str) -> str:
        found = row.found
        if key == "checked":
            return ""
        if key == "sample":
            return row.sample_id
        if key == "kind":
            return f".{found.kind.value}"
        if key == "variant":
            return ""  # not yet extracted for XAS — honestly blank, not faked
        if key == "size":
            return _human_size(found.size_bytes)
        if key == "status":
            return row.status
        if key == "issue":
            return row.reason
        if key == "path":
            return str(found.path)
        return ""

    def checked_sample_ids(self) -> set[str]:
        return {row.sample_id for row in self.rows if row.checked}

    def checked_count(self) -> int:
        return sum(1 for row in self.rows if row.checked)


def _human_size(size_bytes: int) -> str:
    value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


class Step3Scan(QWidget):
    """扫描按钮 + 摘要 + 发现表 + 检查器。"""

    scan_requested = Signal()
    focus_changed = Signal()
    selection_changed = Signal()

    def __init__(self, profile: WorkbenchProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self._scanned_once = False
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.addWidget(_title("③ 扫描与选样"))
        header.addStretch(1)
        self.scan_button = QPushButton("扫描")
        self.scan_button.setProperty("primary", True)
        self.scan_button.clicked.connect(self.scan_requested)
        header.addWidget(self.scan_button)
        layout.addLayout(header)

        self.summary_label = QLabel("尚未扫描")
        self.summary_label.setObjectName("Hint")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        toolbar = QHBoxLayout()
        select_all = QPushButton("全选")
        select_all.clicked.connect(lambda: self._set_all_checked(True))
        toolbar.addWidget(select_all)
        clear = QPushButton("清空")
        clear.clicked.connect(lambda: self._set_all_checked(False))
        toolbar.addWidget(clear)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.model = _DiscoveryModel(self.profile.columns)
        self.model.checked_changed.connect(self.selection_changed)
        self.table = QTableView()
        self.table.setObjectName("DiscoveryTable")
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        splitter.addWidget(self.table)

        inspector = QWidget()
        inspector_layout = QVBoxLayout(inspector)
        inspector_layout.setContentsMargins(0, 0, 0, 0)
        inspector_layout.addWidget(_title("检查器"))
        self.inspector = QPlainTextEdit()
        self.inspector.setReadOnly(True)
        self.inspector.setPlainText("点击一行查看细节")
        inspector_layout.addWidget(self.inspector, 1)
        inspector.setMinimumWidth(300)
        inspector.setMaximumWidth(420)
        splitter.addWidget(inspector)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        self.table.selectionModel().currentRowChanged.connect(self._on_row_changed)

    # ---- state --------------------------------------------------------

    def show_inventory(
        self, inventory: Inventory, plottable: set, unsupported_reason: str
    ) -> None:
        self._scanned_once = True
        self.scan_button.setText("重新扫描")
        self.model.load(inventory, plottable, unsupported_reason)
        self.table.resizeColumnsToContents()
        parts = [
            f"{inventory.n_files} 个候选",
            f"{len(inventory.groups)} 个样品",
        ]
        with_issues = len(inventory.groups_with_issues())
        if with_issues:
            parts.append(f"{with_issues} 个有问题")
        if inventory.unrecognised:
            parts.append(f"{len(inventory.unrecognised)} 个未识别文件")
        if not inventory.groups:
            suffixes = "  ".join(f".{k.value}" for k in self.profile.kinds)
            self.summary_label.setText(f"扫描完成：没有找到可识别的文件（认的后缀：{suffixes}）")
        else:
            self.summary_label.setText("　·　".join(parts))
        self.selection_changed.emit()
        self.focus_changed.emit()

    def set_summary(self, text: str) -> None:
        self.summary_label.setText(text)

    def clear_results(self, message: str) -> None:
        """规范's ``⤼``: an upstream change (a new data folder) must not leave
        stale rows sitting here looking selectable.  Without this, checked/
        focused state from the old scan survived a folder change, the export
        gate stayed satisfied from stale row counts, and 开始导出 did nothing
        (``self._inventory`` was already ``None``) with zero on-screen sign
        that anything was wrong — the exact silent failure 规范 §4 forbids.
        """
        self.model.beginResetModel()
        self.model.rows = []
        self.model.endResetModel()
        self.inspector.setPlainText("点击一行查看细节")
        self.summary_label.setText(message)
        self.selection_changed.emit()
        self.focus_changed.emit()

    def _on_row_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if not current.isValid():
            self.inspector.setPlainText("点击一行查看细节")
            self.focus_changed.emit()
            return
        row = self.model.rows[current.row()]
        found = row.found
        lines = [
            f"样品：{row.sample_id}",
            f"文件：{found.path.name}",
            f"类型：.{found.kind.value}",
            f"大小：{_human_size(found.size_bytes)}",
            f"路径：{found.path}",
        ]
        if row.reason:
            lines.append(f"问题：{row.reason}")
        self.inspector.setPlainText("\n".join(lines))
        self.focus_changed.emit()

    def current_sample_id(self) -> str | None:
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        return self.model.rows[index.row()].sample_id

    def checked_sample_ids(self) -> set[str]:
        return self.model.checked_sample_ids()

    def selection_count(self) -> int:
        return 1 if self.current_sample_id() else 0

    def batchable_selection_count(self) -> int:
        return self.model.checked_count()

    def _set_all_checked(self, checked: bool) -> None:
        changed = False
        for row_index, row in enumerate(self.model.rows):
            if not row.checkable:
                continue
            if row.checked != checked:
                row.checked = checked
                changed = True
            top_left = self.model.index(row_index, 0)
            self.model.dataChanged.emit(top_left, top_left, [Qt.ItemDataRole.CheckStateRole])
        if changed:
            self.selection_changed.emit()

    def set_busy(self, busy: bool) -> None:
        self.scan_button.setEnabled(not busy)
        self.table.setEnabled(not busy)

    def set_scan_enabled(self, enabled: bool, reason: str) -> None:
        self.scan_button.setEnabled(enabled)
        self.scan_button.setToolTip(reason)


def _title(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label
