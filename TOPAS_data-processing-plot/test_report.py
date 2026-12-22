from __future__ import annotations

from pathlib import Path

import pytest

from topas_out_parser import parse_out
from topas_report_service import build_report, write_report_artifacts


ROOT = Path("tests/fixtures/rietveld")


pytestmark = pytest.mark.skipif(not ROOT.is_dir(), reason="Optional external refinement fixtures are absent")


def test_out_parser_reads_metrics_phase_lattice_and_qpa() -> None:
    result = parse_out(ROOT / "02_XRD_Final/Li100/Li100_final_errors.out")

    assert result.r_wp.value == 10.2672938
    assert result.gof.value == 4.04663427
    assert result.qpa_weights["Li2MnO3"].value == 45.154
    assert len(result.phases) == 3
    lmo = result.phases[0]
    assert lmo.lattice["a"].value == 4.941081
    assert lmo.lattice["a"].esd == 0.000544
    assert lmo.weight_percent.value == 34.54


def test_out_parser_ignores_min_max_when_reading_nd_lattice() -> None:
    result = parse_out(ROOT / "03_ND_Final/Li100/Li100_codex_work_errors.out")
    nmc = next(item for item in result.phases if item.name.startswith("LiNi"))

    assert nmc.lattice["a"].value == 2.856327
    assert nmc.lattice["c"].value == 14.203830


def test_report_reconciles_eight_methods_without_diagnostics() -> None:
    document = build_report(ROOT)

    assert len(document.methods) == 8
    assert not document.diagnostics
    li100_xrd = next(
        item for item in document.methods if item.sample == "Li100" and item.method == "XRD"
    )
    assert li100_xrd.out is not None
    assert li100_xrd.out.r_wp.value == 10.2672938
    assert li100_xrd.axis_kind == "2theta"
    assert [item.phase_id for item in li100_xrd.phases] == [
        "Li2MnO3",
        "NMC111",
        "LiMn2O4",
    ]
    assert li100_xrd.phases[0].weight_percent == 45.154
    assert round(li100_xrd.phases[0].volume.value or 0, 3) == 200.03


def test_report_artifacts_are_machine_readable() -> None:
    document = build_report(ROOT)
    json_path, diagnostics_path = write_report_artifacts(document, Path("/tmp/topas_report_test"))

    assert json_path.exists()
    assert diagnostics_path.exists()
    assert "severity,code,message" in diagnostics_path.read_text(encoding="utf-8")
