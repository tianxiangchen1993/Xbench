"""Suffix-paged native Matplotlib panel for selected PDF curves."""

from __future__ import annotations

from typing import assert_never

from matplotlib.axes import Axes
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from xbench_core.kinds import DataKind
from xbench_plot.pdf_views import PdfRangeError, PdfViewMode, PdfViewState, update_r_range

from .pdf_plot_models import PdfPlotItem, PdfPlotPayload, PdfPlotVisualState
from .pdf_plot_pages import PdfPlotPages
from .pdf_plot_rendering import PdfPlotRegion, first_kind, payload_warnings
from .pdf_plot_widgets import make_button, make_spin, state_property

__all__ = [
    "PdfPlotItem",
    "PdfPlotPayload",
    "PdfPlotPanel",
    "PdfPlotVisualState",
]


class PdfPlotPanel(QWidget):
    """Suffix-paged PDF plot panel with truthful UI states and no file I/O."""

    export_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PdfPlotPanel")
        self.setAccessibleName("PDF suffix plot pages")
        self._payload = PdfPlotPayload()
        self._view_state = PdfViewState()
        self._visual_state = PdfPlotVisualState.EMPTY
        self._busy = False
        self._build()
        self.clear()

    @property
    def visual_state(self) -> PdfPlotVisualState:
        return self._visual_state

    @property
    def warning_text(self) -> str:
        return self.warning_label.toolTip() or self.warning_label.text()

    @property
    def view_state(self) -> PdfViewState:
        return self._view_state

    @property
    def payload(self) -> PdfPlotPayload:
        return self._payload

    def show_error(self, message: str) -> None:
        self._show_error(message)

    @property
    def current_kind(self) -> DataKind:
        return self.pages.current_kind

    @property
    def q_canvas(self) -> FigureCanvasQTAgg:
        kind = first_kind(self._payload, PdfPlotRegion.Q) or DataKind.IQ
        return self.pages.canvas_for_kind(kind)

    @property
    def r_canvas(self) -> FigureCanvasQTAgg:
        kind = first_kind(self._payload, PdfPlotRegion.R) or DataKind.GR
        return self.pages.canvas_for_kind(kind)

    @property
    def q_axes(self) -> Axes:
        return self.q_canvas.figure.axes[0]

    @property
    def r_axes(self) -> Axes:
        return self.r_canvas.figure.axes[0]

    def axes_for_kind(self, kind: DataKind) -> Axes:
        return self.pages.axes_for_kind(kind)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)
        root.addLayout(self._controls())
        self.pages = PdfPlotPages()
        root.addWidget(self.pages, 1)
        self.status_label = QLabel()
        self.status_label.setObjectName("PdfPlotStatusLabel")
        self.status_label.setAccessibleName("PDF plot status")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self.warning_label = QLabel()
        self.warning_label.setObjectName("PdfPlotWarningLabel")
        self.warning_label.setAccessibleName("PDF plot warnings")
        self.warning_label.setWordWrap(False)
        self.warning_label.setMaximumHeight(40)
        self.warning_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        root.addWidget(self.warning_label)

    def _controls(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("Show"))
        self.mode_combo = QComboBox()
        self.mode_combo.setObjectName("PdfPlotModeCombo")
        self.mode_combo.setAccessibleName("PDF plot display mode")
        self.mode_combo.addItems([PdfViewMode.OVERLAY.value, PdfViewMode.STACK.value])
        self.mode_combo.currentTextChanged.connect(self._mode_changed)
        row.addWidget(self.mode_combo)
        row.addWidget(QLabel("r From"))
        self.r_min = make_spin("PdfPlotRMinSpin", 0.0)
        self.r_max = make_spin("PdfPlotRMaxSpin", 20.0)
        row.addWidget(self.r_min)
        row.addWidget(QLabel("to"))
        row.addWidget(self.r_max)
        self.apply_range_button = make_button("Apply", "PdfPlotApplyRangeButton")
        self.apply_range_button.clicked.connect(self._apply_range_from_controls)
        row.addWidget(self.apply_range_button)
        self.reset_range_button = make_button("Reset", "PdfPlotResetRangeButton")
        self.reset_range_button.clicked.connect(self.reset_r_range)
        row.addWidget(self.reset_range_button)
        row.addStretch(1)
        self.export_button = make_button("Export PNG…", "PdfPlotExportButton")
        self.export_button.setProperty("primary", True)
        self.export_button.clicked.connect(self._emit_export)
        row.addWidget(self.export_button)
        return row

    def set_selected_payload(self, payload: PdfPlotPayload) -> None:
        """Show a caller-parsed immutable selected PDF payload."""
        self._payload = payload
        self._render_current()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self._set_state(PdfPlotVisualState.LOADING, "Loading PDF Curve…")
            self.export_button.setEnabled(False)
            return
        self._render_current()

    def set_r_range(self, start: float, stop: float) -> None:
        """Apply an r viewport, keeping the last valid axes on rejection."""
        r_kind = first_kind(self._payload, PdfPlotRegion.R)
        if r_kind is None:
            self._show_error("No r space curves support range changes")
            return
        try:
            self._view_state = update_r_range(self._view_state, r_kind, (start, stop))
        except PdfRangeError as exc:
            self._show_error(f"r Invalid range: {exc.reason}.Set stop above start.")
            return
        self._render_current()

    def reset_r_range(self) -> None:
        self._view_state = PdfViewState(mode=self._view_state.mode)
        self._render_current()

    def clear(self) -> None:
        self._payload = PdfPlotPayload()
        self._view_state = PdfViewState(mode=self._view_state.mode)
        self.pages.clear()
        self.warning_label.clear()
        self.warning_label.setToolTip("")
        self._set_state(PdfPlotVisualState.EMPTY, "Not selected PDF Curve")

    def _apply_range_from_controls(self) -> None:
        self.set_r_range(self.r_min.value(), self.r_max.value())

    def _mode_changed(self, value: str) -> None:
        self._view_state = PdfViewState(
            mode=PdfViewMode(value),
            selected=self._view_state.selected,
            r_range=self._view_state.r_range,
        )
        self._render_current()

    def _emit_export(self) -> None:
        match self._visual_state:
            case PdfPlotVisualState.READY | PdfPlotVisualState.PARTIAL_WARNING:
                if not self._busy:
                    self.export_requested.emit()
            case (
                PdfPlotVisualState.EMPTY
                | PdfPlotVisualState.LOADING
                | PdfPlotVisualState.ERROR
            ):
                return
            case unreachable:
                assert_never(unreachable)

    def _render_current(self) -> None:
        if self._busy:
            self.export_button.setEnabled(False)
            return
        if not self._payload.items:
            self.clear()
            return
        self.pages.render(self._payload, self._view_state)
        warnings = payload_warnings(self._payload)
        if warnings:
            self._show_warnings(warnings)
            self._set_state(PdfPlotVisualState.PARTIAL_WARNING, "Displayed, Some files have warnings")
            return
        self.warning_label.clear()
        self.warning_label.setToolTip("")
        self._set_state(PdfPlotVisualState.READY, "Showing selected PDF Curve")

    def _show_error(self, message: str) -> None:
        full = message.strip() or "Unknown error"
        self.warning_label.setText(f"[error] {full.splitlines()[0]}")
        self.warning_label.setToolTip(full)
        self._set_state(PdfPlotVisualState.ERROR, "Correct the issue to continue")

    def _show_warnings(self, warnings: tuple[str, ...]) -> None:
        full = "\n".join(warnings)
        first = warnings[0].splitlines()[0]
        summary = f"[warning] {len(warnings)} warnings · {first}"
        if len(warnings) > 1:
            summary += " · See the activity log for details"
        self.warning_label.setText(summary)
        self.warning_label.setToolTip(full)

    def _set_state(self, state: PdfPlotVisualState, message: str) -> None:
        self._visual_state = state
        self.status_label.setText(f"[{state.value}] {message}")
        self.status_label.setProperty("state", state_property(state))
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self.export_button.setEnabled(
            state in {PdfPlotVisualState.READY, PdfPlotVisualState.PARTIAL_WARNING}
            and not self._busy
            and bool(self._payload.items)
        )


