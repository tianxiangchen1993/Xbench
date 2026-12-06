"""Replayable cw-EPR Signal steps: epr_prep, epr_double_integral, epr_field_to_g."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from xbench_core.recipes import register_step
from xbench_core.signals import Axis, Signal

from .plugin import BOHR_MAGNETON, FIELD_AXIS, GFACTOR_AXIS, PLANCK_H

_trapezoid = getattr(np, "trapezoid", None) or np.trapz


def _replace_axis(signal: Signal, index: int, new_axis: Axis) -> tuple[Axis, ...]:
    axes = list(signal.axes)
    axes[index] = new_axis
    return tuple(axes)


def _cumtrapz_1d(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    out = np.zeros_like(y, dtype=float)
    if y.size > 1:
        dx = np.diff(x)
        out[1:] = np.cumsum(0.5 * (y[:-1] + y[1:]) * dx)
    return out


@register_step(
    "epr_prep",
    description="Baseline-correct on signal-free windows, estimate flat-region sigma, crop, and normalize.",
)
def epr_prep(
    signal: Signal,
    window_mt: Sequence[float] | None = None,
    baseline_regions_mt: Sequence[Sequence[float]] | None = None,
    baseline_order: int = 1,
    field_offset_mt: float = 0.0,
    field_scale: float = 1.0,
    noise_region_mt: Sequence[float] | None = None,
    normalize: bool = True,
    axis: str | int = FIELD_AXIS,
) -> tuple[Signal, list[str]]:
    """Exact port of `epr_prep.m` for 1-D and N-D cw-EPR derivative spectra."""
    if isinstance(baseline_order, bool) or baseline_order < 0:
        raise ValueError(f"baseline_order must be a non-negative int, got {baseline_order!r}")
    if isinstance(field_offset_mt, bool) or not math.isfinite(field_offset_mt):
        raise ValueError("field_offset_mt must be a finite float")
    if isinstance(field_scale, bool) or not (math.isfinite(field_scale) and field_scale > 0.0):
        raise ValueError("field_scale must be a finite positive float")

    idx = signal.axis_index(axis)
    old_ax = signal.axes[idx]
    b = old_ax.values * float(field_scale) + float(field_offset_mt)
    n = b.size
    if n < baseline_order + 2:
        raise ValueError(f"epr_prep requires at least {baseline_order + 2} field points, got {n}")

    notes: list[str] = []
    if field_scale != 1.0:
        notes.append(
            f"WARNING: field multiplied by {field_scale:.4f}; shifts every g-value proportionally"
        )
    if field_offset_mt != 0.0:
        notes.append(f"applied field offset {field_offset_mt:+.4f} mT")

    if baseline_regions_mt:
        bl_mask = np.zeros(n, dtype=bool)
        for lo, hi in baseline_regions_mt:
            bl_mask |= (b >= min(lo, hi)) & (b <= max(lo, hi))
        bl_idx = np.flatnonzero(bl_mask)
    else:
        k = min(n // 2, max(20, int(round(0.03 * n))))
        if k < 1:
            k = 1
        bl_idx = np.unique(np.concatenate([np.arange(k), np.arange(n - k, n)]))

    if bl_idx.size < baseline_order + 1:
        raise ValueError(
            f"baseline region contains {bl_idx.size} points, need >= {baseline_order + 1}"
        )

    if noise_region_mt is not None:
        lo_n, hi_n = min(noise_region_mt[0], noise_region_mt[1]), max(
            noise_region_mt[0], noise_region_mt[1]
        )
        nr_idx = np.flatnonzero((b >= lo_n) & (b <= hi_n))
    else:
        nr_idx = bl_idx
    if nr_idx.size < 3:
        raise ValueError("noise_region_mt must contain at least 3 points for diff-based sigma")

    moved = np.moveaxis(np.asarray(signal.data, dtype=float), idx, -1)
    flat_slices = moved.reshape((-1, n))
    yc_slices = np.empty_like(flat_slices)
    sigma_vals = np.empty(flat_slices.shape[0], dtype=float)

    for s_i in range(flat_slices.shape[0]):
        y = flat_slices[s_i]
        coef = np.polyfit(b[bl_idx], y[bl_idx], baseline_order)
        yc = y - np.polyval(coef, b)
        yc_slices[s_i] = yc
        diffs = np.diff(yc[nr_idx])
        sigma_vals[s_i] = float(np.std(diffs, ddof=1) / math.sqrt(2.0))

    if window_mt is not None:
        w_lo, w_hi = min(window_mt[0], window_mt[1]), max(window_mt[0], window_mt[1])
        keep = (b >= w_lo) & (b <= w_hi)
        if not np.any(keep):
            raise ValueError(f"window_mt [{w_lo}, {w_hi}] keeps no points")
    else:
        keep = np.ones(n, dtype=bool)

    b_kept = b[keep]
    yk_slices = yc_slices[:, keep]
    sig_grid = np.repeat(sigma_vals[:, None], b_kept.size, axis=1)

    scales = np.ones(yk_slices.shape[0], dtype=float)
    if normalize:
        scales = np.max(np.abs(yk_slices), axis=1)
        if np.any(~np.isfinite(scales)) or np.any(scales == 0.0):
            raise ValueError("epr_prep normalize: zero or non-finite max|y| after baseline")
        yk_slices = yk_slices / scales[:, None]
        sig_grid = sig_grid / scales[:, None]

    out_shape = (*moved.shape[:-1], b_kept.size)
    out_data = np.moveaxis(yk_slices.reshape(out_shape), -1, idx)
    out_sigma = np.moveaxis(sig_grid.reshape(out_shape), -1, idx)
    out_mask = (
        None if signal.mask is None else np.compress(keep, signal.mask, axis=idx)
    )

    meta = dict(signal.metadata)
    meta["epr_noise_sigma"] = (
        float(sig_grid[0, 0]) if sig_grid.shape[0] == 1 else [float(v) for v in sig_grid[:, 0]]
    )
    meta["epr_scale"] = float(scales[0]) if scales.size == 1 else [float(v) for v in scales]
    notes.append(
        f"order-{baseline_order} baseline on {bl_idx.size} pts; "
        f"estimated point-to-point sigma"
    )
    return (
        signal.evolve(
            data=out_data,
            axes=_replace_axis(signal, idx, Axis(old_ax.name, b_kept, "mT", old_ax.reversed)),
            sigma=out_sigma,
            mask=out_mask,
            unit="norm." if normalize else signal.unit,
            metadata=meta,
        ),
        notes,
    )


@register_step(
    "epr_double_integral",
    description="Compute baseline-drift-corrected absorption curve and spin-counting double integral.",
)
def epr_double_integral(
    signal: Signal,
    end_points: int = 100,
    derivative_baseline_order: int = 1,
    axis: str | int = FIELD_AXIS,
) -> tuple[Signal, list[str]]:
    """Compute baseline-drift-corrected absorption curve and spin-counting double integral."""
    if isinstance(end_points, bool) or end_points < 1:
        raise ValueError(f"end_points must be a positive int, got {end_points!r}")
    if isinstance(derivative_baseline_order, bool) or derivative_baseline_order not in (0, 1, 2):
        raise ValueError("derivative_baseline_order must be 0, 1, or 2")

    idx = signal.axis_index(axis)
    b = signal.axes[idx].values
    n = b.size
    if n < 4:
        raise ValueError(f"epr_double_integral requires at least 4 field points, got {n}")
    k = min(end_points, n // 2)
    ends = np.unique(np.concatenate([np.arange(k), np.arange(n - k, n)]))

    moved = np.moveaxis(np.asarray(signal.data, dtype=float), idx, -1)
    flat = moved.reshape((-1, n))
    abs_slices = np.empty_like(flat)
    di_list: list[float] = []
    tail_warn = False

    for s_i in range(flat.shape[0]):
        if derivative_baseline_order == 0:
            y = flat[s_i] - float(np.mean(flat[s_i, ends]))
        else:
            y_bl = np.polyfit(b[ends], flat[s_i, ends], derivative_baseline_order)
            y = flat[s_i] - np.polyval(y_bl, b)
        a = _cumtrapz_1d(y, b)
        drift = np.polyfit(b[ends], a[ends], 1)
        absn = a - np.polyval(drift, b)
        abs_slices[s_i] = absn
        di_val = float(_trapezoid(absn, b))
        di_list.append(di_val)
        max_abs = float(np.max(np.abs(absn)))
        if max_abs > 0.0 and abs(float(absn[-1])) > 0.05 * max_abs:
            tail_warn = True

    out_abs = np.moveaxis(abs_slices.reshape(moved.shape), -1, idx)
    meta = dict(signal.metadata)
    di_scalar_or_list: float | list[float] = di_list[0] if len(di_list) == 1 else di_list
    meta["double_integral"] = di_scalar_or_list

    mw_p = meta.get("mw_power_w")
    if isinstance(mw_p, (int, float)) and mw_p > 0.0:
        rt_p = math.sqrt(float(mw_p))
        meta["di_over_sqrt_power"] = (
            di_list[0] / rt_p if len(di_list) == 1 else [v / rt_p for v in di_list]
        )
    temp_k = meta.get("temperature_k")
    if isinstance(temp_k, (int, float)) and temp_k > 0.0:
        meta["di_curie_product"] = (
            di_list[0] * float(temp_k)
            if len(di_list) == 1
            else [v * float(temp_k) for v in di_list]
        )

    notes = [
        f"computed double integral (end_points={k}); sigma dropped (cumulative integral correlates errors)"
    ]
    if tail_warn:
        notes.append(
            "WARNING: integrated absorption end exceeds 5% of peak; baseline or sweep width may limit DI"
        )
    return (
        signal.evolve(
            data=out_abs,
            sigma=None,
            quantity="EPR Absorption",
            metadata=meta,
        ),
        notes,
    )


@register_step(
    "epr_field_to_g",
    description="Convert magnetic field axis B (mT) to dimensionless g-factor (reversed=True).",
)
def epr_field_to_g(
    signal: Signal,
    mw_freq_ghz: float | None = None,
    axis: str | int = FIELD_AXIS,
) -> tuple[Signal, list[str]]:
    """Transform field axis `B` (mT) into `g = h * nu / (mu_B * B)`."""
    freq = mw_freq_ghz if mw_freq_ghz is not None else signal.metadata.get("mw_freq_ghz")
    if isinstance(freq, bool) or freq is None or not (math.isfinite(float(freq)) and float(freq) > 0.0):
        raise ValueError("mw_freq_ghz must be provided (> 0 GHz) either as argument or in metadata")
    freq_hz = float(freq) * 1e9

    idx = signal.axis_index(axis)
    b_mt = signal.axes[idx].values
    if np.any(b_mt <= 0.0):
        raise ValueError("epr_field_to_g requires strictly positive magnetic field values (mT > 0)")

    g_vals = (PLANCK_H * freq_hz) / (BOHR_MAGNETON * (b_mt * 1e-3))
    new_ax = Axis(GFACTOR_AXIS, g_vals, "", reversed=True)
    return (
        signal.evolve(axes=_replace_axis(signal, idx, new_ax)),
        [f"converted magnetic field (mT) to g-factor at {float(freq):.6f} GHz (reversed=True)"],
    )


def register_steps() -> None:
    """Ensure EPR step decorators are registered (idempotent)."""
    return None
