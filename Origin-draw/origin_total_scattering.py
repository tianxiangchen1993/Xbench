#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "originpro>=1.1.13",
#     "pillow>=11.0.0",
# ]
# ///

# ─── How to run ───
# 1. Install OriginPro 2021 or newer and uv.
# 2. Run: uv run origin_total_scattering.py [DATA_FOLDER]
# 3. The default DATA_FOLDER is the current folder.
# ──────────────────

# Plot style: publication-ready OriginPro profile
# - XYE: standard red open symbols; 4-column refinement = red Yobs + blue Ycalc + shifted gray Ydiff
# - FGR: red open Gobs + blue Gcalc + shifted gray difference
# - I(Q)/G(r): near-black; S(Q): blue-gray; F(Q): dark blue; Lorch G(r): muted red
# - Arial, white background, no grid, full rectangular axes; minimal legends

from __future__ import annotations

import argparse
import math
import os
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Literal, assert_never

type OriginProgressCallback = Callable[[str, str], None]
type PlotRanges = Mapping[str, Mapping[str, tuple[float, float, float]]]


class DataKind(StrEnum):
    XYE = "xye"
    IQ = "iq"
    SQ = "sq"
    FQ = "fq"
    GR = "gr"
    FGR = "fgr"
    LORCH_GR = "lorch.gr"


@dataclass(frozen=True, slots=True)
class DataFile:
    path: Path
    kind: DataKind


@dataclass(frozen=True, slots=True)
class Dataset:
    path: Path
    kind: DataKind
    x: tuple[float, ...]
    y: tuple[float, ...]
    y_error: tuple[float, ...] | None
    qmax: float
    y_calc: tuple[float, ...] | None = None
    y_diff: tuple[float, ...] | None = None
    xye_axis_mode: Literal["xrd", "nd"] | None = None
    xye_layout: Literal["standard", "rietveld"] | None = None


@dataclass(frozen=True, slots=True)
class PlotSpec:
    title: str
    x_title: str
    y_title: str
    x_units: str


@dataclass(frozen=True, slots=True)
class OriginRenderArtifacts:
    preview_images: dict[str, Path]
    exported_images: dict[str, Path]
    page_names: dict[str, str] = field(default_factory=dict)
    plans: list[Any] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class TransactionalOriginExportResult:
    count: int
    output: Path


@dataclass(frozen=True, slots=True)
class ImageComparisonResult:
    kind: str
    preview_path: Path
    exported_path: Path
    matches: bool
    differing_pixels: int
    max_channel_difference: int
    diff_path: Path | None


@dataclass(frozen=True, slots=True)
class OriginNativeProgress:
    position: int
    total: int
    kind: DataKind
    sample: str
    graph_type: str
    api: str

    @property
    def message(self) -> str:
        return (
            f"{self.position}/{self.total} kind={self.kind.value} "
            f"sample={self.sample} graph={self.graph_type} api={self.api}"
        )


class DataFormatError(ValueError):
    path: Path

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        super().__init__(f"{path}: {reason}")


class OriginSaveError(RuntimeError):
    path: Path

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(f"Origin Cannot save project: {path}")


class OriginProjectInitializationError(RuntimeError):
    pass


def _report_progress(
    progress_callback: OriginProgressCallback | None,
    phase: str,
    message: str | None = None,
) -> None:
    if progress_callback is not None:
        progress_callback(phase, message or f"{phase} started")


@contextmanager
def _origin_native_call(
    progress_callback: OriginProgressCallback | None,
    phase: str,
    progress: OriginNativeProgress,
) -> Iterator[None]:
    _report_progress(progress_callback, f"{phase}_start", progress.message)
    yield
    _report_progress(progress_callback, f"{phase}_done", progress.message)


def _safe_sample_basename(path: Path) -> str:
    normalized = re.sub(r"\s+", " ", path.stem).strip()
    return normalized[:48] or "-"


KIND_ORDER: Final = {kind: index for index, kind in enumerate(DataKind)}
QMAX_PATTERN: Final = re.compile(r"qmax\s*[\[\-_]?(\d+(?:\.\d+)?)", re.IGNORECASE)
PARTIAL_JOB_ID_PATTERN: Final = re.compile(r"^[A-Za-z0-9_.-]+$")
DEFAULT_QMAX_MIN: Final = 10.0
DEFAULT_QMAX_MAX: Final = 60.0


def _kind_for(path: Path) -> DataKind | None:
    name = path.name.lower()
    if name.endswith(".lorch.gr"):
        return DataKind.LORCH_GR
    if name.endswith(".fgr"):
        return DataKind.FGR
    if name.endswith(".xye"):
        return DataKind.XYE
    if name.endswith(".iq"):
        return DataKind.IQ
    if name.endswith(".sq"):
        return DataKind.SQ
    if name.endswith(".fq"):
        return DataKind.FQ
    if name.endswith(".gr"):
        return DataKind.GR
    return None


def _spec_for(kind: DataKind, xye_axis_mode: Literal["xrd", "nd"] = "xrd") -> PlotSpec:
    match kind:
        case DataKind.XYE:
            if xye_axis_mode == "nd":
                return PlotSpec("Diffraction", "d spacing (Å)", "Intensity (a.u.)", "Angstrom")
            return PlotSpec("Diffraction", "2theta (deg.)", "Intensity (a.u.)", "deg.")
        case DataKind.IQ:
            return PlotSpec("I(Q)", "Q (Å\\+(-1))", "Intensity (a.u.)", "Angstrom^-1")
        case DataKind.SQ:
            return PlotSpec("S(Q)", "Q (Å\\+(-1))", "S(Q)", "Angstrom^-1")  # S(Q) is dimensionless
        case DataKind.FQ:
            return PlotSpec("F(Q)", "Q (Å\\+(-1))", "F(Q) (Å\\+(-1))", "Angstrom^-1")
        case DataKind.GR:
            return PlotSpec("G(r)", "r (Å)", "G(r) (Å\\+(-2))", "Angstrom")
        case DataKind.FGR:
            return PlotSpec("PDF fit", "r (Å)", "G(r) (Å\\+(-2))", "Angstrom")
        case DataKind.LORCH_GR:
            return PlotSpec("G(r) - Lorch", "r (Å)", "G(r) (Å\\+(-2))", "Angstrom")
        case unreachable:
            assert_never(unreachable)


def _extract_qmax(*labels: str, min_value: float = DEFAULT_QMAX_MIN, max_value: float = DEFAULT_QMAX_MAX) -> float | None:
    fallback: float | None = None
    for label in labels:
        if not label:
            continue
        match = QMAX_PATTERN.search(label)
        if match is None:
            continue
        value = float(match.group(1))
        if min_value <= value <= max_value:
            return value
        if fallback is None:
            fallback = value
    return fallback


def _extract_sample_name(*labels: str) -> str:
    from origin_sample_labels import extract_sample_base_name

    return extract_sample_base_name(*labels)


def _display_sample_name(raw_name: str, overrides: dict[str, str] | None = None) -> str:
    from origin_sample_labels import default_display_sample_name

    return default_display_sample_name(raw_name, overrides)


def parse_sample_name_overrides(text: str) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"Invalid sample mapping: {line}")
        source, target = line.split("=", 1)
        source_name = source.strip()
        target_name = target.strip()
        if not source_name or not target_name:
            raise ValueError(f"Sample mapping cannot be empty: {line}")
        overrides[source_name] = target_name
    return overrides


def discover_data(root: Path, selected_files: tuple[str, ...] | None = None) -> list[DataFile]:
    if not root.is_dir():
        raise NotADirectoryError(root)
    found = [
        DataFile(path, kind)
        for path in root.rglob("*")
        if path.is_file() and (kind := _kind_for(path)) is not None
    ]
    if selected_files is not None:
        allowed = set(selected_files)
        found = [item for item in found if item.path.relative_to(root).as_posix() in allowed]
        if not found or len(found) != len(allowed):
            raise DataFormatError(root, "Selected files missing or outside this folder, Scan again")
    return sorted(found, key=lambda item: (KIND_ORDER[item.kind], str(item.path).lower()))


def available_output(requested: Path, *, powerpoint: bool = False) -> Path:
    def occupied(path: Path) -> bool:
        return path.exists() or (powerpoint and path.with_suffix(".pptx").exists())

    if not occupied(requested):
        return requested
    counter = 1
    while occupied(candidate := requested.with_stem(f"{requested.stem}_{counter}")):
        counter += 1
    return candidate


def _detect_xye_axis_mode(path: Path) -> Literal["xrd", "nd"]:
    """Detect whether an XYE file should be plotted as XRD or ND/d-spacing.

    Detection is intentionally conservative. ND is selected only when the file
    name/header contains explicit neutron/d-spacing/TOF hints; otherwise XRD is
    used as the safe default.
    """
    hints: list[str] = [path.name.lower()]
    try:
        with path.open(encoding="utf-8-sig", errors="ignore") as source:
            for _ in range(60):
                raw = source.readline()
                if not raw:
                    break
                hints.append(raw.strip().lower())
    except OSError:
        pass
    text = " ".join(hints)
    nd_tokens = ("neutron", " nd ", "_nd", "-nd", "d spacing", "d-spacing", "dspacing", "tof")
    return "nd" if any(token in text for token in nd_tokens) else "xrd"


def _detect_xye_layout(path: Path, numeric_columns: int) -> Literal["standard", "rietveld"]:
    """Detect standard X-Y-error versus X-Yobs-Ycalc-Ydiff XYE layout."""
    header_parts: list[str] = []
    try:
        with path.open(encoding="utf-8-sig", errors="ignore") as source:
            for _ in range(80):
                raw = source.readline()
                if not raw:
                    break
                line = raw.strip()
                if not line:
                    continue
                try:
                    tuple(float(part) for part in line.split())
                except ValueError:
                    header_parts.append(line.lower())
    except OSError:
        pass
    header = " ".join(header_parts)
    refinement_tokens = ("ycalc", "y_calc", "calculated", "yobs", "y_obs", "ydiff", "y_diff", "difference")
    if sum(token in header for token in refinement_tokens) >= 2:
        return "rietveld"
    return "rietveld" if numeric_columns >= 4 else "standard"


def _difference_shift(y_obs: tuple[float, ...], y_diff: tuple[float, ...]) -> tuple[float, ...]:
    """Shift a refinement/PDF difference curve below the main profile."""
    if not y_obs or not y_diff:
        return y_diff
    ymin = min(y_obs)
    ymax = max(y_obs)
    span = max(ymax - ymin, 1e-12)
    max_abs_diff = max(abs(value) for value in y_diff)
    mean_diff = sum(y_diff) / len(y_diff)
    offset = ymin - 0.12 * span - 1.15 * max_abs_diff
    return tuple(value - mean_diff + offset for value in y_diff)


def read_dataset(
    path: Path,
    xye_axis: Literal["auto", "xrd", "nd"] = "auto",
    xye_layout: Literal["auto", "standard", "rietveld"] = "auto",
) -> Dataset:
    kind = _kind_for(path)
    if kind is None:
        raise DataFormatError(path, "Unsupported extension")

    rows: list[tuple[float, ...]] = []
    # Headers are often GBK or Latin-1 on Windows; only the numbers matter here.
    with path.open(encoding="utf-8-sig", errors="replace") as source:
        for raw_line in source:
            line = raw_line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            try:
                values = tuple(float(part) for part in (line.split(",") if "," in line else line.split()))
            except ValueError:
                continue
            if not all(math.isfinite(value) for value in values):
                raise DataFormatError(path, "Input includes non-finite values")
            match kind:
                case DataKind.FGR:
                    if len(values) != 4:
                        raise DataFormatError(path, "FGR requires four columns: r Gcalc Gobs Gdiff")
                case DataKind.XYE:
                    if len(values) < 2:
                        continue
                case DataKind.IQ | DataKind.SQ | DataKind.FQ | DataKind.GR | DataKind.LORCH_GR:
                    if len(values) < 2:
                        continue
                case unreachable:
                    assert_never(unreachable)
            rows.append(values)

    if not rows:
        raise DataFormatError(path, "No valid numeric rows")
    qmax_match = QMAX_PATTERN.search(path.stem)
    detected_xye_axis: Literal["xrd", "nd"] | None = None
    detected_xye_layout: Literal["standard", "rietveld"] | None = None
    if kind is DataKind.XYE:
        detected_xye_axis = _detect_xye_axis_mode(path) if xye_axis == "auto" else xye_axis
        detected_xye_layout = (
            _detect_xye_layout(path, len(rows[0]))
            if xye_layout == "auto"
            else xye_layout
        )
    match kind:
        case DataKind.FGR:
            y = tuple(row[2] for row in rows)
            y_error = None
            y_calc = tuple(row[1] for row in rows)
            y_diff = tuple(row[3] for row in rows)
        case DataKind.XYE:
            y = tuple(row[1] for row in rows)
            if detected_xye_layout == "rietveld":
                if any(len(row) < 4 for row in rows):
                    raise DataFormatError(path, "Rietveld XYE requires at least four columns: X Yobs Ycalc Ydiff")
                y_error = None
                y_calc = tuple(row[2] for row in rows)
                y_diff = tuple(row[3] for row in rows)
            else:
                y_error = tuple(row[2] for row in rows) if all(len(row) >= 3 for row in rows) else None
                y_calc = None
                y_diff = None
        case DataKind.IQ | DataKind.SQ | DataKind.FQ | DataKind.GR | DataKind.LORCH_GR:
            y = tuple(row[1] for row in rows)
            y_error = None
            y_calc = None
            y_diff = None
        case unreachable:
            assert_never(unreachable)
    return Dataset(
        path=path,
        kind=kind,
        x=tuple(row[0] for row in rows),
        y=y,
        y_error=y_error,
        qmax=float(qmax_match.group(1)) if qmax_match else 0.0,
        y_calc=y_calc,
        y_diff=y_diff,
        xye_axis_mode=detected_xye_axis,
        xye_layout=detected_xye_layout,
    )


def _legend_text(entries: list[tuple[int, str]]) -> str:
    return "\n".join(f"\\l({index}) {name}" for index, name in entries)


class _OwnedOriginApplication:
    def __init__(self, op: Any) -> None:
        self._op = op
        self._created = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._op, name)

    def _record_creation(self, completed: bool) -> None:
        marker = getattr(self._op, "po", None)
        exists = None if marker is None else bool(marker)
        if exists is True or (exists is None and completed):
            self._created = True

    def set_show(self, visible: bool) -> None:
        completed = False
        try:
            self._op.set_show(visible)
            completed = True
        finally:
            self._record_creation(completed)

    def new(self) -> Any:
        completed = False
        try:
            result = self._op.new()
            completed = True
            return result
        finally:
            self._record_creation(completed)

    def close(self) -> None:
        if not self._created:
            return
        try:
            self._op.exit()
        finally:
            self._created = False


def _new_origin_project(op: Any) -> Any:
    last_error: Exception | None = None
    for _ in range(2):
        try:
            op.new()
            return next(op.pages("w"), None)
        except (OSError, RuntimeError, ValueError) as error:
            last_error = error
            op.close()
    raise OriginProjectInitializationError("Origin Could not create a project, Restart Origin then retry") from last_error


def _ensure_origin_visibility(op: _OwnedOriginApplication, visible: bool) -> None:
    set_show = getattr(op, "set_show", None)
    if set_show is None:
        return

    for attempt in range(2):
        try:
            set_show(visible)
            return
        except (OSError, RuntimeError, ValueError):
            if attempt == 1:
                break
            op.close()
    # Visibility control is best-effort; continue and let later Origin calls
    # surface actionable errors if the session is still broken.
    return


def _compare_png_files(
    preview_path: Path,
    exported_path: Path,
    diff_path: Path | None,
) -> ImageComparisonResult:
    from PIL import Image, ImageChops

    with Image.open(preview_path) as preview_image, Image.open(exported_path) as exported_image:
        preview_rgba = preview_image.convert("RGBA")
        exported_rgba = exported_image.convert("RGBA")
        if preview_rgba.size != exported_rgba.size:
            raise DataFormatError(
                exported_path,
                f"Image dimensions differ: preview={preview_rgba.size}, exported={exported_rgba.size}",
            )
        diff = ImageChops.difference(preview_rgba, exported_rgba)
        diff_rgb = ImageChops.difference(preview_rgba.convert("RGB"), exported_rgba.convert("RGB"))
        bbox = diff_rgb.getbbox()
        if bbox is None:
            return ImageComparisonResult(
                kind=preview_path.stem,
                preview_path=preview_path,
                exported_path=exported_path,
                matches=True,
                differing_pixels=0,
                max_channel_difference=0,
                diff_path=None,
            )

        histogram = diff_rgb.histogram()
        red, green, blue = diff_rgb.split()
        diff_mask = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        differing_pixels = diff_mask.width * diff_mask.height - diff_mask.histogram()[0]
        nonzero_values = [index % 256 for index, count in enumerate(histogram) if count and index % 256 > 0]
        max_channel_difference = max(nonzero_values, default=0)
        if diff_path is not None:
            diff_path.parent.mkdir(parents=True, exist_ok=True)
            diff.save(diff_path)
        return ImageComparisonResult(
            kind=preview_path.stem,
            preview_path=preview_path,
            exported_path=exported_path,
            matches=False,
            differing_pixels=differing_pixels,
            max_channel_difference=max_channel_difference,
            diff_path=diff_path,
        )


def _load_datasets(
    root: Path,
    xye_axis: Literal["auto", "xrd", "nd"],
    xye_layout: Literal["auto", "standard", "rietveld"],
    selected_files: tuple[str, ...] | None = None,
) -> list[Dataset]:
    files = discover_data(root, selected_files)
    if not files:
        raise DataFormatError(root, "Not found xye/iq/sq/fq/gr/lorch.gr/fgr Data")
    return [read_dataset(item.path, xye_axis=xye_axis, xye_layout=xye_layout) for item in files]


def verify_preview_matches_export(
    root: Path,
    output: Path,
    verify_dir: Path,
    *,
    sample_name_overrides: dict[str, str] | None = None,
    xye_axis: Literal["auto", "xrd", "nd"] = "auto",
    xye_layout: Literal["auto", "standard", "rietveld"] = "auto",
    plot_ranges: PlotRanges | None = None,
    selected_files: tuple[str, ...] | None = None,
    compose: bool = True,
    progress_callback: OriginProgressCallback | None = None,
) -> dict[str, ImageComparisonResult]:
    _report_progress(progress_callback, "originpro_import")
    import originpro as op
    from origin_graph_builder import build_origin_project, export_graph_png
    _report_progress(progress_callback, "originpro_imported")

    datasets = _load_datasets(root, xye_axis, xye_layout, selected_files)
    preview_dir = verify_dir / "preview"
    exported_dir = verify_dir / "exported"
    diff_dir = verify_dir / "diff"
    verification_output = available_output(verify_dir / f"{output.stem}_verification.opju")

    session = _OwnedOriginApplication(op)
    _report_progress(progress_callback, "origin_connect")
    try:
        _ensure_origin_visibility(session, False)
        artifacts = build_origin_project(
            session,
            root,
            datasets,
            verification_output,
            sample_name_overrides=sample_name_overrides,
            preview_dir=preview_dir,
            save_project=True,
            plot_ranges=plot_ranges,
            compose=compose,
            progress_callback=progress_callback,
        )
        plans_by_id = {plan.graph_id: plan for plan in artifacts.plans}
        exported_images: dict[str, Path] = {}
        _report_progress(progress_callback, "origin_verify_connect")
        _ensure_origin_visibility(session, False)
        _report_progress(progress_callback, "origin_verify_new_project")
        session.new()
        _report_progress(progress_callback, "origin_verify_open_project")
        if not session.open(str(verification_output.resolve()), readonly=True, asksave=False):
            raise DataFormatError(verification_output, "Origin Cannot reopen verification project")
        graph_pages = list(session.project.pages("g"))
        if not graph_pages:
            raise DataFormatError(verification_output, "No pages in the reopened project")
        for graph_index, graph in enumerate(graph_pages, start=1):
            graph_name_value = getattr(graph, "name", None)
            graph_name = str(graph_name_value() if callable(graph_name_value) else graph_name_value or "")
            graph_id = artifacts.page_names.get(graph_name)
            if graph_id is None:
                raise DataFormatError(verification_output, f"Unknown page after reopening: {graph_name}")
            plan = plans_by_id[graph_id]
            if plot_ranges:
                from origin_report import check_axes
                check_axes(graph, plan, plot_ranges)
            _report_progress(progress_callback, "origin_verify_render_export")
            render_progress = OriginNativeProgress(
                graph_index,
                len(graph_pages),
                plan.kind,
                _safe_sample_basename(plan.members[0].path),
                "line",
                "verify-export",
            )
            with _origin_native_call(progress_callback, "origin_render", render_progress):
                exported_path = export_graph_png(graph, exported_dir, graph_id)
            if exported_path is None:
                raise DataFormatError(verification_output, f"Could not export reopened page: {graph_name}")
            exported_images[graph_id] = exported_path
        if not exported_images:
            raise DataFormatError(verification_output, "No comparable pages after reopening")
    finally:
        session.close()

    results: dict[str, ImageComparisonResult] = {}
    for graph_id in sorted(set(artifacts.preview_images) | set(exported_images)):
        preview_path = artifacts.preview_images.get(graph_id)
        exported_path = exported_images.get(graph_id)
        if preview_path is None or exported_path is None:
            raise DataFormatError(verification_output, f"Missing {graph_id} preview or reopened export")
        results[graph_id] = _compare_png_files(preview_path, exported_path, diff_dir / f"{graph_id}.png")
    return results


def export_to_origin(
    root: Path,
    output: Path,
    *,
    sample_name_overrides: dict[str, str] | None = None,
    preview_dir: Path | None = None,
    xye_axis: Literal["auto", "xrd", "nd"] = "auto",
    xye_layout: Literal["auto", "standard", "rietveld"] = "auto",
    plot_ranges: PlotRanges | None = None,
    selected_files: tuple[str, ...] | None = None,
    compose: bool = True,
    progress_callback: OriginProgressCallback | None = None,
) -> int:
    _report_progress(progress_callback, "originpro_import")
    import originpro as op
    from origin_graph_builder import build_origin_project
    _report_progress(progress_callback, "originpro_imported")

    datasets = _load_datasets(root, xye_axis, xye_layout, selected_files)
    session = _OwnedOriginApplication(op)
    _report_progress(progress_callback, "origin_connect")
    try:
        _ensure_origin_visibility(session, False)
        artifacts = build_origin_project(
            session,
            root,
            datasets,
            output,
            sample_name_overrides=sample_name_overrides,
            preview_dir=preview_dir,
            save_project=True,
            plot_ranges=plot_ranges,
            compose=compose,
            progress_callback=progress_callback,
        )
        if plot_ranges:
            from origin_report import check_saved_pages
            _report_progress(progress_callback, "origin_verify_open_project")
            session.new()
            if not session.open(str(output.resolve()), readonly=True, asksave=False):
                raise DataFormatError(output, "Cannot reopen project to check limits")
            pages = {page.name: page for page in session.project.pages("g")}
            check_saved_pages(pages, artifacts.plans, plot_ranges)
            if progress_callback:
                progress_callback("origin_axes", f"Reopened project and verified {len(plot_ranges)} graphs and corresponding layers")
    finally:
        session.close()
    return len(datasets)


def preview_origin_graphs(
    root: Path,
    preview_dir: Path,
    *,
    sample_name_overrides: dict[str, str] | None = None,
    xye_axis: Literal["auto", "xrd", "nd"] = "auto",
    xye_layout: Literal["auto", "standard", "rietveld"] = "auto",
    plot_ranges: PlotRanges | None = None,
    selected_files: tuple[str, ...] | None = None,
    compose: bool = True,
    progress_callback: OriginProgressCallback | None = None,
) -> dict[str, Path]:
    _report_progress(progress_callback, "originpro_import")
    import originpro as op
    from origin_graph_builder import build_origin_project
    _report_progress(progress_callback, "originpro_imported")

    datasets = _load_datasets(root, xye_axis, xye_layout, selected_files)
    session = _OwnedOriginApplication(op)
    _report_progress(progress_callback, "origin_connect")
    try:
        _ensure_origin_visibility(session, False)
        artifacts = build_origin_project(
            session,
            root,
            datasets,
            None,
            sample_name_overrides=sample_name_overrides,
            preview_dir=preview_dir,
            save_project=False,
            plot_ranges=plot_ranges,
            compose=compose,
            progress_callback=progress_callback,
        )
        return artifacts.preview_images
    finally:
        session.close()


def export_to_origin_transactionally(
    root: Path,
    requested_output: Path,
    job_id: str,
    *,
    sample_name_overrides: dict[str, str] | None = None,
    preview_dir: Path | None = None,
    xye_axis: Literal["auto", "xrd", "nd"] = "auto",
    xye_layout: Literal["auto", "standard", "rietveld"] = "auto",
    plot_ranges: PlotRanges | None = None,
    selected_files: tuple[str, ...] | None = None,
    compose: bool = True,
    progress_callback: OriginProgressCallback | None = None,
) -> TransactionalOriginExportResult:
    job_id_value = job_id.strip()
    if not job_id_value or PARTIAL_JOB_ID_PATTERN.fullmatch(job_id_value) is None:
        raise ValueError("job_id must be non-empty ASCII letters, numbers, dot, underscore, or hyphen")

    final_output = available_output(requested_output)
    final_output.parent.mkdir(parents=True, exist_ok=True)
    partial_output = available_output(final_output.parent / f".partial-{job_id_value}.opju")

    try:
        count = export_to_origin(
            root,
            partial_output,
            selected_files=selected_files,
            sample_name_overrides=sample_name_overrides,
            preview_dir=preview_dir,
            xye_axis=xye_axis,
            xye_layout=xye_layout,
            plot_ranges=plot_ranges,
            compose=compose,
            progress_callback=progress_callback,
        )
        if not partial_output.exists() or partial_output.stat().st_size <= 0:
            raise OriginSaveError(partial_output)
        if final_output.exists():
            raise FileExistsError(final_output)
        _replace_with_retry(partial_output, final_output)
    except BaseException:
        try:
            partial_output.unlink()
        except (FileNotFoundError, PermissionError):
            pass
        raise

    return TransactionalOriginExportResult(count=count, output=final_output)


def _replace_with_retry(source: Path, target: Path, *, attempts: int = 60, delay: float = 1.0) -> None:
    """Retry if Origin or a sync client still holds the saved file (WinError 32)."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import scattering data into OriginPro and plot by type")
    parser.add_argument("folder", nargs="?", type=Path, default=Path.cwd(), help="Data root")
    parser.add_argument("-o", "--output", type=Path, help="Output .opju Path")
    parser.add_argument("--scan-only", action="store_true", help="Inspect files only, Do not launch OriginPro")
    parser.add_argument(
        "--xye-axis",
        choices=("auto", "xrd", "nd"),
        default="auto",
        help="XYE horizontal axis: auto Auto. xrd=2theta (deg.). nd=d spacing (Angstrom)",
    )
    parser.add_argument(
        "--xye-layout",
        choices=("auto", "standard", "rietveld"),
        default="auto",
        help="XYE column layout: auto. standard=X/Y[/Error]. rietveld=X/Yobs/Ycalc/Ydiff",
    )
    return parser


def main() -> int:
    args = _parser().parse_args()
    root = args.folder.resolve()

    requested_output = args.output or root / f"{root.name}_Origin.opju"
    output = requested_output if args.output else available_output(requested_output)
    try:
        files = discover_data(root)
        if args.scan_only:
            counts = {kind: sum(item.kind is kind for item in files) for kind in DataKind}
            print(f"Found {len(files)} data files: ")
            for kind in DataKind:
                print(f"  {kind.value}: {counts[kind]}")
            return 0
        count = export_to_origin(root, output, xye_axis=args.xye_axis, xye_layout=args.xye_layout)
    except (DataFormatError, ImportError, OriginSaveError, OSError) as error:
        print(f"Failed: {error}", file=sys.stderr)
        return 1
    print(f"Complete: {count} files → {output}")
    return 0


if __name__ == "__main__":
    from origin_total_scattering import main as run_main
    raise SystemExit(run_main())
