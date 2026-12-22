# -*- coding: utf-8 -*-
"""
XAFS OriginPro -> PPTX -> DOCX automated reporting pipeline
============================================================

Purpose
-------
1. Read XAFS EKR files, EXAFS fitting files, WT data, and fitting-result.csv.
2. Import all processed datasets into OriginPro workbooks and save an Origin project.
3. Generate publication-style figures matching the provided Word report style.
4. Build a PowerPoint in which every figure is clickable and opens the OriginPro project
   for later editing.
5. Generate a Word data analysis report with the same structure/content as the previously
   generated Au_XAFS_data_analysis_report_updated.docx.

Important note about PPT editability
------------------------------------
A PNG/JPG inside PowerPoint is not itself an editable Origin graph. This script therefore
places the exported figure as a normal high-resolution image and attaches a hyperlink to
an Origin project (.opju). Clicking the picture opens OriginPro and the editable imported
workbooks/graphs are available there. For true embedded Origin OLE editing by double-click,
manual Paste Special / Origin OLE, or a site-specific COM workflow is normally required.

Tested target environment
-------------------------
Windows + OriginPro + Microsoft Office + Python 3.9+

Install dependencies
--------------------
pip install pandas numpy matplotlib python-docx python-pptx pillow pywin32 originpro

Input files expected in --input-dir
-----------------------------------
marked.nor
marked.chik3
marked.chir_mag
wt_marked_MULTIPLE.txt
fitting-result.csv
Au_foil.k3, Au_foil.rmag, Au_foil.rre
SampleA.k3, SampleA.rmag, SampleA.rre
SampleB.k3, SampleB.rmag, SampleB.rre

Example
-------
python xafs_originpro_ppt_word_pipeline.py --input-dir "D:\\XAFS\\Au" --output-dir "D:\\XAFS\\Au\\report_out"

Version: v9
- Keep two figure sets for safety: (1) Python/Matplotlib report figures and (2) OriginPro project/exports.
- Stability fix: EXAFS fitting pages in Origin use inserted Python-rendered PNG pages by default to prevent Origin from hanging during scatter/line plotting. The underlying k3/rmag/rre worksheets are still imported for manual editable replotting in Origin.


"""

from __future__ import annotations

import argparse
import os
import sys
import shutil
import copy
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.ticker import AutoMinorLocator

from docx import Document
from docx.shared import Cm, Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from pptx import Presentation
from pptx.util import Inches as PptInches, Pt as PptPt


SAMPLES = ["Au_foil", "SampleA", "SampleB"]
SAMPLE_TITLES = {"Au_foil": "Au foil", "SampleA": "SampleA", "SampleB": "SampleB"}
LINE_COLORS = {"Au_foil": "black", "SampleA": "#0070C0", "SampleB": "#FF0000"}


# -----------------------------------------------------------------------------
# Generic helpers
# -----------------------------------------------------------------------------

def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def require_file(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(f"Required input file not found: {path}")




def find_input_file(input_dir: Path, canonical_name: str) -> Path | None:
    """Find an input file robustly.

    Priority:
    1. Exact canonical filename in input_dir.
    2. Case-insensitive exact filename recursively under input_dir.
    3. Controlled pattern fallback for common exported XAFS files.
    """
    exact = input_dir / canonical_name
    if exact.exists():
        return exact

    lower_name = canonical_name.lower()
    for p in input_dir.rglob("*"):
        if p.is_file() and p.name.lower() == lower_name:
            return p

    # Fallback patterns, only used when the canonical name is not found.
    fallback_patterns = {
        "marked.nor": ["*.nor", "*marked*.nor", "*nor*"],
        "marked.chik3": ["*.chik3", "*chik3*", "*k3*marked*"],
        "marked.chir_mag": ["*.chir_mag", "*chir*mag*", "*rmag*marked*"],
        "wt_marked_MULTIPLE.txt": ["*MULTIPLE*.txt", "*wt*.txt", "*wavelet*.txt"],
        "fitting-result.csv": ["*fitting*result*.csv", "*fit*result*.csv", "*.csv"],
    }
    patterns = fallback_patterns.get(canonical_name, [])
    for pat in patterns:
        hits = [q for q in input_dir.rglob(pat) if q.is_file()]
        if len(hits) == 1:
            return hits[0]
        # Prefer a hit containing the stem keywords if there are multiple.
        if hits:
            key = canonical_name.lower().replace("_", "").replace("-", "")
            ranked = sorted(
                hits,
                key=lambda q: (
                    0 if all(t in q.name.lower().replace("_", "").replace("-", "") for t in key.split(".")) else 1,
                    len(str(q))
                )
            )
            return ranked[0]
    return None


def stage_required_inputs(input_dir: Path, output_dir: Path, required: List[str]) -> Path:
    """Copy all detected input files into a canonical cache directory.

    This avoids later code needing to know the user's original file naming or subfolder layout.
    """
    cache_dir = ensure_dir(output_dir / "_input_cache")
    missing = []
    mapping = []
    for fn in required:
        src = find_input_file(input_dir, fn)
        if src is None:
            missing.append(fn)
            continue
        dst = cache_dir / fn
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        mapping.append((fn, src))

    if missing:
        found_lines = "\n".join([f"  {fn}  <=  {src}" for fn, src in mapping]) or "  None"
        missing_lines = "\n".join([f"  - {m}" for m in missing])
        raise FileNotFoundError(
            "Some required XAFS input files were not found.\n\n"
            f"Input search directory: {input_dir}\n\n"
            f"Missing files:\n{missing_lines}\n\n"
            "Files already detected:\n"
            f"{found_lines}\n\n"
            "Fix options:\n"
            "1) Put the missing files in the same folder as this script, or\n"
            "2) Run with --input-dir pointing to the folder that contains your exported XAFS files, for example:\n"
            "   python xafs_originpro_ppt_word_pipeline.py --input-dir \"D:\\path\\to\\XAFS_data\"\n"
        )

    print("\nDetected and staged input files:")
    for fn, src in mapping:
        print(f"  {fn}  <=  {src}")
    print(f"Staged canonical input folder: {cache_dir}\n")
    return cache_dir


def read_ws(path: Path) -> pd.DataFrame:
    """Read whitespace-delimited Athena/Artemis/Hama text output."""
    return pd.read_csv(path, sep=r"\s+", engine="python")


def read_fit_file(path: Path) -> pd.DataFrame:
    """Read Artemis exported .k3/.rmag/.rre files.

    Expected numeric columns:
    1 = k or R
    2 = experimental data
    3 = fit
    4 = residual (ignored in this script)

    By user request, residual is not imported into Origin workbooks and
    is never drawn in the report / PPT / Origin figures.
    """
    rows = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split()
            if len(parts) >= 3:
                try:
                    vals = [float(parts[0]), float(parts[1]), float(parts[2])]
                    rows.append(vals)
                except ValueError:
                    continue
    if not rows:
        raise ValueError(f"No numeric rows found in {path}")
    return pd.DataFrame(rows, columns=["x", "data", "fit"])


def set_mpl_style() -> None:
    plt.rcParams.update({
        "font.family": "Arial",
        "font.size": 10,
        "axes.labelsize": 11,
        "axes.titlesize": 11,
        "legend.fontsize": 10,
        "axes.linewidth": 1.2,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "xtick.major.size": 4,
        "ytick.major.size": 4,
        "xtick.minor.size": 2,
        "ytick.minor.size": 2,
        "savefig.dpi": 600,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })


def save_figure(fig: plt.Figure, outbase: Path) -> Dict[str, Path]:
    paths = {
        "png": outbase.with_suffix(".png"),
        "pdf": outbase.with_suffix(".pdf"),
        "svg": outbase.with_suffix(".svg"),
    }
    fig.savefig(paths["png"], bbox_inches="tight", dpi=600)
    fig.savefig(paths["pdf"], bbox_inches="tight")
    fig.savefig(paths["svg"], bbox_inches="tight")
    return paths


# -----------------------------------------------------------------------------
# Plotting: report-matched style
# -----------------------------------------------------------------------------

def plot_xanes(nor: pd.DataFrame, outdir: Path, xmin: float = 11900, xmax: float = 11980) -> Dict[str, Path]:
    fig, ax = plt.subplots(figsize=(5.8, 4.0))
    for s in SAMPLES:
        ax.plot(nor["energy"], nor[s], lw=1.8, color=LINE_COLORS[s], label=SAMPLE_TITLES[s])
    ax.set_xlim(xmin, xmax)
    y = nor.loc[(nor["energy"] >= xmin) & (nor["energy"] <= xmax), SAMPLES]
    ymin = min(0, float(y.min().min()) - 0.03)
    ymax = float(y.max().max()) + 0.08
    ax.set_ylim(ymin, ymax)
    ax.set_xlabel("Energy (eV)")
    ax.set_ylabel("Normalized μ(E)")
    ax.legend(loc="lower right", frameon=False)
    ax.grid(False)
    ax.xaxis.set_minor_locator(AutoMinorLocator(5))
    ax.yaxis.set_minor_locator(AutoMinorLocator(5))
    for sp in ax.spines.values():
        sp.set_visible(True)
        sp.set_linewidth(1.2)
    fig.tight_layout()
    paths = save_figure(fig, outdir / "Fig1_XANES_energy_11900_11980")
    plt.close(fig)
    return paths


def plot_kspace(chik3: pd.DataFrame, outdir: Path) -> Dict[str, Path]:
    fig, ax = plt.subplots(figsize=(5.8, 4.0))
    mask = (chik3["k"] >= 2) & (chik3["k"] <= 12)
    for s in SAMPLES:
        ax.plot(chik3.loc[mask, "k"], chik3.loc[mask, s], lw=1.7, color=LINE_COLORS[s], label=SAMPLE_TITLES[s])
    ax.set_xlim(2, 12)
    ax.set_xlabel(r"$k$ ($\AA^{-1}$)")
    ax.set_ylabel(r"$k^3\chi(k)$")
    ax.legend(loc="upper left", frameon=False)
    ax.grid(False)
    ax.xaxis.set_minor_locator(AutoMinorLocator(4))
    ax.yaxis.set_minor_locator(AutoMinorLocator(4))
    for sp in ax.spines.values():
        sp.set_visible(True)
        sp.set_linewidth(1.2)
    fig.tight_layout()
    paths = save_figure(fig, outdir / "Fig2_kspace_comparison")
    plt.close(fig)
    return paths


def plot_rspace(chir: pd.DataFrame, outdir: Path) -> Dict[str, Path]:
    fig, ax = plt.subplots(figsize=(5.8, 4.0))
    mask = (chir["r"] >= 0) & (chir["r"] <= 6)
    for s in SAMPLES:
        ax.plot(chir.loc[mask, "r"], chir.loc[mask, s], lw=1.8, color=LINE_COLORS[s], label=SAMPLE_TITLES[s])
    ax.set_xlim(0, 6)
    ax.set_ylim(bottom=0)
    ax.set_xlabel(r"$R$ ($\AA$)")
    ax.set_ylabel(r"$|\chi(R)|$")
    ax.legend(loc="upper right", frameon=False)
    # User requirement: absolutely no grid in R-space figures.
    ax.grid(False)
    ax.xaxis.set_minor_locator(AutoMinorLocator(5))
    ax.yaxis.set_minor_locator(AutoMinorLocator(5))
    for sp in ax.spines.values():
        sp.set_visible(True)
        sp.set_linewidth(1.2)
    fig.tight_layout()
    paths = save_figure(fig, outdir / "Fig3_rspace_comparison_no_grid")
    plt.close(fig)
    return paths


def plot_wt(wt: pd.DataFrame, outdir: Path) -> Dict[str, Path]:
    xs = np.sort(wt["x"].unique())
    ys = np.sort(wt["y"].unique())
    # Use a fixed upper scale close to the report figure so the colorbar is readable
    # and panels are directly comparable.
    vmax = max(3.0, max(float(wt[s].max()) for s in SAMPLES))
    levels = np.linspace(0, vmax, 41)

    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.35), sharex=True, sharey=True)
    last = None
    for i, (ax, s) in enumerate(zip(axes, SAMPLES)):
        Z = wt.pivot(index="y", columns="x", values=s).sort_index().values
        last = ax.contourf(xs, ys, Z, levels=levels)
        ax.set_xlim(0, 12)
        ax.set_ylim(0.5, 6.0)
        ax.set_title(SAMPLE_TITLES[s], pad=3)
        ax.set_xlabel(r"$k$ ($\AA^{-1}$)")
        ax.text(0.03, 0.92, chr(ord("a") + i), transform=ax.transAxes,
                ha="left", va="top", color="white", fontsize=9, fontweight="bold")
        ax.grid(False)
        ax.xaxis.set_minor_locator(AutoMinorLocator(5))
        ax.yaxis.set_minor_locator(AutoMinorLocator(5))
        for sp in ax.spines.values():
            sp.set_visible(True)
            sp.set_linewidth(1.0)
    axes[0].set_ylabel(r"$R + \Delta R$ ($\AA$)")
    fig.subplots_adjust(left=0.075, right=0.865, bottom=0.22, top=0.84, wspace=0.10)
    # Dedicated, wider colorbar space to avoid label/tick overlap.
    cax = fig.add_axes([0.895, 0.22, 0.028, 0.62])
    cbar = fig.colorbar(last, cax=cax)
    cbar.set_label("WT intensity", labelpad=6)
    cbar.set_ticks(np.arange(0, vmax + 0.001, 0.6))
    cbar.ax.tick_params(labelsize=8, pad=2)
    paths = save_figure(fig, outdir / "Fig4_WT_comparison_no_overlap")
    plt.close(fig)
    return paths


def plot_fit_k(sample: str, fit_data: Dict[str, pd.DataFrame], outdir: Path) -> Dict[str, Path]:
    kdf = fit_data[f"{sample}.k3"]

    fig, ax = plt.subplots(figsize=(5.2, 3.2))
    k_mask = (kdf["x"] >= 2) & (kdf["x"] <= 12)
    ax.plot(kdf.loc[k_mask, "x"], kdf.loc[k_mask, "data"], linestyle="None",
            marker="o", ms=4.0, mfc="white", mec="black", mew=0.8, label="Exp.")
    ax.plot(kdf.loc[k_mask, "x"], kdf.loc[k_mask, "fit"], color="#FF0000", lw=1.4, label="Fit")
    ax.set_xlim(2, 12)
    ax.set_ylabel(r"$k^3\chi(k)$")
    ax.set_xlabel(r"$k$ ($\AA^{-1}$)")
    ax.set_title(SAMPLE_TITLES[sample], loc="left", pad=2)
    ax.legend(loc="upper right", frameon=False, ncol=2)
    ax.grid(False)
    ax.xaxis.set_minor_locator(AutoMinorLocator(4))
    ax.yaxis.set_minor_locator(AutoMinorLocator(4))
    for sp in ax.spines.values():
        sp.set_visible(True)
        sp.set_linewidth(1.2)

    fig.tight_layout()
    paths = save_figure(fig, outdir / f"Fig5_{sample}_k_space_fit")
    plt.close(fig)
    return paths


def plot_fit_r(sample: str, fit_data: Dict[str, pd.DataFrame], outdir: Path) -> Dict[str, Path]:
    rmag = fit_data[f"{sample}.rmag"]
    rre = fit_data[f"{sample}.rre"]

    fig, ax = plt.subplots(figsize=(5.2, 3.9))
    r_mask1 = (rmag["x"] >= 0) & (rmag["x"] <= 6)
    r_mask2 = (rre["x"] >= 0) & (rre["x"] <= 6)

    mag_max = max(abs(float(rmag.loc[r_mask1, "data"].max())), abs(float(rmag.loc[r_mask1, "fit"].max())))
    real_offset = -0.55 * mag_max

    ax.plot(rmag.loc[r_mask1, "x"], rmag.loc[r_mask1, "data"], linestyle="None",
            marker="o", ms=3.7, mfc="white", mec="black", mew=0.8, label=r"$|\chi(R)|$ Exp.")
    ax.plot(rmag.loc[r_mask1, "x"], rmag.loc[r_mask1, "fit"], color="#FF0000", lw=1.4,
            label=r"$|\chi(R)|$ Fit")
    ax.plot(rre.loc[r_mask2, "x"], rre.loc[r_mask2, "data"] + real_offset, linestyle="None",
            marker="o", ms=3.7, mfc="white", mec="#0000FF", mew=0.8, label=r"Re$[\chi(R)]$ Exp.")
    ax.plot(rre.loc[r_mask2, "x"], rre.loc[r_mask2, "fit"] + real_offset, color="#0000FF", lw=1.4,
            label=r"Re$[\chi(R)]$ Fit")
    ax.set_xlim(0, 6)
    ax.set_xlabel(r"$R$ ($\AA$)")
    ax.set_ylabel(r"$\chi(R)$, Re$[\chi(R)]$ ($\AA^{-3}$)")
    ax.set_title(SAMPLE_TITLES[sample], loc="left", pad=2)
    ax.legend(loc="upper right", frameon=False, fontsize=8.5)
    ax.grid(False)
    ax.xaxis.set_minor_locator(AutoMinorLocator(5))
    ax.yaxis.set_minor_locator(AutoMinorLocator(4))
    for sp in ax.spines.values():
        sp.set_visible(True)
        sp.set_linewidth(1.2)

    fig.tight_layout()
    paths = save_figure(fig, outdir / f"Fig5_{sample}_R_space_fit")
    plt.close(fig)
    return paths


# -----------------------------------------------------------------------------
# OriginPro import/project creation
# -----------------------------------------------------------------------------

def import_to_origin(input_dir: Path, outdir: Path, figure_paths: Dict[str, Dict[str, Path]]) -> Path | None:
    """Import all data, create editable Origin graph pages, and save an OPJU project.

    v3 change: Earlier versions only imported worksheets into Origin. This version also
    creates editable Origin graph pages, so after opening the OPJU you should see graph
    windows/pages such as Fig1_XANES_11900_11980, Fig2_k_space_2_12,
    Fig3_R_space_no_grid, and Fig5_*_k_space_fit / Fig5_*_R_space_fit.
    """
    opju_path = outdir / "Au_XAFS_all_data_and_graphs.opju"
    origin_fig_dir = ensure_dir(outdir / "origin_exported_figures")

    try:
        import originpro as op  # type: ignore
    except Exception as e:
        print(f"[WARNING] originpro package not available; skipping Origin project. Error: {e}")
        return None

    def _try(msg: str, func):
        try:
            return func()
        except Exception as e:
            print(f"[Origin WARNING] {msg}: {e}")
            return None

    def _set_page_name(page, name: str):
        def f():
            for attr in ("name", "lname"):
                try:
                    setattr(page, attr, name)
                except Exception:
                    pass
        _try(f"set page name {name}", f)

    def _add_book(df: pd.DataFrame, name: str):
        wb = op.new_book("w", lname=name)
        wks = wb[0]
        wks.from_df(df)
        return wb, wks

    def _format_layer_common(gl, xmin=None, xmax=None, ymin=None, ymax=None,
                             xlabel: str = "", ylabel: str = "", grid: bool = False):
        def f():
            # Full solid frame and axis ranges.
            if xmin is not None:
                gl.lt_exec(f"layer.x.from={xmin};")
            if xmax is not None:
                gl.lt_exec(f"layer.x.to={xmax};")
            if ymin is not None:
                gl.lt_exec(f"layer.y.from={ymin};")
            if ymax is not None:
                gl.lt_exec(f"layer.y.to={ymax};")
            gl.lt_exec("layer.frame=1;")
            gl.lt_exec("layer.x.showAxes=3; layer.y.showAxes=3;")
            if grid:
                gl.lt_exec("layer.x.grid=1; layer.y.grid=1;")
            else:
                gl.lt_exec("layer.x.grid=0; layer.y.grid=0; layer.x.mgrid=0; layer.y.mgrid=0;")
            if xlabel:
                gl.lt_exec(f"label -xb {xlabel};")
            if ylabel:
                gl.lt_exec(f"label -yl {ylabel};")
            gl.lt_exec("legend -r;")
            gl.rescale()
            if xmin is not None:
                gl.lt_exec(f"layer.x.from={xmin};")
            if xmax is not None:
                gl.lt_exec(f"layer.x.to={xmax};")
        _try("format graph layer", f)

    def _style_plot(plot, color: str, width: int = 2, symbol: bool = False):
        def f():
            # The originpro API differs slightly across versions; try common attributes.
            for attr, val in [
                ("color", color), ("line_color", color), ("line_width", width), ("width", width),
                ("symbol_color", color), ("symbol_size", 4), ("symbol_fill_color", "white")
            ]:
                try:
                    setattr(plot, attr, val)
                except Exception:
                    pass
            if symbol:
                for attr, val in [("symbol_kind", 3), ("symbol_type", 3)]:
                    try:
                        setattr(plot, attr, val)
                    except Exception:
                        pass
        _try("style plot", f)

    def _save_graph_page(gp, filename_stem: str):
        png = origin_fig_dir / f"{filename_stem}.png"
        try:
            gp.save_fig(str(png), width=2400)
            print(f"[OK] Origin graph exported: {png}")
        except Exception as e:
            print(f"[Origin WARNING] could not export Origin graph {filename_stem}: {e}")
        return png

    def _make_line_graph(wks, title: str, colx: int, colys: List[int], colors: List[str],
                         xmin=None, xmax=None, xlabel="", ylabel="", name="Graph"):
        gp = op.new_graph(template="line")
        _set_page_name(gp, name)
        gl = gp[0]
        for coly, color in zip(colys, colors):
            p = gl.add_plot(wks, coly=coly, colx=colx, type="line")
            _style_plot(p, color=color, width=2, symbol=False)
        _format_layer_common(gl, xmin=xmin, xmax=xmax, xlabel=xlabel, ylabel=ylabel, grid=False)
        _try("set graph title", lambda: gl.lt_exec(f"label -s -sa -n title {title};"))
        _save_graph_page(gp, name)
        return gp

    def _make_wt_image_graph(wt_png: Path):
        """Create a Fig4_WT_comparison graph page in Origin.

        Origin's XYZ-contour API varies strongly between Origin versions. To guarantee
        that the Origin project contains the same WT figure used by Word/PPT, this
        function inserts the publication WT PNG into an Origin graph page and then
        exports that page from Origin. The raw editable WT XYZ table is still imported
        as worksheet WT_marked_MULTIPLE, so the contour can be regenerated/edited in
        Origin if needed.
        """
        if not wt_png.exists():
            print(f"[Origin WARNING] WT image not found: {wt_png}")
            return None
        gp = op.new_graph(template="line")
        _set_page_name(gp, "Fig4_WT_comparison")
        try:
            gl = gp[0]
        except Exception:
            gl = None
        # Try several Origin/LabTalk/image APIs because the exact API differs by version.
        def _insert():
            ok = False
            # Some originpro versions expose add_image on graph/layer objects.
            for obj in (gl, gp):
                if obj is None:
                    continue
                for meth in ("add_image", "add_image_file", "insert_image", "import_image"):
                    try:
                        fn = getattr(obj, meth)
                    except Exception:
                        continue
                    try:
                        fn(str(wt_png))
                        ok = True
                        return ok
                    except Exception:
                        pass
            # LabTalk / X-Function fallbacks. These commands are harmless if unsupported.
            quoted = str(wt_png).replace('\\', '/')
            cmds = [
                f'insertImg2Graph fname:="{quoted}" resize:=1;',
                f'insertimg2graph fname:="{quoted}" resize:=1;',
                f'img2g fname:="{quoted}";',
                f'image -i "{quoted}";',
                f'insert -image "{quoted}";',
            ]
            for cmd in cmds:
                try:
                    if gl is not None:
                        gl.lt_exec(cmd)
                    else:
                        gp.lt_exec(cmd)
                    ok = True
                    break
                except Exception:
                    pass
            return ok
        inserted = _try("insert WT publication image into Origin graph", _insert)
        if not inserted:
            print("[Origin WARNING] Could not insert WT PNG into Origin graph page automatically. The WT raw XYZ worksheet is still available.")
        _save_graph_page(gp, "Fig4_WT_comparison")
        return gp

    def _make_image_graph_page(page_name: str, png_path: Path):
        """Create an Origin graph page by inserting a finished PNG.

        This is used for EXAFS fitting pages in v9 because some Origin/Python
        combinations can hang when adding many open-circle scatter points and
        multiple line plots via COM. The raw worksheets are still imported, so
        the data remain available for manual editable plotting in Origin.
        """
        if not png_path.exists():
            print(f"[Origin WARNING] PNG image not found for {page_name}: {png_path}")
            return None
        gp = op.new_graph(template="line")
        _set_page_name(gp, page_name)
        try:
            gl = gp[0]
        except Exception:
            gl = None

        def _insert():
            ok = False
            for obj in (gl, gp):
                if obj is None:
                    continue
                for meth in ("add_image", "add_image_file", "insert_image", "import_image"):
                    try:
                        fn = getattr(obj, meth)
                    except Exception:
                        continue
                    try:
                        fn(str(png_path))
                        return True
                    except Exception:
                        pass
            quoted = str(png_path).replace('\\', '/')
            for cmd in [
                f'insertImg2Graph fname:="{quoted}" resize:=1;',
                f'insertimg2graph fname:="{quoted}" resize:=1;',
                f'img2g fname:="{quoted}";',
                f'image -i "{quoted}";',
                f'insert -image "{quoted}";',
            ]:
                try:
                    if gl is not None:
                        gl.lt_exec(cmd)
                    else:
                        gp.lt_exec(cmd)
                    ok = True
                    break
                except Exception:
                    pass
            return ok

        inserted = _try(f"insert {page_name} PNG into Origin graph", _insert)
        if not inserted:
            print(f"[Origin WARNING] Could not insert PNG into Origin graph page: {page_name}")
        _save_graph_page(gp, page_name)
        return gp

    def _make_fit_graphs(sample: str, k_wks, rmag_wks, rre_wks):
        # Stable mode: use Python-rendered fit images as Origin graph pages to avoid
        # Origin hanging on add_plot/scatter operations. Worksheets k3/rmag/rre are
        # still imported for manual replotting/editing in Origin.
        key_k = f"fitk_{sample}"
        key_r = f"fitr_{sample}"
        gp_k = _make_image_graph_page(f"Fig5_{sample}_k_space_fit", figure_paths[key_k]["png"])
        gp_r = _make_image_graph_page(f"Fig5_{sample}_R_space_fit", figure_paths[key_r]["png"])
        return gp_k, gp_r

    try:
        op.set_show(True)
        op.new()

        # Core workbooks.
        nor_df = read_ws(input_dir / "marked.nor")
        k_df = read_ws(input_dir / "marked.chik3")
        r_df = read_ws(input_dir / "marked.chir_mag")
        nor_wb, nor_wks = _add_book(nor_df, "XANES_marked_nor")
        k_wb, k_wks = _add_book(k_df, "EXAFS_k3_marked")
        r_wb, r_wks = _add_book(r_df, "EXAFS_Rmag_marked")
        wt_wb, wt_wks = _add_book(read_ws(input_dir / "wt_marked_MULTIPLE.txt"), "WT_marked_MULTIPLE")
        fitpar_wb, fitpar_wks = _add_book(pd.read_csv(input_dir / "fitting-result.csv"), "EXAFS_fitting_parameters")

        fit_wks = {}
        for smp in SAMPLES:
            for ext in ["k3", "rmag", "rre"]:
                _, wks = _add_book(read_fit_file(input_dir / f"{smp}.{ext}"), f"{smp}_{ext}_fit")
                fit_wks[(smp, ext)] = wks

        # Store Python-exported figure paths.
        fig_index = []
        for key, d in figure_paths.items():
            fig_index.append({"figure": key, "png_path": str(d["png"]), "pdf_path": str(d["pdf"]), "svg_path": str(d["svg"])})
        _add_book(pd.DataFrame(fig_index), "Exported_figure_index")

        # Editable Origin graph pages.
        _make_line_graph(
            nor_wks, "XANES", 0, [1, 2, 3], ["black", "#0070C0", "#FF0000"],
            xmin=11900, xmax=11980, xlabel="Energy (eV)", ylabel="Normalized mu(E)",
            name="Fig1_XANES_11900_11980"
        )
        # marked.chik3 usually contains columns: k, energy, Au_foil, SampleA, SampleB.
        # Use the actual index of the column named "k"; earlier versions incorrectly
        # used col 1 when "k" existed, which made Origin plot energy-vs-y and could
        # produce an empty graph in the requested x range 2-12.
        lower_cols = [str(c).lower() for c in k_df.columns]
        k_colx = lower_cols.index("k") if "k" in lower_cols else 0
        sample_cols = []
        for name in ["Au_foil", "SampleA", "SampleB"]:
            if name in list(k_df.columns):
                sample_cols.append(list(k_df.columns).index(name))
        k_colys = sample_cols if len(sample_cols) == 3 else ([2, 3, 4] if len(k_df.columns) >= 5 else [1, 2, 3])
        _make_line_graph(
            k_wks, "k-space EXAFS", k_colx, k_colys, ["black", "#0070C0", "#FF0000"],
            xmin=2, xmax=12, xlabel="k (Å^-1)", ylabel="k^3 chi(k)",
            name="Fig2_k_space_2_12"
        )
        _make_line_graph(
            r_wks, "R-space", 0, [1, 2, 3], ["black", "#0070C0", "#FF0000"],
            xmin=0, xmax=6, xlabel="R (Å)", ylabel="|chi(R)|",
            name="Fig3_R_space_no_grid"
        )
        # WT comparison page in Origin: exact publication WT image placed in an Origin graph page.
        if "wt" in figure_paths and "png" in figure_paths["wt"]:
            try:
                _make_wt_image_graph(figure_paths["wt"]["png"])
            except Exception as e:
                print(f"[Origin WARNING] Fig4_WT_comparison image page failed, continuing: {e}")

        # Fitting image pages are created independently so a failure for one sample/page
        # will not stop the OPJU from being saved.
        for smp in SAMPLES:
            try:
                _make_fit_graphs(smp, fit_wks[(smp, "k3")], fit_wks[(smp, "rmag")], fit_wks[(smp, "rre")])
            except Exception as e:
                print(f"[Origin WARNING] fitting image pages failed for {smp}, continuing: {e}")

        print("[INFO] WT raw XYZ data imported into worksheet WT_marked_MULTIPLE; Fig4_WT_comparison image page attempted.")
        print("[INFO] For fully editable Origin contour editing, use Plot > Contour > XYZ Contour on worksheet WT_marked_MULTIPLE.")

        op.save(str(opju_path))
        print(f"[OK] Origin project saved with editable graph pages: {opju_path}")
        return opju_path
    except Exception as e:
        print(f"[WARNING] OriginPro import/graph generation failed. Error: {e}")
        return None




def replace_report_figures_with_origin_exports(figures: Dict[str, Dict[str, Path]], output_dir: Path) -> Dict[str, Dict[str, Path]]:
    """Use Origin-exported graph images as the only source for PPTX/DOCX figures.

    Earlier versions generated Matplotlib preview images and also created Origin graphs.
    That can lead to visual differences between the Origin graph window and the figures
    inserted into PPT/Word. In v4, after Origin graph pages are created and exported,
    this function replaces the report/PPT image paths with Origin-exported PNG files.

    WT is kept as the Python-rendered figure unless an Origin WT export is present,
    because Origin XYZ contour creation is version-dependent.
    """
    origin_fig_dir = output_dir / "origin_exported_figures"
    mapping = {
        "xanes": origin_fig_dir / "Fig1_XANES_11900_11980.png",
        "kspace": origin_fig_dir / "Fig2_k_space_2_12.png",
        "rspace": origin_fig_dir / "Fig3_R_space_no_grid.png",
        "fitk_Au_foil": origin_fig_dir / "Fig5_Au_foil_k_space_fit.png",
        "fitr_Au_foil": origin_fig_dir / "Fig5_Au_foil_R_space_fit.png",
        "fitk_SampleA": origin_fig_dir / "Fig5_SampleA_k_space_fit.png",
        "fitr_SampleA": origin_fig_dir / "Fig5_SampleA_R_space_fit.png",
        "fitk_SampleB": origin_fig_dir / "Fig5_SampleB_k_space_fit.png",
        "fitr_SampleB": origin_fig_dir / "Fig5_SampleB_R_space_fit.png",
        # Optional future Origin contour export; otherwise use Matplotlib WT.
        "wt": origin_fig_dir / "Fig4_WT_comparison.png",
    }
    used = []
    for key, png in mapping.items():
        if key in figures and png.exists() and png.stat().st_size > 0:
            figures[key]["png"] = png
            used.append(key)
    if used:
        print("[OK] Word/PPT will use Origin-exported figures for: " + ", ".join(used))
    missing = [key for key, png in mapping.items() if key in figures and key != "wt" and not png.exists()]
    if missing:
        print("[WARNING] Missing some Origin-exported PNG files; fallback Matplotlib preview will be used for: " + ", ".join(missing))
    if "wt" in figures and "wt" not in used:
        print("[INFO] WT figure uses the Python-rendered publication image because Origin did not export Fig4_WT_comparison; raw WT XYZ data are still imported into Origin.")
    return figures


# -----------------------------------------------------------------------------
# PowerPoint generation
# -----------------------------------------------------------------------------

def add_picture_slide(prs: Presentation, title: str, image_path: Path, origin_project: Path | None) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    left = PptInches(0.35)
    top = PptInches(0.25)
    title_box = slide.shapes.add_textbox(left, top, PptInches(12.6), PptInches(0.4))
    tf = title_box.text_frame
    tf.text = title
    tf.paragraphs[0].font.size = PptPt(18)
    tf.paragraphs[0].font.bold = True

    pic = slide.shapes.add_picture(str(image_path), PptInches(0.55), PptInches(0.80), width=PptInches(12.2))
    if origin_project and origin_project.exists():
        pic.click_action.hyperlink.address = str(origin_project)

    note = slide.shapes.add_textbox(PptInches(0.55), PptInches(7.05), PptInches(12.2), PptInches(0.28))
    note.text_frame.text = "Click the figure to open the linked OriginPro project for further editing."
    note.text_frame.paragraphs[0].font.size = PptPt(8)


def create_pptx(figures: Dict[str, Dict[str, Path]], origin_project: Path | None, out_path: Path) -> None:
    prs = Presentation()
    prs.slide_width = PptInches(13.333)
    prs.slide_height = PptInches(7.5)

    # Cover slide
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(PptInches(0.8), PptInches(2.3), PptInches(11.8), PptInches(1.0))
    box.text_frame.text = "Au L3-edge XAFS Data Analysis"
    p = box.text_frame.paragraphs[0]
    p.font.size = PptPt(32)
    p.font.bold = True
    sub = slide.shapes.add_textbox(PptInches(0.8), PptInches(3.25), PptInches(11.8), PptInches(0.5))
    sub.text_frame.text = "XANES, EXAFS, wavelet transform, and fitting results"
    sub.text_frame.paragraphs[0].font.size = PptPt(16)

    order = [
        ("XANES normalized spectra", "xanes"),
        ("k-space EXAFS comparison", "kspace"),
        ("R-space EXAFS comparison", "rspace"),
        ("Wavelet transform comparison", "wt"),
        ("EXAFS fitting: Au foil (k-space)", "fitk_Au_foil"),
        ("EXAFS fitting: Au foil (R-space)", "fitr_Au_foil"),
        ("EXAFS fitting: SampleA (k-space)", "fitk_SampleA"),
        ("EXAFS fitting: SampleA (R-space)", "fitr_SampleA"),
        ("EXAFS fitting: SampleB (k-space)", "fitk_SampleB"),
        ("EXAFS fitting: SampleB (R-space)", "fitr_SampleB"),
    ]
    for title, key in order:
        add_picture_slide(prs, title, figures[key]["png"], origin_project)

    prs.save(out_path)
    print(f"[OK] PPTX saved: {out_path}")


# -----------------------------------------------------------------------------
# Word report generation
# -----------------------------------------------------------------------------

def set_cell_text(cell, text: str, bold: bool = False):
    cell.text = ""
    p = cell.paragraphs[0]
    r = p.add_run(str(text))
    r.bold = bold
    r.font.size = Pt(8)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def set_table_borders(table):
    tbl = table._tbl
    tblPr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = OxmlElement(f"w:{edge}")
        tag.set(qn("w:val"), "single")
        tag.set(qn("w:sz"), "4")
        tag.set(qn("w:space"), "0")
        tag.set(qn("w:color"), "000000")
        borders.append(tag)
    tblPr.append(borders)


def add_centered_picture(doc: Document, img: Path, width_cm: float):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run()
    r.add_picture(str(img), width=Cm(width_cm))


def add_caption(doc: Document, text: str):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    run.font.size = Pt(9)


def create_word_report(figures: Dict[str, Dict[str, Path]], fitting_csv: Path, out_path: Path) -> None:
    fit_df = pd.read_csv(fitting_csv)

    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(1.8)
    sec.bottom_margin = Cm(1.8)
    sec.left_margin = Cm(1.8)
    sec.right_margin = Cm(1.8)

    styles = doc.styles
    styles["Normal"].font.name = "Arial"
    styles["Normal"]._element.rPr.rFonts.set(qn("w:eastAsia"), "SimSun")
    styles["Normal"].font.size = Pt(10.5)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = title.add_run("X-ray absorption fine structure (XAFS) analysis")
    r.bold = True
    r.font.size = Pt(16)

    p = doc.add_paragraph("Analysis software: Athena and Artemis")
    p.runs[0].bold = True
    p = doc.add_paragraph("Analysis results: ")
    p.runs[0].bold = True

    doc.add_paragraph("1. XANES processing", style=None).runs[0].bold = True
    doc.add_paragraph("EKR space plot provides origin format and raw data, as shown below: ")

    add_centered_picture(doc, figures["xanes"]["png"], 14.0)
    add_centered_picture(doc, figures["kspace"]["png"], 14.0)
    add_centered_picture(doc, figures["rspace"]["png"], 14.0)
    add_caption(doc, "Figure 1. Normalised Au L3-edge X-ray absorption spectra of Au foil, SampleA and SampleB; corresponding Au L3-edge EXAFS shown in k3-weighted k-space and R-space.")

    doc.add_paragraph("Compare peak positions and intensities with the reference. Document any differences and the measurement uncertainty.")

    doc.add_paragraph("2. Wavelet transform").runs[0].bold = True
    add_centered_picture(doc, figures["wt"]["png"], 16.0)
    add_caption(doc, "Figure 2. Wavelet transform of k3-weighted EXAFS signal of Au foil, SampleA and SampleB using Morlet wavelet with κ = 10, σ = 1.")
    doc.add_paragraph("Compare peak positions and intensities with the reference. Document any differences and the measurement uncertainty.")

    doc.add_paragraph("3. EXAFS fitting").runs[0].bold = True
    p = doc.add_paragraph("Table 1. EXAFS fitting parameters at the Au L3-edge for reference material and samples.")
    p.runs[0].italic = True

    cols = ["Sample", "Path", "C.N.(N)", "R(A)", "sigma2(A2)", "dE0(eV)", "R-factor", "S02", "K-range", "R-range"]
    table = doc.add_table(rows=1, cols=len(cols))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(table)
    for j, c in enumerate(cols):
        set_cell_text(table.rows[0].cells[j], c, bold=True)
    for _, row in fit_df[cols].iterrows():
        cells = table.add_row().cells
        for j, c in enumerate(cols):
            set_cell_text(cells[j], row[c])

    doc.add_paragraph(
        "a CN, coordination number; b R, the distance to the neighboring atom; c σ², the Mean Square Relative Displacement (MSRD); "
        "d ΔE0, inner potential correction; R factor indicates the goodness of the fit. "
        "Check constraints, parameter uncertainties and fit quality against the analysis record."
    )

    doc.add_paragraph("R-Fit plot and K-Fit plot provides origin format and raw data: ")
    add_centered_picture(doc, figures["fitk_SampleA"]["png"], 13.5)
    add_caption(doc, "Figure 3. The Au L3-edge EXAFS experimental data and fitting curves of SampleA shown in k3-weighted k-space.")
    add_centered_picture(doc, figures["fitr_SampleA"]["png"], 13.5)
    add_caption(doc, "Figure 4. The Au L3-edge EXAFS experimental data and fitting curves of SampleA shown in R-space magnitude and real-part fitting.")
    add_centered_picture(doc, figures["fitk_SampleB"]["png"], 13.5)
    add_caption(doc, "Figure 5. The Au L3-edge EXAFS experimental data and fitting curves of SampleB shown in k3-weighted k-space.")
    add_centered_picture(doc, figures["fitr_SampleB"]["png"], 13.5)
    add_caption(doc, "Figure 6. The Au L3-edge EXAFS experimental data and fitting curves of SampleB shown in R-space magnitude and real-part fitting.")
    add_centered_picture(doc, figures["fitk_Au_foil"]["png"], 13.5)
    add_caption(doc, "Figure S1. The Au L3-edge EXAFS experimental data and fitting curves of Au foil shown in k3-weighted k-space.")
    add_centered_picture(doc, figures["fitr_Au_foil"]["png"], 13.5)
    add_caption(doc, "Figure S2. The Au L3-edge EXAFS experimental data and fitting curves of Au foil shown in R-space magnitude and real-part fitting.")

    cn68 = fit_df.loc[fit_df["Sample"] == "SampleA", "C.N.(N)"].iloc[0]
    cn69 = fit_df.loc[fit_df["Sample"] == "SampleB", "C.N.(N)"].iloc[0]
    r68 = fit_df.loc[fit_df["Sample"] == "SampleA", "R(A)"].iloc[0]
    r69 = fit_df.loc[fit_df["Sample"] == "SampleB", "R(A)"].iloc[0]
    rf68 = fit_df.loc[fit_df["Sample"] == "SampleA", "R-factor"].iloc[0]
    rf69 = fit_df.loc[fit_df["Sample"] == "SampleB", "R-factor"].iloc[0]

    doc.add_paragraph(
        f"SampleA has a fitted distance of {r68} Å, a coordination number of {cn68} and an R-factor of {rf68}. "
        f"SampleB has a fitted distance of {r69} Å, a coordination number of {cn69} and an R-factor of {rf69}."
    )

    doc.add_paragraph("4. Methods for review").runs[0].bold = True
    doc.add_paragraph(
        "Data reduction, data analysis, and EXAFS fitting were performed and analyzed with the Athena and Artemis programs of the Demeter data analysis packages [1] "
        "that utilizes the FEFF6 program [2] to fit the EXAFS data. The energy was calibrated using the corresponding Au foil, which was simultaneously measured as a reference. "
        "A linear function was subtracted from the pre-edge region, then the edge jump was normalized using Athena software. "
        "The χ(k) data were isolated by subtracting a smooth, third-order polynomial approximating the absorption background of an isolated atom. "
        "The k3-weighted χ(k) data were Fourier transformed after applying a Hanning window function. "
        "For EXAFS modeling, the global amplitude EXAFS parameters (CN, R, σ² and ΔE0) were obtained by nonlinear least-squares fitting of the EXAFS equation to the Fourier-transformed data in R-space using Artemis software. "
        "For wavelet transform analysis, the χ(k) exported from Athena was imported into the Hama Fortran code. The parameters were listed as follows: R range, 0–6 Å; k range, 0–12.0 Å⁻¹; k weight, 3; and Morlet function with κ=10, σ=1 was used as the mother wavelet to provide the overall distribution [3]."
    )

    doc.add_paragraph("5. Suggested XAS references").runs[0].bold = True
    refs = [
        "[1] B. Ravel and M. Newville, ATHENA, ARTEMIS, HEPHAESTUS: data analysis for X-ray absorption spectroscopy using IFEFFIT, Journal of Synchrotron Radiation 12, 537–541 (2005) doi:10.1107/S0909049505012719.",
        "[2] Zabinsky, S. I.; Rehr, J. J.; Ankudinov, A.; Albers, R. C.; Eller, M. J. Multiple-Scattering Calculations of X-ray-Absorption Spectra. Phys. Rev. B 1995, 52 (4), 2995−3009.",
        "[3] Funke, H.; Scheinost, A. C.; Chukalina, M. Wavelet analysis of extended X-ray absorption fine structure data. Physical Review B 2005, 71, 094110.",
    ]
    for ref in refs:
        doc.add_paragraph(ref)

    doc.add_paragraph("Note: ").runs[0].bold = True
    doc.add_paragraph("1, Plots are provided with Origin project files, Adjust formatting as needed, Origin export high-resolution figures. ")
    doc.add_paragraph("2, Observe R space peak positions (X axis R)may differ from tabulated distances, This is expected, because of phase shifts, The table lists fitted distances, slightly larger than R space peak positions.")
    doc.add_paragraph("Regards.")

    doc.save(out_path)
    print(f"[OK] DOCX saved: {out_path}")




def find_word_template(input_dir: Path, output_dir: Path, explicit: str | None) -> Path | None:
    """Find a formatted Word report template to preserve exact layout."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    for base in [input_dir, output_dir, Path.cwd()]:
        candidates.extend([
            base / "Au_XAFS_data_analysis_report_updated.docx",
            base / "Au_XAFS_data_analysis_report_updated(1).docx",
            base / "Au_XAFS_data_analysis_report_template.docx",
            base / "2.XAFS Data analysis report.docx",
        ])
    for p in candidates:
        try:
            if p.exists() and p.is_file():
                return p.resolve()
        except Exception:
            continue
    return None

# -----------------------------------------------------------------------------
# Main pipeline
# -----------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Au XAFS OriginPro-linked PPTX and Word report.")
    parser.add_argument("--input-dir", type=str, default=".", help="Directory containing the XAFS input files.")
    parser.add_argument("--output-dir", type=str, default="xafs_report_output", help="Directory for output files.")
    parser.add_argument("--xanes-min", type=float, default=11900, help="XANES x-axis minimum energy/eV.")
    parser.add_argument("--xanes-max", type=float, default=11980, help="XANES x-axis maximum energy/eV.")
    parser.add_argument("--skip-origin", action="store_true", help="Skip OriginPro import/project generation.")
    parser.add_argument("--word-template", type=str, default=None, help="Optional formatted Word report template to preserve exact report layout.")
    args = parser.parse_args()

    input_dir = Path(args.input_dir).resolve()
    output_dir = ensure_dir(Path(args.output_dir).resolve())
    fig_dir = ensure_dir(output_dir / "figures")

    required = [
        "marked.nor", "marked.chik3", "marked.chir_mag", "wt_marked_MULTIPLE.txt", "fitting-result.csv",
        "Au_foil.k3", "Au_foil.rmag", "Au_foil.rre",
        "SampleA.k3", "SampleA.rmag", "SampleA.rre",
        "SampleB.k3", "SampleB.rmag", "SampleB.rre",
    ]
    # Robustly find input files. The script first searches --input-dir recursively,
    # then stages all files with canonical names into output_dir/_input_cache.
    input_dir = stage_required_inputs(input_dir, output_dir, required)

    set_mpl_style()

    nor = read_ws(input_dir / "marked.nor")
    chik3 = read_ws(input_dir / "marked.chik3")
    chir = read_ws(input_dir / "marked.chir_mag")
    wt = read_ws(input_dir / "wt_marked_MULTIPLE.txt")

    fit_data = {}
    for s in SAMPLES:
        for ext in ["k3", "rmag", "rre"]:
            fit_data[f"{s}.{ext}"] = read_fit_file(input_dir / f"{s}.{ext}")

    figures: Dict[str, Dict[str, Path]] = {}
    figures["xanes"] = plot_xanes(nor, fig_dir, xmin=args.xanes_min, xmax=args.xanes_max)
    figures["kspace"] = plot_kspace(chik3, fig_dir)
    figures["rspace"] = plot_rspace(chir, fig_dir)
    figures["wt"] = plot_wt(wt, fig_dir)
    for s in SAMPLES:
        figures[f"fitk_{s}"] = plot_fit_k(s, fit_data, fig_dir)
        figures[f"fitr_{s}"] = plot_fit_r(s, fit_data, fig_dir)

    # Keep the Python/Matplotlib figures as a permanent first set for safety.
    python_figures = copy.deepcopy(figures)
    origin_figures = copy.deepcopy(figures)

    origin_project = None
    if not args.skip_origin:
        origin_project = import_to_origin(input_dir, output_dir, python_figures)
        if origin_project:
            # Build a second figure set that points to Origin-exported PNGs.
            origin_figures = replace_report_figures_with_origin_exports(copy.deepcopy(figures), output_dir)

    # Always generate the Python-backed PPT/DOCX.
    pptx_python = output_dir / "Au_XAFS_linked_figures_python_preview.pptx"
    docx_python = output_dir / "Au_XAFS_data_analysis_report_python_figures.docx"
    create_pptx(python_figures, origin_project, pptx_python)
    create_word_report(python_figures, input_dir / "fitting-result.csv", docx_python)

    pptx_origin = None
    docx_origin = None
    if origin_project:
        pptx_origin = output_dir / "Au_XAFS_linked_figures_origin_export.pptx"
        docx_origin = output_dir / "Au_XAFS_data_analysis_report_origin_figures.docx"
        create_pptx(origin_figures, origin_project, pptx_origin)
        create_word_report(origin_figures, input_dir / "fitting-result.csv", docx_origin)

    # Generic aliases. The default OriginPro-linked PPT should point to the Origin deck
    # if Origin succeeded; otherwise it falls back to the Python preview deck.
    generic_pptx = output_dir / "Au_XAFS_OriginPro_linked_figures.pptx"
    if pptx_origin and pptx_origin.exists():
        shutil.copy2(pptx_origin, generic_pptx)
    else:
        shutil.copy2(pptx_python, generic_pptx)

    # Preserve approved Word formatting when a template is supplied or auto-detected.
    generic_docx = output_dir / "Au_XAFS_data_analysis_report.docx"
    template_docx = find_word_template(input_dir, output_dir, args.word_template)
    if template_docx:
        shutil.copy2(template_docx, generic_docx)
        print(f"[OK] Generic DOCX copied from formatted template: {template_docx}")
    elif docx_origin and docx_origin.exists():
        shutil.copy2(docx_origin, generic_docx)
    else:
        shutil.copy2(docx_python, generic_docx)

    print("\nDone.")
    print(f"Output directory: {output_dir}")
    print(f"Python figure folder: {fig_dir}")
    print(f"Python DOCX: {docx_python}")
    print(f"Python PPTX: {pptx_python}")
    print(f"Generic DOCX alias: {generic_docx}")
    print(f"Generic PPTX alias: {generic_pptx}")
    if origin_project:
        print(f"Origin project: {origin_project}")
        print(f"Origin-exported figure folder: {output_dir / 'origin_exported_figures'}")
        print(f"Origin DOCX: {docx_origin}")
        print(f"Origin PPTX: {pptx_origin}")
    else:
        print("Origin project: not generated; use --skip-origin or install/configure OriginPro + originpro package.")


if __name__ == "__main__":
    main()
