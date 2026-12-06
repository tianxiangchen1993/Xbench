"""The shared five-step shell: one `WorkflowShell` driven by a `WorkbenchProfile`.

See ``DESIGN.md`` / 三工作台统一交互规范 v1.0 for the contract this package
implements.  ``profile.py`` and ``state.py`` are deliberately Qt-free so the
gating rules and the profile schema stay testable without a display.
"""

from __future__ import annotations
