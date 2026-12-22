"""Errors raised while driving OriginPro.

Origin failures are the ones students hit most, so each message says what to
check rather than only what went wrong.
"""

from __future__ import annotations

from pathlib import Path

from xbench_core.errors import XBenchError


class OriginError(XBenchError):
    """Base class for OriginPro problems."""


class OriginUnavailable(OriginError):
    """The ``originpro`` package or an Origin installation is not usable.

    Raised at connect time, never at import time, so the rest of XBench keeps
    working on a machine without Origin — the CSV/Excel fallback path stays
    available, as it already does in the TOPAS tool.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(
            f"Cannot connect to OriginPro: {reason}\n"
            "Check: ① Installed OriginPro 2021 or later. "
            "② Current Python Yes 64 bit CPython 3.12 (originpro Unsupported 3.13). "
            "③ already pip install originpro.\n"
            "No Origin export remains available CSV/Excel."
        )
        self.reason = reason


class OriginSessionError(OriginError):
    """The Origin session could not be created or has become unusable."""


class OriginSaveError(OriginError):
    """Origin reported success but produced no usable project file."""

    def __init__(self, path: Path | str, detail: str = "") -> None:
        message = f"Origin Could not write project file: {path}"
        if detail:
            message = f"{message}\n{detail}"
        super().__init__(message)
        self.path = Path(path)


class OriginConcurrencyError(OriginError):
    """A second Origin service was started while one was already running.

    Origin's COM server is single-instance: two sessions fight over the same
    application and corrupt each other's projects.  This is a programming
    error, caught early and loudly.
    """


class VerificationError(OriginError):
    """A saved project did not reproduce its own preview."""
