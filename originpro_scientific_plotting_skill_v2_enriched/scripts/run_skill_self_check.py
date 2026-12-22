from pathlib import Path
import subprocess
import sys
import json

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "examples/skill_self_check_report.json"

REQUIRED = [
    "scripts/process_pdfget_folder.py",
    "scripts/generate_pdfget_previews.py",
    "scripts/generate_origin_pdfget_project.py",
    "scripts/run_full_data_folder_pipeline.py",
    "scripts/origin_to_powerpoint_embedded.py",
    "configs/pdfget_profiles.yaml",
]

def run(cmd):
    p = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    print(p.stdout)
    if p.stderr:
        print(p.stderr)
    return p.returncode == 0

def main():
    result = {
        "yaml_valid": False,
        "required_real_data_scripts_exist": {},
        "demo_data_generated": False,
        "demo_pipeline_passed": False,
        "status": "FAIL",
    }

    result["yaml_valid"] = run([sys.executable, "scripts/validate_yaml.py"])
    for rel in REQUIRED:
        result["required_real_data_scripts_exist"][rel] = (ROOT / rel).exists()

    result["demo_data_generated"] = run([sys.executable, "scripts/generate_demo_datasets.py"])
    demo_dir = ROOT / "examples/demo_data"
    demo_out = ROOT / "examples/demo_output_full_pipeline"
    result["demo_pipeline_passed"] = run([
        sys.executable,
        "scripts/run_full_data_folder_pipeline.py",
        "--data-dir", str(demo_dir),
        "--out-dir", str(demo_out),
        "--skip-origin",
        "--skip-powerpoint",
    ])

    if result["yaml_valid"] and all(result["required_real_data_scripts_exist"].values()) and result["demo_data_generated"] and result["demo_pipeline_passed"]:
        result["status"] = "PASS"

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))

    if result["status"] != "PASS":
        sys.exit(1)

if __name__ == "__main__":
    main()
