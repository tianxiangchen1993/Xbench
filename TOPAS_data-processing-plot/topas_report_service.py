from __future__ import annotations

import csv
import json
import math
from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from topas_cif_parser import parse_cif
from topas_folder_discovery import Method, RefinementCandidate, scan_folder
from topas_multiphase_core import detect_axis_kind, load_profile
from topas_out_parser import parse_out
from topas_report_model import (
    CifResult,
    Diagnostic,
    MethodReport,
    OutPhase,
    ParsedNumber,
    ReportDocument,
    ReportPhase,
)


def _norm(value: str) -> str:
    return "".join(character for character in value.casefold() if character.isalnum())


def _phase_id(value: str) -> str:
    key = _norm(value)
    aliases = {
        "li2mno3": "Li2MnO3",
        "nmc": "NMC111",
        "ncm": "NMC111",
        "ncm111": "NMC111",
        "lini033co033mn033o2": "NMC111",
        "limn2o4": "LiMn2O4",
        "spinel": "LiMn2O4",
    }
    return aliases.get(key, value)


def _summary_rows(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {
            (row.get("sample", ""), row.get("method", "").upper()): row
            for row in csv.DictReader(handle)
        }


def _phase_cifs(root: Path, sample: str, method: str) -> dict[str, tuple[Path, CifResult]]:
    folder = root / "05_Structures_and_Instrument" / "Refined_CIF"
    result: dict[str, tuple[Path, CifResult]] = {}
    if not folder.is_dir():
        return result
    for path in sorted(folder.glob(f"{sample}_{method}_*_refined.cif")):
        cif = parse_cif(path)
        stem = path.stem.removesuffix("_refined")
        prefix = f"{sample}_{method}_"
        filename_phase = stem.removeprefix(prefix) if stem.startswith(prefix) else stem
        for value in (filename_phase, cif.phase_name):
            result.setdefault(_phase_id(value), (path, cif))
    return result


def _candidate_out(candidate: RefinementCandidate) -> Path:
    return candidate.profile_inp.with_suffix(".out")


def _number(value: str | None) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _derived_volume(lattice: dict[str, ParsedNumber]) -> ParsedNumber:
    values = {key: item.value for key, item in lattice.items()}
    if any(values.get(key) is None for key in ("a", "b", "c", "al", "be", "ga")):
        return ParsedNumber(None)
    a, b, c = (values[key] for key in ("a", "b", "c"))
    alpha, beta, gamma = (math.radians(values[key]) for key in ("al", "be", "ga"))
    factor = 1 + 2 * math.cos(alpha) * math.cos(beta) * math.cos(gamma)
    factor -= math.cos(alpha) ** 2 + math.cos(beta) ** 2 + math.cos(gamma) ** 2
    volume = a * b * c * math.sqrt(max(factor, 0.0))
    return ParsedNumber(volume, raw="derived from lattice")


def _out_weight(phase: OutPhase, out_phases: tuple[OutPhase, ...], qpa: dict[str, ParsedNumber]) -> ParsedNumber:
    direct = qpa.get(_phase_id(phase.name))
    if direct is not None:
        return direct
    return phase.weight_percent


def _diagnostic(
    diagnostics: list[Diagnostic],
    severity: str,
    code: str,
    message: str,
    candidate: RefinementCandidate,
    phase: str = "",
    source: str = "",
) -> None:
    diagnostics.append(
        Diagnostic(severity, code, message, candidate.sample or "", candidate.method.value, phase, source)
    )


def build_report(
    root: str | Path,
    candidates: Sequence[RefinementCandidate] | None = None,
) -> ReportDocument:
    base = Path(root).resolve(strict=True)
    if candidates is None:
        inventory = scan_folder(base)
        candidates = tuple(item for item in inventory.candidates if item.is_recommended)
    else:
        candidates = tuple(candidates)
    summaries = _summary_rows(base / "Summary.csv")
    diagnostics: list[Diagnostic] = []
    methods: list[MethodReport] = []

    for candidate in candidates:
        sample = candidate.sample or candidate.profile_inp.stem
        method = candidate.method.value
        summary = summaries.get((sample, method), {})
        out_path = _candidate_out(candidate)
        out = parse_out(out_path) if out_path.exists() else None
        if out is None:
            _diagnostic(diagnostics, "error", "missing_out", "OUT file is missing", candidate, source=str(out_path))
        cif_map = _phase_cifs(base, sample, method)
        out_phases = out.phases if out else ()
        report_phases: list[ReportPhase] = []
        for phase in out_phases:
            phase_key = _phase_id(phase.name)
            cif_item = cif_map.get(phase_key)
            cif_path, cif = cif_item if cif_item else (None, None)
            if cif is None:
                _diagnostic(diagnostics, "warning", "missing_cif", "No matching refined CIF", candidate, phase.name)
            weight = _out_weight(phase, out_phases, out.qpa_weights if out else {})
            summary_key = {
                "Li2MnO3": "Li2MnO3",
                "NMC111": "NCM",
                "LiMn2O4": "LiMn2O4",
            }.get(phase_key)
            summary_weight = _number(summary.get(f"{summary_key}_wt_pct") if summary_key else None)
            summary_esd = _number(summary.get(f"{summary_key}_esd_wt_pct") if summary_key else None)
            if summary_weight is not None:
                weight = ParsedNumber(summary_weight, summary_esd, "Summary.csv")
            report_phases.append(
                ReportPhase(
                    phase_id=phase_key,
                    name=phase.name,
                    space_group=phase.space_group,
                    weight_percent=weight.value,
                    weight_esd=weight.esd,
                    fraction_status=summary.get("phase_fraction_status", "unknown"),
                    lattice=phase.lattice,
                    volume=_derived_volume(phase.lattice),
                    r_bragg=phase.r_bragg,
                    out_path=out_path if out else None,
                    cif_path=cif_path,
                    hkl_path=next(
                        (candidate.root / item.relative_path for item in candidate.phase_files if _phase_id(item.phase_name) == phase_key and item.exists),
                        None,
                    ),
                )
            )
            if report_phases[-1].hkl_path is None:
                _diagnostic(
                    diagnostics,
                    "warning",
                    "missing_phase_hkl",
                    "No phase-specific HKL file is available",
                    candidate,
                    phase.name,
                )
            if cif is not None and cif.weight_percent is not None and weight.value is not None and abs(cif.weight_percent - weight.value) > 0.05:
                _diagnostic(diagnostics, "warning", "cif_weight_mismatch", f"CIF weight {cif.weight_percent} differs from report weight {weight.value}", candidate, phase.name, str(cif_path))
            if cif is not None and cif.r_wp is not None and out is not None and out.r_wp.value is not None:
                cif_rwp = cif.r_wp * 100.0 if cif.r_wp <= 1.5 else cif.r_wp
                if abs(cif_rwp - out.r_wp.value) > 0.02:
                    _diagnostic(
                        diagnostics,
                        "warning",
                        "cif_rwp_mismatch",
                        f"CIF Rwp {cif_rwp:.6g} differs from OUT Rwp {out.r_wp.value:.6g}",
                        candidate,
                        phase.name,
                        str(cif_path),
                    )

        rwp_summary = _number(summary.get("Rwp_pct"))
        if out and out.r_wp.value is not None and rwp_summary is not None and abs(out.r_wp.value - rwp_summary) > 0.02:
            _diagnostic(diagnostics, "warning", "rwp_mismatch", f"Summary Rwp {rwp_summary} differs from OUT {out.r_wp.value}", candidate, source=str(out_path))
        weights = [phase.weight_percent for phase in report_phases if phase.weight_percent is not None]
        if weights and abs(sum(weights) - 100.0) > 0.1:
            _diagnostic(diagnostics, "warning", "fraction_sum", f"Phase fractions sum to {sum(weights):.4f}%", candidate)
        axis_kind = detect_axis_kind(candidate.profile_inp, method)
        try:
            load_profile(candidate.x_yobs, candidate.fit)
        except (OSError, ValueError) as exc:
            _diagnostic(
                diagnostics,
                "error",
                "profile_parse_error",
                f"Profile files cannot be aligned: {exc}",
                candidate,
                source=str(candidate.x_yobs),
            )
        methods.append(
            MethodReport(
                sample=sample,
                method=method,
                candidate_path=candidate.relative_inp,
                inp_path=candidate.profile_inp,
                out_path=out_path if out else None,
                profile_xy_path=candidate.x_yobs,
                profile_fit_path=candidate.fit,
                out=out,
                phases=tuple(report_phases),
                axis_kind=axis_kind,
                fraction_status=summary.get("phase_fraction_status", "unknown"),
                summary=summary,
            )
        )
    return ReportDocument(
        root=base,
        generated_at=datetime.now(timezone.utc).isoformat(),
        methods=tuple(methods),
        diagnostics=tuple(diagnostics),
    )


def _json_value(value: Any) -> Any:
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def write_report_artifacts(document: ReportDocument, output_dir: str | Path) -> tuple[Path, Path]:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "report.json"
    diagnostics_path = target / "report_diagnostics.csv"
    json_path.write_text(
        json.dumps(_json_value(asdict(document)), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with diagnostics_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["severity", "code", "message", "sample", "method", "phase", "source"],
        )
        writer.writeheader()
        writer.writerows(asdict(item) for item in document.diagnostics)
    return json_path, diagnostics_path
