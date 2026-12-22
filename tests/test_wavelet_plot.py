"""xbench_plot.wavelet — reading and previewing wt_marked_*.txt (WT-EXAFS)."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("matplotlib")

from xbench_core.discovery import FoundFile, SampleGroup
from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_plot.wavelet import preview_wavelet, wavelet_spectra


def write_wt_file(path, k, r, columns: dict[str, np.ndarray]) -> None:
    """A file shaped like XAFS-Software's ``export_wt_txt`` output."""
    labels = list(columns)
    lines = [
        "# WT.Parameters: columns=2,3; wavelet=Morlet; k_weight=2; sigma=1; eta=5; n_order=0",
        "# k R " + " ".join(labels),
    ]
    for rv in r:
        for kv in k:
            row = [f"{kv:.4f}", f"{rv:.4f}"]
            for label in labels:
                index_k = list(k).index(kv)
                index_r = list(r).index(rv)
                row.append(f"{columns[label][index_r, index_k]:.6f}")
            lines.append(" ".join(row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestWaveletSpectra:
    def test_reads_named_columns_and_pivots_the_grid(self, tmp_path):
        k = np.array([0.0, 1.0, 2.0])
        r = np.array([0.0, 1.0])
        reference = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
        sample = np.array([[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]])
        path = tmp_path / "wt_marked_MULTIPLE.txt"
        write_wt_file(path, k, r, {"reference": reference, "sample": sample})

        spectra = wavelet_spectra(path)

        assert [s.label for s in spectra] == ["reference", "sample"]
        assert np.allclose(spectra[0].k, k)
        assert np.allclose(spectra[0].r, r)
        assert np.allclose(spectra[0].magnitude, reference)
        assert np.allclose(spectra[1].magnitude, sample)

    def test_rejects_a_file_with_no_usable_column(self, tmp_path):
        path = tmp_path / "wt_marked_MULTIPLE.txt"
        path.write_text("# k R\n0.0 0.0\n1.0 0.0\n", encoding="utf-8")
        with pytest.raises(DataFormatError):
            wavelet_spectra(path)


class TestPreviewWavelet:
    def test_draws_one_panel_per_spectrum_across_every_file(self, tmp_path):
        k = np.array([0.0, 1.0, 2.0])
        r = np.array([0.0, 1.0])
        reference = np.full((2, 3), 1.0)
        sample = np.full((2, 3), 2.0)
        path = tmp_path / "wt_marked_MULTIPLE.txt"
        write_wt_file(path, k, r, {"reference": reference, "sample": sample})

        found = FoundFile(path=path, kind=DataKind.WAVELET, sample_id="S1")
        group = SampleGroup(sample_id="S1", files=[found])

        result = preview_wavelet(group)

        assert result.curve_count == 2  # Preview all data — both columns drawn
        assert len(result.figure.axes) >= 2
        assert not result.warnings

    def test_empty_group_returns_a_placeholder_not_an_exception(self):
        group = SampleGroup(sample_id="S1", files=[])
        result = preview_wavelet(group)
        assert result.curve_count == 0
