"""Executable enforcement of XBench architecture, lab-PC dependency, and UI contracts.

Replaces unstructured prose rules in DESIGN.md and project memory files with
deterministic AST, subprocess import-isolation, and runtime checks.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from dataclasses import fields
from pathlib import Path
from typing import Final

import pytest

PROJECT_ROOT: Final = Path(__file__).resolve().parents[1]
SRC_ROOT: Final = PROJECT_ROOT / "src"

LAYER_ORDER: Final[tuple[str, ...]] = (
    "xbench_core",
    "xbench_origin",
    "xbench_plot",
    "xbench_app",
)
PLUGIN_PACKAGES: Final[tuple[str, ...]] = (
    "xbench_echem",
    "xbench_epr",
)

FORBIDDEN_GUI_TOOLKITS: Final[frozenset[str]] = frozenset(
    {"PySide6", "PyQt6", "PyQt5", "tkinter", "customtkinter"}
)
FORBIDDEN_COM_PACKAGES: Final[frozenset[str]] = frozenset(
    {"originpro", "win32com", "pythoncom"}
)
FORBIDDEN_WEB_PACKAGES: Final[frozenset[str]] = frozenset(
    {"PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore", "QtWebEngineWidgets"}
)

REQUIRED_TOKEN_FIELDS: Final[tuple[str, ...]] = (
    "surface_window",
    "surface_panel",
    "surface_sunken",
    "surface_selection",
    "text_primary",
    "text_secondary",
    "text_inverse",
    "border_subtle",
    "border_strong",
    "action_primary",
    "action_hover",
    "action_pressed",
    "state_focus",
    "state_success",
    "state_warning",
    "state_error",
    "state_neutral",
)
HEX_COLOR_RE: Final = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _iter_package_imports(package_name: str) -> list[tuple[Path, int, str]]:
    pkg_dir = SRC_ROOT / package_name
    imports: list[tuple[Path, int, str]] = []
    for py_file in sorted(pkg_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append((py_file, node.lineno, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imports.append((py_file, node.lineno, node.module))
    return imports


def test_import_layers_and_toolkit_isolation() -> None:
    """Enforce [tool.importlinter] layer and toolkit rules via Python AST."""
    violations: list[str] = []
    for idx, pkg in enumerate(LAYER_ORDER):
        forbidden_higher = set(LAYER_ORDER[idx + 1 :])
        for py_file, lineno, mod in _iter_package_imports(pkg):
            top = mod.split(".", 1)[0]
            rel = py_file.relative_to(PROJECT_ROOT)
            if top in forbidden_higher:
                violations.append(f"{rel}:{lineno}: {pkg} imports higher layer {mod}")
            if pkg != "xbench_app" and top in FORBIDDEN_GUI_TOOLKITS:
                violations.append(f"{rel}:{lineno}: {pkg} imports GUI toolkit {mod}")
            if pkg == "xbench_core" and top in FORBIDDEN_COM_PACKAGES:
                violations.append(f"{rel}:{lineno}: xbench_core imports COM/Origin {mod}")
    for plugin_pkg in PLUGIN_PACKAGES:
        if not (SRC_ROOT / plugin_pkg).is_dir():
            continue
        for py_file, lineno, mod in _iter_package_imports(plugin_pkg):
            top = mod.split(".", 1)[0]
            rel = py_file.relative_to(PROJECT_ROOT)
            if top in {"xbench_origin", "xbench_plot", "xbench_app"}:
                violations.append(f"{rel}:{lineno}: plugin {plugin_pkg} imports higher layer {mod}")
            if top in FORBIDDEN_GUI_TOOLKITS or top in FORBIDDEN_COM_PACKAGES:
                violations.append(f"{rel}:{lineno}: plugin {plugin_pkg} imports GUI/COM {mod}")
    assert not violations, "\n".join(violations)


def test_lab_pc_optional_dependencies_stay_lazy() -> None:
    """Block all optional/Windows packages and prove xbench_core imports cleanly."""
    blocked = (
        "PySide6",
        "matplotlib",
        "originpro",
        "win32com",
        "pythoncom",
        "h5py",
        "yaml",
        "fastapi",
        "uvicorn",
        "docx",
        "pptx",
        "openpyxl",
        "scipy",
        "pandas",
        "customtkinter",
    )
    probe = (
        "import importlib, sys\n"
        f"BLOCKED = set({blocked!r})\n"
        "class Blocker:\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname.split('.')[0] in BLOCKED:\n"
        "            raise ImportError(f'blocked optional dep: {fullname}')\n"
        "        return None\n"
        "sys.meta_path.insert(0, Blocker())\n"
        "for mod in [\n"
        "    'xbench_core',\n"
        "    'xbench_core.builtin_kinds',\n"
        "    'xbench_core.discovery',\n"
        "    'xbench_core.kinds',\n"
        "    'xbench_core.models',\n"
        "    'xbench_core.nexus',\n"
        "    'xbench_core.pdf_discovery',\n"
        "    'xbench_core.plugins',\n"
        "    'xbench_core.recipes',\n"
        "    'xbench_core.readers',\n"
        "    'xbench_core.signals',\n"
        "    'xbench_core.steps',\n"
        "    'xbench_core.units',\n"
        "    'xbench_echem',\n"
        "    'xbench_epr',\n"
        "]:\n"
        "    m = importlib.import_module(mod)\n"
        "    if hasattr(m, 'register'): m.register()\n"
        "print('OPTIONAL_ISOLATION_OK')\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "OPTIONAL_ISOLATION_OK" in proc.stdout


def test_forbidden_ui_web_apis_and_cdn_assets() -> None:
    """Disallow QWebEngine, gradients, CDN URLs, and QTableWidget in central inventory."""
    app_dir = SRC_ROOT / "xbench_app"
    violations: list[str] = []

    for py_file in sorted(app_dir.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(py_file))
        rel = py_file.relative_to(PROJECT_ROOT)

        # Check imports for WebEngine and QTableWidget in central/PDF surfaces
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "WebEngine" in alias.name or alias.name in FORBIDDEN_WEB_PACKAGES:
                        violations.append(f"{rel}:{node.lineno}: forbidden web engine {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if "WebEngine" in node.module:
                    violations.append(f"{rel}:{node.lineno}: forbidden web engine {node.module}")
                for alias in node.names:
                    if "WebEngine" in alias.name:
                        violations.append(f"{rel}:{node.lineno}: forbidden {alias.name}")
                    if alias.name == "QTableWidget" and (
                        py_file.name.startswith("pdf_") or py_file.parent.name == "panes"
                    ):
                        violations.append(
                            f"{rel}:{node.lineno}: QTableWidget forbidden in central/PDF inventory"
                        )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value
                lower = val.lower()
                if "qlineargradient" in lower or "qradialgradient" in lower or "qconicalgradient" in lower:
                    violations.append(f"{rel}:{node.lineno}: gradient CSS forbidden in Qt theme")
                if "http://" in lower or "https://" in lower:
                    violations.append(f"{rel}:{node.lineno}: network/CDN URL forbidden in UI code")

    assert not violations, "\n".join(violations)


def test_theme_tokens_and_spacing_contract() -> None:
    """Enforce semantic theme token schema, focus indicator, and 4 px spacing."""
    from xbench_app import theme as theme_mod
    from xbench_app.theme import LIGHT, SPACING, Tokens, stylesheet

    token_names = tuple(f.name for f in fields(Tokens))
    assert token_names == REQUIRED_TOKEN_FIELDS

    themes = [("LIGHT", LIGHT)]
    if hasattr(theme_mod, "DARK"):
        dark = getattr(theme_mod, "DARK")
        themes.append(("DARK", dark))
        assert LIGHT.surface_window != dark.surface_window
        assert LIGHT.text_primary != dark.text_primary

    for theme_name, theme in themes:
        for name in REQUIRED_TOKEN_FIELDS:
            color = getattr(theme, name)
            assert HEX_COLOR_RE.match(color), f"{theme_name}.{name} invalid hex: {color!r}"
        css = stylesheet(theme)
        assert "gradient" not in css.lower()
        assert theme.state_focus in css

    assert tuple(SPACING.values()) == (4, 8, 12, 16, 24, 32)
    assert all(val % 4 == 0 for val in SPACING.values())


def test_pdf_discovery_suffix_boundary(tmp_path: Path) -> None:
    """PDF discovery must accept only the 6 PDF suffixes and reject XRD .xy/.xye."""
    from xbench_core.kinds import DataKind
    from xbench_core.pdf_discovery import PdfDiscoveryRejectReason, discover_pdf_inputs

    accepted_names = [
        "s1.iq",
        "s1.sq",
        "s1.fq",
        "s1.gr",
        "s1.lorch.gr",
        "s1.fgr",
    ]
    rejected_names = ["s1.xy", "s1.xye", "readme.txt", "s1.nor"]
    for name in accepted_names + rejected_names:
        (tmp_path / name).write_text("0.1 1.0\n", encoding="utf-8")

    result = discover_pdf_inputs([tmp_path], excludes=frozenset())
    got_kinds = {item.kind for item in result.accepted}
    assert got_kinds == {
        DataKind.IQ,
        DataKind.SQ,
        DataKind.FQ,
        DataKind.GR,
        DataKind.GR_LORCH,
        DataKind.FGR,
    }
    rejected_by_name = {item.path.name: item.reason for item in result.rejected}
    for name in rejected_names:
        assert rejected_by_name.get(name) == PdfDiscoveryRejectReason.UNSUPPORTED


def test_register_sniffer_is_idempotent() -> None:
    """register_sniffer must deduplicate identical (suffixes, kind, sniff) registrations."""
    from xbench_core import kinds

    def _dummy_sniff(_path: Path, _head: str) -> float:
        return 0.0

    k = kinds.register_kind(
        name="AUDIT_IDEM_TEST",
        value="audit.idem_test",
        technique="XRD",
        x_axis="two_theta",
        y_label="Intensity",
        min_columns=2,
        suffixes=(".audit_idem",),
    )
    try:
        before = len(kinds._SNIFFERS)
        kinds.register_sniffer(k, (".txt",), _dummy_sniff)
        kinds.register_sniffer(k, (".txt",), _dummy_sniff)
        assert len(kinds._SNIFFERS) == before + 1
    finally:
        kinds.unregister_kind(k)


def test_sniff_kind_rejects_binary_nul_files(tmp_path: Path) -> None:
    """sniff_kind must short-circuit binary NUL-byte files before calling plugin sniffers."""
    from xbench_core import kinds

    called = False

    def _greedy_sniff(_path: Path, _head: str) -> float:
        nonlocal called
        called = True
        return 1.0

    k = kinds.register_kind(
        name="AUDIT_NUL_TEST",
        value="audit.nul_test",
        technique="XRD",
        x_axis="two_theta",
        y_label="Intensity",
        min_columns=2,
        suffixes=(".audit_nul",),
    )
    try:
        kinds.register_sniffer(k, (".txt",), _greedy_sniff)
        bin_file = tmp_path / "binary.txt"
        bin_file.write_bytes(b"Binding Energy\x00\x01\x02\xff")
        assert kinds.sniff_kind(bin_file) is None
        assert not called
    finally:
        kinds.unregister_kind(k)


def test_non_core_packages_do_not_access_private_xbench_core_symbols() -> None:
    """Non-core packages/plugins must use xbench_core public APIs, not _private symbols."""
    violations: list[str] = []
    for pkg_dir in sorted(SRC_ROOT.iterdir()):
        if not pkg_dir.is_dir() or pkg_dir.name == "xbench_core":
            continue
        for py_file in sorted(pkg_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            rel = py_file.relative_to(SRC_ROOT.parent)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("xbench_core"):
                    for alias in node.names:
                        if alias.name.startswith("_") and not (
                            alias.name.startswith("__") and alias.name.endswith("__")
                        ):
                            violations.append(
                                f"{rel}:{node.lineno}: private import {node.module}.{alias.name}"
                            )
    assert not violations, "\n".join(violations)

