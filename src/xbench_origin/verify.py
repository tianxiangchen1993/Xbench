"""Does the saved project reproduce its own preview, pixel for pixel?

Lifted from ``origin_total_scattering.verify_preview_matches_export``, which
has already run this check on a real Origin across the 66-file ExampleBatch batch
with zero differing pixels.

The point is not aesthetics.  Origin applies some styling lazily, so a graph
can look right in the session and export differently after a save/reopen
cycle.  Comparing with no tolerance is what turns "it looked fine when I made
it" into a checkable claim.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import OriginSessionError, VerificationError
from .session import OriginSession

__all__ = [
    "ImageComparison",
    "compare_png",
    "verify_all",
    "export_graph_pngs",
    "verify_project_roundtrip",
]


@dataclass(frozen=True, slots=True)
class ImageComparison:
    """The outcome of one no-tolerance image comparison."""

    label: str
    expected: Path
    actual: Path
    matches: bool
    differing_pixels: int = 0
    max_channel_difference: int = 0
    total_pixels: int = 0
    diff_image: Path | None = None

    @property
    def differing_fraction(self) -> float:
        if not self.total_pixels:
            return 0.0
        return self.differing_pixels / self.total_pixels

    def describe(self) -> str:
        if self.matches:
            return f"{self.label}: Pixel match"
        parts = [
            (
                f"{self.label}: {self.differing_pixels} pixels differ"
                f" ({self.differing_fraction:.4%}), "
                f"Largest channel difference {self.max_channel_difference}"
            )
        ]
        if self.diff_image is not None:
            parts.append(f"Difference image: {self.diff_image}")
        return ". ".join(parts)


def compare_png(
    expected: Path | str,
    actual: Path | str,
    *,
    label: str = "",
    diff_image: Path | str | None = None,
) -> ImageComparison:
    """Compare two PNGs with no tolerance."""
    from PIL import Image, ImageChops  # noqa: PLC0415

    expected, actual = Path(expected), Path(actual)
    label = label or expected.stem

    with Image.open(expected) as expected_image, Image.open(actual) as actual_image:
        left = expected_image.convert("RGB")
        right = actual_image.convert("RGB")
        if left.size != right.size:
            raise VerificationError(
                f"{label}: Image dimensions differ — "
                f"Preview {left.size}, export {right.size}. "
                "Mismatched sizes may indicate a page structure change. Check layout and rendering."
            )

        total_pixels = left.width * left.height
        difference = ImageChops.difference(left, right)
        if difference.getbbox() is None:
            return ImageComparison(
                label=label,
                expected=expected,
                actual=actual,
                matches=True,
                total_pixels=total_pixels,
            )

        red, green, blue = difference.split()
        mask = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        histogram = mask.histogram()
        differing_pixels = total_pixels - histogram[0]
        max_channel_difference = max(
            (value for value, count in enumerate(histogram) if count and value > 0),
            default=0,
        )

        written: Path | None = None
        if diff_image is not None:
            written = Path(diff_image)
            written.parent.mkdir(parents=True, exist_ok=True)
            difference.save(written)

        return ImageComparison(
            label=label,
            expected=expected,
            actual=actual,
            matches=False,
            differing_pixels=differing_pixels,
            max_channel_difference=max_channel_difference,
            total_pixels=total_pixels,
            diff_image=written,
        )


def verify_all(
    pairs: dict[str, tuple[Path, Path]],
    *,
    diff_dir: Path | str | None = None,
) -> dict[str, ImageComparison]:
    """Compare many preview/export pairs, keyed by label."""
    results: dict[str, ImageComparison] = {}
    for label, (expected, actual) in pairs.items():
        diff_path = Path(diff_dir) / f"{label}.png" if diff_dir is not None else None
        results[label] = compare_png(
            expected, actual, label=label, diff_image=diff_path
        )
    return results


def _safe_png_stem(value: str) -> str:
    cleaned = "".join("_" if char in '\\/:*?"<>|' else char for char in value)
    cleaned = cleaned.strip().replace(" ", "_")
    return (cleaned[:80] or "graph").casefold()


def _flatten_rgba_to_rgb(path: Path) -> None:
    from PIL import Image  # noqa: PLC0415

    with Image.open(path) as image:
        rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, "white")
    background.alpha_composite(rgba)
    background.convert("RGB").save(path)


def export_graph_pngs(
    session: OriginSession,
    out_dir: Path | str,
    *,
    width_px: int = 1600,
) -> dict[str, Path]:
    """Export every open graph page to PNG, keyed by a stable page label."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, Path] = {}
    graphs = list(session.backend.pages("g"))
    if not graphs:
        raise OriginSessionError("No exportable graph pages")

    used_stems: set[str] = set()
    for index, graph in enumerate(graphs, start=1):
        lname_value = getattr(graph, "lname", None)
        name_value = getattr(graph, "name", None)
        lname = str(lname_value() if callable(lname_value) else lname_value or "")
        name = str(name_value() if callable(name_value) else name_value or "")
        label = lname or name or f"graph_{index}"
        stem = _safe_png_stem(label)
        unique = stem
        counter = 1
        while unique in used_stems:
            unique = f"{stem}_{counter}"
            counter += 1
        used_stems.add(unique)
        out_path = out_dir / f"{unique}.png"

        saved = graph.save_fig(str(out_path.resolve()), type="png", width=width_px)
        if not saved:
            raise OriginSessionError(f"Graph page export PNG Failed: {label}")
        saved_path = Path(saved)
        _flatten_rgba_to_rgb(saved_path)
        exported[label] = saved_path
    return exported


def verify_project_roundtrip(
    session: OriginSession,
    project_path: Path | str,
    preview_pngs: dict[str, Path],
    verify_dir: Path | str,
    *,
    width_px: int = 1600,
) -> dict[str, ImageComparison]:
    """Reopen project and compare freshly exported PNGs to preview_pngs."""
    project_path = Path(project_path)
    verify_dir = Path(verify_dir)
    exported_dir = verify_dir / "exported"
    diff_dir = verify_dir / "diff"
    exported_dir.mkdir(parents=True, exist_ok=True)

    session.new_project()
    session.open_project(project_path, readonly=True)
    exported_pngs = export_graph_pngs(session, exported_dir, width_px=width_px)

    pairs: dict[str, tuple[Path, Path]] = {}
    missing: list[str] = []
    for label, preview in preview_pngs.items():
        actual = exported_pngs.get(label)
        if actual is None:
            missing.append(label)
            continue
        pairs[label] = (preview, actual)
    if missing:
        raise VerificationError("Missing pages after reopening, Cannot verify: " + ", ".join(missing))
    extra = sorted(set(exported_pngs) - set(preview_pngs))
    if extra:
        raise VerificationError("Extra pages after reopening, Cannot verify: " + ", ".join(extra))

    results = verify_all(pairs, diff_dir=diff_dir)
    failures = [r.describe() for r in results.values() if not r.matches]
    if failures:
        raise VerificationError("Pixel comparison failed: " + ". ".join(failures))
    return results
