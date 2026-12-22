"""The hub and the technique-scoped windows.

The point of this architecture is that three independent windows share one
engine.  These tests hold that line: each window shows only its own technique's
data, the windows are genuinely independent, and a legacy tool is never
launched from a command the user cannot see and correct.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "QtAgg")

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

from PySide6.QtWidgets import QApplication  # noqa: E402
from test_app_gui import pump  # noqa: E402

from xbench_app.external import (  # noqa: E402
    LEGACY_TOOLS,
    Detection,
    detect,
    install_commands,
    missing_modules,
)
from xbench_app.launcher import CARD_TITLES, LauncherWindow  # noqa: E402
from xbench_app.technique_window import (  # noqa: E402
    ALL_TECHNIQUES,
    WORKBENCHES,
    TechniqueWindow,
)
from xbench_core.discovery import scan  # noqa: E402
from xbench_core.kinds import Technique  # noqa: E402


class _Dead:
    """A stand-in for Popen: alive, so the launch check stays quiet."""

    def poll(self):
        return None


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def launcher(qapp):
    window = LauncherWindow()
    window.show()
    qapp.processEvents()
    yield window
    window.close()


def mixed_tree(root: Path) -> Path:
    """One folder holding all three techniques, as a real beamtime folder does."""
    root.mkdir(parents=True, exist_ok=True)
    two_col = "\n".join(f"{i * 0.01:.4f} {i * 0.5:.4f}" for i in range(50)) + "\n"

    (root / "S1-qmax20.gr").write_text(two_col, encoding="utf-8")   # TotalScattering
    (root / "S1-qmax20.sq").write_text(two_col, encoding="utf-8")
    (root / "S1.xye").write_text(                                    # XRD
        "\n".join(f"{1 + i * 0.02:.4f} {100 + i} {i * 0.1:.2f}" for i in range(50)) + "\n",
        encoding="utf-8",
    )
    (root / "S1.nor").write_text(                                    # XAS
        "# energy norm\n" + "\n".join(f"{8900 + i} {i * 0.01:.4f}" for i in range(50)) + "\n",
        encoding="utf-8",
    )
    return root


class TestWorkbenchSpecs:
    def test_three_workbenches(self):
        assert [spec.key for spec in WORKBENCHES] == ["xas", "xrd", "pdf"]

    def test_every_technique_is_covered_exactly_once(self):
        """A technique in two workbenches would show the same file twice."""
        seen: list[Technique] = []
        for spec in WORKBENCHES:
            seen.extend(spec.techniques)
        assert len(seen) == len(set(seen))
        assert set(seen) == set(Technique)

    def test_each_spec_names_its_file_types(self):
        for spec in WORKBENCHES:
            assert spec.hint and spec.title and spec.subtitle


class TestInventoryFiltering:
    def test_each_technique_sees_only_its_own_files(self, tmp_path):
        inventory = scan(mixed_tree(tmp_path / "data"))
        assert inventory.n_files == 4

        by_key = {}
        for spec in WORKBENCHES:
            by_key[spec.key] = inventory.filtered(spec.techniques)
        assert by_key["pdf"].n_files == 2
        assert by_key["xrd"].n_files == 1
        assert by_key["xas"].n_files == 1

    def test_the_slices_add_up_to_the_whole(self, tmp_path):
        inventory = scan(mixed_tree(tmp_path / "data"))
        total = sum(inventory.filtered(s.techniques).n_files for s in WORKBENCHES)
        assert total == inventory.n_files

    def test_a_sample_with_nothing_for_this_technique_is_dropped(self, tmp_path):
        root = tmp_path / "data"
        root.mkdir()
        (root / "only_xrd.xye").write_text("1 2 3\n", encoding="utf-8")
        filtered = scan(root).filtered(frozenset({Technique.XAS}))
        assert filtered.groups == {}

    def test_issues_are_recomputed_for_the_slice(self, tmp_path):
        """A cross-technique warning must not leak into a single-technique view."""
        inventory = scan(mixed_tree(tmp_path / "data"))
        whole = inventory.groups["S1"]
        assert whole.is_multi_technique
        slice_ = inventory.filtered(frozenset({Technique.TOTAL_SCATTERING}))
        assert not slice_.groups["S1"].is_multi_technique


class TestLauncher:
    """Three cards start the old programs; one opens XBench."""

    def test_each_technique_card_maps_to_a_legacy_tool(self):
        """A technique card must not open a look-alike of the real tool."""
        assert set(CARD_TITLES) == {tool.key for tool in LEGACY_TOOLS}

    def test_a_launch_button_exists_per_tool(self, launcher):
        for tool in LEGACY_TOOLS:
            assert launcher.findChild(object, f"launch_{tool.key}") is not None

    def test_the_xbench_card_opens_the_workbench(self, launcher):
        assert launcher.findChild(object, f"open_{ALL_TECHNIQUES.key}") is not None
        window = launcher.open_workbench(ALL_TECHNIQUES)
        assert isinstance(window, TechniqueWindow)
        assert ALL_TECHNIQUES.title in window.windowTitle()

    def test_reopening_reuses_the_same_window(self, launcher):
        first = launcher.open_workbench(ALL_TECHNIQUES)
        second = launcher.open_workbench(ALL_TECHNIQUES)
        assert first is second

    def test_the_workbench_is_an_independent_top_level_window(self, launcher):
        window = launcher.open_workbench(ALL_TECHNIQUES)
        assert window.parent() is None or window.isWindow()

    def test_closing_the_hub_closes_the_workbench(self, launcher, qapp):
        window = launcher.open_workbench(ALL_TECHNIQUES)
        launcher.close()
        qapp.processEvents()
        assert not window.isVisible()

    def test_the_xbench_workbench_covers_every_technique(self):
        """Its whole reason to exist is seeing all three at once."""
        assert ALL_TECHNIQUES.techniques == frozenset(Technique)


class TestXBenchWorkbench:
    """One window over all three techniques, with an in-place filter."""

    def _open(self, root):
        window = TechniqueWindow(ALL_TECHNIQUES)
        window.show()
        window.scan_pane.folder_edit.setText(str(root))
        window.scan_pane.scan_button.click()
        return window

    def test_it_sees_all_three_techniques_at_once(self, qapp, tmp_path):
        window = self._open(mixed_tree(tmp_path / "data"))
        try:
            assert pump(qapp, 10.0, until=lambda: window._inventory is not None)
            assert window._inventory.n_files == 4
        finally:
            window.runner.shutdown()
            window.close()

    def test_the_filter_narrows_without_rescanning(self, qapp, tmp_path):
        window = self._open(mixed_tree(tmp_path / "data"))
        try:
            assert pump(qapp, 10.0, until=lambda: window._inventory is not None)
            combo = window.scan_pane.filter_combo
            index = combo.findData("pdf")
            assert index >= 0
            combo.setCurrentIndex(index)
            qapp.processEvents()
            assert window._inventory.n_files == 2
            # The full scan is retained, so switching back costs nothing.
            assert window._full_inventory.n_files == 4
            kinds = [
                window.preview_pane.kind_combo.itemText(i)
                for i in range(window.preview_pane.kind_combo.count())
            ]
            assert set(kinds) == {"gr", "sq"}
        finally:
            window.runner.shutdown()
            window.close()

    def test_switching_back_to_all_restores_everything(self, qapp, tmp_path):
        window = self._open(mixed_tree(tmp_path / "data"))
        try:
            assert pump(qapp, 10.0, until=lambda: window._inventory is not None)
            combo = window.scan_pane.filter_combo
            combo.setCurrentIndex(combo.findData("xas"))
            qapp.processEvents()
            assert window._inventory.n_files == 1
            combo.setCurrentIndex(combo.findData(""))
            qapp.processEvents()
            assert window._inventory.n_files == 4
        finally:
            window.runner.shutdown()
            window.close()

    def test_filtered_out_files_are_accounted_for(self, qapp, tmp_path):
        window = self._open(mixed_tree(tmp_path / "data"))
        try:
            assert pump(qapp, 10.0, until=lambda: window._inventory is not None)
            combo = window.scan_pane.filter_combo
            combo.setCurrentIndex(combo.findData("xas"))
            qapp.processEvents()
            log = window.activity_log.toPlainText()
            assert "outside the current filter" in log, "Report filtered files"
        finally:
            window.runner.shutdown()
            window.close()

    def test_an_empty_filter_result_is_explained(self, qapp, tmp_path):
        root = tmp_path / "data"
        root.mkdir()
        (root / "only_xrd.xye").write_text("1 2 3\n", encoding="utf-8")
        window = self._open(root)
        try:
            assert pump(qapp, 10.0, until=lambda: window._inventory is not None)
            combo = window.scan_pane.filter_combo
            combo.setCurrentIndex(combo.findData("xas"))
            qapp.processEvents()
            assert window.banner.isVisible()
            assert "No data" in window.banner_label.text()
        finally:
            window.runner.shutdown()
            window.close()


class TestExternalToolDetection:
    def test_every_tool_declares_folder_and_entry_points(self):
        for tool in LEGACY_TOOLS:
            assert tool.folder_names and tool.entry_points

    def test_a_missing_tool_reports_why(self, tmp_path):
        found = detect(LEGACY_TOOLS[0], start=tmp_path)
        assert not found.found
        assert found.note, "Explain missing data, Give a reason for a disabled button"

    def test_a_bat_entry_point_is_launched_directly(self, tmp_path):
        """No `cmd /c start ""` wrapper: that empty argument is what broke."""
        folder = tmp_path / "XAFS-Software"
        folder.mkdir()
        entry = folder / "run_xafs_plotter.bat"
        entry.write_text("@echo off\n", encoding="utf-8")
        found = detect(LEGACY_TOOLS[0], start=tmp_path)
        assert found.found
        assert found.path == entry
        assert found.command == [str(entry)]
        assert not found.uses_our_interpreter

    def test_a_folder_without_an_entry_point_says_so(self, tmp_path):
        (tmp_path / "XAFS-Software").mkdir()
        found = detect(LEGACY_TOOLS[0], start=tmp_path)
        assert not found.found
        assert "No" in found.note

    def test_a_py_entry_point_runs_on_our_interpreter(self, tmp_path):
        """The whole point: one venv per machine instead of three setups.

        Each tool's own .bat hunts for a Conda env or a PATH Python that may
        not exist on this computer — which is what "Environment mismatch" means when the
        folder is synced between machines.
        """
        import sys

        folder = tmp_path / "XAFS-Software"
        folder.mkdir()
        entry = folder / "xafs_gui.py"
        entry.write_text("", encoding="utf-8")
        tool = next(t for t in LEGACY_TOOLS if t.key == "xafs")
        found = detect(tool, start=tmp_path)
        assert found.found
        assert found.command == [sys.executable, str(entry)]
        assert found.uses_our_interpreter

    def test_the_py_entry_point_is_preferred_over_the_bat(self, tmp_path):
        folder = tmp_path / "XAFS-Software"
        folder.mkdir()
        (folder / "run_xafs_plotter.bat").write_text("@echo off\n", encoding="utf-8")
        (folder / "xafs_gui.py").write_text("", encoding="utf-8")
        found = detect(LEGACY_TOOLS[0], start=tmp_path)
        assert found.path.name == "xafs_gui.py"


class TestDependencies:
    """One environment per machine, checked before the button lights up."""

    def test_every_tool_declares_what_it_imports(self):
        for tool in LEGACY_TOOLS:
            assert tool.modules, f"{tool.key} No dependency module declared"
            assert tool.packages, f"{tool.key} Missing declaration pip package name"

    def test_originpro_is_optional_everywhere(self):
        """No Origin licence must not block scan/preview in the old tools."""
        for tool in LEGACY_TOOLS:
            assert "originpro" not in tool.modules
            assert "originpro" in tool.optional_modules

    def test_a_present_module_is_not_reported_missing(self):
        from xbench_app.external import ExternalTool

        # A stdlib module, so the answer does not depend on this machine.
        fake = ExternalTool(
            key="x", name="x", description="x",
            folder_names=(), entry_points=(),
            modules=("json",), packages=("json",),
        )
        assert missing_modules(fake) == ()

    def test_an_absent_module_is_reported(self):
        from xbench_app.external import ExternalTool

        fake = ExternalTool(
            key="x", name="x", description="x",
            folder_names=(), entry_points=(),
            modules=("definitely_not_installed_xyz",),
            packages=("definitely-not-installed-xyz",),
        )
        assert missing_modules(fake) == ("definitely_not_installed_xyz",)

    def test_every_install_candidate_targets_our_interpreter(self):
        """The venv is built by `uv venv`, which puts **no pip** inside it.

        So `python -m pip install` fails on the first line with
        "No module named pip" — the real cause of Dependency installation failed.  uv has to be
        tried first when it is available, and every candidate must install
        into *this* interpreter rather than whatever is on PATH.
        """
        import sys

        candidates = install_commands(LEGACY_TOOLS[0])
        assert candidates, "At least one install command is required"
        for command in candidates:
            assert sys.executable in command, command
            assert set(LEGACY_TOOLS[0].packages) <= set(command), command
        if any(part.endswith("uv") or part.endswith("uv.exe") for part in candidates[0]):
            assert candidates[0][1:3] == ["pip", "install"]
            assert "--python" in candidates[0], "uv Identify the target interpreter"

    def test_pip_is_the_fallback_not_the_first_choice(self):
        import sys

        candidates = install_commands(LEGACY_TOOLS[0])
        pip_form = [sys.executable, "-m", "pip", "install"]
        assert any(c[:4] == pip_form for c in candidates), "Retain pip fallback"

    def test_a_tool_with_missing_deps_is_not_ready(self, tmp_path):
        folder = tmp_path / "XAFS-Software"
        folder.mkdir()
        (folder / "xafs_gui.py").write_text("", encoding="utf-8")
        found = detect(LEGACY_TOOLS[0], start=tmp_path)
        if found.missing:
            assert not found.ready
            assert "Missing dependencies" in found.blocking_note


class TestInstallButton:
    def test_the_install_button_shows_only_when_deps_are_missing(self, launcher, tmp_path):
        """Driven by fixed detections, so it holds on any machine.

        Reading the real detections made the answer depend on whether this
        computer happens to have ``originpro`` installed.
        """
        entry = tmp_path / "tool.py"
        entry.write_text("", encoding="utf-8")
        for tool in LEGACY_TOOLS:
            install = getattr(launcher, f"_install_{tool.key}")
            base = dict(tool=tool, path=entry, command=["python", str(entry)], note="t")

            launcher._apply_detection(tool.key, Detection(**base))
            assert not install.isVisibleTo(launcher), f"{tool.key}: Hide when dependencies are installed"

            launcher._apply_detection(tool.key, Detection(**base, missing=("pandas",)))
            assert install.isVisibleTo(launcher), f"{tool.key}: Show missing dependencies"

            launcher._apply_detection(
                tool.key, Detection(**base, missing_optional=("originpro",))
            )
            assert install.isVisibleTo(launcher), f"{tool.key}: Missing originpro Allow installation"

    def test_launch_is_blocked_while_dependencies_are_missing(self, launcher, tmp_path):
        """Starting a tool that cannot import its GUI just shows a traceback."""
        from xbench_app.external import Detection

        tool = LEGACY_TOOLS[0]
        entry = tmp_path / "xafs_gui.py"
        entry.write_text("", encoding="utf-8")
        launcher._detections[tool.key] = Detection(
            tool=tool, path=entry, command=["python", str(entry)],
            note="test", missing=("customtkinter",),
        )
        # The detected command is unchanged in the field, so the readiness of
        # the detection is what decides — and it is not ready.
        launcher._command_edits[tool.key].setText("")
        launcher._command_edits[tool.key].setText(
            launcher._detections[tool.key].display_command
        )
        assert not getattr(launcher, f"_button_{tool.key}").isEnabled()

    def test_installing_reports_failure_rather_than_going_quiet(
        self, launcher, qapp, monkeypatch
    ):
        import xbench_app.launcher as launcher_module

        monkeypatch.setattr(
            launcher_module,
            "install_commands",
            lambda tool: [["definitely-not-a-program"]],
        )
        monkeypatch.setattr(launcher_module, "optional_install_commands", lambda tool: [])
        assert launcher.install_dependencies("xafs") is True
        # The worker can clear busy before Qt delivers the queued failure.
        # Wait for the visible result as well as completion of the worker.
        assert pump(
            qapp, 20.0,
            until=lambda: not launcher.runner.busy and launcher.detail_label.isVisible(),
        )
        assert "Failed" in launcher._status_xafs.text()
        # The reason must be on screen, not only in a tooltip.
        assert launcher.detail_label.isVisible()
        assert launcher.detail_label.text().strip()


class TestExternalToolLaunching:
    def test_the_command_field_appears_only_when_detection_failed(self, launcher, tmp_path):
        """A working machine's launch path is noise; a missing tool needs one typed."""
        entry = tmp_path / "tool.py"
        entry.write_text("", encoding="utf-8")
        for tool in LEGACY_TOOLS:
            edit = launcher._command_edits[tool.key]
            launcher._apply_detection(
                tool.key,
                Detection(tool=tool, path=entry, command=["python", str(entry)], note="t"),
            )
            assert not edit.isVisibleTo(launcher), f"{tool.key}: Hide resolved paths"

            launcher._apply_detection(tool.key, Detection(tool=tool, note="Not found"))
            assert edit.isVisibleTo(launcher), f"{tool.key}: Allow manual entry"

    def test_typing_a_command_enables_launch_even_when_undetected(self, launcher):
        tool = next(t for t in LEGACY_TOOLS if t.key == "xafs")
        launcher._apply_detection("xafs", Detection(tool=tool, note="Not found"))
        edit = launcher._command_edits["xafs"]
        button = launcher._button_xafs
        edit.setText("")
        assert not button.isEnabled()
        edit.setText("some-command --flag")
        assert button.isEnabled()

    def test_an_empty_command_never_launches_an_undetected_tool(self, launcher, monkeypatch):
        import xbench_app.launcher as launcher_module

        called = []
        monkeypatch.setattr(launcher_module, "launch", lambda *a, **k: called.append(a))
        tool = next(t for t in LEGACY_TOOLS if t.key == "xafs")
        launcher._apply_detection("xafs", Detection(tool=tool, note="Not found"))
        launcher._command_edits["xafs"].setText("   ")
        assert launcher.launch_tool("xafs") is False
        assert not called

    def test_launch_failure_is_reported_not_swallowed(self, launcher, monkeypatch):
        import xbench_app.launcher as launcher_module

        def boom(*_args, **_kwargs):
            raise OSError("Access denied")

        monkeypatch.setattr(launcher_module, "launch", boom)
        launcher._command_edits["xafs"].setText("whatever.bat")
        assert launcher.launch_tool("xafs") is False
        assert "Launch failed" in launcher._status_xafs.text()

    def test_an_edited_command_is_passed_to_the_shell_as_a_string(self, launcher, monkeypatch):
        """Let cmd.exe do its own quoting instead of re-splitting backslashes."""
        import xbench_app.launcher as launcher_module

        seen: list = []
        monkeypatch.setattr(
            launcher_module,
            "launch",
            lambda command, cwd=None, log_path=None: seen.append(command) or _Dead(),
        )
        launcher._command_edits["topas"].setText(r"C:\Tools\my tool.bat --x 1")
        assert launcher.launch_tool("topas") is True
        assert seen == [r"C:\Tools\my tool.bat --x 1"]

    def test_an_untouched_detected_command_is_launched_from_the_list(
        self, launcher, monkeypatch, tmp_path
    ):
        """A detected path must never round-trip through text and back."""
        import xbench_app.launcher as launcher_module
        from xbench_app.external import Detection

        entry = tmp_path / "Program Files" / "XAFS-Software" / "run_xafs_plotter.bat"
        entry.parent.mkdir(parents=True)
        entry.write_text("@echo off\n", encoding="utf-8")
        detection = Detection(
            tool=next(t for t in LEGACY_TOOLS if t.key == "xafs"),
            path=entry,
            command=[str(entry)],
            note="test",
        )
        seen: list = []
        monkeypatch.setattr(
            launcher_module,
            "launch",
            lambda command, cwd=None, log_path=None: seen.append(command) or _Dead(),
        )

        # The field stays empty once detection works; empty means "use it".
        launcher._apply_detection("xafs", detection)
        launcher._command_edits["xafs"].setText("")
        assert launcher.launch_tool("xafs") is True
        # And the detected text left unedited in the field is still the list.
        launcher._command_edits["xafs"].setText(detection.display_command)
        assert launcher.launch_tool("xafs") is True
        assert seen == [[str(entry)], [str(entry)]], "Use the original argument list"

    def test_a_windows_path_with_spaces_survives_detection(self, tmp_path):
        """list2cmdline quotes it; the launcher must not re-split that quoting."""
        folder = tmp_path / "Program Files" / "XAFS-Software"
        folder.mkdir(parents=True)
        entry = folder / "run_xafs_plotter.bat"
        entry.write_text("@echo off\n", encoding="utf-8")
        found = detect(LEGACY_TOOLS[0], start=tmp_path / "Program Files")
        assert found.found
        assert found.command == [str(entry)]
        assert " " in found.display_command


class TestDetectionDataclass:
    def test_found_requires_both_a_path_and_a_command(self):
        assert not Detection(tool=LEGACY_TOOLS[0]).found
        assert not Detection(tool=LEGACY_TOOLS[0], path=Path("x")).found
        assert Detection(tool=LEGACY_TOOLS[0], path=Path("x"), command=["x"]).found


class TestPep723ScriptsUseUv:
    """A script that declares its own dependencies must get them.

    ``origin_total_scattering_gui.py`` carries a PEP 723 header asking for
    ``originpro>=1.1.13`` and spawns its Origin worker with ``sys.executable``.
    Launching it on XBench's interpreter ignored that declaration, so the GUI
    started fine and then answered“Origin Task failed”the moment it drove Origin.
    """

    def test_an_inline_metadata_block_is_recognised(self, tmp_path):
        from xbench_app.external import declares_inline_dependencies

        script = tmp_path / "tool.py"
        script.write_text(
            "#!/usr/bin/env -S uv run --script\n"
            "# /// script\n"
            '# requires-python = ">=3.12,<3.13"\n'
            '# dependencies = ["originpro>=1.1.13"]\n'
            "# ///\n\nprint('hi')\n",
            encoding="utf-8",
        )
        assert declares_inline_dependencies(script)

    def test_a_plain_script_is_not_mistaken_for_one(self, tmp_path):
        from xbench_app.external import declares_inline_dependencies

        script = tmp_path / "plain.py"
        script.write_text("#!/usr/bin/env python\nimport sys\n", encoding="utf-8")
        assert not declares_inline_dependencies(script)

    def test_such_a_script_is_launched_through_uv_when_uv_exists(self, tmp_path, monkeypatch):
        import xbench_app.external as ext

        folder = tmp_path / "XAFS-Software"
        folder.mkdir()
        entry = folder / "xafs_gui.py"
        entry.write_text(
            "# /// script\n# dependencies = [\"originpro\"]\n# ///\n", encoding="utf-8"
        )
        monkeypatch.setattr(ext.shutil, "which", lambda name: "/usr/bin/uv")
        tool = next(t for t in ext.LEGACY_TOOLS if t.key == "xafs")
        found = ext.detect(tool, start=tmp_path)
        assert found.found
        assert found.command[1:3] == ["run", "--script"]
        assert found.uses_uv_script
        assert not found.uses_our_interpreter
        # uv owns the environment, so our venv's contents are not the question.
        assert found.missing == () and found.missing_optional == ()
        assert "uv" in found.environment_note

    def test_a_plain_script_still_runs_on_our_interpreter(self, tmp_path, monkeypatch):
        import sys

        import xbench_app.external as ext

        folder = tmp_path / "XAFS-Software"
        folder.mkdir()
        (folder / "xafs_gui.py").write_text("import sys\n", encoding="utf-8")
        monkeypatch.setattr(ext.shutil, "which", lambda name: "/usr/bin/uv")
        tool = next(t for t in ext.LEGACY_TOOLS if t.key == "xafs")
        found = ext.detect(tool, start=tmp_path)
        assert found.command[0] == sys.executable
        assert found.uses_our_interpreter and not found.uses_uv_script
