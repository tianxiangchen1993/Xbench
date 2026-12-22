"""Single source of truth for plot ranges, colours, and axis labels.

Three renderers draw the same data: the exported matplotlib figures
(:mod:`xafs_software.plots`), the in-app preview
(:mod:`xafs_software.gui.preview`), and the OriginPro export
(:mod:`xafs_software.origin_project`).  Every value that decides how a curve
looks -- axis ranges, tick spacing, colours, k-weight labels -- lives here so
that the three cannot drift apart.  Nothing in this module imports matplotlib
or originpro, so both sides can use it freely.
"""

from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any, Iterable


# --- axis ranges -----------------------------------------------------------
# Defaults; ``config.plots.k_range`` / ``r_range`` override them, and the
# ``wt_*`` keys override those again for the wavelet maps only.
DEFAULT_K_RANGE = (0.0, 12.0)
DEFAULT_R_RANGE = (0.0, 4.0)
K_TICK_STEP = 2.0
R_TICK_STEP = 1.0


def valid_range(start: Any, end: Any) -> tuple[float, float] | None:
    """Return ``(lower, upper)`` when both parse and ``lower < upper``."""
    try:
        lower = float(start)
        upper = float(end)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(lower) or not math.isfinite(upper) or lower >= upper:
        return None
    return lower, upper


def value_range(
    plot_config: dict[str, Any] | None,
    range_key: str,
    specific_min_key: str,
    specific_max_key: str,
    default: tuple[float, float],
) -> tuple[float, float]:
    """Resolve a range from *plot_config*, most specific key first.

    ``specific_min_key`` / ``specific_max_key`` is the per-plot override
    (``wt_r_min`` / ``wt_r_max``) and always wins when both parse, because it
    names one plot.  ``range_key`` is the shared two-element form
    (``r_range: [0, 4]``) that every plot of that axis follows otherwise.
    """
    config = plot_config or {}
    if specific_min_key in config or specific_max_key in config:
        specific = valid_range(
            config.get(specific_min_key, default[0]), config.get(specific_max_key, default[1])
        )
        if specific is not None:
            return specific

    values = config.get(range_key)
    if isinstance(values, (list, tuple)) and len(values) == 2:
        shared = valid_range(values[0], values[1])
        if shared is not None:
            return shared

    return default


def k_range(plot_config: dict[str, Any] | None) -> tuple[float, float]:
    """k axis range for k-space, fit-in-k, and overview plots."""
    return value_range(plot_config, "k_range", "k_min", "k_max", DEFAULT_K_RANGE)


def r_range(plot_config: dict[str, Any] | None) -> tuple[float, float]:
    """R axis range for R-space, fit-in-R, and overview plots."""
    return value_range(plot_config, "r_range", "r_min", "r_max", DEFAULT_R_RANGE)


def wt_k_range(plot_config: dict[str, Any] | None) -> tuple[float, float]:
    """k axis range for wavelet maps; ``wt_k_min``/``wt_k_max`` override."""
    return value_range(plot_config, "k_range", "wt_k_min", "wt_k_max", DEFAULT_K_RANGE)


def wt_r_range(plot_config: dict[str, Any] | None) -> tuple[float, float]:
    """R axis range for wavelet maps; ``wt_r_min``/``wt_r_max`` override."""
    return value_range(plot_config, "r_range", "wt_r_min", "wt_r_max", DEFAULT_R_RANGE)


def range_ticks(start: float, end: float, step: float) -> list[float]:
    """Tick positions covering ``[start, end]`` on a *step* grid."""
    first = math.ceil(start / step) * step
    ticks: list[float] = []
    value = first
    while value <= end + step * 0.5:
        ticks.append(round(value, 10))
        value += step
    if ticks:
        return ticks
    return [start, (start + end) / 2.0, end]


# --- k weighting -----------------------------------------------------------
# Athena and Artemis both write the k weight into the file name: Athena as
# ``marked.chik2`` / ``marked.chik3``, Artemis fit exports as ``sample.k2`` /
# ``sample.k3`` in k-space and ``sample-k2.rmag`` / ``sample-k2.rre`` for the
# R-space transforms of a k2-weighted fit (the unmarked ``sample.rmag`` is
# then the k3 one).  The file name is authoritative wherever it encodes a
# weight; ``config.plots.k_weight`` is only the fallback for files that do
# not say (unmarked ``.rmag`` / ``.chir_mag``, wavelet tables).
DEFAULT_K_WEIGHT = 3

EXTENSION_K_WEIGHTS: dict[str, int] = {
    ".chi": 0,
    ".chik": 1,
    ".chik1": 1,
    ".chik2": 2,
    ".chik3": 3,
    ".k1": 1,
    ".k2": 2,
    ".k3": 3,
}

# ``sample-k2`` / ``sample_k2`` / ``sample.k2`` at the end of a file stem.
_STEM_K_WEIGHT = re.compile(r"[-_.]k([0-3])$", re.IGNORECASE)


def explicit_k_weight(path: str | Path | None) -> int | None:
    """k weight encoded in *path*'s name, or ``None`` when it does not say."""
    if path is None:
        return None
    candidate = Path(path)
    weight = EXTENSION_K_WEIGHTS.get(candidate.suffix.lower())
    if weight is not None:
        return weight
    match = _STEM_K_WEIGHT.search(candidate.stem)
    return int(match.group(1)) if match else None


def strip_k_weight_marker(stem: str) -> tuple[str, int | None]:
    """Split a trailing ``-k2`` style marker off a file stem.

    ``Sample0-1-k2`` -> ``("Sample0-1", 2)``; a stem without a marker is returned
    unchanged with ``None``.
    """
    match = _STEM_K_WEIGHT.search(stem)
    if not match:
        return stem, None
    return stem[: match.start()], int(match.group(1))


def configured_k_weight(plot_config: dict[str, Any] | None) -> int:
    """The fallback k weight from *plot_config* (default k3)."""
    try:
        configured = int((plot_config or {}).get("k_weight", DEFAULT_K_WEIGHT))
    except (TypeError, ValueError):
        return DEFAULT_K_WEIGHT
    return configured if 0 <= configured <= 6 else DEFAULT_K_WEIGHT


def k_weight(plot_config: dict[str, Any] | None, path: str | Path | None = None) -> int:
    """k weight for *path*, from its name, else from *plot_config*."""
    weight = explicit_k_weight(path)
    if weight is not None:
        return weight
    return configured_k_weight(plot_config)


# --- axis labels -----------------------------------------------------------
# Two flavours of the same label: "mathtext" for matplotlib (the exported
# figures and the in-app preview) and "origin" for Origin's own escape syntax
# (\+( ) for superscripts, \g(c) for chi).
MATHTEXT = "mathtext"
ORIGIN = "origin"

ENERGY_LABEL = {MATHTEXT: "Energy (eV)", ORIGIN: "Energy (eV)"}
XANES_Y_LABEL = {
    MATHTEXT: "Normalised Absorbance (a.u.)",
    ORIGIN: "Normalised Absorbance (a.u.)",
}
DERIVATIVE_Y_LABEL = {
    MATHTEXT: "Derivated Normalised Absorbance (a.u.)",
    ORIGIN: "Derivated Normalised Absorbance (a.u.)",
}


def k_axis_label(flavour: str = MATHTEXT) -> str:
    if flavour == ORIGIN:
        return r"Wavenumber (Å\+(-1))"
    return r"k (Å$^{-1}$)"


def r_axis_label(flavour: str = MATHTEXT) -> str:
    return "R (Å)"


def kchi_label(weight: int, flavour: str = MATHTEXT) -> str:
    """y label for k^n chi(k); the units are A^-n.

    Unweighted chi(k) is dimensionless, so it gets neither prefix nor unit.
    """
    if weight <= 0:
        return r"\g(c)(k)" if flavour == ORIGIN else r"$\chi$(k)"
    if flavour == ORIGIN:
        return rf"k\+({weight})\g(c)(k) (Å\+(-{weight}))"
    return rf"k$^{{{weight}}}$$\chi$(k) (Å$^{{-{weight}}}$)"


def chir_magnitude_label(weight: int, flavour: str = MATHTEXT) -> str:
    """y label for |chi(R)| from a k^n-weighted transform; units A^-(n+1)."""
    power = weight + 1
    if flavour == ORIGIN:
        return rf"|\g(c)(R)| (Å\+(-{power}))"
    return rf"|$\chi$(R)| (Å$^{{-{power}}}$)"


def chir_real_label(weight: int, flavour: str = MATHTEXT) -> str:
    power = weight + 1
    if flavour == ORIGIN:
        return rf"Re[\g(c)(R)] (Å\+(-{power}))"
    return rf"Re[$\chi$(R)] (Å$^{{-{power}}}$)"


def chir_transform_label(weight: int, flavour: str = MATHTEXT) -> str:
    """y label for a combined magnitude/real fit-in-R figure."""
    power = weight + 1
    if flavour == ORIGIN:
        return rf"FT[\g(c)(R)] (Å\+(-{power}))"
    return rf"FT[$\chi$(R)] (Å$^{{-{power}}}$)"


# --- colours ---------------------------------------------------------------
# matplotlib's "Paired" palette, matching the reference Origin project
# (Cufoil light blue, Cu2O blue, CuO light green, CuPc green, ...).  Both the
# exported figures and the Origin export cycle through it in the same order so
# curve N is the same colour in both.
LINE_PALETTE = [
    "#A6CEE3",
    "#1F78B4",
    "#B2DF8A",
    "#33A02C",
    "#FB9A99",
    "#E31A1C",
    "#FDBF6F",
    "#FF7F00",
    "#CAB2D6",
    "#6A3D9A",
    "#FFFF99",
    "#B15928",
]
# Default fit colours everywhere (wiki originpro-code-rules.md and
# plotting-style.md): obs red open circles, calc blue, diff grey.
DATA_COLOR = "#D62728"
FIT_COLOR = "#1F77B4"
RESIDUAL_COLOR = "#7F7F7F"
LINE_WIDTH = 2.0


def color_for_index(index: int) -> str:
    """Colour for the *index*-th curve of a group."""
    return LINE_PALETTE[index % len(LINE_PALETTE)]


def colors_for(labels: Iterable[Any]) -> list[str]:
    return [color_for_index(index) for index, _label in enumerate(labels)]
