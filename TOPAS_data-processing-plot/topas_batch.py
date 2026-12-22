from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum, unique
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final, TypedDict, assert_never

from topas_folder_discovery import DuplicateState, Method, RefinementCandidate
from topas_multiphase_core import (
    OriginProDataset,
    build_reflection_table,
    detect_axis_kind,
    export_cleaned_data,
    export_originpro_bundle,
    export_to_originpro,
    load_profile,
    parse_inp_phases,
)

CSV_KINDS: Final = ("profile", "reflections", "combined")
SUMMARY_FIELDS: Final = (
    "relative_candidate_path",
    "sample",
    "method",
    "variant",
    "status",
    "output_paths",
    "error",
)


@unique
class BatchStatus(StrEnum):
    SUCCESS = "success"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class BatchResult:
    relative_candidate_path: Path
    sample: str
    method: Method
    variant: str
    status: BatchStatus
    output_paths: tuple[Path, ...] = ()
    error: str = ""


@dataclass(frozen=True, slots=True)
class BatchDestinationError(Exception):
    destination: Path
    source_root: Path

    def __str__(self) -> str:
        return f"destination {self.destination} is inside source root {self.source_root}"


@dataclass(frozen=True, slots=True)
class BatchCandidateError(Exception):
    reason: str

    def __str__(self) -> str:
        return self.reason


class SummaryRow(TypedDict):
    relative_candidate_path: str
    sample: str
    method: str
    variant: str
    status: str
    output_paths: str
    error: str


def export_batch(
    candidates: Iterable[RefinementCandidate],
    source_root: str | Path,
    destination: str | Path,
) -> tuple[BatchResult, ...]:
    """Export selected complete canonical candidates as CSVs without source writes."""
    source = Path(source_root).resolve()
    dest = Path(destination).resolve()
    if dest == source or dest.is_relative_to(source):
        raise BatchDestinationError(dest, source)

    dest.mkdir(parents=True, exist_ok=True)
    results = tuple(_export_one(candidate, source, dest) for candidate in candidates)
    _write_summary(dest, results)
    return results


def export_batch_merged(
    candidates: Iterable[RefinementCandidate],
    source_root: str | Path,
    destination: str | Path,
) -> tuple[BatchResult, ...]:
    """Export only the phase-grouped merged CSV for each selected candidate."""
    source = Path(source_root).resolve()
    dest = Path(destination).resolve()
    if dest == source or dest.is_relative_to(source):
        raise BatchDestinationError(dest, source)
    dest.mkdir(parents=True, exist_ok=True)
    results = tuple(_export_one(candidate, source, dest, merged_only=True) for candidate in candidates)
    _write_summary(dest, results)
    return results


def export_batch_originpro(
    candidates: Iterable[RefinementCandidate],
    source_root: str | Path,
    destination: str | Path,
) -> tuple[BatchResult, ...]:
    """Export all selected candidates into a single OriginPro project file."""
    source = Path(source_root).resolve()
    dest = Path(destination).resolve()
    if dest == source or dest.is_relative_to(source):
        raise BatchDestinationError(dest, source)
    dest.mkdir(parents=True, exist_ok=True)

    results: list[BatchResult] = []
    datasets: list[OriginProDataset] = []
    for candidate in candidates:
        try:
            datasets.append(_build_originpro_dataset(candidate, source))
            results.append(_result(candidate, BatchStatus.SUCCESS, (), ""))
        except (
            BatchCandidateError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as exc:
            results.append(_result(candidate, BatchStatus.FAILED, (), str(exc)))

    if datasets:
        batch_output_dir = dest / "originpro_batch"
        batch_output_dir.mkdir(parents=True, exist_ok=True)
        project_name = dest.name or "batch_export"
        project_path: Path | None = None
        automation_error = ""
        try:
            project_path = export_to_originpro(
                batch_output_dir,
                project_name,
                profile=datasets[0].profile,
                reflections=datasets[0].reflections,
                axis_kind=datasets[0].axis_kind,
                sample_name=datasets[0].sample_name,
                visible=True,
                datasets=datasets,
            )
        except Exception as exc:  # noqa: BLE001 - keep batch summary informative even if automation is unavailable
            automation_error = f"OriginPro automation unavailable: {exc}"

        shared_output_paths = (project_path,) if (project_path is not None and project_path.exists()) else ()
        results = [
            BatchResult(
                relative_candidate_path=result.relative_candidate_path,
                sample=result.sample,
                method=result.method,
                variant=result.variant,
                status=result.status,
                output_paths=shared_output_paths if result.status == BatchStatus.SUCCESS else result.output_paths,
                error=result.error or automation_error,
            )
            for result in results
        ]

    _write_summary(dest, tuple(results))
    return tuple(results)


def _build_originpro_dataset(
    candidate: RefinementCandidate,
    source: Path,
) -> OriginProDataset:
    _require_exportable(candidate, source)
    profile_inp = _candidate_file(source, candidate.profile_inp)
    profile = load_profile(
        _candidate_file(source, candidate.x_yobs),
        _candidate_file(source, candidate.fit),
    )
    phases = parse_inp_phases(profile_inp)
    hkl_files = {
        phase_file.phase_name: _candidate_file(source, phase_file.relative_path)
        for phase_file in candidate.phase_files
    }
    reflections = build_reflection_table(
        phases,
        hkl_files,
        profile,
        detect_axis_kind(profile_inp, candidate.method.value),
    )
    return OriginProDataset(
        sample_name=candidate.sample or profile_inp.stem,
        profile=profile,
        reflections=reflections,
        axis_kind=detect_axis_kind(profile_inp, candidate.method.value),
    )


def _export_one(
    candidate: RefinementCandidate,
    source: Path,
    dest: Path,
    merged_only: bool = False,
    originpro_only: bool = False,
) -> BatchResult:
    try:
        output_dir = (
            dest
            / _component(candidate.sample)
            / candidate.method.value
            / _component(candidate.variant)
        )
        if originpro_only:
            expected = tuple(output_dir.glob("*_OriginPro.*")) if output_dir.exists() else ()
        elif merged_only:
            expected = _expected_merged_csvs(output_dir, candidate.profile_inp.stem)
        else:
            expected = _expected_csvs(output_dir, candidate.profile_inp.stem)
        existing_outputs = tuple(
            path for path in expected if path.exists()
        ) if output_dir.exists() else ()
        if existing_outputs:
            return _result(
                candidate,
                BatchStatus.SKIPPED,
                expected,
                "existing OriginPro output" if originpro_only else "existing output CSV",
            )
        _require_exportable(candidate, source)
        outputs = _build_outputs(
            candidate,
            source,
            dest,
            output_dir,
            merged_only=merged_only,
            originpro_only=originpro_only,
        )
    except (
        BatchCandidateError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as exc:
        return _result(candidate, BatchStatus.FAILED, (), str(exc))

    return _result(candidate, BatchStatus.SUCCESS, outputs, "")


def _require_exportable(candidate: RefinementCandidate, source: Path) -> None:
    if not candidate.is_complete:
        raise BatchCandidateError("candidate is incomplete")
    match candidate.duplicate_state:
        case DuplicateState.UNIQUE | DuplicateState.CANONICAL:
            pass
        case DuplicateState.DUPLICATE:
            raise BatchCandidateError("candidate is a duplicate alternative")
        case unreachable:
            assert_never(unreachable)
    if candidate.sample is None:
        raise BatchCandidateError("candidate has no sample")
    match candidate.method:
        case Method.XRD | Method.ND:
            pass
        case Method.UNKNOWN:
            raise BatchCandidateError("candidate has unknown method")
        case unreachable:
            assert_never(unreachable)
    _candidate_file(source, candidate.profile_inp)
    _candidate_file(source, candidate.x_yobs)
    _candidate_file(source, candidate.fit)
    for phase_file in candidate.phase_files:
        _candidate_file(source, phase_file.relative_path)


def _build_outputs(
    candidate: RefinementCandidate,
    source: Path,
    dest: Path,
    output_dir: Path,
    merged_only: bool = False,
    originpro_only: bool = False,
) -> tuple[Path, ...]:
    profile_inp = _candidate_file(source, candidate.profile_inp)
    profile = load_profile(
        _candidate_file(source, candidate.x_yobs),
        _candidate_file(source, candidate.fit),
    )
    phases = parse_inp_phases(profile_inp)
    hkl_files = {
        phase_file.phase_name: _candidate_file(source, phase_file.relative_path)
        for phase_file in candidate.phase_files
    }
    reflections = build_reflection_table(
        phases,
        hkl_files,
        profile,
        detect_axis_kind(profile_inp, candidate.method.value),
    )

    with TemporaryDirectory(prefix=".topas_batch_", dir=dest) as scratch_name:
        scratch = Path(scratch_name)
        exported = export_cleaned_data(
            scratch,
            profile_inp.stem,
            profile,
            reflections,
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        if originpro_only:
            bundle = export_originpro_bundle(
                scratch,
                profile_inp.stem,
                profile,
                reflections,
                detect_axis_kind(profile_inp, candidate.method.value),
            )
            targets: list[Path] = []
            for key in ("originpro_csv", "originpro_xlsx", "originpro_guide"):
                source_path = bundle[key]
                target = output_dir / source_path.name
                source_path.replace(target)
                targets.append(target)

            project_path: Path | None = None
            automation_error = ""
            try:
                project_path = export_to_originpro(
                    output_dir,
                    profile_inp.stem,
                    profile,
                    reflections,
                    detect_axis_kind(profile_inp, candidate.method.value),
                    sample_name=candidate.sample or profile_inp.stem,
                    visible=True,
                )
            except Exception as exc:  # noqa: BLE001 - keep bundle export available even if automation fails
                automation_error = f"OriginPro automation unavailable: {exc}"

            output_paths = tuple(targets)
            if project_path is not None and project_path.exists():
                output_paths = output_paths + (project_path,)
            return output_paths
        if merged_only:
            target = _expected_merged_csvs(output_dir, profile_inp.stem)[0]
            if target.exists():
                raise BatchCandidateError(f"existing output CSV: {target}")
            exported["merged"].replace(target)
            return (target,)
        outputs = _expected_csvs(output_dir, profile_inp.stem)
        for kind, target in zip(CSV_KINDS, outputs, strict=True):
            if target.exists():
                raise BatchCandidateError(f"existing output CSV: {target}")
            exported[kind].replace(target)
        return outputs


def _expected_csvs(output_dir: Path, base_name: str) -> tuple[Path, Path, Path]:
    return (
        output_dir / f"{base_name}_profile.csv",
        output_dir / f"{base_name}_reflections.csv",
        output_dir / f"{base_name}_cleaned_all.csv",
    )


def _expected_merged_csvs(output_dir: Path, base_name: str) -> tuple[Path]:
    return (output_dir / f"{base_name}_merged.csv",)


def _candidate_file(source: Path, path: Path) -> Path:
    candidate_path = path if path.is_absolute() else source / path
    resolved = candidate_path.resolve()
    if not resolved.is_relative_to(source):
        raise BatchCandidateError(f"candidate file is outside source root: {path}")
    return resolved


def _component(value: str | None) -> str:
    if value is None:
        raise BatchCandidateError("missing path component")
    path = Path(value)
    if path.is_absolute() or len(path.parts) != 1 or value in {"", ".", ".."}:
        raise BatchCandidateError(f"unsafe path component: {value}")
    return value


def _result(
    candidate: RefinementCandidate,
    status: BatchStatus,
    output_paths: tuple[Path, ...],
    error: str,
) -> BatchResult:
    return BatchResult(
        relative_candidate_path=candidate.relative_inp,
        sample=candidate.sample or "",
        method=candidate.method,
        variant=candidate.variant,
        status=status,
        output_paths=output_paths,
        error=error,
    )


def _write_summary(dest: Path, results: tuple[BatchResult, ...]) -> None:
    with (dest / "batch_results.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        writer.writerows(_summary_row(dest, result) for result in results)


def _summary_row(dest: Path, result: BatchResult) -> SummaryRow:
    return {
        "relative_candidate_path": result.relative_candidate_path.as_posix(),
        "sample": result.sample,
        "method": result.method.value,
        "variant": result.variant,
        "status": result.status.value,
        "output_paths": ";".join(
            path.relative_to(dest).as_posix() for path in result.output_paths
        ),
        "error": result.error,
    }
