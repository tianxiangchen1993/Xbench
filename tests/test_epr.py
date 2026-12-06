"""Synthetic-only unit tests for the xbench_epr plugin (zero real experimental data)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from xbench_core import kinds, plugins
from xbench_core.kinds import DataKind, SPECS, Technique, sniff_kind
from xbench_core.recipes import Recipe, RecipeStep
from xbench_core.units import AXIS_LABELS
from xbench_epr import (
    EprSpecies,
    fit_species_fractions,
    load_bruker_bes3t,
    load_epr_ascii,
    peisach_blumberg_ratio,
    register,
    simulate_cw_powder,
)
from xbench_epr.plugin import BOHR_MAGNETON, PLANCK_H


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


def _write_synthetic_bes3t(
    stem: Path,
    b_gauss: np.ndarray,
    y_data: np.ndarray,
    *,
    mw_freq_hz: float = 9.425e9,
    mw_power_w: float = 0.004,
    temp_k: float = 100.0,
) -> tuple[Path, Path]:
    dsc_path = stem.with_suffix(".DSC")
    dta_path = stem.with_suffix(".DTA")
    xpts = b_gauss.size
    xmin = float(b_gauss[0])
    xwid = float(b_gauss[-1] - b_gauss[0])
    dsc_text = (
        "#DESC\t1.2 * DESCRIPTOR INFORMATION\n"
        "BSEQ\tBIG\n"
        "IKKF\tREAL\n"
        "IRFMT\tD\n"
        f"XPTS\t{xpts}\n"
        f"XMIN\t{xmin:.6f}\n"
        f"XWID\t{xwid:.6f}\n"
        "TITL\t'Synthetic_Cu_Test'\n"
        "XUNI\t'G'\n"
        "#SPL\t1.2 * STANDARD PARAMETER LAYER\n"
        f"MWFQ\t{mw_freq_hz:.6e}\n"
        f"MWPW\t{mw_power_w:.6f}\n"
        "AVGS\t4\n"
        "B0MA\t0.0001\n"
        f"STMP\t{temp_k:.2f}\n"
    )
    dsc_path.write_text(dsc_text, encoding="utf-8")
    dta_path.write_bytes(np.asarray(y_data, dtype=">f8").tobytes())
    return dta_path, dsc_path


def test_epr_registration_and_bes3t_gauss_to_mt_conversion(tmp_path: Path) -> None:
    cw1, cw2d_1 = register()
    cw2, cw2d_2 = register()
    assert (cw1, cw2d_1) == (cw2, cw2d_2)

    b_gauss = np.linspace(2000.0, 4500.0, 500)
    b_mt = b_gauss / 10.0
    # Synthetic derivative Gaussian centered at 325 mT
    sig_w = 8.0
    y_true = -((b_mt - 325.0) / (sig_w ** 2)) * np.exp(-0.5 * ((b_mt - 325.0) / sig_w) ** 2)
    dta_path, _ = _write_synthetic_bes3t(tmp_path / "synth_1d", b_gauss, y_true)

    sig = load_bruker_bes3t(dta_path)
    np.testing.assert_allclose(sig.x, b_mt, rtol=1e-12)
    np.testing.assert_allclose(sig.data, y_true, rtol=1e-12)
    assert sig.metadata["mw_freq_ghz"] == pytest.approx(9.425)
    assert sig.metadata["mod_amp_mt"] == pytest.approx(0.1)


def test_bes3t_2d_with_ygf_and_ascii_gfactor_recovery(tmp_path: Path) -> None:
    register()
    xpts, ypts = 120, 3
    b_gauss = np.linspace(2400.0, 4200.0, xpts)
    temps = np.array([80.0, 140.0, 200.0], dtype=">f8")
    data_2d = np.vstack([np.sin(np.linspace(0, 6.28, xpts)) * (i + 1) for i in range(ypts)])

    stem = tmp_path / "vt_series"
    stem.with_suffix(".DSC").write_text(
        f"BSEQ\tBIG\nIRFMT\tD\nIKKF\tREAL\nXPTS\t{xpts}\nYPTS\t{ypts}\n"
        f"XMIN\t{b_gauss[0]}\nXWID\t{b_gauss[-1] - b_gauss[0]}\nXUNI\t'G'\nYUNI\t'K'\n"
        "MWFQ\t9.420000e+09\n",
        encoding="utf-8",
    )
    stem.with_suffix(".DTA").write_bytes(np.asarray(data_2d, dtype=">f8").tobytes())
    stem.with_suffix(".YGF").write_bytes(temps.tobytes())

    sig2d = load_bruker_bes3t(stem.with_suffix(".DTA"))
    assert sig2d.shape == (3, 120)
    np.testing.assert_allclose(sig2d.axes[0].values, [80.0, 140.0, 200.0])
    np.testing.assert_allclose(sig2d.axes[1].values, b_gauss / 10.0)

    # ASCII + g-factor recovery test
    nu_hz = 9.852e9
    b_mt = b_gauss / 10.0
    g_vals = (PLANCK_H * nu_hz) / (BOHR_MAGNETON * (b_mt * 1e-3))
    asc_file = tmp_path / "spec_ascii.txt"
    gf_file = tmp_path / "spec_gfactor.txt"
    asc_lines = ["# Index  Field [G]  Intensity"] + [
        f"{i + 1}  {b_gauss[i]:.4f}  {data_2d[0, i]:.6f}" for i in range(xpts)
    ]
    gf_lines = ["# Index  g-factor  Intensity"] + [
        f"{i + 1}  {g_vals[i]:.6f}  {data_2d[0, i]:.6f}" for i in range(xpts)
    ]
    asc_file.write_text("\n".join(asc_lines) + "\n", encoding="utf-8")
    gf_file.write_text("\n".join(gf_lines) + "\n", encoding="utf-8")

    assert sniff_kind(asc_file) is not None
    sig_asc = load_epr_ascii(asc_file, gfactor_path=gf_file)
    assert sig_asc.metadata["mw_freq_ghz"] == pytest.approx(9.852, rel=1e-4)


def test_epr_prep_double_integral_and_recipe_replay(tmp_path: Path) -> None:
    b_gauss = np.linspace(2000.0, 4500.0, 1000)
    b_mt = b_gauss / 10.0
    sig_w = 10.0
    # Unit-area Gaussian derivative: integral of absorption = 1.0, scaled by 3.5x + linear drift
    unit_deriv = (
        -((b_mt - 320.0) / (math.sqrt(2.0 * math.pi) * (sig_w ** 3)))
        * np.exp(-0.5 * ((b_mt - 320.0) / sig_w) ** 2)
    )
    y1 = 2.0 * unit_deriv + (0.05 + 1e-4 * b_mt)
    y2 = 6.0 * unit_deriv + (-0.02 + 2e-4 * b_mt)

    dta1, _ = _write_synthetic_bes3t(tmp_path / "s1", b_gauss, y1)
    dta2, _ = _write_synthetic_bes3t(tmp_path / "s2", b_gauss, y2)
    s1 = load_bruker_bes3t(dta1)
    s2 = load_bruker_bes3t(dta2)

    di_recipe = Recipe(steps=(RecipeStep("epr_double_integral", {"end_points": 60}),))
    abs1 = di_recipe.run(s1)
    abs2 = di_recipe.run(s2)
    ratio = abs2.metadata["double_integral"] / abs1.metadata["double_integral"]
    assert ratio == pytest.approx(3.0, rel=0.02)

    prep_recipe = Recipe(
        steps=(
            RecipeStep(
                "epr_prep",
                {
                    "window_mt": [250.0, 390.0],
                    "baseline_regions_mt": [[200.0, 240.0], [400.0, 448.0]],
                    "baseline_order": 1,
                    "field_offset_mt": 0.5,
                    "normalize": True,
                },
            ),
            RecipeStep("epr_field_to_g", {}),
        )
    )
    out = prep_recipe.run(s1)
    replayed = Recipe.from_dict(json.loads(json.dumps(Recipe.from_history(out).to_dict()))).run(s1)
    np.testing.assert_allclose(out.data, replayed.data)
    assert out.axes[0].name == "g_factor"
    assert out.axes[0].reversed is True
    assert np.max(np.abs(out.data)) == pytest.approx(1.0)


def test_cu_powder_simulation_and_multispecies_nnls_fit() -> None:
    b_mt = np.linspace(240.0, 390.0, 500)
    mw_ghz = 9.425

    sp1 = EprSpecies.axial(
        g_perp=2.068,
        g_par=2.350,
        a_perp_mhz=42.0,
        a_par_mhz=460.0,
        nucs="Cu",
        lw_mt=(2.8, 0.5),
        g_strain_par=0.02,
        a_strain_par_mhz=30.0,
        label="site_1",
    )
    sp2 = EprSpecies.axial(
        g_perp=2.075,
        g_par=2.295,
        a_perp_mhz=50.0,
        a_par_mhz=520.0,
        nucs="Cu",
        lw_mt=(2.5, 0.5),
        g_strain_par=0.02,
        a_strain_par_mhz=30.0,
        label="site_2",
    )
    sp3_unused = EprSpecies(g=(2.13, 2.13, 2.13), lw_mt=(25.0, 0.0), label="broad")

    basis1 = simulate_cw_powder(sp1, b_mt, mw_ghz, n_orientations=250)
    basis2 = simulate_cw_powder(sp2, b_mt, mw_ghz, n_orientations=250)
    basis3 = simulate_cw_powder(sp3_unused, b_mt, mw_ghz, n_orientations=100)

    # Synthetic mixture: 65% site_1 + 35% site_2 + 0% broad + linear drift
    y_synth = 4.0 * (0.65 * basis1 + 0.35 * basis2) + 0.01 - 2e-4 * (b_mt - 315.0)
    fit = fit_species_fractions(
        b_mt, y_synth, [basis1, basis2, basis3], noise_sigma=1e-3
    )

    assert fit.spin_fractions[0] == pytest.approx(0.65, abs=0.01)
    assert fit.spin_fractions[1] == pytest.approx(0.35, abs=0.01)
    assert fit.spin_fractions[2] == pytest.approx(0.0, abs=0.01)
    assert fit.rmsd < 1e-6

    a_par_1e4, g_over_a = peisach_blumberg_ratio(2.350, 460.0)
    assert 150.0 < a_par_1e4 < 160.0
    assert 145.0 < g_over_a < 160.0
