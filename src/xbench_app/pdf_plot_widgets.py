"""Small Qt widget helpers for the native PDF plot panel."""

from __future__ import annotations

from typing import assert_never

from PySide6.QtWidgets import QDoubleSpinBox, QPushButton

from .pdf_plot_models import PdfPlotVisualState

__all__ = ["make_button", "make_spin", "state_property"]


def make_spin(name: str, value: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setObjectName(name)
    spin.setAccessibleName(name)
    spin.setRange(-1_000_000.0, 1_000_000.0)
    spin.setDecimals(3)
    spin.setValue(value)
    return spin


def make_button(text: str, name: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(name)
    button.setAccessibleName(name)
    return button


def state_property(state: PdfPlotVisualState) -> str:
    match state:
        case PdfPlotVisualState.READY:
            return "success"
        case PdfPlotVisualState.PARTIAL_WARNING:
            return "warning"
        case PdfPlotVisualState.ERROR:
            return "error"
        case PdfPlotVisualState.EMPTY | PdfPlotVisualState.LOADING:
            return "neutral"
        case unreachable:
            assert_never(unreachable)