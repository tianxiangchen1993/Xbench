"""xbench_core — the layer every XBench module is built on.

Contains no GUI code and imports no GUI toolkit.  This is enforced in CI
(``import-linter``): a domain module that imports PySide6 fails the build, which
is what keeps the logic scriptable and the shell replaceable.
"""

from __future__ import annotations

#: The whole suite's version.  The three packages above this one import it
#: rather than keeping their own, because four numbers that must agree are
#: four numbers that eventually do not.
__version__ = "0.7.3"

from . import steps as _steps  # noqa: F401  registers the generic steps
from .discovery import Inventory, IssueCode, SampleGroup, scan
from .errors import DataFormatError, ProvenanceError, RecipeError, UnitError, XBenchError
from .kinds import (
    DataKind,
    KindSpec,
    RegistrationError,
    Technique,
    kind_for_path,
    register_kind,
    register_sniffer,
    register_technique,
    sniff_kind,
    spec_for,
)
from .models import (
    Condition,
    Dataset,
    Derivation,
    DerivationKind,
    Excitation,
    Measurement,
    Probe,
    Project,
    Sample,
)
from .naming import (
    SampleIdentityTable,
    base_sample_name,
    extract_qmax,
    parse_identity_mapping,
)
from .plugins import PluginResult, load_plugins
from .provenance import Provenance, sha256_of
from .quantity import Value, parse_bracket_value, parse_topas_value, parse_value
from .readers import NumericTable, read_table, read_typed
from .recipes import Recipe, RecipeStep, apply_step, register_step, registered_steps
from .signals import Axis, HistoryEntry, Signal, load_signal
from .units import (
    AXIS_LABELS,
    d_from_q,
    d_from_two_theta,
    energy_from_k,
    energy_from_wavelength,
    k_from_energy,
    pdf_real_space_resolution,
    pdf_termination_ripple_period,
    q_from_d,
    q_from_two_theta,
    register_axis,
    two_theta_from_d,
    two_theta_from_q,
    wavelength_from_energy,
)

__all__ = [
    "__version__",
    # errors
    "XBenchError", "DataFormatError", "UnitError", "ProvenanceError", "RecipeError",
    # quantity
    "Value", "parse_value", "parse_topas_value", "parse_bracket_value",
    # units
    "AXIS_LABELS", "wavelength_from_energy", "energy_from_wavelength",
    "q_from_two_theta", "two_theta_from_q", "d_from_two_theta", "two_theta_from_d",
    "q_from_d", "d_from_q", "k_from_energy", "energy_from_k",
    "pdf_real_space_resolution",
    "pdf_termination_ripple_period", "register_axis",
    # kinds
    "Technique", "DataKind", "KindSpec", "kind_for_path", "spec_for",
    "register_technique", "register_kind", "register_sniffer", "sniff_kind",
    "RegistrationError",
    # plugins
    "load_plugins", "PluginResult",
    # naming
    "extract_qmax", "base_sample_name", "SampleIdentityTable",
    "parse_identity_mapping",
    # readers
    "NumericTable", "read_table", "read_typed",
    # provenance
    "Provenance", "sha256_of",
    # models
    "Probe", "Excitation", "Condition", "Dataset", "Measurement", "Derivation",
    "DerivationKind", "Sample", "Project",
    # signals and recipes
    "Axis", "Signal", "HistoryEntry", "load_signal",
    "Recipe", "RecipeStep", "apply_step", "register_step", "registered_steps",
    # discovery
    "scan", "Inventory", "SampleGroup", "IssueCode",
]
