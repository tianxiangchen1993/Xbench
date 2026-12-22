from __future__ import annotations

"""# noqa: SIZE_OK - plan-level workflow script; split during integration cleanup."""

import csv
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from topas_folder_discovery import (
    CompletenessIssueCode,
    DuplicateState,
    Method,
    RecommendationReason,
    RefinementCandidate,
    aggregate_duplicate_identity,
    completeness_issues,
    detect_method,
    deterministic_rank,
    extract_sample,
    extract_variant,
    scan_folder,
    with_duplicate_state,
    with_recommendation,
)

ROOT = Path("tests/fixtures/rietveld")


def test_metadata_extraction_when_supplied_conventions_vary() -> None:
    # Given: supplied XRD, ND, and malformed paths
    paths = [
        ROOT / "02_XRD_Final" / "Li100" / "Li100_final_errors.inp",
        ROOT / "03_ND_Final" / "Li130" / "Li130_codex_work_errors.inp",
        ROOT / "unknown" / "bad_sample.inp",
    ]

    # When/Then: path anchors win, Li samples are parsed, unknown stays visible.
    assert detect_method(paths[0]) is Method.XRD
    assert detect_method(paths[1]) is Method.ND
    assert detect_method(paths[2]) is Method.UNKNOWN
    assert [extract_sample(path) for path in paths[:2]] == ["Li100", "Li130"]
    assert extract_sample(paths[2]) is None
    assert extract_sample("prefix_Li100_final_errors.inp") == "Li100"


def test_variant_extraction_when_known_names_are_used() -> None:
    # Given/When/Then: every supplied naming family keeps its useful suffix.
    assert extract_variant("Li100", Path("Li100_final_errors.inp")) == "final_errors"
    assert extract_variant("Li120", Path("Li120_NDfixed_errors.inp")) == "NDfixed_errors"
    assert extract_variant("Li130", Path("Li130_codex_work_errors.inp")) == "codex_work_errors"
    assert extract_variant("Li120", Path("Li120_revised_ratio_esd.inp")) == "revised_ratio_esd"


def test_rank_when_variants_compete() -> None:
    # Given: complete candidates with supplied variant families
    candidates = [
        candidate(ROOT / "03_ND_Final" / "Li120" / "Li120_revised.inp"),
        candidate(ROOT / "03_ND_Final" / "Li120" / "Li120_revised_ratio_esd.inp"),
        candidate(ROOT / "06_TOPAS_Error_Refinements" / "XRD" / "Li120" / "Li120_NDfixed_errors.inp"),
        candidate(ROOT / "02_XRD_Final" / "Li120" / "Li120_NDfixed_errors.inp"),
    ]

    # When: ranked deterministically
    ordered = sorted(candidates, key=deterministic_rank)

    # Then: ratio_esd beats revised, final delivery beats duplicate copy, ties are lexical.
    assert ordered[0].relative_inp == Path("02_XRD_Final/Li120/Li120_NDfixed_errors.inp")
    assert ordered[1].relative_inp == Path("03_ND_Final/Li120/Li120_revised_ratio_esd.inp")
    assert ordered[2].relative_inp == Path("06_TOPAS_Error_Refinements/XRD/Li120/Li120_NDfixed_errors.inp")
    assert ordered[3].relative_inp == Path("03_ND_Final/Li120/Li120_revised.inp")
    assert deterministic_rank(ordered[0]) == deterministic_rank(
        candidate(ROOT / "02_XRD_Final" / "Li120" / "Li120_NDfixed_errors.inp")
    )


def test_duplicate_identity_when_content_changes() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        inp = root / "Li100_final_errors.inp"
        xy = root / "Li100_final_errors_X_Yobs.xy"
        fit = root / "Li100_final_errors_Yobs_Ycalc_and_Difference.txt"
        for path, text in ((inp, "inp"), (xy, "xy"), (fit, "fit")):
            path.write_text(text, encoding="utf-8")

        # Given/When: identical inputs are hashed twice.
        first = aggregate_duplicate_identity(inp, xy, fit)
        second = aggregate_duplicate_identity(inp, xy, fit)

        # Then: identity is stable and changes with any aggregate input.
        assert first == second
        fit.write_text("changed", encoding="utf-8")
        assert aggregate_duplicate_identity(inp, xy, fit) != first


def test_duplicate_identity_when_filenames_differ_but_bytes_match() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        first = root / "first"
        second = root / "second"
        first.mkdir()
        second.mkdir()
        first_paths = (first / "a.inp", first / "a.xy", first / "a.fit")
        second_paths = (second / "b.inp", second / "b.xy", second / "b.fit")
        for path in (*first_paths, *second_paths):
            path.write_text(path.suffix, encoding="utf-8")

        first_hash = aggregate_duplicate_identity(*first_paths)
        second_hash = aggregate_duplicate_identity(*second_paths)
        assert first_hash == second_hash

        second_paths[-1].write_text("changed", encoding="utf-8")
        assert aggregate_duplicate_identity(*second_paths) != first_hash


def test_unknown_candidate_when_diagnostics_exist() -> None:
    # Given: malformed input with missing metadata
    base = candidate(Path("misc/no_sample/no_method.inp"))

    # When: recommendation state is derived
    checked = with_recommendation(base)

    # Then: diagnostics remain visible and candidate is never recommended.
    assert checked.sample is None
    assert checked.method is Method.UNKNOWN
    assert CompletenessIssueCode.MISSING_SAMPLE in checked.completeness_issues
    assert CompletenessIssueCode.UNKNOWN_METHOD in checked.completeness_issues
    assert checked.recommendation_reason is RecommendationReason.UNKNOWN_OR_INCOMPLETE
    assert not checked.is_recommended


def test_duplicate_state_when_same_hash_has_canonical() -> None:
    # Given: same duplicate identity from final and duplicate folders
    canonical = candidate(ROOT / "02_XRD_Final" / "Li100" / "Li100_final_errors.inp")
    duplicate = candidate(
        ROOT / "06_TOPAS_Error_Refinements" / "XRD" / "Li100" / "Li100_final_errors.inp"
    )

    # When: duplicate state is assigned from the canonical path
    marked = with_duplicate_state((duplicate, canonical))

    # Then: only the final-folder candidate is canonical.
    assert marked[0].duplicate_state is DuplicateState.DUPLICATE
    assert marked[1].duplicate_state is DuplicateState.CANONICAL


def test_empty_duplicate_identity_does_not_group_incomplete_candidates() -> None:
    base = candidate(ROOT / "misc" / "Li999" / "Li999_final_errors.inp")
    first = replace(base, duplicate_identity="")
    second_base = candidate(ROOT / "misc" / "Li999" / "Li999_revised.inp")
    second = replace(second_base, duplicate_identity="")
    marked = with_duplicate_state((first, second))

    assert [item.duplicate_state for item in marked] == [
        DuplicateState.UNIQUE,
        DuplicateState.UNIQUE,
    ]


def test_scan_folder_when_supplied_tree_is_used() -> None:
    if not ROOT.is_dir():
        import pytest
        pytest.skip("Optional external refinement fixtures are absent")
    # Scan the external integration fixture.
    # When: recursive discovery scans it read-only.
    result = scan_folder(ROOT)

    # Then: all visible profile candidates and canonical recommendations match the plan.
    assert len(result.candidates) == 20
    assert sum(item.is_complete for item in result.candidates) == 16
    assert sum(item.duplicate_state is DuplicateState.DUPLICATE for item in result.candidates) == 4
    assert sum(item.is_recommended for item in result.candidates) == 8
    assert {(item.sample, item.method) for item in result.candidates if item.is_recommended} == {
        ("Li100", Method.XRD),
        ("Li110", Method.XRD),
        ("Li120", Method.XRD),
        ("Li130", Method.XRD),
        ("Li100", Method.ND),
        ("Li110", Method.ND),
        ("Li120", Method.ND),
        ("Li130", Method.ND),
    }
    phase_counts = {
        (item.sample, item.method): len(item.phase_files)
        for item in result.candidates
        if item.is_recommended
    }
    assert phase_counts[("Li100", Method.XRD)] == 3
    assert phase_counts[("Li110", Method.ND)] == 3
    assert phase_counts[("Li120", Method.XRD)] == 2
    assert phase_counts[("Li130", Method.ND)] == 2


def test_scan_folder_when_inputs_are_malformed() -> None:
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        bad = root / "bad" / "Li999"
        bad.mkdir(parents=True)
        _write_profile(bad / "Li999_final_errors.inp", "../leak.xy", "missing_fit.txt")
        (root / "leak.xy").write_text("1 2\n", encoding="utf-8")
        _write_phase_hkl(bad / "Li999_phase_hkl.inp", (("A", "A_hkl.txt"),))
        (bad / "A_hkl.txt").write_text("1 2 3\n", encoding="utf-8")

        ambiguous = root / "02_XRD_Final" / "Li998"
        ambiguous.mkdir(parents=True)
        _write_profile(ambiguous / "Li998_final_errors.inp", "ok.xy", "ok.txt")
        for name in ("Li998_phase_hkl.inp", "extra_phase_hkl.inp"):
            _write_phase_hkl(ambiguous / name, (("A", "A_hkl.txt"),))
        for name in ("ok.xy", "ok.txt", "A_hkl.txt"):
            (ambiguous / name).write_text("1 2\n", encoding="utf-8")

        commented = root / "02_XRD_Final" / "Li997"
        commented.mkdir(parents=True)
        (commented / "Li997_final_errors.inp").write_text(
            "' Out_X_Yobs(ignored.xy)\n"
            "' Out_Yobs_Ycalc_and_Difference(ignored.txt)\n",
            encoding="utf-8",
        )

        # Given/When: malformed candidates are scanned.
        result = scan_folder(root)

        # Then: active declarations are required and invalid candidates are never recommended.
        assert len(result.candidates) == 2
        assert not any(item.is_recommended for item in result.candidates)
        issues = {issue for item in result.candidates for issue in item.completeness_issues}
        assert CompletenessIssueCode.OUTSIDE_ROOT_PATH in issues
        assert CompletenessIssueCode.MISSING_FIT in issues
        assert CompletenessIssueCode.AMBIGUOUS_PHASE_HKL in issues


def test_batch_temp_when_exporting_temp_fixtures() -> None:
    from test_batch import _fixture_candidate, _manifest, _sha256
    from topas_batch import BatchDestinationError, BatchStatus, export_batch

    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        dest = Path(tmp) / "export"
        first = _fixture_candidate(root, "Li100", Method.XRD, "final_errors")
        second = _fixture_candidate(root, "Li110", Method.ND, "codex_work_errors")
        source_manifest = _manifest(root)

        # Given/When: valid candidates are batch-exported to a temp destination.
        results = export_batch((first, second), root, dest)

        # Then: output schema, row counts, summary fields, and source hashes match.
        assert [item.status for item in results] == [
            BatchStatus.SUCCESS,
            BatchStatus.SUCCESS,
        ]
        assert _manifest(root) == source_manifest
        _assert_exported_counts(dest / "Li100" / "XRD" / "final_errors", first.profile_inp.stem)
        _assert_exported_counts(dest / "Li110" / "ND" / "codex_work_errors", second.profile_inp.stem)
        summary_rows = _summary_rows(dest / "batch_results.csv")
        assert tuple(summary_rows[0]) == (
            "relative_candidate_path",
            "sample",
            "method",
            "variant",
            "status",
            "output_paths",
            "error",
        )
        assert [row["status"] for row in summary_rows] == ["success", "success"]

        output_hashes = {
            path.relative_to(dest).as_posix(): _sha256(path)
            for path in dest.rglob("*.csv")
            if path.name != "batch_results.csv"
        }
        repeated = export_batch((first, second), root, dest)
        assert [item.status for item in repeated] == [
            BatchStatus.SKIPPED,
            BatchStatus.SKIPPED,
        ]
        assert output_hashes == {
            path.relative_to(dest).as_posix(): _sha256(path)
            for path in dest.rglob("*.csv")
            if path.name != "batch_results.csv"
        }

    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        bad = _fixture_candidate(root, "Li120", Method.XRD, "bad_errors")
        good = _fixture_candidate(root, "Li130", Method.ND, "codex_work_errors")
        bad.fit.write_text("not numeric\n", encoding="utf-8")
        source_manifest = _manifest(root)

        failed_then_success = export_batch((bad, good), root, Path(tmp) / "export")
        assert [item.status for item in failed_then_success] == [
            BatchStatus.FAILED,
            BatchStatus.SUCCESS,
        ]
        assert failed_then_success[0].error
        assert _manifest(root) == source_manifest

    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "source"
        candidate_item = _fixture_candidate(root, "Li100", Method.XRD, "final_errors")
        source_manifest = _manifest(root)
        try:
            export_batch((candidate_item,), root, root / "inside")
        except BatchDestinationError as exc:
            assert "inside source root" in str(exc)
        else:
            raise AssertionError("expected BatchDestinationError")
        assert _manifest(root) == source_manifest


def candidate(inp: Path) -> RefinementCandidate:
    sample = extract_sample(inp)
    method = detect_method(inp)
    base = RefinementCandidate(
        root=ROOT,
        relative_inp=inp.relative_to(ROOT) if inp.is_relative_to(ROOT) else inp,
        profile_inp=inp,
        x_yobs=inp.with_name(f"{inp.stem}_X_Yobs.xy"),
        fit=inp.with_name(f"{inp.stem}_Yobs_Ycalc_and_Difference.txt"),
        sample=sample,
        method=method,
        variant=extract_variant(sample, inp),
        duplicate_identity="same",
    )
    return RefinementCandidate(
        root=base.root,
        relative_inp=base.relative_inp,
        profile_inp=base.profile_inp,
        x_yobs=base.x_yobs,
        fit=base.fit,
        sample=base.sample,
        method=base.method,
        variant=base.variant,
        completeness_issues=completeness_issues(base),
        duplicate_identity=base.duplicate_identity,
    )


def _write_profile(path: Path, x_yobs: str, fit: str) -> None:
    path.write_text(
        'str\n  phase_name "A"\n'
        f"Out_X_Yobs({x_yobs})\n"
        f"Out_Yobs_Ycalc_and_Difference({fit})\n",
        encoding="utf-8",
    )


def _write_phase_hkl(path: Path, declarations: tuple[tuple[str, str], ...]) -> None:
    path.write_text(
        "\n".join(
            f'str\n  phase_name "{phase}"\n  Create_hklm_d_Th2_Ip_file({filename})'
            for phase, filename in declarations
        )
        + "\n",
        encoding="utf-8",
    )


def _assert_exported_counts(output_dir: Path, stem: str) -> None:
    profile = _csv_rows(output_dir / f"{stem}_profile.csv")
    reflections = _csv_rows(output_dir / f"{stem}_reflections.csv")
    combined = _csv_rows(output_dir / f"{stem}_cleaned_all.csv")
    assert tuple(profile[0]) == ("x", "Yobs", "Ycalc", "Ydiff")
    assert tuple(reflections[0]) == (
        "phase_index",
        "phase",
        "space_group",
        "2theta",
        "h",
        "k",
        "l",
        "m",
        "d",
        "Ip",
        "plot_x",
    )
    assert tuple(combined[0])[:8] == (
        "x",
        "Yobs",
        "Ycalc",
        "Ydiff",
        "2theta",
        "h",
        "k",
        "l",
    )
    assert len(profile) == 4
    assert len(reflections) == 3
    assert len(combined) == 6


def _csv_rows(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def _summary_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


if __name__ == "__main__":
    if "--batch-temp" in sys.argv:
        test_batch_temp_when_exporting_temp_fixtures()
        print("batch temp export scenarios passed")
        raise SystemExit(0)
    test_metadata_extraction_when_supplied_conventions_vary()
    test_variant_extraction_when_known_names_are_used()
    test_rank_when_variants_compete()
    test_duplicate_identity_when_content_changes()
    test_duplicate_identity_when_filenames_differ_but_bytes_match()
    test_unknown_candidate_when_diagnostics_exist()
    test_duplicate_state_when_same_hash_has_canonical()
    if ROOT.is_dir():
        test_scan_folder_when_supplied_tree_is_used()
    test_scan_folder_when_inputs_are_malformed()
    test_batch_temp_when_exporting_temp_fixtures()
    if not ROOT.is_dir():
        print("Synthetic scenarios passed. External fixtures unavailable.")
        raise SystemExit(0)
    scan = scan_folder(ROOT)
    print(
        "scan counts:",
        len(scan.candidates),
        sum(item.is_complete for item in scan.candidates),
        sum(item.duplicate_state is DuplicateState.DUPLICATE for item in scan.candidates),
        sum(item.is_recommended for item in scan.candidates),
    )
    print("ordered Li120 ND variants:")
    for item in sorted(
        [
            candidate(ROOT / "03_ND_Final" / "Li120" / "Li120_revised.inp"),
            candidate(ROOT / "03_ND_Final" / "Li120" / "Li120_revised_ratio_esd.inp"),
        ],
        key=deterministic_rank,
    ):
        print(item.variant)
