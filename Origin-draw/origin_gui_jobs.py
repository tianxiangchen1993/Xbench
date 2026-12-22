from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, ParamSpec, Protocol

from origin_gui_theme import StatusKind
from origin_job_protocol import (
    OriginJobEvent,
    OriginJobProtocolError,
    OriginJobRequest,
    parse_origin_job_event_json,
    serialize_origin_job_event,
    serialize_origin_job_request,
)

P = ParamSpec("P")
RUNS_DIR_NAME: Final = "OriginDraw"

type UiCallback = Callable[[], None]
type WorkerJob = OriginJobRequest
type JobFailure = tuple[str, str]


class TkRootScheduler(Protocol):
    def after(self, delay_ms: int, callback: Callable[P, None], *args: P.args, **kwargs: P.kwargs) -> str: ...


class ActionButton(Protocol):
    def configure(self, *, state: str) -> None: ...


@dataclass(frozen=True, slots=True)
class GuiServices:
    submit: Callable[[OriginJobRequest, UiCallback], bool]
    log: Callable[[str], None]
    set_status: Callable[[str, StatusKind], None]
    register_action: Callable[[ActionButton], None]


@dataclass(frozen=True, slots=True)
class _RunContext:
    request: OriginJobRequest
    success_callback: UiCallback
    run_dir: Path
    request_path: Path
    stdout_path: Path
    stderr_path: Path
    events_path: Path
    result_path: Path


class JobRunner:
    def __init__(
        self,
        root: TkRootScheduler,
        on_log: Callable[[str], None],
        on_error: Callable[[str, str, str], None],
        *,
        worker_script: Path | None = None,
        base_run_dir: Path | None = None,
    ) -> None:
        self.root: TkRootScheduler = root
        self.on_log: Callable[[str], None] = on_log
        self.on_error: Callable[[str, str, str], None] = on_error
        self.worker_script: Path = worker_script or Path(__file__).with_name("origin_worker.py")
        self.base_run_dir: Path = base_run_dir or _default_base_run_dir()
        self.busy: bool = False
        self.action_buttons: list[ActionButton] = []
        self._process: subprocess.Popen[str] | None = None
        self._monitor_thread: threading.Thread | None = None
        self._process_ready: threading.Event = threading.Event()
        self._process_lock: threading.Lock = threading.Lock()

    def register_action(self, button: ActionButton) -> None:
        self.action_buttons.append(button)

    def submit(self, request: OriginJobRequest, success_callback: UiCallback) -> bool:
        if self.busy:
            self._schedule(self.on_log, "Existing Origin Task in progress, Submission declined.")
            return False
        self.busy = True
        self._schedule(self._set_buttons_state, tk.DISABLED)
        self._process_ready.clear()
        try:
            context = self._prepare_context(request, success_callback)
        except OSError as error:
            self._schedule(
                self._finish_error,
                ("Cannot create Origin job directory", str(error)),
            )
            return True
        self._schedule(self.on_log, f"Origin worker run log: {context.run_dir}")
        monitor_thread = threading.Thread(target=self._run_process, args=(context,), name=f"origin-worker-monitor-{request.job_id}", daemon=True)
        with self._process_lock:
            self._monitor_thread = monitor_thread
        monitor_thread.start()
        return True

    def close(self) -> None:
        with self._process_lock:
            process = self._process
            monitor_thread = self._monitor_thread
        if process is None and monitor_thread is not None and monitor_thread.is_alive():
            _ = self._process_ready.wait(timeout=1)
            with self._process_lock:
                process = self._process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                _ = process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                _ = process.wait(timeout=5)
        if monitor_thread is not None and monitor_thread is not threading.current_thread():
            monitor_thread.join(timeout=5)

    def _prepare_context(self, request: OriginJobRequest, success_callback: UiCallback) -> _RunContext:
        run_dir = self.base_run_dir / request.job_id
        run_dir.mkdir(parents=True, exist_ok=False)
        context = _RunContext(
            request=request,
            success_callback=success_callback,
            run_dir=run_dir,
            request_path=run_dir / "request.json",
            stdout_path=run_dir / "stdout.log",
            stderr_path=run_dir / "stderr.log",
            events_path=run_dir / "events.jsonl",
            result_path=run_dir / "result.json",
        )
        _ = context.request_path.write_text(serialize_origin_job_request(request), encoding="utf-8")
        _ = context.stdout_path.write_text("", encoding="utf-8")
        _ = context.stderr_path.write_text("", encoding="utf-8")
        _ = context.events_path.write_text("", encoding="utf-8")
        return context

    def _run_process(self, context: _RunContext) -> None:
        try:
            failure = self._collect_process(context)
        except OSError as error:
            self._process_ready.set()
            failure = ("Origin worker pipe interrupted", str(error))
        if failure is None:
            self._schedule(self._finish_success, context.success_callback)
            return
        self._schedule(self._finish_error, failure)

    def _collect_process(self, context: _RunContext) -> JobFailure | None:
        process = subprocess.Popen([sys.executable, "-X", "utf8", "-u", str(self.worker_script), "--request", str(context.request_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", cwd=Path(__file__).resolve().parent)
        with self._process_lock:
            self._process = process
        self._process_ready.set()
        stderr_errors: list[str] = []
        stderr_thread = threading.Thread(target=self._copy_stderr, args=(process, context.stderr_path, stderr_errors), name=f"origin-worker-stderr-{context.request.job_id}", daemon=True)
        stderr_thread.start()
        stdout_error, last_phase, saw_success = self._copy_stdout(process, context)
        return_code = process.wait()
        stderr_thread.join(timeout=5)
        with self._process_lock:
            if self._process is process:
                self._process = None
            if self._monitor_thread is threading.current_thread():
                self._monitor_thread = None
        failure = self._failure_from_result(context, return_code, stdout_error, stderr_errors, last_phase, saw_success)
        result = {"exit_code": return_code, "last_phase": last_phase, "success": failure is None}
        _ = context.result_path.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        return failure

    def _copy_stdout(self, process: subprocess.Popen[str], context: _RunContext) -> tuple[str | None, str | None, bool]:
        stream = process.stdout
        if stream is None:
            return "stdout pipe unavailable", None, False
        parse_error: str | None = None
        last_phase: str | None = None
        saw_success = False
        with stream, context.stdout_path.open("a", encoding="utf-8") as stdout_log, context.events_path.open("a", encoding="utf-8") as events_log:
            for line in stream:
                _ = stdout_log.write(line)
                stdout_log.flush()
                event = self._parse_stdout_line(line, context.request.job_id)
                if isinstance(event, str):
                    parse_error = parse_error or event
                    continue
                if event.event == "error":
                    parse_error = parse_error or event.message
                last_phase = event.phase
                saw_success = saw_success or event.event == "success"
                _ = events_log.write(serialize_origin_job_event(event) + "\n")
                events_log.flush()
                self._schedule(self.on_log, f"[{event.phase}] {event.message}")
        return parse_error, last_phase, saw_success

    def _parse_stdout_line(self, line: str, job_id: str) -> OriginJobEvent | str:
        try:
            event = parse_origin_job_event_json(line)
        except OriginJobProtocolError as error:
            return f"invalid worker JSON: {error}"
        if event.job_id != job_id:
            return f"invalid worker JSON: event job_id {event.job_id!r} does not match {job_id!r}"
        return event

    def _copy_stderr(self, process: subprocess.Popen[str], stderr_path: Path, errors: list[str]) -> None:
        stream = process.stderr
        if stream is None:
            errors.append("stderr pipe unavailable")
            return
        try:
            with stream, stderr_path.open("a", encoding="utf-8") as stderr_log:
                for line in stream:
                    _ = stderr_log.write(line)
                    stderr_log.flush()
        except OSError as error:
            errors.append(str(error))

    def _failure_from_result(self, context: _RunContext, return_code: int, stdout_error: str | None, stderr_errors: list[str], last_phase: str | None, saw_success: bool) -> JobFailure | None:
        details = _format_details(context, last_phase, stderr_errors)
        if stdout_error is not None:
            return stdout_error, details
        if return_code != 0:
            return f"Origin worker exited with exit code {return_code}", details
        if not saw_success:
            return "Origin worker exited without a success event", details
        return None

    def _finish_success(self, callback: UiCallback) -> None:
        try:
            callback()
        finally:
            self._restore_ui()

    def _finish_error(self, failure: JobFailure) -> None:
        message, details = failure
        self.on_log(f"Origin worker error: {message}")
        self.on_log(details)
        try:
            self.on_error("Origin Task failed", message, details)
        finally:
            self._restore_ui()

    def _restore_ui(self) -> None:
        self.busy = False
        self._set_buttons_state(tk.NORMAL)

    def _set_buttons_state(self, state: str) -> None:
        for button in self.action_buttons:
            button.configure(state=state)

    def _schedule(self, callback: Callable[P, None], *args: P.args, **kwargs: P.kwargs) -> None:
        try:
            _ = self.root.after(0, callback, *args, **kwargs)
        except (RuntimeError, tk.TclError):
            return


def _default_base_run_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / RUNS_DIR_NAME / "runs"
    return Path.home() / "AppData" / "Local" / RUNS_DIR_NAME / "runs"


def _format_details(context: _RunContext, last_phase: str | None, stderr_errors: list[str]) -> str:
    phase = last_phase or "none"
    stderr_status = "; ".join(stderr_errors) if stderr_errors else "ok"
    return "\n".join([f"last phase: {phase}", f"run log: {context.run_dir}", f"stdout: {context.stdout_path}", f"stderr: {context.stderr_path}", f"stderr reader: {stderr_status}"])
