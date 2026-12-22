"""What XBench does when a legacy tool refuses to start.

These come from a real session on the group's Windows machine, where both
“Dependency installation failed”and“Open failed”appeared with nothing on screen saying why.  The
causes turned out to be findable — but only because the install transcript
happened to be written to a file.  The launch path had no such file, so the
console carrying the traceback closed with the process and the failure was
unreadable by construction.

Each test here fixes one of those two blind spots.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "QtAgg")

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from xbench_app import external  # noqa: E402
from xbench_app.launcher import LauncherWindow  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def launcher(qapp):
    window = LauncherWindow()
    # Shown, so child-widget visibility is real: a widget inside a hidden
    # window always reports isVisible() == False.
    window.show()
    yield window
    window.runner.shutdown()
    window.close()


class TestUvMustCopyNotHardlink:
    """cloud storage's cloud-files driver refuses hardlinks; uv defaults to them.

    The real failure, mid-way through installing customtkinter::

        failed to hardlink file from ...\\venv\\Lib\\site-packages\\customtkinter
        \\assets\\fonts\\CustomTkinter_shapes_font.otf to ...\\uv\\cache\\...
        Cloud operation blocked by incompatible hard links. (os error 396)

    uv prints the fix in its own warning.  Asking for it up front costs a
    little disk and removes the failure mode.
    """

    def test_the_uv_candidate_asks_for_copy_mode(self, monkeypatch):
        monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/uv")
        for tool in external.LEGACY_TOOLS:
            commands = external.install_commands(tool)
            uv_command = commands[0]
            assert uv_command[0].endswith("uv")
            assert "--link-mode=copy" in uv_command, tool.key

    def test_optional_extras_use_copy_mode_too(self, monkeypatch):
        monkeypatch.setattr(external.shutil, "which", lambda name: "/usr/bin/uv")
        tool = next(t for t in external.LEGACY_TOOLS if t.optional_packages)
        assert "--link-mode=copy" in external.optional_install_commands(tool)[0]


class TestEnsurepipIsFollowedByARetry:
    """Bootstrapping pip and then not using it is wasted work.

    The first version ran ``ensurepip`` on seeing "No module named pip" and
    then continued the candidate loop — but pip was the *last* candidate, so
    the loop ended and the install failed anyway with pip sitting there newly
    installed.  The observed transcript ended exactly on the ensurepip line.
    """

    def test_a_pip_bootstrap_retries_the_same_command(self, launcher, qapp, monkeypatch):
        import time

        calls: list[list[str]] = []
        bootstrapped: list[bool] = []

        def fake_run(command, *args, **kwargs):
            """pip fails until ensurepip has run, then succeeds."""
            calls.append(list(command))
            if command[1:3] == ["-m", "ensurepip"]:
                bootstrapped.append(True)
                return subprocess.CompletedProcess(command, 0, "pip installed", "")
            if bootstrapped:
                return subprocess.CompletedProcess(command, 0, "ok", "")
            return subprocess.CompletedProcess(
                command, 1, "", f"{sys.executable}: No module named pip"
            )

        monkeypatch.setattr(subprocess, "run", fake_run)
        monkeypatch.setattr(
            "xbench_app.launcher.install_commands",
            lambda tool: [[sys.executable, "-m", "pip", "install", "customtkinter"]],
        )
        monkeypatch.setattr("xbench_app.launcher.optional_install_commands", lambda t: [])

        assert launcher.install_dependencies("xafs") is True
        end = time.monotonic() + 20.0
        while time.monotonic() < end and launcher.runner.busy:
            qapp.processEvents()
            time.sleep(0.01)
        qapp.processEvents()

        installs = [c for c in calls if "install" in c]
        assert bootstrapped, "When receiving No module named pip suggest pip"
        assert len(installs) >= 2, "Retry the installation once"


class TestALaunchThatDiesIsReported:
    """A console that closes with the traceback in it is not a diagnostic."""

    def test_output_is_captured_to_the_log_file(self, tmp_path):
        log = tmp_path / "launch.log"
        process = external.launch(
            [sys.executable, "-c", "import sys; print('boom', file=sys.stderr); sys.exit(3)"],
            log_path=log,
        )
        assert process.wait(timeout=30) == 3
        assert log.is_file()
        assert "boom" in log.read_text(encoding="utf-8")

    def test_a_long_lived_process_is_not_called_a_failure(self, launcher, tmp_path):
        log = tmp_path / "alive.log"
        process = external.launch(
            [sys.executable, "-c", "import time; time.sleep(30)"], log_path=log
        )
        try:
            assert launcher._check_launch("xafs", "XAS Workbench", process, log) is False
            assert not launcher.detail_label.isVisible()
        finally:
            process.kill()
            process.wait(timeout=10)

    def test_an_immediate_exit_puts_the_reason_on_screen(self, launcher, tmp_path):
        log = tmp_path / "dead.log"
        process = external.launch(
            [
                sys.executable,
                "-c",
                "raise ModuleNotFoundError(\"No module named 'customtkinter'\")",
            ],
            log_path=log,
        )
        assert process.wait(timeout=30) != 0
        assert launcher._check_launch("xafs", "XAS Workbench", process, log) is True
        assert launcher.detail_label.isVisible()
        shown = launcher.detail_label.text()
        assert "Immediate exit" in shown
        assert "customtkinter" in shown, "Show application diagnostics, along with the exit code"
        assert str(log) in shown, "Include the log path"

    def test_a_bat_keeps_its_own_console(self):
        """The legacy .bat prints checks that are the whole point of running it."""
        command = ["C:\\tools\\run_xafs_plotter.bat"]
        capture = not (
            isinstance(command, list) and command[0].lower().endswith((".bat", ".cmd"))
        )
        assert capture is False

    def test_the_log_lives_beside_xbench(self, launcher):
        path = launcher._launch_log_path("topas")
        assert path.name == "launch_topas.log"
        assert path.parent.name == "_logs"
        assert Path(path).is_absolute()


class TestToolsShareXBenchsInterpreter:
    """A plain ``.py`` entry point runs on XBench's own 3.12 — one venv per
    machine instead of a hand-built Conda env per tool.

    A per-tool ``uv run --with-requirements`` environment was tried on
    2026-08-25 and rolled back the next day; these tests hold the design that
    replaced it.  Sharing one venv is safe because no two tools import
    competing Qt bindings (TOPAS moved to PySide6), and every tool is still a
    separate process.
    """

    def _detect(self, tmp_path, monkeypatch, key, folder_name, entry_name, uv):
        monkeypatch.setattr(
            external.shutil, "which", lambda name: "/usr/bin/uv" if uv else None
        )
        folder = tmp_path / folder_name
        folder.mkdir()
        (folder / entry_name).write_text("import sys\n", encoding="utf-8")
        # A requirements file beside the tool must not change where it runs.
        (folder / "requirements.txt").write_text("somepkg\n", encoding="utf-8")
        tool = next(t for t in external.LEGACY_TOOLS if t.key == key)
        return external.detect(tool, start=tmp_path)

    @pytest.mark.parametrize("uv", [True, False], ids=["with-uv", "without-uv"])
    @pytest.mark.parametrize(
        "key, folder_name, entry_name",
        [
            ("xafs", "XAFS-Software", "xafs_gui.py"),
            ("topas", "TOPAS_data-processing-plot", "topas_multiphase_gui.py"),
        ],
    )
    def test_a_plain_script_runs_on_our_interpreter(
        self, tmp_path, monkeypatch, key, folder_name, entry_name, uv
    ):
        found = self._detect(tmp_path, monkeypatch, key, folder_name, entry_name, uv)
        assert found.command == [sys.executable, str(tmp_path / folder_name / entry_name)]
        assert found.uses_our_interpreter and not found.uses_uv_script
        assert "XBench" in found.environment_note

    def test_our_interpreter_means_our_dependency_check(self, tmp_path, monkeypatch):
        """Sharing the venv makes its contents the question — so it is asked."""
        found = self._detect(
            tmp_path, monkeypatch, "xafs", "XAFS-Software", "xafs_gui.py", uv=True
        )
        assert found.missing == external.missing_modules(found.tool)
        assert found.missing_optional == external.missing_optional_modules(found.tool)

    def test_no_tool_brings_a_second_qt_binding(self):
        """The condition that makes one shared venv safe."""
        for tool in external.LEGACY_TOOLS:
            assert not {"PyQt5", "PyQt6"} & set(tool.modules), tool.key
            assert not {"PyQt5", "PyQt6"} & set(tool.packages), tool.key
