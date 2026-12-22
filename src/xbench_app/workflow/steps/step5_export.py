"""⑤ Export — standard §3.5.

The "Planned output N files" line is the point of this screen: the user knows what
they are about to get before pressing the button, not after.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from xbench_app.workflow.profile import WorkbenchProfile

__all__ = ["Step5Export"]


class Step5Export(QWidget):
    """Output selection + Confirm destination + Start export → Show results in place."""

    export_requested = Signal()
    cancel_requested = Signal()
    open_folder_requested = Signal()
    products_changed = Signal()
    export_again_requested = Signal()

    def __init__(self, profile: WorkbenchProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self._product_checks: dict[str, QCheckBox] = {}
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(_title("⑤ Export"))

        products_box = QGroupBox("Outputs")
        products_layout = QVBoxLayout(products_box)
        for product in self.profile.products:
            row = QHBoxLayout()
            check = QCheckBox(product.label)
            check.setChecked(product.enabled)
            check.setEnabled(product.enabled)
            check.setProperty("selectable", product.enabled)
            if not product.enabled:
                check.setToolTip(product.disabled_reason)
            check.toggled.connect(lambda _=None: self.products_changed.emit())
            self._product_checks[product.key] = check
            row.addWidget(check)
            desc = QLabel(product.description if product.enabled else product.disabled_reason)
            desc.setObjectName("Hint")
            desc.setWordWrap(True)
            row.addWidget(desc, 1)
            products_layout.addLayout(row)
        layout.addWidget(products_box)

        self.target_label = QLabel("")
        self.target_label.setWordWrap(True)
        layout.addWidget(self.target_label)

        self.predicted_label = QLabel("")
        self.predicted_label.setObjectName("Hint")
        self.predicted_label.setWordWrap(True)
        layout.addWidget(self.predicted_label)

        action_row = QHBoxLayout()
        action_row.addStretch(1)
        self.export_button = QPushButton("Start export")
        self.export_button.setProperty("primary", True)
        self.export_button.clicked.connect(self._on_export_clicked)
        action_row.addWidget(self.export_button)
        layout.addLayout(action_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("Hint")
        self.progress_label.setVisible(False)
        layout.addWidget(self.progress_label)

        self.result_stack = QStackedWidget()
        self._empty_result = QLabel("After export, results appear here.")
        self._empty_result.setObjectName("Hint")
        self.result_stack.addWidget(self._empty_result)

        self.result_table = QTableWidget(0, 4)
        self.result_table.setHorizontalHeaderLabels(["Outputs", "Path", "Status", "Reason"])
        self.result_table.horizontalHeader().setStretchLastSection(True)
        self.result_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self.result_stack.addWidget(self.result_table)
        layout.addWidget(self.result_stack, 1)

        footer = QHBoxLayout()
        self.open_folder_button = QPushButton("Open output folder")
        self.open_folder_button.setVisible(False)
        self.open_folder_button.clicked.connect(self.open_folder_requested)
        footer.addWidget(self.open_folder_button)
        self.again_button = QPushButton("Export again")
        self.again_button.setVisible(False)
        self.again_button.clicked.connect(self._on_again_clicked)
        footer.addWidget(self.again_button)
        footer.addStretch(1)
        layout.addLayout(footer)

        self._running = False

    def _on_export_clicked(self) -> None:
        if self._running:
            self.cancel_requested.emit()
        else:
            self.export_requested.emit()

    def _on_again_clicked(self) -> None:
        self.reset_to_preview()
        self.export_again_requested.emit()

    # ---- state --------------------------------------------------------

    def selected_products(self) -> set[str]:
        return {key for key, check in self._product_checks.items() if check.isChecked()}

    def set_target(self, text: str) -> None:
        self.target_label.setText(text)

    def set_predicted(self, text: str) -> None:
        self.predicted_label.setText(text)

    def set_running(self, running: bool) -> None:
        self._running = running
        self.export_button.setText("Cancel" if running else "Start export")
        self.progress_bar.setVisible(running)
        self.progress_label.setVisible(running)
        for check in self._product_checks.values():
            check.setEnabled(not running and bool(check.property("selectable")))

    def set_progress(self, done: int, total: int, label: str) -> None:
        self.progress_bar.setMaximum(max(total, 1))
        self.progress_bar.setValue(done)
        self.progress_label.setText(f"{done} / {total}" + (f" · {label}" if label else ""))

    def show_results(self, rows: list[tuple[str, str, str, str]], *, output_dir: str) -> None:
        """``rows`` is ``(product, path, status, reason)``.

        ``reason`` is empty for a success — standard's Show failed items/skipped items
        and reasons in red, Successful items need no details.
        """
        self.result_table.setRowCount(len(rows))
        for row_index, (product, path, status, reason) in enumerate(rows):
            self.result_table.setItem(row_index, 0, QTableWidgetItem(product))
            self.result_table.setItem(row_index, 1, QTableWidgetItem(path))
            item = QTableWidgetItem(status)
            item.setForeground(_status_color(status))
            self.result_table.setItem(row_index, 2, item)
            self.result_table.setItem(row_index, 3, QTableWidgetItem(reason))
        self.result_stack.setCurrentWidget(self.result_table)
        self.open_folder_button.setVisible(True)
        self.again_button.setVisible(True)
        self.target_label.setText(f"Output directory: {output_dir}")

    def reset_to_preview(self) -> None:
        self.result_stack.setCurrentWidget(self._empty_result)
        self.open_folder_button.setVisible(False)
        self.again_button.setVisible(False)

    def set_busy(self, busy: bool) -> None:
        if not self._running:
            self.export_button.setEnabled(not busy)

    def set_export_enabled(self, enabled: bool, reason: str) -> None:
        if not self._running:
            self.export_button.setEnabled(enabled)
            self.export_button.setToolTip(reason)


def _status_color(status: str):
    from PySide6.QtGui import QColor

    return {
        "Success": QColor("#237A3B"),
        "Skip": QColor("#A85D00"),
        "Failed": QColor("#B42318"),
    }.get(status, QColor("#172033"))


def _title(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label
