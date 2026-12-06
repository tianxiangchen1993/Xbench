"""Qt model/view inventory for native PDF workbench sources."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Final, assert_never

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

from xbench_core.discovery import FoundFile
from xbench_core.kinds import DataKind, Technique, spec_for

IDENTITY_ROLE: Final = int(Qt.ItemDataRole.UserRole) + 1
SORT_ROLE: Final = int(Qt.ItemDataRole.UserRole) + 2
STATUS_ROLE: Final = int(Qt.ItemDataRole.UserRole) + 3
ROOT_INDEX: Final = QModelIndex()

PDF_KINDS: Final[frozenset[DataKind]] = frozenset(
    (DataKind.IQ, DataKind.SQ, DataKind.FQ, DataKind.GR, DataKind.GR_LORCH, DataKind.FGR)
)


class PdfInventoryColumn(IntEnum):
    """Stable table column order for the PDF inventory."""

    VISIBILITY = 0
    FILE = 1
    SAMPLE = 2
    KIND = 3
    QMAX = 4
    ROWS_STATUS = 5
    PATH = 6


class PdfInventoryStatus(StrEnum):
    """Per-row state vocabulary, matching the app design contract."""

    EMPTY = "empty"
    READY = "ready"
    BUSY = "busy"
    WARNING = "warning"
    ERROR = "error"
    COMPLETE = "complete"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class PdfInventoryKindError(Exception):
    """Raised when a non-PDF kind crosses the inventory boundary."""

    def __init__(self, kind: DataKind) -> None:
        self.kind = kind
        super().__init__(f"PDF inventory does not accept {kind.value}")


@dataclass(frozen=True, slots=True)
class PdfInventoryReadState:
    """Read result shown beside each path, without owning file I/O."""

    row_count: int | None = None
    status: PdfInventoryStatus = PdfInventoryStatus.READY
    detail: str = ""


DEFAULT_READ_STATE: Final = PdfInventoryReadState()


@dataclass(frozen=True, slots=True)
class PdfInventoryRow:
    """One immutable row in the PDF inventory table."""

    path: Path
    sample_id: str
    kind: DataKind
    qmax: float | None
    read: PdfInventoryReadState = PdfInventoryReadState()
    visible: bool = True

    def __post_init__(self) -> None:
        if (
            self.kind not in PDF_KINDS
            or spec_for(self.kind).technique != Technique.TOTAL_SCATTERING
        ):
            raise PdfInventoryKindError(self.kind)

    @classmethod
    def from_found_file(
        cls,
        found: FoundFile,
        read: PdfInventoryReadState = DEFAULT_READ_STATE,
    ) -> PdfInventoryRow:
        return cls(found.path, found.sample_id, found.kind, found.qmax, read)

    @property
    def identity(self) -> str:
        """Stable row identity; intentionally avoids filesystem resolution."""
        return f"{self.sample_id}|{self.kind.value}|{self.path}"


class PdfInventoryModel(QAbstractTableModel):
    """Scalable native model for PDF file inventory rows."""

    _headers: Final[tuple[str, ...]] = (
        "显示", "文件", "样品", "类型", "Qmax", "行数 / 状态", "路径",
    )

    def __init__(self, rows: Sequence[PdfInventoryRow] = ()) -> None:
        super().__init__()
        self._rows = tuple(rows)

    @classmethod
    def from_found_files(cls, files: Sequence[FoundFile]) -> PdfInventoryModel:
        return cls(tuple(PdfInventoryRow.from_found_file(found) for found in files))

    def replace_rows(self, rows: Sequence[PdfInventoryRow]) -> None:
        next_rows = tuple(rows)
        self.beginResetModel()
        self._rows = next_rows
        self.endResetModel()

    def replace_found_files(self, files: Sequence[FoundFile]) -> None:
        next_rows = tuple(PdfInventoryRow.from_found_file(found) for found in files)
        self.replace_rows(next_rows)

    def rowCount(self, parent: QModelIndex = ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._headers)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> str | None:
        if orientation != Qt.Orientation.Horizontal or role != Qt.ItemDataRole.DisplayRole:
            return None
        if section < 0 or section >= len(self._headers):
            return None
        return self._headers[section]

    def data(
        self,
        index: QModelIndex,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> str | int | float | Qt.CheckState | Qt.AlignmentFlag | None:
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        column = PdfInventoryColumn(index.column())
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(row, column)
        if role == Qt.ItemDataRole.CheckStateRole and column == PdfInventoryColumn.VISIBILITY:
            return Qt.CheckState.Checked if row.visible else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(row, column)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return self._accessible_text(row)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return self._alignment(column)
        if role == IDENTITY_ROLE:
            return row.identity
        if role == SORT_ROLE:
            return self._sort_value(row, column)
        if role == STATUS_ROLE:
            return row.read.status.value
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if PdfInventoryColumn(index.column()) == PdfInventoryColumn.VISIBILITY:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(
        self,
        index: QModelIndex,
        value: bool | int | Qt.CheckState | None,
        role: int = int(Qt.ItemDataRole.EditRole),
    ) -> bool:
        if role != Qt.ItemDataRole.CheckStateRole or not index.isValid():
            return False
        if PdfInventoryColumn(index.column()) != PdfInventoryColumn.VISIBILITY:
            return False
        visible = value in (True, Qt.CheckState.Checked.value, Qt.CheckState.Checked)
        rows = list(self._rows)
        rows[index.row()] = replace(rows[index.row()], visible=visible)
        self._rows = tuple(rows)
        self.dataChanged.emit(index, index, [role, int(Qt.ItemDataRole.DisplayRole)])
        return True

    def sort_value_at(
        self,
        row: int,
        column: PdfInventoryColumn,
    ) -> str | int | float | None:
        return self._sort_value(self._rows[row], column)

    def identity_at(self, row: int) -> str:
        return self._rows[row].identity

    def _display(self, row: PdfInventoryRow, column: PdfInventoryColumn) -> str:
        match column:
            case PdfInventoryColumn.VISIBILITY:
                return "显示" if row.visible else "隐藏"
            case PdfInventoryColumn.FILE:
                return row.path.name
            case PdfInventoryColumn.SAMPLE:
                return row.sample_id
            case PdfInventoryColumn.KIND:
                return row.kind.value
            case PdfInventoryColumn.QMAX:
                return "—" if row.qmax is None else f"{row.qmax:g}"
            case PdfInventoryColumn.ROWS_STATUS:
                rows = "—" if row.read.row_count is None else f"{row.read.row_count} 行"
                return f"{rows} · {row.read.status.value}"
            case PdfInventoryColumn.PATH:
                return str(row.path)
            case unreachable:
                assert_never(unreachable)

    def _tooltip(self, row: PdfInventoryRow, column: PdfInventoryColumn) -> str:
        text = self._display(row, column)
        if column == PdfInventoryColumn.SAMPLE:
            return f"{text}\n点击样品名称，成组显示该样品的全部数据"
        if column == PdfInventoryColumn.ROWS_STATUS and row.read.detail:
            return f"{text}\n{row.read.detail}"
        return text

    def _accessible_text(self, row: PdfInventoryRow) -> str:
        return (
            f"{row.sample_id} {row.kind.value} {row.path.name}; "
            f"{self._display(row, PdfInventoryColumn.ROWS_STATUS)}; {row.path}"
        )

    def _alignment(self, column: PdfInventoryColumn) -> Qt.AlignmentFlag:
        if column in (PdfInventoryColumn.QMAX, PdfInventoryColumn.ROWS_STATUS):
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

    def _sort_value(
        self,
        row: PdfInventoryRow,
        column: PdfInventoryColumn,
    ) -> str | int | float | None:
        match column:
            case PdfInventoryColumn.VISIBILITY:
                return 0 if row.visible else 1
            case PdfInventoryColumn.FILE:
                return row.path.name.lower()
            case PdfInventoryColumn.SAMPLE:
                return row.sample_id.lower()
            case PdfInventoryColumn.KIND:
                return row.kind.value
            case PdfInventoryColumn.QMAX:
                return row.qmax
            case PdfInventoryColumn.ROWS_STATUS:
                count = -1 if row.read.row_count is None else row.read.row_count
                return _STATUS_RANK[row.read.status] * 1_000_000 + count
            case PdfInventoryColumn.PATH:
                return str(row.path).lower()
            case unreachable:
                assert_never(unreachable)


class PdfInventoryProxyModel(QSortFilterProxyModel):
    """Sort proxy with numeric roles and deterministic tie-breaking."""

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        source = self.sourceModel()
        if isinstance(source, PdfInventoryModel):
            column = PdfInventoryColumn(left.column())
            left_value = source.sort_value_at(left.row(), column)
            right_value = source.sort_value_at(right.row(), column)
            left_id = source.identity_at(left.row())
            right_id = source.identity_at(right.row())
        else:
            left_value = left.data(SORT_ROLE)
            right_value = right.data(SORT_ROLE)
            left_id = str(left.data(IDENTITY_ROLE))
            right_id = str(right.data(IDENTITY_ROLE))
        if left_value is None or right_value is None:
            if left_value is None and right_value is None:
                return left_id < right_id
            return right_value is None
        if left_value == right_value:
            return left_id < right_id
        return left_value < right_value


_STATUS_RANK: Final = {status: rank for rank, status in enumerate(PdfInventoryStatus)}







