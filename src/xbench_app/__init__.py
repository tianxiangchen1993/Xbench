"""xbench_app — the PySide6 shell.

PySide6 rather than PyQt6: the platform needs Qt-grade tables and docking, and
PySide6 is LGPL, so distributing an executable to the group — and open-sourcing
later — stays unencumbered.  Migrating the existing PyQt6 TOPAS code is mostly
an import rename plus ``pyqtSignal`` → ``Signal``.

This package is the only one allowed to import a GUI toolkit; the CI import
contracts forbid it everywhere else, which is what keeps the logic scriptable.
"""

from __future__ import annotations

from xbench_core import __version__  # one number for the whole suite

__all__ = ["__version__"]
