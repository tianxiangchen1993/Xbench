from __future__ import annotations

import importlib
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Final


_QMAX_PATTERN: Final = re.compile(r"qmax\s*[\[\-_]?(\d+(?:\.\d+)?)", re.IGNORECASE)
_GENERIC_SAMPLE_LABELS: Final = {
    "xye data",
    "i(q)",
    "all-g(r)",
    "all g(r)",
    "reference",
    "sheet1",
    "sheet2",
    "sheet3",
}


@dataclass(frozen=True, slots=True)
class SampleFileFingerprint:
    path: Path
    size: int
    mtime_ns: int


@dataclass(frozen=True, slots=True)
class SampleScanRow:
    source_key: str
    detected_label: str
    file_count: int
    data_kinds: tuple[StrEnum, ...]
    source_names: tuple[str, ...]
    files: tuple[tuple[Path, StrEnum], ...] = ()


@dataclass(frozen=True, slots=True)
class SampleScanResult:
    data_dir: Path
    fingerprint: tuple[SampleFileFingerprint, ...]
    rows: tuple[SampleScanRow, ...]


@dataclass(frozen=True, slots=True)
class SampleLabelError:
    source_key: str
    message: str


@dataclass(frozen=True, slots=True)
class SampleLabelWarning:
    label: str
    source_keys: tuple[str, ...]
    message: str


@dataclass(frozen=True, slots=True)
class SampleLabelsValid:
    label_mapping: Mapping[str, str]
    warnings: tuple[SampleLabelWarning, ...]


@dataclass(frozen=True, slots=True)
class SampleLabelsInvalid:
    errors: tuple[SampleLabelError, ...]
    warnings: tuple[SampleLabelWarning, ...]


type SampleLabelValidationResult = SampleLabelsValid | SampleLabelsInvalid


def extract_sample_base_name(*labels: str) -> str:
    for label in labels:
        if not label:
            continue
        candidate = label
        candidate = re.sub(r"\.[a-z0-9.]+$", "", candidate, flags=re.IGNORECASE)
        candidate = _QMAX_PATTERN.sub("", candidate)
        candidate = re.sub(r"x[-_ ]?ray|pdf[_-]?fit|fit", "", candidate, flags=re.IGNORECASE)
        candidate = re.sub(r"[_\-\s]+$", "", candidate).strip()
        compact = re.sub(r"\s+", " ", candidate)
        if compact and compact.lower() not in _GENERIC_SAMPLE_LABELS and re.search(r"[a-zA-Z0-9]", compact):
            return compact
    return "unknown"


def default_display_sample_name(
    raw_name: str,
    overrides: Mapping[str, str] | None = None,
) -> str:
    base = extract_sample_base_name(raw_name)
    if overrides is None:
        return base if base != "unknown" else raw_name
    for candidate in (raw_name, base):
        mapped = overrides.get(candidate)
        if mapped:
            return mapped
    return base if base != "unknown" else raw_name


def scan_samples(root: Path) -> SampleScanResult:
    data_dir = root.resolve()
    files = _discover_supported_files(data_dir)
    grouped: dict[str, list[tuple[Path, StrEnum]]] = {}
    for path, kind in files:
        source_key = extract_sample_base_name(path.stem)
        if source_key == "unknown":
            source_key = path.stem
        grouped.setdefault(source_key, []).append((path, kind))
    rows = tuple(_scan_row(source_key, grouped[source_key]) for source_key in sorted(grouped, key=str.casefold))
    return SampleScanResult(data_dir=data_dir, fingerprint=_fingerprint(files), rows=rows)


def selected_scan(scan: SampleScanResult, selection: tuple[str, ...] | None) -> SampleScanResult:
    if selection is None:
        return scan
    remaining = set(selection)
    rows = []
    for row in scan.rows:
        files = [(p, k) for p, k in row.files if p.relative_to(scan.data_dir).as_posix() in remaining]
        if files:
            rows.append(_scan_row(row.source_key, files))
            remaining.difference_update(p.relative_to(scan.data_dir).as_posix() for p, _ in files)
    if remaining or not rows:
        raise ValueError("Selection is outside this scan, Scan again")
    return SampleScanResult(scan.data_dir, scan.fingerprint, tuple(rows))


def is_scan_stale(result: SampleScanResult, data_dir: Path | None = None) -> bool:
    expected_dir = result.data_dir if data_dir is None else data_dir.resolve()
    if expected_dir != result.data_dir:
        return True
    try:
        current = scan_samples(expected_dir)
    except NotADirectoryError:
        return True
    return current.fingerprint != result.fingerprint


def validate_sample_labels(
    result: SampleScanResult,
    labels: Mapping[str, str],
) -> SampleLabelValidationResult:
    resolved_labels = {
        row.source_key: labels.get(row.source_key, row.detected_label).strip()
        for row in result.rows
    }
    warnings = _duplicate_label_warnings(resolved_labels)
    errors = tuple(
        SampleLabelError(source_key=source_key, message="Sample label cannot be empty")
        for source_key, label in resolved_labels.items()
        if not label
    )
    if errors:
        return SampleLabelsInvalid(errors=errors, warnings=warnings)
    mapping: dict[str, str] = {}
    for row in result.rows:
        label = resolved_labels[row.source_key]
        for source_name in row.source_names:
            mapping[source_name] = label
    return SampleLabelsValid(label_mapping=MappingProxyType(mapping), warnings=warnings)


def _discover_supported_files(root: Path) -> tuple[tuple[Path, StrEnum], ...]:
    if not root.is_dir():
        raise NotADirectoryError(root)
    found = (
        (path.resolve(), kind)
        for path in root.rglob("*")
        if path.is_file() and (kind := _kind_for(path)) is not None
    )
    kind_order = _kind_order()
    return tuple(sorted(found, key=lambda item: (kind_order[item[1]], str(item[0]).lower())))


def _kind_for(path: Path) -> StrEnum | None:
    name = path.name.lower()
    for suffix, kind in _supported_suffixes():
        if name.endswith(suffix):
            return kind
    return None


def _fingerprint(files: tuple[tuple[Path, StrEnum], ...]) -> tuple[SampleFileFingerprint, ...]:
    fingerprints: list[SampleFileFingerprint] = []
    for path, _kind in files:
        stat = path.stat()
        fingerprints.append(SampleFileFingerprint(path=path, size=stat.st_size, mtime_ns=stat.st_mtime_ns))
    return tuple(sorted(fingerprints, key=lambda item: str(item.path).lower()))


def _scan_row(source_key: str, files: list[tuple[Path, StrEnum]]) -> SampleScanRow:
    source_names: set[str] = {source_key}
    kinds: set[StrEnum] = set()
    for path, kind in files:
        source_names.add(path.stem)
        kinds.add(kind)
    kind_order = _kind_order()
    return SampleScanRow(
        source_key=source_key,
        detected_label=default_display_sample_name(source_key),
        file_count=len(files),
        data_kinds=tuple(sorted(kinds, key=lambda kind: kind_order[kind])),
        source_names=tuple(sorted(source_names, key=str.casefold)),
        files=tuple(files),
    )


def _duplicate_label_warnings(labels: Mapping[str, str]) -> tuple[SampleLabelWarning, ...]:
    counts = Counter(labels.values())
    warnings: list[SampleLabelWarning] = []
    for label in sorted(value for value, count in counts.items() if count > 1):
        source_keys = tuple(source_key for source_key, value in labels.items() if value == label)
        warnings.append(
            SampleLabelWarning(
                label=label,
                source_keys=source_keys,
                message=f"Duplicate sample labels: {label}",
            )
        )
    return tuple(warnings)


def _kind_order() -> dict[StrEnum, int]:
    data_kind = _data_kind_class()

    return {kind: index for index, kind in enumerate(data_kind)}


def _supported_suffixes() -> tuple[tuple[str, StrEnum], ...]:
    return (
        (".lorch.gr", _kind_member("LORCH_GR")),
        (".fgr", _kind_member("FGR")),
        (".xye", _kind_member("XYE")),
        (".iq", _kind_member("IQ")),
        (".sq", _kind_member("SQ")),
        (".fq", _kind_member("FQ")),
        (".gr", _kind_member("GR")),
    )


def _data_kind_class() -> type[StrEnum]:
    data_kind = getattr(importlib.import_module("origin_total_scattering"), "DataKind")
    assert isinstance(data_kind, type)
    assert issubclass(data_kind, StrEnum)
    return data_kind


def _kind_member(name: str) -> StrEnum:
    value = getattr(_data_kind_class(), name)
    assert isinstance(value, StrEnum)
    return value
