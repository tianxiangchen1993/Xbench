"""Make matplotlib render Unicode without breaking scientific symbols.

Sample ids and figure titles routinely contain Unicode, and matplotlib's
default stack has no CJK coverage, so those glyphs come out as boxes.

Matplotlib selects one font for a text run and does not reliably fall back per
missing glyph, so the installed CJK face must be first. Scientific superscripts
are protected separately by :mod:`xbench_plot.labels`, which converts them to
mathtext before rendering.
"""

from __future__ import annotations

import matplotlib

__all__ = ["CJK_CANDIDATES", "available_cjk_font", "configure_cjk_fonts"]

#: Ordered by how likely they are to be present, Windows first — that is the
#: platform the group actually runs on.
CJK_CANDIDATES: tuple[str, ...] = (
    "Microsoft YaHei",      # Windows, always present
    "SimHei",               # Windows, older installs
    "Noto Sans CJK SC",     # Linux
    "Source Han Sans SC",
    "WenQuanYi Zen Hei",
    "PingFang SC",          # macOS
    "Heiti SC",
)

_configured = False
_chosen: str | None = None


def available_cjk_font(candidates: tuple[str, ...] = CJK_CANDIDATES) -> str | None:
    """The first candidate installed on this machine, or ``None``."""
    from matplotlib import font_manager

    installed = {font.name for font in font_manager.fontManager.ttflist}
    for name in candidates:
        if name in installed:
            return name
    return None


def configure_cjk_fonts(force: bool = False) -> str | None:
    """Append an installed CJK font to the sans-serif stack as a fallback.

    Appended, not prepended: see the module docstring.  Runs at most once
    unless ``force``.  Returns the font chosen, or ``None`` when the machine
    has none — in which case Unicode still renders as boxes, and saying so is
    more useful than continuing silently.
    """
    global _configured, _chosen
    if _configured and not force:
        return _chosen

    _chosen = available_cjk_font()
    if _chosen is not None:
        stack = [f for f in matplotlib.rcParams["font.sans-serif"] if f != _chosen]
        matplotlib.rcParams["font.sans-serif"] = [*stack, _chosen]
        _configured = True
    return _chosen
