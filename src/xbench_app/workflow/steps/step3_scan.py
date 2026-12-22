"""③ Scan and select — standard §3.3.

Selection is deliberately two-track, carried over from the TOPAS discovery
layer this platform is unifying: clicking a row (or its Sample name) chooses the
*focus* sample for Step 4's preview; the checkbox column chooses the *scope*
Step 5 exports.  A row that cannot be batched (its kind is not one this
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
    IssueCode.MISSING_QMAX: "Missing Q_max",
    IssueCode.NO_DATASETS: "No data files",
    IssueCode.DUPLICATE_NAME: "Duplicate file names",
    IssueCode.MIXED_TECHNIQUES: "Multiple techniques",
    IssueCode.FGR_WITHOUT_OBSERVED: "Fit found without corresponding measurements",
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
            group_reason = ", ".join(ISSUE_TEXT.get(i, str(i)) for i in group.issues)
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
                        checked=checkable, # standard:“Recommended items selected”— Eligible rows selected
                        status="Ready" if checkable else "Unsupported",
                        reason=". ".join(reasons),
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
                return f"Issues: {row.reason}\n{row.found.path}"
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
    """Scan button + Summary + Results table + Inspector."""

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
        header.addWidget(_title("③ Scan and select"))
        header.addStretch(1)
        self.scan_button = QPushButton("Scan")
        self.scan_button.setProperty("primary", True)
        self.scan_button.clicked.connect(self.scan_requested)
        header.addWidget(self.scan_button)
        layout.addLayout(header)

        self.summary_label = QLabel("No scan yet")
        self.summary_label.setObjectName("Hint")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        toolbar = QHBoxLayout()
        select_all = QPushButton("Select all")
        select_all.clicked.connect(lambda: self._set_all_checked(True))
        toolbar.addWidget(select_all)
        clear = QPushButton("Clear")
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
        inspector_layout.addWidget(_title("Inspector"))
        self.inspector = QPlainTextEdit()
        self.inspector.setReadOnly(True)
        self.inspector.setPlainText("Select a row to see details")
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
        self.scan_button.setText("Rescan")
        self.model.load(inventory, plottable, unsupported_reason)
        self.table.resizeColumnsToContents()
        parts = [
            f"{inventory.n_files} candidates",
            f"{len(inventory.groups)} samples",
        ]
        with_issues = len(inventory.groups_with_issues())
        if with_issues:
            parts.append(f"{with_issues} with issues")
        if inventory.unrecognised:
            parts.append(f"{len(inventory.unrecognised)} unrecognized files")
        if not inventory.groups:
            suffixes = "  ".join(f".{k.value}" for k in self.profile.kinds)
            self.summary_label.setText(f"Scan complete: No supported files found (recognized suffixes: {suffixes})")
        else:
            self.summary_label.setText(" · ".join(parts))
        self.selection_changed.emit()
        self.focus_changed.emit()

    def set_summary(self, text: str) -> None:
        self.summary_label.setText(text)

    def clear_results(self, message: str) -> None:
        """standard's ``⤼``: an upstream change (a new data folder) must not leave
        stale rows sitting here looking selectable.  Without this, checked/
        focused state from the old scan survived a folder change, the export
        gate stayed satisfied from stale row counts, and Start export did nothing
        (``self._inventory`` was already ``None``) with zero on-screen sign
        that anything was wrong — the exact silent failure standard §4 forbids.
        """
        self.model.beginResetModel()
        self.model.rows = []
        self.model.endResetModel()
        self.inspector.setPlainText("Select a row to see details")
        self.summary_label.setText(message)
        self.selection_changed.emit()
        self.focus_changed.emit()

    def _on_row_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if not current.isValid():
            self.inspector.setPlainText("Select a row to see details")
            self.focus_changed.emit()
            return
        row = self.model.rows[current.row()]
        found = row.found
        lines = [
            f"Sample: {row.sample_id}",
            f"File: {found.path.name}",
            f"Type: .{found.kind.value}",
            f"Size: {_human_size(found.size_bytes)}",
            f"Path: {found.path}",
        ]
        if row.reason:
            lines.append(f"Issues: {row.reason}")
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
