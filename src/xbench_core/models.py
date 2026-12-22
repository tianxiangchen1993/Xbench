"""The one data model all techniques collapse into.

Project → Sample → Measurement → Dataset, with Derivation hanging off the
measurements it was fitted from.  ``Sample.sample_id`` is the anchor: it is the
only thing that lets an EXAFS coordination number sit on the same axis as a
Rietveld lattice parameter, which is the whole reason for integrating.

Replaces ``SampleResult`` (XAFS), ``RefinementCandidate`` (TOPAS) and
``Dataset`` (Origin-draw), whose fields did not interoperate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from .errors import UnitError
from .kinds import DataKind, Technique, spec_for
from .provenance import Provenance
from .quantity import Value
from .registry import OpenEnum
from .units import energy_from_wavelength, wavelength_from_energy

__all__ = [
    "Probe",
    "Excitation",
    "Condition",
    "Dataset",
    "Measurement",
    "DerivationKind",
    "Derivation",
    "Sample",
    "Project",
]


@dataclass(frozen=True, slots=True)
class Probe:
    """The incident beam: energy or wavelength, never neither.

    Constructed from whichever the beamline reported; the other is derived, so
    downstream code can always ask for the one it needs.
    """

    energy_ev: float | None = None
    wavelength_a: float | None = None
    source: str = ""            # "APS 11-ID-B", "ILL D20", "Cu Kα1"

    def __post_init__(self) -> None:
        if self.energy_ev is None and self.wavelength_a is None:
            raise UnitError(
                "Probe Specify energy_ev or wavelength_a one of —— "
                "Without this value, 2θ / d / Q conversion is unavailable"
            )
        if self.energy_ev is None:
            object.__setattr__(
                self, "energy_ev", energy_from_wavelength(float(self.wavelength_a))
            )
        elif self.wavelength_a is None:
            object.__setattr__(
                self, "wavelength_a", wavelength_from_energy(float(self.energy_ev))
            )
        else:
            # Both given: they must agree, because everything downstream picks
            # whichever one it happens to need.  Q from 2θ would use the
            # wavelength while the XAS side used the energy, and the two
            # answers would differ by whatever the inconsistency was — with no
            # symptom other than wrong numbers.
            expected = wavelength_from_energy(float(self.energy_ev))
            if not math.isclose(expected, float(self.wavelength_a), rel_tol=1e-3):
                raise UnitError(
                    f"Probe inconsistent energy and wavelength: {self.energy_ev} eV corresponds to "
                    f"{expected:.6g} Å, provided value {self.wavelength_a} Å."
                    "Enter only the measured beam setting."
                )


@dataclass(frozen=True, slots=True)
class Excitation:
    """One excitation parameter for techniques that have no X-ray :class:`Probe`.

    Deliberately generic, since every technique names different things:
    ``Excitation("spectrometer_frequency", 400.13, "MHz")`` for NMR,
    ``Excitation("microwave_frequency", 9.4, "GHz")`` for EPR,
    ``Excitation("photon_energy", 1486.6, "eV", "Al Kα")`` plus
    ``Excitation("work_function", 4.5, "eV")`` for XPS.
    """

    quantity: str
    value: float
    unit: str
    source: str = ""


@dataclass(frozen=True, slots=True)
class Condition:
    """The sample environment at the time of measurement.

    This is the x-axis of every correlation plot, so it is a field of the
    measurement rather than a note in a file name.
    """

    temperature_k: float | None = None
    pressure_bar: float | None = None
    gas: str = ""
    flow_ml_min: float | None = None
    potential_v: float | None = None
    time_on_stream_min: float | None = None
    label: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def axis_value(self, axis: str) -> float | None:
        """The scalar for a chosen correlation axis, or ``None`` if unset."""
        return {
            "temperature": self.temperature_k,
            "pressure": self.pressure_bar,
            "flow": self.flow_ml_min,
            "potential": self.potential_v,
            "time_on_stream": self.time_on_stream_min,
        }.get(axis, self.extra.get(axis))


@dataclass(slots=True)
class Dataset:
    """One curve: x, y, optional σ(y), plus the parameters that made it."""

    kind: DataKind
    x: np.ndarray
    y: np.ndarray
    sigma: np.ndarray | None = None
    params: dict[str, Any] = field(default_factory=dict)
    provenance: Provenance | None = None
    label: str = ""

    def __post_init__(self) -> None:
        self.x = np.asarray(self.x, dtype=float)
        self.y = np.asarray(self.y, dtype=float)
        if self.x.shape != self.y.shape:
            raise ValueError(
                f"x and y Length mismatch: {self.x.shape} vs {self.y.shape}"
            )
        if self.sigma is not None:
            self.sigma = np.asarray(self.sigma, dtype=float)
            if self.sigma.shape != self.y.shape:
                raise ValueError(
                    f"sigma and y Length mismatch: {self.sigma.shape} vs {self.y.shape}"
                )

    @property
    def spec(self):
        return spec_for(self.kind)

    @property
    def qmax(self) -> float | None:
        """Q_max [Å⁻¹] for total-scattering data, when it is known."""
        return self.params.get("qmax")

    @property
    def lorch(self) -> bool:
        """Whether a Lorch modification was applied.  Must reach the legend."""
        return bool(self.params.get("lorch", self.kind is DataKind.GR_LORCH))

    def x_range(self) -> tuple[float, float]:
        return float(np.nanmin(self.x)), float(np.nanmax(self.x))


@dataclass(slots=True)
class Measurement:
    """One technique on one sample under one set of conditions."""

    technique: Technique
    #: The X-ray / neutron beam.  ``None`` for techniques without one (UV-vis,
    #: IR, NMR); those describe their excitation in :attr:`excitations`.
    probe: Probe | None = None
    datasets: list[Dataset] = field(default_factory=list)
    condition: Condition = field(default_factory=Condition)
    facility: str = ""
    beamline: str = ""
    proposal: str = ""
    timestamp: datetime | None = None
    scan_index: int | None = None
    notes: str = ""
    excitations: list[Excitation] = field(default_factory=list)

    def datasets_of(self, kind: DataKind | str) -> list[Dataset]:
        """Datasets of one kind, compared by value rather than identity."""
        return [dataset for dataset in self.datasets if dataset.kind == kind]


class DerivationKind(OpenEnum):
    """What kind of model a :class:`Derivation` is.  Plugins may add their own,
    e.g. ``DerivationKind.register("XPS_PEAK_FIT", "XPSPeakFit")``."""


DerivationKind.register("RIETVELD", "RietveldRefinement")
DerivationKind.register("EXAFS_FIT", "EXAFSFit")
DerivationKind.register("PDF_FIT", "PDFFit")
DerivationKind.register("LCF", "LCF")


@dataclass(slots=True)
class Derivation:
    """A model fitted to measurements — parameters with esd's, and fit quality.

    ``parameters`` is what the correlation view plots.  Every entry is a
    :class:`Value`, so an error bar is always available.
    """

    kind: DerivationKind
    parameters: dict[str, Value] = field(default_factory=dict)
    quality: dict[str, float] = field(default_factory=dict)
    inputs: tuple[str, ...] = ()          # provenance hashes of the data fitted
    structure_refs: tuple[Path, ...] = ()  # CIF, feff paths, phase files
    provenance: Provenance | None = None
    label: str = ""

    def value(self, name: str) -> Value | None:
        return self.parameters.get(name)

    def refined_parameter_count(self) -> int:
        """Parameters that actually varied — the denominator reviewers ask for."""
        return sum(1 for value in self.parameters.values() if not value.fixed)

    def missing_esd(self) -> tuple[str, ...]:
        """Refined parameters that arrived without an uncertainty.

        Any name returned here is a parameter that cannot carry an error bar;
        the UI should say so rather than plotting a bare point.
        """
        return tuple(
            name
            for name, value in self.parameters.items()
            if not value.fixed and not value.has_esd
        )


@dataclass(slots=True)
class Sample:
    """One physical sample, across every technique applied to it."""

    sample_id: str
    measurements: list[Measurement] = field(default_factory=list)
    derivations: list[Derivation] = field(default_factory=list)
    composition: str = ""
    synthesis_ref: str = ""
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.sample_id:
            raise ValueError("sample_id cannot be empty —— Required for cross-technique matching")

    @property
    def techniques(self) -> tuple[Technique, ...]:
        seen: list[Technique] = []
        for measurement in self.measurements:
            if measurement.technique not in seen:
                seen.append(measurement.technique)
        return tuple(seen)

    def measurements_of(self, technique: Technique) -> list[Measurement]:
        """Measurements of one technique.

        Compared by value, not identity, for the same reason as
        :meth:`Measurement.datasets_of`: a ``StrEnum`` that has been through Qt
        or through JSON comes back as a plain string, and ``is`` would answer
        "none" without ever saying why.
        """
        return [m for m in self.measurements if m.technique == technique]

    def is_multi_technique(self) -> bool:
        """True when this sample can support a cross-technique comparison.

        A method, deliberately, while ``SampleGroup.is_multi_technique`` is a
        property — see the note on that one; both spellings are accepted here
        so the difference cannot silently answer "yes" to everything.
        """
        return len(self.techniques) > 1


@dataclass(slots=True)
class Project:
    """A directory of samples plus the settings used to process them."""

    name: str
    root: Path
    samples: dict[str, Sample] = field(default_factory=dict)
    settings: dict[str, Any] = field(default_factory=dict)

    def sample(self, sample_id: str) -> Sample:
        """Fetch or create a sample by id."""
        if sample_id not in self.samples:
            self.samples[sample_id] = Sample(sample_id=sample_id)
        return self.samples[sample_id]

    def multi_technique_samples(self) -> list[Sample]:
        """Samples measured by more than one technique — correlation candidates."""
        return [sample for sample in self.samples.values() if sample.is_multi_technique()]
