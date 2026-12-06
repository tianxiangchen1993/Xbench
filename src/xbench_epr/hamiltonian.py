"""Pure-NumPy rigid-limit S=1/2 cw-EPR powder simulator and multi-species fraction fitter."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .plugin import BOHR_MAGNETON, PLANCK_H

# MHz -> cm^-1 conversion (1 / (c in cm/s * 1e-6))
MHZ_TO_INV_CM = 1.0 / 29979.2458

# Natural copper isotope abundances & nuclear g-ratio (65Cu / 63Cu), I = 3/2
_CU_ISOTOPES: tuple[tuple[float, float], ...] = (
    (0.6917, 1.0000),  # 63Cu (reference A tensor)
    (0.3083, 1.0712),  # 65Cu
)


@dataclass(frozen=True, slots=True)
class EprSpecies:
    """Rigid-limit S=1/2 paramagnetic site (isotropic, axial, or rhombic g/A tensors)."""

    g: tuple[float, float, float]
    a_mhz: tuple[float, float, float] = (0.0, 0.0, 0.0)
    nucs: str = ""  # "Cu" (natural 63Cu/65Cu, I=3/2), "63Cu", "N" (I=1), "H" (I=1/2), or ""
    lw_mt: tuple[float, float] = (2.0, 0.0)  # (Gaussian_FWHM_mT, Lorentzian_FWHM_mT)
    g_strain: tuple[float, float, float] = (0.0, 0.0, 0.0)  # FWHM in g units
    a_strain_mhz: tuple[float, float, float] = (0.0, 0.0, 0.0)  # FWHM in MHz
    label: str = ""

    @classmethod
    def axial(
        cls,
        *,
        g_perp: float,
        g_par: float,
        a_perp_mhz: float = 0.0,
        a_par_mhz: float = 0.0,
        nucs: str = "Cu",
        lw_mt: tuple[float, float] = (2.5, 0.0),
        g_strain_perp: float = 0.0,
        g_strain_par: float = 0.0,
        a_strain_perp_mhz: float = 0.0,
        a_strain_par_mhz: float = 0.0,
        label: str = "",
    ) -> EprSpecies:
        return cls(
            g=(g_perp, g_perp, g_par),
            a_mhz=(a_perp_mhz, a_perp_mhz, a_par_mhz),
            nucs=nucs,
            lw_mt=lw_mt,
            g_strain=(g_strain_perp, g_strain_perp, g_strain_par),
            a_strain_mhz=(a_strain_perp_mhz, a_strain_perp_mhz, a_strain_par_mhz),
            label=label,
        )


@dataclass(frozen=True, slots=True)
class EprFitResult:
    """Result of non-negative multi-species linear + baseline decomposition."""

    y_fit: np.ndarray
    residual: np.ndarray
    components: np.ndarray  # shape (n_species, n_points), scaled by fitted spin weights
    spin_fractions: tuple[float, ...]
    total_amplitude: float
    baseline_offset: float
    baseline_slope: float
    rmsd: float
    reduced_chi2: float | None
    bic: float


def peisach_blumberg_ratio(g_par: float, a_par_mhz: float) -> tuple[float, float]:
    """Return `(A_par_in_1e4_inv_cm, g_par_over_A_par_cm)` for Cu(II) coordination analysis."""
    if a_par_mhz <= 0.0:
        raise ValueError("a_par_mhz must be positive for Peisach-Blumberg ratio")
    a_inv_cm = a_par_mhz * MHZ_TO_INV_CM
    return a_inv_cm * 1e4, g_par / a_inv_cm


def _fibonacci_hemisphere(n_orientations: int) -> np.ndarray:
    """Deterministic uniform unit vectors `(n, 3)` on upper hemisphere `z >= 0`."""
    idx = np.arange(n_orientations, dtype=float)
    cos_theta = (idx + 0.5) / float(n_orientations)
    sin_theta = np.sqrt(np.maximum(0.0, 1.0 - cos_theta * cos_theta))
    golden_angle = math.pi * (3.0 - math.sqrt(5.0))
    phi = golden_angle * idx
    return np.column_stack([sin_theta * np.cos(phi), sin_theta * np.sin(phi), cos_theta])


def _nuclear_manifold(nucs: str) -> tuple[float, tuple[tuple[float, float], ...]]:
    key = nucs.strip()
    if not key:
        return 0.0, ((1.0, 1.0),)
    if key == "Cu":
        return 1.5, _CU_ISOTOPES
    if key == "63Cu":
        return 1.5, ((1.0, 1.0),)
    if key == "65Cu":
        return 1.5, ((1.0, 1.0712),)
    if key in ("14N", "N"):
        return 1.0, ((1.0, 1.0),)
    if key in ("1H", "H", "19F", "31P"):
        return 0.5, ((1.0, 1.0),)
    if key in ("55Mn", "Mn", "51V"):
        return 2.5 if "Mn" in key else 3.5, ((1.0, 1.0),)
    raise ValueError(f"unsupported nucleus {nucs!r}")


def simulate_cw_powder(
    species: EprSpecies,
    b_mt: np.ndarray,
    mw_freq_ghz: float,
    *,
    n_orientations: int = 400,
) -> np.ndarray:
    """Simulate per-spin normalized rigid-limit cw-EPR first-derivative powder spectrum.

    Uses 2nd-order hyperfine perturbation on a Fibonacci hemisphere grid with
    correlated `(g, A)` strain and pseudo-Voigt (Gaussian + Lorentzian) derivative
    lineshapes. Absorption double integral is normalized to unity per spin so
    linear component weights correspond directly to spin fractions.
    """
    if mw_freq_ghz <= 0.0:
        raise ValueError("mw_freq_ghz must be positive")
    b = np.asarray(b_mt, dtype=float)
    if b.ndim != 1 or b.size < 4:
        raise ValueError("b_mt must be a 1-D field array with >= 4 points")

    u = _fibonacci_hemisphere(max(32, int(n_orientations)))  # (M, 3)
    u2 = u * u
    g_vec = np.asarray(species.g, dtype=float)
    g_eff = np.sqrt(u2 @ (g_vec * g_vec))  # (M,)

    # Transition probability factor for B1 perpendicular to B0 (~ g_perp^2 average)
    g2_mean = float(np.mean(g_vec * g_vec))
    trans_weight = 0.5 * (g2_mean + (u2 @ (g_vec ** 4)) / np.maximum(g_eff * g_eff, 1e-12))

    # Resonant center field without hyperfine (in mT)
    b0_mt = (PLANCK_H * (mw_freq_ghz * 1e9)) / (BOHR_MAGNETON * g_eff) * 1e3  # (M,)

    spin_i, isotopes = _nuclear_manifold(species.nucs)
    m_states = (
        np.arange(-spin_i, spin_i + 1.0, 1.0) if spin_i > 0.0 else np.array([0.0])
    )
    n_m = float(m_states.size)

    a_base_mhz = np.asarray(species.a_mhz, dtype=float)
    # Convert MHz hyperfine tensor into effective field splitting at g_eff:
    # A_mT = (h * A_Hz) / (g_eff * mu_B) * 1e3
    mhz_to_mt_at_geff = (PLANCK_H * 1e6 * 1e3) / (BOHR_MAGNETON * g_eff)  # (M,)

    gs_vec = np.asarray(species.g_strain, dtype=float)
    as_vec = np.asarray(species.a_strain_mhz, dtype=float)
    # Effective g-strain FWHM along orientation u
    dg_fwhm = np.sqrt(u2 @ ((g_vec * gs_vec) ** 2)) / np.maximum(g_eff, 1e-12)
    da_fwhm_mhz = np.sqrt(u2 @ (as_vec ** 2))

    lw_g_base, lw_l_base = float(species.lw_mt[0]), float(species.lw_mt[1])
    total_deriv = np.zeros_like(b, dtype=float)

    for abundance, iso_ratio in isotopes:
        a_mhz = a_base_mhz * iso_ratio
        if spin_i > 0.0 and np.any(a_mhz != 0.0):
            ga_u = u * (g_vec * a_mhz)  # (M, 3)
            k_mhz = np.sqrt(np.sum(ga_u * ga_u, axis=1)) / np.maximum(g_eff, 1e-12)
            a_mt = k_mhz * mhz_to_mt_at_geff
            # Isotropic 2nd-order hyperfine shift approximation
            a_perp2_mt2 = (np.mean(a_mhz[:2]) * mhz_to_mt_at_geff) ** 2
        else:
            a_mt = np.zeros_like(b0_mt)
            a_perp2_mt2 = np.zeros_like(b0_mt)

        da_fwhm_mt = (da_fwhm_mhz * iso_ratio) * mhz_to_mt_at_geff
        db_gstrain_fwhm = (dg_fwhm / np.maximum(g_eff, 1e-12)) * b0_mt

        for m_i in m_states:
            b_res = (
                b0_mt
                - m_i * a_mt
                - (a_perp2_mt2 / np.maximum(2.0 * b0_mt, 1.0))
                * (spin_i * (spin_i + 1.0) - m_i * m_i)
            )
            # Correlated g- and A-strain FWHM: (db_g - m_I * da)^2 + lw_G^2
            strain_fwhm = db_gstrain_fwhm - m_i * da_fwhm_mt
            fwhm_g = np.sqrt(lw_g_base * lw_g_base + strain_fwhm * strain_fwhm)  # (M,)

            # Vectorized evaluation over (M, N_field)
            diff = b[None, :] - b_res[:, None]  # (M, N)
            w_orient = (abundance / (float(u.shape[0]) * n_m)) * trans_weight[:, None]

            if np.any(fwhm_g > 1e-6) and lw_l_base <= 1e-6:
                sig = np.maximum(fwhm_g, 1e-4)[:, None] / math.sqrt(8.0 * math.log(2.0))
                # First derivative of normalized unit-area Gaussian:
                # dG/dB = -(B - B0) / (sqrt(2*pi) * sig^3) * exp(-(B - B0)^2 / (2*sig^2))
                deriv = (
                    -(diff / (math.sqrt(2.0 * math.pi) * (sig ** 3)))
                    * np.exp(-0.5 * (diff / sig) ** 2)
                )
            elif lw_l_base > 1e-6 and np.all(fwhm_g <= 1e-6):
                gamma = max(lw_l_base, 1e-4) * 0.5
                # First derivative of unit-area Lorentzian:
                # dL/dB = -(2 * gamma / pi) * diff / (diff^2 + gamma^2)^2
                deriv = -(2.0 * gamma / math.pi) * diff / ((diff * diff + gamma * gamma) ** 2)
            else:
                # Thompson-Cox-Hastings pseudo-Voigt first derivative
                fg = np.maximum(fwhm_g, 1e-5)[:, None]
                fl = max(lw_l_base, 1e-5)
                f5 = (
                    fg ** 5
                    + 2.69269 * (fg ** 4) * fl
                    + 2.42843 * (fg ** 3) * (fl ** 2)
                    + 4.47163 * (fg ** 2) * (fl ** 3)
                    + 0.07842 * fg * (fl ** 4)
                    + fl ** 5
                )
                f_tot = f5 ** 0.2
                eta = np.clip(
                    1.36603 * (fl / f_tot)
                    - 0.47719 * ((fl / f_tot) ** 2)
                    + 0.11116 * ((fl / f_tot) ** 3),
                    0.0,
                    1.0,
                )
                sig = f_tot / math.sqrt(8.0 * math.log(2.0))
                gamma = f_tot * 0.5
                dg = -(diff / (math.sqrt(2.0 * math.pi) * (sig ** 3))) * np.exp(
                    -0.5 * (diff / sig) ** 2
                )
                dl = -(2.0 * gamma / math.pi) * diff / ((diff * diff + gamma * gamma) ** 2)
                deriv = (1.0 - eta) * dg + eta * dl

            total_deriv += np.sum(w_orient * deriv, axis=0)

    # Normalize per-spin double integral to 1.0 on sufficient grids
    dx = np.diff(b)
    abs_curve = np.zeros_like(total_deriv)
    abs_curve[1:] = np.cumsum(0.5 * (total_deriv[:-1] + total_deriv[1:]) * dx)
    trapz_fn = getattr(np, "trapezoid", None) or np.trapz
    di = float(trapz_fn(abs_curve, b))
    if di > 1e-9:
        total_deriv = total_deriv / di
    return total_deriv


def _nnls_active_set(design: np.ndarray, target: np.ndarray, n_nonneg: int) -> np.ndarray:
    """Solve `min ||design @ w - target||_2` with `w[:n_nonneg] >= 0` (exact for K <= 8)."""
    k_total = design.shape[1]
    best_w: np.ndarray | None = None
    best_rss = math.inf

    # Enumerate active sets on the small species subspace (typically 1–5 species)
    for mask_bits in range(1 << n_nonneg):
        free_species = [j for j in range(n_nonneg) if not (mask_bits & (1 << j))]
        active_cols = free_species + list(range(n_nonneg, k_total))
        if not active_cols:
            w_cand = np.zeros(k_total, dtype=float)
        else:
            sub_w, *_ = np.linalg.lstsq(design[:, active_cols], target, rcond=None)
            if any(sub_w[idx] < -1e-12 for idx in range(len(free_species))):
                continue
            w_cand = np.zeros(k_total, dtype=float)
            for idx_col, col in enumerate(active_cols):
                w_cand[col] = max(0.0, float(sub_w[idx_col])) if col < n_nonneg else float(sub_w[idx_col])
        rss = float(np.sum((target - design @ w_cand) ** 2))
        if rss < best_rss:
            best_rss = rss
            best_w = w_cand

    assert best_w is not None
    return best_w


def fit_species_fractions(
    b_mt: np.ndarray,
    y_exp: np.ndarray,
    basis_spectra: Sequence[np.ndarray],
    *,
    noise_sigma: float | None = None,
    include_linear_baseline: bool = True,
    n_nonlinear_params: int = 0,
) -> EprFitResult:
    """Fit non-negative per-spin species weights + linear baseline (as in `fit_controls_3species.m`)."""
    b = np.asarray(b_mt, dtype=float)
    y = np.asarray(y_exp, dtype=float)
    if b.shape != y.shape or b.ndim != 1:
        raise ValueError("b_mt and y_exp must be 1-D arrays of identical length")
    if not basis_spectra or len(basis_spectra) > 10:
        raise ValueError("basis_spectra must contain between 1 and 10 basis spectra")

    sp_cols = [np.asarray(sp, dtype=float) for sp in basis_spectra]
    for sp in sp_cols:
        if sp.shape != y.shape:
            raise ValueError(f"basis spectrum shape {sp.shape} != y_exp shape {y.shape}")

    n_sp = len(sp_cols)
    span = float(b[-1] - b[0]) if b[-1] != b[0] else 1.0
    t_norm = (b - float(np.mean(b))) / span

    if include_linear_baseline:
        design = np.column_stack([*sp_cols, np.ones_like(b), t_norm])
    else:
        design = np.column_stack(sp_cols)

    weights = _nnls_active_set(design, y, n_nonneg=n_sp)
    sp_weights = weights[:n_sp]
    tot_amp = float(np.sum(sp_weights))
    if tot_amp > 0.0:
        fractions = tuple(float(w / tot_amp) for w in sp_weights)
    else:
        fractions = tuple(0.0 for _ in sp_weights)

    bl_offset = float(weights[n_sp]) if include_linear_baseline else 0.0
    bl_slope = float(weights[n_sp + 1]) if include_linear_baseline else 0.0

    y_fit = design @ weights
    res = y - y_fit
    rss = float(np.sum(res * res))
    n_pts = int(y.size)
    rmsd = math.sqrt(rss / float(n_pts))

    p_total = int(design.shape[1]) + int(n_nonlinear_params)
    dof = max(1, n_pts - p_total)
    red_chi2 = (
        float(np.sum((res / float(noise_sigma)) ** 2) / float(dof))
        if (noise_sigma is not None and noise_sigma > 0.0)
        else None
    )
    bic = float(n_pts * math.log(max(rss / float(n_pts), 1e-30)) + p_total * math.log(n_pts))
    comps = np.vstack([sp_weights[i] * sp_cols[i] for i in range(n_sp)])

    return EprFitResult(
        y_fit=y_fit,
        residual=res,
        components=comps,
        spin_fractions=fractions,
        total_amplitude=tot_amp,
        baseline_offset=bl_offset,
        baseline_slope=bl_slope,
        rmsd=rmsd,
        reduced_chi2=red_chi2,
        bic=bic,
    )
