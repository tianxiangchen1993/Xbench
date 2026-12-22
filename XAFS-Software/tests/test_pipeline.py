from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import os
import re
import unittest
import sys
import types
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

import pandas as pd
import numpy as np
from PIL import Image
import yaml

from xafs_software import plots as plot_module
from xafs_software.cli import main
from xafs_software.config import DEFAULT_CONFIG, load_config
from xafs_software import style
from xafs_software import origin_panels
from xafs_software.discovery import discover_samples
from xafs_software.lcf import read_lcf_file
from xafs_software.models import SampleFiles, SampleResult
from xafs_software.pipeline import run_pipeline
from xafs_software.readers import numeric_xy_series, read_artemis_metadata, read_table
from xafs_software.xas_edges import resolve_xas_edge


class PipelineTest(unittest.TestCase):
    def test_default_config_exposes_plot_setup_keys(self) -> None:
        plots = DEFAULT_CONFIG["plots"]
        report = DEFAULT_CONFIG["report"]

        self.assertEqual(plots["dpi"], 600)
        self.assertEqual(plots["k_range"], [0.0, 12.0])
        self.assertEqual(plots["r_range"], [0.0, 4.0])
        # discovery matches Athena's k3-weighted exports, so k3 is the default
        self.assertEqual(plots["k_weight"], 3)
        self.assertEqual(plots["wt_cmap"], "magma")
        self.assertEqual(load_config(None)["plots"]["wt_cmap"], "magma")
        self.assertEqual(report["profile"], "default")
        self.assertEqual(report["language"], "en")
        self.assertEqual(report["structure_reference"], None)
        self.assertEqual(report["template_style"], "default")
        self.assertTrue(DEFAULT_CONFIG["lcf"]["enabled"])
        self.assertEqual(DEFAULT_CONFIG["lcf"]["label_mode"], "original")

    def test_discovers_sample_folder(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "input" / "SampleA" / "EKR"
            sample.mkdir(parents=True)
            (sample / "marked.nor").write_text("energy mu\n1 0.1\n2 0.4\n", encoding="utf-8")

            samples = discover_samples(root / "input")

            self.assertEqual([item.name for item in samples], ["SampleA"])
            self.assertIn("xanes", samples[0].files)

    def test_discovers_exafs_fitting_roles_separately_from_ekr(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ekr = root / "input" / "EKR"
            exafs = root / "input" / "EXAFS"
            generated = root / "input" / "batch_xafs_outputs_v3"
            ekr.mkdir(parents=True)
            exafs.mkdir()
            generated.mkdir()
            (ekr / "marked.chik3").write_text("k energy sample\n0 100 0\n", encoding="utf-8")
            (ekr / "marked.chir_mag").write_text("r sample\n0 0\n", encoding="utf-8")
            (exafs / "Ru_foil.k3").write_text("k chi fit\n0 0 0\n", encoding="utf-8")
            (exafs / "Ru_foil.rmag").write_text("R chir_mag fit\n0 1 1\n", encoding="utf-8")
            (exafs / "Ru_foil.rre").write_text("R chir_re fit\n0 1 1\n", encoding="utf-8")
            (generated / "old_fit_k.csv").write_text("k chi fit\n0 0 0\n", encoding="utf-8")

            excluded = set(DEFAULT_CONFIG["discovery"]["exclude_dirs"])
            samples = {item.name: item for item in discover_samples(root / "input", excluded)}

            self.assertEqual(sorted(samples), ["EKR", "EXAFS"])
            self.assertIn("k_space", samples["EKR"].files)
            self.assertIn("r_magnitude", samples["EKR"].files)
            self.assertNotIn("fit_k", samples["EKR"].files)
            self.assertIn("fit_k", samples["EXAFS"].files)
            self.assertIn("fit_rmag", samples["EXAFS"].files)
            self.assertIn("fit_rre", samples["EXAFS"].files)
            self.assertNotIn("k_space", samples["EXAFS"].files)
            self.assertNotIn("r_magnitude", samples["EXAFS"].files)

    def test_artemis_fitting_reader_uses_column_headers_and_metadata(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "Ru_foil.k3"
            path.write_text(
                "# XDI/1.0 Artemis/0.9.26\n"
                "# Element.edge: K\n"
                "# Element.symbol: Ru\n"
                "# Column.1: k inverse Angstrom\n"
                "# Column.2: chi\n"
                "# Column.3: fit\n"
                "# Column.4: residual\n"
                "# Artemis.data_name: Ru foil\n"
                "# Artemis.k_range: 2 - 14\n"
                "0.0 0.1 0.2 0.01\n"
                "0.1 0.3 0.4 -0.02\n",
                encoding="utf-8",
            )

            parsed = read_table(path)
            metadata = read_artemis_metadata(path)

            self.assertEqual(list(parsed.columns), ["k", "chi", "fit", "residual"])
            self.assertEqual(parsed["fit"].tolist(), [0.2, 0.4])
            self.assertEqual(metadata["Element.symbol"], "Ru")
            self.assertEqual(metadata["Artemis.k_range"], "2 - 14")

    # --- header-stripped files must import exactly like header-bearing ones ---

    ATHENA_HEADER = (
        "# XDI/1.0 Demeter/0.9.26\n"
        "# Element.symbol: Cu\n"
        "# Element.edge: K\n"
        "# Column.1: k inverse Angstrom\n"
        "# Column.2: energy eV\n"
        "# Column.3: SampleA\n"
        "# Column.4: SampleB\n"
        "#------------------------\n"
        '#  "k energy  SampleA  SampleB\n'
    )
    # A real Athena export sweeps k from 0 upwards while energy climbs by
    # hundreds of eV, which is how the companion energy column is recognised
    # once the header naming it has been stripped.
    ATHENA_ROWS = (
        "  0.0000000        8962.8434       -0.1000000       -0.2000000\n"
        "  0.50000000E-01   9062.8529       -0.1100000       -0.2100000\n"
        "  0.10000000       9262.8815       -0.1200000       -0.2200000\n"
        "  0.15000000       9562.9291       -0.1300000       -0.2300000\n"
    )

    def _write_chik3(self, root: Path, name: str, text: str) -> Path:
        path = root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_header_stripped_file_keeps_every_data_row(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with_header = self._write_chik3(root, "with.chik3", self.ATHENA_HEADER + self.ATHENA_ROWS)
            stripped = self._write_chik3(root, "stripped.chik3", self.ATHENA_ROWS)

            headed = read_table(with_header)
            bare = read_table(stripped)

            # The stripped file must not lose its first data row to a header row.
            self.assertEqual(len(headed), 4)
            self.assertEqual(len(bare), 4)
            self.assertEqual(headed.shape[1], bare.shape[1])
            self.assertEqual(
                headed.to_numpy(dtype=float).tolist(),
                bare.to_numpy(dtype=float).tolist(),
            )

    def test_header_stripped_file_recovers_k_and_energy_column_names(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stripped = self._write_chik3(root, "stripped.chik3", self.ATHENA_ROWS)

            frame = read_table(stripped)

            self.assertEqual(list(frame.columns), ["k", "energy", "col3", "col4"])
            # energy is the Athena companion column and must not be plotted
            series = numeric_xy_series(frame, x_columns=("k",), skip_y_columns=("energy",))
            self.assertEqual([label for label, _x, _y in series], ["col3", "col4"])

    def test_header_stripped_and_header_bearing_files_select_the_same_curves(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with_header = self._write_chik3(root, "with.chik3", self.ATHENA_HEADER + self.ATHENA_ROWS)
            stripped = self._write_chik3(root, "stripped.chik3", self.ATHENA_ROWS)

            headed = numeric_xy_series(read_table(with_header), x_columns=("k",), skip_y_columns=("energy",))
            bare = numeric_xy_series(read_table(stripped), x_columns=("k",), skip_y_columns=("energy",))

            self.assertEqual(len(headed), len(bare))
            for (_head_label, head_x, head_y), (_bare_label, bare_x, bare_y) in zip(headed, bare):
                self.assertEqual(head_x.tolist(), bare_x.tolist())
                self.assertEqual(head_y.tolist(), bare_y.tolist())

    def test_uncommented_athena_summary_line_loses_its_stray_quote(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # A user who deletes the '#' characters leaves Athena's opening quote behind.
            path = self._write_chik3(root, "plain.chik3", '"k energy  SampleA  SampleB\n' + self.ATHENA_ROWS)

            frame = read_table(path)

            self.assertEqual(list(frame.columns), ["k", "energy", "SampleA", "SampleB"])

    def test_two_column_chi_file_does_not_gain_a_phantom_energy_column(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self._write_chik3(
                root,
                "pair.chik3",
                "  0.0   -0.10\n  0.05  -0.11\n  0.10  -0.12\n  0.15  -0.13\n",
            )

            frame = read_table(path)

            self.assertEqual(list(frame.columns), ["k", "col2"])
            self.assertEqual(len(frame), 4)

    def test_athena_derivative_is_discovered_as_der_and_nder(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            rows = "energy s1 s2\n8800 -571.3 2030.4\n8801 -1692.0 -2544.7\n8802 -682.3 -1795.4\n"
            (data / "marked.der").write_text(rows, encoding="utf-8")
            (data / "marked.nder").write_text(rows, encoding="utf-8")

            samples = discover_samples(root / "input", set())

            self.assertEqual(len(samples), 1)
            names = sorted(path.name for path in samples[0].files.get("derivative", []))
            self.assertEqual(names, ["marked.der", "marked.nder"])

    def test_der_file_reaches_the_origin_export(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.der").write_text(
                "energy s1 s2\n"
                "8800 -571.3 2030.4\n"
                "8801 -1692.0 -2544.7\n"
                "8802 -682.3 -1795.4\n"
                "8803 1004.0 3669.2\n",
                encoding="utf-8",
            )
            config_path = root / "config.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {"project": {"data_root": str(root / "input"), "output_root": str(root / "output")}}
                ),
                encoding="utf-8",
            )
            fake_origin = FakeOriginModule()
            fake_origin.user_files = str(root / "uf")

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                run_pipeline(config_path, origin_only=True)

            self.assertEqual([sheet.lname for sheet in fake_origin.sheets], ["SampleA_derivative_marked"])
            self.assertEqual(len(fake_origin.graphs), 1)
            self.assertIn("Derivative XANES", fake_origin.graphs[0]["lname"])
            # energy is the x axis, both samples are plotted
            self.assertEqual(fake_origin.sheets[0].axis_spec, "xyy")
            self.assertEqual(len([plot for plot in fake_origin.plots if plot["type"] == "l"]), 2)

    # --- one source of truth for ranges, colours, and k-weight labels ---

    def test_configured_ranges_reach_every_renderer(self) -> None:
        plots = {"k_range": [1.0, 9.0], "r_range": [0.5, 5.0]}

        self.assertEqual(style.k_range(plots), (1.0, 9.0))
        self.assertEqual(style.r_range(plots), (0.5, 5.0))
        # the wavelet maps follow the same keys unless overridden
        self.assertEqual(style.wt_k_range(plots), (1.0, 9.0))
        self.assertEqual(style.wt_r_range(plots), (0.5, 5.0))

        overridden = dict(plots, wt_r_min=1.0, wt_r_max=6.0)
        self.assertEqual(style.r_range(overridden), (0.5, 5.0))
        self.assertEqual(style.wt_r_range(overridden), (1.0, 6.0))

    def test_origin_axis_ranges_follow_the_config(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chir_mag").write_text(
                "r sample\n1 0.1\n2 0.9\n3 0.4\n4 0.2\n", encoding="utf-8"
            )
            config_path = root / "config.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {
                        "project": {"data_root": str(root / "input"), "output_root": str(root / "output")},
                        "plots": {"r_range": [0.5, 5.0]},
                    }
                ),
                encoding="utf-8",
            )
            fake_origin = FakeOriginModule()
            fake_origin.user_files = str(root / "uf")

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                run_pipeline(config_path, origin_only=True)

            self.assertTrue(
                any("layer.x.from=0.5; layer.x.to=5;" in c for c in fake_origin.layer_commands),
                fake_origin.layer_commands,
            )

    def test_k_weight_comes_from_the_file_extension(self) -> None:
        self.assertEqual(style.k_weight({"k_weight": 2}, "marked.chik3"), 3)
        self.assertEqual(style.k_weight({"k_weight": 3}, "marked.chik2"), 2)
        # Artemis fit exports encode the weight too: .k2/.k3 and -k2 R files
        self.assertEqual(style.k_weight({"k_weight": 3}, "Sample0-1.k2"), 2)
        self.assertEqual(style.k_weight({"k_weight": 2}, "Sample0-1.k3"), 3)
        self.assertEqual(style.k_weight({"k_weight": 3}, "Sample0-1-k2.rmag"), 2)
        self.assertEqual(style.k_weight({"k_weight": 3}, "Sample0-1-k2.rre"), 2)
        # files that do not encode a weight fall back to the config
        self.assertEqual(style.k_weight({"k_weight": 2}, "marked.rmag"), 2)
        self.assertEqual(style.k_weight({}, None), style.DEFAULT_K_WEIGHT)

    def test_k2_and_k3_fit_datasets_are_both_plotted_with_matching_axes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "EXAFS-fitting"
            data.mkdir()

            def write_fit(name: str, weight: int, header: str) -> Path:
                path = data / name
                path.write_text(
                    "# Artemis.data_name: Sample0-1\n"
                    f"# Artemis.output_kweight: {weight}\n"
                    f"# {header}\n"
                    "0 0.1 0.2 0.1\n1 0.3 0.4 0.1\n2 -0.2 -0.1 0.1\n",
                    encoding="utf-8",
                )
                return path

            files = {
                "fit_k": [
                    write_fit("Sample0-1.k2", 2, "k chi fit residual"),
                    write_fit("Sample0-1.k3", 3, "k chi fit residual"),
                ],
                "fit_rmag": [
                    write_fit("Sample0-1-k2.rmag", 2, "R chir_mag fit residual"),
                    write_fit("Sample0-1.rmag", 3, "R chir_mag fit residual"),
                ],
                "fit_rre": [
                    write_fit("Sample0-1-k2.rre", 2, "R chir_re fit residual"),
                    write_fit("Sample0-1.rre", 3, "R chir_re fit residual"),
                ],
            }
            sample = SampleFiles(name="insitu", root=data, files=files)
            result = SampleResult(sample=sample)

            axes = []
            real_subplots = plot_module.plt.subplots

            def capture_subplots(*args: Any, **kwargs: Any) -> Any:
                figure, axis = real_subplots(*args, **kwargs)
                axes.append(axis)
                return figure, axis

            with patch.object(plot_module.plt, "subplots", side_effect=capture_subplots):
                written = plot_module.write_fitting_figures(
                    result, root / "figures", {"dpi": 80, "k_weight": 3}
                )

            self.assertEqual(
                {path.name for path in written},
                {
                    "Sample0-1-k2_EXAFS_fit_kspace_K0to12.png",
                    "Sample0-1-k3_EXAFS_fit_kspace_K0to12.png",
                    "Sample0-1-k2_EXAFS_fit_Rspace_R0to4.png",
                    "Sample0-1-k3_EXAFS_fit_Rspace_R0to4.png",
                },
            )
            y_labels = [axis.get_ylabel() for axis in axes]
            # k-space y axes must say k^2 / k^3 with matching units, and the
            # R-space transform labels must follow (A^-3 for k2, A^-4 for k3)
            self.assertIn(style.kchi_label(2), y_labels)
            self.assertIn(style.kchi_label(3), y_labels)
            self.assertIn(style.chir_transform_label(2), y_labels)
            self.assertIn(style.chir_transform_label(3), y_labels)
            x_labels = [axis.get_xlabel() for axis in axes]
            self.assertEqual(x_labels.count(style.k_axis_label()), 2)
            self.assertEqual(x_labels.count(style.r_axis_label()), 2)

    def test_tab_separated_fit_table_with_stray_empty_field_is_parsed(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "fittingresult.csv"
            # Tab-separated despite the .csv name, a sample name containing a
            # space, and a stray empty field before R-range on most rows.
            path.write_text(
                "Sample\tPath\tC.N.(N)\tR(A)\tsigma2(A2)\tdE0(eV)\tR-factor\tS02\tK-range\tR-range\n"
                "Au foil\tAu-Au\t12.0(fix)\t2.863(3)\t0.0079(4)\t5.2(4)\t0.0055\t0.83(5)\t3.000-12.000\t \t1.5-3.5\n"
                "Sample1\tAu-Au\t9.6(5)\t2.829(4)\t0.0091(5)\t3.0(4)\t0.0071\t0.828(fix)\t3.000-12.000  \t1.5-3.5\n"
                "Sample4\tAu-Au\t8.9(7)\t2.823(5)\t0.0095(7)\t3.1(6)\t0.0156\t0.828(fix)\t3.000-12.000\t \t1.5-3.5\n",
                encoding="utf-8",
            )

            table = read_table(path)

            self.assertEqual(list(table["Sample"]), ["Au foil", "Sample1", "Sample4"])
            self.assertEqual(
                pd.to_numeric(table["R-factor"], errors="coerce").tolist(),
                [0.0055, 0.0071, 0.0156],
            )
            self.assertEqual(list(table["R-range"]), ["1.5-3.5"] * 3)
            self.assertEqual(list(table["K-range"]), ["3.000-12.000"] * 3)

    def test_xanes_y_axis_ignores_glitches_outside_the_window(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "insitu"
            data.mkdir()
            nor = data / "marked.nor"
            nor.write_text(
                "energy sample\n"
                "11889 0.0\n"
                "11919 0.6\n"
                "11949 1.0\n"
                "12500 4.2\n"
                "13442 -1.1\n",
                encoding="utf-8",
            )
            sample = SampleFiles(name="insitu", root=data, files={"xanes": [nor]})
            result = SampleResult(sample=sample)
            result.metadata["xanes_windows"] = [
                {
                    "file": str(nor),
                    "role": "xanes",
                    "element": "Au",
                    "edge": "L3",
                    "e0": 11919.0,
                    "xanes_window_ev": [11889.0, 11949.0],
                }
            ]

            axes = []
            real_subplots = plot_module.plt.subplots

            def capture_subplots(*args: Any, **kwargs: Any) -> Any:
                figure, axis = real_subplots(*args, **kwargs)
                axes.append(axis)
                return figure, axis

            with patch.object(plot_module.plt, "subplots", side_effect=capture_subplots):
                plot_module.write_xanes_figures(result, root / "figures", {"dpi": 80})

            self.assertEqual(len(axes), 1)
            y_low, y_high = axes[0].get_ylim()
            self.assertGreaterEqual(y_low, -0.2)
            self.assertLessEqual(y_high, 1.2)

    def test_overview_shows_k2_and_k3_panels_side_by_side(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "insitu"
            data.mkdir()
            nor = data / "marked.nor"
            nor.write_text("energy sample\n11919 0.5\n", encoding="utf-8")
            chik2 = data / "marked.chik2"
            chik2.write_text("k sample\n0 0.0\n3 0.4\n", encoding="utf-8")
            chik3 = data / "marked.chik3"
            chik3.write_text("k sample\n0 0.0\n3 1.2\n", encoding="utf-8")
            chir = data / "marked.chir_mag"
            chir.write_text("r sample\n0 0.0\n2.5 0.9\n", encoding="utf-8")
            sample = SampleFiles(
                name="insitu",
                root=data,
                files={"xanes": [nor], "k_space": [chik3, chik2], "r_magnitude": [chir]},
            )
            result = SampleResult(sample=sample)

            axes = []
            real_subplots = plot_module.plt.subplots

            def capture_subplots(*args: Any, **kwargs: Any) -> Any:
                figure, axis = real_subplots(*args, **kwargs)
                axes.append(axis)
                return figure, axis

            with patch.object(plot_module.plt, "subplots", side_effect=capture_subplots):
                plot_module.write_overview_figure(result, root / "figures", {"dpi": 80})

            panels = axes[0][:, 0]
            self.assertEqual(
                [axis.get_title() for axis in panels],
                ["XANES", "k-space (k2)", "k-space (k3)", "R-space"],
            )
            self.assertEqual(panels[1].get_ylabel(), style.kchi_label(2))
            self.assertEqual(panels[2].get_ylabel(), style.kchi_label(3))
            # The unmarked chir_mag follows the configured default weight
            # when both k2 and k3 companions exist.
            self.assertEqual(panels[3].get_ylabel(), style.chir_magnitude_label(3))

    def test_mislabelled_artemis_export_is_flagged_not_plotted_as_kspace(self) -> None:
        # Sample0-3_8-9 as exported by Artemis: the .k2 file actually holds
        # R-space chir_re columns, and the -k2.rmag data column is identical
        # to the k3 export while its fit column is at k2 scale.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "insitu"
            data.mkdir()
            header = "# Artemis.output_kweight: {weight}\n# R chir_mag fit residual\n"
            files = {
                "fit_k": [],
                "fit_rmag": [],
                "fit_rre": [],
            }
            k2 = data / "Sample0-3_8-9.k2"
            k2.write_text(
                "# Artemis.output_kweight: 2\n# R chir_re fit residual\n"
                "0.0 0.1 0.05 0.0\n2.5 -0.4 0.29 0.0\n",
                encoding="utf-8",
            )
            files["fit_k"].append(k2)
            for name, weight, fit_peak in (
                ("Sample0-3_8-9-k2.rmag", 2, 0.29),
                ("Sample0-3_8-9.rmag", 3, 1.67),
            ):
                path = data / name
                path.write_text(
                    header.format(weight=weight)
                    + f"0.0 0.1 0.05 0.0\n2.5 1.63 {fit_peak} 0.0\n",
                    encoding="utf-8",
                )
                files["fit_rmag"].append(path)
            sample = SampleFiles(name="insitu", root=data, files=files)
            result = SampleResult(sample=sample)

            written = plot_module.write_fitting_figures(result, root / "figures", {"dpi": 80})

            names = [path.name for path in written]
            self.assertNotIn("Sample0-3_8-9-k2_EXAFS_fit_kspace_K0to12.png", names)
            self.assertTrue(
                any("Sample0-3_8-9.k2" in warning and "R-space" in warning for warning in result.warnings),
                result.warnings,
            )
            self.assertTrue(
                any("identical" in warning and "Sample0-3_8-9" in warning for warning in result.warnings),
                result.warnings,
            )

    def test_axis_labels_track_the_k_weight_in_both_renderers(self) -> None:
        self.assertIn("3", style.kchi_label(3))
        self.assertIn("-3", style.kchi_label(3))
        self.assertIn("-4", style.chir_magnitude_label(3))
        self.assertIn("-3", style.chir_magnitude_label(2))
        self.assertEqual(style.kchi_label(3, style.ORIGIN), r"k\+(3)\g(c)(k) (Å\+(-3))")
        self.assertEqual(style.chir_magnitude_label(2, style.ORIGIN), r"|\g(c)(R)| (Å\+(-3))")
        # unweighted chi(k) is dimensionless
        self.assertNotIn("Å", style.kchi_label(0))

    def test_figures_and_origin_share_one_curve_palette(self) -> None:
        from xafs_software import origin_project

        self.assertEqual(origin_project.LINE_PALETTE, style.LINE_PALETTE)
        self.assertEqual(origin_project.DATA_COLOR, style.DATA_COLOR)
        self.assertEqual(origin_project.FIT_COLOR, style.FIT_COLOR)
        # Default fit colours everywhere (wiki originpro-code-rules.md):
        # obs red open circles, calc blue, diff grey.
        self.assertEqual(style.DATA_COLOR, "#D62728")
        self.assertEqual(style.FIT_COLOR, "#1F77B4")
        self.assertEqual(style.RESIDUAL_COLOR, "#7F7F7F")
        self.assertEqual(style.color_for_index(0), style.LINE_PALETTE[0])
        self.assertEqual(style.color_for_index(len(style.LINE_PALETTE)), style.LINE_PALETTE[0])

    def test_every_athena_k_weighting_is_discovered_highest_weight_first(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            rows = "k energy sample\n1 8990 0.1\n2 9000 0.2\n3 9020 0.3\n"
            for name in ("marked.chi", "marked.chik2", "marked.chik3"):
                (data / name).write_text(rows, encoding="utf-8")

            samples = discover_samples(root / "input", set())

            names = [path.name for path in samples[0].files["k_space"]]
            self.assertEqual(names, ["marked.chik3", "marked.chik2", "marked.chi"])
            # metrics must keep using the k3 export
            first = samples[0].first("k_space")
            assert first is not None
            self.assertEqual(first.name, "marked.chik3")

    def test_same_stem_k_space_files_get_distinct_origin_names(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            rows = "k energy sample\n1 8990 0.1\n2 9000 0.2\n3 9020 0.3\n"
            (data / "marked.chik3").write_text(rows, encoding="utf-8")
            (data / "marked.chik2").write_text(rows, encoding="utf-8")
            config_path = root / "config.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {"project": {"data_root": str(root / "input"), "output_root": str(root / "output")}}
                ),
                encoding="utf-8",
            )
            fake_origin = FakeOriginModule()
            fake_origin.user_files = str(root / "uf")

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                run_pipeline(config_path, origin_only=True)

            names = [sheet.lname for sheet in fake_origin.sheets]
            self.assertEqual(len(names), len(set(names)), names)
            self.assertIn("SampleA_k_space_marked_chik3", names)
            self.assertIn("SampleA_k_space_marked_chik2", names)

    def test_origin_merged_panel_graphs_are_created(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "exsitu"
            data.mkdir(parents=True)
            (data / "marked.nor").write_text(
                "energy Aufoil Sample1\n11900 0.1 0.1\n11919 0.6 0.6\n11940 1.0 1.0\n",
                encoding="utf-8",
            )
            (data / "marked.chik3").write_text(
                "k Aufoil Sample1\n1 0.1 0.1\n5 -2.0 -1.0\n10 3.0 1.5\n",
                encoding="utf-8",
            )
            (data / "marked.chir_mag").write_text(
                "r Aufoil Sample1\n1 0.1 0.1\n2.5 1.0 0.6\n4 0.1 0.1\n",
                encoding="utf-8",
            )
            (data / "wt_marked_MULTIPLE.txt").write_text(
                "x y Aufoil Sample1\n1 1 0.1 0.1\n5 2.7 1.0 0.6\n10 3 0.2 0.1\n",
                encoding="utf-8",
            )
            (data / "Sample1.k3").write_text(
                "# Artemis.output_kweight: 3\nk chi fit residual\n1 0.1 0.1 0\n5 -2 -1.9 0\n",
                encoding="utf-8",
            )
            (data / "Sample1.rmag").write_text(
                "# Artemis.output_kweight: 3\nR chir_mag fit residual\n1 0.1 0.1 0\n2.5 0.6 0.58 0\n",
                encoding="utf-8",
            )
            config_path = root / "config.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {"project": {"data_root": str(root / "input"), "output_root": str(root / "output")}}
                ),
                encoding="utf-8",
            )
            fake_origin = FakeOriginModule()
            fake_origin.user_files = str(root / "uf")

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                result = run_pipeline(config_path, origin_only=True)

            graph_names = [graph["lname"] for graph in fake_origin.graphs]
            self.assertTrue(any("EKR merged" in name for name in graph_names), graph_names)
            self.assertTrue(any("WT merged" in name for name in graph_names), graph_names)
            self.assertTrue(any("EXAFS fit merged" in name for name in graph_names), graph_names)
            # EKR 3 panels + WT 2 panels + fit k/R 2 panels use add_layer
            self.assertGreaterEqual(fake_origin.added_layers, 4)
            commands = "\n".join(fake_origin.layer_commands)
            self.assertIn("layer.fixed=1", commands)
            # PPTX objects include ticks and titles. Size the white page in
            # printer dots and put the smaller plot frames inside the objects.
            self.assertIn("page.kar=0;", commands)
            self.assertIn("page.basecolor=color(white)", commands)
            self.assertIn("page.width=11.721*page.resx; page.height=3.39*page.resy;", commands)
            self.assertIn("layer.width=3.0210; layer.height=2.4800; layer.left=0.7700; layer.top=0.2200;", commands)
            self.assertIn("layer.width=3.4800; layer.height=3.0500;", commands)
            self.assertIn("tr.Margin:=2", commands)
            images = [path for path in result.artifacts if path.suffix == ".png"]
            self.assertEqual(len(images), 3)
            for path in images:
                self.assertEqual(path.parent.name, "merged_png")
                with Image.open(path) as png:
                    self.assertEqual(png.mode, "RGB")
                    self.assertEqual(png.getpixel((0, 0)), (255, 255, 255))
                    self.assertEqual(png.getpixel((3, 3)), (255, 255, 255))
                    self.assertEqual(png.getpixel((4, 4)), (0, 0, 0))
                    self.assertAlmostEqual(png.info["dpi"][0], 600, places=1)
            self.assertIn("Aufoil", commands)
            self.assertIn("Sample1", commands)

    def test_origin_legend_avoids_peaks_and_crossing_segments(self) -> None:
        x = np.array([0., 0.2, 0.6, 1.])
        left_peak = np.array([0., 10., 1., 0.])
        lo, hi, right = origin_panels.legend_limits([(x, left_peak)], (0., 1.), 0.25, 0.3, True)
        self.assertTrue(right)
        self.assertEqual(lo, 0.)
        self.assertGreater(hi, 10.)
        # Neither endpoint lies in the displayed window, but the line
        # runs through both upper corners. It must sit below the legend.
        across = (np.array([-1., 2.]), np.array([9., 9.]))
        lo, hi, _ = origin_panels.legend_limits([(x, left_peak), across], (0., 1.), 0.25, 0.3, True)
        self.assertGreater(hi - 0.315 * (hi - lo), 9.)

    def test_origin_wt_grid_stays_on_page_with_axis_gutters(self) -> None:
        from xafs_software.origin_project import _wt_boxes

        for count in (1, 4, 7, 11):
            w, h, frames = origin_panels.canvas(_wt_boxes(count), wavelet=True)
            self.assertEqual(len(frames), count)
            for i, (x, y, width, height) in enumerate(frames):
                self.assertGreater(x, 0.45)
                self.assertLess(x + width, w)
                self.assertLess(y + height + 0.5, h)
                for x2, y2, _, _ in frames[i + 1:]:
                    if x == x2:
                        self.assertGreater(y2 - y - height, 0.6)
                    if y == y2:
                        self.assertGreater(x2 - x - width, 0.5)

    def test_origin_fit_merge_fills_full_width_when_r_space_is_missing(self) -> None:
        # A sample fitted at two k weights (k2 and k3) where only k2 has
        # R-space exports: the k3 dataset must not leave an empty, unstyled
        # placeholder layer in its merged fit graph (reported regression).
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "sample.k2").write_text(
                "# Artemis.output_kweight: 2\nk chi fit residual\n1 0.1 0.1 0\n5 -2 -1.9 0\n",
                encoding="utf-8",
            )
            (data / "sample.k3").write_text(
                "# Artemis.output_kweight: 3\nk chi fit residual\n1 0.1 0.1 0\n5 -2 -1.9 0\n",
                encoding="utf-8",
            )
            (data / "sample-k2.rmag").write_text(
                "# Artemis.output_kweight: 2\nR chir_mag fit residual\n1 0.1 0.1 0\n2.5 0.6 0.58 0\n",
                encoding="utf-8",
            )
            (data / "sample-k2.rre").write_text(
                "# Artemis.output_kweight: 2\nR chir_re fit residual\n1 0.1 0.1 0\n2.5 0.6 0.58 0\n",
                encoding="utf-8",
            )
            config_path = root / "config.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {"project": {"data_root": str(root / "input"), "output_root": str(root / "output")}}
                ),
                encoding="utf-8",
            )
            fake_origin = FakeOriginModule()
            fake_origin.user_files = str(root / "uf")

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                run_pipeline(config_path, origin_only=True)

            graph_names = [graph["lname"] for graph in fake_origin.graphs]
            self.assertTrue(any("sample-k2" in name for name in graph_names), graph_names)
            self.assertTrue(any("sample-k3" in name for name in graph_names), graph_names)
            commands = "\n".join(fake_origin.layer_commands)
            # the k3 panel (no R-space data) fills the full FIT_BOXES span...
            self.assertIn("layer.width=8.1800; layer.height=3.0500;", commands)
            # ...and still carries its dataset label, instead of a blank layer.
            self.assertIn('label -p 2 2 -s -n fitlabel "sample-k3"', commands)
            self.assertIn("fitlabel.y=layer.y.to+", commands)

    def test_edge_is_recovered_from_the_measured_e0(self) -> None:
        # A stripped-header file carries no Element.symbol and no element name,
        # and an EXAFS scan is too wide for the range-based guess.
        from xafs_software.xas_edges import resolve_xas_edge

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "marked.nor"
            path.write_text("energy sample\n8800 0.1\n9500 0.9\n9990 1.0\n", encoding="utf-8")

            self.assertIsNone(resolve_xas_edge("LQ-22", root, path, {}))
            resolved = resolve_xas_edge("LQ-22", root, path, {}, measured_e0=8982.2)
            assert resolved is not None
            self.assertEqual((resolved["element"], resolved["edge"]), ("Cu", "K"))
            self.assertEqual(resolved["source"], "measured_e0")
            # an E0 that matches nothing must stay unresolved
            self.assertIsNone(resolve_xas_edge("LQ-22", root, path, {}, measured_e0=1234.0))

    def test_pipeline_writes_report_and_figure(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            (data / "EKR").mkdir(parents=True)
            (data / "Fit").mkdir()
            (data / "EKR" / "marked.nor").write_text(
                "energy mu\n1 0.1\n2 0.2\n3 1.0\n",
                encoding="utf-8",
            )
            (data / "EKR" / "marked.nder").write_text(
                "energy dmu\n1 0.1\n2 0.9\n3 0.2\n",
                encoding="utf-8",
            )
            (data / "Fit" / "sample.k3").write_text(
                "k chi fit residual\n1 0.1 0.2 0.1\n2 -0.5 -0.4 0.1\n3 0.2 0.1 -0.1\n",
                encoding="utf-8",
            )
            (data / "Fit" / "sample.rmag").write_text(
                "R chir_mag fit residual\n1 0.2 0.3 0.1\n2 0.8 0.7 -0.1\n3 0.3 0.4 0.1\n",
                encoding="utf-8",
            )
            (data / "Fit" / "fittingresult.csv").write_text(
                "Path,CN,R factor\nA-B,4,0.01\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            self.assertEqual(len(result.samples), 1)
            self.assertTrue(result.report_path.exists())
            self.assertTrue(result.report_path.with_suffix(".docx").exists())
            self.assertTrue(result.report_path.with_suffix(".pptx").exists())
            self.assertTrue((root / "output" / "figures" / "SampleA_overview.png").exists())
            self.assertTrue((root / "output" / "figures" / "sample_EXAFS_fit_kspace_K0to12.png").exists())
            self.assertTrue((root / "output" / "figures" / "sample_EXAFS_fit_Rspace_R0to4.png").exists())
            manifest_text = result.manifest_path.read_text(encoding="utf-8")
            self.assertIn("xafs_report.docx", manifest_text)
            self.assertIn("xafs_report.pptx", manifest_text)

    def test_cli_output_root_controls_pptx_report_location(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chik3").write_text(
                "k energy sample\n"
                "1 100 0.1\n"
                "2 110 0.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "config-output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            custom_output = root / "chosen-output"
            output = StringIO()

            with redirect_stdout(output):
                exit_code = main(
                    [
                        "run",
                        "--config",
                        str(config_path),
                        "--output-root",
                        str(custom_output),
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertTrue((custom_output / "reports" / "xafs_report.pptx").exists())
            self.assertIn(str(custom_output / "reports" / "xafs_report.pptx"), output.getvalue())

    def test_structured_report_profile_writes_unicode_docx_structure(self) -> None:
        from docx import Document

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "Fe"
            data.mkdir(parents=True)
            (data / "marked.nor").write_text(
                "energy sample\n7092 0.1\n7112 1.0\n7162 0.2\n",
                encoding="utf-8",
            )
            (data / "marked.chik3").write_text(
                "k energy reference sample\n0 7112 0 0\n1 7120 0.1 0.2\n2 7130 0.2 0.4\n",
                encoding="utf-8",
            )
            (data / "marked.chir_mag").write_text(
                "r sample\n1 0.2\n2 0.8\n3 0.3\n",
                encoding="utf-8",
            )
            (data / "wt_marked_MULTIPLE.txt").write_text(
                "x y ref sample\n0 1 0.1 0.2\n1 1 0.3 0.4\n0 2 0.5 0.6\n1 2 0.7 0.8\n",
                encoding="utf-8",
            )
            (data / "sample.k3").write_text(
                "k chi fit residual\n0 0.1 0.1 0\n1 0.3 0.25 0.05\n2 0.2 0.22 -0.02\n",
                encoding="utf-8",
            )
            (data / "sample.rmag").write_text(
                "R chir_mag fit residual\n0 0.1 0.12 -0.02\n1 0.4 0.35 0.05\n2 0.2 0.22 -0.02\n",
                encoding="utf-8",
            )
            (data / "fittingresult.csv").write_text(
                "Sample,Path,CN,R,σ2,ΔE0,s02,R factor\nFe sample,Fe-O,4,1.98,0.003,1.2,0.85,0.01\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                },
                "plots": {
                    "wt_dpi": 80,
                },
                "report": {
                    "profile": "structured_xafs",
                    "language": "en",
                    "structure_reference": "pptx",
                    "template_style": "xafs_delivery",
                },
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)
            document = Document(str(result.report_path.with_suffix(".docx")))

            texts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
            joined = "\n".join(texts)
            self.assertIn("X-ray absorption fine structure (XAFS) analysis", joined)
            self.assertIn("1. XANES processing", joined)
            self.assertIn("2. Wavelet transform", joined)
            self.assertIn("3. EXAFS fitting", joined)
            self.assertIn("4. Methods for review", joined)
            self.assertIn("5. Suggested XAS references", joined)
            self.assertIn("Figure 1.", joined)
            self.assertIn("Figure 2.", joined)
            self.assertIn("Table 1. EXAFS fitting parameters at the Fe K-edge", joined)
            self.assertIn("Figure S1.", joined)
            self.assertIn("Summary", joined)
            header = [cell.text for cell in document.tables[0].rows[0].cells]
            self.assertEqual(header, ["Sample", "Path", "CN", "R/Å", "σ²", "ΔE0", "S0²", "R factor"])
            manifest_text = result.manifest_path.read_text(encoding="utf-8")
            self.assertIn("xafs_report.docx", manifest_text)

    def test_pipeline_ignores_energy_column_in_k_space_files(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chik3").write_text(
                "k energy reference sample\n"
                "1 100 0.1 0.3\n"
                "2 110 0.2 -2.0\n"
                "3 120 0.9 0.4\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            metrics = {metric.name: metric.value for metric in result.samples[0].metrics}
            self.assertEqual(metrics["k_peak"], 2.0)

    def test_pipeline_can_generate_origin_project(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chik3").write_text(
                "k energy reference sample\n"
                "1 100 0.1 0.3\n"
                "2 110 0.2 -2.0\n"
                "3 120 0.9 0.4\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            fake_origin = FakeOriginModule()

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                result = run_pipeline(config_path, generate_origin=True)

            self.assertIn(root / "output" / "origin" / "xafs_project.opju", result.artifacts)
            self.assertTrue((root / "output" / "origin" / "xafs_project.opju").exists())
            self.assertIn("xnyy", fake_origin.sheets[0].axis_spec)
            self.assertEqual(fake_origin.sheets[0].labels["G"], ["C1", "C2", "C3", "C4"])
            self.assertEqual(fake_origin.sheets[0].labels["L"], ["k", "energy", "reference", "sample"])
            self.assertEqual(fake_origin.sheets[0].labels["C"], ["k", "energy", "reference", "sample"])
            self.assertIn("luc", fake_origin.header_row_calls)
            self.assertIn({"colx": 0, "coly": 2, "colz": -1, "type": "l"}, fake_origin.plots)
            self.assertIn({"colx": 0, "coly": 3, "colz": -1, "type": "l"}, fake_origin.plots)
            self.assertNotIn({"colx": 0, "coly": 1, "type": "l"}, fake_origin.plots)
            self.assertEqual(fake_origin.group_count, 1)
            self.assertGreaterEqual(len(fake_origin.plot_styles), 2)
            self.assertGreater(len({plot.color for plot in fake_origin.plot_styles}), 1)
            self.assertTrue(
                all(plot.float_values.get("line.width") == 2.0 for plot in fake_origin.plot_styles)
            )

    def test_origin_only_run_writes_no_figures_or_report(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chik3").write_text(
                "k energy reference sample\n"
                "1 100 0.1 0.3\n"
                "2 110 0.2 -2.0\n"
                "3 120 0.9 0.4\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            with patch.dict(sys.modules, {"originpro": FakeOriginModule()}):
                result = run_pipeline(config_path, origin_only=True)

            output = root / "output"
            self.assertIn(output / "origin" / "xafs_project.opju", result.artifacts)
            self.assertTrue((output / "origin" / "xafs_project.opju").exists())
            self.assertIsNone(result.report_path)
            self.assertIsNone(result.manifest_path)
            self.assertFalse((output / "figures").exists())
            self.assertFalse((output / "tables").exists())
            self.assertFalse((output / "reports").exists())
            self.assertEqual(
                sorted(path.name for path in output.rglob("*") if path.is_file()),
                ["xafs_project.opju"],
            )

    def test_cli_origin_only_flag_skips_report_and_figures(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chik3").write_text(
                "k energy reference sample\n"
                "1 100 0.1 0.3\n"
                "2 110 0.2 -2.0\n"
                "3 120 0.9 0.4\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            output_text = StringIO()
            with patch.dict(sys.modules, {"originpro": FakeOriginModule()}), redirect_stdout(output_text):
                exit_code = main(["run", "--config", str(config_path), "--origin-only"])

            self.assertEqual(exit_code, 0)
            printed = output_text.getvalue()
            self.assertNotIn("Report:", printed)
            self.assertNotIn("Manifest:", printed)
            self.assertTrue((root / "output" / "origin" / "xafs_project.opju").exists())
            self.assertFalse((root / "output" / "figures").exists())

    def test_cli_prints_origin_skip_warning_when_originpro_is_missing(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chik3").write_text(
                "k energy reference sample\n"
                "1 100 0.1 0.3\n"
                "2 110 0.2 -2.0\n"
                "3 120 0.9 0.4\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            output = StringIO()

            with patch.dict(sys.modules, {"originpro": None}), redirect_stdout(output):
                exit_code = main(["run", "--config", str(config_path), "--origin"])

            self.assertEqual(exit_code, 0)
            self.assertIn(
                "Warning: Origin project skipped: OriginPro export requires OriginPro and the "
                "'originpro' Python package.",
                output.getvalue(),
            )

    # --- the Origin WT contour must use the colormap configured in the app ---

    def _run_wavelet_origin_export(self, root: Path, wt_cmap: str | None, user_files: Path | None):
        """Run an Origin-only export over one WT file and return the fake Origin."""
        data = root / "input" / "SampleA"
        data.mkdir(parents=True)
        (data / "wt_marked_MULTIPLE.txt").write_text(
            "x y sample1\n"
            "1 2 0.0\n"
            "2 2 0.5\n"
            "1 3 0.8\n"
            "2 3 1.0\n",
            encoding="utf-8",
        )
        config: dict[str, Any] = {
            "project": {"data_root": str(root / "input"), "output_root": str(root / "output")}
        }
        if wt_cmap is not None:
            config["plots"] = {"wt_cmap": wt_cmap}
        config_path = root / "config.yaml"
        config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

        fake_origin = FakeOriginModule()
        if user_files is not None:
            fake_origin.user_files = str(user_files)
        with patch.dict(sys.modules, {"originpro": fake_origin}):
            self.pipeline_result = run_pipeline(config_path, origin_only=True)
        return fake_origin

    def test_origin_wavelet_palette_matches_the_configured_colormap(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_files = root / "OriginUserFiles"
            fake_origin = self._run_wavelet_origin_export(root, "viridis", user_files)
            self.assertEqual(fake_origin.matrix.xymap, (1., 2., 2., 3.))
            self.assertEqual(fake_origin.matrix.values.tolist(), [[[0., 0.5], [0.8, 1.0]]])
            self.assertEqual(fake_origin.matrix.labels["L"], ["sample1"])
            self.assertEqual(len([p for p in fake_origin.plots if p["type"] == "contour"]), 2)
            self.assertTrue(any("layer.cmap.showLines(3)" in cmd for cmd in fake_origin.layer_commands))

            palette = user_files / "Palettes" / "XAFS_viridis.pal"
            self.assertTrue(palette.exists(), "the configured colormap must be installed as an Origin palette")

            lines = palette.read_text(encoding="ascii").splitlines()
            self.assertEqual(lines[0], "JASC-PAL")
            self.assertEqual(lines[1], "0100")
            self.assertEqual(lines[2], "256")
            self.assertEqual(len(lines), 259)

            # The palette must carry viridis' own colours, not an Origin built-in.
            from matplotlib import colormaps

            first = colormaps["viridis"](0.0)
            last = colormaps["viridis"](1.0)
            self.assertEqual(lines[3], f"{round(first[0] * 255)} {round(first[1] * 255)} {round(first[2] * 255)}")
            self.assertEqual(lines[-1], f"{round(last[0] * 255)} {round(last[1] * 255)} {round(last[2] * 255)}")

            contours = [plot for plot in fake_origin.plot_styles if plot.colormap_value]
            self.assertTrue(contours, "the contour plot must be given a colormap")
            self.assertEqual({plot.colormap_value for plot in contours}, {"XAFS_viridis.pal"})

    def test_origin_wavelet_palette_defaults_to_magma_like_the_figures(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_files = root / "OriginUserFiles"
            fake_origin = self._run_wavelet_origin_export(root, None, user_files)

            self.assertTrue((user_files / "Palettes" / "XAFS_magma.pal").exists())
            self.assertEqual(
                {plot.colormap_value for plot in fake_origin.plot_styles if plot.colormap_value},
                {"XAFS_magma.pal"},
            )

    def test_origin_wavelet_palette_falls_back_when_origin_has_no_user_folder(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # user_files=None makes FakeOriginModule.path() raise, as a locked-down
            # or unusual Origin install would.
            fake_origin = self._run_wavelet_origin_export(root, "plasma", None)

            self.assertFalse([plot for plot in fake_origin.plot_styles if plot.colormap_value])
            self.assertTrue(
                any('layer.cmap.palette$="Maple";' in command for command in fake_origin.layer_commands),
                "a failed palette install must fall back to an Origin built-in",
            )
            warnings = [w for r in self.pipeline_result.samples for w in r.warnings]
            self.assertTrue(any("could not be installed" in warning for warning in warnings))

    def test_origin_wavelet_levels_start_at_zero_like_the_figures(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_origin = self._run_wavelet_origin_export(root, "magma", root / "OriginUserFiles")

            levels = [plot.zlevels_value for plot in fake_origin.plot_styles if plot.zlevels_value]
            self.assertTrue(levels)
            for entry in levels:
                values = entry["levels"]
                assert isinstance(values, list)
                self.assertEqual(len(values), 30)
                self.assertEqual(values[0], 0.0)
                self.assertEqual(values[-1], 1.0)

    def test_unknown_colormap_name_falls_back_to_magma(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_files = root / "OriginUserFiles"
            self._run_wavelet_origin_export(root, "not-a-real-colormap", user_files)

            self.assertTrue((user_files / "Palettes" / "XAFS_magma.pal").exists())

    def test_origin_export_writes_all_wavelet_columns_as_xyz_sheets(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "wt_marked_MULTIPLE.txt").write_text(
                "x y ref1  ref2  sample1  sample2\n"
                "1 2 0.1 0.2 0.3 0.4\n"
                "2 2 0.5 0.6 0.7 0.8\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            fake_origin = FakeOriginModule()

            parsed = read_table(data / "wt_marked_MULTIPLE.txt")
            self.assertEqual(list(parsed.columns), ["x", "y", "ref1", "ref2", "sample1", "sample2"])

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                run_pipeline(config_path, generate_origin=True)

            wt_sheets = [sheet for sheet in fake_origin.sheets if sheet.axis_spec == "xyzzzz"]
            self.assertEqual(len(wt_sheets), 1)
            wt_frame = wt_sheets[0].frame
            self.assertIsNotNone(wt_frame)
            assert wt_frame is not None
            self.assertEqual(
                list(wt_frame.columns),
                ["C1", "C2", "C3", "C4", "C5", "C6"],
            )
            self.assertEqual(
                wt_sheets[0].labels["C"],
                ["x", "y", "ref1", "ref2", "sample1", "sample2"],
            )
            contour_plots = [plot for plot in fake_origin.plots if plot["type"] == 243]
            # 4 single WT graphs plus the same 4 panels in the WT merged graph
            self.assertEqual(len(contour_plots), 8)
            self.assertEqual([plot["colz"] for plot in contour_plots], [2, 3, 4, 5, 2, 3, 4, 5])
            self.assertEqual([plot["colx"] for plot in contour_plots], [0] * 8)
            wt_graphs = [graph for graph in fake_origin.graphs if "_WT_" in graph["lname"]]
            self.assertEqual(len(wt_graphs), 4)
            self.assertEqual(wt_graphs[0]["template"], "TriContour")
            level_ranges = [
                (levels[0], levels[-1])
                for plot in fake_origin.plot_styles
                if plot.zlevels_value is not None
                for levels in [plot.zlevels_value["levels"]]
                if isinstance(levels, list) and levels
            ]
            # Each column keeps its own maximum but is coloured from zero, the
            # same floor matplotlib uses, so a value maps to the same colour in
            # the exported figure and in Origin.
            self.assertIn((0.0, 0.5), level_ranges)
            self.assertIn((0.0, 0.6), level_ranges)
            self.assertIn((0.0, 0.7), level_ranges)
            self.assertIn((0.0, 0.8), level_ranges)
            self.assertTrue(any("label -p 2 2 -s -n wttag" in command for command in fake_origin.layer_commands))
            self.assertTrue(
                any("wttag.background=0; wttag.keepInside=1" in command for command in fake_origin.layer_commands)
            )

    def test_origin_export_sets_fit_symbols_with_origin_plot_properties(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "sample.k3").write_text(
                "k chi fit\n"
                "1 0.1 0.2\n"
                "2 0.3 0.4\n",
                encoding="utf-8",
            )
            (data / "sample.rmag").write_text(
                "R chir_mag fit\n"
                "1 0.1 0.2\n"
                "2 0.3 0.4\n",
                encoding="utf-8",
            )
            (data / "sample.rre").write_text(
                "R chir_re fit\n"
                "1 0.1 0.2\n"
                "2 0.3 0.4\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            fake_origin = FakeOriginModule()

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                run_pipeline(config_path, generate_origin=True)

            symbol_calls = [plot.int_values for plot in fake_origin.plot_styles if plot.int_values]
            # Open markers leave the fitted curve visible through the data.
            self.assertIn(
                {
                    "symbol.kind": 2,
                    "symbol.size": 4,
                    "symbol.interior": 1,
                },
                symbol_calls,
            )
            self.assertIn(
                {
                    "symbol.kind": 1,
                    "symbol.size": 4,
                    "symbol.interior": 1,
                },
                symbol_calls,
            )
            fit_line_widths = [
                plot.float_values.get("line.width")
                for plot in fake_origin.plot_styles
                if plot.color == "#1F77B4"
            ]
            self.assertTrue(fit_line_widths)
            self.assertTrue(all(width == 2.0 for width in fit_line_widths))
            self.assertTrue(any(plot.color == "#0075FF" for plot in fake_origin.plot_styles))
            self.assertTrue(any(plot.color == "#FF0000" for plot in fake_origin.plot_styles))

    def test_origin_export_saves_relative_output_with_absolute_path(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "marked.chik3").write_text(
                "k energy sample\n"
                "1 100 0.1\n"
                "2 110 0.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(data.parent),
                    "output_root": "output",
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            fake_origin = FakeOriginModule()
            previous_cwd = Path.cwd()

            try:
                os.chdir(root)
                with patch.dict(sys.modules, {"originpro": fake_origin}):
                    run_pipeline(config_path, generate_origin=True)
            finally:
                os.chdir(previous_cwd)

            self.assertIsNotNone(fake_origin.saved_path)
            self.assertTrue(Path(str(fake_origin.saved_path)).is_absolute())

    def test_wavelet_table_can_use_comment_column_header(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "wt_marked_MULTIPLE.txt"
            path.write_text(
                "# x y Sample_A Sample_B\n"
                "1 2 0.1 0.2\n"
                "2 2 0.5 0.6\n",
                encoding="utf-8",
            )

            parsed = read_table(path)

            self.assertEqual(list(parsed.columns), ["x", "y", "Sample_A", "Sample_B"])
            self.assertEqual(parsed["Sample_B"].tolist(), [0.2, 0.6])

    def test_xanes_window_uses_detected_edge_for_metadata_and_figures(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "Co K"
            data.mkdir(parents=True)
            (data / "marked.nor").write_text(
                "energy sample\n"
                "7680 0.1\n"
                "7689 0.2\n"
                "7709 1.0\n"
                "7759 0.5\n"
                "7770 0.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            entry = result.samples[0].metadata["xanes_windows"][0]
            self.assertEqual(entry["element"], "Co")
            self.assertEqual(entry["edge"], "K")
            self.assertEqual(entry["e0"], 7709.0)
            self.assertEqual(entry["default_window_ev"], [7679.0, 7739.0])
            self.assertEqual(entry["xanes_window_ev"], [7679.0, 7739.0])
            self.assertTrue((root / "output" / "figures" / "Co_K_XANES_Co_K_marked.png").exists())
            log_text = (root / "output" / "reports" / "xafs_pipeline.log").read_text(encoding="utf-8")
            self.assertIn("element=Co edge=K e0=7709.0 window=7679.0-7739.0 eV", log_text)

    def test_xanes_window_uses_kspace_e0_for_detected_element(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "Rh K"
            data.mkdir(parents=True)
            (data / "marked.nor").write_text(
                "energy Rh_foil Rh2O3 sample\n"
                "23190 0.1 0.2 0.2\n"
                "23200 0.2 0.3 0.4\n"
                "23220 1.0 0.8 0.9\n"
                "23250 0.5 0.4 0.5\n"
                "23260 0.2 0.2 0.3\n",
                encoding="utf-8",
            )
            (data / "marked.chik3").write_text(
                "k energy Rh_foil Rh2O3 sample\n"
                "0 23220 0.0 0.0 0.0\n"
                "1 23240 0.1 0.2 0.3\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            entry = result.samples[0].metadata["xanes_windows"][0]
            self.assertEqual((entry["element"], entry["edge"]), ("Rh", "K"))
            self.assertEqual(entry["e0"], 23220.0)
            self.assertEqual(entry["e0_source"], "k_space:marked.chik3")
            self.assertEqual(entry["default_window_ev"], [23190.0, 23250.0])
            self.assertEqual(entry["xanes_window_ev"], [23190.0, 23250.0])

    def test_xanes_window_falls_back_to_data_range_when_needed(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "Pt L3"
            data.mkdir(parents=True)
            (data / "marked.nor").write_text("energy sample\n1 0.1\n2 0.2\n3 0.3\n", encoding="utf-8")
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            entry = result.samples[0].metadata["xanes_windows"][0]
            self.assertEqual(entry["element"], "Pt")
            self.assertEqual(entry["edge"], "L3")
            self.assertEqual(entry["default_window_ev"], [11534.0, 11594.0])
            self.assertEqual(entry["xanes_window_ev"], [1.0, 3.0])
            self.assertTrue(entry["fallback_to_data_range"])
            self.assertTrue(any("does not overlap with data range" in warning for warning in result.samples[0].warnings))

    def test_xanes_edge_detection_uses_metadata_and_config(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample_a = root / "input" / "SampleA"
            sample_b = root / "input" / "SampleB"
            sample_a.mkdir(parents=True)
            sample_b.mkdir(parents=True)
            (sample_a / "metadata.json").write_text('{"element": "Fe", "edge": "K"}', encoding="utf-8")
            (sample_a / "marked.nor").write_text(
                "energy sample\n7092 0.1\n7112 1.0\n7162 0.2\n",
                encoding="utf-8",
            )
            (sample_b / "marked.nor").write_text(
                "energy sample\n11899 0.1\n11919 1.0\n11969 0.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                },
                "xas": {
                    "samples": {
                        "SampleB": {"element": "Au", "edge": "L3"},
                    }
                },
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            entries = {sample.sample.name: sample.metadata["xanes_windows"][0] for sample in result.samples}
            self.assertEqual((entries["SampleA"]["element"], entries["SampleA"]["edge"]), ("Fe", "K"))
            self.assertEqual(entries["SampleA"]["source"], "metadata")
            self.assertEqual((entries["SampleB"]["element"], entries["SampleB"]["edge"]), ("Au", "L3"))
            self.assertEqual(entries["SampleB"]["source"], "config.samples.SampleB")

    def test_xanes_edge_detection_infers_unique_edge_from_sample_name(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fe = root / "input" / "Fe"
            pt = root / "input" / "Pt"
            fe.mkdir(parents=True)
            pt.mkdir(parents=True)
            (fe / "marked.nor").write_text(
                "energy sample\n7092 0.1\n7112 1.0\n7162 0.2\n",
                encoding="utf-8",
            )
            (pt / "marked.nor").write_text(
                "energy sample\n11544 0.1\n11564 1.0\n11594 0.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            entries = {sample.sample.name: sample.metadata["xanes_windows"][0] for sample in result.samples}
            self.assertEqual((entries["Fe"]["element"], entries["Fe"]["edge"]), ("Fe", "K"))
            self.assertEqual((entries["Pt"]["element"], entries["Pt"]["edge"]), ("Pt", "L3"))
            warnings = "\n".join(warning for sample in result.samples for warning in sample.warnings)
            self.assertNotIn("could not determine element and edge", warnings)

    def test_xanes_edge_detection_uses_energy_to_disambiguate_element_only_name(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rh = root / "input" / "Rh"
            rh.mkdir(parents=True)
            (rh / "marked.nor").write_text(
                "energy sample\n"
                "23190 0.1\n"
                "23220 1.0\n"
                "23250 0.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            entry = result.samples[0].metadata["xanes_windows"][0]
            self.assertEqual((entry["element"], entry["edge"]), ("Rh", "K"))
            self.assertEqual(entry["source"], "sample.energy")
            self.assertEqual(entry["default_window_ev"], [23190.0, 23250.0])

    def test_xanes_edge_detection_uses_column_element_and_energy_for_generic_sample_name(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "input" / "ZW"
            sample.mkdir(parents=True)
            (sample / "marked.nor").write_text(
                "energy CuO Cufoil sample\n"
                "8949 0.1 0.2 0.2\n"
                "8979 1.0 0.9 0.8\n"
                "9009 0.2 0.3 0.4\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            entry = result.samples[0].metadata["xanes_windows"][0]
            self.assertEqual((entry["element"], entry["edge"]), ("Cu", "K"))
            self.assertEqual(entry["source"], "columns.energy")
            self.assertEqual(entry["default_window_ev"], [8949.0, 9009.0])

    def test_xanes_edge_detection_can_use_worksheet_name(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "marked.nor"
            path.write_text("energy sample\n8979 1\n9029 2\n", encoding="utf-8")

            resolved = resolve_xas_edge("SampleA", root, path, worksheet_name="Cu K")

            self.assertEqual(resolved, {"element": "Cu", "edge": "K", "source": "worksheet"})

    def test_origin_xanes_graph_uses_element_specific_xlim(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "Pt L3"
            data.mkdir(parents=True)
            (data / "marked.nor").write_text(
                "energy sample\n11544 0.1\n11564 1.0\n11614 0.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                }
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
            fake_origin = FakeOriginModule()

            with patch.dict(sys.modules, {"originpro": fake_origin}):
                run_pipeline(config_path, generate_origin=True)

            commands = "\n".join(fake_origin.layer_commands)
            self.assertIn("layer.x.from=11534; layer.x.to=11594;", commands)
            legend_commands = [command for command in fake_origin.layer_commands if "legend.text$=" in command]
            self.assertTrue(legend_commands)
            self.assertTrue(any(r"\l(1) sample" in command for command in legend_commands))
            self.assertIn("legend.background=0;", fake_origin.layer_commands)
            self.assertNotIn(
                "legend.frame=0; legend.background=0; legend.whiteout=0; legend.keepInside=1;",
                fake_origin.layer_commands,
            )
            self.assertTrue(
                any("legend.x=layer.x.from+legend.dx/2" in command for command in fake_origin.layer_commands)
            )

    def test_pipeline_writes_wavelet_contour_figures_for_all_z_columns(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "wt_marked_MULTIPLE(3).txt").write_text(
                "x y ref sample\n"
                "0 1 0.1 0.2\n"
                "1 1 0.3 0.4\n"
                "0 2 0.5 0.6\n"
                "1 2 0.7 0.8\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                },
                "plots": {
                    "wt_dpi": 80,
                },
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            artifacts = {path.name for path in result.samples[0].artifacts}
            self.assertIn("SampleA_WT_ref_nature_style.png", artifacts)
            self.assertIn("SampleA_WT_sample_nature_style.png", artifacts)
            self.assertIn("SampleA_WT_ALL_nature_style.png", artifacts)
            self.assertIn("SampleA_WT_ALL_independent_scale.png", artifacts)

    def test_fitting_figures_use_exafs_fit_columns(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "EXAFS"
            data.mkdir()
            fit_k = data / "Ru_foil.k3"
            fit_rmag = data / "Ru_foil.rmag"
            fit_k.write_text(
                "# Column.1: k inverse Angstrom\n"
                "# Column.2: chi\n"
                "# Column.3: fit\n"
                "# Column.4: residual\n"
                "0 0.1 0.2 0.1\n1 0.3 0.4 0.1\n",
                encoding="utf-8",
            )
            fit_rmag.write_text(
                "# Column.1: R Angstrom\n"
                "# Column.2: chir_mag\n"
                "# Column.3: fit\n"
                "# Column.4: residual\n"
                "0 1.0 1.1 0.1\n1 0.8 0.9 0.1\n",
                encoding="utf-8",
            )
            sample = SampleFiles(
                name="EXAFS",
                root=data,
                files={"fit_k": [fit_k], "fit_rmag": [fit_rmag]},
            )
            result = SampleResult(sample=sample)

            with patch("xafs_software.plots._plot_fit_pair", wraps=plot_module._plot_fit_pair) as fit_pair:
                written = plot_module.write_fitting_figures(result, root / "figures", {"dpi": 80})

            self.assertEqual({path.name for path in written}, {
                "Ru_foil_EXAFS_fit_kspace_K0to12.png",
                "Ru_foil_EXAFS_fit_Rspace_R0to4.png",
            })
            k_call = fit_pair.call_args_list[0].args
            r_call = fit_pair.call_args_list[1].args
            self.assertEqual((k_call[2], k_call[3], k_call[4]), ("k", "chi", "fit"))
            self.assertEqual((r_call[2], r_call[3], r_call[4]), ("R", "chir_mag", "fit"))

    def test_wavelet_figures_use_gui_plot_setup_keys(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "wt_marked_MULTIPLE.txt").write_text(
                "x y ref sample\n"
                "0 1 0.1 0.2\n"
                "1 2 0.3 0.4\n"
                "2 2 0.5 0.6\n"
                "1 3 0.7 0.8\n"
                "2 3 0.9 1.0\n"
                "3 7 1.1 1.2\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                },
                "plots": {
                    "wt_dpi": 80,
                    "k_range": [1.0, 2.0],
                    "r_range": [2.0, 3.0],
                    "wt_cmap": "viridis",
                },
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            with patch("xafs_software.plots._plot_wt_contour", wraps=plot_module._plot_wt_contour) as contour:
                result = run_pipeline(config_path)

            self.assertTrue(result.samples[0].artifacts)
            grid = contour.call_args_list[0].args[1]
            settings = contour.call_args_list[0].args[3]
            self.assertEqual(grid[0].tolist(), [1.0, 2.0])
            self.assertEqual(grid[1].tolist(), [2.0, 3.0])
            self.assertEqual(settings.k_range, (1.0, 2.0))
            self.assertEqual(settings.r_range, (2.0, 3.0))
            self.assertEqual(settings.cmap, "viridis")

    def test_wavelet_figures_accept_legacy_range_keys(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "SampleA"
            data.mkdir(parents=True)
            (data / "wt_marked_MULTIPLE.txt").write_text(
                "x y ref\n"
                "0 1 0.1\n"
                "4 2 0.3\n"
                "5 2 0.5\n"
                "4 3 0.7\n"
                "5 3 0.9\n"
                "6 7 1.1\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                },
                "plots": {
                    "wt_dpi": 80,
                    "wt_k_min": 4.0,
                    "wt_k_max": 5.0,
                    "wt_r_min": 2.0,
                    "wt_r_max": 3.0,
                    "wt_cmap": "not-a-real-map",
                },
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            with patch("xafs_software.plots._plot_wt_contour", wraps=plot_module._plot_wt_contour) as contour:
                result = run_pipeline(config_path)

            self.assertTrue(result.samples[0].artifacts)
            grid = contour.call_args_list[0].args[1]
            settings = contour.call_args_list[0].args[3]
            self.assertEqual(grid[0].tolist(), [4.0, 5.0])
            self.assertEqual(grid[1].tolist(), [2.0, 3.0])
            self.assertEqual(settings.k_range, (4.0, 5.0))
            self.assertEqual(settings.r_range, (2.0, 3.0))
            self.assertEqual(settings.cmap, "magma")

    def test_lcf_parser_normalizes_rh_components_and_supports_swapped_labels(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample_001_fit.lcf"
            path.write_text(
                "# LCF fit of sample from 23200 to 23250\n"
                "# R-factor = 0.0125\n"
                "# . Rh_foil             0.400 (0.020) 0.000 (0.100)\n"
                "# . Rh2O3               0.600 (0.030) 0.000 (0.100)\n"
                "# . sum .......... 1.000\n"
                "#  energy data fit Rh_foil Rh2O3 residual\n"
                "23200 0.10 0.11 0.04 0.06 -0.01\n"
                "23210 0.30 0.32 0.12 0.18 -0.02\n",
                encoding="utf-8",
            )

            summary, spectra = read_lcf_file(path)
            swapped, _ = read_lcf_file(path, label_mode="swapped")

            self.assertEqual(summary["data_point"], 1)
            self.assertEqual(summary["rfactor"], 0.0125)
            self.assertEqual(list(spectra.columns[:6]), ["energy", "data", "fit", "Rh_foil", "Rh2O3", "residual"])
            self.assertAlmostEqual(summary["Rh0_fraction_percent"], 40.0)
            self.assertAlmostEqual(summary["Rh3_fraction_percent"], 60.0)
            self.assertAlmostEqual(summary["average_Rh_valence"], 1.8)
            self.assertAlmostEqual(swapped["Rh0_fraction_percent"], 60.0)
            self.assertAlmostEqual(swapped["Rh3_fraction_percent"], 40.0)

    def test_pipeline_writes_lcf_tables_figures_and_report_metadata(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "input" / "Rh LCF"
            data.mkdir(parents=True)
            (data / "Rh_sample_001_fit.lcf").write_text(
                "# LCF fit of sample from 23200 to 23250\n"
                "# R-factor = 0.0125\n"
                "# . Rh_foil             0.400 (0.020) 0.000 (0.100)\n"
                "# . Rh2O3               0.600 (0.030) 0.000 (0.100)\n"
                "# . sum .......... 1.000\n"
                "#  energy data fit Rh_foil Rh2O3 residual\n"
                "23200 0.10 0.11 0.04 0.06 -0.01\n"
                "23210 0.30 0.32 0.12 0.18 -0.02\n"
                "23220 0.45 0.44 0.18 0.27 0.01\n",
                encoding="utf-8",
            )
            config = {
                "project": {
                    "data_root": str(root / "input"),
                    "output_root": str(root / "output"),
                },
                "plots": {"dpi": 80},
            }
            config_path = root / "config.yaml"
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = run_pipeline(config_path)

            sample = result.samples[0]
            metrics = {metric.name: metric.value for metric in sample.metrics}
            self.assertEqual(metrics["lcf_files"], 1)
            self.assertEqual(metrics["lcf_rfactor_min"], 0.0125)
            self.assertAlmostEqual(sample.metadata["lcf"]["summaries"][0]["Rh3_fraction_percent"], 60.0)
            self.assertTrue((root / "output" / "tables" / "Rh_LCF_lcf_summary.csv").exists())
            self.assertTrue((root / "output" / "figures" / "Rh_LCF_Rh_sample_001_fit_LCF_overlay.png").exists())
            self.assertTrue((root / "output" / "figures" / "Rh_LCF_LCF_Rh0_Rh3_fraction.png").exists())
            report_text = result.report_path.read_text(encoding="utf-8")
            self.assertIn("### LCF Summary", report_text)
            self.assertIn("Rh3+=60.00%", report_text)


class FakeOriginModule(types.SimpleNamespace):
    def __init__(self) -> None:
        super().__init__()
        self.sheets: list[FakeSheet] = []
        self.plots: list[dict[str, object]] = []
        self.plot_styles: list[FakePlot] = []
        self.wt_plot_commands: list[str] = []
        self.graphs: list[dict[str, str]] = []
        self.layer_commands: list[str] = []
        self.group_count = 0
        self.saved_path: str | None = None
        self.user_files: str | None = None
        self.header_row_calls: list[str] = []
        self.added_layers = 0

    def path(self, type_: str = "u") -> str:
        if self.user_files is None:
            raise RuntimeError("user files folder not configured")
        return self.user_files

    def set_show(self, _show: bool) -> None:
        pass

    def new(self, asksave: bool = False) -> None:
        self.asksave = asksave

    def new_sheet(self, kind: str = "w", lname: str = "") -> "FakeSheet":
        if kind == "m":
            self.matrix = FakeMatrix(lname, self)
            return self.matrix
        sheet = FakeSheet(lname, self)
        self.sheets.append(sheet)
        return sheet

    def new_graph(self, lname: str = "", template: str = "") -> "FakeGraph":
        self.graphs.append({"lname": lname, "template": template})
        return FakeGraph(self)

    def save(self, path: str) -> bool:
        self.saved_path = path
        Path(path).write_text("fake opju", encoding="utf-8")
        return True


class FakeSheet:
    def __init__(self, lname: str, origin: FakeOriginModule) -> None:
        self.lname = lname
        self.origin = origin
        self.axis_spec = ""
        self.labels: dict[str, list[str]] = {}
        self.frame: pd.DataFrame | None = None

    def from_df(self, frame: pd.DataFrame) -> None:
        self.frame = frame

    def to_df(self) -> pd.DataFrame:
        return self.frame.copy() if self.frame is not None else pd.DataFrame()

    def header_rows(self, rows: str) -> None:
        self.origin.header_row_calls.append(rows)

    def cols_axis(self, spec: str, c1: int = 0, c2: int = -1, repeat: bool = True) -> None:
        self.axis_spec = spec

    def set_labels(self, labels: list[str], type_: str = "L", offset: int = 0) -> None:
        values = self.labels.setdefault(type_, [])
        if len(values) < offset:
            values.extend([""] * (offset - len(values)))
        for index, value in enumerate(labels):
            target = offset + index
            if target == len(values):
                values.append(value)
            else:
                values[target] = value

    def activate(self) -> None:
        pass

    def lt_exec(self, command: str) -> None:
        if "plotxyz" in command or "worksheet -p" in command:
            self.origin.wt_plot_commands.append(command)


class FakeMatrix(FakeSheet):
    def from_np(self, values):
        self.values = values

    def from_np2d(self, values):
        self.values = values

    def set_labels(self, labels, type_="L"):
        self.labels[type_] = labels


class FakeGraph:
    def __init__(self, origin: FakeOriginModule) -> None:
        self.origin = origin
        self.layers = [FakeLayer(origin)]

    def __getitem__(self, index: int) -> "FakeLayer":
        return self.layers[index]

    def add_layer(self, _index: int = 0) -> "FakeLayer":
        layer = FakeLayer(self.origin)
        self.layers.append(layer)
        self.origin.added_layers += 1
        return layer

    def set_int(self, _key: str, _value: int) -> None:
        pass

    def lt_exec(self, command: str) -> None:
        self.origin.layer_commands.append(command)
        if "page.height=" in command:
            self.height = float(command.split("page.height=")[1].split("*")[0])
            self.width = float(command.split("page.width=")[1].split("*")[0])
        if command.startswith("expGraph "):
            directory = Path(re.search(r'path:="([^"]+)"', command).group(1))
            width = int(re.search(r'tr1.Width:=(\d+)', command).group(1))
            png = Image.new("RGBA", (width, round(width * self.height / self.width)))
            png.putpixel((4, 4), (0, 0, 0, 255))
            png.save(directory / "panel.png")


class FakeLayer:
    def __init__(self, origin: FakeOriginModule) -> None:
        self.origin = origin

    def add_mplot(self, source, offset, type):
        return self.add_plot(source, coly=-1, colz=offset, type=type)

    def add_plot(
        self, _sheet: FakeSheet, coly: int, colx: int = -1, colz: int = -1, type: str | int = "l"
    ) -> "FakePlot":
        if isinstance(colx, str) or isinstance(coly, str):
            raise RuntimeError("Datasheet_FindCol")
        self.origin.plots.append({"colx": colx, "coly": coly, "colz": colz, "type": type})
        plot = FakePlot(coly)
        self.origin.plot_styles.append(plot)
        return plot

    def group(self) -> None:
        self.origin.group_count += 1

    def plot_list(self) -> list["FakePlot"]:
        return self.origin.plot_styles

    def rescale(self) -> None:
        pass

    def lt_exec(self, command: str) -> None:
        self.origin.layer_commands.append(command)


class FakePlot:
    def __init__(self, column: object) -> None:
        self.column = column
        self.color = None
        self.commands: list[str] = []
        self.int_values: dict[str, int] = {}
        self.float_values: dict[str, float] = {}
        self.zlevels_value: dict[str, int | list[float]] | None = None
        self.colormap_value: str | None = None

    @property
    def colormap(self) -> str | None:
        return self.colormap_value

    @colormap.setter
    def colormap(self, value: str) -> None:
        self.colormap_value = value

    def set_cmd(self, command: str) -> None:
        self.commands.append(command)

    def set_int(self, key: str, value: int) -> None:
        self.int_values[key] = value

    def set_float(self, key: str, value: float) -> None:
        self.float_values[key] = value

    @property
    def zlevels(self) -> dict[str, int | list[float]]:
        return self.zlevels_value or {"minors": 0, "levels": []}

    @zlevels.setter
    def zlevels(self, value: dict[str, int | list[float]]) -> None:
        self.zlevels_value = value


if __name__ == "__main__":
    unittest.main()
