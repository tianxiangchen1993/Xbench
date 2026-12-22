from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

import pandas as pd


@dataclass
class FileRecord:
    source_path: str
    filename: str
    sample: str
    qmax: Optional[int]
    data_type: str
    origin_project_group: str
    is_lorch: bool
    clean_csv: str
    n_points: int
    x_min: float
    x_max: float
    y_min: float
    y_max: float


def classify_file(path: Path) -> tuple[str, str, bool]:
    name = path.name.lower()
    if name.endswith(".lorch.gr"):
        return "PDF_GR_LORCH", "PDFget_IQ_SQ_FQ_GR", True
    if name.endswith(".gr"):
        return "PDF_GR", "PDFget_IQ_SQ_FQ_GR", False
    if name.endswith(".iq"):
        return "PDF_IQ", "PDFget_IQ_SQ_FQ_GR", False
    if name.endswith(".sq"):
        return "PDF_SQ", "PDFget_IQ_SQ_FQ_GR", False
    if name.endswith(".fq"):
        return "PDF_FQ", "PDFget_IQ_SQ_FQ_GR", False
    if name.endswith(".xye") or name.endswith(".xy"):
        return "XYE_RAW_DIFFRACTION", "XYE_raw_diffraction", False
    return "UNKNOWN", "UNKNOWN", False


def sample_and_qmax(path: Path) -> tuple[str, Optional[int]]:
    m = re.search(r"qmax(\d+)", path.name, flags=re.I)
    qmax = int(m.group(1)) if m else None
    sample = path.name[:m.start()].rstrip("-_ ") if m else path.stem
    return sample or "sample", qmax


def read_xy(path: Path) -> pd.DataFrame:
    rows = []
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith(("#", "!", "%", ";", "'")):
                continue
            parts = re.split(r"[\s,]+", s)
            nums = []
            for p in parts:
                try:
                    nums.append(float(p))
                except ValueError:
                    pass
            if len(nums) >= 2:
                rows.append(nums[:2])
    if not rows:
        raise ValueError(f"No numeric x-y data found: {path}")
    df = pd.DataFrame(rows, columns=["x", "y"]).dropna()
    return df.sort_values("x").reset_index(drop=True)


def subdir_for_type(data_type: str) -> str:
    return {
        "PDF_IQ": "iq",
        "PDF_SQ": "sq",
        "PDF_FQ": "fq",
        "PDF_GR": "gr",
        "PDF_GR_LORCH": "gr_lorch",
        "XYE_RAW_DIFFRACTION": "xye",
    }.get(data_type, "unknown")


def process_pdfget_folder(data_dir: Path, out_dir: Path) -> dict:
    clean_root = out_dir / "clean_csv"
    report_dir = out_dir / "reports"
    clean_root.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    records = []
    errors = []

    for path in sorted(data_dir.iterdir()):
        if not path.is_file():
            continue
        data_type, group, is_lorch = classify_file(path)
        if data_type == "UNKNOWN":
            continue
        try:
            df = read_xy(path)
            sample, qmax = sample_and_qmax(path)
            target_dir = clean_root / subdir_for_type(data_type)
            target_dir.mkdir(parents=True, exist_ok=True)
            clean_csv = target_dir / f"{path.name}.csv"
            df.to_csv(clean_csv, index=False)

            records.append(FileRecord(
                source_path=str(path),
                filename=path.name,
                sample=sample,
                qmax=qmax,
                data_type=data_type,
                origin_project_group=group,
                is_lorch=is_lorch,
                clean_csv=str(clean_csv),
                n_points=int(len(df)),
                x_min=float(df["x"].min()),
                x_max=float(df["x"].max()),
                y_min=float(df["y"].min()),
                y_max=float(df["y"].max()),
            ))
        except Exception as exc:
            errors.append({"file": str(path), "error": str(exc)})

    rows = [asdict(r) for r in records]
    summary_csv = report_dir / "pdfget_file_summary.csv"
    summary_json = report_dir / "pdfget_file_summary.json"
    pd.DataFrame(rows).to_csv(summary_csv, index=False)
    summary_json.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    report = {
        "status": "PASS" if records else "FAIL",
        "data_dir": str(data_dir),
        "out_dir": str(out_dir),
        "file_count": len(records),
        "errors": errors,
        "summary_csv": str(summary_csv),
        "summary_json": str(summary_json),
        "origin_project_strategy": {
            "pdfget_project": "{sample}_PDFget_IQ_SQ_FQ_GR.opju",
            "xye_project": "{sample}_XYE_raw_diffraction.opju only if xy/xye exists"
        }
    }
    (report_dir / "process_pdfget_folder_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args()

    data_dir = Path(args.data_dir).resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else data_dir.parent / "output_full_pipeline"
    report = process_pdfget_folder(data_dir, out_dir)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
