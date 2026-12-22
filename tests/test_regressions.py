"""Regressions from the v0.7.0 review pass.

Each test here is named for the wrong answer the code used to give.  They are
kept together rather than filed into the per-module suites because what they
have in common is how they failed: not by raising, but by returning something
plausible.  That is the class of bug this platform exists to prevent — a figure
that looks right and is not — so it gets its own file.
"""

from __future__ import annotations

import os

import pytest

from xbench_core import naming, units
from xbench_core.discovery import FoundFile, scan
from xbench_core.errors import UnitError
from xbench_core.kinds import DataKind, Technique, known_suffix
from xbench_core.models import Measurement, Probe, Sample
from xbench_core.provenance import Provenance
from xbench_core.quantity import Value, parse_bracket_value
from xbench_core.readers import read_table


class TestSampleNamesWithDecimals:
    """``Li1.2Ni0.8O2.nor`` used to become the sample ``Li1``."""

    @pytest.mark.parametrize(
        ("filename", "expected"),
        [
            ("Li1.2Ni0.8O2.nor", "Li1.2Ni0.8O2"),
            ("Na0.44MnO2_fresh.chik3", "Na0.44MnO2_fresh"),
            ("Li1.2Mn0.6Ni0.2O2-qmax20.gr", "Li1.2Mn0.6Ni0.2O2"),
            ("La0.8Sr0.2CoO3.lorch.gr", "La0.8Sr0.2CoO3"),
            ("FePtO-260-qmax30.lorch.gr", "FePtO-260"),
            ("Li100_final_errors_X_Yobs.xy", "Li100"),
            ("Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt", "Li100"),
        ],
    )
    def test_the_composition_survives(self, filename, expected):
        assert naming.base_sample_name(filename) == expected

    def test_two_compositions_do_not_collapse_into_one_sample(self, tmp_path):
        """The failure that mattered: different samples silently merged."""
        rows = "\n".join(f"{i * 0.01:.4f} {i * 0.5:.4f}" for i in range(20)) + "\n"
        (tmp_path / "Li1.2Mn0.6Ni0.2O2-qmax20.gr").write_text(rows)
        (tmp_path / "Li1.5Mn0.5O2.nor").write_text(rows)
        inventory = scan(tmp_path)
        assert len(inventory.groups) == 2, "Do not merge different compositions"

    def test_known_suffix_prefers_the_longest_match(self):
        assert known_suffix("a.lorch.gr") == ".lorch.gr"
        assert known_suffix("a.gr") == ".gr"
        assert known_suffix("Li1.2NiO2") == ""


class TestProcessingMarkersNeedBoundaries:
    """``Final100`` used to lose its ``Final`` and become the sample ``100``."""

    @pytest.mark.parametrize(
        ("stem", "expected"),
        [
            ("Final100", "Final100"),
            ("NeutronOxide", "NeutronOxide"),
            ("LiFeMarkedX", "LiFeMarkedX"),
            ("Li100_final_errors", "Li100"),
            ("FePtO-260-qmax30", "FePtO-260"),
        ],
    )
    def test_only_whole_tokens_are_stripped(self, stem, expected):
        assert naming.strip_processing_markers(stem) == expected

    def test_an_implausible_qmax_is_left_alone(self):
        """Stripping what extract_qmax refuses made the two disagree."""
        assert naming.extract_qmax("run_qmax2026") is None
        assert naming.strip_processing_markers("run_qmax2026") == "run_qmax2026"


class TestLargeEsdFormatting:
    """``Value(1520.3, 150.0).format()`` used to raise ValueError."""

    @pytest.mark.parametrize(
        ("value", "esd", "expected"),
        [
            (4.941081, 0.000544, "4.94108(54)"),
            (1520.3, 150.0, "1520(150)"),
            (1234.0, 544.0, "1230(540)"),  # rounded to the esd’s last place (tens)
            (330.706, 99.9, "330(100)"),
        ],
    )
    def test_it_formats_instead_of_crashing(self, value, esd, expected):
        assert Value(value, esd).format() == expected


class TestBracketNotationWithAnExponent:
    """``1.23e-4(5)`` used to give a tenfold inflated error bar."""

    def test_the_exponent_applies_to_the_esd_too(self):
        parsed = parse_bracket_value("1.23e-4(5)")
        assert parsed.value == pytest.approx(1.23e-4)
        assert parsed.esd == pytest.approx(5e-6, rel=1e-9)

    def test_plain_decimal_notation_is_unchanged(self):
        assert parse_bracket_value("4.94108(54)").esd == pytest.approx(0.00054)


class TestNeutronIsNotXray:
    """A ``*_ND_*`` TOPAS export used to be reported as XRD."""

    def test_the_method_in_the_name_wins(self):
        neutron = FoundFile(
            path=naming.Path("Li130_ND_NCM111_hklm_d_Th2_Ip.txt"),
            kind=DataKind.HKL_TICKS,
            sample_id="Li130",
            method="ND",
        )
        assert neutron.technique == Technique.ND

    def test_without_a_method_it_stays_xray(self):
        xray = FoundFile(
            path=naming.Path("S1.xye"), kind=DataKind.XYE, sample_id="S1"
        )
        assert xray.technique == Technique.XRD

    def test_a_neutron_scan_is_reachable_through_the_nd_filter(self, tmp_path):
        rows = "\n".join(f"{i} {i} {i} {i} {i}.0 {i}.0 {i}.0" for i in range(1, 12))
        (tmp_path / "Li130_ND_NCM111_hklm_d_Th2_Ip.txt").write_text(rows + "\n")
        inventory = scan(tmp_path)
        assert inventory.filtered(frozenset({Technique.ND})).n_files == 1
        assert inventory.filtered(frozenset({Technique.XRD})).n_files == 0


class TestReaderTellsTheTruthAboutWhatItRead:
    def test_a_short_read_is_reported(self, tmp_path):
        path = tmp_path / "two_blocks.gr"
        path.write_text("1 2\n3 4\nEND OF SCAN\n5 6\n7 8\n")
        table = read_table(path)
        assert table.n_rows == 2
        assert table.stopped_at_line == 3
        assert table.warnings and "Line 3" in table.warnings[0]

    def test_a_complete_read_warns_about_nothing(self, tmp_path):
        path = tmp_path / "clean.gr"
        path.write_text("1 2\n3 4\n")
        table = read_table(path)
        assert table.stopped_at_line is None
        assert table.warnings == ()

    def test_nan_is_counted_rather_than_hidden(self, tmp_path):
        path = tmp_path / "gap.gr"
        path.write_text("1 2\n3 nan\n4 5\n")
        table = read_table(path)
        assert table.n_rows == 3
        assert table.n_nonfinite == 1
        assert any("NaN" in note for note in table.warnings)


class TestProvenanceActuallyHashes:
    def test_a_same_size_same_mtime_rewrite_is_stale(self, tmp_path):
        path = tmp_path / "a.gr"
        path.write_text("1 2\n3 4\n")
        record = Provenance.of_file(path)
        stat = path.stat()
        path.write_text("1 9\n3 4\n")           # same byte count
        os.utime(path, (stat.st_atime, stat.st_mtime))  # same mtime
        assert record.is_stale(), "same size, Detect edits even with identical timestamps"

    def test_an_untouched_file_is_not_stale(self, tmp_path):
        path = tmp_path / "b.gr"
        path.write_text("1 2\n")
        assert not Provenance.of_file(path).is_stale()


class TestProbeCannotContradictItself:
    def test_inconsistent_energy_and_wavelength_are_refused(self):
        with pytest.raises(UnitError, match="inconsistent"):
            Probe(energy_ev=8000.0, wavelength_a=0.5)

    def test_consistent_values_are_accepted(self):
        probe = Probe(energy_ev=8000.0, wavelength_a=units.wavelength_from_energy(8000.0))
        assert probe.wavelength_a == pytest.approx(1.5498, abs=1e-3)


class TestTechniqueLookupComparesByValue:
    def test_a_plain_string_technique_still_matches(self):
        measurement = Measurement("XAS", Probe(energy_ev=8000.0))
        sample = Sample(sample_id="S1", measurements=[measurement])
        assert sample.techniques == ("XAS",)
        assert len(sample.measurements_of(Technique.XAS)) == 1


class TestPdfLengthsAreNamedForWhatTheyAre:
    def test_resolution_and_ripple_period_differ_by_two(self):
        assert units.pdf_termination_ripple_period(20.0) == pytest.approx(
            2 * units.pdf_real_space_resolution(20.0)
        )

    def test_resolution_is_pi_over_qmax(self):
        assert units.pdf_real_space_resolution(20.0) == pytest.approx(0.15708, abs=1e-5)

    def test_both_refuse_a_nonpositive_qmax(self):
        for function in (units.pdf_real_space_resolution, units.pdf_termination_ripple_period):
            with pytest.raises(UnitError):
                function(0.0)
