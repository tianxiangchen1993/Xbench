"""
03_generate_origin_project_v2.py

Purpose:
    Generate cleaner OriginPro projects from clean CSV files.

Compared with the earlier version, this script:
    1. Creates an Origin worksheet with publication-friendly columns.
    2. Adds a shifted difference curve for fitting plots.
    3. Uses Origin short column names A/B/C/D/E for robust plotting.
    4. Sets better long names and units.
    5. Rebuilds the legend when possible.
    6. Saves editable .opju plus png/pdf exports.

Run on Windows with OriginPro installed:

    python scripts/03_generate_origin_project_v2.py

Requirements:

    pip install originpro pandas
"""

from pathlib import Path
import json
import sys
import traceback
import pandas as pd


BASE = Path(__file__).resolve().parents[1]
META_DIR = BASE / "metadata"
ORIGIN_PROJECT_DIR = BASE / "origin_projects"
LOG_DIR = BASE / "logs"
CONFIG_PATH = BASE / "config_origin.json"

ORIGIN_PROJECT_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

LOG_PATH = LOG_DIR / "origin_generation_v2_log.txt"


def log(msg: str):
    print(msg)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def load_config():
    default = {
        "show_origin": True,
        "close_origin_after_finished": False,
        "difference_offset_ratio": 0.22,
    }

    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            default.update(cfg)
        except Exception:
            pass

    return default


def import_originpro():
    try:
        import originpro as op
        return op
    except ImportError as exc:
        raise ImportError(
            "originpro is not installed. Please run:\n"
            "    python -m pip install originpro\n"
        ) from exc


def setup_origin(op, show_origin=True):
    def origin_shutdown_exception_hook(exctype, value, tb):
        try:
            if op and op.oext:
                op.exit()
        finally:
            sys.__excepthook__(exctype, value, tb)

    if op and op.oext:
        sys.excepthook = origin_shutdown_exception_hook
        op.set_show(show_origin)


def prepare_plot_dataframe(df: pd.DataFrame, data_type: str, diff_ratio: float):
    """
    Return a new DataFrame arranged as:
        A = X
        B = Experimental data
        C = Fit / Calculated
        D = Difference shifted
        E = Difference original
    """
    if data_type == "pdf_fit":
        x = df["x"]
        data = df["data"]
        fit = df["fit"]
        diff = df["diff"]

        ymin = min(data.min(), fit.min())
        ymax = max(data.max(), fit.max())
        offset = ymin - diff_ratio * (ymax - ymin)
        diff_shifted = diff + offset

        out = pd.DataFrame({
            "r": x,
            "Data": data,
            "Fit": fit,
            "Diff_shifted": diff_shifted,
            "Diff_original": diff,
        })

        axis_info = {
            "x_label": "r / Å",
            "y_label": "G(r)",
            "x_unit": "Å",
            "y_unit": "",
            "legend": ["Data", "Fit", "Diff."],
            "graph_title": "G(r)-fitting",
        }

        return out, axis_info

    if data_type == "xrd_refinement":
        x = df["2theta"]
        data = df["Experiment"]
        fit = df["Calculated"]
        diff = df["Difference"]

        ymin = min(data.min(), fit.min())
        ymax = max(data.max(), fit.max())
        offset = ymin - diff_ratio * (ymax - ymin)
        diff_shifted = diff + offset

        out = pd.DataFrame({
            "2theta": x,
            "Experiment": data,
            "Calculated": fit,
            "Difference_shifted": diff_shifted,
            "Difference_original": diff,
        })

        axis_info = {
            "x_label": "2θ / degree",
            "y_label": "Intensity / a.u.",
            "x_unit": "degree",
            "y_unit": "a.u.",
            "legend": ["Experiment", "Calculated", "Difference"],
            "graph_title": "XRD-refinement",
        }

        return out, axis_info

    raise ValueError(f"Unsupported data_type: {data_type}")


def set_column_metadata(wks, data_type: str):
    """
    Set column designations and long names.
    We use short names A/B/C/D/E for plotting.
    """
    try:
        wks.cols_axis("XYYYY")
    except Exception:
        log("Warning: wks.cols_axis('XYYYY') failed.")

    # from_df already writes pandas headers to Long Name in many Origin versions.
    # The following LabTalk-style metadata operations may vary by Origin version,
    # so they are kept optional and non-fatal.
    try:
        if data_type == "pdf_fit":
            wks.set_label(0, "r", "L")
            wks.set_label(1, "Data", "L")
            wks.set_label(2, "Fit", "L")
            wks.set_label(3, "Diff.", "L")
            wks.set_label(4, "Diff. original", "L")
            wks.set_label(0, "Å", "U")
        elif data_type == "xrd_refinement":
            wks.set_label(0, "2θ", "L")
            wks.set_label(1, "Experiment", "L")
            wks.set_label(2, "Calculated", "L")
            wks.set_label(3, "Difference", "L")
            wks.set_label(4, "Difference original", "L")
            wks.set_label(0, "degree", "U")
    except Exception:
        log("Warning: setting worksheet labels failed. Data import still succeeded.")


def add_three_curves(graph, wks):
    """
    Plot:
        B vs A: Data / Experiment
        C vs A: Fit / Calculated
        D vs A: shifted difference
    """
    layer = graph[0]

    # type=200 is line plot in Origin.
    layer.add_plot(wks, coly="B", colx="A", type=200)
    layer.add_plot(wks, coly="C", colx="A", type=200)
    layer.add_plot(wks, coly="D", colx="A", type=200)
    layer.rescale()

    return layer


def apply_basic_origin_format(op, graph, axis_info):
    """
    Apply simple graph formatting through LabTalk where possible.
    This is intentionally conservative. The final best style should come
    from Origin graph templates.
    """
    graph.activate()

    # Reconstruct legend. If it fails, the graph is still valid.
    try:
        op.lt_exec("legend -r")
    except Exception:
        log("Warning: legend rebuild failed.")

    # Rename active graph window if possible.
    try:
        graph.name = axis_info["graph_title"]
    except Exception:
        pass

    # Set axis titles through LabTalk.
    # Different Origin versions may interpret syntax slightly differently,
    # so keep this non-fatal.
    try:
        op.lt_exec(f'xlabel "{axis_info["x_label"]}"')
        op.lt_exec(f'ylabel "{axis_info["y_label"]}"')
    except Exception:
        log("Warning: axis label setting failed.")

    # Try to set curve names in legend using plot long names.
    # If the legend still looks imperfect, save this graph as an Origin template
    # after manual adjustment.
    try:
        legend_text = "\\l(1) " + axis_info["legend"][0] + "\n"
        legend_text += "\\l(2) " + axis_info["legend"][1] + "\n"
        legend_text += "\\l(3) " + axis_info["legend"][2]
        op.lt_exec(f'legend.text$="{legend_text}"')
    except Exception:
        log("Warning: manual legend text setting failed.")


def generate_one_project(op, meta, cfg):
    sample = meta["sample"]
    data_type = meta["data_type"]
    clean_path = BASE / meta["clean_file"]

    log("=" * 70)
    log(f"Sample: {sample}")
    log(f"Data type: {data_type}")
    log(f"Clean file: {clean_path}")

    df = pd.read_csv(clean_path)
    plot_df, axis_info = prepare_plot_dataframe(
        df,
        data_type=data_type,
        diff_ratio=float(cfg.get("difference_offset_ratio", 0.22)),
    )

    op.new()

    wb = op.new_book(type="w", lname=sample)
    wks = wb[0]
    wks.name = "Clean_Data"
    wks.from_df(plot_df)
    set_column_metadata(wks, data_type)

    graph = op.new_graph(template="line")
    graph.name = f"{sample}_Graph"

    add_three_curves(graph, wks)
    apply_basic_origin_format(op, graph, axis_info)

    opju_path = ORIGIN_PROJECT_DIR / f"{sample}_v2.opju"
    png_path = ORIGIN_PROJECT_DIR / f"{sample}_v2.png"
    pdf_path = ORIGIN_PROJECT_DIR / f"{sample}_v2.pdf"

    op.save(str(opju_path))
    log(f"Saved .opju: {opju_path}")

    try:
        graph.save_fig(str(png_path), width=1200)
        graph.save_fig(str(pdf_path))
        log(f"Exported PNG: {png_path}")
        log(f"Exported PDF: {pdf_path}")
    except Exception:
        log("Warning: export failed, but .opju was saved.")
        log(traceback.format_exc())


def main():
    LOG_PATH.write_text("", encoding="utf-8")
    cfg = load_config()

    op = import_originpro()
    setup_origin(op, show_origin=bool(cfg.get("show_origin", True)))

    try:
        metas = sorted(META_DIR.glob("*_metadata.json"))
        if not metas:
            raise FileNotFoundError("No metadata JSON files found. Run 01_clean_data.py first.")

        for meta_path in metas:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            generate_one_project(op, meta, cfg)

    finally:
        if bool(cfg.get("close_origin_after_finished", False)):
            if op and op.oext:
                op.exit()
            log("Origin closed.")
        else:
            log("Origin remains open.")


if __name__ == "__main__":
    main()
