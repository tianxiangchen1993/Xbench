"""
02_preview_styles.py

Purpose:
    Generate matplotlib preview figures from clean CSV files and style YAML.

Run:
    python scripts/02_preview_styles.py
"""

from pathlib import Path
import json
import yaml
import pandas as pd
import matplotlib.pyplot as plt


BASE = Path(__file__).resolve().parents[1]
CLEAN_DIR = BASE / "clean_data"
STYLE_DIR = BASE / "styles"
META_DIR = BASE / "metadata"
PREVIEW_DIR = BASE / "preview_figures"

PREVIEW_DIR.mkdir(exist_ok=True)


def cm_to_inch(value):
    return value / 2.54


def load_style(style_name):
    with (STYLE_DIR / style_name).open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def plot_fit_style(df, style, sample_name, x_col, data_col, fit_col, diff_col):
    fig_cfg = style["figure"]
    font_cfg = style["font"]
    line_cfg = style["line"]
    axis_cfg = style["axis"]
    legend_cfg = style["legend"]
    diff_cfg = style["difference"]

    plt.rcParams["font.family"] = font_cfg.get("family", "Arial")

    fig, ax = plt.subplots(
        figsize=(cm_to_inch(fig_cfg["width_cm"]), cm_to_inch(fig_cfg["height_cm"])),
        dpi=fig_cfg["dpi"]
    )

    x = df[x_col]
    data = df[data_col]
    fit = df[fit_col]
    diff = df[diff_col]

    if diff_cfg.get("auto_offset", True):
        y_min = min(data.min(), fit.min())
        y_max = max(data.max(), fit.max())
        offset = y_min - diff_cfg.get("offset_ratio", 0.2) * (y_max - y_min)
        diff_to_plot = diff + offset
    else:
        diff_to_plot = diff

    ax.plot(x, data, label="Data", linewidth=line_cfg["data_width"])
    ax.plot(x, fit, label="Fit", linewidth=line_cfg["fit_width"])
    ax.plot(x, diff_to_plot, label="Diff.", linewidth=line_cfg["diff_width"])

    ax.set_xlabel(axis_cfg["xlabel"], fontsize=font_cfg["axis_label_size"])
    ax.set_ylabel(axis_cfg["ylabel"], fontsize=font_cfg["axis_label_size"])
    ax.tick_params(
        direction=axis_cfg.get("tick_direction", "in"),
        labelsize=font_cfg["tick_size"],
        length=axis_cfg.get("major_tick_length", 4)
    )

    if legend_cfg.get("show", True):
        ax.legend(
            loc=legend_cfg.get("position", "best"),
            frameon=legend_cfg.get("frame", False),
            fontsize=font_cfg["legend_size"]
        )

    fig.tight_layout()

    for ext in style["export"]["formats"]:
        out = PREVIEW_DIR / f"{sample_name}_preview.{ext}"
        fig.savefig(out, dpi=fig_cfg["dpi"])
        print(f"Saved preview: {out}")

    plt.close(fig)


def main():
    for meta_path in META_DIR.glob("*_metadata.json"):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        sample_name = meta["sample"]
        df = pd.read_csv(BASE / meta["clean_file"])
        style = load_style(meta["recommended_style"])

        if meta["data_type"] == "pdf_fit":
            plot_fit_style(df, style, sample_name, "x", "data", "fit", "diff")
        elif meta["data_type"] == "xrd_refinement":
            plot_fit_style(df, style, sample_name, "2theta", "Experiment", "Calculated", "Difference")
        else:
            print(f"Skipped unsupported data type: {meta['data_type']}")


if __name__ == "__main__":
    main()
