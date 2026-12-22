"""End-to-end behavior for the native PDF workbench."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "QtAgg")

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QWidget  # noqa: E402

from xbench_app.pdf_reports import ReportFormat  # noqa: E402
from xbench_app.pdf_workbench import PdfWorkbenchWindow  # noqa: E402
from xbench_app.pdf_workbench_loader import PdfWorkbenchState, load_pdf_inputs  # noqa: E402
from xbench_core.kinds import DataKind  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def pump(qapp, seconds: float = 5.0, until=None) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qapp.processEvents()
        if until is None or until():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(until is None or until())


def sample_tree(root: Path) -> Path:
    root.mkdir(parents=True)
    rows = "\n".join(f"{i / 10:.2f} {1 + i / 20:.3f}" for i in range(30))
    (root / "S1-qmax20.sq").write_text(rows + "\n", encoding="utf-8")
    (root / "S1-qmax20.gr").write_text(rows + "\n", encoding="utf-8")
    (root / "broken-qmax20.fgr").write_text("1 2 3\n", encoding="utf-8")
    (root / "not-pdf.xy").write_text(rows + "\n", encoding="utf-8")
    return root


@pytest.fixture
def window(qapp):
    widget = PdfWorkbenchWindow()
    widget.show()
    qapp.processEvents()
    yield widget
    if not widget.is_spent:
        widget.runner.shutdown(wait=False)
    widget.close()


def test_loader_keeps_valid_files_and_contains_bad_inputs(tmp_path):
    root = sample_tree(tmp_path / "data")
    before = {path: path.read_bytes() for path in root.iterdir()}
    result = load_pdf_inputs((root,))

    assert len(result.entries) == 3
    assert len(result.items) == 2
    assert result.state is PdfWorkbenchState.PARTIAL_WARNING
    assert any("broken-qmax20.fgr" in issue for issue in result.issues)
    assert any("not-pdf.xy" in issue for issue in result.issues)
    assert {item.kind.value for item in result.items} == {"sq", "gr"}
    assert all(not curve.y.flags.writeable for item in result.items for curve in item.curves)
    assert {path: path.read_bytes() for path in root.iterdir()} == before


def test_window_has_named_accessible_native_controls(window):
    assert window.acceptDrops()
    assert window.minimumWidth() >= 1180
    assert window.minimumHeight() >= 760
    assert "QPushButton:focus" in window.styleSheet()
    for name in (
        "PdfOpenFilesButton",
        "PdfOpenFolderButton",
        "PdfClearButton",
        "PdfExportButton",
        "PdfOriginExportButton",
        "PdfInventoryTable",
        "PdfInspector",
        "PdfActivityLog",
    ):
        child = window.findChild(QWidget, name)
        assert child is not None, name
        assert child.accessibleName(), name


def test_load_select_plot_range_and_clear(qapp, window, tmp_path):
    window.start_load((sample_tree(tmp_path / "data"),))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 3)

    assert window.state is PdfWorkbenchState.PARTIAL_WARNING
    assert len(window.plot_panel.q_axes.lines) >= 2
    assert len(window.plot_panel.r_axes.lines) >= 2
    window.plot_panel.mode_combo.setCurrentText("stack")
    window.plot_panel.set_r_range(0.5, 2.0)
    assert window.plot_panel.r_axes.get_xlim() == pytest.approx((0.5, 2.0))

    window.clear()
    assert window.model.rowCount() == 0
    assert window.state is PdfWorkbenchState.EMPTY
    assert not window.findChild(QPushButton, "PdfExportButton").isEnabled()


def test_visibility_check_updates_selected_payload(qapp, window, tmp_path):
    window.start_load((sample_tree(tmp_path / "data"),))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 3)
    sq_row = next(
        row
        for row in range(window.model.rowCount())
        if window.model.data(window.model.index(row, 3)) == "sq"
    )
    q_index = window.model.index(sq_row, 0)

    changed = window.model.setData(
        q_index, Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole
    )
    assert changed
    qapp.processEvents()

    assert len(window.plot_panel.payload.items) == 1


def test_inventory_defaults_to_sample_name_grouping(qapp, window, tmp_path):
    """Given mixed sample files; When loaded; Then the inventory groups by sample."""
    root = tmp_path / "samples"
    root.mkdir()
    rows = "1 1\n2 2\n"
    for name in ("Sample-B-qmax20.sq", "Sample-A-qmax20.sq", "Sample-A-qmax30.fq"):
        (root / name).write_text(rows, encoding="utf-8")

    window.start_load((root,))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 3)

    samples = [window.proxy.index(row, 2).data() for row in range(3)]
    assert samples == ["Sample-A", "Sample-A", "Sample-B"]
    assert {item.sample_id for item in window.plot_panel.payload.items} == {
        "Sample-A",
        "Sample-B",
    }


def test_clicking_sample_name_displays_the_complete_sample_group(
    qapp, window, tmp_path
):
    """Given mixed samples; When a sample name is clicked; Then its group displays."""
    root = tmp_path / "click-groups"
    root.mkdir()
    rows = "1 1\n2 2\n"
    for name in (
        "Sample-B-qmax20.sq",
        "Sample-A-qmax20.sq",
        "Sample-A-qmax30.fq",
    ):
        (root / name).write_text(rows, encoding="utf-8")
    window.start_load((root,))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 3)
    sample_index = next(
        window.proxy.index(row, 2)
        for row in range(window.proxy.rowCount())
        if window.proxy.index(row, 2).data() == "Sample-A"
    )
    window.ui.table.scrollTo(sample_index)

    QTest.mouseClick(
        window.ui.table.viewport(),
        Qt.MouseButton.LeftButton,
        pos=window.ui.table.visualRect(sample_index).center(),
    )
    qapp.processEvents()

    assert [item.sample_id for item in window.plot_panel.payload.items] == [
        "Sample-A",
        "Sample-A",
    ]
    assert {item.kind for item in window.plot_panel.payload.items} == {
        DataKind.SQ,
        DataKind.FQ,
    }


def test_clear_rejects_late_load_result(monkeypatch, qapp, window, tmp_path):
    from xbench_app import pdf_workbench as module

    real_load = module.load_pdf_inputs

    def slow_load(paths):
        time.sleep(0.15)
        return real_load(paths)

    monkeypatch.setattr(module, "load_pdf_inputs", slow_load)
    window.start_load((sample_tree(tmp_path / "data"),))
    window.clear()

    assert pump(qapp, until=lambda: not window.runner.busy)
    assert window.model.rowCount() == 0
    assert window.state is PdfWorkbenchState.EMPTY


def test_incremental_add_keeps_existing_files_without_duplicates(qapp, window, tmp_path):
    root = sample_tree(tmp_path / "data")
    window.start_load((root / "S1-qmax20.sq",))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 1)

    window.start_load((root / "S1-qmax20.gr",))

    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 2)
    assert len(window.plot_panel.payload.items) == 2


def test_only_invalid_files_never_enable_export(qapp, window, tmp_path):
    root = sample_tree(tmp_path / "data")
    window.start_load((root / "broken-qmax20.fgr",))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 1)

    assert window.state is PdfWorkbenchState.ERROR
    assert not window.ui.export.isEnabled()
@pytest.mark.parametrize(
    ("fmt", "filename"),
    [
        (ReportFormat.PNG, "current.png"),
        (ReportFormat.PPTX, "current.pptx"),
        (ReportFormat.DOCX, "current.docx"),
        (ReportFormat.HTML, "current.html"),
    ],
)
def test_direct_report_export_uses_current_selection(
    qapp, window, tmp_path, fmt, filename
):
    window.start_load((sample_tree(tmp_path / "data"),))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 3)
    target = tmp_path / filename

    window.export_to(target, fmt)

    assert pump(qapp, 20.0, until=lambda: not window.runner.busy and target.exists())
    assert target.stat().st_size > 0
    assert window.state is PdfWorkbenchState.PARTIAL_WARNING


def test_close_marks_window_spent_and_shuts_down_runner(qapp):
    window = PdfWorkbenchWindow()
    window.show()
    window.close()
    qapp.processEvents()

    assert window.is_spent
    assert window.runner.is_shutdown

def test_workbench_records_ready_and_invalid_range_screenshots(qapp, window, tmp_path):
    evidence = Path(".omo/evidence/pdf-workbench-rewrite/task-07-workbench")
    evidence.mkdir(parents=True, exist_ok=True)
    window.start_load((sample_tree(tmp_path / "data"),))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 3)
    window.resize(1440, 900)
    qapp.processEvents()
    ready = evidence / "task-07-ready.png"
    assert window.grab().save(str(ready))

    window.plot_panel.set_r_range(4.0, 2.0)
    qapp.processEvents()
    invalid = evidence / "task-07-invalid-range.png"
    assert window.grab().save(str(invalid))
    assert ready.stat().st_size > 0 and invalid.stat().st_size > 0

def test_pdf_documentation_matches_visible_workbench_contract(window):
    readme = Path("README.md").read_text(encoding="utf-8")
    guide = Path("UserGuide.md").read_text(encoding="utf-8")
    combined = readme + guide

    assert window.ui.open_files.text() == "Add files…"
    assert window.ui.open_folder.text() == "Add directory…"
    assert window.ui.export.text() == "Export report…"
    assert [action.text() for action in window.ui.export.menu().actions()] == [
        "PNG Image…",
        "PowerPoint…",
        "Word…",
        "Offline HTML…",
    ]
    for suffix in (".iq", ".sq", ".fq", ".gr", ".lorch.gr", ".fgr"):
        assert suffix in combined
    for phrase in (
        "Add files",
        "Add directory",
        "Overlay",
        "Stack",
        "PNG",
        "PowerPoint",
        "Word",
        "Offline HTML",
        "No fitting",
        "Source files preserved",
    ):
        assert phrase in combined

def test_drop_event_forwards_all_local_paths(window, tmp_path, monkeypatch):
    first = tmp_path / "first.gr"
    second = tmp_path / "second.sq"
    seen = []

    class Url:
        def __init__(self, path):
            self._path = path

        def toLocalFile(self):
            return str(self._path)

    class Mime:
        def urls(self):
            return [Url(first), Url(second)]

    class Event:
        accepted = False

        def mimeData(self):
            return Mime()

        def acceptProposedAction(self):
            self.accepted = True

    event = Event()
    monkeypatch.setattr(window, "start_load", lambda paths: seen.append(paths))

    window.dropEvent(event)

    assert event.accepted
    assert seen == [(first, second)]


def test_close_during_pending_load_ignores_late_result(monkeypatch, qapp, tmp_path):
    from xbench_app import pdf_workbench as module

    real_load = module.load_pdf_inputs

    def slow_load(paths):
        time.sleep(0.1)
        return real_load(paths)

    monkeypatch.setattr(module, "load_pdf_inputs", slow_load)
    window = PdfWorkbenchWindow()
    window.start_load((sample_tree(tmp_path / "data"),))
    window.close()

    assert pump(qapp, until=lambda: not window.runner.busy)
    assert window.is_spent
    assert window.model.rowCount() == 0

def test_origin_export_uses_current_selection(monkeypatch, qapp, window, tmp_path):
    from xbench_app import pdf_workbench as module

    seen = []

    def fake_export(payload, destination):
        seen.append(payload)
        destination.write_bytes(b"OPJU")
        return destination

    monkeypatch.setattr(module, "export_pdf_selection", fake_export)
    window.start_load((sample_tree(tmp_path / "data"),))
    assert pump(qapp, until=lambda: not window.runner.busy and window.model.rowCount() == 3)
    target = tmp_path / "selected.opju"

    window.export_to_origin(target)

    assert pump(
        qapp,
        until=lambda: (
            not window.runner.busy
            and target.exists()
            and window.state is PdfWorkbenchState.PARTIAL_WARNING
        ),
    )
    assert len(seen) == 1
    assert {item.kind.value for item in seen[0].items} == {"sq", "gr"}
    assert window.state is PdfWorkbenchState.PARTIAL_WARNING