"""standard §10: ``WorkbenchProfile`` Use data only, import No dependency on import PySide6.

Run in a fresh subprocess, not in-process: once any other test in this suite
imports PySide6 (nearly all of them do), ``"PySide6" in sys.modules`` is true
for the rest of the pytest process regardless of what this test itself
imports — the check is meaningless unless it starts from a clean interpreter.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

_CHECK = """
import sys
sys.path.insert(0, {src!r})
import {module}
print("PySide6" in sys.modules)
"""


def _imported_qt(module: str) -> bool:
    result = subprocess.run(
        [sys.executable, "-c", _CHECK.format(src=str(SRC), module=module)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    return result.stdout.strip() == "True"


class TestProfilesAreQtFree:
    def test_workflow_profile_module_does_not_import_qt(self):
        assert _imported_qt("xbench_app.workflow.profile") is False

    def test_xas_profile_does_not_import_qt(self):
        assert _imported_qt("xbench_app.workflow.profiles.xas") is False
