"""Shared utility functions used across the XAFS analysis pipeline.

This module centralises string normalisation, column lookup, and filename
sanitisation helpers that were previously duplicated in *readers*,
*analysis*, *origin_project*, and *xas_edges*.
"""

from __future__ import annotations

import pandas as pd


def normalize_name(value: str) -> str:
    """Normalise a column / key name for case-insensitive, separator-agnostic comparison.

    Strips whitespace and removes underscores, hyphens, and spaces, then
    lower-cases the result.  This is the canonical normaliser shared by the
    readers, analysis, origin-export, and XAS-edge-detection modules.

    >>> normalize_name("R Factor")
    'rfactor'
    >>> normalize_name("  k-space  ")
    'kspace'
    """
    return value.strip().lower().replace("_", "").replace("-", "").replace(" ", "")


def find_column(frame: pd.DataFrame, names: tuple[str, ...]) -> str | None:
    """Return the first column in *frame* whose normalised name matches one of *names*.

    Returns ``None`` when no match is found.  The comparison uses
    :func:`normalize_name` so that e.g. ``"R Factor"`` matches ``"r_factor"``.

    Parameters
    ----------
    frame:
        DataFrame whose column labels are searched.
    names:
        One or more candidate column names (in priority order).
    """
    wanted = {normalize_name(name) for name in names}
    for column in frame.columns:
        if normalize_name(str(column)) in wanted:
            return str(column)
    return None


def safe_filename(value: str) -> str:
    """Return a filesystem-safe version of *value*.

    Non-alphanumeric characters (except ``-`` and ``_``) are replaced with
    underscores.  An empty result falls back to ``"sample"``.

    >>> safe_filename("Co K / 2026-05")
    'Co_K___2026-05'
    """
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in value.strip())
    return safe or "sample"
