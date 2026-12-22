from __future__ import annotations

import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from xafs_software.cli import main
from xafs_software.readers import read_table
from xafs_software.wavelet import (
    AthenaData,
    WTConfig,
    _legacy_hanning_window,
    default_output_path,
    inspect_athena_chik,
    read_athena_chik,
    transform,
    write_wt_artifacts,
)


class WaveletTransformTest(unittest.TestCase):
    def setUp(self) -> None:
        self.k = np.arange(0.0, 5.0 + 0.05, 0.05)
        self.reference = np.sin(2.0 * 1.5 * self.k) * np.exp(-0.025 * self.k * self.k)
        self.sample = self.reference + 0.3 * np.sin(2.0 * 2.8 * self.k + 0.4)

    def _write_marked(self, path: Path) -> None:
        rows = ["k energy reference sample"]
        rows.extend(
            "{:.2f} {:.4f} {:.10f} {:.10f}".format(k, 7112.0 + k, ref, sample)
            for k, ref, sample in zip(self.k, self.reference, self.sample)
        )
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def test_inspection_detects_k3_and_excludes_energy_column(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "marked.chik3"
            self._write_marked(path)

            info = inspect_athena_chik(path)
            data = read_athena_chik(path)

            self.assertEqual(info.source_k_weight, 3)
            self.assertEqual(info.suggested_k_column, 0)
            self.assertEqual(info.suggested_chi_columns, (2, 3))
            self.assertEqual(data.column_numbers, (3, 4))
            self.assertEqual(data.column_labels, ("reference", "sample"))
            self.assertEqual(data.chi.shape, (len(self.k), 2))

    def test_morlet_coefficients_match_wtexafs_021_workflow(self) -> None:
        config = WTConfig(
            k_min=1.0,
            k_max=4.0,
            delta_k=0.05,
            r_min=0.5,
            r_max=1.5,
            delta_r=0.25,
            sigma=1.0,
            eta=10.0,
            compatibility_mode=True,
        )
        data = AthenaData(
            k=self.k,
            chi=self.sample,
            column_numbers=(2,),
            column_labels=("sample",),
        )
        result = transform(data, config)

        delta_k = self.k[1] - self.k[0]
        half_count = int(0.5 / delta_k)
        window_values = np.hanning((2 * half_count + 1) * 2 - 1)
        lower_index = int((1.0 - self.k[0]) / delta_k)
        upper_index = int((4.0 - self.k[0]) / delta_k)
        a, b = lower_index - half_count, lower_index + half_count + 1
        c, d = upper_index - half_count, upper_index + half_count + 1
        taper: list[float] = []
        j = 0
        for index in range(len(self.k)):
            if index in np.arange(0, a):
                taper.append(0.0)
            elif index in np.arange(a, b):
                taper.append(float(window_values[j]))
                j += 1
            elif index in np.arange(b, c):
                taper.append(1.0)
            elif index in np.arange(c, d):
                taper.append(float(window_values[j]))
                j -= 1
            else:
                taper.append(0.0)

        extended_k = np.arange(-9.0, 14.0 + 0.05, 0.05)
        interpolated = np.interp(
            extended_k,
            self.k,
            self.sample * np.asarray(taper),
            left=0.0,
            right=0.0,
        )
        r_values = np.arange(0.5, 1.5 + 0.25, 0.25)
        expected = []
        center = 2.5
        for r_value in r_values:
            scaled = 2.0 * r_value * (extended_k - center) / 10.0
            wavelet = (
                1.0
                / (math.sqrt(2.0 * math.pi) * 1.0)
                * np.exp(1j * 10.0 * scaled)
                * np.exp(-(scaled * scaled) / 2.0)
            )
            energy = math.sqrt(2.0 * r_value / 10.0)
            expected.append(np.abs(np.convolve(interpolated, wavelet, "same") * 0.05 * energy))

        np.testing.assert_allclose(result.k, extended_k, rtol=0.0, atol=0.0)
        np.testing.assert_allclose(result.r, r_values, rtol=0.0, atol=0.0)
        np.testing.assert_allclose(result.magnitude[0], np.asarray(expected), rtol=1e-13, atol=1e-14)

    def test_high_resolution_fft_path_matches_direct_convolution(self) -> None:
        k = np.arange(0.0, 5.0 + 0.01, 0.01)
        signal = np.sin(2.0 * 2.2 * k) * np.exp(-0.025 * k * k)
        config = WTConfig(
            k_min=1.0,
            k_max=4.0,
            delta_k=0.01,
            r_min=0.5,
            r_max=0.6,
            delta_r=0.1,
            sigma=1.0,
            eta=10.0,
            compatibility_mode=True,
        )
        data = AthenaData(k=k, chi=signal, column_numbers=(2,), column_labels=("sample",))
        result = transform(data, config)

        taper = _legacy_hanning_window(k, 1.0, 4.0, 0.5)
        extended_k = np.arange(-9.0, 14.0 + 0.01, 0.01)
        interpolated = np.interp(extended_k, k, signal * taper, left=0.0, right=0.0)
        expected = []
        for r_value in np.arange(0.5, 0.6 + 0.1, 0.1):
            scaled = 2.0 * r_value * (extended_k - 2.5) / 10.0
            wavelet = (
                1.0 / math.sqrt(2.0 * math.pi)
                * np.exp(1j * 10.0 * scaled)
                * np.exp(-(scaled * scaled) / 2.0)
            )
            expected.append(
                np.abs(np.convolve(interpolated, wavelet, "same") * 0.01 * math.sqrt(2.0 * r_value / 10.0))
            )
        np.testing.assert_allclose(result.magnitude[0], np.asarray(expected), rtol=1e-12, atol=1e-13)

    def test_artifacts_have_expected_name_and_are_readable_by_pipeline(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "marked.chik3"
            self._write_marked(path)
            config = WTConfig(
                k_min=1.0,
                k_max=4.0,
                delta_k=0.05,
                r_min=0.5,
                r_max=1.5,
                delta_r=0.25,
            )

            artifacts = write_wt_artifacts(path, config=config, cmap="magma", dpi=72)
            frame = read_table(artifacts.txt_path)
            parameters = json.loads(artifacts.parameters_path.read_text(encoding="utf-8"))

            self.assertEqual(default_output_path(path).name, "wt_marked_MULTIPLE.txt")
            self.assertEqual(list(frame.columns), ["k", "R", "reference", "sample"])
            self.assertGreater(len(frame), 10)
            self.assertEqual(parameters["columns"], [3, 4])
            self.assertEqual(parameters["source_k_weight"], 3)
            self.assertEqual(len(artifacts.image_paths), 2)
            self.assertTrue(all(image.exists() and image.stat().st_size > 1000 for image in artifacts.image_paths))

    def test_cli_wt_command_creates_exact_output_filename(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "marked.chik3"
            self._write_marked(path)
            config_path = root / "config.yaml"
            config_path.write_text("plots:\n  dpi: 72\n  wt_cmap: magma\n", encoding="utf-8")

            exit_code = main(
                [
                    "wt",
                    str(path),
                    "--config",
                    str(config_path),
                    "--k-min",
                    "1",
                    "--k-max",
                    "4",
                    "--r-min",
                    "0.5",
                    "--r-max",
                    "1.5",
                    "--delta-r",
                    "0.25",
                ]
            )

            self.assertEqual(exit_code, 0)
            self.assertTrue((root / "wt_marked_MULTIPLE.txt").exists())
            self.assertTrue((root / "wt_marked_MULTIPLE_parameters.json").exists())

    def test_gui_style_run_uses_wt_folder_and_overwrites_without_eager_png(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "input" / "marked.chik3"
            path.parent.mkdir()
            self._write_marked(path)
            output_dir = root / "selected-output" / "WT"
            first = WTConfig(
                k_min=1.0,
                k_max=4.0,
                delta_k=0.05,
                r_min=0.5,
                r_max=1.5,
                delta_r=0.25,
                eta=10.0,
            )
            second = WTConfig(
                k_min=1.0,
                k_max=4.0,
                delta_k=0.05,
                r_min=0.5,
                r_max=1.5,
                delta_r=0.25,
                eta=8.0,
            )

            first_artifacts = write_wt_artifacts(
                path, config=first, output_dir=output_dir, export_images=False
            )
            first_text = first_artifacts.txt_path.read_text(encoding="utf-8")
            second_artifacts = write_wt_artifacts(
                path, config=second, output_dir=output_dir, export_images=False
            )
            second_text = second_artifacts.txt_path.read_text(encoding="utf-8")

            self.assertEqual(first_artifacts.txt_path, second_artifacts.txt_path)
            self.assertEqual(first_artifacts.txt_path.parent.name, "WT")
            self.assertEqual(first_artifacts.txt_path.name, "wt_marked_MULTIPLE.txt")
            self.assertEqual(second_artifacts.image_paths, ())
            self.assertNotEqual(first_text, second_text)
            parameters = json.loads(second_artifacts.parameters_path.read_text(encoding="utf-8"))
            self.assertEqual(parameters["eta"], 8.0)


if __name__ == "__main__":
    unittest.main()
