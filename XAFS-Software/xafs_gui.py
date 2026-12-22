"""Thin launcher kept for backward compatibility and PyInstaller specs.

The GUI implementation lives in the xafs_software.gui package.  This module
adds a dependency check so that a failed start names the package that is
actually missing instead of leaving the user to guess.
"""
from __future__ import annotations

import importlib.util
import sys

# Import name -> pip distribution that provides it.  ``None`` means the module
# ships with Python itself and cannot be installed with pip.
REQUIRED_MODULES: tuple[tuple[str, str | None], ...] = (
    ("tkinter", None),
    ("customtkinter", "customtkinter"),
    ("matplotlib", "matplotlib"),
    ("numpy", "numpy"),
    ("pandas", "pandas"),
    ("yaml", "pyyaml"),
    ("docx", "python-docx"),
    ("pptx", "python-pptx"),
    ("openpyxl", "openpyxl"),
)

try:
    from xafs_software.gui import XafsGui, main

    _IMPORT_ERROR: ImportError | None = None
except ImportError as exc:  # pragma: no cover - depends on the local install
    XafsGui = None  # type: ignore[assignment]
    main = None  # type: ignore[assignment]
    _IMPORT_ERROR = exc

__all__ = ["XafsGui", "main"]


def missing_dependencies() -> list[tuple[str, str | None]]:
    """Return the required modules that are not importable here."""
    missing = []
    for module, package in REQUIRED_MODULES:
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append((module, package))
    return missing


def _report_startup_failure() -> int:
    """Explain why the GUI could not start and how to fix it."""
    packages = dict(REQUIRED_MODULES)
    failed = getattr(_IMPORT_ERROR, "name", None)
    missing = missing_dependencies()
    to_install: list[str] = []

    print(f"XAFS Plotter could not start using {sys.executable}", file=sys.stderr)
    print(file=sys.stderr)
    print(f"    {type(_IMPORT_ERROR).__name__}: {_IMPORT_ERROR}", file=sys.stderr)
    print(file=sys.stderr)

    # The module named in the ImportError is the direct cause, whether or not
    # it is one of ours -- a broken install can raise from a transitive import.
    if failed:
        package = packages.get(failed, failed)
        print(f"The import that failed was: {failed}", file=sys.stderr)
        if package:
            to_install.append(package)

    others = [package for module, package in missing if package and module != failed]
    if others:
        print("Also not installed: " + ", ".join(others), file=sys.stderr)
        to_install.extend(others)

    if to_install:
        print(file=sys.stderr)
        print("Install with:", file=sys.stderr)
        print(f'    "{sys.executable}" -m pip install {" ".join(dict.fromkeys(to_install))}', file=sys.stderr)

    if any(package is None for _module, package in missing):
        print(file=sys.stderr)
        print("tkinter ships with Python and cannot be pip-installed. On Windows,", file=sys.stderr)
        print("re-run the Python installer and enable 'tcl/tk and IDLE'.", file=sys.stderr)
        print("In Conda: conda install tk", file=sys.stderr)
    return 1


def run() -> int:
    """Start the GUI, or explain clearly why it cannot start."""
    if _IMPORT_ERROR is not None or main is None:
        return _report_startup_failure()
    return main()


if __name__ == "__main__":
    raise SystemExit(run())
