"""cw-EPR spectroscopy plugin for XBench (Bruker BES3T I/O, prep/DI steps, S=1/2 simulator)."""

from __future__ import annotations

from .hamiltonian import (
    EprFitResult,
    EprSpecies,
    fit_species_fractions,
    peisach_blumberg_ratio,
    simulate_cw_powder,
)
from .io import load_bruker_bes3t, load_epr_ascii, parse_bruker_dsc
from .plugin import (
    EPR_CW_2D_VALUE,
    EPR_CW_VALUE,
    EPR_TECHNIQUE_NAME,
    EPR_TECHNIQUE_VALUE,
    FIELD_AXIS,
    GFACTOR_AXIS,
    TEMPERATURE_AXIS,
    register,
    sniff_epr_ascii,
)
from .steps import epr_double_integral, epr_field_to_g, epr_prep, register_steps

__all__ = [
    "EPR_CW_2D_VALUE",
    "EPR_CW_VALUE",
    "EPR_TECHNIQUE_NAME",
    "EPR_TECHNIQUE_VALUE",
    "EprFitResult",
    "EprSpecies",
    "FIELD_AXIS",
    "GFACTOR_AXIS",
    "TEMPERATURE_AXIS",
    "epr_double_integral",
    "epr_field_to_g",
    "epr_prep",
    "fit_species_fractions",
    "load_bruker_bes3t",
    "load_epr_ascii",
    "parse_bruker_dsc",
    "peisach_blumberg_ratio",
    "register",
    "register_steps",
    "simulate_cw_powder",
    "sniff_epr_ascii",
]
