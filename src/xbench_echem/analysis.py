"""Deterministic electrochemistry QC metrics and pre/post-CP LSV candidate pairing."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .io import EchemRecord


@dataclass(frozen=True, slots=True)
class EchemAnalysisConfig:
    """Explicit analysis parameters — never silently assumes reference or iR state."""

    lsv_probe_potentials_v: tuple[float, ...] = (0.5, 0.6, 0.7, 0.8)
    cp_target_fraction: float = 0.98
    cp_current_unit_confirmed: bool = False
    ir_correction_status: str = "unknown"
    potential_reference: str = ""


def _parse_float(meta: dict[str, str] | Any, key: str) -> float | None:
    try:
        return float(meta[key])
    except (KeyError, TypeError, ValueError):
        return None


def analyze_echem_records(
    records: Sequence[EchemRecord],
    config: EchemAnalysisConfig | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Compute raw potential/current metrics and QC flags without extrapolation."""
    cfg = config or EchemAnalysisConfig()
    metrics: list[dict[str, Any]] = []
    qc_rows: list[dict[str, str]] = []

    for rec in records:
        x = rec.signal.x
        y = rec.signal.data
        meta = rec.metadata
        flags = list(rec.flags)
        row: dict[str, Any] = {
            "id": rec.id,
            "sample": rec.sample,
            "type": rec.method,
            "role": rec.role,
            "n_points": int(y.size),
            "source": rec.source,
        }

        if rec.method == "CP":
            target = _parse_float(meta, "T1 (s)")
            last_t = float(x[-1])
            setpoint = _parse_float(meta, "i1 (V)")
            frac = (last_t / target) if (target is not None and target > 0.0) else None
            if frac is not None and frac < cfg.cp_target_fraction:
                flags.append("CP_SHORTER_THAN_PROGRAMMED")
            if not cfg.cp_current_unit_confirmed:
                flags.append("CP_SETPOINT_UNIT_UNVERIFIED")
            row.update(
                last_time_s=last_t,
                target_time_s=target,
                completion_fraction=frac,
                cp_setpoint_raw=setpoint,
                cp_setpoint_header="i1 (V)",
                first_potential_V=float(y[0]),
                last_potential_V=float(y[-1]),
                delta_potential_V=float(y[-1] - y[0]),
            )
        elif rec.method == "LSV":
            row.update(
                scan_rate_V_s=_parse_float(meta, "Scan Rate (V/s)"),
                comp_R_ohm=_parse_float(meta, "Comp R (ohm)"),
                potential_min_V=float(np.min(x)),
                potential_max_V=float(np.max(x)),
            )
            if cfg.ir_correction_status == "unknown":
                flags.append("IR_STATUS_UNVERIFIED")
            can_interp = not any(
                f in flags for f in ("LSV_NONMONOTONIC", "NONFINITE", "UNPARSED_ROWS")
            )
            if can_interp:
                order = np.argsort(x)
                xs = x[order]
                ys = y[order]
                for probe_v in cfg.lsv_probe_potentials_v:
                    key = f"I_mA_at_{probe_v:g}V"
                    if xs[0] <= probe_v <= xs[-1]:
                        row[key] = float(np.interp(probe_v, xs, ys) * 1000.0)
                    else:
                        row[key] = None
        else:
            obs_seg = int(rec.segments.max()) if rec.segments is not None else 1
            row.update(
                scan_rate_V_s=_parse_float(meta, "Scan Rate (V/s)"),
                observed_segments=obs_seg,
                nominal_segments=_parse_float(meta, "Segment"),
                current_min_A=float(np.min(y)),
                current_max_A=float(np.max(y)),
            )
            if obs_seg % 2 == 1:
                flags.append("CV_LAST_CYCLE_INCOMPLETE")

        if not cfg.potential_reference:
            flags.append("REFERENCE_UNSPECIFIED")

        row["qc_flags"] = " | ".join(flags)
        metrics.append(row)
        for flg in flags:
            qc_rows.append({"id": rec.id, "source": rec.source, "flag": flg})

    return metrics, qc_rows


def pair_pre_post_lsv(
    metrics: Sequence[dict[str, Any]],
    probe_potentials_v: Sequence[float] = (0.5, 0.6, 0.7, 0.8),
) -> list[dict[str, Any]]:
    """Pair all pre-CP and post-CP LSV candidates per sample without silent selection."""
    pairs: list[dict[str, Any]] = []
    samples = sorted({str(m["sample"]) for m in metrics})
    for sample in samples:
        pre_list = [m for m in metrics if m["sample"] == sample and m["role"] == "pre_cp_candidate"]
        post_list = [m for m in metrics if m["sample"] == sample and m["role"] == "post_cp"]
        for pre in pre_list:
            for post in post_list:
                for probe_v in probe_potentials_v:
                    key = f"I_mA_at_{probe_v:g}V"
                    pre_i = pre.get(key)
                    post_i = post.get(key)
                    delta = (
                        float(post_i - pre_i)
                        if (pre_i is not None and post_i is not None)
                        else None
                    )
                    pairs.append(
                        {
                            "sample": sample,
                            "pre_id": pre["id"],
                            "post_id": post["id"],
                            "potential_V": float(probe_v),
                            "pre_mA": pre_i,
                            "post_mA": post_i,
                            "delta_mA": delta,
                            "status": "filename_candidate_pair_unverified",
                        }
                    )
    return pairs
