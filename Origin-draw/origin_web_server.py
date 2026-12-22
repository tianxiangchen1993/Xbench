"""Local Web Backend: as React + Astryx Web interface JSON API, Reuse existing Origin worker Worker process.

Listen only on 127.0.0.1, All /api requests require a random startup token, and validate Host header to prevent DNS rebinding.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from origin_gui_jobs import JobRunner
from origin_job_protocol import (
    PROTOCOL_VERSION,
    JobAction,
    OriginJobProtocolError,
    OriginJobRequest,
    parse_plot_ranges,
    parse_selection,
    parse_switch,
)
from origin_plot_plan import GraphPlan, build_graph_plans
from origin_plot_style import style_spec
from origin_sample_labels import (
    SampleLabelsInvalid,
    SampleLabelsValid,
    SampleScanResult,
    is_scan_stale,
    scan_samples,
    validate_sample_labels,
)
from origin_total_scattering import (
    DataFormatError,
    Dataset,
    available_output,
    discover_data,
    read_dataset,
)

WEB_DIST: Final = Path(__file__).with_name("web") / "dist"
PICK_SCRIPT: Final = Path(__file__).with_name("origin_web_pick.py")
MAX_BODY_BYTES: Final = 1_000_000
AXIS_MODES: Final = ("auto", "xrd", "nd")
LAYOUT_MODES: Final = ("auto", "standard", "rietveld")
SUBMIT_ACTIONS: Final = {
    "preview": JobAction.PREVIEW,
    "export": JobAction.EXPORT,
    "verify": JobAction.VERIFY,
}
MAX_PLOT_POINTS: Final = 3000
IMAGE_VARIANTS: Final = {"main": "", "preview": "preview", "exported": "exported", "diff": "diff"}
RENDER_DONE_PATTERN: Final = re.compile(r"^\[origin_render_done\] (\d+)/(\d+)")

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


class _InlineScheduler:
    """JobRunner scheduler: Process callbacks on the monitor thread, State managed by OriginWebService protected by a lock."""

    def after(self, delay_ms: int, callback: Any, *args: Any, **kwargs: Any) -> str:
        callback(*args, **kwargs)
        return ""


@dataclass(slots=True)
class _Job:
    job_id: str
    action: str
    status: str = "running"
    message: str = ""
    details: str = ""
    preview_dir: Path | None = None
    output: Path | None = None
    data_dir: Path | None = None
    xye_axis: str = "auto"
    xye_layout: str = "auto"
    selected_files: tuple[str, ...] | None = None
    compose: bool = True
    powerpoint: bool = False
    started_at: float = field(default_factory=time.time)


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra or {}


def _settings_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "OriginDraw" / "web_settings.json"


def graph_image_name(graph_id: str) -> str:
    return f"{graph_id}.png"


def decimate(x: tuple[float, ...], y: tuple[float, ...], limit: int = MAX_PLOT_POINTS) -> tuple[list[float], list[float]]:
    """above limit points retain local extrema/Maximum, preserve peaks. otherwise keep original data."""
    count = min(len(x), len(y))
    if count <= limit:
        return [_round(value) for value in x[:count]], [_round(value) for value in y[:count]]
    buckets = limit // 2
    xs: list[float] = []
    ys: list[float] = []
    for index in range(buckets):
        start, stop = index * count // buckets, (index + 1) * count // buckets
        window = range(start, max(stop, start + 1))
        low = min(window, key=lambda i: y[i])
        high = max(window, key=lambda i: y[i])
        for i in sorted({low, high}):
            xs.append(_round(x[i]))
            ys.append(_round(y[i]))
    return xs, ys


def _round(value: float) -> float:
    return float(f"{value:.7g}")


class OriginWebService:
    def __init__(self, *, runner: JobRunner | None = None, settings_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._settings_path = settings_path or _settings_path()
        self._scan: SampleScanResult | None = None
        self._dataset_cache: dict[tuple[str, str, str, tuple[str, ...] | None], list[Dataset]] = {}
        self._job: _Job | None = None
        self._logs: list[str] = []
        self._progress: tuple[int, int] | None = None
        self.last_ping = time.monotonic()
        self.bye_at: float | None = None
        self.seen_client = False
        self.runner = runner or JobRunner(_InlineScheduler(), self._append_log, self._on_job_error)

    # ── Settings ────────────────────────────────────────────────────────────

    def defaults(self) -> dict[str, Any]:
        cwd = Path.cwd()
        saved = self._load_settings()
        return {
            "data_dir": saved.get("data_dir", str(cwd)),
            "output": saved.get("output", str((cwd / "output.opju").resolve())),
            "preview_dir": saved.get("preview_dir", str((cwd / "preview_png").resolve())),
            "xye_axis": saved.get("xye_axis", "auto") if saved.get("xye_axis") in AXIS_MODES else "auto",
            "xye_layout": saved.get("xye_layout", "auto") if saved.get("xye_layout") in LAYOUT_MODES else "auto",
        }

    def _load_settings(self) -> dict[str, Any]:
        try:
            loaded = json.loads(self._settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def _save_settings(self, values: dict[str, Any]) -> None:
        try:
            self._settings_path.parent.mkdir(parents=True, exist_ok=True)
            self._settings_path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
        except OSError:
            return


    def scan(self, data_dir_text: str) -> dict[str, Any]:
        data_dir = _require_path("data_dir", data_dir_text)
        try:
            result = scan_samples(data_dir)
        except (NotADirectoryError, OSError) as error:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"Scan failed: {error}") from error
        with self._lock:
            self._scan = result
            self._dataset_cache.clear()
        return {
            "data_dir": str(result.data_dir),
            "suggested_output": str(result.data_dir / f"{result.data_dir.name}_Origin.opju"),
            "rows": [
                {
                    "source_key": row.source_key,
                    "detected_label": row.detected_label,
                    "file_count": row.file_count,
                    "data_kinds": [kind.value for kind in row.data_kinds],
                    "files": [{"path": path.relative_to(result.data_dir).as_posix(), "kind": kind.value}
                              for path, kind in row.files],
                }
                for row in result.rows
            ],
        }

    @staticmethod
    def _selection(value: Any) -> tuple[str, ...] | None:
        try:
            return parse_selection(value)
        except OriginJobProtocolError as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, exc.reason) from exc

    @staticmethod
    def _subset(scan: SampleScanResult, files: tuple[str, ...] | None) -> SampleScanResult:
        from origin_sample_labels import selected_scan
        try:
            return selected_scan(scan, files)
        except ValueError as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from exc

    def validate(self, labels: dict[str, str], selected_files: Any = None) -> dict[str, Any]:
        with self._lock:
            scan = self._scan
        if scan is None:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Scan samples first")
        validation = validate_sample_labels(self._subset(scan, self._selection(selected_files)), labels)
        warnings = [
            {"label": w.label, "source_keys": list(w.source_keys), "message": w.message}
            for w in validation.warnings
        ]
        match validation:
            case SampleLabelsInvalid(errors=errors):
                return {
                    "valid": False,
                    "errors": [{"source_key": e.source_key, "message": e.message} for e in errors],
                    "warnings": warnings,
                }
            case SampleLabelsValid():
                return {"valid": True, "errors": [], "warnings": warnings}

    # ── Live preview ────────────────────────────────────────────────────────

    def _datasets(self, data_dir: Path, axis: str, layout: str, selected_files: tuple[str, ...] | None = None) -> list[Dataset]:
        key = (str(data_dir), axis, layout, selected_files)
        with self._lock:
            cached = self._dataset_cache.get(key)
        if cached is not None:
            return cached
        try:
            files = discover_data(data_dir, selected_files)
            if not files:
                raise DataFormatError(data_dir, "Not found xye/iq/sq/fq/gr/lorch.gr/fgr Data")
            datasets = [read_dataset(item.path, xye_axis=axis, xye_layout=layout) for item in files]  # type: ignore[arg-type]
        except (DataFormatError, OSError) as error:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"Could not read data: {error}") from error
        with self._lock:
            self._dataset_cache = {key: datasets}
        return datasets

    def _plans(self, data_dir: Path, axis: str, layout: str, selected_files: tuple[str, ...] | None = None) -> list[GraphPlan]:
        return build_graph_plans(self._datasets(data_dir, axis, layout, selected_files))

    def plots(self, payload: dict[str, Any]) -> dict[str, Any]:
        data_dir = _require_path("data_dir", payload.get("data_dir"))
        axis = _choice("xye_axis", payload.get("xye_axis", "auto"), AXIS_MODES)
        layout = _choice("xye_layout", payload.get("xye_layout", "auto"), LAYOUT_MODES)
        graphs = []
        plans = self._plans(data_dir, axis, layout, self._selection(payload.get("selected_files")))
        for plan in plans:
            series = []
            if plan.zoom_of is None:
                for item in plan.series:
                    x, y = plan.series_arrays(item)
                    xs, ys = decimate(x, y)
                    series.append(
                        {
                            "sample_key": item.sample_key,
                            "suffix": item.suffix,
                            "role": item.role,
                            "color": item.color,
                            "x": xs,
                            "y": ys,
                        }
                    )
            graphs.append(
                {
                    "id": plan.graph_id,
                    "title": plan.title,
                    "group": plan.group,
                    "kind": plan.kind.value,
                    "x_title": plan.x_title,
                    "y_title": plan.y_title,
                    "x_range": list(plan.x_range),
                    "y_range": list(plan.y_range),
                    "legend_corner": plan.legend_corner,
                    "zoom_of": plan.zoom_of,
                    "series": series,
                }
            )
        from origin_report import plan_report
        report = plan_report(plans)
        return {"style": style_spec(), "graphs": graphs, "panels": len(report.panels),
                "slides": 1 + len(report.slides), "objects": sum(len(slide.objects) for slide in report.slides)}

    # ── Job ────────────────────────────────────────────────────────────

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        action_name = _require_str("action", payload.get("action"))
        action = SUBMIT_ACTIONS.get(action_name)
        if action is None:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"Unsupported action: {action_name}")
        data_dir = _require_path("data_dir", payload.get("data_dir"))
        output = _require_path("output", payload.get("output"))
        preview_dir = _require_path("preview_dir", payload.get("preview_dir"))
        xye_axis = _choice("xye_axis", payload.get("xye_axis", "auto"), AXIS_MODES)
        xye_layout = _choice("xye_layout", payload.get("xye_layout", "auto"), LAYOUT_MODES)
        try:
            compose = parse_switch("compose", payload.get("compose", True))
            powerpoint = parse_switch("powerpoint", payload.get("powerpoint", False)) and action is JobAction.EXPORT
            plot_ranges = parse_plot_ranges(payload.get("plot_ranges", {}))
        except OriginJobProtocolError as error:
            raise ApiError(HTTPStatus.BAD_REQUEST, f"Invalid axis range: {error}") from error
        raw_labels = payload.get("labels", {})
        if not isinstance(raw_labels, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in raw_labels.items()
        ):
            raise ApiError(HTTPStatus.BAD_REQUEST, "labels Expected string mapping")

        with self._lock:
            scan = self._scan
            if self.runner.busy:
                raise ApiError(HTTPStatus.CONFLICT, "Existing Origin Task in progress")
        if scan is None:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Scan samples first")
        if is_scan_stale(scan, data_dir):
            raise ApiError(HTTPStatus.CONFLICT, "Data directory changed, Rescan the samples")
        selected = self._selection(payload.get("selected_files"))
        validation = validate_sample_labels(self._subset(scan, selected), raw_labels)
        if powerpoint and not compose:
            raise ApiError(HTTPStatus.BAD_REQUEST, "PowerPoint report requires Origin Combine graphs")
        if plot_ranges:
            valid_ids = {p.graph_id for p in self._plans(data_dir, xye_axis, xye_layout, selected)}
            if set(plot_ranges) - valid_ids:
                raise ApiError(HTTPStatus.BAD_REQUEST, "Graph pages changed, Refresh preview")
        if isinstance(validation, SampleLabelsInvalid):
            raise ApiError(
                HTTPStatus.BAD_REQUEST,
                "Correct the sample labels",
                {"errors": [{"source_key": e.source_key, "message": e.message} for e in validation.errors]},
            )

        if action is JobAction.EXPORT:
            if output.suffix.casefold() != ".opju":
                raise ApiError(HTTPStatus.BAD_REQUEST, "Origin project must have the .opju extension")
            output = available_output(output, powerpoint=powerpoint)
        request = OriginJobRequest(
            version=PROTOCOL_VERSION,
            job_id=uuid4().hex,
            action=action,
            data_dir=data_dir,
            output_opju=output,
            preview_dir=preview_dir,
            xye_axis=xye_axis,
            xye_layout=xye_layout,
            sample_labels=dict(validation.label_mapping),
            plot_ranges=plot_ranges,
            selected_files=selected, compose=compose, powerpoint=powerpoint,
        )
        job = _Job(
            request.job_id,
            action_name,
            preview_dir=preview_dir,
            output=output,
            data_dir=data_dir,
            xye_axis=xye_axis,
            xye_layout=xye_layout,
            selected_files=selected, compose=compose, powerpoint=powerpoint,
        )
        with self._lock:
            self._job = job
            self._logs = []
            self._progress = None
        self._save_settings(
            {
                "data_dir": str(data_dir),
                "output": str(output),
                "preview_dir": str(preview_dir),
                "xye_axis": xye_axis,
                "xye_layout": xye_layout,
            }
        )
        self._append_log(f"Submit job [{action_name}]: {data_dir}")
        if not self.runner.submit(request, lambda: self._on_job_success(job)):
            raise ApiError(HTTPStatus.CONFLICT, "Existing Origin Task in progress")
        return {"job_id": request.job_id, "output": str(output)}

    def snapshot(self, since: int = 0) -> dict[str, Any]:
        with self._lock:
            job = self._job
            logs = self._logs[since:]
            total = len(self._logs)
            progress = self._progress
            return {
                "busy": self.runner.busy,
                "job": None
                if job is None
                else {
                    "job_id": job.job_id,
                    "action": job.action,
                    "status": job.status,
                    "message": job.message,
                    "details": job.details,
                    "output": None if job.output is None else str(job.output),
                    "opju_saved": bool(job.output and job.action == "export" and job.status != "running" and job.output.is_file()),
                    "pptx": str(job.output.with_suffix(".pptx")) if job.powerpoint and job.output and job.status == "success" else None,
                    "elapsed": round(time.time() - job.started_at, 1),
                },
                "progress": None if progress is None else {"done": progress[0], "total": progress[1]},
                "logs": logs,
                "next": total,
            }

    def _job_plans(self, job: _Job) -> list[Any]:
        if job.data_dir is None:
            return []
        try:
            plans = self._plans(job.data_dir, job.xye_axis, job.xye_layout, job.selected_files)
            if job.compose:
                from origin_report import plan_report
                return [*plans, *plan_report(plans).panels]
            return plans
        except ApiError:
            return []

    def results(self) -> dict[str, Any]:
        with self._lock:
            job = self._job
        if job is None or job.preview_dir is None or job.status != "success":
            return {"previews": [], "verify": []}
        main_dir = self._main_dir(job)
        previews = []
        for plan in self._job_plans(job):
            path = main_dir / graph_image_name(plan.graph_id)
            if path.is_file():
                previews.append(
                    {
                        "id": plan.graph_id,
                        "title": plan.title,
                        "group": plan.group,
                        "version": path.stat().st_mtime_ns // 1_000_000,
                    }
                )
        return {"previews": previews, "verify": self._verify_rows(job)}

    def _verify_rows(self, job: _Job) -> list[dict[str, Any]]:
        if job.action != "verify" or job.status != "success" or job.preview_dir is None:
            return []
        try:
            data = json.loads((job.preview_dir / "verify_result.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        rows = []
        for plan in self._job_plans(job):
            item = data.get(plan.graph_id)
            if isinstance(item, dict):
                rows.append(
                    {
                        "id": plan.graph_id,
                        "title": plan.title,
                        "matches": bool(item.get("matches")),
                        "differing_pixels": item.get("differing_pixels", 0),
                        "max_channel_difference": item.get("max_channel_difference", 0),
                        "has_diff": item.get("diff_path") is not None,
                    }
                )
        return rows

    def image_path(self, graph_id: str, variant: str) -> Path:
        sub = IMAGE_VARIANTS.get(variant)
        with self._lock:
            job = self._job
        if sub is None or job is None or job.preview_dir is None:
            raise ApiError(HTTPStatus.NOT_FOUND, "No previews available")
        if graph_id not in {plan.graph_id for plan in self._job_plans(job)}:
            raise ApiError(HTTPStatus.NOT_FOUND, "Unknown graph")
        path = (job.preview_dir / sub if sub else self._main_dir(job)) / graph_image_name(graph_id)
        if not path.is_file():
            raise ApiError(HTTPStatus.NOT_FOUND, "Preview does not exist")
        return path

    @staticmethod
    def _main_dir(job: _Job) -> Path:
        assert job.preview_dir is not None
        return job.preview_dir / "preview" if job.action == "verify" else job.preview_dir


    def pick(self, mode: str, initial: str) -> dict[str, Any]:
        if mode not in ("dir", "save"):
            raise ApiError(HTTPStatus.BAD_REQUEST, "mode must be dir or save")
        completed = subprocess.run(
            [sys.executable, str(PICK_SCRIPT), mode, initial or str(Path.cwd())],
            capture_output=True,
            timeout=600,
            check=False,
        )
        if completed.returncode != 0:
            raise ApiError(HTTPStatus.INTERNAL_SERVER_ERROR, "Could not open system file picker")
        return {"path": completed.stdout.decode("utf-8", errors="replace").strip()}

    def reveal(self, target: str) -> dict[str, Any]:
        with self._lock:
            job = self._job
        if job is None:
            raise ApiError(HTTPStatus.NOT_FOUND, "No results yet")
        if target == "output" and job.output is not None:
            path = job.output
        elif target == "pptx" and job.powerpoint and job.output is not None and job.status == "success":
            path = job.output.with_suffix(".pptx")
        elif target == "preview" and job.preview_dir is not None:
            path = job.preview_dir
        else:
            raise ApiError(HTTPStatus.BAD_REQUEST, "target must be output, pptx or preview")
        if path.is_file():
            subprocess.Popen(["explorer", f"/select,{path}"])
        elif path.is_dir():
            os.startfile(path)
        else:
            raise ApiError(HTTPStatus.NOT_FOUND, "Path does not exist")
        return {"ok": True}

    def state(self) -> dict[str, Any]:
        return {"defaults": self.defaults(), **self.snapshot(0)}

    def close(self) -> None:
        self.runner.close()


    def _append_log(self, text: str) -> None:
        with self._lock:
            self._logs.append(text)
            match = RENDER_DONE_PATTERN.match(text)
            if match:
                self._progress = (int(match.group(1)), int(match.group(2)))

    def _on_job_success(self, job: _Job) -> None:
        with self._lock:
            job.status = "success"

    def _on_job_error(self, title: str, message: str, details: str) -> None:
        with self._lock:
            if self._job is not None:
                self._job.status = "error"
                self._job.message = message
                self._job.details = details


def _require_str(field_name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{field_name} cannot be empty")
    return value.strip()


def _require_path(field_name: str, value: Any) -> Path:
    path = Path(_require_str(field_name, value))
    if not path.is_absolute():
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{field_name} Absolute path required")
    return path.resolve()


def _choice(field_name: str, value: Any, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{field_name} Invalid value")
    return str(value)


class OriginWebServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, service: OriginWebService, token: str, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.service = service
        self.token = token

    @property
    def allowed_hosts(self) -> set[str]:
        port = self.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}


class _Handler(BaseHTTPRequestHandler):
    server: OriginWebServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        try:
            if self.headers.get("Host", "") not in self.server.allowed_hosts:
                raise ApiError(HTTPStatus.FORBIDDEN, "Host not allowed")
            parsed = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            if parsed.path.startswith("/api/"):
                self._check_token(query)
                self._route_api(method, parsed.path, query)
            elif method == "GET":
                self._serve_static(parsed.path)
            else:
                raise ApiError(HTTPStatus.METHOD_NOT_ALLOWED, "Unsupported method")
        except ApiError as error:
            self._send_json({"error": error.message, **error.extra}, error.status)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as error: # noqa: BLE001 - Fallback, Avoid a dropped connection
            self._send_json({"error": f"Internal server error: {error}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _check_token(self, query: dict[str, str]) -> None:
        supplied = self.headers.get("X-Token") or query.get("t") or ""
        if not secrets.compare_digest(supplied, self.server.token):
            raise ApiError(HTTPStatus.UNAUTHORIZED, "token Invalid")

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request body too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Invalid request body JSON") from error
        if not isinstance(body, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "Request body must be JSON object")
        return body

    def _route_api(self, method: str, path: str, query: dict[str, str]) -> None:
        service = self.server.service
        if method == "GET":
            match path:
                case "/api/state":
                    return self._send_json(service.state())
                case "/api/job":
                    return self._send_json(service.snapshot(max(int(query.get("since", "0") or 0), 0)))
                case "/api/results":
                    return self._send_json(service.results())
                case "/api/preview-image":
                    image = service.image_path(query.get("graph", ""), query.get("variant", "main"))
                    return self._send_file(image, cache="no-cache")
                case "/api/ping":
                    service.last_ping = time.monotonic()
                    service.bye_at = None
                    service.seen_client = True
                    return self._send_json({"ok": True})
        else:
            body = self._read_json()
            match path:
                case "/api/scan":
                    return self._send_json(service.scan(body.get("data_dir", "")))
                case "/api/validate":
                    labels = body.get("labels", {})
                    if not isinstance(labels, dict):
                        raise ApiError(HTTPStatus.BAD_REQUEST, "labels must be an object")
                    return self._send_json(service.validate({str(k): str(v) for k, v in labels.items()}, body.get("selected_files")))
                case "/api/plots":
                    return self._send_json(service.plots(body))
                case "/api/jobs":
                    return self._send_json(service.submit(body), HTTPStatus.ACCEPTED)
                case "/api/pick":
                    return self._send_json(service.pick(str(body.get("mode", "dir")), str(body.get("initial", ""))))
                case "/api/reveal":
                    return self._send_json(service.reveal(str(body.get("target", ""))))
                case "/api/bye":
                    service.bye_at = time.monotonic()
                    return self._send_json({"ok": True})
        raise ApiError(HTTPStatus.NOT_FOUND, "Route not found")

    def _serve_static(self, url_path: str) -> None:
        relative = url_path.lstrip("/") or "index.html"
        root = WEB_DIST.resolve()
        target = (root / relative).resolve()
        if root not in target.parents and target != root:
            raise ApiError(HTTPStatus.FORBIDDEN, "Path not allowed")
        if not target.is_file():
            target = root / "index.html"
        if not target.is_file():
            raise ApiError(HTTPStatus.NOT_FOUND, "Web interface has not been built: In web directory and run npm run build")
        self._send_file(target, cache="no-cache" if target.name == "index.html" else "max-age=3600")

    def _send_file(self, path: Path, *, cache: str) -> None:
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)
