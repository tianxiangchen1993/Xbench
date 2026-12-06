"""Open-registry registration and CHI potentiostat content sniffers."""

from __future__ import annotations

import re
from pathlib import Path

from xbench_core.kinds import DataKind, register_kind, register_sniffer, register_technique
from xbench_core.units import register_axis

from .steps import register_steps

POTENTIAL_AXIS = "potential"
TIME_AXIS = "time_s"

ECHEM_TECHNIQUE_NAME = "ECHEM"
ECHEM_TECHNIQUE_VALUE = "Electrochemistry"

ECHEM_CV_VALUE = "echem.cv"
ECHEM_LSV_VALUE = "echem.lsv"
ECHEM_CP_VALUE = "echem.cp"

_NUM_ROW_RE = re.compile(
    r"^\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*,\s*"
    r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*$"
)


def _sniff_chi_header(head: str, expected_title: str, expected_cols: str) -> float:
    if not head or "\x00" in head:
        return 0.0
    lines = [ln.strip() for ln in head.lstrip("\ufeff").splitlines() if ln.strip()]
    if len(lines) < 4:
        return 0.0
    # CHI exports place timestamp on line 0 and technique title on line 1 (or early header).
    top_titles = lines[:5]
    if expected_title not in top_titles:
        return 0.0
    try:
        col_idx = next(i for i, ln in enumerate(lines[:40]) if ln == expected_cols)
    except StopIteration:
        return 0.0
    data_lines = lines[col_idx + 1 : col_idx + 8]
    if not data_lines:
        return 0.0
    numeric_hits = sum(1 for ln in data_lines if _NUM_ROW_RE.fullmatch(ln) is not None)
    if numeric_hits == 0:
        return 0.0
    has_chi_model = any(ln.startswith("Instrument Model:") for ln in lines[:col_idx])
    return 0.96 if has_chi_model else 0.90


def sniff_chi_cv(_path: Path, head: str) -> float:
    """Identify CHI Cyclic Voltammetry ASCII exports."""
    return _sniff_chi_header(head, "Cyclic Voltammetry", "Potential/V, Current/A")


def sniff_chi_lsv(_path: Path, head: str) -> float:
    """Identify CHI Linear Sweep Voltammetry ASCII exports."""
    return _sniff_chi_header(head, "Linear Sweep Voltammetry", "Potential/V, Current/A")


def sniff_chi_cp(_path: Path, head: str) -> float:
    """Identify CHI Multi-Current Steps / Chronopotentiometry ASCII exports."""
    score = _sniff_chi_header(head, "Multi-Current Steps", "Time/sec, Potential/V")
    if score > 0.0:
        return score
    return _sniff_chi_header(head, "Chronopotentiometry", "Time/sec, Potential/V")


def register() -> tuple[DataKind, DataKind, DataKind]:
    """Register Electrochemistry axes, technique, kinds, sniffers, and Signal steps."""
    register_axis(POTENTIAL_AXIS, "E", "V")
    register_axis(TIME_AXIS, "t", "s")
    tech = register_technique(ECHEM_TECHNIQUE_NAME, ECHEM_TECHNIQUE_VALUE)

    cv_kind = register_kind(
        name="ECHEM_CV",
        value=ECHEM_CV_VALUE,
        technique=tech,
        x_axis=POTENTIAL_AXIS,
        y_label="Current (A)",
        min_columns=2,
        column_names=("potential_V", "current_A"),
        description="Cyclic voltammetry (CV) sweep curve",
        suffixes=(".echem_cv", ".cv.echem"),
    )
    lsv_kind = register_kind(
        name="ECHEM_LSV",
        value=ECHEM_LSV_VALUE,
        technique=tech,
        x_axis=POTENTIAL_AXIS,
        y_label="Current (A)",
        min_columns=2,
        column_names=("potential_V", "current_A"),
        description="Linear sweep voltammetry (LSV) polarization curve",
        suffixes=(".echem_lsv", ".lsv.echem"),
    )
    cp_kind = register_kind(
        name="ECHEM_CP",
        value=ECHEM_CP_VALUE,
        technique=tech,
        x_axis=TIME_AXIS,
        y_label="Potential (V)",
        min_columns=2,
        column_names=("time_s", "potential_V"),
        description="Chronopotentiometry / multi-current steps (CP) curve",
        suffixes=(".echem_cp", ".cp.echem"),
    )

    register_sniffer(cv_kind, (".txt", ".csv"), sniff_chi_cv)
    register_sniffer(lsv_kind, (".txt", ".csv"), sniff_chi_lsv)
    register_sniffer(cp_kind, (".txt", ".csv"), sniff_chi_cp)
    register_steps()
    return cv_kind, lsv_kind, cp_kind
