"""
03_generate_origin_project.py

Purpose:
    Use External Python + originpro package to send clean data to OriginPro,
    create graph, save .opju, and export publication figures.

Important:
    Run this script on Windows with OriginPro 2021+ installed.

Install:
    pip install originpro pandas

Run:
    python scripts/03_generate_origin_project.py

Key fixes in this version:
    1. Do NOT manually launch Origin64.exe with subprocess.
       The originpro package should launch/connect to Origin through COM.
    2. Use Origin short column names A/B/C/D for plotting.
       pandas column names imported by from_df are usually Long Names, not short names.
    3. Save once per sample and print explicit path checks.
    4. Write a log file to logs/origin_generation_log.txt.
"""

from pathlib import Path
import json
import sys
import traceback
import pandas as pd


BASE = Path(__file__).resolve().parents[1]
META_DIR = BASE / "metadata"
TEMPLATE_DIR = BASE / "origin_templates"
ORIGIN_PROJECT_DIR = BASE / "origin_projects"
LOG_DIR = BASE / "logs"
CONFIG_PATH = BASE / "config_origin.json"

ORIGIN_PROJECT_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)
LOG_PATH = LOG_DIR / "origin_generation_log.txt"


def log(message: str):
    print(message)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(message + "\n")


def load_config():
    default = {
        "origin_exe_path": r"C:/Program Files/OriginLab/Origin2021/Origin64.exe",
        "show_origin": True,
        "close_origin_after_finished": True,
        "use_origin_template": False
    }

    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            default.update(cfg)
        except Exception:
            log("Warning: config_origin.json exists but could not be parsed. Using defaults.")

    return default


def check_origin_exe_path(origin_exe_path: str):
    """
    This only checks that your Origin installation path exists.
    We do not manually launch it here, because originpro should launch Origin via COM.
    """
    exe = Path(origin_exe_path)
    if exe.exists():
        log(f"Origin executable found: {exe}")
    else:
        log(f"Warning: Origin executable not found at configured path: {exe}")
        log("originpro may still work if Origin COM is correctly registered.")


def import_originpro():
    try:
        import originpro as op
        return op
    except ImportError as exc:
        raise ImportError(
            "originpro is not installed in this Python environment.\n"
            "Please run:\n"
            "    pip install originpro\n"
        ) from exc


def setup_external_origin(op, show_origin: bool):
    """
    Official external Python pattern:
    - install exception hook for cleanup
    - set Origin visible during development
    """
    def origin_shutdown_exception_hook(exctype, value, tb):
        try:
            if op and op.oext:
                op.exit()
        finally:
            sys.__excepthook__(exctype, value, tb)

    if op and op.oext:
        sys.excepthook = origin_shutdown_exception_hook
        op.set_show(show_origin)
        log(f"Origin external mode detected. show_origin={show_origin}")
    else:
        log("Running in embedded Origin Python mode or op.oext is not available.")


def push_dataframe_to_origin(op, df: pd.DataFrame, sample_name: str, data_type: str):
    """
    Create workbook and push DataFrame.
    Then set Origin column designations using short column positions.
    """
    wb = op.new_book(type="w", lname=sample_name)
    wks = wb[0]
    wks.name = "Clean_Data"
    wks.from_df(df)

    # Origin short names should be A, B, C, D after from_df.
    if data_type in ("pdf_fit", "xrd_refinement"):
        # A = X, B/C/D = Y
        try:
            wks.cols_axis("XYYY")
        except Exception:
            log("Warning: wks.cols_axis('XYYY') failed. Continuing.")

    return wks


def create_graph(op, meta: dict, use_origin_template: bool):
    template_path = TEMPLATE_DIR / meta["origin_template"]

    if use_origin_template and template_path.exists():
        log(f"Using Origin template: {template_path}")
        return op.new_graph(template=str(template_path))

    if use_origin_template and not template_path.exists():
        log(f"Template requested but not found: {template_path}")
        log("Fallback: using built-in line graph template.")

    return op.new_graph(template="line")


def add_plots_to_graph(graph, wks, data_type: str):
    """
    Use Origin short column names, not pandas Long Names.

    For both demo data types:
        A = x
        B = experimental data
        C = calculated/fit
        D = difference
    """
    gl = graph[0]

    if data_type in ("pdf_fit", "xrd_refinement"):
        p1 = gl.add_plot(wks, coly="B", colx="A", type=200)  # line
        p2 = gl.add_plot(wks, coly="C", colx="A", type=200)
        p3 = gl.add_plot(wks, coly="D", colx="A", type=200)
        gl.rescale()
        return [p1, p2, p3]

    raise ValueError(f"Unsupported data type: {data_type}")


def generate_projects():
    # Start fresh log
    LOG_PATH.write_text("", encoding="utf-8")

    cfg = load_config()
    check_origin_exe_path(cfg["origin_exe_path"])

    op = import_originpro()
    setup_external_origin(op, bool(cfg["show_origin"]))

    close_origin = bool(cfg.get("close_origin_after_finished", True))
    use_origin_template = bool(cfg.get("use_origin_template", False))

    generated = []

    try:
        meta_files = sorted(META_DIR.glob("*_metadata.json"))
        if not meta_files:
            raise FileNotFoundError(
                f"No metadata files found in {META_DIR}. "
                "Please run scripts/01_clean_data.py first."
            )

        for meta_path in meta_files:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            sample_name = meta["sample"]
            data_type = meta["data_type"]
            clean_path = BASE / meta["clean_file"]

            log("=" * 70)
            log(f"Processing sample: {sample_name}")
            log(f"Data type: {data_type}")
            log(f"Clean CSV: {clean_path}")

            if not clean_path.exists():
                raise FileNotFoundError(f"Clean CSV not found: {clean_path}")

            df = pd.read_csv(clean_path)
            log(f"Data shape: {df.shape}")
            log(f"Columns: {list(df.columns)}")

            op.new()
            wks = push_dataframe_to_origin(op, df, sample_name, data_type)

            graph = create_graph(op, meta, use_origin_template)
            graph.name = f"{sample_name}_Graph"

            add_plots_to_graph(graph, wks, data_type)

            opju_path = ORIGIN_PROJECT_DIR / f"{sample_name}.opju"
            png_path = ORIGIN_PROJECT_DIR / f"{sample_name}.png"
            pdf_path = ORIGIN_PROJECT_DIR / f"{sample_name}.pdf"

            log(f"Saving Origin project to: {opju_path}")
            op.save(str(opju_path))

            # Export figures. If export fails, keep project save attempt separate.
            try:
                graph.save_fig(str(png_path), width=1200)
                graph.save_fig(str(pdf_path))
                log(f"Exported PNG: {png_path}")
                log(f"Exported PDF: {pdf_path}")
            except Exception:
                log("Warning: figure export failed, but .opju may still have been saved.")
                log(traceback.format_exc())

            if opju_path.exists():
                log(f"SUCCESS: .opju exists: {opju_path}")
                generated.append(str(opju_path))
            else:
                log("WARNING: op.save() finished but .opju file was not found on disk.")
                log("Check whether Origin asked for license/activation/permission in the GUI.")

        return generated

    finally:
        if close_origin:
            if op and op.oext:
                op.exit()
            log("OriginPro closed because close_origin_after_finished=true.")
        else:
            log("OriginPro remains open because close_origin_after_finished=false.")


if __name__ == "__main__":
    try:
        generated = generate_projects()
        print("\nGenerated Origin projects:")
        for item in generated:
            print("  ", item)
        if not generated:
            print("\nNo Origin project was generated. See logs/origin_generation_log.txt")
    except Exception:
        err = traceback.format_exc()
        log("\nERROR:")
        log(err)
        raise
