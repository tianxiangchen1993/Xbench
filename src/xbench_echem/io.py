"""Deterministic CHI potentiostat TXT/ZIP parser and QC flagging (pure NumPy)."""

from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Mapping

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.provenance import Provenance
from xbench_core.signals import Axis, Signal

from .plugin import (
    ECHEM_CP_VALUE,
    ECHEM_CV_VALUE,
    ECHEM_LSV_VALUE,
    POTENTIAL_AXIS,
    TIME_AXIS,
    register,
)

_ROW_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*,\s*"
    r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*$"
)

_CHI_TYPES: dict[str, str] = {
    "Cyclic Voltammetry": "CV",
    "Linear Sweep Voltammetry": "LSV",
    "Multi-Current Steps": "CP",
    "Chronopotentiometry": "CP",
}


@dataclass(frozen=True, slots=True)
class EchemRecord:
    """Standardized electrochemistry run record with provenance and QC flags."""

    id: str
    sample: str
    source: str
    sha256: str
    binary_source: str | None
    binary_sha256: str | None
    method: str  # "CV" | "LSV" | "CP"
    role: str  # "cv" | "pre_cp_candidate" | "post_cp" | "cp"
    instrument: str | None
    header_timestamp: str
    metadata: Mapping[str, str]
    unparsed_lines: tuple[int, ...]
    flags: tuple[str, ...]
    signal: Signal
    segments: np.ndarray | None = None
    cycles: np.ndarray | None = None


@dataclass(frozen=True, slots=True)
class EchemLoadFailure:
    """Structured failure report for malformed files encountered during batch scan."""

    source: str
    error: str


def segment_cv_sweeps(potential_v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Infer CV sweep segments and cycles from scan-direction reversals.

    Turning points belong to the new segment; rows are never duplicated.
    """
    n = int(potential_v.size)
    if n == 0:
        return np.empty(0, dtype=int), np.empty(0, dtype=int)
    delta = np.diff(potential_v)
    sign = np.sign(delta)
    nz = np.flatnonzero(sign)
    switches: list[int] = []
    for a, b in zip(nz[:-1], nz[1:]):
        if sign[a] != sign[b]:
            switches.append(int(b))
    segments = np.searchsorted(switches, np.arange(n), side="right") + 1
    cycles = (segments + 1) // 2
    return segments.astype(int), cycles.astype(int)


def parse_chi_text(
    raw: bytes,
    *,
    source_name: str = "memory.txt",
    binary_source: str | None = None,
    binary_bytes: bytes | None = None,
    provenance_path: Path | None = None,
) -> EchemRecord:
    """Parse one CHI760E ASCII export into an :class:`EchemRecord` and :class:`Signal`."""
    register()
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    if len(lines) < 3:
        raise DataFormatError(f"{source_name}: file too short for CHI export")

    method: str | None = None
    title_idx = 0
    for idx, ln in enumerate(lines[:6]):
        stripped = ln.strip()
        if stripped in _CHI_TYPES:
            method = _CHI_TYPES[stripped]
            title_idx = idx
            break
    if method is None:
        raise DataFormatError(
            f"{source_name}: unrecognized CHI technique header {lines[1].strip()!r}"
        )

    expected_header = "Time/sec, Potential/V" if method == "CP" else "Potential/V, Current/A"
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == expected_header)
    except StopIteration as exc:
        raise DataFormatError(
            f"{source_name}: missing data column header {expected_header!r}"
        ) from exc

    meta: dict[str, str] = {}
    instrument: str | None = None
    for ln in lines[:start]:
        if ln.startswith("Instrument Model:"):
            instrument = ln.split(":", 1)[1].strip()
        elif "=" in ln:
            k, v = ln.split("=", 1)
            meta[k.strip()] = v.strip()

    nums: list[tuple[float, float]] = []
    bad_lines: list[int] = []
    for line_no, ln in enumerate(lines[start + 1 :], start=start + 2):
        if not ln.strip():
            continue
        m = _ROW_RE.fullmatch(ln)
        if m is not None:
            nums.append((float(m.group(1)), float(m.group(2))))
        else:
            bad_lines.append(line_no)

    if not nums:
        raise DataFormatError(f"{source_name}: no numeric data rows found")

    arr = np.asarray(nums, dtype=float)
    x_col = arr[:, 0]
    y_col = arr[:, 1]

    p = PurePosixPath(source_name)
    sample = p.parent.name if p.parent.name and p.parent.name != "." else p.stem
    stem = p.stem
    digest = hashlib.sha256(raw).hexdigest()
    rid = (
        re.sub(r"[^A-Za-z0-9_-]", "_", f"{sample}_{stem}")
        + "_"
        + hashlib.sha256(source_name.encode("utf-8")).hexdigest()[:8]
    )
    role = (
        "post_cp"
        if method == "LSV" and "after" in stem.lower()
        else ("pre_cp_candidate" if method == "LSV" else method.lower())
    )

    flags: list[str] = []
    if bad_lines:
        flags.append("UNPARSED_ROWS")
    if not np.isfinite(arr).all():
        flags.append("NONFINITE")

    segments: np.ndarray | None = None
    cycles: np.ndarray | None = None
    if method == "CP":
        if x_col.size > 1 and (np.diff(x_col) <= 0).any():
            flags.append("TIME_NOT_STRICTLY_INCREASING")
        kind = DataKind(ECHEM_CP_VALUE)
        axis = Axis(TIME_AXIS, x_col, "s")
        quantity = "Potential"
        unit = "V"
    elif method == "LSV":
        if x_col.size > 1 and not ((np.diff(x_col) > 0).all() or (np.diff(x_col) < 0).all()):
            flags.append("LSV_NONMONOTONIC")
        kind = DataKind(ECHEM_LSV_VALUE)
        axis = Axis(POTENTIAL_AXIS, x_col, "V")
        quantity = "Current"
        unit = "A"
    else:
        segments, cycles = segment_cv_sweeps(x_col)
        try:
            expected_seg = int(float(meta.get("Segment", "0")))
        except ValueError:
            expected_seg = 0
        if expected_seg and int(segments.max()) != expected_seg:
            flags.append("CV_SEGMENT_COUNT_MISMATCH")
        kind = DataKind(ECHEM_CV_VALUE)
        axis = Axis(POTENTIAL_AXIS, x_col, "V")
        quantity = "Current"
        unit = "A"

    if binary_source is None:
        flags.append("BIN_PAIR_MISSING")

    prov = Provenance.of_file(provenance_path) if provenance_path is not None else None
    norm_meta: dict[str, object] = {
        "sample_id": sample,
        "technique": "Electrochemistry",
        "echem_method": method,
        "role": role,
        "instrument": instrument,
        "qc_flags": tuple(flags),
    }
    if segments is not None and cycles is not None:
        norm_meta["observed_segments"] = int(segments.max())
        norm_meta["observed_cycles"] = int(cycles.max())

    sig = Signal(
        data=y_col,
        axes=(axis,),
        kind=kind,
        quantity=quantity,
        unit=unit,
        metadata=norm_meta,
        original_metadata=dict(meta),
        provenance=prov,
    )

    header_ts = lines[0].strip() if title_idx > 0 else ""
    bin_hash = hashlib.sha256(binary_bytes).hexdigest() if binary_bytes is not None else None
    return EchemRecord(
        id=rid,
        sample=sample,
        source=source_name,
        sha256=digest,
        binary_source=binary_source,
        binary_sha256=bin_hash,
        method=method,
        role=role,
        instrument=instrument,
        header_timestamp=header_ts,
        metadata=meta,
        unparsed_lines=tuple(bad_lines),
        flags=tuple(flags),
        signal=sig,
        segments=segments,
        cycles=cycles,
    )


def load_chi_signal(path: Path | str) -> Signal:
    """Load a single CHI `.txt` file on disk into an XBench :class:`Signal`."""
    p = Path(path)
    raw = p.read_bytes()
    bin_candidate = p.with_suffix(".bin")
    if not bin_candidate.exists():
        bin_candidate = p.with_suffix(".BIN")
    has_bin = bin_candidate.is_file()
    record = parse_chi_text(
        raw,
        source_name=p.name,
        binary_source=bin_candidate.name if has_bin else None,
        binary_bytes=bin_candidate.read_bytes() if has_bin else None,
        provenance_path=p,
    )
    return record.signal


def scan_chi_source(source: Path | str) -> tuple[list[EchemRecord], list[EchemLoadFailure]]:
    """Scan a directory or `.zip` archive of CHI `.txt`/`.bin` pairs."""
    src = Path(source)
    items: dict[str, bytes] = {}
    disk_paths: dict[str, Path] = {}

    if src.is_dir():
        for fp in sorted(src.rglob("*")):
            if fp.is_file() and fp.suffix.lower() in (".txt", ".bin"):
                rel = fp.relative_to(src).as_posix()
                items[rel] = fp.read_bytes()
                disk_paths[rel] = fp
    elif src.is_file() and zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as zf:
            for name in sorted(zf.namelist()):
                if PurePosixPath(name).suffix.lower() in (".txt", ".bin"):
                    items[name] = zf.read(name)
    else:
        raise DataFormatError(f"{src}: source must be an existing directory or .zip archive")

    lower_to_key = {k.lower(): k for k in items}
    records: list[EchemRecord] = []
    failures: list[EchemLoadFailure] = []

    for name in sorted(items):
        if not name.lower().endswith(".txt"):
            continue
        p = PurePosixPath(name)
        bin_key = lower_to_key.get(str(p.with_suffix(".bin")).lower())
        try:
            rec = parse_chi_text(
                items[name],
                source_name=name,
                binary_source=bin_key,
                binary_bytes=items[bin_key] if bin_key is not None else None,
                provenance_path=disk_paths.get(name),
            )
            records.append(rec)
        except Exception as exc:  # noqa: BLE001 - collect per-file failure cleanly
            failures.append(EchemLoadFailure(source=name, error=str(exc)))

    return records, failures
