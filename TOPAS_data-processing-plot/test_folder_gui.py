from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pandas as pd
import topas_multiphase_core as core

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication

from topas_folder_discovery import (
    DuplicateState,
    Method,
    PhaseFile,
    RecommendationReason,
    RefinementCandidate,
)
from topas_multiphase_gui import MainWindow
import topas_multiphase_gui
import topas_folder_tab


@dataclass(frozen=True, slots=True)
class FakeScanResult:
    root: Path
    candidates: tuple[RefinementCandidate, ...]
    out_files: tuple[Path, ...] = ()
    raw_files: tuple[Path, ...] = ()
    cif_files: tuple[Path, ...] = ()
    summary_files: tuple[Path, ...] = ()


def test_folder_tab_when_scan_select_and_load() -> None:
    # Given: a headless main window and a fake supplied-folder scan.
    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        candidates = build_candidates(root)
        topas_folder_tab._scan_folder = lambda path: FakeScanResult(path, candidates)
        win = MainWindow()
        win.load_and_clean = lambda: win.data_summary.setPlainText("loaded")
        tab = win.folder_tab

        # When: the root is scanned and recommendations are selected.
        tab.root_edit.setText(str(root))
        tab.scan()
        tab.select_recommended()

        # Then: all rows remain visible, eight recommendations are checked.
        assert tab.table.rowCount() == 20
        assert tab.summary.text().startswith("20 candidates")
        assert checked_rows(tab) == 8
        assert tab.batch_button.isEnabled()

        # When: a recommended Li100 ND row is selected and loaded.
        nd_row = row_for(tab, "Li100", "ND")
        tab.table.selectRow(nd_row)
        assert tab.load_button.isEnabled()
        tab.load_selected()

        # Then: existing MainWindow fields and exact HKL map are populated.
        assert win.inp_path == candidates[0].profile_inp
        assert win.xy_edit.text() == str(candidates[0].x_yobs)
        assert win.fit_edit.text() == str(candidates[0].fit)
        assert win.sample_edit.text() == "Li100"
        assert win.axis_kind == "d-spacing"
        assert sorted(win.hkl_files) == ["alpha", "beta", "gamma"]
        assert win.tabs.currentWidget() is win.clean_tab
        assert win.data_summary.toPlainText() == "loaded"


def test_folder_tab_when_empty_invalid_and_multi_select() -> None:
    # Given: a headless main window with empty and invalid scan states.
    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        topas_folder_tab._scan_folder = lambda path: FakeScanResult(path, ())
        win = MainWindow()
        tab = win.folder_tab

        # When/Then: invalid roots report inline errors.
        tab.root_edit.setText(str(root / "missing"))
        tab.scan()
        assert "Invalid folder" in tab.summary.text()
        assert not tab.load_button.isEnabled()
        assert not tab.batch_button.isEnabled()

        # When/Then: valid empty roots report a distinct empty state.
        tab.root_edit.setText(str(root))
        tab.scan()
        assert "empty" in tab.summary.text()
        assert tab.table.rowCount() == 0

        # When/Then: multi-row selection disables one-click load.
        candidates = build_candidates(root)[:2]
        topas_folder_tab._scan_folder = lambda path: FakeScanResult(path, candidates)
        tab.scan()
        selection = tab.table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        selection.select(tab.table.model().index(0, 0), flags)
        selection.select(tab.table.model().index(1, 0), flags)
        assert not tab.load_button.isEnabled()


def test_folder_tab_report_actions_write_selected_outputs() -> None:
    # Given: a scanned folder with canonical candidates and a headless report writer.
    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        destination = root / "reports"
        candidate_rows = build_candidates(root)
        topas_folder_tab._scan_folder = lambda path: FakeScanResult(path, candidate_rows)
        calls: list[tuple[Path, Path, tuple[RefinementCandidate, ...] | None]] = []

        def fake_generate(
            source: Path,
            target: Path,
            candidates: tuple[RefinementCandidate, ...] | None = None,
        ):
            calls.append((source, target, candidates))
            target.mkdir(parents=True, exist_ok=True)
            return SimpleNamespace(methods=tuple(candidates or candidate_rows)), (
                target / "report.json",
                target / "report_diagnostics.csv",
                target / "Rietveld_Report.pdf",
                target / "Rietveld_Report.xlsx",
            )

        topas_folder_tab._generate_report = fake_generate
        topas_folder_tab.QFileDialog.getExistingDirectory = lambda *args: str(destination)
        topas_folder_tab.QMessageBox.information = lambda *args: None
        win = MainWindow()
        tab = win.folder_tab
        tab.root_edit.setText(str(root))
        tab.scan()
        assert tab.generate_report_button.text() == "Generate report"
        assert tab.batch_report_button.text() == "Batch generate reports"
        assert tab.generate_report_button.isEnabled()
        assert tab.batch_report_button.isEnabled()
        assert tab.batch_originpro_button.isEnabled()

        # When: one report and the checked-candidate reports are generated.
        tab.generate_report()
        assert calls[0] == (root, destination, None)
        tab.batch_generate_reports()

        # Then: every checked canonical candidate receives an isolated directory.
        assert len(calls) == 1 + 8
        assert all(item[2] and len(item[2]) == 1 for item in calls[1:])
        assert all(item[1].is_relative_to(destination) for item in calls)


def test_originpro_bundle_keeps_merged_headers_and_import_guide() -> None:
    profile = pd.DataFrame(
        {
            "x": [1.0, 2.0],
            "Yobs": [10.0, 20.0],
            "Ycalc": [9.0, 18.0],
            "Ydiff": [1.0, 2.0],
        }
    )
    reflections = pd.DataFrame(
        {
            "phase_index": [0, 0],
            "phase": ["Li2MnO3", "Li2MnO3"],
            "2theta": [1.0, 2.0],
            "h": [1, 0],
            "k": [0, 1],
            "l": [0, 0],
        }
    )
    with TemporaryDirectory() as tmp:
        paths = core.export_originpro_bundle(
            Path(tmp), "Li100_final", profile, reflections, "2theta"
        )
        assert set(paths) == {"originpro_csv", "originpro_xlsx", "originpro_guide"}
        header = paths["originpro_csv"].read_text(encoding="utf-8-sig").splitlines()[0]
        assert header.startswith("x,Yobs,Ycalc,Ydiff,2theta (Li2MnO3),h (Li2MnO3)")
        assert paths["originpro_xlsx"].exists()
        guide = paths["originpro_guide"].read_text(encoding="utf-8")
        assert "UTF-8 encoding" in guide
        assert "2theta (deg.)" in guide


def test_main_window_originpro_action_writes_bundle() -> None:
    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        inp = root / "Li100_final.inp"
        inp.write_text("xdd Li100.xy\n", encoding="utf-8")
        win = MainWindow()
        win.inp_path = inp
        win.axis_kind = "2theta"
        win.profile = pd.DataFrame(
            {"x": [1.0, 2.0], "Yobs": [10.0, 20.0], "Ycalc": [9.0, 18.0], "Ydiff": [1.0, 2.0]}
        )
        win.reflections = pd.DataFrame(
            {"phase_index": [0], "phase": ["Li2MnO3"], "2theta": [1.0], "h": [1], "k": [0], "l": [0]}
        )
        # Both outcomes open a modal box: information when Origin automation
        # works, warning when it is unavailable (any machine without Origin).
        # An unpatched one waits forever for a click.
        box = topas_multiphase_gui.QMessageBox
        original = box.information, box.warning
        box.information = box.warning = lambda *args: None
        try:
            win.export_originpro()
        finally:
            box.information, box.warning = original
        assert (root / "Li100_XRD_OriginPro.csv").exists()
        assert (root / "Li100_XRD_OriginPro.xlsx").exists()
        assert "[ORIGIN]" in win.log.toPlainText()


def test_main_window_keeps_plot_area_expanded_and_labels_xrd_axis() -> None:
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    win.show()
    app.processEvents()

    assert win.minimumSize().width() >= 1100
    assert win.canvas.minimumSize().width() >= 480
    assert not win.analyze_splitter.childrenCollapsible()
    win.show_workflow("analyze")
    sizes = win.analyze_splitter.sizes()
    assert sizes[1] >= sizes[0]

    profile = pd.DataFrame(
        {"x": [10.0, 11.0], "Yobs": [1.0, 2.0], "Ycalc": [1.0, 2.0], "Ydiff": [0.0, 0.0]}
    )
    reflections = pd.DataFrame(
        columns=["phase_index", "phase", "plot_x"],
    )
    figure = core.make_rietveld_figure(profile, reflections, axis_kind="2theta")
    assert figure.axes[0].get_xlabel() == "2theta (deg.)"
    figure.clear()


def test_folder_scan_layout_and_real_axis_detection() -> None:
    app = QApplication.instance() or QApplication([])
    xrd_inp = Path(
        "tests/fixtures/rietveld"
    ) / "02_XRD_Final/Li100/Li100_final_errors.inp"
    if xrd_inp.is_file():
        assert core.detect_axis_kind(xrd_inp) == "2theta"
    else:
        with TemporaryDirectory() as example:
            xrd_inp = Path(example) / "example.inp"
            xrd_inp.write_text("xdd example.xy\nstart_X 5\nfinish_X 90\n", encoding="utf-8")
            assert core.detect_axis_kind(xrd_inp) == "2theta"

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        win = MainWindow()
        win.show()
        win.tabs.setCurrentWidget(win.folder_tab)
        win.folder_tab._set_candidates(build_candidates(root))
        app.processEvents()
        tab = win.folder_tab

        assert not tab.table.horizontalScrollBar().isVisible()
        assert all(
            button.width() >= button.sizeHint().width()
            for button in (
                tab.select_button,
                tab.load_button,
                tab.batch_button,
                tab.batch_merged_button,
                tab.generate_report_button,
                tab.batch_report_button,
            )
        )
        tab.root_edit.setText(str(root))
        assert tab.root_edit.toolTip() == str(root)


def test_phase_labels_use_compact_margin_and_preserve_hkl_colors() -> None:
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    profile = pd.DataFrame(
        {"x": [1.0, 2.0, 3.0], "Yobs": [3.0, 4.0, 3.5], "Ycalc": [3.0, 4.0, 3.5], "Ydiff": [0.0, 0.0, 0.0]}
    )
    reflections = pd.DataFrame(
        {
            "phase_index": [0, 1, 2],
            "phase": ["Li2MnO3", "LiNi0.33Co0.33Mn0.33O2", "LiMn2O4"],
            "plot_x": [1.2, 1.8, 2.4],
        }
    )
    figure = core.make_rietveld_figure(profile, reflections, axis_kind="2theta")
    labels = {text.get_text() for text in figure.axes[0].texts}
    assert "NMC111" in labels
    assert "LiNi0.33Co0.33Mn0.33O2" not in labels
    assert any(text.get_position()[0] > 1.0 for text in figure.axes[0].texts)

    win.canvas.set_external_figure(figure)
    source_collections = figure.axes[0].collections
    target_collections = win.canvas.figure.axes[0].collections
    assert len(target_collections) == len(source_collections)
    for source, target in zip(source_collections, target_collections):
        assert source.get_segments()
        assert target.get_segments()
        assert (source.get_colors() == target.get_colors()).all()
    figure.clear()


def build_candidates(root: Path) -> tuple[RefinementCandidate, ...]:
    rows: list[RefinementCandidate] = []
    samples = ["Li100", "Li110", "Li120", "Li130"]
    for sample in samples:
        rows.append(candidate(root, sample, Method.ND, True, DuplicateState.UNIQUE))
        rows.append(candidate(root, sample, Method.XRD, True, DuplicateState.UNIQUE))
        rows.append(candidate(root, sample, Method.ND, False, DuplicateState.UNIQUE))
        rows.append(candidate(root, sample, Method.XRD, False, DuplicateState.UNIQUE))
        rows.append(candidate(root, sample, Method.XRD, False, DuplicateState.DUPLICATE))
    return tuple(rows)


def candidate(
    root: Path,
    sample: str,
    method: Method,
    recommended: bool,
    duplicate: DuplicateState,
) -> RefinementCandidate:
    folder = root / method.value / sample
    folder.mkdir(parents=True, exist_ok=True)
    inp = folder / f"{sample}_{method.value}.inp"
    inp.write_text(
        "\n".join(
            [
                "' x-axis is already d-spacing",
                "str",
                ' phase_name "alpha"',
                "str",
                ' phase_name "beta"',
                "str",
                ' phase_name "gamma"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    xy = folder / f"{inp.stem}_X_Yobs.xy"
    fit = folder / f"{inp.stem}_Yobs_Ycalc_and_Difference.txt"
    xy.write_text("1 10\n2 12\n", encoding="utf-8")
    fit.write_text("10 9 1\n12 11 1\n", encoding="utf-8")
    phase_files = tuple(
        PhaseFile(name, (folder / f"{name}.txt").relative_to(root), True)
        for name in ("alpha", "beta", "gamma")
    )
    for phase in phase_files:
        (root / phase.relative_path).write_text("1 1 1 1 1 1 1\n", encoding="utf-8")
    return RefinementCandidate(
        root=root,
        relative_inp=inp.relative_to(root),
        profile_inp=inp,
        x_yobs=xy,
        fit=fit,
        sample=sample,
        method=method,
        variant=method.value,
        phase_files=phase_files,
        duplicate_identity=inp.stem,
        duplicate_state=duplicate,
        canonical_relative_inp=inp.relative_to(root),
        recommendation_reason=(
            RecommendationReason.BEST_CANONICAL
            if recommended
            else RecommendationReason.UNKNOWN_OR_INCOMPLETE
        ),
        is_recommended=recommended,
    )


def checked_rows(tab: topas_folder_tab.FolderScanTab) -> int:
    return sum(
        1
        for row in range(tab.table.rowCount())
        if tab.table.item(row, 0).checkState() == Qt.CheckState.Checked
    )


def row_for(tab: topas_folder_tab.FolderScanTab, sample: str, method: str) -> int:
    for row in range(tab.table.rowCount()):
        if tab.table.item(row, 2).text() == sample and tab.table.item(row, 3).text() == method:
            return row
    raise AssertionError(f"{sample} {method} row not found")


if __name__ == "__main__":
    test_folder_tab_when_scan_select_and_load()
    test_folder_tab_when_empty_invalid_and_multi_select()
    print("folder GUI tests passed")
