r"""
analyze_origin_otpu_templates.py

Purpose
-------
Scan your OriginPro User Files folder, test every .otpu graph template,
create a small demo plot using each template, export preview PNGs, and
write a summary report.

This does NOT parse .otpu as a binary file. Instead, it uses OriginPro itself
through the official external Python package `originpro`.

Recommended run location:
    Any Windows terminal where `originpro` is installed.

Install:
    python -m pip install originpro pandas numpy

Run:
    python analyze_origin_otpu_templates.py

Default template folder:
    ~\Documents\OriginLab\User Files

Outputs:
    origin_template_analysis/
        template_analysis_summary.csv
        template_analysis_summary.json
        previews/*.png
        logs/template_analysis_log.txt

What this script checks
-----------------------
For each .otpu template:
    1. Can OriginPro open the template?
    2. Can it accept standard fitting data columns?
    3. Can it plot Data / Fit / Difference in one layer?
    4. Can it export a preview image?
    5. Which data type does the filename likely correspond to?
       pdf_fit, xrd_refinement, xanes, k_space, r_space, sq, fq, iq, etc.

Important
---------
This is a diagnostic script. It helps us identify which templates are usable
and visually inspect which template has the correct style. After this, the
real production script should use only the selected templates, for example:

    pdf_fit        -> G(r)-fitting.otpu
    xrd_refinement -> SXRD-ftting.otpu

Author workflow:
    Python prepares data -> Origin opens existing .otpu -> Python binds data
    -> Origin template controls final style -> save .opju / png / pdf
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------
# User settings
# ---------------------------------------------------------------------

TEMPLATE_DIR = Path.home() / "Documents" / "OriginLab" / "User Files"

OUTPUT_DIR = Path.cwd() / "origin_template_analysis"
PREVIEW_DIR = OUTPUT_DIR / "previews"
LOG_DIR = OUTPUT_DIR / "logs"

SHOW_ORIGIN = True
CLOSE_ORIGIN_AFTER_FINISHED = False

# Choose whether to add demo curves into each template.
# True is recommended for visual diagnosis.
ADD_DEMO_PLOTS = True


# ---------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------

def ensure_dirs() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    PREVIEW_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)


LOG_PATH = LOG_DIR / "template_analysis_log.txt"


def log(msg: str) -> None:
    print(msg)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


# ---------------------------------------------------------------------
# Origin setup
# ---------------------------------------------------------------------

def import_originpro():
    try:
        import originpro as op
        return op
    except ImportError as exc:
        raise ImportError(
            "originpro is not installed in this Python environment.\n"
            "Please run:\n"
            "    python -m pip install originpro\n"
        ) from exc


def setup_origin(op, show: bool = True) -> None:
    def origin_shutdown_exception_hook(exctype, value, tb):
        try:
            if op and getattr(op, "oext", None):
                op.exit()
        finally:
            sys.__excepthook__(exctype, value, tb)

    if op and getattr(op, "oext", None):
        sys.excepthook = origin_shutdown_exception_hook
        op.set_show(show)


def lt_safe(op, cmd: str):
    """Run a LabTalk command safely."""
    try:
        return op.lt_exec(cmd)
    except Exception as exc:
        log(f"LabTalk failed: {cmd} | {exc}")
        return None


def lt_int_safe(op, expr: str, default=None):
    """
    Try to evaluate an Origin/LabTalk integer expression.
    Examples that may work depending on Origin version:
        page.nlayers
        layer.nplots
    """
    try:
        return op.lt_int(expr)
    except Exception:
        return default


def lt_str_safe(op, expr: str, default=""):
    try:
        return op.lt_str(expr)
    except Exception:
        return default


# ---------------------------------------------------------------------
# Template classification
# ---------------------------------------------------------------------

def infer_template_type(path: Path) -> str:
    name = path.name.lower()

    if any(k in name for k in ["g(r)", "gr", "pdf"]):
        if "fit" in name or "fitting" in name:
            return "pdf_fit"
        return "pdf_gr"

    if any(k in name for k in ["sxrd", "xrd", "rietveld", "refinement", "powder"]):
        if any(k in name for k in ["fit", "ftting", "fitting", "refine", "refinement"]):
            return "xrd_refinement"
        return "xrd_simple"

    if "xanes" in name:
        return "xanes"

    if any(k in name for k in ["exafs", "k space", "k_space", "k3", "k2"]):
        return "k_space"

    if any(k in name for k in ["r_space", "r space", "r+q"]):
        return "r_space"

    if any(k in name for k in ["s(q)", "sq", "s q"]):
        return "sq"

    if any(k in name for k in ["f(q)", "fq", "f q"]):
        return "fq"

    if any(k in name for k in ["iq", "i(q)", "i q"]):
        return "iq"

    if any(k in name for k in ["lcf"]):
        return "lcf"

    if any(k in name for k in ["wavelet"]):
        return "wavelet"

    if any(k in name for k in ["contour"]):
        return "contour"

    return "unknown"


# ---------------------------------------------------------------------
# Demo data
# ---------------------------------------------------------------------

def peak(x, center, amp, width):
    return amp * np.exp(-((x - center) ** 2) / (2 * width ** 2))


def make_pdf_demo_data() -> pd.DataFrame:
    x = np.linspace(1, 10, 1200)
    fit = (
        peak(x, 2.85, 2.0, 0.10)
        + peak(x, 4.05, 1.35, 0.16)
        + peak(x, 5.75, 0.85, 0.22)
        + peak(x, 7.20, 0.55, 0.28)
        + 0.08 * np.sin(4.5 * x) * np.exp(-0.12 * x)
    )
    rng = np.random.default_rng(42)
    data = fit + rng.normal(0, 0.045, len(x))
    diff = data - fit

    offset = min(data.min(), fit.min()) - 0.22 * (max(data.max(), fit.max()) - min(data.min(), fit.min()))
    return pd.DataFrame({
        "r": x,
        "Data": data,
        "Fit": fit,
        "Diff": diff + offset,
        "Diff_original": diff,
    })


def make_xrd_demo_data() -> pd.DataFrame:
    x = np.linspace(10, 80, 2500)
    background = 80 + 10 * np.sin(x / 8)
    calc = (
        background
        + peak(x, 27.4, 1200, 0.18)
        + peak(x, 31.7, 780, 0.22)
        + peak(x, 45.5, 1000, 0.20)
        + peak(x, 56.3, 560, 0.25)
        + peak(x, 66.1, 430, 0.30)
    )
    rng = np.random.default_rng(43)
    exp = calc + rng.normal(0, 25, len(x))
    diff = exp - calc

    offset = min(exp.min(), calc.min()) - 0.18 * (max(exp.max(), calc.max()) - min(exp.min(), calc.min()))
    return pd.DataFrame({
        "2theta": x,
        "Experiment": exp,
        "Calculated": calc,
        "Difference": diff + offset,
        "Difference_original": diff,
    })


def make_generic_demo_data(template_type: str) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """
    Returns:
        df with A-E style columns
        info dict with axis labels and legend names
    """
    if template_type in ["pdf_fit", "pdf_gr", "r_space"]:
        return make_pdf_demo_data(), {
            "x_label": "r (Å)",
            "y_label": "G(r)",
            "legend1": "Data",
            "legend2": "Fit",
            "legend3": "Diff",
        }

    if template_type in ["xrd_refinement", "xrd_simple"]:
        return make_xrd_demo_data(), {
            "x_label": "2theta (deg)",
            "y_label": "Intensity (a.u.)",
            "legend1": "Experiment",
            "legend2": "Calculated",
            "legend3": "Difference",
        }

    # Generic smooth line demo for XANES/K-space/SQ/FQ/IQ/etc.
    x = np.linspace(0, 12, 1000)
    y1 = np.sin(x) * np.exp(-0.08 * x)
    y2 = np.sin(x + 0.15) * np.exp(-0.08 * x)
    y3 = y1 - y2 - 0.8

    return pd.DataFrame({
        "X": x,
        "Data": y1,
        "Fit": y2,
        "Difference": y3,
        "Difference_original": y1 - y2,
    }), {
        "x_label": "X",
        "y_label": "Y",
        "legend1": "Data",
        "legend2": "Fit",
        "legend3": "Difference",
    }


# ---------------------------------------------------------------------
# Graph creation and inspection
# ---------------------------------------------------------------------

def push_df_to_origin(op, df: pd.DataFrame, template_stem: str):
    wb = op.new_book(type="w", lname=f"Data_{template_stem[:20]}")
    wks = wb[0]
    wks.name = "Demo_Data"
    wks.from_df(df)

    try:
        wks.cols_axis("XYYYY")
    except Exception:
        pass

    return wks


def add_demo_plots_to_template(graph, wks):
    """
    Adds three plots:
        B vs A
        C vs A
        D vs A

    We intentionally use Origin short names for robustness.
    """
    layer = graph[0]

    # 202 is often line + symbol in Origin, 200 is line.
    # For diagnostics, use 202 so Line+Symbol templates can reveal themselves.
    try:
        layer.add_plot(wks, coly="B", colx="A", type=202)
        layer.add_plot(wks, coly="C", colx="A", type=202)
        layer.add_plot(wks, coly="D", colx="A", type=202)
        layer.rescale()
    except Exception:
        # fallback to line plot
        layer.add_plot(wks, coly="B", colx="A", type=200)
        layer.add_plot(wks, coly="C", colx="A", type=200)
        layer.add_plot(wks, coly="D", colx="A", type=200)
        layer.rescale()


def apply_basic_labels(op, info: Dict[str, str]) -> None:
    lt_safe(op, f'xlabel "{info["x_label"]}"')
    lt_safe(op, f'ylabel "{info["y_label"]}"')
    lt_safe(op, "legend -r")


def inspect_active_graph(op) -> Dict[str, object]:
    """
    Best-effort graph inspection.

    Not every LabTalk expression is available in every Origin version,
    so some fields may be None.
    """
    result = {}

    result["page_nlayers"] = lt_int_safe(op, "page.nlayers", None)
    result["layer_nplots"] = lt_int_safe(op, "layer.nplots", None)

    # Group-related information is difficult to read consistently.
    # We still attempt a few common indicators.
    result["active_graph_name"] = lt_str_safe(op, "page.name$", "")
    result["active_layer_name"] = lt_str_safe(op, "layer.name$", "")

    return result


def export_preview(graph, template_path: Path, template_type: str) -> Path:
    safe_name = template_path.stem.replace(" ", "_").replace("(", "").replace(")", "")
    out = PREVIEW_DIR / f"{safe_name}__{template_type}.png"
    graph.save_fig(str(out), width=1400)
    return out


def analyze_one_template(op, template_path: Path) -> Dict[str, object]:
    template_type = infer_template_type(template_path)

    record: Dict[str, object] = {
        "template_name": template_path.name,
        "template_path": str(template_path),
        "template_type_guess": template_type,
        "open_ok": False,
        "demo_plot_ok": False,
        "export_ok": False,
        "preview_png": "",
        "error": "",
        "page_nlayers": None,
        "layer_nplots": None,
        "active_graph_name": "",
        "active_layer_name": "",
    }

    log("=" * 80)
    log(f"Template: {template_path.name}")
    log(f"Guess type: {template_type}")

    try:
        op.new()

        df, info = make_generic_demo_data(template_type)
        wks = push_df_to_origin(op, df, template_path.stem)

        graph = op.new_graph(template=str(template_path))
        graph.activate()
        record["open_ok"] = True

        if ADD_DEMO_PLOTS:
            add_demo_plots_to_template(graph, wks)
            apply_basic_labels(op, info)
            record["demo_plot_ok"] = True

        graph.activate()
        inspect = inspect_active_graph(op)
        record.update(inspect)

        preview = export_preview(graph, template_path, template_type)
        record["preview_png"] = str(preview)
        record["export_ok"] = True

        log(f"Preview: {preview}")
        log(f"Layers: {record['page_nlayers']} | Plots: {record['layer_nplots']}")

    except Exception:
        err = traceback.format_exc()
        record["error"] = err
        log("ERROR:")
        log(err)

    return record


# ---------------------------------------------------------------------
# Recommendation
# ---------------------------------------------------------------------

def make_recommendations(records: List[Dict[str, object]]) -> Dict[str, List[str]]:
    """
    Give a simple filename-based recommendation list for production mapping.
    """
    rec = {
        "pdf_fit": [],
        "xrd_refinement": [],
        "xanes": [],
        "k_space": [],
        "r_space": [],
        "sq": [],
        "fq": [],
        "iq": [],
    }

    for r in records:
        if not r.get("open_ok"):
            continue

        t = r.get("template_type_guess")
        name = str(r.get("template_name"))

        if t in rec:
            rec[t].append(name)

    return rec


# ---------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------

def main():
    ensure_dirs()
    LOG_PATH.write_text("", encoding="utf-8")

    if not TEMPLATE_DIR.exists():
        raise FileNotFoundError(f"Template folder not found: {TEMPLATE_DIR}")

    templates = sorted(TEMPLATE_DIR.glob("*.otpu"))

    if not templates:
        raise FileNotFoundError(f"No .otpu files found in: {TEMPLATE_DIR}")

    log(f"Template folder: {TEMPLATE_DIR}")
    log(f"Found {len(templates)} .otpu templates")

    op = import_originpro()
    setup_origin(op, show=SHOW_ORIGIN)

    records: List[Dict[str, object]] = []

    try:
        for template_path in templates:
            record = analyze_one_template(op, template_path)
            records.append(record)

        df = pd.DataFrame(records)
        csv_path = OUTPUT_DIR / "template_analysis_summary.csv"
        json_path = OUTPUT_DIR / "template_analysis_summary.json"
        rec_path = OUTPUT_DIR / "template_recommendations.json"

        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        json_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")

        rec = make_recommendations(records)
        rec_path.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")

        log("=" * 80)
        log(f"Saved summary CSV: {csv_path}")
        log(f"Saved summary JSON: {json_path}")
        log(f"Saved recommendations: {rec_path}")
        log(f"Saved previews in: {PREVIEW_DIR}")

        log("\nRecommended candidates:")
        for key, names in rec.items():
            if names:
                log(f"  {key}: {names}")

    finally:
        if CLOSE_ORIGIN_AFTER_FINISHED:
            if op and getattr(op, "oext", None):
                op.exit()
            log("Origin closed.")
        else:
            log("Origin remains open.")


if __name__ == "__main__":
    main()
