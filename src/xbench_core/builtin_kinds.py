"""The techniques XBench started with, registered the way any plugin would.

XAS (Athena/Artemis exports), XRD/ND (TOPAS exports) and total scattering
(PDFgetX3 / PDFgui files).  Keeping them here rather than hard-coded in
:mod:`xbench_core.kinds` is what proves the registry is enough on its own: if
these three can live behind :func:`register_kind`, so can XPS or UV-vis.

Registration order is the iteration order of :class:`DataKind`, which the GUI
and some tests rely on — append new kinds, do not reorder.
"""

from __future__ import annotations

from .kinds import register_kind, register_technique

__all__ = ["register"]


def register() -> None:
    xas = register_technique("XAS", "XAS")
    xrd = register_technique("XRD", "XRD")
    register_technique("ND", "ND")      # XRD kinds re-labelled by TOPAS method
    total = register_technique("TOTAL_SCATTERING", "TotalScattering")

    # --- total scattering / diffraction ---
    register_kind(
        name="XYE", value="xye", technique=xrd, x_axis="two_theta",
        y_label="Intensity (a.u.)", min_columns=3,
        column_names=("two_theta", "intensity", "sigma"),
        description="Diffraction pattern with per-point uncertainty.",
        suffixes=(".xye",),
    )
    register_kind(
        name="IQ", value="iq", technique=total, x_axis="q",
        y_label="I(Q)", min_columns=2, column_names=("q", "iq"),
        qmax_relevant=True, suffixes=(".iq",),
    )
    register_kind(
        name="SQ", value="sq", technique=total, x_axis="q",
        y_label="S(Q)", min_columns=2, column_names=("q", "sq"),
        reference_line=1.0, qmax_relevant=True, suffixes=(".sq",),
    )
    register_kind(
        name="FQ", value="fq", technique=total, x_axis="q",
        y_label="F(Q) (Å⁻¹)", min_columns=2, column_names=("q", "fq"),
        reference_line=0.0, qmax_relevant=True, suffixes=(".fq",),
    )
    register_kind(
        name="GR", value="gr", technique=total, x_axis="r",
        y_label="G(r) (Å⁻²)", min_columns=2, column_names=("r", "gr"),
        reference_line=0.0, qmax_relevant=True, suffixes=(".gr",),
    )
    register_kind(
        name="GR_LORCH", value="lorch.gr", technique=total, x_axis="r",
        y_label="G(r) (Å⁻²)", min_columns=2, column_names=("r", "gr"),
        reference_line=0.0, qmax_relevant=True,
        description="Lorch-modified G(r); broader peaks by construction — the "
                    "modification must be stated on the plot, not only in the "
                    "file suffix.",
        suffixes=(".lorch.gr",),
    )
    register_kind(
        name="FGR", value="fgr", technique=total, x_axis="r",
        y_label="G(r) (Å⁻²)", min_columns=4, exact_columns=4,
        column_names=("r", "gcalc", "gobs", "gdiff"),
        reference_line=0.0, qmax_relevant=True,
        description="PDFgui fit export; the four-column order is a hard contract.",
        suffixes=(".fgr",),
    )
    register_kind(
        name="XY_PROFILE", value="xy", technique=xrd, x_axis="two_theta",
        y_label="Intensity (a.u.)", min_columns=2,
        column_names=("two_theta", "intensity"),
        description="TOPAS X_Yobs profile export.",
        suffixes=(".xy",),
    )
    register_kind(
        name="HKL_TICKS", value="hkl", technique=xrd, x_axis="two_theta",
        y_label="", min_columns=7,
        column_names=("h", "k", "l", "m", "d", "two_theta", "intensity"),
        description="TOPAS reflection list; drawn as one tick row per phase.",
        filename_patterns=("*_hklm_d_th2_ip.txt",),
    )

    # --- X-ray absorption ---
    register_kind(
        name="MU_NORM", value="nor", technique=xas, x_axis="energy",
        y_label="Normalised μ(E)", min_columns=2, suffixes=(".nor",),
    )
    register_kind(
        name="MU_DERIV", value="nder", technique=xas, x_axis="energy",
        y_label="dμ/dE", min_columns=2, suffixes=(".nder",),
    )
    register_kind(
        name="CHI_K", value="chik3", technique=xas, x_axis="k",
        y_label="k³·χ(k) (Å⁻³)", min_columns=2,
        description="Athena .chik3 is ALREADY k³-weighted; do not re-weight.",
        suffixes=(".chik3", ".k3"),
    )
    register_kind(
        name="CHI_R_MAG", value="chir_mag", technique=xas, x_axis="r",
        y_label="|χ(R)| (Å⁻⁴)", min_columns=2, suffixes=(".chir_mag", ".rmag"),
    )
    register_kind(
        name="CHI_R_RE", value="chir_re", technique=xas, x_axis="r",
        y_label="Re[χ(R)] (Å⁻⁴)", min_columns=2, suffixes=(".chir_re", ".rre"),
    )
    register_kind(
        name="WAVELET", value="wavelet", technique=xas, x_axis="k",
        y_label="R (Å)", min_columns=3,
        description="Wavelet transform magnitude on a k–R grid.",
        filename_patterns=("wt_marked_multiple.txt",),
    )
    register_kind(
        name="LCF", value="lcf", technique=xas, x_axis="energy",
        y_label="Normalised μ(E)", min_columns=3,
        description="Athena linear-combination fit: energy, data, fit, components.",
        suffixes=(".lcf",),
    )
