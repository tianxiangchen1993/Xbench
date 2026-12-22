"""Grouping Artemis EXAFS fit exports into k-weighted datasets.

One fitted sample can be exported at several k weights side by side, e.g.
the in-situ Sample0 series::

    Sample0-1.k2        Sample0-1.k3
    Sample0-1-k2.rmag   Sample0-1.rmag
    Sample0-1-k2.rre    Sample0-1.rre

Grouping those files by file stem alone collapses the k2 and k3 exports
into one dataset (``Sample0-1.k2`` and ``Sample0-1.k3`` share the stem ``Sample0-1``),
so one weight silently shadows the other and the survivor is plotted with
the wrong axis label.  This module groups by ``(sample, k weight)``
instead, resolving each file's weight from, in order:

1. the ``Artemis.output_kweight`` header Artemis writes into every export;
2. the weight encoded in the file name (``.k2`` / ``.k3``, ``-k2.rmag``);
3. for unmarked R-space files, the weight of the sample's k-space fit
   export when there is only one, else ``config.plots.k_weight``.

Every renderer (exported figures, GUI preview, Origin export) groups
through here so they cannot disagree about which files form a dataset or
which k weight its axes carry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import style
from .readers import read_artemis_metadata, read_table

FIT_ROLES = ("fit_k", "fit_rmag", "fit_rre")


@dataclass
class FitDataset:
    """The k- and R-space fit exports of one sample at one k weight."""

    base: str
    weight: int
    label: str = ""
    files: dict[str, Path] = field(default_factory=dict)
    duplicates: list[Path] = field(default_factory=list)

    def path_for(self, role: str) -> Path | None:
        return self.files.get(role)


def file_k_weight(path: Path) -> int | None:
    """k weight of one fit export, from its Artemis header or its name."""
    header = read_artemis_metadata(path).get("Artemis.output_kweight")
    if header is not None:
        try:
            weight = int(float(header))
        except ValueError:
            weight = -1
        if 0 <= weight <= 6:
            return weight
    return style.explicit_k_weight(path)


def _consistency_score(path: Path) -> float:
    """How far apart the data and fit column scales are (0 = same scale).

    A re-exported file can sit next to the stale one it replaces, both
    claiming the same k weight (Sample0-3_8-9.rmag next to the old
    Sample0-3_8-9-k2.rmag whose data column was never reweighted).  The file
    whose data and fit peaks are on the same scale is the usable one.
    """
    try:
        frame = read_table(path)
        columns = {str(column).lower().replace("_", ""): column for column in frame.columns}
        data_column = next(
            (columns[name] for name in ("chi", "chirmag", "chirre") if name in columns), None
        )
        fit_column = columns.get("fit")
        if data_column is None or fit_column is None:
            return float("inf")
        import pandas as pd

        data_max = float(pd.to_numeric(frame[data_column], errors="coerce").abs().max())
        fit_max = float(pd.to_numeric(frame[fit_column], errors="coerce").abs().max())
        if not data_max or not fit_max:
            return float("inf")
        import math

        return abs(math.log(data_max / fit_max))
    except Exception:
        return float("inf")


def _add_file(dataset: FitDataset, role: str, path: Path) -> None:
    existing = dataset.files.get(role)
    if existing is None:
        dataset.files[role] = path
        return
    if existing == path:
        return
    if _consistency_score(path) < _consistency_score(existing):
        dataset.duplicates.append(existing)
        dataset.files[role] = path
    else:
        dataset.duplicates.append(path)


def group_fit_datasets(
    files: dict[str, list[Path]],
    plot_config: dict[str, Any] | None = None,
) -> list[FitDataset]:
    """Group a sample's fit exports into one dataset per (sample, k weight)."""
    known: dict[tuple[str, int], FitDataset] = {}
    unmarked: list[tuple[str, str, Path]] = []  # (base, role, path)
    for role in FIT_ROLES:
        for path in files.get(role, []):
            base, _marker = style.strip_k_weight_marker(Path(path).stem)
            weight = file_k_weight(Path(path))
            if weight is None:
                unmarked.append((base, role, Path(path)))
                continue
            dataset = known.setdefault((base, weight), FitDataset(base=base, weight=weight))
            _add_file(dataset, role, Path(path))

    fallback = style.configured_k_weight(plot_config)
    for base, role, path in unmarked:
        weights = sorted(weight for (name, weight) in known if name == base)
        if len(weights) == 1:
            weight = weights[0]
        elif fallback in weights or not weights:
            weight = fallback
        else:
            weight = weights[-1]
        dataset = known.setdefault((base, weight), FitDataset(base=base, weight=weight))
        _add_file(dataset, role, path)

    datasets = sorted(known.values(), key=lambda item: (item.base.lower(), item.weight))
    counts: dict[str, int] = {}
    for dataset in datasets:
        counts[dataset.base] = counts.get(dataset.base, 0) + 1
    for dataset in datasets:
        # A sample exported at a single weight keeps its plain name (and its
        # historical figure file names); several weights get explicit
        # -k2 / -k3 labels so nothing overwrites anything else.
        dataset.label = (
            dataset.base if counts[dataset.base] == 1 else f"{dataset.base}-k{dataset.weight}"
        )
    return datasets


def fit_dataset_by_path(
    files: dict[str, list[Path]],
    plot_config: dict[str, Any] | None = None,
) -> dict[Path, FitDataset]:
    """Map every fit export path to the dataset it belongs to."""
    return {
        path: dataset
        for dataset in group_fit_datasets(files, plot_config)
        for path in dataset.files.values()
    }
