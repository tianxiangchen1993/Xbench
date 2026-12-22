"""
analyze_origin_official_graphing_files.py

Purpose
-------
Analyze OriginPro official graphing examples/templates in:

    C:\ProgramData\OriginLab\98\Origin\Central\Graphing

This script uses OriginPro itself through the external Python package `originpro`.
It does NOT parse OPJU/OTPU binary files directly.

It will:
    1. Recursively scan official Origin graphing folders.
    2. Find .opju, .opj, .otpu, .otp files.
    3. Open each file/template with OriginPro.
    4. Export preview PNGs of graph pages when possible.
    5. Try to record number of layers and plots.
    6. Save summary CSV/JSON reports.

Install
-------
    python -m pip install originpro pandas

Run
---
    python analyze_origin_official_graphing_files.py

Output
------
    official_origin_graphing_analysis/
        official_graphing_summary.csv
        official_graphing_summary.json
        previews/
        logs/

Notes
-----
This is a diagnostic script. The goal is to understand Origin official plotting
strategy: graph pages, layers, grouped plots, line+symbol styles, legends,
templates, and reusable project structures.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Dict, List

import pandas as pd


# ---------------------------------------------------------------------
# User settings
# ---------------------------------------------------------------------

SOURCE_DIR = Path(r"C:\ProgramData\OriginLab\98\Origin\Central\Graphing")

OUTPUT_DIR = Path.cwd() / "official_origin_graphing_analysis"
PREVIEW_DIR = OUTPUT_DIR / "previews"
LOG_DIR = OUTPUT_DIR / "logs"

SHOW_ORIGIN = True
CLOSE_ORIGIN_AFTER_FINISHED = False

SUPPORTED_SUFFIXES = [".opju", ".opj", ".otpu", ".otp"]


# ---------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------

def ensure_dirs():
    OUTPUT_DIR.mkdir(exist_ok=True)
    PREVIEW_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)


LOG_PATH = LOG_DIR / "official_graphing_analysis_log.txt"


def log(msg: str):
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
            "originpro is not installed.\n"
            "Please run:\n"
            "    python -m pip install originpro\n"
        ) from exc


def setup_origin(op, show=True):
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
    try:
        return op.lt_exec(cmd)
    except Exception as exc:
        log(f"LabTalk failed: {cmd} | {exc}")
        return None


def lt_int_safe(op, expr: str, default=None):
    try:
        return op.lt_int(expr)
    except Exception:
        return default


def lt_float_safe(op, expr: str, default=None):
    try:
        return op.lt_float(expr)
    except Exception:
        return default


def lt_str_safe(op, expr: str, default=""):
    try:
        return op.lt_str(expr)
    except Exception:
        return default


# ---------------------------------------------------------------------
# File classification
# ---------------------------------------------------------------------

def guess_graph_family(path: Path) -> str:
    text = str(path).lower()

    rules = [
        ("line_symbol", ["line", "symbol", "scatter"]),
        ("multi_panel", ["multi", "panel", "trellis", "stack"]),
        ("bar_column", ["bar", "column"]),
        ("contour_heatmap", ["contour", "heatmap", "image", "matrix"]),
        ("ternary", ["ternary"]),
        ("polar", ["polar"]),
        ("box_violin", ["box", "violin"]),
        ("3d", ["3d", "surface", "colormap"]),
        ("histogram", ["histogram", "density"]),
        ("fitting", ["fit", "fitting", "regression"]),
        ("xrd_like", ["xrd", "powder", "diffraction"]),
        ("unknown", []),
    ]

    for family, keys in rules:
        if any(k in text for k in keys):
            return family

    return "unknown"


def scan_files(source_dir: Path) -> List[Path]:
    files = []
    for suffix in SUPPORTED_SUFFIXES:
        files.extend(source_dir.rglob(f"*{suffix}"))
    return sorted(files)


# ---------------------------------------------------------------------
# Best-effort graph/page inspection
# ---------------------------------------------------------------------

def export_active_graph_preview(op, out_path: Path) -> bool:
    """
    Export active graph page using LabTalk.
    This works even when originpro graph object discovery is limited.
    """
    out = str(out_path).replace("\\", "/")
    # expGraph type:=png path:="..." filename:="..."
    # Simpler form often works:
    cmd = f'expGraph type:=png path:="{out_path.parent.as_posix()}" filename:="{out_path.name}" overwrite:=replace'
    try:
        op.lt_exec(cmd)
        return out_path.exists()
    except Exception as exc:
        log(f"Export active graph failed: {exc}")
        return False


def inspect_active_page(op) -> Dict[str, object]:
    """
    Read what we can from the active graph page/layer.

    Some expressions differ by Origin version and graph type, so this is
    intentionally best-effort.
    """
    info = {
        "active_page_name": lt_str_safe(op, "page.name$", ""),
        "active_page_long_name": lt_str_safe(op, "page.longname$", ""),
        "page_nlayers": lt_int_safe(op, "page.nlayers", None),
        "layer_nplots": lt_int_safe(op, "layer.nplots", None),
        "layer_name": lt_str_safe(op, "layer.name$", ""),
        "x_from": lt_float_safe(op, "layer.x.from", None),
        "x_to": lt_float_safe(op, "layer.x.to", None),
        "y_from": lt_float_safe(op, "layer.y.from", None),
        "y_to": lt_float_safe(op, "layer.y.to", None),
    }

    # Best-effort plot style snapshot for first 10 plots.
    plot_infos = []
    nplots = info.get("layer_nplots") or 0

    for i in range(1, min(int(nplots), 10) + 1):
        # Activate plot i if possible
        lt_safe(op, f"layer.plot={i}")
        plot_info = {
            "plot_index": i,
            "plot_name": lt_str_safe(op, "%C", ""),
            # These LabTalk set/get shortcuts are not fully stable across versions.
            # We keep them for possible hints.
            "color_hint": lt_int_safe(op, "get %C -c", None),
            "line_width_hint": lt_int_safe(op, "get %C -w", None),
            "symbol_size_hint": lt_int_safe(op, "get %C -z", None),
        }
        plot_infos.append(plot_info)

    info["plot_style_snapshot_json"] = json.dumps(plot_infos, ensure_ascii=False)

    return info


def activate_first_graph_page(op):
    """
    Try to activate the first graph page in the current project.

    LabTalk's doc -e P loops over pages, but capturing all pages from Python
    is messy. Here we try common commands to ensure a graph is active.
    """
    # This command asks Origin to loop graph pages and activate the first one.
    # It is intentionally simple; if it fails, the active page after open() is used.
    lt_safe(op, "doc -e P {win -a %H; break 1;}")


def open_file_or_template(op, path: Path):
    """
    Open OPJU/OPJ project files or create a graph from OTPU/OTP templates.
    """
    suffix = path.suffix.lower()

    if suffix in [".opju", ".opj"]:
        op.open(file=str(path), readonly=True)
        activate_first_graph_page(op)
        return "project"

    if suffix in [".otpu", ".otp"]:
        op.new()
        op.new_graph(template=str(path))
        return "template"

    raise ValueError(f"Unsupported suffix: {suffix}")


# ---------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------

def analyze_one(op, path: Path, index: int) -> Dict[str, object]:
    family = guess_graph_family(path)

    record = {
        "index": index,
        "file_name": path.name,
        "file_path": str(path),
        "suffix": path.suffix.lower(),
        "relative_folder": str(path.parent.relative_to(SOURCE_DIR)) if path.is_relative_to(SOURCE_DIR) else str(path.parent),
        "graph_family_guess": family,
        "open_ok": False,
        "export_ok": False,
        "preview_png": "",
        "error": "",
        "active_page_name": "",
        "active_page_long_name": "",
        "page_nlayers": None,
        "layer_nplots": None,
        "layer_name": "",
        "x_from": None,
        "x_to": None,
        "y_from": None,
        "y_to": None,
        "plot_style_snapshot_json": "[]",
    }

    log("=" * 100)
    log(f"[{index}] {path}")

    try:
        kind = open_file_or_template(op, path)
        record["open_ok"] = True
        record["opened_as"] = kind

        page_info = inspect_active_page(op)
        record.update(page_info)

        safe_stem = f"{index:04d}_" + path.stem
        safe_stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in safe_stem)
        preview_path = PREVIEW_DIR / f"{safe_stem}.png"

        ok = export_active_graph_preview(op, preview_path)
        record["export_ok"] = bool(ok)

        if ok:
            record["preview_png"] = str(preview_path)
            log(f"Preview: {preview_path}")
        else:
            log("Preview export failed.")

        log(f"Layers: {record['page_nlayers']} | Plots in active layer: {record['layer_nplots']}")

    except Exception:
        err = traceback.format_exc()
        record["error"] = err
        log("ERROR:")
        log(err)

    return record


def main():
    ensure_dirs()
    LOG_PATH.write_text("", encoding="utf-8")

    if not SOURCE_DIR.exists():
        raise FileNotFoundError(f"Source folder not found: {SOURCE_DIR}")

    files = scan_files(SOURCE_DIR)

    if not files:
        raise FileNotFoundError(f"No supported Origin files found in: {SOURCE_DIR}")

    log(f"Source folder: {SOURCE_DIR}")
    log(f"Found {len(files)} files.")

    op = import_originpro()
    setup_origin(op, SHOW_ORIGIN)

    records = []

    try:
        for i, path in enumerate(files, start=1):
            rec = analyze_one(op, path, i)
            records.append(rec)

        df = pd.DataFrame(records)

        csv_path = OUTPUT_DIR / "official_graphing_summary.csv"
        json_path = OUTPUT_DIR / "official_graphing_summary.json"

        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        json_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")

        # Small grouped summary
        summary = (
            df.groupby(["suffix", "graph_family_guess", "open_ok", "export_ok"])
            .size()
            .reset_index(name="count")
            .sort_values(["suffix", "graph_family_guess", "count"], ascending=[True, True, False])
        )
        grouped_path = OUTPUT_DIR / "official_graphing_grouped_summary.csv"
        summary.to_csv(grouped_path, index=False, encoding="utf-8-sig")

        log("=" * 100)
        log(f"Saved: {csv_path}")
        log(f"Saved: {json_path}")
        log(f"Saved: {grouped_path}")
        log(f"Preview folder: {PREVIEW_DIR}")

    finally:
        if CLOSE_ORIGIN_AFTER_FINISHED:
            if op and getattr(op, "oext", None):
                op.exit()
            log("Origin closed.")
        else:
            log("Origin remains open.")


if __name__ == "__main__":
    main()
