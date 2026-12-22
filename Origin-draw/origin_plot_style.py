"""Shared settings for Origin exports and browser previews.

Page geometry uses 6432 x 4923 Origin units at 600 dpi.
"""

from __future__ import annotations

from typing import Final

PAGE_WIDTH: Final = 6432.0
PAGE_HEIGHT: Final = 4923.0
UNITS_PER_PT: Final = 600.0 / 72.0

LAYER_LEFT: Final = 0.1789
LAYER_TOP: Final = 0.1160
LAYER_WIDTH: Final = 0.6819
LAYER_HEIGHT: Final = 0.7179

AXIS_TITLE_FONT_SIZE: Final = 22.0
AXIS_TICK_FONT_SIZE: Final = 18.0
LEGEND_FONT_SIZE: Final = 22.0
AXIS_THICKNESS: Final = 1.5
MAIN_LINE_WIDTH: Final = 2.0
CALC_LINE_WIDTH: Final = 2.0
DIFF_LINE_WIDTH: Final = 1.5
OBS_SYMBOL_SIZE: Final = 3.5
FONT_FAMILY: Final = "Arial"

QMAX_COLORS: Final = ("#FC2354", "#FEC789", "#2D859B", "#6C85CC", "#F8A45F", "#DDCF6C")
SAMPLE_COLORS_A: Final = ("#F8A45F", "#DDCF6C", "#6C85CC", "#2D859B", "#FC2354", "#FEC789")
SAMPLE_COLORS_B: Final = ("#FC2354", "#6C85CC", "#2D859B", "#FEC789", "#F8A45F", "#DDCF6C")
PALETTE: Final = SAMPLE_COLORS_B

OBS_COLOR: Final = "#FC2354"
CALC_COLOR: Final = "#6C85CC"
DIFF_COLOR: Final = "#2D859B"

LEGEND_LINE_SAMPLE_WIDTH: Final = 470.0
LEGEND_CHAR_WIDTH: Final = 100.0
LEGEND_ROW_HEIGHT: Final = 221.0
LEGEND_MARGIN_RIGHT: Final = 85.0
LEGEND_MARGIN_TOP: Final = 55.0
LEGEND_MARGIN_LEFT: Final = 90.0
LEGEND_MARGIN_BOTTOM: Final = 60.0


def plot_area() -> tuple[float, float, float, float]:
    """Plot bounds in page units (left, top, right, bottom)."""
    left = LAYER_LEFT * PAGE_WIDTH
    top = LAYER_TOP * PAGE_HEIGHT
    right = (LAYER_LEFT + LAYER_WIDTH) * PAGE_WIDTH
    bottom = (LAYER_TOP + LAYER_HEIGHT) * PAGE_HEIGHT
    return left, top, right, bottom


def _text_units(text: str) -> float:
    return sum(2.0 if ord(char) > 0x2E80 else 1.0 for char in text)


def legend_size(labels: list[str]) -> tuple[float, float]:
    width = LEGEND_LINE_SAMPLE_WIDTH + LEGEND_CHAR_WIDTH * max((_text_units(label) for label in labels), default=0.0)
    return width, LEGEND_ROW_HEIGHT * len(labels)


def legend_position(labels: list[str], corner: str) -> tuple[float, float]:
    """Legend origin in page units. corner as 'top-right' or 'bottom-left'."""
    left, top, right, bottom = plot_area()
    width, height = legend_size(labels)
    if corner == "bottom-left":
        return left + LEGEND_MARGIN_LEFT, bottom - height - LEGEND_MARGIN_BOTTOM
    return right - LEGEND_MARGIN_RIGHT - width, top + LEGEND_MARGIN_TOP


def style_spec() -> dict[str, object]:
    """Browser style constants."""
    left, top, right, bottom = plot_area()
    return {
        "page": {"width": PAGE_WIDTH, "height": PAGE_HEIGHT},
        "plot_area": {"left": left, "top": top, "right": right, "bottom": bottom},
        "units_per_pt": UNITS_PER_PT,
        "font_family": FONT_FAMILY,
        "font_pt": {"title": AXIS_TITLE_FONT_SIZE, "tick": AXIS_TICK_FONT_SIZE, "legend": LEGEND_FONT_SIZE},
        "axis_thickness_pt": AXIS_THICKNESS,
        "line_width_pt": {"line": MAIN_LINE_WIDTH, "calc": CALC_LINE_WIDTH, "diff": DIFF_LINE_WIDTH},
        "symbol_size_pt": OBS_SYMBOL_SIZE,
        "legend": {
            "line_sample_width": LEGEND_LINE_SAMPLE_WIDTH,
            "char_width": LEGEND_CHAR_WIDTH,
            "row_height": LEGEND_ROW_HEIGHT,
            "margin_right": LEGEND_MARGIN_RIGHT,
            "margin_top": LEGEND_MARGIN_TOP,
            "margin_left": LEGEND_MARGIN_LEFT,
            "margin_bottom": LEGEND_MARGIN_BOTTOM,
        },
    }
