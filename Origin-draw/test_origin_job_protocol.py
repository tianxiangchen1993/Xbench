from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import origin_job_protocol as protocol


def _request_payload(tmp_path: Path) -> protocol.JsonMap:
    return {
        "version": 1,
        "job_id": "job-Unicode-001",
        "action": "export",
        "data_dir": str(tmp_path / "contains space Data"),
        "output_opju": str(tmp_path / "Output Results.opju"),
        "preview_dir": str(tmp_path / "Preview Plot"),
        "xye_axis": "two_theta",
        "xye_layout": "stacked",
        "sample_labels": {"raw A": "Sample Å", "raw B": "Sample B"},
    }


def test_request_round_trips_unicode_paths_and_labels(tmp_path: Path) -> None:
    payload = _request_payload(tmp_path)

    request = protocol.parse_origin_job_request_json(json.dumps(payload, ensure_ascii=False))
    encoded = protocol.serialize_origin_job_request(request)
    reparsed = protocol.parse_origin_job_request_json(encoded)

    assert request == reparsed
    assert request.version == 1
    assert request.job_id == "job-Unicode-001"
    assert request.action is protocol.JobAction.EXPORT
    assert request.data_dir == (tmp_path / "contains space Data").resolve()
    assert request.output_opju == (tmp_path / "Output Results.opju").resolve()
    assert request.preview_dir == (tmp_path / "Preview Plot").resolve()
    assert request.sample_labels == {"raw A": "Sample Å", "raw B": "Sample B"}
    assert json.loads(encoded)["sample_labels"]["raw A"] == "Sample Å"


@pytest.mark.parametrize(
    ("raw_action", "action"),
    [
        ("scan", protocol.JobAction.SCAN),
        ("preview", protocol.JobAction.PREVIEW),
        ("export", protocol.JobAction.EXPORT),
        ("verify", protocol.JobAction.VERIFY),
    ],
)
def test_request_accepts_all_v1_actions(
    tmp_path: Path,
    raw_action: str,
    action: protocol.JobAction,
) -> None:
    payload = _request_payload(tmp_path)
    payload["action"] = raw_action

    request = protocol.parse_origin_job_request(payload)

    assert request.action is action


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("version", 2),
        ("action", "delete"),
        ("sample_labels", ["Sample Å"]),
    ],
)
def test_request_rejects_malformed_input_before_origin_import(
    tmp_path: Path,
    field: str,
    value: protocol.JsonValue,
) -> None:
    sys.modules.pop("originpro", None)
    payload = _request_payload(tmp_path)
    payload[field] = value

    with pytest.raises(protocol.OriginJobProtocolError, match=field):
        protocol.parse_origin_job_request(payload)

    assert "originpro" not in sys.modules


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("job_id", 7),
        ("data_dir", 8),
        ("output_opju", None),
        ("preview_dir", True),
        ("xye_axis", 1.5),
        ("xye_layout", ["standard"]),
    ],
)
def test_request_rejects_wrong_field_types(
    tmp_path: Path,
    field: str,
    value: protocol.JsonValue,
) -> None:
    payload = _request_payload(tmp_path)
    payload[field] = value

    with pytest.raises(protocol.OriginJobProtocolError, match=field):
        protocol.parse_origin_job_request(payload)


def test_request_rejects_missing_fields(tmp_path: Path) -> None:
    payload = _request_payload(tmp_path)
    del payload["preview_dir"]

    with pytest.raises(protocol.OriginJobProtocolError, match="preview_dir"):
        protocol.parse_origin_job_request(payload)


def test_request_rejects_extra_fields(tmp_path: Path) -> None:
    payload = _request_payload(tmp_path)
    payload["callable"] = "danger"

    with pytest.raises(protocol.OriginJobProtocolError, match="callable"):
        protocol.parse_origin_job_request(payload)


def test_event_round_trips_strict_fields(tmp_path: Path) -> None:
    event = protocol.OriginJobEvent(
        version=1,
        job_id="job-001",
        event="phase",
        phase="scan",
        message="Read Sample Å",
        artifacts={"preview": tmp_path / "Preview Plot" / "gr.png"},
    )

    encoded = protocol.serialize_origin_job_event(event)
    parsed = protocol.parse_origin_job_event_json(encoded)

    assert parsed == event
    assert json.loads(encoded) == {
        "version": 1,
        "job_id": "job-001",
        "event": "phase",
        "phase": "scan",
        "message": "Read Sample Å",
        "artifacts": {"preview": str((tmp_path / "Preview Plot" / "gr.png").resolve())},
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("version", 2),
        ("event", 99),
        ("phase", None),
        ("artifacts", ["preview.png"]),
    ],
)
def test_event_rejects_malformed_input(
    tmp_path: Path,
    field: str,
    value: protocol.JsonValue,
) -> None:
    payload: protocol.JsonMap = {
        "version": 1,
        "job_id": "job-001",
        "event": "phase",
        "phase": "scan",
        "message": "ok",
        "artifacts": {"preview": str(tmp_path / "gr.png")},
    }
    payload[field] = value

    with pytest.raises(protocol.OriginJobProtocolError, match=field):
        protocol.parse_origin_job_event(payload)
