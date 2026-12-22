from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterable

import pandas as pd


# Avoid Windows GBK console crash when printing Å, θ, superscript, etc.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


LABELS = {
    "PDF_IQ": ("Q (Angstrom^-1)", "I(Q)", None),
    "PDF_SQ": ("Q (Angstrom^-1)", "S(Q)", 1.0),
    "PDF_FQ": ("Q (Angstrom^-1)", "F(Q)", 0.0),
    "PDF_GR": ("r (Angstrom)", "G(r)", 0.0),
    "PDF_GR_LORCH": ("r (Angstrom)", "G(r)", 0.0),
    "XYE_RAW_DIFFRACTION": ("2theta / Q", "Intensity", None),
}


GRAPH_PLAN = [
    {
        "name": "IQ_qmax_comparison",
        "title": "I(Q) qmax comparison",
        "data_types": ["PDF_IQ"],
        "xlim": None,
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
    {
        "name": "SQ_qmax_comparison",
        "title": "S(Q) qmax comparison",
        "data_types": ["PDF_SQ"],
        "xlim": None,
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
    {
        "name": "FQ_qmax_comparison",
        "title": "F(Q) qmax comparison",
        "data_types": ["PDF_FQ"],
        "xlim": None,
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
    {
        "name": "GR_qmax_comparison",
        "title": "G(r) qmax comparison",
        "data_types": ["PDF_GR"],
        "xlim": (0, 30),
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
    {
        "name": "GR_Lorch_qmax_comparison",
        "title": "G(r) Lorch qmax comparison",
        "data_types": ["PDF_GR_LORCH"],
        "xlim": (0, 30),
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
    {
        "name": "GR_zoom_1_6A",
        "title": "G(r) zoom 1-6 A",
        "data_types": ["PDF_GR"],
        "xlim": (1, 6),
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
    {
        "name": "GR_zoom_1_10A",
        "title": "G(r) zoom 1-10 A",
        "data_types": ["PDF_GR"],
        "xlim": (1, 10),
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
    {
        "name": "GR_long_range_10_30A",
        "title": "G(r) long range 10-30 A",
        "data_types": ["PDF_GR"],
        "xlim": (10, 30),
        "export_group": "PDFget_IQ_SQ_FQ_GR",
    },
]


def safe_name(text: str, max_len: int = 30) -> str:
    text = re.sub(r"[^0-9A-Za-z_]+", "_", str(text)).strip("_")
    if not text:
        text = "Graph"
    return text[:max_len]


def sorted_rows(rows: pd.DataFrame) -> pd.DataFrame:
    if "qmax" in rows.columns:
        return rows.sort_values(["qmax", "filename"], na_position="last")
    return rows.sort_values(["filename"])


def load_curve(row: pd.Series, xlim=None) -> pd.DataFrame:
    df = pd.read_csv(row["clean_csv"])
    df = df.rename(columns={df.columns[0]: "x", df.columns[1]: "y"})
    if xlim is not None:
        df = df[(df["x"] >= xlim[0]) & (df["x"] <= xlim[1])]
    return df[["x", "y"]].dropna().reset_index(drop=True)


def make_wide_dataframe(rows: pd.DataFrame, xlim=None) -> tuple[pd.DataFrame, list[tuple[int, int, str]]]:
    """Return dataframe with x/y pairs and list of (x_col_index, y_col_index, label)."""
    cols = {}
    plot_pairs = []
    col_index = 0

    for _, row in sorted_rows(rows).iterrows():
        curve = load_curve(row, xlim=xlim)
        qmax = row.get("qmax", None)
        label = f"qmax{int(qmax)}" if pd.notna(qmax) else str(row["filename"])
        if bool(row.get("is_lorch", False)):
            label += " Lorch"

        stem = safe_name(label, 18)
        x_name = f"x_{stem}"
        y_name = f"y_{stem}"
        cols[x_name] = curve["x"]
        cols[y_name] = curve["y"]
        plot_pairs.append((col_index, col_index + 1, label))
        col_index += 2

    wide = pd.DataFrame(cols)
    return wide, plot_pairs


def set_basic_layer_style(op, layer, x_label: str, y_label: str, xlim=None):
    """Use LabTalk where possible. Fail silently on Origin version differences."""
    try:
        layer.rescale()
    except Exception:
        pass

    if xlim is not None:
        try:
            op.lt_exec(f"layer.x.from={float(xlim[0])}; layer.x.to={float(xlim[1])};")
        except Exception:
            pass

    # Clean publication-like baseline style. Use ASCII labels to avoid Windows code page issues.
    for cmd in [
        "layer -a;",
        "legend -r;",
        "page.active = 1;",
        "layer.x.showAxes=3;",
        "layer.y.showAxes=3;",
        "layer.x.ticks=1;",
        "layer.y.ticks=1;",
        "layer.x.minorTicks=1;",
        "layer.y.minorTicks=1;",
    ]:
        try:
            op.lt_exec(cmd)
        except Exception:
            pass

    try:
        op.lt_exec(f'label -xb "{x_label}";')
        op.lt_exec(f'label -yl "{y_label}";')
    except Exception:
        pass


def add_reference_line(op, y: float):
    try:
        # Draw a simple horizontal reference line across current x range.
        op.lt_exec(f"draw -n refline -l -h {float(y)};")
        op.lt_exec("refline.color = color(gray); refline.style = 2; refline.width = 1;")
    except Exception:
        pass


def add_plots_to_graph(op, graph, worksheet, plot_pairs):
    layer = graph[0]
    added = 0

    for x_col, y_col, label in plot_pairs:
        try:
            plot = layer.add_plot(worksheet, y_col, colx=x_col)
            try:
                plot.label = label
            except Exception:
                pass
            added += 1
            continue
        except Exception:
            pass

        try:
            plot = layer.add_plot(worksheet, y_col, x_col)
            added += 1
            continue
        except Exception:
            pass

    if added == 0:
        raise RuntimeError("No plots were added to the Origin graph. Check originpro Layer.add_plot API.")

    try:
        layer.group()
    except Exception:
        # Grouping is nice-to-have for style editing, but graph existence/export is more important.
        pass

    try:
        layer.rescale()
    except Exception:
        pass

    return added


def export_graph(graph, out_base: Path) -> dict:
    out_base.parent.mkdir(parents=True, exist_ok=True)
    png = out_base.with_suffix(".png")
    pdf = out_base.with_suffix(".pdf")
    result = {"png": str(png), "pdf": str(pdf), "png_ok": False, "pdf_ok": False}

    for target, key in [(png, "png_ok"), (pdf, "pdf_ok")]:
        try:
            graph.save_fig(str(target))
            result[key] = target.exists()
        except Exception as exc:
            result[key] = False
            result[f"{key}_error"] = str(exc)

    return result


def make_origin_graph(op, sample: str, rows: pd.DataFrame, plan: dict, exported_dir: Path) -> dict:
    data_type_for_label = plan["data_types"][0]
    x_label, y_label, ref_y = LABELS.get(data_type_for_label, ("x", "y", None))

    wide, plot_pairs = make_wide_dataframe(rows, xlim=plan.get("xlim"))
    if wide.empty:
        raise RuntimeError(f"No data for graph plan: {plan['name']}")

    wks = op.new_sheet("w", lname=safe_name(plan["name"], 25))
    wks.from_df(wide)

    graph = op.new_graph(template="line", lname=safe_name(plan["name"], 25))
    added = add_plots_to_graph(op, graph, wks, plot_pairs)

    try:
        graph.activate()
    except Exception:
        pass

    set_basic_layer_style(op, graph[0], x_label, y_label, xlim=plan.get("xlim"))
    if ref_y is not None:
        add_reference_line(op, ref_y)

    export = export_graph(graph, exported_dir / safe_name(plan["name"], 80))

    return {
        "graph_page": getattr(graph, "name", plan["name"]),
        "title": plan["title"],
        "data_types": plan["data_types"],
        "curve_count": added,
        "export": export,
    }


def make_normal_vs_lorch_graphs(op, sample_df: pd.DataFrame, sample: str, exported_dir: Path) -> list[dict]:
    results = []
    qvals = sorted([int(q) for q in sample_df["qmax"].dropna().unique()])
    for q in qvals:
        rows = sample_df[
            (sample_df["qmax"] == q)
            & (sample_df["data_type"].isin(["PDF_GR", "PDF_GR_LORCH"]))
        ]
        if len(rows) < 2:
            continue

        plan = {
            "name": f"GR_qmax{q}_normal_vs_lorch",
            "title": f"G(r) normal vs Lorch qmax{q}",
            "data_types": ["PDF_GR", "PDF_GR_LORCH"],
            "xlim": (0, 30),
        }
        results.append(make_origin_graph(op, sample, rows, plan, exported_dir))
    return results


def generate_pdfget_project_for_sample(op, sample: str, sample_df: pd.DataFrame, project_dir: Path, exported_root: Path) -> dict:
    pdfget_df = sample_df[sample_df["origin_project_group"] == "PDFget_IQ_SQ_FQ_GR"]
    if len(pdfget_df) == 0:
        return {}

    project_path = project_dir / f"{sample}_PDFget_IQ_SQ_FQ_GR.opju"
    exported_dir = exported_root / "PDFget_IQ_SQ_FQ_GR"
    graph_results = []

    op.new()

    # Keep all clean data workbooks in the same project for later Origin editing.
    for _, row in sorted_rows(pdfget_df).iterrows():
        try:
            wks = op.new_sheet("w", lname=safe_name(row["filename"], 25))
            data = pd.read_csv(row["clean_csv"])
            wks.from_df(data)
        except Exception:
            pass

    for plan in GRAPH_PLAN:
        rows = pdfget_df[pdfget_df["data_type"].isin(plan["data_types"])]
        if len(rows) == 0:
            continue
        graph_results.append(make_origin_graph(op, sample, rows, plan, exported_dir))

    graph_results.extend(make_normal_vs_lorch_graphs(op, pdfget_df, sample, exported_dir))

    op.save(str(project_path))

    return {
        "sample": sample,
        "type": "PDFget_IQ_SQ_FQ_GR",
        "path": str(project_path),
        "included_data_types": sorted(pdfget_df["data_type"].unique().tolist()),
        "graph_pages": graph_results,
        "exported_figure_dir": str(exported_dir),
    }


def generate_xye_project_for_sample(op, sample: str, sample_df: pd.DataFrame, project_dir: Path, exported_root: Path) -> dict:
    xye_df = sample_df[sample_df["origin_project_group"] == "XYE_raw_diffraction"]
    if len(xye_df) == 0:
        return {"generated": False, "path": None, "reason": "No .xy/.xye data found."}

    project_path = project_dir / f"{sample}_XYE_raw_diffraction.opju"
    exported_dir = exported_root / "XYE_raw_diffraction"
    op.new()

    graph_results = []
    for _, row in sorted_rows(xye_df).iterrows():
        plan = {
            "name": safe_name(Path(row["filename"]).stem),
            "title": row["filename"],
            "data_types": ["XYE_RAW_DIFFRACTION"],
            "xlim": None,
        }
        graph_results.append(make_origin_graph(op, sample, pd.DataFrame([row]), plan, exported_dir))

    op.save(str(project_path))
    return {
        "generated": True,
        "sample": sample,
        "type": "XYE_raw_diffraction",
        "path": str(project_path),
        "graph_pages": graph_results,
        "exported_figure_dir": str(exported_dir),
    }


def generate_origin_pdfget_project(out_dir: Path) -> dict:
    report_dir = out_dir / "reports"
    project_dir = out_dir / "origin_projects"
    exported_root = out_dir / "exported_figures"
    project_dir.mkdir(parents=True, exist_ok=True)
    exported_root.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    summary_path = report_dir / "pdfget_file_summary.csv"
    if not summary_path.exists():
        raise FileNotFoundError(f"Missing summary: {summary_path}")

    df = pd.read_csv(summary_path)

    try:
        import originpro as op
    except Exception as exc:
        report = {
            "status": "SKIPPED",
            "reason": "originpro is not available in this Python environment",
            "error": str(exc),
        }
        (report_dir / "origin_pdfget_project_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return report

    try:
        op.set_show(True)
    except Exception:
        pass

    pdfget_projects = []
    xye_projects = []

    for sample, sample_df in df.groupby("sample"):
        pdf_proj = generate_pdfget_project_for_sample(op, sample, sample_df, project_dir, exported_root)
        if pdf_proj:
            pdfget_projects.append(pdf_proj)

        xye_proj = generate_xye_project_for_sample(op, sample, sample_df, project_dir, exported_root)
        xye_projects.append(xye_proj)

    report = {
        "status": "PASS",
        "origin_projects": {
            "pdfget_projects": pdfget_projects,
            "xye_projects": xye_projects,
        },
        "exported_figures_dir": str(exported_root),
        "note": "This version creates actual Origin graph pages and exports PNG/PDF, so PowerPoint embedding can find graph pages.",
    }
    (report_dir / "origin_pdfget_project_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    report = generate_origin_pdfget_project(Path(args.out_dir).resolve())
    # ASCII-safe output for Windows consoles using GBK/code page 936.
    print(json.dumps(report, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
