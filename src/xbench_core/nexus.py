"""Save and load :class:`~xbench_core.signals.Signal`\\ s as NeXus/HDF5.

One ``NXentry`` per signal, laid out by the NeXus conventions any NeXus-aware
viewer understands (NeXpy, silx, h5web, DAWN)::

    /<entry>                     NXentry
        definition               "NXdata"
        /data                    NXdata   @signal="data" @axes=[…] @<axis>_indices
            data                 @units @long_name
            data_errors          (σ, when present)
            mask                 (bool, when present; not part of NXdata proper)
            <axis name>          @units   one per dimension
        /sample                  NXsample  name = metadata["sample_id"]
        /process                 NXprocess program="xbench" version
            /step_001 …          NXnote    one per history entry, JSON in "data"
        /xbench                  NXcollection  kind, quantity, metadata JSON,
                                               original_metadata JSON, provenance JSON

History is written as-is, so a saved file still carries the recipe that made
it: ``Recipe.from_history(load_nexus(path)["entry"])`` rebuilds it.

Needs ``h5py`` (``pip install h5py``), imported only when a file is written or
read, so XBench itself starts without it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np

from .errors import XBenchError
from .exporting import atomic_write
from .kinds import DataKind
from .signals import Axis, HistoryEntry, Signal

__all__ = ["save_nexus", "load_nexus"]


def save_nexus(path: Path | str, signals: Signal | Mapping[str, Signal]) -> Path:
    """Write one signal (as ``/entry``) or several (one entry per key)."""
    h5py = _h5py()
    entries = {"entry": signals} if isinstance(signals, Signal) else dict(signals)
    if not entries:
        raise ValueError("nothing to save")
    for name in entries:
        if not name or "/" in name:
            raise ValueError(f"entry name {name!r} must be non-empty and contain no '/'")

    from . import __version__

    def write(temp: Path) -> None:
        with h5py.File(temp, "w") as handle:
            handle.attrs["default"] = next(iter(entries))
            handle.attrs["creator"] = f"xbench {__version__}"
            for name, signal in entries.items():
                _write_entry(handle.create_group(name), signal, __version__)

    return atomic_write(Path(path), write)


def load_nexus(path: Path | str) -> dict[str, Signal]:
    """Read every XBench entry in a file, by entry name."""
    h5py = _h5py()
    result: dict[str, Signal] = {}
    with h5py.File(Path(path), "r") as handle:
        for name, group in handle.items():
            if _attr(group, "NX_class") == "NXentry" and "data" in group:
                result[name] = _read_entry(group)
    if not result:
        raise XBenchError(f"{Path(path).name}: no NXentry with NXdata found")
    return result


# ---- writing -------------------------------------------------------------


def _write_entry(entry: Any, signal: Signal, version: str) -> None:
    entry.attrs["NX_class"] = "NXentry"
    entry.attrs["default"] = "data"
    entry.create_dataset("definition", data="NXdata")

    nxdata = entry.create_group("data")
    nxdata.attrs["NX_class"] = "NXdata"
    nxdata.attrs["signal"] = "data"
    nxdata.attrs["axes"] = [axis.name for axis in signal.axes]
    data = nxdata.create_dataset("data", data=np.asarray(signal.data))
    if signal.unit:
        data.attrs["units"] = signal.unit
    if signal.quantity:
        data.attrs["long_name"] = signal.quantity
    if signal.sigma is not None:
        nxdata.create_dataset("data_errors", data=np.asarray(signal.sigma))
    if signal.mask is not None:
        nxdata.create_dataset("mask", data=np.asarray(signal.mask))
    for index, axis in enumerate(signal.axes):
        nxdata.attrs[f"{axis.name}_indices"] = index
        values = nxdata.create_dataset(axis.name, data=axis.values)
        if axis.unit:
            values.attrs["units"] = axis.unit
        values.attrs["long_name"] = axis.label
        if axis.reversed:
            values.attrs["xbench_reversed"] = True

    sample_id = signal.metadata.get("sample_id")
    if sample_id:
        sample = entry.create_group("sample")
        sample.attrs["NX_class"] = "NXsample"
        sample.create_dataset("name", data=str(sample_id))

    process = entry.create_group("process")
    process.attrs["NX_class"] = "NXprocess"
    process.create_dataset("program", data="xbench")
    process.create_dataset("version", data=version)
    for number, item in enumerate(signal.history, start=1):
        note = process.create_group(f"step_{number:03d}")
        note.attrs["NX_class"] = "NXnote"
        note.create_dataset("type", data="application/json")
        note.create_dataset("description", data=item.step)
        note.create_dataset("data", data=json.dumps(item.to_dict(), ensure_ascii=False))

    extra = entry.create_group("xbench")
    extra.attrs["NX_class"] = "NXcollection"
    extra.create_dataset("kind", data="" if signal.kind is None else str(signal.kind))
    extra.create_dataset("metadata", data=_to_json(signal.metadata))
    extra.create_dataset("original_metadata", data=_to_json(signal.original_metadata))
    if signal.provenance is not None:
        extra.create_dataset("provenance", data=_to_json(signal.provenance.to_dict()))


def _to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=_json_default)


def _json_default(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(f"{type(value).__name__} cannot be stored in NeXus metadata")


# ---- reading -------------------------------------------------------------


def _read_entry(entry: Any) -> Signal:
    nxdata = entry["data"]
    data = np.asarray(nxdata[_attr(nxdata, "signal") or "data"][()])
    names = _attr(nxdata, "axes")
    names = [names] if isinstance(names, str) else list(names or [])
    axes = []
    for name in names:
        dataset = nxdata[name]
        axes.append(
            Axis(
                name,
                np.asarray(dataset[()], dtype=float),
                _attr(dataset, "units") or "",
                reversed=bool(dataset.attrs.get("xbench_reversed", False)),
            )
        )
    signal_ds = nxdata["data"]
    extra = entry.get("xbench")
    kind_text = _text(extra["kind"]) if extra is not None and "kind" in extra else ""
    history = []
    if "process" in entry:
        for key in sorted(k for k in entry["process"] if k.startswith("step_")):
            history.append(HistoryEntry.from_dict(json.loads(_text(entry["process"][key]["data"]))))
    metadata = json.loads(_text(extra["metadata"])) if extra is not None else {}
    if extra is not None and "provenance" in extra:
        # The source file's record, as stored; a live Provenance needs the file.
        metadata.setdefault("source_provenance", json.loads(_text(extra["provenance"])))
    if kind_text and kind_text not in DataKind:
        # Written by a plugin that is not loaded here: keep the name, not a guess.
        metadata.setdefault("unregistered_kind", kind_text)
    return Signal(
        data=data,
        axes=tuple(axes),
        kind=DataKind(kind_text) if kind_text in DataKind else None,
        quantity=_attr(signal_ds, "long_name") or "",
        unit=_attr(signal_ds, "units") or "",
        sigma=np.asarray(nxdata["data_errors"][()]) if "data_errors" in nxdata else None,
        mask=np.asarray(nxdata["mask"][()], dtype=bool) if "mask" in nxdata else None,
        metadata=metadata,
        original_metadata=(
            json.loads(_text(extra["original_metadata"]))
            if extra is not None and "original_metadata" in extra else {}
        ),
        history=tuple(history),
    )


def _attr(obj: Any, name: str) -> Any:
    value = obj.attrs.get(name)
    if isinstance(value, bytes):
        return value.decode("utf-8")
    if isinstance(value, np.ndarray):
        return [v.decode("utf-8") if isinstance(v, bytes) else str(v) for v in value]
    return value


def _text(dataset: Any) -> str:
    value = dataset[()]
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def _h5py() -> Any:
    try:
        import h5py
    except ImportError:
        raise XBenchError(
            "NeXus/HDF5 files need h5py (pip install h5py, or install xbench[nexus])"
        ) from None
    return h5py
