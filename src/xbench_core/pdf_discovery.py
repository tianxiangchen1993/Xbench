"""Exact-path discovery for the native PDF workbench."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .kinds import DataKind, Technique, kind_for_path, spec_for


class PdfDiscoveryRejectReason(StrEnum):
    """Why an exact PDF input path could not enter the load queue."""

    MISSING = "missing"
    NON_FILE = "non_file"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class PdfDiscoveredPath:
    """One canonical total-scattering source accepted for later loading."""

    path: Path
    kind: DataKind


@dataclass(frozen=True, slots=True)
class PdfRejectedPath:
    """One canonical input rejected before any numeric reading happens."""

    path: Path
    reason: PdfDiscoveryRejectReason


@dataclass(frozen=True, slots=True)
class PdfDiscoveryResult:
    """Accepted and rejected paths from exact PDF input discovery."""

    accepted: tuple[PdfDiscoveredPath, ...]
    rejected: tuple[PdfRejectedPath, ...]


def discover_pdf_inputs(
    paths: Iterable[Path | str],
    *,
    excludes: frozenset[str],
) -> PdfDiscoveryResult:
    """Classify exact PDF workbench files and directories without reading data."""
    accepted: dict[Path, PdfDiscoveredPath] = {}
    rejected: dict[Path, PdfRejectedPath] = {}

    for raw_path in paths:
        path = Path(raw_path)
        canonical = path.resolve(strict=False)
        if not path.exists():
            rejected.setdefault(
                canonical,
                PdfRejectedPath(canonical, PdfDiscoveryRejectReason.MISSING),
            )
            continue
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if any(part in excludes for part in child.relative_to(path).parts[:-1]):
                    continue
                if child.is_file():
                    _record_pdf_candidate(child, accepted, rejected)
                elif not child.is_dir():
                    child_path = child.resolve(strict=False)
                    rejected.setdefault(
                        child_path,
                        PdfRejectedPath(child_path, PdfDiscoveryRejectReason.NON_FILE),
                    )
            continue
        if path.is_file():
            _record_pdf_candidate(path, accepted, rejected)
            continue
        rejected.setdefault(
            canonical,
            PdfRejectedPath(canonical, PdfDiscoveryRejectReason.NON_FILE),
        )

    return PdfDiscoveryResult(
        accepted=tuple(accepted[path] for path in sorted(accepted)),
        rejected=tuple(rejected[path] for path in sorted(rejected)),
    )


def _record_pdf_candidate(
    path: Path,
    accepted: dict[Path, PdfDiscoveredPath],
    rejected: dict[Path, PdfRejectedPath],
) -> None:
    canonical = path.resolve(strict=False)
    if canonical in accepted or canonical in rejected:
        return

    kind = kind_for_path(canonical)
    match kind:
        case None:
            rejected[canonical] = PdfRejectedPath(
                canonical,
                PdfDiscoveryRejectReason.UNSUPPORTED,
            )
        case DataKind() as data_kind:
            match spec_for(data_kind).technique:
                case Technique.TOTAL_SCATTERING:
                    accepted[canonical] = PdfDiscoveredPath(canonical, data_kind)
                case _:
                    # Any other technique — built-in or from a plugin — is
                    # simply not something the PDF workbench loads.
                    rejected[canonical] = PdfRejectedPath(
                        canonical,
                        PdfDiscoveryRejectReason.UNSUPPORTED,
                    )
