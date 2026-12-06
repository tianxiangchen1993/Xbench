# XBench Agent Instructions

Run `QT_QPA_PLATFORM=offscreen /opt/anaconda3/bin/python3 scripts/ci_check.py` before finishing any change.

Irreducible judgment:
- Read `DESIGN.md` for XBench's open-registry plugin philosophy and scientific provenance principles.
- Never hardcode new techniques into `xbench_core` enums; register them via `xbench_core` open registries and `[project.entry-points."xbench.plugins"]`.
- Keep `xbench_core` and plugins runnable with `numpy` only (no required imports of `PySide6`, `matplotlib`, `scipy`, `h5py`, `yaml`, or `originpro`).
