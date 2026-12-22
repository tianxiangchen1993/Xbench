"""One ordered set of source graph IDs drives native Origin pages and the slides."""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from origin_plot_plan import GraphPlan
from origin_total_scattering import DataKind, Dataset, PlotRanges


@dataclass(frozen=True, slots=True)
class Panel:
    graph_id: str
    origin_name: str
    title: str
    parts: tuple[GraphPlan, ...]
    rows: int
    cols: int
    group: str = "Origin Combine graphs"

    @property
    def kind(self) -> DataKind:
        return self.parts[0].kind

    @property
    def members(self) -> tuple[Dataset, ...]:
        return tuple(d for part in self.parts for d in part.members)


@dataclass(frozen=True, slots=True)
class Slide:
    title: str
    objects: tuple[GraphPlan | Panel, ...]
    rows: int
    cols: int
    role: str


@dataclass(frozen=True, slots=True)
class Report:
    panels: tuple[Panel, ...]
    slides: tuple[Slide, ...]


def _natural(value: str):
    return tuple(int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", value))


def _segment_key(plan: GraphPlan):
    # Group long-range extensions together, then shorter windows, as in the supplied deck.
    path = plan.members[0].path
    m = re.search(r"r(\d+(?:\.\d+)?)[_-](\d+(?:\.\d+)?)", path.stem, re.I)
    if not m:
        return (3, 0, 0, _natural(str(path)))
    lo, hi = map(float, m.groups())
    return (0 if lo < 5 else 1 if lo == 5 and hi >= 20 else 2, lo, hi, _natural(str(path)))


def _fit_role(path: Path):
    for parent in path.parents:
        tag = re.sub(r"[\s_.-]", "", parent.name.lower())
        if tag in {"lowrchain", "lowrchains", "chainmodels"}:
            return "chain", parent
        if tag in {"segments", "segment", "segmentfits", "segmentedfits"}:
            return "segment", parent
    return "main", None


def sample_label(plan: GraphPlan) -> str:
    label = plan.series[0].legend_label.removesuffix(plan.series[0].suffix)
    return re.sub(r"[_-]curve$", "", label, flags=re.I)


def check_saved_pages(pages: dict[str, Any], plans, overrides: PlotRanges | None) -> None:
    expected = {plan.origin_name: plan for plan in plans}
    if set(pages) != set(expected):
        raise ValueError(f"Project and page inventory differ  {sorted(set(expected) ^ set(pages))}")
    for name, item in expected.items():
        if len(pages[name]) != (len(item.parts) if isinstance(item, Panel) else 1):
            raise ValueError(f"After reopening {name} layer count mismatch")
        check_axes(pages[name], item, overrides)



def plan_report(plans: list[GraphPlan]) -> Report:
    panels: list[Panel] = []
    slides: list[Slide] = []
    by_kind: dict[DataKind, list[GraphPlan]] = defaultdict(list)
    for plan in plans:
        by_kind[plan.kind].append(plan)

    def grid(title: str, group: list[GraphPlan], rows: int, cols: int, role: str) -> None:
        capacity = rows * cols
        for i in range(0, len(group), capacity):
            items = tuple(group[i:i + capacity])
            label = title if len(group) <= capacity else f"{title}  ({1 + i // capacity})"
            nc = min(cols, len(items))
            nr = math.ceil(len(items) / nc)
            if len(items) > 1:
                n = len(panels) + 1
                panel = Panel(f"panel_{n:02}", f"Panel{n:02}", label, items, nr, nc)
                panels.append(panel)
                if role == "overview":
                    slides.append(Slide(label, (panel,), 1, 1, role))
                    continue
            if role != "overview":
                slides.append(Slide(label, items, nr, nc, role))

    intensities = by_kind[DataKind.XYE] + by_kind[DataKind.IQ]
    if intensities:
        heading = "Raw intensity and I(Q)" if by_kind[DataKind.XYE] and by_kind[DataKind.IQ] else intensities[0].group
        grid(heading, intensities, 1, 2, "intensity")
    paired: dict[str, list[GraphPlan]] = defaultdict(list)
    for kind in (DataKind.SQ, DataKind.FQ):
        for part in by_kind[kind]:
            paired[part.series[0].sample_key].append(part)
    for parts in sorted(paired.values(), key=lambda g: _natural(str(g[0].members[0].path.parent))):
        kinds = " / ".join(dict.fromkeys(p.kind.value[0].upper() + "(Q)" for p in parts))
        grid(f"{kinds}    {sample_label(parts[0])}", parts, 1, 2, "pair")
    for kind, title in ((DataKind.GR, "G(r)"), (DataKind.LORCH_GR, "G(r)    Lorch")):
        grid(title, sorted(by_kind[kind], key=lambda p: -p.members[0].qmax), 2, 2, "gr")
    main: list[GraphPlan] = []
    groups: dict[tuple[str, Path], list[GraphPlan]] = defaultdict(list)
    for part in by_kind[DataKind.FGR]:
        role, folder = _fit_role(part.members[0].path)
        if folder is not None:
            groups[role, folder].append(part)
        else:
            main.append(part)
    main.sort(key=lambda p: _natural(str(p.members[0].path)))
    grid("Main PDF fits", main, 3, 1, "overview")
    for part in main:
        grid(f"PDF fit    {sample_label(part)}", [part], 1, 1, "fit")
    for (role, folder), parts in sorted(groups.items(), key=lambda v: (v[0][0], str(v[0][1]))):
        if role == "chain":
            parts.sort(key=lambda p: _natural(p.members[0].path.stem))
            grid(f"Low-r chain models    {folder.parent.name}", parts, 2, 5, role)
        else:
            grid(f"Segment fits    {folder.parent.name}", sorted(parts, key=_segment_key), 2, 4, role)
    return Report(tuple(panels), tuple(slides))


def check_axes(graph: Any, page: GraphPlan | Panel, overrides: PlotRanges | None) -> None:
    """Only user-specified limits are mandatory. Fail visibly if Origin rescales."""
    parts = page.parts if isinstance(page, Panel) else (page,)
    for index, part in enumerate(parts):
        for axis, expected in (overrides or {}).get(part.graph_id, {}).items():
            actual = tuple(getattr(graph[index], axis + "lim"))
            if len(actual) != 3 or not all(math.isclose(float(a), b, rel_tol=1e-7, abs_tol=1e-9)
                                            for a, b in zip(actual, expected)):
                raise RuntimeError(f"{page.origin_name} Step {index+1} layer {part.title} {axis.upper()} axis"
                                   f"Expected {tuple(expected)}, Origin actual {actual}")


def merge_panel(op: Any, panel: Panel, overrides: PlotRanges | None) -> Any:
    names = [part.origin_name for part in panel.parts]
    if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) for name in names):
        raise ValueError("Invalid short name")
    before = {page.name for page in op.project.pages("g")}
    if not set(names) <= before or panel.origin_name in before:
        raise RuntimeError(f"{panel.title} Source graph missing or page name conflict  {set(names) - before}")
    expression = "+char(10)$+".join(f'"{name}"' for name in names)
    rows, cols = panel.rows, panel.cols
    width, height = (210, 46 * rows) if cols == 1 else (160 * cols, 122 * rows)
    command = (
        f"merge_graph option:=specified graphs:={expression} keep:=1 arrange:=1 "
        f"row:={rows} col:={cols} newlayer:=0 linkarrange:=0 scalemode:=frame "
        f"portrait:={int(height > width)} unit:=mm width:={width} height:={height} "
        f"xgap:={round(23/cols)} ygap:={round(27/rows)} leftmg:={round(17/cols)} "
        f"rightmg:={round(6/cols)} topmg:={round(9/rows)} bottommg:={round(18/rows)}"
    )
    # An Origin version without the label options does nothing, so try again without them.
    for labels in (" labeltext:=a labelposition:=tlo;", ";"):
        op.lt_exec(command + labels)
        pages = {page.name: page for page in op.project.pages("g")}
        if set(pages) != before:
            break
    created = set(pages) - before
    if len(created) != 1 or not before <= set(pages):
        raise RuntimeError(f"Origin Merge incomplete {panel.title}, source graphs {names}")
    graph = pages[created.pop()]
    if len(graph) != len(names):
        raise RuntimeError(f"{panel.title} Expected {len(names)} layer, actual {len(graph)} layer")
    graph.name = panel.origin_name
    graph.lname = panel.title
    if graph.name != panel.origin_name:
        raise RuntimeError(f"Combined page naming failed  {panel.origin_name}")
    for i, source in enumerate(panel.parts):
        layer = graph[i]
        layer.set_xlim(*source.x_range)
        layer.set_ylim(*source.y_range)
    check_axes(graph, panel, overrides)
    return graph
