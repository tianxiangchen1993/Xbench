"""Atomic write + manifest.csv —— standard §7 Export contract."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from xbench_core import __version__
from xbench_core.exporting import ManifestRow, append_manifest, atomic_write
from xbench_core.provenance import sha256_of


class TestAtomicWrite:
    def test_writes_the_file(self, tmp_path):
        target = tmp_path / "out" / "figure.png"
        atomic_write(target, lambda p: p.write_bytes(b"data"))
        assert target.read_bytes() == b"data"

    def test_leaves_no_temp_file_behind(self, tmp_path):
        target = tmp_path / "figure.png"
        atomic_write(target, lambda p: p.write_bytes(b"data"))
        assert list(tmp_path.iterdir()) == [target]

    def test_failed_write_does_not_touch_an_existing_file(self, tmp_path):
        target = tmp_path / "figure.png"
        target.write_bytes(b"original")

        def boom(_path: Path) -> None:
            raise RuntimeError("writer blew up")

        with pytest.raises(RuntimeError):
            atomic_write(target, boom)
        assert target.read_bytes() == b"original"
        assert list(tmp_path.iterdir()) == [target]  # no leftover temp file


class TestManifest:
    def test_writes_header_once(self, tmp_path):
        source = tmp_path / "sample.nor"
        source.write_text("data", encoding="utf-8")
        manifest = tmp_path / "manifest.csv"

        append_manifest(manifest, [
            ManifestRow(tmp_path / "a.png", (source,), {"dpi": 300}),
        ])
        append_manifest(manifest, [
            ManifestRow(tmp_path / "b.png", (source,), {"dpi": 300}),
        ])

        rows = list(csv.reader(manifest.open(encoding="utf-8")))
        headers = [row for row in rows if row and row[0] == "product_path"]
        assert len(headers) == 1
        assert len(rows) == 3  # header + two product rows

    def test_records_real_sha256_and_version(self, tmp_path):
        source = tmp_path / "sample.nor"
        source.write_text("some content", encoding="utf-8")
        manifest = tmp_path / "manifest.csv"

        append_manifest(manifest, [
            ManifestRow(tmp_path / "a.png", (source,), {}),
        ])

        rows = list(csv.DictReader(manifest.open(encoding="utf-8")))
        assert rows[0]["source_sha256"] == sha256_of(source)
        assert rows[0]["xbench_version"] == __version__

    def test_one_row_per_source_file(self, tmp_path):
        s1 = tmp_path / "a.nor"
        s2 = tmp_path / "b.nor"
        s1.write_text("1", encoding="utf-8")
        s2.write_text("2", encoding="utf-8")
        manifest = tmp_path / "manifest.csv"

        append_manifest(manifest, [
            ManifestRow(tmp_path / "combined.png", (s1, s2), {}),
        ])

        rows = list(csv.DictReader(manifest.open(encoding="utf-8")))
        assert {row["source_path"] for row in rows} == {str(s1), str(s2)}
