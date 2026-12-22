from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from enum import StrEnum, unique
from pathlib import Path
from typing import Final

SAMPLE_RE: Final = re.compile(r"(?<![A-Za-z0-9])(Li\d+)(?!\d)", flags=re.IGNORECASE)
SAMPLE_RANGE_RE: Final = re.compile(r"Li\d+\s*-\s*Li\d+", flags=re.IGNORECASE)


@unique
class Method(StrEnum):
    XRD = "XRD"
    ND = "ND"
    UNKNOWN = "unknown"


@unique
class CompletenessIssueCode(StrEnum):
    MISSING_SAMPLE = "missing_sample"
    UNKNOWN_METHOD = "unknown_method"
    MISSING_PROFILE_INP = "missing_profile_inp"
    MISSING_X_YOBS = "missing_x_yobs"
    MISSING_FIT = "missing_fit"
    MISSING_PHASE_HKL = "missing_phase_hkl"
    MISSING_PHASE_INP = "missing_phase_inp"
    AMBIGUOUS_PHASE_HKL = "ambiguous_phase_hkl"
    PHASE_COUNT_MISMATCH = "phase_count_mismatch"
    PHASE_ORDER_MISMATCH = "phase_order_mismatch"
    OUTSIDE_ROOT_PATH = "outside_root_path"


@unique
class DuplicateState(StrEnum):
    UNIQUE = "unique"
    CANONICAL = "canonical"
    DUPLICATE = "duplicate"


@unique
class RecommendationReason(StrEnum):
    BEST_CANONICAL = "best_canonical"
    DUPLICATE_ALTERNATIVE = "duplicate_alternative"
    UNKNOWN_OR_INCOMPLETE = "unknown_or_incomplete"
    SUPERSEDED_BY_BETTER = "superseded_by_better"


@dataclass(frozen=True, slots=True)
class PhaseFile:
    phase_name: str
    relative_path: Path
    exists: bool


@dataclass(frozen=True, slots=True)
class RefinementCandidate:
    root: Path
    relative_inp: Path
    profile_inp: Path
    x_yobs: Path
    fit: Path
    sample: str | None
    method: Method
    variant: str
    phase_hkl_inp: Path | None = None
    phase_files: tuple[PhaseFile, ...] = ()
    related_files: tuple[Path, ...] = ()
    completeness_issues: tuple[CompletenessIssueCode, ...] = ()
    duplicate_identity: str = ""
    duplicate_state: DuplicateState = DuplicateState.UNIQUE
    canonical_relative_inp: Path | None = None
    recommendation_reason: RecommendationReason = (
        RecommendationReason.UNKNOWN_OR_INCOMPLETE
    )
    is_recommended: bool = False

    @property
    def is_complete(self) -> bool:
        return not self.completeness_issues


@dataclass(frozen=True, slots=True)
class Inventory:
    root: Path
    candidates: tuple[RefinementCandidate, ...]
    out_files: tuple[Path, ...] = ()
    raw_files: tuple[Path, ...] = ()
    cif_files: tuple[Path, ...] = ()
    summary_files: tuple[Path, ...] = ()


FolderScanResult = Inventory


def extract_sample(value: str | Path) -> str | None:
    for part in reversed(Path(value).parts):
        if SAMPLE_RANGE_RE.search(part):
            continue
        matches = SAMPLE_RE.findall(part)
        if matches:
            return f"Li{matches[-1][2:]}"
    path = Path(value)
    for part in reversed(path.parts):
        if part.upper() in ("XRD", "ND", "REPORTS", "00_XBENCH_PROCESSED_OUTPUTS"):
            continue
        m = re.search(r"\b(SXRD|RUN\d+(?:_[A-Za-z0-9]+)*)\b", part, flags=re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def detect_method(path: str | Path) -> Method:
    stem_tokens = re.split(r"[^A-Za-z0-9]+", Path(path).stem.upper())
    if "NPD" in stem_tokens or "ND" in stem_tokens or any(t.startswith("NPD") for t in stem_tokens):
        return Method.ND
    if "SXRD" in stem_tokens or "XRD" in stem_tokens or any(t.startswith("SXRD") for t in stem_tokens):
        return Method.XRD

    parts = [part.upper() for part in reversed(Path(path).parts[:-1])]
    for part in parts:
        if part in ("ND", "03_ND_FINAL") or part.startswith("NPD") or "RUN" in part:
            return Method.ND
        if part in ("XRD", "02_XRD_FINAL", "SXRD") or part.startswith("SXRD"):
            return Method.XRD

    return Method.UNKNOWN


def extract_variant(sample: str | None, path: str | Path) -> str:
    stem = Path(path).stem
    if sample is None:
        return stem
    prefix = f"{sample}_"
    if stem.startswith(prefix):
        return stem.removeprefix(prefix)
    if stem == sample:
        return "base"
    return stem


def aggregate_duplicate_identity(profile_inp: Path, x_yobs: Path, fit: Path) -> str:
    digest = hashlib.sha256()
    for path in (profile_inp, x_yobs, fit):
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def completeness_issues(candidate: RefinementCandidate) -> tuple[CompletenessIssueCode, ...]:
    issues = list(candidate.completeness_issues)
    if candidate.sample is None and CompletenessIssueCode.MISSING_SAMPLE not in issues:
        issues.append(CompletenessIssueCode.MISSING_SAMPLE)
    if candidate.method is Method.UNKNOWN and CompletenessIssueCode.UNKNOWN_METHOD not in issues:
        issues.append(CompletenessIssueCode.UNKNOWN_METHOD)
    for path, issue in (
        (candidate.profile_inp, CompletenessIssueCode.MISSING_PROFILE_INP),
        (candidate.x_yobs, CompletenessIssueCode.MISSING_X_YOBS),
        (candidate.fit, CompletenessIssueCode.MISSING_FIT),
    ):
        if not path.exists() and issue not in issues:
            issues.append(issue)
    if not candidate.phase_files and CompletenessIssueCode.MISSING_PHASE_HKL not in issues:
        issues.append(CompletenessIssueCode.MISSING_PHASE_HKL)
    if (
        any(not phase.exists for phase in candidate.phase_files)
        and CompletenessIssueCode.MISSING_PHASE_HKL not in issues
    ):
        issues.append(CompletenessIssueCode.MISSING_PHASE_HKL)
    return tuple(issues)


def deterministic_rank(candidate: RefinementCandidate) -> tuple[int, int, int, str]:
    return (
        0 if candidate.is_complete else 1,
        _variant_rank(candidate.variant),
        _delivery_path_rank(candidate.relative_inp),
        candidate.relative_inp.as_posix().casefold(),
    )


def with_duplicate_state(
    candidates: tuple[RefinementCandidate, ...],
) -> tuple[RefinementCandidate, ...]:
    groups: dict[tuple[str | None, Method, str], list[RefinementCandidate]] = {}
    for item in candidates:
        key = (item.sample, item.method, item.duplicate_identity)
        groups.setdefault(key, []).append(item)

    marked: list[RefinementCandidate] = []
    for item in candidates:
        # An empty fingerprint means required source files were unavailable;
        # incomplete candidates must not become duplicates of one another.
        if not item.duplicate_identity:
            marked.append(item)
            continue
        group = groups[(item.sample, item.method, item.duplicate_identity)]
        canonical = min(group, key=deterministic_rank)
        state = DuplicateState.UNIQUE
        if len(group) > 1:
            state = (
                DuplicateState.CANONICAL
                if item.relative_inp == canonical.relative_inp
                else DuplicateState.DUPLICATE
            )
        marked.append(
            replace(
                item,
                duplicate_state=state,
                canonical_relative_inp=canonical.relative_inp,
            )
        )
    return tuple(marked)


def with_recommendation(candidate: RefinementCandidate) -> RefinementCandidate:
    if (
        candidate.sample is None
        or candidate.method is Method.UNKNOWN
        or not candidate.is_complete
    ):
        return replace(
            candidate,
            is_recommended=False,
            recommendation_reason=RecommendationReason.UNKNOWN_OR_INCOMPLETE,
        )
    if candidate.duplicate_state is DuplicateState.DUPLICATE:
        return replace(
            candidate,
            is_recommended=False,
            recommendation_reason=RecommendationReason.DUPLICATE_ALTERNATIVE,
        )
    return replace(
        candidate,
        is_recommended=True,
        recommendation_reason=RecommendationReason.BEST_CANONICAL,
    )


def scan_folder(root: str | Path) -> FolderScanResult:
    from topas_folder_scan import scan_folder as scan

    return scan(root)


def _variant_rank(variant: str) -> int:
    lowered = variant.casefold()
    if lowered.endswith("_errors") or "ratio_esd" in lowered:
        return 0
    return 1


def _delivery_path_rank(relative_path: Path) -> int:
    parts = {part.casefold() for part in relative_path.parts}
    if "02_xrd_final" in parts or "03_nd_final" in parts:
        return 0
    return 1
