"""Prove an XBench environment can actually run the two legacy GUIs.

Not ``find_spec``.  Both failures this checks for were invisible to a spec
lookup: a wheel install killed half-way leaves the package *directory* on disk
with no ``__init__.py``, so the import succeeds and the first attribute access
is where it breaks; and two Qt bindings in one environment import fine
individually and only disagree once a widget is parented.  So each check here
uses the package the way the tool does.

Run it against one interpreter::

    <env>\\Scripts\\python.exe _verify_env.py

Exit code 0 means both workbenches can start.
"""

from __future__ import annotations

import importlib
import sys

_failures: list[str] = []


def check(label, probe):
    try:
        probe()
    except Exception as exc:  # noqa: BLE001 - every failure is a report
        _failures.append(label)
        print(f"  [FAIL] {label}: {type(exc).__name__}: {exc}")
    else:
        print(f"  [ ok ] {label}")


def customtkinter_is_whole():
    """The XAS crash: ``module 'customtkinter' has no attribute ...``."""
    ctk = importlib.import_module("customtkinter")
    if getattr(ctk, "__file__", None) is None:
        raise AssertionError(
            "customtkinter is an empty namespace package - the wheel install "
            "did not finish (uv hardlink vs cloud storage, os error 396)"
        )
    ctk.set_appearance_mode("light")


def only_one_qt_binding():
    """The TOPAS crash: a PyQt6 canvas parented to a PySide6 window."""
    try:
        importlib.import_module("PyQt6")
    except ImportError:
        pass
    else:
        raise AssertionError(
            "PyQt6 is installed alongside PySide6; matplotlib will pick PyQt6 "
            "and setParent() will reject the PySide6 MainWindow"
        )
    importlib.import_module("PySide6")


def matplotlib_uses_pyside6():
    import matplotlib

    matplotlib.use("QtAgg")
    from matplotlib.backends import qt_compat

    importlib.import_module("matplotlib.backends.backend_qtagg")
    api = getattr(qt_compat, "QT_API", "?")
    if not str(api).lower().startswith("pyside6"):
        raise AssertionError(f"matplotlib bound to {api}, not PySide6")


def imports(*names):
    def probe():
        for name in names:
            importlib.import_module(name)

    return probe


print(f"  interpreter: {sys.executable}")
print(f"  python     : {sys.version.split()[0]}")

check("customtkinter is fully installed", customtkinter_is_whole)
check("exactly one Qt binding", only_one_qt_binding)
check("matplotlib canvas is PySide6", matplotlib_uses_pyside6)
check("XAS reporting stack", imports("pandas", "yaml", "docx", "pptx", "openpyxl"))
check("TOPAS stack", imports("numpy", "pandas", "matplotlib", "openpyxl", "reportlab"))
check("Origin drawing stack", imports("PIL"))

if _failures:
    print()
    print(f"  {len(_failures)} check(s) failed.")
    sys.exit(1)

print()
print("  All checks passed - both workbenches can start.")
