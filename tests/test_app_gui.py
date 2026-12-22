"""GUI tests, run headless with Qt's offscreen platform.

These drive the real widgets and the real job runner over the real staged
data, so they catch the failures a unit test cannot: a signal wired to nothing,
a pane that never re-enables its buttons, an export that writes no files.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "QtAgg")

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

from PySide6.QtWidgets import QApplication  # noqa: E402

from xbench_app.app import REQUIRED_PYTHON, runtime_problem  # noqa: E402
from xbench_app.panes.scan_pane import ISSUE_TEXT  # noqa: E402
from xbench_app.technique_window import (  # noqa: E402
    ALL_TECHNIQUES,
    WORKFLOW_STEPS,
    TechniqueWindow,
)
from xbench_core.discovery import IssueCode  # noqa: E402

REAL_DATA = Path(os.environ.get("XBENCH_REAL_DATA", "/mnt/user-data/uploads"))


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def window(qapp):
    window = TechniqueWindow(ALL_TECHNIQUES)
    # Shown so child-widget visibility is real: a widget inside a hidden window
    # always reports isVisible() == False, which would make the banner tests lie.
    window.show()
    qapp.processEvents()
    yield window
    window.runner.shutdown()
    qapp.processEvents()
    window.close()
    qapp.processEvents()


def pump(qapp, seconds: float = 5.0, until=None) -> bool:
    """Spin the event loop until ``until()`` is true or the timeout expires."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qapp.processEvents()
        if until is None or until():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return bool(until is None or until())


def build_sample_tree(root: Path) -> Path:
    """A miniature two-technique dataset, so the GUI tests need no fixtures."""
    processed = root / "S1" / "processed"
    processed.mkdir(parents=True)
    rows = "\n".join(f"{i * 0.01:.4f} {(-1) ** i * (1.0 - i / 400):.6f}" for i in range(400))
    for suffix in (".gr", ".sq"):
        (processed / f"S1-qmax20{suffix}").write_text(rows + "\n", encoding="utf-8")
    raw = root / "S1" / "raw"
    raw.mkdir(parents=True)
    (raw / "S1.xye").write_text(
        "\n".join(f"{1 + i * 0.02:.4f} {100 + i:.2f} {i * 0.1:.3f}" for i in range(300)) + "\n",
        encoding="utf-8",
    )
    return root


class TestStartupChecks:
    def test_a_32_bit_interpreter_is_refused(self):
        problem = runtime_problem((3, 12), is_64bit=False)
        assert problem and "64 bit" in problem

    def test_python_older_than_311_is_refused(self):
        problem = runtime_problem((3, 10), is_64bit=True)
        assert problem and "3.10" in problem

    def test_strict_mode_demands_the_origin_version(self):
        assert runtime_problem((3, 13), is_64bit=True, strict=True) is not None
        assert runtime_problem(REQUIRED_PYTHON, is_64bit=True, strict=True) is None

    def test_a_supported_interpreter_passes(self):
        assert runtime_problem((3, 12), is_64bit=True) is None


class TestShell:
    def test_three_workflow_steps(self, window):
        assert [window.rail.item(i).text() for i in range(window.rail.count())] == list(
            WORKFLOW_STEPS
        )

    def test_rail_switches_the_workspace(self, window):
        for row in range(len(WORKFLOW_STEPS)):
            window.rail.setCurrentRow(row)
            assert window.stack.currentIndex() == row

    def test_activity_log_is_read_only(self, window):
        assert window.activity_log.isReadOnly()

    def test_startup_line_names_the_workbench(self, window):
        assert ALL_TECHNIQUES.title in window.activity_log.toPlainText()

    def test_every_issue_code_has_a_full_sentence(self):
        """Abbreviated status text is what made the old folder scan hard to read."""
        for code in IssueCode:
            assert code in ISSUE_TEXT
            assert len(ISSUE_TEXT[code]) >= 6


class TestIdentityValidation:
    def test_a_bad_mapping_blocks_scanning(self, window):
        window.scan_pane.folder_edit.setText("/tmp")
        window.scan_pane.identity_edit.setPlainText("Missing equals sign")
        assert window.scan_pane.identity_table() is None
        assert not window.scan_pane.scan_button.isEnabled()
        assert "Invalid mapping" in window.scan_pane.identity_status.text()

    def test_a_good_mapping_enables_scanning(self, window):
        window.scan_pane.folder_edit.setText("/tmp")
        window.scan_pane.identity_edit.setPlainText("A=B")
        assert window.scan_pane.identity_table() is not None
        assert window.scan_pane.scan_button.isEnabled()

    def test_an_empty_mapping_is_valid(self, window):
        window.scan_pane.folder_edit.setText("/tmp")
        window.scan_pane.identity_edit.setPlainText("")
        assert window.scan_pane.identity_table() is not None


class TestEndToEnd:
    def test_scan_then_preview_then_export(self, qapp, window, tmp_path):
        root = build_sample_tree(tmp_path / "data")

        # --- scan ---
        window.scan_pane.folder_edit.setText(str(root))
        window.scan_pane.scan_button.click()
        assert pump(qapp, until=lambda: window._inventory is not None), "Scan incomplete"

        inventory = window._inventory
        assert inventory.sample_ids == ("S1",)
        assert window.scan_pane.tree.topLevelItemCount() == 1
        assert window.rail.currentRow() == 1, "A successful scan should open the preview"

        # --- preview ---
        assert window.preview_pane.sample_combo.count() == 1
        assert window.preview_pane.kind_combo.count() >= 2
        window.preview_pane.preview_button.click()
        assert pump(qapp, until=lambda: window.preview_pane.result is not None), "Preview incomplete"
        assert window.preview_pane.result.curve_count >= 1
        assert window.preview_pane.save_button.isEnabled()

        # --- PNG export ---
        out = tmp_path / "png"
        window.export_pane.png_dir_edit.setText(str(out))
        window.export_pane.all_samples.setChecked(True)
        window.export_pane.png_button.click()
        # Wait for the *record* to arrive, not for `busy` to clear.  The worker
        # clears busy from the worker thread before `finished` has been
        # delivered to the GUI thread, so waiting on busy occasionally checks
        # the log list one event-loop turn too early.
        assert pump(
            qapp, 60.0,
            until=lambda: not window.runner.busy
            and window.export_pane.log_list.count() > 0,
        ), "PNG Export did not finish"
        assert out.is_dir(), "PNG No output written"
        written = sorted(out.glob("*.png"))
        assert len(written) >= 2
        assert all(path.stat().st_size > 0 for path in written)
        assert window.export_pane.log_list.count() == len(written)

    def test_a_missing_folder_is_reported_not_crashed(self, qapp, window, tmp_path):
        window.scan_pane.folder_edit.setText(str(tmp_path / "does-not-exist"))
        window.scan_pane.scan_button.click()
        pump(qapp, 0.5)
        assert window._inventory is None
        assert window.banner.isVisible(), "Show the issue in the banner"
        assert "Directory does not exist" in window.banner_label.text()

    def test_actions_are_disabled_while_a_job_runs(self, qapp, window, tmp_path):
        states: list[bool] = []
        window.runner.busy_changed.connect(states.append)
        window.runner.submit("slow", lambda: time.sleep(0.15))
        pump(qapp, until=lambda: states and not window.runner.busy)
        assert states[0] is True and states[-1] is False

    def test_a_failing_job_reaches_the_banner_and_the_log(self, qapp, window):
        """No modal dialog: a modal blocks the loop and buries the traceback."""

        def boom():
            raise ValueError("Test failure")

        window.runner.submit("boom", boom)
        assert pump(qapp, until=lambda: window.banner.isVisible())
        assert "Operation failed" in window.banner_label.text()
        log = window.activity_log.toPlainText()
        assert "Test failure" in log
        assert "Traceback" in log, "Only logs should contain tracebacks"

    def test_the_banner_can_be_dismissed(self, qapp, window):
        window.show_banner("Title", "Content", level="warning")
        assert window.banner.isVisible()
        window.banner_dismiss.click()
        assert not window.banner.isVisible()


class TestOriginHonesty:
    def test_origin_starts_unavailable_and_the_button_is_off(self, window):
        assert not window.export_pane.origin_button.isEnabled()
        assert "Not checked" in window.export_pane.origin_status.text()

    def test_the_status_label_stays_one_line(self, qapp, window):
        """Multi-line guidance clipped inside the label; it belongs in the log."""
        window.export_pane.check_button.click()
        assert pump(
            qapp,
            until=lambda: "Not checked" not in window.export_pane.origin_status.text(),
        )
        assert "\n" not in window.export_pane.origin_status.text()

    def test_the_check_reports_the_truth_on_this_machine(self, qapp, window):
        window.export_pane.check_button.click()
        assert pump(
            qapp,
            until=lambda: "Not checked" not in window.export_pane.origin_status.text(),
        )
        text = window.export_pane.origin_status.text()
        # Either outcome is fine; silently claiming availability is not.
        assert ("Available" in text) or ("Cannot connect to OriginPro" in text)

    def test_origin_export_stays_disabled_without_origin(self, window):
        window.export_pane.set_origin_available(False, "Cannot connect to OriginPro: Test")
        assert not window.export_pane.origin_button.isEnabled()


@pytest.mark.skipif(not REAL_DATA.is_dir(), reason="real data not staged")
class TestAgainstRealData:
    def test_the_example_batch_layout_scans_and_previews(self, qapp, window):
        window.scan_pane.folder_edit.setText(str(REAL_DATA))
        window.scan_pane.scan_button.click()
        assert pump(qapp, 10.0, until=lambda: window._inventory is not None)

        inventory = window._inventory
        assert "FePtO-260" in inventory.groups
        window.preview_pane.sample_combo.setCurrentText("FePtO-260")

        kinds = [
            window.preview_pane.kind_combo.itemText(i)
            for i in range(window.preview_pane.kind_combo.count())
        ]
        assert "fgr" in kinds and "gr" in kinds

        window.preview_pane.kind_combo.setCurrentIndex(kinds.index("fgr"))
        window.preview_pane.preview_button.click()
        assert pump(qapp, 15.0, until=lambda: window.preview_pane.result is not None)
        result = window.preview_pane.result
        assert result.curve_count == 3, "Expected fit curves Observed / Calculated / Difference three"
        assert any("calc_minus_obs" in note for note in result.notes)


class TestReviewRegressions:
    """GUI defects from the v0.7.0 review: state that misled rather than crashed."""

    def test_a_reopened_workbench_is_a_working_one(self, qapp, tmp_path):
        """Closing shuts the JobRunner down for good, so the launcher must not
        hand the same instance back — every click on it raised
        ``JobRunner Closed`` inside a Qt slot, where nothing displays it."""
        from xbench_app.launcher import LauncherWindow

        launcher = LauncherWindow()
        first = launcher.open_workbench(ALL_TECHNIQUES)
        first.close()
        qapp.processEvents()
        assert first.is_spent

        second = launcher.open_workbench(ALL_TECHNIQUES)
        assert second is not first
        assert not second.is_spent

        second.scan_pane.folder_edit.setText(str(build_sample_tree(tmp_path / "d")))
        second.scan_pane.scan_button.click()  # used to raise RuntimeError
        assert pump(qapp, until=lambda: second._inventory is not None)
        second.runner.shutdown()
        second.close()
        launcher.runner.shutdown()
        launcher.close()

    def test_an_empty_scan_clears_the_previous_result(self, qapp, window, tmp_path):
        """Otherwise Save PNG… stayed enabled and wrote a picture of the words
        'No samples found in scan', logged as Saved like real data."""
        window.scan_pane.folder_edit.setText(str(build_sample_tree(tmp_path / "d")))
        window.scan_pane.scan_button.click()
        assert pump(qapp, until=lambda: window._inventory is not None)
        window.preview_pane.preview_button.click()
        assert pump(qapp, until=lambda: window.preview_pane.result is not None)
        good_figure = window.preview_pane.result.figure

        empty = tmp_path / "empty"
        empty.mkdir()
        window.scan_pane.folder_edit.setText(str(empty))
        window.scan_pane.scan_button.click()
        # Wait on the outcome, not on `busy`: the worker clears busy before the
        # finished signal has been delivered to the GUI thread.
        assert pump(qapp, until=lambda: window.preview_pane.result is None)

        assert window.preview_pane.result is None
        assert not window.preview_pane.save_button.isEnabled()
        assert window.preview_pane.figure is not good_figure, "A placeholder must preserve the result"

    def test_the_scan_button_recovers_when_the_folder_is_filled_in(self, window):
        """folder_edit was not connected to the enable rule, so the primary
        action could stay greyed out with nothing explaining why."""
        pane = window.scan_pane
        pane.folder_edit.setText("")
        pane.identity_edit.setPlainText("A=B")
        assert not pane.scan_button.isEnabled()
        assert pane.scan_button.toolTip(), "Explain why the primary action is disabled"
        pane.folder_edit.setText("/tmp")
        assert pane.scan_button.isEnabled()

    def test_png_export_needs_a_directory_and_says_so(self, window):
        pane = window.export_pane
        pane.png_dir_edit.setText("")
        assert not pane.png_button.isEnabled()
        assert "Output directory" in pane.png_hint.text()
        pane.png_dir_edit.setText("/tmp/out")
        assert pane.png_button.isEnabled()

    def test_the_origin_button_stays_off_while_the_builders_are_unwired(self, window):
        """An enabled primary action that can only answer 'not implemented' is
        the same dishonesty as claiming Origin is present when it is not."""
        from xbench_app.panes.export_pane import ORIGIN_EXPORT_READY

        pane = window.export_pane
        pane.opju_edit.setText("/tmp/p.opju")
        pane.set_origin_available(True, "OriginPro Available (Test)")
        assert pane.origin_button.isEnabled() is ORIGIN_EXPORT_READY
        if not ORIGIN_EXPORT_READY:
            assert "P3.5" in pane.origin_hint.text()

    def test_an_export_that_wrote_nothing_is_not_called_complete(self, qapp, window, tmp_path):
        """'PNG Export complete: 0 files' read as success and sent the user looking
        for figures that were never written."""
        root = tmp_path / "data" / "S1" / "processed"
        root.mkdir(parents=True)
        # A .gr whose only numeric row cannot make a curve.
        (root / "S1-qmax20.gr").write_text("1.0 2.0\n", encoding="utf-8")
        window.scan_pane.folder_edit.setText(str(tmp_path / "data"))
        window.scan_pane.scan_button.click()
        assert pump(qapp, until=lambda: window._inventory is not None)

        out = tmp_path / "png"
        window.export_pane.png_dir_edit.setText(str(out))
        window.export_pane.all_samples.setChecked(True)
        window.export_pane.png_button.click()
        assert pump(
            qapp, 30.0,
            until=lambda: "Export" in window.activity_log.toPlainText().rsplit("\n", 1)[-1]
            or not window.runner.busy,
        )
        pump(qapp, 1.0, until=lambda: False)

        written = sorted(out.glob("*.png")) if out.is_dir() else []
        log = window.activity_log.toPlainText()
        if not written:
            assert "No files were written" in log
            assert window.banner.isVisible()
        else:
            assert "Export complete" in log

    def test_saving_uses_the_profile_the_figure_was_built_with(self, qapp, window, tmp_path):
        """Switching the combo after previewing used to pair publication line
        weights with presentation DPI."""
        window.scan_pane.folder_edit.setText(str(build_sample_tree(tmp_path / "d")))
        window.scan_pane.scan_button.click()
        assert pump(qapp, until=lambda: window._inventory is not None)
        window.preview_pane.profile_combo.setCurrentText("publication")
        window.preview_pane.preview_button.click()
        assert pump(qapp, until=lambda: window.preview_pane.result is not None)

        window.preview_pane.profile_combo.setCurrentText("presentation")
        assert window.preview_pane.result_profile == "publication"

    def test_a_closed_window_cancels_its_own_jobs(self, window):
        assert not window.runner.cancelled
        window.runner.shutdown(wait=False)
        assert window.runner.cancelled and window.runner.is_shutdown
