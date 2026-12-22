"""File classification and name parsing, against real file names from the group's data."""

from __future__ import annotations

import pytest

from xbench_core.kinds import DataKind, Technique, kind_for_path, spec_for
from xbench_core.naming import (
    base_sample_name,
    extract_qmax,
    has_lorch_marker,
    parse_identity_mapping,
    parse_topas_name,
    wavelet_sample_name,
)


class TestKindForPath:
    @pytest.mark.parametrize(
        ("name", "kind"),
        [
            # ExampleBatch (total scattering)
            ("FePtO-260-qmax15.gr", DataKind.GR),
            ("FePtO-260-qmax15.lorch.gr", DataKind.GR_LORCH),
            ("FePtO-260-qmax15.sq", DataKind.SQ),
            ("FePtO-260-qmax15.fq", DataKind.FQ),
            ("FePtO-260-qmax15.iq", DataKind.IQ),
            ("FePtO-260.xye", DataKind.XYE),
            ("FePtO-260-qmax20_x-ray_pdf_fit.fgr", DataKind.FGR),
            # Example (TOPAS)
            ("Li100_final_X_Yobs.xy", DataKind.XY_PROFILE),
            ("Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt", DataKind.HKL_TICKS),
            # XAFS
            ("Cu3_fresh.nor", DataKind.MU_NORM),
            ("Cu3_fresh.nder", DataKind.MU_DERIV),
            ("Cu3_fresh.chik3", DataKind.CHI_K),
            ("Cu3_fresh.chir_mag", DataKind.CHI_R_MAG),
            ("Cu3_fresh.rmag", DataKind.CHI_R_MAG),
            ("wt_marked_MULTIPLE.txt", DataKind.WAVELET),
        ],
    )
    def test_classification(self, name, kind):
        assert kind_for_path(name) is kind

    def test_lorch_gr_wins_over_plain_gr(self):
        """Longest-suffix-first matters: .lorch.gr must not be read as .gr."""
        assert kind_for_path("s.lorch.gr") is DataKind.GR_LORCH
        assert kind_for_path("s.gr") is DataKind.GR

    @pytest.mark.parametrize("name", ["notes.docx", "data.opju", "Fe2O3.cif", "image.png"])
    def test_non_data_files_are_unclassified(self, name):
        assert kind_for_path(name) is None


class TestKindSpecs:
    def test_fgr_has_an_exact_four_column_contract(self):
        spec = spec_for(DataKind.FGR)
        assert spec.exact_columns == 4
        assert spec.column_names == ("r", "gcalc", "gobs", "gdiff")

    def test_sq_reference_line_is_one_and_fq_is_zero(self):
        assert spec_for(DataKind.SQ).reference_line == 1.0
        assert spec_for(DataKind.FQ).reference_line == 0.0
        assert spec_for(DataKind.GR).reference_line == 0.0

    def test_total_scattering_kinds_need_qmax(self):
        for kind in (DataKind.IQ, DataKind.SQ, DataKind.FQ, DataKind.GR,
                     DataKind.GR_LORCH, DataKind.FGR):
            assert spec_for(kind).qmax_relevant

    def test_chik3_spec_warns_about_double_weighting(self):
        assert "ALREADY" in spec_for(DataKind.CHI_K).description

    def test_techniques_are_assigned(self):
        assert spec_for(DataKind.GR).technique is Technique.TOTAL_SCATTERING
        assert spec_for(DataKind.XYE).technique is Technique.XRD
        assert spec_for(DataKind.MU_NORM).technique is Technique.XAS


class TestQmax:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("FePtO-260-qmax15.gr", 15.0),
            ("FePtO-260-qmax-20.gr", 20.0),
            ("sample_qmax_30.sq", 30.0),
            ("sample qmax 22.5.fq", 22.5),
            ("FePtO-260.xye", None),
        ],
    )
    def test_extraction(self, name, expected):
        assert extract_qmax(name) == expected

    def test_implausible_values_are_rejected(self):
        """A stray 'qmax2026' from a date must not become Q_max."""
        assert extract_qmax("run_qmax2026.gr") is None

    def test_lorch_marker(self):
        assert has_lorch_marker("s-qmax20.lorch.gr")
        assert not has_lorch_marker("s-qmax20.gr")


class TestBaseSampleName:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("FePtO-260-qmax15.lorch.gr", "FePtO-260"),
            ("FePtO-260-qmax20_x-ray_pdf_fit.fgr", "FePtO-260"),
            ("FePtO-260.xye", "FePtO-260"),
            ("Li100_final_X_Yobs.xy", "Li100"),
            ("Li100_final_errors_X_Yobs.xy", "Li100"),
        ],
    )
    def test_stripping(self, name, expected):
        assert base_sample_name(name) == expected

    def test_three_techniques_of_one_sample_collapse_to_one_name(self):
        names = [
            "FePtO-260.xye",
            "FePtO-260-qmax20.gr",
            "FePtO-260-qmax20_x-ray_pdf_fit.fgr",
        ]
        assert len({base_sample_name(name) for name in names}) == 1


class TestWaveletSampleName:
    def test_base_sample_name_cannot_find_a_sample_in_the_literal_filename(self):
        # Athena's export is always literally "marked" — this is the exact bug
        # report: base_sample_name derives "wt_MULTIPLE" for every sample.
        assert base_sample_name("wt_marked_MULTIPLE.txt") == "wt_MULTIPLE"

    def test_recovers_the_sample_from_a_wt_subfolder(self, tmp_path):
        path = tmp_path / "WJC" / "Cu_10-13" / "Cu_10-13" / "WT" / "wt_marked_MULTIPLE.txt"
        assert wavelet_sample_name(path) == "Cu_10-13"

    def test_recovers_the_sample_when_there_is_no_wt_subfolder(self, tmp_path):
        path = tmp_path / "WJC" / "Cu_10-13" / "wt_marked_MULTIPLE.txt"
        assert wavelet_sample_name(path) == "Cu_10-13"

    @pytest.mark.parametrize("category", ["WT", "wavelet", "XANES", "Raw", "Processed"])
    def test_walks_past_any_processing_category_folder(self, tmp_path, category):
        path = tmp_path / "Cu_10-13" / category / "wt_marked_MULTIPLE.txt"
        assert wavelet_sample_name(path) == "Cu_10-13"


class TestIdentityTable:
    def test_parses_mapping_block(self):
        table = parse_identity_mapping(
            "# comment\n"
            "FePtO-260=Sample A\n"
            "\n"
            "FePtO-290-qmax30 = Sample B\n"
        )
        assert len(table) == 2
        assert table.resolve("FePtO-260-qmax15.gr") == "Sample A"
        assert table.resolve("FePtO-290-qmax30.gr") == "Sample B"

    def test_unmapped_file_falls_back_to_detected_name(self):
        table = parse_identity_mapping("FePtO-260=Sample A")
        assert table.resolve("Li100_final_X_Yobs.xy") == "Li100"

    @pytest.mark.parametrize("bad", ["no equals sign", "=empty source", "empty target="])
    def test_malformed_lines_name_the_line(self, bad):
        with pytest.raises(ValueError, match="Step 1 row"):
            parse_identity_mapping(bad)


class TestTopasNames:
    """TOPAS encodes sample, radiation and phase in one stem — split all three."""

    def test_phase_reflection_list(self):
        parsed = parse_topas_name("Li100_XRD_Li2MnO3_hklm_d_Th2_Ip")
        assert parsed is not None
        assert (parsed.sample, parsed.method, parsed.phase) == ("Li100", "XRD", "Li2MnO3")

    def test_neutron_variant(self):
        parsed = parse_topas_name("Li130_ND_NCM111_hklm_d_Th2_Ip")
        assert (parsed.sample, parsed.method, parsed.phase) == ("Li130", "ND", "NCM111")

    def test_non_topas_stem_returns_none(self):
        assert parse_topas_name("FePtO-260-qmax20") is None

    def test_every_phase_of_one_sample_groups_under_that_sample(self):
        names = [
            "Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt",
            "Li100_XRD_LiMn2O4_hklm_d_Th2_Ip.txt",
            "Li100_XRD_NCM111_hklm_d_Th2_Ip.txt",
            "Li100_final_X_Yobs.xy",
            "Li100_final_errors_X_Yobs.xy",
        ]
        assert {base_sample_name(name) for name in names} == {"Li100"}
