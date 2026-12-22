from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def run_step(name: str, cmd: list[str], cwd: Path) -> dict:
    print(f"\n=== {name} ===")
    print(" ".join(cmd))
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)
    if p.stdout:
        print(p.stdout)
    if p.stderr:
        print(p.stderr)
    return {
        "name": name,
        "command": cmd,
        "returncode": p.returncode,
        "status": "PASS" if p.returncode == 0 else "FAIL",
        "stdout": p.stdout,
        "stderr": p.stderr,
    }


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--skip-origin", action="store_true")
    parser.add_argument("--skip-powerpoint", action="store_true")
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    data_dir = Path(args.data_dir).resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else data_dir.parent / "output_full_pipeline"
    (out_dir / "reports").mkdir(parents=True, exist_ok=True)

    steps = []
    steps.append(run_step(
        "process_pdfget_folder",
        [sys.executable, "scripts/process_pdfget_folder.py", "--data-dir", str(data_dir), "--out-dir", str(out_dir)],
        root,
    ))
    steps.append(run_step(
        "generate_pdfget_previews",
        [sys.executable, "scripts/generate_pdfget_previews.py", "--out-dir", str(out_dir), "--dpi", str(args.dpi)],
        root,
    ))

    origin_step_ok = False
    if not args.skip_origin:
        origin_step = run_step(
            "generate_origin_pdfget_project",
            [sys.executable, "scripts/generate_origin_pdfget_project.py", "--out-dir", str(out_dir)],
            root,
        )
        steps.append(origin_step)
        origin_step_ok = origin_step["returncode"] == 0

    if not args.skip_powerpoint and origin_step_ok:
        origin_project_dir = out_dir / "origin_projects"
        ppt_dir = out_dir / "powerpoint"
        ppt_dir.mkdir(parents=True, exist_ok=True)
        for opju in origin_project_dir.glob("*.opju"):
            pptx = ppt_dir / f"{opju.stem}_embedded.pptx"
            steps.append(run_step(
                f"powerpoint_embed_{opju.stem}",
                [sys.executable, "scripts/origin_to_powerpoint_embedded.py", "--opju", str(opju), "--out", str(pptx)],
                root,
            ))
    elif not args.skip_powerpoint and not args.skip_origin and not origin_step_ok:
        steps.append({
            "name": "powerpoint_embed",
            "command": [],
            "returncode": 0,
            "status": "SKIPPED",
            "stdout": "",
            "stderr": "Skipped because Origin project generation failed or was skipped.",
        })

    # Status should reflect actual requested work, not only the first two Python steps.
    hard_failures = [s for s in steps if s["status"] == "FAIL"]
    status = "PASS" if not hard_failures else "FAIL"

    report = {
        "status": status,
        "data_dir": str(data_dir),
        "out_dir": str(out_dir),
        "origin_project_strategy": {
            "pdfget_project": "{sample}_PDFget_IQ_SQ_FQ_GR.opju",
            "xye_project": "{sample}_XYE_raw_diffraction.opju only if xy/xye exists",
        },
        "steps": steps,
        "origin_report": load_json(out_dir / "reports" / "origin_pdfget_project_report.json"),
        "note": "exported_figures and powerpoint are generated only after actual Origin graph pages are created.",
    }

    report_path = out_dir / "reports" / "run_full_pipeline_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"status": status, "report": str(report_path), "out_dir": str(out_dir)}, indent=2, ensure_ascii=True))

    if status != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
