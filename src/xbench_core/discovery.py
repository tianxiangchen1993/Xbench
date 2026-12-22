"""Recursive scan of a data directory into a reviewable inventory."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .kinds import DataKind, Technique, kind_for_path, sniff_kind, spec_for
from .naming import (
    SampleIdentityTable,
    base_sample_name,
    extract_qmax,
    has_lorch_marker,
    parse_topas_name,
    wavelet_sample_name,
)
from .pdf_discovery import (
    PdfDiscoveredPath,
    PdfDiscoveryRejectReason,
    PdfDiscoveryResult,
    PdfRejectedPath,
)
from .pdf_discovery import (
    discover_pdf_inputs as _discover_pdf_inputs,
)

__all__ = [
    "IssueCode",
    "FoundFile",
    "PdfDiscoveredPath",
    "PdfDiscoveryRejectReason",
    "PdfDiscoveryResult",
    "PdfRejectedPath",
    "SampleGroup",
    "Inventory",
    "DEFAULT_EXCLUDES",
    "discover_pdf_inputs",
    "scan",
]

#: Directories never worth walking into.
DEFAULT_EXCLUDES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".codegraph",
        ".omo",
        "node_modules",
        "build",
        "dist",
        ".idea",
        ".vscode",
        "_temp",
        "_backup",
    }
)


class IssueCode(StrEnum):
    """Why a group may not be ready to plot.  Reported, never auto-resolved."""

    MISSING_QMAX = "missing_qmax"
    NO_DATASETS = "no_datasets"
    DUPLICATE_NAME = "duplicate_name"
    MIXED_TECHNIQUES = "mixed_techniques"
    FGR_WITHOUT_OBSERVED = "fgr_without_observed"


@dataclass(frozen=True, slots=True)
class FoundFile:
    """One classified file, before it is read."""

    path: Path
    kind: DataKind
    sample_id: str
    qmax: float | None = None
    lorch: bool = False
    size_bytes: int = 0
    method: str = ""  # "XRD" | "ND" from a TOPAS export name
    phase: str = ""  # phase label from a per-phase reflection list

    @property
    def technique(self) -> Technique:
        """The technique that produced this file, including TOPAS ND exports."""
        base = spec_for(self.kind).technique
        if base == Technique.XRD and self.method.upper() == "ND":
            return Technique.ND
        return base

    @property
    def relative_label(self) -> str:
        return self.path.name


@dataclass(slots=True)
class SampleGroup:
    """Every file found for one sample id."""

    sample_id: str
    files: list[FoundFile] = field(default_factory=list)
    issues: list[IssueCode] = field(default_factory=list)

    @property
    def techniques(self) -> tuple[Technique, ...]:
        seen: list[Technique] = []
        for found in self.files:
            technique = found.technique
            if technique not in seen:
                seen.append(technique)
        return tuple(seen)

    @property
    def kinds(self) -> tuple[DataKind, ...]:
        seen: list[DataKind] = []
        for found in self.files:
            if found.kind not in seen:
                seen.append(found.kind)
        return tuple(seen)

    def files_of(self, kind: DataKind | str) -> list[FoundFile]:
        """Files of one kind.

        Compares by value, not identity: a ``StrEnum`` that has crossed an API
        boundary (Qt stores it as a plain string) is still the same kind, and an
        identity check would silently return nothing.
        """
        return [found for found in self.files if found.kind == kind]

    @property
    def phases(self) -> tuple[str, ...]:
        """Phase labels seen in this sample's reflection lists."""
        seen: list[str] = []
        for found in self.files:
            if found.phase and found.phase not in seen:
                seen.append(found.phase)
        return tuple(seen)

    @property
    def qmax_values(self) -> tuple[float, ...]:
        values = {found.qmax for found in self.files if found.qmax is not None}
        return tuple(sorted(values, reverse=True))

    @property
    def is_multi_technique(self) -> bool:
        return len(self.techniques) > 1


@dataclass(slots=True)
class Inventory:
    """The result of a scan."""

    root: Path
    groups: dict[str, SampleGroup] = field(default_factory=dict)
    unrecognised: list[Path] = field(default_factory=list)

    @property
    def n_files(self) -> int:
        return sum(len(group.files) for group in self.groups.values())

    @property
    def sample_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.groups))

    def multi_technique_groups(self) -> list[SampleGroup]:
        return [group for group in self.groups.values() if group.is_multi_technique]

    def groups_with_issues(self) -> list[SampleGroup]:
        return [group for group in self.groups.values() if group.issues]

    def filtered(self, techniques: frozenset[Technique] | set[Technique]) -> Inventory:
        """A copy holding only files of the given techniques."""
        kept: dict[str, SampleGroup] = {}
        for sample_id, group in self.groups.items():
            files = [found for found in group.files if found.technique in techniques]
            if not files:
                continue
            narrowed = SampleGroup(sample_id=sample_id, files=files)
            narrowed.issues = _issues_for(narrowed)
            kept[sample_id] = narrowed
        return Inventory(root=self.root, groups=kept, unrecognised=list(self.unrecognised))

    def summary(self) -> str:
        """A one-screen report suitable for the log panel."""
        lines = [
            f"Scan root: {self.root}",
            f"Detect {self.n_files} data files, {len(self.groups)} samples, "
            f"{len(self.unrecognised)} unrecognized files",
        ]
        for sample_id in self.sample_ids:
            group = self.groups[sample_id]
            kinds = ", ".join(str(kind) for kind in group.kinds)
            techniques = "/".join(str(t) for t in group.techniques)
            line = f"  {sample_id}  [{techniques}]  {len(group.files)} files: {kinds}"
            if group.qmax_values:
                line += f"  Qmax={', '.join(f'{q:g}' for q in group.qmax_values)}"
            if group.phases:
                line += f"  Phase={', '.join(group.phases)}"
            if group.issues:
                line += "  ⚠ " + ", ".join(str(issue) for issue in group.issues)
            lines.append(line)
        return "\n".join(lines)


def discover_pdf_inputs(
    paths: Iterable[Path | str],
    *,
    excludes: frozenset[str] = DEFAULT_EXCLUDES,
) -> PdfDiscoveryResult:
    return _discover_pdf_inputs(paths, excludes=excludes)


def scan(
    root: Path | str,
    *,
    identity: SampleIdentityTable | None = None,
    excludes: frozenset[str] = DEFAULT_EXCLUDES,
) -> Inventory:
    """Walk ``root`` and classify every file into sample groups."""
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")

    identity = identity or SampleIdentityTable()
    grouped: dict[str, list[FoundFile]] = defaultdict(list)
    unrecognised: list[Path] = []

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in excludes for part in path.relative_to(root).parts[:-1]):
            continue
        # Name first; content only for suffixes a plugin asked to inspect.
        kind = kind_for_path(path) or sniff_kind(path)
        if kind is None:
            unrecognised.append(path)
            continue
        spec = spec_for(kind)
        sample_id = identity.resolve(path)
        if kind is DataKind.WAVELET and base_sample_name(path) not in identity.mapping:
            # wt_marked_MULTIPLE.txt is Athena's fixed, sample-agnostic export
            # name (see naming.wavelet_sample_name) — filename-based resolution
            # produces "wt_MULTIPLE" for every sample, silently merging them
            # into one group.  The folder is the only reliable signal, unless
            # the user has explicitly mapped this file's own detected name.
            folder_guess = wavelet_sample_name(path)
            if folder_guess:
                sample_id = identity.mapping.get(folder_guess, folder_guess)
        qmax = extract_qmax(path.name) if spec.qmax_relevant else None
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        topas = parse_topas_name(path.stem)
        grouped[sample_id].append(
            FoundFile(
                path=path,
                kind=kind,
                sample_id=sample_id,
                qmax=qmax,
                lorch=has_lorch_marker(path.name),
                size_bytes=size,
                method=topas.method if topas else "",
                phase=topas.phase if topas else "",
            )
        )

    groups: dict[str, SampleGroup] = {}
    for sample_id, files in grouped.items():
        group = SampleGroup(sample_id=sample_id, files=sorted(files, key=lambda f: f.path))
        group.issues = _issues_for(group)
        groups[sample_id] = group

    return Inventory(root=root, groups=groups, unrecognised=unrecognised)


def _issues_for(group: SampleGroup) -> list[IssueCode]:
    issues: list[IssueCode] = []
    if not group.files:
        issues.append(IssueCode.NO_DATASETS)
        return issues

    needs_qmax = [
        found
        for found in group.files
        if spec_for(found.kind).qmax_relevant and found.qmax is None
    ]
    if needs_qmax:
        issues.append(IssueCode.MISSING_QMAX)

    if group.files_of(DataKind.FGR) and not (
        group.files_of(DataKind.GR) or group.files_of(DataKind.GR_LORCH)
    ):
        issues.append(IssueCode.FGR_WITHOUT_OBSERVED)

    if len(group.techniques) > 1:
        # Not an error — it is the goal — but flag it so the user confirms the
        # files really belong to the same physical sample before correlating.
        issues.append(IssueCode.MIXED_TECHNIQUES)

    names = [found.path.name for found in group.files]
    if len(names) != len(set(names)):
        issues.append(IssueCode.DUPLICATE_NAME)

    return issues
