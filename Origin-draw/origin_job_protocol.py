from __future__ import annotations

import json
import math
from dataclasses import dataclass
from enum import StrEnum, unique
from pathlib import Path
from types import MappingProxyType
from typing import Final, Mapping

type JsonValue = None | bool | int | float | str | list[JsonValue] | JsonMap
type JsonMap = dict[str, JsonValue]
type PlotRangeMap = Mapping[str, Mapping[str, tuple[float, float, float]]]

PROTOCOL_VERSION: Final = 1
REQUEST_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "version",
        "job_id",
        "action",
        "data_dir",
        "output_opju",
        "preview_dir",
        "xye_axis",
        "xye_layout",
        "sample_labels",
    }
)
OPTIONAL_REQUEST_FIELDS: Final[frozenset[str]] = frozenset({"plot_ranges", "selected_files", "compose", "powerpoint"})
EVENT_FIELDS: Final[frozenset[str]] = frozenset(
    {"version", "job_id", "event", "phase", "message", "artifacts"}
)


@unique
class JobAction(StrEnum):
    SCAN = "scan"
    PREVIEW = "preview"
    EXPORT = "export"
    VERIFY = "verify"


@dataclass(frozen=True, slots=True)
class OriginJobProtocolError(Exception):
    field: str
    reason: str

    def __str__(self) -> str:
        return f"{self.field}: {self.reason}"


@dataclass(frozen=True, slots=True)
class OriginJobRequest:
    version: int
    job_id: str
    action: JobAction
    data_dir: Path
    output_opju: Path
    preview_dir: Path
    xye_axis: str
    xye_layout: str
    sample_labels: Mapping[str, str]
    plot_ranges: PlotRangeMap = MappingProxyType({})
    selected_files: tuple[str, ...] | None = None
    compose: bool = True
    powerpoint: bool = False


@dataclass(frozen=True, slots=True)
class OriginJobEvent:
    version: int
    job_id: str
    event: str
    phase: str
    message: str
    artifacts: Mapping[str, Path]


def parse_selection(value: JsonValue) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
        raise OriginJobProtocolError("selected_files", "Select at least one data file")
    if len(set(value)) != len(value):
        raise OriginJobProtocolError("selected_files", "Duplicate file selection")
    return tuple(value)


def parse_switch(field: str, value: JsonValue) -> bool:
    if not isinstance(value, bool):
        raise OriginJobProtocolError(field, "Boolean required")
    return value


def parse_origin_job_request_json(source: str) -> OriginJobRequest:
    try:
        decoded = json.loads(source)
    except json.JSONDecodeError as error:
        raise OriginJobProtocolError("json", error.msg) from error
    return parse_origin_job_request(decoded)


def parse_origin_job_request(payload: JsonValue) -> OriginJobRequest:
    fields = _expect_mapping("request", payload)
    _reject_field_mismatch("request", fields, REQUEST_FIELDS, OPTIONAL_REQUEST_FIELDS)
    return OriginJobRequest(
        version=_parse_version(fields["version"]),
        job_id=_expect_string("job_id", fields["job_id"]),
        action=_parse_action(fields["action"]),
        data_dir=_parse_path("data_dir", fields["data_dir"]),
        output_opju=_parse_path("output_opju", fields["output_opju"]),
        preview_dir=_parse_path("preview_dir", fields["preview_dir"]),
        xye_axis=_expect_string("xye_axis", fields["xye_axis"]),
        xye_layout=_expect_string("xye_layout", fields["xye_layout"]),
        sample_labels=_parse_string_mapping("sample_labels", fields["sample_labels"]),
        selected_files=parse_selection(fields.get("selected_files")),
        compose=parse_switch("compose", fields.get("compose", True)),
        powerpoint=parse_switch("powerpoint", fields.get("powerpoint", False)),
        plot_ranges=parse_plot_ranges(fields.get("plot_ranges", {})),
    )


def serialize_origin_job_request(request: OriginJobRequest) -> str:
    return _dump_json(
        {
            "version": request.version,
            "job_id": request.job_id,
            "action": request.action.value,
            "data_dir": str(request.data_dir.resolve()),
            "output_opju": str(request.output_opju.resolve()),
            "preview_dir": str(request.preview_dir.resolve()),
            "xye_axis": request.xye_axis,
            "xye_layout": request.xye_layout,
            "sample_labels": dict(request.sample_labels),
            "selected_files": list(request.selected_files) if request.selected_files is not None else None,
            "compose": request.compose,
            "powerpoint": request.powerpoint,
            "plot_ranges": {
                graph_id: {axis: list(values) for axis, values in axes.items()}
                for graph_id, axes in request.plot_ranges.items()
            },
        }
    )


def parse_origin_job_event_json(source: str) -> OriginJobEvent:
    try:
        decoded = json.loads(source)
    except json.JSONDecodeError as error:
        raise OriginJobProtocolError("json", error.msg) from error
    return parse_origin_job_event(decoded)


def parse_origin_job_event(payload: JsonValue) -> OriginJobEvent:
    fields = _expect_mapping("event", payload)
    _reject_field_mismatch("event", fields, EVENT_FIELDS)
    return OriginJobEvent(
        version=_parse_version(fields["version"]),
        job_id=_expect_string("job_id", fields["job_id"]),
        event=_expect_string("event", fields["event"]),
        phase=_expect_string("phase", fields["phase"]),
        message=_expect_string("message", fields["message"]),
        artifacts=_parse_path_mapping("artifacts", fields["artifacts"]),
    )


def serialize_origin_job_event(event: OriginJobEvent) -> str:
    return _dump_json(
        {
            "version": event.version,
            "job_id": event.job_id,
            "event": event.event,
            "phase": event.phase,
            "message": event.message,
            "artifacts": {
                name: str(path.resolve()) for name, path in event.artifacts.items()
            },
        }
    )


def _dump_json(payload: JsonMap) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _expect_mapping(field: str, value: JsonValue) -> JsonMap:
    match value:
        case dict() as fields:
            return fields
        case _:
            raise OriginJobProtocolError(field, "must be a JSON mapping")


def _expect_string(field: str, value: JsonValue) -> str:
    match value:
        case str() as text:
            return text
        case _:
            raise OriginJobProtocolError(field, "must be a string")


def _parse_version(value: JsonValue) -> int:
    match value:
        case bool():
            raise OriginJobProtocolError("version", "must be integer 1")
        case int() as version:
            if version == PROTOCOL_VERSION:
                return version
            raise OriginJobProtocolError("version", "unsupported protocol version")
        case _:
            raise OriginJobProtocolError("version", "must be integer 1")


def _parse_action(value: JsonValue) -> JobAction:
    raw = _expect_string("action", value)
    try:
        return JobAction(raw)
    except ValueError as error:
        raise OriginJobProtocolError("action", f"unsupported action {raw!r}") from error


def _parse_path(field: str, value: JsonValue) -> Path:
    path = Path(_expect_string(field, value))
    if path.is_absolute():
        return path.resolve()
    raise OriginJobProtocolError(field, "must be an absolute path string")


def _parse_string_mapping(field: str, value: JsonValue) -> Mapping[str, str]:
    fields = _expect_mapping(field, value)
    labels: dict[str, str] = {}
    for key, label in fields.items():
        match label:
            case str() as text:
                labels[key] = text
            case _:
                raise OriginJobProtocolError(f"{field}.{key}", "must be a string")
    return MappingProxyType(labels)


def parse_plot_ranges(value: JsonValue) -> PlotRangeMap:
    graphs = _expect_mapping("plot_ranges", value)
    parsed: dict[str, Mapping[str, tuple[float, float, float]]] = {}
    for graph_id, axes_value in graphs.items():
        axes = _expect_mapping(f"plot_ranges.{graph_id}", axes_value)
        parsed_axes: dict[str, tuple[float, float, float]] = {}
        for axis, triple in axes.items():
            field = f"plot_ranges.{graph_id}.{axis}"
            if axis not in ("x", "y"):
                raise OriginJobProtocolError(field, "axis must be x or y")
            if (
                not isinstance(triple, list)
                or len(triple) != 3
                or not all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in triple)
            ):
                raise OriginJobProtocolError(field, "must be [from, to, step] numbers")
            start, end, step = (float(item) for item in triple)  # type: ignore[arg-type]
            if not all(math.isfinite(item) for item in (start, end, step)) or end <= start or step <= 0:
                raise OriginJobProtocolError(field, "need finite from < to and step > 0")
            parsed_axes[axis] = (start, end, step)
        parsed[graph_id] = MappingProxyType(parsed_axes)
    return MappingProxyType(parsed)


def _parse_path_mapping(field: str, value: JsonValue) -> Mapping[str, Path]:
    fields = _expect_mapping(field, value)
    paths: dict[str, Path] = {}
    for key, path in fields.items():
        paths[key] = _parse_path(f"{field}.{key}", path)
    return MappingProxyType(paths)


def _reject_field_mismatch(
    owner: str,
    fields: Mapping[str, JsonValue],
    expected: frozenset[str],
    optional: frozenset[str] = frozenset(),
) -> None:
    actual = set(fields)
    missing = expected - actual
    extra = actual - expected - optional
    if missing:
        raise OriginJobProtocolError(next(iter(sorted(missing))), "missing required field")
    if extra:
        raise OriginJobProtocolError(next(iter(sorted(extra))), f"unknown {owner} field")
