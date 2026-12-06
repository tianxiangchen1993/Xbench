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
            "当前 Python 是 32 位。originpro 需要 64 位 CPython，"
            "请改用 64 位解释器。"
        )
    if version < (3, 11):
        return (
            f"当前 Python 是 {version[0]}.{version[1]}，XBench 需要 3.11 或更高"
            f"（Origin 导出需要恰好 {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]}）。"
        )
    if strict and version != REQUIRED_PYTHON:
        return (
            f"当前 Python 是 {version[0]}.{version[1]}，"
            f"Origin 导出需要 {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]} 64 位。"
        )
    return None


def origin_runtime_note() -> str | None:
    """A note about the Origin path on this interpreter, if it is not ideal."""
    if sys.version_info[:2] != REQUIRED_PYTHON:
        return (
            f"注意：当前 Python {sys.version_info.major}.{sys.version_info.minor} "
            f"不是 {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]}，"
            "OriginPro 导出将不可用（预览与 PNG 导出不受影响）。"
        )
    return None


def main(argv: list[str] | None = None) -> int:
    problem = runtime_problem()
    if problem is not None:
        print(f"XBench 无法启动：{problem}", file=sys.stderr)
        print(f"当前解释器：{sys.executable}", file=sys.stderr)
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
    app.setOrganizationName("PolyU ABCT")

    window = LauncherWindow()
    # The launcher has a status bar, not an activity log; per-run detail belongs
    # in whichever workbench actually does the work.
    note = origin_runtime_note()
    if note:
        window.status.showMessage(note)
    print(f"[INFO] Python {sys.version.split()[0]}  {sys.executable}")
    if cjk_font:
        print(f"[INFO] 图中中文使用字体：{cjk_font}")
    else:
        print(
            "[WARN] 未找到中文字体，图中的中文会显示为方框。"
            "Windows 上请确认 Microsoft YaHei 或 SimHei 可用。",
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
