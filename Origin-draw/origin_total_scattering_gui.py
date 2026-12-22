#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "originpro>=1.1.13",
#     "pillow>=11.0.0",
# ]
# ///

# ─── How to run ───
# 1. Install OriginPro 2021 or newer and uv.
# 2. Run: uv run --python 3.12 --script origin_total_scattering_gui.py
# 3. On Windows, double-click RunOrigin.cmd.
# ──────────────────

from __future__ import annotations

import struct
import sys
import tkinter as tk
import traceback
from tkinter import messagebox
from typing import Final

from origin_gui_app import OriginGui

__all__ = ["OriginGui", "main"]

REQUIRED_PYTHON: Final = (3, 12)
REQUIRED_POINTER_BITS: Final = 64


def _runtime_error(version: tuple[int, int], pointer_bits: int) -> str | None:
    if version != REQUIRED_PYTHON:
        return (
            "Requires CPython 3.12 (64 bit), "
            f"Currently Python {version[0]}.{version[1]}."
        )
    if pointer_bits != REQUIRED_POINTER_BITS:
        return f"Requires 64 bit CPython 3.12, Current interpreter {pointer_bits} bit."
    return None


def main() -> int:
    version = (sys.version_info.major, sys.version_info.minor)
    pointer_bits = struct.calcsize("P") * 8
    runtime = (
        f"version={sys.version.split()[0]}; bits={pointer_bits}; "
        f"sys.executable={sys.executable}"
    )
    print(f"Python Runtime: {runtime}", file=sys.stderr)
    if (runtime_error := _runtime_error(version, pointer_bits)) is not None:
        print(f"GUI Launch failed: {runtime_error}", file=sys.stderr)
        print("Restart using RunOrigin.cmd in this directory.", file=sys.stderr)
        return 1

    try:
        app = OriginGui()
        app.mainloop()
    except Exception as error:  # noqa: BLE001  # noqa: BROAD_EXCEPT_OK — GUI process boundary.
        details = traceback.format_exc()
        print(details, file=sys.stderr)
        try:
            messagebox.showerror("GUI Launch failed", f"{error}\n\n See the console for details.")
        except tk.TclError as dialog_error:
            print(f"Cannot open error dialog: {dialog_error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
