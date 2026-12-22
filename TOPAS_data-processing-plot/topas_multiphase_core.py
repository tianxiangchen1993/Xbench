#!/usr/bin/env python
"""
topas_multiphase_core.py

Core utilities for:
1) parsing a TOPAS .inp file and detecting multiple str / phase_name blocks;
2) generating a patched .inp with one Create_hklm_d_Th2_Ip_file(...) output per phase;
3) loading X/Yobs and Yobs/Ycalc/Difference files;
4) loading phase-specific HKL reflection lists;
5) exporting cleaned CSV files;
6) producing OriginPro-compatible import bundles and live OriginPro automation;
7) producing a multi-phase Rietveld-style plot.

The code is designed for TOPAS refinements whose experimental x-axis may be
2theta, d-spacing, or another pk_xo-defined coordinate. The supplied Li100
fixtures include both XRD (2theta) and ND (d-spacing) inputs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import topas_origin_compat as _compat


@dataclass
class PhaseInfo:
    index: int
    name: str
    space_group: str
    str_line: int
    phase_name_line: int
    hkl_filename: str = ""

    @property
    def slug(self) -> str:
        s = re.sub(r"[^A-Za-z0-9]+", "_", self.name).strip("_")
        return s or f"Phase_{self.index:02d}"


@dataclass(frozen=True, slots=True)
class OriginProDataset:
    sample_name: str
    profile: pd.DataFrame
    reflections: pd.DataFrame
    axis_kind: str = "x"


@dataclass(frozen=True, slots=True)
class PhaseHklDeclaration:
    phase_index: int
    phase_name: str
    filename: str
    line_number: int


@dataclass(frozen=True, slots=True)
class PhaseHklIssue:
    phase_index: int
    phase_name: str
    code: str
    line_number: int


@dataclass(frozen=True, slots=True)
class PhaseHklParseResult:
    declarations: tuple[PhaseHklDeclaration, ...]
    issues: tuple[PhaseHklIssue, ...]


def _read_text(path: str | Path) -> str:
    p = Path(path)
    return p.read_text(encoding="utf-8", errors="replace")


def _is_active_topas_line(line: str) -> bool:
    return not line.lstrip().startswith("'")


def _declared_filename(raw: str) -> str:
    return raw.strip().strip('"').strip("'").strip()


def detect_axis_kind(inp_path: str | Path, method: str | None = None) -> str:
    """Return ``d-spacing``, ``2theta``, or ``x`` from INP and method clues.

    TOPAS XRD files commonly use ``xdd`` without spelling out ``2theta``;
    neutron files must therefore be checked for their explicit d-spacing
    declaration before the XRD fallback is applied.
    """
    text = _read_text(inp_path).lower()
    if "x-axis is already d-spacing" in text or "x axis is already d-spacing" in text:
        return "d-spacing"
    if "d_spacing" in text and "pk_xo" in text:
        return "d-spacing"
    if "2theta" in text or "two theta" in text:
        return "2theta"
    method_name = str(method or "").upper()
    if method_name == "ND":
        return "d-spacing"
    if method_name == "XRD":
        return "2theta"
    if re.search(r"(?m)^\s*xdd\b", text) or "for xdds" in text:
        return "d-spacing" if "neutron_data" in text else "2theta"
    return "x"


def _structure_starts(lines: list[str]) -> list[int]:
    return [
        index
        for index, line in enumerate(lines)
        if _is_active_topas_line(line)
        and re.fullmatch(r"str", line.strip(), flags=re.IGNORECASE)
    ]


def _parse_phase_block(
    lines: list[str], start: int, end: int, index: int
) -> tuple[PhaseInfo, int | None]:
    name = f"Phase_{index:02d}"
    space_group = ""
    phase_name_line = start
    last_site = None

    for line_index in range(start + 1, end):
        stripped = lines[line_index].strip()
        if stripped.startswith("'"):
            continue

        match = re.match(r'phase_name\s+"([^"]+)"', stripped, flags=re.IGNORECASE)
        if match:
            name = match.group(1).strip()
            phase_name_line = line_index

        match = re.match(r'space_group\s+"([^"]+)"', stripped, flags=re.IGNORECASE)
        if match:
            space_group = match.group(1).strip()

        if re.match(r"site\b", stripped, flags=re.IGNORECASE):
            last_site = line_index

    return (
        PhaseInfo(
            index=index,
            name=name,
            space_group=space_group,
            str_line=start + 1,
            phase_name_line=phase_name_line + 1,
        ),
        last_site,
    )


def parse_inp_phases(inp_path: str | Path) -> list[PhaseInfo]:
    """Parse TOPAS str blocks and read phase_name / space_group."""
    lines = _read_text(inp_path).splitlines()

    starts = _structure_starts(lines)
    return [
        _parse_phase_block(
            lines,
            start,
            starts[index] if index < len(starts) else len(lines),
            index,
        )[0]
        for index, start in enumerate(starts, start=1)
    ]


def parse_declared_output_files(inp_path: str | Path) -> dict[str, str]:
    """
    Extract existing output declarations from INP.

    Returns keys:
      x_yobs
      fit
      generic_hkl
    """
    lines = _read_text(inp_path).splitlines()
    patterns = {
        "x_yobs": r"Out_X_Yobs(?:_Ycalc)?\s*\(\s*([^)]+?)\s*\)",
        "fit": r"Out_Yobs_Ycalc_and_Difference\s*\(\s*([^)]+?)\s*\)",
        "generic_hkl": r"Create_hklm_d_Th2_Ip_file\s*\(\s*([^)]+?)\s*\)",
    }
    out: dict[str, str] = {}
    for key, pat in patterns.items():
        for line in lines:
            if not _is_active_topas_line(line):
                continue
            m = re.search(pat, line, flags=re.IGNORECASE)
            if m:
                out[key] = _declared_filename(m.group(1))
                break
    return out


def parse_phase_hkl_declarations(inp_path: str | Path) -> PhaseHklParseResult:
    lines = _read_text(inp_path).splitlines()
    starts = _structure_starts(lines)
    declarations: list[PhaseHklDeclaration] = []
    issues: list[PhaseHklIssue] = []

    for idx, start in enumerate(starts, start=1):
        end = starts[idx] if idx < len(starts) else len(lines)
        phase, _ = _parse_phase_block(lines, start, end, idx)
        phase_declarations: list[PhaseHklDeclaration] = []

        for line_index in range(start + 1, end):
            line = lines[line_index]
            if not _is_active_topas_line(line):
                continue
            match = re.search(
                r"Create_hklm_d_Th2_Ip_file\s*\(\s*([^)]+?)\s*\)",
                line,
                flags=re.IGNORECASE,
            )
            if match:
                phase_declarations.append(
                    PhaseHklDeclaration(
                        phase_index=idx,
                        phase_name=phase.name,
                        filename=_declared_filename(match.group(1)),
                        line_number=line_index + 1,
                    )
                )

        declarations.extend(phase_declarations)
        if not phase_declarations:
            issues.append(
                PhaseHklIssue(
                    phase_index=idx,
                    phase_name=phase.name,
                    code="missing_hkl_declaration",
                    line_number=phase.str_line,
                )
            )
        elif len(phase_declarations) > 1:
            issues.append(
                PhaseHklIssue(
                    phase_index=idx,
                    phase_name=phase.name,
                    code="duplicate_hkl_declaration",
                    line_number=phase_declarations[1].line_number,
                )
            )

    return PhaseHklParseResult(tuple(declarations), tuple(issues))


def build_phase_hkl_filename(inp_path: str | Path, phase: PhaseInfo) -> str:
    stem = Path(inp_path).stem
    return f"{stem}__P{phase.index:02d}_{phase.slug}_hklm_d_Th2_Ip.txt"


def patch_inp_for_multiphase_hkl(
    inp_path: str | Path,
    output_path: str | Path | None = None,
) -> tuple[Path, list[PhaseInfo]]:
    """
    Create a copy of the INP in which every str phase gets its own HKL export.

    Existing Create_hklm_d_Th2_Ip_file(...) lines are removed first, so a
    legacy single-phase export at the end does not duplicate the final phase.

    The phase-specific export is inserted immediately after the last site line
    within each str block (or just before the next str/output section if no
    site line is found).
    """
    src = Path(inp_path)
    original_lines = _read_text(src).splitlines()

    # Remove pre-existing generic HKL export lines.
    lines = [
        ln for ln in original_lines
        if not (
            _is_active_topas_line(ln)
            and re.search(r"\bCreate_hklm_d_Th2_Ip_file\s*\(", ln, flags=re.IGNORECASE)
        )
    ]

    str_starts = _structure_starts(lines)

    if not str_starts:
        raise ValueError("No active TOPAS 'str' blocks were found in the INP file.")

    phases: list[PhaseInfo] = []

    # First collect phase metadata and insertion locations.
    inserts: list[tuple[int, str]] = []
    for idx, start in enumerate(str_starts, start=1):
        end = str_starts[idx] if idx < len(str_starts) else len(lines)

        # For the final phase, stop before global profile output commands if present.
        if idx == len(str_starts):
            for j in range(start + 1, len(lines)):
                if re.search(
                    r"\bOut_(?:X_Yobs|Yobs_Ycalc_and_Difference)\s*\(",
                    lines[j],
                    flags=re.IGNORECASE,
                ) and _is_active_topas_line(lines[j]):
                    end = j
                    break

        phase, last_site = _parse_phase_block(lines, start, end, idx)
        phase.hkl_filename = build_phase_hkl_filename(src, phase)
        phases.append(phase)

        insertion_at = (last_site + 1) if last_site is not None else end
        macro_line = f"\tCreate_hklm_d_Th2_Ip_file({phase.hkl_filename})"
        inserts.append((insertion_at, macro_line))

    # Insert from bottom to top so indices remain valid.
    for insertion_at, macro_line in sorted(inserts, reverse=True):
        lines.insert(insertion_at, "")
        lines.insert(insertion_at + 1, macro_line)

    if output_path is None:
        output_path = src.with_name(src.stem + "_multiphase_hkl.inp")
    out = Path(output_path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    manifest = out.with_suffix(".phases.json")
    manifest.write_text(
        json.dumps(
            {
                "source_inp": str(src),
                "patched_inp": str(out),
                "axis_kind": detect_axis_kind(src),
                "phases": [asdict(p) | {"slug": p.slug} for p in phases],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return out, phases


def _load_numeric(path: str | Path, min_cols: int) -> np.ndarray:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Input file not found: {p}")
    if not p.is_file():
        raise ValueError(f"Input path is not a file: {p}")
    arr = np.loadtxt(p, comments=["#", "'"])
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.shape[1] < min_cols:
        raise ValueError(
            f"{p.name}: expected at least {min_cols} numeric columns, got {arr.shape[1]}."
        )
    return arr


def load_profile(
    xy_file: str | Path,
    fit_file: str | Path,
    yobs_tolerance: float = 1e-8,
) -> pd.DataFrame:
    """
    Load:
      XY file:  X, Yobs
      FIT file: Yobs, Ycalc, Difference

    Returns exactly: x, Yobs, Ycalc, Ydiff
    """
    xy = _load_numeric(xy_file, 2)
    fit = _load_numeric(fit_file, 3)

    if len(xy) != len(fit):
        raise ValueError(
            f"Row mismatch: {Path(xy_file).name} has {len(xy)} rows, "
            f"but {Path(fit_file).name} has {len(fit)} rows."
        )

    delta = np.nanmax(np.abs(xy[:, 1] - fit[:, 0]))
    if delta > yobs_tolerance:
        raise ValueError(
            "Yobs mismatch between XY and FIT files: "
            f"max |Yobs_xy - Yobs_fit| = {delta:.6g}"
        )

    calc_diff_error = np.nanmax(np.abs((fit[:, 0] - fit[:, 1]) - fit[:, 2]))
    # Allow formatted text rounding but keep the value available to caller.
    df = pd.DataFrame(
        {
            "x": xy[:, 0],
            "Yobs": fit[:, 0],
            "Ycalc": fit[:, 1],
            "Ydiff": fit[:, 2],
        }
    )
    df.attrs["max_yobs_crossfile_error"] = float(delta)
    df.attrs["max_ydiff_identity_error"] = float(calc_diff_error)
    return df


def load_hkl_file(
    hkl_file: str | Path,
    phase: PhaseInfo | str,
    axis_kind: str = "x",
    x_range: tuple[float, float] | None = None,
) -> pd.DataFrame:
    """
    Load a TOPAS Create_hklm_d_Th2_Ip_file output.

    Expected columns:
      h k l multiplicity d Th2 Ip

    Notes:
    - The original TOPAS macro column is retained as '2theta' to match the user's
      requested table header.
    - For d-space refinements using pk_xo, the macro's Th2-like position can be
      numerically identical to d. Therefore plotting uses 'plot_x', selected from
      d or 2theta according to axis_kind and range consistency.
    """
    arr = _load_numeric(hkl_file, 7)
    phase_name = phase.name if isinstance(phase, PhaseInfo) else str(phase)

    df = pd.DataFrame(
        {
            "phase": phase_name,
            "h": arr[:, 0].astype(int),
            "k": arr[:, 1].astype(int),
            "l": arr[:, 2].astype(int),
            "m": arr[:, 3].astype(int),
            "d": arr[:, 4],
            "2theta": arr[:, 5],
            "Ip": arr[:, 6],
        }
    )

    # Choose the correct plotting coordinate.
    if axis_kind == "d-spacing":
        plot_x = df["d"].to_numpy()
        position_source = "d"
    elif axis_kind == "2theta":
        plot_x = df["2theta"].to_numpy()
        position_source = "2theta"
    else:
        # Auto-pick the column with more values inside the experimental x-range.
        if x_range is not None:
            xmin, xmax = sorted(x_range)
            d_count = int(((df["d"] >= xmin) & (df["d"] <= xmax)).sum())
            t_count = int(((df["2theta"] >= xmin) & (df["2theta"] <= xmax)).sum())
            if d_count > t_count:
                plot_x = df["d"].to_numpy()
                position_source = "d"
            else:
                plot_x = df["2theta"].to_numpy()
                position_source = "2theta"
        else:
            plot_x = df["2theta"].to_numpy()
            position_source = "2theta"

    df["plot_x"] = plot_x
    df.attrs["position_source"] = position_source
    df.attrs["source_file"] = str(Path(hkl_file))

    if x_range is not None:
        xmin, xmax = sorted(x_range)
        df = df[(df["plot_x"] >= xmin) & (df["plot_x"] <= xmax)].copy()

    return df.reset_index(drop=True)


def discover_phase_hkl_files(
    folder: str | Path,
    inp_path: str | Path,
    phases: Iterable[PhaseInfo],
) -> dict[str, Path]:
    """
    Discover phase-specific HKL output files generated by the patched INP.

    The lookup now handles three common layouts:
    1. patched INP files that generate ``__Pxx_phase_hklm_d_Th2_Ip.txt`` names;
    2. phase-specific declarations in the INP itself (or a sibling ``*_phase_hkl.inp``);
    3. the legacy single-file export, where one generic file is assigned to the last phase.
    """
    folder = Path(folder)
    phases = list(phases)
    found: dict[str, Path] = {}

    def resolve_declared_candidate(filename: str | Path) -> Path | None:
        candidate = Path(filename)
        if candidate.is_absolute():
            return candidate if candidate.exists() else None
        resolved = (folder / candidate).resolve()
        return resolved if resolved.exists() else None

    for p in phases:
        expected = folder / build_phase_hkl_filename(inp_path, p)
        if expected.exists():
            found[p.name] = expected

    if len(found) == len(phases):
        return found

    candidate_inputs = [Path(inp_path)]
    if Path(inp_path).exists():
        candidate_inputs.extend(sorted(folder.glob("*.inp")))

    best_declared: dict[str, Path] = {}
    best_declared_count = -1
    for source in candidate_inputs:
        if not source.exists():
            continue
        try:
            parsed = parse_phase_hkl_declarations(source)
        except Exception:
            continue
        source_found: dict[str, Path] = {}
        for declaration in parsed.declarations:
            phase = next((p for p in phases if p.name == declaration.phase_name), None)
            if phase is None:
                continue
            candidate = resolve_declared_candidate(declaration.filename)
            if candidate is not None:
                source_found[phase.name] = candidate
        if len(source_found) > best_declared_count:
            best_declared = source_found
            best_declared_count = len(source_found)

    if best_declared:
        found.update(best_declared)

    if len(found) == len(phases):
        return found

    # Flexible Pxx discovery if the source stem changed after patching.
    txts = sorted(folder.glob("*_hklm_d_Th2_Ip.txt"))
    for p in phases:
        if p.name in found:
            continue
        candidates = [
            f for f in txts
            if re.search(rf"__P{p.index:02d}_", f.name, flags=re.IGNORECASE)
        ]
        if candidates:
            found[p.name] = min(candidates)

    if len(found) == len(phases):
        return found

    # Fallback: when the folder only contains one HKL file per phase, use the phase order.
    if len(phases) > 0 and len(txts) >= len(phases):
        unmatched = [p for p in phases if p.name not in found]
        if len(unmatched) == len(phases) - len(found):
            for phase, entry in zip(unmatched, txts[len(found):len(found) + len(unmatched)]):
                found[phase.name] = entry

    if len(found) == len(phases):
        return found

    # Legacy fallback: only associate a generic file with the final phase.
    if phases and phases[-1].name not in found:
        generic_candidates = [
            f for f in txts
            if "__P" not in f.name
        ]
        if len(generic_candidates) == 1:
            found[phases[-1].name] = generic_candidates[0]

    return found


def build_reflection_table(
    phases: Iterable[PhaseInfo],
    hkl_files: dict[str, str | Path],
    profile: pd.DataFrame,
    axis_kind: str,
) -> pd.DataFrame:
    x_range = (float(profile["x"].min()), float(profile["x"].max()))
    frames: list[pd.DataFrame] = []

    for p in phases:
        path = hkl_files.get(p.name)
        if not path:
            continue
        hkl = load_hkl_file(path, p, axis_kind=axis_kind, x_range=x_range)
        hkl.insert(0, "phase_index", p.index)
        hkl["space_group"] = p.space_group
        frames.append(hkl)

    if not frames:
        return pd.DataFrame(
            columns=[
                "phase_index", "phase", "space_group",
                "2theta", "h", "k", "l", "m", "d", "Ip", "plot_x"
            ]
        )

    out = pd.concat(frames, ignore_index=True)
    out = out.sort_values(["phase_index", "plot_x", "h", "k", "l"]).reset_index(drop=True)
    return out


def build_combined_requested_table(
    profile: pd.DataFrame,
    reflections: pd.DataFrame,
) -> pd.DataFrame:
    """
    Build a long combined table whose first eight headers are exactly:
      x, Yobs, Ycalc, Ydiff, 2theta, h, k, l

    Extra columns preserve phase identity and row type.

    Profile rows have blank reflection columns.
    Reflection rows have Yobs/Ycalc/Ydiff interpolated at the reflection plot_x.
    """
    profile_part = profile.copy()
    for c in ["2theta", "h", "k", "l"]:
        profile_part[c] = np.nan
    profile_part["phase"] = ""
    profile_part["row_type"] = "profile"
    profile_part["plot_x"] = profile_part["x"]
    profile_part["d"] = np.nan
    profile_part["m"] = np.nan
    profile_part["Ip"] = np.nan

    if reflections.empty:
        out = profile_part
    else:
        xp = profile["x"].to_numpy()
        yp_obs = profile["Yobs"].to_numpy()
        yp_calc = profile["Ycalc"].to_numpy()
        yp_diff = profile["Ydiff"].to_numpy()

        order = np.argsort(xp)
        xp_s = xp[order]
        yobs_s = yp_obs[order]
        ycalc_s = yp_calc[order]
        ydiff_s = yp_diff[order]

        rx = reflections["plot_x"].to_numpy()
        reflection_part = pd.DataFrame(
            {
                "x": rx,
                "Yobs": np.interp(rx, xp_s, yobs_s),
                "Ycalc": np.interp(rx, xp_s, ycalc_s),
                "Ydiff": np.interp(rx, xp_s, ydiff_s),
                "2theta": reflections["2theta"].to_numpy(),
                "h": reflections["h"].to_numpy(),
                "k": reflections["k"].to_numpy(),
                "l": reflections["l"].to_numpy(),
                "phase": reflections["phase"].to_numpy(),
                "row_type": "reflection",
                "plot_x": rx,
                "d": reflections["d"].to_numpy(),
                "m": reflections["m"].to_numpy(),
                "Ip": reflections["Ip"].to_numpy(),
            }
        )
        out = pd.concat([profile_part, reflection_part], ignore_index=True)

    first = ["x", "Yobs", "Ycalc", "Ydiff", "2theta", "h", "k", "l"]
    rest = [c for c in out.columns if c not in first]
    return out[first + rest]


def build_phase_wide_table(
    profile: pd.DataFrame,
    reflections: pd.DataFrame,
) -> pd.DataFrame:
    """Build a CSV-friendly wide table with one hkl column group per phase."""
    base = profile[["x", "Yobs", "Ycalc", "Ydiff"]].reset_index(drop=True)
    phases = list(dict.fromkeys(reflections.get("phase", pd.Series(dtype=str)).dropna()))
    row_count = max([len(base)] + [int((reflections["phase"] == phase).sum()) for phase in phases], default=0)
    out = base.reindex(range(row_count)).copy()
    for phase in phases:
        frame = reflections.loc[reflections["phase"] == phase, ["2theta", "h", "k", "l"]].reset_index(drop=True)
        for column in ["2theta", "h", "k", "l"]:
            out[f"{column} ({phase})"] = frame[column].reindex(range(row_count)).to_numpy()
    return out


def export_cleaned_data(
    output_dir: str | Path,
    base_name: str,
    profile: pd.DataFrame,
    reflections: pd.DataFrame,
) -> dict[str, Path]:
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)

    profile_path = outdir / f"{base_name}_profile.csv"
    refl_path = outdir / f"{base_name}_reflections.csv"
    combined_path = outdir / f"{base_name}_cleaned_all.csv"
    wide_path = outdir / f"{base_name}_merged.csv"

    profile[["x", "Yobs", "Ycalc", "Ydiff"]].to_csv(profile_path, index=False)

    refl_cols = [
        "phase_index", "phase", "space_group",
        "2theta", "h", "k", "l", "m", "d", "Ip", "plot_x"
    ]
    reflections.reindex(columns=refl_cols).to_csv(refl_path, index=False)

    combined = build_combined_requested_table(profile, reflections)
    combined.to_csv(combined_path, index=False)
    build_phase_wide_table(profile, reflections).to_csv(wide_path, index=False)

    return {
        "profile": profile_path,
        "reflections": refl_path,
        "combined": combined_path,
        "merged": wide_path,
    }


def export_excel_workbook(
    output_path: str | Path,
    profile: pd.DataFrame,
    reflections: pd.DataFrame,
    origin_ready: bool = False,
) -> Path:
    """Write profile, one sheet per phase, and a phase-grouped summary workbook."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    profile_cols = ["x", "Yobs", "Ycalc", "Ydiff"]
    reflection_cols = ["2theta", "h", "k", "l"]
    phases = list(dict.fromkeys(reflections.get("phase", pd.Series(dtype=str)).dropna()))
    phase_frames = {
        phase: reflections.loc[reflections["phase"] == phase, reflection_cols].reset_index(drop=True)
        for phase in phases
    }
    row_count = max([len(profile), *(len(frame) for frame in phase_frames.values())], default=0)
    summary = profile[profile_cols].reindex(range(row_count)).copy()
    for phase, frame in phase_frames.items():
        for column in reflection_cols:
            summary[f"{column} ({phase})"] = frame[column].reindex(range(row_count)).to_numpy()

    def sheet_name(value: str, used: set[str]) -> str:
        name = re.sub(r"[\\/*?:\[\]]", "_", value).strip() or "Phase"
        name = name[:31]
        base, index = name, 1
        while name in used:
            suffix = f"_{index}"
            name = f"{base[:31-len(suffix)]}{suffix}"
            index += 1
        used.add(name)
        return name

    used: set[str] = {"All", "Profile"} if origin_ready else set()
    with pd.ExcelWriter(target, engine="openpyxl") as writer:
        if origin_ready:
            summary.to_excel(writer, sheet_name="All", index=False)
        profile[profile_cols].to_excel(writer, sheet_name="Profile", index=False)
        for phase, frame in phase_frames.items():
            frame.to_excel(writer, sheet_name=sheet_name(str(phase), used), index=False)
        if not origin_ready:
            summary.to_excel(writer, sheet_name="All", index=False)
        if origin_ready:
            from openpyxl.styles import Alignment, Font
            from openpyxl.utils import get_column_letter

            for worksheet in writer.book.worksheets:
                worksheet.freeze_panes = "A2"
                worksheet.auto_filter.ref = worksheet.dimensions
                worksheet.row_dimensions[1].height = 32
                for cell in worksheet[1]:
                    cell.font = Font(bold=True)
                    cell.alignment = Alignment(
                        horizontal="center",
                        vertical="center",
                        wrap_text=True,
                    )
                for index, column in enumerate(worksheet.columns, start=1):
                    header = column[0].value
                    width = min(max(len(str(header or "")) + 2, 12), 32)
                    worksheet.column_dimensions[get_column_letter(index)].width = width
    return target


def normalize_originpro_sample_name(base_name: str | None, fallback: str = "TOPAS") -> str:
    """Return a compact sample name suitable for OriginPro worksheets and titles."""
    raw = str(base_name or "").strip()
    if not raw:
        raw = str(fallback or "TOPAS").strip()
    raw = Path(raw).stem if Path(raw).suffix else raw
    for suffix in (
        "_codex_work_errors",
        "_final_errors",
        "_multiphase_hkl",
        "_phase_hkl",
        "_codex_work",
        "_final",
        "_errors",
        "_XRD",
        "_ND",
    ):
        if raw.endswith(suffix):
            return raw[: -len(suffix)] or fallback or "TOPAS"
    return raw or fallback or "TOPAS"


def originpro_mode_tag(axis_kind: str) -> str:
    """Return a stable mode tag for OriginPro export filenames."""
    if str(axis_kind).strip().lower() == "d-spacing":
        return "ND"
    if str(axis_kind).strip().lower() == "2theta":
        return "XRD"
    return "X"


def export_originpro_bundle(
    output_dir: str | Path,
    base_name: str,
    profile: pd.DataFrame,
    reflections: pd.DataFrame,
    axis_kind: str = "x",
) -> dict[str, Path]:
    """Export merged data in formats that OriginPro can import on Windows."""
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    stem = normalize_originpro_sample_name(base_name, fallback="TOPAS")
    mode_tag = originpro_mode_tag(axis_kind)
    bundle_stem = f"{stem}_{mode_tag}"

    merged = build_phase_wide_table(profile, reflections)
    csv_path = outdir / f"{bundle_stem}_OriginPro.csv"
    merged.to_csv(csv_path, index=False, encoding="utf-8-sig", lineterminator="\n")

    xlsx_path = outdir / f"{bundle_stem}_OriginPro.xlsx"
    export_excel_workbook(xlsx_path, profile, reflections, origin_ready=True)

    axis_label = {
        "2theta": "2theta (deg.)",
        "d-spacing": "d spacing (A)",
    }.get(axis_kind, "x")
    guide_path = outdir / f"{bundle_stem}_OriginPro_import.txt"
    guide_text = "\n".join(
        [
            "TOPAS merged data - OriginPro import guide",
            "",
            f"Coordinate axis in column x: {axis_label}",
            f"CSV file: {csv_path.name}",
            f"Excel file: {xlsx_path.name}",
            "",
            "CSV import:",
            "1. In OriginPro choose Data > Import from File > Single ASCII.",
            "2. Select the *_OriginPro.csv file and choose UTF-8 encoding.",
            "3. Use comma as the delimiter and the first row as column names.",
            "4. Set column x as X; Yobs, Ycalc, and Ydiff as Y columns.",
            "5. The remaining 2theta/h/k/l groups are phase reflection data.",
            "",
            "Excel import:",
            "- Import the All worksheet from the *_OriginPro.xlsx file for the merged table.",
            "- Profile and phase-specific worksheets are retained for separate plots.",
            "",
            "The source TOPAS values are not changed by this export.",
        ]
    )
    guide_path.write_text(guide_text + "\n", encoding="utf-8")
    return {
        "originpro_csv": csv_path,
        "originpro_xlsx": xlsx_path,
        "originpro_guide": guide_path,
    }


def export_to_originpro(
    output_dir: str | Path,
    base_name: str,
    profile: pd.DataFrame,
    reflections: pd.DataFrame,
    axis_kind: str = "x",
    sample_name: str = "",
    visible: bool = True,
    datasets: Sequence[OriginProDataset] | None = None,
) -> Path:
    """Launch OriginPro, import the merged data, and build a Rietveld-style graph."""
    op = None
    try:
        import originpro as op  # type: ignore
    except Exception as exc:  # ImportError or DLL/COM issues
        raise RuntimeError(
            "The 'originpro' Python package is not available in this "
            "environment. Install it with 'pip install originpro' and make "
            "sure a licensed OriginPro (2021+) is installed on this Windows "
            "machine, then retry."
        ) from exc

    outdir = Path(output_dir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    stem = str(base_name).strip() or "TOPAS"
    sample_name = normalize_originpro_sample_name(sample_name or base_name, fallback=stem)
    dataset_axis_kinds = {
        str(ds.axis_kind).strip()
        for ds in (datasets or [])
        if ds is not None and str(ds.axis_kind).strip()
    }
    if dataset_axis_kinds:
        dataset_mode_tags = {originpro_mode_tag(kind) for kind in dataset_axis_kinds}
        mode_tag = next(iter(dataset_mode_tags)) if len(dataset_mode_tags) == 1 else "MIXED"
    else:
        mode_tag = originpro_mode_tag(axis_kind)
    opju_path = outdir / f"{sample_name}_{mode_tag}_OriginPro.opju"

    axis_label = {
        "2theta": "2theta (deg.)",
        "d-spacing": "d spacing (Å)",
    }.get(axis_kind, "x")

    base_datasets: list[OriginProDataset] = []
    if datasets is not None:
        base_datasets = [ds for ds in datasets if ds is not None]
    if not base_datasets:
        base_datasets = [
            OriginProDataset(
                sample_name=normalize_originpro_sample_name(sample_name or base_name, fallback=stem),
                profile=profile,
                reflections=reflections,
                axis_kind=axis_kind,
            )
        ]

    _diag = _compat.Diagnostics()

    def _try(msg: str, func):
        # Records the failure as well as printing it, so a run that produced a
        # wrong-looking graph can be explained afterwards from the log file.
        return _diag.attempt(msg, func)

    _license = _compat.license_state(op, _diag)
    print(f"[OriginPro] {_license}")
    _license_warning = _compat.warn_if_demo(_license)
    if _license_warning:
        print(f"[OriginPro WARNING] {_license_warning}")

    def _new_sxrd_graph(name: str):
        # Templates are resolved from THIS user's Origin User Files. The old
        # Absolute template paths are machine-specific, and
        # op.new_graph reports an unresolvable template by returning None
        # rather than raising, so every attempt failed silently.
        templates = _compat.resolve_graph_templates(("SXRD-ftting", "SXRD-refinement"))
        for template in templates:
            graph = _diag.attempt(
                f"new_graph template {template!r}",
                lambda template=template: op.new_graph(lname=name[:63], template=template),
            )
            if graph is not None:
                return graph
        graph = _diag.attempt(
            "new_graph without template",
            lambda: op.new_graph(lname=name[:63]),
        )
        if graph is not None:
            return graph
        raise RuntimeError(
            "Failed to create an OriginPro graph. Templates tried: "
            + ", ".join(templates)
        )

    try:
        op.set_show(visible)
        op.new()

        for index, dataset in enumerate(base_datasets):
            dataset_axis_kind = str(dataset.axis_kind).strip() or axis_kind
            dataset_mode_tag = originpro_mode_tag(dataset_axis_kind)
            dataset_axis_label = {
                "2theta": "2theta (deg.)",
                "d-spacing": "d spacing (Å)",
            }.get(dataset_axis_kind, "x")

            display_name = normalize_originpro_sample_name(dataset.sample_name or base_name, fallback=stem)
            sheet_name = f"{display_name}_{index + 1}" if len(base_datasets) > 1 else display_name
            graph_name = f"{sheet_name}_Rietveld"
            title = dataset.sample_name.strip() or (f"{display_name}_{index + 1}" if len(base_datasets) > 1 else display_name)
            wb = op.new_book("w", lname=f"{sheet_name}_{dataset_mode_tag}"[:63])
            wks = wb[0]
            merged = build_phase_wide_table(dataset.profile, dataset.reflections).reset_index(drop=True)

            y_span_for_hkl = 1.0
            if dataset.profile is not None and not dataset.profile.empty:
                y_values = dataset.profile["Yobs"].to_numpy(dtype=float)
                finite = np.isfinite(y_values)
                if finite.any():
                    y_min = float(np.nanmin(y_values[finite]))
                    y_max = float(np.nanmax(y_values[finite]))
                    y_span_for_hkl = max(y_max - y_min, 1.0)
                    hkl_base = y_min - 0.08 * y_span_for_hkl
                    hkl_height = 0.03 * y_span_for_hkl
                else:
                    hkl_base = 0.0
                    hkl_height = 1.0
            else:
                hkl_base = 0.0
                hkl_height = 1.0

            reflections = dataset.reflections
            merged_for_origin = merged.copy()
            hkl_tick_specs: list[tuple[str, str, str]] = []
            if reflections is not None and not reflections.empty and "plot_x" in reflections.columns:
                # Ticks are emitted as NaN-separated vertical strokes and the
                # columns are named after the phase. Two points per reflection
                # in one polyline drew a sawtooth, and the old x_tick_1 /
                # y_tick_1 names were what the Origin legend showed.
                merged_for_origin, hkl_tick_specs = _compat.add_tick_columns(
                    merged_for_origin,
                    reflections,
                    y_base=hkl_base,
                    tick_height=hkl_height,
                    row_gap=max(hkl_height * 1.6, 0.03 * y_span_for_hkl),
                )

            wks.from_df(merged_for_origin)

            gp = _new_sxrd_graph(graph_name)
            gl = gp[0]
            p_obs = gl.add_plot(wks, coly=1, colx=0, type="scatter")
            p_calc = gl.add_plot(wks, coly=2, colx=0, type="line")
            p_diff = gl.add_plot(wks, coly=3, colx=0, type="line")
            _try("style Yobs plot", lambda: setattr(p_obs, "symbol_kind", 1))
            _try("style Yobs plot size", lambda: setattr(p_obs, "symbol_size", 4))
            _try("color Yobs plot", lambda: setattr(p_obs, "color", "#D57B77"))
            _try("color Ycalc plot", lambda: setattr(p_calc, "color", "#155179"))
            _try("style Ycalc width", lambda: setattr(p_calc, "line_width", 1.3))
            _try("color Ydiff plot", lambda: setattr(p_diff, "color", "#B3B3B3"))
            _try("style Ydiff width", lambda: setattr(p_diff, "line_width", 1.0))
            _try("set x label", lambda: gl.lt_exec(f"label -xb {dataset_axis_label};"))
            _try("set y label", lambda: gl.lt_exec("label -yl Intensity (a.u.);"))
            _try("set graph title", lambda: gl.lt_exec(f"label -s -sa -n title {title};"))
            _try("show legend", lambda: gl.lt_exec("legend -r;"))

            for phase_name, x_col, y_col in hkl_tick_specs:
                tick_colx = int(merged_for_origin.columns.get_loc(x_col))
                tick_coly = int(merged_for_origin.columns.get_loc(y_col))
                tick_plot = _try(
                    f"add HKL tick plot for {phase_name}",
                    lambda tick_colx=tick_colx, tick_coly=tick_coly: gl.add_plot(
                        wks, coly=tick_coly, colx=tick_colx, type="line"
                    ),
                )
                if tick_plot is not None:
                    _try(
                        f"color HKL tick plot for {phase_name}",
                        lambda: setattr(tick_plot, "color", "#155179"),
                    )
                    _try(
                        f"style HKL tick plot for {phase_name}",
                        lambda: setattr(tick_plot, "line_width", 1.2),
                    )
            _try("rescale graph", gl.rescale)

        _diag.attempt("write diagnostics", lambda: _diag.write(outdir / "_originpro_diagnostics.txt"))
        saved = op.save(str(opju_path))
        if not saved or not opju_path.exists():
            raise RuntimeError(
                f"OriginPro reported save()={saved!r} but no file was found at "
                f"{opju_path}."
            )
        return opju_path
    except Exception as exc:
        raise RuntimeError(f"OriginPro automation failed: {exc}") from exc
    finally:
        try:
            op.exit()
        except Exception:
            pass


_PHASE_DISPLAY_NAMES = {
    "LiNi0.33Co0.33Mn0.33O2": "NMC111",
    "LiMn2O4": "LMO",
}


def phase_display_name(name: str) -> str:
    """Return a compact plot label while keeping the source phase name intact."""
    value = str(name).strip()
    if value in _PHASE_DISPLAY_NAMES:
        return _PHASE_DISPLAY_NAMES[value]
    return value if len(value) <= 24 else f"{value[:21]}..."



def make_rietveld_figure(    profile: pd.DataFrame,
    reflections: pd.DataFrame,
    axis_kind: str = "x",
    sample_name: str = "",
    diff_offset_fraction: float = 0.18,
    phase_row_fraction: float = 0.055,
):
    """Create a multi-phase Rietveld-style figure."""
    x = profile["x"].to_numpy()
    yobs = profile["Yobs"].to_numpy()
    ycalc = profile["Ycalc"].to_numpy()
    ydiff = profile["Ydiff"].to_numpy()

    finite = np.isfinite(yobs)
    if not finite.any():
        raise ValueError("Yobs contains no finite values.")

    yspan = float(np.nanmax(yobs) - np.nanmin(yobs))
    if yspan <= 0:
        yspan = 1.0

    diff_offset = float(np.nanmin(yobs) - diff_offset_fraction * yspan)
    ydiff_plot = ydiff + diff_offset

    phase_names: list[str] = []
    if not reflections.empty:
        phase_names = (
            reflections.sort_values("phase_index")["phase"]
            .drop_duplicates()
            .tolist()
        )

    tick_base = float(np.nanmin(ydiff_plot) - 0.08 * yspan)
    tick_height = 0.032 * yspan
    row_gap = phase_row_fraction * yspan
    top = float(np.nanmax(yobs) + 0.10 * yspan)
    bottom = tick_base - max(0, len(phase_names) - 1) * row_gap - 0.08 * yspan

    fig, ax = plt.subplots(figsize=(9.0, 6.0))

    ax.plot(
        x, yobs,
        linestyle="none",
        marker="o",
        markersize=2.3,
        markerfacecolor="none",
        markeredgewidth=0.55,
        label="Yobs",
    )
    ax.plot(x, ycalc, linewidth=1.25, label="Ycalc")
    ax.plot(x, ydiff_plot, linewidth=0.9, label="Ydiff")
    ax.axhline(diff_offset, linewidth=0.55, alpha=0.45)

    phase_label_rows: list[tuple[float, str]] = []
    for row, phase_name in enumerate(phase_names):
        sub = reflections[reflections["phase"] == phase_name]
        positions = np.sort(sub["plot_x"].dropna().unique())
        y0 = tick_base - row * row_gap
        y1 = y0 + tick_height
        if len(positions):
            ax.vlines(positions, y0, y1, linewidth=0.75)
        phase_label_rows.append((y0 + 0.5 * tick_height, phase_display_name(phase_name)))

    if axis_kind == "d-spacing":
        xlabel = r"d spacing ($\AA$)"
    elif axis_kind == "2theta":
        xlabel = "2theta (deg.)"
    else:
        xlabel = "x"

    ax.set_xlabel(xlabel)
    ax.set_ylabel("Intensity (a.u.)")
    ax.set_ylim(bottom, top)

    # Keep phase names in a dedicated right margin instead of over the HKL ticks.
    for y_center, display_name in phase_label_rows:
        y_axes = (y_center - bottom) / (top - bottom)
        ax.text(
            1.015,
            y_axes,
            display_name,
            transform=ax.transAxes,
            ha="left",
            va="center",
            fontsize=8,
            clip_on=False,
        )

    if sample_name:
        ax.text(
            0.015, 0.965, sample_name,
            transform=ax.transAxes,
            ha="left", va="top",
            fontsize=11,
        )

    ax.legend(frameon=False, ncol=3, loc="upper center")
    ax.tick_params(direction="in", top=True, right=True)
    ax.minorticks_on()

    if phase_names:
        fig.tight_layout(rect=(0.0, 0.0, 0.86, 1.0))
    else:
        fig.tight_layout()
    return fig


def save_figure_bundle(
    fig,
    output_dir: str | Path,
    base_name: str,
    dpi: int = 600,
) -> dict[str, Path]:
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)

    paths = {
        "png": outdir / f"{base_name}.png",
        "pdf": outdir / f"{base_name}.pdf",
        "svg": outdir / f"{base_name}.svg",
    }
    fig.savefig(paths["png"], dpi=dpi, bbox_inches="tight")
    fig.savefig(paths["pdf"], bbox_inches="tight")
    fig.savefig(paths["svg"], bbox_inches="tight")
    return paths


def summarize_inp(inp_path: str | Path) -> dict:
    phases = parse_inp_phases(inp_path)
    outputs = parse_declared_output_files(inp_path)
    return {
        "inp": str(Path(inp_path)),
        "axis_kind": detect_axis_kind(inp_path),
        "phase_count": len(phases),
        "phases": [asdict(p) | {"slug": p.slug} for p in phases],
        "declared_outputs": outputs,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="TOPAS multiphase HKL helper")
    parser.add_argument("inp", help="TOPAS .inp file")
    parser.add_argument(
        "--patch",
        action="store_true",
        help="Create a multiphase-HKL patched INP",
    )
    args = parser.parse_args()

    info = summarize_inp(args.inp)
    print(json.dumps(info, ensure_ascii=False, indent=2))

    if args.patch:
        out, phases = patch_inp_for_multiphase_hkl(args.inp)
        print(f"\nPatched INP: {out}")
        for p in phases:
            print(f"  P{p.index:02d}: {p.name} -> {p.hkl_filename}")
