"""The single source of truth for how a curve looks.

Four separate Origin implementations each carried their own palette, line
widths, legend size and reference-line rules, which is why the XRD figure and
the XAS figure in one paper currently do not match.  One profile now drives
**both** the matplotlib preview and the Origin export, so "the preview looks
like the final figure" stops being a coincidence.

Sources merged here:

* ``origin_total_scattering.PALETTE`` — the muted 8-colour overlay palette and
  its 1.35 / 1.50 / 1.00 line widths
* TOPAS ``DESIGN.md`` plot palette — Observed ``#1F5A94`` open circles,
  Calculated ``#D55E00`` solid, Difference ``#168B52`` thin with offset
* ``xafs_software.origin_project`` — axis ranges and legend conventions
* Reference-line rules: ``y = 1`` for S(Q), ``y = 0`` for F(Q) / G(r) / fits
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from xbench_core.kinds import DataKind, spec_for
from xbench_core.units import AXIS_LABELS

__all__ = [
    "Role",
    "LineStyle",
    "StyleProfile",
    "PUBLICATION",
    "PRESENTATION",
    "PROFILES",
    "profile_named",
]


class Role(StrEnum):
    """What a curve *is*, which is what decides how it looks."""

    SERIES = "series"           # one sample in an overlay; colour by index
    OBSERVED = "observed"       # measured data in a fit figure
    CALCULATED = "calculated"   # model
    DIFFERENCE = "difference"   # residual, drawn with a vertical offset
    REFERENCE = "reference"     # the y = 0 or y = 1 guide line
    TICKS = "ticks"             # per-phase reflection markers


@dataclass(frozen=True, slots=True)
class LineStyle:
    """One resolved appearance, consumable by matplotlib and by Origin alike."""

    color: str
    width: float
    dashed: bool = False
    symbol: str = ""            # "" (line only) | "open_circle"
    symbol_size: float = 0.0

    @property
    def is_symbol_only(self) -> bool:
        return bool(self.symbol) and self.width <= 0

    def matplotlib_kwargs(self) -> dict[str, Any]:
        """Keyword arguments for ``matplotlib.axes.Axes.plot``."""
        kwargs: dict[str, Any] = {"color": self.color}
        if self.symbol == "open_circle":
            kwargs.update(
                marker="o",
                markersize=self.symbol_size,
                markerfacecolor="none",
                markeredgecolor=self.color,
                markeredgewidth=0.8,
                linestyle="none" if self.is_symbol_only else "-",
            )
            if not self.is_symbol_only:
                kwargs["linewidth"] = self.width
        else:
            kwargs["linewidth"] = self.width
            kwargs["linestyle"] = "--" if self.dashed else "-"
        return kwargs


@dataclass(frozen=True, slots=True)
class StyleProfile:
    """Everything about appearance, in one object.

    A profile is immutable; :meth:`with_overrides` returns a modified copy so a
    project can adjust one value without forking the whole table.
    """

    name: str
    palette: tuple[str, ...]
    observed_color: str
    calculated_color: str
    difference_color: str
    reference_color: str
    series_width: float
    calculated_width: float
    difference_width: float
    reference_width: float
    observed_symbol_size: float
    observed_as_symbols: bool
    #: Read by the Origin export, not by matplotlib — the preview uses the
    #: CJK-aware font stack from :mod:`xbench_plot.fonts` instead, so that a
    #: Unicode label and an Å⁻¹ can appear on the same axis.
    font_family: str
    axis_title_pt: float
    axis_tick_pt: float
    legend_pt: float
    #: Origin exports at a fixed pixel width; matplotlib works from
    #: :attr:`dpi` and the figure size, so only the Origin path reads this.
    png_width_px: int
    dpi: int
    difference_offset_fraction: float
    extra: dict[str, Any] = field(default_factory=dict)

    # ---- resolution -----------------------------------------------------

    def color_for_index(self, index: int) -> str:
        """Palette colour for the *n*-th sample, cycling.

        The same sample keeps the same colour across I(Q), S(Q), F(Q) and G(r)
        as long as the caller passes a stable index.
        """
        if not self.palette:
            raise ValueError(f"style profile {self.name!r} has an empty palette")
        return self.palette[index % len(self.palette)]

    def line_for(self, role: Role, index: int = 0) -> LineStyle:
        """The appearance of one curve."""
        if role is Role.SERIES:
            return LineStyle(self.color_for_index(index), self.series_width)
        if role is Role.OBSERVED:
            return LineStyle(
                self.observed_color,
                0.0 if self.observed_as_symbols else self.series_width,
                symbol="open_circle",
                symbol_size=self.observed_symbol_size,
            )
        if role is Role.CALCULATED:
            return LineStyle(self.calculated_color, self.calculated_width)
        if role is Role.DIFFERENCE:
            return LineStyle(self.difference_color, self.difference_width)
        if role is Role.REFERENCE:
            return LineStyle(self.reference_color, self.reference_width, dashed=True)
        # Unreachable from the preview today: plottable_kinds() skips
        # HKL_TICKS, because tick rows belong under a pattern rather than
        # on their own axes.  Kept for the multi-phase overlay (plan P6).
        if role is Role.TICKS:
            return LineStyle(self.color_for_index(index), self.series_width)
        raise ValueError(f"unknown role: {role}")

    def axis_labels(self, kind: DataKind) -> tuple[str, str]:
        """``(x_label, y_label)`` for a data kind, units included.

        Both come from the core registry, so an axis title can never disagree
        between the preview and the Origin page.
        """
        spec = spec_for(kind)
        symbol, unit = AXIS_LABELS[spec.x_axis]
        x_label = f"{symbol} ({unit})" if unit else symbol
        return x_label, spec.y_label

    def reference_line(self, kind: DataKind) -> float | None:
        """The horizontal guide for a kind, or ``None`` when it has none."""
        return spec_for(kind).reference_line

    def difference_offset(self, observed_min: float, difference_max: float) -> float:
        """Vertical shift that puts the residual clear of the data.

        Placing it by a fraction of the data span rather than a fixed number
        keeps the gap visually constant across techniques whose y-scales differ
        by orders of magnitude.
        """
        span = abs(observed_min) + abs(difference_max)
        gap = self.difference_offset_fraction * max(span, 1e-12)
        return observed_min - difference_max - gap

    def with_overrides(self, **changes: Any) -> StyleProfile:
        """A copy with some fields replaced.  Unknown field names raise."""
        unknown = set(changes) - {f for f in StyleProfile.__slots__}
        if unknown:
            raise ValueError(f"unknown style fields: {', '.join(sorted(unknown))}")
        return replace(self, **changes)


#: Muted overlay palette carried over from ``origin_total_scattering.PALETTE``.
#: Colour-blind-safe enough for eight overlaid samples and print-legible.
_OVERLAY_PALETTE: tuple[str, ...] = (
    "#4C78A8",
    "#E45756",
    "#54A24B",
    "#B279A2",
    "#F2CF5B",
    "#72B7B2",
    "#9D755D",
    "#79706E",
)

#: The default.  Line weights and font sizes chosen for a one-column figure.
PUBLICATION = StyleProfile(
    name="publication",
    palette=_OVERLAY_PALETTE,
    observed_color="#1F5A94",       # TOPAS DESIGN.md --plot-observed
    calculated_color="#D55E00",     # --plot-calculated
    difference_color="#168B52",     # --plot-difference
    reference_color="#8A8A8A",
    series_width=1.35,
    calculated_width=1.50,
    difference_width=1.00,
    reference_width=0.85,
    observed_symbol_size=5.0,
    observed_as_symbols=True,
    font_family="Arial",
    axis_title_pt=10.0,
    axis_tick_pt=9.0,
    legend_pt=9.0,
    png_width_px=1600,
    dpi=600,
    difference_offset_fraction=0.08,
)

#: Heavier lines and larger type for slides and posters.
PRESENTATION = PUBLICATION.with_overrides(
    name="presentation",
    series_width=2.0,
    calculated_width=2.2,
    difference_width=1.5,
    observed_symbol_size=6.5,
    axis_title_pt=14.0,
    axis_tick_pt=12.0,
    legend_pt=12.0,
    png_width_px=2000,
    dpi=300,
)

PROFILES: dict[str, StyleProfile] = {
    PUBLICATION.name: PUBLICATION,
    PRESENTATION.name: PRESENTATION,
}


def profile_named(name: str) -> StyleProfile:
    """Look up a registered profile.  Raises with the valid names listed."""
    try:
        return PROFILES[name]
    except KeyError:
        raise KeyError(
            f"Unknown style profile {name!r}. Available: {', '.join(sorted(PROFILES))}"
        ) from None
