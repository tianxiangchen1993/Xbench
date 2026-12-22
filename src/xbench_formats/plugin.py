"""Register the new axes, techniques and data kinds, and the hook that looks inside files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from xbench_core.errors import XBenchError
from xbench_core.kinds import (
    register_content_reader,
    register_kind,
    register_technique,
    spec_for,
)
from xbench_core.readers import read_table
from xbench_core.units import register_axis
from xbench_epr import register as register_epr

from .base import Identification
from .detect import identify, load

# name, symbol, unit
AXES = (
    ("wavelength_nm", "λ", "nm"),
    ("binding_energy", "Binding energy", "eV"),
    ("kinetic_energy", "Kinetic energy", "eV"),
    ("wavenumber", "Wavenumber", "cm⁻¹"),
    ("raman_shift", "Raman shift", "cm⁻¹"),
    ("chemical_shift", "δ", "ppm"),
    ("theta", "θ", "°"),
    ("x", "x", ""),
)
# name, value, technique name, technique value, x axis, y title, high to low
KINDS = (
    ("UVVIS", "uvvis", "UVVIS", "UV-vis", "wavelength_nm", "Intensity (a.u.)", False),
    ("XPS", "xps", "XPS", "XPS", "binding_energy", "Intensity (a.u.)", True),
    ("FTIR", "ftir", "FTIR", "FTIR", "wavenumber", "Intensity (a.u.)", True),
    ("RAMAN", "raman", "RAMAN", "Raman", "raman_shift", "Intensity (a.u.)", False),
    ("NMR", "nmr", "NMR", "NMR", "chemical_shift", "Intensity (a.u.)", True),
    ("TABLE", "table", "TABLE", "Table", "x", "y", False),
)


@dataclass(frozen=True, slots=True)
class Answer:
    """What xbench_core.kinds needs to know about a file."""

    status: str
    kind: str
    plain_table: bool  # read_typed may read it as columns of numbers


def _ask(path: Path | str) -> Answer:
    found = identify(path)
    status, kind = found.status, found.kind
    plain = found.format is not None and found.format.id.startswith("suffix.")
    if status == "ok" and not kind:
        try:
            kind = str(load(path, found)[0].kind)
        except XBenchError:
            status = "unreadable"
    if status == "ok" and kind == "table":
        status = "unknown"  # a plain table is not claimed: the old rules apply
    if status == "ok" and found.format.id.startswith(("tables.titled.", "tables.named.")):
        plain = _same_as_columns(path, found)
    return Answer(status, kind, plain)


def _same_as_columns(path: Path | str, found: Identification) -> bool:
    """True when the curve is just the first two columns, so the old reader gives the same."""
    try:
        signals, table = load(path, found), read_table(path)
    except XBenchError:
        return False
    first = signals[0]
    return (
        len(signals) == 1
        and first.axes[0].name == spec_for(found.kind).x_axis
        and np.array_equal(first.x, table.data[:, 0])
        and np.array_equal(first.data, table.data[:, 1])
    )


def register() -> None:
    """Safe to call more than once."""
    register_epr()
    for name, symbol, unit in AXES:
        register_axis(name, symbol, unit)
    for name, value, tech_name, tech_value, x_axis, y_label, reverse in KINDS:
        technique = register_technique(tech_name, tech_value)
        register_kind(
            name=name,
            value=value,
            technique=technique,
            x_axis=x_axis,
            y_label=y_label,
            min_columns=2,
            suffixes=(f".{value}.table",),
            x_reversed=reverse,
        )
    register_content_reader(_ask, load)
