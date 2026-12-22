"""④ Parameters and preview — standard §3.4.

The one place D1 gets fixed: the parameter panel and the "Generate preview" primary
action live on the same screen, never a Settings tab away.  The chip row under
the canvas must show values the figure was *actually* built with — the old
XAS window's hardcoded "k-weight: 2" chip is exactly what this must not repeat.
"""

from __future__ import annotations

from typing import Any

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.backend_qtagg import (
    NavigationToolbar2QT as NavigationToolbar,
)
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from xbench_app.workflow.profile import ParamField, WorkbenchProfile
from xbench_plot import PreviewResult

__all__ = ["Step4Params"]


class Step4Params(QWidget):
    """Parameters + Preview, One per screen“Generate preview”."""

    preview_requested = Signal()
    params_changed = Signal()
    view_changed = Signal()

    def __init__(self, profile: WorkbenchProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self._field_widgets: dict[str, QWidget] = {}
        self._field_errors: dict[str, QLabel] = {}
        self._result: PreviewResult | None = None
        self._build()

    def _build(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(16)

        left = self._build_params_panel()
        left.setMinimumWidth(320)
        left.setMaximumWidth(430)
        outer.addWidget(left)

        outer.addWidget(self._build_preview_panel(), 1)

    def _build_params_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setSpacing(12)
        layout.addWidget(_title("④ Parameters and preview"))

        for group in self.profile.parameter_groups:
            box = QGroupBox(group.title)
            box_layout = QVBoxLayout(box)
            for param_field in group.fields:
                box_layout.addLayout(self._build_field(param_field))
            layout.addWidget(box)

        layout.addStretch(1)
        scroll.setWidget(holder)
        return scroll

    def _build_field(self, param_field: ParamField) -> QHBoxLayout:
        row = QVBoxLayout()
        top = QHBoxLayout()
        top.addWidget(QLabel(param_field.label))

        widget: QWidget
        if param_field.kind == "choice":
            combo = QComboBox()
            combo.addItems(list(param_field.choices))
            if param_field.default in param_field.choices:
                combo.setCurrentText(str(param_field.default))
            combo.currentTextChanged.connect(lambda _=None: self._on_field_changed())
            widget = combo
        elif param_field.kind == "int":
            spin = QSpinBox()
            spin.setRange(int(param_field.minimum or 0), int(param_field.maximum or 10_000))
            spin.setValue(int(param_field.default))
            if param_field.suffix:
                spin.setSuffix(f" {param_field.suffix}")
            spin.valueChanged.connect(lambda _=None: self._on_field_changed())
            widget = spin
        elif param_field.kind == "bool":
            check = QCheckBox()
            check.setChecked(bool(param_field.default))
            check.toggled.connect(lambda _=None: self._on_field_changed())
            widget = check
        else:  # "float"
            spin = QDoubleSpinBox()
            spin.setDecimals(3)
            spin.setRange(param_field.minimum or -1e6, param_field.maximum or 1e6)
            spin.setValue(float(param_field.default))
            if param_field.suffix:
                spin.setSuffix(f" {param_field.suffix}")
            spin.valueChanged.connect(lambda _=None: self._on_field_changed())
            widget = spin

        top.addWidget(widget, 1)
        row.addLayout(top)

        error_label = QLabel("")
        error_label.setProperty("state", "error")
        error_label.setWordWrap(True)
        error_label.setVisible(False)
        row.addWidget(error_label)

        self._field_widgets[param_field.key] = widget
        self._field_errors[param_field.key] = error_label
        return row

    def _build_preview_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        views_row = QHBoxLayout()
        self._view_group = QButtonGroup(self)
        self._view_group.setExclusive(True)
        for index, view in enumerate(self.profile.preview_views):
            button = QPushButton(view.label)
            button.setCheckable(True)
            button.setProperty("view_key", view.key)
            if index == 0:
                button.setChecked(True)
            button.toggled.connect(
                lambda checked: checked and self.view_changed.emit()
            )
            self._view_group.addButton(button)
            views_row.addWidget(button)
        views_row.addStretch(1)
        self.preview_button = QPushButton("Generate preview")
        self.preview_button.setProperty("primary", True)
        self.preview_button.clicked.connect(self.preview_requested)
        views_row.addWidget(self.preview_button)
        layout.addLayout(views_row)

        frame = QFrame()
        frame.setObjectName("Panel")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(8, 8, 8, 8)
        self.figure = Figure(figsize=(7, 5), dpi=100, layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.toolbar = NavigationToolbar(self.canvas, self)
        frame_layout.addWidget(self.toolbar)
        frame_layout.addWidget(self.canvas, 1)
        layout.addWidget(frame, 1)

        self.chips_label = QLabel("")
        self.chips_label.setObjectName("Hint")
        self.chips_label.setWordWrap(True)
        layout.addWidget(self.chips_label)

        self.notes_label = QLabel("No preview yet.In Step 3 choose a sample, then click“Generate preview”.")
        self.notes_label.setObjectName("Hint")
        self.notes_label.setWordWrap(True)
        layout.addWidget(self.notes_label)

        self._show_empty("No preview yet")
        return panel

    # ---- field values / validation ----------------------------------------

    def _on_field_changed(self) -> None:
        self.params_changed.emit()

    def param_values(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for key, widget in self._field_widgets.items():
            if isinstance(widget, QComboBox):
                values[key] = widget.currentText()
            elif isinstance(widget, QCheckBox):
                values[key] = widget.isChecked()
            elif isinstance(widget, QSpinBox | QDoubleSpinBox):
                values[key] = widget.value()
        return values

    def set_param_values(self, values: dict[str, Any]) -> None:
        """Restore session-remembered values (standard §8) into the widgets."""
        for key, widget in self._field_widgets.items():
            if key not in values:
                continue
            value = values[key]
            if isinstance(widget, QComboBox):
                index = widget.findText(str(value))
                if index >= 0:
                    widget.setCurrentIndex(index)
            elif isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
            elif isinstance(widget, QSpinBox | QDoubleSpinBox):
                widget.setValue(value)

    def validation_error(self) -> str | None:
        """Run every field's validator; show inline errors; return the first."""
        values = self.param_values()
        first_error: str | None = None
        for group in self.profile.parameter_groups:
            for param_field in group.fields:
                error = param_field.validate(values.get(param_field.key), values)
                label = self._field_errors[param_field.key]
                label.setText(error or "")
                label.setVisible(bool(error))
                if error and first_error is None:
                    first_error = f"{param_field.label}: {error}"
        return first_error

    def current_view_key(self) -> str:
        checked = self._view_group.checkedButton()
        return checked.property("view_key") if checked else ""

    # ---- canvas -------------------------------------------------------

    def _install_figure(self, figure: Figure) -> None:
        self.figure = figure
        old = self.canvas
        parent_layout = old.parentWidget().layout()
        self.canvas = FigureCanvasQTAgg(self.figure)
        parent_layout.replaceWidget(old, self.canvas)
        old.setParent(None)
        old.deleteLater()
        self.toolbar.setParent(None)
        self.toolbar.deleteLater()
        self.toolbar = NavigationToolbar(self.canvas, self)
        parent_layout.insertWidget(0, self.toolbar)
        self.canvas.draw_idle()

    def show_result(self, result: PreviewResult, chips: list[str]) -> None:
        self._result = result
        self._install_figure(result.figure)
        self.chips_label.setText(" · ".join(chips))
        lines = [f"{result.curve_count} curves"]
        lines += [f"· {note}" for note in result.notes]
        lines += [f"⚠ {warning}" for warning in result.warnings]
        self.notes_label.setText("\n".join(lines))

    def _show_empty(self, text: str) -> None:
        self._result = None
        figure = Figure(figsize=(7, 5), dpi=100, layout="constrained")
        axes = figure.add_subplot(111)
        axes.text(0.5, 0.5, text, ha="center", va="center", transform=axes.transAxes,
                   color="#667085")
        axes.set_xticks([])
        axes.set_yticks([])
        for spine in axes.spines.values():
            spine.set_visible(False)
        self._install_figure(figure)
        self.notes_label.setText(text)
        self.chips_label.setText("")

    def show_empty(self, text: str) -> None:
        self._show_empty(text)

    @property
    def result(self) -> PreviewResult | None:
        return self._result

    def set_busy(self, busy: bool) -> None:
        self.preview_button.setEnabled(not busy)
        for widget in self._field_widgets.values():
            widget.setEnabled(not busy)
        for button in self._view_group.buttons():
            button.setEnabled(not busy)

    def set_preview_enabled(self, enabled: bool, reason: str) -> None:
        self.preview_button.setEnabled(enabled)
        self.preview_button.setToolTip(reason)


def _title(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label
