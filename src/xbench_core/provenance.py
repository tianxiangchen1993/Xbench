"""Where a number came from.

Every Dataset and Derivation carries one of these.  The point is to answer
"how was this curve produced?" from the figure itself, months later, when a
reviewer asks — without digging through folders or chat logs.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import ProvenanceError

__all__ = ["Provenance", "sha256_of"]

_CHUNK = 1 << 20


def sha256_of(path: Path | str) -> str:
    """SHA-256 of a file, streamed so large patterns do not load into memory."""
    path = Path(path)
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(_CHUNK):
                digest.update(chunk)
    except OSError as exc:
        raise ProvenanceError(f"Cannot read file for hashing: {path} ({exc})") from exc
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class Provenance:
    """The origin of one dataset or derived result."""

    source: Path
    sha256: str
    size_bytes: int
    modified: datetime
    recorded: datetime
    producer: str = ""          # "PDFgui 2.0", "TOPAS v7", "Athena 0.9.26"
    parameters: dict[str, Any] = field(default_factory=dict)
    parents: tuple[str, ...] = ()   # sha256 of inputs this was derived from

    @classmethod
    def of_file(
        cls,
        path: Path | str,
        *,
        producer: str = "",
        parameters: dict[str, Any] | None = None,
        parents: tuple[str, ...] = (),
    ) -> Provenance:
        path = Path(path)
        try:
            stat = path.stat()
        except OSError as exc:
            raise ProvenanceError(f"Cannot read file attributes: {path} ({exc})") from exc
        return cls(
            source=path,
            sha256=sha256_of(path),
            size_bytes=stat.st_size,
            modified=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
            recorded=datetime.now(tz=UTC),
            producer=producer,
            parameters=dict(parameters or {}),
            parents=tuple(parents),
        )

    @property
    def short_hash(self) -> str:
        return self.sha256[:12]

    def is_stale(self) -> bool:
        """True when the file on disk no longer matches what was recorded.

        Cheap checks first (size, then mtime); the hash is computed only when
        both already match.  It has to actually be computed: size and mtime
        alone miss a same-length rewrite — one digit corrected in a ``.gr``, a
        re-export with the same number of points — and a copy, archive
        round-trip or ``rsync -t`` restores the mtime as well.  A figure that
        keeps claiming provenance for bytes it was not made from is worse than
        no provenance at all, and this record stores the hash precisely so that
        cannot happen.
        """
        try:
            stat = self.source.stat()
        except OSError:
            return True
        if stat.st_size != self.size_bytes:
            return True
        modified = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
        if abs((modified - self.modified).total_seconds()) > 1.0:
            return True
        try:
            return sha256_of(self.source) != self.sha256
        except ProvenanceError:
            return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": str(self.source),
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "modified": self.modified.isoformat(),
            "recorded": self.recorded.isoformat(),
            "producer": self.producer,
            "parameters": dict(self.parameters),
            "parents": list(self.parents),
        }
