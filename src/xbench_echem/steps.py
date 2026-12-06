"""Replayable electrochemistry Signal processing steps (RHE shift, iR drop, area norm)."""

from __future__ import annotations

import math

import numpy as np

from xbench_core.recipes import register_step
from xbench_core.signals import Axis, Signal

# R * ln(10) / F in V / K (CODATA 2018 exact constants)
_NERNST_LN10_R_OVER_F = 8.31446261815324 * math.log(10.0) / 96485.33212


def _replace_axis(signal: Signal, index: int, new_axis: Axis) -> tuple[Axis, ...]:
    axes = list(signal.axes)
    axes[index] = new_axis
    return tuple(axes)


def _reject_bool(**kwargs: object) -> None:
    for name, val in kwargs.items():
        if isinstance(val, bool):
            raise ValueError(f"{name} must be a real number, not bool")


@register_step(
    "echem_to_rhe",
    description="Shift potential axis to Reversible Hydrogen Electrode (RHE) scale.",
)
def echem_to_rhe(
    signal: Signal,
    e_ref_v: float,
    ph: float,
    temperature_k: float = 298.15,
    reference_name: str = "ref",
    axis: str | int = "potential",
) -> tuple[Signal, list[str]]:
    """Apply E_RHE = E_meas + E_ref + (R T ln(10) / F) * pH along potential axis."""
    _reject_bool(e_ref_v=e_ref_v, ph=ph, temperature_k=temperature_k)
    if not (math.isfinite(e_ref_v) and math.isfinite(ph) and math.isfinite(temperature_k)):
        raise ValueError("e_ref_v, ph, and temperature_k must be finite numbers")
    if not (0.0 <= ph <= 16.0):
        raise ValueError(f"ph must lie in [0, 16], got {ph}")
    if temperature_k <= 0.0:
        raise ValueError(f"temperature_k must be positive, got {temperature_k}")

    idx = signal.axis_index(axis)
    old_ax = signal.axes[idx]
    shift = float(e_ref_v) + _NERNST_LN10_R_OVER_F * float(temperature_k) * float(ph)
    new_ax = Axis(old_ax.name, old_ax.values + shift, "V vs. RHE", old_ax.reversed)
    meta = dict(signal.metadata)
    meta.update(
        potential_scale="RHE",
        reference_electrode=reference_name,
        e_ref_v=float(e_ref_v),
        ph=float(ph),
        temperature_k=float(temperature_k),
        rhe_shift_v=shift,
    )
    note = (
        f"shifted potential by {shift:+.4f} V to RHE "
        f"(E_ref={e_ref_v:+.4f} V vs {reference_name}, pH={ph:g}, T={temperature_k:g} K)"
    )
    return signal.evolve(axes=_replace_axis(signal, idx, new_ax), metadata=meta), [note]


@register_step(
    "echem_ir_compensate",
    description="Apply explicit ohmic iR drop compensation E_corr = E - I * R_u * fraction.",
)
def echem_ir_compensate(
    signal: Signal,
    r_u_ohm: float,
    fraction: float = 0.85,
    current_in_ma: bool = False,
    axis: str | int = "potential",
) -> tuple[Signal, list[str]]:
    """Compensate uncompensated solution resistance on a 1-D voltammetry curve."""
    _reject_bool(r_u_ohm=r_u_ohm, fraction=fraction)
    if signal.ndim != 1:
        raise ValueError("echem_ir_compensate requires a 1-D (potential, current) Signal")
    if not (math.isfinite(r_u_ohm) and r_u_ohm >= 0.0):
        raise ValueError(f"r_u_ohm must be finite and >= 0, got {r_u_ohm}")
    if not (math.isfinite(fraction) and 0.0 <= fraction <= 1.0):
        raise ValueError(f"fraction must lie in [0, 1], got {fraction}")

    idx = signal.axis_index(axis)
    old_ax = signal.axes[idx]
    current_a = signal.data * (1e-3 if current_in_ma else 1.0)
    if not np.isfinite(current_a).all():
        raise ValueError("echem_ir_compensate requires finite current values")

    e_corr = old_ax.values - current_a * (float(r_u_ohm) * float(fraction))
    new_ax = Axis(old_ax.name, e_corr, old_ax.unit, old_ax.reversed)
    meta = dict(signal.metadata)
    meta.update(
        ir_compensated=True,
        r_u_ohm=float(r_u_ohm),
        ir_fraction=float(fraction),
    )
    note = f"applied {fraction * 100.0:.1f}% iR compensation with R_u = {r_u_ohm:g} ohm"
    return signal.evolve(axes=_replace_axis(signal, idx, new_ax), metadata=meta), [note]


@register_step(
    "echem_current_density",
    description="Normalize current by electrode area (geometric or ECSA) into j.",
)
def echem_current_density(
    signal: Signal,
    area_cm2: float,
    output_unit: str = "mA/cm^2",
    area_basis: str = "geometric",
) -> tuple[Signal, list[str]]:
    """Convert raw current (A) into areal current density j (mA/cm^2 or A/cm^2)."""
    _reject_bool(area_cm2=area_cm2)
    if not (math.isfinite(area_cm2) and area_cm2 > 0.0):
        raise ValueError(f"area_cm2 must be finite and > 0, got {area_cm2}")
    if output_unit == "mA/cm^2":
        factor = 1000.0 / float(area_cm2)
    elif output_unit == "A/cm^2":
        factor = 1.0 / float(area_cm2)
    else:
        raise ValueError(f"output_unit must be 'mA/cm^2' or 'A/cm^2', got {output_unit!r}")

    new_data = np.asarray(signal.data, dtype=float) * factor
    new_sigma = None if signal.sigma is None else np.asarray(signal.sigma, dtype=float) * factor
    meta = dict(signal.metadata)
    meta.update(electrode_area_cm2=float(area_cm2), area_basis=area_basis)
    note = (
        f"normalized current by {area_basis} area {area_cm2:g} cm^2 -> {output_unit}"
        + ("; sigma scaled analytically" if new_sigma is not None else "")
    )
    return (
        signal.evolve(
            data=new_data,
            sigma=new_sigma,
            quantity="Current density",
            unit=output_unit,
            metadata=meta,
        ),
        [note],
    )


def register_steps() -> None:
    """Ensure step decorators have executed (idempotent)."""
    return None
