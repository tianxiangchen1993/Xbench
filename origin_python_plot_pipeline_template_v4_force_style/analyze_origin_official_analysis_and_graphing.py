r"""
analyze_origin_official_analysis_and_graphing.py

Analyze all OriginPro official OPJU/OPJ/OTPU/OTP files from BOTH:

    C:\ProgramData\OriginLab\98\Origin\Central\Analysis
    C:\ProgramData\OriginLab\98\Origin\Central\Graphing

The script uses OriginPro through `originpro`. It does not parse binary files directly.

Outputs:
    official_origin_analysis_graphing/
        official_origin_all_summary.csv
        official_origin_all_summary.json
        official_origin_all_grouped_summary.csv
        official_origin_all_notes_index.csv
        previews/
        notes/
        logs/

Install:
    python -m pip install originpro pandas

Run:
    python analyze_origin_official_analysis_and_graphing.py

Optional:
    You can pass extra folders after the command:
    python analyze_origin_official_analysis_and_graphing.py "D:\Some\Origin\Folder"
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from pathlib import Path
from typing import Dict, List

import pandas as pd


DEFAULT_SOURCE_DIRS = [
    Path(r"C:\ProgramData\OriginLab\98\Origin\Central\Analysis"),
    Path(r"C:\ProgramData\OriginLab\98\Origin\Central\Graphing"),
]

OUTPUT_DIR = Path.cwd() / "official_origin_analysis_graphing"
PREVIEW_DIR = OUTPUT_DIR / "previews"
NOTES_DIR = OUTPUT_DIR / "notes"
LOG_DIR = OUTPUT_DIR / "logs"

SHOW_ORIGIN = True
CLOSE_ORIGIN_AFTER_FINISHED = False

SUPPORTED_SUFFIXES = [".opju", ".opj", ".otpu", ".otp"]


def get_source_dirs() -> List[Path]:
    if len(sys.argv) >= 2:
        return [Path(x) for x in sys.argv[1:]]
    return DEFAULT_SOURCE_DIRS


def ensure_dirs():
    OUTPUT_DIR.mkdir(exist_ok=True)
    PREVIEW_DIR.mkdir(exist_ok=True)
    NOTES_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)


LOG_PATH = LOG_DIR / "official_origin_analysis_graphing_log.txt"


def log(msg: str):
    print(msg)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def safe_name(s: str, max_len: int = 100) -> str:
    s = re.sub(r'[<>:"/\\|?*\n\r\t]+', "_", s)
    s = re.sub(r"\s+", "_", s).strip("_")
    return s[:max_len] or "unnamed"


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


def scan_one_source(source_dir: Path, source_label: str) -> List[Dict[str, object]]:
    items = []
    if not source_dir.exists():
        log(f"WARNING: source folder not found: {source_dir}")
        return items

    for suffix in SUPPORTED_SUFFIXES:
        for path in source_dir.rglob(f"*{suffix}"):
            items.append({
                "source_label": source_label,
                "source_root": str(source_dir),
                "path": path,
            })

    return items


def scan_all_sources(source_dirs: List[Path]) -> List[Dict[str, object]]:
    all_items = []
    for source_dir in source_dirs:
        label = source_dir.name
        all_items.extend(scan_one_source(source_dir, label))

    # Deduplicate by full path
    seen = set()
    deduped = []
    for item in sorted(all_items, key=lambda x: str(x["path"]).lower()):
        key = str(item["path"]).lower()
        if key not in seen:
            seen.add(key)
            deduped.append(item)

    return deduped


def guess_family(path: Path) -> str:
    text = str(path).lower()

    rules = [
        ("peak_fitting", ["peak", "gauss", "lorentz", "fitpeaks"]),
        ("curve_fitting", ["fit", "fitting", "regression", "nlfit"]),
        ("baseline", ["baseline"]),
        ("signal_processing", ["fft", "signal", "filter", "smooth"]),
        ("statistics", ["statistics", "anova", "histogram", "box", "violin"]),
        ("xrd_like", ["xrd", "powder", "diffraction"]),
        ("heatmap_contour", ["heat", "contour", "matrix", "colormap", "image"]),
        ("line_symbol", ["line", "symbol", "scatter"]),
        ("multi_layer", ["multi", "panel", "stack", "merge"]),
        ("bar_column", ["bar", "column"]),
        ("3d_surface", ["3d", "surface", "colormap"]),
        ("polar", ["polar"]),
        ("ternary", ["ternary"]),
        ("report_notes", ["report", "note"]),
        ("template", ["template"]),
    ]

    for family, keys in rules:
        if any(k in text for k in keys):
            return family

    return "unknown"


def activate_first_graph_page(op):
    # P = graph pages in LabTalk document loop.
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
        "x_from": lt_float_safe(op, "layer.x.from", None),
        "x_to": lt_float_safe(op, "layer.x.to", None),
        "y_from": lt_float_safe(op, "layer.y.from", None),
        "y_to": lt_float_safe(op, "layer.y.to", None),
    }

    plot_infos = []
    nplots = info.get("layer_nplots") or 0

    for i in range(1, min(int(nplots), 20) + 1):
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
        log(f"Export graph failed: {exc}")
        return False


def export_notes_windows(op, file_index: int, source_label: str, source_file: Path) -> List[str]:
    """
    Best-effort export of Notes windows.

    Uses LabTalk:
        doc -e N { save -n %H "file.txt"; }
    """
    before = set(NOTES_DIR.glob("*.txt"))

    folder = NOTES_DIR.as_posix()
    stem = safe_name(source_file.stem)
    label = safe_name(source_label)

    # Try to save every Notes window in the project.
    cmd = (
        f'string _py_notes_folder$="{folder}"; '
        f'string _py_source_stem$="{file_index:04d}_{label}_{stem}"; '
        'doc -e N {'
        '  string _py_note_name$="%H"; '
        '  string _py_note_file$=_py_notes_folder$ + "/" + _py_source_stem$ + "_" + _py_note_name$ + ".txt"; '
        '  save -n %H "%(_py_note_file$)"; '
        '}'
    )

    lt_exec_safe(op, cmd)

    after = set(NOTES_DIR.glob("*.txt"))
    made = sorted(after - before)

    # Fallback: save the first active Notes window only.
    if not made:
        fallback = NOTES_DIR / f"{file_index:04d}_{label}_{stem}_NotesFallback.txt"
        cmd2 = (
            'doc -e N {'
            '  win -a %H; '
            f'  save -n %H "{fallback.as_posix()}"; '
            '  break 1;'
            '}'
        )
        lt_exec_safe(op, cmd2)
        if fallback.exists():
            made = [fallback]

    return [str(p) for p in made]


def analyze_one(op, item: Dict[str, object], index: int) -> Dict[str, object]:
    path = Path(item["path"])
    source_root = Path(item["source_root"])
    source_label = str(item["source_label"])

    try:
        relative_folder = str(path.parent.relative_to(source_root))
    except Exception:
        relative_folder = str(path.parent)

    rec = {
        "index": index,
        "source_label": source_label,
        "source_root": str(source_root),
        "file_name": path.name,
        "file_path": str(path),
        "relative_folder": relative_folder,
        "suffix": path.suffix.lower(),
        "family_guess": guess_family(path),
        "opened_as": "",
        "open_ok": False,
        "export_ok": False,
        "notes_export_count": 0,
        "notes_files_json": "[]",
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
        "plot_snapshot_json": "[]",
    }

    log("=" * 110)
    log(f"[{index}] [{source_label}] {path}")

    try:
        op.new()
        rec["opened_as"] = open_file_or_template(op, path)
        rec["open_ok"] = True

        notes_files = export_notes_windows(op, index, source_label, path)
        rec["notes_export_count"] = len(notes_files)
        rec["notes_files_json"] = json.dumps(notes_files, ensure_ascii=False)

        info = inspect_active_page(op)
        rec.update(info)

        safe = f"{index:04d}_{safe_name(source_label)}_{safe_name(path.stem)}"
        png = PREVIEW_DIR / f"{safe}.png"

        if rec["page_nlayers"] is not None:
            ok = export_active_graph(op, png)
            rec["export_ok"] = bool(ok)
            if ok:
                rec["preview_png"] = str(png)

        log(f"Opened as: {rec['opened_as']}")
        log(f"Family guess: {rec['family_guess']}")
        log(f"Layers: {rec['page_nlayers']} | Plots: {rec['layer_nplots']}")
        log(f"Notes exported: {rec['notes_export_count']}")
        if rec["preview_png"]:
            log(f"Preview: {rec['preview_png']}")
        if notes_files:
            for nf in notes_files:
                log(f"Note: {nf}")

    except Exception:
        rec["error"] = traceback.format_exc()
        log("ERROR:")
        log(rec["error"])

    return rec


def build_notes_index(records: List[Dict[str, object]]) -> pd.DataFrame:
    rows = []

    for r in records:
        try:
            note_files = json.loads(r.get("notes_files_json", "[]"))
        except Exception:
            note_files = []

        for nf in note_files:
            p = Path(nf)
            text_preview = ""
            text_full_len = 0

            if p.exists():
                try:
                    txt = p.read_text(encoding="utf-8", errors="ignore")
                    text_full_len = len(txt)
                    text_preview = " ".join(txt.split())[:800]
                except Exception:
                    pass

            rows.append({
                "source_index": r["index"],
                "source_label": r["source_label"],
                "source_file": r["file_name"],
                "file_path": r["file_path"],
                "family_guess": r["family_guess"],
                "note_file": nf,
                "note_length": text_full_len,
                "note_preview": text_preview,
            })

    return pd.DataFrame(rows)


def main():
    ensure_dirs()
    LOG_PATH.write_text("", encoding="utf-8")

    source_dirs = get_source_dirs()
    log("Source folders:")
    for d in source_dirs:
        log(f"  - {d}")

    items = scan_all_sources(source_dirs)

    if not items:
        raise FileNotFoundError("No supported Origin files found in the selected source folders.")

    log(f"Found {len(items)} supported files total.")

    op = import_originpro()
    setup_origin(op, SHOW_ORIGIN)

    records = []

    try:
        for i, item in enumerate(items, start=1):
            records.append(analyze_one(op, item, i))

        df = pd.DataFrame(records)

        csv_path = OUTPUT_DIR / "official_origin_all_summary.csv"
        json_path = OUTPUT_DIR / "official_origin_all_summary.json"
        grouped_path = OUTPUT_DIR / "official_origin_all_grouped_summary.csv"
        notes_index_path = OUTPUT_DIR / "official_origin_all_notes_index.csv"

        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        json_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")

        grouped = (
            df.groupby(["source_label", "suffix", "family_guess", "open_ok", "export_ok"], dropna=False)
            .size()
            .reset_index(name="count")
            .sort_values(["source_label", "suffix", "family_guess", "count"])
        )
        grouped.to_csv(grouped_path, index=False, encoding="utf-8-sig")

        notes_df = build_notes_index(records)
        notes_df.to_csv(notes_index_path, index=False, encoding="utf-8-sig")

        log("=" * 110)
        log(f"Saved summary CSV: {csv_path}")
        log(f"Saved summary JSON: {json_path}")
        log(f"Saved grouped summary: {grouped_path}")
        log(f"Saved notes index: {notes_index_path}")
        log(f"Preview folder: {PREVIEW_DIR}")
        log(f"Notes folder: {NOTES_DIR}")

    finally:
        if CLOSE_ORIGIN_AFTER_FINISHED:
            if op and getattr(op, "oext", None):
                op.exit()
            log("Origin closed.")
        else:
            log("Origin remains open.")


if __name__ == "__main__":
    main()
