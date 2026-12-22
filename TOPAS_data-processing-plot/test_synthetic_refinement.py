"""Generated TOPAS output checks that require no external measurements."""

from topas_out_parser import parse_out


def test_generated_refinement_keeps_uncertainty_and_ignores_bounds(tmp_path):
    sample = tmp_path / "synthetic.out"
    sample.write_text(
        "r_wp 6.25 gof 1.25\n"
        "qpa_w_lmo 40.0\n"
        "str\n"
        'phase_name "Phase A"\n'
        "a @ 4.8`_0.002 min 4.0 max 5.0\n"
        "MVW(100,200,40.0)\n"
        "str\n"
        'phase_name "Phase B"\n'
        "a alias_a 3.5 min 3.4 max 3.6\n"
        "c @ 10.2 max 11.0\n",
        encoding="utf-8",
    )
    result = parse_out(sample)
    assert result.r_wp.value == 6.25
    assert result.gof.value == 1.25
    assert result.qpa_weights["Li2MnO3"].value == 40.0
    first, second = result.phases
    assert first.lattice["a"].value == 4.8
    assert first.lattice["a"].esd == 0.002
    assert first.weight_percent.value == 40
    assert second.lattice["a"].value == 3.5
    assert second.lattice["c"].value == 10.2
