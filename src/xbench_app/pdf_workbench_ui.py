"""Widget construction for the native PDF workbench."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from xbench_app.pdf_inventory_model import (
    PdfInventoryColumn,
    PdfInventoryModel,
    PdfInventoryProxyModel,
)
from xbench_app.pdf_plot_panel import PdfPlotPanel
from xbench_app.pdf_reports import ReportFormat
from xbench_app.pdf_workbench_loader import PdfLoadedEntry

__all__ = [
    "PdfWorkbenchUi",
    "build_pdf_workbench_ui",
    "choose_pdf_files",
    "choose_pdf_folder",
    "choose_origin_destination",
    "format_pdf_inspector",
    "selected_pdf_ids",
]


@dataclass(frozen=True, slots=True)
class PdfWorkbenchUi:
    open_files: QPushButton
    open_folder: QPushButton
    clear: QPushButton
    export: QPushButton
    export_origin: QPushButton
    export_menu: QMenu
    table: QTableView
    inspector: QPlainTextEdit
    activity: QPlainTextEdit
    summary: QLabel


def build_pdf_workbench_ui(
    window: QMainWindow,
    model: PdfInventoryModel,
    proxy: PdfInventoryProxyModel,
    plot_panel: PdfPlotPanel,
) -> PdfWorkbenchUi:
    central = QWidget()
    root = QVBoxLayout(central)
    root.setContentsMargins(16, 12, 16, 12)
    root.setSpacing(12)

    commands = QHBoxLayout()
    open_files = _button("添加文件…", "PdfOpenFilesButton", "添加 PDF 数据文件")
    open_folder = _button("添加目录…", "PdfOpenFolderButton", "添加 PDF 数据目录")
    clear = _button("清空", "PdfClearButton", "清空当前 PDF 工作区")
    export = _button("导出报告…", "PdfExportButton", "导出当前选择的 PDF 报告")
    export.setProperty("primary", True)
    export.setEnabled(False)
    export_origin = _button(
        "导出 OriginPro…",
        "PdfOriginExportButton",
        "将当前选择导出为 OriginPro 工程",
    )
    export_origin.setEnabled(False)
    export_menu = QMenu(export)
    for fmt, label in (
        (ReportFormat.PNG, "PNG 图像…"),
        (ReportFormat.PPTX, "PowerPoint…"),
        (ReportFormat.DOCX, "Word…"),
        (ReportFormat.HTML, "离线 HTML…"),
    ):
        action = export_menu.addAction(label)
        action.setData(fmt.value)
    export.setMenu(export_menu)
    commands.addWidget(open_files)
    commands.addWidget(open_folder)
    commands.addWidget(clear)
    commands.addStretch(1)
    commands.addWidget(export_origin)
    commands.addWidget(export)
    root.addLayout(commands)

    table = QTableView()
    table.setObjectName("PdfInventoryTable")
    table.setAccessibleName("PDF 文件清单")
    table.setAccessibleDescription("点击样品名称可成组显示该样品的全部数据")
    table.setModel(proxy)
    table.setAlternatingRowColors(True)
    table.setSortingEnabled(True)
    table.sortByColumn(PdfInventoryColumn.SAMPLE, Qt.SortOrder.AscendingOrder)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    table.clicked.connect(partial(_select_sample_group, table, proxy))
    table.horizontalHeader().setStretchLastSection(True)
    table.verticalHeader().setVisible(False)

    inspector = QPlainTextEdit()
    inspector.setObjectName("PdfInspector")
    inspector.setAccessibleName("PDF 文件检查器")
    inspector.setReadOnly(True)
    inspector.setPlaceholderText("选择文件后显示路径、类型、Qmax 和读取状态")
    inspector.setMaximumWidth(320)

    workspace = QSplitter(Qt.Orientation.Horizontal)
    workspace.addWidget(table)
    workspace.addWidget(plot_panel)
    workspace.addWidget(inspector)
    workspace.setStretchFactor(0, 2)
    workspace.setStretchFactor(1, 6)
    workspace.setStretchFactor(2, 2)
    workspace.setSizes([300, 760, 260])

    activity = QPlainTextEdit()
    activity.setObjectName("PdfActivityLog")
    activity.setAccessibleName("PDF 活动记录")
    activity.setReadOnly(True)
    activity.setMaximumBlockCount(1000)
    summary = QLabel("0 个文件 · 0 个可绘制 · 就绪")
    summary.setObjectName("PdfWorkspaceSummary")
    summary.setAccessibleName("PDF 工作区状态")

    lower = QWidget()
    lower_layout = QVBoxLayout(lower)
    lower_layout.setContentsMargins(0, 0, 0, 0)
    lower_layout.addWidget(QLabel("活动记录"))
    lower_layout.addWidget(activity)

    vertical = QSplitter(Qt.Orientation.Vertical)
    vertical.addWidget(workspace)
    vertical.addWidget(lower)
    vertical.setStretchFactor(0, 6)
    vertical.setStretchFactor(1, 1)
    vertical.setSizes([700, 130])
    root.addWidget(vertical, 1)
    root.addWidget(summary)
    window.setCentralWidget(central)
    return PdfWorkbenchUi(
        open_files,
        open_folder,
        clear,
        export,
        export_origin,
        export_menu,
        table,
        inspector,
        activity,
        summary,
    )



def _select_sample_group(
    table: QTableView,
    proxy: PdfInventoryProxyModel,
    index: QModelIndex,
) -> None:
    if index.column() != PdfInventoryColumn.SAMPLE:
        return
    sample_id = index.data(Qt.ItemDataRole.DisplayRole)
    selection = QItemSelection()
    for row in range(proxy.rowCount()):
        sample_index = proxy.index(row, PdfInventoryColumn.SAMPLE)
        if sample_index.data(Qt.ItemDataRole.DisplayRole) != sample_id:
            continue
        selection.select(
            proxy.index(row, 0),
            proxy.index(row, proxy.columnCount() - 1),
        )
    flags = (
        QItemSelectionModel.SelectionFlag.ClearAndSelect
        | QItemSelectionModel.SelectionFlag.Rows
    )
    table.selectionModel().select(selection, flags)


def choose_pdf_files(parent: QWidget) -> tuple[Path, ...]:
    names, _ = QFileDialog.getOpenFileNames(
        parent,
        "添加 PDF 数据文件",
        "",
        "PDF 数据 (*.iq *.sq *.fq *.gr *.fgr);;所有文件 (*)",
    )
    return tuple(Path(name) for name in names)


def choose_pdf_folder(parent: QWidget) -> tuple[Path, ...]:
    name = QFileDialog.getExistingDirectory(parent, "添加 PDF 数据目录")
    return (Path(name),) if name else ()


def choose_origin_destination(parent: QWidget) -> Path | None:
    chosen, _ = QFileDialog.getSaveFileName(
        parent,
        "导出 OriginPro 工程",
        "",
        "OriginPro 工程 (*.opju)",
    )
    if not chosen:
        return None
    target = Path(chosen)
    return target if target.suffix.lower() == ".opju" else target.with_suffix(".opju")


def selected_pdf_ids(
    table: QTableView,
    proxy: PdfInventoryProxyModel,
    model: PdfInventoryModel,
) -> tuple[str, ...]:
    identities: list[str] = []
    for proxy_index in table.selectionModel().selectedRows():
        source_index = proxy.mapToSource(proxy_index)
        visible = model.data(
            model.index(source_index.row(), 0), Qt.ItemDataRole.CheckStateRole
        )
        if visible == Qt.CheckState.Checked:
            identities.append(model.identity_at(source_index.row()))
    return tuple(identities)


def format_pdf_inspector(
    identities: tuple[str, ...],
    entries: Mapping[str, PdfLoadedEntry],
) -> str:
    lines: list[str] = []
    for identity in identities:
        row = entries[identity].row
        lines.extend(
            (
                row.path.name,
                f"样品：{row.sample_id}",
                f"类型：{row.kind.value}",
                f"Qmax：{row.qmax if row.qmax is not None else '—'}",
                f"状态：{row.read.status.value} / {row.read.row_count or '—'} 行",
                str(row.path),
                row.read.detail,
                "",
            )
        )
    return "\n".join(lines).strip()
def _button(text: str, name: str, accessible_name: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(name)
    button.setAccessibleName(accessible_name)
    return button