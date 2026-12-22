"""The unified model, and the scanner that fills it."""

from __future__ import annotations

import pytest

from xbench_core.discovery import DEFAULT_EXCLUDES, IssueCode, scan
from xbench_core.errors import UnitError
from xbench_core.kinds import DataKind, Technique
from xbench_core.models import (
    Condition,
    Dataset,
    Derivation,
    DerivationKind,
    Measurement,
    Probe,
    Project,
    Sample,
)
from xbench_core.naming import parse_identity_mapping
from xbench_core.provenance import Provenance
from xbench_core.quantity import Value


class TestProbe:
    def test_wavelength_derived_from_energy(self):
        probe = Probe(energy_ev=100_000)
        assert probe.wavelength_a == pytest.approx(0.12398, abs=1e-5)

    def test_energy_derived_from_wavelength(self):
        probe = Probe(wavelength_a=1.5406)
        assert probe.energy_ev == pytest.approx(8047.8, abs=1.0)

    def test_neither_is_refused(self):
        """No silent default wavelength — that is how patterns lose their λ."""
        with pytest.raises(UnitError, match="energy_ev or wavelength_a"):
            Probe()


class TestDataset:
    def test_mismatched_lengths_are_refused(self):
        with pytest.raises(ValueError, match="x and y"):
            Dataset(DataKind.GR, x=[1, 2, 3], y=[1, 2])

    def test_sigma_length_is_checked(self):
        with pytest.raises(ValueError, match="sigma"):
            Dataset(DataKind.XYE, x=[1, 2], y=[1, 2], sigma=[1])

    def test_lorch_defaults_from_kind(self):
        assert Dataset(DataKind.GR_LORCH, x=[1], y=[1]).lorch
        assert not Dataset(DataKind.GR, x=[1], y=[1]).lorch

    def test_lorch_can_be_stated_explicitly(self):
        dataset = Dataset(DataKind.GR, x=[1], y=[1], params={"lorch": True})
        assert dataset.lorch

    def test_qmax_lives_in_params(self):
        dataset = Dataset(DataKind.SQ, x=[1, 2], y=[1, 2], params={"qmax": 20.0})
        assert dataset.qmax == 20.0
        assert Dataset(DataKind.SQ, x=[1], y=[1]).qmax is None

    def test_spec_is_reachable_from_the_dataset(self):
        assert Dataset(DataKind.SQ, x=[1], y=[1]).spec.reference_line == 1.0


class TestDerivation:
    def _rietveld(self) -> Derivation:
        return Derivation(
            kind=DerivationKind.RIETVELD,
            parameters={
                "a": Value(4.941081, 0.000544, "Å"),
                "b": Value(8.546756, 0.000951, "Å"),
                "al": Value(90.0, None, "°", fixed=True),
                "scale": Value(6.8e-05, None),  # refined but esd not captured
            },
            quality={"rwp": 10.2672938, "rexp": 2.53724285, "gof": 4.04663427},
        )

    def test_refined_parameter_count_excludes_fixed(self):
        assert self._rietveld().refined_parameter_count() == 3

    def test_missing_esd_is_reported_not_hidden(self):
        assert self._rietveld().missing_esd() == ("scale",)

    def test_fixed_parameters_are_not_flagged(self):
        assert "al" not in self._rietveld().missing_esd()

    def test_formatted_value_is_publication_ready(self):
        assert self._rietveld().value("a").format(with_unit=True) == "4.94108(54) Å"


class TestSampleAndProject:
    def test_empty_sample_id_is_refused(self):
        with pytest.raises(ValueError, match="sample_id"):
            Sample(sample_id="")

    def test_multi_technique_detection(self):
        sample = Sample(sample_id="Cu3-SSZ-13")
        sample.measurements.append(
            Measurement(Technique.XAS, Probe(energy_ev=8979))
        )
        assert not sample.is_multi_technique()
        sample.measurements.append(
            Measurement(Technique.TOTAL_SCATTERING, Probe(energy_ev=100_000))
        )
        assert sample.is_multi_technique()
        assert set(sample.techniques) == {Technique.XAS, Technique.TOTAL_SCATTERING}

    def test_project_surfaces_correlation_candidates(self, tmp_path):
        project = Project(name="test", root=tmp_path)
        single = project.sample("A")
        single.measurements.append(Measurement(Technique.XRD, Probe(wavelength_a=0.5)))
        both = project.sample("B")
        both.measurements.append(Measurement(Technique.XRD, Probe(wavelength_a=0.5)))
        both.measurements.append(Measurement(Technique.XAS, Probe(energy_ev=8979)))
        assert [s.sample_id for s in project.multi_technique_samples()] == ["B"]


class TestCondition:
    def test_axis_lookup_for_correlation_plots(self):
        condition = Condition(temperature_k=573.0, time_on_stream_min=120.0)
        assert condition.axis_value("temperature") == 573.0
        assert condition.axis_value("time_on_stream") == 120.0
        assert condition.axis_value("potential") is None

    def test_custom_axis_via_extra(self):
        condition = Condition(extra={"li_content": 1.2})
        assert condition.axis_value("li_content") == 1.2


class TestProvenance:
    def test_records_hash_and_size(self, tmp_path):
        path = tmp_path / "a.gr"
        path.write_bytes(b"1 2\n3 4\n")
        record = Provenance.of_file(path, producer="PDFgui 2.0", parameters={"qmax": 20})
        assert record.size_bytes == 8
        assert len(record.sha256) == 64
        assert record.parameters["qmax"] == 20
        assert not record.is_stale()

    def test_detects_a_changed_source(self, tmp_path):
        path = tmp_path / "a.gr"
        path.write_text("1 2\n", encoding="utf-8")
        record = Provenance.of_file(path)
        path.write_text("1 2\n3 4\n5 6\n", encoding="utf-8")
        assert record.is_stale()

    def test_serialises(self, tmp_path):
        path = tmp_path / "a.gr"
        path.write_text("1 2\n", encoding="utf-8")
        payload = Provenance.of_file(path).to_dict()
        assert set(payload) >= {"source", "sha256", "modified", "recorded"}


def build_tree(root):
    """A miniature of the group's real layout, three techniques on one sample."""
    ts = root / "FePtO-260" / "2.Processeddata"
    ts.mkdir(parents=True)
    for suffix in (".gr", ".sq", ".fq", ".iq"):
        (ts / f"FePtO-260-qmax20{suffix}").write_text("1 2\n3 4\n", encoding="utf-8")
    (ts / "FePtO-260-qmax20.lorch.gr").write_text("1 2\n3 4\n", encoding="utf-8")
    raw = root / "FePtO-260" / "1.originaldata"
    raw.mkdir(parents=True)
    (raw / "FePtO-260.xye").write_text("1 2 3\n", encoding="utf-8")
    fit = root / "FePtO-260-qmax20_x-ray_pdf_fit"
    fit.mkdir()
    (fit / "FePtO-260-qmax20_x-ray_pdf_fit.fgr").write_text(
        "r Gcalc Gobs Gdiff\n1 2 3 4\n", encoding="utf-8"
    )
    # Noise the scanner must not classify as data.
    (root / "Fe2O3.cif").write_text("data_Fe2O3\n", encoding="utf-8")
    (root / "data.opju").write_bytes(b"\x00\x01")
    cache = root / "__pycache__"
    cache.mkdir()
    (cache / "junk.gr").write_text("1 2\n", encoding="utf-8")


class TestScan:
    def test_groups_all_techniques_under_one_sample(self, tmp_path):
        build_tree(tmp_path)
        inventory = scan(tmp_path)
        assert inventory.sample_ids == ("FePtO-260",)
        group = inventory.groups["FePtO-260"]
        assert len(group.files) == 7
        assert set(group.techniques) == {
            Technique.TOTAL_SCATTERING,
            Technique.XRD,
        }

    def test_qmax_is_collected(self, tmp_path):
        build_tree(tmp_path)
        assert scan(tmp_path).groups["FePtO-260"].qmax_values == (20.0,)

    def test_excluded_directories_are_not_walked(self, tmp_path):
        build_tree(tmp_path)
        inventory = scan(tmp_path)
        files = inventory.groups["FePtO-260"].files
        assert not any("__pycache__" in str(found.path) for found in files)
        assert "__pycache__" in DEFAULT_EXCLUDES

    def test_non_data_files_are_listed_not_discarded(self, tmp_path):
        build_tree(tmp_path)
        names = {path.name for path in scan(tmp_path).unrecognised}
        assert "Fe2O3.cif" in names
        assert "data.opju" in names

    def test_mixed_techniques_is_flagged_for_confirmation(self, tmp_path):
        build_tree(tmp_path)
        group = scan(tmp_path).groups["FePtO-260"]
        assert IssueCode.MIXED_TECHNIQUES in group.issues

    def test_missing_qmax_is_flagged(self, tmp_path):
        (tmp_path / "no_qmax.gr").write_text("1 2\n", encoding="utf-8")
        group = scan(tmp_path).groups["no_qmax"]
        assert IssueCode.MISSING_QMAX in group.issues

    def test_fit_without_observed_data_is_flagged(self, tmp_path):
        (tmp_path / "s-qmax20.fgr").write_text(
            "r Gcalc Gobs Gdiff\n1 2 3 4\n", encoding="utf-8"
        )
        group = scan(tmp_path).groups["s"]
        assert IssueCode.FGR_WITHOUT_OBSERVED in group.issues

    def test_identity_table_renames_the_group(self, tmp_path):
        build_tree(tmp_path)
        identity = parse_identity_mapping("FePtO-260=Sample A")
        assert scan(tmp_path, identity=identity).sample_ids == ("Sample A",)

    def test_summary_mentions_every_sample(self, tmp_path):
        build_tree(tmp_path)
        summary = scan(tmp_path).summary()
        assert "FePtO-260" in summary
        assert "Qmax=20" in summary

    def test_wavelet_file_joins_its_sample_folder_not_a_wt_multiple_phantom(self, tmp_path):
        # Regression: wt_marked_MULTIPLE.txt is Athena's generic export name —
        # resolving the sample from the filename used to produce a bogus
        # "wt_MULTIPLE" group instead of joining Cu_10-13's real data.
        sample_dir = tmp_path / "Cu_10-13"
        sample_dir.mkdir()
        (sample_dir / "Cu_10-13.nor").write_text("7100 0.1\n7101 0.2\n", encoding="utf-8")
        wt_dir = sample_dir / "WT"
        wt_dir.mkdir()
        (wt_dir / "wt_marked_MULTIPLE.txt").write_text(
            "# k R sample\n0 0 1\n0 1 2\n1 0 3\n1 1 4\n", encoding="utf-8"
        )

        inventory = scan(tmp_path)

        assert inventory.sample_ids == ("Cu_10-13",)
        group = inventory.groups["Cu_10-13"]
        assert {found.kind for found in group.files} == {DataKind.MU_NORM, DataKind.WAVELET}

    def test_non_directory_is_refused(self, tmp_path):
        path = tmp_path / "a.gr"
        path.write_text("1 2\n", encoding="utf-8")
        with pytest.raises(NotADirectoryError):
            scan(path)
