"""Values with uncertainty — the four-tuple that survives to the figure.

Rationale (see UNIFIED_SUITE_PLAN.md §3.1): TOPAS writes esd's, Artemis writes
error bars, PDFgui writes uncertainties, and all three existing tools throw
them away right after parsing.  Every refined number in XBench is a
:class:`Value`, so an error bar is always available downstream.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

__all__ = ["Value", "parse_topas_value", "parse_bracket_value", "parse_value"]


@dataclass(frozen=True, slots=True)
class Value:
    """A scalar with an optional standard uncertainty.

    Attributes:
        value: The number itself.
        esd: Estimated standard deviation (1σ). ``None`` when the source gave
            none — which is different from ``0.0`` (a fixed parameter).
        unit: Unit label as it should appear on an axis, e.g. ``"Å"``.
        fixed: True when the refinement held this parameter fixed.
    """

    value: float
    esd: float | None = None
    unit: str = ""
    fixed: bool = False

    def __post_init__(self) -> None:
        if self.esd is not None and self.esd < 0:
            raise ValueError(f"esd must be non-negative, got {self.esd}")

    @property
    def has_esd(self) -> bool:
        return self.esd is not None and self.esd > 0

    @property
    def relative_esd(self) -> float | None:
        """esd / |value|, or None when either is unavailable/zero."""
        if not self.has_esd or self.value == 0:
            return None
        return self.esd / abs(self.value)  # type: ignore[operator]

    def format(self, *, with_unit: bool = False) -> str:
        """Crystallographic notation: ``4.941081(544)`` → ``4.94108(54)``.

        The esd is rendered as its two significant digits in parentheses, and
        the value is rounded to the same decimal place — the convention every
        Rietveld and EXAFS table uses.  Without an esd the value is printed
        as-is.

        An esd larger than the last integer place is written out in full rather
        than truncated: a cell volume refined to ``1520 ± 150 Å³`` prints as
        ``1520(150)``, because the bracket in this notation always means "in
        the last place shown", and there is no decimal place to point at.  The
        earlier version of this method drove the format precision negative
        there and raised ``ValueError``, which took out any table containing a
        poorly-determined parameter.
        """
        if not self.has_esd or not math.isfinite(self.value):
            text = _trim(self.value)
        else:
            esd = float(self.esd)  # type: ignore[arg-type]
            # Place of the second significant digit of the esd.
            exponent = math.floor(math.log10(esd))
            decimals = 1 - exponent
            scaled = round(esd * 10**decimals)
            if scaled >= 100:  # rounding pushed it to three digits
                decimals -= 1
                scaled = round(esd * 10**decimals)
            if decimals >= 0:
                text = f"{self.value:.{decimals}f}({scaled})"
            else:
                # The esd reaches into the integer places: round the value to
                # the same place and print the esd at full magnitude.
                step = 10 ** (-decimals)
                text = f"{round(self.value / step) * step:.0f}({scaled * step})"
        if with_unit and self.unit:
            return f"{text} {self.unit}"
        return text

    def __str__(self) -> str:  # pragma: no cover - thin wrapper
        return self.format(with_unit=True)


def _trim(value: float) -> str:
    text = f"{value:.10g}"
    return text


# TOPAS .out writes  4.941081`_0.000544  (backtick, underscore).
_TOPAS_RE = re.compile(
    r"^\s*(?P<value>[-+]?[\d.]+(?:[eE][-+]?\d+)?)\s*`_\s*"
    r"(?P<esd>[\d.]+(?:[eE][-+]?\d+)?)\s*$"
)
# Crystallographic bracket notation: 4.94108(54)
_BRACKET_RE = re.compile(
    r"^\s*(?P<value>[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*\(\s*(?P<esd>\d+)\s*\)\s*$"
)
_PLAIN_RE = re.compile(r"^\s*(?P<value>[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*$")


def parse_topas_value(text: str, *, unit: str = "") -> Value:
    """Parse TOPAS ``value`_esd`` notation, or a plain number.

    A plain number in a TOPAS ``.out`` carries no esd because the parameter
    was not refined, so it is returned with ``fixed=True``.
    """
    match = _TOPAS_RE.match(text)
    if match:
        return Value(float(match["value"]), float(match["esd"]), unit)
    plain = _PLAIN_RE.match(text)
    if plain:
        return Value(float(plain["value"]), None, unit, fixed=True)
    raise ValueError(f"not a TOPAS value: {text!r}")


def parse_bracket_value(text: str, *, unit: str = "") -> Value:
    """Parse crystallographic ``4.94108(54)`` notation.

    The digits in parentheses apply to the last decimal places of the value.
    """
    match = _BRACKET_RE.match(text)
    if not match:
        plain = _PLAIN_RE.match(text)
        if plain:
            return Value(float(plain["value"]), None, unit, fixed=True)
        raise ValueError(f"not a bracket value: {text!r}")
    value_text = match["value"]
    esd_digits = match["esd"]
    # The bracketed digits belong to the last places of the **mantissa**, so an
    # exponent has to be applied on top rather than counted as decimal places.
    # Reading "1.23e-4(5)" the old way gave 5e-5 — a tenfold inflated error bar
    # on exactly the small refined parameters (occupancies, Uiso, PDF scale)
    # where the bar decides whether a result is significant.
    parts = re.match(
        r"^(?P<mantissa>[-+]?\d*\.?\d+)(?:[eE](?P<exponent>[-+]?\d+))?$", value_text
    )
    mantissa = parts["mantissa"] if parts else value_text
    exponent = int(parts["exponent"]) if parts and parts["exponent"] else 0
    decimals = len(mantissa.split(".")[1]) if "." in mantissa else 0
    esd = int(esd_digits) * 10.0 ** (exponent - decimals)
    return Value(float(value_text), esd, unit)


def parse_value(text: str, *, unit: str = "") -> Value:
    """Parse either supported notation, or a plain number."""
    for parser in (parse_topas_value, parse_bracket_value):
        try:
            return parser(text, unit=unit)
        except ValueError:
            continue
    raise ValueError(f"unrecognised value notation: {text!r}")
