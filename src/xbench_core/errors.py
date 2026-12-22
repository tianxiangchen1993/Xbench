"""XBench core exceptions.

Every error carries enough context to be shown directly to a student:
the file it came from, the line if known, and what was expected.
"""

from __future__ import annotations

from pathlib import Path


class XBenchError(Exception):
    """Base class for every error raised by XBench."""


class DataFormatError(XBenchError):
    """A data file could not be parsed.

    The message is written to be shown verbatim in the GUI, so it names the
    file, the offending line when known, and what the reader expected.
    """

    def __init__(
        self,
        message: str,
        *,
        path: Path | str | None = None,
        line_number: int | None = None,
        expected: str | None = None,
    ) -> None:
        self.path = Path(path) if path is not None else None
        self.line_number = line_number
        self.expected = expected
        parts = [message]
        if self.path is not None:
            location = str(self.path)
            if line_number is not None:
                location = f"{location}:{line_number}"
            parts.append(f"File: {location}")
        if expected:
            parts.append(f"Expected: {expected}")
        super().__init__("\n".join(parts))


class UnitError(XBenchError):
    """A unit conversion was requested with missing or impossible inputs."""


class ProvenanceError(XBenchError):
    """A provenance record could not be produced (file vanished, unreadable)."""


class RecipeError(XBenchError):
    """A processing recipe cannot be run as written.

    Unknown step, bad parameters, or a step whose recorded version differs
    from the one installed — replaying that would not reproduce the result.
    """
