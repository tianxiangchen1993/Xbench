"""Text tables: encoding, delimiter, decimal comma, column titles and what each column holds."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError

from .head import decode_bytes, split_lines

UNDECIDABLE = (
    "The commas in this file can be read in two ways; export it again with decimal points."
)
_NUMERICISH = re.compile(r"^[\s\d.,;+\-eE]*\d[\s\d.,;+\-eE]*$")
_PLAIN = re.compile(r"[+-]?\d+(,\d+)?([eE][+-]?\d+)?")
_GROUPED = re.compile(r"[+-]?\d+(,\d+){2,}(\.\d+)?")
_BRACKET = re.compile(r"[\[(]\s*([^\[\]()]*?)\s*[\])]")
_COMMENT = ("#", ";", "!", "'", "%", '"#')


@dataclass(frozen=True, slots=True)
class TextTable:
    data: np.ndarray
    names: list[str]
    units: list[str]
    preamble: list[str]
    notes: list[str]


def decode(path: Path | str) -> str:
    """The whole file as text."""
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise DataFormatError(
            "The file cannot be read; check that it is not open elsewhere."
        ) from error
    text, encoding = decode_bytes(data)
    if data and not encoding:
        raise DataFormatError("This is not a text file; export the data as a text table.")
    return text


def _dialect(lines: list[str]) -> str | None:
    """The delimiter of the numeric lines; None means any run of spaces."""
    rows = [line.strip(" ") for line in lines if _NUMERICISH.match(line)]
    half = len(rows) / 2
    if sum(";" in line for line in rows) > half:
        return ";"
    if sum("\t" in line.strip() for line in rows) > half:
        return "\t"
    if sum("," in line for line in rows) > half:
        decimal = 0
        for line in rows:
            words = line.split()
            decimal += (
                len(words) >= 2 and all(_PLAIN.fullmatch(w) for w in words) and "," in line
            )
        return None if decimal > half else ","
    return None


def split_cells(line: str, delimiter: str | None) -> list[str]:
    if delimiter is None:
        return line.split()
    cells = []
    for cell in line.split(delimiter):
        cell = cell.strip()
        if delimiter != ",":
            cells += cell.rstrip(",").split() or [""]
        else:
            cells += cell.split() or [""]
    return cells


def number(cell: str, delimiter: str | None) -> float | None:
    """The value of one cell; NaN for a blank cell and None for something that is not a number."""
    if not cell:
        return float("nan")
    if "_" in cell:
        return None
    if delimiter != "," and "," in cell:
        if _GROUPED.fullmatch(cell):
            raise DataFormatError(UNDECIDABLE)
        cell = cell.replace(",", ".")
    try:
        return float(cell)
    except ValueError:
        return None


def _trim(cells: list[str]) -> list[str]:
    end = len(cells)
    while end and not cells[end - 1]:
        end -= 1
    return cells[:end]


@dataclass
class _Run:
    start: int
    end: int
    rows: list[list[float]]
    raw: int
    core: int
    width: int


def _runs(lines: list[str], delimiter: str | None) -> list[_Run]:
    """Stretches of numeric lines with one column count. Blank lines do not end a stretch."""
    runs: list[_Run] = []
    open_run = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        cells = [] if stripped.startswith(_COMMENT) else split_cells(line.strip(" "), delimiter)
        core = _trim(cells)
        values = [number(cell, delimiter) for cell in cells] if core else [None]
        if any(value is None for value in values):
            open_run = False
            continue
        if open_run and (len(cells) == runs[-1].raw or len(core) == runs[-1].core):
            run = runs[-1]
            run.rows.append(values)
            run.end, run.raw, run.core = index, len(cells), len(core)
            run.width = max(run.width, len(core))
        else:
            runs.append(_Run(index, index, [values], len(cells), len(core), len(core)))
            open_run = True
    return runs


def _title_cells(line: str, delimiter: str | None, width: int) -> list[str]:
    """The column titles on this line, or [] when it is not a title row for `width` columns."""
    line = line.strip().lstrip("#%").strip(" ")
    options = []
    for separator in dict.fromkeys((delimiter, "\t", ",", ";")):
        if separator and separator in line:
            options.append(
                next(csv.reader([line], delimiter=separator, skipinitialspace=True), [])
            )
    options += [re.split(r"\t+|\s{2,}", line), line.split()]
    for cells in options:
        cells = [cell.strip().strip('"').strip().lstrip("#").strip() for cell in cells]
        for found in (_trim(cells), [cell for cell in cells if cell]):
            if len(found) != width or any(
                cell.endswith((":", "=")) or "=" in cell for cell in found
            ):
                continue
            if any(cell and number(cell.replace(",", " "), None) is None for cell in found):
                return found
    return []


def _unit_of(name: str) -> str:
    bracket = _BRACKET.findall(name)
    if bracket:
        return bracket[-1]
    slash = re.search(r"/\s*([A-Za-z°µ%]+(?:\^?-1)?)\s*$", name)
    return slash.group(1) if slash else ""


def _titles(
    preamble: list[str], delimiter: str | None, width: int
) -> tuple[list[str], list[str]]:
    lines = [line for line in preamble if line.strip(" \t-_=*#+,;")]
    units: list[str] = []
    if lines:
        parts = [
            part.strip() for part in re.split(r"[;,\t]|\s{2,}", lines[-1].strip().lstrip("#%"))
        ]
        parts = [part for part in parts if part]
        if parts and all(_BRACKET.fullmatch(part) for part in parts):
            units = [part[1:-1].strip() for part in parts][:width]
            lines.pop()
    names = _title_cells(lines[-1], delimiter, width) if lines else []
    if names:
        units = (units or [_unit_of(name) for name in names]) + [""] * width
    return names, units[:width] if names else units


def parse_table(text: str) -> TextTable:
    """The longest table of numbers in the text, with its column titles."""
    lines = split_lines(text)
    delimiter = _dialect(lines)
    runs = _runs(lines, delimiter)
    good = [run for run in runs if run.width >= 2 and len(run.rows) >= 2]
    if not good:
        raise DataFormatError(
            "No table of numbers with two or more columns was found; export a text table."
        )
    best = max(good, key=lambda run: len(run.rows))
    width = best.width
    preamble = lines[: best.start]
    names, units = _titles(preamble, delimiter, width)
    if delimiter == ",":
        block = lines[best.start : best.end + 1]
        cells = [cell for line in block for cell in split_cells(line.strip(), ",")]
        whole = not any(mark in line for line in block for mark in ".eE")
        if whole and (
            (width >= 3 and not names) or any(re.fullmatch(r"-?0\d+", cell) for cell in cells)
        ):
            raise DataFormatError(UNDECIDABLE)
    data = np.full((len(best.rows), width), np.nan)
    for i, row in enumerate(best.rows):
        data[i, : min(width, len(row))] = row[:width]
    notes = []
    if any(run is not best for run in good):
        notes.append("Other blocks of numbers in the file were not used.")
    if any(line.strip() for line in lines[best.end + 1 :]):
        notes.append("Lines after the table of numbers were not used.")
    return TextTable(data, names, units, preamble, notes)


def _words(pattern: str) -> str:
    return rf"(?<![a-z])(?:{pattern})(?![a-z])"


# Checked in this order; the first role that matches wins.
_ROLES = [
    ("sigma", _words(r"sigma|esd|error|std|stdev|uncertainty") + "|σ|误差|标准差"),
    ("raman_shift", _words(r"raman[\s_-]*shift") + "|拉曼位移"),
    (
        "two_theta",
        r"(?<![\d.])2[\s*_-]*(?:θ|theta|th(?![a-z]))|two[\s_-]*theta|" + _words("tth"),
    ),
    ("theta", "θ|" + _words("theta")),
    ("chemical_shift", _words(r"chemical[\s_]*shift") + "|化学位移"),
    ("binding_energy", _words(r"binding[\s_]*energy") + "|结合能|" + r"^b\.?e\.?(?![a-z])"),
    ("kinetic_energy", _words(r"kinetic[\s_]*energy") + "|动能|" + r"^k\.?e\.?(?![a-z])"),
    ("photon_energy", _words(r"photon[\s_]*energy") + "|光子能量"),
    ("wavenumber", _words(r"wave[\s_-]*numbers?") + "|波数"),
    ("wavelength_nm", _words(r"wave[\s_-]*lengths?|lambda") + "|波长|λ"),
    ("magnetic_field", _words(r"magnetic[\s_]*field|field|b0") + "|磁场"),
    ("d_spacing", _words(r"d[\s_-]*spacing") + "|晶面间距"),
    (
        "transmittance",
        _words(r"transmittance|transmission|transmitted")
        + r"|%\s*t(?![a-z])|"
        + _words(r"t\s*%")
        + "|透过率|透射率",
    ),
    (
        "reflectance",
        _words(r"reflectance|reflection|reflectivity|refl") + r"|%\s*r(?![a-z])|反射率",
    ),
    ("absorbance", _words(r"absorbance|absorption|abs") + "|吸光度|吸收"),
    ("time", _words("time") + "|时间"),
    ("temperature", _words("temperature|temp") + "|温度"),
    ("potential", _words("potential|voltage|ewe") + "|电位|电势|电压"),
    ("current", _words("current") + "|电流"),
    ("intensity", _words("intensity|intens|int|counts?|cps|signal") + "|强度"),
]
_BY_UNIT = {
    "cm-1": "wavenumber",
    "nm": "wavelength_nm",
    "ppm": "chemical_shift",
    "mt": "magnetic_field",
    "g": "magnetic_field",
    "gauss": "magnetic_field",
    "counts": "intensity",
    "cps": "intensity",
    "%t": "transmittance",
}


def unit_key(unit: str) -> str:
    unit = (
        unit.lower()
        .replace(" ", "")
        .replace("⁻¹", "-1")
        .replace("^-1", "-1")
        .replace("-¹", "-1")
    )
    return "cm-1" if unit in ("1/cm", "/cm") else unit


def column_role(title: str, unit: str = "") -> str:
    """What a column holds, judged by its title and unit."""
    text = title.strip().strip('"').lstrip("#").strip().lower()
    unit = unit_key(unit or _unit_of(text))
    bare = _BRACKET.sub("", text).split("/")[0].strip(" .")
    if bare == "q":
        return "q"
    if bare == "d" and unit in ("å", "a", "angstrom"):
        return "d_spacing"
    if bare == "i" and unit in ("a", "ma", "µa", "ua"):
        return "current"
    if bare == "raman":
        return "raman_shift"
    for role, pattern in _ROLES:
        if re.search(pattern, text):
            return role
    if bare == "wave" and unit == "nm":
        return "wavelength_nm"
    return _BY_UNIT.get(unit) or _BY_UNIT.get(unit_key(bare)) or "unknown"
