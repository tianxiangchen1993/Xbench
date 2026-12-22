"""Small, isolated local acceptance test for Origin -> OPJU -> OLE -> PowerPoint."""
from __future__ import annotations

from datetime import datetime
import json
import math
import os
from pathlib import Path
import sys
import subprocess
import traceback
from uuid import uuid4

from origin_job_protocol import (
    JobAction, OriginJobRequest, PROTOCOL_VERSION, serialize_origin_job_request,
)


def make_request(folder: Path) -> OriginJobRequest:
    root = folder / "input"
    root.mkdir(parents=True)
    names = ("A.xye", "A-qmax20.iq", "fits/A_curve.fgr", "fits/B_curve.fgr")
    for i, name in enumerate(names):
        file = root / name
        file.parent.mkdir(exist_ok=True)
        rows = []
        for x in range(1, 301):
            r = x / 10.0
            obs = math.sin(r + i) * math.exp(-r / 22)
            diff = 0.04 * math.cos(5 * r)
            row = [r, obs + 1.0, 0.01] if i < 2 else [r, obs - diff, obs, diff]
            rows.append(" ".join(str(v) for v in row))
        file.write_text("\n".join(rows), encoding="utf-8")
    (root / "excluded.sq").write_text("not a numeric dataset", encoding="utf-8")
    return OriginJobRequest(
        PROTOCOL_VERSION, uuid4().hex, JobAction.EXPORT, root, folder / "check.opju",
        folder / "images", "xrd", "standard", {"A": "Sample A"},
        {"xye": {"x": (2, 22, 4), "y": (-0.5, 2.5, 0.5)}, "fgr__A_curve": {"x": (1, 21, 5)}},
        names, True, True,
    )


def check_powerpoint(path: Path):
    import win32com.client
    app = win32com.client.Dispatch("PowerPoint.Application")
    deck = app.Presentations.Open(str(path), True, False, False)
    try:
        counts = []
        for slide in deck.Slides:
            native = [shape for shape in slide.Shapes if shape.Type == 7]
            for shape in native:
                progid = str(shape.OLEFormat.ProgID)
                if "origin" not in progid.lower() or ".graph" not in progid.lower():
                    raise RuntimeError(f"Unknown embedding type  {progid}")
            counts.append(len(native))
        if counts != [0, 2, 1, 1, 1]:
            raise RuntimeError(f"PowerPoint Unexpected object count  {counts}")
    finally:
        deck.Close()


def main():
    folder = (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "OriginDraw" / "checks" /
              (datetime.now().strftime("%Y%m%d_%H%M%S_") + uuid4().hex[:6])).resolve()
    folder.mkdir(parents=True)
    log = folder / "check.txt"
    def say(msg):
        print(msg, flush=True)
        with log.open("a", encoding="utf-8") as out:
            out.write(str(msg) + "\n")
    say(f"Check directory  {folder}")
    try:
        say("Using synthetic data.Starting Origin and PowerPoint, Avoid other clipboard operations.")
        for package in ("pythoncom", "win32clipboard", "pptx", "PIL"):
            __import__(package)
        req = make_request(folder)
        request_file = folder / "request.json"
        request_file.write_text(serialize_origin_job_request(req), encoding="utf-8")
        worker = Path(__file__).with_name("origin_worker.py")
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(worker), "--request", str(request_file)],
                              cwd=worker.parent, capture_output=True, text=True, encoding="utf-8", errors="replace")
        (folder / "worker.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
        for line in proc.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("phase") in ("origin_merge", "powerpoint", "origin_axes") or event.get("event") == "error":
                say(event.get("message"))
        if proc.returncode:
            raise RuntimeError(f"Origin Job exit code {proc.returncode}, See worker.log")
        images = list(req.preview_dir.glob("*.png"))
        if len(images) != 6 or len([img for img in images if img.stem.startswith("panel_")]) != 2:
            raise RuntimeError("Expected 4 single graphs and 2 combined pages, Check preview files")
        say("Using PowerPoint to reopen test file read-only.")
        check_powerpoint(folder / "check.pptx")
        say("via.Limits read from saved project, PowerPoint Detected 5 pages and 5 embedded Origin Plot.")
        say("In check.pptx double-click a chart, to test the local Origin editor.")
        return 0
    except Exception:
        say(traceback.format_exc())
        say(f"Self-test failed, Diagnostics saved to {log}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
