from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import matplotlib.pyplot as plt


LABELS = {
    "PDF_IQ": ("Q (Å⁻¹)", "I(Q)", None),
    "PDF_SQ": ("Q (Å⁻¹)", "S(Q)", 1),
    "PDF_FQ": ("Q (Å⁻¹)", "F(Q)", 0),
    "PDF_GR": ("r (Å)", "G(r)", 0),
    "PDF_GR_LORCH": ("r (Å)", "G(r)", 0),
    "XYE_RAW_DIFFRACTION": ("2θ / Q", "Intensity", None),
}


def style_axes(ax):
    for side in ["top", "right", "bottom", "left"]:
        ax.spines[side].set_visible(True)
        ax.spines[side].set_linewidth(1.0)
    ax.tick_params(direction="in")


def load_summary(out_dir: Path) -> pd.DataFrame:
    path = out_dir / "reports" / "pdfget_file_summary.csv"
    if not path.exists():
        raise FileNotFoundError(f"Run process_pdfget_folder.py first. Missing: {path}")
    return pd.read_csv(path)


def plot_individual(row, out_dir: Path, dpi: int):
    df = pd.read_csv(row["clean_csv"])
    xlabel, ylabel, ref = LABELS.get(row["data_type"], ("x", "y", None))

    fig, ax = plt.subplots(figsize=(6.0, 4.2))
    ax.plot(df["x"], df["y"], linewidth=1.2)
    if ref is not None:
        ax.axhline(ref, color="0.6", linestyle="--", linewidth=0.8)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(row["filename"], fontsize=10)
    if row["data_type"] in ["PDF_GR", "PDF_GR_LORCH"]:
        ax.set_xlim(max(0, df["x"].min()), min(30, df["x"].max()))
    style_axes(ax)
    fig.tight_layout()

    target = out_dir / "previews" / "individual" / f"{row['filename']}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(target, dpi=dpi)
    plt.close(fig)
    return str(target)


def plot_overlay(rows: pd.DataFrame, data_type: str, title: str, target: Path, xlim=None, dpi: int = 300):
    fig, ax = plt.subplots(figsize=(6.8, 4.8))
    xlabel, ylabel, ref = LABELS.get(data_type, ("x", "y", None))
    for _, row in rows.sort_values("qmax").iterrows():
        df = pd.read_csv(row["clean_csv"])
        label = f"qmax{int(row['qmax'])}" if pd.notna(row["qmax"]) else row["filename"]
        if row.get("is_lorch", False):
            label += " Lorch"
        ax.plot(df["x"], df["y"], linewidth=1.2, label=label)
    if ref is not None:
        ax.axhline(ref, color="0.6", linestyle="--", linewidth=0.8)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=10)
    if xlim:
        ax.set_xlim(*xlim)
    ax.legend(frameon=False, fontsize=9, loc="best")
    style_axes(ax)
    fig.tight_layout()
    target.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(target, dpi=dpi)
    plt.close(fig)
    return str(target)


def generate_previews(out_dir: Path, dpi: int = 300) -> dict:
    summary = load_summary(out_dir)
    individual = []
    combined = []

    for _, row in summary.iterrows():
        individual.append(plot_individual(row, out_dir, dpi))

    combined_dir = out_dir / "previews" / "combined"
    combined_dir.mkdir(parents=True, exist_ok=True)

    for sample, sample_df in summary.groupby("sample"):
        for dtype in ["PDF_IQ", "PDF_SQ", "PDF_FQ"]:
            rows = sample_df[sample_df["data_type"] == dtype]
            if len(rows):
                combined.append(plot_overlay(rows, dtype, f"{sample}: {dtype} qmax comparison", combined_dir / f"{sample}_{dtype}_qmax_comparison.png", dpi=dpi))

        rows = sample_df[sample_df["data_type"] == "PDF_GR"]
        if len(rows):
            combined.append(plot_overlay(rows, "PDF_GR", f"{sample}: G(r) qmax comparison", combined_dir / f"{sample}_PDF_GR_qmax_comparison.png", xlim=(0,30), dpi=dpi))
            combined.append(plot_overlay(rows, "PDF_GR", f"{sample}: G(r) zoom 1–6 Å", combined_dir / f"{sample}_PDF_GR_zoom_1_6A.png", xlim=(1,6), dpi=dpi))
            combined.append(plot_overlay(rows, "PDF_GR", f"{sample}: G(r) zoom 1–10 Å", combined_dir / f"{sample}_PDF_GR_zoom_1_10A.png", xlim=(1,10), dpi=dpi))
            combined.append(plot_overlay(rows, "PDF_GR", f"{sample}: G(r) long range 10–30 Å", combined_dir / f"{sample}_PDF_GR_10_30A.png", xlim=(10,30), dpi=dpi))

        rows = sample_df[sample_df["data_type"] == "PDF_GR_LORCH"]
        if len(rows):
            combined.append(plot_overlay(rows, "PDF_GR_LORCH", f"{sample}: Lorch G(r) qmax comparison", combined_dir / f"{sample}_PDF_GR_LORCH_qmax_comparison.png", xlim=(0,30), dpi=dpi))

        qmax_values = sorted([int(x) for x in sample_df["qmax"].dropna().unique()])
        for q in qmax_values:
            rows = sample_df[(sample_df["qmax"] == q) & (sample_df["data_type"].isin(["PDF_GR", "PDF_GR_LORCH"]))]
            if len(rows) >= 2:
                combined.append(plot_overlay(rows, "PDF_GR", f"{sample}: normal vs Lorch qmax{q}", combined_dir / f"{sample}_qmax{q}_normal_vs_lorch.png", xlim=(0,30), dpi=dpi))

    report = {
        "status": "PASS",
        "individual_preview_count": len(individual),
        "combined_preview_count": len(combined),
        "individual_previews": individual,
        "combined_previews": combined
    }
    (out_dir / "reports" / "pdfget_preview_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()
    report = generate_previews(Path(args.out_dir).resolve(), dpi=args.dpi)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
