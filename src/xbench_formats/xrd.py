"""Powder diffraction: PANalytical, Bruker, Rigaku and GSAS files.  The x axis is 2Theta."""

from __future__ import annotations

import re
import struct
import zipfile
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.signals import Signal

from ._curve import (
    check_count,
    curve,
    decode,
    find_all,
    guarded,
    parse_xml,
    read_bytes,
    read_lines,
    tag,
    zip_member,
)
from .base import KEYS, SIGNATURE, FormatSpec, Head, Match

NOT_2THETA = "This is not a 2Theta scan (it moves another axis); export a 2Theta scan instead."
EXPORT_XY = (
    "Export the pattern as two-column text (.xy) or .xrdml from the instrument software."
)
COUNTS = "Intensity (counts)"
CPS = "Intensity (cps)"


def _quantity(unit: str) -> str:
    unit = unit.strip().lower()
    if unit == "cps":
        return CPS
    return COUNTS if unit in ("counts", "count") else "Intensity (a.u.)"


def _is_two_theta(name: str) -> bool:
    return "2theta" in re.sub(r"[\s_-]", "", name.lower()).replace("twotheta", "2theta")


def _xy(path: Path, x, y, quantity: str, **metadata) -> Signal:
    return curve(path, x, y, "two_theta", quantity, "xy", **metadata)


def _number(text: str | None) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _finish(curves: list[Signal], skipped: int, path: Path) -> list[Signal]:
    """Refuse a file with no 2Theta scan; say so when only some were left out."""
    if not curves:
        raise DataFormatError(
            NOT_2THETA if skipped else "The file holds no scan; export it again.", path=path
        )
    if skipped:
        note = f"{skipped} scan(s) that do not move 2Theta were left out."
        curves = [
            c.evolve(
                metadata={**c.metadata, "warnings": [*c.metadata.get("warnings", []), note]}
            )
            for c in curves
        ]
    if len(curves) > 1:
        curves = [
            c.evolve(metadata={**c.metadata, "label": c.metadata.get("label") or f"scan {i}"})
            for i, c in enumerate(curves, 1)
        ]
    return curves


# ---- PANalytical XRDML -----------------------------------------------------


def _detect_xrdml(head: Head) -> Match | None:
    if b"<xrdMeasurements" in head.raw or "<xrdMeasurements" in head.text:
        return Match(SIGNATURE, "the file contains <xrdMeasurements", "xy")
    return None


def _text_of(element, name: str) -> str | None:
    found = find_all(element, name)
    return found[0].text if found else None


def _two_theta_positions(points, size: int) -> np.ndarray | None:
    """The 2Theta value of every point, or None when 2Theta stands still or is not given."""
    for positions in find_all(points, "positions"):
        if positions.get("axis") != "2Theta":
            continue
        listed = _text_of(positions, "listPositions")
        start, end = _text_of(positions, "startPosition"), _text_of(positions, "endPosition")
        if listed is not None:
            values = np.array(listed.split(), dtype=float)
            if values.size != size:
                raise ValueError("positions and intensities differ in number")
            return values if np.ptp(values) > 0 else None
        if start is not None and end is not None and float(start) != float(end):
            return np.linspace(float(start), float(end), size)
    return None


def _xrdml_scan(scan, path: Path, wavelength: float | None) -> Signal | None:
    axis = scan.get("scanAxis", "")
    if axis not in ("", "Gonio") and not _is_two_theta(axis):
        return None
    points = find_all(scan, "dataPoints")[0]
    values = find_all(points, "intensities") or find_all(points, "counts")
    element = values[0]
    y = np.array(element.text.split(), dtype=float)
    x = _two_theta_positions(points, y.size)
    if x is None:
        return None
    warnings = []
    factors = _text_of(points, "beamAttenuationFactors")
    if factors is not None and tag(element) == "counts":
        factor = np.array(factors.split(), dtype=float)
        if factor.size not in (1, y.size):
            raise ValueError("attenuation factors and counts differ in number")
        y = y * factor
        warnings.append(
            "The raw counts were multiplied by the beam attenuation factors stored in the file."
        )
    times = _text_of(points, "commonCountingTime") or _text_of(points, "countingTimes")
    seconds = float(np.mean(np.array(times.split(), dtype=float))) if times else None
    return _xy(
        path,
        x,
        y,
        _quantity(element.get("unit", "")),
        wavelength_A=wavelength,
        counting_time_s=seconds,
        warnings=warnings,
    )


@guarded
def _read_xrdml(path: Path) -> list[Signal]:
    root = parse_xml(read_bytes(path), path)
    curves, skipped = [], 0
    for measurement in find_all(root, "xrdMeasurement"):
        if "area" in measurement.get("measurementType", "").lower():
            raise DataFormatError(
                "This is an area (map) measurement; export single 2Theta scans instead.",
                path=path,
            )
        wavelength = _number(_text_of(measurement, "kAlpha1"))
        for scan in find_all(measurement, "scan"):
            found = _xrdml_scan(scan, path, wavelength)
            if found is None:
                skipped += 1
            else:
                curves.append(found)
                check_count(len(curves), path)
    return _finish(curves, skipped, path)


# ---- Bruker BRML -----------------------------------------------------------


def _detect_brml(head: Head) -> Match | None:
    names = [n.rsplit("/", 1)[-1] for n in head.zip_names]
    if "DataContainer.xml" in names and any(re.fullmatch(r"RawData\d+\.xml", n) for n in names):
        return Match(SIGNATURE, "ZIP archive with DataContainer.xml and RawData files", "xy")
    return None


def _brml_columns(route) -> dict[str, int]:
    """Column number of each quantity in a Datum row, taken from the DataViews table."""
    columns: dict[str, int] = {}
    for view in find_all(route, "RawDataView"):
        start, length = int(view.get("Start")), int(view.get("Length"))
        logic = view.get("LogicName", "")
        if logic in ("MeasuredTime", "AbsorptionFactor"):
            columns[logic] = start
        for index, field in enumerate(find_all(view, "FieldDefinitions")):
            columns[field.get("FieldName", "")] = start + index
        for recording in find_all(view, "Recording"):
            if (
                recording.get("LogicName") != "ScanCounter"
                and recording.get("Category") != "Count"
            ):
                continue
            size = [
                (_number(_text_of(s, "X")), _number(_text_of(s, "Y")))
                for s in find_all(recording, "Size")
            ]
            if length != 1 or any(x != 1 or y != 1 for x, y in size):
                raise DataFormatError(
                    "The file holds detector frames (1D or 2D detector); "
                    "integrate them in DIFFRAC.EVA and export .xy."
                )
            columns["counts"] = start
    return columns


def _brml_route(route, path: Path, wavelength: float | None) -> Signal | None:
    columns = _brml_columns(route)
    if "TwoTheta" not in columns or "counts" not in columns:
        return None
    rows = [d.text.split(",") for d in find_all(route, "Datum")]
    if len({len(r) for r in rows}) != 1:
        raise ValueError("uneven data rows")
    planned = _number(_text_of(route, "MeasurementPoints"))
    if planned is not None and len(rows) > planned:
        raise ValueError("more rows than planned points")
    table = np.array(rows, dtype=float)
    x = table[:, columns["TwoTheta"]]
    if np.ptp(x) == 0:
        return None
    y = table[:, columns["counts"]]
    warnings = []
    if "AbsorptionFactor" in columns:
        factor = table[:, columns["AbsorptionFactor"]]
        if np.any(factor != 1):
            y = y * factor
            warnings.append(
                "The counts were multiplied by the absorber factor stored in the file."
            )
    if planned is not None and len(rows) < planned:
        warnings.append(
            f"The scan stopped early: {len(rows)} of {int(planned)} points were measured."
        )
    seconds = (
        float(np.mean(table[:, columns["MeasuredTime"]])) if "MeasuredTime" in columns else None
    )
    return _xy(
        path, x, y, COUNTS, wavelength_A=wavelength, counting_time_s=seconds, warnings=warnings
    )


@guarded
def _read_brml(path: Path) -> list[Signal]:
    curves, skipped = [], 0
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if re.search(r"(^|/)RawData\d+\.xml$", n)]
        names.sort(key=lambda n: [int(d) for d in re.findall(r"\d+", n)])
        check_count(len(names), path)
        for name in names:
            root = parse_xml(zip_member(archive, name, path), path)
            alpha = find_all(root, "WaveLengthAlpha1")
            wavelength = _number(alpha[0].get("Value")) if alpha else None
            for route in find_all(root, "DataRoute"):
                found = _brml_route(route, path, wavelength)
                if found is None:
                    skipped += 1
                else:
                    curves.append(found)
    return _finish(curves, skipped, path)


# ---- Bruker binary RAW -----------------------------------------------------


def _detect_raw(head: Head) -> Match | None:
    for magic in (b"RAW1.01", b"RAW4.00"):
        if head.raw.startswith(magic):
            return Match(SIGNATURE, f"file signature {magic.decode()}", "xy")
    if head.suffix != ".raw":
        return None
    if head.raw.startswith(b"RAW_1"):
        return Match(
            SIGNATURE, "STOE raw signature", "xy", "STOE raw files are not read. " + EXPORT_XY
        )
    if head.raw.startswith((b"RAW ", b"RAW2")) and head.is_binary:
        return Match(
            SIGNATURE,
            "older Bruker RAW signature",
            "xy",
            "This older Bruker RAW version is not read. " + EXPORT_XY,
        )
    return None


def _raw1(data: bytes, path: Path) -> list[Signal]:
    ranges = struct.unpack_from("<i", data, 12)[0]
    if ranges < 1:
        raise ValueError("no ranges")
    check_count(ranges, path)
    alpha1 = struct.unpack_from("<d", data, 624)[0]
    curves, skipped, offset = [], 0, 712
    for _ in range(ranges):
        header, steps = struct.unpack_from("<ii", data, offset)
        start = struct.unpack_from("<d", data, offset + 16)[0]
        step = struct.unpack_from("<d", data, offset + 176)[0]
        seconds = struct.unpack_from("<f", data, offset + 192)[0]
        scan_type = struct.unpack_from("<i", data, offset + 196)[0]
        record, extra = struct.unpack_from("<ii", data, offset + 252)
        begin = offset + header + extra
        if (
            header < 304
            or extra < 0
            or record != 4
            or steps < 1
            or begin + 4 * steps > len(data)
        ):
            raise ValueError("range header does not fit the file")
        offset = begin + 4 * steps
        # 0 locked coupled, 1 unlocked coupled, 2 detector scan: the scans that move 2Theta.
        if scan_type not in (0, 1, 2):
            skipped += 1
            continue
        if not 0 < abs(step) < 10 or not -10 < start < 180:
            raise ValueError("impossible scan range")
        y = np.frombuffer(data, "<f4", steps, begin)
        curves.append(
            _xy(
                path,
                start + step * np.arange(steps),
                y,
                COUNTS,
                counting_time_s=seconds,
                wavelength_A=alpha1 if 0.2 < alpha1 < 2.6 else None,
            )
        )
    if offset != len(data):
        raise ValueError("data after the last range")
    return _finish(curves, skipped, path)


def _raw4_config(data: bytes) -> tuple[int, float | None]:
    """Skip the file-level segments: start of the first range, and the Ka1 wavelength."""
    offset, wavelength = 61, None
    while True:
        kind, length = struct.unpack_from("<II", data, offset)
        if kind not in (10, 30, 60):
            return offset, wavelength
        if length < 8 or offset + length > len(data):
            raise ValueError("segment does not fit the file")
        if kind == 30 and length >= 88:
            value = struct.unpack_from("<d", data, offset + 80)[0]
            wavelength = value if 0.2 < value < 2.6 else None
        offset += length


def _raw4_values(data: bytes, begin: int, steps: int, record: int, path: Path) -> np.ndarray:
    if record == 4:
        return np.frombuffer(data, "<f4", steps, begin)
    pairs = (
        np.frombuffer(data, [("y", "<f4"), ("one", "<i4")], steps, begin)
        if record == 8
        else None
    )
    if pairs is None or np.any(pairs["one"] != 1):
        raise DataFormatError(
            "This RAW4.00 data layout is not understood. " + EXPORT_XY, path=path
        )
    return pairs["y"]


def _raw4(data: bytes, path: Path) -> list[Signal]:
    offset, wavelength = _raw4_config(data)
    curves, skipped = [], 0
    while offset < len(data):
        name = data[offset + 32 : offset + 56].split(b"\0")[0].decode("latin-1").strip().lower()
        start, step = struct.unpack_from("<2d", data, offset + 72)
        steps = struct.unpack_from("<I", data, offset + 88)[0]
        record, extra = struct.unpack_from("<II", data, offset + 136)
        begin = offset + 160 + extra
        if steps < 1 or record < 4 or begin + record * steps > len(data):
            raise ValueError("range header does not fit the file")
        offset = begin + record * steps
        if name not in ("locked coupled", "unlocked coupled", "2theta", "detector scan"):
            skipped += 1
            continue
        if not 0 < abs(step) < 10 or not -10 < start < 180:
            raise ValueError("impossible scan range")
        y = _raw4_values(data, begin, steps, record, path)
        warnings, quantity = [], COUNTS
        if np.any(y < 0):
            quantity = "Intensity (a.u.)"
            warnings.append(
                "The file holds negative values, so it was processed before it was saved."
            )
        curves.append(
            _xy(
                path,
                start + step * np.arange(steps),
                y,
                quantity,
                wavelength_A=wavelength,
                warnings=warnings,
            )
        )
        check_count(len(curves), path)
    return _finish(curves, skipped, path)


@guarded
def _read_raw(path: Path) -> list[Signal]:
    data = read_bytes(path)
    if data.startswith(b"RAW1.01"):
        return _raw1(data, path)
    if data.startswith(b"RAW4.00"):
        return _raw4(data, path)
    raise DataFormatError("This RAW version is not read. " + EXPORT_XY, path=path)


# ---- Bruker UXD ------------------------------------------------------------

_UXD_DATA = ("_2THETACOUNTS", "_2THETACPS", "_COUNTS", "_CPS")
_UXD_DRIVES = (
    "COUPLED",
    "2THETA",
    "LOCKED COUPLED",
    "UNLOCKED COUPLED",
    "DETSCAN",
    "2THETA/THETA",
)


def _detect_uxd(head: Head) -> Match | None:
    if any(line.startswith(("_FILEVERSION", *_UXD_DATA[:2])) for line in head.lines):
        return Match(SIGNATURE, "Bruker UXD keywords (_FILEVERSION)", "xy")
    return None


def _uxd_ranges(lines: list[str]) -> list[tuple[dict[str, str], str, list[str]]]:
    keys: dict[str, str] = {}
    ranges: list[tuple[dict[str, str], str, list[str]]] = []
    values: list[str] | None = None
    for line in map(str.strip, lines):
        if not line or line.startswith(";"):
            continue
        if not line.startswith("_"):
            if values is None:
                raise ValueError("numbers before a data keyword")
            values.append(line)
            continue
        name, _, value = line.partition("=")
        name = name.strip().upper()
        if name in _UXD_DATA:
            values = []
            ranges.append((dict(keys), name, values))
        else:
            keys[name], values = value.strip().strip("'\""), None
    return ranges


def _uxd_range(keys: dict[str, str], marker: str, rows: list[str], path: Path) -> Signal | None:
    drive = keys.get("_DRIVE", "").upper()
    if drive and drive not in _UXD_DRIVES:
        return None
    paired = marker.startswith("_2THETA")
    if paired:
        table = np.array([r.split() for r in rows], dtype=float)
        x, y = table[:, 0], table[:, 1]
    else:
        if not drive:
            return None
        y = np.array(" ".join(rows).replace(",", " ").split(), dtype=float)
        x = float(keys["_START"]) + float(keys["_STEPSIZE"]) * np.arange(y.size)
    count = _number(keys.get("_STEPCOUNT"))
    if count is not None and count != y.size:
        raise ValueError("fewer points than _STEPCOUNT")
    return _xy(
        path,
        x,
        y,
        CPS if marker.endswith("CPS") else COUNTS,
        wavelength_A=_number(keys.get("_WL1")),
        counting_time_s=_number(keys.get("_STEPTIME")),
    )


@guarded
def _read_uxd(path: Path) -> list[Signal]:
    found = [_uxd_range(*part, path) for part in _uxd_ranges(read_lines(path))]
    return _finish([c for c in found if c is not None], found.count(None), path)


# ---- Rigaku RAS and RASX ---------------------------------------------------


def _detect_ras(head: Head) -> Match | None:
    if head.raw.lstrip(b"\xef\xbb\xbf").startswith(b"*RAS_DATA_START"):
        return Match(SIGNATURE, "first line is *RAS_DATA_START", "xy")
    return None


def _three_columns(rows: list[str]) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Angle, intensity times attenuator factor, and the warning that goes with a factor."""
    split = [r.split() for r in rows]
    if len({len(r) for r in split}) != 1 or len(split[0]) not in (2, 3):
        raise ValueError("uneven data rows")
    table = np.array(split, dtype=float)
    if table.shape[1] == 2 or np.all(table[:, 2] == 1):
        return table[:, 0], table[:, 1], []
    return (
        table[:, 0],
        table[:, 1] * table[:, 2],
        ["The intensities were multiplied by the attenuator factor in the third column."],
    )


def _ras_scan(keys: dict[str, str], rows: list[str], path: Path) -> Signal | None:
    axis = keys.get("*MEAS_SCAN_AXIS_X_INTERNAL") or keys.get("*MEAS_SCAN_AXIS_X", "")
    if not _is_two_theta(axis):
        return None
    x, y, warnings = _three_columns(rows)
    unit = keys.get("*MEAS_SCAN_UNIT_Y") or keys.get("*DISP_UNIT_Y", "")
    return _xy(
        path,
        x,
        y,
        _quantity(unit),
        warnings=warnings,
        wavelength_A=_number(keys.get("*HW_XG_WAVE_LENGTH_ALPHA1")),
    )


@guarded
def _read_ras(path: Path) -> list[Signal]:
    curves, skipped, keys, rows, ended = [], 0, {}, None, False
    for line in map(str.strip, read_lines(path)):
        if line == "*RAS_HEADER_START":
            keys = {}
        elif line == "*RAS_INT_START":
            rows = []
        elif line == "*RAS_INT_END":
            found = _ras_scan(keys, rows, path)
            rows = None
            if found is None:
                skipped += 1
            else:
                curves.append(found)
                check_count(len(curves), path)
        elif line == "*RAS_DATA_END":
            ended = True
        elif rows is not None:
            rows.append(line)
        elif line.startswith("*"):
            name, _, value = line.partition(" ")
            keys[name] = value.strip().strip('"')
    if not ended or rows is not None:
        raise ValueError("the file ends before *RAS_DATA_END")
    return _finish(curves, skipped, path)


def _detect_rasx(head: Head) -> Match | None:
    if any(re.fullmatch(r"Data\d+/Profile\d+\.txt", n) for n in head.zip_names):
        return Match(SIGNATURE, "ZIP archive with Data0/Profile0.txt (Rigaku RASX)", "xy")
    return None


def _rasx_scan(archive: zipfile.ZipFile, profile: str, path: Path) -> Signal | None:
    folder = profile.rsplit("/", 1)[0] + "/"
    names = [
        n
        for n in archive.namelist()
        if n.startswith(folder) and "Conditions" in n and n.endswith(".xml")
    ]
    if not names:
        raise DataFormatError(
            "The file does not say which axis was scanned; export .ras from SmartLab Studio.",
            path=path,
        )
    root = parse_xml(zip_member(archive, names[0], path), path)
    info = find_all(root, "ScanInformation")[0]
    if not _is_two_theta(_text_of(info, "AxisName") or ""):
        return None
    text = decode(zip_member(archive, profile, path))
    x, y, warnings = _three_columns([r for r in text.splitlines() if r.strip()])
    stop, step = _number(_text_of(info, "Stop")), _number(_text_of(info, "Step"))
    if stop is not None and step and x[-1] < stop - 1.5 * abs(step) and x[-1] > x[0]:
        warnings = [*warnings, "The profile ends before the planned stop angle."]
    return _xy(
        path,
        x,
        y,
        _quantity(_text_of(info, "IntensityUnit") or ""),
        warnings=warnings,
        wavelength_A=_number(_text_of(root, "WavelengthKalpha1")),
    )


@guarded
def _read_rasx(path: Path) -> list[Signal]:
    curves, skipped = [], 0
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if re.fullmatch(r"Data\d+/Profile\d+\.txt", n)]
        names.sort(key=lambda n: [int(d) for d in re.findall(r"\d+", n)])
        check_count(len(names), path)
        for name in names:
            found = _rasx_scan(archive, name, path)
            if found is None:
                skipped += 1
            else:
                curves.append(found)
    return _finish(curves, skipped, path)


# ---- Rigaku ASC ------------------------------------------------------------


def _asc_key(line: str) -> tuple[str, str]:
    name, _, value = line.partition("=")
    return name.strip().upper(), value.strip()


def _detect_asc(head: Head) -> Match | None:
    names = {_asc_key(line)[0] for line in head.lines if line.startswith("*")}
    if {"*TYPE", "*CLASS"} <= names or {"*START", "*STEP", "*COUNT"} <= names:
        return Match(KEYS, "Rigaku keywords (*TYPE, *START, *STEP, *COUNT)", "xy")
    return None


def _asc_scan(keys: dict[str, str], values: list[str], path: Path) -> Signal | None:
    axis = keys.get("*SCAN_AXIS") or keys.get("*SCAN_MODE", "")
    if not _is_two_theta(axis):
        return None
    y = np.array(values, dtype=float)
    start, stop, step = (float(keys[k]) for k in ("*START", "*STOP", "*STEP"))
    if y.size != int(keys["*COUNT"]):
        raise ValueError("fewer values than *COUNT")
    x = start + step * np.arange(y.size)
    if y.size and abs(x[-1] - stop) > 1.5 * abs(step):
        raise ValueError("*START, *STEP and *STOP disagree")
    return _xy(
        path,
        x,
        y,
        _quantity(keys.get("*YUNIT", "")),
        wavelength_A=_number(keys.get("*WAVE_LENGTH1")),
    )


@guarded
def _read_asc(path: Path) -> list[Signal]:
    keys: dict[str, str] = {}
    values: list[str] | None = None
    curves, skipped = [], 0
    for line in map(str.strip, read_lines(path)):
        if line == "*END":
            found = _asc_scan(keys, values or [], path)
            values = None
            if found is None:
                skipped += 1
            else:
                curves.append(found)
                check_count(len(curves), path)
        elif line.startswith("*"):
            name, value = _asc_key(line)
            keys[name] = value
            if name == "*COUNT":
                values = []
        elif line and values is not None:
            values.extend(v.strip() for v in line.split(",") if v.strip())
    if values is not None:
        raise ValueError("the file ends before *END")
    return _finish(curves, skipped, path)


# ---- GSAS powder data ------------------------------------------------------

_BANK = re.compile(r"^BANK\s+\d+\s+(\d+)\s+(\d+)\s+([A-Z_]+)(.*)$")


def _detect_gsas(head: Head) -> Match | None:
    for line in head.lines:
        found = _BANK.match(line)
        if found:
            hint = (
                ""
                if found[3] in ("CONS", "CONST")
                else (
                    "Time-of-flight GSAS data have no 2Theta axis; "
                    "export them from GSAS as text."
                )
            )
            return Match(SIGNATURE, "GSAS BANK line", "xy", hint)
    return None


def _gsas_bank(match: re.Match, records: list[str], path: Path) -> Signal:
    channels = int(match[1])
    words = match[4].split()
    if match[3] not in ("CONS", "CONST"):
        raise DataFormatError(
            "Time-of-flight GSAS data have no 2Theta axis; export them as text.", path=path
        )
    form = words[-1] if words and words[-1].isalpha() else "STD"
    # The record count on the BANK line can be one short, so the channels are what is checked.
    records = [r.rstrip() for r in records if r.strip()]
    if not 0 < channels <= 80 * len(records):
        raise ValueError("fewer records than the BANK line says")
    sigma = None
    if form == "FXYE":
        table = np.array([r.split() for r in records if r], dtype=float)
        if table.shape != (channels, 3):
            raise ValueError("FXYE needs x, y and esd for every channel")
        x, y, sigma = table[:, 0] / 100, table[:, 1], table[:, 2]
    elif form in ("STD", "ESD"):
        if any(len(r) % 8 for r in records):
            raise ValueError("a record is cut short")
        fields = [r[i : i + 8] for r in records for i in range(0, len(r), 8)]
        if form == "STD":
            y = np.array([f[2:] for f in fields if f[2:].strip()], dtype=float)
        else:
            pairs = np.array([f for f in fields if f.strip()], dtype=float)
            y, sigma = pairs[0::2], pairs[1::2]
        if y.size != channels:
            raise ValueError("fewer points than the BANK line says")
        x = (float(words[0]) + float(words[1]) * np.arange(channels)) / 100
    else:
        raise DataFormatError(
            f"GSAS {form} records are not read; convert the file to STD, ESD or FXYE.",
            path=path,
        )
    return curve(
        path,
        x,
        y,
        "two_theta",
        COUNTS if form == "STD" else "Intensity (a.u.)",
        "xy",
        sigma=sigma,
    )


@guarded
def _read_gsas(path: Path) -> list[Signal]:
    lines = decode(read_bytes(path)).splitlines()
    starts = [(i, m) for i, m in enumerate(map(_BANK.match, lines)) if m]
    check_count(len(starts), path)
    ends = [i for i, _ in starts[1:]] + [len(lines)]
    return _finish(
        [
            _gsas_bank(m, lines[i + 1 : end], path)
            for (i, m), end in zip(starts, ends, strict=True)
        ],
        0,
        path,
    )


FORMATS: list[FormatSpec] = [
    FormatSpec("xrd.xrdml", "PANalytical XRDML", _detect_xrdml, _read_xrdml),
    FormatSpec("xrd.brml", "Bruker BRML", _detect_brml, _read_brml),
    FormatSpec("xrd.raw", "Bruker or STOE RAW", _detect_raw, _read_raw),
    FormatSpec("xrd.uxd", "Bruker UXD", _detect_uxd, _read_uxd),
    FormatSpec("xrd.ras", "Rigaku RAS", _detect_ras, _read_ras),
    FormatSpec("xrd.rasx", "Rigaku RASX", _detect_rasx, _read_rasx),
    FormatSpec("xrd.asc", "Rigaku ASC", _detect_asc, _read_asc),
    FormatSpec("xrd.gsas", "GSAS powder data", _detect_gsas, _read_gsas),
]
