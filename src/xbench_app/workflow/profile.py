"""``WorkbenchProfile`` — the declarative difference between the three windows.

standard §10: "Profile must not contain PySide6 Type, data only."  Every dataclass
here is frozen/slots and holds only plain Python values (str, tuple, frozenset,
callables operating on plain values) — never a Qt widget or signal.  This
module must stay importable with no display and no ``PySide6`` on the path.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from xbench_core.kinds import DataKind, Technique

__all__ = [
    "ColumnSpec",
    "ParamField",
    "ParamGroup",
    "PreviewView",
    "ProductSpec",
    "ExtraTool",
    "WorkbenchProfile",
]


@dataclass(frozen=True, slots=True)
class ColumnSpec:
    """One column of Step 3's discovery table (standard §3.3's nine columns)."""

    key: str
    label: str
    width: int | None = None  # None = stretch


@dataclass(frozen=True, slots=True)
class ParamField:
    """One control in Step 4's parameter panel, with its own validation.

    ``validate`` receives the field's current value and the whole group's
    current values (for cross-field rules like "k Minimum must be less than maximum") and
    returns the inline error text, or ``None`` when the value is fine.  This
    is what keeps validation entirely off modal dialogs (standard §6).
    """

    key: str
    label: str
    kind: str  # "float" | "int" | "choice" | "bool"
    default: Any
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    suffix: str = ""
    validate: Callable[[Any, Mapping[str, Any]], str | None] = field(
        default=lambda value, values: None
    )


@dataclass(frozen=True, slots=True)
class ParamGroup:
    """One ``QGroupBox`` worth of fields (standard §3.4's per-workbench Parameter group)."""

    title: str
    fields: tuple[ParamField, ...]


@dataclass(frozen=True, slots=True)
class PreviewView:
    """One entry in Step 4's segmented view switch."""

    key: str
    label: str
    kind: DataKind | None = None  # which DataKind this view renders, if any


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One checkbox in Step 5's product group (standard §3.5).

    ``enabled=False`` keeps a real, honestly-unimplemented product visible
    but disabled with ``disabled_reason`` as its tooltip — the same "no fake
    readiness" rule the existing Origin-export button already follows.
    """

    key: str
    label: str
    description: str
    enabled: bool = True
    disabled_reason: str = ""


@dataclass(frozen=True, slots=True)
class ExtraTool:
    """One entry in the Additional tools rail footer (standard §5).  Not wired up yet."""

    key: str
    label: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class WorkbenchProfile:
    """Everything that distinguishes one workbench window from another."""

    key: str                       # "xas" | "xrd" | "pdf"
    title: str                     # "XAS Workbench"
    subtitle: str
    techniques: frozenset[Technique]
    kinds: tuple[DataKind, ...]            # Step③recognized extensions, also shown in empty views
    columns: tuple[ColumnSpec, ...]        # Step③column definitions
    parameter_groups: tuple[ParamGroup, ...]   # Step 4
    preview_views: tuple[PreviewView, ...]     # Step 4 selectors
    products: tuple[ProductSpec, ...]          # Step 5 checkboxes
    extras: tuple[ExtraTool, ...] = ()         # Additional tools, See §5
