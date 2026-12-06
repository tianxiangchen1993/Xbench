"""Electrochemistry plugin for XBench (CHI CV/LSV/CP ingestion, QC, and Signal steps)."""

from __future__ import annotations

from .analysis import EchemAnalysisConfig, analyze_echem_records, pair_pre_post_lsv
from .io import EchemLoadFailure, EchemRecord, load_chi_signal, parse_chi_text, scan_chi_source
from .plugin import (
    ECHEM_CP_VALUE,
    ECHEM_CV_VALUE,
    ECHEM_LSV_VALUE,
    ECHEM_TECHNIQUE_NAME,
    ECHEM_TECHNIQUE_VALUE,
    POTENTIAL_AXIS,
    TIME_AXIS,
    register,
    sniff_chi_cp,
    sniff_chi_cv,
    sniff_chi_lsv,
)
from .steps import echem_current_density, echem_ir_compensate, echem_to_rhe, register_steps

__all__ = [
    "ECHEM_CP_VALUE",
    "ECHEM_CV_VALUE",
    "ECHEM_LSV_VALUE",
    "ECHEM_TECHNIQUE_NAME",
    "ECHEM_TECHNIQUE_VALUE",
    "EchemAnalysisConfig",
    "EchemLoadFailure",
    "EchemRecord",
    "POTENTIAL_AXIS",
    "TIME_AXIS",
    "analyze_echem_records",
    "echem_current_density",
    "echem_ir_compensate",
    "echem_to_rhe",
    "load_chi_signal",
    "pair_pre_post_lsv",
    "parse_chi_text",
    "register",
    "register_steps",
    "scan_chi_source",
    "sniff_chi_cp",
    "sniff_chi_cv",
    "sniff_chi_lsv",
]
