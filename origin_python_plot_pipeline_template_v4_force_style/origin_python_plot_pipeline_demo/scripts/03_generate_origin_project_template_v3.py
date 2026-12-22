"""
03_generate_origin_project_template_v3.py

Use your real Origin .otpu templates to make cleaner editable .opju figures.

Key idea:
    Python only prepares the worksheet and chooses the correct Origin template.
    Origin template controls font, axes, legend, line style, size, etc.

Run:
    python scripts/03_generate_origin_project_template_v3.py

Before running:
    1. Run 01_clean_data.py again after fixing classification.
    2. Make sure config_origin.json has the correct template paths.

Important:
    Do not use G(r)-fitting.otpu for XRD data.
    PDF fitting  -> G(r)-fitting.otpu
    XRD fitting  -> SXRD-fitting.otpu or XRD.otpu
"""

from pathlib import Path
import json
import sys
import traceback
import pandas as pd


BASE = Path(__file__).resolve().parents[1]
META_DIR = BASE / "metadata"
OUT_DIR = BASE / "origin_projects"
LOG_DIR = BASE / "logs"
CONFIG_PATH = BASE / "config_origin.json"

OUT_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

LOG_PATH = LOG_DIR / "origin_template_v3_log.txt"


def log(msg):
    print(msg)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def load_config():
    default = {
        "show_origin": True,
        "close_origin_after_finished": False,
        "difference_offset_ratio": 0.22,
        "use_origin_template": True,
        "origin_template_paths": {}
    }
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        default.update(cfg)
    return default


def import_originpro():
    try:
        import originpro as op
        return op
    except ImportError as exc:
        raise ImportError("Please install originpro first: python -m pip install originpro") from exc


def setup_origin(op, show=True):
    def origin_shutdown_exception_hook(exctype, value, tb):
        try:
            if op and op.oext:
                op.exit()
        finally:
            sys.__excepthook__(exctype, value, tb)

    if op and op.oext:
        sys.excepthook = origin_shutdown_exception_hook
        op.set_show(show)


def prepare_dataframe(df, data_type, diff_ratio):
    """
    Arrange columns for Origin:
        A = X
        B = Data / Experiment
        C = Fit / Calculated
        D = shifted Difference
        E = original Difference
    """
    if data_type == "pdf_fit":
        x = df["x"]
        y_data = df["data"]
        y_fit = df["fit"]
        y_diff = df["diff"]

        ymin = min(y_data.min(), y_fit.min())
        ymax = max(y_data.max(), y_fit.max())
        offset = ymin - diff_ratio * (ymax - ymin)

        out = pd.DataFrame({
            "r": x,
            "Data": y_data,
            "Fit": y_fit,
            "Diff.": y_diff + offset,
            "Diff_original": y_diff,
        })

        return out, {
            "template_key": "pdf_fit",
            "graph_name": "Gr-fitting",
            "x_label": "r (Å)",
            "y_label": "G(r)",
            "legend": ["Data", "Fit", "Diff."]
        }

    if data_type == "xrd_refinement":
        x = df["2theta"]
        y_data = df["Experiment"]
        y_fit = df["Calculated"]
        y_diff = df["Difference"]

        ymin = min(y_data.min(), y_fit.min())
        ymax = max(y_data.max(), y_fit.max())
        offset = ymin - diff_ratio * (ymax - ymin)

        out = pd.DataFrame({
            "2theta": x,
            "Experiment": y_data,
            "Calculated": y_fit,
            "Difference": y_diff + offset,
            "Difference_original": y_diff,
        })

        return out, {
            "template_key": "xrd_refinement",
            "graph_name": "XRD-fitting",
            "x_label": "2θ (degree)",
            "y_label": "Intensity (a.u.)",
            "legend": ["Experiment", "Calculated", "Difference"]
        }

    raise ValueError(f"Unsupported data_type: {data_type}")


def create_graph_from_template(op, cfg, plot_info):
    template_key = plot_info["template_key"]
    template_paths = cfg.get("origin_template_paths", {})
    template_path = template_paths.get(template_key, "")

    if cfg.get("use_origin_template", True) and template_path:
        p = Path(template_path)
        if p.exists():
            log(f"Using Origin template: {p}")
            return op.new_graph(template=str(p))
        else:
            log(f"Template path not found: {p}")
            log("Fallback to built-in line template.")

    return op.new_graph(template="line")


def set_wks_info(wks, plot_info):
    try:
        wks.cols_axis("XYYYY")
    except Exception:
        pass

    # Label setting is non-critical because from_df already writes headers.
    try:
        if plot_info["template_key"] == "pdf_fit":
            wks.set_label(0, "r", "L")
            wks.set_label(0, "Å", "U")
            wks.set_label(1, "Data", "L")
            wks.set_label(2, "Fit", "L")
            wks.set_label(3, "Diff.", "L")
        elif plot_info["template_key"] == "xrd_refinement":
            wks.set_label(0, "2θ", "L")
            wks.set_label(0, "degree", "U")
            wks.set_label(1, "Experiment", "L")
            wks.set_label(2, "Calculated", "L")
            wks.set_label(3, "Difference", "L")
    except Exception:
        log("Worksheet labels were not fully set, but data import is OK.")


def plot_columns(graph, wks):
    layer = graph[0]

    # Some templates contain placeholder plots; this normally does not matter.
    # We add three real curves using short column names.
    layer.add_plot(wks, coly="B", colx="A", type=200)
    layer.add_plot(wks, coly="C", colx="A", type=200)
    layer.add_plot(wks, coly="D", colx="A", type=200)
    layer.rescale()

    return layer


def apply_light_labels(op, graph, plot_info):
    """
    Template should control visual style. This only fixes text labels.
    """
    graph.activate()

    try:
        graph.name = plot_info["graph_name"]
    except Exception:
        pass

    try:
        op.lt_exec(f'xlabel "{plot_info["x_label"]}"')
        op.lt_exec(f'ylabel "{plot_info["y_label"]}"')
    except Exception:
        log("Axis title setting failed. You can adjust in template.")

    try:
        op.lt_exec("legend -r")
    except Exception:
        pass


def generate_project(op, cfg, meta_path):
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    sample = meta["sample"]
    data_type = meta["data_type"]
    clean_file = BASE / meta["clean_file"]

    log("=" * 70)
    log(f"Sample: {sample}")
    log(f"Data type: {data_type}")
    log(f"Clean file: {clean_file}")

    df = pd.read_csv(clean_file)
    plot_df, plot_info = prepare_dataframe(
        df,
        data_type=data_type,
        diff_ratio=float(cfg.get("difference_offset_ratio", 0.22))
    )

    op.new()

    wb = op.new_book(type="w", lname=sample)
    wks = wb[0]
    wks.name = "Clean_Data"
    wks.from_df(plot_df)
    set_wks_info(wks, plot_info)

    graph = create_graph_from_template(op, cfg, plot_info)
    plot_columns(graph, wks)
    apply_light_labels(op, graph, plot_info)

    opju = OUT_DIR / f"{sample}_template_v3.opju"
    png = OUT_DIR / f"{sample}_template_v3.png"
    pdf = OUT_DIR / f"{sample}_template_v3.pdf"

    op.save(str(opju))
    log(f"Saved: {opju}")

    try:
        graph.save_fig(str(png), width=1600)
        graph.save_fig(str(pdf))
        log(f"Exported: {png}")
        log(f"Exported: {pdf}")
    except Exception:
        log("Export failed, but .opju should be saved.")
        log(traceback.format_exc())


def main():
    LOG_PATH.write_text("", encoding="utf-8")
    cfg = load_config()

    op = import_originpro()
    setup_origin(op, bool(cfg.get("show_origin", True)))

    try:
        metas = sorted(META_DIR.glob("*_metadata.json"))
        if not metas:
            raise FileNotFoundError("No metadata found. Run 01_clean_data.py first.")

        for meta_path in metas:
            generate_project(op, cfg, meta_path)

    finally:
        if bool(cfg.get("close_origin_after_finished", False)):
            if op and op.oext:
                op.exit()
            log("Origin closed.")
        else:
            log("Origin remains open.")


if __name__ == "__main__":
    main()
