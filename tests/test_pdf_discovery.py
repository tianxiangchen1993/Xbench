"""Exact-path PDF discovery for files, directories, and rejected inputs."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from xbench_core.discovery import PdfDiscoveryRejectReason, discover_pdf_inputs
from xbench_core.kinds import DataKind


def non_regular_path(tmp_path: Path) -> Path:
    """A real path that exists but is neither a regular file nor a directory."""
    windows_device = Path("NUL")
    if windows_device.exists() and not windows_device.is_file() and not windows_device.is_dir():
        return windows_device
    if hasattr(os, "mkfifo"):
        fifo = tmp_path / "non_regular_fifo"
        try:
            os.mkfifo(fifo)
        except OSError as exc:
            pytest.skip(f"cannot create platform non-regular path: {exc}")
        if not fifo.is_file() and not fifo.is_dir():
            return fifo
    pytest.skip("platform cannot provide a non-regular filesystem path")


class TestPdfInputDiscovery:
    def test_classifies_explicit_files_and_directories_in_stable_order(self, tmp_path):
        """Given mixed exact inputs, when discovered, then only PDF kinds are accepted."""
        nested = tmp_path / "nested"
        nested.mkdir()
        files = {
            "b-qmax20.sq": DataKind.SQ,
            "a-qmax20.iq": DataKind.IQ,
            "c-qmax20.fq": DataKind.FQ,
            "d-qmax20.gr": DataKind.GR,
            "e-qmax20.lorch.gr": DataKind.GR_LORCH,
            "f-qmax20.fgr": DataKind.FGR,
        }
        for name in files:
            (nested / name).write_text("not numeric content\n", encoding="utf-8")
        (nested / "xrd.xy").write_text("1 2\n", encoding="utf-8")
        (nested / "xrd.xye").write_text("1 2 3\n", encoding="utf-8")

        result = discover_pdf_inputs([nested / "f-qmax20.fgr", nested, nested / "a-qmax20.iq"])

        assert [(item.path.name, item.kind) for item in result.accepted] == [
            ("a-qmax20.iq", DataKind.IQ),
            ("b-qmax20.sq", DataKind.SQ),
            ("c-qmax20.fq", DataKind.FQ),
            ("d-qmax20.gr", DataKind.GR),
            ("e-qmax20.lorch.gr", DataKind.GR_LORCH),
            ("f-qmax20.fgr", DataKind.FGR),
        ]
        assert [(item.path.name, item.reason) for item in result.rejected] == [
            ("xrd.xy", PdfDiscoveryRejectReason.UNSUPPORTED),
            ("xrd.xye", PdfDiscoveryRejectReason.UNSUPPORTED),
        ]

    def test_deduplicates_by_canonical_path(self, tmp_path):
        """Given duplicate spellings, when discovered, then each source appears once."""
        nested = tmp_path / "nested"
        nested.mkdir()
        path = nested / "sample-qmax20.gr"
        path.write_text("1 2\n", encoding="utf-8")

        result = discover_pdf_inputs([path, nested, path])

        assert [item.path for item in result.accepted] == [path.resolve()]
        assert result.rejected == ()

    def test_reports_missing_non_file_and_unsupported_paths(self, tmp_path):
        """Given invalid exact inputs, when discovered, then each rejection is structured."""
        missing = tmp_path / "missing.gr"
        unsupported = tmp_path / "sample.xye"
        unsupported.write_text("1 2 3\n", encoding="utf-8")
        not_regular = non_regular_path(tmp_path)

        result = discover_pdf_inputs([missing, unsupported, not_regular])

        expected = [
            (missing.resolve(), PdfDiscoveryRejectReason.MISSING),
            (unsupported.resolve(), PdfDiscoveryRejectReason.UNSUPPORTED),
            (not_regular.resolve(strict=False), PdfDiscoveryRejectReason.NON_FILE),
        ]
        assert [(item.path, item.reason) for item in result.rejected] == sorted(expected)
        assert result.accepted == ()

    def test_discovery_does_not_read_or_modify_source_bytes(self, tmp_path):
        """Given malformed numeric contents, when discovered, then bytes stay unchanged."""
        path = tmp_path / "bad-but-valid-kind-qmax20.gr"
        path.write_text("this is not a numeric table\n", encoding="utf-8")
        before = hashlib.sha256(path.read_bytes()).hexdigest()

        result = discover_pdf_inputs([path])

        assert [(item.path, item.kind) for item in result.accepted] == [
            (path.resolve(), DataKind.GR)
        ]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == before
