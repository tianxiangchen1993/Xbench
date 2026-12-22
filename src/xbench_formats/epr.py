"""cw-EPR: Bruker BES3T, Bruker WinEPR and ESP .spc/.par, and Magnettech XML."""

from __future__ import annotations

import base64
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.provenance import Provenance
from xbench_core.signals import Signal
from xbench_epr.io import load_bruker_bes3t, parse_bruker_dsc
from xbench_epr.plugin import register as register_epr

from ._curve import guarded, read_bytes
from .base import KEYS, SIGNATURE, SUFFIX, FormatSpec, Head, Match
from .jcamp import curve

KIND, AXIS, QUANTITY = "epr.cw", "magnetic_field", "dχ''/dB (arb. u.)"
_PARAMETER_BYTES = 1 << 16
_TO_MT = {"g": 0.1, "gauss": 0.1, "mt": 1.0, "t": 1000.0}
_BES3T_BYTES = {"D": 8, "F": 4, "I": 4, "S": 2, "C": 1}
_NOT_1D = "This EPR file is a 2D series; export the single field sweeps from Xepr as .DTA/.DSC."


def _parameter_text(path: Path | None) -> str:
    """The start of a parameter file, or "" when it cannot be read."""
    if path is None:
        return ""
    try:
        with path.open("rb") as handle:
            return handle.read(_PARAMETER_BYTES).decode("latin-1")
    except OSError:
        return ""


# ---- Bruker BES3T (.DTA + .DSC) --------------------------------------------


def _dsc(text: str) -> dict:
    try:
        return parse_bruker_dsc(text)
    except ValueError:
        return {}


def _bes3t_hint(dsc: dict) -> str:
    try:
        slices = int(dsc.get("YPTS", 1))
    except (ValueError, OverflowError):
        return "The .DSC file is damaged; export the spectrum from Xepr again."
    if slices > 1 or str(dsc.get("YTYP", "NODATA")).upper() != "NODATA":
        return _NOT_1D
    unit = str(dsc.get("XUNI", "G")).strip().lower()
    name = str(dsc.get("XNAM", "Field")).lower()
    if unit not in _TO_MT or "time" in name:
        return (
            "The axis of this EPR file is not a magnetic field; export a field sweep from Xepr."
        )
    if str(dsc.get("XTYP", "IDX")).upper() != "IDX":
        return "This EPR file has an uneven field axis; export it from Xepr as a text table."
    return ""


def _bes3t_detect(head: Head) -> Match | None:
    if head.suffix != ".dta" or head.raw.startswith(b"EXPLAIN"):
        return None
    text = _parameter_text(head.sibling(head.path.stem + ".dsc"))
    if not text.lstrip().startswith("#DESC"):
        if not head.is_binary or head.raw.startswith(b"<stata_dta>"):
            return None
        hint = "Copy the .DSC file with the same name next to this .DTA file."
        return Match(SUFFIX, "binary .DTA file without its .DSC file", KIND, hint)
    return Match(
        SIGNATURE,
        "the .DSC file beside it describes a Bruker BES3T spectrum",
        KIND,
        _bes3t_hint(_dsc(text)),
    )


def _dsc_detect(head: Head) -> Match | None:
    if head.suffix == ".dsc" and head.raw.lstrip().startswith(b"#DESC"):
        return Match(KEYS, "Bruker BES3T parameter file", KIND)
    if head.suffix == ".ygf" and head.sibling(head.path.stem + ".dsc"):
        return Match(KEYS, "second axis of a Bruker BES3T file", KIND)
    return None


@guarded
def read_bes3t(path: Path) -> list[Signal]:
    wanted = (path.stem + ".dsc").lower()
    dsc_path = next((p for p in path.parent.iterdir() if p.name.lower() == wanted), None)
    if dsc_path is None:
        raise DataFormatError(f"Copy the .DSC file with the same name next to {path.name}.")
    dsc = _dsc(dsc_path.read_text(encoding="utf-8", errors="replace"))
    hint = _bes3t_hint(dsc)
    if hint:
        raise DataFormatError(hint)
    width = _BES3T_BYTES.get(str(dsc.get("IRFMT", "D")).upper())
    points = int(dsc.get("XPTS", 0))
    values = 2 if "CPLX" in str(dsc.get("IKKF", "REAL")).upper() else 1
    if width is None or points < 2 or path.stat().st_size != points * width * values:
        raise DataFormatError(
            f"{path.name} does not match its .DSC file; export both from Xepr again."
        )
    signal = load_bruker_bes3t(path, dsc_path=dsc_path)
    meta = {**signal.metadata, "group": QUANTITY}
    result = curve(signal.provenance, signal.x, signal.data, KIND, AXIS, QUANTITY, meta)
    return [result.evolve(original_metadata=signal.original_metadata)]


# ---- Bruker WinEPR and ESP (.spc + .par) ------------------------------------


def _par(text: str) -> dict[str, str]:
    """ "KEY value" lines; the file may use bare carriage returns."""
    pairs = (line.split(None, 1) for line in text.splitlines())
    return {p[0]: p[1].strip() if len(p) > 1 else "" for p in pairs if p}


def _is_epr_par(par: dict) -> bool:
    return ("HSW" in par or "GSI" in par) and ("HCF" in par or "GST" in par)


def _count(par: dict, *keys: str, default: int = 1) -> int:
    for key in keys:
        try:
            return int(float(par[key]))
        except (KeyError, ValueError, OverflowError):
            continue
    return default


def _spc_hint(par: dict, size: int) -> str:
    points = _count(par, "ANZ", "RES", default=1024)
    if _count(par, "SSY", "XYWI") > 1 or (
        points > 0 and size > 4 * points and size % (4 * points) == 0
    ):
        return _NOT_1D
    if "sweep" in par.get("JEX", "field-sweep") and "field" not in par.get(
        "JEX", "field-sweep"
    ):
        return "This EPR file is not a field sweep; export a field sweep."
    if par.get("JUN", "G").lower() not in _TO_MT:
        return "The axis of this EPR file is not a magnetic field; export a field sweep."
    if size != 4 * points:
        return "The .spc size disagrees with the point count in the .par file; copy both files again."
    return ""


def _winepr_detect(head: Head) -> Match | None:
    if head.suffix != ".spc":
        return None
    par = _par(_parameter_text(head.sibling(head.path.stem + ".par")))
    if not _is_epr_par(par):
        return None
    hint = _spc_hint(par, head.size)
    galactic = head.raw[1:2] in (b"K", b"L", b"M")
    if hint and galactic and head.size != 4 * _count(par, "ANZ", "RES", default=1024):
        return None
    return Match(KEYS, "binary .spc with a Bruker EPR .par file beside it", KIND, hint)


def _par_detect(head: Head) -> Match | None:
    if head.suffix != ".par" or not head.sibling(head.path.stem + ".spc"):
        return None
    if _is_epr_par(_par(_parameter_text(head.path))):
        return Match(KEYS, "Bruker EPR parameter file", KIND)
    return None


def _field_range(par: dict) -> tuple[float, float]:
    """Start and width of the sweep in the file's field unit."""
    if "GST" in par and "GSI" in par:
        return float(par["GST"]), float(par["GSI"])
    width = float(par["HSW"])
    return float(par["HCF"]) - width / 2, width


@guarded
def read_winepr(path: Path) -> list[Signal]:
    wanted = (path.stem + ".par").lower()
    par_path = next((p for p in path.parent.iterdir() if p.name.lower() == wanted), None)
    par = _par(_parameter_text(par_path))
    if not _is_epr_par(par):
        raise DataFormatError(f"Copy the .par file with the same name next to {path.name}.")
    hint = _spc_hint(par, path.stat().st_size)
    if hint:
        raise DataFormatError(hint)
    register_epr()
    pc = "DOS" in par
    y = np.frombuffer(read_bytes(path), "<f4" if pc else ">i4").astype(float)
    start, width = _field_range(par)
    scale = _TO_MT[par.get("JUN", "G").lower()]
    x = np.linspace(start, start + width, y.size) * scale
    frequency = float(par["MF"]) if par.get("MF") else None
    meta = {
        "sample_id": par.get("JRE") if not pc and par.get("JRE") else path.stem,
        "technique": "EPR",
        "mw_freq_ghz": frequency,
        "group": QUANTITY,
    }
    return [curve(Provenance.of_file(path), x, y, KIND, AXIS, QUANTITY, meta)]


# ---- Magnettech XML ---------------------------------------------------------


def _magnettech_detect(head: Head) -> Match | None:
    if b"<ESRXmlFile" not in head.raw[:512]:
        return None
    return Match(SIGNATURE, "first element is <ESRXmlFile> (Magnettech)", KIND)


def _decode(text: str) -> np.ndarray:
    """Little-endian doubles; each value may be base64 padded on its own."""
    chunks = re.findall(r"[A-Za-z0-9+/]+=*", text)
    data = b"".join(base64.b64decode(chunk, validate=True) for chunk in chunks)
    return np.frombuffer(data, "<f8")


def _final_curve(curves: list[ET.Element]) -> ET.Element:
    """The summed curve when there are two passes, otherwise the only or last one."""
    summed = [c for c in curves if c.get("Mode", "Pre") != "Pre"]
    return (summed or curves)[-1]


def _times(element: ET.Element, count: int) -> np.ndarray:
    return float(element.get("XOffset", "0")) + float(element.get("XSlope", "")) * np.arange(
        count
    )


@guarded
def read_magnettech(path: Path) -> list[Signal]:
    register_epr()
    raw = read_bytes(path)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise DataFormatError(f"{path.name} is not a plain Magnettech file; export it again.")
    root = ET.fromstring(raw)
    curves = list(root.iter("Curve"))
    fields = [c for c in curves if c.get("YType") == "BField"]
    signals = [c for c in curves if c.get("YType") == "MW_Absorption"]
    measurement = next(root.iter("Measurement"), None)
    if not fields or not signals or measurement is None:
        raise DataFormatError(
            f"{path.name} has no field and absorption curves; export a field sweep."
        )
    field_curve, signal_curve = _final_curve(fields), _final_curve(signals)
    unit = str(field_curve.get("YUnit", "")).lower()
    if unit not in _TO_MT:
        raise DataFormatError(f"{path.name} gives no field unit; export the sweep again.")
    field, y = _decode(field_curve.text or ""), _decode(signal_curve.text or "")
    if field.size < 2 or y.size < 2:
        raise DataFormatError(f"{path.name} holds no complete sweep; export it again.")
    field_time, time = _times(field_curve, field.size), _times(signal_curve, y.size)
    if not np.all(np.diff(field_time) > 0):
        raise DataFormatError(f"{path.name} has no usable time axis; export it again.")
    inside = (time >= field_time[0]) & (time <= field_time[-1])
    x = np.interp(time[inside], field_time, field) * _TO_MT[unit]
    text = measurement.get("MwFreq")
    meta = {
        "sample_id": measurement.get("Name") or path.stem,
        "technique": "EPR",
        "mw_freq_ghz": float(text) if text else None,
        "group": QUANTITY,
    }
    return [curve(Provenance.of_file(path), x, y[inside], KIND, AXIS, QUANTITY, meta)]


FORMATS: list[FormatSpec] = [
    FormatSpec("epr.bes3t", "Bruker BES3T", _bes3t_detect, read_bes3t),
    FormatSpec("epr.bes3t_parameters", "Bruker BES3T parameters", _dsc_detect, companion=True),
    FormatSpec("epr.winepr", "Bruker WinEPR/ESP", _winepr_detect, read_winepr),
    FormatSpec("epr.par", "Bruker EPR parameters", _par_detect, companion=True),
    FormatSpec("epr.magnettech", "Magnettech XML", _magnettech_detect, read_magnettech),
]
