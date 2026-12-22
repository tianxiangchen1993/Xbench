from pathlib import Path
from tempfile import TemporaryDirectory

import topas_multiphase_core as core


def fixture(*parts: str) -> Path:
    return (
        Path(__file__).parent
        / "tests/fixtures/rietveld"
        / Path(*parts)
    )


def main() -> None:
    assert core.normalize_originpro_sample_name("Li100_final_errors") == "Li100"
    assert core.normalize_originpro_sample_name("Li100_phase_hkl") == "Li100"
    assert core.normalize_originpro_sample_name("Li100_codex_work_errors") == "Li100"
    assert core.normalize_originpro_sample_name("My Sample") == "My Sample"
    assert core.originpro_mode_tag("2theta") == "XRD"
    assert core.originpro_mode_tag("d-spacing") == "ND"

    source = fixture("03_ND_Final", "Li100", "Li100_phase_hkl.inp")
    phases = core.parse_inp_phases(source)
    assert [phase.name for phase in phases] == [
        "LiNi0.33Co0.33Mn0.33O2",
        "Li2MnO3",
        "LiMn2O4",
    ]
    assert core.detect_axis_kind(source) == "d-spacing"

    with TemporaryDirectory() as folder:
        output = Path(folder) / "patched.inp"
        patched, patched_phases = core.patch_inp_for_multiphase_hkl(source, output)
        text = patched.read_text(encoding="utf-8")
        assert len(patched_phases) == 3
        assert text.count("Create_hklm_d_Th2_Ip_file(") == 3
        assert patched.with_suffix(".phases.json").exists()

    profile_outputs = core.parse_declared_output_files(
        fixture("03_ND_Final", "Li100", "Li100_codex_work_errors.inp")
    )
    assert profile_outputs == {
        "x_yobs": "Li100_codex_work_errors_X_Yobs.xy",
        "fit": "Li100_codex_work_errors_Yobs_Ycalc_and_Difference.txt",
        "generic_hkl": "Li100_codex_work_errors_hklm_d_Th2_Ip.txt",
    }

    phase_outputs = core.parse_declared_output_files(source)
    assert "x_yobs" not in phase_outputs
    assert "fit" not in phase_outputs

    xrd_hkls = core.parse_phase_hkl_declarations(
        fixture("02_XRD_Final", "Li100", "Li100_phase_hkl.inp")
    )
    assert [(item.phase_name, item.filename) for item in xrd_hkls.declarations] == [
        ("Li2MnO3", "Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt"),
        ("LiNi0.33Co0.33Mn0.33O2", "Li100_XRD_NCM111_hklm_d_Th2_Ip.txt"),
        ("LiMn2O4", "Li100_XRD_LiMn2O4_hklm_d_Th2_Ip.txt"),
    ]

    nd_hkls = core.parse_phase_hkl_declarations(source)
    assert [(item.phase_name, item.filename) for item in nd_hkls.declarations] == [
        ("LiNi0.33Co0.33Mn0.33O2", "Li100_ND_NCM111_hklm_d_Th2_Ip.txt"),
        ("Li2MnO3", "Li100_ND_Li2MnO3_hklm_d_Th2_Ip.txt"),
        ("LiMn2O4", "Li100_ND_LiMn2O4_hklm_d_Th2_Ip.txt"),
    ]

    two_phase_hkls = core.parse_phase_hkl_declarations(
        fixture("02_XRD_Final", "Li120", "Li120_phase_hkl.inp")
    )
    assert [(item.phase_name, item.filename) for item in two_phase_hkls.declarations] == [
        ("Li2MnO3", "Li120_XRD_Li2MnO3_hklm_d_Th2_Ip.txt"),
        ("LiNi0.33Co0.33Mn0.33O2", "Li120_XRD_NCM111_hklm_d_Th2_Ip.txt"),
    ]

    xrd_phases = core.parse_inp_phases(
        fixture("02_XRD_Final", "Li100", "Li100_phase_hkl.inp")
    )
    discovered = core.discover_phase_hkl_files(
        fixture("02_XRD_Final", "Li100"),
        fixture("02_XRD_Final", "Li100", "Li100_phase_hkl.inp"),
        xrd_phases,
    )
    assert list(discovered) == [phase.name for phase in xrd_phases]
    assert [path.name for path in discovered.values()] == [
        "Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt",
        "Li100_XRD_NCM111_hklm_d_Th2_Ip.txt",
        "Li100_XRD_LiMn2O4_hklm_d_Th2_Ip.txt",
    ]

    with TemporaryDirectory() as folder:
        malformed = Path(folder) / "malformed.inp"
        malformed.write_text(
            'str\n'
            '  phase_name "A"\n'
            '  Create_hklm_d_Th2_Ip_file("C:\\Data\\Li100\\α_hkl.txt")\n'
            "  Create_hklm_d_Th2_Ip_file(A_duplicate.txt)\n"
            "str\n"
            '  phase_name "B"\n'
            "' Create_hklm_d_Th2_Ip_file(B_commented.txt)",
            encoding="utf-8",
        )
        parsed = core.parse_phase_hkl_declarations(malformed)
        assert [item.filename for item in parsed.declarations] == [
            r"C:\Data\Li100\α_hkl.txt",
            "A_duplicate.txt",
        ]
        assert [(issue.phase_name, issue.code) for issue in parsed.issues] == [
            ("A", "duplicate_hkl_declaration"),
            ("B", "missing_hkl_declaration"),
        ]


if __name__ == "__main__":
    main()
