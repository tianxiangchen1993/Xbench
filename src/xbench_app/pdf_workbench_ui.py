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
    open_files = _button("Add files…", "PdfOpenFilesButton", "Add PDF Data file")
    open_folder = _button("Add directory…", "PdfOpenFolderButton", "Add PDF Data directory")
    clear = _button("Clear", "PdfClearButton", "Clear current PDF Workspace")
    export = _button("Export report…", "PdfExportButton", "Export selected PDF Report")
    export.setProperty("primary", True)
    export.setEnabled(False)
    export_origin = _button(
        "Export OriginPro…",
        "PdfOriginExportButton",
        "Export selection as OriginPro Project",
    )
    export_origin.setEnabled(False)
    export_menu = QMenu(export)
    for fmt, label in (
        (ReportFormat.PNG, "PNG Image…"),
        (ReportFormat.PPTX, "PowerPoint…"),
        (ReportFormat.DOCX, "Word…"),
        (ReportFormat.HTML, "Offline HTML…"),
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
    table.setAccessibleName("PDF File inventory")
    table.setAccessibleDescription("Select a sample name to view all its data")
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
    inspector.setAccessibleName("PDF File inspector")
    inspector.setReadOnly(True)
    inspector.setPlaceholderText("Select a file to see its path, Type, Qmax and read status")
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
    activity.setAccessibleName("PDF Activity log")
    activity.setReadOnly(True)
    activity.setMaximumBlockCount(1000)
    summary = QLabel("0 files · 0 plottable · Ready")
    summary.setObjectName("PdfWorkspaceSummary")
    summary.setAccessibleName("PDF Workspace status")

    lower = QWidget()
    lower_layout = QVBoxLayout(lower)
    lower_layout.setContentsMargins(0, 0, 0, 0)
    lower_layout.addWidget(QLabel("Activity log"))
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
        "Add PDF Data file",
        "",
        "PDF Data (*.iq *.sq *.fq *.gr *.fgr);;All files (*)",
    )
    return tuple(Path(name) for name in names)


def choose_pdf_folder(parent: QWidget) -> tuple[Path, ...]:
    name = QFileDialog.getExistingDirectory(parent, "Add PDF Data directory")
    return (Path(name),) if name else ()


def choose_origin_destination(parent: QWidget) -> Path | None:
    chosen, _ = QFileDialog.getSaveFileName(
        parent,
        "Export OriginPro Project",
        "",
        "OriginPro Project (*.opju)",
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
                f"Sample: {row.sample_id}",
                f"Type: {row.kind.value}",
                f"Qmax: {row.qmax if row.qmax is not None else '—'}",
                f"Status: {row.read.status.value} / {row.read.row_count or '—'} row",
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