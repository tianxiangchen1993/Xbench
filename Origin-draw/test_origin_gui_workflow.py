import sys
import tkinter as tk
from contextlib import ExitStack
from pathlib import Path
from tkinter import ttk
from unittest.mock import MagicMock, patch

import origin_gui_app as gui_app
import origin_total_scattering_gui as gui
from origin_export_panel import OriginExportPanel
from origin_gui_jobs import ActionButton, GuiServices, UiCallback
from origin_job_protocol import JobAction, OriginJobRequest


class _SubmittedJobs:
    def __init__(self) -> None:
        self.requests: list[OriginJobRequest] = []
        self.actions: list[ActionButton] = []

    def submit(self, request: OriginJobRequest, success_callback: UiCallback) -> bool:
        _ = success_callback
        self.requests.append(request)
        return True

    def register_action(self, button: ActionButton) -> None:
        self.actions.append(button)


class _FakeJobRunner(_SubmittedJobs):
    def __init__(self) -> None:
        super().__init__()
        self.busy = False
        self.closed = False

    def close(self) -> None:
        self.closed = True


_external_guard: ExitStack | None = None


def setup_module() -> None:
    global _external_guard
    assert "originpro" not in sys.modules
    forbidden = AssertionError("GUI workflow tests cannot use external GUI or worker surfaces")
    guard = ExitStack()
    _ = guard.enter_context(patch.object(tk.Misc, "mainloop", side_effect=forbidden))
    _ = guard.enter_context(patch.object(gui.messagebox, "showerror", side_effect=forbidden))
    _ = guard.enter_context(patch.object(gui.messagebox, "showinfo", side_effect=forbidden))
    _ = guard.enter_context(patch.object(gui.messagebox, "showwarning", side_effect=forbidden))
    _ = guard.enter_context(patch.object(gui_app, "JobRunner", side_effect=forbidden))
    _external_guard = guard


def teardown_module() -> None:
    guard = _external_guard
    if guard is not None:
        guard.close()
    assert "originpro" not in sys.modules


def _services(jobs: _SubmittedJobs) -> GuiServices:
    return GuiServices(
        submit=jobs.submit,
        log=lambda _text: None,
        set_status=lambda _text, _kind: None,
        register_action=jobs.register_action,
    )


def _write_data_file(path: Path, content: str = "0 1\n1 2\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content, encoding="utf-8")


def _hidden_root() -> tk.Tk:
    root = tk.Tk()
    try:
        root.withdraw()
        assert root.state() == "withdrawn"
    except tk.TclError:
        root.destroy()
        raise
    return root


def test_double_click_launcher_starts_the_gui() -> None:
    # Given
    launcher = Path(__file__).with_name("RunOrigin.cmd")

    # When
    command = launcher.read_text(encoding="utf-8")

    # Then
    assert "origin_web_app.py" in command
    assert "origin_gui_pyside.py" in command
    assert "legacy" in command
    assert "if errorlevel 1" in command.lower()


def test_runtime_files_pin_cpython_312() -> None:
    # Given
    project_dir = Path(__file__).parent

    # When
    python_version = (project_dir / ".python-version").read_text(encoding="utf-8")
    entry_metadata = (project_dir / "origin_total_scattering_gui.py").read_text(encoding="utf-8")
    core_metadata = (project_dir / "origin_total_scattering.py").read_text(encoding="utf-8")

    # Then
    assert python_version.strip() == "3.12"
    assert '# requires-python = ">=3.12,<3.13"' in entry_metadata
    assert '# requires-python = ">=3.12,<3.13"' in core_metadata


def test_runtime_guard_rejects_wrong_minor_or_pointer_width() -> None:
    # Given / When
    wrong_minor = gui._runtime_error((3, 13), 64)
    wrong_width = gui._runtime_error((3, 12), 32)

    # Then
    assert wrong_minor is not None
    assert "Python 3.12" in wrong_minor
    assert "3.13" in wrong_minor
    assert wrong_width is not None
    assert "64 bit" in wrong_width
    assert "32 bit" in wrong_width


def test_runtime_guard_logs_executable_and_exits_before_gui(capsys) -> None:
    # Given
    gui_constructor = MagicMock(side_effect=AssertionError("runtime guard must run first"))

    # When
    with (
        patch.object(gui, "OriginGui", gui_constructor),
        patch.object(gui, "_runtime_error", return_value="Requires Python 3.12 (64 bit)"),
        patch.object(gui.sys, "executable", r"C:\Python313\python.exe"),
        patch.object(gui.sys, "version", "3.13.5 (tags/v3.13.5:example, 64 bit (AMD64))"),
    ):
        exit_code = gui.main()
    captured = capsys.readouterr()

    # Then
    assert exit_code == 1
    gui_constructor.assert_not_called()
    assert r"C:\Python313\python.exe" in captured.err
    assert "3.13.5" in captured.err
    assert "Requires Python 3.12 (64 bit)" in captured.err


def test_gui_shell_has_only_generation_surface_and_replaced_busy_dialog() -> None:
    # Given
    app: gui.OriginGui | None = None
    runner = _FakeJobRunner()

    try:
        app = gui.OriginGui(job_runner=runner, start_hidden=True)

        # Then
        assert hasattr(app, "export_panel")
        assert not any(name.startswith("import_") for name in vars(app))
        assert not _widgets_of_type(app, ttk.Notebook)
        assert not any("OPJU Import" in text.upper() for text in _visible_text(app))

        # When
        runner.busy = True
        app._on_close()

        # Then
        assert app.status_var.get() == "A task is still running"
        assert not runner.closed
        assert app.winfo_exists()
    finally:
        if app is not None:
            runner.busy = False
            app.destroy()


def test_export_panel_presents_single_page_three_step_workflow() -> None:
    # Given
    root: tk.Tk | None = None
    jobs = _SubmittedJobs()

    try:
        root = _hidden_root()

        # When
        panel = OriginExportPanel(root, _services(jobs))

        # Then
        labels = _visible_text(panel)
        assert _index_of(labels, "1. Choose data directory") < _index_of(labels, "2. Confirm sample labels")
        assert _index_of(labels, "2. Confirm sample labels") < _index_of(labels, "3. Output path")
        assert any("Scan samples" in text for text in labels)
        assert any("Create Origin project" in text for text in labels)
    finally:
        if root is not None:
            root.destroy()


def test_scan_rows_edit_mapping_and_duplicate_warning(tmp_path: Path) -> None:
    # Given
    data_dir = tmp_path / "source"
    _write_data_file(data_dir / "Alpha-qmax20.xye", "0 1 0.1\n")
    _write_data_file(data_dir / "Alpha-qmax30.sq")
    _write_data_file(data_dir / "Beta-qmax20.gr")
    root: tk.Tk | None = None
    jobs = _SubmittedJobs()

    try:
        root = _hidden_root()
        panel = OriginExportPanel(root, _services(jobs))
        panel.data_dir_var.set(str(data_dir))
        panel.output_opju_var.set(str(tmp_path / "out.opju"))

        # When
        panel.scan_samples()
        assert panel.sample_table.label_mapping["Alpha"] == "Alpha"
        panel.sample_table.set_label("Alpha", "Sample Å")
        panel.run_export()

        # Then
        assert panel.sample_table.row_count == 2
        assert jobs.requests[-1].action is JobAction.EXPORT
        assert jobs.requests[-1].sample_labels["Alpha"] == "Sample Å"
        assert jobs.requests[-1].sample_labels["Alpha-qmax20"] == "Sample Å"
        assert jobs.requests[-1].sample_labels["Alpha-qmax30"] == "Sample Å"

        # When
        panel.sample_table.set_label("Beta", "Sample Å")
        panel.run_export()

        # Then
        assert len(jobs.requests) == 2
        assert panel.sample_table.has_warning
        assert not panel.sample_table.has_error
        assert "disabled" not in panel.export_button.state()
        assert "Duplicate label warning" in panel.sample_table.summary_var.get()
    finally:
        if root is not None:
            root.destroy()


def test_export_disabled_for_stale_scan_and_empty_label(tmp_path: Path) -> None:
    # Given
    data_dir = tmp_path / "source"
    other_dir = tmp_path / "other"
    _write_data_file(data_dir / "Alpha-qmax20.xye", "0 1 0.1\n")
    other_dir.mkdir()
    root: tk.Tk | None = None
    jobs = _SubmittedJobs()

    try:
        root = _hidden_root()
        panel = OriginExportPanel(root, _services(jobs))
        panel.data_dir_var.set(str(data_dir))

        # When
        panel.scan_samples()
        panel.sample_table.set_label("Alpha", "")
        panel.run_export()

        # Then
        assert jobs.requests == []
        assert panel.sample_table.has_error
        assert "disabled" in panel.export_button.state()
        assert panel.sample_table._rows["Alpha"].status_var.get() == "Sample label cannot be empty"

        # When
        panel.sample_table.set_label("Alpha", "Alpha")
        panel.data_dir_var.set(str(other_dir))
        panel.run_export()

        # Then
        assert jobs.requests == []
        assert panel.sample_table.is_stale
        assert "disabled" in panel.export_button.state()
    finally:
        if root is not None:
            root.destroy()


def test_file_metadata_change_marks_scan_stale_and_disables_export(tmp_path: Path) -> None:
    # Given
    data_dir = tmp_path / "source"
    data_file = data_dir / "Alpha-qmax20.xye"
    _write_data_file(data_file, "0 1 0.1\n")
    root: tk.Tk | None = None
    jobs = _SubmittedJobs()

    try:
        root = _hidden_root()
        panel = OriginExportPanel(root, _services(jobs))
        panel.data_dir_var.set(str(data_dir))
        panel.scan_samples()
        assert "disabled" not in panel.export_button.state()

        # When
        _write_data_file(data_dir / "Beta-qmax20.gr")
        panel._update_action_states()

        # Then
        assert panel.sample_table.is_stale
        assert "disabled" in panel.export_button.state()
        panel.run_export()
        assert jobs.requests == []

        # When
        panel.scan_samples()
        _write_data_file(data_file, "0 1 0.1\n1 2 0.2\n")
        panel.sample_table.set_label("Alpha", "Alpha")

        # Then
        assert panel.sample_table.is_stale
        assert "disabled" in panel.export_button.state()
        panel.run_export()
        assert jobs.requests == []
    finally:
        if root is not None:
            root.destroy()


def _widgets_of_type[T](widget: tk.Misc, kind: type[T]) -> list[T]:
    found: list[T] = []
    for child in widget.winfo_children():
        if isinstance(child, kind):
            found.append(child)
        found.extend(_widgets_of_type(child, kind))
    return found


def _visible_text(widget: tk.Misc) -> list[str]:
    labels: list[str] = []
    for child in widget.winfo_children():
        try:
            raw_text: str = child.tk.call(str(child), "cget", "-text")
        except tk.TclError:
            text = ""
        else:
            text = raw_text
        if text:
            labels.append(text)
        labels.extend(_visible_text(child))
    return labels


def _index_of(labels: list[str], needle: str) -> int:
    for index, label in enumerate(labels):
        if needle in label:
            return index
    raise AssertionError(f"{needle!r} not found in {labels!r}")
