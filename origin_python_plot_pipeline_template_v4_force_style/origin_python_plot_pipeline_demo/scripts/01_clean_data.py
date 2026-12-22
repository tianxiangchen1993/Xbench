"""
01_clean_data.py

Purpose:
    Read raw TXT/XY/CSV/DAT files, remove comments, standardize columns,
    and export clean CSV + metadata JSON.

Run:
    python scripts/01_clean_data.py
"""

from pathlib import Path
import json
import pandas as pd


BASE = Path(__file__).resolve().parents[1]
RAW_DIR = BASE / "raw_data"
CLEAN_DIR = BASE / "clean_data"
META_DIR = BASE / "metadata"

CLEAN_DIR.mkdir(exist_ok=True)
META_DIR.mkdir(exist_ok=True)


def read_numeric_table(path: Path) -> pd.DataFrame:
    rows = []

    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()

            if not line:
                continue

            if line.startswith(("#", "'", "//", ";")):
                continue

            parts = line.replace(",", " ").split()

            try:
                nums = [float(x) for x in parts]
            except ValueError:
                continue

            if len(nums) >= 2:
                rows.append(nums)

    if not rows:
        raise ValueError(f"No numeric data found in {path}")

    max_cols = max(len(r) for r in rows)
    rows = [r[:max_cols] for r in rows if len(r) == max_cols]

    return pd.DataFrame(rows)


def infer_data_type(path: Path, df: pd.DataFrame) -> str:
    """
    Infer plot/data type from filename.

    Important:
        Check XRD before PDF.
        The old version checked PDF first and used `"r" in name`,
        which accidentally classified `Sample02_XRD_raw.xy` as PDF
        because the word `raw` contains the letter `r`.
    """
    name = path.name.lower()
    suffix = path.suffix.lower()

    xrd_keywords = ["xrd", "2theta", "rietveld", "pawley", "refinement"]
    pdf_keywords = ["pdf", "gr", "g(r)", "pair_distribution"]
    exafs_keywords = ["exafs", "xas", "xanes", "xafs", "chi"]

    if any(k in name for k in xrd_keywords):
        return "xrd_refinement"

    if any(k in name for k in pdf_keywords):
        return "pdf_fit"

    if any(k in name for k in exafs_keywords):
        return "xas"

    if suffix == ".xy":
        return "xrd_refinement"

    if suffix == ".gr":
        return "pdf_fit"

    return "general_line"


def standardize_columns(df: pd.DataFrame, data_type: str) -> pd.DataFrame:
    if data_type == "pdf_fit" and df.shape[1] >= 4:
        df = df.iloc[:, :4]
        df.columns = ["x", "data", "fit", "diff"]

    elif data_type == "xrd_refinement" and df.shape[1] >= 4:
        df = df.iloc[:, :4]
        df.columns = ["2theta", "Experiment", "Calculated", "Difference"]

    elif data_type == "xrd_refinement" and df.shape[1] == 2:
        df = df.iloc[:, :2]
        df.columns = ["2theta", "Intensity"]

    else:
        cols = ["x"] + [f"y{i}" for i in range(1, df.shape[1])]
        df.columns = cols

    return df


def get_style_and_template(data_type: str):
    if data_type == "pdf_fit":
        return "pdf_fit_style.yaml", "PDF_fit_template.otp"

    if data_type == "xrd_refinement":
        return "xrd_refinement_style.yaml", "XRD_refinement_template.otp"

    if data_type == "xas":
        return "xas_style.yaml", "XAS_template.otp"

    return "general_line_style.yaml", "General_line_template.otp"


def main():
    for path in RAW_DIR.glob("*"):
        if path.suffix.lower() not in [".txt", ".dat", ".csv", ".xy", ".gr", ".out"]:
            continue

        df = read_numeric_table(path)
        data_type = infer_data_type(path, df)
        clean_df = standardize_columns(df, data_type)

        sample_name = path.stem.replace("_raw", "")
        clean_path = CLEAN_DIR / f"{sample_name}_clean.csv"
        meta_path = META_DIR / f"{sample_name}_metadata.json"

        clean_df.to_csv(clean_path, index=False)

        style_name, template_name = get_style_and_template(data_type)

        meta = {
            "sample": sample_name,
            "raw_file": str(path.relative_to(BASE)),
            "clean_file": str(clean_path.relative_to(BASE)),
            "data_type": data_type,
            "recommended_style": style_name,
            "origin_template": template_name
        }

        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        print(f"Cleaned: {path.name} -> {clean_path.name}")
        print(f"  data_type: {data_type}")
        print(f"  style: {style_name}")
        print(f"  template: {template_name}")


if __name__ == "__main__":
    main()
