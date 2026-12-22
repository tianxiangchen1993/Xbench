"""Synthetic-only unit tests for the xbench_echem plugin (zero real experimental data)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from xbench_core import kinds, plugins
from xbench_core.kinds import DataKind, SPECS, Technique, sniff_kind
from xbench_core.recipes import Recipe, RecipeStep
from xbench_core.units import AXIS_LABELS
from xbench_echem import (
    EchemAnalysisConfig,
    analyze_echem_records,
    load_chi_signal,
    pair_pre_post_lsv,
    register,
    scan_chi_source,
)


@pytest.fixture(autouse=True)
def _isolated_registry():
    members = {cls: dict(cls._members) for cls in (DataKind, Technique)}
    specs, sniffers, axes = dict(SPECS), list(kinds._SNIFFERS), dict(AXIS_LABELS)
    loaded = dict(plugins._LOADED)
    yield
    for cls, before in members.items():
        for value in [v for v in cls._members if v not in before]:
            cls.unregister(value)
    SPECS.clear()
    SPECS.update(specs)
    kinds._SNIFFERS[:] = sniffers
    AXIS_LABELS.clear()
    AXIS_LABELS.update(axes)
    kinds._rebuild_suffix_map()
    plugins._LOADED.clear()
    plugins._LOADED.update(loaded)


def test_echem_registration_is_idempotent_and_sniffs_chi(tmp_path: Path) -> None:
    cv_k1, lsv_k1, cp_k1 = register()
    cv_k2, lsv_k2, cp_k2 = register()
    assert (cv_k1, lsv_k1, cp_k1) == (cv_k2, lsv_k2, cp_k2)

    lsv_file = tmp_path / "lsv_sample.txt"
    lsv_file.write_text(
        "Synthetic example\nLinear Sweep Voltammetry\nInstrument Model: CHI760E\n"
        "Scan Rate (V/s) = 0.005\nPotential/V, Current/A\n0.50, 0.0010\n0.70, 0.0030\n",
        encoding="utf-8",
    )
    cp_file = tmp_path / "cp_hold.txt"
    cp_file.write_text(
        "Synthetic example\nMulti-Current Steps\nInstrument Model: CHI760E\n"
        "T1 (s) = 3600\ni1 (V) = 0.01\nTime/sec, Potential/V\n0.0, 1.45\n1800.0, 1.48\n",
        encoding="utf-8",
    )
    prose_file = tmp_path / "notes.txt"
    prose_file.write_text("Meeting notes about electrochemistry.\n", encoding="utf-8")

    assert sniff_kind(lsv_file) == lsv_k1
    assert sniff_kind(cp_file) == cp_k1
    assert sniff_kind(prose_file) is None


def test_lsv_interpolation_no_extrapolation_and_pre_post_pairing(tmp_path: Path) -> None:
    sample_dir = tmp_path / "CatA"
    sample_dir.mkdir()
    (sample_dir / "01_lsv_init.txt").write_text(
        "Synthetic example\nLinear Sweep Voltammetry\nInstrument Model: CHI760E\n"
        "Potential/V, Current/A\n0.6, 0.001\n0.8, 0.003\n",
        encoding="utf-8",
    )
    (sample_dir / "03_lsv_after_cp.txt").write_text(
        "Synthetic example\nLinear Sweep Voltammetry\nInstrument Model: CHI760E\n"
        "Potential/V, Current/A\n0.6, 0.0012\n0.8, 0.0036\n",
        encoding="utf-8",
    )
    (sample_dir / "03_lsv_after_cp.bin").write_bytes(b"\x01\x02\x03\x04")

    records, failures = scan_chi_source(tmp_path)
    assert not failures
    assert len(records) == 2

    cfg = EchemAnalysisConfig(lsv_probe_potentials_v=(0.7, 0.9))
    metrics, _ = analyze_echem_records(records, cfg)
    pre_row = next(m for m in metrics if m["role"] == "pre_cp_candidate")
    post_row = next(m for m in metrics if m["role"] == "post_cp")

    assert pre_row["I_mA_at_0.7V"] == pytest.approx(2.0)
    assert pre_row["I_mA_at_0.9V"] is None
    assert "BIN_PAIR_MISSING" in pre_row["qc_flags"]
    assert "BIN_PAIR_MISSING" not in post_row["qc_flags"]

    pairs = pair_pre_post_lsv(metrics, probe_potentials_v=(0.7, 0.9))
    pair_07 = next(p for p in pairs if p["potential_V"] == 0.7)
    pair_09 = next(p for p in pairs if p["potential_V"] == 0.9)
    assert pair_07["delta_mA"] == pytest.approx(0.4)
    assert pair_09["delta_mA"] is None


def test_cv_direction_switch_segmentation_and_zip_ingest(tmp_path: Path) -> None:
    zip_path = tmp_path / "batch.zip"
    cv_text = (
        "date\nCyclic Voltammetry\nSegment = 2\nPotential/V, Current/A\n"
        "0.0, 0.0\n0.5, 0.001\n1.0, 0.002\n0.5, -0.0005\n0.0, -0.001\n"
    )
    cp_text = (
        "date\nMulti-Current Steps\nT1 (s) = 100\ni1 (V) = 0.01\n"
        "Time/sec, Potential/V\n0, 1.50\n50, 1.53\n"
    )
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("S1/cv.txt", cv_text)
        zf.writestr("S1/cv.bin", b"rawbin")
        zf.writestr("S1/cp.txt", cp_text)

    records, failures = scan_chi_source(zip_path)
    assert not failures
    cv_rec = next(r for r in records if r.method == "CV")
    assert cv_rec.segments is not None
    assert int(cv_rec.segments.max()) == 2
    assert len(cv_rec.signal.data) == 5

    metrics, _ = analyze_echem_records(records)
    cp_m = next(m for m in metrics if m["type"] == "CP")
    assert "CP_SHORTER_THAN_PROGRAMMED" in cp_m["qc_flags"]
    assert "CP_SETPOINT_UNIT_UNVERIFIED" in cp_m["qc_flags"]


def test_echem_steps_and_recipe_json_replay(tmp_path: Path) -> None:
    lsv_path = tmp_path / "pol.txt"
    lsv_path.write_text(
        "date\nLinear Sweep Voltammetry\nInstrument Model: CHI760E\n"
        "Potential/V, Current/A\n0.20, 0.010\n0.40, 0.020\n0.60, 0.040\n",
        encoding="utf-8",
    )
    sig = load_chi_signal(lsv_path).evolve(sigma=np.array([1e-4, 2e-4, 4e-4]))

    recipe = Recipe(
        steps=(
            RecipeStep("echem_ir_compensate", {"r_u_ohm": 5.0, "fraction": 0.8}),
            RecipeStep("echem_to_rhe", {"e_ref_v": 0.197, "ph": 13.0, "reference_name": "Ag/AgCl"}),
            RecipeStep("echem_current_density", {"area_cm2": 0.196, "output_unit": "mA/cm^2"}),
        )
    )
    out1 = recipe.run(sig)
    replayed = Recipe.from_dict(json.loads(json.dumps(Recipe.from_history(out1).to_dict()))).run(sig)

    np.testing.assert_allclose(out1.x, replayed.x)
    np.testing.assert_allclose(out1.data, replayed.data)
    assert out1.sigma is not None
    np.testing.assert_allclose(out1.sigma, sig.sigma * (1000.0 / 0.196))
    assert out1.axes[0].unit == "V vs. RHE"
    assert out1.unit == "mA/cm^2"
    assert len(out1.history) == 3
