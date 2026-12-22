r"""
analyze_origin_official_folder.py

Analyze OriginPro official example/template files in a selected folder.

Default folder:
    C:\ProgramData\OriginLab\98\Origin\Central\Analysis

You can also pass another folder:
    python analyze_origin_official_folder.py "C:\ProgramData\OriginLab\98\Origin\Central\Graphing"

Install:
    python -m pip install originpro pandas

Run:
    python analyze_origin_official_folder.py
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Dict, List

import pandas as pd


DEFAULT_SOURCE_DIR = Path(r"C:\ProgramData\OriginLab\98\Origin\Central\Analysis")

OUTPUT_DIR = Path.cwd() / "official_origin_folder_analysis"
PREVIEW_DIR = OUTPUT_DIR / "previews"
LOG_DIR = OUTPUT_DIR / "logs"

SHOW_ORIGIN = True
CLOSE_ORIGIN_AFTER_FINISHED = False

SUPPORTED_SUFFIXES = [".opju", ".opj", ".otpu", ".otp"]


def get_source_dir() -> Path:
    if len(sys.argv) >= 2:
        return Path(sys.argv[1])
    return DEFAULT_SOURCE_DIR


def ensure_dirs():
    OUTPUT_DIR.mkdir(exist_ok=True)
    PREVIEW_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)


LOG_PATH = LOG_DIR / "official_origin_folder_analysis_log.txt"


def log(msg: str):
    print(msg)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def import_originpro():
    try:
        import originpro as op
        return op
    except ImportError as exc:
        raise ImportError(
            "originpro is not installed. Run:\n"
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


def lt_exec_safe(op, cmd: str):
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


def lt_str_safe(op, expr: str, default=""):
    try:
        return op.lt_str(expr)
    except Exception:
        return default


def guess_family(path: Path) -> str:
    text = str(path).lower()
    rules = [
        ("peak_fitting", ["peak", "gauss", "lorentz", "fitpeaks"]),
        ("curve_fitting", ["fit", "fitting", "regression", "nlfit"]),
        ("baseline", ["baseline"]),
        ("fft_signal", ["fft", "signal", "filter"]),
        ("statistics", ["statistics", "anova", "histogram", "box"]),
        ("xrd_like", ["xrd", "powder", "diffraction"]),
        ("line_symbol", ["line", "symbol", "scatter"]),
        ("multi_layer", ["multi", "panel", "stack"]),
        ("report", ["report"]),
        ("template", ["template"]),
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


def activate_first_graph_page(op):
    # Activate first graph page if possible.
    lt_exec_safe(op, "doc -e P {win -a %H; break 1;}")


def open_file_or_template(op, path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in [".opju", ".opj"]:
        op.open(file=str(path), readonly=True)
        activate_first_graph_page(op)
        return "project"
    if suffix in [".otpu", ".otp"]:
        op.new()
        op.new_graph(template=str(path))
        return "template"
    raise ValueError(f"Unsupported file type: {suffix}")


def inspect_active_page(op) -> Dict[str, object]:
    info = {
        "active_page_name": lt_str_safe(op, "page.name$", ""),
        "active_page_long_name": lt_str_safe(op, "page.longname$", ""),
        "page_nlayers": lt_int_safe(op, "page.nlayers", None),
        "layer_nplots": lt_int_safe(op, "layer.nplots", None),
        "layer_name": lt_str_safe(op, "layer.name$", ""),
    }

    plot_infos = []
    nplots = info.get("layer_nplots") or 0
    for i in range(1, min(int(nplots), 12) + 1):
        lt_exec_safe(op, f"layer.plot={i}")
        plot_infos.append({
            "plot_index": i,
            "active_plot_name": lt_str_safe(op, "%C", ""),
        })
    info["plot_snapshot_json"] = json.dumps(plot_infos, ensure_ascii=False)
    return info


def export_active_graph(op, out_path: Path) -> bool:
    cmd = (
        f'expGraph type:=png '
        f'path:="{out_path.parent.as_posix()}" '
        f'filename:="{out_path.name}" '
        f'overwrite:=replace'
    )
    try:
        op.lt_exec(cmd)
        return out_path.exists()
    except Exception as exc:
        log(f"Export failed: {exc}")
        return False


def analyze_one(op, source_dir: Path, path: Path, index: int) -> Dict[str, object]:
    rec = {
        "index": index,
        "file_name": path.name,
        "file_path": str(path),
        "relative_folder": str(path.parent.relative_to(source_dir)),
        "suffix": path.suffix.lower(),
        "family_guess": guess_family(path),
        "opened_as": "",
        "open_ok": False,
        "export_ok": False,
        "preview_png": "",
        "error": "",
        "active_page_name": "",
        "active_page_long_name": "",
        "page_nlayers": None,
        "layer_nplots": None,
        "layer_name": "",
        "plot_snapshot_json": "[]",
    }

    log("=" * 100)
    log(f"[{index}] {path}")

    try:
        op.new()
        rec["opened_as"] = open_file_or_template(op, path)
        rec["open_ok"] = True

        info = inspect_active_page(op)
        rec.update(info)

        safe = f"{index:04d}_{path.stem}"
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in safe)
        png = PREVIEW_DIR / f"{safe}.png"

        if rec["page_nlayers"] is not None:
            ok = export_active_graph(op, png)
            rec["export_ok"] = bool(ok)
            if ok:
                rec["preview_png"] = str(png)

        log(f"Opened as: {rec['opened_as']}")
        log(f"Family guess: {rec['family_guess']}")
        log(f"Layers: {rec['page_nlayers']} | Plots: {rec['layer_nplots']}")
        if rec["preview_png"]:
            log(f"Preview: {rec['preview_png']}")

    except Exception:
        rec["error"] = traceback.format_exc()
        log("ERROR:")
        log(rec["error"])

    return rec


def main():
    ensure_dirs()
    LOG_PATH.write_text("", encoding="utf-8")

    source_dir = get_source_dir()
    if not source_dir.exists():
        raise FileNotFoundError(f"Source folder not found: {source_dir}")

    files = scan_files(source_dir)
    if not files:
        raise FileNotFoundError(f"No supported Origin files found in: {source_dir}")

    log(f"Source folder: {source_dir}")
    log(f"Found {len(files)} supported files.")

    op = import_originpro()
    setup_origin(op, SHOW_ORIGIN)

    records = []
    try:
        for i, path in enumerate(files, start=1):
            records.append(analyze_one(op, source_dir, path, i))

        df = pd.DataFrame(records)
        csv_path = OUTPUT_DIR / "official_origin_summary.csv"
        json_path = OUTPUT_DIR / "official_origin_summary.json"
        grouped_path = OUTPUT_DIR / "official_origin_grouped_summary.csv"

        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        json_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")

        grouped = (
            df.groupby(["suffix", "family_guess", "open_ok", "export_ok"])
            .size()
            .reset_index(name="count")
            .sort_values(["suffix", "family_guess", "count"])
        )
        grouped.to_csv(grouped_path, index=False, encoding="utf-8-sig")

        log("=" * 100)
        log(f"Saved CSV: {csv_path}")
        log(f"Saved JSON: {json_path}")
        log(f"Saved grouped summary: {grouped_path}")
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
