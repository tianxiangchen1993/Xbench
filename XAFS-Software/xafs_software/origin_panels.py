"""Layout and full-page PNG output for editable Origin panel graphs."""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
from PIL import Image

Box = tuple[float, float, float, float]


@dataclass
class PanelGraph:
    name: str
    graph: Any
    layers: list[Any]
    width: float
    height: float


def canvas(boxes: list[Box], *, wavelet: bool = False, caption: bool = False) -> tuple[float, float, list[Box]]:
    """Crop unused slide space. Each PPTX OLE box includes its axis decorations."""
    pad = 0.12
    xmin = min(x for x, _, _, _ in boxes)
    ymin = min(y for _, y, _, _ in boxes)
    width = max(x + w for x, _, w, _ in boxes) - xmin + 2 * pad
    header = 0.23 if caption else 0.0
    height = max(y + h for _, y, _, h in boxes) - ymin + 2 * pad + header
    frames = []
    for x, y, w, h in boxes:
        if wavelet:
            left, right, top, bottom = (0.46, 0.12, 0.10, 0.53) if w < 3 else (0.52, 0.14, 0.13, 0.60)
        else:
            # k²-weighted fits often have signed fractional ticks (e.g. −0.25).
            left, right, top, bottom = (0.84, 0.12, 0.10, 0.6) if caption else (0.65, 0.14, 0.10, 0.57)
        frames.append((x - xmin + pad + left, y - ymin + pad + header + top,
                       w - left - right, h - top - bottom))
    return round(width, 4), round(height, 4), frames


def make_graph(op: Any, name: str, boxes: list[Box], *, wavelet: bool = False, caption: bool = False) -> PanelGraph:
    width, height, frames = canvas(boxes, wavelet=wavelet, caption=caption)
    graph = op.new_graph(lname=name)
    if graph is None:
        raise RuntimeError(f"Could not create merged graph {name}")
    graph.set_int("autosize", 0)
    # page dimensions are printer dots. Disable the template's aspect lock
    # BEFORE setting either dimension, otherwise the last assignment wins.
    graph.lt_exec(
        "page.kar=0; page.updatetoprinter=0; page.basecolor=color(white); "
        f"page.width={width:g}*page.resx; page.height={height:g}*page.resy;"
    )
    layers = [graph[0]] + [graph.add_layer(0) for _ in frames[1:]]
    if any(layer is None for layer in layers):
        raise RuntimeError(f"Missing Origin layer in {name}")
    for layer, (left, top, w, h) in zip(layers, frames):
        layer.lt_exec(
            "layer.unit=2; "
            f"layer.width={w:.4f}; layer.height={h:.4f}; layer.left={left:.4f}; layer.top={top:.4f}; "
            "layer.fixed=1; layer.factor=1; layer.clip=1;"
        )
    return PanelGraph(name, graph, layers, width, height)


def axes(layer: Any, size: int) -> None:
    layer.lt_exec(
        f"layer.x.label.pt={size}; layer.y.label.pt={size}; "
        f"xb.fsize={size + 1}; yl.fsize={size + 1}; "
        "layer.x.thickness=1; layer.y.thickness=1;"
    )


def nice_step(span: float, intervals: int = 5) -> float:
    raw = span / intervals
    power = 10 ** math.floor(math.log10(raw))
    return min((power * n for n in (1, 2, 2.5, 4, 5, 10)), key=lambda n: abs(n - raw))


def legend_limits(
    curves: list[tuple[np.ndarray, np.ndarray]], xlim: tuple[float, float],
    width: float, height: float, floor_zero: bool,
) -> tuple[float, float, bool] | None:
    """Fit the *visible* data and keep the legend clear of lines and markers.

    width and height are fractions of the plot area measured by Origin.
    Prefer the reference's upper left unless the other corner fits better.
    Include line segments crossing the edges of the legend, even on sparse data.
    """
    x0, x1 = xlim
    left, right = -math.inf, -math.inf
    low, high = math.inf, -math.inf
    gutter = min(1.0, width + 0.05)
    for x, y in curves:
        finite = np.isfinite(x) & np.isfinite(y)
        x, y = x[finite], y[finite]
        if not len(x):
            continue
        x = (x - x0) / (x1 - x0)
        # Include interpolated endpoints for lines entering a visible band.
        for edge in (0.0, 1.0, gutter, 1.0 - gutter):
            crossing = (x[:-1] - edge) * (x[1:] - edge) < 0
            if crossing.any():
                a, b = x[:-1][crossing], x[1:][crossing]
                u, v = y[:-1][crossing], y[1:][crossing]
                values = u + (v - u) * (edge - a) / (b - a)
                if edge <= gutter:
                    left = max(left, values.max())
                if edge >= 1.0 - gutter:
                    right = max(right, values.max())
                low, high = min(low, values.min()), max(high, values.max())
        mask = (x >= 0) & (x <= 1)
        if mask.any():
            low, high = min(low, y[mask].min()), max(high, y[mask].max())
            left = max(left, y[mask & (x <= gutter)].max(initial=-math.inf))
            right = max(right, y[mask & (x >= 1 - gutter)].max(initial=-math.inf))
    if not math.isfinite(low):
        return None
    span = high - low or max(abs(high), 1.0)
    lower = 0.0 if floor_zero and low >= 0 else low - 0.09 * span
    upper = high + 0.08 * span
    free = max(0.1, 1 - height - 0.07)
    required = lower + (left - lower) / free
    use_right = required > upper and right < left
    if use_right:
        required = lower + (right - lower) / free
    return float(lower), float(max(upper, required)), use_right


def line_layout(
    layer: Any, curves: list[tuple[np.ndarray, np.ndarray]], *, fit: bool = False,
    floor_zero: bool = False, energy: bool = False, caption: str = "",
) -> None:
    size = 10 if fit else 9
    axes(layer, size)
    layer.lt_exec(f"legend.fsize={size + 1};")
    use_right = False
    if hasattr(layer, "label") and hasattr(layer, "get_float"):
        legend = layer.label("legend")
        x0, x1, y0, y1 = (layer.get_float(key) for key in ("x.from", "x.to", "y.from", "y.to"))
        if legend is not None and x1 > x0 and y1 > y0:
            if energy:
                layer.lt_exec(f"layer.x.inc={nice_step(x1 - x0, 6):.10g};")
            for font in range(size + 1, 6, -1):
                if font != size + 1:
                    layer.lt_exec(f"legend.fsize={font};")
                width = abs(legend.get_float("dx")) / (x1 - x0)
                height = abs(legend.get_float("dy")) / (y1 - y0)
                if width <= 0.55 and height <= 0.5:
                    break
            limits = legend_limits(curves, (x0, x1), width, height, floor_zero)
            if limits:
                lo, hi, use_right = limits
                step = nice_step(hi - lo)
                layer.lt_exec(f"layer.y.from={lo:.10g}; layer.y.to={hi:.10g}; layer.y.inc={step:.10g};")
    x = ("layer.x.to-legend.dx/2-0.015" if use_right else "layer.x.from+legend.dx/2+0.015")
    layer.lt_exec(
        f"legend.x={x}*(layer.x.to-layer.x.from); "
        "legend.y=layer.y.to-legend.dy/2-0.015*(layer.y.to-layer.y.from);"
    )
    if caption:
        # LabTalk parses a negative argument to 'label -p' as a switch.
        layer.lt_exec(f'label -p 2 2 -s -n fitlabel "{caption}";')
        layer.lt_exec("fitlabel.fsize=12; fitlabel.bold=1; fitlabel.keepInside=0;")
        layer.lt_exec(
            "fitlabel.x=layer.x.from+fitlabel.dx/2; "
            "fitlabel.y=layer.y.to+0.061*(layer.y.to-layer.y.from);"
        )


def export_pngs(pages: list[PanelGraph], directory: Path, dpi: int, warnings: list[str]) -> list[Path]:
    """Render each original Origin page once. Publish only complete white RGB files."""
    paths = []
    used = set()
    for page in pages:
        base = page.name.replace(" ", "_")
        stem = base
        index = 1
        while stem.casefold() in used:
            index += 1
            stem = f"{base}_{index}"
        used.add(stem.casefold())
        try:
            directory.mkdir(exist_ok=True, parents=True)
            resolution = max(1, int(dpi))
            width = round(page.width * resolution)
            path = directory / (stem + ".png")
            with TemporaryDirectory(dir=directory.resolve()) as tmp:
                page.graph.lt_exec(
                    f'expGraph -sw type:=png path:="{tmp}" filename:="panel" overwrite:=replace '
                    f'tr.Margin:=2 tr.SpeedMode:=2 tr1.Unit:=2 tr1.Width:={width};'
                )
                with Image.open(Path(tmp) / "panel.png") as image:
                    # Some Origin versions still antialias against transparency
                    # along the page border even when the page itself is white.
                    if abs(image.width - width) > 2 or abs(image.height - page.height * resolution) > 4:
                        raise ValueError(f"unexpected Origin page size {image.size}")
                    rgba = image.convert("RGBA")
                    white = Image.new("RGB", image.size, "white")
                    white.paste(rgba, mask=rgba.getchannel("A"))
                    # The outermost antialiased page outline is sometimes 254 grey.
                    for box in ((0, 0, image.width, 1), (0, 0, 1, image.height),
                                (0, image.height - 1, image.width, image.height),
                                (image.width - 1, 0, image.width, image.height)):
                        white.paste("white", box)
                    white.save(Path(tmp) / "white.png", dpi=(resolution, resolution))
                (Path(tmp) / "white.png").replace(path)
            paths.append(path)
        except Exception as exc:
            warnings.append(f"Origin merged PNG export failed for {page.name}: {exc}")
    return paths
