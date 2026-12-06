"""The XAS ``WorkbenchProfile`` — 规范 §10's first concrete instance.

Deliberately does not offer k-range / R-range / k-weight parameters for the
regular curve kinds (.nor/.nder/.chik3/.chir_mag/.chir_re/.lcf): this pipeline
only re-draws Athena/Artemis exports that are already processed (``.chik3`` is
already k³-weighted, ``.chir_mag`` is already the Fourier transform) — it has
no k↔R transform of its own for those.  Making up parameters that do not feed
back into the render is exactly the "k-weight: 2" hardcoded-chip mistake 规范
explicitly calls out; the only real, effective parameters for those kinds are
DPI and colour profile.

The one exception is 小波变换 WT (``wt_marked_*.txt``): it genuinely is a k×R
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
    ColumnSpec(key="sample", label="样品", width=160),
    ColumnSpec(key="kind", label="类型", width=90),
    ColumnSpec(key="variant", label="边 / 元素", width=100),
    ColumnSpec(key="size", label="规模", width=80),
    ColumnSpec(key="status", label="状态", width=80),
    ColumnSpec(key="issue", label="问题", width=160),
    ColumnSpec(key="path", label="路径", width=None),
)

_PARAMETER_GROUPS = (
    ParamGroup(
        title="出图",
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
                label="色板",
                kind="choice",
                default="publication",
                choices=("publication", "presentation"),
            ),
        ),
    ),
    ParamGroup(
        title="小波变换 WT",
        fields=(
            ParamField(
                key="wt_k_min", label="k 最小值", kind="float",
                default=WAVELET_DEFAULT_K_RANGE[0], minimum=-1e3, maximum=1e3,
                validate=_min_below("wt_k_max", "k 最小值必须小于最大值"),
            ),
            ParamField(
                key="wt_k_max", label="k 最大值", kind="float",
                default=WAVELET_DEFAULT_K_RANGE[1], minimum=-1e3, maximum=1e3,
                validate=_max_above("wt_k_min", "k 最大值必须大于最小值"),
            ),
            ParamField(
                key="wt_r_min", label="R 最小值", kind="float",
                default=WAVELET_DEFAULT_R_RANGE[0], minimum=-1e3, maximum=1e3,
                validate=_min_below("wt_r_max", "R 最小值必须小于最大值"),
            ),
            ParamField(
                key="wt_r_max", label="R 最大值", kind="float",
                default=WAVELET_DEFAULT_R_RANGE[1], minimum=-1e3, maximum=1e3,
                validate=_max_above("wt_r_min", "R 最大值必须大于最小值"),
            ),
            ParamField(
                key="wt_cmap", label="色标", kind="choice",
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
    PreviewView(key="deriv", label="一阶导", kind=DataKind.MU_DERIV),
    PreviewView(key="chik", label="k 空间", kind=DataKind.CHI_K),
    PreviewView(key="chir_mag", label="R 空间（模）", kind=DataKind.CHI_R_MAG),
    PreviewView(key="chir_re", label="R 空间（实部）", kind=DataKind.CHI_R_RE),
    PreviewView(key="lcf", label="LCF", kind=DataKind.LCF),
    PreviewView(key="wavelet", label="小波变换 WT", kind=DataKind.WAVELET),
)

_PRODUCTS = (
    ProductSpec(
        key="png",
        label="PNG 图",
        description="每个样品每个数据类型各一张，统一色板与线宽。",
        enabled=True,
    ),
    ProductSpec(
        key="origin",
        label="OriginPro .opju",
        description="统一样式的 XAS Origin 工程（.opju）",
        enabled=ORIGIN_EXPORT_READY,
        disabled_reason="" if ORIGIN_EXPORT_READY else ORIGIN_EXPORT_PENDING_REASON,
    ),
)

XAS_PROFILE = WorkbenchProfile(
    key="xas",
    title="XAS 工作台",
    subtitle="X 射线吸收谱",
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
