"""Data-transfer objects for the XAFS analysis pipeline.

All pipeline stages communicate through these immutable / mutable
dataclasses so that each module remains loosely coupled from the others.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SampleFiles:
    """One discovered sample directory with its categorised data files."""

    name: str
    root: Path
    files: dict[str, list[Path]]

    def first(self, role: str) -> Path | None:
        """Return the first file for *role*, or ``None``."""
        values = self.files.get(role, [])
        return values[0] if values else None


@dataclass
class Metric:
    """A single named measurement extracted from a sample."""

    name: str
    value: Any
    unit: str = ""


@dataclass
class SampleResult:
    """Accumulates metrics, warnings, and file artifacts for one sample."""

    sample: SampleFiles
    metrics: list[Metric] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    artifacts: list[Path] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineResult:
    """Top-level container returned by :func:`~xafs_software.pipeline.run_pipeline`.

    ``report_path`` and ``manifest_path`` are ``None`` for an
    Origin-only run, where no report or manifest is written.
    """

    samples: list[SampleResult]
    report_path: Path | None
    manifest_path: Path | None
    artifacts: list[Path] = field(default_factory=list)

