r"""
analyze_origin_official_folder_with_notes.py

Analyze OriginPro official OPJU/OPJ/OTPU/OTP files and export:
    1. graph preview PNGs
    2. project structure summary CSV/JSON
    3. Notes window text files when present

Default source folder:
    C:\ProgramData\OriginLab\98\Origin\Central\Analysis

You can pass another folder:
    python analyze_origin_official_folder_with_notes.py "C:\ProgramData\OriginLab\98\Origin\Central\Graphing"

Install:
    python -m pip install originpro pandas

Run:
    python analyze_origin_official_folder_with_notes.py
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from pathlib import Path
from typing import Dict, List

import pandas as pd


DEFAULT_SOURCE_DIR = Path(r"C:\ProgramData\OriginLab\98\Origin\Central\Analysis")

OUTPUT_DIR = Path.cwd() / "official_origin_folder_analysis_with_notes"
PREVIEW_DIR = OUTPUT_DIR / "previews"
NOTES_DIR = OUTPUT_DIR / "notes"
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
    NOTES_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)


LOG_PATH = LOG_DIR / "official_origin_folder_analysis_with_notes_log.txt"


def log(msg: str):
    print(msg)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def safe_name(s: str, max_len: int = 90) -> str:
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


def lt_str_safe(op, expr: str, default=""):
    try:
        return op.lt_str(expr)
    except Exception:
        return default


def scan_files(source_dir: Path) -> List[Path]:
    files = []
    for suffix in SUPPORTED_SUFFIXES:
        files.extend(source_dir.rglob(f"*{suffix}"))
    return sorted(files)


def guess_family(path: Path) -> str:
    text = str(path).lower()
    rules = [
        ("peak_fitting", ["peak", "gauss", "lorentz", "fitpeaks"]),
        ("curve_fitting", ["fit", "fitting", "regression", "nlfit"]),
        ("baseline", ["baseline"]),
        ("signal_processing", ["fft", "signal", "filter", "smooth"]),
        ("statistics", ["statistics", "anova", "histogram", "box"]),
        ("xrd_like", ["xrd", "powder", "diffraction"]),
        ("heatmap_contour", ["heat", "contour", "matrix", "colormap"]),
        ("report_notes", ["report", "note"]),
        ("template", ["template"]),
    ]
    for family, keys in rules:
        if any(k in text for k in keys):
            return family
    return "unknown"


def activate_first_graph_page(op):
    # P means graph page in LabTalk document loop.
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
        log(f"Export graph failed: {exc}")
        return False


def export_notes_windows(op, file_index: int, source_file: Path) -> List[str]:
    """
    Best-effort export of Notes windows.

    Origin's LabTalk can loop through Notes windows with doc -e N,
    and the save -n command can save a named Notes window to text.

    The output filename uses:
        <index>_<source_file_stem>_<OriginNoteWindowName>.txt

    If no Notes windows exist, no files will be created.
    """
    before = set(NOTES_DIR.glob("*.txt"))

    folder = NOTES_DIR.as_posix()
    stem = safe_name(source_file.stem)

    # LabTalk:
    #   doc -e N loops through Notes windows.
    #   %H is the active window short name in the loop.
    #   save -n <note_window_name> <file_path> saves a Notes window.
    #
    # We use forward slashes to avoid Windows escape problems.
    # The %(...) substitution should evaluate the LabTalk string variables.
    cmd = (
        f'string _py_notes_folder$="{folder}"; '
        f'string _py_source_stem$="{file_index:04d}_{stem}"; '
        'doc -e N {'
        '  string _py_note_name$="%H"; '
        '  string _py_note_file$="%( _py_notes_folder$ )/%( _py_source_stem$ )_%( _py_note_name$ ).txt"; '
        '  save -n %H "%( _py_note_file$ )"; '
        '}'
    )

    # Some Origin versions dislike spaces inside %( var$ ).
    # If first command fails silently, try a simpler version without intermediate variable.
    lt_exec_safe(op, cmd)

    after = set(NOTES_DIR.glob("*.txt"))
    made = sorted(after - before)

    # Fallback: some versions do not like the above string substitution.
    # Try a simpler static export name for the active Notes window, if any.
    if not made:
        fallback = NOTES_DIR / f"{file_index:04d}_{stem}_NotesFallback.txt"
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
        "notes_export_count": 0,
        "notes_files_json": "[]",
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

        notes_files = export_notes_windows(op, index, path)
        rec["notes_export_count"] = len(notes_files)
        rec["notes_files_json"] = json.dumps(notes_files, ensure_ascii=False)

        info = inspect_active_page(op)
        rec.update(info)

        safe = f"{index:04d}_{safe_name(path.stem)}"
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
            if p.exists():
                try:
                    txt = p.read_text(encoding="utf-8", errors="ignore")
                    text_preview = " ".join(txt.split())[:500]
                except Exception:
                    pass

            rows.append({
                "source_index": r["index"],
                "source_file": r["file_name"],
                "family_guess": r["family_guess"],
                "note_file": nf,
                "note_preview": text_preview,
            })
    return pd.DataFrame(rows)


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
        csv_path = OUTPUT_DIR / "official_origin_summary_with_notes.csv"
        json_path = OUTPUT_DIR / "official_origin_summary_with_notes.json"
        notes_index_path = OUTPUT_DIR / "official_origin_notes_index.csv"

        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        json_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")

        notes_df = build_notes_index(records)
        notes_df.to_csv(notes_index_path, index=False, encoding="utf-8-sig")

        grouped = (
            df.groupby(["suffix", "family_guess", "open_ok", "export_ok"])
            .size()
            .reset_index(name="count")
            .sort_values(["suffix", "family_guess", "count"])
        )
        grouped_path = OUTPUT_DIR / "official_origin_grouped_summary_with_notes.csv"
        grouped.to_csv(grouped_path, index=False, encoding="utf-8-sig")

        log("=" * 100)
        log(f"Saved summary CSV: {csv_path}")
        log(f"Saved summary JSON: {json_path}")
        log(f"Saved notes index: {notes_index_path}")
        log(f"Saved grouped summary: {grouped_path}")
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
