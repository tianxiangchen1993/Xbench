"""Unit conversions, in one place, with the wavelength always explicit.

Every conversion between 2θ, d and Q needs λ.  Scattering it across three
codebases is how "which wavelength was that pattern collected at?" becomes
unanswerable six months later, so all of it lives here and every function
that needs λ demands it as an argument.

Conventions
-----------
* 2θ in degrees, d in Å, Q in Å⁻¹, λ in Å, E in eV, k in Å⁻¹.
* Q = 4π sin(θ) / λ   (θ = half of 2θ)
* d = λ / (2 sin θ)   (Bragg)
* Q = 2π / d
* k = sqrt(2 mₑ (E − E₀)) / ħ, evaluated with the Demeter constant.
"""

from __future__ import annotations

import math

from .errors import UnitError

__all__ = [
    "HC_EV_ANGSTROM",
    "EXAFS_K_CONSTANT",
    "wavelength_from_energy",
    "energy_from_wavelength",
    "q_from_two_theta",
    "two_theta_from_q",
    "d_from_two_theta",
    "two_theta_from_d",
    "q_from_d",
    "d_from_q",
    "k_from_energy",
    "energy_from_k",
    "pdf_real_space_resolution",
    "pdf_termination_ripple_period",
    "AXIS_LABELS",
    "register_axis",
]

#: hc in eV·Å (CODATA-consistent value used by Demeter and most beamline code).
HC_EV_ANGSTROM = 12398.419843320026

#: k [Å⁻¹] = sqrt(EXAFS_K_CONSTANT · (E − E₀)[eV]).  Demeter's value.
EXAFS_K_CONSTANT = 0.2624682917


def wavelength_from_energy(energy_ev: float) -> float:
    """λ [Å] from photon energy [eV]."""
    if energy_ev <= 0:
        raise UnitError(f"photon energy must be positive, got {energy_ev} eV")
    return HC_EV_ANGSTROM / energy_ev


def energy_from_wavelength(wavelength_a: float) -> float:
    """Photon energy [eV] from λ [Å]."""
    if wavelength_a <= 0:
        raise UnitError(f"wavelength must be positive, got {wavelength_a} Å")
    return HC_EV_ANGSTROM / wavelength_a


def _check_wavelength(wavelength_a: float) -> None:
    if wavelength_a is None or wavelength_a <= 0:
        raise UnitError(
            "a positive wavelength (Å) is required for this conversion; "
            "record it on the Measurement (probe) before converting"
        )


def q_from_two_theta(two_theta_deg: float, wavelength_a: float) -> float:
    """Q [Å⁻¹] from 2θ [deg]."""
    _check_wavelength(wavelength_a)
    theta = math.radians(two_theta_deg) / 2.0
    return 4.0 * math.pi * math.sin(theta) / wavelength_a


def two_theta_from_q(q_inv_a: float, wavelength_a: float) -> float:
    """2θ [deg] from Q [Å⁻¹].

    Raises when the reflection is outside the Ewald sphere for this λ.
    """
    _check_wavelength(wavelength_a)
    sin_theta = q_inv_a * wavelength_a / (4.0 * math.pi)
    if not -1.0 <= sin_theta <= 1.0:
        raise UnitError(
            f"Q = {q_inv_a} Å⁻¹ is unreachable at λ = {wavelength_a} Å "
            f"(sin θ would be {sin_theta:.4f}); "
            f"Q_max for this wavelength is {4 * math.pi / wavelength_a:.4f} Å⁻¹"
        )
    return math.degrees(2.0 * math.asin(sin_theta))


def d_from_two_theta(two_theta_deg: float, wavelength_a: float) -> float:
    """d-spacing [Å] from 2θ [deg] (Bragg)."""
    _check_wavelength(wavelength_a)
    theta = math.radians(two_theta_deg) / 2.0
    sin_theta = math.sin(theta)
    if sin_theta <= 0:
        raise UnitError(f"2θ = {two_theta_deg}° has no finite d-spacing")
    return wavelength_a / (2.0 * sin_theta)


def two_theta_from_d(d_a: float, wavelength_a: float) -> float:
    """2θ [deg] from d-spacing [Å]."""
    _check_wavelength(wavelength_a)
    if d_a <= 0:
        raise UnitError(f"d-spacing must be positive, got {d_a} Å")
    sin_theta = wavelength_a / (2.0 * d_a)
    if sin_theta > 1.0:
        raise UnitError(
            f"d = {d_a} Å is unobservable at λ = {wavelength_a} Å "
            f"(d must exceed λ/2 = {wavelength_a / 2:.4f} Å)"
        )
    return math.degrees(2.0 * math.asin(sin_theta))


def q_from_d(d_a: float) -> float:
    """Q [Å⁻¹] from d-spacing [Å].  Wavelength-independent."""
    if d_a <= 0:
        raise UnitError(f"d-spacing must be positive, got {d_a} Å")
    return 2.0 * math.pi / d_a


def d_from_q(q_inv_a: float) -> float:
    """d-spacing [Å] from Q [Å⁻¹].  Wavelength-independent."""
    if q_inv_a <= 0:
        raise UnitError(f"Q must be positive, got {q_inv_a} Å⁻¹")
    return 2.0 * math.pi / q_inv_a


def k_from_energy(energy_ev: float, e0_ev: float) -> float:
    """Photoelectron wavenumber k [Å⁻¹] from E and the edge energy E₀ [eV].

    Below the edge k is imaginary; this raises rather than returning nan so a
    bad E₀ surfaces immediately instead of silently emptying a plot.
    """
    delta = energy_ev - e0_ev
    if delta < 0:
        raise UnitError(
            f"E = {energy_ev} eV is below E₀ = {e0_ev} eV; k is undefined there"
        )
    return math.sqrt(EXAFS_K_CONSTANT * delta)


def energy_from_k(k_inv_a: float, e0_ev: float) -> float:
    """Photon energy [eV] from k [Å⁻¹] and E₀ [eV]."""
    if k_inv_a < 0:
        raise UnitError(f"k must be non-negative, got {k_inv_a} Å⁻¹")
    return e0_ev + k_inv_a**2 / EXAFS_K_CONSTANT


def pdf_real_space_resolution(qmax_inv_a: float) -> float:
    """Real-space resolution Δr = π/Q_max [Å] of a PDF truncated at Q_max.

    Two different lengths get called "the Q_max limit", they differ by a factor
    of two, and this module used to conflate them under one name that returned
    the other one.  Both are given here, named for what they are:

    * **Δr = π/Q_max** — the width of the narrowest feature a truncated Fourier
      transform can resolve (Egami & Billinge, *Underneath the Bragg Peaks*).
      Two correlations closer together than this cannot be separated, whatever
      the peak-fitting says.  This is the one to draw on a G(r).
    * **2π/Q_max** — see :func:`pdf_termination_ripple_period`, the *period* of
      the ripple truncation leaves behind, which is a statement about the
      spacing of the artefacts rather than about resolving power.

    At the group's usual Q_max = 20 Å⁻¹ these are 0.157 Å and 0.314 Å.
    """
    if qmax_inv_a <= 0:
        raise UnitError(f"Q_max must be positive, got {qmax_inv_a} Å⁻¹")
    return math.pi / qmax_inv_a


def pdf_termination_ripple_period(qmax_inv_a: float) -> float:
    """Period 2π/Q_max [Å] of the termination ripple left by truncation.

    Oscillations at this spacing — most visible below the shortest real bond —
    are an artefact of cutting the integral off at Q_max, not structure.  See
    :func:`pdf_real_space_resolution` for why the two are kept apart.
    """
    if qmax_inv_a <= 0:
        raise UnitError(f"Q_max must be positive, got {qmax_inv_a} Å⁻¹")
    return 2.0 * math.pi / qmax_inv_a


#: Canonical axis labels.  One source of truth for matplotlib and Origin alike.
AXIS_LABELS: dict[str, tuple[str, str]] = {
    "two_theta": ("2θ", "°"),
    "d": ("d", "Å"),
    "q": ("Q", "Å⁻¹"),
    "energy": ("E", "eV"),
    "k": ("k", "Å⁻¹"),
    "r": ("r", "Å"),
    "wavelength": ("λ", "Å"),
}


def register_axis(key: str, symbol: str, unit: str) -> None:
    """Add an x axis a plugin's kinds can use, e.g. ``("wavelength_nm", "λ", "nm")``.

    Re-registering the same label is harmless; redefining an existing key is
    refused, because every kind already using it would change its axis title.
    """
    existing = AXIS_LABELS.get(key)
    if existing is not None and existing != (symbol, unit):
        raise UnitError(f"axis {key!r} is already defined as {existing}")
    AXIS_LABELS[key] = (symbol, unit)
