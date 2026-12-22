import os
from pathlib import Path

from origin_total_scattering import DataKind

from origin_sample_labels import (
    SampleLabelsInvalid,
    SampleLabelsValid,
    default_display_sample_name,
    extract_sample_base_name,
    is_scan_stale,
    scan_samples,
    validate_sample_labels,
)


def _write_data_file(path: Path, content: str = "0 1\n1 2\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content, encoding="utf-8")


def test_scans_samples_grouped_by_base_name_with_stable_kind_order(
    tmp_path: Path,
) -> None:
    # Given
    data_dir = tmp_path / "Unicode data set"
    _write_data_file(data_dir / "nested" / "Beta Sample-qmax20.lorch.gr")
    _write_data_file(data_dir / "Beta Sample-qmax10.fgr", "1 10 11 -1\n")
    _write_data_file(data_dir / "Beta Sample-qmax30.gr")
    _write_data_file(data_dir / "Alpha Sample-qmax30.sq")
    _write_data_file(data_dir / "Alpha Sample-qmax25.fq")
    _write_data_file(data_dir / "Alpha Sample-qmax20.xye", "0 1 0.1\n")
    _write_data_file(data_dir / "ignored.txt")

    # When
    result = scan_samples(data_dir)

    # Then
    assert result.data_dir == data_dir.resolve()
    assert len(result.fingerprint) == 6
    assert [row.source_key for row in result.rows] == ["Alpha Sample", "Beta Sample"]
    assert result.rows[0].detected_label == "Alpha Sample"
    assert result.rows[0].file_count == 3
    assert result.rows[0].data_kinds == (DataKind.XYE, DataKind.SQ, DataKind.FQ)
    assert result.rows[1].file_count == 3
    assert result.rows[1].data_kinds == (DataKind.GR, DataKind.FGR, DataKind.LORCH_GR)


def test_sample_name_helpers_match_existing_display_rules() -> None:
    # Given
    overrides = {
        "FePtO-260": "Sample A",
        "FePtO-290-qmax30": "Sample B",
    }

    # When / Then
    assert extract_sample_base_name("FePtO-320-qmax20_x-ray_pdf_fit") == "FePtO-320"
    assert default_display_sample_name("FePtO-260-qmax25", overrides) == "Sample A"
    assert default_display_sample_name("FePtO-290-qmax30", overrides) == "Sample B"


def test_scan_stale_when_directory_or_supported_files_change(tmp_path: Path) -> None:
    # Given
    data_dir = tmp_path / "source"
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    xye_path = data_dir / "Alpha-qmax20.xye"
    _write_data_file(xye_path, "0 1 0.1\n")

    # When
    result = scan_samples(data_dir)

    # Then
    assert not is_scan_stale(result)
    assert is_scan_stale(result, other_dir)

    # When
    sq_path = data_dir / "Alpha-qmax30.sq"
    _write_data_file(sq_path)

    # Then
    assert is_scan_stale(result)

    # When
    result_after_add = scan_samples(data_dir)
    _write_data_file(sq_path, "0 1\n1 2\n2 3\n")

    # Then
    assert is_scan_stale(result_after_add)

    # When
    result_after_size = scan_samples(data_dir)
    stat = sq_path.stat()
    os.utime(sq_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    # Then
    assert is_scan_stale(result_after_size)


def test_validate_sample_labels_blocks_empty_label(tmp_path: Path) -> None:
    # Given
    _write_data_file(tmp_path / "Alpha-qmax20.xye", "0 1 0.1\n")
    result = scan_samples(tmp_path)

    # When
    validation = validate_sample_labels(result, {"Alpha": "  "})

    # Then
    assert isinstance(validation, SampleLabelsInvalid)
    assert validation.errors[0].source_key == "Alpha"
    assert validation.warnings == ()


def test_validate_sample_labels_allows_duplicate_labels_with_warning(
    tmp_path: Path,
) -> None:
    # Given
    _write_data_file(tmp_path / "Beta-qmax20.gr")
    _write_data_file(tmp_path / "Alpha-qmax20.xye", "0 1 0.1\n")
    result = scan_samples(tmp_path)

    # When
    validation = validate_sample_labels(
        result,
        {
            "Alpha": "Merged Sample",
            "Beta": "Merged Sample",
        },
    )

    # Then
    assert isinstance(validation, SampleLabelsValid)
    assert validation.warnings[0].label == "Merged Sample"
    assert validation.label_mapping["Alpha"] == "Merged Sample"
    assert validation.label_mapping["Alpha-qmax20"] == "Merged Sample"
    assert validation.label_mapping["Beta-qmax20"] == "Merged Sample"
