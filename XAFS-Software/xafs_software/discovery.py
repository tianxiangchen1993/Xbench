"""Automatic discovery of XAFS sample directories and their data files.

Scans a *data_root* directory for sub-folders that contain recognised XAFS
file patterns (e.g. ``.nor``, ``.chik3``, ``.rmag``) and returns a list of
:class:`~xafs_software.models.SampleFiles` objects.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path

from . import style
from .models import SampleFiles


ROLE_PATTERNS: dict[str, tuple[str, ...]] = {
    "xanes": ("*.nor",),
    # Athena writes the derivative as .nder or .der depending on export dialog
    # and version; both are the same first-derivative XANES data.
    "derivative": ("*.nder", "*.der"),
    # Athena writes the k weight into the extension; accept them all and let
    # ROLE_SORT_KEYS put the highest weight first.
    "k_space": ("*.chik3", "*.chik2", "*.chik1", "*.chik", "*.chi"),
    "r_magnitude": ("*.chir_mag",),
    "r_real": ("*.chir_re",),
    "wavelet": ("wt_marked_MULTIPLE*.txt",),
    "fit_k": ("*.k1", "*.k2", "*.k3"),
    "fit_rmag": ("*.rmag",),
    "fit_rre": ("*.rre",),
    "fit_table": ("*fitting*.csv", "*fit*.csv"),
    "lcf": ("*.lcf",),
    "lcf_sequence": ("*lcf_sequence*.xls*", "*LCF*sequence*.xls*", "*LCF*Sequence*.xls*", "*lcf*Sequence*.xls*"),
    "paths": ("*+paths*",),
    "project": ("*.fpj", "*.prj"),
}


def _k_space_sort_key(path: Path, relative: str) -> tuple[int, str]:
    """Highest k weight first, so ``first("k_space")`` prefers ``.chik3``."""
    return (-style.k_weight(None, path), relative)


# role -> key(path, relative_path_lowercased); roles without an entry sort by path.
ROLE_SORT_KEYS = {"k_space": _k_space_sort_key}


def discover_samples(data_root: str | Path, exclude_dirs: set[str] | None = None) -> list[SampleFiles]:
    root = Path(data_root)
    if not root.exists():
        return []

    excluded = exclude_dirs or set()
    child_samples: list[SampleFiles] = []
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or _is_excluded(child.name, excluded):
            continue
        files = collect_role_files(child, excluded)
        if files:
            child_samples.append(SampleFiles(name=child.name, root=child, files=files))

    if child_samples:
        return child_samples

    root_files = collect_role_files(root, excluded)
    if root_files:
        return [SampleFiles(name=root.name, root=root, files=root_files)]
    return []


def collect_role_files(root: Path, exclude_dirs: set[str]) -> dict[str, list[Path]]:
    files: dict[str, list[Path]] = {}
    for role, patterns in ROLE_PATTERNS.items():
        matches: list[Path] = []
        for pattern in patterns:
            for path in root.rglob(pattern):
                if not path.is_file():
                    continue
                if any(_is_excluded(part, exclude_dirs) for part in path.relative_to(root).parts):
                    continue
                matches.append(path)
        if matches:
            sort_key = ROLE_SORT_KEYS.get(role)
            if sort_key is None:
                files[role] = sorted(set(matches), key=lambda p: str(p.relative_to(root)).lower())
            else:
                files[role] = sorted(
                    set(matches), key=lambda p: sort_key(p, str(p.relative_to(root)).lower())
                )
    return files


def _is_excluded(name: str, patterns: set[str]) -> bool:
    lowered = name.lower()
    return any(fnmatchcase(lowered, pattern.lower()) for pattern in patterns)
