"""Athena linear-combination fitting (LCF) parsing and export helpers."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import style
from .models import Metric, SampleResult
from .utils import normalize_name, safe_filename


LCF_METADATA_KEY = "lcf"

COMPONENT_RE = re.compile(
    r"^#\s*\.\s+(.+?)\s+([-+0-9.eE]+)\s+\(([-+0-9.eE]+)\)\s+"
    r"([-+0-9.eE]+)\s+\(([-+0-9.eE]+)\)"
)
SUM_RE = re.compile(r"^(#\s*\.\s+sum\s+\.+\s+)([-+0-9.eE]+)(.*)$", re.I)
RF_RE = re.compile(r"R-factor\s*=\s*([-+0-9.eE]+)", re.I)
FIT_RANGE_RE = re.compile(r"\bfrom\s+([-+0-9.eE]+)\s+to\s+([-+0-9.eE]+)", re.I)
DATA_POINT_RE = re.compile(r"_(\d{3})_")


@dataclass(frozen=True)
class LCFComponent:
    name: str
    weight: float
    error: float
    e0: float
    e0_error: float


def read_lcf_file(path: str | Path, label_mode: str = "original") -> tuple[dict[str, Any], pd.DataFrame]:
    """Read one Athena ``.lcf`` file and return a flat summary plus spectra."""
    source = Path(path)
    components: list[LCFComponent] = []
    columns: list[str] | None = None
    rows: list[list[float]] = []
    meta: dict[str, Any] = {
        "source_file": source.name,
        "source_path": str(source),
        "data_point": infer_data_point(source.name),
        "fit_E_min": np.nan,
        "fit_E_max": np.nan,
        "rfactor": np.nan,
        "label_mode": label_mode,
    }

    with source.open("r", encoding="utf-8", errors="ignore") as handle:
        for raw_line in handle:
            stripped = raw_line.strip()
            if not stripped:
                continue

            range_match = FIT_RANGE_RE.search(stripped)
            if range_match:
                meta["fit_E_min"] = float(range_match.group(1))
                meta["fit_E_max"] = float(range_match.group(2))

            rfactor_match = RF_RE.search(stripped)
            if rfactor_match:
                meta["rfactor"] = float(rfactor_match.group(1))

            component_match = COMPONENT_RE.match(raw_line.rstrip("\n"))
            if component_match:
                components.append(
                    LCFComponent(
                        name=component_match.group(1).strip(),
                        weight=float(component_match.group(2)),
                        error=float(component_match.group(3)),
                        e0=float(component_match.group(4)),
                        e0_error=float(component_match.group(5)),
                    )
                )
                continue

            if stripped.startswith("#"):
                candidate = stripped.lstrip("#").strip().split()
                if _is_lcf_column_header(candidate):
                    columns = candidate
                continue

            if columns:
                parts = stripped.split()
                if len(parts) == len(columns):
                    try:
                        rows.append([float(value) for value in parts])
                    except ValueError:
                        continue

    spectra = pd.DataFrame(rows, columns=columns) if columns and rows else pd.DataFrame()
    if not spectra.empty:
        spectra["source_file"] = source.name
        spectra["data_point"] = meta["data_point"]

    meta.update(_component_summary(components, label_mode))
    if not spectra.empty and components:
        _add_component_fit_delta(meta, spectra, components)
    return meta, spectra


def read_lcf_sequence_file(path: str | Path, label_mode: str = "original") -> pd.DataFrame:
    """Read an Athena LCF sequence workbook with Rh2O3/Rh foil weights."""
    source = Path(path)
    raw = pd.read_excel(source, header=None)
    records: list[dict[str, Any]] = []

    for row_index in range(2, raw.shape[0]):
        data_name = raw.iloc[row_index, 0]
        if pd.isna(data_name):
            continue
        try:
            rh2o3_w = float(raw.iloc[row_index, 6])
            rh2o3_e = float(raw.iloc[row_index, 7])
            rhfoil_w = float(raw.iloc[row_index, 10])
            rhfoil_e = float(raw.iloc[row_index, 11])
        except Exception:
            continue

        if label_mode == "swapped":
            w0, e0 = rh2o3_w, rh2o3_e
            w3, e3 = rhfoil_w, rhfoil_e
        else:
            w0, e0 = rhfoil_w, rhfoil_e
            w3, e3 = rh2o3_w, rh2o3_e
        norm = normalize_two_components(w0, e0, w3, e3)

        records.append(
            {
                "source_file": source.name,
                "source_path": str(source),
                "data_name": str(data_name),
                "data_point": infer_data_point(str(data_name)),
                "is_merge": "merge" in str(data_name).lower(),
                "rfactor": _float_or_nan(raw.iloc[row_index, 1]),
                "original_Rh2O3_weight": rh2o3_w,
                "original_Rh2O3_error": rh2o3_e,
                "original_Rh_foil_weight": rhfoil_w,
                "original_Rh_foil_error": rhfoil_e,
                "corrected_Rh0_raw_weight": w0,
                "corrected_Rh0_raw_error": e0,
                "corrected_Rh3_raw_weight": w3,
                "corrected_Rh3_raw_error": e3,
                "raw_weight_sum": norm["raw_weight_sum"],
                "normalized_sum": norm["Rh0_fraction"] + norm["Rh3_fraction"],
                "Rh0_fraction_percent": 100 * norm["Rh0_fraction"],
                "Rh0_fraction_error_percent": 100 * norm["Rh0_fraction_error"],
                "Rh3_fraction_percent": 100 * norm["Rh3_fraction"],
                "Rh3_fraction_error_percent": 100 * norm["Rh3_fraction_error"],
                "average_Rh_valence": 3 * norm["Rh3_fraction"],
                "average_Rh_valence_error": 3 * norm["Rh3_fraction_error"],
                "label_mode": label_mode,
            }
        )
    return pd.DataFrame(records)


def normalize_two_components(w0: float, e0: float, w3: float, e3: float) -> dict[str, float]:
    total = w0 + w3
    if total == 0 or np.isnan(total):
        return {
            "raw_weight_sum": np.nan,
            "Rh0_fraction": np.nan,
            "Rh0_fraction_error": np.nan,
            "Rh3_fraction": np.nan,
            "Rh3_fraction_error": np.nan,
        }
    f0 = w0 / total
    f3 = w3 / total
    sf0 = math.sqrt(((w3 / total**2) * e0) ** 2 + ((w0 / total**2) * e3) ** 2)
    sf3 = math.sqrt(((w0 / total**2) * e3) ** 2 + ((w3 / total**2) * e0) ** 2)
    return {
        "raw_weight_sum": total,
        "Rh0_fraction": f0,
        "Rh0_fraction_error": sf0,
        "Rh3_fraction": f3,
        "Rh3_fraction_error": sf3,
    }


def add_lcf_metrics(result: SampleResult, lcf_config: dict[str, Any] | None = None) -> None:
    """Populate result metadata and lightweight metrics for discovered LCF files."""
    metadata = collect_lcf_metadata(result, lcf_config)
    if not metadata["summaries"] and not metadata["sequence_rows"]:
        return

    result.metadata[LCF_METADATA_KEY] = metadata
    if metadata["summaries"]:
        result.metrics.append(Metric("lcf_files", len(metadata["summaries"])))
        rfactors = _finite_values(row.get("rfactor") for row in metadata["summaries"])
        if rfactors:
            result.metrics.append(Metric("lcf_rfactor_min", min(rfactors)))
            result.metrics.append(Metric("lcf_rfactor_max", max(rfactors)))
        valences = _finite_values(row.get("average_Rh_valence") for row in metadata["summaries"])
        if valences:
            result.metrics.append(Metric("lcf_average_Rh_valence_mean", float(np.mean(valences))))
    if metadata["sequence_rows"]:
        result.metrics.append(Metric("lcf_sequence_rows", len(metadata["sequence_rows"])))


def collect_lcf_metadata(result: SampleResult, lcf_config: dict[str, Any] | None = None) -> dict[str, Any]:
    config = lcf_config or {}
    label_mode = _label_mode(config)
    summaries: list[dict[str, Any]] = []
    sequence_rows: list[dict[str, Any]] = []

    for path in result.sample.files.get("lcf", []):
        try:
            summary, _spectra = read_lcf_file(path, label_mode)
            summary["sample"] = result.sample.name
            summaries.append(_json_ready(summary))
        except Exception as exc:
            result.warnings.append(f"LCF file skipped for {Path(path).name}: {exc}")

    for path in result.sample.files.get("lcf_sequence", []):
        try:
            frame = read_lcf_sequence_file(path, label_mode)
            if not frame.empty:
                frame.insert(0, "sample", result.sample.name)
                sequence_rows.extend(_json_ready(row) for row in frame.to_dict(orient="records"))
        except Exception as exc:
            result.warnings.append(f"LCF sequence skipped for {Path(path).name}: {exc}")

    return {
        "label_mode": label_mode,
        "summaries": summaries,
        "sequence_rows": sequence_rows,
    }


def write_lcf_outputs(
    result: SampleResult,
    output_root: str | Path,
    lcf_config: dict[str, Any] | None = None,
    plot_config: dict[str, Any] | None = None,
) -> list[Path]:
    """Write LCF summary tables, overlay figures, and optional corrected headers."""
    config = lcf_config or {}
    if not bool(config.get("enabled", True)):
        return []
    label_mode = _label_mode(config)
    output_dir = Path(output_root)
    table_dir = output_dir / "tables"
    figure_dir = output_dir / "figures"
    fixed_dir = output_dir / "lcf_corrected"
    table_dir.mkdir(parents=True, exist_ok=True)
    figure_dir.mkdir(parents=True, exist_ok=True)

    if LCF_METADATA_KEY not in result.metadata:
        result.metadata[LCF_METADATA_KEY] = collect_lcf_metadata(result, config)
    metadata = result.metadata.get(LCF_METADATA_KEY, {})

    written: list[Path] = []
    sample_stem = safe_filename(result.sample.name)
    summaries = metadata.get("summaries", [])
    sequence_rows = metadata.get("sequence_rows", [])

    if summaries:
        summary_path = table_dir / f"{sample_stem}_lcf_summary.csv"
        pd.DataFrame(summaries).to_csv(summary_path, index=False)
        written.append(summary_path)
        fraction_plot = _write_lcf_fraction_figure(result, summaries, figure_dir, plot_config or {})
        if fraction_plot is not None:
            written.append(fraction_plot)

    if sequence_rows:
        sequence_path = table_dir / f"{sample_stem}_lcf_sequence.csv"
        pd.DataFrame(sequence_rows).to_csv(sequence_path, index=False)
        written.append(sequence_path)

    for path in result.sample.files.get("lcf", []):
        try:
            summary, spectra = read_lcf_file(path, label_mode)
            summary["sample"] = result.sample.name
            overlay = _write_lcf_overlay(result, Path(path), summary, spectra, figure_dir, plot_config or {})
            if overlay is not None:
                written.append(overlay)
            if bool(config.get("fix_headers", False)):
                written.append(write_corrected_lcf_header(path, fixed_dir, label_mode))
        except Exception as exc:
            result.warnings.append(f"LCF output skipped for {Path(path).name}: {exc}")

    result.artifacts.extend(written)
    return written


def write_corrected_lcf_header(path: str | Path, output_dir: str | Path, label_mode: str = "original") -> Path:
    """Write a copy of a ``.lcf`` file with normalized component header weights."""
    source = Path(path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = source.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True)

    entries: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        match = COMPONENT_RE.match(line.rstrip("\n"))
        if match:
            entries.append(
                {
                    "index": index,
                    "name": match.group(1).strip(),
                    "weight": float(match.group(2)),
                    "error": float(match.group(3)),
                    "e0": float(match.group(4)),
                    "e0_error": float(match.group(5)),
                }
            )

    if entries:
        normalized = _normalize_components(
            [
                LCFComponent(
                    name=entry["name"],
                    weight=entry["weight"],
                    error=entry["error"],
                    e0=entry["e0"],
                    e0_error=entry["e0_error"],
                )
                for entry in entries
            ]
        )
        for entry in entries:
            values = normalized.get(entry["name"], {})
            fraction = float(values.get("fraction", np.nan))
            error = float(values.get("fraction_error", np.nan))
            name = _corrected_component_name(entry["name"], label_mode)
            lines[entry["index"]] = (
                f"# . {name:<20s} {fraction:.6f} ({error:.6f}) "
                f"{entry['e0']:.3f} ({entry['e0_error']:.3f})\n"
            )

        for index, line in enumerate(lines):
            match = SUM_RE.match(line.rstrip("\n"))
            if match:
                lines[index] = f"{match.group(1)}1.000{match.group(3)}\n"
                break

    out_path = out_dir / source.name
    out_path.write_text("".join(lines), encoding="utf-8")
    return out_path


def infer_data_point(name: str) -> int | None:
    match = DATA_POINT_RE.search(str(name))
    return int(match.group(1)) if match else None


def _component_summary(components: list[LCFComponent], label_mode: str) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "component_count": len(components),
        "raw_weight_sum": np.nan,
        "normalized_sum": np.nan,
    }
    normalized = _normalize_components(components)
    if normalized:
        summary["raw_weight_sum"] = sum(component.weight for component in components)
        summary["normalized_sum"] = sum(values["fraction"] for values in normalized.values())

    for component in components:
        key = safe_filename(component.name)
        values = normalized.get(component.name, {})
        summary[f"{key}_weight"] = component.weight
        summary[f"{key}_error"] = component.error
        summary[f"{key}_fraction_percent"] = 100 * float(values.get("fraction", np.nan))
        summary[f"{key}_fraction_error_percent"] = 100 * float(values.get("fraction_error", np.nan))
        summary[f"{key}_e0"] = component.e0
        summary[f"{key}_e0_error"] = component.e0_error

    _add_rh_summary(summary, components, normalized, label_mode)
    return summary


def _normalize_components(components: list[LCFComponent]) -> dict[str, dict[str, float]]:
    weights = np.array([component.weight for component in components], dtype=float)
    errors = np.array([component.error for component in components], dtype=float)
    total = float(np.nansum(weights))
    if not components or not np.isfinite(total) or total == 0:
        return {}

    normalized: dict[str, dict[str, float]] = {}
    for index, component in enumerate(components):
        weight = float(weights[index])
        fraction = weight / total
        variance = ((total - weight) / total**2 * float(errors[index])) ** 2
        for other_index, other_error in enumerate(errors):
            if other_index == index:
                continue
            variance += ((weight / total**2) * float(other_error)) ** 2
        normalized[component.name] = {
            "fraction": fraction,
            "fraction_error": math.sqrt(variance),
        }
    return normalized


def _add_rh_summary(
    summary: dict[str, Any],
    components: list[LCFComponent],
    normalized: dict[str, dict[str, float]],
    label_mode: str,
) -> None:
    by_key = {normalize_name(component.name): component for component in components}
    foil = by_key.get("rhfoil")
    oxide = by_key.get("rh2o3")
    if foil is None or oxide is None:
        return

    rh0 = oxide if label_mode == "swapped" else foil
    rh3 = foil if label_mode == "swapped" else oxide
    rh0_norm = normalized.get(rh0.name, {})
    rh3_norm = normalized.get(rh3.name, {})
    summary.update(
        {
            "Rh0_component": rh0.name,
            "Rh3_component": rh3.name,
            "Rh0_fraction_percent": 100 * float(rh0_norm.get("fraction", np.nan)),
            "Rh0_fraction_error_percent": 100 * float(rh0_norm.get("fraction_error", np.nan)),
            "Rh3_fraction_percent": 100 * float(rh3_norm.get("fraction", np.nan)),
            "Rh3_fraction_error_percent": 100 * float(rh3_norm.get("fraction_error", np.nan)),
            "average_Rh_valence": 3 * float(rh3_norm.get("fraction", np.nan)),
            "average_Rh_valence_error": 3 * float(rh3_norm.get("fraction_error", np.nan)),
        }
    )


def _add_component_fit_delta(
    summary: dict[str, Any],
    spectra: pd.DataFrame,
    components: list[LCFComponent],
) -> None:
    fit_col = _find_column(spectra, ("fit",))
    if fit_col is None:
        return
    component_columns = [component.name for component in components if component.name in spectra.columns]
    if not component_columns:
        return
    numeric = spectra[[fit_col, *component_columns]].apply(pd.to_numeric, errors="coerce")
    delta = numeric[component_columns].sum(axis=1) - numeric[fit_col]
    if delta.notna().any():
        summary["max_component_sum_minus_fit"] = float(np.nanmax(np.abs(delta)))


def _write_lcf_overlay(
    result: SampleResult,
    path: Path,
    summary: dict[str, Any],
    spectra: pd.DataFrame,
    output_dir: Path,
    plot_config: dict[str, Any],
) -> Path | None:
    if spectra.empty:
        return None
    energy_col = _find_column(spectra, ("energy",))
    data_col = _find_column(spectra, ("data",))
    fit_col = _find_column(spectra, ("fit",))
    if energy_col is None or data_col is None or fit_col is None:
        result.warnings.append(f"LCF overlay skipped for {path.name}: missing energy/data/fit columns")
        return None

    frame = spectra.copy()
    fit_min = summary.get("fit_E_min")
    fit_max = summary.get("fit_E_max")
    if _is_finite_number(fit_min) and _is_finite_number(fit_max):
        frame = frame[(frame[energy_col] >= float(fit_min)) & (frame[energy_col] <= float(fit_max))]
    numeric = frame.apply(pd.to_numeric, errors="coerce")
    if numeric[energy_col].notna().sum() < 2:
        return None

    figure, axis = plt.subplots(figsize=_lcf_figure_size(plot_config))
    axis.plot(
        numeric[energy_col],
        numeric[data_col],
        linestyle="None",
        marker="o",
        markersize=3.5,
        markerfacecolor="none",
        markeredgecolor=style.DATA_COLOR,
        label="Data",
    )
    axis.plot(
        numeric[energy_col],
        numeric[fit_col],
        linestyle="-",
        linewidth=1.8,
        color=style.FIT_COLOR,
        label="LCF fit",
    )
    skipped = {energy_col, data_col, fit_col, "source_file", "data_point"}
    for column in [column for column in frame.columns if column not in skipped][:6]:
        values = numeric[column] if column in numeric.columns else pd.Series(dtype=float)
        if values.notna().sum() >= 2:
            axis.plot(numeric[energy_col], values, linewidth=1.0, linestyle="--", color=style.RESIDUAL_COLOR, alpha=0.75, label=str(column))

    axis.set_xlabel("Energy (eV)")
    axis.set_ylabel("Normalized absorption")
    title = f"{result.sample.name} LCF: {path.stem}"
    if _is_finite_number(summary.get("rfactor")):
        title += f" (R-factor {float(summary['rfactor']):.4g})"
    axis.set_title(title)
    axis.grid(True, alpha=0.22)
    axis.legend(frameon=False, fontsize=8, ncols=2)
    figure.tight_layout()

    out_path = output_dir / f"{safe_filename(result.sample.name)}_{safe_filename(path.stem)}_LCF_overlay.png"
    figure.savefig(out_path, dpi=int(plot_config.get("dpi", 600)), bbox_inches="tight")
    plt.close(figure)
    return out_path


def _write_lcf_fraction_figure(
    result: SampleResult,
    summaries: list[dict[str, Any]],
    output_dir: Path,
    plot_config: dict[str, Any],
) -> Path | None:
    rows = [
        row
        for row in summaries
        if _is_finite_number(row.get("Rh0_fraction_percent")) and _is_finite_number(row.get("Rh3_fraction_percent"))
    ]
    if not rows:
        return None
    frame = pd.DataFrame(rows).copy()
    if "data_point" in frame and frame["data_point"].notna().any():
        x = pd.to_numeric(frame["data_point"], errors="coerce")
        x_label = "Data point"
    else:
        x = pd.Series(range(1, len(frame) + 1))
        x_label = "LCF file index"
    order = np.argsort(x.fillna(np.inf).to_numpy(dtype=float))
    frame = frame.iloc[order]
    x = x.iloc[order]

    figure, axis = plt.subplots(figsize=_lcf_figure_size(plot_config))
    axis.errorbar(
        x,
        pd.to_numeric(frame["Rh0_fraction_percent"], errors="coerce"),
        yerr=pd.to_numeric(frame.get("Rh0_fraction_error_percent"), errors="coerce"),
        marker="o",
        markerfacecolor="none",
        markeredgecolor=style.DATA_COLOR,
        color=style.DATA_COLOR,
        linewidth=1.8,
        capsize=3,
        label="Rh0",
    )
    axis.errorbar(
        x,
        pd.to_numeric(frame["Rh3_fraction_percent"], errors="coerce"),
        yerr=pd.to_numeric(frame.get("Rh3_fraction_error_percent"), errors="coerce"),
        marker="s",
        markerfacecolor="none",
        markeredgecolor=style.FIT_COLOR,
        color=style.FIT_COLOR,
        linewidth=1.8,
        capsize=3,
        label="Rh3+",
    )
    axis.set_ylim(0, 100)
    axis.set_xlabel(x_label)
    axis.set_ylabel("LCF fraction, normalized to sum = 1 (%)")
    axis.set_title(f"{result.sample.name} LCF Rh valence fractions")
    axis.grid(True, alpha=0.25)
    axis.legend(frameon=False)
    figure.tight_layout()
    out_path = output_dir / f"{safe_filename(result.sample.name)}_LCF_Rh0_Rh3_fraction.png"
    figure.savefig(out_path, dpi=int(plot_config.get("dpi", 600)), bbox_inches="tight")
    plt.close(figure)
    return out_path


def _is_lcf_column_header(columns: list[str]) -> bool:
    if len(columns) < 3:
        return False
    return normalize_name(columns[0]) in {"energy", "e"} and any(normalize_name(col) == "fit" for col in columns)


def _find_column(frame: pd.DataFrame, names: tuple[str, ...]) -> str | None:
    wanted = {normalize_name(name) for name in names}
    for column in frame.columns:
        if normalize_name(str(column)) in wanted:
            return str(column)
    return None


def _label_mode(config: dict[str, Any]) -> str:
    value = str(config.get("label_mode", "original")).strip().lower()
    return value if value in {"original", "swapped"} else "original"


def _corrected_component_name(name: str, label_mode: str) -> str:
    if label_mode != "swapped":
        return name
    key = normalize_name(name)
    if key == "rhfoil":
        return "Rh2O3"
    if key == "rh2o3":
        return "Rh_foil"
    return name


def _float_or_nan(value: Any) -> float:
    try:
        return float(value)
    except Exception:
        return np.nan


def _finite_values(values: Any) -> list[float]:
    finite: list[float] = []
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if np.isfinite(number):
            finite.append(number)
    return finite


def _json_ready(row: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, (np.integer,)):
            clean[key] = int(value)
        elif isinstance(value, (np.floating,)):
            clean[key] = float(value)
        elif pd.isna(value):
            clean[key] = None
        else:
            clean[key] = value
    return clean


def _is_finite_number(value: Any) -> bool:
    try:
        return bool(np.isfinite(float(value)))
    except (TypeError, ValueError):
        return False


def _lcf_figure_size(plot_config: dict[str, Any]) -> tuple[float, float]:
    return (
        float(plot_config.get("lcf_figure_width", plot_config.get("figure_width", 7.2))),
        float(plot_config.get("lcf_figure_height", 4.8)),
    )
