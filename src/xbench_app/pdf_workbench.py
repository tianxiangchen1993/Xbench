"""Native PDF/G(r) workbench window."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QItemSelection, Qt
from PySide6.QtGui import QAction, QCloseEvent, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QMainWindow, QWidget

from xbench_app.jobs import JobRunner
from xbench_app.pdf_inventory_model import PdfInventoryModel, PdfInventoryProxyModel
from xbench_app.pdf_origin_export import export_pdf_selection
from xbench_app.pdf_plot_models import PdfPlotItem, PdfPlotPayload
from xbench_app.pdf_plot_panel import PdfPlotPanel
from xbench_app.pdf_reports import ReportFormat, export_report
from xbench_app.pdf_workbench_export import (
    build_report_context,
    choose_report_destination,
)
from xbench_app.pdf_workbench_loader import (
    PdfLoadedEntry,
    PdfLoadResult,
    PdfWorkbenchState,
    load_pdf_inputs,
)
from xbench_app.pdf_workbench_ui import (
    PdfWorkbenchUi,
    build_pdf_workbench_ui,
    choose_origin_destination,
    choose_pdf_files,
    choose_pdf_folder,
    format_pdf_inspector,
    selected_pdf_ids,
)
from xbench_app.theme import stylesheet

__all__ = ["PdfWorkbenchWindow"]


class PdfWorkbenchWindow(QMainWindow):
    """Review PDF files, compare Q/r curves, and export the current view."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("XBench — PDF / G(r) Workbench")
        self.setMinimumSize(1180, 760)
        self.resize(1440, 900)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setAcceptDrops(True)
        self.setStyleSheet(stylesheet())
        self.runner = JobRunner(self)
        self.model = PdfInventoryModel()
        self.proxy = PdfInventoryProxyModel()
        self.proxy.setSourceModel(self.model)
        self.plot_panel = PdfPlotPanel()
        self.ui: PdfWorkbenchUi = build_pdf_workbench_ui(
            self, self.model, self.proxy, self.plot_panel
        )
        self._generation = 0
        self._alive = True
        self._state = PdfWorkbenchState.EMPTY
        self._content_state = PdfWorkbenchState.EMPTY
        self._entries: dict[str, PdfLoadedEntry] = {}
        self._items: dict[str, PdfPlotItem] = {}
        self._connect()
        self._set_state(PdfWorkbenchState.EMPTY)
        self.log("PDF Workbench opened. Source data is read-only, No fitting or conversion.")

    @property
    def state(self) -> PdfWorkbenchState:
        return self._state

    @property
    def is_spent(self) -> bool:
        return not self._alive or self.runner.is_shutdown

    def _connect(self) -> None:
        self.ui.open_files.clicked.connect(self._choose_files)
        self.ui.open_folder.clicked.connect(self._choose_folder)
        self.ui.clear.clicked.connect(self.clear)
        self.ui.export_menu.triggered.connect(self._choose_export)
        self.ui.export_origin.clicked.connect(self._choose_origin_export)
        self.ui.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.model.dataChanged.connect(self._inventory_changed)
        self.runner.finished.connect(self._on_finished)
        self.runner.failed.connect(self._on_failed)
        self.runner.busy_changed.connect(self._set_busy)
        self.runner.message.connect(self.log)

    def start_load(self, paths: tuple[Path, ...]) -> None:
        if not paths or self.runner.busy or self.runner.is_shutdown:
            return
        self._generation += 1
        token = self._generation
        existing = tuple(entry.row.path for entry in self._entries.values())
        requested = tuple(dict.fromkeys((*existing, *paths)))
        self._set_state(PdfWorkbenchState.LOADING)
        self.log(f"Reading {len(requested)} inputs…")
        self.runner.submit(f"load:{token}", lambda: load_pdf_inputs(requested))

    def export_to(
        self,
        destination: Path,
        fmt: ReportFormat,
        *,
        overwrite: bool = False,
    ) -> None:
        if self.runner.busy or self.runner.is_shutdown:
            return
        selected = tuple(
            self._entries[key] for key in self._selected_ids() if key in self._items
        )
        context = build_report_context(selected, self.plot_panel.view_state)
        if context is None:
            self._set_state(PdfWorkbenchState.ERROR, "Select at least one valid curve")
            return
        token = self._generation
        self._set_state(PdfWorkbenchState.EXPORTING)
        self.log(f"Export {fmt.value.upper()}: {destination}")
        self.runner.submit(
            f"report:{token}",
            lambda: export_report(context, destination, fmt, overwrite=overwrite),
        )

    def export_to_origin(self, destination: Path) -> None:
        if self.runner.busy or self.runner.is_shutdown:
            return
        payload = self.plot_panel.payload
        if not payload.items:
            self._set_state(PdfWorkbenchState.ERROR, "Select at least one valid curve")
            return
        token = self._generation
        self._set_state(PdfWorkbenchState.EXPORTING)
        self.log(f"Export OriginPro Project: {destination}")
        self.runner.submit(
            f"origin:{token}",
            lambda: export_pdf_selection(payload, destination),
        )
    def clear(self) -> None:
        self._generation += 1
        self._entries.clear()
        self._items.clear()
        self._content_state = PdfWorkbenchState.EMPTY
        self.model.replace_rows(())
        self.plot_panel.clear()
        self.ui.inspector.clear()
        self.ui.export.setEnabled(False)
        self.ui.export_origin.setEnabled(False)
        self._set_state(PdfWorkbenchState.EMPTY)
        self.log("Workspace cleared. Pending results from earlier tasks will be ignored.")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() and not self.runner.busy:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = tuple(Path(url.toLocalFile()) for url in event.mimeData().urls())
        if paths:
            event.acceptProposedAction()
            self.start_load(paths)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._alive = False
        self._generation += 1
        self.runner.shutdown(wait=False)
        super().closeEvent(event)

    def log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.ui.activity.appendPlainText(f"[{stamp}] {text}")

    def _choose_files(self) -> None:
        self.start_load(choose_pdf_files(self))

    def _choose_folder(self) -> None:
        self.start_load(choose_pdf_folder(self))

    def _choose_export(self, action: QAction) -> None:
        fmt = ReportFormat(str(action.data()))
        chosen = choose_report_destination(self, fmt)
        if chosen is None:
            self.log("Export cancelled. Source files unchanged.")
            return
        target, overwrite = chosen
        self.export_to(target, fmt, overwrite=overwrite)
    def _choose_origin_export(self) -> None:
        target = choose_origin_destination(self)
        if target is not None:
            self.export_to_origin(target)

    def _on_finished(self, name: str, result) -> None:
        token = self._token(name)
        if not self._alive or token != self._generation:
            self.log(f"Stale task results ignored: {name}")
            return
        if name.startswith("load:") and isinstance(result, PdfLoadResult):
            self._apply_load_result(result)
        elif name.startswith(("report:", "origin:")) and isinstance(result, Path):
            self._set_state(self._content_state)
            self.log(f"Export complete: {result}")

    def _on_failed(self, name: str, message: str, traceback_text: str) -> None:
        if not self._alive or self._token(name) != self._generation:
            return
        self._set_state(PdfWorkbenchState.ERROR, message)
        self.plot_panel.show_error(message)
        self.log(f"Task failed: {message}\n{traceback_text}")

    def _apply_load_result(self, result: PdfLoadResult) -> None:
        self._content_state = result.state
        self._entries = {entry.row.identity: entry for entry in result.entries}
        items = list(result.items)
        if items and result.issues:
            items[0] = replace(items[0], warnings=(*items[0].warnings, *result.issues))
        self._items = {item.source_id: item for item in items}
        self.model.replace_rows(tuple(entry.row for entry in result.entries))
        self.ui.table.selectAll()
        if not items and result.issues:
            self.plot_panel.show_error("\n".join(result.issues))
        else:
            self._update_plot()
        self._set_state(result.state, "\n".join(result.issues))
        item_warnings = (
            warning
            for entry in result.entries
            if entry.item is not None
            for warning in entry.item.warnings
        )
        for issue in dict.fromkeys((*result.issues, *item_warnings)):
            self.log(f"Warning: {issue}")

    def _selection_changed(
        self,
        _selected: QItemSelection,
        _deselected: QItemSelection,
    ) -> None:
        self._update_plot()

    def _inventory_changed(self) -> None:
        self._update_plot()

    def _selected_ids(self) -> tuple[str, ...]:
        return selected_pdf_ids(self.ui.table, self.proxy, self.model)

    def _update_plot(self) -> None:
        items = tuple(self._items[key] for key in self._selected_ids() if key in self._items)
        self.plot_panel.set_selected_payload(PdfPlotPayload(items))
        enabled = bool(items) and not self.runner.busy
        self.ui.export.setEnabled(enabled)
        self.ui.export_origin.setEnabled(enabled)
        self._update_inspector()

    def _update_inspector(self) -> None:
        text = format_pdf_inspector(self._selected_ids(), self._entries)
        self.ui.inspector.setPlainText(text)

    def _set_busy(self, busy: bool) -> None:
        self.ui.open_files.setEnabled(not busy)
        self.ui.open_folder.setEnabled(not busy)
        self.ui.table.setEnabled(not busy)
        self.plot_panel.set_busy(busy)
        has_selected_item = any(key in self._items for key in self._selected_ids())
        enabled = not busy and has_selected_item
        self.ui.export.setEnabled(enabled)
        self.ui.export_origin.setEnabled(enabled)

    def _set_state(self, state: PdfWorkbenchState, detail: str = "") -> None:
        self._state = state
        count = self.model.rowCount()
        ready = len(self._items)
        self.ui.summary.setText(f"{count} files · {ready} plottable · {state.value}")
        self.statusBar().showMessage(detail.splitlines()[0] if detail else state.value)

    @staticmethod
    def _token(name: str) -> int:
        parts = name.split(":", 2)
        return int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else -1