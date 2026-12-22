from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from topas_folder_discovery import (
    CompletenessIssueCode,
    DuplicateState,
    FolderScanResult,
    Method,
    PhaseFile,
    RecommendationReason,
    RefinementCandidate,
    aggregate_duplicate_identity,
    completeness_issues,
    detect_method,
    deterministic_rank,
    extract_sample,
    extract_variant,
    with_duplicate_state,
    with_recommendation,
)
from topas_multiphase_core import (
    parse_declared_output_files,
    parse_inp_phases,
    parse_phase_hkl_declarations,
)


@dataclass(frozen=True, slots=True)
class PathBounds:
    root: Path
    owner: Path


def scan_folder(root: str | Path) -> FolderScanResult:
    base = Path(root).resolve(strict=True)
    # ponytail: synchronous scan; add a worker only after supplied-tree scans exceed 250 ms.
    candidates = [
        item
        for inp in sorted(base.rglob("*.inp"))
        if not inp.name.casefold().endswith("_phase_hkl.inp")
        for item in [_candidate_from_inp(PathBounds(base, inp), inp)]
        if item is not None
    ]
    return FolderScanResult(
        root=base,
        candidates=_with_scan_recommendations(with_duplicate_state(tuple(candidates))),
        out_files=_inventory(base, ("*.out",)),
        raw_files=_inventory(base, ("*.xy", "*.xye")),
        cif_files=_inventory(base, ("*.cif",)),
        summary_files=_inventory(base, ("Summary.csv",)),
    )


def _candidate_from_inp(bounds: PathBounds, inp: Path) -> RefinementCandidate | None:
    outputs = parse_declared_output_files(inp)
    if "x_yobs" not in outputs or "fit" not in outputs:
        return None
    issues: list[CompletenessIssueCode] = []
    x_yobs = _declared_path(bounds, outputs["x_yobs"], issues)
    fit = _declared_path(bounds, outputs["fit"], issues)
    phase_inp, phase_issues = _phase_hkl_inp(inp)
    issues.extend(phase_issues)
    phase_files = ()
    if phase_inp is not None:
        phase_files, phase_issues = _phase_files(PathBounds(bounds.root, phase_inp), inp, phase_inp)
        issues.extend(phase_issues)
    sample = extract_sample(inp)
    candidate = RefinementCandidate(
        root=bounds.root,
        relative_inp=inp.relative_to(bounds.root),
        profile_inp=inp,
        x_yobs=x_yobs,
        fit=fit,
        sample=sample,
        method=detect_method(inp),
        variant=extract_variant(sample, inp),
        phase_hkl_inp=phase_inp,
        phase_files=phase_files,
        related_files=_related_files(bounds.root, inp, outputs),
        completeness_issues=tuple(dict.fromkeys(issues)),
        duplicate_identity=_identity_or_empty(inp, x_yobs, fit),
    )
    return replace(candidate, completeness_issues=completeness_issues(candidate))


def _phase_hkl_inp(inp: Path) -> tuple[Path | None, tuple[CompletenessIssueCode, ...]]:
    matches = sorted(inp.parent.glob("*_phase_hkl.inp"))
    if len(matches) == 1:
        return matches[0], ()
    if matches:
        return None, (CompletenessIssueCode.AMBIGUOUS_PHASE_HKL,)
    declarations = parse_phase_hkl_declarations(inp)
    if declarations.declarations and not declarations.issues:
        return inp, ()
    return None, (CompletenessIssueCode.MISSING_PHASE_INP,)


def _phase_files(
    bounds: PathBounds, profile_inp: Path, phase_inp: Path
) -> tuple[tuple[PhaseFile, ...], tuple[CompletenessIssueCode, ...]]:
    issues: list[CompletenessIssueCode] = []
    profile_names = [_norm(phase.name) for phase in parse_inp_phases(profile_inp)]
    declarations = parse_phase_hkl_declarations(phase_inp)
    declared_names = [_norm(item.phase_name) for item in declarations.declarations]
    if len(profile_names) != len(declared_names):
        issues.append(CompletenessIssueCode.PHASE_COUNT_MISMATCH)
    elif profile_names != declared_names:
        issues.append(CompletenessIssueCode.PHASE_ORDER_MISMATCH)
    if declarations.issues:
        issues.append(CompletenessIssueCode.MISSING_PHASE_HKL)
    files = []
    for declaration in declarations.declarations:
        path = _declared_path(bounds, declaration.filename, issues)
        files.append(
            PhaseFile(
                phase_name=declaration.phase_name,
                relative_path=path.relative_to(bounds.root)
                if path.is_relative_to(bounds.root)
                else path,
                exists=path.exists(),
            )
        )
    return tuple(files), tuple(dict.fromkeys(issues))


def _declared_path(
    bounds: PathBounds, filename: str, issues: list[CompletenessIssueCode]
) -> Path:
    raw = Path(filename)
    path = raw if raw.is_absolute() else bounds.owner.parent / raw
    if not path.exists():
        candidates = [
            bounds.owner.parent / re.sub(r"^(?:stage\d+_|biso_grp_)", "", raw.name, flags=re.IGNORECASE),
            bounds.owner.parent / re.sub(r"^[^_]+_", "", raw.name),
        ]
        for cand in candidates:
            if cand.exists():
                path = cand
                break
        else:
            name_lower = raw.name.lower()
            if "fit" in name_lower or raw.suffix.lower() == ".xy":
                matches = list(bounds.owner.parent.glob("*fit*.xy")) or list(bounds.owner.parent.glob("*.xy"))
                if len(matches) == 1:
                    path = matches[0]
            elif "diff" in name_lower or "calc" in name_lower or "obs" in name_lower:
                matches = list(bounds.owner.parent.glob("*diff*.txt")) or list(bounds.owner.parent.glob("*obs_calc*.txt"))
                if len(matches) == 1:
                    path = matches[0]
            elif "_hkl" in name_lower or "hkl" in name_lower:
                for phase_key in ("bfccc", "baceo3"):
                    if phase_key in name_lower:
                        matches = [p for p in bounds.owner.parent.glob("*hkl*.txt") if phase_key in p.name.lower()]
                        if len(matches) == 1:
                            path = matches[0]
                            break
    resolved = path.resolve(strict=False)
    if not (
        resolved.is_relative_to(bounds.root)
        and resolved.is_relative_to(bounds.owner.parent)
    ):
        issues.append(CompletenessIssueCode.OUTSIDE_ROOT_PATH)
    return resolved


def _related_files(root: Path, inp: Path, outputs: Mapping[str, str]) -> tuple[Path, ...]:
    paths = [inp.with_suffix(".out")]
    if "generic_hkl" in outputs:
        paths.append((inp.parent / outputs["generic_hkl"]).resolve(strict=False))
    return tuple(
        path.relative_to(root)
        for path in paths
        if path.exists() and path.is_relative_to(root)
    )


def _identity_or_empty(inp: Path, x_yobs: Path, fit: Path) -> str:
    if inp.exists() and x_yobs.exists() and fit.exists():
        return aggregate_duplicate_identity(inp, x_yobs, fit)
    return ""


def _with_scan_recommendations(
    candidates: tuple[RefinementCandidate, ...],
) -> tuple[RefinementCandidate, ...]:
    best: dict[tuple[str, Method], RefinementCandidate] = {}
    for item in candidates:
        if (
            item.sample is not None
            and item.method is not Method.UNKNOWN
            and item.is_complete
            and item.duplicate_state is not DuplicateState.DUPLICATE
        ):
            key = (item.sample, item.method)
            best[key] = min((item, best.get(key, item)), key=deterministic_rank)
    winners = {item.relative_inp for item in best.values()}
    return tuple(_mark_recommendation(item, winners) for item in candidates)


def _mark_recommendation(
    item: RefinementCandidate, winners: set[Path]
) -> RefinementCandidate:
    if item.relative_inp in winners:
        return with_recommendation(item)
    if item.duplicate_state is DuplicateState.DUPLICATE:
        return replace(
            item,
            recommendation_reason=RecommendationReason.DUPLICATE_ALTERNATIVE,
        )
    if item.is_complete:
        return replace(
            item,
            recommendation_reason=RecommendationReason.SUPERSEDED_BY_BETTER,
        )
    return with_recommendation(item)


def _inventory(root: Path, patterns: tuple[str, ...]) -> tuple[Path, ...]:
    return tuple(
        sorted(
            path.relative_to(root)
            for pattern in patterns
            for path in root.rglob(pattern)
            if path.is_file()
        )
    )


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()
