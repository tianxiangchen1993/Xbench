#!/usr/bin/env python3
"""Single executable CI verification gate for XBench."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTEST_BIN = str(Path(sys.executable).with_name("pytest"))
if not Path(PYTEST_BIN).exists():
    PYTEST_BIN = "pytest"


def main() -> int:
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env["PYTHONPATH"] = f"{ROOT / 'src'}:{ROOT / 'tests'}"

    cmd = [
        PYTEST_BIN,
        "--ignore=tests/test_app_gui.py",
        "-q",
    ]
    proc = subprocess.run(cmd, cwd=ROOT, env=env, check=False)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
