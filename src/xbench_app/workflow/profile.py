"""``WorkbenchProfile`` — the declarative difference between the three windows.

规范 §10: "Profile 里不允许出现任何 PySide6 类型，它只是数据."  Every dataclass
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
    """One column of 第③步's discovery table (规范 §3.3's nine columns)."""

    key: str
    label: str
    width: int | None = None  # None = stretch


@dataclass(frozen=True, slots=True)
class ParamField:
    """One control in 第④步's parameter panel, with its own validation.

    ``validate`` receives the field's current value and the whole group's
    current values (for cross-field rules like "k 最小值必须小于最大值") and
    returns the inline error text, or ``None`` when the value is fine.  This
    is what keeps validation entirely off modal dialogs (规范 §6).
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
    """One ``QGroupBox`` worth of fields (规范 §3.4's per-workbench 参数组)."""

    title: str
    fields: tuple[ParamField, ...]


@dataclass(frozen=True, slots=True)
class PreviewView:
    """One entry in 第④步's segmented view switch."""

    key: str
    label: str
    kind: DataKind | None = None  # which DataKind this view renders, if any


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One checkbox in 第⑤步's product group (规范 §3.5).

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
    """One entry in the 附加工具 rail footer (规范 §5).  Not wired up yet."""

    key: str
    label: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class WorkbenchProfile:
    """Everything that distinguishes one workbench window from another."""

    key: str                       # "xas" | "xrd" | "pdf"
    title: str                     # "XAS 工作台"
    subtitle: str
    techniques: frozenset[Technique]
    kinds: tuple[DataKind, ...]            # 第③步认的后缀，也用于空态文案
    columns: tuple[ColumnSpec, ...]        # 第③步九列的本技术含义
    parameter_groups: tuple[ParamGroup, ...]   # 第④步
    preview_views: tuple[PreviewView, ...]     # 第④步的分段按钮
    products: tuple[ProductSpec, ...]          # 第⑤步的勾选组
    extras: tuple[ExtraTool, ...] = ()         # 附加工具，见 §5
