"""XPS and AES: VAMAS, SPECS .xy, Scienta .txt and CasaXPS table exports.

Binding energy is photon energy minus kinetic energy.  The exporting programs calibrate kinetic
energy against the Fermi level, so the analyser work function in a file is not subtracted again.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.signals import Signal

from ._curve import check_count, curve, guarded, read_lines
from .base import KEYS, SIGNATURE, FormatSpec, Head, Match

VAMAS = "VAMAS Surface Chemical Analysis Standard Data Transfer Format"
NO_CHARGE = "No charge correction was applied."
CONVERTED = (
    "Binding energy was computed as photon energy {hv:g} eV minus kinetic energy; "
    "the work function was not subtracted again."
)
NO_HV = "The photon energy is not stated, so the kinetic energy axis was kept."
RATE = "Intensity (counts/s)"


def _group(name: str) -> str:
    """Region name without trailing scan numbers: "O 1s_2" and "O 1s/3" are both "O 1s"."""
    return re.sub(r"(\s*[_/#(-]\s*\d+\)?|\s+\d+)$", "", name.strip()) or name.strip()


def _energy_curve(
    path: Path,
    energy,
    y,
    quantity: str,
    *,
    binding: bool,
    hv: float | None,
    aes: bool = False,
    label: str = "",
    group: str = "",
    warnings=(),
) -> Signal:
    warnings = list(warnings)
    axis = "binding_energy" if binding else "kinetic_energy"
    if not binding and not aes:
        if hv:
            energy = hv - np.asarray(energy, dtype=float)
            axis = "binding_energy"
            warnings.append(CONVERTED.format(hv=hv))
        else:
            warnings.append(NO_HV)
    if axis == "binding_energy":
        warnings.append(NO_CHARGE)
    return curve(
        path,
        energy,
        y,
        axis,
        quantity,
        "xps",
        label=label,
        group=group or _group(label),
        photon_energy_ev=None if aes else hv,
        warnings=warnings,
    )


def _unique_labels(curves: list[Signal]) -> list[Signal]:
    names = [c.metadata.get("label", "") for c in curves]
    seen: dict[str, int] = {}
    out = []
    for item, name in zip(curves, names, strict=True):
        if names.count(name) > 1:
            seen[name] = seen.get(name, 0) + 1
            item = item.evolve(
                metadata={**item.metadata, "label": f"{name} #{seen[name]}".strip()}
            )
        out.append(item)
    return out


def _noted(curves: list[Signal], left_out: int, what: str) -> list[Signal]:
    """Say on every curve that some blocks of the file are not plotted."""
    if not left_out:
        return curves
    note = f"{left_out} {what} were left out."
    return [
        c.evolve(metadata={**c.metadata, "warnings": [*c.metadata.get("warnings", []), note]})
        for c in curves
    ]


# ---- VAMAS (ISO 14976) -----------------------------------------------------

_SPUTTER_TECHNIQUES = (
    "FABMS",
    "FABMS energy spec",
    "ISS",
    "SIMS",
    "SIMS energy spec",
    "SNMS",
    "SNMS energy spec",
)
_PROFILES = ("MAPDP", "MAPSVDP", "SDP", "SDPSV")


class _Lines:
    """The file as a sequence of values, one to a line."""

    def __init__(self, lines: list[str]) -> None:
        self.lines, self.index = lines, 0

    def text(self) -> str:
        if self.index >= len(self.lines):
            raise ValueError("the file ends inside a block")
        self.index += 1
        return self.lines[self.index - 1].strip()

    def take(self, n: int) -> list[str]:
        return [self.text() for _ in range(n)]

    def number(self) -> float:
        return float(self.text())

    def count(self, size: int = 1) -> int:
        n = int(self.text())
        if n < 0 or n * size > len(self.lines) - self.index:
            raise ValueError("a count is larger than the file")
        return n


def _experiment(src: _Lines) -> dict:
    if not src.text().startswith(VAMAS):
        raise ValueError("not a VAMAS file")
    src.take(4)
    src.take(src.count())
    mode, scan = src.text(), src.text()
    if mode in ("MAP", "MAPDP", "NORM", "SDP"):
        src.take(1)
    if mode in ("MAP", "MAPDP"):
        src.take(3)
    variables = [src.take(2)[0] for _ in range(src.count(2))]
    listed = int(src.text())
    if abs(listed) > 40:
        raise ValueError("impossible inclusion list")
    entries = {int(src.text()) for _ in range(abs(listed))}
    repeated = (
        set(range(1, 41))
        if listed == 0
        else (entries if listed > 0 else set(range(1, 41)) - entries)
    )
    src.take(src.count())
    future_experiment = src.count()
    future_block = src.count()
    src.take(future_experiment)
    blocks = src.count()
    if scan not in ("REGULAR", "IRREGULAR"):
        raise DataFormatError(
            "VAMAS mapping scans are not read; export the spectra as regular blocks."
        )
    return {
        "mode": mode,
        "scan": scan,
        "variables": variables,
        "repeated": repeated,
        "future": future_block,
        "blocks": blocks,
    }


def _block(src: _Lines, exp: dict, first: dict | None) -> dict:
    """One block.  Parameters left out of later blocks are taken from the first one."""
    block = {"id": src.text(), "sample": src.text()}
    mode = exp["mode"]

    def item(number: int, key: str, read) -> None:
        if first is None or number in exp["repeated"]:
            block[key] = read()
        else:
            block[key] = first[key]

    for number in range(1, 8):
        item(number, f"date{number}", src.text)
    item(8, "comment", lambda: src.take(src.count()))
    item(9, "technique", src.text)
    technique = block["technique"]
    profile = mode in _PROFILES
    if mode in ("MAP", "MAPDP"):
        item(10, "position", lambda: src.take(2))
    item(11, "values", lambda: src.take(len(exp["variables"])))
    item(12, "source", src.text)
    if profile or technique in _SPUTTER_TECHNIQUES:
        item(13, "ion", lambda: src.take(3))
    item(14, "hv", src.number)
    item(15, "strength", src.text)
    item(16, "beam", lambda: src.take(2))
    if mode in ("MAP", "MAPDP", "MAPSV", "MAPSVDP", "SEM"):
        item(17, "view", lambda: src.take(2))
    if mode in ("MAPSV", "MAPSVDP", "SEM"):
        item(18, "linescan", lambda: src.take(6))
    for number in (19, 20, 21, 22):
        item(number, f"p{number}", src.text)
    if technique == "AES diff":
        item(23, "differential", src.text)
    for number in (24, 25, 26):
        item(number, f"p{number}", src.text)
    item(27, "width", lambda: src.take(2))
    item(28, "takeoff", lambda: src.take(2))
    item(29, "species", src.text)
    item(30, "transition", lambda: src.take(2))
    if exp["scan"] == "REGULAR":
        item(31, "abscissa", lambda: src.take(4))
    item(32, "columns", lambda: [src.take(2) for _ in range(src.count(2))])
    item(33, "signal", src.text)
    item(34, "dwell", src.number)
    item(35, "scans", src.number)
    item(36, "correction", src.text)
    if profile and technique in ("AES diff", "AES dir", "EDX", "ELS", "UPS", "XPS", "XRF"):
        item(37, "sputter", lambda: src.take(7))
    item(38, "tilt", lambda: src.take(2))
    item(39, "rotation", src.text)
    item(40, "extra", lambda: [src.take(3) for _ in range(src.count(3))])
    src.take(exp["future"])
    total = src.count()
    width = len(block["columns"])
    if width < 1 or total < 1 or total % width:
        raise ValueError("the number of ordinate values does not fit the variables")
    src.take(2 * width)
    block["data"] = np.array(src.take(total), dtype=float).reshape(-1, width)
    return block


def _vamas_names(block: dict) -> tuple[str, str]:
    transition = block["transition"][0]
    species = block["species"]
    if transition.lower() not in ("", "-1", "none", "not specified"):
        species = f"{species} {transition}".strip()
    return species or block["id"], _group(species or block["id"])


def _vamas_axis(block: dict, scan: str) -> tuple[np.ndarray, int, str, str]:
    """Abscissa values, the ordinate column, and the abscissa label and unit."""
    data, columns = block["data"], block["columns"]
    if scan == "REGULAR":
        label, unit, start, step = block["abscissa"]
        return float(start) + float(step) * np.arange(len(data)), 0, label.lower(), unit
    for index, (label, unit) in enumerate(columns):
        if re.search(r"(kinetic|binding) energy", label.lower()) and len(columns) > 1:
            return data[:, index], 1 if index == 0 else 0, label.lower(), unit
    raise DataFormatError(
        "This irregular VAMAS block does not list its energies; export it as regular."
    )


def _vamas_intensity(block: dict, column: int) -> tuple[np.ndarray, str]:
    y = block["data"][:, column]
    label, unit = (word.strip().lower() for word in block["columns"][column])
    if unit in ("c/s", "cps", "counts/s") or re.search(
        r"/s\b|cps|count rate|per second", label
    ):
        return y, RATE
    counted = block["signal"].lower() == "pulse counting" and re.search(
        r"count|intensity", label
    )
    if not counted:
        return y, "Intensity (a.u.)"
    dwell, scans = block["dwell"], block["scans"]
    if 0 < dwell < 1e36 and 1 <= scans < 1e9:
        return y / (dwell * scans), RATE
    return y, "Intensity (counts)"


def _vamas_curve(block: dict, exp: dict, path: Path) -> Signal | None:
    technique = block["technique"]
    if technique not in ("XPS", "UPS", "AES dir", "AES diff"):
        return None
    energy, column, label, unit = _vamas_axis(block, exp["scan"])
    if unit.lower() != "ev" or not ("binding" in label or "kinetic" in label):
        return None
    y, quantity = _vamas_intensity(block, column)
    name, group = _vamas_names(block)
    hv = block["hv"] if 0 < block["hv"] < 1e36 else None
    return _energy_curve(
        path,
        energy,
        y,
        quantity,
        binding="binding" in label,
        hv=hv,
        aes=technique.startswith("AES"),
        label=name,
        group=group or f"{energy.min():.0f} to {energy.max():.0f} eV",
    )


@guarded
def _read_vamas(path: Path) -> list[Signal]:
    src = _Lines(read_lines(path))
    exp = _experiment(src)
    check_count(exp["blocks"], path)
    blocks: list[dict] = []
    for _ in range(exp["blocks"]):
        blocks.append(_block(src, exp, blocks[0] if blocks else None))
    if src.text().lower() != "end of experiment":
        raise ValueError("the block count does not match the file")
    curves = [c for c in (_vamas_curve(b, exp, path) for b in blocks) if c is not None]
    if not curves:
        raise DataFormatError(
            "The file holds no XPS, UPS or AES energy spectrum; export one as VAMAS.", path=path
        )
    return _noted(
        _unique_labels(curves), len(blocks) - len(curves), "blocks that are not energy spectra"
    )


def _detect_vamas(head: Head) -> Match | None:
    if head.raw.startswith(VAMAS.encode()):
        return Match(SIGNATURE, "first line is the VAMAS format identifier", "xps")
    return None


# ---- SPECS SpecsLab / Prodigy .xy ------------------------------------------


def _detect_specs(head: Head) -> Match | None:
    first = head.lines[0] if head.lines else ""
    if first.startswith("#") and "Created by" in first and "SpecsLab" in first:
        return Match(SIGNATURE, "first line says it was created by SpecsLab", "xps")
    return None


def _specs_blocks(lines: list[str]) -> list[dict]:
    """Every data block with the header values that were in force when it began."""
    header: dict[str, str] = {}
    blocks: list[dict] = []
    rows: list[str] | None = None
    marker, region = "", 0
    for line in lines:
        line = line.strip()
        if not line.startswith("#"):
            if not line:
                rows = None
                continue
            if rows is None:
                rows = []
                blocks.append({**header, "marker": marker, "region": region, "rows": rows})
            rows.append(line)
            continue
        rows = None
        key, colon, value = line.lstrip("# ").partition(":")
        if key.endswith("Cycle"):  # also "External Channel Data Cycle" and the like
            marker = line.lstrip("# ")
        elif colon:
            if key == "Group":
                header.pop("Region", None)
            header[key.strip()] = value.strip()
            region += key == "Region"
    return blocks


def _specs_spectrum(block: dict) -> np.ndarray | None:
    """Energy and counts of one block, or None for blocks that are not spectra."""
    labels = block.get("ColumnLabels", "").lower().split()
    wanted = (
        len(labels) >= 2
        and labels[0] == "energy"
        and labels[1].startswith(("counts", "intensity"))
    )
    if not wanted or re.search(r"MCD|External|Transmission", block["marker"]):
        return None
    mode = block.get("Scan Mode", "")
    if mode.startswith("Constant"):
        return None
    table = np.array([r.split() for r in block["rows"]], dtype=float)
    if table.ndim != 2 or table.shape[1] != len(labels):
        raise ValueError("a data row is cut short")
    if "Values/Curve" in block and len(table) != int(block["Values/Curve"]):
        raise ValueError("a curve has fewer points than the header says")
    return table[:, :2]


def _specs_region(blocks: list[dict], path: Path) -> Signal:
    """One curve of one region: the summed curve if present, else the mean of equal scans."""
    summed = [b for b in blocks if "Scan:" not in b["marker"]]
    used = summed or blocks
    grid = used[0]["table"][:, 0]
    equal = [b for b in used if np.array_equal(b["table"][:, 0], grid)]
    info = used[0]
    kinetic = info.get("Kinetic Energy Axis", "").lower() == "yes" or info.get(
        "Energy Axis", ""
    ).lower().startswith("kinetic")
    stated = info.get("Kinetic Energy Axis") or info.get("Energy Axis")
    if not stated:
        raise DataFormatError(
            "The export does not say which energy axis it uses; export it again with "
            "meta data.",
            path=path,
        )
    rate = (
        info.get("Counts Per Second", "").lower() == "yes"
        or "per second" in info.get("Count Rate", "").lower()
    )
    warnings = []
    if len(equal) > 1:
        warnings.append(f"{len(equal)} scans or cycles of this region were averaged.")
    if len(equal) < len(used):
        warnings.append(
            f"{len(used) - len(equal)} scans with another energy grid were left out."
        )
    hv = float(info["Excitation Energy"]) if "Excitation Energy" in info else None
    method = info.get("Analysis Method", "XPS").upper()
    region = info.get("Region", "region")
    return _energy_curve(
        path,
        grid,
        np.mean([b["table"][:, 1] for b in equal], axis=0),
        RATE if rate else "Intensity (counts)",
        binding=not kinetic,
        hv=hv,
        aes=method.startswith("AES"),
        label=region,
        group=_group(region),
        warnings=warnings,
    )


@guarded
def _read_specs(path: Path) -> list[Signal]:
    regions: dict[tuple, list[dict]] = {}
    blocks = _specs_blocks(read_lines(path))
    for block in blocks:
        table = _specs_spectrum(block)
        if table is None:
            continue
        number = re.search(r"Curve:\s*(\d+)", block["marker"])
        key = (block["region"], number[1] if number else "0")
        regions.setdefault(key, []).append({**block, "table": table})
    if not regions:
        raise DataFormatError(
            "The export holds no XPS spectrum (only alignment or XAS scans); "
            "export the XPS regions.",
            path=path,
        )
    check_count(len(regions), path)
    curves = _unique_labels([_specs_region(part, path) for part in regions.values()])
    skipped = {b["region"] for b in blocks} - {region for region, _ in regions}
    return _noted(
        curves, len(skipped), "regions that are not XPS spectra (alignment or XAS scans)"
    )


# ---- Scienta .txt ----------------------------------------------------------


def _detect_scienta(head: Head) -> Match | None:
    if (
        head.lines
        and head.lines[0].strip() == "[Info]"
        and any(line.startswith("Number of Regions=") for line in head.lines[:6])
    ):
        return Match(SIGNATURE, "Scienta [Info] header with Number of Regions", "xps")
    return None


def _sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: list[str] = []
    for line in lines:
        found = re.fullmatch(r"\[([^\]]+)\]", line.strip())
        if found:
            current = sections.setdefault(found[1], [])
        elif line.strip():
            current.append(line.strip())
    return sections


def _keys(lines: list[str]) -> dict[str, str]:
    return {k: v for k, sep, v in (line.partition("=") for line in lines) if sep}


def _scienta_region(sections: dict, number: int, path: Path) -> Signal:
    region = _keys(sections[f"Region {number}"])
    info = _keys(sections.get(f"Info {number}", []))
    name = region.get("Dimension 1 name", "")
    if not re.match(r"(binding|kinetic) energy", name.lower()) or "Dimension 3 name" in region:
        raise DataFormatError(
            "This Scienta region has no single energy dimension; export a 1D spectrum.",
            path=path,
        )
    table = np.array([r.split() for r in sections[f"Data {number}"]], dtype=float)
    width = 1 + int(region.get("Dimension 2 size", 1))
    if table.ndim != 2 or table.shape != (int(region["Dimension 1 size"]), width):
        raise ValueError("the data do not match the dimension sizes")
    warnings = []
    if width > 2:
        warnings.append(
            f"The intensity was summed over {width - 1} rows of "
            f"{region.get('Dimension 2 name', 'the second dimension')}."
        )
    label = region.get("Region Name", f"Region {number}")
    return _energy_curve(
        path,
        table[:, 0],
        table[:, 1:].sum(axis=1),
        "Intensity (a.u.)",
        binding=name.lower().startswith("binding"),
        hv=float(info["Excitation Energy"]) if info.get("Excitation Energy") else None,
        label=label,
        warnings=warnings,
    )


@guarded
def _read_scienta(path: Path) -> list[Signal]:
    sections = _sections(read_lines(path))
    count = int(_keys(sections["Info"])["Number of Regions"])
    check_count(count, path)
    return _unique_labels([_scienta_region(sections, n, path) for n in range(1, count + 1)])


# ---- CasaXPS table export --------------------------------------------------


def _detect_casa(head: Head) -> Match | None:
    if any(line.strip().startswith("Characteristic Energy eV") for line in head.lines) and any(
        "B.E." in line.split("\t") and "CPS" in line.split("\t") for line in head.lines
    ):
        return Match(
            KEYS, "CasaXPS export with Characteristic Energy, B.E. and CPS columns", "xps"
        )
    return None


def _casa_block(lines: list[str], start: int, end: int, path: Path) -> Signal:
    rows = [line.split("\t") for line in lines[start:end]]
    head = next((i for i, r in enumerate(rows) if "B.E." in r and "CPS" in r), None)
    if head is None:
        raise DataFormatError(
            "A block has no binding energy column; export it from CasaXPS with B.E. and CPS.",
            path=path,
        )
    energy = rows[head].index("B.E.")
    rate = rows[head].index("CPS", energy)
    table = []
    for row in rows[head + 1 :]:
        if len(row) <= rate or not row[energy].strip():
            if any(cell.strip() for cell in row):
                raise ValueError("a data row is cut short")
            break
        if len(row) != len(rows[head + 1]):
            raise ValueError("a data row is cut short")
        table.append((row[energy], row[rate]))
    title = lines[start - 1].strip() if start else ""
    values = np.array(table, dtype=float)
    warnings = []
    if any(r[0] == "Lineshape" and any(c.strip() for c in r[1:]) for r in rows[:head]):
        warnings.append(
            "The file also holds fitted components and a background, which are not plotted."
        )
    label = re.sub(r"^Cycle \d+:", "", title)
    return _energy_curve(
        path,
        values[:, 0],
        values[:, 1],
        RATE,
        binding=True,
        hv=float(rows[0][rows[0].index("Characteristic Energy eV") + 1]),
        label=label,
        group=_group(label.rsplit(":", 1)[-1]),
        warnings=warnings,
    )


@guarded
def _read_casa(path: Path) -> list[Signal]:
    lines = read_lines(path)
    starts = [
        i for i, line in enumerate(lines) if "Characteristic Energy eV" in line.split("\t")
    ]
    check_count(len(starts), path)
    ends = [i - 1 for i in starts[1:]] + [len(lines)]
    return _unique_labels(
        [_casa_block(lines, a, b, path) for a, b in zip(starts, ends, strict=True)]
    )


# ---- recognised, not read --------------------------------------------------


def _hinted(reason: str, hint: str) -> Match:
    return Match(SIGNATURE, reason, "xps", hint)


def _detect_sle(head: Head) -> Match | None:
    if head.suffix == ".sle" and head.raw.startswith(b"SQLite format 3"):
        return _hinted(
            "SQLite file with the SpecsLab .sle extension",
            "SpecsLab .sle files are not read; "
            "export the regions as .xy or VAMAS from Prodigy.",
        )
    return None


def _detect_specs_xml(head: Head) -> Match | None:
    if b"CORBA XML document created by XMLSerializer" in head.raw:
        return _hinted(
            "SpecsLab XML header",
            "SpecsLab XML files are not read; export the regions as .xy or VAMAS.",
        )
    return None


def _detect_phi(head: Head) -> Match | None:
    if head.raw.startswith(b"SOFH"):
        return _hinted(
            "PHI file header SOFH",
            "PHI MultiPak files are not read; "
            "export the spectra as VAMAS (.vms) from MultiPak.",
        )
    return None


def _detect_ibw(head: Head) -> Match | None:
    named = re.search(rb"(Kinetic|Binding) Energy|Energy \[eV\]|\0eV\0", head.raw)
    if (
        head.suffix == ".ibw"
        and head.raw[:2] in (b"\x05\x00", b"\x00\x05", b"\x02\x00", b"\x00\x02")
        and named
    ):
        return _hinted(
            "Igor binary wave with an energy axis",
            "Igor .ibw waves are not read; export the spectrum as Scienta .txt or VAMAS.",
        )
    return None


FORMATS: list[FormatSpec] = [
    FormatSpec("xps.vamas", "VAMAS (ISO 14976)", _detect_vamas, _read_vamas),
    FormatSpec("xps.specs_xy", "SPECS SpecsLab export", _detect_specs, _read_specs),
    FormatSpec("xps.scienta", "Scienta text export", _detect_scienta, _read_scienta),
    FormatSpec("xps.casa", "CasaXPS table export", _detect_casa, _read_casa),
    FormatSpec("xps.sle", "SpecsLab .sle", _detect_sle),
    FormatSpec("xps.specs_xml", "SpecsLab XML", _detect_specs_xml),
    FormatSpec("xps.phi", "PHI MultiPak", _detect_phi),
    FormatSpec("xps.ibw", "Igor binary wave", _detect_ibw),
]
