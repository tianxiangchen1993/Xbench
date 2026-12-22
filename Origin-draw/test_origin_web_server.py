import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import origin_web_server as web
from origin_job_protocol import JobAction, OriginJobRequest

TOKEN = "test-token"


class FakeRunner:
    def __init__(self) -> None:
        self.busy = False
        self.requests: list[OriginJobRequest] = []
        self.accept = True

    def submit(self, request: OriginJobRequest, success_callback) -> bool:
        if not self.accept:
            return False
        self.requests.append(request)
        success_callback()
        return True

    def close(self) -> None:
        return


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    (root / "sampleA").mkdir(parents=True)
    (root / "sampleA" / "alpha.xye").write_text("1 2 0.1\n2 3 0.1\n", encoding="utf-8")
    (root / "sampleB").mkdir()
    (root / "sampleB" / "beta.xye").write_text("1 2 0.1\n2 3 0.1\n", encoding="utf-8")
    return root


@pytest.fixture
def server(tmp_path: Path):
    runner = FakeRunner()
    service = web.OriginWebService(runner=runner, settings_path=tmp_path / "settings.json")
    httpd = web.OriginWebServer(service, TOKEN)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd, service, runner
    httpd.shutdown()
    httpd.server_close()


def call(httpd, path: str, body: dict | None = None, *, token: str | None = TOKEN, host: str | None = None):
    port = httpd.server_address[1]
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if token is not None:
        headers["X-Token"] = token
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8") or "{}")


def test_api_requires_token(server) -> None:
    httpd, _, _ = server
    assert call(httpd, "/api/state", token=None)[0] == 401
    assert call(httpd, "/api/state", token="wrong")[0] == 401
    assert call(httpd, "/api/state")[0] == 200


def test_rejects_foreign_host_header(server) -> None:
    httpd, _, _ = server
    status, _ = call(httpd, "/api/state", host="evil.example.com")
    assert status == 403


def test_static_path_traversal_is_blocked(server) -> None:
    httpd, _, _ = server
    port = httpd.server_address[1]
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/..%2f..%2forigin_web_server.py", headers={"Host": f"127.0.0.1:{port}"}
    )
    try:
        with urllib.request.urlopen(request) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError:
        return
    assert "class OriginWebService" not in body


def test_scan_then_validate_labels(server, data_dir: Path) -> None:
    httpd, _, _ = server
    status, scanned = call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    assert status == 200
    keys = [row["source_key"] for row in scanned["rows"]]
    assert len(keys) == 2
    assert scanned["suggested_output"].endswith("data_Origin.opju")

    _, valid = call(httpd, "/api/validate", {"labels": {}})
    assert valid["valid"] is True

    _, invalid = call(httpd, "/api/validate", {"labels": {keys[0]: "   "}})
    assert invalid["valid"] is False
    assert invalid["errors"][0]["source_key"] == keys[0]

    _, duplicate = call(httpd, "/api/validate", {"labels": {keys[0]: "same", keys[1]: "same"}})
    assert duplicate["valid"] is True
    assert duplicate["warnings"]


def test_scan_rejects_missing_directory(server, tmp_path: Path) -> None:
    httpd, _, _ = server
    status, body = call(httpd, "/api/scan", {"data_dir": str(tmp_path / "missing")})
    assert status == 400
    assert "Scan failed" in body["error"]


def job_payload(data_dir: Path, tmp_path: Path, action: str = "preview", **extra) -> dict:
    return {
        "action": action,
        "data_dir": str(data_dir),
        "output": str(tmp_path / "out.opju"),
        "preview_dir": str(tmp_path / "prev"),
        "xye_axis": "auto",
        "xye_layout": "auto",
        "labels": {},
        **extra,
    }


def test_submit_requires_scan(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, _, runner = server
    status, body = call(httpd, "/api/jobs", job_payload(data_dir, tmp_path))
    assert status == 400
    assert "Scan" in body["error"]
    assert runner.requests == []


def test_submit_builds_protocol_request_with_label_overrides(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, service, runner = server
    _, scanned = call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    first = scanned["rows"][0]["source_key"]
    status, body = call(httpd, "/api/jobs", job_payload(data_dir, tmp_path, "export", labels={first: "Custom"}))
    assert status == 202
    request = runner.requests[0]
    assert request.action is JobAction.EXPORT
    assert request.sample_labels[first] == "Custom"
    assert request.output_opju.name == "out.opju"
    assert body["job_id"] == request.job_id
    _, snapshot = call(httpd, "/api/job")
    assert snapshot["job"]["status"] == "success"
    assert any("Submit job" in line for line in snapshot["logs"])
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["data_dir"] == str(data_dir)
    assert service.defaults()["data_dir"] == str(data_dir)


def test_submit_rejects_empty_label_and_stale_scan(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, _, runner = server
    _, scanned = call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    first = scanned["rows"][0]["source_key"]
    status, body = call(httpd, "/api/jobs", job_payload(data_dir, tmp_path, labels={first: ""}))
    assert status == 400
    assert body["errors"][0]["source_key"] == first

    (data_dir / "sampleA" / "gamma.xye").write_text("1 2 0.1\n", encoding="utf-8")
    status, body = call(httpd, "/api/jobs", job_payload(data_dir, tmp_path))
    assert status == 409
    assert "Rescan" in body["error"]
    assert runner.requests == []


def test_submit_validates_enums_and_paths(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, _, _ = server
    call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    assert call(httpd, "/api/jobs", job_payload(data_dir, tmp_path, "explode"))[0] == 400
    assert call(httpd, "/api/jobs", job_payload(data_dir, tmp_path, xye_axis="bogus"))[0] == 400
    assert call(httpd, "/api/jobs", job_payload(data_dir, tmp_path, output="relative.opju"))[0] == 400


def test_submit_conflict_when_runner_busy(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, _, runner = server
    call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    runner.busy = True
    assert call(httpd, "/api/jobs", job_payload(data_dir, tmp_path))[0] == 409


def test_results_list_previews_and_serve_images(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, _, _ = server
    call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    preview_dir = tmp_path / "prev"
    preview_dir.mkdir()
    (preview_dir / "xye.png").write_bytes(b"\x89PNG fake")
    (preview_dir / "unrelated.png").write_bytes(b"\x89PNG fake")
    call(httpd, "/api/jobs", job_payload(data_dir, tmp_path))
    _, results = call(httpd, "/api/results")
    assert [item["id"] for item in results["previews"]] == ["xye"]

    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}/api/preview-image?graph=xye&variant=main&t={TOKEN}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Host": f"127.0.0.1:{port}"})) as response:
        assert response.headers["Content-Type"] == "image/png"
    assert call(httpd, "/api/preview-image?graph=../../etc&variant=main")[0] == 404
    assert call(httpd, "/api/preview-image?graph=xye&variant=..")[0] == 404


def test_verify_job_reads_previews_from_preview_subdir(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, _, _ = server
    call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    for sub in ("preview", "exported", "diff"):
        (tmp_path / "prev" / sub).mkdir(parents=True)
        (tmp_path / "prev" / sub / "xye.png").write_bytes(b"\x89PNG fake")
    (tmp_path / "prev" / "verify_result.json").write_text(
        json.dumps({"xye": {"matches": False, "differing_pixels": 4, "max_channel_difference": 9, "diff_path": "d.png"}}),
        encoding="utf-8",
    )
    call(httpd, "/api/jobs", job_payload(data_dir, tmp_path, "verify"))
    _, results = call(httpd, "/api/results")
    assert [item["id"] for item in results["previews"]] == ["xye"]
    assert results["verify"][0]["matches"] is False
    assert results["verify"][0]["has_diff"] is True
    port = httpd.server_address[1]
    for variant in ("main", "exported", "diff"):
        url = f"http://127.0.0.1:{port}/api/preview-image?graph=xye&variant={variant}&t={TOKEN}"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Host": f"127.0.0.1:{port}"})) as response:
            assert response.status == 200


def test_job_error_is_reported(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, service, runner = server

    def failing_submit(request, success_callback) -> bool:
        runner.requests.append(request)
        service._on_job_error("Origin Task failed", "boom", "details here")
        return True

    runner.submit = failing_submit
    call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    call(httpd, "/api/jobs", job_payload(data_dir, tmp_path))
    _, snapshot = call(httpd, "/api/job")
    assert snapshot["job"]["status"] == "error"
    assert snapshot["job"]["message"] == "boom"
    assert snapshot["job"]["details"] == "details here"


def test_progress_parsed_from_render_log(server) -> None:
    _, service, _ = server
    service._append_log("[origin_render_done] 3/7 kind=gr sample=x graph=line api=preview")
    assert service.snapshot()["progress"] == {"done": 3, "total": 7}


def test_bye_and_ping_update_lifecycle(server) -> None:
    httpd, service, _ = server
    call(httpd, "/api/bye", {})
    assert service.bye_at is not None
    call(httpd, "/api/ping")
    assert service.bye_at is None
    assert service.seen_client is True


def test_plots_endpoint_returns_origin_style_graph_specs(server, data_dir: Path) -> None:
    httpd, _, _ = server
    status, body = call(httpd, "/api/plots", {"data_dir": str(data_dir), "xye_axis": "auto", "xye_layout": "auto"})
    assert status == 200
    assert body["style"]["font_pt"] == {"title": 22.0, "tick": 18.0, "legend": 22.0}
    graph = body["graphs"][0]
    assert graph["id"] == "xye"
    assert [s["sample_key"] for s in graph["series"]] == ["alpha", "beta"]
    assert graph["series"][0]["color"] == "#F8A45F"
    assert graph["x_range"][1] > graph["x_range"][0] and graph["y_range"][2] > 0


def test_plots_endpoint_rejects_missing_directory(server, tmp_path: Path) -> None:
    httpd, _, _ = server
    status, body = call(httpd, "/api/plots", {"data_dir": str(tmp_path / "missing")})
    assert status == 400
    assert "Could not read data" in body["error"]


def test_decimate_keeps_peaks_and_small_series_untouched() -> None:
    import origin_web_server as web

    x = tuple(float(i) for i in range(10000))
    y = tuple(100.0 if i == 5000 else 1.0 for i in range(10000))
    xs, ys = web.decimate(x, y, limit=200)
    assert len(xs) <= 200
    assert max(ys) == 100.0
    short_x, short_y = web.decimate((0.0, 1.0), (2.0, 3.0))
    assert (short_x, short_y) == ([0.0, 1.0], [2.0, 3.0])


def test_submit_forwards_plot_ranges_and_rejects_bad_ones(server, data_dir: Path, tmp_path: Path) -> None:
    httpd, _, runner = server
    call(httpd, "/api/scan", {"data_dir": str(data_dir)})
    status, _ = call(
        httpd, "/api/jobs", job_payload(data_dir, tmp_path, plot_ranges={"xye": {"x": [0, 30, 5], "y": [0, 10, 2]}})
    )
    assert status == 202
    assert runner.requests[0].plot_ranges["xye"]["x"] == (0.0, 30.0, 5.0)
    bad, body = call(httpd, "/api/jobs", job_payload(data_dir, tmp_path, plot_ranges={"xye": {"x": [5, 1, 1]}}))
    assert bad == 400
    assert "Invalid axis range" in body["error"]
