"""Text exports of instruments, titled tables and plain tables."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.signals import Axis, Signal

from ._curve import guarded
from .base import KEYS, MAX_CURVES, MAX_LINES, SIGNATURE, TABLE, TITLES, FormatSpec, Head, Match
from .head import split_lines
from .text import TextTable, column_role, decode, number, parse_table, split_cells, unit_key

# role of the x column: (kind, axis name, axis unit, high to low)
X_ROLES = {
    "two_theta": ("xy", "two_theta", "°", False),
    "theta": ("xy", "theta", "°", False),
    "wavelength_nm": ("uvvis", "wavelength_nm", "nm", False),
    "wavenumber": ("ftir", "wavenumber", "cm⁻¹", True),
    "raman_shift": ("raman", "raman_shift", "cm⁻¹", False),
    "binding_energy": ("xps", "binding_energy", "eV", True),
    "kinetic_energy": ("xps", "kinetic_energy", "eV", False),
    "chemical_shift": ("nmr", "chemical_shift", "ppm", True),
    "magnetic_field": ("epr.cw", "magnetic_field", "mT", False),
}
ORDINATES = ("absorbance", "transmittance", "reflectance")
# y roles that go with each kind, best first
Y_ROLES = {
    "xy": ("intensity", "unknown"),
    "uvvis": (*ORDINATES, "intensity"),
    "ftir": ORDINATES,
    "raman": ("intensity", "unknown", *ORDINATES),
    "xps": ("intensity", "unknown"),
    "nmr": ("intensity", "unknown"),
    "epr.cw": ("intensity", "unknown"),
}
# the technique chosen by name or setting: the x role of an untitled table
NAMED_X = {
    "xrd": "two_theta",
    "uvvis": "wavelength_nm",
    "xps": "binding_energy",
    "ftir": "wavenumber",
    "raman": "raman_shift",
    "nmr": "chemical_shift",
    "epr": "magnetic_field",
}
TECHNIQUES = {
    "xy": "XRD",
    "uvvis": "UV-vis",
    "xps": "XPS",
    "ftir": "FTIR",
    "raman": "Raman",
    "nmr": "NMR",
    "epr.cw": "EPR",
    "table": "Table",
}
THETA = "The x column says theta, not 2 theta; check that these are 2θ angles."
KINETIC = "The energy is kinetic energy and was not converted to binding energy."
COUNTS = "Only detector counts are in the file; they are plotted as counts."
NOT_DATA = {
    ".py",
    ".js",
    ".md",
    ".json",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".htm",
    ".log",
    ".ini",
    ".cfg",
    ".toml",
    ".bat",
    ".sh",
    ".cmd",
    ".info",
    ".cif",
    ".tex",
    ".r",
    ".m",
}
DATA_SUFFIXES = {".txt", ".csv", ".dat", ".asc", ".xy", ".tsv", ".prn", ""}


def _signal(x, y, role: str, quantity: str, **metadata) -> Signal:
    """One curve. x is stored in the unit of its axis; role "" is an axis nobody named."""
    kind, axis, unit, reverse = X_ROLES.get(role, ("table", "x", "", False))
    x, y = np.asarray(x, float), np.asarray(y, float)
    keep = ~(np.isnan(x) & np.isnan(y))
    if not keep.any():
        raise DataFormatError("The file holds no numbers to plot; export it again.")
    metadata = {key: value for key, value in metadata.items() if value}
    return Signal(
        data=y[keep],
        axes=(Axis(axis, x[keep], unit, reversed=reverse),),
        kind=DataKind(kind) if kind in DataKind else None,
        quantity=quantity,
        metadata=metadata,
    )


def _quantity(name: str, unit: str, role: str) -> str:
    percent = "%" in unit or "%" in name
    if role == "absorbance":
        return "Absorbance"
    if role in ("transmittance", "reflectance"):
        return role.capitalize() + (" (%)" if percent else "")
    if unit_key(unit) == "counts" or "count" in name.lower():
        return "Intensity (counts)"
    return "Intensity (a.u.)"


def _roles(table: TextTable) -> list[str]:
    return [
        column_role(name, unit) for name, unit in zip(table.names, table.units, strict=False)
    ]


def _pick(table: TextTable) -> tuple[int, int, str] | None:
    """(x column, y column, x role) when the titles name one of the tests."""
    roles = _roles(table)
    for i, role in enumerate(roles):
        if role not in X_ROLES:
            continue
        wanted = Y_ROLES[X_ROLES[role][0]]
        found = [
            (wanted.index(r), j)
            for j, r in enumerate(roles)
            if j != i and r in wanted and r != "unknown"
        ]
        if found:
            return i, min(found)[1], role
        if "unknown" in wanted and i + 1 < len(roles) and roles[i + 1] == "unknown":
            return i, i + 1, role
    return None


def _field_to_mt(x: np.ndarray, name: str, unit: str) -> np.ndarray:
    unit = unit_key(unit)
    if unit in ("g", "gauss") or re.search(r"(?<![a-z])(gauss|g)(?![a-z])", name.lower()):
        return x / 10
    return x * 1000 if unit == "t" else x


def _column_signal(table: TextTable, i: int, j: int, role: str, warnings: list[str]) -> Signal:
    x, y = table.data[:, i], table.data[:, j]
    name, unit = (table.names[j], table.units[j]) if table.names else ("", "")
    y_role = column_role(name, unit)
    if role == "magnetic_field" and table.names:
        x = _field_to_mt(x, table.names[i], table.units[i])
    if role == "theta":
        warnings.append(THETA)
    if role == "kinetic_energy":
        warnings.append(KINETIC)
    signal = _signal(x, y, role, _quantity(name, unit, y_role), warnings=warnings)
    after = _roles(table)[j + 1 : j + 2] if table.names else []
    if after == ["sigma"]:
        keep = ~(np.isnan(x) & np.isnan(y))
        signal = signal.evolve(sigma=table.data[keep, j + 1])
    return signal


def _read_titled(path: Path) -> list[Signal]:
    table = parse_table(decode(path))
    picked = _pick(table)
    if picked is None:
        raise DataFormatError(
            "The column titles do not name a measurement; check the header of the file."
        )
    i, j, role = picked
    warnings = list(table.notes)
    if table.data.shape[1] > 2:
        warnings.append(
            f"Only the columns {table.names[i]!r} and {table.names[j]!r} are plotted."
        )
    return [_column_signal(table, i, j, role, warnings)]


def _named_reader(role: str):
    def read(path: Path) -> list[Signal]:
        table = parse_table(decode(path))
        warnings = list(table.notes)
        if table.data.shape[1] > 2:
            warnings.append("Only the first two columns are plotted.")
        if role and not table.names:
            warnings.append(
                f"The file states no units; x was taken as {role.replace('_', ' ')}"
                f" in {X_ROLES[role][2]}."
            )
        return [_column_signal(table, 0, 1, role, warnings)]

    return read


def _detect_titled(kind: str):
    def detect(head: Head) -> Match | None:
        if head.is_binary or head.suffix in NOT_DATA:
            return None
        table = parse_table(head.text)
        picked = _pick(table)
        if picked is None or X_ROLES[picked[2]][0] != kind:
            return None
        names = f"{table.names[picked[0]]!r} and {table.names[picked[1]]!r}"
        return Match(
            TITLES, f"the column titles {names} name a {TECHNIQUES[kind]} measurement", kind
        )

    return detect


def _detect_plain(head: Head) -> Match | None:
    if head.is_binary or head.suffix in NOT_DATA:
        return None
    try:
        table = parse_table(head.text)
    except DataFormatError as error:
        if str(error).startswith("The commas"):
            return Match(
                TABLE, "it is a table of numbers with commas", "table", hint=str(error)
            )
        return None
    if len(table.data) < 5 and head.suffix not in DATA_SUFFIXES:
        return None
    return Match(
        TABLE, f"it holds a table of numbers with {table.data.shape[1]} columns", "table"
    )


# ---- Avantes --------------------------------------------------------------


def _detect_avantes(head: Head) -> Match | None:
    for first, second in zip(head.lines, head.lines[1:], strict=False):
        if re.match(r"\s*Wave\s*;", first) and second.lstrip().startswith("[nm]"):
            return Match(KEYS, "it has the Wave / [nm] header of an Avantes export", "uvvis")
    return None


def _read_avantes(path: Path) -> list[Signal]:
    lines = split_lines(decode(path))
    start = next((i for i, line in enumerate(lines) if re.match(r"\s*Wave\s*;", line)), None)
    if start is None:
        raise DataFormatError("The Avantes column titles are missing; export the file again.")
    table = parse_table("\n".join(lines[start + 2 :]))
    names = [name.strip() for name in lines[start].split(";")][: table.data.shape[1]]
    lower = [name.lower() for name in names]
    words = ("transmittance", "reflectance", "absorbance", "irradiance")
    column = next(
        (i for i, name in enumerate(lower) if any(word in name for word in words)), None
    )
    warnings = list(table.notes)
    if column is None:
        column = next((lower.index(n) for n in ("scope", "sample") if n in lower), 1)
        quantity = "Intensity (counts)"
        warnings.append(COUNTS)
    else:
        units = lines[start + 1].split(";")
        unit = units[column] if column < len(units) else ""
        role = column_role(names[column], unit.strip().strip("[]"))
        quantity = _quantity(names[column], unit, role) if role in ORDINATES else names[column]
    return [
        _signal(
            table.data[:, 0],
            table.data[:, column],
            "wavelength_nm",
            quantity,
            warnings=warnings,
        )
    ]


# ---- Ocean Optics ---------------------------------------------------------

_OCEAN = re.compile(r"SpectraSuite|OOIBase32|OceanView|^Jaz .*File")
_OCEAN_SUFFIX = {
    ".transmission": "Transmittance (%)",
    ".reflectance": "Reflectance (%)",
    ".reflect": "Reflectance (%)",
    ".absorbance": "Absorbance",
    ".scope": "Intensity (counts)",
    ".irradiance": "Irradiance",
}


def _detect_ocean(head: Head) -> Match | None:
    marked = any(line.startswith(">>>>>") for line in head.lines)
    named = any(_OCEAN.search(line) for line in head.lines[:3])
    if marked and (named or "spectr" in head.text.lower()):
        return Match(
            SIGNATURE, "it is an Ocean Optics spectrum file with >>>>> data markers", "uvvis"
        )
    return None


def _read_ocean(path: Path) -> list[Signal]:
    lines = split_lines(decode(path))
    marks = [i for i, line in enumerate(lines) if line.startswith(">>>>>")]
    if not marks:
        raise DataFormatError("The data marker >>>>> is missing; export the spectrum again.")
    block = lines[marks[0] + 1 : marks[1] if len(marks) > 1 else len(lines)]
    table = parse_table("\n".join(block))
    titles = block[0].split() if block else []
    width = table.data.shape[1]
    column = titles.index("P") if "P" in titles[:width] else width - 1
    header = "\n".join(lines[: marks[0]])
    warnings = list(table.notes)
    quantity = _OCEAN_SUFFIX.get(path.suffix.lower())
    if quantity is None and "Irradiance" in lines[0]:
        quantity = "Irradiance"
    if quantity is None:
        quantity = "Intensity (a.u.)"
        warnings.append(
            "The file does not say whether the values are counts, transmittance or absorbance."
        )
    mode = re.search(r"XAxis mode:\s*(\w+)", header)
    role = {"raman": "raman_shift", "wavenumbers": "wavenumber"}.get(
        mode.group(1).lower() if mode else "", "wavelength_nm"
    )
    return [_signal(table.data[:, 0], table.data[:, column], role, quantity, warnings=warnings)]


# ---- CRAIC, Shimadzu and paired columns -----------------------------------


def _detect_craic(head: Head) -> Match | None:
    if any(line.startswith("SciMode:") for line in head.lines[:5]):
        return Match(SIGNATURE, "it has the SciMode line of a CRAIC export", "uvvis")
    return None


def _read_craic(path: Path) -> list[Signal]:
    text = decode(path)
    table = parse_table(text)
    lines = split_lines(text)
    mode = lines[1].strip() if len(lines) > 1 else ""
    role = column_role(mode)
    quantity = _quantity(mode, "%", role) if role in ORDINATES else "Intensity (a.u.)"
    return [
        _signal(
            table.data[:, 0],
            table.data[:, 1],
            "wavelength_nm",
            quantity,
            warnings=list(table.notes),
        )
    ]


def _detect_shimadzu(head: Head) -> Match | None:
    if any('"Wavelength nm."' in line for line in head.lines[:3]):
        return Match(KEYS, 'it has the "Wavelength nm." title of a Shimadzu export', "uvvis")
    return None


def _read_shimadzu(path: Path) -> list[Signal]:
    table = parse_table(decode(path))
    columns = range(1, table.data.shape[1])
    if len(columns) > MAX_CURVES:
        raise DataFormatError(
            f"The file holds {len(columns)} spectra; export the ones you want to plot."
        )
    signals = []
    for j in columns:
        name = table.names[j] if table.names else ""
        signals.append(
            _signal(
                table.data[:, 0],
                table.data[:, j],
                "wavelength_nm",
                _quantity(name, "", column_role(name)),
                warnings=list(table.notes),
                label=name if len(columns) > 1 else "",
            )
        )
    return signals


def _paired_titles(lines: list[str]) -> tuple[int, str, list[str]] | None:
    """(line, delimiter, titles) of a row that repeats x, y for two or more samples."""
    for index, line in enumerate(lines[:12]):
        for delimiter in (",", "\t", ";"):
            cells = [c.strip() for c in next(csv.reader([line], delimiter=delimiter), [])]
            while cells and not cells[-1]:
                cells.pop()
            if len(cells) < 4 or len(cells) % 2:
                continue
            roles = [column_role(c) for c in cells]
            if (
                roles[0] in X_ROLES
                and set(roles[0::2]) == {roles[0]}
                and not set(roles[1::2]) & set(X_ROLES)
            ):
                return index, delimiter, cells
    return None


def _detect_paired(head: Head) -> Match | None:
    found = _paired_titles(list(head.lines))
    if found is None:
        return None
    kind = X_ROLES[column_role(found[2][0])][0]
    return Match(KEYS, "it has paired columns with one x and y pair per sample", kind)


def _read_paired(path: Path) -> list[Signal]:
    lines = split_lines(decode(path))
    found = _paired_titles(lines)
    if found is None:
        raise DataFormatError("The paired column titles are missing; export the file again.")
    start, delimiter, titles = found
    pairs = len(titles) // 2
    if pairs > MAX_CURVES:
        raise DataFormatError(
            f"The file holds {pairs} spectra; export the ones you want to plot."
        )
    samples = next(csv.reader([lines[start - 1]], delimiter=delimiter), []) if start else []
    points: list[tuple[list, list]] = [([], []) for _ in range(pairs)]
    for line in lines[start + 1 :]:
        cells = split_cells(line, delimiter) if line.strip() else []
        values = [number(cell, delimiter) for cell in cells]
        if not cells or any(v is None for v in values):
            break
        values += [float("nan")] * (2 * pairs - len(values))
        for k, (xs, ys) in enumerate(points):
            x, y = values[2 * k], values[2 * k + 1]
            if not (np.isnan(x) or np.isnan(y)):
                xs.append(x)
                ys.append(y)
    role = column_role(titles[0])
    signals = []
    for k, (xs, ys) in enumerate(points):
        if not xs:
            continue
        name = titles[2 * k + 1]
        sample = samples[2 * k].strip() if 2 * k < len(samples) else ""
        signals.append(
            _signal(
                xs,
                ys,
                role,
                _quantity(name, "", column_role(name)),
                label=sample or f"sample {k + 1}",
            )
        )
    if not signals:
        raise DataFormatError(
            "No numbers were found under the paired titles; export the file again."
        )
    return signals


# ---- LabSpec text and matrices --------------------------------------------

_LABSPEC = re.compile(
    r"#(Acq\. time|Accumulation|Laser|Grating|Hole|Instrument|Exposition|Spectro|"
    r"AxisType|AxisUnit|Spike filter|ND Filter)[^=]*="
)
MAP_HINT = "This is a map or time series with many spectra; export the single spectra you want to plot."


def _is_labspec(lines: tuple[str, ...] | list[str]) -> bool:
    return sum(bool(_LABSPEC.match(line)) for line in lines) >= 2


def _matrix(lines) -> tuple[np.ndarray, list[tuple[str, np.ndarray]]] | None:
    """(x values, [(row name, y values)]) when the first row holds x and each later row a spectrum."""
    rows = [line for line in lines if line.strip() and not line.startswith("#")]
    if len(rows) < 2 or rows[0][:1] not in ("\t", ";", ","):
        return None
    delimiter = rows[0][0]
    first = rows[0].rstrip().split(delimiter)
    lead = next((i for i, cell in enumerate(first) if cell), len(first))
    x = [number(cell.strip(), delimiter) for cell in first[lead:]]
    if len(x) < 10 or any(v is None for v in x):
        return None
    x = np.array(x)
    if not (np.all(np.diff(x) > 0) or np.all(np.diff(x) < 0)):
        return None
    spectra = []
    for row in rows[1:]:
        cells = row.rstrip().split(delimiter)
        values = [number(cell.strip(), delimiter) for cell in cells]
        if len(values) != lead + x.size or any(v is None for v in values):
            if not spectra:
                return None
            continue
        spectra.append((" ".join(c.strip() for c in cells[:lead]), np.array(values[lead:])))
    return (x, spectra) if spectra else None


def _axis_unit(lines) -> str:
    """The unit LabSpec states for the spectral axis, or ""."""
    types = dict(re.findall(r"^#AxisType\[(\d)\]=\s*(\S+)", "\n".join(lines), re.M))
    units = dict(re.findall(r"^#AxisUnit\[(\d)\]=\s*(\S+)", "\n".join(lines), re.M))
    return next(
        (unit_key(units.get(i, "")) for i, name in types.items() if name.startswith("Spectr")),
        "",
    )


def _detect_labspec(head: Head) -> Match | None:
    if head.is_binary:
        return None
    labspec = _is_labspec(head.lines)
    matrix = _matrix(head.lines)
    unit = _axis_unit(head.lines)
    kind = "table" if unit not in ("", "cm-1") else ("raman" if labspec else "table")
    if matrix:
        count = len(matrix[1])
        longest = max(map(len, head.lines))
        if len(head.lines) < MAX_LINES and head.size > 2 * sum(map(len, head.lines)):
            count = max(
                count, head.size // longest
            )  # long rows: the head holds only a few of them
        hint = MAP_HINT if count > MAX_CURVES else ""
        return Match(
            KEYS,
            "its first row holds x values and every later row is a spectrum",
            kind,
            hint=hint,
        )
    if labspec and any(line[:1].isdigit() or line[:1] == "-" for line in head.lines):
        return Match(KEYS, "it has the #key= header of a LabSpec export", kind)
    return None


def _read_labspec(path: Path) -> list[Signal]:
    lines = split_lines(decode(path))
    header = [line for line in lines[:200] if line.startswith("#")]
    unit = _axis_unit(header)
    warnings = []
    role = "raman_shift" if _is_labspec(header) else ""
    if unit not in ("", "cm-1"):
        role = ""
        warnings.append(f"The x axis is in {unit}, not a Raman shift.")
    quantity = (
        "Intensity (counts)" if any("Cnt" in line for line in header) else "Intensity (a.u.)"
    )
    matrix = _matrix(lines)
    if matrix:
        x, spectra = matrix
        if len(spectra) > MAX_CURVES:
            raise DataFormatError(MAP_HINT)
        return [
            _signal(x, y, role, quantity, label=name, warnings=warnings) for name, y in spectra
        ]
    table = parse_table("\n".join(lines))
    return [
        _signal(
            table.data[:, 0],
            table.data[:, 1],
            role,
            quantity,
            warnings=[*warnings, *table.notes],
        )
    ]


# ---- B&W Tek ----------------------------------------------------------------


def _detect_bwtek(head: Head) -> Match | None:
    if head.lines and re.match(r"File Version;BW(Ram|Spec)", head.lines[0]):
        return Match(
            SIGNATURE, "its first line is File Version;BWRam or BWSpec (B&W Tek)", "raman"
        )
    return None


def _read_bwtek(path: Path) -> list[Signal]:
    lines = split_lines(decode(path))
    start = next((i for i, line in enumerate(lines) if line.startswith("Pixel;")), None)
    names = lines[start].split(";") if start is not None else []
    shift = names.index("Raman Shift") if "Raman Shift" in names else None
    dark = next((i for i, name in enumerate(names) if name.startswith("Dark Subtracted")), None)
    if shift is None or dark is None:
        raise DataFormatError(
            "The file has no Raman Shift and Dark Subtracted columns; export them as well."
        )
    x, y = [], []
    for line in lines[start + 1 :]:
        cells = line.split(";")
        if (
            len(cells) <= max(shift, dark)
            or not cells[shift].strip()
            or not cells[dark].strip()
        ):
            continue
        a, b = number(cells[shift].strip(), ";"), number(cells[dark].strip(), ";")
        if a is not None and b is not None:
            x.append(a)
            y.append(b)
    laser = re.search(r"^laser_wavelength;([\d.,]+)", "\n".join(lines[:start]), re.M)
    return [
        _signal(
            x,
            y,
            "raman_shift",
            "Intensity (counts)",
            laser_wavelength_nm=float(laser.group(1).replace(",", ".")) if laser else None,
        )
    ]


# ---- TopSpin text export ----------------------------------------------------

_LEFT = re.compile(r"#\s*LEFT\s*=\s*(-?[\d.]+)\s*ppm\.?\s*RIGHT\s*=\s*(-?[\d.]+)\s*ppm")
_SIZE = re.compile(r"#\s*SIZE\s*=\s*(\d+)")


def _detect_topspin(head: Head) -> Match | None:
    text = "\n".join(head.lines[:30])
    two_d = re.search(r"#\s*(F1LEFT|NROWS)", text)
    if two_d:
        return Match(
            SIGNATURE,
            "it is a two-dimensional TopSpin text export",
            "nmr",
            hint="Two-dimensional NMR data is not plotted; export a 1D slice or projection.",
        )
    if _LEFT.search(text) and _SIZE.search(text):
        return Match(
            SIGNATURE, "it has the # LEFT / # SIZE lines of a TopSpin text export", "nmr"
        )
    return None


def _read_topspin(path: Path) -> list[Signal]:
    text = decode(path)
    limits, size = _LEFT.search(text), _SIZE.search(text)
    if not limits or not size:
        raise DataFormatError(
            "The # LEFT or # SIZE line is missing; export the spectrum again."
        )
    values = [
        number(line.strip(), None)
        for line in split_lines(text)
        if line.strip() and not line.startswith("#")
    ]
    if any(v is None for v in values) or len(values) != int(size.group(1)):
        raise DataFormatError(
            "The number of intensities does not match # SIZE; export the spectrum again."
        )
    x = np.linspace(float(limits.group(1)), float(limits.group(2)), len(values))
    return [_signal(x, values, "chemical_shift", "Intensity (a.u.)")]


# ---- recognised, but another kind of measurement ----------------------------


def _not_read(head: Head) -> tuple[str, str] | None:
    """(what it is, what to do) for instrument files that must not be drawn as a spectrum."""
    lines, text = head.lines, "\n".join(head.lines[:40])
    first = lines[0].strip() if lines else ""
    if first == "EXPLAIN":
        return (
            "a Gamry electrochemistry file",
            "Use the electrochemistry tool of your potentiostat.",
        )
    if (
        "Curve Values:" in text
        or ("HeatFlow" in text and "Sample Temperature" in text)
        or "#INSTRUMENT:NETZSCH" in text
        or first == "StartOfData"
    ):
        return "a thermal analysis export", "Plot it with the thermal analysis software."
    if (first.startswith("Sourcefile") and "Exporttime" in text) or "Ion Current [A]" in text:
        return (
            "a mass spectrometer ion current export",
            "Plot it with the mass spectrometer software.",
        )
    if first == "EC-Lab ASCII FILE" or re.search(r"(?m)^time ?/s\s+I ?/m?A\s+E ?/V", text):
        return "a potentiostat export", "Export the curve you need as a two-column text table."
    return None


def _detect_not_read(head: Head) -> Match | None:
    found = _not_read(head)
    if found is None:
        return None
    return Match(
        SIGNATURE,
        f"its header is that of {found[0]}",
        "",
        hint=f"This is {found[0]}, which XBench does not read. {found[1]}",
    )


def _spec(name: str, label: str, detect, read=None) -> FormatSpec:
    return FormatSpec(f"tables.{name}", label, detect, read and guarded(read))


def _nothing(_head: Head) -> None:
    return None


#: Readers for a plain table whose technique the file name or a setting gives.
NAMED = {
    name: _spec(f"named.{name}", f"table named {name}", _nothing, _named_reader(role))
    for name, role in NAMED_X.items()
}
NAMED["table"] = _spec("named.table", "table of numbers", _nothing, _named_reader(""))

FORMATS = [
    _spec("avantes", "Avantes text", _detect_avantes, _read_avantes),
    _spec("ocean", "Ocean Optics text", _detect_ocean, _read_ocean),
    _spec("craic", "CRAIC text", _detect_craic, _read_craic),
    _spec("shimadzu", "Shimadzu text", _detect_shimadzu, _read_shimadzu),
    _spec("paired", "paired-column table", _detect_paired, _read_paired),
    _spec("labspec", "LabSpec text", _detect_labspec, _read_labspec),
    _spec("bwtek", "B&W Tek text", _detect_bwtek, _read_bwtek),
    _spec("topspin", "TopSpin text export", _detect_topspin, _read_topspin),
    _spec("other", "other instrument export", _detect_not_read),
    *[
        _spec(f"titled.{kind}", f"{TECHNIQUES[kind]} table", _detect_titled(kind), _read_titled)
        for kind in Y_ROLES
    ],
    _spec("table", "table of numbers", _detect_plain, _named_reader("")),
]
