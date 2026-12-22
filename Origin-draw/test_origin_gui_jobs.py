from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import ParamSpec

import pytest

from origin_job_protocol import JobAction, OriginJobRequest

P = ParamSpec("P")


class FakeButton:
    def __init__(self) -> None:
        self.state: str = "normal"

    def configure(self, *, state: str) -> None:
        self.state = state


class FakeRoot:
    def __init__(self) -> None:
        self.after_calls: int = 0
        self.exists: bool = True

    def after(self, delay_ms: int, callback: Callable[P, None], *args: P.args, **kwargs: P.kwargs) -> str:
        assert delay_ms == 0
        self.after_calls += 1
        callback(*args, **kwargs)
        return "after-token"

    def winfo_exists(self) -> bool:
        return self.exists

    def destroy(self) -> None:
        self.exists = False


class ErrorRecorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.event: threading.Event = threading.Event()

    def __call__(self, title: str, message: str, details: str) -> None:
        self.calls.append((title, message, details))
        self.event.set()

    def last(self) -> tuple[str, str, str]:
        return self.calls[-1]


def test_gui_survives_worker_exit_37_and_can_retry(tmp_path: Path) -> None:
    from origin_gui_jobs import JobRunner

    root = FakeRoot()
    logs: list[str] = []
    errors = ErrorRecorder()
    button = FakeButton()
    runner = JobRunner(
        root,
        logs.append,
        errors,
        worker_script=Path("tests/fixtures/worker_exit.py").resolve(),
        base_run_dir=tmp_path / "runs",
    )
    runner.register_action(button)

    submitted = runner.submit(_request(tmp_path, "exit37"), lambda: None)

    assert submitted is True
    assert errors.event.wait(5), "worker exit37 should report an error"
    assert root.winfo_exists()
    assert runner.busy is False
    assert button.state == "normal"
    error_text = "\n".join(errors.last())
    assert "exit code 37" in error_text
    assert "fixture-exit37" in error_text
    run_dir = tmp_path / "runs" / "exit37"
    assert (run_dir / "request.json").is_file()
    assert (run_dir / "stdout.log").is_file()
    assert (run_dir / "stderr.log").is_file()
    assert (run_dir / "events.jsonl").is_file()
    assert any(str(run_dir) in line for line in logs)

    success_script = _write_worker(tmp_path, "worker_success.py", _success_worker_source())
    runner.worker_script = success_script
    success = threading.Event()
    errors.event.clear()
    assert runner.submit(_request(tmp_path, "retry-ok"), success.set) is True
    assert success.wait(5), "runner should accept a second successful job"
    assert not errors.event.wait(0.01)
    assert runner.busy is False
    assert button.state == "normal"
    runner.close()


def test_success_runs_ui_callback_and_persists_events(tmp_path: Path) -> None:
    from origin_gui_jobs import JobRunner

    root = FakeRoot()
    logs: list[str] = []
    errors = ErrorRecorder()
    button = FakeButton()
    success = threading.Event()
    runner = JobRunner(
        root,
        logs.append,
        errors,
        worker_script=_write_worker(tmp_path, "worker_success.py", _success_worker_source()),
        base_run_dir=tmp_path / "runs",
    )
    runner.register_action(button)

    submitted = runner.submit(_request(tmp_path, "success"), success.set)

    assert submitted is True
    assert button.state == "disabled"
    assert success.wait(5), "success event should run the UI callback"
    assert errors.calls == []
    assert runner.busy is False
    assert button.state == "normal"
    assert root.after_calls > 0
    events = (tmp_path / "runs" / "success" / "events.jsonl").read_text(encoding="utf-8")
    assert '"event":"success"' in events
    assert any("run log" in line for line in logs)
    runner.close()


@pytest.mark.parametrize(
    ("script_name", "source", "expected"),
    [
        ("worker_no_success.py", "print_phase", "without a success event"),
        ("worker_bad_json.py", "print_bad_json", "invalid worker JSON"),
    ],
)
def test_worker_protocol_failures_restore_ui(
    tmp_path: Path,
    script_name: str,
    source: str,
    expected: str,
) -> None:
    from origin_gui_jobs import JobRunner

    root = FakeRoot()
    errors = ErrorRecorder()
    button = FakeButton()
    runner = JobRunner(
        root,
        lambda text: None,
        errors,
        worker_script=_write_worker(tmp_path, script_name, _worker_source(source)),
        base_run_dir=tmp_path / "runs",
    )
    runner.register_action(button)

    assert runner.submit(_request(tmp_path, script_name), lambda: None) is True

    assert errors.event.wait(5), "protocol failure should report an error"
    assert expected in "\n".join(errors.last())
    assert runner.busy is False
    assert button.state == "normal"
    runner.close()


def test_concurrent_submit_is_rejected(tmp_path: Path) -> None:
    from origin_gui_jobs import JobRunner

    root = FakeRoot()
    runner = JobRunner(
        root,
        lambda text: None,
        ErrorRecorder(),
        worker_script=_write_worker(tmp_path, "worker_slow.py", _slow_worker_source()),
        base_run_dir=tmp_path / "runs",
    )

    first = runner.submit(_request(tmp_path, "slow"), lambda: None)
    second = runner.submit(_request(tmp_path, "second"), lambda: None)

    assert first is True
    assert second is False
    runner.close()


def test_close_waits_for_worker_monitor_to_release_pipes(tmp_path: Path) -> None:
    from origin_gui_jobs import JobRunner

    root = FakeRoot()
    runner = JobRunner(
        root,
        lambda text: None,
        ErrorRecorder(),
        worker_script=_write_worker(tmp_path, "worker_slow.py", _slow_worker_source()),
        base_run_dir=tmp_path / "runs",
    )

    assert runner.submit(_request(tmp_path, "close-slow"), lambda: None) is True
    assert _wait_until(lambda: runner._process is not None)

    runner.close()

    assert runner.busy is False
    assert runner._process is None
    assert not [thread.name for thread in threading.enumerate() if thread.name.startswith("origin-worker-")]


def test_importing_job_runner_does_not_import_originpro() -> None:
    import origin_gui_jobs

    assert origin_gui_jobs.JobRunner is not None
    assert "originpro" not in sys.modules


def _request(tmp_path: Path, job_id: str) -> OriginJobRequest:
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    return OriginJobRequest(
        version=1,
        job_id=job_id,
        action=JobAction.SCAN,
        data_dir=data_dir.resolve(),
        output_opju=(tmp_path / "out.opju").resolve(),
        preview_dir=(tmp_path / "preview").resolve(),
        xye_axis="auto",
        xye_layout="auto",
        sample_labels={"sample": "Sample"},
    )


def _write_worker(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    _ = path.write_text(source, encoding="utf-8")
    return path


def _wait_until(predicate: Callable[[], bool], *, timeout_seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while not predicate():
        if time.monotonic() >= deadline:
            return predicate()
        _ = threading.Event().wait(0.01)
    return True


def _worker_source(kind: str) -> str:
    if kind == "print_phase":
        return _phase_worker_source()
    if kind == "print_bad_json":
        return "print('{bad json', flush=True)\n"
    raise AssertionError(kind)


def _phase_worker_source() -> str:
    return (
        "from __future__ import annotations\n"
        "import argparse, json\n"
        "from pathlib import Path\n"
        "parser = argparse.ArgumentParser()\n"
        'parser.add_argument("--request", required=True)\n'
        "args = parser.parse_args()\n"
        'request = json.loads(Path(args.request).read_text(encoding="utf-8"))\n'
        'print(json.dumps({"version":1,"job_id":request["job_id"],"event":"phase","phase":"phase-only","message":"phase only","artifacts":{}}, ensure_ascii=False, sort_keys=True), flush=True)\n'
    )


def _success_worker_source() -> str:
    return (
        "from __future__ import annotations\n"
        "import argparse, json\n"
        "from pathlib import Path\n"
        "parser = argparse.ArgumentParser()\n"
        'parser.add_argument("--request", required=True)\n'
        "args = parser.parse_args()\n"
        'request = json.loads(Path(args.request).read_text(encoding="utf-8"))\n'
        'for event, phase, message in (("phase", "started", "started"), ("success", "done", "done")):\n'
        '    print(json.dumps({"version":1,"job_id":request["job_id"],"event":event,"phase":phase,"message":message,"artifacts":{}}, ensure_ascii=False, sort_keys=True), flush=True)\n'
    )


def _slow_worker_source() -> str:
    return "from __future__ import annotations\nimport time\ntime.sleep(30)\n"
