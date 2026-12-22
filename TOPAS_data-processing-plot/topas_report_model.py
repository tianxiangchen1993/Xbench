from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class ParsedNumber:
    value: float | None
    esd: float | None = None
    raw: str = ""
    line_number: int | None = None


@dataclass(frozen=True, slots=True)
class OutPhase:
    name: str
    space_group: str = ""
    scale: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    r_bragg: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    phase_mac: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    weight_percent: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    lattice: dict[str, ParsedNumber] = field(default_factory=dict)
    volume: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    source_line: int | None = None


@dataclass(frozen=True, slots=True)
class OutResult:
    path: Path
    r_wp: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    r_exp: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    r_p: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    gof: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    weighted_durbin_watson: ParsedNumber = field(
        default_factory=lambda: ParsedNumber(None)
    )
    phases: tuple[OutPhase, ...] = ()
    qpa_weights: dict[str, ParsedNumber] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CifResult:
    path: Path
    data_name: str = ""
    phase_name: str = ""
    space_group: str = ""
    space_group_number: int | None = None
    cell: dict[str, float] = field(default_factory=dict)
    r_wp: float | None = None
    weight_percent: float | None = None
    source_out: str = ""


@dataclass(frozen=True, slots=True)
class ReportPhase:
    phase_id: str
    name: str
    space_group: str
    weight_percent: float | None = None
    weight_esd: float | None = None
    fraction_status: str = "unknown"
    lattice: dict[str, ParsedNumber] = field(default_factory=dict)
    volume: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    r_bragg: ParsedNumber = field(default_factory=lambda: ParsedNumber(None))
    out_path: Path | None = None
    cif_path: Path | None = None
    hkl_path: Path | None = None


@dataclass(frozen=True, slots=True)
class Diagnostic:
    severity: str
    code: str
    message: str
    sample: str = ""
    method: str = ""
    phase: str = ""
    source: str = ""


@dataclass(frozen=True, slots=True)
class MethodReport:
    sample: str
    method: str
    candidate_path: Path
    inp_path: Path
    out_path: Path | None
    profile_xy_path: Path
    profile_fit_path: Path
    out: OutResult | None
    phases: tuple[ReportPhase, ...]
    axis_kind: str
    fraction_status: str = "unknown"
    summary: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReportDocument:
    root: Path
    generated_at: str
    methods: tuple[MethodReport, ...]
    diagnostics: tuple[Diagnostic, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)
