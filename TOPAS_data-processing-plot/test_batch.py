from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from topas_folder_discovery import (
    DuplicateState,
    Method,
    PhaseFile,
    RefinementCandidate,
)
from topas_multiphase_core import parse_inp_phases


def test_export_batch_when_candidates_are_valid() -> None:
    # Given: two complete canonical candidates in a temporary source tree.
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        dest = Path(tmp) / "export"
        first = _fixture_candidate(root, "Li100", Method.XRD, "final_errors")
        second = _fixture_candidate(root, "Li110", Method.ND, "codex_work_errors")

        from topas_batch import BatchStatus, export_batch

        # When: the batch exporter writes to a destination outside source.
        results = export_batch((first, second), root, dest)

        # Then: each candidate gets exactly the three existing core CSV products,
        # and the summary is written after the per-candidate outputs.
        assert [item.status for item in results] == [
            BatchStatus.SUCCESS,
            BatchStatus.SUCCESS,
        ]
        for candidate in (first, second):
            out_dir = dest / candidate.sample / candidate.method.value / candidate.variant
            csvs = sorted(path.name for path in out_dir.glob("*.csv"))
            assert csvs == [
                f"{candidate.profile_inp.stem}_cleaned_all.csv",
                f"{candidate.profile_inp.stem}_profile.csv",
                f"{candidate.profile_inp.stem}_reflections.csv",
            ]
        summary = (dest / "batch_results.csv").read_text(encoding="utf-8")
        assert "relative_candidate_path,sample,method,variant,status,output_paths,error" in summary
        assert "Li100/XRD/final_errors" in summary


def test_export_batch_originpro_writes_shared_project_artifacts() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        dest = Path(tmp) / "originpro"
        candidate = _fixture_candidate(root, "Li100", Method.XRD, "final_errors")

        from topas_batch import BatchStatus, export_batch_originpro

        results = export_batch_originpro((candidate,), root, dest)
        assert [item.status for item in results] == [BatchStatus.SUCCESS]
        batch_output_dir = dest / "originpro_batch"
        assert batch_output_dir.exists()
        summary = (dest / "batch_results.csv").read_text(encoding="utf-8")
        assert "Li100/XRD/final_errors" in summary
        assert "originpro_batch" in summary or "OriginPro" in summary


def test_export_batch_when_outputs_already_exist_are_skipped() -> None:
    # Given: a successful export whose candidate CSVs have stable content.
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        dest = Path(tmp) / "export"
        candidate = _fixture_candidate(root, "Li100", Method.XRD, "final_errors")

        from topas_batch import BatchStatus, export_batch

        export_batch((candidate,), root, dest)
        csvs = sorted((dest / "Li100" / "XRD" / "final_errors").glob("*.csv"))
        before = {path.name: _sha256(path) for path in csvs}

        # When: the same candidate is exported again.
        results = export_batch((candidate,), root, dest)

        # Then: the candidate is skipped before processing and existing CSVs do not change.
        assert [item.status for item in results] == [BatchStatus.SKIPPED]
        assert {path.name: _sha256(path) for path in csvs} == before
        assert "existing output CSV" in results[0].error


def test_export_batch_when_one_candidate_is_corrupt_continues() -> None:
    # Given: a corrupt first candidate followed by a valid one.
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        dest = Path(tmp) / "export"
        bad = _fixture_candidate(root, "Li100", Method.XRD, "final_errors")
        good = _fixture_candidate(root, "Li110", Method.ND, "codex_work_errors")
        bad.fit.write_text("not numeric\n", encoding="utf-8")

        from topas_batch import BatchStatus, export_batch

        # When: batch export is invoked.
        results = export_batch((bad, good), root, dest)

        # Then: the failure is isolated and the later candidate still succeeds.
        assert [item.status for item in results] == [
            BatchStatus.FAILED,
            BatchStatus.SUCCESS,
        ]
        assert results[0].error
        assert (dest / "Li110" / "ND" / "codex_work_errors").is_dir()
        assert not (dest / "Li100" / "XRD" / "final_errors").exists()


def test_export_batch_when_destination_is_inside_source_rejects_before_writes() -> None:
    # Given: a complete candidate and an invalid destination under the source root.
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        candidate = _fixture_candidate(root, "Li100", Method.XRD, "final_errors")
        dest = root / "exports"
        manifest = _manifest(root)

        from topas_batch import BatchDestinationError, export_batch

        # When/Then: the destination is rejected and source manifest is unchanged.
        try:
            export_batch((candidate,), root, dest)
        except BatchDestinationError as exc:
            assert "inside source root" in str(exc)
        else:
            raise AssertionError("expected BatchDestinationError")
        assert _manifest(root) == manifest


def _fixture_candidate(
    root: Path,
    sample: str,
    method: Method,
    variant: str,
) -> RefinementCandidate:
    folder = root / sample / method.value / variant
    folder.mkdir(parents=True)
    stem = f"{sample}_{variant}"
    inp = folder / f"{stem}.inp"
    xy = folder / f"{stem}_X_Yobs.xy"
    fit = folder / f"{stem}_Yobs_Ycalc_and_Difference.txt"
    hkl = folder / f"{sample}_{method.value}_NCM111_hklm_d_Th2_Ip.txt"
    inp.write_text(
        'str\n'
        '  phase_name "LiNi0.33Co0.33Mn0.33O2"\n'
        '  space_group "R-3m"\n'
        "  site Li x 0 y 0 z 0 occ Li 1 beq 1\n"
        "  d_spacing",
        encoding="utf-8",
    )
    xy.write_text("1 10\n2 20\n3 30\n", encoding="utf-8")
    fit.write_text("10 9 1\n20 18 2\n30 27 3\n", encoding="utf-8")
    hkl.write_text("0 0 1 1 1 1 100\n0 0 2 1 2 2 80\n", encoding="utf-8")
    phases = parse_inp_phases(inp)
    candidate = RefinementCandidate(
        root=root,
        relative_inp=inp.relative_to(root),
        profile_inp=inp,
        x_yobs=xy,
        fit=fit,
        sample=sample,
        method=method,
        variant=variant,
        phase_files=(
            PhaseFile(
                phase_name=phases[0].name,
                relative_path=hkl.relative_to(root),
                exists=True,
            ),
        ),
        duplicate_state=DuplicateState.CANONICAL,
    )
    return replace(candidate, completeness_issues=())


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(root: Path) -> tuple[tuple[str, str], ...]:
    return tuple(
        sorted(
            (path.relative_to(root).as_posix(), _sha256(path))
            for path in root.rglob("*")
            if path.is_file()
        )
    )


if __name__ == "__main__":
    test_export_batch_when_candidates_are_valid()
    test_export_batch_when_outputs_already_exist_are_skipped()
    test_export_batch_when_one_candidate_is_corrupt_continues()
    test_export_batch_when_destination_is_inside_source_rejects_before_writes()
    print("batch export scenarios passed")
