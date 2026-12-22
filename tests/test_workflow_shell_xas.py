"""WorkflowShell + XAS Profile — offscreen End-to-end (reuse test_app_gui.py test approach).

Exercise the JobRunner background scan/Preview/Export, instead of calling handler, to
detect"incorrect signal wiring""disabled buttons""missing outputs"and other runtime issues.
"""

from __future__ import annotations

import csv
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "QtAgg")

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

from PySide6.QtWidgets import QApplication  # noqa: E402

from xbench_app.workflow.profiles.xas import XAS_PROFILE  # noqa: E402
from xbench_app.workflow.shell import WorkflowShell  # noqa: E402
from xbench_app.workflow.state import Step, StepState  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    # Session memory must not leak between tests, or reach a machine's real
    # %LOCALAPPDATA% while the suite runs.
    monkeypatch.setattr(
        "xbench_app.workflow.shell.load_workbench", lambda key, base_dir=None: {}
    )
    saved: dict[str, dict] = {}
    monkeypatch.setattr(
        "xbench_app.workflow.shell.save_workbench",
        lambda key, values, base_dir=None: saved.__setitem__(key, values),
    )
    win = WorkflowShell(XAS_PROFILE)
    win.show()
    qapp.processEvents()
    yield win
    win.runner.shutdown()
    win.close()


def pump(qapp, seconds: float = 8.0, until=None) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qapp.processEvents()
        if until is None or until():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(until is None or until())


def _finished(window, step: Step) -> bool:
    return window.workflow.status(step) != StepState.IN_PROGRESS


def build_xas_tree(root: Path) -> Path:
    """One sample with two plottable XAS kinds — enough to drive every step."""
    root.mkdir(parents=True, exist_ok=True)
    energies = "\n".join(f"{7100 + i} {i * 0.01:.4f}" for i in range(60))
    (root / "SampleA.nor").write_text(energies + "\n", encoding="utf-8")
    chi = "\n".join(f"{i * 0.05:.3f} {(i % 7) * 0.02:.4f}" for i in range(60))
    (root / "SampleA.chik3").write_text(chi + "\n", encoding="utf-8")
    return root


def add_wavelet_file(sample_dir: Path) -> None:
    """A ``wt_marked_MULTIPLE.txt`` shaped like a real Athena/XAFS-Software
    export, under a ``WT`` subfolder — the layout the bug report was filed
    against (``…\\Cu_10-13\\Cu_10-13\\WT\\wt_marked_MULTIPLE.txt``)."""
    wt_dir = sample_dir / "WT"
    wt_dir.mkdir(parents=True, exist_ok=True)
    k = [0.0, 1.0, 2.0, 3.0]
    r = [0.0, 1.0, 2.0]
    lines = [
        "# WT.Parameters: columns=2; wavelet=Morlet; k_weight=2; sigma=1; eta=5; n_order=0",
        "# k R sample",
    ]
    for rv in r:
        for kv in k:
            lines.append(f"{kv:.4f} {rv:.4f} {(kv * rv + 1):.6f}")
    (wt_dir / "wt_marked_MULTIPLE.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestFreeNavigation:
    """standard §2.1: Allow step navigation, Gate only primary actions."""

    def test_every_step_is_clickable_before_anything_is_done(self, window):
        for row in range(window.rail.count()):
            window.rail.setCurrentRow(row)
            assert window.stack.currentIndex() == row

    def test_badges_start_not_started(self, window):
        for step in Step:
            assert window.workflow.status(step) is StepState.NOT_STARTED


class TestCtrlEnterTriggersThePrimaryAction:
    """standard §3: Primary action for each step, Ctrl+Enter Trigger."""

    def test_maps_each_always_enabled_step_to_its_own_primary_button(
        self, window, monkeypatch
    ):
        monkeypatch.setattr(
            "PySide6.QtWidgets.QFileDialog.getExistingDirectory", lambda *a, **k: ""
        )
        expected = [window.step1.browse_button, window.step2.browse_button]
        for index, button in enumerate(expected):
            window.stack.setCurrentIndex(index)
            clicked = []
            button.clicked.connect(lambda _=False, b=button, c=clicked: c.append(b))
            window._trigger_current_primary_action()
            assert clicked == [button]

    def test_disabled_primary_button_does_not_fire(self, window):
        window.stack.setCurrentIndex(2)  # Step 3: No data folder selected, Disable scan
        assert window.step3.scan_button.isEnabled() is False
        fired = []
        window.step3.scan_requested.connect(lambda: fired.append(True))
        window._trigger_current_primary_action()
        assert fired == []

    def test_reaches_scan_preview_and_export_once_each_becomes_enabled(
        self, qapp, window, tmp_path
    ):
        data_dir = build_xas_tree(tmp_path / "data")
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(tmp_path / "out"))

        window.stack.setCurrentIndex(2)
        window._trigger_current_primary_action()  # Ctrl+Enter Trigger scan
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))
        assert window.workflow.status(Step.SCAN) is StepState.DONE

        _select_row(window, lambda row: True)
        window.stack.setCurrentIndex(3)
        window._trigger_current_primary_action()  # Ctrl+Enter Generate preview
        assert pump(qapp, until=lambda: _finished(window, Step.PARAMS))
        assert window.workflow.status(Step.PARAMS) is StepState.DONE

        window.stack.setCurrentIndex(4)
        window._trigger_current_primary_action()  # Ctrl+Enter Run export
        assert pump(qapp, until=lambda: _finished(window, Step.EXPORT))
        assert window.workflow.status(Step.EXPORT) is StepState.DONE


class TestGatingIsHonest:
    def test_scan_disabled_reason_matches_the_disabled_button(self, window):
        assert window.step3.scan_button.isEnabled() is False
        assert "Step 1" in window.step3.scan_button.toolTip()

    def test_preview_disabled_before_a_selection(self, window):
        assert window.step4.preview_button.isEnabled() is False

    def test_export_disabled_before_a_selection(self, window):
        assert window.step5.export_button.isEnabled() is False


class TestFullFlow:
    def test_scan_select_preview_export_writes_real_files(self, qapp, window, tmp_path):
        data_dir = build_xas_tree(tmp_path / "data")
        output_dir = tmp_path / "out"

        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        assert window.workflow.readiness.data_folder_valid is True
        assert window.step2.folder_text() == str(data_dir / "XBench-Output")
        window.step2.set_folder(str(output_dir))

        assert window.step3.scan_button.isEnabled() is True
        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))
        assert window.workflow.status(Step.SCAN) is StepState.DONE
        assert window.step3.model.rowCount() == 2  # .nor + .chik3

        index = window.step3.model.index(0, 1)
        window.step3.table.setCurrentIndex(index)
        assert window.step3.current_sample_id() == "SampleA"
        assert window.step3.checked_sample_ids() == {"SampleA"}

        assert window.step4.preview_button.isEnabled() is True
        window.step4.preview_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.PARAMS))
        assert window.workflow.status(Step.PARAMS) is StepState.DONE
        assert window.step4.result is not None
        assert window.step4.result.curve_count == 1
        assert "Sample SampleA" in window.step4.chips_label.text()
        assert "DPI 600" in window.step4.chips_label.text()

        assert "png" in window.step5.selected_products()
        window.step5.export_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.EXPORT))
        assert window.workflow.status(Step.EXPORT) is StepState.DONE

        figures = list((output_dir / "XAS" / "figures").glob("*.png"))
        assert len(figures) == 2  # one sample × two data types

        manifest = output_dir / "XAS" / "manifest.csv"
        assert manifest.is_file()
        rows = list(csv.DictReader(manifest.open(encoding="utf-8")))
        assert len(rows) == 2
        assert all(row["source_sha256"] for row in rows)

    def test_failed_row_in_the_result_list_carries_a_real_reason(self, qapp, window, tmp_path):
        data_dir = build_xas_tree(tmp_path / "data")
        # A file that classifies as XAS but fails to parse — a real per-item
        # failure, not a made-up one — so its result row must say why.
        (data_dir / "SampleA.chir_mag").write_text("not,numeric,data\n", encoding="utf-8")
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(tmp_path / "out"))
        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))

        window.step5.export_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.EXPORT))

        table = window.step5.result_table
        failed_reasons = [
            table.item(row, 3).text()
            for row in range(table.rowCount())
            if table.item(row, 2).text() == "Failed"
        ]
        assert failed_reasons  # at least one real failure happened
        assert all(reason.strip() for reason in failed_reasons)  # never blank

    def test_data_folder_change_after_scan_invalidates_downstream(self, qapp, window, tmp_path):
        data_dir = build_xas_tree(tmp_path / "data")
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step3.scan_button.click()
        pump(qapp, until=lambda: window.workflow.status(Step.SCAN) != StepState.IN_PROGRESS)
        window.workflow.set_status(Step.PARAMS, StepState.DONE)
        window.workflow.set_status(Step.EXPORT, StepState.DONE)

        other_dir = tmp_path / "data2"
        other_dir.mkdir()
        window.step1.set_folder(str(other_dir))
        window._on_data_folder_committed(str(other_dir))

        assert window.workflow.status(Step.PARAMS) is StepState.STALE
        assert window.workflow.status(Step.EXPORT) is StepState.STALE

    def test_data_folder_change_clears_the_table_not_just_its_summary_text(
        self, qapp, window, tmp_path
    ):
        """Regression case: After changing data folders the③step must clear its table,
        checked_sample_ids() still populated,⑤ can incorrectly allow,points“Start export”because
        self._inventory is None no action occurs —— without a visible message."""
        data_dir = build_xas_tree(tmp_path / "data")
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(tmp_path / "out"))
        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))
        assert window.step3.model.rowCount() == 2
        assert window.step3.checked_sample_ids() == {"SampleA"}

        other_dir = tmp_path / "data2"
        other_dir.mkdir()
        window.step1.set_folder(str(other_dir))
        window._on_data_folder_committed(str(other_dir))

        assert window.step3.model.rowCount() == 0
        assert window.step3.checked_sample_ids() == set()
        assert window._inventory is None
        assert window.step5.export_button.isEnabled() is False
        assert "Step 3" in (window.workflow.gate_reason(Step.EXPORT) or "")

    def test_export_click_after_folder_change_is_a_true_no_op_not_a_silent_one(
        self, qapp, window, tmp_path
    ):
        """Even invoking (a disabled)button, must not report success."""
        data_dir = build_xas_tree(tmp_path / "data")
        output_dir = tmp_path / "out"
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(output_dir))
        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))

        other_dir = tmp_path / "data2"
        other_dir.mkdir()
        window.step1.set_folder(str(other_dir))
        window._on_data_folder_committed(str(other_dir))

        window._start_export()  # bypass the (now-disabled) button directly
        assert pump(qapp, seconds=0.5)
        assert window.workflow.status(Step.EXPORT) is not StepState.DONE
        assert not (output_dir / "XAS" / "figures").exists()


class TestInvalidationPropagation:
    """standard §4 of ``⤼``: Change②Output directory / ④Parameters / ③selected items, invalidate
    downstream badges“Out of date”, Avoid stale results."""

    def test_output_folder_change_stales_export_only(self, window, tmp_path):
        window.workflow.set_status(Step.PARAMS, StepState.DONE)
        window.workflow.set_status(Step.EXPORT, StepState.DONE)
        window.step2.set_folder(str(tmp_path / "somewhere_new"))
        assert window.workflow.status(Step.PARAMS) is StepState.DONE  # Preview unchanged
        assert window.workflow.status(Step.EXPORT) is StepState.STALE

    def test_param_change_stales_preview_and_export(self, window):
        window.workflow.set_status(Step.PARAMS, StepState.DONE)
        window.workflow.set_status(Step.EXPORT, StepState.DONE)
        window.step4._field_widgets["dpi"].setValue(150)
        assert window.workflow.status(Step.PARAMS) is StepState.STALE
        assert window.workflow.status(Step.EXPORT) is StepState.STALE

    def test_checking_a_different_sample_stales_export_only(
        self, qapp, window, tmp_path
    ):
        data_dir = build_xas_tree(tmp_path / "data")
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))
        window.workflow.set_status(Step.PARAMS, StepState.DONE)
        window.workflow.set_status(Step.EXPORT, StepState.DONE)

        window.step3._set_all_checked(False)
        assert window.workflow.status(Step.PARAMS) is StepState.DONE
        assert window.workflow.status(Step.EXPORT) is StepState.STALE

    def test_a_change_before_anything_ran_touches_nothing(self, window, tmp_path):
        # NOT_STARTED must stay NOT_STARTED, not flip to STALE, on every keystroke.
        window.step2.set_folder(str(tmp_path / "out"))
        assert window.workflow.status(Step.PARAMS) is StepState.NOT_STARTED
        assert window.workflow.status(Step.EXPORT) is StepState.NOT_STARTED


def _select_row(window, predicate) -> None:
    model = window.step3.model
    row_index = next(i for i, row in enumerate(model.rows) if predicate(row))
    window.step3.table.setCurrentIndex(model.index(row_index, 1))


class TestWaveletFlow:
    """Regression: wt_marked_MULTIPLE.txt Previously marked“Preview unavailable/Export”, Incorrect sample ID
    generic "wt_MULTIPLE" instead of the sample ID —— Cover both cases."""

    def test_wavelet_file_is_checkable_not_flagged_unsupported(self, qapp, window, tmp_path):
        data_dir = tmp_path / "data"
        add_wavelet_file(data_dir / "Cu_10-13" / "Cu_10-13")
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(tmp_path / "out"))

        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))

        wavelet_rows = [r for r in window.step3.model.rows if r.found.kind.value == "wavelet"]
        assert len(wavelet_rows) == 1
        wavelet_row = wavelet_rows[0]
        assert wavelet_row.sample_id == "Cu_10-13"
        assert wavelet_row.checkable is True
        assert wavelet_row.checked is True
        assert wavelet_row.status == "Ready"
        assert "Unsupported" not in wavelet_row.reason

    def test_wavelet_and_sample_data_share_one_group(self, qapp, window, tmp_path):
        data_dir = tmp_path / "data"
        sample_dir = data_dir / "SampleA"
        build_xas_tree(sample_dir)  # SampleA.nor / SampleA.chik3, directly under sample_dir
        add_wavelet_file(sample_dir)  # sample_dir/WT/wt_marked_MULTIPLE.txt
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(tmp_path / "out"))

        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))

        assert "SampleA" in window._inventory.groups
        kinds = {found.kind.value for found in window._inventory.groups["SampleA"].files}
        assert kinds == {"nor", "chik3", "wavelet"}
        assert "wt_MULTIPLE" not in window._inventory.groups

    def test_preview_draws_every_spectrum_at_once(self, qapp, window, tmp_path):
        data_dir = tmp_path / "data"
        add_wavelet_file(data_dir / "Cu_10-13")
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(tmp_path / "out"))
        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))

        _select_row(window, lambda row: row.found.kind.value == "wavelet")
        wavelet_button = next(
            b for b in window.step4._view_group.buttons() if b.property("view_key") == "wavelet"
        )
        wavelet_button.setChecked(True)

        assert window.step4.preview_button.isEnabled() is True
        window.step4.preview_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.PARAMS))
        assert window.workflow.status(Step.PARAMS) is StepState.DONE
        assert window.step4.result is not None
        assert window.step4.result.curve_count == 1  # one sample column = one dataset
        assert "Color scale magma" in window.step4.chips_label.text()

    def test_export_writes_a_wavelet_png_and_manifest_row(self, qapp, window, tmp_path):
        data_dir = tmp_path / "data"
        add_wavelet_file(data_dir / "Cu_10-13")
        output_dir = tmp_path / "out"
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(output_dir))
        window.step3.scan_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.SCAN))

        _select_row(window, lambda row: row.found.kind.value == "wavelet")
        assert window.step3.checked_sample_ids() == {"Cu_10-13"}
        window.step5.export_button.click()
        assert pump(qapp, until=lambda: _finished(window, Step.EXPORT))
        assert window.workflow.status(Step.EXPORT) is StepState.DONE

        figures = list((output_dir / "XAS" / "figures").glob("*.png"))
        assert any("wavelet" in f.name for f in figures)

        manifest_rows = list(
            csv.DictReader((output_dir / "XAS" / "manifest.csv").open(encoding="utf-8"))
        )
        wavelet_rows = [row for row in manifest_rows if "wavelet" in row["product_path"]]
        assert wavelet_rows
        assert "cmap" in wavelet_rows[0]["parameters"]


class TestOutputFolderRule:
    def test_default_prefill_does_not_trip_the_inside_data_folder_rule(self, window, tmp_path):
        """standard §3.2 default falls inside the data folder —— See shell.py comments."""
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        assert window.workflow.readiness.output_folder_valid is True
        assert window.workflow.gate_reason(Step.SCAN) is None

    def test_a_different_subfolder_is_still_rejected(self, window, tmp_path):
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        window.step1.set_folder(str(data_dir))
        window._on_data_folder_committed(str(data_dir))
        window.step2.set_folder(str(data_dir / "somewhere_else"))
        assert window.workflow.readiness.output_folder_valid is False
        assert "inside the data folder" in (window.workflow.gate_reason(Step.SCAN) or "")
