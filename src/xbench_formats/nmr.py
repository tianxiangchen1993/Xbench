"""NMR: Bruker TopSpin processed 1D spectra, and what to do with the other files around them."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.signals import Signal

from ._curve import curve, decode, guarded, read_bytes, read_lines
from .base import KEYS, SIGNATURE, FormatSpec, Head, Match

_COMPANIONS = re.compile(
    r"1i|2ri|2ir|2ii|acqu\d?s?|proc\d?s?|audit[ap]\.txt|pulseprogram|precom\.output|shimvalues|uxnmr\..*|"
    r"format\.(temp|ased)|title|outd|scon2?|clevels|intrng|integrals\.txt|peak\.txt|peaks?list\.xml|"
    r"parm\.txt|specpar|cpdprg\d?|spnam\d*|gpnam\d*|prosol_history|fq\dlist|v[cdpt]list|baslpnts|level|"
    r"dsp\.hdr|t1(par|_disp)|t1(ints|peaks|elim)(\.txt)?|"
    r"(ct|dt|ppm|pt)1t2\.(txt|par)|topspindc\.xml|diff\.xml|diffhistory\.txt|diffparout|difflist|"
    r"dosy|f2projp|assocs|curdat2|used_from|base_info|thumb\.png|owner"
)


def _parameters(lines: list[str]) -> dict[str, str]:
    found = (re.match(r"##\$(\w+)=\s*(.*)", line) for line in lines)
    return {m[1]: m[2].strip().strip("<>") for m in found if m}


def _processed(folder: Path) -> bool:
    pdata = folder / "pdata"
    try:
        return pdata.is_dir() and any(
            p.is_file() and p.name.lower() in ("1r", "2rr") for p in pdata.glob("*/*")
        )
    except OSError:
        return False


def _detect_1r(head: Head) -> Match | None:
    if head.path.name.lower() == "1r" and head.sibling("procs"):
        return Match(KEYS, "TopSpin file 1r with procs beside it", "nmr")
    return None


def _detect_2rr(head: Head) -> Match | None:
    if head.path.name.lower() == "2rr" and head.sibling("procs"):
        return Match(
            KEYS,
            "TopSpin 2D spectrum 2rr with procs beside it",
            "nmr",
            "2D spectra are not plotted; "
            "export the projection or slice you need as a 1D spectrum.",
        )
    return None


def _detect_raw(head: Head) -> Match | None:
    if head.path.name.lower() not in ("fid", "ser") or not head.sibling("acqus", "acqu"):
        return None
    if _processed(head.path.parent):
        return None
    return Match(
        KEYS,
        "TopSpin raw time-domain data with acqus beside it",
        "nmr",
        "Raw NMR data are not plotted; process them in TopSpin and copy the pdata folder too.",
    )


def _detect_companion(head: Head) -> Match | None:
    name = head.path.name.lower()
    if name in ("fid", "ser"):
        if head.sibling("acqus", "acqu") and _processed(head.path.parent):
            return Match(SIGNATURE, "TopSpin raw data whose processed spectrum is in pdata")
        return None
    if _COMPANIONS.fullmatch(name) and head.sibling("acqus", "procs"):
        return Match(SIGNATURE, "parameter or auxiliary file of a TopSpin experiment")
    return None


def _detect_jeol(head: Head) -> Match | None:
    if head.raw.startswith((b"JEOL.NMR", b"RMN.LOEJ")):
        return Match(
            SIGNATURE,
            "JEOL Delta file signature",
            "nmr",
            "JEOL .jdf files are not read; "
            "export the processed spectrum from Delta as JCAMP-DX.",
        )
    return None


def _experiment_folder(path: Path) -> Path | None:
    """expno/pdata/procno/1r: the experiment folder, or None for a lone processed folder."""
    path = path.resolve()
    return (
        path.parents[2]
        if len(path.parents) > 2 and path.parents[1].name.lower() == "pdata"
        else None
    )


def _acquisition(path: Path) -> dict[str, str]:
    folder = _experiment_folder(path)
    if folder is None or not (folder / "acqus").is_file():
        return {}
    return _parameters(read_lines(folder / "acqus"))


def _label(path: Path) -> str:
    title = path.parent / "title"
    if title.is_file():
        first = next(
            (t.strip() for t in decode(read_bytes(title)[:2000]).splitlines() if t.strip()), ""
        )
        if first:
            return first
    folder = _experiment_folder(path)
    return folder.name if folder else path.parent.name


@guarded
def _read_1r(path: Path) -> list[Signal]:
    head = Head(path, path.suffix.lower(), b"", 0)
    procs_path = head.sibling("procs")
    if procs_path is None:
        raise DataFormatError(
            "The procs file is missing; copy the whole TopSpin experiment folder.", path=path
        )
    procs = _parameters(read_lines(procs_path))
    size, sf, sw, offset = (float(procs[k]) for k in ("SI", "SF", "SW_p", "OFFSET"))
    dtype = {0: "i4", 2: "f8"}.get(int(procs.get("DTYPP", 0)))
    scale = int(procs.get("NC_proc", 0))
    if dtype is None or not (sf > 0 and sw > 0 and abs(scale) < 1000 and size == int(size)):
        raise DataFormatError(
            "The procs file holds values that cannot be used; reprocess in TopSpin.", path=path
        )
    order = ">" if int(procs.get("BYTORDP", 0)) else "<"
    data = read_bytes(path)
    if len(data) != int(size) * int(dtype[1]):
        raise DataFormatError(
            "The size of 1r does not match SI in procs; copy the experiment folder again.",
            path=path,
        )
    y = np.frombuffer(data, order + dtype).astype(float) * 2.0**scale
    ppm = offset - np.arange(y.size) * (sw / sf / y.size)
    acqus = _acquisition(path)
    nucleus = acqus.get("NUC1", "")
    nucleus = "" if nucleus == "off" else nucleus
    mas = acqus.get("MASR")
    return [
        curve(
            path,
            ppm,
            y,
            "chemical_shift",
            "Intensity (a.u.)",
            "nmr",
            label=_label(path),
            group=nucleus or "unknown nucleus",
            nucleus=nucleus,
            mas_rate_hz=float(mas) if mas else None,
            pulse_program=acqus.get("PULPROG"),
            solvent=acqus.get("SOLVENT"),
            warnings=[] if nucleus else ["The nucleus is unknown because acqus was not found."],
        )
    ]


FORMATS: list[FormatSpec] = [
    FormatSpec("nmr.topspin1d", "Bruker TopSpin processed 1D", _detect_1r, _read_1r),
    FormatSpec("nmr.topspin2d", "Bruker TopSpin 2D", _detect_2rr),
    FormatSpec("nmr.topspin_raw", "Bruker raw NMR data", _detect_raw),
    FormatSpec("nmr.companion", "TopSpin auxiliary file", _detect_companion, companion=True),
    FormatSpec("nmr.jeol", "JEOL Delta", _detect_jeol),
]
