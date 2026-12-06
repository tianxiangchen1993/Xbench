"""Generic processing steps every technique shares.  NumPy only.

Each works on any :class:`~xbench_core.signals.Signal`, along a named axis
(or position; default the last axis, which for a 1-D signal is its only one).
Uncertainty is propagated where that is well defined; where it is not, the
step says so in its history notes instead of pretending.

Technique-specific steps (Shirley background, E0 alignment, Lorch window …)
belong to plugins, registered with :func:`~xbench_core.recipes.register_step`
exactly like these.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .recipes import register_step
from .signals import Axis, Signal

__all__: list[str] = []   # steps are used through the registry, not imported

# NumPy 2 renamed trapz; the project still supports 1.26.
_trapezoid = getattr(np, "trapezoid", None) or np.trapz


def _index(signal: Signal, axis: str | int) -> int:
    return signal.axis_index(axis)


def _take(array: np.ndarray | None, keep: np.ndarray, axis: int) -> np.ndarray | None:
    return None if array is None else np.compress(keep, array, axis=axis)


def _replace_axis(signal: Signal, index: int, axis: Axis) -> tuple[Axis, ...]:
    axes = list(signal.axes)
    axes[index] = axis
    return tuple(axes)


@register_step("crop", description="Keep points with start ≤ axis value ≤ stop.")
def crop(
    signal: Signal, start: float | None = None, stop: float | None = None, axis: str | int = -1
) -> Signal:
    """Keep points whose axis value lies in ``[start, stop]`` (either end open)."""
    index = _index(signal, axis)
    values = signal.axes[index].values
    keep = np.ones(values.shape, dtype=bool)
    if start is not None:
        keep &= values >= start
    if stop is not None:
        keep &= values <= stop
    if not keep.any():
        raise ValueError(
            f"crop [{start}, {stop}] on axis {signal.axes[index].name!r} keeps no points "
            f"(axis spans {values.min():g} … {values.max():g})"
        )
    old = signal.axes[index]
    return signal.evolve(
        data=np.compress(keep, signal.data, axis=index),
        axes=_replace_axis(signal, index, Axis(old.name, values[keep], old.unit, old.reversed)),
        sigma=_take(signal.sigma, keep, index),
        mask=_take(signal.mask, keep, index),
    )


@register_step("mask_range", description="Exclude points in [start, stop], e.g. a glitch.")
def mask_range(signal: Signal, start: float, stop: float, axis: str | int = -1) -> Signal:
    """Mark points in ``[start, stop]`` as excluded without deleting them."""
    index = _index(signal, axis)
    values = signal.axes[index].values
    hit = (values >= min(start, stop)) & (values <= max(start, stop))
    shape = [1] * signal.ndim
    shape[index] = values.size
    region = np.broadcast_to(hit.reshape(shape), signal.shape)
    base = np.zeros(signal.shape, bool) if signal.mask is None else signal.mask
    return signal.evolve(mask=base | region)


def _masked(signal: Signal) -> np.ndarray:
    """Data as float with masked points set to NaN."""
    data = np.array(signal.data, dtype=float)
    if signal.mask is not None:
        data[signal.mask] = np.nan
    return data


@register_step("normalize", description="Divide by max, area or range along an axis.")
def normalize(
    signal: Signal, method: str = "max", axis: str | int = -1
) -> tuple[Signal, list[str]]:
    """Normalise each 1-D slice along ``axis``.

    ``max``: divide by the largest value.  ``area``: divide by the trapezoid
    integral.  ``minmax``: map to 0 … 1.  Masked points do not count toward
    the normalisation constant.
    """
    index = _index(signal, axis)
    data = _masked(signal)
    x = signal.axes[index].values
    if method == "max":
        shift = 0.0
        scale = np.nanmax(data, axis=index, keepdims=True)
    elif method == "minmax":
        shift = np.nanmin(data, axis=index, keepdims=True)
        scale = np.nanmax(data, axis=index, keepdims=True) - shift
    elif method == "area":
        shift = 0.0
        filled = np.where(np.isnan(data), 0.0, data)
        scale = np.expand_dims(_trapezoid(filled, x, axis=index), index)
    else:
        raise ValueError(f"normalize method must be 'max', 'area' or 'minmax', not {method!r}")
    if np.any(~np.isfinite(scale)) or np.any(scale == 0):
        raise ValueError(
            f"normalize ({method}): the normalisation constant is zero or undefined"
        )
    result = signal.evolve(
        data=(np.array(signal.data, dtype=float) - shift) / scale,
        sigma=None if signal.sigma is None else signal.sigma / np.abs(scale),
    )
    notes = ["normalisation constant treated as exact in σ"] if signal.sigma is not None else []
    return result, notes


@register_step("scale", description="Multiply by a constant.")
def scale(signal: Signal, factor: float) -> Signal:
    return signal.evolve(
        data=signal.data * factor,
        sigma=None if signal.sigma is None else signal.sigma * abs(factor),
    )


@register_step("offset", description="Add a constant.")
def offset(signal: Signal, value: float) -> Signal:
    return signal.evolve(data=signal.data + value)


@register_step("derivative", description="First derivative along an axis.")
def derivative(signal: Signal, axis: str | int = -1) -> tuple[Signal, list[str]]:
    """``d(data)/d(axis)`` by central differences (``numpy.gradient``)."""
    index = _index(signal, axis)
    ax = signal.axes[index]
    if ax.values.size < 2:
        raise ValueError("a derivative needs at least two points")
    result = signal.evolve(
        data=np.gradient(np.array(signal.data, dtype=float), ax.values, axis=index),
        quantity=f"d[{signal.quantity or 'y'}]/d{ax.name}",
        unit="",
        sigma=None,
    )
    notes = ["σ not propagated through differentiation"] if signal.sigma is not None else []
    return result, notes


@register_step("interpolate", description="Resample onto a uniform grid.")
def interpolate(
    signal: Signal,
    start: float,
    stop: float,
    step: float,
    axis: str | int = -1,
) -> tuple[Signal, list[str]]:
    """Linearly resample onto ``start, start+step, … ≤ stop``.

    Masked points are left out of the source, and grid points outside the
    measured range become NaN rather than being extrapolated.  Needed before
    :meth:`Signal.stack` when scans were recorded on different grids.
    """
    if step <= 0 or stop <= start:
        raise ValueError("interpolate needs step > 0 and stop > start")
    index = _index(signal, axis)
    old = signal.axes[index]
    grid = np.arange(start, stop + step / 2, step)
    order = np.argsort(old.values)
    xs = old.values[order]
    data = np.moveaxis(_masked(signal), index, -1)[..., order]
    sigma = None if signal.sigma is None else np.moveaxis(signal.sigma, index, -1)[..., order]

    def resample(values: np.ndarray) -> np.ndarray:
        valid = np.isfinite(values)
        if valid.sum() < 2:
            return np.full(grid.shape, np.nan)
        return np.interp(grid, xs[valid], values[valid], left=np.nan, right=np.nan)

    new_data = np.apply_along_axis(resample, -1, data)
    new_sigma = None
    notes: list[str] = []
    if sigma is not None:
        masked_sigma = np.where(np.isfinite(data), sigma, np.nan)
        new_sigma = np.apply_along_axis(resample, -1, masked_sigma)
        notes.append("σ interpolated linearly (correlation between points ignored)")
    return (
        signal.evolve(
            data=np.moveaxis(new_data, -1, index),
            axes=_replace_axis(signal, index, Axis(old.name, grid, old.unit, old.reversed)),
            sigma=None if new_sigma is None else np.moveaxis(new_sigma, -1, index),
            mask=None,
        ),
        notes,
    )


@register_step("average", description="Mean over an axis, e.g. repeated scans.")
def average(signal: Signal, axis: str | int = 0) -> tuple[Signal, list[str]]:
    """Mean over ``axis``, which is removed; masked points are left out.

    σ of the mean: from the inputs' σ when they have one
    (``sqrt(Σσ²)/n``), otherwise the standard error of the scatter across the
    averaged points (needs at least two).
    """
    if signal.ndim < 2:
        raise ValueError("average removes an axis, so it needs a signal of 2+ dimensions")
    index = _index(signal, axis)
    data = _masked(signal)
    count = np.sum(np.isfinite(data), axis=index)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.nansum(data, axis=index) / count
        notes: list[str] = []
        if signal.sigma is not None:
            var = np.where(np.isfinite(data), np.array(signal.sigma, dtype=float) ** 2, 0.0)
            sigma = np.sqrt(np.sum(var, axis=index)) / count
        else:
            sigma = np.nanstd(data, axis=index, ddof=1) / np.sqrt(count)
            notes.append("σ from scatter across averaged points")
    mean = np.where(count > 0, mean, np.nan)
    axes = tuple(a for i, a in enumerate(signal.axes) if i != index)
    metadata: dict[str, Any] = {**signal.metadata, "averaged_over": signal.axes[index].name}
    return (
        signal.evolve(data=mean, axes=axes, sigma=sigma, mask=None, metadata=metadata),
        notes,
    )
