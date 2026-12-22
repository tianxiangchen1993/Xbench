"""The export contract shared by every workbench (standard §7): atomic writes and
``manifest.csv``.

``available_output()``/``transactional_save()`` stay in :mod:`xbench_origin.session`
— that is Origin's own COM-session logic, not a plain-file concern.  This
module is for the ordinary files every workbench writes: PNG figures, CSV
tables, reports — write to a sibling temp file, then ``os.replace`` into
place, so a crash or a cancelled job never leaves a half-written product where
a finished one is expected.
"""

from __future__ import annotations

import csv
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from . import __version__
from .provenance import sha256_of

__all__ = ["atomic_write", "ManifestRow", "append_manifest", "MANIFEST_HEADER"]


def atomic_write(destination: Path, writer: Callable[[Path], None]) -> Path:
    """Call ``writer(temp_path)``, then move it onto ``destination`` atomically.

    ``writer`` raising leaves ``destination`` untouched and cleans up its own
    temp file — a failed export never overwrites a previously good product.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f".{destination.stem}.{uuid4().hex}.tmp{destination.suffix}")
    try:
        writer(temp)
        os.replace(temp, destination)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return destination


@dataclass(frozen=True, slots=True)
class ManifestRow:
    """One product's provenance, as standard §3.2 / §7.6 requires it be recorded."""

    product_path: Path
    source_paths: tuple[Path, ...]
    parameters: dict[str, object]


MANIFEST_HEADER: tuple[str, ...] = (
    "product_path", "source_path", "source_sha256", "parameters",
    "created", "xbench_version",
)


def append_manifest(manifest_path: Path, rows: Sequence[ManifestRow]) -> Path:
    """Append rows to ``manifest.csv``, writing the header only if it is new.

    Appending (not rewriting) is what lets Step 5's "Export again" keep every past
    export's provenance instead of only the most recent one.
    """
    manifest_path = Path(manifest_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not manifest_path.is_file()
    stamp = datetime.now(tz=UTC).isoformat()

    with manifest_path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if is_new:
            writer.writerow(MANIFEST_HEADER)
        for row in rows:
            sources = row.source_paths or (Path(""),)
            for source in sources:
                digest = sha256_of(source) if source.name else ""
                writer.writerow([
                    str(row.product_path), str(source), digest,
                    repr(row.parameters), stamp, __version__,
                ])
    return manifest_path
