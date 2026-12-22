import hashlib
import json
import subprocess
import sys
from csv import reader
from dataclasses import replace
from pathlib import Path
from typing import Literal, assert_never

import pytest

import origin_total_scattering as automation
import origin_worker
from origin_job_protocol import (
    JobAction,
    OriginJobProtocolError,
    OriginJobRequest,
    parse_origin_job_event_json,
    serialize_origin_job_request,
)


class SimulatedNativeCrash(RuntimeError):
    pass


type NativeJobAction = Literal[JobAction.PREVIEW, JobAction.EXPORT, JobAction.VERIFY]


def _write_data_file(path: Path, content: str = "0 1\n1 2\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content, encoding="utf-8")


def _request(tmp_path: Path, action: JobAction = JobAction.SCAN) -> OriginJobRequest:
    data_dir = tmp_path / "Data set"
    return OriginJobRequest(
        version=1,
        job_id="job-Unicode-001",
        action=action,
        data_dir=data_dir.resolve(),
        output_opju=(tmp_path / "out.opju").resolve(),
        preview_dir=(tmp_path / "preview").resolve(),
        xye_axis="auto",
        xye_layout="auto",
        sample_labels={"Alpha": "Sample Å"},
    )


def _write_request(path: Path, request: OriginJobRequest) -> Path:
    path.write_text(serialize_origin_job_request(request), encoding="utf-8")
    return path


def _run_worker(request_path: Path, timeout: int = 10) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-u", "origin_worker.py", "--request", str(request_path)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )


def _stdout_events(stdout: str):
    return [parse_origin_job_event_json(line) for line in stdout.splitlines() if line]


def _read_origin_pids() -> frozenset[int]:
    completed = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Origin64.exe", "/FO", "CSV", "/NH"],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    rows = reader(completed.stdout.splitlines())
    return frozenset(int(row[1]) for row in rows if row and row[0].casefold() == "origin64.exe")


def test_worker_scan_subprocess_returns_rows_without_originpro_import(
    tmp_path: Path,
) -> None:
    # Given
    request = _request(tmp_path)
    _write_data_file(request.data_dir / "Alpha-qmax20.xye", "0 1 0.1\n")
    request_path = _write_request(tmp_path / "request.json", request)

    # When
    completed = _run_worker(request_path)

    # Then
    assert completed.returncode == 0, completed.stderr
    events = _stdout_events(completed.stdout)
    assert [event.event for event in events] == ["phase", "success"]
    assert {event.job_id for event in events} == {request.job_id}
    scan_result_path = events[-1].artifacts["scan_result"]
    payload = json.loads(scan_result_path.read_text(encoding="utf-8"))
    assert payload["originpro_imported"] is False
    assert payload["rows"][0]["source_key"] == "Alpha"
    assert payload["rows"][0]["detected_label"] == "Alpha"


def test_worker_protocol_error_returns_two_before_origin_import(
    tmp_path: Path,
) -> None:
    # Given
    request = json.loads(serialize_origin_job_request(_request(tmp_path, JobAction.EXPORT)))
    del request["data_dir"]
    request_path = tmp_path / "bad-request.json"
    request_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")

    # When
    completed = _run_worker(request_path)

    # Then
    assert completed.returncode == 2
    events = _stdout_events(completed.stdout)
    assert [event.event for event in events] == ["error"]
    assert events[0].phase == "protocol"
    assert events[0].job_id == "job-Unicode-001"
    assert "data_dir" in events[0].message
    assert "originpro" not in sys.modules


def test_worker_business_error_returns_one(tmp_path: Path) -> None:
    # Given
    request = _request(tmp_path)
    request_path = _write_request(tmp_path / "request.json", request)

    # When
    completed = _run_worker(request_path)

    # Then
    assert completed.returncode == 1
    events = _stdout_events(completed.stdout)
    assert [event.event for event in events] == ["phase", "error"]
    assert {event.job_id for event in events} == {request.job_id}
    assert events[-1].phase == "scan"
    assert str(request.data_dir) in events[-1].message


def test_worker_export_transaction_publishes_unique_final_without_startfile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Given
    request = replace(_request(tmp_path, JobAction.EXPORT), job_id="job-export")
    request.output_opju.write_bytes(b"old project")
    request_path = _write_request(tmp_path / "request.json", request)
    saved_paths: list[Path] = []
    startfile_calls: list[Path] = []

    def save_success(root: Path, output: Path, **kwargs) -> int:
        saved_paths.append(output)
        output.write_bytes(b"new project")
        return 4

    monkeypatch.setattr(automation, "export_to_origin", save_success)
    monkeypatch.setattr(
        automation.os,
        "startfile",
        lambda path: startfile_calls.append(Path(path)),
        raising=False,
    )

    # When
    return_code = origin_worker.run_worker(request_path)

    # Then
    captured = capsys.readouterr()
    events = _stdout_events(captured.out)
    final_output = request.output_opju.with_stem("out_1")
    assert return_code == 0
    assert [event.event for event in events] == ["phase", "success"]
    assert events[-1].artifacts["output_opju"] == final_output
    assert request.output_opju.read_bytes() == b"old project"
    assert final_output.read_bytes() == b"new project"
    assert saved_paths == [request.output_opju.parent / ".partial-job-export.opju"]
    assert startfile_calls == []
    assert not list(request.output_opju.parent.glob(".partial-job-export*.opju"))


def test_worker_export_transaction_failure_preserves_existing_output_and_save_phase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Given
    request = replace(_request(tmp_path, JobAction.EXPORT), job_id="job-fail")
    request.output_opju.write_bytes(b"old project")
    old_hash = hashlib.sha256(request.output_opju.read_bytes()).hexdigest()
    request_path = _write_request(tmp_path / "request.json", request)

    def save_failure(root: Path, output: Path, **kwargs) -> int:
        output.write_bytes(b"partial project")
        raise automation.OriginSaveError(output)

    monkeypatch.setattr(automation, "export_to_origin", save_failure)

    # When
    return_code = origin_worker.run_worker(request_path)

    # Then
    captured = capsys.readouterr()
    events = _stdout_events(captured.out)
    assert return_code == 1
    assert [event.event for event in events] == ["phase", "error"]
    assert events[-1].phase == "save"
    assert hashlib.sha256(request.output_opju.read_bytes()).hexdigest() == old_hash
    assert not request.output_opju.with_stem("out_1").exists()
    assert not list(request.output_opju.parent.glob(".partial-job-fail*.opju"))


@pytest.mark.parametrize(
    ("action", "native_phase"),
    [
        (JobAction.PREVIEW, "origin_render_preview"),
        (JobAction.EXPORT, "origin_save"),
        (JobAction.VERIFY, "origin_verify_open_project"),
    ],
)
def test_worker_flushes_last_native_phase_before_action_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    action: NativeJobAction,
    native_phase: str,
) -> None:
    # Given
    request = replace(_request(tmp_path, action), job_id=f"job-{action.value}")
    request_path = _write_request(tmp_path / "request.json", request)
    native_message = "2/7 kind=gr sample=sample graph=line api=data-load"

    def fail_after_progress(*args, **kwargs):
        kwargs["progress_callback"](native_phase, native_message)
        raise SimulatedNativeCrash(f"simulated {action.value} native crash")

    match action:
        case JobAction.PREVIEW:
            monkeypatch.setattr(automation, "preview_origin_graphs", fail_after_progress)
        case JobAction.EXPORT:
            monkeypatch.setattr(automation, "export_to_origin_transactionally", fail_after_progress)
        case JobAction.VERIFY:
            monkeypatch.setattr(automation, "verify_preview_matches_export", fail_after_progress)
        case unreachable:
            assert_never(unreachable)

    # When
    return_code = origin_worker.run_worker(request_path)

    # Then
    events = _stdout_events(capsys.readouterr().out)
    assert return_code == 1
    assert [event.phase for event in events[-2:]] == [
        native_phase,
        "save" if action is JobAction.EXPORT else action.value,
    ]
    assert [event.event for event in events[-2:]] == ["phase", "error"]
    assert events[-2].message == native_message


def test_worker_events_flush_in_order_before_process_exit(tmp_path: Path) -> None:
    # Given
    request = _request(tmp_path)
    _write_data_file(request.data_dir / "Alpha-qmax20.xye", "0 1 0.1\n")
    request_path = _write_request(tmp_path / "request.json", request)

    # When
    process = subprocess.Popen(
        [sys.executable, "-u", "origin_worker.py", "--request", str(request_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert process.stdout is not None
    first_line = process.stdout.readline()
    stdout_tail, stderr = process.communicate(timeout=10)

    # Then
    assert process.returncode == 0, stderr
    phase = parse_origin_job_event_json(first_line)
    remaining = _stdout_events(stdout_tail)
    assert phase.event == "phase"
    assert remaining[-1].event == "success"
    assert phase.job_id == remaining[-1].job_id == request.job_id


def test_worker_rejects_malformed_request_file(tmp_path: Path) -> None:
    # Given
    request_path = tmp_path / "malformed.json"
    request_path.write_text("{", encoding="utf-8")

    # When
    completed = _run_worker(request_path)

    # Then
    assert completed.returncode == 2
    events = _stdout_events(completed.stdout)
    assert events[0].event == "error"
    assert events[0].phase == "protocol"
    assert "json" in events[0].message


def test_worker_event_parser_still_rejects_bad_output() -> None:
    # Given / When / Then
    with pytest.raises(OriginJobProtocolError):
        parse_origin_job_event_json('{"event":"success"}')


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows tasklist")
def test_origin_pid_baseline_probe_is_read_only() -> None:
    # Given: this probe only invokes Windows tasklist; it never imports originpro.
    before = _read_origin_pids()

    # When: no Origin operation is performed.
    after = _read_origin_pids()

    # Then
    assert after == before
    assert "originpro" not in sys.modules
