"""Unicode superscripts → mathtext, so units render in any font.

``Å⁻¹`` relies on U+207B SUPERSCRIPT MINUS, which Microsoft YaHei — the CJK
font this app selects on Windows — does not contain.  Rather than depend on
whichever face happens to cover it, axis labels are converted to matplotlib's
mathtext (``Å$^{-1}$``), which is drawn from the maths font and is the typeset
form a journal expects anyway.

The plain-text form stays in :mod:`xbench_core.kinds`, because the GUI, the
CLI and the log need text a terminal can print.
"""

from __future__ import annotations

import re

__all__ = ["SUPERSCRIPTS", "to_mathtext"]

#: Unicode superscript characters and what they mean.
SUPERSCRIPTS: dict[str, str] = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(", "⁾": ")",
    "ⁿ": "n",
}

_RUN = re.compile("[" + "".join(SUPERSCRIPTS) + "]+")


def to_mathtext(label: str) -> str:
    """Rewrite runs of Unicode superscripts as mathtext exponents.

    ``"G(r) (Å⁻²)"`` → ``"G(r) (Å$^{-2}$)"``.  Text with no superscripts is
    returned unchanged, so this is safe to apply to every label.
    """
    def replace(match: re.Match[str]) -> str:
        body = "".join(SUPERSCRIPTS[ch] for ch in match.group())
        return f"$^{{{body}}}$"

    return _RUN.sub(replace, label)
