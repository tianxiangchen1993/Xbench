"""The XAS ``WorkbenchProfile`` — standard §10's first concrete instance.

Deliberately does not offer k-range / R-range / k-weight parameters for the
regular curve kinds (.nor/.nder/.chik3/.chir_mag/.chir_re/.lcf): this pipeline
only re-draws Athena/Artemis exports that are already processed (``.chik3`` is
already k³-weighted, ``.chir_mag`` is already the Fourier transform) — it has
no k↔R transform of its own for those.  Making up parameters that do not feed
back into the render is exactly the "k-weight: 2" hardcoded-chip mistake standard
explicitly calls out; the only real, effective parameters for those kinds are
DPI and colour profile.

The one exception is Wavelet transform WT (``wt_marked_*.txt``): it genuinely is a k×R
grid, not a curve, and its own axis ranges/colour map are real, effective
parameters — ported from XAFS-Software (see ``xbench_plot.wavelet``), the only
place this platform previously knew how to draw one.
"""

from __future__ import annotations

from xbench_app.workflow.profile import (
    ColumnSpec,
    ParamField,
    ParamGroup,
    PreviewView,
    ProductSpec,
    WorkbenchProfile,
)
from xbench_core.kinds import DataKind, Technique
from xbench_origin.export_status import ORIGIN_EXPORT_PENDING_REASON, ORIGIN_EXPORT_READY
from xbench_plot import WAVELET_DEFAULT_CMAP, WAVELET_DEFAULT_K_RANGE, WAVELET_DEFAULT_R_RANGE

__all__ = ["XAS_PROFILE"]


def _min_below(other_key: str, message: str):
    def validate(value, values):
        other = values.get(other_key)
        if other is not None and value >= other:
            return message
        return None
    return validate


def _max_above(other_key: str, message: str):
    def validate(value, values):
        other = values.get(other_key)
        if other is not None and value <= other:
            return message
        return None
    return validate

_COLUMNS = (
    ColumnSpec(key="checked", label="", width=32),
    ColumnSpec(key="sample", label="Sample", width=160),
    ColumnSpec(key="kind", label="Type", width=90),
    ColumnSpec(key="variant", label="Edge / Element", width=100),
    ColumnSpec(key="size", label="Size", width=80),
    ColumnSpec(key="status", label="Status", width=80),
    ColumnSpec(key="issue", label="Issues", width=160),
    ColumnSpec(key="path", label="Path", width=None),
)

_PARAMETER_GROUPS = (
    ParamGroup(
        title="Plot",
        fields=(
            ParamField(
                key="dpi",
                label="DPI",
                kind="int",
                default=600,
                minimum=72,
                maximum=1200,
            ),
            ParamField(
                key="style",
                label="Palette",
                kind="choice",
                default="publication",
                choices=("publication", "presentation"),
            ),
        ),
    ),
    ParamGroup(
        title="Wavelet transform WT",
        fields=(
            ParamField(
                key="wt_k_min", label="k Minimum", kind="float",
                default=WAVELET_DEFAULT_K_RANGE[0], minimum=-1e3, maximum=1e3,
                validate=_min_below("wt_k_max", "k Minimum must be less than maximum"),
            ),
            ParamField(
                key="wt_k_max", label="k Maximum", kind="float",
                default=WAVELET_DEFAULT_K_RANGE[1], minimum=-1e3, maximum=1e3,
                validate=_max_above("wt_k_min", "k Maximum must exceed minimum"),
            ),
            ParamField(
                key="wt_r_min", label="R Minimum", kind="float",
                default=WAVELET_DEFAULT_R_RANGE[0], minimum=-1e3, maximum=1e3,
                validate=_min_below("wt_r_max", "R Minimum must be less than maximum"),
            ),
            ParamField(
                key="wt_r_max", label="R Maximum", kind="float",
                default=WAVELET_DEFAULT_R_RANGE[1], minimum=-1e3, maximum=1e3,
                validate=_max_above("wt_r_min", "R Maximum must exceed minimum"),
            ),
            ParamField(
                key="wt_cmap", label="Color scale", kind="choice",
                default=WAVELET_DEFAULT_CMAP,
                choices=(
                    "magma", "viridis", "plasma", "inferno", "cividis", "turbo", "rainbow",
                ),
            ),
        ),
    ),
)

_PREVIEW_VIEWS = (
    PreviewView(key="xanes", label="XANES", kind=DataKind.MU_NORM),
    PreviewView(key="deriv", label="First derivative", kind=DataKind.MU_DERIV),
    PreviewView(key="chik", label="k space", kind=DataKind.CHI_K),
    PreviewView(key="chir_mag", label="R space (Magnitude)", kind=DataKind.CHI_R_MAG),
    PreviewView(key="chir_re", label="R space (Real part)", kind=DataKind.CHI_R_RE),
    PreviewView(key="lcf", label="LCF", kind=DataKind.LCF),
    PreviewView(key="wavelet", label="Wavelet transform WT", kind=DataKind.WAVELET),
)

_PRODUCTS = (
    ProductSpec(
        key="png",
        label="PNG Plot",
        description="One plot per sample and data type, Shared palette and line widths.",
        enabled=True,
    ),
    ProductSpec(
        key="origin",
        label="OriginPro .opju",
        description="Consistently styled XAS Origin project (.opju)",
        enabled=ORIGIN_EXPORT_READY,
        disabled_reason="" if ORIGIN_EXPORT_READY else ORIGIN_EXPORT_PENDING_REASON,
    ),
)

XAS_PROFILE = WorkbenchProfile(
    key="xas",
    title="XAS Workbench",
    subtitle="X-ray absorption spectra",
    techniques=frozenset({Technique.XAS}),
    kinds=(
        DataKind.MU_NORM, DataKind.MU_DERIV, DataKind.CHI_K,
        DataKind.CHI_R_MAG, DataKind.CHI_R_RE, DataKind.LCF, DataKind.WAVELET,
    ),
    columns=_COLUMNS,
    parameter_groups=_PARAMETER_GROUPS,
    preview_views=_PREVIEW_VIEWS,
    products=_PRODUCTS,
)
