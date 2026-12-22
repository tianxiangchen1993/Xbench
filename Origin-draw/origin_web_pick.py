"""Native file dialog helper, run in a short-lived subprocess by the web backend.

Usage: python origin_web_pick.py dir|save|file <initial_path> [filter]
Prints the selected absolute path to stdout (empty when cancelled).
"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    from PySide6.QtWidgets import QApplication, QFileDialog

    mode = sys.argv[1] if len(sys.argv) > 1 else "dir"
    initial = sys.argv[2] if len(sys.argv) > 2 else str(Path.cwd())
    app = QApplication([])
    if mode == "dir":
        start = initial if Path(initial).is_dir() else str(Path(initial).parent)
        selected = QFileDialog.getExistingDirectory(None, "Choose folder", start)
    else:
        selected, _ = QFileDialog.getSaveFileName(
            None, "Save Origin Project", initial, "Origin Project (*.opju)"
        )
    _ = app
    sys.stdout.buffer.write(str(Path(selected)).encode("utf-8") if selected else b"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
