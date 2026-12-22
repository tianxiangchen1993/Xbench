"""Plan the datasets Origin Plot: curves for each chart, Colors, Legend, Default axis range.

Origin Export (origin_graph_builder) and browser preview (origin_web_server) share the same plan,
consistent chart grouping, palette, axis ranges.Independent of Origin.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Final, Literal, Mapping

from origin_plot_style import (
    QMAX_COLORS,
    SAMPLE_COLORS_A,
    SAMPLE_COLORS_B,
    OBS_COLOR,
    CALC_COLOR,
    DIFF_COLOR,
    legend_position,
)
from origin_total_scattering import (
    DataKind,
    Dataset,
    _difference_shift,
    _display_sample_name,
    _extract_sample_name,
    _spec_for,
)

type Role = Literal["line", "obs", "calc", "diff"]
type Range = tuple[float, float, float]

Q_KINDS: Final = (DataKind.SQ, DataKind.FQ)
GR_KINDS: Final = (DataKind.GR, DataKind.LORCH_GR)
GR_X_CAP: Final = 100.0
ZOOM_RANGES: Final = {DataKind.SQ: (0.5, 2.0, 0.5), DataKind.FQ: (-2.0, 2.0, 2.0)}
ZOOM_MIN_RATIO: Final = 1.25
_NICE_MANTISSAS: Final = (1.0, 2.0, 2.5, 5.0)
# OriginLab: short names are letters and digits only, start with a letter, max 13.
_SHORT_NAME_LIMIT: Final = 13


@dataclass(frozen=True, slots=True)
class SeriesPlan:
    dataset_index: int
    column: int
    role: Role
    color: str
    sample_key: str
    suffix: str
    legend_label: str


@dataclass(frozen=True, slots=True)
class GraphPlan:
    graph_id: str
    origin_name: str
    kind: DataKind
    title: str
    group: str
    members: tuple[Dataset, ...]
    series: tuple[SeriesPlan, ...]
    x_title: str
    y_title: str
    x_range: Range
    y_range: Range
    legend_corner: Literal["top-right", "bottom-left"]
    zoom_of: str | None = None
    xye_mode: Literal["xrd", "nd"] = "xrd"

    @property
    def legend_labels(self) -> list[str]:
        return [item.legend_label for item in self.series]

    @property
    def legend_position(self) -> tuple[float, float]:
        return legend_position(self.legend_labels, self.legend_corner)

    def series_arrays(self, item: SeriesPlan) -> tuple[tuple[float, ...], tuple[float, ...]]:
        dataset = self.members[item.dataset_index]
        match item.role:
            case "calc":
                return dataset.x, dataset.y_calc or ()
            case "diff":
                return dataset.x, _difference_shift(dataset.y, dataset.y_diff or ())
            case _:
                return dataset.x, dataset.y




def _nice_steps(minimum: float, maximum: float) -> list[float]:
    low = math.floor(math.log10(max(minimum, 1e-12)))
    high = math.ceil(math.log10(max(maximum, 1e-12)))
    return [m * 10.0**e for e in range(low, high + 2) for m in _NICE_MANTISSAS]


def nice_range(low: float, high: float, max_intervals: int = 7) -> Range:
    """Select intervals at most max_intervals smallest suitable step, Use multiples of the step."""
    if not math.isfinite(low) or not math.isfinite(high):
        return 0.0, 1.0, 0.2
    if high - low < 1e-12:
        high = low + 1.0
    span = high - low
    for step in _nice_steps(span / 50.0, span):
        start = math.floor(low / step + 1e-9) * step
        end = math.ceil(high / step - 1e-9) * step
        if round((end - start) / step) <= max_intervals:
            return _clean(start), _clean(end), _clean(step)
    return low, high, span / 5.0


def _clean(value: float) -> float:
    return round(value, 10) + 0.0


def _x_range(kind: DataKind, low: float, high: float) -> Range:
    start = 0.0 if low >= 0 and low <= 0.25 * max(high, 1e-12) else nice_range(low, high)[0]
    if kind in GR_KINDS:
        high = min(high, GR_X_CAP)
    match kind:
        case DataKind.XYE:
            step = 10.0 if high <= 60 else nice_range(start, high)[2]
        case DataKind.IQ | DataKind.SQ | DataKind.FQ:
            step = 5.0 if high <= 40 else nice_range(start, high)[2]
        case DataKind.GR | DataKind.LORCH_GR:
            step = 10.0 if high >= 40 else 5.0
        case DataKind.FGR:
            step = 5.0
    end = math.ceil(high / step - 1e-9) * step
    return start, _clean(end), step


def _y_range(kind: DataKind, low: float, high: float) -> Range:
    start, end, step = nice_range(low, high)
    if kind in (DataKind.XYE, DataKind.IQ) and low >= 0:
        return _clean(-0.01 * end), end, step
    return start, end, step




def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_") or "x"


def _sample_key(dataset: Dataset) -> str:
    base = _extract_sample_name(dataset.path.stem)
    return dataset.path.stem if base == "unknown" else base


def _qmax_text(qmax: float) -> str:
    return f"{qmax:g}"


def one_iq_per_sample(group: list[Dataset]) -> list[Dataset]:
    """I(Q) and Qmax independent, different files per sample qmax are identical, keep qmax the largest."""
    best: dict[str, Dataset] = {}
    for dataset in group:
        key = _sample_key(dataset)
        current = best.get(key)
        if current is None or dataset.qmax > current.qmax:
            best[key] = dataset
    return [dataset for dataset in group if any(dataset is kept for kept in best.values())]


@dataclass(slots=True)
class _Builder:
    overrides: Mapping[str, str] | None
    plans: list[GraphPlan] = field(default_factory=list)
    used_ids: set[str] = field(default_factory=set)
    used_names: set[str] = field(default_factory=set)

    def label(self, dataset: Dataset) -> str:
        return _display_sample_name(dataset.path.stem, dict(self.overrides) if self.overrides else None)

    def origin_name(self, graph_id: str) -> str:
        base = re.sub(r"[^A-Za-z0-9]", "", graph_id)
        base = (base if base[:1].isalpha() else f"G{base}")[:_SHORT_NAME_LIMIT]
        name, counter = base, 1
        while name.casefold() in self.used_names:
            suffix = f"n{counter}"
            name = base[: _SHORT_NAME_LIMIT - len(suffix)] + suffix
            counter += 1
        self.used_names.add(name.casefold())
        return name

    def add(
        self,
        *,
        graph_id: str,
        kind: DataKind,
        title: str,
        group: str,
        members: list[Dataset],
        series: list[SeriesPlan],
        legend_corner: Literal["top-right", "bottom-left"] = "top-right",
        zoom_of: str | None = None,
        xye_mode: Literal["xrd", "nd"] = "xrd",
        y_override: Range | None = None,
    ) -> None:
        unique_id = graph_id
        counter = 2
        while unique_id in self.used_ids:
            unique_id = f"{graph_id}_{counter}"
            counter += 1
        self.used_ids.add(unique_id)
        spec = _spec_for(kind, xye_mode)
        draft = GraphPlan(
            graph_id=unique_id,
            origin_name=self.origin_name(unique_id),
            kind=kind,
            title=title,
            group=group,
            members=tuple(members),
            series=tuple(series),
            x_title=spec.x_title,
            y_title=spec.y_title,
            x_range=(0.0, 1.0, 0.2),
            y_range=(0.0, 1.0, 0.2),
            legend_corner=legend_corner,
            zoom_of=zoom_of,
            xye_mode=xye_mode,
        )
        xs: list[float] = []
        ys: list[float] = []
        for item in draft.series:
            x, y = draft.series_arrays(item)
            xs.extend(x)
            ys.extend(y)
        x_range = _x_range(kind, min(xs, default=0.0), max(xs, default=1.0))
        y_range = y_override or _y_range(kind, min(ys, default=0.0), max(ys, default=1.0))
        self.plans.append(replace(draft, x_range=x_range, y_range=y_range))


def _line_series(
    builder: _Builder,
    members: list[Dataset],
    colors: tuple[str, ...],
    *,
    with_qmax: bool,
    rank_colors: bool = False,
) -> list[SeriesPlan]:
    series: list[SeriesPlan] = []
    for index, dataset in enumerate(members):
        suffix = f"-qmax{_qmax_text(dataset.qmax)}" if with_qmax and dataset.qmax > 0 else ""
        label = builder.label(dataset)
        series.append(
            SeriesPlan(
                dataset_index=index,
                column=1,
                role="line",
                color=colors[index % len(colors)],
                sample_key=_sample_key(dataset),
                suffix=suffix,
                legend_label=label + suffix,
            )
        )
    return series


def _refinement_series(builder: _Builder, dataset: Dataset, index: int) -> list[SeriesPlan]:
    label = builder.label(dataset)
    key = _sample_key(dataset)
    return [
        SeriesPlan(index, 1, "obs", OBS_COLOR, key, " - Experimental", f"{label} - Experimental"),
        SeriesPlan(index, 2, "calc", CALC_COLOR, key, " - Calculated", f"{label} - Calculated"),
        SeriesPlan(index, 3, "diff", DIFF_COLOR, key, " - Difference", f"{label} - Difference"),
    ]


def _by_sample(group: list[Dataset]) -> dict[str, list[Dataset]]:
    grouped: dict[str, list[Dataset]] = {}
    for dataset in group:
        grouped.setdefault(_sample_key(dataset), []).append(dataset)
    return grouped


def build_graph_plans(
    datasets: list[Dataset],
    sample_name_overrides: Mapping[str, str] | None = None,
) -> list[GraphPlan]:
    builder = _Builder(sample_name_overrides)
    for kind in DataKind:
        group = [dataset for dataset in datasets if dataset.kind is kind]
        if not group:
            continue
        spec = _spec_for(kind, "xrd")
        match kind:
            case DataKind.XYE:
                _plan_xye(builder, group)
            case DataKind.IQ:
                members = one_iq_per_sample(group)
                builder.add(
                    graph_id="iq", kind=kind, title=spec.title, group=spec.title, members=members,
                    series=_line_series(builder, members, SAMPLE_COLORS_A, with_qmax=False),
                )
            case DataKind.SQ | DataKind.FQ:
                _plan_q_kind(builder, kind, group)
            case DataKind.GR | DataKind.LORCH_GR:
                _plan_gr_kind(builder, kind, group)
            case DataKind.FGR:
                for dataset in group:
                    key, members = _sample_key(dataset), [dataset]
                    builder.add(
                        graph_id=f"fgr__{_slug(key)}", kind=kind, title=f"{spec.title} - {builder.label(members[0])}",
                        group=spec.title, members=members[:1], series=_refinement_series(builder, members[0], 0),
                    )
    return builder.plans


def _primary_per_sample(group: list[Dataset]) -> list[Dataset]:
    """Auxiliary sample files (such as 1.background.xye, 2.LaB6.xye)are excluded, Keep the file matching the sample name."""
    chosen: dict[str, Dataset] = {}
    for dataset in group:
        key = _sample_key(dataset)
        current = chosen.get(key)
        if current is None or (dataset.path.stem == key and current.path.stem != key):
            chosen[key] = dataset
    return [dataset for dataset in group if any(dataset is kept for kept in chosen.values())]


def _plan_xye(builder: _Builder, group: list[Dataset]) -> None:
    group = _primary_per_sample(group)
    modes = {dataset.xye_axis_mode for dataset in group if dataset.xye_axis_mode is not None}
    mode: Literal["xrd", "nd"] = "nd" if modes == {"nd"} else "xrd"
    spec = _spec_for(DataKind.XYE, mode)
    if any(dataset.xye_layout == "rietveld" for dataset in group):
        for key, members in _by_sample(group).items():
            dataset = members[0]
            series = (
                _refinement_series(builder, dataset, 0)
                if dataset.xye_layout == "rietveld"
                else _line_series(builder, [dataset], SAMPLE_COLORS_A, with_qmax=False)
            )
            builder.add(
                graph_id=f"xye__{_slug(key)}", kind=DataKind.XYE, title=f"{spec.title} - {builder.label(dataset)}",
                group=spec.title, members=[dataset], series=series, xye_mode=mode,
            )
        return
    builder.add(
        graph_id="xye", kind=DataKind.XYE, title=spec.title, group=spec.title, members=group,
        series=_line_series(builder, group, SAMPLE_COLORS_A, with_qmax=False), xye_mode=mode,
    )


def _plan_q_kind(builder: _Builder, kind: DataKind, group: list[Dataset]) -> None:
    spec = _spec_for(kind, "xrd")
    corner: Literal["top-right", "bottom-left"] = "top-right"
    for key, members in _by_sample(group).items():
        ordered = sorted(members, key=lambda dataset: (-dataset.qmax, str(dataset.path).lower()))
        label = builder.label(ordered[0])
        series = _line_series(builder, ordered, QMAX_COLORS, with_qmax=True)
        base_id = f"{kind.value}__{_slug(key)}"
        builder.add(
            graph_id=base_id, kind=kind, title=f"{spec.title} - {label}", group=spec.title,
            members=ordered, series=series, legend_corner=corner,
        )



def _plan_gr_kind(builder: _Builder, kind: DataKind, group: list[Dataset]) -> None:
    spec = _spec_for(kind, "xrd")
    by_qmax: dict[float, list[Dataset]] = {}
    for dataset in group:
        by_qmax.setdefault(dataset.qmax, []).append(dataset)
    for qmax in sorted(by_qmax, reverse=True):
        members = sorted(by_qmax[qmax], key=lambda dataset: str(dataset.path).lower())
        suffix = f"qmax{_qmax_text(qmax)}" if qmax > 0 else "all"
        builder.add(
            graph_id=f"{kind.value.replace('.', '_')}__{suffix}", kind=kind,
            title=f"{spec.title} - {suffix}", group=spec.title, members=members,
            series=_line_series(builder, members, SAMPLE_COLORS_B, with_qmax=True),
        )


def omitted_datasets(datasets: list[Dataset], plans: list[GraphPlan]) -> list[Dataset]:
    """Selected files that no graph shows (repeated sample name, or a lower-Qmax I(Q))."""
    shown = {member.path for plan in plans for member in plan.members}
    return [dataset for dataset in datasets if dataset.path not in shown]


def apply_range_overrides(
    plans: list[GraphPlan], plot_ranges: Mapping[str, Mapping[str, tuple[float, float, float]]] | None
) -> list[GraphPlan]:
    """User ranges override defaults. Other axes keep defaults."""
    if not plot_ranges:
        return plans
    result: list[GraphPlan] = []
    for plan in plans:
        override = plot_ranges.get(plan.graph_id)
        if override:
            changes: dict[str, Range] = {}
            if "x" in override:
                changes["x_range"] = tuple(override["x"])  # type: ignore[assignment]
            if "y" in override:
                changes["y_range"] = tuple(override["y"])  # type: ignore[assignment]
            plan = replace(plan, **changes)
        result.append(plan)
    return result
