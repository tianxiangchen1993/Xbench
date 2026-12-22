"""Step 2 — look at the data, in the style the final figure will use.

The canvas is a real matplotlib figure built by :mod:`xbench_plot` from the
same :class:`~xbench_origin.style.StyleProfile` the Origin export will use, so
what is on screen is what the paper gets.
"""

from __future__ import annotations

from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.backend_qtagg import (
    NavigationToolbar2QT as NavigationToolbar,
)
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from xbench_core.discovery import Inventory
from xbench_core.kinds import DataKind
from xbench_origin.style import PROFILES
from xbench_plot import PreviewResult, plottable_kinds

__all__ = ["PreviewPane"]


class PreviewPane(QWidget):
    """Sample and kind selectors, x-range control, and the figure itself."""

    preview_requested = Signal(str, object, str, object)  # sample, kind, profile, x_limits
    save_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._inventory: Inventory | None = None
        self._result: PreviewResult | None = None
        #: Profile name the current figure was rendered with (see show_result).
        self._result_profile: str = ""
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addLayout(self._controls())
        layout.addLayout(self._range_controls())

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

        self.notes_label = QLabel("Select a sample and data type, then click“Generate preview”.")
        self.notes_label.setObjectName("Hint")
        self.notes_label.setWordWrap(True)
        layout.addWidget(self.notes_label)

        self._show_empty("No data directory scanned")

    def _controls(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("Sample"))
        self.sample_combo = QComboBox()
        self.sample_combo.setMinimumWidth(200)
        self.sample_combo.currentTextChanged.connect(self._sample_changed)
        row.addWidget(self.sample_combo)

        row.addWidget(QLabel("Data type"))
        self.kind_combo = QComboBox()
        self.kind_combo.setMinimumWidth(150)
        row.addWidget(self.kind_combo)

        row.addWidget(QLabel("Style"))
        self.profile_combo = QComboBox()
        # publication first: it is the default, and a combo's first entry is
        # what most users will accept without thinking about it.
        self.profile_combo.addItems(
            ["publication"] + sorted(set(PROFILES) - {"publication"})
        )
        row.addWidget(self.profile_combo)

        row.addStretch(1)
        self.preview_button = QPushButton("Generate preview")
        self.preview_button.setProperty("primary", True)
        self.preview_button.clicked.connect(self._emit_preview)
        row.addWidget(self.preview_button)
        self.save_button = QPushButton("Save PNG…")
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self.save_requested)
        row.addWidget(self.save_button)
        return row

    def _range_controls(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.auto_range = QCheckBox("Auto-crop x axis to the signal range")
        self.auto_range.setChecked(True)
        self.auto_range.toggled.connect(self._toggle_range)
        row.addWidget(self.auto_range)

        row.addWidget(QLabel("x From"))
        self.x_min = QDoubleSpinBox()
        self.x_min.setRange(-1e6, 1e6)
        self.x_min.setDecimals(3)
        self.x_min.setEnabled(False)
        row.addWidget(self.x_min)
        row.addWidget(QLabel("to"))
        self.x_max = QDoubleSpinBox()
        self.x_max.setRange(-1e6, 1e6)
        self.x_max.setDecimals(3)
        self.x_max.setValue(20.0)
        self.x_max.setEnabled(False)
        row.addWidget(self.x_max)
        row.addStretch(1)
        return row

    def _toggle_range(self, auto: bool) -> None:
        self.x_min.setEnabled(not auto)
        self.x_max.setEnabled(not auto)

    # ---- state ----------------------------------------------------------

    def set_inventory(self, inventory: Inventory) -> None:
        self._inventory = inventory
        self.sample_combo.blockSignals(True)
        self.sample_combo.clear()
        self.sample_combo.addItems(list(inventory.sample_ids))
        self.sample_combo.blockSignals(False)
        self._sample_changed(self.sample_combo.currentText())
        if not inventory.sample_ids:
            self._show_empty("No samples found in scan")

    def _sample_changed(self, sample_id: str) -> None:
        self.kind_combo.clear()
        if not self._inventory or sample_id not in self._inventory.groups:
            return
        group = self._inventory.groups[sample_id]
        for kind in plottable_kinds(group):
            # Store the plain value: Qt flattens a StrEnum to str anyway, so
            # keeping the value explicit makes the round-trip visible.
            self.kind_combo.addItem(str(kind), kind.value)

    def current_selection(self) -> tuple[str, DataKind | None]:
        """Sample id and kind, with the kind restored to a real enum member."""
        raw = self.kind_combo.currentData()
        return self.sample_combo.currentText(), (DataKind(raw) if raw else None)

    def x_limits(self) -> tuple[float, float] | None:
        if self.auto_range.isChecked():
            return None
        return (self.x_min.value(), self.x_max.value())

    def _emit_preview(self) -> None:
        sample_id, kind = self.current_selection()
        if not sample_id or kind is None:
            return
        self.preview_requested.emit(
            sample_id, kind, self.profile_combo.currentText(), self.x_limits()
        )

    def set_busy(self, busy: bool) -> None:
        for widget in (
            self.preview_button,
            self.sample_combo,
            self.kind_combo,
            self.profile_combo,
            self.auto_range,
        ):
            widget.setEnabled(not busy)
        if busy:
            self.save_button.setEnabled(False)
        else:
            self.save_button.setEnabled(self._result is not None)
            self._toggle_range(self.auto_range.isChecked())

    # ---- rendering ------------------------------------------------------

    @property
    def result(self) -> PreviewResult | None:
        return self._result

    @property
    def result_profile(self) -> str:
        """Name of the profile the displayed figure was built with."""
        return self._result_profile or self.profile_combo.currentText()

    def _install_figure(self, figure: Figure) -> None:
        """Swap the displayed figure, replacing canvas and toolbar with it."""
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

    def show_result(self, result: PreviewResult, profile_name: str = "") -> None:
        """Adopt a figure built off-thread and report its notes and warnings.

        ``profile_name`` is the profile the figure was actually *built* with,
        remembered so that saving later cannot pair these lines and fonts with
        a different profile's DPI just because the combo box has moved since.
        """
        self._result = result
        self._result_profile = profile_name or self.profile_combo.currentText()
        self._install_figure(result.figure)
        self.save_button.setEnabled(True)

        lines: list[str] = [f"{result.curve_count} curves"]
        lines += [f"· {note}" for note in result.notes]
        lines += [f"⚠ {warning}" for warning in result.warnings]
        self.notes_label.setText("\n".join(lines))
        self.notes_label.setProperty(
            "state", "warning" if result.warnings else "neutral"
        )
        self.notes_label.style().unpolish(self.notes_label)
        self.notes_label.style().polish(self.notes_label)

    def _show_empty(self, text: str) -> None:
        """Replace the canvas with a placeholder, and forget the last result.

        Both halves matter.  It used to call ``self.figure.clear()`` on the
        figure it had *adopted from the result*, while leaving ``_result``
        pointing at that now-blank figure — so Save PNG… stayed enabled, wrote
        a picture of this sentence, and logged Saved as if it were data.
        """
        self._result = None
        self._result_profile = ""
        self.save_button.setEnabled(False)
        figure = Figure(figsize=(7, 5), dpi=100, layout="constrained")
        axes = figure.add_subplot(111)
        axes.text(
            0.5, 0.5, text,
            ha="center", va="center", transform=axes.transAxes, color="#667085",
        )
        axes.set_xticks([])
        axes.set_yticks([])
        for spine in axes.spines.values():
            spine.set_visible(False)
        self._install_figure(figure)
        self.notes_label.setText(text)

    def save_figure(self, path: Path, dpi: int) -> Path:
        self.figure.savefig(path, dpi=dpi, facecolor="white")
        return path
