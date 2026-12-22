#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///

from __future__ import annotations

import argparse
import json
import sys
from functools import partial
from pathlib import Path
from typing import Literal, assert_never

from origin_job_protocol import (
    PROTOCOL_VERSION,
    JobAction,
    JsonValue,
    OriginJobEvent,
    OriginJobProtocolError,
    OriginJobRequest,
    parse_origin_job_request_json,
    serialize_origin_job_event,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    args = parser.parse_args()
    return run_worker(args.request)


def run_worker(request_path: Path) -> Literal[0, 1, 2]:
    request_source: str | None = None
    try:
        request_source = request_path.read_text(encoding="utf-8-sig")
        request = parse_origin_job_request_json(request_source)
    except OSError as error:
        _emit_error(_best_effort_job_id(None), "protocol", f"request: {error}")
        return 2
    except OriginJobProtocolError as error:
        _emit_error(_best_effort_job_id(request_source), "protocol", str(error))
        return 2

    try:
        _emit(request.job_id, "phase", request.action.value, f"{request.action.value} started", {})
        artifacts = _run_action(request)
    except BaseException as error:  # noqa: BROAD_EXCEPT_OK
        _emit_error(request.job_id, _error_phase(request.action), str(error))
        return 1

    _emit(request.job_id, "success", request.action.value, f"{request.action.value} completed", artifacts)
    return 0


def _run_action(request: OriginJobRequest) -> dict[str, Path]:
    match request.action:
        case JobAction.SCAN:
            return _scan(request)
        case JobAction.PREVIEW:
            return _preview(request)
        case JobAction.EXPORT:
            return _export(request)
        case JobAction.VERIFY:
            return _verify(request)
        case unreachable:
            assert_never(unreachable)


def _scan(request: OriginJobRequest) -> dict[str, Path]:
    from origin_sample_labels import scan_samples

    result = scan_samples(request.data_dir)
    request.preview_dir.mkdir(parents=True, exist_ok=True)
    result_path = request.preview_dir / "scan_result.json"
    rows = [
        {
            "source_key": row.source_key,
            "detected_label": row.detected_label,
            "file_count": row.file_count,
            "data_kinds": [kind.value for kind in row.data_kinds],
            "source_names": list(row.source_names),
        }
        for row in result.rows
    ]
    fingerprint = [
        {
            "path": str(item.path),
            "size": item.size,
            "mtime_ns": item.mtime_ns,
        }
        for item in result.fingerprint
    ]
    payload = {
        "data_dir": str(result.data_dir),
        "fingerprint": fingerprint,
        "originpro_imported": "originpro" in sys.modules,
        "rows": rows,
    }
    result_path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return {"scan_result": result_path}


def _preview(request: OriginJobRequest) -> dict[str, Path]:
    from origin_total_scattering import preview_origin_graphs

    preview_images = preview_origin_graphs(
        request.data_dir,
        request.preview_dir,
        sample_name_overrides=dict(request.sample_labels),
        xye_axis=_xye_axis(request.xye_axis),
        xye_layout=_xye_layout(request.xye_layout),
        plot_ranges=request.plot_ranges,
        selected_files=request.selected_files,
        compose=request.compose,
        progress_callback=partial(_emit_native_phase, request.job_id),
    )
    artifacts = {"preview_dir": request.preview_dir}
    artifacts.update({f"preview_{name}": path for name, path in preview_images.items()})
    return artifacts


def _export(request: OriginJobRequest) -> dict[str, Path]:
    from origin_total_scattering import export_to_origin_transactionally

    result = export_to_origin_transactionally(
        request.data_dir,
        request.output_opju,
        request.job_id,
        sample_name_overrides=dict(request.sample_labels),
        preview_dir=request.preview_dir,
        xye_axis=_xye_axis(request.xye_axis),
        xye_layout=_xye_layout(request.xye_layout),
        plot_ranges=request.plot_ranges,
        selected_files=request.selected_files,
        compose=request.compose,
        progress_callback=partial(_emit_native_phase, request.job_id),
    )
    artifacts = {"output_opju": result.output}
    if request.powerpoint:
        from origin_powerpoint import export_powerpoint
        _emit_native_phase(request.job_id, "powerpoint", f"Project saved, Generate PowerPoint  {result.output}")
        try:
            artifacts["output_pptx"] = export_powerpoint(
                request, result.output, partial(_emit_native_phase, request.job_id)
            )
        except Exception as exc:
            raise RuntimeError(f"Saved OPJU  {result.output}.PowerPoint Incomplete  {exc}") from exc
    return artifacts


def _verify(request: OriginJobRequest) -> dict[str, Path]:
    from origin_total_scattering import verify_preview_matches_export

    results = verify_preview_matches_export(
        request.data_dir,
        request.output_opju,
        request.preview_dir,
        sample_name_overrides=dict(request.sample_labels),
        xye_axis=_xye_axis(request.xye_axis),
        xye_layout=_xye_layout(request.xye_layout),
        plot_ranges=request.plot_ranges,
        selected_files=request.selected_files,
        compose=request.compose,
        progress_callback=partial(_emit_native_phase, request.job_id),
    )
    request.preview_dir.mkdir(parents=True, exist_ok=True)
    result_path = request.preview_dir / "verify_result.json"
    payload = {
        kind: {
            "preview_path": str(result.preview_path),
            "exported_path": str(result.exported_path),
            "matches": result.matches,
            "differing_pixels": result.differing_pixels,
            "max_channel_difference": result.max_channel_difference,
            "diff_path": None if result.diff_path is None else str(result.diff_path),
        }
        for kind, result in results.items()
    }
    result_path.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return {"verify_result": result_path}


def _emit(
    job_id: str,
    event: str,
    phase: str,
    message: str,
    artifacts: dict[str, Path],
) -> None:
    line = serialize_origin_job_event(
        OriginJobEvent(
            version=PROTOCOL_VERSION,
            job_id=job_id,
            event=event,
            phase=phase,
            message=message,
            artifacts=artifacts,
        )
    )
    print(line, flush=True)


def _emit_error(job_id: str, phase: str, message: str) -> None:
    _emit(job_id, "error", phase, message, {})


def _emit_native_phase(job_id: str, phase: str, message: str) -> None:
    _emit(job_id, "phase", phase, message, {})


def _error_phase(action: JobAction) -> str:
    match action:
        case JobAction.EXPORT:
            return "save"
        case JobAction.SCAN | JobAction.PREVIEW | JobAction.VERIFY:
            return action.value
        case unreachable:
            assert_never(unreachable)


def _best_effort_job_id(source: str | None) -> str:
    if source is None:
        return "unknown"
    try:
        payload: JsonValue = json.loads(source)
    except json.JSONDecodeError:
        return "unknown"
    match payload:
        case {"job_id": str(job_id)}:
            return job_id
        case _:
            return "unknown"


def _xye_axis(value: str) -> Literal["auto", "xrd", "nd"]:
    match value:
        case "auto" | "xrd" | "nd":
            return value
        case _:
            raise OriginJobProtocolError("xye_axis", "must be auto, xrd, or nd")


def _xye_layout(value: str) -> Literal["auto", "standard", "rietveld"]:
    match value:
        case "auto" | "standard" | "rietveld":
            return value
        case _:
            raise OriginJobProtocolError("xye_layout", "must be auto, standard, or rietveld")


if __name__ == "__main__":
    raise SystemExit(main())
