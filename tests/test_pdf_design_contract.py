"""Behavioral design-contract assertions for the native PDF workbench.

Replaces brittle prose string-matching on DESIGN.md with executable checks
against xbench_app and xbench_core modules.
"""

from __future__ import annotations

import os
from typing import Final

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from xbench_core.kinds import DataKind

REQUIRED_STATES: Final[frozenset[str]] = frozenset(
    {"empty", "ready", "busy", "warning", "error", "complete", "paused", "cancelled"}
)


def test_pdf_inventory_uses_model_view_and_state_vocabulary() -> None:
    """Enforce QAbstractTableModel inventory, column schema, and full state vocabulary."""
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QAbstractTableModel

    from xbench_app.pdf_inventory_model import (
        PdfInventoryColumn,
        PdfInventoryModel,
        PdfInventoryStatus,
    )

    assert issubclass(PdfInventoryModel, QAbstractTableModel)
    assert {status.value for status in PdfInventoryStatus} == REQUIRED_STATES
    assert [col.name for col in PdfInventoryColumn] == [
        "VISIBILITY",
        "FILE",
        "SAMPLE",
        "KIND",
        "QMAX",
        "ROWS_STATUS",
        "PATH",
    ]


def test_pdf_plot_pages_define_six_ordered_suffix_tabs() -> None:
    """Verify the six fixed native plot pages match exact PDF suffix order."""
    pytest.importorskip("PySide6")
    pytest.importorskip("matplotlib")

    from xbench_app.pdf_plot_pages import PDF_PLOT_PAGE_SPECS

    assert [spec.kind for spec in PDF_PLOT_PAGE_SPECS] == [
        DataKind.IQ,
        DataKind.SQ,
        DataKind.FQ,
        DataKind.GR,
        DataKind.GR_LORCH,
        DataKind.FGR,
    ]
    assert len({spec.canvas_name for spec in PDF_PLOT_PAGE_SPECS}) == 6


def test_pdf_workbench_ui_exposes_native_table_view_and_exports() -> None:
    """Verify PdfWorkbenchUi defines QTableView (not QTableWidget) and required controls."""
    pytest.importorskip("PySide6")
    pytest.importorskip("matplotlib")
    from dataclasses import fields
    from PySide6.QtWidgets import QTableView

    from xbench_app.pdf_workbench_ui import PdfWorkbenchUi

    ui_fields = {f.name: f.type for f in fields(PdfWorkbenchUi)}
    for required in (
        "open_files",
        "open_folder",
        "clear",
        "export",
        "export_origin",
        "table",
        "inspector",
        "activity",
        "summary",
    ):
        assert required in ui_fields
    assert PdfWorkbenchUi.__dataclass_fields__["table"].type in (QTableView, "QTableView")
