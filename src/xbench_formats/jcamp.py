"""JCAMP-DX reader, and the small helpers the binary spectrum readers share."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.provenance import Provenance
from xbench_core.signals import Axis, Signal

from ._curve import guarded, read_bytes
from .base import MAX_CURVES, MAX_LINES, SIGNATURE, FormatSpec, Head, Match

MAX_POINTS = 4_000_000
AXES = {
    "two_theta": ("°", False),
    "wavelength_nm": ("nm", False),
    "wavenumber": ("cm⁻¹", True),
    "raman_shift": ("cm⁻¹", False),
    "chemical_shift": ("ppm", True),
    "magnetic_field": ("mT", False),
}


# ---- shared helpers ---------------------------------------------------------


def curve(
    prov: Provenance,
    x,
    y,
    kind: str,
    x_axis: str,
    quantity: str,
    metadata: dict,
    warnings: list[str] | tuple = (),
) -> Signal:
    """One curve with x ascending; non-finite points are dropped and said so."""
    name = prov.source.name
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if x.shape != y.shape:
        raise DataFormatError(
            f"{name} has different numbers of x and y values; export it again."
        )
    notes = [*metadata.get("warnings", ()), *warnings]
    keep = np.isfinite(x) & np.isfinite(y)
    if not keep.all():
        notes.append(f"{int((~keep).sum())} missing or non-finite points were left out.")
        x, y = x[keep], y[keep]
    if x.size < 2:
        raise DataFormatError(f"{name} holds fewer than two data points; export it again.")
    order = np.argsort(x, kind="stable")
    unit, reverse = AXES[x_axis]
    meta = {**metadata, "warnings": notes}
    return Signal(
        data=y[order],
        axes=(Axis(x_axis, x[order], unit, reversed=reverse),),
        kind=DataKind(kind) if kind in DataKind else None,
        quantity=quantity,
        metadata=meta,
        provenance=prov,
    )


# ---- records and blocks -----------------------------------------------------


@dataclass
class Block:
    records: dict = field(default_factory=dict)  # label -> first-line value
    body: dict = field(default_factory=dict)  # label -> continuation lines
    tables: list = field(default_factory=list)  # (label, value, lines, page)
    last: str = ""  # label of the last record

    def get(self, label: str) -> str:
        return self.records.get(label, "")


def _norm(label: str) -> str:
    return re.sub(r"[\s\-/_]", "", label).upper()


def _split_blocks(lines: list[str]) -> list[Block]:
    """Every TITLE opens a block and END closes it; records go to the innermost open one."""
    done: list[Block] = []
    stack: list[Block] = []
    rows: list[str] | None = None
    for raw in lines:
        line = raw.split("$$", 1)[0].rstrip() if "$$" in raw else raw.rstrip()
        match = re.match(r"\s*##([^=]*)=(.*)", line)
        if not match:
            if line and rows is not None:
                rows.append(line)
            continue
        label, value = _norm(match[1]), match[2].strip()
        if label == "TITLE":
            stack.append(Block())
        if not stack:
            stack.append(Block())
        block = stack[-1]
        if label == "END":
            done.append(stack.pop())
            rows = None
            continue
        rows = []
        if label in ("XYDATA", "XYPOINTS", "DATATABLE", "PEAKTABLE"):
            block.tables.append((label, value, rows, block.get("PAGE")))
        else:
            block.records[label] = value
            block.body[label] = rows
            block.last = label
    return done + stack[::-1]


# ---- what the file measures -------------------------------------------------


def _xunit(text: str) -> str:
    unit = re.sub(r"[\s_]", "", text).upper()
    if unit in ("1/CM", "CM-1", "CM^-1", "CM**-1", "CM⁻¹", "WAVENUMBERS", "WAVENUMBER"):
        return "cm-1"
    if unit in ("NANOMETERS", "NANOMETRES", "NM") or "(NM)" in unit:
        return "nm"
    if unit in ("MICROMETERS", "MICROMETRES", "MICRONS", "UM", "µM", "ΜM"):
        return "um"
    if "2THETA" in unit.replace("-", "") or "2Θ" in unit or "2θ".upper() in unit:
        return "2theta"
    return {"HZ": "hz", "HERTZ": "hz", "PPM": "ppm"}.get(unit, "")


def _classify(data_type: str, xunits: str, raman: bool, observe: bool) -> tuple[str, str]:
    """(kind, hint) from DATA TYPE, or from the x unit when there is none."""
    text = data_type.upper()
    unit = _xunit(xunits)
    if not text:
        if unit == "nm":
            return "uvvis", ""
        if unit == "cm-1":
            return ("raman" if raman else "ftir"), ""
        if observe and unit in ("hz", "ppm"):
            return "nmr", ""
        return (
            "",
            "This JCAMP file does not say what was measured; add a DATA TYPE line or export a table.",
        )
    if re.search(r"PEAK|MASS|CHROMATOGRA|ASSIGNMENT|INTERFEROGRAM|FID\b|\bND NMR|\b2D\b", text):
        return (
            "",
            f"JCAMP {data_type.strip()} is not a 1D spectrum; export the processed 1D spectrum.",
        )
    for pattern, kind in (
        ("NMR", "nmr"),
        ("RAMAN", "raman"),
        (r"INFRARED|FT-?IR|^IR\b", "ftir"),
        (r"\bUV\b|ULTRAVIOLET|UV[/-]?VIS", "uvvis"),
    ):
        if re.search(pattern, text.strip()):
            return kind, ""
    if re.search("DIFFRACT|XRD", text) and unit == "2theta":
        return "xy", ""
    return (
        "",
        f"JCAMP {data_type.strip()} is not supported; export it as a two-column text table.",
    )


def _detect(head: Head) -> Match | None:
    records = []
    for line in head.lines:
        line = line.lstrip("\ufeff").strip()
        if not line or line.startswith("$$"):
            continue
        match = re.match(r"##([^=]*)=(.*)", line.split("$$")[0])
        if not records and not (match and _norm(match[1]) in ("TITLE", "JCAMPDX", "JCAMP")):
            return None
        if match:
            records.append((_norm(match[1]), match[2].strip()))
    if not records:
        return None
    values = dict(reversed(records))
    title = values.get("TITLE", "")
    if re.match(r"(parameter file|audit trail)", title, re.IGNORECASE):
        return None
    types = [
        value for label, value in records if label == "DATATYPE" and value.upper() != "LINK"
    ]
    units = values.get("XUNITS", "")
    raman = "raman" in head.text.lower()
    observe = ".OBSERVEFREQUENCY" in values
    cut = len(head.lines) >= MAX_LINES
    linked = any(label == "DATATYPE" and value.upper() == "LINK" for label, value in records)
    found = [_classify(value, units, raman, observe) for value in types]
    kind = next((k for k, _ in found if k), "")
    hint = "" if kind or not found else found[0][1]
    if not found and (units or not cut):
        kind, hint = _classify("", units, raman, observe)
    if (
        linked
        and cut
        and not kind
        and any(re.search("PEAK|ASSIGNMENT", t.upper()) for t in types)
    ):
        hint = ""
    named = f" and DATA TYPE is {types[0]}" if types else ""
    return Match(SIGNATURE, f"first line is a JCAMP-DX label{named}", kind, hint)


# ---- numbers ----------------------------------------------------------------


def _number(text: str) -> float:
    text = text.strip()
    if re.fullmatch(r"[+-]?\d+,\d+([eE][+-]?\d+)?", text):
        text = text.replace(",", ".")
    return float(text)


def _optional(block: Block, label: str, default: float | None = None) -> float | None:
    text = block.get(label)
    return _number(text) if text else default


def _decimal_commas(block: Block, lines: list[str]) -> list[str]:
    header = [
        block.get(k)
        for k in ("FIRSTX", "LASTX", "FIRSTY", "MINY", "MAXY", "XFACTOR", "YFACTOR")
    ]
    pair = r"\s*-?\d+,\d+(\s*[;\t]\s*|,\s+)-?\d+,\d+\s*"
    if any(re.fullmatch(r"-?\d+,\d+([eE][+-]?\d+)?", v) for v in header) or (
        lines and all(re.fullmatch(pair, line) for line in lines)
    ):
        return [re.sub(r"(?<=\d),(?=\d)", ".", line) for line in lines]
    return lines


_PLAIN = re.compile(r"\?|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


def _plain(line: str) -> list[float]:
    """AFFN and PAC: numbers split by blanks, commas, semicolons or their own sign."""
    if _PLAIN.sub("", line).strip(" \t,;"):
        raise DataFormatError(
            "A data line holds something that is not a number; export the file again."
        )
    return [np.nan if t == "?" else float(t) for t in _PLAIN.findall(line)]


_SQZ = {c: i for i, c in enumerate("@ABCDEFGHI")} | {
    c: -i for i, c in enumerate("abcdefghi", 1)
}
_DIF = {c: i for i, c in enumerate("%JKLMNOPQR")} | {
    c: -i for i, c in enumerate("jklmnopqr", 1)
}
_DUP = {c: i for i, c in enumerate("STUVWXYZs", 1)}
_ASDF = re.compile(r"\?|[@A-Ia-i%J-Rj-rS-Zs]\d*(?:\.\d*)?|[+-]?(?:\d+(?:\.\d*)?|\.\d+)")
_COMPRESSED = re.compile(r"[@A-DF-Ia-df-i%J-Rj-rS-Zs]")


def _signed(digit: int, rest: str) -> float:
    magnitude = float(f"{abs(digit)}{rest}")
    return -magnitude if digit < 0 else magnitude


def _asdf_line(tokens: list[str], ys: list[float], check: bool) -> tuple[float, int, bool]:
    """Append one line's ordinates to ys; returns (x, index of its first point, ends in DIF)."""
    x = float(tokens[0])
    start = len(ys) - 1 if check else len(ys)
    step, dif = 0.0, False
    for position, token in enumerate(tokens[1:]):
        key, rest = token[0], token[1:]
        if key in _DUP:
            count = int(f"{_DUP[key]}{rest}") - 1
            if position == 0 or len(ys) + count > MAX_POINTS:
                raise DataFormatError(
                    "A repeat count in the data is impossible; export the file again."
                )
            for _ in range(count):
                ys.append(ys[-1] + step if dif else ys[-1])
            continue
        if key in _DIF:
            if not ys:
                raise DataFormatError(
                    "The data start with a difference; export the file again."
                )
            step, dif = _signed(_DIF[key], rest), True
            ys.append(ys[-1] + step)
            continue
        value = (
            np.nan if key == "?" else _signed(_SQZ[key], rest) if key in _SQZ else float(token)
        )
        dif = False
        if position == 0 and check:
            if abs(value - ys[-1]) > 0.5:
                raise DataFormatError(
                    "The data fail the JCAMP difference check; export the file again."
                )
            ys[-1] = value
        else:
            ys.append(value)
    return x, start, dif


def _final_check(tokens: list[str], expected: float, warnings: list[str]) -> None:
    """The closing line only repeats the last ordinate; some writers get it wrong."""
    trial = [expected]
    try:
        _asdf_line(tokens, trial, True)
    except DataFormatError:
        warnings.append(
            "The closing check value of the data table is wrong; all points were read."
        )


def _ordinates(
    lines: list[str], warnings: list[str]
) -> tuple[np.ndarray, list[tuple[int, float]]]:
    """(X++(Y..Y)): all ordinates, and the (index, x) that starts each line."""
    ys: list[float] = []
    rows: list[tuple[int, float]] = []
    compressed = any(_COMPRESSED.search(line) for line in lines)
    check = False
    for number, line in enumerate(lines):
        if compressed:
            tokens = _ASDF.findall(line)
            if _ASDF.sub("", line).strip(" \t,;"):
                raise DataFormatError(
                    "A data line has an unknown symbol; export the file again."
                )
            if len(tokens) < 2:
                continue
            if number == len(lines) - 1 and check and len(tokens) == 2 and len(ys) > 1:
                _final_check(tokens, ys[-1], warnings)
                continue
            x, start, check = _asdf_line(tokens, ys, check)
        else:
            values = _plain(line)
            if len(values) < 2:
                continue
            x, start = values[0], len(ys)
            ys.extend(values[1:])
        rows.append((start, x))
        if len(ys) > MAX_POINTS:
            raise DataFormatError("The file holds too many points; export the part you need.")
    if not rows:
        raise DataFormatError("The data table is empty; export the file again.")
    return np.array(ys), rows


def _grid(
    count: int, rows, first, last, delta, xfactor: float, warnings: list[str]
) -> np.ndarray:
    """The x values: FIRSTX..LASTX when the line starts agree with them, otherwise the line starts."""
    index = np.array([i for i, _ in rows], dtype=float)
    start = np.array([x for _, x in rows], dtype=float)
    if first is not None and last is not None and count > 1:
        x = np.linspace(first, last, count)
        slack = max(abs(x[1] - x[0]), abs(xfactor)) * 1.01
        if np.all(np.abs(x[index.astype(int)] - start) <= slack):
            return x
    warnings.append(
        "FIRSTX, LASTX and NPOINTS disagree with the data lines; x was taken from the lines."
    )
    if len(rows) > 1:
        slope, offset = np.polyfit(index, start, 1)
    elif delta is not None:
        slope, offset = delta, start[0]
    else:
        raise DataFormatError("The x values cannot be worked out; export the file as (XY..XY).")
    return offset + slope * np.arange(count)


def _check_count(block: Block, label: str, count: int, warnings: list[str]) -> None:
    stated = _optional(block, label)
    if stated is not None and int(stated) != count:
        warnings.append(f"The file states {int(stated)} points but holds {count}.")


def _pairs(block: Block, lines: list[str]) -> tuple[np.ndarray, np.ndarray]:
    values: list[float] = []
    for line in _decimal_commas(block, lines):
        values.extend(_plain(line))
    if not values or len(values) % 2:
        raise DataFormatError("The x, y pairs are incomplete; export the file again.")
    return np.array(values[0::2]), np.array(values[1::2])


def _xy_table(block: Block, warnings: list[str]) -> tuple[np.ndarray, np.ndarray]:
    xfactor = _optional(block, "XFACTOR", 1.0)
    yfactor = _optional(block, "YFACTOR", 1.0)
    if block.tables:
        _, form, lines, _ = block.tables[0]
        form = form.replace(" ", "").upper()
    else:
        lines = [row for row in block.body.get(block.last, []) if row.strip()]
        form = "(XY..XY)"
    if form.startswith("(X++("):
        ys, rows = _ordinates(_decimal_commas(block, lines), warnings)
        rows = [(i, x * xfactor) for i, x in rows]
        x = _grid(
            ys.size,
            rows,
            _optional(block, "FIRSTX"),
            _optional(block, "LASTX"),
            _optional(block, "DELTAX"),
            xfactor,
            warnings,
        )
    elif form.startswith("(XY..XY)"):
        x, ys = _pairs(block, lines)
        x = x * xfactor
    else:
        raise DataFormatError(
            "This JCAMP table layout is not supported; export it as (XY..XY)."
        )
    _check_count(block, "NPOINTS", ys.size, warnings)
    return x, ys * yfactor


def _column(block: Block, label: str, index: int) -> str:
    parts = [p.strip() for p in block.get(label).split(",")]
    return parts[index] if index < len(parts) else ""


def _ntuples(block: Block, warnings: list[str]):
    """The real page of an NMR NTUPLES block: x, y, x unit, y unit."""
    real = [t for t in block.tables if t[1].replace(" ", "").upper().startswith("(X++(R..R))")]
    if len(real) != 1:
        raise DataFormatError(
            "This file holds no single real spectrum; export the processed 1D spectrum."
        )
    symbols = [s.strip().upper() for s in block.get("SYMBOL").split(",")]
    ix, iy = symbols.index("X"), symbols.index("R")

    def value(label: str, index: int, default=None):
        text = _column(block, label, index)
        return float(text) if text else default

    xfactor = value("FACTOR", ix, 1.0)
    ys, rows = _ordinates(real[0][2], warnings)
    rows = [(i, x * xfactor) for i, x in rows]
    x = _grid(ys.size, rows, value("FIRST", ix), value("LAST", ix), None, xfactor, warnings)
    stated = value("VARDIM", iy)
    if stated is not None and int(stated) != ys.size:
        warnings.append(f"The file states {int(stated)} points but holds {ys.size}.")
    return (
        x,
        ys * value("FACTOR", iy, 1.0),
        _column(block, "UNITS", ix),
        _column(block, "UNITS", iy),
    )


# ---- physics ----------------------------------------------------------------


def _ppm(block: Block, x: np.ndarray, unit: str, warnings: list[str]) -> np.ndarray:
    """Hz to ppm by the observe frequency, then the shift reference only if the file states one."""
    if unit == "ppm":
        return x
    frequency = _optional(block, ".OBSERVEFREQUENCY")
    if not frequency or frequency <= 0:
        raise DataFormatError(
            "The x axis is in Hz without .OBSERVE FREQUENCY; export it in ppm."
        )
    ppm = x / frequency
    parts = [p.strip() for p in block.get(".SHIFTREFERENCE").split(",")]
    point = int(float(parts[-2])) if len(parts) >= 4 else 0
    if 1 <= point <= ppm.size:
        return ppm - ppm[point - 1] + float(parts[-1])
    offset = _optional(block, "$OFFSET")
    if offset is not None:
        return ppm - ppm.max() + offset
    warnings.append("No shift reference is stated; ppm is Hz divided by the observe frequency.")
    return ppm


def _x_axis(block: Block, kind: str, x: np.ndarray, xunits: str, warnings: list[str]):
    unit = _xunit(xunits)
    if kind == "nmr" and unit in ("hz", "ppm"):
        return _ppm(block, x, unit, warnings), "chemical_shift"
    if kind == "xy" and unit == "2theta":
        return x, "two_theta"
    if (unit == "um" or (unit == "cm-1" and kind == "uvvis")) and np.any(x <= 0):
        raise DataFormatError("The x axis has zero or negative values; export the file again.")
    if kind == "ftir" and unit in ("cm-1", "um", "nm"):
        if unit == "nm":
            return x, "wavelength_nm"
        return (1e4 / x if unit == "um" else x), "wavenumber"
    if kind == "uvvis" and unit in ("cm-1", "um", "nm"):
        return {"nm": lambda: x, "um": lambda: x * 1000.0, "cm-1": lambda: 1e7 / x}[
            unit
        ](), "wavelength_nm"
    if kind == "raman" and unit == "cm-1":
        return x, "raman_shift"
    if kind == "raman" and unit == "nm":
        return x, "wavelength_nm"
    shown = xunits or "missing"
    raise DataFormatError(
        f"The x unit ({shown}) does not suit this spectrum; export it with XUNITS set."
    )


def quantity_name(yunits: str) -> str:
    text = yunits.strip()
    key = re.sub(r"[\s().]", "", text).upper()
    percent = " (%)" if "%" in key else ""
    for pattern, name in (
        (r"%?T|%?TRANSMI(TTANCE|SSION)%?", "Transmittance"),
        (r"A|ABS|ABSORBANCE", "Absorbance"),
        (r"%?R|%?REFLECTANCE%?", "Reflectance"),
    ):
        if re.fullmatch(pattern, key):
            return name + percent
    if key in ("", "ARBITRARY", "ARBITRARYUNITS", "AU", "INTENSITY"):
        return "Intensity (a.u.)"
    return text


# ---- reading ----------------------------------------------------------------


def _block_curve(block: Block, raman: bool):
    """x, y, kind, axis, quantity, warnings of one block; None when it is not a spectrum."""
    ntuples = "NTUPLES" in block.records
    xunits, yunits = block.get("XUNITS"), block.get("YUNITS")
    if ntuples:
        symbols = [s.strip().upper() for s in block.get("SYMBOL").split(",")]
        xunits = _column(block, "UNITS", symbols.index("X")) if "X" in symbols else ""
    data_type = block.get("DATATYPE")
    kind, hint = _classify(data_type, xunits, raman, ".OBSERVEFREQUENCY" in block.records)
    if not kind:
        return None, hint
    warnings: list[str] = []
    if ntuples:
        x, y, xunits, yunits = _ntuples(block, warnings)
    else:
        x, y = _xy_table(block, warnings)
    x, axis = _x_axis(block, kind, x, xunits, warnings)
    return (x, y, kind, axis, quantity_name(yunits), warnings), ""


def _has_data(block: Block) -> bool:
    """A spectrum table: peak tables and assignments are not one."""
    if block.tables:
        return any(label != "PEAKTABLE" for label, *_ in block.tables)
    if any(label.startswith("PEAK") for label in block.records):
        return False
    rows = block.body.get(block.last, [])
    return "XUNITS" in block.records and len(rows) > 1 and block.last != "AUDITTRAIL"


def _nothing_to_plot(blocks: list[Block]) -> str:
    for block in blocks:
        hint = _classify(block.get("DATATYPE"), block.get("XUNITS"), False, False)[1]
        if block.get("DATATYPE").upper() not in ("", "LINK") and hint:
            return hint
    return "It holds no spectrum, only other records such as a peak table; export the spectrum."


def _processed_only(blocks: list[Block], warnings: list[str]) -> list[Block]:
    """Leave out dark and reference spectra that were exported next to the processed one."""

    def raw(block: Block) -> bool:
        return block.get("SAMPLEDESCRIPTION").upper() in ("DARK SPECTRUM", "REFERENCE SPECTRUM")

    kept = [b for b in blocks if not raw(b)]
    if kept and len(kept) < len(blocks):
        warnings.append("The dark and reference spectra in this file were not plotted.")
        return kept
    return blocks


def _metadata(block: Block, kind: str) -> dict:
    meta = {"sample_id": block.get("TITLE")}
    if kind == "nmr":
        nucleus = block.get(".OBSERVENUCLEUS").replace("^", "").strip()
        if nucleus:
            meta.update(nucleus=nucleus, group=nucleus)
        rate = _optional(block, ".MASFREQUENCY")
        if rate is not None:
            meta["mas_rate_hz"] = rate
    return meta


@guarded
def read_jcamp(path: Path) -> list[Signal]:
    raw = read_bytes(path)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    blocks = _split_blocks(text.splitlines())
    notes: list[str] = []
    data = _processed_only([b for b in blocks if _has_data(b)], notes)
    if not data:
        raise DataFormatError(f"{path.name}: {_nothing_to_plot(blocks)}")
    raman = "raman" in text[:4096].lower()
    found, hints = [], []
    for block in data:
        result, hint = _block_curve(block, raman)
        if result:
            found.append((block, result))
        else:
            hints.append(hint)
    if not found:
        raise DataFormatError(f"{path.name}: {hints[0]}")
    if len(found) > MAX_CURVES:
        raise DataFormatError(
            f"{path.name} holds {len(found)} spectra; export the ones you need."
        )
    if hints:
        notes.append(f"{len(hints)} blocks that are not spectra were left out.")
    prov = Provenance.of_file(path)
    curves = []
    for number, (block, (x, y, kind, axis, quantity, warnings)) in enumerate(found, 1):
        meta = _metadata(block, kind)
        if len(found) > 1:
            meta["label"] = meta["sample_id"] or f"block {number}"
        meta.setdefault("group", quantity)
        curves.append(curve(prov, x, y, kind, axis, quantity, meta, notes + warnings))
    return curves


FORMATS: list[FormatSpec] = [
    FormatSpec("jcamp.dx", "JCAMP-DX", _detect, read_jcamp),
]
