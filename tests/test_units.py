"""Unit conversions — checked against values a diffractionist can verify by hand."""

from __future__ import annotations

import math

import pytest

from xbench_core import units
from xbench_core.errors import UnitError


class TestEnergyWavelength:
    def test_cu_ka1_round_trip(self):
        # Cu Kα1 = 1.5406 Å ≈ 8047.8 eV
        energy = units.energy_from_wavelength(1.5406)
        assert energy == pytest.approx(8047.8, abs=1.0)
        assert units.wavelength_from_energy(energy) == pytest.approx(1.5406, abs=1e-6)

    def test_high_energy_synchrotron(self):
        # 100 keV total-scattering beam → ~0.124 Å
        assert units.wavelength_from_energy(100_000) == pytest.approx(0.12398, abs=1e-5)

    @pytest.mark.parametrize("bad", [0, -1])
    def test_rejects_non_positive(self, bad):
        with pytest.raises(UnitError):
            units.wavelength_from_energy(bad)
        with pytest.raises(UnitError):
            units.energy_from_wavelength(bad)


class TestBragg:
    def test_q_at_90_degrees(self):
        # 2θ = 90°, λ = 1 Å → Q = 4π sin(45°) = 2π√2
        assert units.q_from_two_theta(90.0, 1.0) == pytest.approx(2 * math.pi * math.sqrt(2))

    def test_d_and_q_are_consistent(self):
        two_theta, lam = 32.5, 0.5
        d = units.d_from_two_theta(two_theta, lam)
        q = units.q_from_two_theta(two_theta, lam)
        assert units.q_from_d(d) == pytest.approx(q)
        assert units.d_from_q(q) == pytest.approx(d)

    def test_two_theta_round_trip(self):
        for two_theta in (1.5, 10.0, 45.0, 120.0):
            q = units.q_from_two_theta(two_theta, 0.4)
            assert units.two_theta_from_q(q, 0.4) == pytest.approx(two_theta)
            d = units.d_from_two_theta(two_theta, 0.4)
            assert units.two_theta_from_d(d, 0.4) == pytest.approx(two_theta)

    def test_q_beyond_ewald_sphere_is_an_error(self):
        # λ = 1.54 Å can never reach Q = 10 Å⁻¹.
        with pytest.raises(UnitError, match="unreachable"):
            units.two_theta_from_q(10.0, 1.5406)

    def test_d_below_half_wavelength_is_an_error(self):
        with pytest.raises(UnitError, match="unobservable"):
            units.two_theta_from_d(0.5, 1.5406)

    def test_missing_wavelength_is_an_error_not_a_default(self):
        with pytest.raises(UnitError, match="wavelength"):
            units.q_from_two_theta(30.0, 0.0)


class TestExafsK:
    def test_k_at_known_offset(self):
        # 100 eV above the edge → k = sqrt(0.2624683 * 100) ≈ 5.123 Å⁻¹
        assert units.k_from_energy(9100.0, 9000.0) == pytest.approx(5.1232, abs=1e-3)

    def test_round_trip(self):
        e0 = 8979.0  # Cu K edge
        for k in (2.0, 5.0, 12.0):
            energy = units.energy_from_k(k, e0)
            assert units.k_from_energy(energy, e0) == pytest.approx(k)

    def test_below_edge_raises_rather_than_returning_nan(self):
        with pytest.raises(UnitError, match="below"):
            units.k_from_energy(8900.0, 8979.0)


class TestPdfResolution:
    def test_resolution_limit(self):
        # Qmax = 20 Å⁻¹ → 2π/20 ≈ 0.314 Å
        assert units.pdf_real_space_resolution(20.0) == pytest.approx(0.15708, abs=1e-5)
        assert units.pdf_termination_ripple_period(20.0) == pytest.approx(0.31416, abs=1e-5)

    def test_lower_qmax_gives_coarser_resolution(self):
        assert units.pdf_real_space_resolution(15.0) > units.pdf_real_space_resolution(30.0)

    def test_rejects_non_positive(self):
        with pytest.raises(UnitError):
            units.pdf_real_space_resolution(0.0)
