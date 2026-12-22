"""Entry point, with the runtime checks that save an afternoon of confusion.

Origin-draw learned this the hard way: refuse to start on the wrong Python
rather than failing later inside a COM call with an unreadable message.  The
check runs *before* any Qt object exists, so it reports on the console where a
missing GUI toolkit cannot hide it.
"""

from __future__ import annotations

import sys

__all__ = ["main", "runtime_problem", "REQUIRED_PYTHON"]

#: originpro does not support 3.13, and the Origin export path is not optional.
REQUIRED_PYTHON = (3, 12)


def runtime_problem(
    version: tuple[int, int] | None = None,
    *,
    is_64bit: bool | None = None,
    strict: bool = False,
) -> str | None:
    """Describe why this interpreter is unsuitable, or ``None`` if it is fine.

    Args:
        strict: Require exactly :data:`REQUIRED_PYTHON`.  The GUI itself runs on
            3.11+, so by default a newer Python is a warning, not a refusal —
            only the Origin path truly needs 3.12.
    """
    version = version or sys.version_info[:2]
    is_64bit = sys.maxsize > 2**32 if is_64bit is None else is_64bit

    if not is_64bit:
        return (
            "Current Python Yes 32 bit.originpro Requires 64 bit CPython, "
            "Use 64 bit interpreter."
        )
    if version < (3, 11):
        return (
            f"Current Python Yes {version[0]}.{version[1]}, XBench Requires 3.11 or later"
            f" (Origin Export requires exactly {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]})."
        )
    if strict and version != REQUIRED_PYTHON:
        return (
            f"Current Python Yes {version[0]}.{version[1]}, "
            f"Origin Export requires {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]} 64 bit."
        )
    return None


def origin_runtime_note() -> str | None:
    """A note about the Origin path on this interpreter, if it is not ideal."""
    if sys.version_info[:2] != REQUIRED_PYTHON:
        return (
            f"Note: Current Python {sys.version_info.major}.{sys.version_info.minor} "
            f"is not {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]}, "
            "OriginPro export will be unavailable (Preview and PNG export remain available)."
        )
    return None


def main(argv: list[str] | None = None) -> int:
    problem = runtime_problem()
    if problem is not None:
        print(f"XBench Cannot start: {problem}", file=sys.stderr)
        print(f"Current interpreter: {sys.executable}", file=sys.stderr)
        return 2

    from PySide6.QtWidgets import QApplication

    from xbench_core.plugins import load_plugins
    from xbench_plot import configure_cjk_fonts

    from .launcher import LauncherWindow

    # Before any window exists, so every workbench sees the plugins' kinds.
    for result in load_plugins():
        stream = sys.stdout if result.ok else sys.stderr
        print(f"[{'INFO' if result.ok else 'WARN'}] {result.describe()}", file=stream)

    cjk_font = configure_cjk_fonts()

    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("XBench")
    app.setOrganizationName("XBench")

    window = LauncherWindow()
    # The launcher has a status bar, not an activity log; per-run detail belongs
    # in whichever workbench actually does the work.
    note = origin_runtime_note()
    if note:
        window.status.showMessage(note)
    print(f"[INFO] Python {sys.version.split()[0]}  {sys.executable}")
    if cjk_font:
        print(f"[INFO] Unicode font for figures: {cjk_font}")
    else:
        print(
            "[WARN] No compatible font found. Some characters may appear as boxes. "
            "Check the installed fonts on Windows.",
            file=sys.stderr,
        )
    window.show()
    try:
        return app.exec()
    finally:
        # An Origin session opened by the workbench outlives the window
        # otherwise, and Origin's COM server is single-instance: a stray one
        # blocks the next run.
        from xbench_origin.service import shutdown_service

        shutdown_service(wait=False)
