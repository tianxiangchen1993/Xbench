"""
03_generate_origin_project_template_v4.py

Purpose:
    Use Origin templates but then force key plot styles with LabTalk.

Why v4:
    Creating a graph from .otpu and then adding curves does not always
    inherit the template plot style reliably. Therefore v4:
        1. chooses the correct template,
        2. adds the correct data columns,
        3. applies explicit plot styles after plotting.

Run:
    python scripts/03_generate_origin_project_template_v4.py

Recommended mapping:
    PDF fitting  -> G(r)-fitting.otpu
    XRD fitting  -> SXRD-refinement.otpu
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
LOG_PATH = LOG_DIR / "origin_template_v4_log.txt"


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
        raise ImportError("Install originpro first: python -m pip install originpro") from exc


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

        info = {
            "template_key": "pdf_fit",
            "graph_name": "Gr-fitting",
            "x_label": "r (Å)",
            "y_label": "G(r)",
            "legend": ["Data", "Fit", "Diff."],
            "kind": "pdf"
        }
        return out, info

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

        info = {
            "template_key": "xrd_refinement",
            "graph_name": "XRD-fitting",
            "x_label": "2theta (deg)",
            "y_label": "Intensity (a.u.)",
            "legend": ["Experiment", "Calculated", "Difference"],
            "kind": "xrd"
        }
        return out, info

    raise ValueError(f"Unsupported data_type: {data_type}")


def get_template_path(cfg, plot_info):
    template_paths = cfg.get("origin_template_paths", {})
    key = plot_info["template_key"]
    template_path = template_paths.get(key, "")
    if not template_path:
        return None
    p = Path(template_path)
    if p.exists():
        return p
    log(f"Template path not found: {p}")
    return None


def create_graph(op, cfg, plot_info):
    p = get_template_path(cfg, plot_info)
    if cfg.get("use_origin_template", True) and p:
        log(f"Using Origin template: {p}")
        return op.new_graph(template=str(p))
    log("Fallback: built-in line template")
    return op.new_graph(template="line")


def set_wks_info(wks, plot_info):
    try:
        wks.cols_axis("XYYYY")
    except Exception:
        pass

    try:
        if plot_info["kind"] == "xrd":
            wks.set_label(0, "2theta", "L")
            wks.set_label(0, "deg", "U")
            wks.set_label(1, "Experiment", "L")
            wks.set_label(2, "Calculated", "L")
            wks.set_label(3, "Difference", "L")
            wks.set_label(4, "Difference_original", "L")
        elif plot_info["kind"] == "pdf":
            wks.set_label(0, "r", "L")
            wks.set_label(0, "Å", "U")
            wks.set_label(1, "Data", "L")
            wks.set_label(2, "Fit", "L")
            wks.set_label(3, "Diff.", "L")
            wks.set_label(4, "Diff_original", "L")
    except Exception:
        log("Warning: worksheet label setting failed.")


def add_plots(graph, wks):
    layer = graph[0]
    layer.add_plot(wks, coly="B", colx="A", type=200)
    layer.add_plot(wks, coly="C", colx="A", type=200)
    layer.add_plot(wks, coly="D", colx="A", type=200)
    layer.rescale()
    return layer


def lt_safe(op, cmd):
    try:
        op.lt_exec(cmd)
    except Exception:
        log(f"LabTalk failed: {cmd}")


def force_xrd_style(op, plot_info):
    """
    Force a clean XRD refinement style after plotting.

    Notes:
    - LabTalk syntax is deliberately simple and mostly style-level.
    - The final details can still be changed in Origin manually.
    """
    # axis titles
    lt_safe(op, f'xlabel "{plot_info["x_label"]}"')
    lt_safe(op, f'ylabel "{plot_info["y_label"]}"')

    # Rebuild legend and set compact font/position.
    # Legend position uses page percentage coordinates.
    lt_safe(op, "legend -r")
    lt_safe(op, "legend.x=72")
    lt_safe(op, "legend.y=88")
    lt_safe(op, "legend.fsize=20")
    lt_safe(op, "legend.background=0")

    # Set page/layer style more compact.
    lt_safe(op, "layer.x.from=0")
    lt_safe(op, "layer.x.to=90")

    # Curve styles:
    # plot 1 Experiment: symbol + no connecting line, pale red symbol.
    # plot 2 Calculated: blue solid line.
    # plot 3 Difference: gray solid line.
    #
    # These properties can vary by Origin version/template.
    # If one command fails, the rest continue.
    lt_safe(op, "set %C -c 2")       # active plot color fallback
    lt_safe(op, "layer -a")

    # Select each plot by index and style it.
    # %C follows active plot after layer.plot command.
    lt_safe(op, "layer.plot=1")
    lt_safe(op, "set %C -l 0")       # no line
    lt_safe(op, "set %C -k 3")       # symbol on
    lt_safe(op, "set %C -z 7")       # symbol size
    lt_safe(op, "set %C -c 2")       # red-ish color

    lt_safe(op, "layer.plot=2")
    lt_safe(op, "set %C -l 1")       # solid line
    lt_safe(op, "set %C -w 2")       # line width
    lt_safe(op, "set %C -k 0")       # no symbol
    lt_safe(op, "set %C -c 4")       # blue-ish color

    lt_safe(op, "layer.plot=3")
    lt_safe(op, "set %C -l 1")
    lt_safe(op, "set %C -w 1")
    lt_safe(op, "set %C -k 0")
    lt_safe(op, "set %C -c 15")      # gray-ish

    # Legend text, separate from plot style.
    lt_safe(op, 'legend.text$="\\l(1) Experiment\n\\l(2) Calculated\n\\l(3) Difference"')


def force_pdf_style(op, plot_info):
    lt_safe(op, f'xlabel "{plot_info["x_label"]}"')
    lt_safe(op, f'ylabel "{plot_info["y_label"]}"')
    lt_safe(op, "legend -r")
    lt_safe(op, "legend.x=72")
    lt_safe(op, "legend.y=88")
    lt_safe(op, "legend.fsize=18")
    lt_safe(op, "legend.background=0")

    lt_safe(op, "layer.plot=1")
    lt_safe(op, "set %C -l 1")
    lt_safe(op, "set %C -w 1")
    lt_safe(op, "set %C -k 0")
    lt_safe(op, "set %C -c 1")

    lt_safe(op, "layer.plot=2")
    lt_safe(op, "set %C -l 1")
    lt_safe(op, "set %C -w 2")
    lt_safe(op, "set %C -k 0")
    lt_safe(op, "set %C -c 4")

    lt_safe(op, "layer.plot=3")
    lt_safe(op, "set %C -l 1")
    lt_safe(op, "set %C -w 1")
    lt_safe(op, "set %C -k 0")
    lt_safe(op, "set %C -c 15")

    lt_safe(op, 'legend.text$="\\l(1) Data\n\\l(2) Fit\n\\l(3) Diff."')


def apply_style(op, graph, plot_info):
    graph.activate()
    try:
        graph.name = plot_info["graph_name"]
    except Exception:
        pass

    if plot_info["kind"] == "xrd":
        force_xrd_style(op, plot_info)
    else:
        force_pdf_style(op, plot_info)


def generate_project(op, cfg, meta_path):
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    sample = meta["sample"]
    data_type = meta["data_type"]
    clean_path = BASE / meta["clean_file"]

    log("=" * 70)
    log(f"Sample: {sample}")
    log(f"Data type: {data_type}")

    df = pd.read_csv(clean_path)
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

    graph = create_graph(op, cfg, plot_info)
    add_plots(graph, wks)
    apply_style(op, graph, plot_info)

    opju = OUT_DIR / f"{sample}_template_v4.opju"
    png = OUT_DIR / f"{sample}_template_v4.png"
    pdf = OUT_DIR / f"{sample}_template_v4.pdf"

    op.save(str(opju))
    log(f"Saved: {opju}")

    try:
        graph.save_fig(str(png), width=1800)
        graph.save_fig(str(pdf))
        log(f"Exported: {png}")
        log(f"Exported: {pdf}")
    except Exception:
        log("Export failed, but .opju saved.")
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
