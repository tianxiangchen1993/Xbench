"""``Signal``: N-dimensional data with named axes, units, σ, mask and history.

:class:`~xbench_core.models.Dataset` is one ``x, y`` curve, which is all
XAS, XRD and PDF files needed.  It cannot hold a 2-D NMR spectrum, an operando
series (time × energy), or a detector image.  ``Signal`` can, and it keeps two
things a curve on its own loses:

* **axes with names and units** — ``Axis("binding_energy", …, "eV",
  reversed=True)`` rather than an anonymous ``x``;
* **history** — every processing step that produced it, with its parameters,
  so a recipe can be rebuilt from the result (:mod:`xbench_core.recipes`).

Design borrowed from SpectroChemPy's ``NDDataset`` and HyperSpy's ``Signal``.
A ``Signal`` is treated as immutable: processing returns a new one with one
more history entry, so the input to a step is never changed behind its back.
A 1-D ``Signal`` converts to and from ``Dataset`` losslessly, so existing
readers, plots and exports keep working unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from .kinds import DataKind, content_answer, content_signals, spec_for
from .models import Dataset
from .provenance import Provenance
from .readers import read_typed
from .units import AXIS_LABELS

__all__ = ["Axis", "HistoryEntry", "Signal", "load_signal"]


@dataclass(frozen=True, slots=True, eq=False)
class Axis:
    """One dimension: coordinate values, a name and a unit."""

    name: str
    values: np.ndarray
    unit: str = ""
    #: Draw high → low (ppm, binding energy, wavenumber).
    reversed: bool = False

    def __post_init__(self) -> None:
        values = np.asarray(self.values, dtype=float)
        if values.ndim != 1:
            raise ValueError(f"axis {self.name!r} must be 1-D, got shape {values.shape}")
        values.setflags(write=False)
        object.__setattr__(self, "values", values)

    def __len__(self) -> int:
        return int(self.values.size)

    @property
    def label(self) -> str:
        """``"E (eV)"`` — the registered symbol when there is one."""
        symbol = AXIS_LABELS.get(self.name, (self.name, self.unit))[0]
        return f"{symbol} ({self.unit})" if self.unit else symbol

    def same_as(self, other: Axis) -> bool:
        return (
            self.name == other.name
            and self.unit == other.unit
            and self.values.shape == other.values.shape
            and bool(np.array_equal(self.values, other.values))
        )


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """One processing step as it was actually run."""

    step: str
    version: str
    parameters: Mapping[str, Any]
    timestamp: str                 # ISO 8601, UTC
    xbench_version: str
    #: What the step could not carry through, e.g. "σ not propagated".
    #: Said here so nothing is dropped silently.
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "version": self.version,
            "parameters": dict(self.parameters),
            "timestamp": self.timestamp,
            "xbench_version": self.xbench_version,
            "notes": list(self.notes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HistoryEntry:
        return cls(
            step=str(data["step"]),
            version=str(data["version"]),
            parameters=dict(data.get("parameters", {})),
            timestamp=str(data.get("timestamp", "")),
            xbench_version=str(data.get("xbench_version", "")),
            notes=tuple(data.get("notes", ())),
        )

    @staticmethod
    def now() -> str:
        return datetime.now(tz=UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True, eq=False)
class Signal:
    """N-dimensional data plus everything needed to interpret and reproduce it.

    Attributes:
        data: Values, one dimension per entry of ``axes``.
        axes: One :class:`Axis` per dimension, in array order.
        kind: The data kind this came from, when it has one.
        quantity: What ``data`` measures, e.g. ``"G(r)"`` or ``"Absorbance"``.
        unit: Unit of ``data`` (``""`` for arbitrary units).
        sigma: Standard uncertainty of ``data``, same shape, or ``None``.
        mask: ``True`` where a point is excluded, same shape, or ``None``.
        metadata: Normalised keys — ``sample_id``, ``technique``, ``qmax``,
            ``lorch``, ``label`` … — the ones XBench itself interprets.
        original_metadata: Whatever the source file said, untouched.
        history: Processing applied since the source was read.
        provenance: The source file, when the data came from one.
    """

    data: np.ndarray
    axes: tuple[Axis, ...]
    kind: DataKind | None = None
    quantity: str = ""
    unit: str = ""
    sigma: np.ndarray | None = None
    mask: np.ndarray | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    original_metadata: Mapping[str, Any] = field(default_factory=dict)
    history: tuple[HistoryEntry, ...] = ()
    provenance: Provenance | None = None

    def __post_init__(self) -> None:
        data = _frozen(self.data)
        axes = tuple(self.axes)
        if data.ndim != len(axes):
            raise ValueError(
                f"data has {data.ndim} dimension(s) but {len(axes)} axis/axes were given"
            )
        for index, axis in enumerate(axes):
            if len(axis) != data.shape[index]:
                raise ValueError(
                    f"axis {axis.name!r} has {len(axis)} values but dimension {index} "
                    f"of data has {data.shape[index]}"
                )
        names = [axis.name for axis in axes]
        if len(set(names)) != len(names):
            raise ValueError(f"axis names must be unique, got {names}")
        object.__setattr__(self, "data", data)
        object.__setattr__(self, "axes", axes)
        for name in ("sigma", "mask"):
            value = getattr(self, name)
            if value is None:
                continue
            array = _frozen(value, dtype=bool if name == "mask" else float)
            if array.shape != data.shape:
                raise ValueError(f"{name} shape {array.shape} does not match data {data.shape}")
            object.__setattr__(self, name, array)
        object.__setattr__(self, "metadata", dict(self.metadata))
        object.__setattr__(self, "original_metadata", dict(self.original_metadata))
        object.__setattr__(self, "history", tuple(self.history))

    # ---- shape and axes ---------------------------------------------------

    @property
    def ndim(self) -> int:
        return int(self.data.ndim)

    @property
    def shape(self) -> tuple[int, ...]:
        return tuple(self.data.shape)

    def axis(self, key: str | int) -> Axis:
        """An axis by name or position."""
        return self.axes[self.axis_index(key)]

    def axis_index(self, key: str | int) -> int:
        if isinstance(key, int):
            if not -self.ndim <= key < self.ndim:
                raise IndexError(f"axis {key} out of range for {self.ndim}-D signal")
            return key % self.ndim
        for index, axis in enumerate(self.axes):
            if axis.name == key:
                return index
        raise KeyError(f"no axis named {key!r}; axes are {[a.name for a in self.axes]}")

    @property
    def x(self) -> np.ndarray:
        """The only axis of a 1-D signal."""
        self._require_1d("x")
        return self.axes[0].values

    @property
    def label(self) -> str:
        return str(self.metadata.get("label", ""))

    # ---- deriving new signals ---------------------------------------------

    def evolve(self, **changes: Any) -> Signal:
        """A copy with some fields replaced — how processing steps build results."""
        return replace(self, **changes)

    def with_history(self, entry: HistoryEntry) -> Signal:
        return replace(self, history=(*self.history, entry))

    @classmethod
    def stack(
        cls,
        signals: Sequence[Signal],
        axis: Axis,
        *,
        quantity: str | None = None,
    ) -> Signal:
        """Stack same-shaped signals along a new leading axis.

        For operando series: ``stack(scans, Axis("time_on_stream", minutes,
        "min"))`` turns N spectra into one time × energy signal.  The inputs
        must share axes exactly — interpolate first if they do not; stacking
        misaligned grids would pair values from different energies.
        """
        if not signals:
            raise ValueError("nothing to stack")
        if len(axis) != len(signals):
            raise ValueError(
                f"axis {axis.name!r} has {len(axis)} values for {len(signals)} signals"
            )
        first = signals[0]
        for other in signals[1:]:
            if other.ndim != first.ndim or not all(
                a.same_as(b) for a, b in zip(other.axes, first.axes, strict=True)
            ):
                raise ValueError(
                    "signals must share identical axes to be stacked; "
                    "interpolate them onto one grid first"
                )
        sigma = (
            np.stack([s.sigma for s in signals])
            if all(s.sigma is not None for s in signals)
            else None
        )
        masks = [s.mask for s in signals]
        mask = (
            None if all(m is None for m in masks)
            else np.stack([m if m is not None else np.zeros(first.shape, bool) for m in masks])
        )
        return cls(
            data=np.stack([s.data for s in signals]),
            axes=(axis, *first.axes),
            kind=first.kind,
            quantity=first.quantity if quantity is None else quantity,
            unit=first.unit,
            sigma=sigma,
            mask=mask,
            metadata={**first.metadata, "stacked_from": [s.label for s in signals]},
        )

    # ---- Dataset bridge ----------------------------------------------------

    @classmethod
    def from_dataset(
        cls, dataset: Dataset, *, metadata: Mapping[str, Any] | None = None
    ) -> Signal:
        """Wrap a 1-D :class:`Dataset`; axis name and unit come from the kind registry."""
        spec = spec_for(dataset.kind)
        _symbol, unit = AXIS_LABELS.get(spec.x_axis, (spec.x_axis, ""))
        meta = {**dataset.params, **(metadata or {})}
        if dataset.label:
            meta.setdefault("label", dataset.label)
        return cls(
            data=dataset.y,
            axes=(Axis(spec.x_axis, dataset.x, unit, reversed=spec.x_reversed),),
            kind=dataset.kind,
            quantity=spec.y_label,
            sigma=dataset.sigma,
            metadata=meta,
            provenance=dataset.provenance,
        )

    def to_dataset(self) -> Dataset:
        """Back to a :class:`Dataset`, for code that plots or exports curves.

        Only 1-D signals convert, and only with a kind.  A mask has no place in
        a Dataset, so masked points are dropped — the rows are removed, never
        silently kept as if valid.
        """
        self._require_1d("to_dataset")
        if self.kind is None:
            raise ValueError("a Dataset needs a data kind; this signal has none")
        keep = slice(None) if self.mask is None else ~self.mask
        params = {k: v for k, v in self.metadata.items() if k != "label"}
        return Dataset(
            kind=self.kind,
            x=np.array(self.x[keep]),
            y=np.array(self.data[keep]),
            sigma=None if self.sigma is None else np.array(self.sigma[keep]),
            params=params,
            provenance=self.provenance,
            label=self.label,
        )

    def _require_1d(self, what: str) -> None:
        if self.ndim != 1:
            raise ValueError(
                f"{what} needs a 1-D signal; this one is {self.ndim}-D {self.shape}"
            )


def load_signal(path: Path | str, *, provenance: bool = True) -> Signal:
    """Read one data file into a 1-D :class:`Signal` under its kind's column contract.

    The first two columns are x and y; a third is taken as σ(y) only when the
    kind's own column names say so (``.xye``).  Every other column is kept in
    ``original_metadata["columns"]`` rather than discarded.
    """
    path = Path(path)
    answer = content_answer(path)
    if answer is not None and answer.status == "ok" and not answer.plain_table:
        return _first_curve(path, provenance)
    kind, table = read_typed(path)
    spec = spec_for(kind)
    sigma = None
    # Exactly three: a four-column .xye is x / Yobs / Ycalc / Ydiff, so column 3 is no sigma.
    if len(spec.column_names) >= 3 and spec.column_names[2] == "sigma" and table.n_columns == 3:
        sigma = table.data[:, 2]
    x, y = table.xy()
    extra = {
        name: table.data[:, index].tolist()
        for index, name in enumerate(table.columns)
        if index >= (3 if sigma is not None else 2)
    }
    _symbol, unit = AXIS_LABELS.get(spec.x_axis, (spec.x_axis, ""))
    return Signal(
        data=y,
        axes=(Axis(spec.x_axis, x, unit, reversed=spec.x_reversed),),
        kind=kind,
        quantity=spec.y_label,
        sigma=sigma,
        metadata={"label": path.stem, "source": str(path)},
        original_metadata={
            "header_lines": list(table.header_lines),
            "columns": list(table.columns),
            "extra_columns": extra,
            "reader_warnings": list(table.warnings),
        },
        provenance=Provenance.of_file(path) if provenance else None,
    )


def _first_curve(path: Path, provenance: bool) -> Signal:
    """The first curve of a file that only a content reader understands."""
    signals = content_signals(path)
    signal = signals[0]
    warnings = list(signal.metadata.get("warnings", ()))
    if len(signals) > 1:
        warnings.append(f"The file holds {len(signals)} curves; only the first one is loaded.")
    return signal.evolve(
        metadata={"label": path.stem, **signal.metadata, "source": str(path)},
        original_metadata={**signal.original_metadata, "reader_warnings": warnings},
        provenance=Provenance.of_file(path) if provenance else None,
    )


def _frozen(values: Iterable[Any] | np.ndarray, *, dtype: type = float) -> np.ndarray:
    array = np.array(values, dtype=dtype, copy=True)
    array.setflags(write=False)
    return array
