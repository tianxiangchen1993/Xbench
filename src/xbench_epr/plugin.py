"""Open-registry registration and ASCII sniffer for cw-EPR spectroscopy."""

from __future__ import annotations

import re
from pathlib import Path

from xbench_core.kinds import DataKind, register_kind, register_sniffer, register_technique
from xbench_core.units import register_axis

# CODATA 2018 exact Planck constant (J*s) and Bohr magneton (J/T)
PLANCK_H = 6.62607015e-34
BOHR_MAGNETON = 9.2740100783e-24

FIELD_AXIS = "magnetic_field"
GFACTOR_AXIS = "g_factor"
TEMPERATURE_AXIS = "temperature_k"

EPR_TECHNIQUE_NAME = "EPR"
EPR_TECHNIQUE_VALUE = "EPR"

EPR_CW_VALUE = "epr.cw"
EPR_CW_2D_VALUE = "epr.cw2d"

_EPR_HEADER_RE = re.compile(
    r"(magnetic\s*field|field\s*\[?\s*(?:g|gauss|mt)\s*\]?|b0\s*\(\s*(?:g|mt)\s*\)|g[-_\s]*factor)",
    re.IGNORECASE,
)


def sniff_epr_ascii(_path: Path, head: str) -> float:
    """Recognize Bruker/Xepr ASCII cw-EPR exports without colliding with other techniques."""
    if not head or "\x00" in head:
        return 0.0
    lines = [ln.strip() for ln in head.lstrip("\ufeff").splitlines() if ln.strip()]
    if len(lines) < 5:
        return 0.0
    header_zone = "\n".join(lines[:10])
    if not _EPR_HEADER_RE.search(header_zone):
        return 0.0
    # Reject XRD / XAS / XPS / CHI potentiostat headers explicitly
    lowered = header_zone.lower()
    if any(
        tok in lowered
        for tok in (
            "2theta",
            "binding energy",
            "kinetic energy",
            "cyclic voltammetry",
            "linear sweep voltammetry",
        )
    ):
        return 0.0

    numeric_rows = 0
    for ln in lines[1:20]:
        if ln.startswith(("#", "*", "%", ";")):
            continue
        parts = re.split(r"[\s,;]+", ln)
        if len(parts) < 2:
            continue
        try:
            vals = [float(tok) for tok in parts]
        except ValueError:
            continue
        if all(vals[i] == vals[i] for i in range(len(vals))):
            numeric_rows += 1
    return 0.92 if numeric_rows >= 3 else 0.0


def register() -> tuple[DataKind, DataKind]:
    """Register EPR axes, technique, 1D/2D cw-EPR kinds, sniffers, and Signal steps."""
    register_axis(FIELD_AXIS, "B", "mT")
    register_axis(GFACTOR_AXIS, "g", "")
    register_axis(TEMPERATURE_AXIS, "T", "K")
    tech = register_technique(EPR_TECHNIQUE_NAME, EPR_TECHNIQUE_VALUE)

    cw_kind = register_kind(
        name="EPR_CW",
        value=EPR_CW_VALUE,
        technique=tech,
        x_axis=FIELD_AXIS,
        y_label="dχ''/dB (arb. u.)",
        min_columns=2,
        column_names=("field_mT", "intensity"),
        description="Continuous-wave EPR first-derivative spectrum",
        suffixes=(".dta", ".epr"),
    )
    cw2d_kind = register_kind(
        name="EPR_CW_2D",
        value=EPR_CW_2D_VALUE,
        technique=tech,
        x_axis=FIELD_AXIS,
        y_label="dχ''/dB (arb. u.)",
        min_columns=2,
        description="2-D continuous-wave EPR series (e.g. variable temperature / time)",
        suffixes=(".epr2d",),
    )
    register_sniffer(cw_kind, (".txt", ".asc", ".dat", ".csv"), sniff_epr_ascii)
    from .steps import register_steps

    register_steps()
    return cw_kind, cw2d_kind
