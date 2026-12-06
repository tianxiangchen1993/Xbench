"""Bruker BES3T (.DTA/.DSC/.YGF) and ASCII cw-EPR loaders (pure NumPy)."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.provenance import Provenance
from xbench_core.signals import Axis, Signal

from .plugin import (
    BOHR_MAGNETON,
    EPR_CW_2D_VALUE,
    EPR_CW_VALUE,
    FIELD_AXIS,
    PLANCK_H,
    TEMPERATURE_AXIS,
    register,
)

_IRFMT_MAP: dict[str, str] = {
    "D": "f8",
    "F": "f4",
    "I": "i4",
    "S": "i2",
    "C": "i1",
}


def parse_bruker_dsc(text: str) -> dict[str, Any]:
    """Parse Bruker BES3T `.DSC` parameter file (`#DESC`, `#SPL`, `#DSL`)."""
    params: dict[str, Any] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("*", "#", ".")):
            continue
        # Strip inline comment starting with *
        if "//" in line:
            line = line.split("//", 1)[0].strip()
        parts = re.split(r"\s+", line, maxsplit=1)
        if len(parts) == 1:
            continue
        key, val_raw = parts[0], parts[1].strip()
        if val_raw.startswith("'") and val_raw.endswith("'") and len(val_raw) >= 2:
            params[key] = val_raw[1:-1]
            continue
        try:
            if any(c in val_raw for c in (".", "e", "E")):
                params[key] = float(val_raw)
            else:
                params[key] = int(val_raw)
        except ValueError:
            # Handle unit-bearing DSL lines like "FrequencyMon 9.425314 GHz"
            num_match = re.match(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s+(\S+)$", val_raw)
            if num_match:
                params[key] = float(num_match.group(1))
                params[f"{key}_unit"] = num_match.group(2)
            else:
                params[key] = val_raw
    return params


def _field_axis_to_mt(values: np.ndarray, xuni: str) -> np.ndarray:
    """Convert field axis to mT exactly once (preserving g-factor accuracy)."""
    unit_clean = xuni.strip().lower()
    if unit_clean in ("g", "gauss"):
        return values / 10.0
    if unit_clean == "t":
        return values * 1000.0
    if unit_clean == "mt":
        return values
    # Fallback heuristic for unlabelled Bruker Gauss axes (typically 1000–5000 G)
    if values.size > 0 and float(np.max(np.abs(values))) > 800.0:
        return values / 10.0
    return values


def _companion_case_insensitive(base_path: Path, suffix: str) -> Path | None:
    for cand in (base_path.with_suffix(suffix), base_path.with_suffix(suffix.upper()), base_path.with_suffix(suffix.lower())):
        if cand.is_file():
            return cand
    return None


def load_bruker_bes3t(
    dta_path: Path | str,
    *,
    dsc_path: Path | str | None = None,
    fallback_range_mt: tuple[float, float] | None = None,
    fallback_mw_freq_ghz: float | None = None,
) -> Signal:
    """Load a 1-D or 2-D Bruker BES3T `.DTA` spectrum into an XBench :class:`Signal`."""
    register()
    p_dta = Path(dta_path)
    if not p_dta.is_file():
        raise DataFormatError(f"{p_dta}: .DTA file does not exist")

    p_dsc = Path(dsc_path) if dsc_path is not None else _companion_case_insensitive(p_dta, ".DSC")
    dsc: dict[str, Any] = {}
    if p_dsc is not None and p_dsc.is_file():
        dsc = parse_bruker_dsc(p_dsc.read_text(encoding="utf-8", errors="replace"))
    elif fallback_range_mt is None:
        raise DataFormatError(
            f"{p_dta.name}: companion .DSC file is missing and no fallback_range_mt was provided"
        )

    endian = "<" if str(dsc.get("BSEQ", "BIG")).upper().startswith("LIT") else ">"
    fmt_code = _IRFMT_MAP.get(str(dsc.get("IRFMT", "D")).upper(), "f8")
    dtype = np.dtype(f"{endian}{fmt_code}")

    raw_bytes = p_dta.read_bytes()
    if len(raw_bytes) == 0 or len(raw_bytes) % dtype.itemsize != 0:
        raise DataFormatError(
            f"{p_dta.name}: byte length {len(raw_bytes)} is not a positive multiple of {dtype.itemsize}"
        )
    raw = np.frombuffer(raw_bytes, dtype=dtype).astype(float)

    ikkf = str(dsc.get("IKKF", "REAL")).upper()
    if "CPLX" in ikkf:
        if raw.size % 2 != 0:
            raise DataFormatError(f"{p_dta.name}: complex IKKF requires an even value count")
        raw = raw[0::2]  # take real (in-phase absorption derivative) channel

    if dsc:
        xpts = int(dsc.get("XPTS", raw.size))
        ypts = int(dsc.get("YPTS", 1))
        xmin = float(dsc.get("XMIN", 0.0))
        xwid = float(dsc.get("XWID", float(max(xpts - 1, 1))))
        xuni = str(dsc.get("XUNI", "G"))
        b_raw = np.linspace(xmin, xmin + xwid, xpts)
        b_mt = _field_axis_to_mt(b_raw, xuni)
    else:
        assert fallback_range_mt is not None
        xpts = int(raw.size)
        ypts = 1
        b_mt = np.linspace(float(fallback_range_mt[0]), float(fallback_range_mt[1]), xpts)

    mwfq_hz = float(dsc["MWFQ"]) if "MWFQ" in dsc else (
        float(fallback_mw_freq_ghz) * 1e9 if fallback_mw_freq_ghz is not None else math.nan
    )
    mw_freq_ghz = mwfq_hz * 1e-9 if math.isfinite(mwfq_hz) else None

    norm_meta: dict[str, Any] = {
        "sample_id": str(dsc.get("TITL") or p_dta.stem),
        "technique": "EPR",
        "mw_freq_ghz": mw_freq_ghz,
        "mw_power_w": float(dsc["MWPW"]) if "MWPW" in dsc else None,
        "n_scans": int(dsc["AVGS"]) if "AVGS" in dsc else None,
        "mod_amp_mt": float(dsc["B0MA"]) * 1e3 if "B0MA" in dsc else None,
        "temperature_k": float(dsc["STMP"]) if "STMP" in dsc else None,
        "harmonic": int(dsc.get("RCHM", 1)),
    }

    prov = Provenance.of_file(p_dta)
    if ypts > 1:
        expected = ypts * xpts
        if raw.size != expected:
            raise DataFormatError(
                f"{p_dta.name}: expected YPTS*XPTS = {expected} points, got {raw.size}"
            )
        data_2d = raw.reshape((ypts, xpts))
        p_ygf = _companion_case_insensitive(p_dta, ".YGF")
        if p_ygf is not None and p_ygf.stat().st_size == ypts * dtype.itemsize:
            y_vals = np.frombuffer(p_ygf.read_bytes(), dtype=dtype).astype(float)
        elif "YMIN" in dsc and "YWID" in dsc:
            y_vals = np.linspace(
                float(dsc["YMIN"]), float(dsc["YMIN"]) + float(dsc["YWID"]), ypts
            )
        else:
            y_vals = np.arange(ypts, dtype=float)
        y_unit = str(dsc.get("YUNI", "K")).strip()
        y_axis_name = TEMPERATURE_AXIS if y_unit.upper() == "K" else "slice_index"
        return Signal(
            data=data_2d,
            axes=(Axis(y_axis_name, y_vals, y_unit), Axis(FIELD_AXIS, b_mt, "mT")),
            kind=DataKind(EPR_CW_2D_VALUE),
            quantity="dχ''/dB",
            unit="",
            metadata=norm_meta,
            original_metadata=dsc,
            provenance=prov,
        )

    if raw.size != xpts:
        raise DataFormatError(f"{p_dta.name}: expected XPTS={xpts} points, got {raw.size}")
    return Signal(
        data=raw,
        axes=(Axis(FIELD_AXIS, b_mt, "mT"),),
        kind=DataKind(EPR_CW_VALUE),
        quantity="dχ''/dB",
        unit="",
        metadata=norm_meta,
        original_metadata=dsc,
        provenance=prov,
    )


def load_epr_ascii(
    path: Path | str,
    *,
    gfactor_path: Path | str | None = None,
    mw_freq_ghz: float | None = None,
) -> Signal:
    """Load a 1-D or 2-D Bruker ASCII cw-EPR table into an XBench :class:`Signal`."""
    register()
    p = Path(path)
    lines = p.read_text(encoding="utf-8-sig", errors="replace").splitlines()

    header_text = "\n".join(lines[:10])
    rows: list[list[float]] = []
    expected_cols: int | None = None
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith(("#", "*", "%", ";")):
            continue
        tokens = [t for t in re.split(r"[\s,;]+", s) if t]
        try:
            vals = [float(t) for t in tokens]
        except ValueError:
            if not rows:
                continue
            raise DataFormatError(f"{p.name}: unparseable numeric row {s!r}") from None
        if any(not math.isfinite(v) for v in vals):
            continue
        if expected_cols is None:
            expected_cols = len(vals)
        elif len(vals) != expected_cols:
            raise DataFormatError(
                f"{p.name}: ragged row width {len(vals)} != {expected_cols}"
            )
        rows.append(vals)

    if not rows or expected_cols is None or expected_cols < 2:
        raise DataFormatError(f"{p.name}: fewer than 2 numeric columns in EPR ASCII export")

    mat = np.asarray(rows, dtype=float)
    unit_hint = "mT" if re.search(r"\bmt\b", header_text, re.IGNORECASE) else ""

    # Bruker 1-D ASCII exports are either [Field, Intensity] or [Index, Field, Intensity]
    # Bruker 2-D ASCII exports are [Index, Field, Temp/Slice, Intensity]
    if expected_cols == 2:
        b_raw, y_1d = mat[:, 0], mat[:, 1]
        b_mt = _field_axis_to_mt(b_raw, unit_hint)
        data: np.ndarray = y_1d
        axes: tuple[Axis, ...] = (Axis(FIELD_AXIS, b_mt, "mT"),)
        kind = DataKind(EPR_CW_VALUE)
    elif expected_cols == 3:
        b_raw, y_1d = mat[:, 1], mat[:, 2]
        b_mt = _field_axis_to_mt(b_raw, unit_hint)
        data = y_1d
        axes = (Axis(FIELD_AXIS, b_mt, "mT"),)
        kind = DataKind(EPR_CW_VALUE)
    else:
        ts_unique = np.unique(mat[:, 2])
        sel0 = mat[:, 2] == ts_unique[0]
        b_mt = _field_axis_to_mt(mat[sel0, 1], unit_hint)
        slices = []
        for tv in ts_unique:
            sel = mat[:, 2] == tv
            y_slice = mat[sel, 3]
            if y_slice.size != b_mt.size:
                raise DataFormatError(f"{p.name}: inconsistent field grid across 2-D slices")
            slices.append(y_slice)
        data = np.vstack(slices)
        axes = (Axis(TEMPERATURE_AXIS, ts_unique, "K"), Axis(FIELD_AXIS, b_mt, "mT"))
        kind = DataKind(EPR_CW_2D_VALUE)

    freq_ghz = mw_freq_ghz
    if freq_ghz is None and gfactor_path is not None:
        gp = Path(gfactor_path)
        g_rows: list[list[float]] = []
        for ln in gp.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            tokens = [t for t in re.split(r"[\s,;]+", ln.strip()) if t]
            try:
                vals = [float(t) for t in tokens]
            except ValueError:
                continue
            if len(vals) >= 2 and all(math.isfinite(v) for v in vals):
                g_rows.append(vals)
        if g_rows:
            g_mat = np.asarray(g_rows, dtype=float)
            g_col = g_mat[:, 1] if g_mat.shape[1] >= 3 else g_mat[:, 0]
            n = min(g_col.size, b_mt.size)
            g_sorted = np.sort(g_col[:n])[::-1]
            b_tesla = np.sort(b_mt[:n]) * 1e-3
            freq_ghz = float(np.median(g_sorted * BOHR_MAGNETON * b_tesla / PLANCK_H) * 1e-9)

    meta: dict[str, Any] = {
        "sample_id": p.stem,
        "technique": "EPR",
        "mw_freq_ghz": freq_ghz,
    }
    return Signal(
        data=data,
        axes=axes,
        kind=kind,
        quantity="dχ''/dB",
        unit="",
        metadata=meta,
        provenance=Provenance.of_file(p),
    )
