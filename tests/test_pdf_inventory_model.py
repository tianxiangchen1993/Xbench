"""PDF inventory model and table-view contract tests."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Final

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QTableView, QTreeWidget  # noqa: E402

from xbench_app.theme import LIGHT, stylesheet  # noqa: E402
from xbench_core.discovery import FoundFile  # noqa: E402
from xbench_core.kinds import DataKind, Technique  # noqa: E402
from xbench_core.pdf_discovery import PdfDiscoveredPath, PdfDiscoveryResult  # noqa: E402

LONG_CJK_PATH: Final = Path("C:/data/Sample-α/Extended Unicode path/Sample-qmax20.lorch.gr")


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(stylesheet())
    yield app


def found(path: Path, kind: DataKind, sample: str = "Sample Å") -> FoundFile:
    return FoundFile(path=path, kind=kind, sample_id=sample, qmax=20.0, lorch=False)


class TestBaselineContracts:
    def test_theme_selection_and_focus_tokens_render_on_existing_widgets(self, qapp):
        """Given current tokens, when QSS is applied, then selection/focus selectors render."""
        qss = stylesheet(LIGHT)
        qapp.setStyleSheet(qss)
        line = QLineEdit()
        tree = QTreeWidget()
        line.show()
        tree.show()
        qapp.processEvents()

        assert LIGHT.surface_selection in qss
        assert LIGHT.state_focus in qss
        assert "selection-background-color" in qss
        assert "QLineEdit:focus" in qss
        assert "QTableView:focus" in qss
        assert "QTableView::item:selected" in qss
        assert line.styleSheet() == ""
        line.close()
        tree.close()

    def test_core_found_file_and_pdf_discovery_result_are_stable(self):
        """Given current core data, when rows are staged, then PDF facts are immutable."""
        source = found(LONG_CJK_PATH, DataKind.GR_LORCH)
        result = PdfDiscoveryResult((PdfDiscoveredPath(source.path, source.kind),), ())

        assert source.relative_label == "Sample-qmax20.lorch.gr"
        assert source.technique == Technique.TOTAL_SCATTERING
        assert result.accepted[0].kind == DataKind.GR_LORCH
        assert result.rejected == ()


class TestPdfInventoryModel:
    def test_displays_accessible_roles_and_tooltips_when_loaded(self):
        """Given PDF rows, when displayed, then accessible text and tooltips are meaningful."""
        from xbench_app.pdf_inventory_model import (
            STATUS_ROLE,
            PdfInventoryColumn,
            PdfInventoryModel,
            PdfInventoryReadState,
            PdfInventoryRow,
            PdfInventoryStatus,
        )

        row = PdfInventoryRow.from_found_file(
            found(LONG_CJK_PATH, DataKind.GR_LORCH),
            PdfInventoryReadState(128, PdfInventoryStatus.READY, "Read complete"),
        )
        model = PdfInventoryModel((row,))

        status_index = model.index(0, PdfInventoryColumn.ROWS_STATUS)
        path_index = model.index(0, PdfInventoryColumn.PATH)

        assert model.data(status_index, Qt.ItemDataRole.DisplayRole) == "128 row · ready"
        assert model.data(status_index, STATUS_ROLE) == "ready"
        assert "Read complete" in model.data(status_index, Qt.ItemDataRole.ToolTipRole)
        assert "Sample Å" in model.data(path_index, Qt.ItemDataRole.AccessibleTextRole)

    def test_check_role_toggles_visibility_without_changing_identity(self):
        """Given one visible row, when Space toggles it, then identity stays stable."""
        from xbench_app.pdf_inventory_model import (
            IDENTITY_ROLE,
            PdfInventoryColumn,
            PdfInventoryModel,
            PdfInventoryRow,
        )

        row = PdfInventoryRow.from_found_file(found(Path("S-qmax20.gr"), DataKind.GR))
        model = PdfInventoryModel((row,))
        index = model.index(0, PdfInventoryColumn.VISIBILITY)
        identity = model.data(index, IDENTITY_ROLE)

        assert model.data(index, Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        assert model.flags(index) & Qt.ItemFlag.ItemIsUserCheckable
        assert model.setData(index, Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
        assert model.data(index, Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
        assert model.data(index, IDENTITY_ROLE) == identity

    def test_rejects_non_pdf_found_files_without_resetting_existing_rows(self):
        """Given a loaded model, when XRD enters the boundary, then no reset leaks out."""
        from xbench_app.pdf_inventory_model import (
            PdfInventoryKindError,
            PdfInventoryModel,
        )

        model = PdfInventoryModel.from_found_files((found(Path("S-qmax20.gr"), DataKind.GR),))
        resets: list[bool] = []
        model.modelReset.connect(lambda: resets.append(True))

        with pytest.raises(PdfInventoryKindError):
            model.replace_found_files(
                (
                    found(Path("S-qmax20.gr"), DataKind.GR),
                    found(Path("xrd.xye"), DataKind.XYE),
                )
            )

        assert model.rowCount() == 1
        assert resets == []

    def test_proxy_sorts_numeric_columns_with_stable_identity_ties(self):
        """Given mixed Qmax values, when sorted, then numbers sort before missing values."""
        from xbench_app.pdf_inventory_model import (
            PdfInventoryColumn,
            PdfInventoryModel,
            PdfInventoryProxyModel,
            PdfInventoryRow,
        )

        rows = (
            PdfInventoryRow.from_found_file(found(Path("b-qmax20.gr"), DataKind.GR)),
            PdfInventoryRow.from_found_file(
                FoundFile(Path("missing.gr"), DataKind.GR, "S", None)
            ),
            PdfInventoryRow.from_found_file(found(Path("a-qmax20.fq"), DataKind.FQ)),
        )
        model = PdfInventoryModel(rows)
        proxy = PdfInventoryProxyModel()
        proxy.setSourceModel(model)
        proxy.sort(PdfInventoryColumn.QMAX, Qt.SortOrder.AscendingOrder)

        assert [proxy.data(proxy.index(row, PdfInventoryColumn.FILE)) for row in range(3)] == [
            "a-qmax20.fq",
            "b-qmax20.gr",
            "missing.gr",
        ]

    def test_qtableview_handles_10k_rows_without_cell_widgets(self, qapp):
        """Given 10k rows, when sorted in a real view, then no cell widgets are created."""
        from xbench_app.pdf_inventory_model import (
            PdfInventoryColumn,
            PdfInventoryModel,
            PdfInventoryProxyModel,
            PdfInventoryRow,
        )

        rows = tuple(
            PdfInventoryRow.from_found_file(
                FoundFile(
                    Path(f"S{i:05d}-qmax{10 + i % 40}.gr"),
                    DataKind.GR,
                    f"S{i:05d}",
                    i % 40,
                )
            )
            for i in range(10_000)
        )
        started = time.perf_counter()
        model = PdfInventoryModel(rows)
        proxy = PdfInventoryProxyModel()
        proxy.setSourceModel(model)
        view = QTableView()
        view.setModel(proxy)
        proxy.sort(PdfInventoryColumn.QMAX, Qt.SortOrder.DescendingOrder)
        qapp.processEvents()
        elapsed = time.perf_counter() - started

        assert proxy.rowCount() == 10_000
        assert view.indexWidget(proxy.index(0, PdfInventoryColumn.FILE)) is None
        assert elapsed < 2.5
        view.close()

def test_proxy_preserves_checked_rows_and_identity_across_sorts_and_reset(qapp):
    from PySide6.QtCore import QPersistentModelIndex
    from xbench_app.pdf_inventory_model import (
        PdfInventoryColumn, PdfInventoryModel, PdfInventoryProxyModel, PdfInventoryRow,
    )

    rows = [PdfInventoryRow.from_found_file(found(Path(name), DataKind.GR))
            for name in ("b.gr", "a.gr", "c.gr")]
    model = PdfInventoryModel(rows)
    proxy = PdfInventoryProxyModel()
    proxy.setSourceModel(model)
    field = PdfInventoryColumn.FILE
    pinned = QPersistentModelIndex(proxy.index(0, field))
    proxy.sort(field, Qt.SortOrder.AscendingOrder)
    assert pinned.row() == 1 and pinned.data() == "b.gr"
    assert proxy.setData(proxy.index(1, 0), Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
    assert model.data(model.index(0, 0), Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
    proxy.sort(PdfInventoryColumn.VISIBILITY, Qt.SortOrder.DescendingOrder)
    assert pinned.row() == 0
    for idx in range(model.rowCount()):
        original = model.index(idx, field)
        assert proxy.mapToSource(proxy.mapFromSource(original)) == original
    proxy.sort(field, Qt.SortOrder.DescendingOrder)
    model.replace_rows(rows[:2])
    assert not pinned.isValid()
    assert proxy.rowCount() == 2
    assert proxy.index(0, field).data() == "b.gr"
    model.replace_rows([])
    assert proxy.rowCount() == 0
