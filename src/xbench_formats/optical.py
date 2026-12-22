"""Optical spectra: Galactic SPC, Thermo OMNIC, Bruker OPUS, Renishaw WDF and Agilent ASP."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.provenance import Provenance
from xbench_core.signals import Signal

from ._curve import guarded, read_bytes, read_lines
from .base import KEYS, MAX_CURVES, SIGNATURE, FormatSpec, Head, Match
from .jcamp import MAX_POINTS, curve


def _floats(raw: bytes, offset: int, count: int, dtype: str = "<f4") -> np.ndarray:
    """count values from offset, checked against the length of the file first."""
    width = np.dtype(dtype).itemsize
    if count < 1 or offset < 0 or offset + count * width > len(raw):
        raise DataFormatError("The file is shorter than its header says; export it again.")
    return np.frombuffer(raw, dtype, count, offset).astype(float)


def _text(raw: bytes) -> str:
    return raw.split(b"\0")[0].decode("latin-1").strip()


# ---- Galactic SPC -----------------------------------------------------------

TSPREC, TMULTI, TXYXYS, TALABS, TXVALS = 1, 4, 0x40, 0x20, 0x80
_Y_NAMES = {
    2: "Absorbance",
    3: "Kubelka-Munk",
    4: "Intensity (counts)",
    10: "log(1/R)",
    11: "Percent",
    128: "Transmittance",
    129: "Reflectance",
    131: "Emission",
}


@dataclass
class Spc:
    order: str  # "<" or ">"
    old: bool
    flags: int
    exper: int
    exponent: int
    npts: int
    first: float
    last: float
    nsub: int
    xtype: int
    ytype: int
    comment: str
    labels: tuple[str, str]  # custom x and y titles, "" when not set


def _labels(raw: bytes, flags: int, offset: int) -> tuple[str, str]:
    if not flags & TALABS:
        return "", ""
    parts = raw[offset : offset + 30].split(b"\0") + [b"", b""]
    return parts[0].decode("latin-1").strip(), parts[1].decode("latin-1").strip()


def _spc_header(raw: bytes) -> Spc | None:
    """The header of an SPC file, or None when the bytes are not one."""
    if len(raw) >= 256 and raw[1] == 0x4D:
        flags, _, exponent, npts, first, last = struct.unpack_from("<BBhfff", raw)
        if not (np.isfinite(npts) and 1 < npts <= MAX_POINTS and npts == int(npts)):
            return None
        return Spc(
            "<",
            True,
            flags,
            0,
            exponent,
            int(npts),
            first,
            last,
            1,
            raw[16],
            raw[17],
            _text(raw[64:194]),
            _labels(raw, flags, 194),
        )
    if len(raw) < 512 or raw[1] not in (0x4B, 0x4C):
        return None
    order = "<" if raw[1] == 0x4B else ">"
    flags, _, exper, exponent, npts, first, last, nsub, xtype, ytype = struct.unpack_from(
        order + "BBBbiddiBB", raw
    )
    return Spc(
        order,
        False,
        flags,
        exper,
        exponent,
        npts,
        first,
        last,
        nsub,
        xtype,
        ytype,
        _text(raw[88:218]),
        _labels(raw, flags, 218),
    )


def _spc_sound(h: Spc, size: int) -> bool:
    """Whether the header's counts fit the file: a one-byte signature alone proves little."""
    if not (h.xtype <= 30 or h.xtype == 255) or not np.isfinite([h.first, h.last]).all():
        return False
    width = 2 if h.flags & TSPREC else 4
    if h.old:
        return 256 + h.npts * width <= size
    if h.flags & TXYXYS:
        return 1 <= h.nsub <= size // 32
    xvals = 4 * h.npts if h.flags & TXVALS else 0
    return (
        0 < h.npts <= MAX_POINTS
        and 0 <= h.nsub <= size // 32
        and 512 + xvals + max(h.nsub, 1) * (32 + h.npts * width) <= size
    )


def _label_kind(label: str) -> tuple[str, str]:
    text = label.lower()
    for words, kind, axis in (
        (("raman",), "raman", "raman_shift"),
        (("wavenumber", "cm-1", "cm^-1"), "ftir", "wavenumber"),
        (("field", "gauss", "tesla"), "epr.cw", "magnetic_field"),
        (("ppm",), "nmr", "chemical_shift"),
        (("wavelength", "(nm)", "nanomet"), "uvvis", "wavelength_nm"),
    ):
        if any(word in text for word in words):
            return kind, axis
    return "", ""


def _spc_kind(h: Spc) -> tuple[str, str, str, list[str]]:
    """(kind, x axis, hint, warnings) from the x type, experiment type and custom labels."""
    if h.ytype == 1:
        return "", "", "This SPC file is an interferogram; export the processed spectrum.", []
    kind, axis = _label_kind(h.labels[0])
    if not kind:
        kind, axis = {
            1: ("ftir", "wavenumber"),
            13: ("raman", "raman_shift"),
            3: ("uvvis", "wavelength_nm"),
            10: ("nmr", "chemical_shift"),
        }.get(h.xtype, ("", ""))
    if not kind:
        return (
            "",
            "",
            "The x axis of this SPC file is not a supported spectrum; export a text table.",
            [],
        )
    warnings = []
    if h.xtype == 1 and h.exper == 11:
        kind, axis = "raman", "raman_shift"
    elif kind == "ftir" and "raman" in h.comment.lower():
        warnings.append(
            "The comment mentions Raman but the x axis is a wavenumber; treated as infrared."
        )
    return kind, axis, "", warnings


def _spc_count(h: Spc, size: int) -> int:
    """Spectra in the file; the old format does not state it, so the file length tells."""
    if h.old and h.flags & TMULTI:
        return (size - 224) // (32 + h.npts * (2 if h.flags & TSPREC else 4))
    return max(h.nsub, 1)


def _spc_detect(head: Head) -> Match | None:
    header = _spc_header(head.raw)
    if header is None:
        return None
    if not _spc_sound(header, head.size) and (
        head.suffix != ".spc" or head.sibling(head.path.stem + ".par")
    ):
        return None
    kind, _, hint, _ = _spc_kind(header)
    count = _spc_count(header, head.size)
    if count > MAX_CURVES:
        hint = f"This SPC file holds {count} spectra; export the ones you need."
    return Match(SIGNATURE, "Galactic SPC header", kind, hint)


def _spc_y(
    raw: bytes, h: Spc, offset: int, count: int, exponent: int
) -> tuple[np.ndarray, int]:
    """The ordinates of one subfile and the offset that follows them."""
    if exponent == -128 and not h.old:
        return _floats(raw, offset, count, h.order + "f4"), offset + 4 * count
    if h.flags & TSPREC:
        return _floats(raw, offset, count, h.order + "i2") * 2.0 ** (
            exponent - 16
        ), offset + 2 * count
    if h.old:  # 32-bit values of the old format have their two words swapped
        words = _floats(raw, offset, 2 * count, "<u2").astype(np.int64).reshape(count, 2)
        values = ((words[:, 0] << 16) | words[:, 1]).astype(np.uint32).astype(np.int32)
    else:
        values = _floats(raw, offset, count, h.order + "i4")
    return values * 2.0 ** (exponent - 32), offset + 4 * count


def _spc_subfiles(raw: bytes, h: Spc) -> list[tuple[np.ndarray, np.ndarray, float]]:
    """(x, y, z) of every subfile."""
    offset = 224 if h.old else 512
    shared = None
    if h.flags & TXVALS and not h.flags & TXYXYS and not h.old:
        shared = _floats(raw, offset, h.npts, h.order + "f4")
        offset += 4 * h.npts
    count = _spc_count(h, len(raw))
    if count > MAX_CURVES:
        raise DataFormatError(f"This SPC file holds {count} spectra; export the ones you need.")
    out = []
    for _ in range(count):
        if offset + 32 > len(raw):
            raise DataFormatError("The SPC file ends inside a spectrum; export it again.")
        sub_exponent = struct.unpack_from("b", raw, offset + 1)[0]
        z = struct.unpack_from(h.order + "f", raw, offset + 4)[0]
        points = struct.unpack_from(h.order + "i", raw, offset + 16)[0]
        offset += 32
        x, n = shared, h.npts
        if h.flags & TXYXYS:
            n = points
            x = _floats(raw, offset, n, h.order + "f4")
            offset += 4 * n
        exponent = (
            sub_exponent
            if h.flags & TMULTI and not (h.old and not sub_exponent)
            else h.exponent
        )
        y, offset = _spc_y(raw, h, offset, n, exponent)
        out.append((np.linspace(h.first, h.last, n) if x is None else x, y, z))
    return out


def _spc_field(x: np.ndarray, label: str) -> np.ndarray:
    text = label.lower()
    if "mt" in text:
        return x
    if "(g)" in text or "gauss" in text:
        return x / 10.0
    if "(t)" in text or "tesla" in text:
        return x * 1000.0
    raise DataFormatError(
        "The field axis has no unit; export it as a table with the unit in the title."
    )


@guarded
def read_spc(path: Path) -> list[Signal]:
    raw = read_bytes(path)
    header = _spc_header(raw)
    if header is None:
        raise DataFormatError(f"{path.name} has no readable SPC header; export it again.")
    kind, axis, hint, warnings = _spc_kind(header)
    if hint:
        raise DataFormatError(hint)
    quantity = header.labels[1] or _Y_NAMES.get(header.ytype, "Intensity (a.u.)")
    subfiles = _spc_subfiles(raw, header)
    prov = Provenance.of_file(path)
    curves = []
    for number, (x, y, z) in enumerate(subfiles, 1):
        if axis == "magnetic_field":
            x = _spc_field(x, header.labels[0])
        meta = {"sample_id": header.comment or path.stem, "group": quantity}
        if len(subfiles) > 1:
            meta.update(label=f"spectrum {number}", z=z)
        curves.append(curve(prov, x, y, kind, axis, quantity, meta, warnings))
    return curves


# ---- Thermo OMNIC -----------------------------------------------------------

_SPA_X = {1: "wavenumber", 3: "wavelength_nm", 4: "um", 32: "raman_shift"}
_SPA_Y = {
    11: "Reflectance (%)",
    12: "log(1/R)",
    15: "Intensity (a.u.)",
    16: "Transmittance (%)",
    17: "Absorbance",
    20: "Kubelka-Munk",
    26: "Photoacoustic",
    31: "Intensity (a.u.)",
}


def _spa_directory(raw: bytes) -> list[tuple[int, int, int]]:
    """(key, offset, size) of the entries that lie within these bytes."""
    if len(raw) < 304:
        return []
    count = min(struct.unpack_from("<H", raw, 294)[0], (len(raw) - 304) // 16)
    return [
        (raw[304 + 16 * i], *struct.unpack_from("<II", raw, 306 + 16 * i)) for i in range(count)
    ]


def _spa_hint(suffix: str, raw: bytes) -> str:
    keys = [key for key, _, _ in _spa_directory(raw)]
    if suffix == ".spg" or keys.count(3) > 1:
        return "This is an OMNIC group or series; save each spectrum as .spa or JCAMP."
    for key, offset, size in _spa_directory(raw):
        if key == 2 and size >= 16 and offset + 16 <= len(raw):
            xunit = struct.unpack_from("<i", raw, offset + 8)[0]
            if xunit not in _SPA_X:
                return (
                    "This OMNIC file has no wavenumber spectrum; save the processed spectrum."
                )
    return ""


def _spa_detect(head: Head) -> Match | None:
    if head.raw.startswith(b"Spectral Exte File"):
        hint = "This is an OMNIC series; save each spectrum as .spa or JCAMP."
        return Match(SIGNATURE, "Thermo OMNIC series signature", "ftir", hint)
    if not head.raw.startswith(b"Spectral Data File"):
        return None
    return Match(SIGNATURE, "Thermo OMNIC signature", "ftir", _spa_hint(head.suffix, head.raw))


@guarded
def read_spa(path: Path) -> list[Signal]:
    raw = read_bytes(path)
    if not raw.startswith(b"Spectral Data File"):
        raise DataFormatError(
            f"{path.name} is not a single OMNIC spectrum; save it as .spa or JCAMP."
        )
    hint = _spa_hint(path.suffix.lower(), raw)
    if hint:
        raise DataFormatError(hint)
    directory = _spa_directory(raw)
    header = next(offset for key, offset, _ in directory if key == 2)
    offset, size = next((offset, size) for key, offset, size in directory if key == 3)
    _, points, xunit, yunit, first, last = struct.unpack_from("<iiiiff", raw, header)
    if points * 4 != size:
        raise DataFormatError(f"{path.name} holds a different number of points than it states.")
    y = _floats(raw, offset, points)
    x = np.linspace(first, last, points)
    axis = _SPA_X[xunit]
    if axis == "um":
        x, axis = 1e4 / x, "wavenumber"
    kind = "raman" if axis == "raman_shift" or yunit == 31 else "ftir"
    warnings = [] if yunit in _SPA_Y else ["The y unit of this OMNIC file is unknown."]
    quantity = _SPA_Y.get(yunit, "Intensity (a.u.)")
    title = _text(raw[30:286])
    meta = {"sample_id": title or path.stem, "group": quantity}
    return [curve(Provenance.of_file(path), x, y, kind, axis, quantity, meta, warnings)]


# ---- Bruker OPUS ------------------------------------------------------------

_OPUS_MAGIC = b"\x0a\x0a\xfe\xfe"
_PLF = {"AB": "Absorbance", "TR": "Transmittance", "REFL": "Reflectance", "KM": "Kubelka-Munk"}


def _opus_directory(raw: bytes) -> list[tuple[tuple[int, int, int], int, int]]:
    """((type, subtype, series), offset, bytes) for the directory entries within these bytes."""
    if len(raw) < 24:
        return []
    start, _, count = struct.unpack_from("<iii", raw, 12)
    if start < 24 or start > len(raw):
        return []
    entries = []
    for i in range(min(max(count, 0), (len(raw) - start) // 12)):
        at = start + 12 * i
        words, offset = struct.unpack_from("<ii", raw, at + 4)
        entries.append(((raw[at], raw[at + 1], raw[at + 2]), offset, words * 4))
    return entries


def _opus_data(entries):
    """Spectrum blocks, best first; then whether there are series and interferograms."""
    data = [e for e in entries if e[0][0] in (7, 11, 15) and e[0][1]]
    series = any(e[0][2] for e in data)
    ifg = any(e[0][1] == 8 for e in data)
    wanted = [
        e
        for e in data
        if e[0][0] in (7, 15)
        and not e[0][2]
        and e[0][1] not in (8, 12)
        and (e[0][0] == 15 or e[0][1] == 4)
    ]

    def rank(entry):
        kind, subtype, _ = entry[0]
        return ({16: 0, 20: 1}.get(subtype, 2)) if kind == 15 else 3

    return sorted(wanted, key=rank), series, ifg


def _opus_hint(entries) -> str:
    wanted, series, ifg = _opus_data(entries)
    if series:
        return (
            "This OPUS file holds a series of spectra; export each spectrum from OPUS as JCAMP."
        )
    if wanted:
        return ""
    if ifg:
        return "This OPUS file has only an interferogram; process it in OPUS and save the spectrum."
    return "This OPUS file has no sample spectrum; export the processed spectrum from OPUS."


def _opus_detect(head: Head) -> Match | None:
    if not head.raw.startswith(_OPUS_MAGIC):
        return None
    entries = _opus_directory(head.raw)
    hint = _opus_hint(entries) if entries else ""
    return Match(SIGNATURE, "Bruker OPUS signature", "", hint)


def _opus_parameters(raw: bytes, offset: int, size: int) -> dict:
    out: dict = {}
    end = min(offset + size, len(raw))
    while offset >= 0 and offset + 8 <= end:
        name = raw[offset : offset + 3].decode("latin-1")
        if name == "END":
            break
        kind, length = struct.unpack_from("<HH", raw, offset + 4)
        value = raw[offset + 8 : offset + 8 + 2 * length]
        if kind == 0 and len(value) >= 4:
            out[name] = struct.unpack_from("<i", value)[0]
        elif kind == 1 and len(value) >= 8:
            out[name] = struct.unpack_from("<d", value)[0]
        elif kind >= 2:
            out[name] = _text(value)
        offset += 8 + 2 * length
    return out


def _opus_block(raw: bytes, entries, key) -> dict:
    return next((_opus_parameters(raw, o, s) for k, o, s in entries if k == key), {})


@guarded
def read_opus(path: Path) -> list[Signal]:
    raw = read_bytes(path)
    entries = _opus_directory(raw)
    if not raw.startswith(_OPUS_MAGIC) or not entries:
        raise DataFormatError(f"{path.name} has no readable OPUS directory; export it again.")
    hint = _opus_hint(entries)
    if hint:
        raise DataFormatError(hint)
    (block, subtype, series), offset, size = _opus_data(entries)[0][0]
    status = _opus_block(raw, entries, (block + 16, subtype, series))
    points, dtype = status["NPT"], "<i4" if status.get("DPF") == 2 else "<f4"
    if not 1 < points <= size // 4:
        raise DataFormatError(
            f"{path.name} holds fewer points than it states; export it again."
        )
    y = _floats(raw, offset, points, dtype) * status.get("CSF", 1.0)
    x = np.linspace(status["FXV"], status["LXV"], points)
    acquisition = next((_opus_parameters(raw, o, s) for k, o, s in entries if k[0] == 48), {})
    plot = str(acquisition.get("PLF", "")).upper()
    raman = plot.startswith("RAM")
    warnings = []
    quantity = {16: "Absorbance", 20: "Transmittance"}.get(subtype) if block == 15 else None
    if block == 7:
        quantity = "Intensity (a.u.)"
        warnings.append(
            "Only the single-channel spectrum is stored; it is plotted as measured."
        )
    elif quantity is None:
        quantity = _PLF.get(plot, "Intensity (a.u.)")
    unit = str(status.get("DXU", "")).upper()
    if unit == "MI" and np.all(x > 0):
        x = 1e4 / x
    elif unit != "WN":
        raise DataFormatError(
            f"{path.name} has no wavenumber axis; export the spectrum from OPUS."
        )
    kind, axis = ("raman", "raman_shift") if raman else ("ftir", "wavenumber")
    sample = next(
        (p for p in (_opus_parameters(raw, o, s) for k, o, s in entries if k[0] == 160)), {}
    )
    meta = {"sample_id": sample.get("SNM") or path.stem, "group": quantity}
    return [curve(Provenance.of_file(path), x, y, kind, axis, quantity, meta, warnings)]


# ---- Renishaw WDF -----------------------------------------------------------

_WDF_X = {
    1: ("raman_shift", ""),
    2: ("wavenumber", "The x axis is an absolute wavenumber, not a shift."),
    3: ("wavelength_nm", "The x axis is a wavelength, not a Raman shift."),
}


def _wdf_counts(raw: bytes) -> tuple[int, int, int]:
    """points per spectrum, spectra collected, measurement type."""
    points = struct.unpack_from("<I", raw, 60)[0]
    collected = struct.unpack_from("<Q", raw, 72)[0]
    return points, collected, struct.unpack_from("<I", raw, 132)[0]


def _wdf_hint(collected: int, measurement: int) -> str:
    if measurement == 3:
        return "This WDF file is a map; export the spectra you need from WiRE as text."
    if collected > MAX_CURVES:
        return f"This WDF file holds {collected} spectra; export the ones you need from WiRE as text."
    return ""


def _wdf_detect(head: Head) -> Match | None:
    if not head.raw.startswith(b"WDF1"):
        return None
    hint = ""
    if len(head.raw) >= 160:
        _, collected, measurement = _wdf_counts(head.raw)
        hint = _wdf_hint(collected, measurement)
    return Match(SIGNATURE, "Renishaw WDF1 signature", "raman", hint)


def _wdf_blocks(raw: bytes) -> dict[bytes, tuple[int, int]]:
    """name -> (offset of the content, its length) of the first block of each name."""
    blocks: dict[bytes, tuple[int, int]] = {}
    offset = 0
    while offset + 16 <= len(raw):
        name, _, size = struct.unpack_from("<4sIQ", raw, offset)
        if size < 16:
            break
        blocks.setdefault(name, (offset + 16, min(size, len(raw) - offset) - 16))
        offset += size
    return blocks


@guarded
def read_wdf(path: Path) -> list[Signal]:
    raw = read_bytes(path)
    if not raw.startswith(b"WDF1") or len(raw) < 512:
        raise DataFormatError(f"{path.name} has no complete WDF header; export it again.")
    points, collected, measurement = _wdf_counts(raw)
    hint = _wdf_hint(collected, measurement)
    if hint:
        raise DataFormatError(hint)
    blocks = _wdf_blocks(raw)
    if (
        b"XLST" not in blocks
        or b"DATA" not in blocks
        or not 0 < points <= MAX_POINTS
        or not collected
    ):
        raise DataFormatError(f"{path.name} holds no complete spectrum; export it again.")
    start, length = blocks[b"XLST"]
    unit = struct.unpack_from("<I", raw, start + 4)[0]
    if unit not in _WDF_X:
        raise DataFormatError(f"{path.name} has no stated x unit; export it from WiRE as text.")
    axis, warning = _WDF_X[unit]
    if length < 8 + 4 * points:
        raise DataFormatError(f"{path.name} has an incomplete x list; export it again.")
    x = _floats(raw, start + 8, points)
    start, length = blocks[b"DATA"]
    if length < 4 * points * collected:
        raise DataFormatError(f"{path.name} ends inside a spectrum; export it again.")
    data = _floats(raw, start, points * collected).reshape(collected, points)
    quantity = (
        "Intensity (counts)"
        if struct.unpack_from("<I", raw, 152)[0] == 6
        else "Intensity (a.u.)"
    )
    laser = float(struct.unpack_from("<f", raw, 156)[0])
    meta = {"sample_id": _text(raw[240:400]) or path.stem, "group": axis}
    if np.isfinite(laser) and laser > 0:
        meta["excitation_nm"] = 1e7 / laser
    prov = Provenance.of_file(path)
    curves = []
    for number, y in enumerate(data, 1):
        extra = {"label": f"spectrum {number}"} if collected > 1 else {}
        curves.append(
            curve(
                prov,
                x,
                y,
                "raman",
                axis,
                quantity,
                {**meta, **extra},
                [warning] if warning else [],
            )
        )
    return curves


# ---- Agilent MicroLab ASP ---------------------------------------------------


def _asp_header(lines) -> tuple[int, float, float] | None:
    """Point count, first and last wavenumber: the first three lines, one number on each."""
    try:
        numbers = [float(line) for line in lines[:12]]
        count, first, last = int(lines[0]), numbers[1], numbers[2]
    except (ValueError, IndexError):
        return None
    return (count, first, last) if count > 5 and 10 < last < first < 20000 else None


def _asp_detect(head: Head) -> Match | None:
    if head.suffix != ".asp" or _asp_header(head.lines) is None:
        return None
    return Match(KEYS, "point count and wavenumber range of an Agilent .asp file", "ftir")


@guarded
def read_asp(path: Path) -> list[Signal]:
    lines = [line for line in read_lines(path) if line.strip()]
    header = _asp_header(lines)
    if header is None or len(lines) != header[0] + 6:
        raise DataFormatError(
            f"{path.name} does not hold the points it states; export it again."
        )
    count, first, last = header
    warnings = ["The file does not say whether y is absorbance or transmittance."]
    quantity = "Intensity (a.u.)"
    meta = {"sample_id": path.stem, "group": quantity}
    return [
        curve(
            Provenance.of_file(path),
            np.linspace(first, last, count),
            [float(v) for v in lines[6:]],
            "ftir",
            "wavenumber",
            quantity,
            meta,
            warnings,
        )
    ]


# ---- recognised, not read ---------------------------------------------------

_AVANTES = {".roh", ".trm", ".drk", ".ref", ".irr", ".abs", ".rfl"}


def _uv_binary_detect(head: Head) -> Match | None:
    if head.raw.startswith((b"AVS82", b"AVS84")) or (
        head.suffix in _AVANTES and head.is_binary
    ):
        return Match(
            SIGNATURE,
            "Avantes binary file",
            "uvvis",
            "Avantes binary files are not read; export the spectrum from AvaSoft as text.",
        )
    if head.suffix == ".spc" and head.raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return Match(
            SIGNATURE,
            "Shimadzu UVProbe .spc file",
            "uvvis",
            "UVProbe .spc files are not read; export the spectrum from UVProbe as text.",
        )
    return None


FORMATS: list[FormatSpec] = [
    FormatSpec("optical.spc", "Galactic SPC", _spc_detect, read_spc),
    FormatSpec("optical.spa", "Thermo OMNIC", _spa_detect, read_spa),
    FormatSpec("optical.opus", "Bruker OPUS", _opus_detect, read_opus),
    FormatSpec("optical.wdf", "Renishaw WDF", _wdf_detect, read_wdf),
    FormatSpec("optical.asp", "Agilent ASP", _asp_detect, read_asp),
    FormatSpec("optical.uv_binary", "UV-vis binary file", _uv_binary_detect),
]
